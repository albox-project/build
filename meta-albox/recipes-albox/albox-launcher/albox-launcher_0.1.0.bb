SUMMARY = "Albox TV-box launcher, Wayland client build"

# Full git-archive of albox-launcher commit
# f8e25369c5d3ed4e90890eeca6a4a288b29e3b6b. The build container sees
# only this repository.
SRC_URI = "file://albox-launcher-${PV}.tar.gz \
           file://app.toml"
SRC_URI[sha256sum] = "b0fc2f6be25ef7cee48291173ad7241cd364190b215f526c62973672d5d30cd7"
S = "${WORKDIR}/albox-launcher-${PV}"

# GL (femtovg) is preferred; the software renderer is a manual fallback.
CARGO_BUILD_FLAGS:append = " --no-default-features --features backend-wayland,renderer-femtovg,renderer-software"

DEPENDS += "fontconfig freetype wayland libxkbcommon libdrm virtual/libgbm virtual/egl virtual/libgles2 pkgconfig-native"
RDEPENDS:${PN} += "fontconfig wayland libxkbcommon libgbm libegl-mesa libgles2-mesa mesa-megadriver ttf-dejavu-sans"
RCONFLICTS:${PN} = "albox-launcher-sgc"

require albox-launcher-common.inc
require albox-launcher-crates.inc

# The cargo install also ships the sample client; the board only needs the launcher.
do_install:append() {
    rm -f ${D}${bindir}/albox-app
    install -d ${D}/usr/apps/com.albox.app.launcher
    mv ${D}${bindir}/albox-launcher ${D}/usr/apps/com.albox.app.launcher/albox-launcher
    chmod 0755 ${D}/usr/apps/com.albox.app.launcher/albox-launcher
    rmdir ${D}${bindir} 2>/dev/null || true
    install -m 0644 ${WORKDIR}/app.toml ${D}/usr/apps/com.albox.app.launcher/app.toml
    install -D -m 0644 ${S}/assets/home-wallpaper.jpg ${D}${datadir}/albox-launcher/home-wallpaper.jpg
}

FILES:${PN} += "/usr/apps/com.albox.app.launcher/albox-launcher /usr/apps/com.albox.app.launcher/app.toml ${datadir}/albox-launcher/home-wallpaper.jpg"
