SUMMARY = "Grow the labeled data partition to fill the card at first boot"
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"

SRC_URI = "file://grow-data \
           file://grow-data.initd \
           file://automount.default \
           "

S = "${WORKDIR}"

inherit openrc albox-disk-id
# A package of its own, so that grow-data does not pull OpenRC into the initramfs.
PACKAGES =+ "${PN}-openrc"
OPENRC_PACKAGES = "${PN}-openrc"
OPENRC_SERVICES:${PN}-openrc = "grow-data"
OPENRC_AUTO_ENABLE:${PN}-openrc = "enable"
OPENRC_RUNLEVEL:grow-data = "boot"

do_install() {
	install -D -m 0755 ${WORKDIR}/grow-data ${D}${base_sbindir}/grow-data
	openrc_install_initd ${WORKDIR}/grow-data.initd
	install -D -m 0644 ${WORKDIR}/automount.default ${D}${sysconfdir}/default/automount
	albox_set_disk_id ${D}${sysconfdir}/default/automount
}

FILES:${PN}-openrc = "${OPENRC_INITDIR}/grow-data"
RDEPENDS:${PN}-openrc = "${PN}"
CONFFILES:${PN} = "${sysconfdir}/default/automount"
