FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

SRC_URI += "file://dropbear.initd"

inherit openrc
OPENRC_SERVICES:${PN} = "dropbear"
OPENRC_AUTO_ENABLE:${PN} = "enable"

do_install:append() {
	openrc_install_initd ${WORKDIR}/dropbear.initd
}
