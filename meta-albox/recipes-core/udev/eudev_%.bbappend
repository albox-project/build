FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

SRC_URI += "file://90-albox.rules file://albox-automount.sh"

do_install:append() {
    install -m 0644 ${WORKDIR}/90-albox.rules ${D}${sysconfdir}/udev/rules.d/90-albox.rules
    install -D -m 0755 ${WORKDIR}/albox-automount.sh ${D}${sysconfdir}/udev/scripts/albox-automount.sh
}
