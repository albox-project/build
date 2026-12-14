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
