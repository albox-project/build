SUMMARY = "Session supervisor and static accounts"
DESCRIPTION = "Included in the graphics image; inactive inittab fragment keeps the session disabled by default"
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COREBASE}/meta/COPYING.MIT;md5=3da9cfbcb788c80a0384361b4de20420"

SRC_URI = " \
    file://albox-supervise \
    file://session-inittab \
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
GROUPADD_PARAM:${PN} = "--system seatd; --system video"
USERADD_PARAM:${PN} = "--no-create-home --gid albox --shell /bin/false albox; --no-create-home --gid albox-sys --groups seatd,video --shell /bin/false albox-sys"

RDEPENDS:${PN} = "busybox busybox-mdev seatd base-passwd albox-ipc-broker"

do_install() {
    install -D -m 0755 ${WORKDIR}/albox-supervise ${D}${base_sbindir}/albox-supervise
    install -D -m 0644 ${WORKDIR}/session-inittab ${D}${sysconfdir}/inittab.d/albox-session
}

# Graphics image: the compositor user (albox-sys, group video) needs the
# GPU nodes because Mesa opens the render node itself. /dev/input stays root
# behind seatd; the app user gets no access.
pkg_postinst:${PN}() {
    conf="$D${sysconfdir}/mdev.conf"
    [ -f "$conf" ] || exit 1
    rule='dri/.* 0:44 0660'
    grep -Fqx "$rule" "$conf" || printf '%s\n' "$rule" >> "$conf"
}

FILES:${PN} = "${base_sbindir}/albox-supervise ${sysconfdir}/inittab.d/albox-session"
