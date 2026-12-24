FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

SRC_URI += "file://seatd.initd"

inherit openrc
OPENRC_SERVICES:${PN} = "seatd"
OPENRC_AUTO_ENABLE:${PN} = "enable"

do_install:append() {
    openrc_install_initd ${WORKDIR}/seatd.initd
}
