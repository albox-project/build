from __future__ import annotations

import io
import os
import pathlib
import platform
import subprocess
import tarfile

ROOT = pathlib.Path(__file__).resolve().parents[4]
RECIPE = pathlib.Path(__file__).resolve().parents[1]
BUSYBOX = "/usr/bin/busybox"


def _fake_bin(directory: pathlib.Path, name: str, body: str) -> None:
    path = directory / name
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)


def _run_wrapper(tmp_path: pathlib.Path, *, stop: bool = False, limit: int = 3):
    run_root = tmp_path / "run"
    bin_dir = tmp_path / "bin"
    (run_root / "albox").mkdir(parents=True)
    bin_dir.mkdir()
    if stop:
        (run_root / "albox/stop").touch()
    for name in ("seatd", "albox-compositor", "albox-dispatcher", "albox-spawn"):
        _fake_bin(bin_dir, name, f'echo start >> "{tmp_path}/{name}.log"\nexit 1\n')
    # The fake su executes only the shell command supplied by this fixed wrapper.
    _fake_bin(bin_dir, "su", 'while [ "$1" != "-c" ]; do shift; done; shift; exec /bin/sh -c "$1"\n')
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "ALBOX_SUPERVISE_RUN_ROOT": str(run_root),
        "ALBOX_SUPERVISE_BIN_DIR": str(bin_dir),
        "ALBOX_SUPERVISE_RESPAWN_LIMIT": str(limit),
    }
    return subprocess.run(
        [BUSYBOX, "sh", str(RECIPE / "files/albox-supervise")],
        env=env, capture_output=True, text=True, timeout=15,
    ), tmp_path


def test_supervise_storm_limit(tmp_path: pathlib.Path) -> None:
    result, root = _run_wrapper(tmp_path, limit=3)
    assert result.returncode == 0, result.stderr
    for name in ("seatd", "albox-compositor", "albox-dispatcher", "albox-spawn"):
        assert len((root / f"{name}.log").read_text().splitlines()) == 3
    print("SUPERVISE_STORM_LIMIT PASS")


def test_supervise_stop_flag(tmp_path: pathlib.Path) -> None:
    result, root = _run_wrapper(tmp_path, stop=True)
    assert result.returncode == 0, result.stderr
    assert not list(root.glob("*.log"))
    print("SUPERVISE_STOP_FLAG PASS")


def test_getty_tty1_fragment() -> None:
    fragment = (RECIPE / "files/managed-inittab").read_text()
    assert fragment.count("::respawn:/sbin/albox-supervise") == 1
    assert "tty1" not in fragment
    source = (ROOT / "poky/meta/recipes-core/busybox/files/inittab").read_text()
    recipe = (ROOT / "poky/meta/recipes-core/busybox/busybox-inittab_1.36.1.bb").read_text()
    assert "tty1::respawn:/sbin/getty" not in source
    assert "tty$n:12345:respawn:${base_sbindir}/getty 38400 tty$n" in recipe
    assert 'USE_VT ?= "1"' in recipe and 'SYSVINIT_ENABLED_GETTYS ?= "1"' in recipe
    # busybox-inittab generates tty1 by default; do not duplicate it in this
    # separate, inactive fragment.
    print("GETTY_TTY1 PASS")


def test_static_ids_in_built_ipk(tmp_path: pathlib.Path) -> None:
    ipks = sorted((ROOT / "tmp/deploy/ipk").glob("**/albox-managed-init_*.ipk"))
    assert ipks, "build albox-managed-init before checking its package accounts"
    control_archive = subprocess.run(
        ["ar", "p", str(ipks[-1]), "control.tar.gz"],
        check=True, capture_output=True,
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(control_archive), mode="r:gz") as control:
        preinst_name = next(n for n in control.getnames() if n.endswith("/preinst"))
        preinst = tmp_path / "preinst"
        preinst.write_bytes(control.extractfile(preinst_name).read())

    root = tmp_path / "root"
    etc = root / "etc"
    etc.mkdir(parents=True)
    (etc / "passwd").write_text("root:x:0:0:root:/root:/bin/sh\n")
    (etc / "group").write_text("root:x:0:\n")
    (etc / "shadow").write_text("")
    (etc / "gshadow").write_text("")

    arch = platform.machine()
    components = ROOT / "tmp/sysroots-components" / arch
    pseudo_native = components / "pseudo-native"
    shadow_native = components / "shadow-native"
    pseudo = pseudo_native / "usr/bin/pseudo"
    assert pseudo.is_file(), "build albox-managed-init first: pseudo-native tool is missing"
    assert (shadow_native / "usr/sbin/useradd").is_file(), (
        "build albox-managed-init first: shadow-native useradd is missing"
    )
    assert (shadow_native / "usr/sbin/groupadd").is_file(), (
        "build albox-managed-init first: shadow-native groupadd is missing"
    )

    env = os.environ.copy()
    env.pop("LD_PRELOAD", None)
    for key in tuple(env):
        if key.startswith("PSEUDO_"):
            env.pop(key)
    env.update(
        {
            "D": str(root),
            "PSEUDO": str(pseudo),
            "PSEUDO_PREFIX": str(pseudo_native / "usr"),
            "PSEUDO_LOCALSTATEDIR": str(tmp_path / "pseudo-state"),
            "PSEUDO_PASSWD": str(root),
            "PSEUDO_NOSYMLINKEXP": "1",
            "PSEUDO_DISABLED": "0",
            "PATH": f"{shadow_native / 'usr/sbin'}:{shadow_native / 'usr/bin'}:{env.get('PATH', '')}",
        }
    )
    (tmp_path / "pseudo-state").mkdir()
    result = subprocess.run(
        ["/bin/sh", str(preinst)],
        env=env,
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert "ERROR:" not in result.stdout

    passwd_lines = (etc / "passwd").read_text().splitlines()
    group_lines = (etc / "group").read_text().splitlines()
    passwd = {line.split(":", 1)[0]: line.split(":") for line in passwd_lines}
    groups = {line.split(":", 1)[0]: line.split(":") for line in group_lines}
    assert passwd["albox"][2:4] == ["1500", "1500"]
    assert passwd["albox"][6] == "/bin/false"
    assert passwd["albox-sys"][2:4] == ["1501", "1501"]
    assert passwd["albox-sys"][6] == "/bin/false"
    assert groups["albox"][2] == "1500"
    assert groups["albox-sys"][2] == "1501"
    assert groups["seatd"][2] == "1502"
    assert groups["seatd"][3] == "albox-sys"
    installed_passwd = [
        line for line in passwd_lines
        if line.split(":", 1)[0] in {"albox", "albox-sys"}
    ]
    installed_groups = [
        line for line in group_lines
        if line.split(":", 1)[0] in {"albox", "albox-sys", "seatd"}
    ]
    print("\n".join(f"PASSWD {line}" for line in installed_passwd))
    print("\n".join(f"GROUP {line}" for line in installed_groups))
    print("STATIC_UID_GID PASS")
