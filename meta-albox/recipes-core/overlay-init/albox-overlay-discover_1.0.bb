SUMMARY = "Root and data discovery for overlay initramfs"
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"
inherit albox-disk-id
FILESEXTRAPATHS:prepend := "${THISDIR}/../images/files:"
SRC_URI = "file://albox-overlay-discover"
S = "${WORKDIR}"
do_install() {
	install -d ${D}${base_sbindir}
	install -m 0755 ${WORKDIR}/albox-overlay-discover ${D}${base_sbindir}/discover-root
	albox_set_disk_id ${D}${base_sbindir}/discover-root
}
FILES:${PN} = "${base_sbindir}/discover-root"
RDEPENDS:${PN} = "util-linux-blkid"
