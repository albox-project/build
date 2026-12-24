FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

# A serial login prompt straight away, not "press Enter to activate".
albox_serial_respawn() {
    sed -i 's/::askfirst:/::respawn:/' ${D}${sysconfdir}/inittab
}
do_install[postfuncs] += "albox_serial_respawn"
