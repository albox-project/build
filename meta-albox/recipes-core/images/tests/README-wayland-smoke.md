# Wayland PoC board smoke (z8)

`smoke_wayland_z8.sh` is a BusyBox-shell check that is streamed to the board
over ssh; it is not installed into the image. Run it from the repository root
as root over ssh:

```sh
ssh z8 "EXPECTED_BUILD=<deployed stamp> EXPECTED_COMPOSITOR_HASH=9b57675796393c2eb17c063bc7ddd5192c6eb660 sh -s" < meta-albox/recipes-core/images/tests/smoke_wayland_z8.sh
```

`<deployed stamp>` is the `/etc/albox-build` stamp read from the WIC/rootfs
actually deployed to the board (T726 used `20261212032149`). Read the stamp from the deployed WIC before
running; never guess it or change it to hide an older image. A wrong stamp such
as `20261210233102` fails immediately with
`SMOKE_FAIL build stamp mismatch observed=... expected=...` and makes no
runtime changes.

Stop `simple-graphics-controller` by hand if it is running: it holds DRM
master and the smoke refuses to compete with it. The script never stops SGC,
changes boot links, changes device permissions, or writes persistent files to
the target. It creates a private `0700` directory under `/run`, starts a
per-run compositor child, and its cleanup trap kills and waits only for the
compositor and Wayland client/watchdog it launched. Starting the stock seatd
init script when no daemon is running may write `/tmp/seatd-start-notify`;
`/tmp` is tmpfs, so that is not persistent. A pre-existing seatd is left
running.

## Gates

- `BUILD_OK` — exact `/etc/albox-build` match, before any side effect.
- `VERSION_OK` — `EXPECTED_COMPOSITOR_HASH` must equal the recipe pin
  (`ALBOX_GIT_HASH` in `albox-compositor_0.1.0.bb`) and
  `albox-compositor --version` must print exactly
  `albox-compositor 0.1.0 <pin>`, before seatd or the compositor starts.
- `PACKAGES_OK`, `LINK_OK`, `LIBS_OK` — `opkg` status for seatd, wayland,
  wayland-utils and albox-compositor; the musl loader `--list` exits 0 and
  resolves both binaries with no `not found` entry; `libseat.so.1` and the
  Wayland 1.22 SONAME libraries `libwayland-client.so.0` and
  `libwayland-server.so.0` exist and resolve. `.so.1` is not the SONAME in this
  image and is deliberately not checked.
- `DRM_DEVICES_OK`, `INPUT_UDEV_OK` — DRM character devices and an input
  `/run/udev/data/c13:*` record for libinput. Missing GPU `c226:*` records are
  diagnostic only: this image's mdev hook emits input records and the
  compositor falls back to `/dev/dri/card0`.
- `SEATD_OK` — existing seatd or a successful start through the stock init
  script, without touching boot services.
- `KMS_MODE_OK` — the log contains `BOARD_DRM_HDMI ... mode=...` and
  `BOARD_DRM_MODE ...` after `initialize_output`. HDMI/EGL/format lines alone
  are not sufficient.
- `LAUNCHER_SPAWNED_OK` — exactly one `LAUNCHER_SPAWNED pid=<pid> index=0`
  and no restart, `BOARD_DRM_FATAL`, `BOARD_SHUTDOWN`, `LAUNCHER_REAPED` or
  `BOARD_DRM_TEARDOWN` before the signal.
- `WAYLAND_CLIENT_OK` — a real `wayland-info` client connects to
  `albox-compositor-0` and exits 0 inside a bounded watchdog; the board's
  BusyBox has no `timeout` applet.
- `RUN_TERM_PASSED`, `RUN_INT_PASSED` — two independent compositor runs
  (private log, socket directory and PIDs). Each is stopped with BusyBox
  `kill -TERM` / `kill -INT` on the saved compositor PID, bounded by a
  watchdog whose forced SIGKILL counts as failure. The compositor must exit
  0, and the log written after the signal must hold exactly one
  `BOARD_SHUTDOWN signal`, then `LAUNCHER_REAPED ... index=0`, then
  `BOARD_DRM_TEARDOWN`, in that order; the launcher PID and the compositor
  socket must be gone and seatd still alive. seatd is never stopped.

Only after both runs pass does the script print the per-run
`RUN_<SIG> LAUNCHER_REAPED ...` and `RUN_<SIG> BOARD_DRM_TEARDOWN ...` lines,
`SHUTDOWN_SIGTERM_OK`, `SHUTDOWN_SIGINT_OK` and finally:

```text
COMPOSITOR_LINK_START_OK build=<deployed stamp>
```

Because the stamp alone does not prove a manually upgraded package, compare
the deployed `/usr/bin/albox-compositor` and `/etc/albox/compositor.toml`
sha256 against the IPK contents independently.

Any failed gate prints `SMOKE_FAIL`, the collected diagnostics and every run
log, then exits nonzero. No `SHUTDOWN_*_OK` or `COMPOSITOR_LINK_START_OK` line
is printed on failure, including when the first run passed and the second
failed.

## Host fixtures

`test_wayland_image.py` sources the script with `SMOKE_SOURCE_ONLY=1` (never
set it over ssh) and executes the same functions under `busybox sh` against
signal-aware stub compositors: TERM/INT success, missing, duplicate,
out-of-order, stale or pre-signal markers, launcher restart, nonzero exit,
hang, surviving launcher, wrong stamp/pin/version, and good-then-bad runs.
These are host fixtures, not board evidence: the manager runs the ssh command
above at gate G0 and posts that transcript, and a human witnesses first frame
and remote keys.

## Current expected result

The binary in the inspected image reaches `BOARD_DRM_HDMI`, `BOARD_DRM_EGL`
and `BOARD_DRM_FORMAT`, then fails with:

```text
BOARD_DRM_FATAL initialize HDMI output: No supported plane buffer format found
```

That is the correct current smoke result: nonzero exit with the fatal line and
no `COMPOSITOR_LINK_START_OK`. T723 owns the plane-format/mode fix in the
compositor source. Once a fixed compositor is built and deployed to a board
still stamped `20261212032149`, the same ssh command may print the success
line. Only a real board transcript, posted by the manager, is evidence for
T727; mocked output is not.

This smoke proves linking, startup, KMS mode initialization and a Wayland
client connection. It does not prove two presented frames, a physical remote
key path, or vt lease/chvt behaviour; those belong to T723.
