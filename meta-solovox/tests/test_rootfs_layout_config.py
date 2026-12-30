#!/usr/bin/env python3

import gzip
import pathlib
import re
import subprocess
import sys
import tempfile
from unittest.mock import patch

from layout_files import render, setting

ROOT = pathlib.Path(__file__).resolve().parents[2]
MACHINE = ROOT / "meta-solovox/conf/machine/solovox-z8pro.conf"
SOC_INC = ROOT / "meta-solovox/conf/machine/include/soc-allwinner-h618.inc"
LAYOUT_INC = ROOT / "meta-albox/conf/machine/include/albox-rootfs-layout.inc"
SINGLE_WKS = ROOT / "meta-solovox/wic/solovox-z8pro-single.wks.in"
DUO_WKS = ROOT / "meta-solovox/wic/solovox-z8pro-duo.wks.in"
LAYOUT_CLASS = ROOT / "meta-albox/classes/albox-layout-image.bbclass"
WIC_CLASS = ROOT / "poky/meta/classes-recipe/image_types_wic.bbclass"
P1_CLASS = ROOT / "meta-albox/classes/albox-p1-image.bbclass"
INITRAMFS = ROOT / "meta-solovox/recipes-core/images/albox-flash-initramfs.bb"
INITRAMFS_ARCHIVE = ROOT / "tmp/deploy/images/solovox-z8pro/albox-flash-initramfs-solovox-z8pro.cpio.gz"
EXTLINUX = ROOT / "meta-solovox/recipes-core/images/files/extlinux-single.conf"
COMMON = ROOT / "meta-albox/recipes-core/albox-common-writer"
LIB = COMMON / "files/albox-writer-lib.sh"
STREAM = COMMON / "files/albox-flash-stream.c"
COMMON_RECIPE = COMMON / "albox-common-writer_1.0.bb"
FLASH_RECIPE = ROOT / "meta-solovox/recipes-core/flash-mode/albox-flash_1.0.bb"
FLASH_MODE_RECIPE = ROOT / "meta-solovox/recipes-core/flash-mode/flash-mode_1.0.bb"
HELPER = ROOT / "meta-albox/recipes-core/images/files/albox-duo-finalize.sh"
DUO_SELECTOR = ROOT / "meta-albox/recipes-core/images/files/extlinux-duo.conf"
IMAGE_APPEND = ROOT / "meta-solovox/recipes-core/images/albox-image-%.bbappend"
IMAGE_COMMON = ROOT / "meta-albox/recipes-core/images/albox-image-layout.inc"
SIMPLE_GRAPHICS_RECIPE = ROOT / "meta-albox/recipes-core/images/albox-image-simple-graphics.bb"
GRAPHICS_RECIPE = ROOT / "meta-albox/recipes-core/images/albox-image-graphics.bb"
ALBOX_IMAGE_COMMON = ROOT / "meta-albox/recipes-core/images/albox-image-common.inc"
UPGRADE_RECIPE = ROOT / "meta-albox/recipes-core/albox-upgrade/albox-upgrade_1.0.bb"
GROW_DATA = ROOT / "meta-albox/recipes-core/grow-data/files/grow-data"


def machine_config():
    board = MACHINE.read_text()
    assert "require conf/machine/include/soc-allwinner-h618.inc" in board
    # Every H618 board shares these, so a copy in the board config would drift.
    for name in ("MACHINEOVERRIDES", "WKS_FILE", "IMAGE_FSTYPES", "IMAGE_CLASSES", "UBOOT_BINARY"):
        assert not re.search(r"^%s\b" % name, board, re.M), "%s belongs in the SoC include" % name
    return SOC_INC.read_text() + board


def variable(name, text):
    match = re.search(r"^%s\s*\?\?=\s*\"([^\"]*)\"" % re.escape(name), text, re.M)
    if not match:
        match = re.search(r"^%s\s*\+?=\s*\"([^\"]*)\"" % re.escape(name), text, re.M)
    if not match:
        raise AssertionError("missing variable %s" % name)
    return match.group(1)


class MetadataVars:
    def __init__(self, values):
        self.values = values

    def getVar(self, name):
        return self.values[name]


def override(name, text):
    match = re.search(r"^%s\s*\??=\s*\"([^\"]+)\"" % re.escape(name), text, re.M)
    assert match, "missing override %s" % name
    return match.group(1)


def expand_bitbake_value(value, variables):
    def inline(match):
        expression = match.group(1)
        return str(eval(expression, {"__builtins__": {}}, {"d": MetadataVars(variables)}))

    expanded = re.sub(r"\$\{@(.+?)\}", inline, value)
    return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}",
                  lambda match: str(variables[match.group(1)]), expanded)


def check_image_fstype_selection():
    simple = SIMPLE_GRAPHICS_RECIPE.read_text()
    graphics = GRAPHICS_RECIPE.read_text()
    common_fstype = variable("ALBOX_ROOTFS_FSTYPE", ALBOX_IMAGE_COMMON.read_text())
    machine = machine_config()
    machine_wks = override("WKS_FILE", machine)
    graphics_fstype = override("ALBOX_GRAPHICS_ROOTFS_FSTYPE", machine)
    assert common_fstype == "ext4", common_fstype
    assert "ALBOX_ROOTFS_FSTYPE" not in simple
    assert "WKS_FILE =" not in simple and "WKS_FILE =" not in graphics
    assert 'ALBOX_BOOT_PROFILE = "dev"' in graphics
    assert 'ALBOX_ROOTFS_FSTYPE = "${ALBOX_GRAPHICS_ROOTFS_FSTYPE}"' in graphics
    assert 'ALBOX_OVERLAY_SUPPORTED ?= "1"' in machine
    assert "proof" not in graphics.lower()
    assert 'bbfatal "SquashFS rootfs requires duo"' in IMAGE_COMMON.read_text()
    assert "proof metadata lacks" not in HELPER.read_text()
    for layout, expected_type, suffix in (
        ("duo", "squashfs", "-squashfs"),
        ("single", "ext4", ""),
    ):
        variables = {"ALBOX_ROOTFS_LAYOUT": layout}
        fstype = expand_bitbake_value(graphics_fstype, variables)
        assert fstype == expected_type, (layout, fstype)
        variables["ALBOX_ROOTFS_FSTYPE"] = fstype
        wks = expand_bitbake_value(machine_wks, variables)
        assert wks == "solovox-z8pro-%s%s.wks.in" % (layout, suffix), (layout, wks)
        simple_wks = expand_bitbake_value(machine_wks, {
            "ALBOX_ROOTFS_LAYOUT": layout, "ALBOX_ROOTFS_FSTYPE": common_fstype})
        assert simple_wks == "solovox-z8pro-%s.wks.in" % layout, (layout, simple_wks)
        print("PASS %s selection: graphics %s/%s, simple-graphics %s/%s" %
              (layout, fstype, wks, common_fstype, simple_wks))


def check_wicvars(layout_inc, wic_class):
    assert not re.search(r'^WICVARS\s*(?:\+=|=|\?=|=+)', layout_inc, re.M), \
        "WICVARS immediate assignment drops the Poky default"
    append = re.search(r'^WICVARS:append\s*=\s*"([^"]*)"', layout_inc, re.M)
    assert append, "missing WICVARS:append in layout include"
    default = re.search(r'^WICVARS\s*\?=\s*"([^"]*)"', wic_class, re.M)
    assert default, "missing WICVARS ?= in Poky wic class"
    assert "RECIPE_SYSROOT_NATIVE" in default.group(1).split(), default.group(0)
    for name in ("ALBOX_ROOTFS_LAYOUT", "ALBOX_SLOT_SIZE_MIB", "ALBOX_SLOT_SIZE_BYTES",
                 "ALBOX_DUO_BOOT_SIZE_MIB", "ALBOX_DUO_DATA_SIZE_MIB"):
        assert name in append.group(1).split(), name
    print("WICVARS default+append: RECIPE_SYSROOT_NATIVE + 5 ALBOX names")


def check_duo_fstab_hook(append):
    match = re.search(r"^albox_set_duo_fstab\(\) \{(.*?)^\}", append, re.M | re.S)
    assert match, "missing albox_set_duo_fstab"
    with tempfile.TemporaryDirectory() as temporary:
        root = pathlib.Path(temporary)
        (root / "etc").mkdir()
        fstab = root / "etc/fstab"
        fstab.write_text("LABEL=rootfs / ext4 defaults 0 1\nLABEL=data /mnt/data ext4 defaults 0 2\n")
        script = (
            'bbfatal() { echo "$*" >&2; exit 90; }\nALBOX_ROOTFS_FSTYPE=ext4\n'
            f'IMAGE_ROOTFS="{root}"\n'
            'albox_set_duo_fstab() {\n' + match.group(1) + '\n}\n'
            'albox_set_duo_fstab\n'
        )
        result = subprocess.run(["sh", "-c", script], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        contents = fstab.read_text()
        assert contents.startswith("/dev/root / ext4 ")
        assert contents.count("LABEL=boot /boot ext4 ro 0 2\n") == 1
        assert contents.count("LABEL=data /mnt/data ") == 1 and "/rootfs-B" not in contents
        fstab.write_text("LABEL=rootfs / ext4 defaults 0 1\nLABEL=data /mnt/data ext4 defaults 0 2\n")
        squash_script = script.replace('albox_set_duo_fstab\n', 'ALBOX_ROOTFS_FSTYPE=squashfs\nalbox_set_duo_fstab\n')
        squash = subprocess.run(["sh", "-c", squash_script], capture_output=True, text=True)
        assert squash.returncode == 0, squash.stderr
        assert fstab.read_text().startswith("/dev/root / squashfs ")
        assert fstab.read_text().count("LABEL=boot /boot ext4 ro 0 2\n") == 1
        for bad_opts in ("defaults", "rw", "ro,rw"):
            fstab.write_text(f"LABEL=rootfs / ext4 defaults 0 1\nLABEL=data /mnt/data ext4 defaults 0 2\nLABEL=boot /boot ext4 {bad_opts} 0 2\n")
            bad_res = subprocess.run(["sh", "-c", script], capture_output=True, text=True)
            assert bad_res.returncode != 0 and "Unexpected /boot" in bad_res.stderr, (bad_opts, bad_res)
        bad = contents + "LABEL=boot /boot ext4 ro 0 2\n"
        fstab.write_text(bad)
        result = subprocess.run(["sh", "-c", script], capture_output=True, text=True)
        assert result.returncode != 0 and "Duplicate /boot" in result.stderr, result
    upgrade_bb = (ROOT / "meta-albox/recipes-core/albox-upgrade/albox-upgrade_1.0.bb").read_text()
    assert "openrc" in upgrade_bb and 'OPENRC_SERVICES:${PN} = "albox-boot-verify"' in upgrade_bb
    assert 'OPENRC_AUTO_ENABLE:${PN} = "enable"' in upgrade_bb
    assert 'OPENRC_RUNLEVEL:albox-boot-verify = "default"' in upgrade_bb
    assert "WIC_CREATE_EXTRA_ARGS:append = \"${@' --no-fstab-update' if d.getVar('ALBOX_ROOTFS_LAYOUT') == 'duo'" in append
    print("duo fstab hook keeps one slot-neutral root/data/boot set; WIC fstab rewrite disabled")


def check_squashfs_wic_parser(layout_inc):
    # Use the pinned parser that do_image_wic calls, without a build or devices.
    sys.path.insert(0, str(ROOT / "poky/scripts/lib"))
    from wic.ksparser import KickStart, KickStartError

    values = {name: variable(name, layout_inc) for name in (
        "ALBOX_SLOT_SIZE_MIB", "ALBOX_DUO_BOOT_SIZE_MIB", "ALBOX_DUO_DATA_SIZE_MIB",
    )}
    squash = (ROOT / "meta-solovox/wic/solovox-z8pro-duo-squashfs.wks.in").read_text()
    def render(text):
        for name, value in values.items():
            text = text.replace("${%s}" % name, value)
        return text

    with tempfile.TemporaryDirectory() as temp:
        path = pathlib.Path(temp) / "squash.wks"
        path.write_text(render(squash))
        with patch("wic.ksparser.get_bitbake_var", return_value=None):
            parts = KickStart(str(path)).partitions
        assert len(parts) == 5, len(parts)  # raw-copy SPL is not tabled
        p1, p2, p3, p4 = parts[1:]
        assert (p2.mountpoint, p2.source, p2.fstype) == ("/", "rootfs", "squashfs")
        assert p2.label is None and p2.fsuuid is None and not p2.use_label and not p2.use_uuid
        assert p2.mkfs_extraopts == "-noappend -comp gzip"
        assert p2.fixed_size == 2048 * 1024 and p3.fixed_size == p2.fixed_size
        assert [(part.mountpoint, part.fstype, part.label) for part in (p1, p3, p4)] == [
            ("/boot", "ext4", "boot"), ("/rootfs-B", "squashfs", None),
            ("/mnt/data", "ext4", "data"),
        ]
        path.write_text(render(DUO_WKS.read_text()))
        with patch("wic.ksparser.get_bitbake_var", return_value=None):
            ext4_parts = KickStart(str(path)).partitions
        assert ext4_parts[2].fstype == "ext4" and ext4_parts[2].label == "rootfs-A"
        path.write_text(render(squash).replace('--fstype=squashfs',
                                                '--fstype=squashfs --label rootfs-A', 1))
        try:
            with patch("wic.ksparser.get_bitbake_var", return_value=None):
                KickStart(str(path))
        except KickStartError as error:
            assert "SquashFS does not support LABEL" in str(error), error
        else:
            raise AssertionError("p2 LABEL mutant survived the pinned WIC parser")
    print("PASS pinned WIC parser: squashfs A and ext4 default accepted; forbidden LABEL mutant rejected")


def _initramfs_archive():
    with gzip.open(INITRAMFS_ARCHIVE, "rb") as source:
        data = source.read()
    result = subprocess.run(["cpio", "-itv"], input=data, capture_output=True)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    entries = {}
    for line in result.stdout.decode(errors="replace").splitlines():
        fields = line.split()
        if len(fields) < 9:
            continue
        name_field = fields[9:] if fields[0][0] in "bc" else fields[8:]
        name, _, target = " ".join(name_field).partition(" -> ")
        entries[name] = {"mode": fields[0], "line": line, "target": target}
    return data, entries


def _assert_archive_entry(entries, name, kind=None, executable=False):
    assert name in entries, "missing %s in built initramfs" % name
    mode = entries[name]["mode"]
    if kind:
        assert mode[0] == kind, "%s: %s" % (name, entries[name]["line"])
    if executable:
        assert "x" in mode[1:], "%s: %s" % (name, entries[name]["line"])


def _assert_archive_link(entries, name, target):
    assert name in entries, "missing %s in built initramfs" % name
    assert entries[name]["target"] == target, entries[name]["line"]


def _assert_archive_device(entries, name, kind, major, minor):
    assert name in entries, "missing %s in built initramfs" % name
    fields = entries[name]["line"].split()
    assert fields[0][0] == kind, entries[name]["line"]
    assert (fields[4], fields[5]) == ("%d," % major, str(minor)), entries[name]["line"]


def _initramfs_file(data, name):
    result = subprocess.run(["cpio", "-i", "--to-stdout", name], input=data, capture_output=True)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    return result.stdout.decode(errors="replace")


def check_extlinux_source():
    text = EXTLINUX.read_text()
    assert text.startswith("DEFAULT bsp\n"), text
    assert text.count("DEFAULT ") == 1, text
    assert text.count("LABEL bsp") == 1, text
    assert text.count("LABEL flash") == 1, text
    bsp = text.split("LABEL bsp\n", 1)[1].split("LABEL flash", 1)[0]
    flash = text.split("LABEL flash\n", 1)[1]
    assert "  INITRD /boot/albox-flash-initramfs.cpio.gz\n" in flash, flash
    assert "root=" not in flash, flash
    assert "clk_ignore_unused" in flash, flash
    assert "console=ttyS0,115200" in flash, flash
    assert "logo.nologo" in bsp, bsp
    assert "logo.nologo" in flash, flash
    assert "  LINUX /boot/Image\n" in bsp, bsp
    assert "  LINUX /boot/Image\n" in flash, flash
    assert "  FDT /boot/sun50i-h618-solovox-z8pro.dtb\n" in bsp, bsp
    assert "  FDT /boot/sun50i-h618-solovox-z8pro.dtb\n" in flash, flash
    print("PASS extlinux.conf: DEFAULT bsp unchanged, flash label INITRD without root=")


def check_built_initramfs():
    if not INITRAMFS_ARCHIVE.is_file():
        print("SKIP built initramfs absent: %s" % INITRAMFS_ARCHIVE)
        return
    data, entries = _initramfs_archive()
    for path in (
        "proc", "sys", "dev", "tmp", "run", "etc", "bin", "sbin",
        "usr/bin", "usr/sbin", "lib", "usr/share/udhcpc", "etc/udhcpc.d",
    ):
        _assert_archive_entry(entries, path, kind="d")
    for name, major, minor in (("dev/console", 5, 1), ("dev/null", 1, 3)):
        _assert_archive_device(entries, name, "c", major, minor)
    _assert_archive_entry(entries, "init", kind="-", executable=True)
    for script in (
        "usr/sbin/albox-writer-lib.sh",
        "usr/sbin/albox-flash-stream",
        "usr/sbin/albox-flash-lib.sh",
        "usr/sbin/albox-flash-writer.sh",
        "usr/share/udhcpc/default.script",
        "etc/udhcpc.d/50default",
    ):
        _assert_archive_entry(entries, script, kind="-", executable=True)
    applets = {
        "bin/sh": "/bin/busybox.nosuid",
        "bin/mount": "/bin/busybox.nosuid",
        "bin/umount": "/bin/busybox.nosuid",
        "usr/bin/awk": "/bin/busybox.nosuid",
        "sbin/blkid": "/sbin/blkid.util-linux",
        "sbin/blockdev": "/sbin/blockdev.util-linux",
        "sbin/udhcpc": "/bin/busybox.nosuid",
        "usr/bin/wget": "/bin/busybox.nosuid",
        "bin/gunzip": "/bin/busybox.nosuid",
        "bin/dd": "/bin/busybox.nosuid",
        "usr/bin/head": "/bin/busybox.nosuid",
        "usr/bin/tee": "/bin/busybox.nosuid",
        "usr/bin/mkfifo": "/bin/busybox.nosuid",
        "usr/bin/wc": "/bin/busybox.nosuid",
        "usr/bin/sha256sum": "/bin/busybox.nosuid",
        "usr/bin/tr": "/bin/busybox.nosuid",
        "bin/sed": "/bin/busybox.nosuid",
        "bin/grep": "/bin/busybox.nosuid",
        "bin/sync": "/bin/busybox.nosuid",
        "sbin/reboot": "/bin/busybox.nosuid",
        "bin/sleep": "/bin/busybox.nosuid",
        "bin/mkdir": "/bin/busybox.nosuid",
        "bin/cp": "/bin/busybox.nosuid",
        "bin/mv": "/bin/busybox.nosuid",
        "bin/rm": "/bin/busybox.nosuid",
        "bin/cat": "/bin/busybox.nosuid",
        "usr/bin/cmp": "/bin/busybox.nosuid",
        "usr/bin/readlink": "/bin/busybox.nosuid",
        "bin/run-parts": "/bin/busybox.nosuid",
        "sbin/ip": "/bin/busybox.nosuid",
    }
    for name, target in applets.items():
        _assert_archive_link(entries, name, target)
        _assert_archive_entry(entries, target.lstrip("/"), kind="-", executable=True)
    _assert_archive_link(entries, "lib/ld-musl-aarch64.so.1", "../usr/lib/libc.so")
    _assert_archive_entry(entries, "usr/lib/libc.so", kind="-", executable=True)
    _assert_archive_link(entries, "lib/libblkid.so.1", "libblkid.so.1.1.0")
    _assert_archive_entry(entries, "lib/libblkid.so.1.1.0", kind="-", executable=True)
    default_script = _initramfs_file(data, "usr/share/udhcpc/default.script")
    assert "run-parts" in default_script, default_script
    assert "/etc/udhcpc.d" in default_script, default_script
    dhcp_config = _initramfs_file(data, "etc/udhcpc.d/50default")
    for needle in ("/sbin/ip", "/proc/mounts", "/etc/resolv.conf"):
        assert needle in dhcp_config, needle
    print("PASS built initramfs: mount targets, console/null nodes, applets, loader and DHCP scripts")


def main():
    machine = machine_config()
    layout_inc = LAYOUT_INC.read_text()
    layout_class = LAYOUT_CLASS.read_text()
    p1_class = P1_CLASS.read_text()
    lib = LIB.read_text()
    stream = STREAM.read_text()

    default_layout = variable("ALBOX_ROOTFS_LAYOUT", layout_inc)
    slot_mib = variable("ALBOX_SLOT_SIZE_MIB", layout_inc)
    assert default_layout == "duo", default_layout
    assert slot_mib == "2048", slot_mib
    assert '"single", "duo"' in layout_inc and "bb.fatal" in layout_inc
    assert "invalid ALBOX_ROOTFS_LAYOUT" in layout_inc

    wks_template = override("WKS_FILE", machine)
    assert wks_template.startswith("solovox-z8pro-${ALBOX_ROOTFS_LAYOUT}"), wks_template
    check_wicvars(layout_inc, WIC_CLASS.read_text())
    assert "wic.bmap" in variable("IMAGE_FSTYPES", machine)

    values = {name: variable(name, layout_inc) for name in (
        "ALBOX_SLOT_SIZE_MIB", "ALBOX_DUO_BOOT_SIZE_MIB", "ALBOX_DUO_DATA_SIZE_MIB",
    )}
    templates = {"single": SINGLE_WKS, "duo": DUO_WKS}
    rendered = {}
    for name, path in templates.items():
        rendered[name] = path.read_text()
        for key, value in values.items():
            rendered[name] = rendered[name].replace("${%s}" % key, value)
        assert "--fixed-size %sM" % slot_mib in rendered[name], path
        assert "--align 8" in rendered[name], path
        assert "--source empty" not in rendered[name], path
        print("%s=%s" % (name, slot_mib))

    duo_wks = DUO_WKS.read_text()
    assert duo_wks.count("--fixed-size ${ALBOX_SLOT_SIZE_MIB}M") == 2
    assert "--active" in duo_wks and duo_wks.count("--active") == 1
    assert "--fsuuid" not in duo_wks
    assert "--label data" in duo_wks and "--use-label" in duo_wks
    assert "--size ${ALBOX_DUO_BOOT_SIZE_MIB}M" in duo_wks
    assert "--size ${ALBOX_DUO_DATA_SIZE_MIB}M" in duo_wks
    assert "--no-fstab-update" in layout_class and "rootfs" in layout_class
    assert 'if "--no-fstab-update" not in (d.getVar("WIC_CREATE_EXTRA_ARGS") or "")' in layout_class
    print("invalid-layout rejected; slot-neutral duo wks verified")

    slot_bytes = int(slot_mib) * 1024 * 1024
    assert slot_bytes == 2147483648, slot_bytes
    assert "ALBOX_SLOT_SIZE_BYTES" in p1_class
    assert "${ALBOX_SLOT_SIZE_BYTES}" in p1_class
    assert "1073741824" not in p1_class and "1024M" not in p1_class
    assert "albox_record_slot_size" in variable("ROOTFS_POSTPROCESS_COMMAND", layout_class)
    assert "${ALBOX_SLOT_SIZE_BYTES}" in layout_class
    assert "/etc/albox-platform/rootfs-layout" in layout_class
    assert "/etc/albox-platform/slot-size-bytes" in layout_class and "/etc/albox-platform/slot-size-bytes" in INITRAMFS.read_text()
    assert "IMAGE_CLASSES = \"\"" in INITRAMFS.read_text()
    print("2147483648 bytes in WKS, slicer, rootfs and initramfs config")

    assert "ALBOX_SLOT_SIZE_FILE" in lib and "1073741824" not in lib
    assert "DEFAULT_IMAGE_SIZE" not in stream and "1073741824" not in stream
    assert "parse_u64_env(\"ALBOX_IMAGE_SIZE\"" in stream
    print("no production 1 GiB fallback in shell or stream helper")

    link = variable("IMAGE_LINK_NAME", layout_class)
    assert "${ALBOX_ROOTFS_LAYOUT}" in link
    names = {
        "single-wic": "albox-image-simple-graphics-solovox-z8pro-single.rootfs",
        "duo-wic": "albox-image-simple-graphics-solovox-z8pro-duo.rootfs",
        "duo-payload": variable("ALBOX_ROOTFS_PAYLOAD_LINK_NAME", layout_class).replace(
            "${IMAGE_BASENAME}-${MACHINE}", "albox-image-simple-graphics-solovox-z8pro").replace(
            "${IMAGE_NAME_SUFFIX}", ".rootfs"),
    }
    assert len(set(names.values())) == len(names), names
    assert names["duo-payload"].endswith("duo-rootfs")
    assert "' rootfs'" in layout_inc and "rootfs.gz rootfs.bmap" in layout_inc
    assert "IMAGE_LINK_NAME" not in machine
    print("distinct layout/slot basenames: %s" % ", ".join(sorted(names.values())))

    # Installed systems and their updates depend on this ID.
    assert setting("ALBOX_DISK_ID") == "abcd1234"

    append = IMAGE_APPEND.read_text()
    image_common = IMAGE_COMMON.read_text()
    check_duo_fstab_hook(image_common)
    assert "extlinux-single.conf" in append and "albox-duo-finalize.sh" in image_common
    assert "' albox-flash util-linux-findmnt' if d.getVar('ALBOX_SINGLE_LAYOUT')" in append
    assert "ALBOX_DUO_UPGRADE_PACKAGES = \"${@'albox-upgrade' if d.getVar('ALBOX_ROOTFS_LAYOUT') == 'duo' else ''}\"" in image_common
    assert 'IMAGE_INSTALL:append = " ${ALBOX_DUO_UPGRADE_PACKAGES} ${ALBOX_GROW_DATA_PACKAGES}"' in image_common
    assert "albox_install_single_boot" in append and "albox_install_duo_selector" in image_common and "albox_set_duo_fstab" in image_common
    assert "albox_install_duo_boot_metadata" in image_common
    selector = render(DUO_SELECTOR)
    assert selector.startswith("DEFAULT bsp-A")
    assert "root=PARTUUID=abcd1234-02" in selector and "root=PARTUUID=abcd1234-03" in selector
    helper = HELPER.read_text()
    for mode in ("check-wic", "p1", "payload"):
        assert mode in helper, mode
    assert "mkfs.ext4" in helper and "dumpe2fs" in helper and "bmaptool create" in helper
    upgrade = UPGRADE_RECIPE.read_text()
    assert 'FILES:${PN} = "${sbindir}/albox-upgrade ${OPENRC_INITDIR}/albox-boot-verify"' in upgrade
    for dependency in ("albox-common-writer", "e2fsprogs-tune2fs", "util-linux-blkid", "util-linux-blockdev", "util-linux-findmnt"):
        assert dependency in upgrade, dependency
    common_recipe = COMMON_RECIPE.read_text()
    assert "albox-flash-stream" in common_recipe and "albox-writer-lib.sh" in common_recipe
    assert "albox-common-writer" in FLASH_RECIPE.read_text()
    assert "albox-common-writer" in FLASH_MODE_RECIPE.read_text()
    assert "albox-common-writer" in INITRAMFS.read_text()
    assert "write_slot" in lib and "verify_slot" in lib
    assert "[ranges|--compact target-device mapped-bytes-file]" in stream
    grow = GROW_DATA.read_text()
    assert "/etc/albox-platform/rootfs-layout" in grow and "/etc/albox-platform/slot-size-bytes" in grow
    assert "expected_partno=4" in grow and "expected_partno=2" in grow
    assert "ALBOX_OVERLAY_PAYLOAD_PROFILE" in layout_class and "ALBOX_BOOT_PROFILE" in layout_class
    assert 'case "$boot_profile" in mp|dev)' in HELPER.read_text()
    assert "duo payload has no valid duo-<digest> overlay lower ID" in HELPER.read_text()
    assert '/dev/root / ${ALBOX_ROOTFS_FSTYPE}' in image_common
    check_image_fstype_selection()
    squash = (ROOT / "meta-solovox/wic/solovox-z8pro-duo-squashfs.wks.in").read_text()
    assert squash.count("--fixed-size ${ALBOX_SLOT_SIZE_MIB}M") == 2
    assert "--fstype=squashfs --mkfs-extraopts=\"-noappend -comp gzip\"" in squash
    assert "part /rootfs-B --source rootfs --fstype=squashfs" in squash
    assert "part /boot --fstype=ext4" in squash and "part /mnt/data --fstype=ext4" in squash
    assert "--fstype=squashfs" not in duo_wks
    check_squashfs_wic_parser(layout_inc)
    print("PASS duo graphics squashfs default and squashfs A/B WKS; both stamped slot trees, ext4 boot/data and standard WKS")
    print("duo selector, shared-writer updater, grow-data preflight and MP field-1 rule present")
    check_extlinux_source()
    check_boot_splash_config()
    check_built_initramfs()
    return 0


def check_boot_splash_config():
    board = MACHINE.read_text()
    assert "ALBOX_BOOT_ARGS:append" not in board
    default_args = re.search(r'^ALBOX_BOOT_ARGS = "([^"]*)"', board, re.M)
    assert default_args and "console=tty0" in default_args.group(1) and "logo.nologo" in default_args.group(1)
    gfx_args = re.search(r'^ALBOX_BOOT_ARGS:pn-albox-image-graphics = "([^"]*)"', board, re.M)
    assert gfx_args, "missing ALBOX_BOOT_ARGS:pn-albox-image-graphics"
    for token in ("console=ttyS0,115200", "panic=30", "clk_ignore_unused",
                  "vt.global_cursor_default=0", "fbcon=logo-pos:center,logo-count:1"):
        assert token in gfx_args.group(1), token
    assert "console=tty0" not in gfx_args.group(1)
    assert "logo.nologo" not in gfx_args.group(1)
    assert 'ALBOX_BOOT_SPLASH_SUPPORTED ?= "1"' in board

    cfg = (ROOT / "meta-solovox/recipes-kernel/linux/linux-solovox/z8pro.cfg").read_text()
    for line in ("CONFIG_LOGO=y", "# CONFIG_LOGO_LINUX_MONO is not set",
                 "# CONFIG_LOGO_LINUX_VGA16 is not set", "CONFIG_LOGO_LINUX_CLUT224=y"):
        assert line in cfg, line

    kernel_bb = (ROOT / "meta-solovox/recipes-kernel/linux/linux-solovox_6.18.bb").read_text()
    assert "file://logo_linux_clut224.ppm;subdir=git/drivers/video/logo" in kernel_bb

    ppm = (ROOT / "meta-solovox/recipes-kernel/linux/linux-solovox/logo_linux_clut224.ppm").read_text().split()
    assert ppm[:4] == ["P3", "400", "400", "255"], ppm[:4]
    vals = [int(v) for v in ppm[4:]]
    assert len(vals) == 400 * 400 * 3
    colors = set(zip(vals[0::3], vals[1::3], vals[2::3]))
    assert len(colors) <= 224 and (0, 0, 0) in colors
    print("PASS boot splash config: kernel logo PPM (%d colors), cmdline overrides, capability" % len(colors))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as error:
        print("FAIL: %s" % error, file=sys.stderr)
        sys.exit(1)
