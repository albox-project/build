SUMMARY = "Development-only managed session init helpers"
DESCRIPTION = "Static managed-session accounts and supervisor; not installed in production images"
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COREBASE}/meta/COPYING.MIT;md5=3da9cfbcb788c80a0384361b4de20420"

SRC_URI = " \
    file://albox-supervise \
    file://managed-inittab \
    file://passwd \
    file://group \
"

S = "${WORKDIR}"

inherit useradd
USERADDEXTENSION = "useradd-staticids"
USERADD_UID_TABLES = "${THISDIR}/files/passwd"
USERADD_GID_TABLES = "${THISDIR}/files/group"
USERADD_ERROR_DYNAMIC = "error"
USERADD_PACKAGES = "${PN}"
GROUPADD_PARAM:${PN} = "--system seatd"
USERADD_PARAM:${PN} = "--no-create-home --gid albox --shell /bin/false albox; --no-create-home --gid albox-sys --groups seatd --shell /bin/false albox-sys"

RDEPENDS:${PN} = "busybox seatd"

do_install() {
    install -D -m 0755 ${WORKDIR}/albox-supervise ${D}${base_sbindir}/albox-supervise
    install -D -m 0644 ${WORKDIR}/managed-inittab ${D}${sysconfdir}/inittab.d/albox-managed
}

FILES:${PN} = "${base_sbindir}/albox-supervise ${sysconfdir}/inittab.d/albox-managed"
