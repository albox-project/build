SUMMARY = "Keeps what the services print, with a size limit"
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"

SRC_URI = "file://syslogd.initd"
S = "${WORKDIR}"

inherit openrc
OPENRC_SERVICES:${PN} = "syslogd"
OPENRC_AUTO_ENABLE:${PN} = "enable"
OPENRC_RUNLEVEL:syslogd = "boot"

# albox-session-init creates the group albox-syslog.
RDEPENDS:${PN} = "busybox albox-session-init"

do_install() {
	openrc_install_initd ${WORKDIR}/syslogd.initd
}
