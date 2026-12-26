SUMMARY = "Solovox Z8Pro remote keymaps and infrared decoder setup"
LICENSE = "CLOSED"

SRC_URI = " \
    file://solovox-z8pro.toml \
    file://rc_maps.cfg \
    file://ir-keytable.initd \
    file://70-mg4-remote.rules \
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
    install -d ${D}${sysconfdir}/udev/rules.d
    install -m 0644 ${WORKDIR}/70-mg4-remote.rules ${D}${sysconfdir}/udev/rules.d/70-mg4-remote.rules
    openrc_install_initd ${WORKDIR}/ir-keytable.initd
}

CONFFILES:${PN} = "${sysconfdir}/rc_maps.cfg ${sysconfdir}/rc_keymaps/solovox-z8pro.toml"
FILES:${PN} = "${sysconfdir}/rc_maps.cfg ${sysconfdir}/rc_keymaps/solovox-z8pro.toml ${sysconfdir}/udev/rules.d/70-mg4-remote.rules"
