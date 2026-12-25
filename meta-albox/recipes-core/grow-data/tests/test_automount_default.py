#!/usr/bin/env python3
"""The automount script with the default from grow-data, and mdev only in the initramfs."""

import pathlib
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[4]
DEFAULT = ROOT / "meta-albox/recipes-core/grow-data/files/automount.default"
SCRIPT = ROOT / "meta-albox/recipes-core/udev/files/albox-automount.sh"
GROW_DATA = ROOT / "meta-albox/recipes-core/grow-data/files/grow-data"


def stub(path, body):
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)


def automount(tmp_path, action, device, blkid="", mounts="", default=True, mount_status=0):
    """Run the script as udev does, without PATH. Returns the mount and umount calls."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    trace = tmp_path / "trace"
    trace.touch()
    stub(bin_dir / "blkid", f"echo '{blkid}'\n")
    stub(bin_dir / "mount", f'echo "mount $*" >> {trace}\nexit {mount_status}\n')
    stub(bin_dir / "umount", f'echo "umount $*" >> {trace}\n')
    (tmp_path / "mounts").write_text(mounts.replace("/run/media", f"{tmp_path}/media"))
    (tmp_path / "mountinfo").write_text("25 1 179:1 / / ro - ext4 /dev/root ro\n")
    if default:
        (tmp_path / "default").write_text(DEFAULT.read_text().replace("@ALBOX_DISK_ID@", "0badc0de"))
    script = SCRIPT.read_text()
    for old, new in {
        "PATH=/sbin:/bin:/usr/sbin:/usr/bin": f"PATH={bin_dir}:/usr/bin:/bin",
        "AUTOMOUNT_ROOT=/run/media": f"AUTOMOUNT_ROOT={tmp_path}/media",
        "/etc/default/automount": f"{tmp_path}/default",
        "/proc/mounts": f"{tmp_path}/mounts",
        "/proc/self/mountinfo": f"{tmp_path}/mountinfo",
        "/sys/dev/block": f"{tmp_path}/block",
    }.items():
        assert old in script, old
        script = script.replace(old, new)
    (tmp_path / "block").mkdir()
    (tmp_path / "block/179:1").symlink_to("../../devices/x/mmcblk0/mmcblk0p1")
    if action == "remove":
        (tmp_path / "media" / device).mkdir(parents=True)
    runner = tmp_path / "automount.sh"
    runner.write_text(script)
    env = {"ACTION": action, "DEVNAME": f"/dev/{device}" if device else ""}
    result = subprocess.run(["/bin/sh", str(runner)], env=env, capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    return trace.read_text().replace(str(tmp_path / "media"), "/run/media").splitlines()


@pytest.mark.parametrize("device, blkid", [
    ("mmcblk2p1", 'LABEL="boot" PARTUUID="0badc0de-01"'),
    ("mmcblk2p2", 'TYPE="squashfs" PARTUUID="0badc0de-02"'),
    ("mmcblk2p3", 'LABEL="rootfs-B" PARTUUID="0BADC0DE-03"'),
    ("mmcblk2p4", 'LABEL="data" PARTUUID="0badc0de-04"'),
])
def test_own_partitions_are_never_mounted(tmp_path, device, blkid):
    assert automount(tmp_path, "add", device, f"/dev/{device}: {blkid}") == []
    assert not (tmp_path / "media" / device).exists()


@pytest.mark.parametrize("device, blkid, default", [
    ("sda1", 'LABEL="usb-stick" PARTUUID="11112222-01"', True),
    ("sda1", 'LABEL="boot" PARTUUID="11112222-01"', True),
    ("sda", 'LABEL="whole-disk"', True),
    ("mmcblk2p3", 'LABEL="rootfs-B" PARTUUID="0badc0de-03"', False),
])
def test_other_filesystems_are_mounted(tmp_path, device, blkid, default):
    calls = automount(tmp_path, "add", device, f"/dev/{device}: {blkid}", default=default)
    assert calls == [f"mount -t auto /dev/{device} /run/media/{device}"]
    assert (tmp_path / "media" / device).is_dir()


def test_failed_mount_leaves_no_directory(tmp_path):
    assert len(automount(tmp_path, "add", "sda1", mount_status=1)) == 1
    assert not (tmp_path / "media/sda1").exists()


def test_mounted_and_root_devices_are_skipped(tmp_path):
    for name, device, mounts in (("mounted", "sda1", "/dev/sda1 /srv ext4 rw 0 0\n"), ("root", "mmcblk0p1", "")):
        (tmp_path / name).mkdir()
        assert automount(tmp_path / name, "add", device, mounts=mounts) == []


def test_remove_unmounts_only_what_it_mounted(tmp_path):
    for name, device, mounts, expected in (
        ("ours", "sda1", "/dev/sda1 /run/media/sda1 vfat rw 0 0\n", ["umount /run/media/sda1"]),
        ("data", "mmcblk2p4", "/dev/mmcblk2p4 /mnt/data ext4 rw 0 0\n", []),
        ("absent", "sda1", "", []),
    ):
        (tmp_path / name).mkdir()
        assert automount(tmp_path / name, "remove", device, mounts=mounts) == expected


def test_no_device_name_does_nothing(tmp_path):
    assert automount(tmp_path, "add", "") == []


@pytest.mark.parametrize("initramfs", [True, False])
def test_grow_data_runs_mdev_only_in_the_initramfs(tmp_path, initramfs):
    trace = tmp_path / "trace"
    trace.touch()
    stub(tmp_path / "mdev", f'echo "mdev $*" >> {trace}\n')
    for name in ("mount", "blkid"):
        stub(tmp_path / name, "exit 1\n")
    # grow-data calls its tools through busybox.
    stub(tmp_path / "busybox", "exit 1\n")
    script = GROW_DATA.read_text()
    path = "PATH=/sbin:/bin:/usr/sbin:/usr/bin"
    assert path in script
    (tmp_path / "mounts").write_text("/dev/root / ext4 ro 0 0\n")
    runner = tmp_path / "grow-data"
    runner.write_text(script.replace(path, f"PATH={tmp_path}:/usr/bin:/bin").replace("/proc/mounts", f"{tmp_path}/mounts"))
    args = ["--overlay-initramfs", "", str(tmp_path)] if initramfs else []
    result = subprocess.run(["/bin/sh", str(runner), *args], capture_output=True, text=True, timeout=20)
    assert "no device with LABEL=data" in result.stderr
    assert trace.read_text().splitlines() == (["mdev -s"] if initramfs else [])


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
