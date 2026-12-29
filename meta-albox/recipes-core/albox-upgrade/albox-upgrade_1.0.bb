SUMMARY = "Albox duo online inactive-slot updater"
DESCRIPTION = "Writes the inactive duo rootfs with the shared bmap writer, stages matching boot assets, then switches the selector last."
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"

inherit albox-disk-id openrc

SRC_URI = "file://albox-upgrade \
           file://albox-boot-verify.initd"

OPENRC_SERVICES:${PN} = "albox-boot-verify"
OPENRC_AUTO_ENABLE:${PN} = "enable"
OPENRC_RUNLEVEL:albox-boot-verify = "default"

S = "${WORKDIR}"

do_install() {
	install -d ${D}${sbindir}
	install -m 0755 ${WORKDIR}/albox-upgrade ${D}${sbindir}/albox-upgrade
	albox_set_disk_id ${D}${sbindir}/albox-upgrade
	openrc_install_initd ${WORKDIR}/albox-boot-verify.initd
}

FILES:${PN} = "${sbindir}/albox-upgrade ${OPENRC_INITDIR}/albox-boot-verify"
RDEPENDS:${PN} += "albox-common-writer e2fsprogs-tune2fs util-linux-blkid util-linux-blockdev util-linux-findmnt"
