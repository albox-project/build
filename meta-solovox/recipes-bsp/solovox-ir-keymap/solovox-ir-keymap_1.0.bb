SUMMARY = "Solovox Z8Pro infrared keymap and boot-time decoder setup"
LICENSE = "CLOSED"

SRC_URI = " \
    file://solovox-z8pro.toml \
    file://rc_maps.cfg \
    file://ir-keytable.initd \
"

S = "${WORKDIR}"

PACKAGE_ARCH = "${MACHINE_ARCH}"
COMPATIBLE_MACHINE = "solovox-z8pro"

inherit openrc
OPENRC_SERVICES:${PN} = "ir-keytable"
OPENRC_AUTO_ENABLE:${PN} = "enable"

do_install() {
    install -d ${D}${sysconfdir}/rc_keymaps
    install -m 0644 ${WORKDIR}/solovox-z8pro.toml ${D}${sysconfdir}/rc_keymaps/solovox-z8pro.toml
    install -m 0644 ${WORKDIR}/rc_maps.cfg ${D}${sysconfdir}/rc_maps.cfg
    openrc_install_initd ${WORKDIR}/ir-keytable.initd
}

CONFFILES:${PN} = "${sysconfdir}/rc_maps.cfg ${sysconfdir}/rc_keymaps/solovox-z8pro.toml"
FILES:${PN} = "${sysconfdir}/rc_maps.cfg ${sysconfdir}/rc_keymaps/solovox-z8pro.toml"
