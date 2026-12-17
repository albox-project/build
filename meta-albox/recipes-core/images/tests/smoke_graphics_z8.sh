#!/bin/sh
# Board-only managed runtime proof. Stream over SSH; never install this file.
set -u
COMPOSITOR_PIN=1952c56ee77e67584fe1717074abe6e416947962
DISPATCHER_PIN=a4ea1b7b1ba2b0472970d9c3d6a1a065c9cf79a9
FIXTURE_ERR_LOG=${FIXTURE_ERR_LOG:-/tmp/launcher-fixture.err}
# Dispatcher backoff and crash-loop behavior remains unchanged from 4854d8a.
FAST_FAILURE_S=${FAST_FAILURE_S:-10}
PROBE_S=${PROBE_S:-3} ROOT_PROBE_S=${ROOT_PROBE_S:-6}
CRASH_LOOP_OBSERVE_S=${CRASH_LOOP_OBSERVE_S:-8} NO_START_OBSERVE_S=${NO_START_OBSERVE_S:-5}
FIXTURE_UP_S=${FIXTURE_UP_S:-35} REASON_WAIT_S=${REASON_WAIT_S:-10}
REAP_WAIT_S=${REAP_WAIT_S:-3} REAP_AFTER_KILL_S=${REAP_AFTER_KILL_S:-1}
CHORD_WAIT_S=${CHORD_WAIT_S:-120} CONFIRM_WAIT_S=${CONFIRM_WAIT_S:-120}
STOP_WAIT_S=${STOP_WAIT_S:-5}
RUN_ROOT=${RUN_ROOT:-/run} BIN_DIR=${BIN_DIR:-/usr/bin} ETC_DIR=${ETC_DIR:-/etc}
FIXTURE_PATH=${FIXTURE_PATH:-/usr/apps/launcher-fixture/launcher-fixture}
FIXTURE_DIR=${FIXTURE_PATH%/*}
PLANT_ROOTS=${PLANT_ROOTS:-"/mnt/data/apps /opt/apps"}
RUN_TAG=graphics-smoke-$$ RUN_DIR=$RUN_ROOT/graphics-smoke-$$ DETAILS=$RUN_ROOT/graphics-smoke-$$/details
CONFIRM_FILE=${CONFIRM_FILE:-$RUN_DIR/tty-confirm}
CONTROL=$RUN_ROOT/albox-compositor/control.sock REGISTRY=$RUN_ROOT/albox/registry.sock
SPAWN=$RUN_ROOT/albox-spawn/spawn.sock DISPATCHER=$RUN_ROOT/albox/dispatcher.sock
WITNESS_DIR=$RUN_DIR/witness FIXTURE_PID= LEFT=
REPORTED= PLANTED= SEATD_STOCK_WAS_RUNNING=0 RUNTIME_CREATED=0 RUN_DIR_CREATED=0 STACK_STARTED=0 SEAM_EXEC=${SEAM_EXEC:-}
note(){ printf '%s\n' "$*"; }
report(){ key=${1%% *}; case " $REPORTED " in *" $key "*) detail "$*" ;; *) REPORTED="$REPORTED $key"; note "$*" ;; esac; }
detail(){ printf '%s\n' "$*" >> "$DETAILS" 2>/dev/null || :; }
fail(){ note "SMOKE_FAIL $*"; exit 1; }
# Board seams. A host test redefines only these; every runner honours SEAM_EXEC.
as_root(){ $SEAM_EXEC "$@"; }
as_sys(){ $SEAM_EXEC su -s /bin/sh albox-sys -c "$1"; }
as_app(){ $SEAM_EXEC su -s /bin/sh albox -c "$1"; }
user_uid(){ awk -F: -v n="$1" '$1==n {print $3}' /etc/passwd; }
proc_status(){ cat "/proc/$1/status" 2>/dev/null; }
sock_stat(){ stat -c '%U:%G %a' "$1" 2>/dev/null; }
now_ms(){ awk '{printf "%.0f\n",$1*1000}' /proc/uptime; }
# Helpers built only on the seams and external commands.
user_id(){ id -u; }
is_alive(){ st=$(proc_status "$1") || return 1; [ -n "$st" ] && ! printf '%s\n' "$st" | grep -q '^State:[[:space:]]*Z'; }
signal_process(){ as_root kill "-$1" "$2" 2>/dev/null; }
stock_seatd(){ "$ETC_DIR/init.d/seatd" "$1"; }
count_in(){ grep -c "$1" "$2" 2>/dev/null || :; }
log_offset(){ if [ -r "$1" ]; then wc -l < "$1"; else echo 0; fi; }
lines_after(){ sed -n "$(( $2 + 1 )),\$p" "$1" 2>/dev/null; }
after(){ lines_after "$1" "$2" | grep -E "$3" || :; }
wait_until_gone(){ deadline=$(( $(now_ms) + $2*1000 )); while is_alive "$1" && [ "$(now_ms)" -lt "$deadline" ]; do sleep .1; done; }
check_build(){
 [ -n "${EXPECTED_BUILD:-}" ] || fail 'EXPECTED_BUILD is unset'
 actual=; [ ! -r "$ETC_DIR/albox-platform/build" ] || IFS= read -r actual < "$ETC_DIR/albox-platform/build" || :
 [ "$actual" = "$EXPECTED_BUILD" ] || fail "build stamp mismatch observed=${actual:-missing}"
 note "BUILD_OK build=$actual"
}
check_version(){
 [ "${EXPECTED_COMPOSITOR_HASH:-}" = "$COMPOSITOR_PIN" ] || fail 'compositor hash does not match recipe pin'
 [ "$("$BIN_DIR/albox-compositor" --version 2>&1)" = "albox-compositor 0.1.0 $COMPOSITOR_PIN" ] || fail 'compositor version mismatch'
}
preflight(){
 [ "$(user_id)" = 0 ] || fail 'run as root'
 for p in albox-compositor albox-dispatcher albox-launcher-fixture albox-managed-init seatd; do
  opkg status "$p" 2>/dev/null | grep -q '^Status: install ok installed$' || fail "package not installed: $p"
 done
 [ -x "$BIN_DIR/albox-compositor" ] && [ -x "$BIN_DIR/albox-dispatcher" ] || fail 'missing compositor or dispatcher'
 check_version
 [ "$(user_uid albox)" = 1500 ] && [ "$(user_uid albox-sys)" = 1501 ] || fail 'managed user uid mismatch'
 grep -qxF "launcher-fixture$(printf '\t')$FIXTURE_PATH" "$ETC_DIR/albox-dispatch/spawn.table" || fail 'spawn.table fixture entry missing'
 [ -r "$ETC_DIR/albox-compositor/compositor-managed.toml" ] || fail 'managed compositor config missing'
 [ -x "${FAKE_REGISTRY:-}" ] || fail 'FAKE_REGISTRY must name an executable dev registry'
 case "$FAKE_REGISTRY" in /usr/*|/etc/*) fail 'FAKE_REGISTRY must be outside /usr and /etc' ;; esac
 case "$FAKE_REGISTRY" in "$RUN_ROOT"/*) ;; *) fail 'FAKE_REGISTRY must be under RUN_ROOT' ;; esac
 grep -q albox-supervise "$ETC_DIR/inittab" 2>/dev/null && fail 'managed supervisor is enabled; refuse to race init'
 [ -z "$(fixture_pids)" ] || fail 'fixture already running'
 for p in albox-supervise albox-compositor albox-dispatcher albox-spawn simple-graphics-controller; do pidof "$p" >/dev/null 2>&1 && fail "already running: $p"; done
 for p in albox albox-compositor albox-dispatcher albox-spawn; do [ ! -e "$RUN_ROOT/$p" ] || fail "runtime path already exists: $RUN_ROOT/$p"; done
 for root in $PLANT_ROOTS; do
  [ ! -e "$root/evil" ] || fail "plant path already exists: $root/evil"
  parent=$root; while [ ! -d "$parent" ]; do parent=${parent%/*}; [ -n "$parent" ] || parent=/; done
  [ -w "$parent" ] || fail "plant ancestor is not writable: $parent"
 done
 if pidof seatd >/dev/null 2>&1; then SEATD_STOCK_WAS_RUNNING=1; fi
 note PACKAGES_OK; note PREFLIGHT_OK; detail "SEATD_STOCK_WAS_RUNNING=$SEATD_STOCK_WAS_RUNNING"
}
setup_runtime(){
 RUNTIME_CREATED=1
 mkdir -p "$RUN_ROOT/albox" "$RUN_ROOT/albox-compositor" "$RUN_ROOT/albox-dispatcher" "$RUN_ROOT/albox-spawn"
 chown albox-sys:albox-sys "$RUN_ROOT/albox" "$RUN_ROOT/albox-compositor" "$RUN_ROOT/albox-dispatcher"
 chmod 0750 "$RUN_ROOT/albox" "$RUN_ROOT/albox-compositor" "$RUN_ROOT/albox-dispatcher"
 chown root:root "$RUN_ROOT/albox-spawn"; chmod 0755 "$RUN_ROOT/albox-spawn"
 XDG=$RUN_DIR/xdg; mkdir "$XDG"; chown albox-sys:albox-sys "$XDG"; chmod 0700 "$XDG"
}
# start_daemon NAME RUNNER CMD...: the runner execs, so NAME_PID is the daemon's pid.
start_daemon(){
 name=$1 runner=$2; shift 2
 ( SEAM_EXEC=exec; "$runner" "$@" ) >"$RUN_DIR/$name.log" 2>&1 &
 eval "${name}_PID=$!"
}
# kill_daemon NAME|PID: SIGKILL, then reap a child or poll a foreign pid. Never fails.
kill_daemon(){
 case $1 in ''|*[!0-9]*) eval "pid=\${${1}_PID:-}"; child=$1 ;; *) pid=$1 child= ;; esac
 [ -n "$pid" ] || return 0
 signal_process KILL "$pid" || :
 if [ -n "$child" ]; then wait "$pid" 2>/dev/null || :; eval "${child}_PID="; else wait_until_gone "$pid" "$STOP_WAIT_S"; fi
 return 0
}
# stop_daemon NAME SIG BOUND: a forced kill or a non-zero exit is a failure.
stop_daemon(){
 name=$1 sig=$2 bound=$3; eval "pid=\${${name}_PID:-}"; [ -n "$pid" ] || return 0
 signal_process "$sig" "$pid" || :
 wait_until_gone "$pid" "$bound"
 if is_alive "$pid"; then kill_daemon "$name"; fail "$name did not stop cleanly"; fi
 rc=0; wait "$pid" 2>/dev/null || rc=$?; eval "${name}_PID="
 [ "$rc" = 0 ] || fail "$name exited nonzero"
}
start_stack(){
 STACK_STARTED=1
 if [ "$SEATD_STOCK_WAS_RUNNING" = 1 ]; then
  stock_seatd stop || fail 'stock seatd stop failed'
  deadline=$(( $(now_ms) + STOP_WAIT_S*1000 )); while pidof seatd >/dev/null 2>&1 && [ "$(now_ms)" -lt "$deadline" ]; do sleep .1; done
  ! pidof seatd >/dev/null 2>&1 || fail 'stock seatd will not stop'
 fi
 start_daemon seatd as_root "$BIN_DIR/seatd" -g seatd
 deadline=$(( $(now_ms) + STOP_WAIT_S*1000 )); while [ ! -S "$RUN_ROOT/seatd.sock" ] && [ "$(now_ms)" -lt "$deadline" ]; do sleep .1; done
 [ -S "$RUN_ROOT/seatd.sock" ] || fail 'seatd socket missing'
 [ "$(sock_stat "$RUN_ROOT/seatd.sock")" = 'root:seatd 770' ] || fail 'seatd socket group mismatch'
 start_daemon spawn as_root "$BIN_DIR/albox-spawn" --socket "$SPAWN" --table "$ETC_DIR/albox-dispatch/spawn.table" --client-uid 1501
 start_registry normal launcher-fixture
 CONTENT_START_OFFSET=$(log_offset "$RUN_DIR/compositor.log")
 start_daemon compositor as_sys "ALBOX_COMPOSITOR_CONFIG=$ETC_DIR/albox-compositor/compositor-managed.toml LIBSEAT_BACKEND=seatd XDG_RUNTIME_DIR=$XDG exec $BIN_DIR/albox-compositor"
 COMP_START=$(now_ms)
 start_dispatcher
 # A daemon binds its socket after it has dropped privileges, so waiting here makes the uid and socket checks race-free.
 for s in "$SPAWN" "$REGISTRY" "$CONTROL" "$DISPATCHER"; do
  deadline=$(( $(now_ms) + FIXTURE_UP_S*1000 )); while [ ! -S "$s" ] && [ "$(now_ms)" -lt "$deadline" ]; do sleep .1; done
  [ -S "$s" ] || fail "socket missing: $s"
 done
}
# start_registry MODE ID: the registry never unlinks its socket, so a killed one leaves a stale path to remove.
start_registry(){ rm -f "$REGISTRY"; start_daemon registry as_sys "exec $FAKE_REGISTRY --socket $REGISTRY --mode $1 --launcher-id $2"; }
restart_dispatcher(){ rm -f "$DISPATCHER"; start_dispatcher; }
start_dispatcher(){ start_daemon dispatcher as_sys "ALBOX_COMPOSITOR_CONTROL=$CONTROL ALBOX_REGISTRY_SOCKET=$REGISTRY ALBOX_SPAWN_SOCKET=$SPAWN ALBOX_DISPATCHER_SOCKET=$DISPATCHER exec $BIN_DIR/albox-dispatcher"; }
check_uids(){
 for spec in "seatd:$seatd_PID:0" "spawn:$spawn_PID:0" "compositor:$compositor_PID:1501" "dispatcher:$dispatcher_PID:1501" "registry:$registry_PID:1501"; do
  name=${spec%%:*}; rest=${spec#*:}; pid=${rest%%:*}; uid=${rest##*:}; got=$(proc_status "$pid" | awk '/^Uid:/ {print $2}')
  [ "$got" = "$uid" ] || fail "uid mismatch $name=$got"
 done
 note 'BOARD_UID_TABLE seatd=0 spawn=0 compositor=1501 dispatcher=1501 registry=1501'; note MANAGED_UIDS_OK
}
check_sockets(){
 [ "$(sock_stat "$CONTROL")" = 'albox-sys:albox-sys 600' ] || fail 'control socket owner or mode mismatch'
 [ "$(sock_stat "$SPAWN")" = 'albox-sys:root 600' ] || fail 'spawn socket owner or mode mismatch'
 [ "$(sock_stat "$RUN_ROOT/albox-compositor")" = 'albox-sys:albox-sys 750' ] || fail 'control directory owner or mode mismatch'
 [ "$(sock_stat "$RUN_ROOT/albox-spawn")" = 'root:root 755' ] || fail 'spawn directory owner or mode mismatch'
 for s in "$DISPATCHER" "$REGISTRY"; do [ "$(sock_stat "$s" | cut -d: -f1)" = albox-sys ] || fail "socket owner mismatch: $s"; done
 note SOCKETS_OK
}
check_public_socket_off(){
 [ "$(count_in 'MANAGED_MODE public_socket=off epoch=' "$RUN_DIR/compositor.log")" = 1 ] || fail 'managed mode marker missing or duplicated'
 [ -z "$(find "$XDG" -type s -print 2>/dev/null)" ] || fail 'socket present in compositor XDG directory'
 [ -z "$(find "$RUN_ROOT" -type s \( -name 'albox-compositor-*' -o -name 'wayland-*' \) -print 2>/dev/null)" ] || fail 'public compositor socket present'
 note 'PUBLIC_SOCKET_OFF PASS'
}
is_zombie(){ proc_status "$1" | grep -q '^State:[[:space:]]*Z'; }
# scan_argv0 KIND: live non-zombie pids matching KIND. fixture: argv0 is FIXTURE_PATH.
# plant: any argv element starts with <PLANT_ROOTS entry>/evil/. The read is a cheap prefilter; tr confirms.
scan_argv0(){
 for d in /proc/[0-9]*; do
  a=; read -r a < "$d/cmdline" 2>/dev/null || :
  if [ "$1" = fixture ]; then
   case $a in "$FIXTURE_PATH"*) ;; *) continue ;; esac
   [ "$(tr '\000' '\n' < "$d/cmdline" 2>/dev/null | head -n 1)" = "$FIXTURE_PATH" ] || continue
  else
   hit=0; for r in $PLANT_ROOTS; do case $a in *"$r"/evil/*) hit=1 ;; esac; done
   [ "$hit" = 1 ] || continue
   tr '\000' '\n' < "$d/cmdline" 2>/dev/null | { while IFS= read -r x; do for r in $PLANT_ROOTS; do case $x in "$r"/evil/*) exit 0 ;; esac; done; done; exit 1; } || continue
  fi
  p=${d##*/}; is_zombie "$p" || printf '%s\n' "$p"
 done
}
fixture_pids(){ scan_argv0 fixture; }
plant_pids(){ scan_argv0 plant; }
wait_fixture(){ deadline=$(( $(now_ms) + ${1:-$FIXTURE_UP_S}*1000 )); while [ "$(now_ms)" -lt "$deadline" ]; do p=$(fixture_pids); [ -n "$p" ] && { printf '%s\n' "$p"; return 0; }; sleep .1; done; return 1; }
wait_no_fixture(){ deadline=$(( $(now_ms) + REAP_WAIT_S*1000 )); while [ -n "$(fixture_pids)" ] && [ "$(now_ms)" -lt "$deadline" ]; do sleep .1; done; [ -z "$(fixture_pids)" ]; }
expect_one_fixture(){
 p=$(wait_fixture) || fail 'fixture did not start'; [ "$(printf '%s\n' "$p" | wc -l)" -eq 1 ] || fail 'fixture count is not one'
 FIXTURE_PID=$p
}
# wait_content_flip OFFSET: sets frame_time; non-zero when no CLIENT_CONTENT flip follows OFFSET.
wait_content_flip(){
 line=; frame_time=; deadline=$(( $(now_ms) + FIXTURE_UP_S*1000 ))
 while [ "$(now_ms)" -lt "$deadline" ]; do line=$(after "$RUN_DIR/compositor.log" "$1" 'kind=CLIENT_CONTENT' | head -n1); [ -n "$line" ] && { frame_time=$(now_ms); return 0; }; sleep .05; done
 return 1
}
dump_startup_diagnostics(){
 if [ -s "$FIXTURE_ERR_LOG" ]; then while IFS= read -r line || [ -n "$line" ]; do note "DIAG launcher-fixture.err: $line"; done < "$FIXTURE_ERR_LOG"; fi
 for name in compositor dispatcher spawn registry; do
  log="$RUN_DIR/$name.log"
  [ -f "$log" ] || { note "DIAG $name.log: <missing>"; continue; }
  [ -s "$log" ] || { note "DIAG $name.log: <empty>"; continue; }
  tail -n 40 "$log" | while IFS= read -r line || [ -n "$line" ]; do
   note "DIAG $name.log: $line"
  done
 done
}
check_fixture_up(){
 expect_one_fixture
 st=$(proc_status "$FIXTURE_PID"); printf '%s\n' "$st" | grep -q '^Uid:[[:space:]]*1500[[:space:]]*1500[[:space:]]*1500[[:space:]]*1500$' || fail 'fixture uid mismatch'
 printf '%s\n' "$st" | grep -q '^Gid:[[:space:]]*1500[[:space:]]*1500[[:space:]]*1500[[:space:]]*1500$' || fail 'fixture gid mismatch'
 printf '%s\n' "$st" | grep -q '^Groups:[[:space:]]*$' || fail 'fixture supplementary groups not empty'
 printf '%s\n' "$st" | grep -q '^NoNewPrivs:[[:space:]]*1$' || fail 'fixture NoNewPrivs missing'
 report 'SPAWN_DROP_PRIVS PASS'
 if ! wait_content_flip "$1"; then dump_startup_diagnostics; fail 'CLIENT_CONTENT flip missing'; fi
 report 'FIXTURE_FIRST_BUFFER PASS'; report "FIRST_FRAME_DELTA ms=$(( frame_time - COMP_START ))"
}
stop_dispatcher_clean(){
 stop_daemon dispatcher TERM "$STOP_WAIT_S"
 wait_no_fixture || fail 'fixture remains after dispatcher stop'
}
teardown_launcher(){
 kill_daemon dispatcher; kill_daemon registry
 wait_no_fixture || fail 'fixture survived launcher teardown'
}
# The compositor keeps an error screen until clear_error, so every case first proves a cleared screen.
restore_launcher(){
 teardown_launcher; c_off=$(log_offset "$RUN_DIR/compositor.log")
 start_registry normal launcher-fixture; restart_dispatcher; expect_one_fixture
 wait_content_flip "$c_off" || fail "error screen not cleared before case=$1"
}
settled_offset(){ sleep .5; log_offset "$RUN_DIR/compositor.log"; }
# expect_launcher_failure CASE REASON OFFSET: the dispatcher was just restarted.
expect_launcher_failure(){
 wait_s=$REASON_WAIT_S; [ "$NO_START_OBSERVE_S" -le "$wait_s" ] || wait_s=$NO_START_OBSERVE_S
 deadline=$(( $(now_ms) + wait_s*1000 ))
 while [ "$(now_ms)" -lt "$deadline" ]; do
  [ -z "$(fixture_pids)" ] || fail "fixture started in no-fallback case=$1"
  if [ "$1" = manifest ]; then
   [ ! -e "$WITNESS_DIR/evil-ran" ] || fail "planted app ran case=$1"
   [ -z "$(plant_pids)" ] || fail "planted app process running case=$1"
  fi
  sleep .1
 done
 [ "$(count_in 'DISPATCHER_LAUNCHER_FAILED reason=' "$RUN_DIR/dispatcher.log")" = 1 ] && grep -qx "DISPATCHER_LAUNCHER_FAILED reason=$2" "$RUN_DIR/dispatcher.log" || fail "launcher failure reason mismatch case=$1"
 [ -n "$(after "$RUN_DIR/compositor.log" "$3" 'kind=ERROR_SCREEN' | head -n1)" ] || fail "error screen missing after case=$1"
 detail "NO_FALLBACK case=$1 reason=$2"
}
# no_fallback_case CASE MODE ID REASON: prove a cleared screen, then fail the launcher lookup.
no_fallback_case(){
 restore_launcher "$1"; teardown_launcher; off=$(settled_offset)
 start_registry "$2" "$3"; restart_dispatcher; expect_launcher_failure "$1" "$4" "$off"
}
check_backoff(){
 d1=0 d2=0 d3=0 d4=0 d5=0
 kill_fixture(){ fpid=$1; KILL_AT=$(now_ms); signal_process KILL "$fpid" || :; deadline=$((KILL_AT+REAP_AFTER_KILL_S*1000)); while { [ -n "$(proc_status "$fpid")" ] || is_zombie "$fpid"; } && [ "$(now_ms)" -lt "$deadline" ]; do sleep .05; done; { [ -z "$(proc_status "$fpid")" ] && ! is_zombie "$fpid"; } || fail 'fixture not reaped after kill'; }
 await_fixture(){ deadline=$(( $(now_ms)+12000 )); while [ "$(now_ms)" -lt "$deadline" ]; do [ -n "$(fixture_pids)" ] && { RESTART_AT=$(now_ms); return; }; sleep .05; done; fail 'fixture did not restart during backoff'; }
 check_delay(){ if [ "$2" -lt "$3" ]; then fail "backoff too fast $1=$2"; elif [ "$2" -gt "$4" ]; then fail "backoff too slow $1=$2"; fi; }
 fpid=$FIXTURE_PID; kill_fixture "$fpid"; await_fixture; d1=$((RESTART_AT-KILL_AT)); check_delay d1 "$d1" 200 1500
 fpid=$(fixture_pids); kill_fixture "$fpid"; await_fixture; d2=$((RESTART_AT-KILL_AT)); check_delay d2 "$d2" 950 2500
 sleep "$((FAST_FAILURE_S+1))"; [ -n "$(fixture_pids)" ] || fail 'fixture did not stay alive after slow failure'
 for n in 3 4 5; do fpid=$(fixture_pids); kill_fixture "$fpid"; await_fixture; d=$((RESTART_AT-KILL_AT)); check_delay "d$n" "$d" 4950 6500; eval "d$n=$d"; done
 off=$(log_offset "$RUN_DIR/compositor.log"); fpid=$(fixture_pids); kill_fixture "$fpid"; deadline=$(( $(now_ms)+CRASH_LOOP_OBSERVE_S*1000 )); while [ "$(now_ms)" -lt "$deadline" ]; do [ -z "$(fixture_pids)" ] || fail 'fixture restarted during crash loop'; sleep .05; done
 [ "$(lines_after "$RUN_DIR/compositor.log" "$off" | grep -Fc 'kind=ERROR_SCREEN')" -ge 1 ] || fail 'crash loop error screen missing'
 report "LAUNCHER_BACKOFF_TIMING ms=$d1,$d2,$d3,$d4,$d5"; report 'LAUNCHER_BACKOFF PASS'; report 'LAUNCHER_CRASH_LOOP_ERROR PASS'
}
wait_chord(){ note 'CHORD_PROMPT press ctrl+alt+shift+backspace on the board keyboard'; deadline=$(( $(now_ms)+CHORD_WAIT_S*1000 )); while [ ! -e "$RUN_ROOT/albox/stop" ] && [ "$(now_ms)" -lt "$deadline" ]; do sleep .1; done; [ -e "$RUN_ROOT/albox/stop" ] || fail 'chord timeout'; }
tty_evidence(){ detail "TTY_ACTIVE=$(cat /sys/class/tty/tty0/active 2>/dev/null || :)"; detail "GETTY_PIDS=$(pidof getty 2>/dev/null || :)"; }
confirm_tty(){ note "TTY_PROMPT confirm the tty1 login prompt is visible on HDMI: write y or n to $CONFIRM_FILE"; deadline=$(( $(now_ms)+CONFIRM_WAIT_S*1000 )); while [ ! -s "$CONFIRM_FILE" ] && [ "$(now_ms)" -lt "$deadline" ]; do sleep .5; done; [ -s "$CONFIRM_FILE" ] || { sleep .1; [ -s "$CONFIRM_FILE" ]; } || fail 'tty confirm timeout'; IFS= read -r answer < "$CONFIRM_FILE" || :; [ "$answer" = y ] || fail "tty not confirmed answer=$answer"; }
check_recovery(){ wait_chord; [ -e "$RUN_ROOT/albox/stop" ] || fail 'recovery stop flag missing'; deadline=$(( $(now_ms)+STOP_WAIT_S*1000 )); while is_alive "$compositor_PID" && [ "$(now_ms)" -lt "$deadline" ]; do sleep .1; done; is_alive "$compositor_PID" && fail 'compositor did not exit after chord'; rc=0; wait "$compositor_PID" 2>/dev/null || rc=$?; compositor_PID=; [ "$rc" = 0 ] || fail "compositor exited nonzero rc=$rc"; [ "$(grep -Fc "RECOVERY_STOP_FLAG_WRITTEN path=$RUN_ROOT/albox/stop" "$RUN_DIR/compositor.log")" = 1 ] || fail 'recovery stop flag missing or duplicated'; [ "$(grep -Fc "BOARD_SHUTDOWN" "$RUN_DIR/compositor.log")" = 1 ] || fail 'compositor shutdown log missing or duplicated'; [ "$(grep -Fc BOARD_DRM_TEARDOWN "$RUN_DIR/compositor.log")" = 1 ] || fail 'compositor drm teardown missing or duplicated'; report 'RECOVERY_STOP_FLAG PASS'; confirm_tty; tty_evidence; report 'RECOVERY_TTY PASS'; }
check_no_fallback(){
 no_fallback_case corrupt corrupt launcher-fixture registry_corrupt
 no_fallback_case unknown unknown launcher-fixture unknown_key
 no_fallback_case locked locked launcher-fixture registry_locked
 no_fallback_case not_in_catalog normal not-in-catalog unknown_launcher_id
 report 'NO_FALLBACK_ERROR PASS'
}
check_label_deny(){
 start_daemon probe_app as_app "ALBOX_COMPOSITOR_CONTROL=$CONTROL ALBOX_REGISTRY_SOCKET=$RUN_DIR/probe-registry.sock ALBOX_SPAWN_SOCKET=$RUN_DIR/probe-spawn.sock ALBOX_DISPATCHER_SOCKET=$RUN_DIR/probe-dispatcher.sock exec $BIN_DIR/albox-dispatcher"
 sleep "$PROBE_S"; kill_daemon probe_app
 [ "$(count_in 'dispatcher control connect failed:' "$RUN_DIR/probe_app.log")" -ge 1 ] || fail 'foreign dispatcher probe was not denied'
 stop_dispatcher_clean; off=$(settled_offset)
 start_daemon probe_root as_root env "ALBOX_COMPOSITOR_CONTROL=$CONTROL" "ALBOX_REGISTRY_SOCKET=$RUN_DIR/probe-absent.sock" ALBOX_REGISTRY_BUDGET_MS=1000 "ALBOX_SPAWN_SOCKET=$RUN_DIR/probe-spawn.sock" "ALBOX_DISPATCHER_SOCKET=$RUN_DIR/probe-dispatcher.sock" "$BIN_DIR/albox-dispatcher"
 sleep "$ROOT_PROBE_S"
 is_alive "$probe_root_PID" || fail 'root dispatcher probe exited early'
 kill_daemon probe_root
 [ "$(count_in DISPATCHER_LAUNCHER_FAILED "$RUN_DIR/probe_root.log")" = 0 ] && [ -z "$(after "$RUN_DIR/compositor.log" "$off" 'kind=ERROR_SCREEN' | head -n1)" ] || fail 'root dispatcher probe was accepted'
 restart_dispatcher; expect_one_fixture
 report 'MANAGED_LABEL_DENY PASS'
}
check_spawn_kill_on_disconnect(){
 fpid=$FIXTURE_PID; kill_daemon dispatcher
 deadline=$(( $(now_ms) + REAP_WAIT_S*1000 )); while [ -n "$(proc_status "$fpid")" ] && [ "$(now_ms)" -lt "$deadline" ]; do sleep .1; done
 ! is_alive "$fpid" || fail 'fixture survived dispatcher disconnect'
 ! is_zombie "$fpid" || fail 'fixture left as zombie'
 { is_alive "$spawn_PID" && is_alive "$compositor_PID"; } || fail 'spawn or compositor died after dispatcher disconnect'
 report 'SPAWN_KILL_ON_DISCONNECT PASS'; report 'APP_REAP PASS'
 restart_dispatcher; expect_one_fixture
}
# plant_one ROOT: create ROOT/evil with a manifest and a run script, recording every created directory.
plant_one(){
 parent=$1; missing=
 while [ ! -d "$parent" ]; do missing="$parent $missing"; parent=${parent%/*}; [ -n "$parent" ] || parent=/; done
 for m in $missing "$1/evil"; do mkdir "$m" || fail "plant path already exists: $m"; PLANTED="$PLANTED $m"; done
 sed -e 's|^id = ".*"$|id = "evil"|' -e "s|^command = \".*\"\$|command = \"$1/evil/run\"|" "$FIXTURE_DIR/app.toml" > "$1/evil/app.toml"
 [ "$(grep -cxF 'id = "evil"' "$1/evil/app.toml")" = 1 ] && [ "$(grep -cxF "command = \"$1/evil/run\"" "$1/evil/app.toml")" = 1 ] && ! grep -q '^id = "launcher-fixture"' "$1/evil/app.toml" || fail 'manifest template did not rewrite id and command'
 while IFS= read -r l; do detail "manifest $1: $l"; done < "$1/evil/app.toml"
 printf '#!/bin/sh\n: > %s/evil-ran\n' "$WITNESS_DIR" > "$1/evil/run"; chmod 0755 "$1/evil/run"
}
# plant_root_key ROOT: identify the nearest existing directory plus the remaining path.
# stat follows symlinks and reports the same device/inode for bind-mounted aliases.
plant_root_key(){
 root=$1 parent=$1
 while [ ! -d "$parent" ]; do parent=${parent%/*}; [ -n "$parent" ] || parent=/; done
 id=$(stat -Lc '%d:%i' "$parent" 2>/dev/null) || id=$parent
 rel=${root#"$parent"}; rel=${rel#/}
 [ -n "$rel" ] && printf '%s:%s\n' "$id" "$rel" || printf '%s\n' "$id"
}
# remove_plants: delete only what plant_one made, deepest first; never rm -rf. Sets LEFT.
remove_plants(){
 rc=0
 rev=; for p in $PLANTED; do case $p in */evil) rm -f "$p/app.toml" "$p/run" ;; esac; rev="$p $rev"; done
 for p in $rev; do [ ! -e "$p" ] || rmdir "$p" 2>/dev/null || :; [ ! -e "$p" ] || { LEFT=$p; rc=1; }; done
 [ "$rc" = 0 ] && PLANTED=
 return "$rc"
}
check_manifest_only(){
 mkdir "$WITNESS_DIR"; chmod 1733 "$WITNESS_DIR"
 seen=" "
 for r in $PLANT_ROOTS; do
  key=$(plant_root_key "$r")
  case "$seen" in *" $key "*) detail "plant_skip alias=$r key=$key"; continue ;; esac
  seen="$seen$key "
  plant_one "$r"
 done
 restore_launcher manifest; teardown_launcher; off=$(settled_offset)
 start_registry normal evil; restart_dispatcher; expect_launcher_failure manifest unknown_launcher_id "$off"
 remove_plants || fail "plant path left: $LEFT"
 report 'MANIFEST_ONLY PASS'
}
restore_normal(){ restore_launcher restore; }
check_clean_stop(){
 stop_dispatcher_clean
 stop_daemon spawn TERM "$STOP_WAIT_S"; [ ! -e "$SPAWN" ] || fail 'spawn socket left after stop'
 kill_daemon registry; kill_daemon seatd; note 'CLEAN_STOP PASS'
}
cleanup(){
 status=$?; trap - EXIT INT TERM
 for n in probe_app probe_root dispatcher registry compositor spawn seatd; do kill_daemon "$n"; done
 if [ "$STACK_STARTED" = 1 ]; then for p in $(fixture_pids) $(plant_pids); do kill_daemon "$p"; done; fi
 remove_plants || :
 if [ "$RUNTIME_CREATED" = 1 ]; then rm -rf "$RUN_ROOT/albox" "$RUN_ROOT/albox-compositor" "$RUN_ROOT/albox-dispatcher" "$RUN_ROOT/albox-spawn"; fi
 if [ "$RUN_DIR_CREATED" = 1 ]; then rm -rf "$RUN_DIR"; fi
 rm -f "$FIXTURE_ERR_LOG"
 if [ "$SEATD_STOCK_WAS_RUNNING" = 1 ]; then note 'cleanup: restoring stock seatd'; stock_seatd start >/dev/null 2>&1 || :; fi
 exit "$status"
}
run_phases(){
 check_build; rm -f "$FIXTURE_ERR_LOG"; mkdir "$RUN_DIR" || fail 'cannot create run directory'; RUN_DIR_CREATED=1; chmod 0711 "$RUN_DIR"; : > "$DETAILS"
 preflight; setup_runtime; start_stack; check_uids; check_sockets; check_public_socket_off; check_fixture_up "$CONTENT_START_OFFSET"
 check_label_deny; check_spawn_kill_on_disconnect; check_backoff; check_no_fallback; check_manifest_only; restore_normal; check_recovery; check_clean_stop
 note "GRAPHICS_SMOKE_OK build=$EXPECTED_BUILD"; exit 0
}
if [ "${SMOKE_SOURCE_ONLY:-}" = 1 ]; then return 0; fi
trap cleanup EXIT INT TERM
run_phases
