# Managed Z8 smoke test

This script is streamed to the Solovox Z8Pro and is not installed in the image.
Before running it, copy a development build of `fake-registry` to
`/run/fake-registry`. The invocation is:

```sh
ssh root@<z8> 'EXPECTED_BUILD=<stamp> EXPECTED_COMPOSITOR_HASH=9b57675796393c2eb17c063bc7ddd5192c6eb660 FAKE_REGISTRY=/run/fake-registry sh -s' < smoke_managed_z8.sh
```

The board run waits for C3: the script covers the lifecycle core and the C2
security phases (preflight, uids, sockets, public socket off, fixture first
buffer, label deny, spawn kill-on-disconnect, no-fallback, manifest-only,
restore, clean stop). An early run therefore ends with
`MANAGED_SMOKE_PARTIAL phases=preflight,uids,sockets,public_socket_off,fixture_up,label_deny,spawn_kill_on_disconnect,no_fallback,manifest_only,restore_normal,clean_stop`
and exit status 3. That is expected and is not a pass; `MANAGED_SMOKE_OK` is
printed only by the complete script. Backoff and recovery phases stay in C3.

Use a USB keyboard and watch HDMI. The test refuses active managed services and
existing runtime paths, so do not run it on a live system. It starts and stops
its own seatd and daemons, then restores stock seatd if it was running
beforehand. It does not install the script or change boot config.

Board markers so far: `MANAGED_UIDS_OK`, `SOCKETS_OK`, `PUBLIC_SOCKET_OFF PASS`,
`SPAWN_DROP_PRIVS PASS`, `FIXTURE_FIRST_BUFFER PASS`, `MANAGED_LABEL_DENY PASS`,
`SPAWN_KILL_ON_DISCONNECT PASS`, `APP_REAP PASS`, `NO_FALLBACK_ERROR PASS`,
`MANIFEST_ONLY PASS` and `CLEAN_STOP PASS`.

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
python3 -m pytest -q --durations=10 meta-albox/recipes-core/images/tests/test_managed_smoke.py
```

The host test sources the script into BusyBox and runs it against real STUB
processes (seatd, spawn, registry, compositor, dispatcher and the fixture are one
Python program; each role honours signals and writes real log lines). The
driver replaces only the board seams (`as_root`, `as_sys`, `as_app`, `user_uid`,
`proc_status`, `sock_stat`); `start_daemon`, `stop_daemon`, `kill_daemon` and the
rest run unchanged. Each failure row flips one stub behaviour and expects exactly
one `SMOKE_FAIL`; every run must leave no stub or fixture process behind. It is
not board proof.

The managed-init supervisor is not a prerequisite: this test starts each daemon
itself and refuses to race an enabled supervisor.
