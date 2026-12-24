from __future__ import annotations

import io
import os
import pathlib
import platform
import re
import socket
import stat
import subprocess
import tarfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[4]
RECIPE = pathlib.Path(__file__).resolve().parents[1]
RECIPE_TEXT = (RECIPE / "albox-session-init_0.1.0.bb").read_text()
OPENRC_RUN = ROOT / "meta-albox/recipes-init/openrc/tests/openrc_run.sh"
BUSYBOX = "/usr/bin/busybox"
SERVICES = ("albox-ipc-broker", "albox-compositor", "albox-registry", "albox-spawn", "albox-dispatcher")


def _tree(tmp_path: pathlib.Path) -> pathlib.Path:
    """The service files with every absolute path moved below tmp_path."""
    root = tmp_path / "root"
    for directory in ("run/albox", "mnt/data", "usr/libexec/albox", "usr/bin", "etc/init.d"):
        (root / directory).mkdir(parents=True)

    def install(source: str, target: str, mode: int) -> None:
        text = (RECIPE / "files" / source).read_text()
        text = re.sub(r"(?<![\w/}.])/(run|mnt|usr|etc)/", rf"{root}/\1/", text)
        path = root / target
        path.write_text(text)
        path.chmod(mode)

    install("albox-service.sh", "usr/libexec/albox/albox-service.sh", 0o644)
    install("albox-compositor-run", "usr/libexec/albox/albox-compositor-run", 0o755)
    for name in SERVICES:
        install(f"{name}.initd", f"etc/init.d/{name}", 0o755)
    return root


def _service(root: pathlib.Path, name: str, command: str, *, mounted: bool = True,
             umask: int = 0o022, stubs: pathlib.Path | str = "") -> subprocess.CompletedProcess:
    result = subprocess.run(
        [BUSYBOX, "sh", str(OPENRC_RUN), str(root / "etc/init.d" / name), command],
        env={"PATH": "/usr/bin:/bin", "MOUNTPOINTS": str(root / "mnt/data") if mounted else "",
             "STUBS": str(stubs)},
        capture_output=True, text=True, timeout=30, umask=umask,
    )
    result.lines = result.stdout.replace(f"{root}/", "/").splitlines()
    return result


def _settings(root: pathlib.Path, name: str) -> dict[str, str]:
    result = _service(root, name, "settings")
    assert result.returncode == 0, result.stderr
    return dict(line.split("=", 1) for line in result.lines)


def _bind(path: pathlib.Path) -> socket.socket:
    # AF_UNIX names are limited to 108 bytes, tmp_path can be longer.
    bus = socket.socket(socket.AF_UNIX)
    fd = os.open(path.parent, os.O_PATH)
    try:
        bus.bind(f"/proc/self/fd/{fd}/{path.name}")
    finally:
        os.close(fd)
    return bus


def test_every_service_needs_the_broker(tmp_path: pathlib.Path) -> None:
    root = _tree(tmp_path)
    needs = {}
    for name in SERVICES:
        result = _service(root, name, "depend")
        assert result.returncode == 0, result.stderr
        needs[name] = {line.split()[1] for line in result.lines if line.startswith("need ")}
    assert needs == {
        "albox-ipc-broker": {"localmount"},
        "albox-compositor": {"albox-ipc-broker", "seatd"},
        "albox-registry": {"albox-ipc-broker"},
        "albox-spawn": {"albox-ipc-broker"},
        "albox-dispatcher": {"albox-ipc-broker", "albox-registry", "albox-spawn"},
    }


def test_commands_users_and_restart_limits(tmp_path: pathlib.Path) -> None:
    root = _tree(tmp_path)
    settings = {name: _settings(root, name) for name in SERVICES}
    bus = "/run/albox/ipc-broker.sock"
    commands = {name: f"{s['command']} {s['command_args']}".strip() for name, s in settings.items()}
    assert commands == {
        "albox-ipc-broker": f"/usr/bin/albox-ipc-broker --socket {bus} --identity-dir /etc/albox-ipc-broker/identity.d",
        "albox-compositor": "/usr/libexec/albox/albox-compositor-run",
        "albox-registry": f"/usr/bin/albox-registry serve --db /mnt/data/albox/registry/registry.db --bus {bus}",
        "albox-spawn": "/usr/bin/albox-spawn",
        "albox-dispatcher": f"/usr/bin/albox-dispatcher --bus {bus}",
    }
    for name, s in settings.items():
        # albox-spawn changes to the user of each app, so it stays root.
        assert s["command_user"] == ("" if name == "albox-spawn" else "albox-sys:albox-sys")
        assert s["supervisor"] == "supervise-daemon"
        assert (s["respawn_delay"], s["respawn_max"]) == ("1", "4")
        # Without KILL, a daemon that ignores TERM would never stop.
        assert s["retry"] == "TERM/5/KILL/3"
        # Registry and dispatcher wait up to 30 s before they exit, so five
        # exits need more than the 60 s that the others get.
        assert s["respawn_period"] == ("180" if name in ("albox-registry", "albox-dispatcher") else "60")
    assert settings["albox-spawn"]["supervise_daemon_args"] == "--oom-score-adj -500"


def test_broker_is_started_only_once_its_socket_exists(tmp_path: pathlib.Path) -> None:
    root = _tree(tmp_path)
    socket_path = root / "run/albox/ipc-broker.sock"
    # A stale file must not count as ready: start_pre removes it.
    _bind(socket_path).close()
    stubs = tmp_path / "stubs"
    stubs.write_text("sleep() { :; }\n")
    failed = _service(root, "albox-ipc-broker", "start", stubs=stubs)
    assert failed.returncode != 0
    assert "no socket" in failed.stderr
    # Not left running behind a service that OpenRC reports as failed.
    assert failed.lines[-1] == "supervise_stop"

    # The daemon binds while the service waits.
    (tmp_path / "bind.py").write_text(
        f"import os, socket\nos.chdir({str(socket_path.parent)!r})\n"
        "socket.socket(socket.AF_UNIX).bind('ipc-broker.sock')\n")
    stubs.write_text(f"sleep() {{ python3 '{tmp_path}/bind.py'; }}\n")
    started = _service(root, "albox-ipc-broker", "start", stubs=stubs)
    assert started.returncode == 0, started.stderr
    assert "supervise_stop" not in started.lines


def test_runtime_directories(tmp_path: pathlib.Path) -> None:
    root = _tree(tmp_path)
    expected = {
        "albox-compositor": [("/run/albox-compositor", 0o750, "albox-sys:albox-sys"),
                             ("/run/albox-xdg", 0o700, "albox-sys:albox-sys")],
        "albox-spawn": [("/run/albox-spawn", 0o755, "root:root")],
        "albox-dispatcher": [("/run/albox-dispatcher", 0o750, "albox-sys:albox-sys")],
    }
    for name, directories in expected.items():
        result = _service(root, name, "start", umask=0o077)
        assert result.returncode == 0, result.stderr
        run = next(i for i, line in enumerate(result.lines) if line.startswith("run "))
        for path, mode, owner in directories:
            assert f"checkpath -d -m {mode:04o} -o {owner} {path}" in result.lines[:run]
            assert stat.S_IMODE((root / path[1:]).stat().st_mode) == mode
    broker = (RECIPE / "files/albox-ipc-broker.initd").read_text()
    assert 'checkpath -d -m 0751 -o "$ALBOX_USER" /run/albox\n' in broker


@pytest.mark.parametrize("umask", [0o077, 0o022])
def test_registry_directory_needs_mounted_data(tmp_path: pathlib.Path, umask: int) -> None:
    root = _tree(tmp_path)
    result = _service(root, "albox-registry", "start", mounted=False, umask=umask)
    assert result.returncode == 0, result.stderr
    assert not list((root / "mnt/data").iterdir())

    result = _service(root, "albox-registry", "start", umask=umask)
    assert result.returncode == 0, result.stderr
    assert result.lines[:2] == [
        "checkpath -d -m 0710 -o root:albox-sys /mnt/data/albox",
        "checkpath -d -m 0700 -o albox-sys:albox-sys /mnt/data/albox/registry",
    ]
    assert stat.S_IMODE((root / "mnt/data/albox").stat().st_mode) == 0o710
    assert stat.S_IMODE((root / "mnt/data/albox/registry").stat().st_mode) == 0o700


def test_recovery_chord_until_the_next_start(tmp_path: pathlib.Path) -> None:
    root = _tree(tmp_path)
    (root / "run/albox-xdg").mkdir()
    log = tmp_path / "log"
    compositor = root / "usr/bin/albox-compositor"
    compositor.write_text(
        f'#!/bin/sh\necho "$# $XDG_RUNTIME_DIR $LIBSEAT_BACKEND $ALBOX_COMPOSITOR_CONFIG" >> "{log}"\n')
    compositor.chmod(0o755)
    wrapper = root / "usr/libexec/albox/albox-compositor-run"

    def run() -> None:
        subprocess.run([BUSYBOX, "sh", str(wrapper)], check=True, timeout=10)

    # The compositor leaves this file when it sees the chord.
    (root / "run/albox/stop").touch()
    run()
    assert not log.exists()
    result = _service(root, "albox-compositor", "start")
    assert result.returncode == 0, result.stderr
    assert not (root / "run/albox/stop").exists()

    # A crash leaves the Wayland socket and its lock behind; nothing else goes.
    for name in ("albox-compositor-0", "albox-compositor-0.lock", "other"):
        (root / "run/albox-xdg" / name).touch()
    run()
    assert [path.name for path in (root / "run/albox-xdg").iterdir()] == ["other"]
    assert log.read_text().replace(f"{root}/", "/").splitlines() == [
        "0 /run/albox-xdg seatd /etc/albox-compositor/compositor-session.toml"
    ]


def test_recipe_enables_every_service() -> None:
    enabled = re.search(r'^ALBOX_SERVICES = "([^"]*)"', RECIPE_TEXT, re.M).group(1)
    assert set(enabled.split()) == set(SERVICES)
    assert 'OPENRC_SERVICES:${PN} = "${ALBOX_SERVICES}"' in RECIPE_TEXT
    assert 'OPENRC_AUTO_ENABLE:${PN} = "enable"' in RECIPE_TEXT
    assert 'RDEPENDS:${PN} = "busybox busybox-mdev seatd base-passwd albox-ipc-broker"' in RECIPE_TEXT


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
