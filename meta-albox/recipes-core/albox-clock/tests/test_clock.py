from __future__ import annotations

import os
import pathlib
import re
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[4]
FILES = ROOT / "meta-albox/recipes-core/albox-clock/files"
OPENRC_RUN = ROOT / "meta-albox/recipes-init/openrc/tests/openrc_run.sh"
BUILD = 1796083200  # 20261201000000 UTC


def _tree(tmp_path: pathlib.Path) -> pathlib.Path:
    root = tmp_path / "root"
    for directory in ("etc/albox-platform", "mnt/data", "proc", "usr/libexec/albox"):
        (root / directory).mkdir(parents=True)
    for source, target in (("albox-clock.initd", "albox-clock.initd"),
                           ("albox-clock-save", "usr/libexec/albox/albox-clock-save")):
        text = re.sub(r"(?<![\w/])/(etc|mnt|proc|usr/libexec)/", rf"{root}/\1/", (FILES / source).read_text())
        # The mount point inside the grep pattern stays as it is in /proc/mounts.
        text = text.replace(f"[^ ]* {root}/mnt/data", "[^ ]* /mnt/data")
        (root / target).write_text(text)
        (root / target).chmod(0o755)
    (root / "etc/albox-platform/build").write_text("20261201000000\n")
    (root / "proc/mounts").write_text("/dev/fake /mnt/data ext4 rw,nodev,nosuid 0 0\n")
    return root


def _clock(root: pathlib.Path, now: int) -> str:
    """Start the service at the time `now`; returns what it sets, or nothing."""
    stubs = root / "stubs"
    stubs.write_text(f'date() {{ case "$*" in "-s "*) echo "set $2" >&2 ;; '
                     f'+%s) echo {now} ;; *) busybox date "$@" ;; esac; }}\n')
    result = subprocess.run(["busybox", "sh", str(OPENRC_RUN), str(root / "albox-clock.initd"), "start"],
                            env={"PATH": "/usr/bin:/bin", "STUBS": str(stubs)},
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return result.stderr.strip()


def test_clock_starts_at_the_latest_known_time(tmp_path: pathlib.Path) -> None:
    root = _tree(tmp_path)
    saved = root / "mnt/data/.albox-clock"
    assert _clock(root, 10) == f"set @{BUILD}"
    saved.touch()
    os.utime(saved, (BUILD + 500, BUILD + 500))
    assert _clock(root, 10) == f"set @{BUILD + 500}"
    # Saved by an older image than this one.
    os.utime(saved, (BUILD - 500, BUILD - 500))
    assert _clock(root, 10) == f"set @{BUILD}"
    # A warm reboot can keep the time; never go back.
    assert _clock(root, BUILD + 900) == ""
    # A broken stamp must not stop the boot.
    saved.unlink()
    (root / "etc/albox-platform/build").write_text("unknown\n")
    assert _clock(root, 10) == ""


@pytest.mark.parametrize("event, mounts, written", [
    ("step", "/dev/fake /mnt/data ext4 rw,nodev 0 0\n", True),
    ("periodic", "/dev/fake /mnt/data ext4 rw,nodev 0 0\n", True),
    ("stratum", "/dev/fake /mnt/data ext4 rw,nodev 0 0\n", False),
    ("step", "/dev/fake / squashfs ro 0 0\n", False),
])
def test_time_is_saved_only_on_the_mounted_data_partition(tmp_path, event, mounts, written) -> None:
    root = _tree(tmp_path)
    (root / "proc/mounts").write_text(mounts)
    subprocess.run([str(root / "usr/libexec/albox/albox-clock-save"), event], check=True, timeout=10)
    assert (root / "mnt/data/.albox-clock").exists() == written
