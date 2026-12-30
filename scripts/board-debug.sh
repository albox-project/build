#!/bin/sh
# Host-side control of the on-board debug logs (see docs/board-debug.md).
#
#   ALBOX_BOARD=<host> scripts/board-debug.sh enable|disable|clear|status
#   ALBOX_BOARD=<host> scripts/board-debug.sh keys "<names>"
#   ALBOX_BOARD=<host> scripts/board-debug.sh logs [ERE]
#   ALBOX_BOARD=<host> scripts/board-debug.sh pkg-install FILE.ipk
#   ALBOX_BOARD=<host> scripts/board-debug.sh pkg-list|pkg-reset
#
# pkg-* handle developer packages in the overlay upper of a debug-capable
# image (exit 0 ok, 1 refused or failed, 2 usage); pkg-install needs ar, tar,
# zstd and sha256sum on the host.
#
# The board runs BusyBox only: everything on it is plain POSIX sh; filtering
# and sorting happen on the host.

DEBUG_DIR=${DEBUG_DIR:-/run/albox-debug}
KEYS_DIR=/run/albox-debug-keys
MARKER=/etc/albox/debug-capable
UID_MAP=${UID_MAP:-/mnt/data/albox-spawn/uids}
SYSTEM_PREF=${SYSTEM_PREF:-/etc/albox-preference/system.toml}
# file:owner pairs; registry.log is intentionally absent.
LOG_SPECS="compositor:albox-compositor dispatcher:albox-sys launcher:mapped spawn:root keys:root"

usage() {
    cat >&2 <<EOF
usage: ALBOX_BOARD=<host> $0 enable|disable|clear|status
       ALBOX_BOARD=<host> $0 keys "<names>"
       ALBOX_BOARD=<host> $0 logs [ERE]
       ALBOX_BOARD=<host> $0 pkg-install FILE.ipk
       ALBOX_BOARD=<host> $0 pkg-list|pkg-reset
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
        if [ "$name" = launcher ]; then
            out="$out { id=\$(awk '/^\[/{in_sec=(\$0==\"[\\\"boot.launcher_app_id\\\"]\"); next} in_sec && /^[[:space:]]*default[[:space:]]*=/{sub(/^[^\"]*\"/,\"\"); sub(/\".*\$/,\"\"); print; exit}' $SYSTEM_PREF 2>/dev/null); [ -n \"\$id\" ] || id=com.albox.app.launcher; uid=\$(awk -F'\\t' -v id=\"\$id\" '\$1==id{print \$2; exit}' $UID_MAP 2>/dev/null); case \$uid in ''|*[!0-9]*) echo \"warning: no valid launcher uid for \$id in $UID_MAP; skipping $f\" >&2 ;; *) if [ \"\$uid\" -ge 10000 ] && [ \"\$uid\" -le 59999 ]; then touch $f && chown \"\$uid:\$uid\" $f && chmod 0600 $f || exit 1; else echo \"warning: launcher uid \$uid out of range for \$id in $UID_MAP; skipping $f\" >&2; fi ;; esac; } &&"
        else
            out="$out touch $f && chown $owner:$owner $f && chmod 0600 $f &&"
        fi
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

# Package paths that pkg-install refuses, anchored at the package root: first
# persistent storage outside the upper (reset would not undo it), then what
# console login, ssh and the network need.
PKG_REFUSE='^\./((boot|home|root|mnt|opt/apps|etc/dropbear)/|s?bin/(init|sh|getty|login|mount|busybox)(\..*)?$|lib/ld-musl|usr/lib/libc\.so$|usr/sbin/(ttyrun$|dropbear)|usr/bin/opkg$|etc/(inittab|fstab|passwd|group|shadow|securetty|login\..*|nftables\.conf)$|etc/network/|s?bin/(openrc(-run)?|supervise-daemon|start-stop-daemon)$|lib/rc/|etc/runlevels/(sysinit|boot|shutdown)/|etc/init\.d/(root|sysfs|devfs|udev|udev-trigger|udev-settle|localmount|volatiles|networking|nftables|dropbear)$)'

# Prefix of every remote pkg script. The marker is read from the read-only
# lower, so creating it on the running board does not open this path.
pkg_guard() {
    echo "MARKER=$MARKER"
    cat <<'EOF'
fail() { echo "pkg: $*" >&2; exit 1; }
L=/mnt/albox-lower
[ -f "$L$MARKER" ] && [ ! -L "$L$MARKER" ] || fail "refused: image is not debug-capable"
id=$(cat $L/etc/albox-platform/overlay-lower-id)
up=$(awk '$2 == "/" && $3 == "overlay" { n = split($4, o, ","); for (i = 1; i <= n; i++) if (sub(/^upperdir=\/data\//, "", o[i])) print o[i] }' /proc/mounts)
case $up in overlay/root/*/ids/"$id"/upper) ;; *) fail "refused: / is not the expected overlay" ;; esac
up=/mnt/data/$up
[ -d "$up" ] || fail "reset is pending: reboot the board"
EOF
}

pkg_refuse() {
    echo "pkg: refused: $*" >&2
    exit 1
}

# pkg_check FILE DIR: unpack on the host, refuse what must not reach the board,
# and leave pkg.ipk, sums and links in DIR for the install.
pkg_check() {
    d=$2
    cp -- "$1" "$d/pkg.ipk" && mkdir "$d/control" "$d/root" &&
        (cd "$d" && ar x pkg.ipk) &&
        tar -xf "$d"/control.tar.* -C "$d/control" &&
        tar -tvf "$d"/data.tar.* >"$d/listing" || pkg_refuse "unreadable ipk"
    # Device nodes, fifos, setuid, setgid: checked before data is unpacked.
    if grep -E '^([bcp]|...[sS]|......[sS])' "$d/listing" >&2; then
        pkg_refuse "device node, fifo, setuid or setgid entry"
    fi
    tar -xf "$d"/data.tar.* -C "$d/root" &&
        (cd "$d/root" && find . ! -type d) >"$d/paths" || pkg_refuse "unreadable ipk"
    : >"$d/alternatives"
    if [ -f "$d/control/postinst" ]; then
        sed -n 's|.*update-alternatives  *--install  *\(/[^ ]*\).*|.\1|p' \
            "$d/control/postinst" >"$d/alternatives" || pkg_refuse "unreadable ipk"
    fi
    if cat "$d/paths" "$d/alternatives" | grep -E -- "$PKG_REFUSE" >&2; then
        pkg_refuse "the package touches the paths above"
    fi
    (cd "$d/root" && find . -type f -exec sha256sum {} + >../sums &&
        find . -type l -printf '%l\t%p\n' >../links) || pkg_refuse "unreadable ipk"
    sed -n 's|^\./etc/|pkg: ships &|p' "$d/paths"
}

cmd_pkg_install() {
    [ -f "$1" ] && [ -r "$1" ] || { echo "pkg: cannot read file: $1" >&2; usage; return 2; }
    tmpdir=$(mktemp -d) || return 1
    trap 'rm -rf "$tmpdir"' EXIT
    trap 'exit 1' HUP INT TERM
    pkg_check "$1" "$tmpdir"
    remote=$(pkg_guard; cat <<'EOF'
# BusyBox ash skips the EXIT trap when a signal kills it, which would leave a
# bind of the live root under /tmp.
trap 'exit 1' HUP INT TERM PIPE
t=$(mktemp -d /tmp/pkg.XXXXXX) && mkdir "$t/root" || exit 1
# Never rm -r here: if the umount failed it would delete the live root.
trap 'umount "$t/root" 2>/dev/null; rm -f "$t/sums" "$t/links" "$t/pkg.ipk"; rmdir "$t/root" "$t"' EXIT
tar -xf - -C "$t" && [ -f "$t/pkg.ipk" ] || fail "short transfer; nothing was installed"
/usr/libexec/albox-overlay/opkg install --force-reinstall "$t/pkg.ipk"; rc=$?
sync
mount --bind / "$t/root" || fail "cannot verify; the board may be changed: run pkg-list or pkg-reset"
bad=$( {
	[ ! -s "$t/sums" ] || chroot "$t/root" sha256sum -c < "$t/sums" 2>/dev/null || echo "sha256sum: exit $?"
	chroot "$t/root" sh -c 'tab=$(printf "\t"); while IFS=$tab read -r want p; do [ "$(readlink "$p")" = "$want" ] || echo "$p: link"; done; echo done' < "$t/links"
} | grep -v ': OK$')
[ "$bad" = done ] || { echo "NOT on the root as shipped:"; echo "$bad"; rc=1; } >&2
[ $rc -eq 0 ] || fail "install failed or incomplete; the board may be changed: run pkg-list or pkg-reset"
echo "pkg: installed. Running processes keep the old files until a reboot; nothing was restarted."
EOF
    )
    # pkg.ipk is last, so a cut transfer can leave a partial one on the board:
    # tar's exit status, not the file's presence, proves a complete transfer.
    tar -cf - -C "$tmpdir" sums links pkg.ipk | board_ssh "$remote" || return 1
}

cmd_pkg_list() {
    remote=$(pkg_guard; cat <<'EOF'
found=
for c in /mnt/data/overlay/root/*/ids/*/upper/var/lib/opkg/info/*.control; do
	[ -e "$c" ] || [ -L "$c" ] || continue
	found=1
	u=${c%/var/lib/opkg/info/*}
	p=${c##*/}; p=${p%.control}
	s=dormant; [ "$u" != "$up" ] || s=active
	if [ -c "$c" ]; then st=removed; else st=$(awk -v p="$p" '$1 == "Package:" { hit = ($2 == p) } hit && $1 == "Status:" { print $4; exit }' "$u/var/lib/opkg/status"); fi
	u=${u#/mnt/data/overlay/root/}
	echo "$s ${st:-unknown} $p ${u%/upper}"
done
[ -n "$found" ] || echo "no dev packages"
EOF
    )
    board_ssh "$remote" || return 1
}

cmd_pkg_reset() {
    echo "pkg-reset drops EVERYTHING written to / on the running image, not only packages."
    echo "Kept: /home, /root, /mnt/data (apps, databases) and the SSH host key."
    # The next boot deletes .stage.* and makes an empty upper.
    remote=$(pkg_guard; cat <<'EOF'
mv "${up%/upper}" "${up%/*/upper}/.stage.dev-reset" && sync && /sbin/reboot
EOF
    )
    board_ssh "$remote" || return 1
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
    pkg-install) [ $# -eq 2 ] || { usage; exit 2; }; cmd_pkg_install "$2" ;;
    pkg-list) [ $# -eq 1 ] || { usage; exit 2; }; cmd_pkg_list ;;
    pkg-reset) [ $# -eq 1 ] || { usage; exit 2; }; cmd_pkg_reset ;;
    *) usage; exit 2 ;;
esac
