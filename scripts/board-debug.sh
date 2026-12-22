#!/bin/sh
# Host-side control of the on-board debug logs (see docs/board-debug.md).
#
#   ALBOX_BOARD=<host> scripts/board-debug.sh enable|disable|clear|status
#   ALBOX_BOARD=<host> scripts/board-debug.sh keys "<names>"
#   ALBOX_BOARD=<host> scripts/board-debug.sh logs [ERE]
#
# The board runs BusyBox only: everything on it is plain POSIX sh; filtering
# and sorting happen on the host.

DEBUG_DIR=/run/albox-debug
KEYS_DIR=/run/albox-debug-keys
MARKER=/etc/albox/debug-capable
# file:owner pairs; registry.log is intentionally absent.
LOG_SPECS="compositor:albox-sys dispatcher:albox-sys launcher:albox spawn:root supervise:root keys:root"

usage() {
    cat >&2 <<EOF
usage: ALBOX_BOARD=<host> $0 enable|disable|clear|status
       ALBOX_BOARD=<host> $0 keys "<names>"
       ALBOX_BOARD=<host> $0 logs [ERE]
EOF
}

board_ssh() {
    ssh -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=no \
        -o UserKnownHostsFile=/dev/null root@"$ALBOX_BOARD" "$1"
}

# Remote commands that create each log with owner and mode 0600; touch never
# truncates, chown/chmod re-assert on an existing file.
precreate_cmd() {
    out=
    for spec in $LOG_SPECS; do
        name=${spec%%:*}
        owner=${spec##*:}
        f="$DEBUG_DIR/$name.log"
        out="$out touch $f && chown $owner:$owner $f && chmod 0600 $f &&"
    done
    printf '%s true' "$out"
}

remove_cmd() {
    out="rm -f"
    for spec in $LOG_SPECS; do
        out="$out $DEBUG_DIR/${spec%%:*}.log"
    done
    printf '%s' "$out"
}

cmd_enable() {
    board_ssh "mkdir -p $DEBUG_DIR && chown root:root $DEBUG_DIR && chmod 0755 $DEBUG_DIR && $(precreate_cmd)"
}

cmd_disable() {
    board_ssh "rm -rf $DEBUG_DIR"
}

cmd_clear() {
    board_ssh "[ -d $DEBUG_DIR ] || { echo 'debug dir missing: run enable first' >&2; exit 1; }; $(remove_cmd) && $(precreate_cmd)"
}

cmd_status() {
    reply=$(board_ssh "echo helper=\$(ps w | grep -c '[l]auncher-smoke-input --serve'); if [ -e $MARKER ]; then echo marker=present; else echo marker=absent; fi; if [ -d $DEBUG_DIR ]; then echo debug_dir=present; else echo debug_dir=absent; fi") || return 1
    helper=$(printf '%s\n' "$reply" | sed -n 's/^helper=//p')
    marker=$(printf '%s\n' "$reply" | sed -n 's/^marker=//p')
    dir=$(printf '%s\n' "$reply" | sed -n 's/^debug_dir=//p')
    echo "debug dir: ${dir:-unknown}"
    echo "marker $MARKER: ${marker:-unknown}"
    if [ "$marker" = absent ]; then
        echo "no key helper (image not debug-capable)"
    else
        echo "key helper processes: ${helper:-unknown}"
    fi
}

cmd_keys() {
    names=$1
    [ -n "$names" ] || { usage; return 2; }
    case $names in
        *[!A-Za-z0-9_=\ ]*) echo "keys: names may contain only letters, digits, _, = and spaces" >&2; return 2 ;;
    esac
    want=0
    for tok in $names; do
        case $tok in
            gap=*|quit|QUIT|Quit) ;;
            *) want=$((want + 2)) ;;
        esac
    done
    wait_s=$((10 + want))
    board_ssh "f=$DEBUG_DIR/keys.log; fifo=$KEYS_DIR/keys.fifo; [ -p \$fifo ] || { echo 'no key helper (image not debug-capable)' >&2; exit 3; }; start=\$(wc -l < \$f 2>/dev/null || echo 0); printf '%s\\n' '$names' > \$fifo; i=0; while [ \$i -lt $wait_s ]; do n=\$(tail -n +\$((start + 1)) \$f 2>/dev/null | grep -c KEYS_INJECT); [ \"\$n\" -ge $want ] && break; sleep 1; i=\$((i + 1)); done; tail -n +\$((start + 1)) \$f 2>/dev/null | grep KEYS_; [ \"\$n\" -ge $want ] || { echo 'keys: timed out waiting for KEYS_INJECT lines' >&2; exit 1; }"
}

cmd_logs() {
    re=${1:-.}
    for spec in $LOG_SPECS; do
        board_ssh "cat $DEBUG_DIR/${spec%%:*}.log 2>/dev/null" || :
    done | grep -E -- "$re" |
        awk '{ t = 0; if (match($0, /t_ms=[0-9]+/)) t = substr($0, RSTART + 5, RLENGTH - 5); print t "\t" $0 }' |
        sort -s -n -k1,1 | cut -f2-
}

if [ -z "${ALBOX_BOARD:-}" ]; then
    echo "ALBOX_BOARD is not set" >&2
    usage
    exit 2
fi

case ${1:-} in
    enable) cmd_enable ;;
    disable) cmd_disable ;;
    clear) cmd_clear ;;
    status) cmd_status ;;
    keys) cmd_keys "${2:-}" ;;
    logs) cmd_logs "${2:-}" ;;
    *) usage; exit 2 ;;
esac
