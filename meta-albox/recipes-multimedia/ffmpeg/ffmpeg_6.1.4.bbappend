# V4L2-Request hardware decode (Cedrus). Patches: Kwiboo/FFmpeg branch
# v4l2-request-n6.1, commits d4ff002..796edf3.
FILESEXTRAPATHS:prepend := "${THISDIR}/${PN}:"

SRC_URI:append = " \
    file://0001-avutil-add-av_buffer_pool_flush.patch \
    file://0002-Add-common-V4L2-request-API-code.patch \
    file://0003-h264dec-add-ref_pic_marking-and-pic_order_cnt-bit_si.patch \
    file://0004-Add-V4L2-request-API-h264-hwaccel.patch \
    file://0005-Add-V4L2-request-API-mpeg2-hwaccel.patch \
    file://0006-Add-V4L2-request-API-vp8-hwaccel.patch \
    file://0007-Add-V4L2-request-API-hevc-hwaccel.patch \
    file://0008-Add-V4L2-request-API-vp9-hwaccel.patch \
    file://0009-HACK-hwcontext_drm-do-not-require-drm-device.patch \
    file://0010-WIP-add-NV15-and-NV20-support.patch \
    file://0011-v4l2-request-api-add-new-codecs.patch \
"

PACKAGECONFIG[libdrm] = "--enable-libdrm,--disable-libdrm,libdrm"
PACKAGECONFIG[libudev] = "--enable-libudev,--disable-libudev,udev"
PACKAGECONFIG[v4l2-request] = "--enable-v4l2-request,--disable-v4l2-request,libdrm udev"
PACKAGECONFIG:append = " libdrm libudev v4l2-request"
