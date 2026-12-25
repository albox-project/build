# Shared Solovox image layout and early-boot wiring.
ALBOX_FLASH_INITRAMFS = "${DEPLOY_DIR_IMAGE}/albox-flash-initramfs-${MACHINE}.cpio.gz"
ALBOX_SINGLE_FLASH_PACKAGES = "${@'albox-flash util-linux-findmnt' if d.getVar('ALBOX_ROOTFS_LAYOUT') == 'single' else ''}"
ALBOX_SINGLE_FLASH_DEPEND = "${@'albox-flash-initramfs:do_image_complete' if d.getVar('ALBOX_ROOTFS_LAYOUT') == 'single' else ''}"
ALBOX_SINGLE_FLASH_POSTPROCESS = "${@'albox_install_flash_initramfs;' if d.getVar('ALBOX_ROOTFS_LAYOUT') == 'single' else ''}"
ALBOX_DUO_UPGRADE_PACKAGES = "${@'albox-upgrade' if d.getVar('ALBOX_ROOTFS_LAYOUT') == 'duo' else ''}"
ALBOX_DUO_WIC_DEPEND = "${@'u-boot-mkimage-native:do_populate_sysroot' if d.getVar('ALBOX_ROOTFS_LAYOUT') == 'duo' else ''}"
ALBOX_EXTLINUX_PREPROCESS = "${@'albox_install_extlinux;' if d.getVar('ALBOX_ROOTFS_LAYOUT') else ''}"
ALBOX_DUO_PREPROCESS = "${@'albox_set_duo_fstab;' if d.getVar('ALBOX_ROOTFS_LAYOUT') == 'duo' else ''}"
ALBOX_DUO_BOOT_METADATA = "${@'albox_install_duo_boot_metadata;' if d.getVar('ALBOX_ROOTFS_LAYOUT') == 'duo' else ''}"
ALBOX_OVERLAY_INITRAMFS_DEPEND = "${@'albox-overlay-initramfs:do_image_complete' if d.getVar('ALBOX_OVERLAY_ENABLED') else ''}"
ALBOX_OVERLAY_INITRAMFS_POSTPROCESS = "${@'albox_install_overlay_initramfs;' if d.getVar('ALBOX_OVERLAY_ENABLED') else ''}"
WIC_CREATE_EXTRA_ARGS:append:solovox-z8pro = "${@' --no-fstab-update' if d.getVar('ALBOX_ROOTFS_LAYOUT') == 'duo' else ''}"

IMAGE_INSTALL:append:solovox-z8pro = " ${ALBOX_SINGLE_FLASH_PACKAGES} ${ALBOX_DUO_UPGRADE_PACKAGES}"
# In an overlay image the initramfs grows the data partition, not a service.
IMAGE_INSTALL:append:solovox-z8pro = " grow-data ${@'' if d.getVar('ALBOX_OVERLAY_ENABLED') else 'grow-data-openrc'}"
do_rootfs[depends] += " ${ALBOX_SINGLE_FLASH_DEPEND} ${ALBOX_OVERLAY_INITRAMFS_DEPEND}"
do_image_wic[depends] += " ${ALBOX_DUO_WIC_DEPEND}"
ROOTFS_POSTPROCESS_COMMAND:prepend = "${ALBOX_EXTLINUX_PREPROCESS} ${ALBOX_DUO_PREPROCESS}"
ROOTFS_POSTPROCESS_COMMAND += " ${ALBOX_SINGLE_FLASH_POSTPROCESS} ${ALBOX_OVERLAY_INITRAMFS_POSTPROCESS} ${ALBOX_DUO_BOOT_METADATA} albox_record_build_stamp;"

albox_install_overlay_initramfs() {
	archive="${DEPLOY_DIR_IMAGE}/albox-overlay-initramfs-${MACHINE}.cpio.gz"
	[ -f "$archive" ] || bbfatal "Missing shared overlay initramfs: $archive"
	install -d ${IMAGE_ROOTFS}/boot
	install -m 0644 "$archive" ${IMAGE_ROOTFS}/boot/albox-overlay-initramfs.cpio.gz
	conf="${IMAGE_ROOTFS}/boot/extlinux/extlinux.conf"
	[ -f "$conf" ] || bbfatal "Overlay extlinux selector missing"
	awk '
		/^LABEL bsp([[:space:]]|-|$)/ { selected=1; initrd_seen=0; count++; print; next }
		/^LABEL / { selected=0 }
		selected && /^[[:space:]]*FDT / { if (initrd_seen) exit 1; print; print "  INITRD /boot/albox-overlay-initramfs.cpio.gz"; initrd_seen=1; initrd_count++; next }
		selected && /^[[:space:]]*INITRD / { exit 1 }
		selected && /^[[:space:]]*APPEND / { gsub(/ rw /, " ro "); if ($0 !~ / ro /) exit 1 }
		{ print }
		END { if (count < 1 || count > 2 || initrd_count != count) exit 1 }
	' "$conf" > "$conf.overlay" || bbfatal "Overlay extlinux anchor changed"
	mv "$conf.overlay" "$conf"
	# The initramfs grows the data partition; doing it under an overlay is refused.
	[ ! -e ${IMAGE_ROOTFS}/etc/init.d/grow-data ] || bbfatal "grow-data service in an overlay image"
}

# The kernel packages carry no boot menu: it depends on the disk layout.
albox_install_extlinux() {
	[ -f "${WORKDIR}/extlinux-${ALBOX_ROOTFS_LAYOUT}.conf" ] || bbfatal "Missing ${ALBOX_ROOTFS_LAYOUT} extlinux template"
	install -d ${IMAGE_ROOTFS}/boot/extlinux
	install -m 0644 "${WORKDIR}/extlinux-${ALBOX_ROOTFS_LAYOUT}.conf" ${IMAGE_ROOTFS}/boot/extlinux/extlinux.conf
	if [ "${ALBOX_ROOTFS_FSTYPE}" = squashfs ]; then
		[ "${ALBOX_ROOTFS_LAYOUT}" = duo ] || bbfatal "SquashFS rootfs requires duo"
		sed -i 's/rootfstype=ext4/rootfstype=squashfs/g' ${IMAGE_ROOTFS}/boot/extlinux/extlinux.conf
	fi
}

albox_install_duo_boot_metadata() {
	conf="${IMAGE_ROOTFS}/boot/extlinux/extlinux.conf"
	[ -f "$conf" ] || bbfatal "Missing duo extlinux.conf for boot metadata"
	meta="${IMAGE_ROOTFS}/boot/albox-slot-boot.env"
	awk '
		/^LABEL bsp-A$/ { in_a=1; next }
		/^LABEL / { in_a=0 }
		in_a && /^[[:space:]]*LINUX[[:space:]]+/ { kernel=$2 }
		in_a && /^[[:space:]]*FDT[[:space:]]+/ { fdt=$2 }
		in_a && /^[[:space:]]*INITRD[[:space:]]+/ { initrd=$2 }
		in_a && /^[[:space:]]*APPEND[[:space:]]+/ {
			sub(/^[[:space:]]*APPEND[[:space:]]+/, "")
			if ($0 !~ /^root=PARTUUID=abcd1234-02[[:space:]]+/) exit 1
			sub(/^root=PARTUUID=abcd1234-02[[:space:]]+/, "")
			tail=$0
		}
		END {
			if (!kernel || !fdt || !tail) exit 1
			printf "albox_kernel=%s\n", kernel
			printf "albox_fdt=%s\n", fdt
			if (initrd) printf "albox_initrd=%s\n", initrd
			printf "albox_bootargs_tail=%s\n", tail
		}
	' "$conf" > "$meta" || bbfatal "Failed to generate duo slot boot metadata from $conf"
	chmod 0644 "$meta"
}

albox_set_duo_fstab() {
	fstab="${IMAGE_ROOTFS}/etc/fstab"
	[ -f "$fstab" ] || bbfatal "Missing rootfs fstab for duo selector"
	case "${ALBOX_ROOTFS_FSTYPE}" in ext4|squashfs) ;; *) bbfatal "Unsupported root fstype" ;; esac
	head -n 1 "$fstab" | grep -q ' / ext4 ' || bbfatal "Unexpected rootfs fstab for duo selector"
	sed -i "1s|^[^ ]* / ext4 |/dev/root / ${ALBOX_ROOTFS_FSTYPE} |" "$fstab"
	boot_count=$(awk '$2 == "/boot" { count++ } END { print count+0 }' "$fstab")
	[ "$boot_count" -le 1 ] || bbfatal "Duplicate /boot fstab entries for duo selector"
	if [ "$boot_count" -eq 0 ]; then
		printf 'LABEL=boot /boot ext4 defaults 0 2\n' >> "$fstab"
	else
		awk '$2 == "/boot" && $1 == "LABEL=boot" && $3 == "ext4" { good++ } END { exit !(good == 1) }' "$fstab" || bbfatal "Unexpected /boot fstab entry for duo selector"
	fi
}

albox_install_flash_initramfs() {
	[ -f "${ALBOX_FLASH_INITRAMFS}" ] || bbfatal "Missing flash initramfs: ${ALBOX_FLASH_INITRAMFS}"
	install -d ${IMAGE_ROOTFS}/boot
	install -m 0644 "${ALBOX_FLASH_INITRAMFS}" ${IMAGE_ROOTFS}/boot/albox-flash-initramfs.cpio.gz
}

albox_record_build_stamp() {
	install -d -m 0755 ${IMAGE_ROOTFS}/etc/albox-platform
	stamp="${IMAGE_VERSION_SUFFIX}"
	printf '%s\n' "${stamp#-}" > ${IMAGE_ROOTFS}/etc/albox-platform/build
}
