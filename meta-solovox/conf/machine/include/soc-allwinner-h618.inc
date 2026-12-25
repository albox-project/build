# Allwinner H618: what every board with this SoC shares. A board config
# requires this file and adds only what is particular to the board.
require conf/machine/include/arm/armv8a/tune-cortexa53.inc
require conf/machine/include/solovox-rootfs-layout.inc

MACHINEOVERRIDES =. "sun50i:allwinner:h618:"
MACHINE_FEATURES = "usbhost usbgadget alsa screen"
SERIAL_CONSOLES ?= "115200;ttyS0"

PREFERRED_PROVIDER_virtual/kernel ?= "linux-solovox"
# NO_RECOMMENDATIONS drops what the kernel only recommends, so name it here. The
# config fragments choose the modules; all of them go into the image.
MACHINE_ESSENTIAL_EXTRA_RDEPENDS += "kernel-base kernel-image kernel-devicetree kernel-modules"

# Mali-G31 with the sun4i display engine.
PACKAGECONFIG:append:pn-mesa = " panfrost kmsro"

# Capabilities that the shared albox-image-* recipes read.
ALBOX_OVERLAY_SUPPORTED ?= "1"
ALBOX_SGC_SUPPORTED ?= "1"
# Compact read-only slots for the graphics image; only the duo layout has them.
ALBOX_GRAPHICS_ROOTFS_FSTYPE ?= "${@'squashfs' if d.getVar('ALBOX_ROOTFS_LAYOUT') == 'duo' else 'ext4'}"

# The boot ROM reads the SPL at 8 KiB. The WKS files put this binary there, and
# the bootloader recipe of the board must deploy it under this name.
UBOOT_BINARY = "u-boot-sunxi-with-spl.bin"
WKS_FILE ?= "solovox-z8pro-${ALBOX_ROOTFS_LAYOUT}${@'-squashfs' if d.getVar('ALBOX_ROOTFS_FSTYPE') == 'squashfs' else ''}.wks.in"
IMAGE_FSTYPES = "wic wic.gz tar.gz wic.bmap"
ALBOX_SOLOVOX_IMAGE = "${@'1' if 'solovox-p1-image' in (d.getVar('IMAGE_CLASSES') or '') else ''}"
IMAGE_FSTYPES:append = "${@(' rootfs' if d.getVar('ALBOX_ROOTFS_LAYOUT') == 'duo' else ' rootfs.gz rootfs.bmap') if d.getVar('ALBOX_SOLOVOX_IMAGE') == '1' else ''}"
IMAGE_CLASSES += "solovox-wic-diskid solovox-layout-image solovox-p1-image"
do_image_wic[depends] += "virtual/bootloader:do_deploy"
do_image_wic[vardeps] += "ALBOX_ROOTFS_LAYOUT ALBOX_SLOT_SIZE_MIB ALBOX_SLOT_SIZE_BYTES"
