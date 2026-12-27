SUMMARY = "Albox TV-box launcher, Wayland client build"

# Full git-archive of albox-launcher commit
# a0033c864b332af8716d3dfceb47c117c32960f6. The build container sees
# only this repository.
SRC_URI = "file://albox-launcher-${PV}.tar.gz \
           file://app.toml"
SRC_URI[sha256sum] = "dca4c6d1e6bdfc2c70478448c08166ba202180d4b47b90189427db0c1b98e158"
S = "${WORKDIR}/albox-launcher-${PV}"

# Skia OpenGL is the renderer (Slint's chain falls back to software); the
# launcher logs the renderer in use to launcher.log (debug on) as LAUNCHER_RENDERER.
CARGO_BUILD_FLAGS:append = " --no-default-features --features backend-wayland,renderer-skia-opengl,renderer-software"

# Skia: rust-skia's prebuilt aarch64 archive (release 0.157.0, built from the
# skia-bindings 0.157.0 commit). devtool's externalsrc drops https entries, so
# do_compile checks the file in DL_DIR itself.
SKIA_ARCHIVE = "skia-binaries-30669978c3f39a73e8a7-aarch64-unknown-linux-gnu-ganesh-gl-jpegd-jpege-pdf-vulkan.tar.gz"
SKIA_ARCHIVE_SHA256 = "97867bf5aebc2c5197199db5f1356a76d420b821be1776a3e5fb69510b1693f7"
SRC_URI += "https://github.com/rust-skia/skia-binaries/releases/download/0.157.0/${SKIA_ARCHIVE};name=skia;unpack=0 \
            file://skia-musl-shim.c \
            file://skia-NOTICE \
            file://skia-vma-LICENSE"
SRC_URI[skia.sha256sum] = "${SKIA_ARCHIVE_SHA256}"
export SKIA_BINARIES_URL = "file://${DL_DIR}/${SKIA_ARCHIVE}"
RUSTFLAGS:append = " -C link-arg=${B}/skia-musl-shim.o"

do_compile:prepend() {
    echo "${SKIA_ARCHIVE_SHA256}  ${DL_DIR}/${SKIA_ARCHIVE}" | sha256sum -c - \
        || bbfatal "Skia archive missing or wrong: ${DL_DIR}/${SKIA_ARCHIVE}"
    ${CC} ${CFLAGS} -c ${WORKDIR}/skia-musl-shim.c -o ${B}/skia-musl-shim.o
}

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
    install -D -m 0644 ${S}/data/launcher-preference.toml ${D}${sysconfdir}/albox-preference/launcher.toml
    install -D -m 0644 ${S}/assets/home-wallpaper.jpg ${D}${datadir}/albox-launcher/home-wallpaper.jpg
    install -d ${D}${datadir}/albox-launcher/licenses
    tar -xzf ${DL_DIR}/${SKIA_ARCHIVE} -O skia-binaries/LICENSE_SKIA > ${D}${datadir}/albox-launcher/licenses/skia-LICENSE
    install -m 0644 ${COMMON_LICENSE_DIR}/libpng-2.0 ${D}${datadir}/albox-launcher/licenses/libpng
    install -m 0644 ${COMMON_LICENSE_DIR}/MIT ${D}${datadir}/albox-launcher/licenses/expat
    install -m 0644 ${COMMON_LICENSE_DIR}/Zlib ${D}${datadir}/albox-launcher/licenses/zlib
    install -m 0644 ${WORKDIR}/skia-vma-LICENSE ${D}${datadir}/albox-launcher/licenses/vulkanmemoryallocator
    install -m 0644 ${WORKDIR}/skia-NOTICE ${D}${datadir}/albox-launcher/licenses/NOTICE
}

FILES:${PN} += "/usr/apps/com.albox.app.launcher/albox-launcher /usr/apps/com.albox.app.launcher/app.toml ${datadir}/albox-launcher/home-wallpaper.jpg ${datadir}/albox-launcher/licenses ${sysconfdir}/albox-preference/launcher.toml"
