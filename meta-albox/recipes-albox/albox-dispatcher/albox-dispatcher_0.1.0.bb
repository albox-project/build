SUMMARY = "Albox process dispatcher and spawn helper"
LICENSE = "Unlicense"
LIC_FILES_CHKSUM = "file://LICENSE;md5=d88e9e08385d2a17052dac348bde4bc1"

SRC_URI = "git://github.com/albox-project/albox-dispatcher.git;protocol=https;branch=main"
SRCREV = "cf1dc56029eb977ec438fddb3cbfafb31ae41fbe"
S = "${WORKDIR}/git"

inherit cargo cargo-update-recipe-crates
require albox-dispatcher-crates.inc

CARGO_BUILD_FLAGS:append = " -p albox-dispatcher -p albox-spawn"

do_install:append() {
    install -d ${D}${bindir}
    install -m 0755 ${B}/target/${TARGET_SYS}/release/albox-dispatcher ${D}${bindir}/albox-dispatcher
    install -m 0755 ${B}/target/${TARGET_SYS}/release/albox-spawn ${D}${bindir}/albox-spawn
    install -d -m 0755 ${D}${sysconfdir}/albox-ipc-broker/identity.d
    install -m 0644 ${S}/files/albox-ipc/com.albox.system.dispatcher.toml ${D}${sysconfdir}/albox-ipc-broker/identity.d/
    install -d -m 0755 ${D}${datadir}/albox-ipc/interfaces
    install -m 0644 ${S}/albox-dispatcher-api/files/albox-ipc/com.albox.system.dispatcher.interface.toml ${D}${datadir}/albox-ipc/interfaces/com.albox.system.dispatcher.toml
    install -d -m 0755 ${D}${sysconfdir}/albox-ipc-broker/acl.d
    install -m 0644 ${S}/files/albox-ipc/com.albox.system.dispatcher.acl.toml ${D}${sysconfdir}/albox-ipc-broker/acl.d/com.albox.system.dispatcher.toml
}

FILES:${PN} += "${sysconfdir}/albox-ipc-broker/identity.d/com.albox.system.dispatcher.toml ${sysconfdir}/albox-ipc-broker/acl.d/com.albox.system.dispatcher.toml ${datadir}/albox-ipc/interfaces/com.albox.system.dispatcher.toml"
