SUMMARY = "Albox process dispatcher and spawn helper"
LICENSE = "Unlicense"
LIC_FILES_CHKSUM = "file://LICENSE;md5=d88e9e08385d2a17052dac348bde4bc1"

SRC_URI = "git://github.com/albox-project/albox-dispatcher.git;protocol=https;branch=main"
SRCREV = "027db5616c9d20500ee63bd36c9df4852ac70c90"
SRCREV_albox-ipc = "b1ad625239705bd519aaaf1ee21141a031398961"
SRCREV_FORMAT = "default_albox-ipc"
S = "${WORKDIR}/git"

inherit cargo cargo-update-recipe-crates
require albox-dispatcher-crates.inc

CARGO_BUILD_FLAGS:append = " -p albox-dispatcher -p albox-spawn"

do_install:append() {
    install -d ${D}${bindir}
    install -m 0755 ${B}/target/${TARGET_SYS}/release/albox-dispatcher ${D}${bindir}/albox-dispatcher
    install -m 0755 ${B}/target/${TARGET_SYS}/release/albox-spawn ${D}${bindir}/albox-spawn
}
