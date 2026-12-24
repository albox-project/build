FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

SRC_URI += "file://networking.initd"

inherit openrc
OPENRC_SERVICES:${PN} = "networking"
OPENRC_AUTO_ENABLE:${PN} = "enable"

do_install:append() {
	openrc_install_initd ${WORKDIR}/networking.initd
}
