SUMMARY = "Albox process dispatcher and spawn helper"
LICENSE = "Unlicense"
LIC_FILES_CHKSUM = "file://LICENSE;md5=d88e9e08385d2a17052dac348bde4bc1"

SRC_URI = "git://github.com/albox-project/albox-dispatcher.git;protocol=https;branch=main \
           file://com.albox.system.dispatcher.toml"
SRCREV = "806346e4b883b7cc84e56116e6f5fa10d79030b3"
SRCREV_albox-ipc = "7c6b16f751f3d85df135907db172adfd800efb09"
SRCREV_FORMAT = "default_albox-ipc"
S = "${WORKDIR}/git"

inherit cargo cargo-update-recipe-crates
require albox-dispatcher-crates.inc

CARGO_BUILD_FLAGS:append = " -p albox-dispatcher -p albox-spawn"

do_install:append() {
    install -d ${D}${bindir}
    install -m 0755 ${B}/target/${TARGET_SYS}/release/albox-dispatcher ${D}${bindir}/albox-dispatcher
    install -m 0755 ${B}/target/${TARGET_SYS}/release/albox-spawn ${D}${bindir}/albox-spawn
    install -d -m 0755 ${D}${sysconfdir}/albox-ipc-broker/identity.d
    install -m 0644 ${WORKDIR}/com.albox.system.dispatcher.toml ${D}${sysconfdir}/albox-ipc-broker/identity.d/
}

FILES:${PN} += "${sysconfdir}/albox-ipc-broker/identity.d/com.albox.system.dispatcher.toml"
