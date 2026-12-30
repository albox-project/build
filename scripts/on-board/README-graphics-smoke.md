# Z8 session graphics smoke (M4 dispatcher-only launcher)

Stream `smoke_graphics_z8.sh` to the **OTA-upgraded Z8** with the session stack
stopped. The image must contain the broker, registry v2, dispatcher, compositor,
`albox-launcher` and the smoke helpers. The test app is kmscube, a vendor app that
no image contains, so install it first: `albox-install install <kmscube ipk>`
(build it with `bitbake org.freedesktop.kmscube`). The script never installs itself, changes `/etc`, or starts a privileged container. The
manager performs the board run; a host pytest pass is not board proof.

The image starts the session at boot. On the board, stop the five services by
name (`rc-service albox-dispatcher stop`, `rc-service albox-compositor stop`,
`rc-service albox-registry stop`, `rc-service albox-spawn stop`,
`rc-service albox-ipc-broker stop`), and
`rm -rf /run/albox /run/albox-dispatcher /run/albox-spawn /run/albox-recovery`
before the command below. Run `openrc` afterwards to start the session again.

```sh
ssh root@<z8> 'EXPECTED_BUILD=<installed-stamp> EXPECTED_COMPOSITOR_HASH=<recipe-src rev> SKIP_HUMAN_RECOVERY=1 sh -s' \
  < scripts/on-board/smoke_graphics_z8.sh
```

`EXPECTED_BUILD` must match `/etc/albox-platform/build`, and
`EXPECTED_COMPOSITOR_HASH` must match the compositor recipe `SRCREV`. The
default `SKIP_HUMAN_RECOVERY=1` performs automatic process, DRM-fd, getty and
tty0 checks after compositor exit, not a visual HDMI check. It emits exactly
`RECOVERY_SKIPPED chord+HDMI-tty1 (not tested)` and no human-recovery PASS.
With explicit human agreement, `SKIP_HUMAN_RECOVERY=0` adds the chord and HDMI
tty1 prompts; see the script's `CHORD_PROMPT` and `TTY_PROMPT`.

The run starts its own broker, spawn, registry, compositor and dispatcher. It
keeps `/etc/albox-dispatch/spawn.table` immutable: the only modified table is a
root-owned 0600 scratch copy under its private `/run/graphics-smoke-*` directory.
That scratch table replaces the launcher line with the root-owned test-only ELF
observer at `/usr/apps/com.albox.app.launcher/launcher-smoke-wrapper`, followed
by one absolute log path. The observer owns fd 3, redirects launcher stdout and
stderr into the precreated launcher-UID-owned 0600 log, injects
`WAYLAND_SOCKET=3` and `ALBOX_WAYLAND_SMOKE=1`, and execs the real
`/usr/apps/com.albox.app.launcher/albox-launcher` in the same PID. The smoke checks
`/proc/<pid>/exe`, the Wayland fd, and that the production table and launcher
binary are untouched. The observer is never used by the boot configuration.

A root-only probe authenticates to the broker and requires the dispatcher list to
contain exactly the launcher and `org.freedesktop.kmscube`, with the launcher
excluded from the tiles. While the smoke runs, `/opt/apps` is covered with a
directory that holds only a copy of kmscube, so other vendor apps do not matter
and the installed files are never touched. Input
is either a bounded `/dev/uinput` helper sending KEY_RIGHT then KEY_ENTER, or,
when `/dev/uinput` is absent, two physical key confirmations written to
`input-right` and `input-enter` in the run directory. The smoke never emits PASS
without actual input. It then requires ordered, separately sourced
`LAUNCHER_TILE_SELECTED`, `LAUNCHER_DISPATCH_REQUEST`,
`DISPATCHER_REQUEST`, `CONTROL_APP_FOCUS` and `CONTROL_APP_PRESENTED` lines,
the kmscube binary under `/proc/<pid>/exe`, and no kmscube process before the
input.
The focus and presented lines must appear before the root probe sends its own
`activate`: the launch alone has to bring the app to the front. It then requires
a root-probe activate/stop round trip before `LAUNCHER_DISPATCHER_ONLY PASS` and
`VENDOR_APP_TILE PASS`.

Expected default proof also includes `BROKER_UP PASS`, `SPAWN_DROP_PRIVS PASS`,
`LAUNCHER_START PASS`, `LAUNCHER_FIRST_BUFFER PASS`, `ALBOXREGCTL PASS`,
`REGISTRY_PERSISTENCE PASS`, `NO_START_CYCLE PASS`, `NO_FALLBACK_ERROR PASS`,
`MANIFEST_ONLY PASS`, `BROKER_DOWN_RECOVERY PASS`, `REGISTRY_DOWN_ERROR PASS`,
`SUPERVISOR_GIVE_UP PASS`, `COMPOSITOR_EXIT_TTY PASS`, `CLEAN_STOP PASS`, and
finally `GRAPHICS_SMOKE_OK build=<stamp>`. Any missing evidence ends in one
`SMOKE_FAIL`. The script is fstype-neutral; it makes no squashfs or ext4
assumption about the root slot.

Host checks (BusyBox and a host C compiler required):

```sh
python3 -m pytest -q \
  meta-albox/recipes-core/images/tests/test_graphics_image.py \
  meta-albox/recipes-albox/albox-launcher-smoke-tools/tests/test_launcher_smoke_tools.py
busybox sh -n scripts/on-board/smoke_graphics_z8.sh
git diff --check
```

Pytest runs the actual script under BusyBox against real process, socket and
clock stubs, and compiles and executes the actual observer ELF in an fd-3
integration test. It is not a substitute for the manager's board log.
