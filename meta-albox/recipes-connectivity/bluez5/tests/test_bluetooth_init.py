"""The Bluetooth service keeps the pairings private and on the data partition."""

import pathlib
import re
import stat
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[4]
SERVICE = ROOT / "meta-albox/recipes-connectivity/bluez5/files/bluetooth.initd"
OPENRC_RUN = ROOT / "meta-albox/recipes-init/openrc/tests/openrc_run.sh"


@pytest.mark.parametrize("mounted, store", [(True, "mnt/data/bluetooth"), (False, "run/bluetooth-ram")])
def test_pairings(tmp_path, mounted, store):
    root = tmp_path / "root"
    for directory in ("run", "mnt/data"):
        (root / directory).mkdir(parents=True)
    service = tmp_path / "bluetooth.initd"
    service.write_text(re.sub(r"(?<![\w/])/(run|mnt)/", rf"{root}/\1/", SERVICE.read_text()))
    # The second start finds the link of the first one.
    for _ in range(2):
        result = subprocess.run(
            ["busybox", "sh", str(OPENRC_RUN), str(service), "start"],
            env={"PATH": "/usr/bin:/bin", "MOUNTPOINTS": str(root / "mnt/data") if mounted else ""},
            capture_output=True, text=True, timeout=30)
        assert result.returncode == 0, result.stderr
        assert "run /usr/libexec/bluetooth/bluetoothd -n" in result.stdout
        assert (root / "run/bluetooth").readlink() == root / store
        assert stat.S_IMODE((root / store).stat().st_mode) == 0o700
    assert mounted or not list((root / "mnt/data").iterdir())
