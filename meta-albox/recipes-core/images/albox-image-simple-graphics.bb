SUMMARY = "Albox embedded Linux image with graphics userspace"
LICENSE = "MIT"
require recipes-core/images/albox-image-essential.bb
require recipes-core/images/albox-image-simple-graphics-common.inc

ALBOX_BOOT_PROFILE = "dev"

IMAGE_INSTALL:append = " glmark2"
IMAGE_INSTALL:append = "${@' sgc-examples' if d.getVar('ALBOX_SGC_SUPPORTED') == '1' else ''}"
