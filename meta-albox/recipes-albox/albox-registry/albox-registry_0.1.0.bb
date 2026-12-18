SUMMARY = "Albox preference registry daemon and declaration checker"
LICENSE = "Unlicense"
LIC_FILES_CHKSUM = "file://LICENSE;md5=d88e9e08385d2a17052dac348bde4bc1"

SRC_URI = "git://github.com/albox-project/albox-registry.git;protocol=https;branch=main \
           file://ui.toml"
SRCREV = "c73ec175e4f23d62cdfe74b116b0fca5c91496b7"
SRCREV_albox-ipc = "b1ad625239705bd519aaaf1ee21141a031398961"
SRCREV_FORMAT = "default_albox-ipc"
S = "${WORKDIR}/git"

inherit cargo pkgconfig cargo-update-recipe-crates
require albox-registry-crates.inc

DEPENDS += "sqlite3"
CARGO_BUILD_FLAGS:append = " -p registry-daemon"

do_install:append:class-target() {
    install -d ${D}${bindir}
    install -m 0755 ${B}/target/${TARGET_SYS}/release/albox-registry ${D}${bindir}/albox-registry
    install -d ${D}${sysconfdir}/albox-preference
    install -m 0644 ${WORKDIR}/ui.toml ${D}${sysconfdir}/albox-preference/ui.toml
}

FILES:${PN} += "${sysconfdir}/albox-preference/ui.toml"
BBCLASSEXTEND = "native"
