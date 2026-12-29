SUMMARY = "Albox IPC broker"
LICENSE = "Unlicense"
LIC_FILES_CHKSUM = "file://LICENSE;md5=d88e9e08385d2a17052dac348bde4bc1"

SRC_URI = "git://github.com/albox-project/albox-ipc;protocol=https;branch=main"
SRCREV = "8c71d76cbd9c913576a4bd774536700552d013f1"
S = "${WORKDIR}/git"

inherit cargo cargo-update-recipe-crates
require albox-ipc-broker-crates.inc

CARGO_BUILD_FLAGS:append = " --bin albox-ipc-broker"

do_install() {
    install -D -m 0755 ${B}/target/${TARGET_SYS}/release/albox-ipc-broker ${D}${bindir}/albox-ipc-broker
    install -d -m 0755 ${D}${sysconfdir}/albox-ipc-broker/identity.d
    install -d -m 0755 ${D}${sysconfdir}/albox-ipc-broker/acl.d
    install -d -m 0755 ${D}${datadir}/albox-ipc/interfaces
    install -m 0644 ${S}/files/albox-ipc/com.albox.system.ipc-broker.interface.toml ${D}${datadir}/albox-ipc/interfaces/com.albox.system.ipc-broker.toml
}

FILES:${PN} += "${sysconfdir}/albox-ipc-broker ${datadir}/albox-ipc/interfaces/com.albox.system.ipc-broker.toml"
