SUMMARY = "Albox TV-box launcher, Wayland client build"

# Full git-archive of albox-launcher commit
# 2880dd79ff47b35ecb6d7552a727a7318d6d4db8 (T736). The build container sees
# only this repository.
SRC_URI = "file://albox-launcher-wayland-${PV}.tar.gz"
SRC_URI[sha256sum] = "8b66d5f725566e0aaf232e599cc19af63c207600c212dcd6a05b005d4c62db47"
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
