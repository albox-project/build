SUMMARY = "Albox launcher fixture app"
LICENSE = "Unlicense"
LIC_FILES_CHKSUM = "file://LICENSE;md5=d88e9e08385d2a17052dac348bde4bc1"

SRC_URI = "git://github.com/albox-project/albox-dispatcher.git;protocol=https;branch=main \
           file://app.toml \
           file://icon.svg \
           file://session.toml"
SRCREV = "027db5616c9d20500ee63bd36c9df4852ac70c90"
SRCREV_albox-ipc = "b1ad625239705bd519aaaf1ee21141a031398961"
SRCREV_FORMAT = "default_albox-ipc"
S = "${WORKDIR}/git"

inherit cargo
require ../albox-dispatcher/albox-dispatcher-crates.inc

CARGO_BUILD_FLAGS:append = " -p launcher-fixture"

do_install:append() {
    rm -f ${D}${bindir}/launcher-fixture
    rmdir ${D}${bindir} 2>/dev/null || true
    install -d ${D}/usr/apps/launcher-fixture
    install -m 0755 ${B}/target/${TARGET_SYS}/release/launcher-fixture ${D}/usr/apps/launcher-fixture/launcher-fixture
}

do_install:append() {
    install -m 0644 ${WORKDIR}/app.toml ${D}/usr/apps/launcher-fixture/app.toml
    install -m 0644 ${WORKDIR}/icon.svg ${D}/usr/apps/launcher-fixture/icon.svg
    install -d ${D}${sysconfdir}/albox-preference
    install -m 0644 ${WORKDIR}/session.toml ${D}${sysconfdir}/albox-preference/session.toml
}

FILES:${PN} += "/usr/apps/launcher-fixture ${sysconfdir}/albox-preference/session.toml"
