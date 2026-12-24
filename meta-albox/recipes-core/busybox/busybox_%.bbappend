FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

SRC_URI:append = " file://mdev-input-udev-db.sh"

do_install:append() {
	# OpenRC runs these images; its mdev service comes with the openrc package.
	rm -f ${D}${sysconfdir}/init.d/mdev ${D}${sysconfdir}/init.d/rcS ${D}${sysconfdir}/init.d/rcK ${D}${sysconfdir}/default/rcS

	if [ "${VIRTUAL-RUNTIME_dev_manager}" = "busybox-mdev" ]; then
		install -d ${D}${sysconfdir}/mdev
		install -m 0755 ${WORKDIR}/mdev-input-udev-db.sh ${D}${sysconfdir}/mdev/mdev-input-udev-db.sh

		anchor='input/event.* 0:0 0660 @/etc/mdev/find-touchscreen.sh'
		if ! grep -Fqx "$anchor" ${D}${sysconfdir}/mdev.conf; then
			bbfatal "Expected mdev.conf anchor not found: $anchor"
		fi
		sed -i '\|^input/event\.\* 0:0 0660 @/etc/mdev/find-touchscreen\.sh$|i -input/event.* 0:0 0660 */etc/mdev/mdev-input-udev-db.sh' ${D}${sysconfdir}/mdev.conf
	fi
}

# openrc needs openrc-inittab-busybox, which conflicts with this one.
RDEPENDS:${PN}:remove = "busybox-inittab"
