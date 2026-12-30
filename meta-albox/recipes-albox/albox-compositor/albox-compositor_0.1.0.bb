SUMMARY = "Albox Wayland compositor proof of concept"
LICENSE = "Unlicense"
LIC_FILES_CHKSUM = "file://LICENSE;md5=d88e9e08385d2a17052dac348bde4bc1"

SRC_URI = "git://github.com/albox-project/albox-compositor.git;protocol=https;branch=main \
           file://compositor.toml \
           file://compositor-session.toml"
SRCREV = "546b6b9e18dd94009919572b34706e7a62e69f6e"
S = "${WORKDIR}/git"

export ALBOX_GIT_HASH = "546b6b9e18dd94009919572b34706e7a62e69f6e"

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
    install -d -m 0755 ${D}${sysconfdir}/albox-ipc-broker/identity.d
    install -m 0644 ${S}/files/albox-ipc/com.albox.system.compositor.toml ${D}${sysconfdir}/albox-ipc-broker/identity.d/
    install -d -m 0755 ${D}${datadir}/albox-ipc/interfaces
    install -m 0644 ${S}/files/albox-ipc/com.albox.system.compositor.interface.toml ${D}${datadir}/albox-ipc/interfaces/com.albox.system.compositor.toml
    install -d -m 0755 ${D}${sysconfdir}/albox-ipc-broker/acl.d
    install -m 0644 ${S}/files/albox-ipc/com.albox.system.compositor.acl.toml ${D}${sysconfdir}/albox-ipc-broker/acl.d/com.albox.system.compositor.toml
}

FILES:${PN} += "${sysconfdir}/albox-compositor/compositor.toml ${sysconfdir}/albox-compositor/compositor-session.toml ${sysconfdir}/albox-ipc-broker/identity.d/com.albox.system.compositor.toml ${sysconfdir}/albox-ipc-broker/acl.d/com.albox.system.compositor.toml ${datadir}/albox-ipc/interfaces/com.albox.system.compositor.toml"

BBCLASSEXTEND = "native"
