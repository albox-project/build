SUMMARY = "Albox Wayland compositor proof of concept"
LICENSE = "Unlicense"
LIC_FILES_CHKSUM = "file://LICENSE;md5=d88e9e08385d2a17052dac348bde4bc1"

SRC_URI = "git://github.com/albox-project/albox-compositor.git;protocol=https;branch=main \
           file://compositor.toml \
           file://compositor-session.toml \
           file://compositor-preference.toml"
SRCREV = "2b15a916b50d121aacba2108d6f0e74205eccac2"
SRCREV_albox-ipc = "54ec144bbad3963bda885c8be28d2de11100377d"
SRCREV_FORMAT = "default_albox-ipc"
S = "${WORKDIR}/git"

export ALBOX_GIT_HASH = "2b15a916b50d121aacba2108d6f0e74205eccac2"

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
    install -d ${D}${sysconfdir}/albox-compositor
    install -m 0644 ${WORKDIR}/compositor.toml ${D}${sysconfdir}/albox-compositor/compositor.toml
    install -m 0644 ${WORKDIR}/compositor-session.toml ${D}${sysconfdir}/albox-compositor/compositor-session.toml
    install -d ${D}${sysconfdir}/albox-preference
    install -m 0644 ${WORKDIR}/compositor-preference.toml ${D}${sysconfdir}/albox-preference/compositor.toml
}

FILES:${PN} += "${sysconfdir}/albox-compositor/compositor.toml ${sysconfdir}/albox-compositor/compositor-session.toml ${sysconfdir}/albox-preference/compositor.toml"

BBCLASSEXTEND = "native"
