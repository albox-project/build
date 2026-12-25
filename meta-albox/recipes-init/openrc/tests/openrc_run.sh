# Runs one command of an OpenRC service script without OpenRC, for the tests.
#
#   busybox sh openrc_run.sh SERVICE start|stop|depend|...
#
# Prints what the script asks OpenRC to do: "need X", "checkpath ...", and
# "run COMMAND ARGS" where the script leaves start or stop to OpenRC.
# The caller rewrites absolute paths in a copy of the script.

ebegin() { :; }
eend() { [ "${1:-0}" -eq 0 ] || { [ -z "$2" ] || echo "$2" >&2; }; return "${1:-0}"; }
einfo() { echo "$*" >&2; }
ewarn() { echo "$*" >&2; }
eerror() { echo "$*" >&2; }

need() { for s in "$@"; do echo "need $s"; done; }
use() { for s in "$@"; do echo "use $s"; done; }
want() { for s in "$@"; do echo "want $s"; done; }
after() { for s in "$@"; do echo "after $s"; done; }
before() { for s in "$@"; do echo "before $s"; done; }
provide() { for s in "$@"; do echo "provide $s"; done; }
keyword() { :; }

# mountinfo -q DIR: is DIR one of $MOUNTPOINTS?
mountinfo() { case " $MOUNTPOINTS " in *" $2 "*) ;; *) return 1 ;; esac; }
fstabinfo() { echo "$FSTAB_ROOT_OPTIONS"; }

# Does everything but change the owner.
checkpath() {
	echo "checkpath $*"
	local kind= mode=
	while [ $# -gt 1 ]; do
		case $1 in
		-d|-f|-p) kind=$1 ;;
		-m) mode=$2; shift ;;
		-o) shift ;;
		esac
		shift
	done
	case $kind in
	-d) mkdir -p "$1" ;;
	-f) : >> "$1" ;;
	-p) [ -p "$1" ] || mkfifo "$1" ;;
	esac
	chmod "$mode" "$1"
}

supervise_stop() { echo "supervise_stop"; }
start() { echo "run $command $command_args"; }
stop() { echo "stop $command"; }

service=$1
RC_SVCNAME=${service##*/}
RC_SVCNAME=${RC_SVCNAME%.initd}
RC_CMD=$2
. "$service"
# Lets a test replace commands. Functions, because a BusyBox built with
# FEATURE_SH_STANDALONE runs its own applets whatever PATH says.
[ -z "$STUBS" ] || . "$STUBS"

if [ "$RC_CMD" = settings ]; then
	for name in supervisor command command_args command_user command_background \
		pidfile retry respawn_delay respawn_max respawn_period supervise_daemon_args \
		output_logger error_logger; do
		eval "echo \"$name=\$$name\""
	done
	exit
fi
if command -v "${RC_CMD}_pre" >/dev/null; then
	"${RC_CMD}_pre" || exit
fi
"$RC_CMD" || exit
if command -v "${RC_CMD}_post" >/dev/null; then
	"${RC_CMD}_post" || exit
fi
