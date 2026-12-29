SUMMARY = "Albox preference registry daemon and declaration checker"
LICENSE = "Unlicense"
LIC_FILES_CHKSUM = "file://LICENSE;md5=d88e9e08385d2a17052dac348bde4bc1"

SRC_URI = "git://github.com/albox-project/albox-registry.git;protocol=https;branch=main"
SRCREV = "a1f631682a623a5e63bd6da51180e25a5a55e660"
S = "${WORKDIR}/git"

inherit cargo pkgconfig cargo-update-recipe-crates useradd
require albox-registry-crates.inc

DEPENDS += "sqlite3"
USERADDEXTENSION = "useradd-staticids"
USERADD_GID_TABLES = "${THISDIR}/../../recipes-core/albox-session-init/files/group"
USERADD_PACKAGES = "${PN}"
GROUPADD_PARAM:${PN} = "--system albox-sys"
CARGO_BUILD_FLAGS:append:class-target = " -p registry-daemon -p alboxregctl"

do_install:append:class-target() {
    install -d ${D}${bindir}
    install -m 0755 ${B}/target/${TARGET_SYS}/release/albox-registry ${D}${bindir}/albox-registry
    install -m 0750 -o root -g 1501 ${B}/target/${TARGET_SYS}/release/alboxregctl ${D}${bindir}/alboxregctl
    install -d -m 0755 ${D}${sysconfdir}/albox-ipc-broker/identity.d
    install -m 0644 ${S}/files/albox-ipc/com.albox.system.registry.toml ${D}${sysconfdir}/albox-ipc-broker/identity.d/
    install -m 0644 ${S}/files/albox-ipc/com.albox.system.alboxregctl.toml ${D}${sysconfdir}/albox-ipc-broker/identity.d/
    install -d -m 0755 ${D}${datadir}/albox-ipc/interfaces
    install -m 0644 ${S}/crates/albox-registry-api/files/albox-ipc/com.albox.system.registry.interface.toml ${D}${datadir}/albox-ipc/interfaces/com.albox.system.registry.toml
    install -d -m 0755 ${D}${sysconfdir}/albox-ipc-broker/acl.d
    install -m 0644 ${S}/files/albox-ipc/com.albox.system.registry.acl.toml ${D}${sysconfdir}/albox-ipc-broker/acl.d/com.albox.system.registry.toml
}

FILES:${PN} += "${bindir}/alboxregctl ${sysconfdir}/albox-ipc-broker/identity.d ${sysconfdir}/albox-ipc-broker/acl.d/com.albox.system.registry.toml ${datadir}/albox-ipc/interfaces/com.albox.system.registry.toml"
BBCLASSEXTEND = "native"
