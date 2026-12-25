# Write the MBR disk ID that the PARTUUIDs in the boot files and tools use.
# IMAGE_CMD:wic runs before image_types_wic creates the compressed wic.gz and
# wic.bmap outputs. For duo, populate p1 before either conversion runs.
IMAGE_CMD:wic:append () {
	if [ "${USING_WIC}" = "1" ]; then
	python3 -c 'import struct,sys; f=open(sys.argv[1],"r+b"); f.seek(440); f.write(struct.pack("<I", int(sys.argv[2], 16)))' "$out.wic" "${ALBOX_DISK_ID}"
	actual=$(python3 -c 'import struct,sys; f=open(sys.argv[1],"rb"); f.seek(440); print("%08x" % struct.unpack("<I", f.read(4)))' "$out.wic")
	[ "$actual" = "${ALBOX_DISK_ID}" ] || bbfatal "Unexpected MBR disk ID: $actual"
	if [ "${ALBOX_ROOTFS_LAYOUT}" = "duo" ]; then
		script="${WORKDIR}/albox-duo-finalize.sh"
		[ -f "$script" ] || bbfatal "Missing duo finalizer: $script"
		work="${WORKDIR}/duo-finalize"
		install -d "$work"
		sh "$script" p1 "$out.wic" "${IMAGE_ROOTFS}" "$work/boot-stage" "$work" \
			"${ALBOX_DUO_BOOT_SIZE_MIB}" \
			"${ALBOX_SLOT_SIZE_MIB}" "${ALBOX_DUO_DATA_SIZE_MIB}" "${ALBOX_ROOTFS_FSTYPE}"
	fi
	fi
}
