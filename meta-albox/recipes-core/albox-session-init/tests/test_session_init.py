from __future__ import annotations

import io
import os
import pathlib
import platform
import subprocess

import pytest
import tarfile

ROOT = pathlib.Path(__file__).resolve().parents[4]
RECIPE = pathlib.Path(__file__).resolve().parents[1]
BUSYBOX = "/usr/bin/busybox"


def _fake_bin(directory: pathlib.Path, name: str, body: str) -> None:
    path = directory / name
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)


def _run_wrapper(tmp_path: pathlib.Path, *, stop: bool = False, limit: int = 3, mounted: bool = True):
    run_root = tmp_path / "run"
    bin_dir = tmp_path / "bin"
    (run_root / "albox").mkdir(parents=True)
    bin_dir.mkdir()
    if stop:
        (run_root / "albox/stop").touch()
    for name in ("albox-ipc-broker", "seatd", "albox-compositor", "albox-registry", "albox-dispatcher", "albox-spawn"):
        _fake_bin(bin_dir, name, f'echo start >> "{tmp_path}/{name}.log"\nexit 1\n')
    _fake_bin(bin_dir, "chown", "exit 0\n")
    data_root = tmp_path / "data"
    data_root.mkdir()
    proc_mounts = tmp_path / "mounts"
    proc_mounts.write_text(f"/dev/test {data_root} ext4 rw 0 0\n" if mounted else "")
    # The fake su executes only the shell command supplied by this fixed wrapper.
    _fake_bin(bin_dir, "su", f'echo "$*" >> "{tmp_path}/su.log"\nwhile [ "$1" != "-c" ]; do shift; done; shift; exec /bin/sh -c "$1"\n')
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "ALBOX_SUPERVISE_RUN_ROOT": str(run_root),
        "ALBOX_SUPERVISE_BIN_DIR": str(bin_dir),
        "ALBOX_SUPERVISE_DATA_ROOT": str(data_root),
        "ALBOX_SUPERVISE_PROC_MOUNTS": str(proc_mounts),
        "ALBOX_SUPERVISE_RESPAWN_LIMIT": str(limit),
    }
    result = subprocess.run(
        [BUSYBOX, "sh", str(RECIPE / "files/albox-supervise")],
        env=env, capture_output=True, text=True, timeout=15,
    )
    result.data_root = data_root
    result.run_root = run_root
    return result, tmp_path


def test_broker_first_and_client_commands(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    script = (RECIPE / "files/albox-supervise").read_text()
    forks = script.split("# Runtime directories:", 1)[1]
    broker_fork = forks.index("supervise_one albox-ipc-broker &")
    for name in ("seatd", "albox-compositor", "albox-registry", "albox-dispatcher", "albox-spawn"):
        assert broker_fork < forks.index(f"supervise_one {name} &")
    result, root = _run_wrapper(tmp_path, limit=1)
    assert result.returncode == 0, result.stderr
    commands = (root / "su.log").read_text().splitlines()
    assert sorted(commands) == sorted([
        f"-s /bin/sh albox-sys -c {root}/bin/albox-compositor",
        f"-s /bin/sh albox-sys -c {root}/bin/albox-ipc-broker --socket {result.run_root}/albox/ipc-broker.sock --identity-dir /etc/albox-ipc-broker/identity.d",
        f"-s /bin/sh albox-sys -c {root}/bin/albox-registry serve --db {result.data_root}/albox/registry/registry.db --bus {result.run_root}/albox/ipc-broker.sock",
        f"-s /bin/sh albox-sys -c {root}/bin/albox-dispatcher --bus {result.run_root}/albox/ipc-broker.sock",
    ])
    assert "--dispatcher-socket" not in "\n".join(commands)
    recipe = (RECIPE / "albox-session-init_0.1.0.bb").read_text()
    assert 'RDEPENDS:${PN} = "busybox busybox-mdev seatd base-passwd albox-ipc-broker"' in recipe
    with capsys.disabled():
        print("SUPERVISE_BROKER_FIRST PASS", flush=True)


def _timed_supervise(tmp_path: pathlib.Path, name: str, duration: int | list[int], *, stop_after: int | None = None) -> int:
    """Run the real supervise_one function with a deterministic clock under BusyBox."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    run_root = tmp_path / "run"
    (run_root / "albox").mkdir(parents=True)
    source = (RECIPE / "files/albox-supervise").read_text().split("# Runtime directories:", 1)[0]
    script = tmp_path / "supervise-one"
    script.write_text(source + f"\nsupervise_one {name}\n")
    durations = duration if isinstance(duration, list) else [duration]
    clock_cases = "\n".join(f"{i}) echo {seconds} ;;" for i, seconds in enumerate(durations))
    _fake_bin(bin_dir, "date", f'n=$(cat "{tmp_path}/ticks" 2>/dev/null || echo 0)\necho $((n + 1)) > "{tmp_path}/ticks"\nif [ $((n % 2)) -eq 0 ]; then echo 0; else case $((n / 2)) in\n{clock_cases}\n*) echo {durations[-1]} ;;\nesac; fi\n')
    _fake_bin(bin_dir, "sleep", ":\n")
    body = f'echo start >> "{tmp_path}/starts"\n'
    if stop_after is not None:
        body += f'[ "$(wc -l < "{tmp_path}/starts")" -lt {stop_after} ] || touch "{run_root}/albox/stop"\n'
    _fake_bin(bin_dir, name, body + "exit 1\n")
    _fake_bin(bin_dir, "su", 'while [ "$1" != "-c" ]; do shift; done; shift; exec /bin/sh -c "$1"\n')
    env = dict(os.environ, PATH=f"{bin_dir}:/usr/bin:/bin", ALBOX_SUPERVISE_RUN_ROOT=str(run_root),
               ALBOX_SUPERVISE_BIN_DIR=str(bin_dir), ALBOX_SUPERVISE_RESPAWN_LIMIT="5")
    result = subprocess.run([BUSYBOX, "sh", str(script)], env=env, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    return len((tmp_path / "starts").read_text().splitlines())


def test_wait_or_die_counts_as_fast(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    for name in ("albox-registry", "albox-dispatcher"):
        assert _timed_supervise(tmp_path / name, name, 10) == 5
        assert _timed_supervise(tmp_path / (name + "-20"), name, 20) == 5
        assert _timed_supervise(tmp_path / (name + "-30"), name, 30, stop_after=7) == 7
    assert _timed_supervise(tmp_path / "broker", "albox-ipc-broker", 0) == 5
    assert _timed_supervise(tmp_path / "broker-stable", "albox-ipc-broker", 10, stop_after=7) == 7
    with capsys.disabled():
        print("SUPERVISE_WAIT_OR_DIE_COUNTS PASS", flush=True)


def test_compositor_20s_resets_count(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    # Two fast failures, a 20s stable run, then four more fast failures:
    # without the reset the fifth run gives up before the stop flag on run 7.
    assert _timed_supervise(tmp_path, "albox-compositor", [0, 0, 20, 0, 0, 0, 0], stop_after=7) == 7
    with capsys.disabled():
        print("SUPERVISE_COMPOSITOR_20S_STABLE PASS", flush=True)


def test_supervise_storm_limit(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    result, root = _run_wrapper(tmp_path, limit=3)
    assert result.returncode == 0, result.stderr
    for name in ("albox-ipc-broker", "seatd", "albox-compositor", "albox-registry", "albox-dispatcher", "albox-spawn"):
        assert len((root / f"{name}.log").read_text().splitlines()) == 3
    assert (result.run_root / "albox").stat().st_mode & 0o777 == 0o751
    registry_dir = result.data_root / "albox/registry"
    assert registry_dir.is_dir() and registry_dir.stat().st_mode & 0o777 == 0o700
    print("SUPERVISE_STORM_LIMIT PASS")
    assert len((root / "albox-ipc-broker.log").read_text().splitlines()) == 3
    with capsys.disabled():
        print("SUPERVISE_GIVE_UP PASS", flush=True)


def test_supervise_stop_flag(tmp_path: pathlib.Path) -> None:
    result, root = _run_wrapper(tmp_path, stop=True)
    assert result.returncode == 0, result.stderr
    assert not list(root.glob("*.log"))
    print("SUPERVISE_STOP_FLAG PASS")


def test_registry_data_directory_requires_mounted_data(tmp_path: pathlib.Path) -> None:
    result, _ = _run_wrapper(tmp_path, limit=1, mounted=False)
    assert result.returncode == 0, result.stderr
    assert not (result.data_root / "albox/registry").exists()
    print("REGISTRY_DATA_MOUNT_GATE PASS")


def test_getty_tty1_fragment() -> None:
    fragment = (RECIPE / "files/session-inittab").read_text()
    assert fragment.count("::respawn:/sbin/albox-supervise") == 1
    recipe_text = (RECIPE / "albox-session-init_0.1.0.bb").read_text()
    assert "${sysconfdir}/inittab.d/albox-session" in recipe_text
    assert "${sysconfdir}/inittab.d/albox-" + "man" + "aged" not in recipe_text
    assert "${D}${sysconfdir}/inittab " not in recipe_text
    assert not (RECIPE / ("files/" + "man" + "aged" + "-inittab")).exists()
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
    # minimal table, and the real image shape where base-passwd already ships video
    for name, seed in (("minimal", "root:x:0:\n"), ("preseeded", "root:x:0:\nvideo:x:44:\n")):
        sub = tmp_path / name
        sub.mkdir()
        _check_static_ids(sub, seed)
    print("STATIC_UID_GID PASS")


def _check_static_ids(tmp_path: pathlib.Path, seed_group: str) -> None:
    ipks = sorted((ROOT / "tmp/deploy/ipk").glob("**/albox-session-init_*.ipk"))
    assert ipks, "build albox-session-init before checking its package accounts"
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
    (etc / "group").write_text(seed_group)
    (etc / "shadow").write_text("")
    (etc / "gshadow").write_text("")

    arch = platform.machine()
    components = ROOT / "tmp/sysroots-components" / arch
    pseudo_native = components / "pseudo-native"
    shadow_native = components / "shadow-native"
    pseudo = pseudo_native / "usr/bin/pseudo"
    assert pseudo.is_file(), "build albox-session-init first: pseudo-native tool is missing"
    assert (shadow_native / "usr/sbin/useradd").is_file(), (
        "build albox-session-init first: shadow-native useradd is missing"
    )
    assert (shadow_native / "usr/sbin/groupadd").is_file(), (
        "build albox-session-init first: shadow-native groupadd is missing"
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
        [BUSYBOX, "sh", str(preinst)],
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
    assert groups["video"][2] == "44"
    assert groups["video"][3] == "albox-sys"
    assert "albox" not in groups["video"][3].split(",")
    assert "albox" not in groups["seatd"][3].split(",")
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


def _control_script(tmp_path: pathlib.Path, name: str) -> pathlib.Path:
    ipks = sorted((ROOT / "tmp/deploy/ipk").glob("**/albox-session-init_*.ipk"))
    assert ipks, "build albox-session-init before checking its package scripts"
    archive = subprocess.run(
        ["ar", "p", str(ipks[-1]), "control.tar.gz"], check=True, capture_output=True
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as control:
        member = next(n for n in control.getnames() if n.endswith("/" + name))
        script = tmp_path / name
        script.write_bytes(control.extractfile(member).read())
    return script


def test_mdev_dri_rule_in_built_ipk(tmp_path: pathlib.Path) -> None:
    postinst = _control_script(tmp_path, "postinst")
    root = tmp_path / "root"
    (root / "etc").mkdir(parents=True)
    conf = root / "etc/mdev.conf"
    # Generate the session config the way busybox_%.bbappend does: insert the
    # udev-db line before the find-touchscreen anchor.
    anchor = "input/event.* 0:0 0660 @/etc/mdev/find-touchscreen.sh"
    bbappend = "-input/event.* 0:0 0660 */etc/mdev/mdev-input-udev-db.sh"
    assert bbappend in (ROOT / "meta-albox/recipes-core/busybox/busybox_%.bbappend").read_text()
    base = (ROOT / "poky/meta/recipes-core/busybox/files/mdev.conf").read_text().splitlines()
    base.insert(base.index(anchor), bbappend)
    conf.write_text("\n".join(base) + "\n")
    env = {"PATH": "/usr/bin:/bin", "D": str(root)}

    def run():
        return subprocess.run(
            [BUSYBOX, "sh", str(postinst)], env=env, capture_output=True, text=True, timeout=15
        )

    assert run().returncode == 0
    assert run().returncode == 0  # idempotent
    render_rule = "dri/renderD[0-9]+ 0:44 0666"
    catchall_rule = "dri/.* 0:44 0660"
    lines = conf.read_text().splitlines()
    assert lines.count(render_rule) == 1
    assert lines.count(catchall_rule) == 1
    assert lines[-2:] == [render_rule, catchall_rule]
    assert lines.index(bbappend) + 1 == lines.index(anchor) < len(lines) - 2
    # Upgrade case: pre-existing catchall without render rule, plus sentinel.
    sentinel = "zz-sentinel 0:0 0600"
    upgrade_lines = base + [catchall_rule, sentinel]
    conf.write_text("\n".join(upgrade_lines) + "\n")
    assert run().returncode == 0
    assert run().returncode == 0  # idempotent
    lines = conf.read_text().splitlines()
    assert lines.count(render_rule) == 1
    assert lines.count(catchall_rule) == 1
    assert lines[-3:] == [render_rule, catchall_rule, sentinel]
    assert lines[:-3] == base
    conf.unlink()
    assert run().returncode != 0
    print("MDEV_DRI_RULE PASS")


def test_video_group_membership_in_group_file() -> None:
    groups = {
        line.split(":")[0]: line.split(":")
        for line in (RECIPE / "files/group").read_text().splitlines()
    }
    assert groups["video"][2] == "44"
    recipe = (RECIPE / "albox-session-init_0.1.0.bb").read_text()
    assert "--groups seatd,video --shell /bin/false albox-sys" in recipe
    assert "--gid albox --shell /bin/false albox;" in recipe
