do_install:append() {
    # A device that never settles must not hold the boot for the default 120 s.
    echo 'udev_settle_timeout=10' >> ${D}${sysconfdir}/conf.d/udev-settle
}
