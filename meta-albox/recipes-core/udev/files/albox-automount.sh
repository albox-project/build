#!/bin/sh
# Mount a filesystem that udev found at /run/media/<device>, and unmount it
# when the device goes away. Run by 90-albox.rules.
# udev gives a RUN program no PATH.
PATH=/sbin:/bin:/usr/sbin:/usr/bin
AUTOMOUNT=y
AUTOMOUNT_ROOT=/run/media

DEVICE=${DEVNAME#/dev/}
[ -n "$DEVICE" ] || exit 0
MOUNTPOINT=$AUTOMOUNT_ROOT/$DEVICE

case "$ACTION" in
	add)
		# A machine turns this off for its own partitions here.
		[ ! -f /etc/default/automount ] || . /etc/default/automount
		[ "$AUTOMOUNT" != n ] || exit 0
		if grep -q "^/dev/$DEVICE " /proc/mounts; then
			exit 0
		fi
		# The root filesystem can be listed as /dev/root.
		ROOTDEV=$(awk '$5 == "/" { print $3 }' /proc/self/mountinfo)
		if [ "$(readlink "/sys/dev/block/$ROOTDEV" | sed 's|.*/||')" = "$DEVICE" ]; then
			exit 0
		fi
		mkdir -p "$MOUNTPOINT"
		mount -t auto "/dev/$DEVICE" "$MOUNTPOINT" || rmdir "$MOUNTPOINT"
		;;
	remove)
		# Only what this script mounted.
		if grep -q "^/dev/$DEVICE $MOUNTPOINT " /proc/mounts; then
			umount "$MOUNTPOINT" && rmdir "$MOUNTPOINT"
		fi
		;;
esac
exit 0
