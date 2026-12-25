SUMMARY = "Albox launcher fixture app"
LICENSE = "Unlicense"
LIC_FILES_CHKSUM = "file://LICENSE;md5=d88e9e08385d2a17052dac348bde4bc1"

SRC_URI = "git://github.com/albox-project/albox-dispatcher.git;protocol=https;branch=main \
           file://app.toml \
           file://alpha-test.toml \
           file://second-test.toml \
           file://icon.svg \
           file://launcher-smoke-wrapper.c \
           file://launcher-smoke-probe.c \
           file://launcher-smoke-input.c \
           file://albox-debug-keys.initd"
SRCREV = "ad4e12b900b1416c780b9c7c45aad6b3b8812bf9"
S = "${WORKDIR}/git"

inherit cargo openrc
OPENRC_PACKAGES = "albox-launcher-smoke-tools"
OPENRC_SERVICES:albox-launcher-smoke-tools = "albox-debug-keys"
OPENRC_AUTO_ENABLE:albox-launcher-smoke-tools = "enable"

require ../albox-dispatcher/albox-dispatcher-crates.inc

CARGO_BUILD_FLAGS:append = " -p launcher-fixture"
PACKAGE_DEBUG_SPLIT_STYLE = "debug-file-directory"

do_compile:append() {
    for tool in launcher-smoke-wrapper launcher-smoke-probe launcher-smoke-input; do
        install -m 0644 ${WORKDIR}/${tool}.c ${B}/${tool}.c
        ${CC} ${CFLAGS} ${LDFLAGS} -Wall -Wextra -o ${B}/${tool} ${B}/${tool}.c
    done
}

do_install:append() {
    rm -f ${D}${bindir}/launcher-fixture
    rmdir ${D}${bindir} 2>/dev/null || true
    install -d ${D}/usr/apps/com.albox.app.launcher-fixture
    install -m 0755 ${B}/target/${TARGET_SYS}/release/launcher-fixture ${D}/usr/apps/com.albox.app.launcher-fixture/launcher-fixture
}

do_install:append() {
    install -m 0644 ${WORKDIR}/app.toml ${D}/usr/apps/com.albox.app.launcher-fixture/app.toml
    install -m 0644 ${WORKDIR}/icon.svg ${D}/usr/apps/com.albox.app.launcher-fixture/icon.svg

    for id in alpha-test second-test; do
        install -d ${D}/usr/apps/com.albox.app.$id
        install -m 0755 ${B}/target/${TARGET_SYS}/release/launcher-fixture ${D}/usr/apps/com.albox.app.$id/$id
        install -m 0644 ${WORKDIR}/$id.toml ${D}/usr/apps/com.albox.app.$id/app.toml
        install -m 0644 ${WORKDIR}/icon.svg ${D}/usr/apps/com.albox.app.$id/icon.svg
    done
    install -d ${D}/usr/apps/com.albox.app.launcher
    install -m 0755 ${B}/launcher-smoke-wrapper ${D}/usr/apps/com.albox.app.launcher/launcher-smoke-wrapper
    install -m 0755 ${B}/launcher-smoke-probe ${D}/usr/apps/com.albox.app.launcher/launcher-smoke-probe
    install -m 0755 ${B}/launcher-smoke-input ${D}/usr/apps/com.albox.app.launcher/launcher-smoke-input
    install -d ${D}/etc/albox
    install -m 0644 /dev/null ${D}/etc/albox/debug-capable
    openrc_install_initd ${WORKDIR}/albox-debug-keys.initd
}

PACKAGES =+ "albox-launcher-smoke-apps albox-launcher-smoke-tools"
FILES:${PN} += "/usr/apps/com.albox.app.launcher-fixture"
FILES:albox-launcher-smoke-apps = "/usr/apps/com.albox.app.alpha-test /usr/apps/com.albox.app.second-test"
FILES:albox-launcher-smoke-tools = "/usr/apps/com.albox.app.launcher/launcher-smoke-wrapper /usr/apps/com.albox.app.launcher/launcher-smoke-probe /usr/apps/com.albox.app.launcher/launcher-smoke-input /etc/albox/debug-capable"
