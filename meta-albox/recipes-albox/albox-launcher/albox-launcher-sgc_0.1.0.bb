SUMMARY = "Albox TV-box launcher"

SRC_URI = "git://git@github.com/sg-project/albox-launcher.git;protocol=ssh;branch=main;name=launcher;destsuffix=git \
           file://albox-launcher"
SRCREV_launcher = "4746c711a227a42f44087fe9aed7675fa6ceb70e"
SRCREV_FORMAT = "launcher_slint"

S = "${WORKDIR}/git"

PACKAGECONFIG ??= "software"
PACKAGECONFIG[software] = "--features renderer-software,,,"
PACKAGECONFIG[femtovg] = "--features renderer-femtovg,,libdrm virtual/libgbm virtual/egl virtual/libgles2,libdrm libgbm libegl-mesa libgles2-mesa mesa-megadriver"
CARGO_BUILD_FLAGS:append = " --no-default-features"

DEPENDS += "libinput libxkbcommon pkgconfig-native"
RDEPENDS:${PN} += "libinput libxkbcommon simple-graphics-controller"

require albox-launcher-common.inc
require albox-launcher-sgc-crates.inc

# The SGC backend exists only in the sg-project Slint fork, so fetch the fork from
# git and wire it in as a local path dependency.
SRC_URI += "git://github.com/sg-project/slint.git;protocol=https;nobranch=1;name=slint;destsuffix=slint"
SRCREV_slint = "6ad7b01768df168db6ae7d2ae76fcdae76db9200"

do_configure:append() {
    sed -i \
        -e 's#slint = { git = "https://github.com/sg-project/slint", rev = "6ad7b01768df168db6ae7d2ae76fcdae76db9200",#slint = { path = "../slint/api/rs/slint",#' \
        -e 's#slint-build = { git = "https://github.com/sg-project/slint", rev = "6ad7b01768df168db6ae7d2ae76fcdae76db9200" }#slint-build = { path = "../slint/api/rs/build" }#' \
        ${S}/Cargo.toml
    sed -i '/^source = "git+https:\/\/github.com\/sg-project\/slint?/d' ${S}/Cargo.lock
}

python __anonymous() {
    pc = (d.getVar("PACKAGECONFIG") or "").split()
    renderers = [x for x in ("software", "femtovg") if x in pc]
    if len(renderers) != 1:
        bb.fatal("albox-launcher-sgc PACKAGECONFIG must enable exactly one of 'software' or 'femtovg', got: %s" % (" ".join(pc) or "<empty>"))
}

do_install:append() {
    install -D -m 0755 ${WORKDIR}/albox-launcher ${D}${sysconfdir}/init.d/albox-launcher
    install -d ${D}${sysconfdir}/rc5.d
    ln -s ../init.d/albox-launcher ${D}${sysconfdir}/rc5.d/S91albox-launcher
}

RCONFLICTS:${PN} = "albox-launcher"

FILES:${PN} += "${sysconfdir}/init.d/albox-launcher ${sysconfdir}/rc5.d/S91albox-launcher"
