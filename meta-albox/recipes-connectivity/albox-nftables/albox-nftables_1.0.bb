SUMMARY = "Solovox boot firewall policy"
LICENSE = "CLOSED"

SRC_URI = "file://nftables.initd file://nftables.conf"

inherit openrc
OPENRC_SERVICES:${PN} = "nftables"
OPENRC_AUTO_ENABLE:${PN} = "enable"

RDEPENDS:${PN} = "nftables"
CONFFILES:${PN} = "${sysconfdir}/nftables.conf"

do_install() {
    openrc_install_initd ${WORKDIR}/nftables.initd
    install -D -m 0644 ${WORKDIR}/nftables.conf ${D}${sysconfdir}/nftables.conf
}
