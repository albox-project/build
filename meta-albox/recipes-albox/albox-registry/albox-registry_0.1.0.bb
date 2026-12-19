SUMMARY = "Albox preference registry daemon and declaration checker"
LICENSE = "Unlicense"
LIC_FILES_CHKSUM = "file://LICENSE;md5=d88e9e08385d2a17052dac348bde4bc1"

SRC_URI = "git://github.com/albox-project/albox-registry.git;protocol=https;branch=main \
           file://ui.toml \
           file://com.albox.system.registry.toml \
           file://com.albox.system.alboxregctl.toml"
SRCREV = "a8d550140476a163a9bc6519a21360b8ea788d3d"
SRCREV_albox-ipc = "7c6b16f751f3d85df135907db172adfd800efb09"
SRCREV_FORMAT = "default_albox-ipc"
S = "${WORKDIR}/git"

inherit cargo pkgconfig cargo-update-recipe-crates useradd
require albox-registry-crates.inc

DEPENDS += "sqlite3"
USERADDEXTENSION = "useradd-staticids"
USERADD_GID_TABLES = "${THISDIR}/../../recipes-core/albox-managed-init/files/group"
USERADD_PACKAGES = "${PN}"
GROUPADD_PARAM:${PN} = "--system albox-sys"
CARGO_BUILD_FLAGS:append:class-target = " -p registry-daemon -p alboxregctl"

do_install:append:class-target() {
    install -d ${D}${bindir}
    install -m 0755 ${B}/target/${TARGET_SYS}/release/albox-registry ${D}${bindir}/albox-registry
    install -d ${D}${sysconfdir}/albox-preference
    install -m 0644 ${WORKDIR}/ui.toml ${D}${sysconfdir}/albox-preference/ui.toml
    install -m 0750 -o root -g 1501 ${B}/target/${TARGET_SYS}/release/alboxregctl ${D}${bindir}/alboxregctl
    install -d -m 0755 ${D}${sysconfdir}/albox-ipc-broker/identity.d
    install -m 0644 ${WORKDIR}/com.albox.system.registry.toml ${D}${sysconfdir}/albox-ipc-broker/identity.d/
    install -m 0644 ${WORKDIR}/com.albox.system.alboxregctl.toml ${D}${sysconfdir}/albox-ipc-broker/identity.d/
}

FILES:${PN} += "${sysconfdir}/albox-preference/ui.toml ${bindir}/alboxregctl ${sysconfdir}/albox-ipc-broker/identity.d"
BBCLASSEXTEND = "native"
