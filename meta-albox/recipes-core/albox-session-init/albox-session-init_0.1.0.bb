SUMMARY = "Albox session services and static accounts"
DESCRIPTION = "OpenRC services for the Albox daemons; registry and dispatcher use albox-ipc-broker"
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COREBASE}/meta/COPYING.MIT;md5=3da9cfbcb788c80a0384361b4de20420"

ALBOX_SERVICES = "albox-ipc-broker albox-compositor albox-registry albox-spawn albox-dispatcher"

SRC_URI = " \
    ${@' '.join('file://%s.initd' % s for s in d.getVar('ALBOX_SERVICES').split())} \
    file://albox-service.sh \
    file://albox-compositor-run \
    file://albox-tty1-getty \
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
GROUPADD_PARAM:${PN} = "--system albox; --system albox-sys; --system seatd; --system video; --system albox-syslog"
USERADD_PARAM:${PN} = "--no-create-home --gid albox --shell /bin/false albox; --no-create-home --gid albox-sys --groups albox-syslog --shell /bin/false albox-sys; --no-create-home --gid albox-compositor --groups seatd,video,albox-syslog --shell /bin/false albox-compositor; --no-create-home --gid albox-bus --groups albox-syslog --shell /bin/false albox-bus; --no-create-home --gid albox-registry --groups albox-syslog --shell /bin/false albox-registry"

RDEPENDS:${PN} = "busybox seatd base-passwd albox-ipc-broker"

do_install() {
    for svc in ${ALBOX_SERVICES}; do
        openrc_install_initd ${WORKDIR}/$svc.initd
    done
    install -D -m 0644 ${WORKDIR}/albox-service.sh ${D}${libexecdir}/albox/albox-service.sh
    install -m 0755 ${WORKDIR}/albox-compositor-run ${D}${libexecdir}/albox/albox-compositor-run
    install -m 0755 ${WORKDIR}/albox-tty1-getty ${D}${libexecdir}/albox/albox-tty1-getty
    broker_user=$(RC_SVCNAME=albox-ipc-broker; set +u; . "${WORKDIR}/albox-service.sh"; cmd_line=$(grep '^command_user=' "${WORKDIR}/albox-ipc-broker.initd" || true); [ -n "$cmd_line" ] && eval "$cmd_line" && printf '%s\n' "${command_user%%:*}") || broker_user=
    [ -n "$broker_user" ] || bbfatal "cannot resolve command_user from albox-ipc-broker.initd"
    broker_uid=$(awk -F: -v u="$broker_user" '$1 == u { print $3; exit }' "${WORKDIR}/passwd")
    case "$broker_uid" in
        ""|*[!0-9]*) bbfatal "cannot resolve numeric UID for broker user $broker_user" ;;
    esac
    install -d -m 0755 ${D}${sysconfdir}/albox-ipc-broker
    printf '%s\n' "$broker_uid" > ${D}${sysconfdir}/albox-ipc-broker/broker-uid
    chmod 0644 ${D}${sysconfdir}/albox-ipc-broker/broker-uid
}

FILES:${PN} = "${libexecdir}/albox ${sysconfdir}/albox-ipc-broker/broker-uid"
