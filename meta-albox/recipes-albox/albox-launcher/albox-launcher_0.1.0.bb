SUMMARY = "Albox TV-box launcher, Wayland client build"

# Full git-archive of albox-launcher commit
# a7eb6c516771cd7df28e5d0d58ed5386ffb7ba90. The build container sees
# only this repository.
SRC_URI = "file://albox-launcher-${PV}.tar.gz \
           file://app.toml"
SRCREV_albox-ipc = "7c6b16f751f3d85df135907db172adfd800efb09"
SRCREV_FORMAT = "albox-ipc_slint"
SRC_URI[sha256sum] = "bf806ddf69ebe58957e826c23d5ab3763ab7e139b7a3e9540670461a2c6f2e93"
S = "${WORKDIR}/albox-launcher-${PV}"

# GL (femtovg) is preferred; the software renderer is a manual fallback.
CARGO_BUILD_FLAGS:append = " --no-default-features --features backend-wayland,renderer-femtovg,renderer-software"

DEPENDS += "fontconfig freetype wayland libxkbcommon libdrm virtual/libgbm virtual/egl virtual/libgles2 pkgconfig-native"
RDEPENDS:${PN} += "fontconfig wayland libxkbcommon libgbm libegl-mesa libgles2-mesa mesa-megadriver ttf-dejavu-sans"
RCONFLICTS:${PN} = "albox-launcher-sgc"

require albox-launcher-common.inc
require albox-launcher-crates.inc

# The shared Slint configure hook rewrites its git dependencies. Rewrite the
# launcher's IPC dependency to the separately pinned local source as well.
do_configure:append() {
    sed -i 's#albox-ipc = { git = "https://github.com/albox-project/albox-ipc", rev = "7c6b16f751f3d85df135907db172adfd800efb09" }#albox-ipc = { path = "crates/albox-ipc" }#' ${S}/Cargo.toml
    sed -i '/^source = "git+https:\/\/github\.com\/albox-project\/albox-ipc?/d' ${S}/Cargo.lock
}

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
