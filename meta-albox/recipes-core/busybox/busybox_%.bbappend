FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

# eudev manages /dev, but the initramfs still runs `mdev -s`.
SRC_URI:append = " file://mdev.cfg file://albox.cfg"

do_install:append() {
	# OpenRC runs these images.
	rm -f ${D}${sysconfdir}/init.d/mdev ${D}${sysconfdir}/init.d/rcS ${D}${sysconfdir}/init.d/rcK ${D}${sysconfdir}/default/rcS
}

# openrc needs openrc-inittab-busybox, which conflicts with this one.
RDEPENDS:${PN}:remove = "busybox-inittab"
