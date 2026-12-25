# The single layout, which updates itself from the flash-mode initramfs. The duo
# layout comes from meta-albox.
ALBOX_SINGLE_LAYOUT = "${@'1' if d.getVar('ALBOX_ROOTFS_LAYOUT') == 'single' else ''}"
ALBOX_SINGLE_FILES_DIR := "${THISDIR}/files"
ALBOX_FLASH_INITRAMFS = "${DEPLOY_DIR_IMAGE}/albox-flash-initramfs-${MACHINE}.cpio.gz"

IMAGE_INSTALL:append = "${@' albox-flash util-linux-findmnt' if d.getVar('ALBOX_SINGLE_LAYOUT') else ''}"
do_rootfs[depends] += "${@'albox-flash-initramfs:do_image_complete' if d.getVar('ALBOX_SINGLE_LAYOUT') else ''}"
do_rootfs[file-checksums] += "${ALBOX_SINGLE_FILES_DIR}/extlinux-single.conf:True"
ROOTFS_POSTPROCESS_COMMAND:prepend = "${@'albox_install_single_boot;' if d.getVar('ALBOX_SINGLE_LAYOUT') else ''}"

albox_install_single_boot() {
	[ "${ALBOX_ROOTFS_FSTYPE}" = ext4 ] || bbfatal "The single layout has an ext4 root filesystem"
	[ -f "${ALBOX_FLASH_INITRAMFS}" ] || bbfatal "Missing flash initramfs: ${ALBOX_FLASH_INITRAMFS}"
	install -d ${IMAGE_ROOTFS}/boot/extlinux
	sed 's/@ALBOX_DISK_ID@/${ALBOX_DISK_ID}/g' "${ALBOX_SINGLE_FILES_DIR}/extlinux-single.conf" > ${IMAGE_ROOTFS}/boot/extlinux/extlinux.conf
	chmod 0644 ${IMAGE_ROOTFS}/boot/extlinux/extlinux.conf
	install -m 0644 "${ALBOX_FLASH_INITRAMFS}" ${IMAGE_ROOTFS}/boot/albox-flash-initramfs.cpio.gz
}
