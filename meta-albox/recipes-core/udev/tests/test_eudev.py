#!/usr/bin/env python3
"""eudev in place of mdev: the sources, and with --rootfs an unpacked image root.

  python3 test_eudev.py                    # sources only
  python3 test_eudev.py --rootfs DIR       # also the root filesystem in DIR
"""

import os
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

LAYER = pathlib.Path(__file__).resolve().parents[3]
FILES = LAYER / "recipes-core/udev/files"
ROOTFS = pathlib.Path(os.environ["ALBOX_ROOTFS"]) if os.environ.get("ALBOX_ROOTFS") else None
SYSINIT = {"sysfs", "devfs", "udev", "udev-trigger", "udev-settle"}
image = pytest.mark.skipif(ROOTFS is None, reason="needs --rootfs")


def read(path):
    return (LAYER / path).read_text()


def test_rules_are_valid():
    udevadm = shutil.which("udevadm")
    if not udevadm or subprocess.run([udevadm, "verify", "--help"], capture_output=True).returncode:
        pytest.skip("no udevadm verify")
    result = subprocess.run([udevadm, "verify", str(FILES / "90-albox.rules")], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_busybox_keeps_mdev_for_the_initramfs():
    assert 'VIRTUAL-RUNTIME_dev_manager = "udev"' in read("conf/distro/albox.conf")
    assert "file://mdev.cfg" in read("recipes-core/busybox/busybox_%.bbappend")
    assert "\nmdev -s\n" in read("recipes-core/images/files/albox-overlay-init")


def test_nothing_needs_the_mdev_service():
    for root in (LAYER, LAYER.parent / "meta-solovox"):
        for script in root.rglob("*.initd"):
            assert not re.search(r"\bmdev\b", script.read_text()), script


def test_cedrus_decoder_rules():
    lines = [
        line.strip()
        for line in (FILES / "90-albox.rules").read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    base = 'SUBSYSTEM=="video4linux|media|cec|dvb", GROUP="root", MODE="0660"'
    v4l = 'SUBSYSTEM=="video4linux", DRIVERS=="cedrus", MODE="0666"'
    media = 'SUBSYSTEM=="media", DRIVERS=="cedrus", MODE="0666"'
    assert base in lines
    assert v4l in lines
    assert media in lines
    i_base = lines.index(base)
    i_v4l = lines.index(v4l)
    i_media = lines.index(media)
    assert i_v4l > i_base
    assert i_media > i_base
    for later in lines[max(i_v4l, i_media) + 1 :]:
        assert not re.search(r"video4linux|media|cedrus", later), later
    open_modes = {line for line in lines if 'MODE="0666"' in line}
    assert open_modes == {
        'SUBSYSTEM=="drm", KERNEL=="renderD*", GROUP="video", MODE="0666"',
        v4l,
        media,
    }
    assert 'SUBSYSTEM=="input", GROUP="root", MODE="0660"' in lines
    assert 'KERNEL=="kvm", GROUP="root", MODE="0660"' in lines
    assert 'SUBSYSTEM=="drm", KERNEL!="renderD*", GROUP="video", MODE="0660"' in lines


def resolve(path):
    """Follow links inside ROOTFS."""
    for _ in range(10):
        if not path.is_symlink():
            return path
        target = os.readlink(path)
        path = ROOTFS / target.lstrip("/") if target.startswith("/") else path.parent / target
    raise AssertionError(f"link loop: {path}")


@image
def test_image_runlevels():
    levels = ROOTFS / "etc/runlevels"
    assert {p.name for p in (levels / "sysinit").iterdir()} == SYSINIT
    for link in levels.glob("*/*"):
        target = resolve(link)
        assert target.is_file() and os.access(target, os.X_OK), f"{link} is broken"


@image
def test_image_files():
    for ours, installed in (("90-albox.rules", "etc/udev/rules.d/90-albox.rules"),
                            ("albox-automount.sh", "etc/udev/scripts/albox-automount.sh")):
        assert (ROOTFS / installed).read_text() == (FILES / ours).read_text()
    assert os.access(ROOTFS / "etc/udev/scripts/albox-automount.sh", os.X_OK)
    assert (ROOTFS / "sbin/udevd").exists()
    rules = {p.name for d in ("lib/udev/rules.d", "usr/lib/udev/rules.d") for p in (ROOTFS / d).glob("*.rules")}
    assert {"50-udev-default.rules", "60-persistent-storage.rules", "80-drivers.rules"} <= rules
    assert any(name.endswith("input-id.rules") for name in rules), rules
    assert "udev_settle_timeout=10" in (ROOTFS / "etc/conf.d/udev-settle").read_text().splitlines()
    for gone in ("etc/init.d/mdev", "etc/mdev.conf", "etc/mdev", "etc/default/mdev"):
        assert not (ROOTFS / gone).exists(), gone


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--rootfs"]:
        os.environ["ALBOX_ROOTFS"] = args[1]
        args = args[2:]
    raise SystemExit(pytest.main([__file__, "-v", *args]))
