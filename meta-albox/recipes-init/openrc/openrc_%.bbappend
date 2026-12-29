FILESEXTRAPATHS:prepend := "${THISDIR}/files:"

SRC_URI += "file://root.initd file://localmount.confd file://data-ro.initd file://90-albox-ptrace.conf"
# Drop it when OpenRC no longer waits in a blocking open() of its control fifo.
SRC_URI += "file://0001-supervise-daemon-do-not-miss-a-daemon-that-dies-earl.patch"

# networking (ifup) comes from init-ifupdown, whose append has an OpenRC service.
PACKAGECONFIG:remove = "newnet"
RCONFLICTS:${PN}:remove = "init-ifupdown"
# Only the keymaps service needs it, and that is not enabled.
RDEPENDS:${PN}:remove = "kbd"

# These come from udev-init-scripts.
ALBOX_UDEV_SERVICES = "udev udev-trigger udev-settle"
RDEPENDS:${PN} += "eudev udev-init-scripts"

# The complete set of base services. Everything else is enabled by the package
# that ships it (OPENRC_AUTO_ENABLE).
ALBOX_RUNLEVEL_SYSINIT = "sysfs devfs ${ALBOX_UDEV_SERVICES}"
ALBOX_RUNLEVEL_BOOT = "root localmount volatiles modules sysctl hostname"
ALBOX_RUNLEVEL_DEFAULT = "local"
ALBOX_RUNLEVEL_SHUTDOWN = "killprocs data-ro mount-ro"

do_install:append() {
    install -m 0755 ${WORKDIR}/root.initd ${D}${OPENRC_INITDIR}/root
    install -m 0755 ${WORKDIR}/data-ro.initd ${D}${OPENRC_INITDIR}/data-ro
    install -m 0644 ${WORKDIR}/localmount.confd ${D}${OPENRC_CONFDIR}/localmount
    install -d ${D}${sysconfdir}/sysctl.d
    install -m 0644 ${WORKDIR}/90-albox-ptrace.conf ${D}${sysconfdir}/sysctl.d/90-albox-ptrace.conf

    # /etc/inittab starts the login prompts. With both scripts there, OpenRC
    # complains at each boot about a service that is both real and virtual.
    rm -f ${D}${OPENRC_INITDIR}/agetty ${D}${OPENRC_INITDIR}/getty* \
        ${D}${OPENRC_CONFDIR}/agetty ${D}${OPENRC_CONFDIR}/getty*

    rm -rf ${D}${sysconfdir}/runlevels
    albox_runlevel sysinit ${ALBOX_RUNLEVEL_SYSINIT}
    albox_runlevel boot ${ALBOX_RUNLEVEL_BOOT}
    albox_runlevel default ${ALBOX_RUNLEVEL_DEFAULT}
    albox_runlevel shutdown ${ALBOX_RUNLEVEL_SHUTDOWN}
}

albox_runlevel() {
    level=$1
    shift
    install -d ${D}${sysconfdir}/runlevels/$level
    for svc in "$@"; do
        case " ${ALBOX_UDEV_SERVICES} " in
        *" $svc "*) ;;
        *) [ -x ${D}${OPENRC_INITDIR}/$svc ] || bbfatal "no OpenRC service $svc" ;;
        esac
        ln -s ${OPENRC_INITDIR}/$svc ${D}${sysconfdir}/runlevels/$level/$svc
    done
}
