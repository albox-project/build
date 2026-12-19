SUMMARY = "Albox IPC broker"
LICENSE = "Unlicense"
LIC_FILES_CHKSUM = "file://LICENSE;md5=d88e9e08385d2a17052dac348bde4bc1"

SRC_URI = "git://github.com/albox-project/albox-ipc;protocol=https;branch=main"
SRCREV = "7c6b16f751f3d85df135907db172adfd800efb09"
S = "${WORKDIR}/git"

inherit cargo cargo-update-recipe-crates
require albox-ipc-broker-crates.inc

CARGO_BUILD_FLAGS:append = " --bin albox-ipc-broker"

do_install() {
    install -D -m 0755 ${B}/target/${TARGET_SYS}/release/albox-ipc-broker ${D}${bindir}/albox-ipc-broker
    install -d -m 0755 ${D}${sysconfdir}/albox-ipc-broker/identity.d
}

FILES:${PN} += "${sysconfdir}/albox-ipc-broker"
