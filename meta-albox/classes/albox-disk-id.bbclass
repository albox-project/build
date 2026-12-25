# For recipes with files that name the partitions of this system by PARTUUID.
# The files say @ALBOX_DISK_ID@; the machine sets the MBR disk ID, 8 lower-case
# hex digits, in ALBOX_DISK_ID. Other machines skip the recipe.
ALBOX_DISK_ID ??= ""
PACKAGE_ARCH = "${MACHINE_ARCH}"

python () {
    if not d.getVar("ALBOX_DISK_ID"):
        raise bb.parse.SkipRecipe("the machine does not set ALBOX_DISK_ID")
}

albox_set_disk_id() {
	sed -i 's/@ALBOX_DISK_ID@/${ALBOX_DISK_ID}/g' "$@"
}
