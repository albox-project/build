FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

SRC_URI:append:class-target = " file://dbus.initd"

inherit openrc
OPENRC_SERVICES:${PN} = "dbus"
OPENRC_AUTO_ENABLE:${PN} = "enable"

do_install:append:class-target() {
	openrc_install_initd ${WORKDIR}/dbus.initd

	# OpenRC starts the services, so D-Bus does not have to start any as root,
	# and the images allow no setuid files.
	chmod 0755 ${D}${libexecdir}/dbus-daemon-launch-helper
}
