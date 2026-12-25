SUMMARY = "Albox BusyBox root-overlay initramfs"
LICENSE = "MIT"
PACKAGE_INSTALL = "busybox util-linux-blkid e2fsprogs-resize2fs grow-data albox-overlay-init albox-overlay-discover"
IMAGE_FEATURES = ""
IMAGE_LINGUAS = ""
PACKAGE_EXCLUDE = "kernel-image-*"
IMAGE_FSTYPES = "cpio.gz"
IMAGE_NAME_SUFFIX ?= ""
IMAGE_ROOTFS_SIZE = "8192"
IMAGE_ROOTFS_EXTRA_SPACE = "0"
IMAGE_CLASSES = ""
inherit image
# The packages above name the disk; skip this image where they are skipped.
inherit albox-disk-id
ROOTFS_POSTPROCESS_COMMAND += " albox_overlay_initramfs_skeleton;"
albox_overlay_initramfs_skeleton() {
	for dir in proc sys dev data oldroot merged tmp run; do
		install -d -m 0755 ${IMAGE_ROOTFS}/$dir
	done
	[ -e ${IMAGE_ROOTFS}/dev/console ] || mknod -m 0600 ${IMAGE_ROOTFS}/dev/console c 5 1
	[ -e ${IMAGE_ROOTFS}/dev/null ] || mknod -m 0666 ${IMAGE_ROOTFS}/dev/null c 1 3
}
