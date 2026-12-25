SUMMARY = "Albox session services and static accounts"
DESCRIPTION = "OpenRC services for the Albox daemons, all of which need albox-ipc-broker"
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COREBASE}/meta/COPYING.MIT;md5=3da9cfbcb788c80a0384361b4de20420"

ALBOX_SERVICES = "albox-ipc-broker albox-compositor albox-registry albox-spawn albox-dispatcher"

SRC_URI = " \
    ${@' '.join('file://%s.initd' % s for s in d.getVar('ALBOX_SERVICES').split())} \
    file://albox-service.sh \
    file://albox-compositor-run \
    file://passwd \
    file://group \
"

S = "${WORKDIR}"

inherit openrc useradd
OPENRC_SERVICES:${PN} = "${ALBOX_SERVICES}"
OPENRC_AUTO_ENABLE:${PN} = "enable"

USERADDEXTENSION = "useradd-staticids"
USERADD_UID_TABLES = "${THISDIR}/files/passwd"
USERADD_GID_TABLES = "${THISDIR}/files/group"
USERADD_ERROR_DYNAMIC = "error"
USERADD_PACKAGES = "${PN}"
GROUPADD_PARAM:${PN} = "--system seatd; --system video"
USERADD_PARAM:${PN} = "--no-create-home --gid albox --shell /bin/false albox; --no-create-home --gid albox-sys --groups seatd,video --shell /bin/false albox-sys"

RDEPENDS:${PN} = "busybox seatd base-passwd albox-ipc-broker"

do_install() {
    for svc in ${ALBOX_SERVICES}; do
        openrc_install_initd ${WORKDIR}/$svc.initd
    done
    install -D -m 0644 ${WORKDIR}/albox-service.sh ${D}${libexecdir}/albox/albox-service.sh
    install -m 0755 ${WORKDIR}/albox-compositor-run ${D}${libexecdir}/albox/albox-compositor-run
}

FILES:${PN} = "${libexecdir}/albox"
