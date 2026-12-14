#!/bin/sh
# Board smoke for the T726 Wayland PoC image. Stream this file to z8 over ssh;
# it is never installed into the root filesystem.
set -u

# Pinned albox-compositor build (meta-albox recipe ALBOX_GIT_HASH, T750).
COMPOSITOR_PIN="08dc6936386008ac8cb21ff5537ab999ae10f78f"
SHUTDOWN_POLLS=100

RUN_TAG="wayland-smoke-$$"
RUN_DIR="/run/${RUN_TAG}"
COMPOSITOR_LOG=""
CLIENT_LOG=""
DETAILS="${RUN_DIR}/details"
COMPOSITOR_PID=""
CLIENT_PID=""
WATCHDOG_PID=""

note() {
    printf '%s\n' "$*"
}

detail() {
    printf '%s\n' "$*" >> "$DETAILS" 2>/dev/null || true
}

fail() {
    note "SMOKE_FAIL $*"
    note "--- diagnostics ---"
    cat "$DETAILS" 2>/dev/null || true
    for log in "$RUN_DIR"/*.log; do
        [ -f "$log" ] || continue
        note "--- ${log##*/} ---"
        cat "$log" 2>/dev/null || true
    done
    note "--- end diagnostics ---"
    exit 1
}

cleanup() {
    status=$?
    if [ -n "$WATCHDOG_PID" ]; then
        kill "$WATCHDOG_PID" 2>/dev/null || true
        wait "$WATCHDOG_PID" 2>/dev/null || true
    fi
    if [ -n "$CLIENT_PID" ]; then
        kill "$CLIENT_PID" 2>/dev/null || true
        wait "$CLIENT_PID" 2>/dev/null || true
    fi
    if [ -n "$COMPOSITOR_PID" ]; then
        kill "$COMPOSITOR_PID" 2>/dev/null || true
        wait "$COMPOSITOR_PID" 2>/dev/null || true
    fi
    rm -rf "$RUN_DIR"
    exit $status
}

# Pure checks: no output, no exit. fail() callers add the diagnostics.
check_stamp() {
    [ -n "$2" ] && [ "$1" = "$2" ]
}

check_pin() {
    [ "${EXPECTED_COMPOSITOR_HASH:-}" = "$COMPOSITOR_PIN" ]
}

check_version() {
    [ "$1" = "albox-compositor 0.1.0 $COMPOSITOR_PIN" ]
}

check_build() {
    [ -n "${EXPECTED_BUILD:-}" ] || fail "EXPECTED_BUILD is unset"
    actual=""
    if [ -r /etc/albox-build ]; then
        read -r actual < /etc/albox-build || true
    fi
    check_stamp "$actual" "$EXPECTED_BUILD" || \
        fail "build stamp mismatch observed=${actual:-missing} expected=$EXPECTED_BUILD"
    note "BUILD_OK build=$actual"
}

# True while the process exists and is not a zombie (an unreaped child still
# answers kill -0).
proc_alive() {
    case "$(cat "/proc/$1/stat" 2>/dev/null)" in
        "" | *") Z "*) return 1 ;;
    esac
    return 0
}

is_installed() {
    opkg status "$1" 2>/dev/null | grep -q '^Status: install ok installed$'
}

find_loader() {
    loader=""
    for candidate in /lib/ld-musl-aarch64.so.1 /lib/ld-musl-x86_64.so.1 \
                     /lib/ld-musl-arm.so.1 /lib/ld-musl-riscv64.so.1; do
        if [ -x "$candidate" ]; then
            loader="$candidate"
            return 0
        fi
    done
    return 1
}

check_links() {
    binary="$1"
    "$loader" --list "$binary" > "$RUN_DIR/loader.out" 2>&1
    loader_status=$?
    loader_output=$(cat "$RUN_DIR/loader.out")
    if [ "$loader_status" -ne 0 ]; then
        fail "loader --list failed for $binary status=$loader_status: $loader_output"
    fi
    unresolved=$(grep 'not found' "$RUN_DIR/loader.out" 2>/dev/null || true)
    [ -z "$unresolved" ] || fail "unresolved libraries in $binary: $unresolved"
    detail "linked $binary"
}

preflight() {
    [ "$(id -u)" = "0" ] || fail "run as root over ssh"

    for package in seatd wayland wayland-utils albox-compositor; do
        is_installed "$package" || fail "package not installed: $package"
    done
    note "PACKAGES_OK"

    compositor=/usr/bin/albox-compositor
    client=/usr/bin/wayland-info
    [ -x "$compositor" ] || fail "missing executable $compositor"
    [ -x "$client" ] || fail "missing executable $client"

    find_loader || fail "no supported musl dynamic loader found"
    check_links "$compositor"
    check_links "$client"
    note "LINK_OK"

    check_pin || fail "EXPECTED_COMPOSITOR_HASH=${EXPECTED_COMPOSITOR_HASH:-unset} is not the recipe pin $COMPOSITOR_PIN"
    version_line=$("$compositor" --version 2>&1) || fail "$compositor --version failed: $version_line"
    check_version "$version_line" || fail "compositor version mismatch observed='$version_line'"
    note "VERSION_OK $version_line"

    libseat=""
    for candidate in /usr/lib/libseat.so.1 /lib/libseat.so.1; do
        [ -e "$candidate" ] && libseat="$candidate"
    done
    [ -n "$libseat" ] || fail "libseat.so.1 missing"
    detail "libseat=$libseat"

    for library in /usr/lib/libwayland-client.so.0 /usr/lib/libwayland-server.so.0; do
        [ -e "$library" ] || fail "missing $library"
    done
    note "LIBS_OK"

    card=""
    for candidate in /dev/dri/card[0-9]*; do
        [ -c "$candidate" ] && card="$candidate" && break
    done
    render=""
    for candidate in /dev/dri/renderD[0-9]*; do
        [ -c "$candidate" ] && render="$candidate" && break
    done
    [ -n "$card" ] || fail "no character device /dev/dri/card*"
    note "DRM_DEVICES_OK card=$card render=${render:-missing}"

    event=""
    for candidate in /sys/class/input/event[0-9]*; do
        [ -r "$candidate/name" ] || continue
        name=$(cat "$candidate/name" 2>/dev/null || true)
        case "$name" in
            *sunxi-ir*) event="/dev/input/${candidate##*/}"; break ;;
        esac
    done
    detail "ir_event=${event:-none}"

    input_record=""
    for candidate in /run/udev/data/c13:*; do
        if [ -f "$candidate" ]; then
            input_record="$candidate"
            break
        fi
    done
    [ -n "$input_record" ] || fail "no /run/udev/data/c13:* input record for libinput"
    note "INPUT_UDEV_OK record=$input_record"

    gpu_records=""
    for candidate in /run/udev/data/c226:*; do
        if [ -f "$candidate" ]; then
            gpu_records="$gpu_records $candidate"
        fi
    done
    detail "gpu_udev_records=${gpu_records:-none} (diagnostic only; compositor has card0 fallback)"
}

seatd_running() {
    pidof seatd >/dev/null 2>&1
}

seat_socket_ready() {
    [ -S /run/seatd.sock ] || [ -S /tmp/seatd.sock ] || [ -S "${XDG_RUNTIME_DIR:-/nonexistent}/seatd.sock" ]
}

start_seatd() {
    if seatd_running; then
        note "SEATD_OK existing"
        return
    fi
    /etc/init.d/seatd start >> "$DETAILS" 2>&1 || fail "stock /etc/init.d/seatd start failed"
    polls=0
    while ! seatd_running && [ "$polls" -lt 50 ]; do
        sleep 0.1
        polls=$((polls + 1))
    done
    seatd_running || fail "seatd did not stay running after stock init"
    note "SEATD_OK started (stock init, no boot changes)"
}

count_in() {
    n=$(grep -c "$1" "$2" 2>/dev/null) || n=0
    printf '%s\n' "$n"
}

line_of() {
    grep -n "$1" "$2" | cut -d: -f1
}

wait_for_marker() {
    marker="$1"
    limit="$2"
    polls=0
    while [ "$polls" -lt "$limit" ]; do
        if grep -q "$marker" "$COMPOSITOR_LOG" 2>/dev/null; then
            return 0
        fi
        if ! proc_alive "$COMPOSITOR_PID"; then
            fail "compositor exited before $marker"
        fi
        sleep 0.1
        polls=$((polls + 1))
    done
    fail "timed out waiting for $marker"
}

probe_client() {
    "$client" > "$CLIENT_LOG" 2>&1 &
    CLIENT_PID=$!
    (
        polls=0
        while [ "$polls" -lt 100 ]; do
            if ! proc_alive "$CLIENT_PID"; then
                exit 0
            fi
            sleep 0.1
            polls=$((polls + 1))
        done
        kill "$CLIENT_PID" 2>/dev/null || true
        exit 1
    ) &
    WATCHDOG_PID=$!
    wait "$WATCHDOG_PID"
    watchdog_status=$?
    WATCHDOG_PID=""
    [ "$watchdog_status" -eq 0 ] || fail "wayland-info client did not exit in time"
    wait "$CLIENT_PID"
    client_status=$?
    CLIENT_PID=""
    [ "$client_status" -eq 0 ] || fail "wayland-info exited $client_status"
    note "WAYLAND_CLIENT_OK"
}

# Signal the saved compositor PID and demand a clean exit inside the bound.
# A watchdog SIGKILL is a failure, never a pass.
shutdown_compositor() {
    sig="$1"
    kill "-$sig" "$COMPOSITOR_PID" 2>/dev/null || fail "$sig: could not signal compositor pid=$COMPOSITOR_PID"
    (
        polls=0
        while [ "$polls" -lt "$SHUTDOWN_POLLS" ]; do
            proc_alive "$COMPOSITOR_PID" || exit 0
            sleep 0.1
            polls=$((polls + 1))
        done
        kill -KILL "$COMPOSITOR_PID" 2>/dev/null || true
        exit 1
    ) &
    WATCHDOG_PID=$!
    wait "$WATCHDOG_PID"
    watchdog_status=$?
    WATCHDOG_PID=""
    wait "$COMPOSITOR_PID"
    compositor_status=$?
    COMPOSITOR_PID=""
    [ "$watchdog_status" -eq 0 ] || fail "$sig: compositor did not exit in time (forced SIGKILL)"
    [ "$compositor_status" -eq 0 ] || fail "$sig: compositor exited with status $compositor_status"
}

# Whole log at signal time: one live launcher, nothing shut down yet.
validate_pre_signal() {
    for marker in '^BOARD_DRM_FATAL' '^BOARD_SHUTDOWN' '^LAUNCHER_REAPED' '^BOARD_DRM_TEARDOWN'; do
        [ "$(count_in "$marker" "$COMPOSITOR_LOG")" -eq 0 ] || fail "$1: $marker present before signal"
    done
    [ "$(count_in '^LAUNCHER_SPAWNED pid=[0-9][0-9]* index=0 ' "$COMPOSITOR_LOG")" -eq 1 ] || \
        fail "$1: expected exactly one LAUNCHER_SPAWNED index=0 before signal"
}

# Only the log suffix written after the signal counts.
validate_post_signal() {
    sig="$1"
    suffix="$RUN_DIR/$tag.suffix"
    tail -n "+$((pre_lines + 1))" "$COMPOSITOR_LOG" > "$suffix"
    [ "$(count_in '^LAUNCHER_SPAWNED ' "$COMPOSITOR_LOG")" -eq 1 ] || fail "$sig: launcher restarted"
    [ "$(count_in '^BOARD_DRM_FATAL' "$suffix")" -eq 0 ] || fail "$sig: BOARD_DRM_FATAL during shutdown"
    shutdown_pat='^BOARD_SHUTDOWN signal$'
    reaped_pat='^LAUNCHER_REAPED signal=[0-9-]* code=[0-9-]* index=0 '
    teardown_pat='^BOARD_DRM_TEARDOWN connector='
    for marker in "$shutdown_pat" "$reaped_pat" "$teardown_pat"; do
        [ "$(count_in "$marker" "$suffix")" -eq 1 ] || fail "$sig: expected exactly one '$marker' after signal"
    done
    shutdown_line=$(line_of "$shutdown_pat" "$suffix")
    reaped_line=$(line_of "$reaped_pat" "$suffix")
    teardown_line=$(line_of "$teardown_pat" "$suffix")
    { [ "$shutdown_line" -lt "$reaped_line" ] && [ "$reaped_line" -lt "$teardown_line" ]; } || \
        fail "$sig: shutdown markers out of order"
    printf 'RUN_%s %s\n' "$sig" "$(sed -n "${reaped_line}p" "$suffix")" >> "$PROOF"
    printf 'RUN_%s %s\n' "$sig" "$(sed -n "${teardown_line}p" "$suffix")" >> "$PROOF"
}

# One independent compositor run: start, prove it up, signal it, prove the
# clean shutdown. Private log, socket and PIDs; seatd is never touched.
run_signal() {
    sig="$1"
    case "$sig" in
        TERM) tag=term ;;
        INT) tag=int ;;
        *) fail "unsupported signal $sig" ;;
    esac
    runtime="$RUN_DIR/$tag"
    COMPOSITOR_LOG="$RUN_DIR/$tag.log"
    CLIENT_LOG="$RUN_DIR/$tag.client.log"
    mkdir -p "$runtime"
    chmod 0700 "$runtime"
    : > "$COMPOSITOR_LOG"
    : > "$CLIENT_LOG"

    XDG_RUNTIME_DIR="$runtime"
    export XDG_RUNTIME_DIR
    WAYLAND_DISPLAY=albox-compositor-0
    export WAYLAND_DISPLAY
    LIBSEAT_BACKEND=seatd
    export LIBSEAT_BACKEND
    unset ALBOX_BOARD_CLIENT

    for candidate in /run/seatd.sock /tmp/seatd.sock; do
        if [ -S "$candidate" ]; then
            SEATD_SOCK="$candidate"
            export SEATD_SOCK
            detail "SEATD_SOCK=$SEATD_SOCK"
            break
        fi
    done

    "$compositor" > "$COMPOSITOR_LOG" 2>&1 &
    COMPOSITOR_PID=$!
    note "COMPOSITOR_STARTED run=$sig pid=$COMPOSITOR_PID"

    polls=0
    while [ "$polls" -lt 100 ] && [ ! -S "$runtime/albox-compositor-0" ]; do
        proc_alive "$COMPOSITOR_PID" || fail "$sig: compositor exited before opening Wayland socket"
        sleep 0.1
        polls=$((polls + 1))
    done
    [ -S "$runtime/albox-compositor-0" ] || fail "$sig: Wayland socket was not created"

    wait_for_marker 'BOARD_DRM_HDMI connector=' 100
    [ "$(count_in 'BOARD_DRM_FATAL initialize HDMI output:' "$COMPOSITOR_LOG")" -eq 0 ] || \
        fail "$sig: compositor rejected the HDMI plane format"
    wait_for_marker 'BOARD_DRM_MODE connector=' 100
    note "KMS_MODE_OK run=$sig $(grep 'BOARD_DRM_MODE connector=' "$COMPOSITOR_LOG" | sed -n 1p)"
    wait_for_marker '^LAUNCHER_SPAWNED pid=[0-9][0-9]* index=0 ' 100
    launcher_pid=$(sed -n 's/^LAUNCHER_SPAWNED pid=\([0-9][0-9]*\) index=0 .*/\1/p' "$COMPOSITOR_LOG")
    note "LAUNCHER_SPAWNED_OK run=$sig pid=$launcher_pid"

    probe_client
    proc_alive "$COMPOSITOR_PID" || fail "$sig: compositor exited after client"
    seatd_running || fail "$sig: seatd exited during smoke"
    validate_pre_signal "$sig"

    pre_lines=$(wc -l < "$COMPOSITOR_LOG")
    shutdown_compositor "$sig"
    validate_post_signal "$sig"
    ! proc_alive "$launcher_pid" || fail "$sig: launcher pid=$launcher_pid still alive"
    [ ! -e "$runtime/albox-compositor-0" ] || fail "$sig: compositor socket still present"
    seatd_running || fail "$sig: seatd gone after shutdown"
    note "RUN_${sig}_PASSED"
}

# Success markers appear only after BOTH runs pass.
run_shutdown_checks() {
    PROOF="$RUN_DIR/proof"
    : > "$PROOF"
    run_signal TERM
    run_signal INT
    cat "$PROOF"
    note "SHUTDOWN_SIGTERM_OK"
    note "SHUTDOWN_SIGINT_OK"
}

start_and_probe() {
    if pidof simple-graphics-controller >/dev/null 2>&1; then
        fail "simple-graphics-controller holds DRM; stop it by hand, then rerun"
    fi
    start_seatd
    run_shutdown_checks
}

trap cleanup EXIT INT TERM

# Host fixtures source the functions above without running the board flow.
if [ "${SMOKE_SOURCE_ONLY:-}" = "1" ]; then
    return 0
fi

check_build
mkdir -p "$RUN_DIR" || exit 1
chmod 0700 "$RUN_DIR" || exit 1
: > "$DETAILS" || exit 1
preflight
start_and_probe

note "COMPOSITOR_LINK_START_OK build=$EXPECTED_BUILD"
exit 0
