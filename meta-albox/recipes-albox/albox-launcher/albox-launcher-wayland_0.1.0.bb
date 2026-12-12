SUMMARY = "Albox TV-box launcher, Wayland client build"

# Full git-archive of albox-launcher commit
# 4845cd0273143e0b1188d83c00b82a88f97d94e6 (T724). The build container sees
# only this repository.
SRC_URI = "file://albox-launcher-wayland-${PV}.tar.gz"
SRC_URI[sha256sum] = "fbd977ea5cccabe33c389f57b9e2f492016c0a31070ff6cd0b7e0746c80ad20d"
S = "${WORKDIR}/albox-launcher-${PV}"

# GL (femtovg) is preferred; the software renderer is a manual fallback.
CARGO_BUILD_FLAGS:append = " --no-default-features --features backend-wayland,renderer-femtovg,renderer-software"

DEPENDS += "fontconfig freetype wayland libxkbcommon libdrm virtual/libgbm virtual/egl virtual/libgles2 pkgconfig-native"
RDEPENDS:${PN} += "fontconfig wayland libxkbcommon libgbm libegl-mesa libgles2-mesa mesa-megadriver ttf-dejavu-sans"
RCONFLICTS:${PN} = "albox-launcher"

require albox-launcher-common.inc
require albox-launcher-wayland-crates.inc

# The cargo install also ships the sample client; the board only needs the launcher.
do_install:append() {
    rm -f ${D}${bindir}/albox-app
}
