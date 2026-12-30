# Board debug logging

Debug logs are live-toggled files under `/run/albox-debug` (tmpfs, gone at
reboot). Daemons write a line only when their log file already exists, so with
the directory absent nothing is logged and nothing is created. The host side is
`scripts/board-debug.sh`; the board runs BusyBox only (no `rg`, no bash), so
filtering and sorting happen on the host.

## Command sequence

```sh
export ALBOX_BOARD=<board host or ssh alias>   # required; no default

scripts/board-debug.sh enable            # mkdir + precreate the log files
scripts/board-debug.sh status            # helper process count, marker, dir
scripts/board-debug.sh clear             # rm + precreate (never truncate)
scripts/board-debug.sh keys "Down Down Enter"
scripts/board-debug.sh logs              # all files, merged by t_ms
scripts/board-debug.sh logs 'LAUNCHER_|SPAWN_'   # ERE filter, applied on the host
scripts/board-debug.sh disable           # rm -rf /run/albox-debug
```

Unset `ALBOX_BOARD` prints usage on stderr and exits 2. Every call is one
`ssh -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=no -o
UserKnownHostsFile=/dev/null root@"$ALBOX_BOARD"`; it needs non-interactive key
auth. Typical run: `enable`, `clear`, `keys "..."`, wait for `LAUNCHER_IDLE`,
`logs`, `disable`.

`enable` creates `/run/albox-debug` (root:root 0755) and then, each with mode
0600: `compositor.log` (owner albox-compositor), `dispatcher.log` (owner albox-sys), `launcher.log`
(owner set to the launcher's stable UID from `/mnt/data/albox-spawn/uids`),
`spawn.log` and `keys.log`
(owner root). It is idempotent and re-asserts owner and mode. `registry.log` is
not created. `clear` removes the files and recreates them through the same
step; it never truncates, because the writers detect a replaced file by inode
and reopen it.

`keys` writes the names to `/run/albox-debug-keys/keys.fifo` and waits for the
matching `KEYS_INJECT` lines (press and release per key), then prints them.
Vocabulary (case-insensitive): Up, Down, Left, Right, Enter/Ok, Back/Esc, Home,
Menu, M, `key<N>` raw evdev code; a leading `gap=<ms>` token (max 2000) sets
the gap between keys (default 150 ms).

`status` reports the helper process (`ps w | grep -c '[l]auncher-smoke-input
--serve'`; plain BusyBox `ps` truncates the command at 80 columns over a
non-tty ssh, cutting `--serve` off, so `w` is required), the marker `/etc/albox/debug-capable` and whether the debug dir
exists. With the marker absent it prints `no key helper (image not
debug-capable)`.

## Constants

| Name | Value |
| --- | --- |
| DEBUG_DIR | `/run/albox-debug` |
| Per-file cap | 1048576 bytes; the line that would cross the cap is dropped, exactly one `DEBUG_LOG_CAP file=<name> cap=1048576 t_ms=<n>` marker line is written, then the file stays silent |
| Time key | `t_ms=` (last field of every line) |
| Key FIFO dir | `/run/albox-debug-keys` (root 0700; `keys.fifo` 0600, `ready` file) |
| Marker | `/etc/albox/debug-capable` |

Cap semantics: the line that would cross the cap is dropped, exactly one marker
line is written, then the file stays silent. File size is therefore at most
cap + one marker line.

## Line tags

| File | Tag | Meaning |
| --- | --- | --- |
| keys.log | `KEYS_READY` | helper created its virtual device (`dev=eventN`) |
| keys.log | `KEYS_INJECT` | one injected edge: `seq= key= code= state=press\|release` |
| keys.log | `KEYS_BAD_NAME` | unknown key name, ignored |
| compositor.log | `COMPOSITOR_KEY_ROUTE` | `evdev= state= focus= why=` |
| compositor.log | `COMPOSITOR_FOCUS` | `from= to= label= why=` |
| compositor.log | `COMPOSITOR_PRESENT_STATS` | aggregate of one burst of flips, written once after 250 ms without a flip: `frames= min_ms= median_ms= max_ms= over2= refresh_ms= kind= dmabuf= shm= key_lat_{min,median,max}_ms= qlat_{min,median,max}_ms=`; `over2` counts present intervals above twice `refresh_ms`; `dmabuf`/`shm` count the commits of the burst that attach a new buffer, by buffer type (always 0 before compositor d789314) |
| compositor.log | `COMPOSITOR_PIPELINE_STATS` | written right after each `COMPOSITOR_PRESENT_STATS`, for the same burst: `commits= flips= cb_commit_{median,max}_ms= commit_render_{median,max}_ms= sync_{median,max}_ms= queue_flip_{median,max}_ms=` |
| compositor.log | `COMPOSITOR_PRESENT` | per flip, only the first 120 flips of a burst: `id= dt_ms= qlat_ms=` |
| compositor.log | `COMPOSITOR_TICK_STATS` | once per second while there is activity, plus one trailing line on going quiet, silent on an unchanged idle window: `ticks= renders= empty= flips= events_len= stdout_lines= key_lat_median_ms= qlat_median_ms=` |
| dispatcher.log | `DISPATCHER_OP` | `op= id= stage= result= ms_since_received=` |
| dispatcher.log | `DISPATCHER_APP_EXIT` | `id= pid= status=` |
| spawn.log | `SPAWN_START`, `SPAWN_STOP`, `SPAWN_EXIT` | app process lifecycle |
| launcher.log | `LAUNCHER_ACTION`, `LAUNCHER_FOCUS`, `LAUNCHER_VIEW`, `LAUNCHER_DRAWER` | launcher decisions |
| launcher.log | `LAUNCHER_ANIM` | intent marker only |
| launcher.log | `LAUNCHER_FRAME_STATS` | aggregate since the last `LAUNCHER_ANIM`, written just before `LAUNCHER_IDLE`, only when frames were rendered: `frames= min_ms= median_ms= max_ms= over2= render_ms_{min,median,max}= api=` |
| launcher.log | `LAUNCHER_RENDERER` | once per launcher start, at the first GPU frame written while the log exists: `renderer= api= gl_renderer= gpu=`. `gpu=yes` means Panfrost or Mali draws. No line means no GPU frame (software) |
| launcher.log | `LAUNCHER_IDLE` | `after=<tag>`, single-shot 450 ms after the last logged event |

`LAUNCHER_ANIM` lines mark intent (an animation was requested), not progress or
completion. `LAUNCHER_IDLE` is the only end marker: when it appears with no
later event, the launcher has settled.

`*_STATS` lines are aggregates, not per-frame traces. `key_lat_ms` is the
libinput callback to the next `flush_clients`. `qlat_ms` is from the first
client commit that is not yet queued to the return of `queue_frame`; it includes
the wait for the GPU (`sync`), and the wait for an earlier flip if one is
pending. The `COMPOSITOR_PIPELINE_STATS` stages are:

- `cb_commit`: frame callbacks flushed, to the next buffer commit. This is the
  client's time.
- `commit_render`: first unqueued commit, to the start of the render.
- `sync`: the wait for the GPU before the frame is queued.
- `queue_flip`: frame queued, to flip complete.

Frame callbacks are sent when the frame is rendered, before the GPU wait and the
flip, not at flip completion. A commit that changes no pixels gets its callback
from the next 16 ms tick.

The launcher interval runs from one `AfterRendering` to the next and so includes
the swap throttle: read it together with the compositor present `dt_ms`.
`render_ms` is `BeforeRendering` to `AfterRendering`.

Enable lag: the compositor and the launcher render path cache the debug flag
and re-read it at most once per second, so up to 1 s of lines after
`board-debug.sh enable` are missed. Wait more than 1 s after `enable` before
the action under test. With the file absent nothing is recorded or logged.

## Clock note

Every writer stamps `t_ms=` from `CLOCK_MONOTONIC`. The merged order of `logs`
is only trusted across processes for events at least 20 ms apart. Within one
file the written order is kept (stable sort).

## Security notes

- Debug-capable (graphics) images run a standing root-only virtual keyboard
  (the `albox-debug-keys` service, in the same package as the helper binary and
  `/etc/albox/debug-capable`). Only root can write
  its FIFO; it is not present on images without the marker.
- `launcher.log` is owned by the launcher's stable UID from
  `/mnt/data/albox-spawn/uids` so the unprivileged launcher can write it, and is
  therefore readable and writable by that UID.
  This is accepted: the file lives on tmpfs, exists only while the manager has
  enabled debugging, holds only UI event tags, and the writer refuses any file
  whose owner, mode or link count is not the expected one.

## Manager procedure

The Albox session starts at boot, before debug is enabled. To catch start-up
lines, and for window W1, run `enable` and then
`rc-service albox-ipc-broker restart` on the board (which no longer restarts
the other session services, since they `use` the broker rather than `need` it;
restart the daemons you want to capture). `rc-status` shows which daemons run, for how
long, and how often each was restarted.

Off-proof (two images): on an image with the debug dir absent, run a normal
interaction and confirm no `/run/albox-debug` appears and the daemons log
nothing extra (`ls /run/albox-debug` fails). Repeat on the other image, with
and without the marker. Then `enable` and confirm lines appear; `disable` and
confirm they stop and the directory is gone.

Idle windows (measure on the enabled image after `clear`):

- W1: boot to launcher idle, no input; expect the first `LAUNCHER_IDLE`, then
  silence.
- W2: after W1, 60 s with no input; expect no new lines (nothing periodic).
- W3: `keys "Down Down Enter"`, wait for `LAUNCHER_IDLE`, then 60 s with no
  input; expect only the lines from the key sequence and its idle marker.

Report each window with the `logs` output and the line count.

## Developer packages

On a debug-capable image a freshly built ipk can be installed on the running
board, without a new image. It goes into the writable overlay on the data
partition.

```sh
scripts/board-debug.sh pkg-install path/to/foo.ipk   # install or reinstall
scripts/board-debug.sh pkg-list                      # dev packages on the board
scripts/board-debug.sh pkg-reset                     # back to the clean image, reboots
```

Exit codes: 0 ok, 1 refused or failed, 2 usage (missing or unreadable file,
extra arguments). The host needs `ar`, `tar`, `zstd` and `sha256sum`.

This is a debug-only exception to the rule that `opkg` changes nothing on an
overlay root (user apps go through `albox-install`, so that no package vanishes
silently at an upgrade; a dev package is meant to vanish). Plain
`opkg install` on the board is still refused. The path opens only from this
script, and only when the read-only lower image carries
`/etc/albox/debug-capable`.

`pkg-install` refuses, before touching the board: device nodes, fifos, setuid
and setgid entries; files under persistent storage outside the overlay; and
packages that ship or re-link what console login, ssh or the network need. It
prints every `/etc` file the package ships. After the install it compares each
shipped file and link with the root as the next boot will see it, and restarts
nothing.

`pkg-list` prints `active|dormant <opkg status> <package> <slot>/ids/<lower
id>`, or `no dev packages`. The status is `installed`, `unpacked` (failed
postinst) or `removed` (an image package was deleted). It shows what opkg
recorded, not a file check.

`pkg-reset` drops everything written to `/` on the running image, not only
packages. `/home`, `/root`, `/mnt/data` (apps, databases) and the SSH host key
are kept. Dormant uppers are not deleted.

### Behaviour and limits

- Packages survive a reboot. An OTA or another image has a new lower ID and
  starts clean. They come back if that slot boots the old lower ID again;
  `pkg-list` shows them as dormant.
- A mounted-over target is reported after the install (exit 1, path named) and
  opkg already lists the package. Unmount or reboot, then run it again.
- Config files: a board edit in a file the package lists in CONFFILES is KEPT
  and reported as `FAILED`; delete the edited file and run it again. An edit in
  any other `/etc` file is overwritten without backup.
- After a failed postinst every later install also reports failure, until that
  package is fixed or `pkg-reset` is run.
- Not checked: mode, owner, and files a postinst creates.
- A postinst's writes to `/mnt/data` are not undone by reset. A new app
  installs but cannot be launched, because the spawn table is generated at
  image build.
- Run `pkg-list` before any board proof, so a forgotten dev package does not
  spoil it.
- Not guarded: a library or a maintainer script can still break ssh, or hang
  the boot before a getty starts. A dev ipk with `Conflicts`/`Replaces`, or
  one reusing the name of a package ssh needs, could also remove what ssh
  needs (untested). Use the recovery below.

### Recovery

1. ssh works: `scripts/board-debug.sh pkg-reset`.
2. No ssh: log in as `root` (empty password) on the serial console, ttyS0 at
   115200, or on tty1. Run `grep upperdir /proc/mounts`; the path shows the
   slot, A or B. Then, for slot A:

```sh
cd /mnt/data/overlay/root/A/ids && mv "$(cat ../active-id)" .stage.dev-reset && sync && reboot
```

3. No login: power off and put the SD card in a Linux PC. Read `albox-slot` on
   the partition labelled `boot` for the slot. Then, for slot A:

```sh
sudo mount /dev/disk/by-label/data /mnt
sudo sh -c 'cd /mnt/overlay/root/A/ids && mv "$(cat ../active-id)" .stage.dev-reset && sync'
sudo umount /mnt
```

Put the card back and boot.
