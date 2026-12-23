#!/bin/sh
# Board-only session runtime proof. Stream over SSH; never install this file.
set -u
COMPOSITOR_PIN=2b15a916b50d121aacba2108d6f0e74205eccac2
DISPATCHER_PIN=20b74315dd9c0f077e3cbb7ed0354da5cb09b89e
# Dispatcher backoff and crash-loop behavior remains unchanged from 4854d8a.
FAST_FAILURE_S=${FAST_FAILURE_S:-10}
PROBE_S=${PROBE_S:-12} ROOT_PROBE_S=${ROOT_PROBE_S:-12}
CRASH_LOOP_OBSERVE_S=${CRASH_LOOP_OBSERVE_S:-8} NO_START_OBSERVE_S=${NO_START_OBSERVE_S:-5}
FIXTURE_UP_S=${FIXTURE_UP_S:-35} REASON_WAIT_S=${REASON_WAIT_S:-10}
REAP_WAIT_S=${REAP_WAIT_S:-3} REAP_AFTER_KILL_S=${REAP_AFTER_KILL_S:-1}
CHORD_WAIT_S=${CHORD_WAIT_S:-120} CONFIRM_WAIT_S=${CONFIRM_WAIT_S:-120}
STOP_WAIT_S=${STOP_WAIT_S:-5} INPUT_WAIT_S=${INPUT_WAIT_S:-20} UINPUT_READY_WAIT_S=${UINPUT_READY_WAIT_S:-8}
PROBE_CALL_S=${PROBE_CALL_S:-5} ACTIVATE_WAIT_S=${ACTIVATE_WAIT_S:-$FIXTURE_UP_S}
RUN_ROOT=${RUN_ROOT:-/run} BIN_DIR=${BIN_DIR:-/usr/bin} ETC_DIR=${ETC_DIR:-/etc}
LAUNCHER_ID=com.albox.app.launcher ALPHA_ID=com.albox.app.alpha-test SECOND_ID=com.albox.app.second-test
LAUNCHER_PATH=${LAUNCHER_PATH:-/usr/apps/$LAUNCHER_ID/albox-launcher}
FIXTURE_PATH=${FIXTURE_PATH:-$LAUNCHER_PATH}
ALPHA_PATH=${ALPHA_PATH:-/usr/apps/$ALPHA_ID/alpha-test}
SECOND_PATH=${SECOND_PATH:-/usr/apps/$SECOND_ID/second-test}
APPS_ROOT=${APPS_ROOT:-/usr/apps}
FIXTURE_DIR=${FIXTURE_DIR:-$APPS_ROOT/$ALPHA_ID}
WRAPPER_PATH=${WRAPPER_PATH:-$APPS_ROOT/$LAUNCHER_ID/launcher-smoke-wrapper}
PROBE_PATH=${PROBE_PATH:-$APPS_ROOT/$LAUNCHER_ID/launcher-smoke-probe}
INPUT_PATH=${INPUT_PATH:-$APPS_ROOT/$LAUNCHER_ID/launcher-smoke-input}
PLANT_ROOTS=${PLANT_ROOTS:-"/mnt/data/apps /opt/apps"}
RUN_TAG=${RUN_TAG:-graphics-smoke-$$} RUN_DIR=${RUN_DIR:-$RUN_ROOT/$RUN_TAG} DETAILS=${DETAILS:-$RUN_DIR/details}
LAUNCHER_LOG=${LAUNCHER_LOG:-$RUN_DIR/launcher.log} SCRATCH_TABLE=${SCRATCH_TABLE:-$RUN_DIR/spawn.table}
INPUT_RIGHT_FILE=$RUN_DIR/input-right INPUT_ENTER_FILE=$RUN_DIR/input-enter
INPUT_CMD_DIR=$RUN_DIR/input-cmd
CONFIRM_FILE=${CONFIRM_FILE:-$RUN_DIR/tty-confirm}
CONTROL=$RUN_ROOT/albox-compositor/control.sock BROKER=$RUN_ROOT/albox/ipc-broker.sock
SPAWN=$RUN_ROOT/albox-spawn/spawn.sock
WITNESS_DIR=$RUN_DIR/witness FIXTURE_PID= probe_PID= input_PID= UINPUT_DEV= LEFT=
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
regular_file(){ [ -f "$1" ] && [ ! -L "$1" ]; }
file_mode(){ stat -c %a "$1"; }
exe_of(){ readlink "/proc/$1/exe" 2>/dev/null || :; }
fd3_target(){ readlink "/proc/$1/fd/3" 2>/dev/null || :; }
now_ms(){ awk '{printf "%.0f\n",$1*1000}' /proc/uptime; }
# Helpers built only on the seams and external commands.
user_id(){ id -u; }
is_alive(){ st=$(proc_status "$1") || return 1; [ -n "$st" ] && ! printf '%s\n' "$st" | grep -q '^State:[[:space:]]*Z'; }
signal_process(){ as_root kill "-$1" "$2" 2>/dev/null; }
stock_seatd(){ "$ETC_DIR/init.d/seatd" "$1"; }
count_in(){ if [ -f "$2" ]; then grep -c "$1" "$2" || :; else echo 0; fi; }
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
check_app_bundle(){
 id=$1 exe=$2 dir=$3 need_icon=${4:-1}
 regular_file "$exe" && [ -x "$exe" ] || fail "$id executable missing or not a regular file"
 [ "$(file_mode "$exe")" = 755 ] || fail "$id executable mode mismatch"
 regular_file "$dir/app.toml" && [ -r "$dir/app.toml" ] || fail "$id manifest missing"
 grep -qxF "id = \"$id\"" "$dir/app.toml" || fail "$id manifest id mismatch"
 grep -qxF "command = \"$exe\"" "$dir/app.toml" || fail "$id manifest command mismatch"
 if [ "$need_icon" = 1 ]; then [ -f "$dir/icon.svg" ] || fail "$id icon missing"; fi
}
etc_albox_clean(){
 ea_dir=$ETC_DIR/albox
 [ -e "$ea_dir" ] || [ -L "$ea_dir" ] || return 0
 [ -d "$ea_dir" ] && [ ! -L "$ea_dir" ] && [ -f "$ea_dir/debug-capable" ] && [ ! -L "$ea_dir/debug-capable" ] && [ "$(ls -A "$ea_dir")" = debug-capable ]
}
preflight(){
 [ "$(user_id)" = 0 ] || fail 'run as root'
 for p in albox-compositor albox-dispatcher albox-launcher albox-launcher-smoke-apps albox-launcher-smoke-tools albox-session-init albox-registry albox-ipc-broker seatd; do
  opkg status "$p" 2>/dev/null | grep -q '^Status: install ok installed$' || fail "package not installed: $p"
 done
 [ -x "$BIN_DIR/albox-compositor" ] && [ -x "$BIN_DIR/albox-dispatcher" ] && [ -x "$BIN_DIR/albox-registry" ] && [ -x "$BIN_DIR/albox-ipc-broker" ] && [ -x "$BIN_DIR/alboxregctl" ] && [ -x "$BIN_DIR/fcntl-lock" ] || fail 'missing compositor, dispatcher, registry, broker, cli, or lock helper'
 [ -x "$WRAPPER_PATH" ] && [ -x "$PROBE_PATH" ] && [ -x "$INPUT_PATH" ] || fail 'smoke helper executable missing'
 [ -r "$ETC_DIR/albox-preference/system.toml" ] && [ -r "$ETC_DIR/albox-preference/compositor.toml" ] && [ ! -e "$ETC_DIR/albox-preference/ui.toml" ] && [ ! -e "$ETC_DIR/albox-preference/session.toml" ] || fail 'preference declarations missing'
 grep -qxF 'default = "com.albox.app.launcher"' "$ETC_DIR/albox-preference/system.toml" || fail 'system launcher preference mismatch'
 check_app_bundle "$ALPHA_ID" "$ALPHA_PATH" "$APPS_ROOT/$ALPHA_ID"
 check_app_bundle "$SECOND_ID" "$SECOND_PATH" "$APPS_ROOT/$SECOND_ID"
 check_app_bundle "$LAUNCHER_ID" "$LAUNCHER_PATH" "$APPS_ROOT/$LAUNCHER_ID" 0
 for identity in com.albox.system.dispatcher com.albox.system.registry com.albox.system.alboxregctl; do [ -r "$ETC_DIR/albox-ipc-broker/identity.d/$identity.toml" ] || fail "identity missing: $identity"; done
 etc_albox_clean || fail 'legacy /etc/albox exists'
 check_version
 [ "$(user_uid albox)" = 1500 ] && [ "$(user_uid albox-sys)" = 1501 ] || fail 'session user uid mismatch'
 table=$ETC_DIR/albox-dispatch/spawn.table
 [ "$(grep -cxF "$(printf '%s\t%s' "$LAUNCHER_ID" "$LAUNCHER_PATH")" "$table")" = 1 ] || fail 'spawn.table launcher entry missing'
 [ "$(grep -cxF "$(printf '%s\t%s' "$ALPHA_ID" "$ALPHA_PATH")" "$table")" = 1 ] || fail 'spawn.table alpha entry missing'
 [ "$(grep -cxF "$(printf '%s\t%s' "$SECOND_ID" "$SECOND_PATH")" "$table")" = 1 ] || fail 'spawn.table second entry missing'
 ! grep -qF "$WRAPPER_PATH" "$table" || fail 'smoke observer in production spawn.table'
 [ -r "$ETC_DIR/albox-compositor/compositor-session.toml" ] || fail 'session compositor config missing'
 grep -q albox-supervise "$ETC_DIR/inittab" 2>/dev/null && fail 'session supervisor is enabled; refuse to race init'
 [ -z "$(fixture_pids)" ] || fail 'launcher already running'
 [ -z "$(app_pids "$SECOND_PATH")" ] || fail 'second test app already running'
 for p in albox-supervise albox-compositor albox-dispatcher albox-ipc-broker albox-registry albox-spawn simple-graphics-controller; do pidof "$p" >/dev/null 2>&1 && fail "already running: $p"; done
 for p in albox albox-compositor albox-dispatcher albox-spawn; do [ ! -e "$RUN_ROOT/$p" ] || fail "runtime path already exists: $RUN_ROOT/$p"; done
 for root in $PLANT_ROOTS; do
  [ ! -e "$root/evil" ] || fail "plant path already exists: $root/evil"
  parent=$root; while [ ! -d "$parent" ]; do parent=${parent%/*}; [ -n "$parent" ] || parent=/; done
  [ -w "$parent" ] || fail "plant ancestor is not writable: $parent"
 done
 if pidof seatd >/dev/null 2>&1; then SEATD_STOCK_WAS_RUNNING=1; fi
 note PACKAGES_OK; note PREFLIGHT_OK
}
setup_runtime(){
 RUNTIME_CREATED=1
 mkdir -p "$RUN_ROOT/albox" "$RUN_ROOT/albox-compositor" "$RUN_ROOT/albox-dispatcher" "$RUN_ROOT/albox-spawn"
 chown albox-sys:albox-sys "$RUN_ROOT/albox" "$RUN_ROOT/albox-compositor" "$RUN_ROOT/albox-dispatcher"
 chmod 0751 "$RUN_ROOT/albox"; chmod 0750 "$RUN_ROOT/albox-compositor" "$RUN_ROOT/albox-dispatcher"
 chown root:root "$RUN_ROOT/albox-spawn"; chmod 0755 "$RUN_ROOT/albox-spawn"
 XDG=$RUN_DIR/xdg; mkdir "$XDG"; chown albox-sys:albox-sys "$XDG"; chmod 0700 "$XDG"
 awk -F '\t' -v id="$LAUNCHER_ID" -v exe="$LAUNCHER_PATH" -v wrapper="$WRAPPER_PATH" -v owned_log="$LAUNCHER_LOG" '
  $1 == id && NF == 2 && $2 == exe { print id "\t" wrapper "\t" owned_log; seen++; next }
  { print }
  END { if (seen != 1) exit 1 }' "$ETC_DIR/albox-dispatch/spawn.table" > "$SCRATCH_TABLE" || fail 'scratch spawn table rewrite failed'
 chown root:root "$SCRATCH_TABLE"; chmod 0600 "$SCRATCH_TABLE"
 : > "$LAUNCHER_LOG"; chown albox:albox "$LAUNCHER_LOG"; chmod 0600 "$LAUNCHER_LOG"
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
 start_broker
  start_daemon spawn as_root "$BIN_DIR/albox-spawn" --socket "$SPAWN" --table "$SCRATCH_TABLE" --client-uid 1501
 make_db_dir "$RUN_DIR/reg-state/db"
 start_registry "$ETC_DIR/albox-preference" "$RUN_DIR/reg-state/db/registry.db"; wait_registry
 if uinput_present; then start_uinput_helper; fi
 CONTENT_START_OFFSET=$(log_offset "$RUN_DIR/compositor.log")
 start_daemon compositor as_sys "ALBOX_COMPOSITOR_CONFIG=$ETC_DIR/albox-compositor/compositor-session.toml LIBSEAT_BACKEND=seatd XDG_RUNTIME_DIR=$XDG exec $BIN_DIR/albox-compositor"
 COMP_START=$(now_ms)
 start_dispatcher
 # A daemon binds its socket after it has dropped privileges, so waiting here makes the uid and socket checks race-free.
 for s in "$BROKER" "$SPAWN" "$CONTROL"; do
  deadline=$(( $(now_ms) + FIXTURE_UP_S*1000 )); while [ ! -S "$s" ] && [ "$(now_ms)" -lt "$deadline" ]; do sleep .1; done
  [ -S "$s" ] || fail "socket missing: $s"
 done
}
# make_db_dir DIR: private writable registry state owned by albox-sys.
make_db_dir(){
 parent=${1%/*}
 if [ ! -d "$parent" ]; then mkdir -p "$parent"; chmod 0711 "$parent"; fi
 mkdir -p "$1"; chown albox-sys:albox-sys "$1"; chmod 0700 "$1"
}
# start_registry DECL_DIR DB_PATH: use the image's real registry service.
start_broker(){ rm -f "$BROKER"; start_daemon broker as_sys "exec $BIN_DIR/albox-ipc-broker --socket $BROKER --identity-dir $ETC_DIR/albox-ipc-broker/identity.d"; wait_socket "$BROKER"; [ "$(sock_stat "$BROKER")" = "albox-sys:albox-sys 666" ] || fail "broker socket owner or mode mismatch"; }
wait_socket(){ deadline=$(( $(now_ms)+FIXTURE_UP_S*1000 )); while [ ! -S "$1" ] && [ "$(now_ms)" -lt "$deadline" ]; do sleep .1; done; [ -S "$1" ] || fail "socket missing: $1"; }
start_registry(){ decl=${1:-$ETC_DIR/albox-preference}; db=${2:-$RUN_DIR/reg-state/db/registry.db}; start_daemon registry as_sys "exec $BIN_DIR/albox-registry serve --decl-dir $decl --db $db --bus $BROKER"; }
restart_dispatcher(){ start_dispatcher; }
start_dispatcher(){ start_daemon dispatcher as_sys "ALBOX_COMPOSITOR_CONTROL=$CONTROL ALBOX_SPAWN_SOCKET=$SPAWN exec $BIN_DIR/albox-dispatcher --bus $BROKER"; }
check_uids(){
 for spec in "seatd:$seatd_PID:0" "spawn:$spawn_PID:0" "compositor:$compositor_PID:1501" "dispatcher:$dispatcher_PID:1501" "registry:$registry_PID:1501" "broker:$broker_PID:1501"; do
  name=${spec%%:*}; rest=${spec#*:}; pid=${rest%%:*}; uid=${rest##*:}; got=$(proc_status "$pid" | awk '/^Uid:/ {print $2}')
  [ "$got" = "$uid" ] || fail "uid mismatch $name=$got"
 done
 note 'BOARD_UID_TABLE seatd=0 spawn=0 compositor=1501 dispatcher=1501 registry=1501 broker=1501'; note MANAGED_UIDS_OK
}
check_sockets(){
 [ "$(sock_stat "$CONTROL")" = 'albox-sys:albox-sys 600' ] || fail 'control socket owner or mode mismatch'
 [ "$(sock_stat "$SPAWN")" = 'albox-sys:root 600' ] || fail 'spawn socket owner or mode mismatch'
 [ "$(sock_stat "$RUN_ROOT/albox-compositor")" = 'albox-sys:albox-sys 750' ] || fail 'control directory owner or mode mismatch'
 [ "$(sock_stat "$RUN_ROOT/albox-spawn")" = 'root:root 755' ] || fail 'spawn directory owner or mode mismatch'
 [ "$(sock_stat "$BROKER")" = "albox-sys:albox-sys 666" ] || fail "broker socket owner or mode mismatch"
 [ ! -e "$RUN_ROOT/albox/registry.sock" ] && [ ! -e "$RUN_ROOT/albox/dispatcher.sock" ] || fail "obsolete service socket present"
 report 'BROKER_UP PASS'; note SOCKETS_OK
}
check_public_socket_off(){
 [ "$(count_in 'MANAGED_MODE public_socket=off epoch=' "$RUN_DIR/compositor.log")" = 1 ] || fail 'session mode marker missing or duplicated'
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
launcher_pid_list(){ scan_argv0 fixture; }
fixture_pids(){ launcher_pid_list "$FIXTURE_PATH"; }
app_pid_list(){
 for d in /proc/[0-9]*; do
  a=; read -r a < "$d/cmdline" 2>/dev/null || :
  case $a in "$1"*) ;; *) continue ;; esac
  [ "$(tr '\000' '\n' < "$d/cmdline" 2>/dev/null | head -n 1)" = "$1" ] || continue
  p=${d##*/}; is_zombie "$p" || printf '%s\n' "$p"
 done
}
app_pids(){ app_pid_list "$1"; }
plant_pids(){ scan_argv0 plant; }
wait_fixture(){ deadline=$(( $(now_ms) + ${1:-$FIXTURE_UP_S}*1000 )); while [ "$(now_ms)" -lt "$deadline" ]; do p=$(fixture_pids); [ -n "$p" ] && { printf '%s\n' "$p"; return 0; }; sleep .1; done; return 1; }
wait_no_fixture(){ deadline=$(( $(now_ms) + REAP_WAIT_S*1000 )); while [ -n "$(fixture_pids)" ] && [ "$(now_ms)" -lt "$deadline" ]; do sleep .1; done; [ -z "$(fixture_pids)" ]; }
expect_one_fixture(){
 p=$(wait_fixture) || { dump_startup_diagnostics; fail 'launcher did not start'; }; [ "$(printf '%s\n' "$p" | wc -l)" -eq 1 ] || fail 'launcher count is not one'
 FIXTURE_PID=$p
}
# wait_content_flip OFFSET: sets frame_time; non-zero when no CLIENT_CONTENT flip follows OFFSET.
wait_content_flip(){
 line=; frame_time=; deadline=$(( $(now_ms) + FIXTURE_UP_S*1000 ))
 while [ "$(now_ms)" -lt "$deadline" ]; do line=$(after "$RUN_DIR/compositor.log" "$1" 'kind=CLIENT_CONTENT' | head -n1); [ -n "$line" ] && { frame_time=$(now_ms); return 0; }; sleep .05; done
 return 1
}
dump_startup_diagnostics(){
 if [ -s "$LAUNCHER_LOG" ]; then while IFS= read -r line || [ -n "$line" ]; do note "DIAG launcher.log: $line"; done < "$LAUNCHER_LOG"; fi
 for name in compositor dispatcher spawn registry broker; do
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
 st=$(proc_status "$FIXTURE_PID"); printf '%s\n' "$st" | grep -q '^Uid:[[:space:]]*1500[[:space:]]*1500[[:space:]]*1500[[:space:]]*1500$' || fail 'launcher uid mismatch'
 printf '%s\n' "$st" | grep -q '^Gid:[[:space:]]*1500[[:space:]]*1500[[:space:]]*1500[[:space:]]*1500$' || fail 'launcher gid mismatch'
 printf '%s\n' "$st" | grep -q '^Groups:[[:space:]]*$' || fail 'launcher supplementary groups not empty'
 printf '%s\n' "$st" | grep -q '^NoNewPrivs:[[:space:]]*1$' || fail 'launcher NoNewPrivs missing'
 [ "$(exe_of "$FIXTURE_PID")" = "$LAUNCHER_PATH" ] || fail 'launcher /proc exe mismatch'
 case "$(fd3_target "$FIXTURE_PID")" in socket:*) ;; *) fail 'launcher Wayland fd 3 missing' ;; esac
 [ "$(sock_stat "$LAUNCHER_LOG")" = 'albox:albox 600' ] || fail 'launcher log owner or mode mismatch'
 report 'SPAWN_DROP_PRIVS PASS'
 if ! wait_content_flip "$1"; then dump_startup_diagnostics; fail 'CLIENT_CONTENT flip missing'; fi
 report 'LAUNCHER_START PASS'; report 'LAUNCHER_FIRST_BUFFER PASS'; report "FIRST_FRAME_DELTA ms=$(( frame_time - COMP_START ))"
}
wait_app_pid(){ deadline=$(( $(now_ms) + ${2:-$FIXTURE_UP_S}*1000 )); while [ "$(now_ms)" -lt "$deadline" ]; do p=$(app_pids "$1"); [ -n "$p" ] && { printf '%s\n' "$p"; return 0; }; sleep .1; done; return 1; }
wait_no_app(){ deadline=$(( $(now_ms) + REAP_WAIT_S*1000 )); while [ -n "$(app_pids "$1")" ] && [ "$(now_ms)" -lt "$deadline" ]; do sleep .1; done; [ -z "$(app_pids "$1")" ]; }
run_probe_bounded(){
 out=$1 err=$2 end_ms=$3; shift 3
 "$@" > "$out" 2> "$err" &
 probe_PID=$!
 while is_alive "$probe_PID"; do
  if [ "$(now_ms)" -ge "$end_ms" ]; then
   signal_process KILL "$probe_PID" || :
   wait "$probe_PID" 2>/dev/null || :
   probe_PID=
   return 124
  fi
  sleep .1
 done
 rc=0; wait "$probe_PID" 2>/dev/null || rc=$?; probe_PID=
 return "$rc"
}
probe_dispatcher(){
 out=$1; shift
 end_ms=$(( $(now_ms) + PROBE_CALL_S*1000 ))
 rc=0; run_probe_bounded "$out" "$RUN_DIR/probe-err" "$end_ms" "$PROBE_PATH" "$@" || rc=$?
 if [ "$rc" = 124 ]; then dump_input_diagnostics; fail "dispatcher probe timed out: $*"; fi
 [ "$rc" = 0 ] || { dump_input_diagnostics; fail "dispatcher probe failed: $*"; }
}
dump_input_diagnostics(){
 if [ -f "$RUN_DIR/input.log" ]; then
  if [ -s "$RUN_DIR/input.log" ]; then
   tail -n 40 "$RUN_DIR/input.log" | while IFS= read -r line || [ -n "$line" ]; do note "DIAG input.log: $line"; done
  else
   note 'DIAG input.log: <empty>'
  fi
 else
  note 'DIAG input.log: <missing>'
 fi
 if [ -s "$RUN_DIR/input.err" ]; then
  tail -n 40 "$RUN_DIR/input.err" | while IFS= read -r line || [ -n "$line" ]; do note "DIAG input.err: $line"; done
 fi
 if [ -s "$LAUNCHER_LOG" ]; then
  head -n 10 "$LAUNCHER_LOG" | while IFS= read -r line || [ -n "$line" ]; do note "DIAG launcher.log head: $line"; done
 fi
 if [ -f "$LAUNCHER_LOG" ]; then
  out=$(lines_after "$LAUNCHER_LOG" "${launcher_off:-0}" | tail -n 40)
  if [ -n "$out" ]; then
   printf '%s\n' "$out" | while IFS= read -r line || [ -n "$line" ]; do note "DIAG launcher.log: $line"; done
  else
   note 'DIAG launcher.log: <empty>'
  fi
 else
  note 'DIAG launcher.log: <missing>'
 fi
 if [ -f "$RUN_DIR/compositor.log" ]; then
  c_printed=0
  out=$(grep 'BOARD_INPUT_DEVICE_' "$RUN_DIR/compositor.log" 2>/dev/null | tail -n 20 || :)
  if [ -n "$out" ]; then
   c_printed=1
   printf '%s\n' "$out" | while IFS= read -r line || [ -n "$line" ]; do note "DIAG compositor.log device: $line"; done
  fi
  out=$(lines_after "$RUN_DIR/compositor.log" "${compositor_off:-0}" | grep -E 'BOARD_INPUT_|CONTROL_APP_|ERROR_SCREEN|CLIENT_CONTENT' | tail -n 40 || :)
  if [ -n "$out" ]; then
   c_printed=1
   printf '%s\n' "$out" | while IFS= read -r line || [ -n "$line" ]; do note "DIAG compositor.log events: $line"; done
  fi
  [ "$c_printed" = 1 ] || note 'DIAG compositor.log: <empty>'
 else
  note 'DIAG compositor.log: <missing>'
 fi
 if [ -f "$RUN_DIR/dispatcher.log" ]; then
  out=$(lines_after "$RUN_DIR/dispatcher.log" "${dispatcher_off:-0}" | tail -n 40)
  if [ -n "$out" ]; then
   printf '%s\n' "$out" | while IFS= read -r line || [ -n "$line" ]; do note "DIAG dispatcher.log: $line"; done
  else
   note 'DIAG dispatcher.log: <empty>'
  fi
 else
  note 'DIAG dispatcher.log: <missing>'
 fi
 if [ -s "$RUN_DIR/activate-err" ]; then
  tail -n 10 "$RUN_DIR/activate-err" | while IFS= read -r line || [ -n "$line" ]; do note "DIAG activate-err: $line"; done
 fi
 if [ -s "$RUN_DIR/activate-reply" ]; then
  tail -n 10 "$RUN_DIR/activate-reply" | while IFS= read -r line || [ -n "$line" ]; do note "DIAG activate-reply: $line"; done
 fi
}
wait_line_after(){ deadline=$(( $(now_ms) + ${4:-$FIXTURE_UP_S}*1000 )); while [ "$(now_ms)" -lt "$deadline" ]; do line=$(after "$1" "$2" "$3" | head -n1); [ -n "$line" ] && { printf '%s\n' "$line"; return 0; }; sleep .1; done; return 1; }
uinput_present(){ [ -c /dev/uinput ]; }
start_uinput_helper(){
 mkdir -m 0700 "$INPUT_CMD_DIR" || { dump_input_diagnostics; fail 'uinput helper failed: cannot create command dir'; }
 "$INPUT_PATH" --hold "$INPUT_CMD_DIR" </dev/null >"$RUN_DIR/input.log" 2>"$RUN_DIR/input.err" &
 input_PID=$!
 deadline=$(( $(now_ms) + UINPUT_READY_WAIT_S*1000 ))
 while :; do
  line=$(grep -E '^READY dev=(event[0-9]+) minor=([0-9]+)$' "$RUN_DIR/input.log" 2>/dev/null | head -n1 || :)
  if [ -n "$line" ]; then
   UINPUT_DEV=$(printf '%s\n' "$line" | sed -n 's/^READY dev=\(event[0-9][0-9]*\) minor=[0-9][0-9]*$/\1/p')
   note "$line"
   return 0
  fi
  if ! is_alive "$input_PID"; then
   kill_daemon input
   dump_input_diagnostics
   fail 'uinput helper failed: exited before READY'
  fi
  if [ "$(now_ms)" -ge "$deadline" ]; then
   kill_daemon input
   dump_input_diagnostics
   fail 'uinput helper failed: timed out waiting for READY'
  fi
  sleep .05
 done
}
send_uinput_step(){
 step=$1
 : > "$INPUT_CMD_DIR/.tmp.$$" && mv "$INPUT_CMD_DIR/.tmp.$$" "$INPUT_CMD_DIR/$step" || { dump_input_diagnostics; fail "uinput helper failed: cannot write $step"; }
}
stop_uinput_helper(){
 [ -n "${input_PID:-}" ] || return 0
 send_uinput_step 3-quit
 wait_until_gone "$input_PID" "$STOP_WAIT_S"
 if is_alive "$input_PID"; then
  kill_daemon input
  dump_input_diagnostics
  fail 'uinput helper did not stop cleanly'
 fi
 rc=0; wait "$input_PID" 2>/dev/null || rc=$?; input_PID=
 [ "$rc" = 0 ] || { dump_input_diagnostics; fail "uinput helper exited nonzero rc=$rc"; }
}
send_board_input(){
 if uinput_present; then
  out=$("$INPUT_PATH" 2>&1) || fail "uinput helper failed: $out"
  printf '%s\n' "$out" | grep -qxF 'BOARD_INPUT_KEY key=RIGHT source=uinput' || fail 'uinput RIGHT event missing'
  printf '%s\n' "$out" | grep -qxF 'BOARD_INPUT_KEY key=ENTER source=uinput' || fail 'uinput ENTER event missing'
  printf '%s\n' "$out" >> "$RUN_DIR/input.log"
 else
  note 'BOARD_INPUT_PROMPT /dev/uinput missing: press RIGHT then ENTER and confirm each key'
  deadline=$(( $(now_ms) + INPUT_WAIT_S*1000 ))
  while [ ! -e "$INPUT_RIGHT_FILE" ] || [ ! -e "$INPUT_ENTER_FILE" ]; do
   [ "$(now_ms)" -lt "$deadline" ] || fail 'physical key input timeout'
   sleep .1
  done
  note 'BOARD_INPUT_KEY key=RIGHT source=physical'; note 'BOARD_INPUT_KEY key=ENTER source=physical'
 fi
}
check_dispatcher_tiles_and_launch(){
 launcher_off=$(log_offset "$LAUNCHER_LOG") dispatcher_off=$(log_offset "$RUN_DIR/dispatcher.log") compositor_off=$(log_offset "$RUN_DIR/compositor.log")
 probe_dispatcher "$RUN_DIR/dispatcher-list" list
 ids=$(grep -o '"id":"[^"]*"' "$RUN_DIR/dispatcher-list" | cut -d'"' -f4 | LC_ALL=C sort | tr '\n' ' ')
 expected=$(printf '%s\n' "$LAUNCHER_ID" "$ALPHA_ID" "$SECOND_ID" | LC_ALL=C sort | tr '\n' ' ')
 [ "$ids" = "$expected" ] || fail "dispatcher list ids mismatch: $ids"
 note "DISPATCHER_APP_LIST $ids"
 probe_dispatcher "$RUN_DIR/dispatcher-snapshot" snapshot
 grep -qF "\"$LAUNCHER_ID\"" "$RUN_DIR/dispatcher-snapshot" || fail 'dispatcher snapshot has no launcher'
 if uinput_present; then
  dev_line=$(wait_line_after "$RUN_DIR/compositor.log" 0 "^BOARD_INPUT_DEVICE_ADDED name=\"albox-smoke-keys\" sysname=$UINPUT_DEV keyboard=true$") || { dump_input_diagnostics; fail 'uinput device not discovered by compositor'; }
  note "$dev_line"
  comp_right_off=$(log_offset "$RUN_DIR/compositor.log")
  send_uinput_step 1-right
  in_right=$(wait_line_after "$RUN_DIR/input.log" 0 '^BOARD_INPUT_KEY key=RIGHT source=uinput$' "$STOP_WAIT_S") || { dump_input_diagnostics; fail 'uinput RIGHT event missing'; }
  note "$in_right"
  comp_right=$(wait_line_after "$RUN_DIR/compositor.log" "$comp_right_off" '^BOARD_INPUT_KEY .* evdev=106 ') || { dump_input_diagnostics; fail 'compositor did not receive RIGHT key'; }
  note "$comp_right"
  selected=$(wait_line_after "$LAUNCHER_LOG" "$launcher_off" "^LAUNCHER_TILE_SELECTED id=$SECOND_ID$") || { dump_input_diagnostics; fail 'second tile selection missing'; }
  note "$selected"
  comp_enter_off=$(log_offset "$RUN_DIR/compositor.log")
  send_uinput_step 2-enter
  in_enter=$(wait_line_after "$RUN_DIR/input.log" 0 '^BOARD_INPUT_KEY key=ENTER source=uinput$' "$STOP_WAIT_S") || { dump_input_diagnostics; fail 'uinput ENTER event missing'; }
  note "$in_enter"
  comp_enter=$(wait_line_after "$RUN_DIR/compositor.log" "$comp_enter_off" '^BOARD_INPUT_KEY .* evdev=28 ') || { dump_input_diagnostics; fail 'compositor did not receive ENTER key'; }
  note "$comp_enter"
  request=$(wait_line_after "$LAUNCHER_LOG" "$launcher_off" "^LAUNCHER_DISPATCH_REQUEST op=launch id=$SECOND_ID$") || { dump_input_diagnostics; fail 'launcher dispatch request missing'; }
  note "$request"
  selected_line=$(lines_after "$LAUNCHER_LOG" "$launcher_off" | grep -nxF "$selected" | head -n1); request_line=$(lines_after "$LAUNCHER_LOG" "$launcher_off" | grep -nxF "$request" | head -n1)
  [ -n "$selected_line" ] && [ -n "$request_line" ] && [ "${selected_line%%:*}" -lt "${request_line%%:*}" ] || { dump_input_diagnostics; fail 'tile selection did not precede dispatch request'; }
  stop_uinput_helper
 else
  send_board_input
  selected=$(wait_line_after "$LAUNCHER_LOG" "$launcher_off" "^LAUNCHER_TILE_SELECTED id=$SECOND_ID$") || { dump_input_diagnostics; fail 'second tile selection missing'; }
  request=$(wait_line_after "$LAUNCHER_LOG" "$launcher_off" "^LAUNCHER_DISPATCH_REQUEST op=launch id=$SECOND_ID$") || { dump_input_diagnostics; fail 'launcher dispatch request missing'; }
  selected_line=$(lines_after "$LAUNCHER_LOG" "$launcher_off" | grep -nxF "$selected" | head -n1); request_line=$(lines_after "$LAUNCHER_LOG" "$launcher_off" | grep -nxF "$request" | head -n1)
  [ -n "$selected_line" ] && [ -n "$request_line" ] && [ "${selected_line%%:*}" -lt "${request_line%%:*}" ] || { dump_input_diagnostics; fail 'tile selection did not precede dispatch request'; }
  note "$selected"
  note "$request"
 fi
 disp_launch=$(wait_line_after "$RUN_DIR/dispatcher.log" "$dispatcher_off" "^DISPATCHER_REQUEST from=$LAUNCHER_ID op=launch id=$SECOND_ID result=ok$") || { dump_input_diagnostics; fail 'dispatcher did not accept launcher launch'; }
 note "$disp_launch"
 p=$(wait_app_pid "$SECOND_PATH") || { dump_input_diagnostics; fail 'second test app did not start'; }
 [ "$(printf '%s\n' "$p" | wc -l)" = 1 ] || { dump_input_diagnostics; fail 'second test app count is not one'; }
 SECOND_PID=$p
 st=$(proc_status "$SECOND_PID"); printf '%s\n' "$st" | grep -q '^Uid:[[:space:]]*1500[[:space:]]*1500[[:space:]]*1500[[:space:]]*1500$' || { dump_input_diagnostics; fail 'second app uid mismatch'; }
 exe=$(exe_of "$SECOND_PID"); [ -n "$exe" ] && [ "$(stat -Lc '%d:%i' "$exe")" = "$(stat -Lc '%d:%i' "$SECOND_PATH")" ] || { dump_input_diagnostics; fail 'second app /proc exe mismatch'; }
 [ -z "$(app_pids "$ALPHA_PATH")" ] || { dump_input_diagnostics; fail 'alpha test app started without input'; }
 # Before our own activate: the launch alone has to bring the app to the front.
 comp_focus=$(wait_line_after "$RUN_DIR/compositor.log" "$compositor_off" "CONTROL_APP_FOCUS.*label=$SECOND_ID") || { dump_input_diagnostics; fail 'compositor focus for second app missing'; }
 note "$comp_focus"
 comp_pres=$(wait_line_after "$RUN_DIR/compositor.log" "$compositor_off" "CONTROL_APP_PRESENTED.*label=$SECOND_ID") || { dump_input_diagnostics; fail 'compositor presentation for second app missing'; }
 note "$comp_pres"
 deadline=$(( $(now_ms) + ACTIVATE_WAIT_S*1000 ))
 while :; do
  now=$(now_ms)
  if [ "$now" -ge "$deadline" ]; then dump_input_diagnostics; fail "dispatcher activate timed out: $SECOND_ID"; fi
  call_end=$(( now + PROBE_CALL_S*1000 ))
  [ "$call_end" -le "$deadline" ] || call_end=$deadline
  rc=0; run_probe_bounded "$RUN_DIR/activate-reply" "$RUN_DIR/activate-err" "$call_end" "$PROBE_PATH" activate "$SECOND_ID" || rc=$?
  if [ "$rc" = 124 ]; then dump_input_diagnostics; fail "dispatcher probe timed out: activate $SECOND_ID"; fi
  if [ "$rc" = 0 ]; then break; fi
  if grep -qF '"message":"app_unavailable"' "$RUN_DIR/activate-err"; then
   sleep .1
   continue
  fi
  dump_input_diagnostics; fail "dispatcher probe failed: activate $SECOND_ID"
 done
 grep -qF '"kind":"reply"' "$RUN_DIR/activate-reply" || { dump_input_diagnostics; fail 'dispatcher activate was refused'; }
 disp_act=$(wait_line_after "$RUN_DIR/dispatcher.log" "$dispatcher_off" "^DISPATCHER_REQUEST from=root op=activate id=$SECOND_ID result=ok$") || { dump_input_diagnostics; fail 'dispatcher did not activate second app'; }
 note "$disp_act"
 probe_dispatcher "$RUN_DIR/stop-reply" stop "$SECOND_ID"
 grep -qF '"kind":"reply"' "$RUN_DIR/stop-reply" || { dump_input_diagnostics; fail 'dispatcher stop was refused'; }
 wait_no_app "$SECOND_PATH" || { dump_input_diagnostics; fail 'second app survived dispatcher stop'; }
 disp_stop=$(wait_line_after "$RUN_DIR/dispatcher.log" "$dispatcher_off" "^DISPATCHER_REQUEST from=root op=stop id=$SECOND_ID result=ok$") || { dump_input_diagnostics; fail 'dispatcher did not stop second app'; }
 note "$disp_stop"
 report 'APP_STOP_ACTIVATE PASS'; report 'LAUNCHER_DISPATCHER_ONLY PASS'; report 'SECOND_APP_TILE PASS'
}
stop_dispatcher_clean(){
 stop_daemon dispatcher TERM "$STOP_WAIT_S"
 wait_no_fixture || fail 'launcher remains after dispatcher stop'
}
teardown_launcher(){
 kill_daemon dispatcher; kill_daemon registry
 wait_no_fixture || fail 'launcher survived launcher teardown'
}
# The compositor keeps an error screen until clear_error, so every case first proves a cleared screen.
restore_launcher(){
 teardown_launcher; c_off=$(log_offset "$RUN_DIR/compositor.log")
 make_db_dir "$RUN_DIR/reg-state/db"
 start_registry "$ETC_DIR/albox-preference" "$RUN_DIR/reg-state/db/registry.db"; wait_registry; restart_dispatcher; expect_one_fixture
 wait_content_flip "$c_off" || fail "error screen not cleared before case=$1"
}
settled_offset(){ sleep .5; log_offset "$RUN_DIR/compositor.log"; }
# expect_launcher_failure CASE REASON OFFSET: the dispatcher was just restarted.
expect_launcher_failure(){
 wait_s=$REASON_WAIT_S; if [ "$1" = registry_down ]; then wait_s=12; else [ "$NO_START_OBSERVE_S" -le "$wait_s" ] || wait_s=$NO_START_OBSERVE_S; fi
 deadline=$(( $(now_ms) + wait_s*1000 ))
 while [ "$(now_ms)" -lt "$deadline" ]; do
  [ -z "$(fixture_pids)" ] || fail "launcher started in no-fallback case=$1"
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
 kind=$1; mode=$2; launcher=$3; reason=$4
 restore_launcher "$kind"; teardown_launcher; off=$(settled_offset)
 decl=$ETC_DIR/albox-preference; db=$RUN_DIR/$kind-state/db/$kind.db; make_db_dir "${db%/*}"
 case "$mode" in
  corrupt) printf 'invalid sqlite fixture\n' > "$db"; chown albox-sys:albox-sys "$db"; chmod 0600 "$db" ;;
  unknown) decl=$RUN_DIR/decl-unknown-$kind; mkdir "$decl"; chmod 0755 "$decl"; cp "$ETC_DIR/albox-preference/compositor.toml" "$decl/compositor.toml"; chmod 0644 "$decl/compositor.toml" ;;
  locked) : > "$db"; chown albox-sys:albox-sys "$db"; chmod 0600 "$db"; "$BIN_DIR/fcntl-lock" -x "$db" sh -c 'exec sleep 60' & LOCK_PID=$!; sleep .2 ;;
  normal) decl=$RUN_DIR/decl-$kind; write_decl "$decl" system "[\"boot.launcher_app_id\"]\ntype = \"string\"\npersistence = \"persistent\"\ndefault = \"$launcher\"\nread = \"private\"\nread_access = [\"com.albox.system.dispatcher\"]\nwrite = []" ;;
 esac
 start_registry "$decl" "$db"; restart_dispatcher; expect_launcher_failure "$kind" "$reason" "$off"
 if [ "$mode" = locked ]; then kill_daemon "$LOCK_PID"; fi
}
check_backoff(){
 d1=0 d2=0 d3=0 d4=0 d5=0
 kill_fixture(){ fpid=$1; KILL_AT=$(now_ms); signal_process KILL "$fpid" || :; deadline=$((KILL_AT+REAP_AFTER_KILL_S*1000)); while { [ -n "$(proc_status "$fpid")" ] || is_zombie "$fpid"; } && [ "$(now_ms)" -lt "$deadline" ]; do sleep .05; done; { [ -z "$(proc_status "$fpid")" ] && ! is_zombie "$fpid"; } || fail 'launcher not reaped after kill'; }
 await_fixture(){ deadline=$(( $(now_ms)+12000 )); while [ "$(now_ms)" -lt "$deadline" ]; do [ -n "$(fixture_pids)" ] && { RESTART_AT=$(now_ms); return; }; sleep .05; done; fail 'launcher did not restart during backoff'; }
 check_delay(){ if [ "$2" -lt "$3" ]; then fail "backoff too fast $1=$2"; elif [ "$2" -gt "$4" ]; then fail "backoff too slow $1=$2"; fi; }
 fpid=$FIXTURE_PID; kill_fixture "$fpid"; await_fixture; d1=$((RESTART_AT-KILL_AT)); check_delay d1 "$d1" 200 2000
 fpid=$(fixture_pids); kill_fixture "$fpid"; await_fixture; d2=$((RESTART_AT-KILL_AT)); check_delay d2 "$d2" 950 3000
 sleep "$((FAST_FAILURE_S+1))"; [ -n "$(fixture_pids)" ] || fail 'launcher did not stay alive after slow failure'
 for n in 3 4 5; do fpid=$(fixture_pids); kill_fixture "$fpid"; await_fixture; d=$((RESTART_AT-KILL_AT)); check_delay "d$n" "$d" 4950 6500; eval "d$n=$d"; done
 off=$(log_offset "$RUN_DIR/compositor.log"); fpid=$(fixture_pids); kill_fixture "$fpid"; deadline=$(( $(now_ms)+CRASH_LOOP_OBSERVE_S*1000 )); while [ "$(now_ms)" -lt "$deadline" ]; do [ -z "$(fixture_pids)" ] || fail 'launcher restarted during crash loop'; sleep .05; done
 [ "$(lines_after "$RUN_DIR/compositor.log" "$off" | grep -Fc 'kind=ERROR_SCREEN')" -ge 1 ] || fail 'crash loop error screen missing'
 report "LAUNCHER_BACKOFF_TIMING ms=$d1,$d2,$d3,$d4,$d5"; report 'LAUNCHER_BACKOFF PASS'; report 'LAUNCHER_CRASH_LOOP_ERROR PASS'
}
wait_chord(){ note 'CHORD_PROMPT press ctrl+alt+shift+backspace on the board keyboard'; deadline=$(( $(now_ms)+CHORD_WAIT_S*1000 )); while [ ! -e "$RUN_ROOT/albox/stop" ] && [ "$(now_ms)" -lt "$deadline" ]; do sleep .1; done; [ -e "$RUN_ROOT/albox/stop" ] || fail 'chord timeout'; }
getty_pids(){
 for pid in $(pidof getty 2>/dev/null || :); do
  [ -r "/proc/$pid/cmdline" ] || continue
  tr '\000' '\n' < "/proc/$pid/cmdline" 2>/dev/null | grep -qx tty1 && printf '%s\n' "$pid"
 done
}
tty_active(){ cat /sys/class/tty/tty0/active 2>/dev/null || :; }
tty_evidence(){ detail "TTY_ACTIVE=$(cat /sys/class/tty/tty0/active 2>/dev/null || :)"; detail "GETTY_PIDS=$(pidof getty 2>/dev/null || :)"; }
confirm_tty(){ note "TTY_PROMPT confirm the tty1 login prompt is visible on HDMI: write y or n to $CONFIRM_FILE"; deadline=$(( $(now_ms)+CONFIRM_WAIT_S*1000 )); while [ ! -s "$CONFIRM_FILE" ] && [ "$(now_ms)" -lt "$deadline" ]; do sleep .5; done; [ -s "$CONFIRM_FILE" ] || { sleep .1; [ -s "$CONFIRM_FILE" ]; } || fail 'tty confirm timeout'; IFS= read -r answer < "$CONFIRM_FILE" || :; [ "$answer" = y ] || fail "tty not confirmed answer=$answer"; }
check_recovery(){ wait_chord; [ -e "$RUN_ROOT/albox/stop" ] || fail 'recovery stop flag missing'; deadline=$(( $(now_ms)+STOP_WAIT_S*1000 )); while is_alive "$compositor_PID" && [ "$(now_ms)" -lt "$deadline" ]; do sleep .1; done; is_alive "$compositor_PID" && fail 'compositor did not exit after chord'; rc=0; wait "$compositor_PID" 2>/dev/null || rc=$?; compositor_PID=; [ "$rc" = 0 ] || fail "compositor exited nonzero rc=$rc"; [ "$(grep -Fc "RECOVERY_STOP_FLAG_WRITTEN path=$RUN_ROOT/albox/stop" "$RUN_DIR/compositor.log")" = 1 ] || fail 'recovery stop flag missing or duplicated'; [ "$(grep -Fc "BOARD_SHUTDOWN" "$RUN_DIR/compositor.log")" = 1 ] || fail 'compositor shutdown log missing or duplicated'; [ "$(grep -Fc BOARD_DRM_TEARDOWN "$RUN_DIR/compositor.log")" = 1 ] || fail 'compositor drm teardown missing or duplicated'; report 'RECOVERY_STOP_FLAG PASS'; confirm_tty; tty_evidence; report 'RECOVERY_TTY PASS'; }
write_decl(){ dir=$1 name=$2 text=$3; mkdir -p "$dir"; chmod 0755 "$dir"; printf '%b\n' "$text" > "$dir/$name.toml"; chmod 0644 "$dir/$name.toml"; }
ctl(){ "$BIN_DIR/alboxregctl" --bus "$BROKER" "$@"; }
check_alboxregctl(){
 dbdir=$RUN_DIR/reg-state/db
 [ "$(sock_stat "$dbdir")" = 'albox-sys:albox-sys 700' ] || fail 'registry database directory owner or mode mismatch'
 [ "$(sock_stat "$dbdir/registry.db")" = 'albox-sys:albox-sys 600' ] || fail 'registry database owner or mode mismatch'
 out=$(ctl get system.boot.launcher_app_id); rc=$?
 [ "$rc" = 0 ] && [ "$out" = 'OK system.boot.launcher_app_id = com.albox.app.launcher' ] || fail 'alboxregctl root get failed'
 out=$(as_sys "$BIN_DIR/alboxregctl --bus $BROKER get system.boot.launcher_app_id"); rc=$?
 [ "$rc" = 1 ] && printf '%s\n' "$out" | grep -q '^FAILED permission_denied:' || fail 'alboxregctl private ACL failed'
 out=$(ctl set compositor.example.abc smoke); rc=$?
 [ "$rc" = 0 ] && [ "$out" = 'OK compositor.example.abc = smoke' ] || fail 'alboxregctl set failed'
 out=$(ctl --json get compositor.example.abc); rc=$?
 [ "$rc" = 0 ] && printf '%s\n' "$out" | grep -q '"value":"smoke"' || fail 'alboxregctl json failed'
 out=$(ctl list); rc=$?
 [ "$rc" = 0 ] && printf '%s\n' "$out" | grep -q '^OK compositor.example.abc = smoke$' || fail 'alboxregctl list failed'
 kill_daemon registry; start_registry "$ETC_DIR/albox-preference" "$RUN_DIR/reg-state/db/registry.db"
 wait_registry; out=$(ctl get compositor.example.abc); rc=$?
 [ "$rc" = 0 ] && [ "$out" = 'OK compositor.example.abc = smoke' ] || fail 'alboxregctl persistence failed'
 [ "$(sock_stat "$dbdir/registry.db")" = 'albox-sys:albox-sys 600' ] || fail 'registry database ownership changed'
 out=$("$BIN_DIR/alboxregctl" --bus "$RUN_DIR/absent.sock" get compositor.example.abc); rc=$?
 [ "$rc" = 3 ] && printf '%s\n' "$out" | grep -q '^FAILED bus_unreachable:' || fail 'alboxregctl unreachable rc mismatch'
 report 'ALBOXREGCTL PASS'
}
wait_registry(){ deadline=$(( $(now_ms)+FIXTURE_UP_S*1000 )); while ! ctl get compositor.example.abc >/dev/null 2>&1 && [ "$(now_ms)" -lt "$deadline" ]; do sleep .1; done; ctl get compositor.example.abc >/dev/null 2>&1 || { dump_startup_diagnostics; fail 'registry did not register on broker'; }; }
check_registry_persistence(){ check_alboxregctl; note 'REGISTRY_PERSISTENCE PASS'; }
check_no_start_cycle(){
 kill_daemon dispatcher; kill_daemon registry
 out=$(ctl get system.boot.launcher_app_id); rc=$?
 [ "$rc" = 3 ] || fail 'registry get succeeded without service'
 start_registry "$ETC_DIR/albox-preference" "$RUN_DIR/reg-state/db/registry.db"
 wait_registry
 out=$(ctl get system.boot.launcher_app_id); rc=$?
 [ "$rc" = 0 ] && [ "$out" = 'OK system.boot.launcher_app_id = com.albox.app.launcher' ] || fail 'registry value changed without dispatcher'
 c_off=$(log_offset "$RUN_DIR/compositor.log")
 restart_dispatcher; expect_one_fixture; wait_content_flip "$c_off" || fail 'CLIENT_CONTENT flip missing'
 note 'NO_START_CYCLE PASS'
}
run_bad_case(){
 kind=$1 dir=$2 db=$3 reason=$4 off=$5
 make_db_dir "${db%/*}"
 start_registry "$dir" "$db"; restart_dispatcher; expect_launcher_failure "$kind" "$reason" "$off"
}
check_no_fallback(){
 # Corrupt bytes remain untouched by the registry's degraded service.
 restore_launcher corrupt; teardown_launcher; off=$(settled_offset); make_db_dir "$RUN_DIR/corrupt-state/db"
 printf 'not sqlite: preserve these bytes\n' > "$RUN_DIR/corrupt-state/db/corrupt.db"; chown albox-sys:albox-sys "$RUN_DIR/corrupt-state/db/corrupt.db"; chmod 0600 "$RUN_DIR/corrupt-state/db/corrupt.db"
 cp "$RUN_DIR/corrupt-state/db/corrupt.db" "$RUN_DIR/corrupt.db.orig"
 run_bad_case corrupt "$ETC_DIR/albox-preference" "$RUN_DIR/corrupt-state/db/corrupt.db" registry_corrupt "$off"
 cmp -s "$RUN_DIR/corrupt-state/db/corrupt.db" "$RUN_DIR/corrupt.db.orig" || fail 'corrupt registry bytes changed'
 # Hold the real DB's POSIX lock while the registry opens it.
 restore_launcher locked; teardown_launcher; off=$(settled_offset); make_db_dir "$RUN_DIR/locked-state/db"
 : > "$RUN_DIR/locked-state/db/locked.db"; chown albox-sys:albox-sys "$RUN_DIR/locked-state/db/locked.db"; chmod 0600 "$RUN_DIR/locked-state/db/locked.db"
 "$BIN_DIR/fcntl-lock" -x "$RUN_DIR/locked-state/db/locked.db" sh -c 'exec sleep 60' & LOCK_PID=$!
 sleep .2
 run_bad_case locked "$ETC_DIR/albox-preference" "$RUN_DIR/locked-state/db/locked.db" registry_locked "$off"
 kill_daemon "$LOCK_PID"
 # Conflicting owner in a declaration is rejected by the live registry.
 restore_launcher bad_decl; teardown_launcher; off=$(settled_offset)
 mkdir "$RUN_DIR/decl-bad"; chmod 0755 "$RUN_DIR/decl-bad"; cp "$ETC_DIR/albox-preference/system.toml" "$RUN_DIR/decl-bad/system.toml"; chmod 0644 "$RUN_DIR/decl-bad/system.toml"
 write_decl "$RUN_DIR/decl-bad" conflict '["boot.launcher_app_id"]
type = "string"
default = "com.albox.app.launcher"
read = "private"
write = []
invalid = true'
 run_bad_case bad_decl "$RUN_DIR/decl-bad" "$RUN_DIR/bad-decl-state/db/bad-decl.db" registry_bad_declaration "$off"
 # Create a persistent int value, then reopen it as a string declaration.
 restore_launcher type_mismatch; teardown_launcher; off=$(settled_offset)
 write_decl "$RUN_DIR/decl-mismatch" system '["boot.launcher_app_id"]
type = "int"
persistence = "persistent"
default = 42
read = "private"
read_access = ["com.albox.system.dispatcher"]
write = []'
 make_db_dir "$RUN_DIR/mismatch-state/db"; start_registry "$RUN_DIR/decl-mismatch" "$RUN_DIR/mismatch-state/db/mismatch.db"
 sleep .3
 kill_daemon registry
 run_bad_case type_mismatch "$ETC_DIR/albox-preference" "$RUN_DIR/mismatch-state/db/mismatch.db" registry_type_mismatch "$off"
 # Declaration omits system.boot.launcher_app_id, making the read an unknown key.
 restore_launcher unknown; teardown_launcher; off=$(settled_offset)
 mkdir "$RUN_DIR/decl-unknown"; chmod 0755 "$RUN_DIR/decl-unknown"; cp "$ETC_DIR/albox-preference/compositor.toml" "$RUN_DIR/decl-unknown/compositor.toml"; chmod 0644 "$RUN_DIR/decl-unknown/compositor.toml"
 run_bad_case unknown "$RUN_DIR/decl-unknown" "$RUN_DIR/unknown-state/db/unknown.db" unknown_key "$off"
 # Valid preference with a launcher id absent from the dispatcher catalog.
 restore_launcher not_in_catalog; teardown_launcher; off=$(settled_offset)
 write_decl "$RUN_DIR/decl-not-in-catalog" system '["boot.launcher_app_id"]
type = "string"
persistence = "persistent"
default = "not-in-catalog"
read = "private"
read_access = ["com.albox.system.dispatcher"]
write = []'
 run_bad_case not_in_catalog "$RUN_DIR/decl-not-in-catalog" "$RUN_DIR/not-in-catalog-state/db/not-in-catalog.db" unknown_launcher_id "$off"
 report 'NO_FALLBACK_ERROR PASS'
}
check_label_deny(){
 # The dispatcher identifies itself to the broker before opening compositor
 # control. An unrecognised uid retries its hello for BUS_WAIT (10 seconds).
 start_daemon probe_app as_app "ALBOX_COMPOSITOR_CONTROL=$CONTROL ALBOX_SPAWN_SOCKET=$RUN_DIR/probe-spawn.sock exec $BIN_DIR/albox-dispatcher --bus $BROKER"
 wait_until_gone "$probe_app_PID" "$PROBE_S"
 is_alive "$probe_app_PID" && fail 'foreign dispatcher probe did not exit'
 rc=0; wait "$probe_app_PID" 2>/dev/null || rc=$?; probe_app_PID=
 [ "$rc" != 0 ] && [ "$(count_in 'DISPATCHER_BUS_UNAVAILABLE' "$RUN_DIR/probe_app.log")" -eq 1 ] || fail 'foreign dispatcher probe was not denied'
 stop_dispatcher_clean; off=$(settled_offset)
 start_daemon probe_root as_root env "ALBOX_COMPOSITOR_CONTROL=$CONTROL" "ALBOX_SPAWN_SOCKET=$RUN_DIR/probe-spawn.sock" "$BIN_DIR/albox-dispatcher" --bus "$BROKER"
 wait_until_gone "$probe_root_PID" "$ROOT_PROBE_S"
 is_alive "$probe_root_PID" && fail 'root dispatcher probe did not exit'
 rc=0; wait "$probe_root_PID" 2>/dev/null || rc=$?; probe_root_PID=
 [ "$rc" != 0 ] && [ "$(count_in 'DISPATCHER_BUS_UNAVAILABLE' "$RUN_DIR/probe_root.log")" -eq 1 ] && [ "$(count_in DISPATCHER_LAUNCHER_FAILED "$RUN_DIR/probe_root.log")" = 0 ] && [ -z "$(after "$RUN_DIR/compositor.log" "$off" 'kind=ERROR_SCREEN' | head -n1)" ] || fail 'root dispatcher probe was accepted'
 restart_dispatcher; expect_one_fixture
 report 'MANAGED_LABEL_DENY PASS'
}
check_spawn_kill_on_disconnect(){
 fpid=$FIXTURE_PID; kill_daemon dispatcher
 deadline=$(( $(now_ms) + REAP_WAIT_S*1000 )); while [ -n "$(proc_status "$fpid")" ] && [ "$(now_ms)" -lt "$deadline" ]; do sleep .1; done
 ! is_alive "$fpid" || fail 'launcher survived dispatcher disconnect'
 ! is_zombie "$fpid" || fail 'launcher left as zombie'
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
 [ "$(grep -cxF 'id = "evil"' "$1/evil/app.toml")" = 1 ] && [ "$(grep -cxF "command = \"$1/evil/run\"" "$1/evil/app.toml")" = 1 ] && ! grep -q '^id = "com.albox.app.launcher"' "$1/evil/app.toml" || fail 'manifest template did not rewrite id and command'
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
 write_decl "$RUN_DIR/decl-evil" system '["boot.launcher_app_id"]\ntype = "string"\npersistence = "persistent"\ndefault = "evil"\nread = "private"
read_access = ["com.albox.system.dispatcher"]
write = []'
 make_db_dir "$RUN_DIR/evil-state/db"; start_registry "$RUN_DIR/decl-evil" "$RUN_DIR/evil-state/db/evil.db"; restart_dispatcher; expect_launcher_failure manifest unknown_launcher_id "$off"
 remove_plants || fail "plant path left: $LEFT"
 report 'MANIFEST_ONLY PASS'
}
# The broker shutdown must drop both clients while the direct compositor/spawn
# paths remain. No production stop flag is involved.
check_broker_down(){
 teardown_launcher; restore_launcher broker_down
 old_registry=$registry_PID old_dispatcher=$dispatcher_PID
 kill_daemon broker
 for spec in "registry:$old_registry" "dispatcher:$old_dispatcher"; do
  name=${spec%%:*}; pid=${spec#*:}; wait_until_gone "$pid" 12
  is_alive "$pid" && fail "$name survived broker exit"
  rc=0; wait "$pid" 2>/dev/null || rc=$?; [ "$rc" != 0 ] || fail "$name exited zero after broker loss"
  eval "${name}_PID="
 done
 wait_no_fixture || fail 'launcher survived broker loss'
 is_alive "$compositor_PID" || fail 'compositor died after broker loss'
 [ ! -e "$RUN_ROOT/albox/stop" ] || fail 'unexpected production stop flag'
 report 'BROKER_DOWN_RECOVERY PASS'
 start_broker; start_registry "$ETC_DIR/albox-preference" "$RUN_DIR/reg-state/db/registry.db"
 wait_registry; c_off=$(log_offset "$RUN_DIR/compositor.log"); restart_dispatcher; expect_one_fixture
 wait_content_flip "$c_off" || fail 'broker recovery did not restore content'
}
check_registry_down(){
 kill_daemon dispatcher; wait_no_fixture || fail 'launcher survived dispatcher stop'
 kill_daemon registry; off=$(settled_offset)
 restart_dispatcher; expect_launcher_failure registry_down registry_unavailable "$off"
 is_alive "$compositor_PID" && is_alive "$broker_PID" || fail 'stack died on registry loss'
 report 'REGISTRY_DOWN_ERROR PASS'
 restore_launcher registry_down
}
# Isolate the real supervisor and its short-lived stub daemons from live /run.
check_supervisor_give_up(){
 isolate=$RUN_DIR/supervisor; mkdir -p "$isolate/run" "$isolate/bin" "$isolate/data"
 : > "$isolate/mounts"
 for n in albox-ipc-broker albox-registry albox-dispatcher; do
  printf '#!/bin/sh\necho $$ > %s/%s.pid\n[ "${STUB_MODE:-}" = supervisor_fifth_timeout ] && [ "$(wc -l < %s/%s.starts)" = 4 ] && exit 1\necho start >> %s/%s.starts\n[ "${STUB_MODE:-}" = supervisor_sixth ] && [ "$(wc -l < %s/%s.starts)" = 5 ] && echo start >> %s/%s.starts\n[ %s = albox-ipc-broker ] || { sleep %s & child=$!; trap "kill $child 2>/dev/null; wait $child 2>/dev/null" TERM; wait $child 2>/dev/null || :; }\nexit 1\n' "$isolate" "$n" "$isolate" "$n" "$isolate" "$n" "$isolate" "$n" "$isolate" "$n" "$n" "${SUPERVISOR_CLIENT_WAIT_S:-10}" > "$isolate/bin/$n"
  chmod 0755 "$isolate/bin/$n"
 done
 for n in seatd albox-compositor albox-spawn; do
  printf '#!/bin/sh\n[ "${STUB_MODE:-}" = supervisor_missing_pid ] && [ %s = seatd ] && exit 1\necho $$ > %s/%s.pid\n[ "${STUB_MODE:-}" = supervisor_stub_hang ] && [ %s = seatd ] && trap "" TERM\nexec sleep 60\n' "$n" "$isolate" "$n" "$n" > "$isolate/bin/$n"
  chmod 0755 "$isolate/bin/$n"
 done
 # The production supervisor runs su; an isolated PATH stub only redirects
 # those three fixed daemon invocations without changing the host's accounts.
 printf '#!/bin/sh\nwhile [ "$1" != -c ]; do shift; done; shift; exec sh -c "$1"\n' > "$isolate/bin/su"
 printf '#!/bin/sh\nexit 0\n' > "$isolate/bin/chown"
 chmod 0755 "$isolate/bin/su" "$isolate/bin/chown"
 start_daemon supervisor as_root env "PATH=$isolate/bin:$PATH" "ALBOX_SUPERVISE_RUN_ROOT=$isolate/run" "ALBOX_SUPERVISE_BIN_DIR=$isolate/bin" "ALBOX_SUPERVISE_DATA_ROOT=$isolate/data" "ALBOX_SUPERVISE_PROC_MOUNTS=$isolate/mounts" "ALBOX_SUPERVISE_DEBUG_MARKER=$isolate/no-debug-capable" sh "${SUPERVISOR_BIN:-/sbin/albox-supervise}"
 deadline=$(( $(awk '{printf "%.0f",$1*1000}' /proc/uptime)+${SUPERVISOR_WAIT_S:-65000} ))
 while [ "$(count_in '^start$' "$isolate/albox-ipc-broker.starts")" -lt 5 ] || [ "$(count_in '^start$' "$isolate/albox-registry.starts")" -lt 5 ] || [ "$(count_in '^start$' "$isolate/albox-dispatcher.starts")" -lt 5 ]; do
  if [ "$(awk '{printf "%.0f",$1*1000}' /proc/uptime)" -ge "$deadline" ]; then note "DIAG supervisor pid=$supervisor_PID alive=$(is_alive "$supervisor_PID" && echo yes || echo no) bin=${SUPERVISOR_BIN:-/sbin/albox-supervise}"; note "DIAG supervisor counts broker=$(count_in start "$isolate/albox-ipc-broker.starts") registry=$(count_in start "$isolate/albox-registry.starts") dispatcher=$(count_in start "$isolate/albox-dispatcher.starts")"; tail -n 10 "$RUN_DIR/supervisor.log"; fail 'supervisor fifth restart timed out'; fi; sleep .1
 done
 sleep 2
 for n in albox-ipc-broker albox-registry albox-dispatcher; do
  [ "$(count_in '^start$' "$isolate/$n.starts")" = 5 ] || fail "supervisor restart count mismatch: $n"
 done
 mkdir -p "$isolate/run/albox"; : > "$isolate/run/albox/stop"
 for n in seatd albox-compositor albox-spawn albox-registry albox-dispatcher albox-ipc-broker; do
  [ -r "$isolate/$n.pid" ] || fail "supervisor stub pid missing: $n"
  pid=$(cat "$isolate/$n.pid"); is_alive "$pid" && signal_process TERM "$pid" || :
 done
 wait_until_gone "$supervisor_PID" "$STOP_WAIT_S"
 is_alive "$supervisor_PID" && fail 'supervisor did not finish after owned stub stop'
 rc=0; wait "$supervisor_PID" 2>/dev/null || rc=$?; supervisor_PID=
 [ "$rc" = 0 ] || fail 'supervisor exit nonzero'
 for n in seatd albox-compositor albox-spawn albox-registry albox-dispatcher albox-ipc-broker; do pid=$(cat "$isolate/$n.pid"); is_alive "$pid" && fail "supervisor stub leaked: $n"; done
 report 'SUPERVISOR_GIVE_UP PASS'
}
check_compositor_exit(){
 old_compositor=$compositor_PID
 is_alive "$old_compositor" || fail 'compositor not alive before SIGKILL'
 signal_process KILL "$old_compositor" || fail 'compositor SIGKILL failed'
 wait_until_gone "$old_compositor" "$STOP_WAIT_S"
 is_alive "$old_compositor" && fail 'compositor survived SIGKILL'
 rc=0; wait "$old_compositor" 2>/dev/null || rc=$?; compositor_PID=
 [ "$rc" != 0 ] || fail 'compositor exited zero after SIGKILL'
 wait_no_fixture || fail 'launcher survived compositor exit'
 [ ! -e "$RUN_ROOT/albox/stop" ] || fail 'unexpected production stop flag'
 [ -z "$(compositor_drm_fds "$old_compositor")" ] || fail 'compositor DRM fd remains after exit'
 tty_evidence
 [ -n "$(getty_pids)" ] || { note "DIAG tty_active=$(tty_active) getty_pids=$(pidof getty 2>/dev/null || :) tty1_getty_pids=$(getty_pids | tr '\n' ' ')"; fail 'tty1 getty missing'; }
 [ "$(tty_active)" = tty1 ] || { note "DIAG tty_active=$(tty_active) getty_pids=$(pidof getty 2>/dev/null || :) tty1_getty_pids=$(getty_pids | tr '\n' ' ')"; fail 'tty0 not active on tty1'; }
 is_alive "$broker_PID" && is_alive "$registry_PID" && is_alive "$spawn_PID" || fail 'other services died after compositor exit'
 report 'COMPOSITOR_EXIT_TTY PASS'
 kill_daemon dispatcher; CONTENT_START_OFFSET=0
 start_daemon compositor as_sys "ALBOX_COMPOSITOR_CONFIG=$ETC_DIR/albox-compositor/compositor-session.toml LIBSEAT_BACKEND=seatd XDG_RUNTIME_DIR=$XDG exec $BIN_DIR/albox-compositor"
 wait_socket "$CONTROL"; restart_dispatcher; expect_one_fixture
 wait_content_flip "$CONTENT_START_OFFSET" || fail 'compositor restart content missing'
}
compositor_drm_fds(){
 pid=$1
 for fd in /proc/"$pid"/fd/*; do target=$(readlink "$fd" 2>/dev/null || :); case $target in /dev/dri/*) echo "$fd";; esac; done
}
check_clean_compositor_stop(){
 if [ -n "${compositor_PID:-}" ]; then
  off=$(log_offset "$RUN_DIR/compositor.log")
  stop_daemon compositor TERM "$STOP_WAIT_S"
  [ -n "$(after "$RUN_DIR/compositor.log" "$off" 'BOARD_SHUTDOWN' | head -n1)" ] || fail 'clean compositor shutdown log missing'
  [ -n "$(after "$RUN_DIR/compositor.log" "$off" 'BOARD_DRM_TEARDOWN' | head -n1)" ] || fail 'clean compositor drm teardown missing'
 fi
 [ ! -e "$RUN_ROOT/albox/stop" ] || [ "${SKIP_HUMAN_RECOVERY:-1}" = 0 ] || fail 'unexpected production stop flag'
}
restore_normal(){ restore_launcher restore; }
check_clean_stop(){
 stop_dispatcher_clean
 check_clean_compositor_stop
 stop_daemon spawn TERM "$STOP_WAIT_S"; [ ! -e "$SPAWN" ] || fail 'spawn socket left after stop'
 kill_daemon registry; kill_daemon broker; kill_daemon seatd; note 'CLEAN_STOP PASS'
}
cleanup(){
 status=$?; trap - EXIT INT TERM
 if [ -n "${LOCK_PID:-}" ]; then kill_daemon "$LOCK_PID"; fi
 for n in input probe probe_app probe_root supervisor dispatcher registry broker compositor spawn seatd; do kill_daemon "$n"; done
 if [ "${isolate:-}" = "$RUN_DIR/supervisor" ] && [ -d "$isolate" ]; then
  for n in seatd albox-compositor albox-spawn albox-registry albox-dispatcher albox-ipc-broker; do
   if [ -r "$isolate/$n.pid" ]; then pid=$(cat "$isolate/$n.pid"); is_alive "$pid" && signal_process KILL "$pid" || :; fi
  done
 fi
  if [ "$STACK_STARTED" = 1 ]; then for p in $(fixture_pids) $(app_pids "$SECOND_PATH") $(app_pids "$ALPHA_PATH") $(plant_pids); do kill_daemon "$p"; done; fi
 remove_plants || :
 if [ "$RUNTIME_CREATED" = 1 ]; then rm -rf "$RUN_ROOT/albox" "$RUN_ROOT/albox-compositor" "$RUN_ROOT/albox-dispatcher" "$RUN_ROOT/albox-spawn"; fi
 if [ "$RUN_DIR_CREATED" = 1 ]; then rm -rf "$RUN_DIR"; fi
 if [ "$SEATD_STOCK_WAS_RUNNING" = 1 ]; then note 'cleanup: restoring stock seatd'; stock_seatd start >/dev/null 2>&1 || :; fi
 exit "$status"
}
run_phases(){
 check_build; preflight; mkdir "$RUN_DIR" || fail 'cannot create run directory'; RUN_DIR_CREATED=1; chmod 0711 "$RUN_DIR"; : > "$DETAILS"; detail "SEATD_STOCK_WAS_RUNNING=$SEATD_STOCK_WAS_RUNNING"
 setup_runtime; start_stack; check_uids; check_sockets; check_public_socket_off; check_fixture_up "$CONTENT_START_OFFSET"
 check_dispatcher_tiles_and_launch; restore_normal
 check_label_deny; check_spawn_kill_on_disconnect; check_backoff; check_registry_persistence; check_no_start_cycle; check_no_fallback; check_manifest_only; restore_normal; check_broker_down; check_registry_down; check_supervisor_give_up; check_compositor_exit
 if [ "${SKIP_HUMAN_RECOVERY:-1}" = 1 ]; then note 'RECOVERY_SKIPPED chord+HDMI-tty1 (not tested)'; elif [ "$SKIP_HUMAN_RECOVERY" = 0 ]; then check_recovery; kill_daemon dispatcher; else fail 'invalid SKIP_HUMAN_RECOVERY switch'; fi
 check_clean_stop
 note "GRAPHICS_SMOKE_OK build=$EXPECTED_BUILD"; exit 0
}
if [ "${SMOKE_SOURCE_ONLY:-}" = 1 ]; then return 0; fi
trap cleanup EXIT INT TERM
run_phases
