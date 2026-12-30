from __future__ import annotations

import pathlib
import re
import stat
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[4]
SERVICE = ROOT / "meta-albox/recipes-core/albox-syslog/files/syslogd.initd"
OPENRC_RUN = ROOT / "meta-albox/recipes-init/openrc/tests/openrc_run.sh"


def _start(tmp_path: pathlib.Path, *, mounted: bool) -> tuple[pathlib.Path, list[str]]:
    root = tmp_path / "root"
    for directory in ("run", "dev", "mnt/data"):
        (root / directory).mkdir(parents=True)
    service = tmp_path / "syslogd.initd"
    service.write_text(re.sub(r"(?<![\w/])/(run|dev|mnt)/", rf"{root}/\1/", SERVICE.read_text()))
    stubs = tmp_path / "stubs"
    stubs.write_text("sleep() { :; }\n")
    result = subprocess.run(
        ["busybox", "sh", str(OPENRC_RUN), str(service), "start"],
        env={"PATH": "/usr/bin:/bin", "STUBS": str(stubs),
             "MOUNTPOINTS": str(root / "mnt/data") if mounted else ""},
        capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return root, result.stdout.replace(f"{root}/", "/").splitlines()


def _check(root: pathlib.Path, lines: list[str], logs: str, limits: str) -> None:
    run = next(line for line in lines if line.startswith("run "))
    assert f"{limits} -O /run/log/messages" in run
    assert (root / "run/log").readlink() == root / logs
    # Apps may not read the log, and may not reach the socket to write to it.
    assert stat.S_IMODE((root / logs).stat().st_mode) == 0o700
    assert "checkpath -d -m 0750 -o root:albox-syslog /run/syslog" in lines
    assert stat.S_IMODE((root / "run/syslog").stat().st_mode) == 0o750
    assert (root / "dev/log").readlink() == root / "run/syslog/socket"


def test_log_is_on_the_data_partition_with_a_limit(tmp_path: pathlib.Path) -> None:
    root, lines = _start(tmp_path, mounted=True)
    _check(root, lines, "mnt/data/log", "-s 1024 -b 4")


def test_log_is_in_ram_without_the_data_partition(tmp_path: pathlib.Path) -> None:
    root, lines = _start(tmp_path, mounted=False)
    _check(root, lines, "run/syslog/log", "-s 256 -b 1")
    assert not list((root / "mnt/data").iterdir())
