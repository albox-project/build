SUMMARY = "Albox process dispatcher and spawn helper"
LICENSE = "Unlicense"
LIC_FILES_CHKSUM = "file://LICENSE;md5=d88e9e08385d2a17052dac348bde4bc1"

SRC_URI = "git://github.com/albox-project/albox-dispatcher.git;protocol=https;branch=main \
           file://com.albox.system.dispatcher.toml"
SRCREV = "20b74315dd9c0f077e3cbb7ed0354da5cb09b89e"
SRCREV_albox-ipc = "54ec144bbad3963bda885c8be28d2de11100377d"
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
