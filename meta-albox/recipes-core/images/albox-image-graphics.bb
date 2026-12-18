SUMMARY = "Albox managed Wayland development image"
LICENSE = "MIT"
require recipes-core/images/albox-image-essential.bb

ALBOX_BOOT_PROFILE:solovox-z8pro = "dev"
IMAGE_FEATURES:remove:solovox-z8pro = "read-only-rootfs"

IMAGE_INSTALL:append = " seatd wayland wayland-utils libinput libdrm libgbm mesa-megadriver libegl-mesa libgles2-mesa libxkbcommon xkeyboard-config ir-keytable solovox-ir-keymap ttf-dejavu-sans albox-dispatcher albox-compositor albox-launcher-fixture albox-managed-init albox-registry"
inherit albox-spawn-table

# The milestone forbids privilege bits; recovery is root-only, so base account tools become root-only.
ALBOX_GRAPHICS_SUID_STRIP = "/bin/busybox.suid /bin/su.shadow /usr/bin/chage /usr/bin/chfn.shadow /usr/bin/chsh.shadow /usr/bin/expiry /usr/bin/gpasswd /usr/bin/newgidmap /usr/bin/newgrp.shadow /usr/bin/newuidmap /usr/bin/passwd.shadow"

albox_graphics_strip_privilege_bits() {
    for p in ${ALBOX_GRAPHICS_SUID_STRIP}; do
        f="${IMAGE_ROOTFS}$p"
        if [ -f "$f" ] && [ ! -L "$f" ]; then
            chmod ug-s "$f" || bbfatal "cannot strip $p"
        fi
    done
    left=$(find "${IMAGE_ROOTFS}" -xdev ! -type l -perm /6000 -print) || bbfatal "privilege scan failed"
    if [ -n "$left" ]; then
        bbfatal "setuid/setgid entries in managed image: $left"
    fi
}
ROOTFS_POSTPROCESS_COMMAND:prepend = "albox_graphics_strip_privilege_bits; "


do_rootfs[depends] += "albox-registry-native:do_populate_sysroot"

albox_graphics_check_preferences() {
    albox-registry check --allow-nonroot-owner "${IMAGE_ROOTFS}${sysconfdir}/albox-preference" || \
        bbfatal "preference declaration check failed"
}
ROOTFS_POSTPROCESS_COMMAND:append = " albox_graphics_check_preferences; "
