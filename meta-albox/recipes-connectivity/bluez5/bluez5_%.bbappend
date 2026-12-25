FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

SRC_URI += "file://bluetooth.initd"

# Input devices only. File transfer and tethering are not used.
PACKAGECONFIG:remove = "obex-profiles network-profiles deprecated"

inherit openrc
OPENRC_SERVICES:${PN} = "bluetooth"
OPENRC_AUTO_ENABLE:${PN} = "enable"

do_install:append() {
	openrc_install_initd ${WORKDIR}/bluetooth.initd

	# The service points /run/bluetooth to the data partition, so that pairings
	# survive an update.
	rm -rf ${D}${localstatedir}/lib/bluetooth
	install -d ${D}${localstatedir}/lib
	ln -s /run/bluetooth ${D}${localstatedir}/lib/bluetooth
}
FILES:${PN} += "${localstatedir}/lib/bluetooth"
