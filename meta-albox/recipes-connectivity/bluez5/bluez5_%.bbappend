FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

SRC_URI += " \
    file://bluetooth.initd \
    file://main.conf \
    file://0001-device-Fix-Pair-method-not-setting-auto_connect.patch \
"

# Input devices only. File transfer and tethering are not used.
PACKAGECONFIG:remove = "obex-profiles network-profiles deprecated"

inherit openrc
OPENRC_SERVICES:${PN} = "bluetooth"
OPENRC_AUTO_ENABLE:${PN} = "enable"

do_install:append() {
	openrc_install_initd ${WORKDIR}/bluetooth.initd
	install -D -m 0644 ${WORKDIR}/main.conf ${D}${sysconfdir}/bluetooth/main.conf

	# The service points /run/bluetooth to the data partition, so that pairings
	# survive an update.
	rm -rf ${D}${localstatedir}/lib/bluetooth
	install -d ${D}${localstatedir}/lib
	ln -s /run/bluetooth ${D}${localstatedir}/lib/bluetooth
}
FILES:${PN} += "${localstatedir}/lib/bluetooth"
