SUMMARY = "Clock and time zone: the last known time, then the network time"
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"

SRC_URI = "file://albox-clock.initd file://ntpd.initd file://albox-clock-save file://albox-timezone file://90ntpd"
S = "${WORKDIR}"

inherit openrc
OPENRC_SERVICES:${PN} = "albox-clock ntpd"
OPENRC_AUTO_ENABLE:${PN} = "enable"
OPENRC_RUNLEVEL:albox-clock = "boot"
# The package has the same name as the first service, so without this line
# ntpd would get its runlevel too.
OPENRC_RUNLEVEL:ntpd = "default"

RDEPENDS:${PN} = "busybox busybox-udhcpc tzdata"

do_install() {
	openrc_install_initd ${WORKDIR}/albox-clock.initd ${WORKDIR}/ntpd.initd
	install -D -m 0755 ${WORKDIR}/albox-clock-save ${D}${libexecdir}/albox/albox-clock-save
	install -D -m 0755 ${WORKDIR}/albox-timezone ${D}${bindir}/albox-timezone
	install -D -m 0755 ${WORKDIR}/90ntpd ${D}${sysconfdir}/udhcpc.d/90ntpd
}
