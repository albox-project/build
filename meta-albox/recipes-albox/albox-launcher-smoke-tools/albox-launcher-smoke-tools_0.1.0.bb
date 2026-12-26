SUMMARY = "On-board test tools for the Albox launcher session"
DESCRIPTION = "Virtual keyboard, dispatcher probe and launcher observer used by \
scripts/board-debug.sh and the graphics smoke. For development images only."
LICENSE = "Unlicense"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/Unlicense;md5=7246f848faa4e9c9fc0ea91122d6e680"

SRC_URI = "file://launcher-smoke-wrapper.c \
           file://launcher-smoke-probe.c \
           file://launcher-smoke-input.c \
           file://albox-debug-keys.initd"
S = "${WORKDIR}"
B = "${WORKDIR}/build"

inherit openrc
OPENRC_SERVICES:${PN} = "albox-debug-keys"
OPENRC_AUTO_ENABLE:${PN} = "enable"

PACKAGE_DEBUG_SPLIT_STYLE = "debug-file-directory"

TOOLS_DIR = "/usr/apps/com.albox.app.launcher"

do_compile() {
    for tool in launcher-smoke-wrapper launcher-smoke-probe launcher-smoke-input; do
        install -m 0644 ${WORKDIR}/${tool}.c ${B}/${tool}.c
        ${CC} ${CFLAGS} ${LDFLAGS} -Wall -Wextra -o ${B}/${tool} ${B}/${tool}.c
    done
}

do_install() {
    install -d ${D}${TOOLS_DIR}
    install -m 0755 ${B}/launcher-smoke-wrapper ${B}/launcher-smoke-probe ${B}/launcher-smoke-input ${D}${TOOLS_DIR}/
    install -d ${D}/etc/albox
    install -m 0644 /dev/null ${D}/etc/albox/debug-capable
    openrc_install_initd ${WORKDIR}/albox-debug-keys.initd
}

FILES:${PN} = "${TOOLS_DIR} /etc/albox/debug-capable"
