# Z8 session graphics smoke (M3b)

Stream `smoke_graphics_z8.sh` to the **OTA-upgraded Z8**, with the session stack
stopped. The image must already contain the M3b broker, registry v2, dispatcher,
`alboxregctl`, launcher fixture and supervisor. Do not start this on a live session
runtime: preflight rejects an enabled supervisor, active daemons, or occupied `/run`
paths. No image build or installation is performed by this script. The manager
performs the board run; a host pytest pass is not board proof.

```sh
ssh root@<z8> 'EXPECTED_BUILD=<installed-stamp> EXPECTED_COMPOSITOR_HASH=1952c56ee77e67584fe1717074abe6e416947962 SKIP_HUMAN_RECOVERY=1 sh -s' \
  < meta-albox/recipes-core/images/tests/smoke_graphics_z8.sh
```

`EXPECTED_BUILD` must match `/etc/albox-platform/build`. The default
`SKIP_HUMAN_RECOVERY=1` performs automatic process, DRM-fd, getty and tty0
checks after compositor exit, **not** a visual HDMI check. It emits exactly
`RECOVERY_SKIPPED chord+HDMI-tty1 (not tested)` and must not emit either
human-recovery PASS marker. Only after explicitly agreeing with the human to
repeat the chord/HDMI test, use `SKIP_HUMAN_RECOVERY=0`: connect a USB keyboard,
press `ctrl+alt+shift+backspace` on `CHORD_PROMPT`, verify the tty1 login on HDMI,
then from another terminal run
`ssh root@<z8> 'echo y > /run/graphics-smoke-<pid>/tty-confirm'` (the actual path
appears on `TTY_PROMPT`). This mode emits `RECOVERY_STOP_FLAG PASS` and
`RECOVERY_TTY PASS` and no skipped marker. Never claim visual proof from the
automatic compositor-exit check alone.

The run starts its own broker (`/run/albox/ipc-broker.sock`, uid albox-sys,
mode 0666), seatd, spawn, registry with a DB under its private `/run` directory,
compositor and dispatcher. Only compositor control and spawn use direct sockets;
there are no registry or dispatcher sockets. It verifies the v2
`system.boot.launcher_app_id` private preference and a root/albox-sys ACL split,
`alboxregctl` text, JSON and list, persistent set/get across a registry restart,
and unreachable-bus exit status 3. No production registry DB, stop flag, `/dev`
node or boot config is written. The isolated supervisor trial uses only its own
temporary run root, daemon stubs and stop flag; that flag does not terminate live
daemons, so the script terminates the owned stubs before waiting for the real
supervisor. Cleanup kills only owned processes and restores stock seatd if it
had been running.

Expected default proof includes `BROKER_UP PASS`, `LAUNCHER_FIXTURE_START PASS`,
`ALBOXREGCTL PASS`, `BROKER_DOWN_RECOVERY PASS`, `REGISTRY_DOWN_ERROR PASS`,
`SUPERVISOR_GIVE_UP PASS`, `COMPOSITOR_EXIT_TTY PASS`, the skipped line above,
`CLEAN_STOP PASS` and final `GRAPHICS_SMOKE_OK build=<installed-stamp>`. Earlier
checks remain: UID/socket/public-socket, first buffer, label-denial, spawn
reaping/backoff, scratch registry corrupt/locked/bad declaration/type mismatch/
unknown key/noncatalog, and manifest-only refusal. Any missing evidence ends in
one `SMOKE_FAIL` rather than a success marker.

The manifest trial creates `/mnt/data/apps/evil` and `/opt/apps/evil` only when
absent; aliases are deduplicated by device/inode, and cleanup removes only its
own files and directories. The script never installs itself.

Host checks (BusyBox required):

```sh
python3 -m pytest -q meta-albox/recipes-core/images/tests/test_graphics_smoke.py
busybox sh -n meta-albox/recipes-core/images/tests/smoke_graphics_z8.sh
git diff --check
```

Pytest runs the actual script under BusyBox against processes emulating broker,
registry v2, CLI, dispatcher, compositor, seatd, spawn and fixture; it checks
one failure marker and absence of leaked processes for each fault. This is not a
substitute for the manager's board log or a full-card reflash and visual check.
