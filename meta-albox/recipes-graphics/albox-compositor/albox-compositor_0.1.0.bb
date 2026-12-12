SUMMARY = "Albox Wayland compositor proof of concept"
LICENSE = "Unlicense"
LIC_FILES_CHKSUM = "file://LICENSE;md5=d88e9e08385d2a17052dac348bde4bc1"

# Full git-archive of albox-compositor commit
# b01d3666aa999d85e8fa3ba8a7ea0bc1984e83e4 (T743). The build container sees
# only this repository and the upstream GitHub remote is empty.
SRC_URI = "file://albox-compositor-${PV}.tar.gz \
           file://compositor.toml"
SRC_URI[sha256sum] = "47818801be6ad300180c6d3e755f31eb831e596d517800222176e71b214a968f"
S = "${WORKDIR}/albox-compositor-${PV}"

# Reported by `albox-compositor --version`; the archive carries no .git dir.
export ALBOX_GIT_HASH = "b01d3666aa999d85e8fa3ba8a7ea0bc1984e83e4"

inherit cargo pkgconfig cargo-update-recipe-crates

require albox-compositor-crates.inc

DEPENDS += "seatd libinput libdrm virtual/libgbm virtual/egl virtual/libgles2 wayland libxkbcommon"

CARGO_BUILD_FLAGS:append = " -p albox-compositor --no-default-features --features drm"

do_configure:append() {
    if [ -f ${S}/.cargo/config.toml ]; then
        sed -i '/^\[target\.aarch64-unknown-linux-musl\]/,/^\[/{ /^linker = /d; }' ${S}/.cargo/config.toml
    fi
}

do_install:append() {
    install -d ${D}${bindir}
    install -m 0755 ${B}/target/${TARGET_SYS}/release/albox-compositor ${D}${bindir}/albox-compositor
    install -d ${D}${sysconfdir}/albox
    install -m 0644 ${WORKDIR}/compositor.toml ${D}${sysconfdir}/albox/compositor.toml
}

FILES:${PN} += "${sysconfdir}/albox/compositor.toml"

BBCLASSEXTEND = "native"
