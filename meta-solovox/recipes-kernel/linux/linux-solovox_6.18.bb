SUMMARY = "Linux kernel for Allwinner H618 boards"
DESCRIPTION = "Linux 6.18 stable with the H618 display, audio, Ethernet and AIC8800 \
Wi-Fi drivers that mainline lacks, built from source."
SECTION = "kernel"
LICENSE = "GPL-2.0-only"
LIC_FILES_CHKSUM = "file://COPYING;md5=6bc538ed5bd9a7fc9398086aedcd7e46"
COMPATIBLE_MACHINE = "^solovox-z8pro$"

inherit kernel

# The tree that the Ophub kernels are built from.
SRC_URI = "git://github.com/unifreq/linux-6.18.y.git;protocol=https;branch=main"
SRCREV = "c87d3a2dbb2799f630b348c1ed9c8830005c32a5"
LINUX_VERSION = "6.18.71"
PV = "${LINUX_VERSION}+git"
S = "${WORKDIR}/git"

require recipes-kernel/linux/albox-kernel-config.inc
SRC_URI += " \
    file://h618-base.cfg \
    file://z8pro.cfg \
    file://sun50i-h618-solovox-z8pro.dts;subdir=git/arch/arm64/boot/dts/allwinner \
    file://logo_linux_clut224.ppm;subdir=git/drivers/video/logo \
    file://0001-drm-sun4i-give-the-H616-display-engine-priority-for-.patch \
    file://0002-iommu-sun50i-turn-off-prefetch-for-the-display.patch \
    file://0003-Bluetooth-hci_aic8800-wait-after-the-first-reset.patch \
    file://0004-Bluetooth-hci_aic8800-mask-connection-parameter-requests.patch \
"

DEPENDS += "elfutils-native flex-native openssl-native util-linux-native"

KERNEL_IMAGETYPE = "Image"
# U-Boot loads /boot/Image, and the update tools refuse a boot file that is a
# symlink. Install the image under that name instead of linking to it.
KERNEL_IMAGETYPE_SYMLINK = "0"
KERNEL_DEVICETREE = "allwinner/sun50i-h618-solovox-z8pro.dtb"

do_install:append() {
	mv ${D}/${KERNEL_IMAGEDEST}/${KERNEL_IMAGETYPE}-${KERNEL_VERSION} ${D}/${KERNEL_IMAGEDEST}/${KERNEL_IMAGETYPE}
}
