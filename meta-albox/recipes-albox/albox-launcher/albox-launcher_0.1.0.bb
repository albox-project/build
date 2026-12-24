SUMMARY = "Albox TV-box launcher, Wayland client build"

# Full git-archive of albox-launcher commit
# 3f86458444775e54cb86745831e0a63559e4ab64. The build container sees
# only this repository.
SRC_URI = "file://albox-launcher-${PV}.tar.gz \
           file://0001-build-use-the-released-upstream-Slint.patch \
           file://app.toml"
SRCREV_albox-ipc = "54ec144bbad3963bda885c8be28d2de11100377d"
SRC_URI[sha256sum] = "16d416f0f5091a57903fe9a0c8ec7bdffadd8d1b98b6d41220c8c9104dfc456f"
S = "${WORKDIR}/albox-launcher-${PV}"

# GL (femtovg) is preferred; the software renderer is a manual fallback.
CARGO_BUILD_FLAGS:append = " --no-default-features --features backend-wayland,renderer-femtovg,renderer-software"

DEPENDS += "fontconfig freetype wayland libxkbcommon libdrm virtual/libgbm virtual/egl virtual/libgles2 pkgconfig-native"
RDEPENDS:${PN} += "fontconfig wayland libxkbcommon libgbm libegl-mesa libgles2-mesa mesa-megadriver ttf-dejavu-sans"
RCONFLICTS:${PN} = "albox-launcher-sgc"

require albox-launcher-common.inc
require albox-launcher-crates.inc

# Slint is the upstream release, fetched like every other crate. Only the IPC
# dependency comes from git: point it at the separately pinned local source.
do_configure:append() {
    sed -i 's#albox-ipc = { git = "https://github.com/albox-project/albox-ipc", rev = "54ec144bbad3963bda885c8be28d2de11100377d" }#albox-ipc = { path = "crates/albox-ipc" }#' ${S}/Cargo.toml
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
