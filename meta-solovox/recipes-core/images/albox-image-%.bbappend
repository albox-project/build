FILESEXTRAPATHS:prepend:solovox-z8pro := "${THISDIR}/files:"
SRC_URI:append:solovox-z8pro = " file://albox-duo-finalize.sh file://extlinux-single.conf file://extlinux-duo.conf"
require ${THISDIR}/solovox-image-common.inc
ALBOX_LAYOUT_FILES_DIR = "${@d.getVar('FILESEXTRAPATHS').split(':')[0]}"

# Image recipes skip do_unpack, so stage the helpers in WORKDIR before rootfs.
albox_stage_layout_files() {
	install -m 0755 "${ALBOX_LAYOUT_FILES_DIR}/albox-duo-finalize.sh" "${WORKDIR}/albox-duo-finalize.sh"
	install -m 0644 "${ALBOX_LAYOUT_FILES_DIR}/extlinux-${ALBOX_ROOTFS_LAYOUT}.conf" "${WORKDIR}/extlinux-${ALBOX_ROOTFS_LAYOUT}.conf"
}
# This append applies to every machine; only a Solovox layout has the helpers.
do_rootfs[prefuncs] += "${@'albox_stage_layout_files' if d.getVar('ALBOX_ROOTFS_LAYOUT') else ''}"
