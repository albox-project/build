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
"

DEPENDS += "elfutils-native flex-native openssl-native util-linux-native"

KERNEL_IMAGETYPE = "Image"
KERNEL_DEVICETREE = "allwinner/sun50i-h618-solovox-z8pro.dtb"
