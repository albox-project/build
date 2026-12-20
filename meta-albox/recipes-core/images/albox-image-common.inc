ALBOX_ROOTFS_FSTYPE ??= "ext4"
inherit core-image

CORE_IMAGE_BASE_INSTALL = "packagegroup-core-boot"

IMAGE_INSTALL:append = " tzdata e2fsprogs-resize2fs init-ifupdown busybox-udhcpc ca-certificates wireless-regdb-static"
IMAGE_INSTALL:append:rpi = " kernel-modules"
IMAGE_INSTALL:append:solovox-z8pro = " firmware-aic8800"
IMAGE_INSTALL:append:solovox-z8pro = " grow-data"
IMAGE_INSTALL:append:solovox-z8pro = " albox-nftables"

# The former MP image/reset/feed recipes were removed at commit b5d2c83adf7ffc759bd114d2d826e2b112329ce3 (T789-C2); restore them from git history if needed.
# Developer graphics images use the shared early boot and overlay implementation.
FILESEXTRAPATHS:prepend:solovox-z8pro := "${@os.path.dirname(d.getVar('FILE'))}/files:"
ALBOX_OVERLAY_FILES_DIR = "${@os.path.dirname(d.getVar('FILE'))}/files"
SRC_URI:append:solovox-z8pro = " file://albox-root-mount-policy file://albox-overlay-lower-id.py file://albox-overlay-opkg"
ALBOX_OVERLAY_ENABLED = "${@'1' if d.getVar('MACHINE') == 'solovox-z8pro' and d.getVar('ALBOX_BOOT_PROFILE') == 'dev' else ''}"
ALBOX_OVERLAY_ID_SLOT = "${@'duo' if d.getVar('ALBOX_ROOTFS_LAYOUT') == 'duo' else 'single'}"
ALBOX_OVERLAY_ROOTFS_POSTPROCESS = "${@'albox_overlay_rootfs;' if d.getVar('ALBOX_OVERLAY_ENABLED') else ''}"
ROOTFS_POSTPROCESS_COMMAND:append = " ${ALBOX_OVERLAY_ROOTFS_POSTPROCESS}"

# Record the lower ID while constructing rootfs. Mutating IMAGE_ROOTFS from
# IMAGE_PREPROCESS_COMMAND makes do_image alter an input to its own basehash.
ROOTFS_POSTPROCESS_COMMAND:append = " ${@'albox_overlay_write_lower_id;' if d.getVar('ALBOX_OVERLAY_ENABLED') else ''}"
do_rootfs[file-checksums] += "${ALBOX_OVERLAY_FILES_DIR}/albox-overlay-lower-id.py:True"
do_rootfs[file-checksums] += "${@'${ALBOX_OVERLAY_FILES_DIR}/albox-overlay-opkg:True' if d.getVar('ALBOX_OVERLAY_ENABLED') else ''}"
do_rootfs[vardeps] += "ALBOX_OVERLAY_ID_SLOT ALBOX_OVERLAY_ENABLED"

python albox_overlay_install_opkg_guard() {
    import os

    root = d.getVar('IMAGE_ROOTFS')
    wrapper = os.path.join(root, 'usr/bin/opkg')
    real_dir = os.path.join(root, 'usr/libexec/albox-overlay')
    real = os.path.join(real_dir, 'opkg')
    if not os.path.isfile(wrapper):
        bb.fatal('Overlay opkg binary missing')
    os.makedirs(real_dir, exist_ok=True)
    os.replace(wrapper, real)
    source = os.path.join(d.getVar('ALBOX_OVERLAY_FILES_DIR'), 'albox-overlay-opkg')
    with open(source, 'rb') as stream:
        data = stream.read()
    with open(wrapper, 'wb') as stream:
        stream.write(data)
    os.chmod(wrapper, 0o755)
}
ROOTFS_POSTPROCESS_COMMAND:append = " ${@'albox_overlay_install_opkg_guard;' if d.getVar('ALBOX_OVERLAY_ENABLED') else ''}"

albox_overlay_write_lower_id() {
	install -d -m 0755 "${IMAGE_ROOTFS}/etc/albox-platform"
	helper="${ALBOX_OVERLAY_FILES_DIR}/albox-overlay-lower-id.py"
	id=$(python3 "$helper" "${IMAGE_ROOTFS}" "${ALBOX_OVERLAY_ID_SLOT}") || bbfatal "Overlay lower ID hash failed"
	printf '%s\n' "$id" > "${IMAGE_ROOTFS}/etc/albox-platform/overlay-lower-id" || bbfatal "Cannot write overlay lower ID"
	if [ -n "$REPRODUCIBLE_TIMESTAMP_ROOTFS" ]; then
		touch -h --date=@"$REPRODUCIBLE_TIMESTAMP_ROOTFS" "${IMAGE_ROOTFS}/etc/albox-platform/overlay-lower-id"
	fi
}

albox_overlay_rootfs() {
	root="${IMAGE_ROOTFS}"
	inittab="$root/etc/inittab"
	fstab="$root/etc/fstab"
	profile="$root/etc/albox-platform/boot-profile"
	install -d -m 0755 "$root/etc/albox-platform"
	[ "${ALBOX_OVERLAY_ENABLED}" = 1 ] || bbfatal "Overlay rootfs hook ran without an overlay profile"
	[ "${ALBOX_BOOT_PROFILE}" = dev ] || bbfatal "Invalid overlay boot profile"
	[ -f "$inittab" ] && [ -f "$fstab" ] || bbfatal "Overlay image requires inittab and fstab"
	for entry in '::sysinit:/bin/mount -t proc proc /proc' '::sysinit:/bin/mount -t sysfs sysfs /sys' '::sysinit:/bin/mount -t devtmpfs devtmpfs /dev'; do
		[ "$(grep -Fxc "$entry" "$inittab")" -eq 1 ] || bbfatal "Overlay BusyBox mount anchor changed: $entry"
		sed -i "\\|^$entry$|d" "$inittab"
	done
	ro_count=$(grep -Fxc '::sysinit:/bin/mount -o remount,ro /' "$inittab" || true)
	rw_count=$(grep -Fxc '::sysinit:/bin/mount -o remount,rw /' "$inittab" || true)
	{ [ "$ro_count" -eq 1 ] && [ "$rw_count" -eq 0 ]; } || { [ "$ro_count" -eq 0 ] && [ "$rw_count" -eq 1 ]; } || bbfatal "Overlay BusyBox root remount anchor changed"
	[ "$(grep -Fxc '::sysinit:/bin/mount -a' "$inittab")" -eq 1 ] || bbfatal "Overlay BusyBox mount -a anchor changed"
	sed -i 's|^::sysinit:/bin/mount -o remount,r[ow] /$|::sysinit:/sbin/albox-root-mount-policy|' "$inittab"
	awk -v root_type="${ALBOX_ROOTFS_FSTYPE}" '
		BEGIN { root=0; data=0; tmp=0 }
		/^[[:space:]]*#/ { print; next }
		NF >= 6 && $2 == "/" { if ($3 != root_type) exit 1; $4="noauto,ro"; $5=0; $6=0; root++ }
		NF >= 6 && $2 == "/mnt/data" { if ($3 != "ext4") exit 1; $4="defaults,noauto,nodev,nosuid"; data++ }
		NF >= 6 && $2 == "/tmp" { if ($3 != "tmpfs") exit 1; tmp++ }
		{ print }
		END {
			if (root != 1 || data != 1 || tmp > 1) exit 1
			if (tmp == 0) print "tmpfs /tmp tmpfs mode=1777,nodev,nosuid 0 0"
		}
	' "$fstab" > "$fstab.overlay" || bbfatal "Overlay fstab anchors changed"
	mv "$fstab.overlay" "$fstab"
	printf '%s\n' "${ALBOX_BOOT_PROFILE}" > "$profile" || bbfatal "Cannot write boot profile"
	install -d "$root/sbin" "$root/mnt/data" "$root/mnt/albox-lower" "$root/opt/apps" "$root/home" "$root/root" "$root/tmp" "$root/proc" "$root/sys" "$root/dev/pts" "$root/run"
	ln -snf /run/resolv.conf "$root/etc/resolv.conf"
	install -m 0755 "${ALBOX_OVERLAY_FILES_DIR}/albox-root-mount-policy" "$root/sbin/albox-root-mount-policy"
	[ -e "$root/dev/console" ] || mknod -m 600 "$root/dev/console" c 5 1
}
