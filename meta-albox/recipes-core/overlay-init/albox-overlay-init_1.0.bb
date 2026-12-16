SUMMARY = "Albox full-root overlay early init"
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"
FILESEXTRAPATHS:prepend := "${THISDIR}/../images/files:"
SRC_URI = "file://albox-overlay-init file://albox-overlay-state"
S = "${WORKDIR}"
do_install() {
	install -d ${D}/sbin
	install -m 0755 ${WORKDIR}/albox-overlay-init ${D}/init
	install -m 0755 ${WORKDIR}/albox-overlay-state ${D}/sbin/albox-overlay-state
}
FILES:${PN} = "/init /sbin/albox-overlay-state"
RDEPENDS:${PN} = "busybox"
