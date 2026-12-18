# Graphics Z8 smoke test

This script is streamed to the Solovox Z8Pro and is not installed in the image.
The smoke uses the target-installed `albox-registry` and `fcntl-lock`; it does
not stage host binaries. The invocation is:

```sh
ssh root@<z8> 'EXPECTED_BUILD=<stamp> EXPECTED_COMPOSITOR_HASH=1952c56ee77e67584fe1717074abe6e416947962 sh -s' < smoke_graphics_z8.sh
```

Connect a USB keyboard and watch HDMI throughout the run. When prompted, press
`ctrl+alt+shift+backspace` to exercise recovery. In a second shell, confirm the
tty1 login prompt visible on HDMI:

```sh
ssh root@<z8> 'echo y > /run/graphics-smoke-<pid>/tty-confirm'
```

Replace `<pid>` with the run directory suffix printed in `TTY_PROMPT`. The test
refuses active managed services and existing runtime paths, so do not run it on
a live system. It starts and stops its own seatd and daemons, then restores stock
seatd if it was running beforehand. It does not install the script or change
boot config.

The manifest phase temporarily plants under `/mnt/data/apps/evil` and
`/opt/apps/evil`; roots that resolve to the same directory (including the developer graphics
image's `/opt/apps` bind mount of `/mnt/data/apps`) are deduplicated by device
and inode, and cleanup removes only paths created by this run. Both configured
manifest locations remain covered by the dispatcher scan and refusal checks.

Board markers: `BUILD_OK`, `PACKAGES_OK`, `PREFLIGHT_OK`, `MANAGED_UIDS_OK`,
`SOCKETS_OK`, `PUBLIC_SOCKET_OFF PASS`, `SPAWN_DROP_PRIVS PASS`,
`FIXTURE_FIRST_BUFFER PASS`, `MANAGED_LABEL_DENY PASS`,
`SPAWN_KILL_ON_DISCONNECT PASS`, `APP_REAP PASS`, `LAUNCHER_BACKOFF_TIMING`,
`LAUNCHER_BACKOFF PASS`, `LAUNCHER_CRASH_LOOP_ERROR PASS`,
`REGISTRY_PERSISTENCE PASS`, `NO_START_CYCLE PASS`, `NO_FALLBACK_ERROR PASS` (corrupt, locked, bad/conflicting declaration, type
mismatch, unknown key and unknown launcher id), `MANIFEST_ONLY PASS`,
`RECOVERY_STOP_FLAG PASS`,
`RECOVERY_TTY PASS`, `CLEAN_STOP PASS`, ending with
`GRAPHICS_SMOKE_OK build=<stamp>`.

C2 notes:

- Each no-fallback case first restores the launcher and proves a cleared
  screen (a `CLIENT_CONTENT` flip), because the compositor keeps an error
  screen until `clear_error`. The host stub's repaint at session end models the
  worst case.
- The one `DISPATCHER_LAUNCHER_FAILED reason=` line is the manifest case's
  discriminator: the dispatcher looks the id up in `/usr/apps` only and execs
  only what `spawn.table` names. The witness (`$RUN_DIR/witness`, mode 1733) and
  the plant-argv checks are belt and braces; the uid-1500 witness write is
  board-only proof.
- The run creates and removes plant directories (and any parents it had to
  create) under `/mnt/data` and `/opt`; it never uses `rm -rf` on them.
- Cleanup removes and kills only what this run created or started: it keeps
  pre-existing plant files, a pre-existing run directory, apps under the plant
  roots, and kills nothing before the stack starts.

Host checks:

```sh
python3 -m pytest -q --durations=10 meta-albox/recipes-core/images/tests/test_graphics_smoke.py
```

The host test sources the script into BusyBox and runs it against real STUB
processes (seatd, spawn, registry, compositor, dispatcher and the fixture are one
Python program; each role honours signals and writes real log lines). The
driver replaces only the board seams (`as_root`, `as_sys`, `as_app`, `user_uid`,
`proc_status`, `sock_stat`); `start_daemon`, `stop_daemon`, `kill_daemon` and the
rest run unchanged. Each failure row flips one stub behaviour and expects exactly
one `SMOKE_FAIL`; every run must leave no stub or fixture process behind. It is
not board proof.

Preflight verifies the grouped `/etc/albox-platform`, `/etc/albox-compositor`
and `/etc/albox-dispatch` configuration, preference declarations and absence of
legacy `/etc/albox`. Registry data stays below the smoke `$RUN_DIR`; it never
touches `/mnt/data/albox/registry/registry.db`.

The managed-init supervisor is not a prerequisite: this test starts each daemon
itself and refuses to race an enabled supervisor.
