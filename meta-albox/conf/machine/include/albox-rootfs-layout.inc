# The Albox disk layouts, for a machine that boots them. "duo" has two root
# filesystem slots and is updated online with albox-upgrade; "single" has one.
# Before it includes this file, the machine sets:
#   ALBOX_DISK_ID    MBR disk ID, 8 lower-case hex digits; the PARTUUIDs use it
# and for the duo boot metadata:
#   ALBOX_BOOT_FDT   device tree, a file in /boot of the root filesystem
#   ALBOX_BOOT_ARGS  kernel arguments, without root=
# The machine also provides a WKS_FILE with the partitions below, and a
# bootloader that runs boot.scr from the first partition.
ALBOX_ROOTFS_LAYOUT ??= "duo"
ALBOX_BOOT_KERNEL ??= "/boot/Image"
ALBOX_SLOT_SIZE_MIB ??= "2048"
ALBOX_SLOT_SIZE_BYTES = "${@int(d.getVar('ALBOX_SLOT_SIZE_MIB')) * 1024 * 1024}"
ALBOX_DUO_BOOT_SIZE_MIB ??= "512"
ALBOX_DUO_DATA_SIZE_MIB ??= "256"

WICVARS:append = " ALBOX_ROOTFS_LAYOUT ALBOX_SLOT_SIZE_MIB ALBOX_SLOT_SIZE_BYTES ALBOX_DUO_BOOT_SIZE_MIB ALBOX_DUO_DATA_SIZE_MIB"

ALBOX_LAYOUT_IMAGE = "${@'1' if 'albox-p1-image' in (d.getVar('IMAGE_CLASSES') or '') else ''}"
IMAGE_FSTYPES:append = "${@(' rootfs' if d.getVar('ALBOX_ROOTFS_LAYOUT') == 'duo' else ' rootfs.gz rootfs.bmap') if d.getVar('ALBOX_LAYOUT_IMAGE') == '1' else ''}"
IMAGE_CLASSES += "albox-wic-diskid albox-layout-image albox-p1-image"
do_image_wic[vardeps] += "ALBOX_ROOTFS_LAYOUT ALBOX_SLOT_SIZE_MIB ALBOX_SLOT_SIZE_BYTES"

python () {
    import re

    layout = d.getVar("ALBOX_ROOTFS_LAYOUT")
    if layout not in ("single", "duo"):
        bb.fatal("invalid ALBOX_ROOTFS_LAYOUT=%s (expected single or duo)" % layout)
    if not re.fullmatch("[0-9a-f]{8}", d.getVar("ALBOX_DISK_ID") or ""):
        bb.fatal("invalid ALBOX_DISK_ID=%s (expected 8 lower-case hex digits)" % d.getVar("ALBOX_DISK_ID"))
    for name in ("ALBOX_BOOT_FDT", "ALBOX_BOOT_ARGS"):
        if layout == "duo" and not d.getVar(name):
            bb.fatal("the duo layout needs %s from the machine configuration" % name)

    try:
        slot_mib = int(d.getVar("ALBOX_SLOT_SIZE_MIB"))
    except (TypeError, ValueError):
        bb.fatal("invalid ALBOX_SLOT_SIZE_MIB=%s (expected a positive integer)" % d.getVar("ALBOX_SLOT_SIZE_MIB"))
    if slot_mib <= 0:
        bb.fatal("invalid ALBOX_SLOT_SIZE_MIB=%s (expected a positive integer)" % d.getVar("ALBOX_SLOT_SIZE_MIB"))
}
