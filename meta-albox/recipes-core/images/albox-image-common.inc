# Board capabilities. A BSP machine configuration sets them; the values here
# are for a board that has none. Never test MACHINE or use a machine override
# in the shared images.
#   ALBOX_OVERLAY_SUPPORTED       "1": the BSP boots the shared overlay initramfs
#   ALBOX_GRAPHICS_ROOTFS_FSTYPE  root filesystem of albox-image-graphics
#   ALBOX_SGC_SUPPORTED           "1": simple-graphics-controller runs on the board
#   ALBOX_BLUETOOTH_SUPPORTED     "1": the kernel and firmware bring Bluetooth up
#   ALBOX_BOOT_SPLASH_SUPPORTED   "1": gate tty1 getty until the compositor stops
#   ALBOX_BOX_NAME                short board name appended to the shell prompt
ALBOX_OVERLAY_SUPPORTED ??= ""
ALBOX_GRAPHICS_ROOTFS_FSTYPE ??= "ext4"
ALBOX_SGC_SUPPORTED ??= ""
ALBOX_BLUETOOTH_SUPPORTED ??= ""
ALBOX_BOOT_SPLASH_SUPPORTED ??= ""
ALBOX_BOX_NAME ??= ""

ALBOX_ROOTFS_FSTYPE ??= "ext4"
# An image asks for the overlay with "dev"; it gets it if the board supports it.
ALBOX_BOOT_PROFILE ??= ""
ALBOX_OVERLAY_ENABLED = "${@'1' if d.getVar('ALBOX_OVERLAY_SUPPORTED') == '1' and d.getVar('ALBOX_BOOT_PROFILE') == 'dev' else ''}"
# The overlay boot has its own read-only root policy.
IMAGE_FEATURES:remove = "${@'read-only-rootfs' if d.getVar('ALBOX_OVERLAY_ENABLED') else ''}"

inherit core-image
require recipes-core/images/albox-image-layout.inc

CORE_IMAGE_BASE_INSTALL = "packagegroup-core-boot"

IMAGE_INSTALL:append = " tzdata e2fsprogs-resize2fs init-ifupdown busybox-udhcpc ca-certificates wireless-regdb-static albox-nftables"
IMAGE_INSTALL:append:rpi = " kernel-modules"

# The former MP image/reset/feed recipes were removed at commit b5d2c83adf7ffc759bd114d2d826e2b112329ce3 (T789-C2); restore them from git history if needed.
# Developer graphics images use the shared early boot and overlay implementation.
FILESEXTRAPATHS:prepend := "${@os.path.dirname(d.getVar('FILE'))}/files:"
ALBOX_OVERLAY_FILES_DIR = "${@os.path.dirname(d.getVar('FILE'))}/files"
SRC_URI:append = "${@' file://albox-root-mount-policy file://albox-overlay-lower-id.py file://albox-overlay-opkg' if d.getVar('ALBOX_OVERLAY_ENABLED') else ''}"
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

albox_install_profile_prompt() {
	image_name="${IMAGE_BASENAME}"
	image_short="${image_name#albox-image-}"
	box_short="${ALBOX_BOX_NAME}"
	tag=""
	[ -n "$image_short" ] && tag="${tag}-${image_short}"
	[ -n "$box_short" ] && tag="${tag}-${box_short}"
	install -d -m 0755 "${IMAGE_ROOTFS}${sysconfdir}/profile.d"
	cat <<'EOF' | sed "s|@ALBOX_PROMPT_TAG@|${tag}|g" > "${IMAGE_ROOTFS}${sysconfdir}/profile.d/albox-prompt.sh"
if [ -n "$PS1" ]; then
	_albox_tag="@ALBOX_PROMPT_TAG@"
	if [ -r /etc/albox-platform/build ]; then
		IFS= read -r _albox_build < /etc/albox-platform/build 2>/dev/null || true
		[ -n "$_albox_build" ] && _albox_tag="${_albox_tag}-${_albox_build}"
	fi
	PS1='\u@\h'"${_albox_tag}"':\w\$ '
	unset _albox_tag _albox_build
fi
EOF
	chmod 0644 "${IMAGE_ROOTFS}${sysconfdir}/profile.d/albox-prompt.sh"
}
ROOTFS_POSTPROCESS_COMMAND += " albox_install_profile_prompt;"
do_rootfs[vardeps] += "ALBOX_BOX_NAME IMAGE_BASENAME albox_install_profile_prompt"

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
	# OpenRC mounts everything; its root service runs the mount policy below.
	grep -Fqx '::sysinit:/sbin/openrc boot' "$inittab" || bbfatal "Overlay image does not boot with OpenRC"
	grep -Fq /sbin/albox-root-mount-policy "$root/etc/init.d/root" || bbfatal "Overlay root service changed"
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
