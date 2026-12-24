#!/bin/sh
# The launcher waits for the socket of simple-graphics-controller before it starts.
set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
SERVICE=$HERE/../files/albox-launcher.initd
OPENRC_RUN=$HERE/../../../recipes-init/openrc/tests/openrc_run.sh

SCRATCH=$(mktemp -d)
trap 'rm -rf "$SCRATCH"' EXIT
printf '0000000000000000: 00000002 00000000 00010000 0001 01 12345 @sgc\n' > "$SCRATCH/ready"
printf '0000000000000000: 00000002 00000000 00010000 0001 01 12345 @sgc-other\n' > "$SCRATCH/other"
: > "$SCRATCH/empty"

fail() { echo "FAIL: $*" >&2; exit 1; }
run() {
	SGC_PROC_UNIX=$SCRATCH/$1 SGC_WAIT_ATTEMPTS=2 SGC_WAIT_INTERVAL=0.01 \
		busybox sh "$OPENRC_RUN" "$SERVICE" "$2" 2>"$SCRATCH/err"
}

run ready start | grep -q '^run /usr/bin/albox-launcher' || fail 'did not start'
echo 'PASS: starts once the socket exists'

for sockets in empty other; do
	if run "$sockets" start > "$SCRATCH/out"; then
		fail "started without the socket ($sockets)"
	fi
	grep -q '^run ' "$SCRATCH/out" && fail "started the daemon ($sockets)"
	grep -q 'has no socket @sgc' "$SCRATCH/err" || fail "no message ($sockets)"
done
echo 'PASS: refuses without the socket'

run ready depend | grep -qx 'need simple-graphics-controller' || fail 'does not need the controller'
echo 'PASS: needs simple-graphics-controller'

echo 'ALL_PASS'
