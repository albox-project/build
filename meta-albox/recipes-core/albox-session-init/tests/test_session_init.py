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


def test_service_dependencies(tmp_path: pathlib.Path) -> None:
    root = _tree(tmp_path)
    needs = {}
    uses = {}
    for name in SERVICES:
        result = _service(root, name, "depend")
        assert result.returncode == 0, result.stderr
        assert not any(line.startswith(("after ", "want ", "before ")) for line in result.lines), result.lines
        needs[name] = {line.split()[1] for line in result.lines if line.startswith("need ")}
        uses[name] = {line.split()[1] for line in result.lines if line.startswith("use ")}
    assert needs == {
        "albox-ipc-broker": {"localmount"},
        "albox-compositor": {"seatd"},
        "albox-registry": set(),
        "albox-spawn": set(),
        "albox-dispatcher": {"albox-registry", "albox-spawn"},
    }
    assert uses == {
        "albox-ipc-broker": {"logger"},
        "albox-compositor": {"albox-debug-keys", "albox-ipc-broker"},
        "albox-registry": {"albox-ipc-broker"},
        "albox-spawn": set(),
        "albox-dispatcher": {"albox-ipc-broker", "albox-compositor"},
    }
    assert all("albox-ipc-broker" not in deps for deps in needs.values())


def test_commands_users_and_restart_limits(tmp_path: pathlib.Path) -> None:
    root = _tree(tmp_path)
    settings = {name: _settings(root, name) for name in SERVICES}
    bus = "/run/albox/ipc-broker.sock"
    commands = {name: f"{s['command']} {s['command_args']}".strip() for name, s in settings.items()}
    assert commands == {
        "albox-ipc-broker": f"/usr/bin/albox-ipc-broker --socket {bus} --identity-dir /etc/albox-ipc-broker/identity.d --interface-dir /usr/share/albox-ipc/interfaces --acl-dir /etc/albox-ipc-broker/acl.d",
        "albox-compositor": "/usr/libexec/albox/albox-compositor-run",
        "albox-registry": f"/usr/bin/albox-registry serve --db /mnt/data/albox/registry-1506/registry.db --bus {bus}",
        "albox-spawn": "/usr/bin/albox-spawn",
        "albox-dispatcher": f"/usr/bin/albox-dispatcher --bus {bus}",
    }
    expected_users = {
        "albox-ipc-broker": "albox-bus:albox-bus",
        "albox-compositor": "albox-compositor:albox-compositor",
        "albox-registry": "albox-registry:albox-registry",
        "albox-spawn": "",
        "albox-dispatcher": "albox-sys:albox-sys",
    }
    for name, s in settings.items():
        # albox-spawn changes to the user of each app, so it stays root.
        assert s["command_user"] == expected_users[name]
        assert s["supervisor"] == "supervise-daemon"
        assert s["output_logger"] == s["error_logger"] == f"logger -t {name} -p daemon.info"
        assert (s["respawn_delay"], s["respawn_max"]) == ("1", "4")
        # Without KILL, a daemon that ignores TERM would never stop.
        assert s["retry"] == "TERM/5/KILL/3"
        # Registry and dispatcher wait up to 10 s for the bus at startup before
        # exiting (dispatcher also has a separate 10 s registry query budget
        # without exiting), so 5 exits x 10 s + 4 x 1 s respawn_delay = 54 s is
        # close to the 60 s default.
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
        "albox-compositor": [("/run/albox-xdg", 0o700, "albox-compositor:albox-compositor"),
                             ("/run/albox-recovery", 0o700, "albox-compositor:albox-compositor")],
        "albox-spawn": [("/run/albox-spawn", 0o755, "root:root")],
        "albox-dispatcher": [("/run/albox-dispatcher", 0o750, "albox-sys:albox-sys")],
    }
    (root / "run/albox").rmdir()
    for name, directories in expected.items():
        result = _service(root, name, "start", umask=0o077)
        assert result.returncode == 0, result.stderr
        run = next(i for i, line in enumerate(result.lines) if line.startswith("run "))
        for path, mode, owner in directories:
            assert f"checkpath -d -m {mode:04o} -o {owner} {path}" in result.lines[:run]
            assert stat.S_IMODE((root / path[1:]).stat().st_mode) == mode
    broker = (RECIPE / "files/albox-ipc-broker.initd").read_text()
    assert "checkpath -d -m 0751 -o albox-bus:albox-bus /run/albox\n" in broker


@pytest.mark.parametrize("umask", [0o077, 0o022])
def test_registry_directory_needs_mounted_data(tmp_path: pathlib.Path, umask: int) -> None:
    root = _tree(tmp_path)
    result = _service(root, "albox-registry", "start", mounted=False, umask=umask)
    assert result.returncode == 0, result.stderr
    assert not list((root / "mnt/data").iterdir())

    result = _service(root, "albox-registry", "start", umask=umask)
    assert result.returncode == 0, result.stderr
    assert result.lines[:2] == [
        "checkpath -d -m 0710 -o root:albox-registry /mnt/data/albox",
        "checkpath -d -m 0700 -o albox-registry:albox-registry /mnt/data/albox/registry-1506",
    ]
    assert stat.S_IMODE((root / "mnt/data/albox").stat().st_mode) == 0o710
    assert stat.S_IMODE((root / "mnt/data/albox/registry-1506").stat().st_mode) == 0o700


def test_spawn_directory_needs_mounted_data(tmp_path: pathlib.Path) -> None:
    root = _tree(tmp_path)
    result = _service(root, "albox-spawn", "start", mounted=False)
    assert result.returncode == 0, result.stderr
    assert not list((root / "mnt/data").iterdir())

    result = _service(root, "albox-spawn", "start")
    assert result.returncode == 0, result.stderr
    assert "checkpath -d -m 0700 -o root:root /mnt/data/albox-spawn" in result.lines
    assert stat.S_IMODE((root / "mnt/data/albox-spawn").stat().st_mode) == 0o700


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
    (root / "run/albox-recovery").mkdir()
    (root / "run/albox-recovery/stop").touch()
    run()
    assert not log.exists()
    result = _service(root, "albox-compositor", "start")
    assert result.returncode == 0, result.stderr
    assert not (root / "run/albox-recovery/stop").exists()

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
    assert 'RDEPENDS:${PN} = "busybox seatd base-passwd albox-ipc-broker"' in RECIPE_TEXT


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
    assert passwd["albox-compositor"][2:4] == ["1503", "1503"]
    assert passwd["albox-compositor"][6] == "/bin/false"
    assert passwd["albox-bus"][2:4] == ["1505", "1505"]
    assert passwd["albox-bus"][6] == "/bin/false"
    assert passwd["albox-registry"][2:4] == ["1506", "1506"]
    assert passwd["albox-registry"][6] == "/bin/false"
    assert groups["albox"][2] == "1500"
    assert groups["albox-sys"][2] == "1501"
    assert groups["seatd"][2] == "1502"
    assert groups["seatd"][3] == "albox-compositor"
    assert groups["albox-compositor"][2] == "1503"
    assert groups["albox-bus"][2] == "1505"
    assert groups["albox-registry"][2] == "1506"
    assert groups["albox-syslog"][2] == "1507"
    assert set(groups["albox-syslog"][3].split(",")) == {
        "albox-sys", "albox-compositor", "albox-bus", "albox-registry"
    }
    assert groups["video"][2] == "44"
    assert groups["video"][3] == "albox-compositor"
    assert "albox" not in groups["video"][3].split(",")
    assert "albox" not in groups["seatd"][3].split(",")
    installed_passwd = [
        line for line in passwd_lines
        if line.split(":", 1)[0] in {"albox", "albox-sys", "albox-compositor", "albox-bus", "albox-registry"}
    ]
    installed_groups = [
        line for line in group_lines
        if line.split(":", 1)[0] in {"albox", "albox-sys", "seatd", "albox-compositor", "albox-bus", "albox-registry", "albox-syslog"}
    ]
    print("\n".join(f"PASSWD {line}" for line in installed_passwd))
    print("\n".join(f"GROUP {line}" for line in installed_groups))


def test_video_group_membership_in_group_file() -> None:
    groups = {
        line.split(":")[0]: line.split(":")
        for line in (RECIPE / "files/group").read_text().splitlines()
    }
    assert groups["video"][2] == "44"
    recipe = (RECIPE / "albox-session-init_0.1.0.bb").read_text()
    assert "--groups albox-syslog --shell /bin/false albox-sys" in recipe
    assert "--groups seatd,video,albox-syslog --shell /bin/false albox-compositor" in recipe
    assert "--gid albox --shell /bin/false albox;" in recipe


def _run_do_install(tmp_path: pathlib.Path, *, initd_text: str | None = None,
                    service_sh_text: str | None = None, passwd_text: str | None = None) -> tuple[subprocess.CompletedProcess, pathlib.Path]:
    workdir = tmp_path / "work"
    destdir = tmp_path / "image"
    workdir.mkdir(parents=True, exist_ok=True)
    destdir.mkdir(parents=True, exist_ok=True)
    for svc in SERVICES:
        if svc == "albox-ipc-broker" and initd_text is not None:
            (workdir / f"{svc}.initd").write_text(initd_text)
        else:
            (workdir / f"{svc}.initd").write_text((RECIPE / "files" / f"{svc}.initd").read_text())
    (workdir / "albox-service.sh").write_text(
        service_sh_text if service_sh_text is not None else (RECIPE / "files/albox-service.sh").read_text()
    )
    (workdir / "albox-compositor-run").write_text((RECIPE / "files/albox-compositor-run").read_text())
    (workdir / "albox-tty1-getty").write_text((RECIPE / "files/albox-tty1-getty").read_text())
    (workdir / "passwd").write_text(
        passwd_text if passwd_text is not None else (RECIPE / "files/passwd").read_text()
    )

    match = re.search(r"^do_install\(\) \{\n(.*?)^\}", RECIPE_TEXT, re.M | re.S)
    assert match, "do_install() not found"
    body = match.group(1)
    for var, val in (
        ("${ALBOX_SERVICES}", " ".join(SERVICES)),
        ("${WORKDIR}", str(workdir)),
        ("${D}", str(destdir)),
        ("${libexecdir}", "/usr/libexec"),
        ("${sysconfdir}", "/etc"),
    ):
        body = body.replace(var, val)

    script = (
        "set -e\n"
        "openrc_install_initd() { :; }\n"
        'bbfatal() { echo "bbfatal: $*" >&2; exit 1; }\n'
        + body
    )
    result = subprocess.run(["/bin/sh", "-e", "-c", script], capture_output=True, text=True, timeout=30)
    return result, destdir / "etc/albox-ipc-broker/broker-uid"


def test_do_install_broker_uid(tmp_path: pathlib.Path) -> None:
    assert "${sysconfdir}/albox-ipc-broker/broker-uid" in RECIPE_TEXT.split('FILES:${PN} = "', 1)[1].split('"', 1)[0]

    # Default real files -> 1505
    result, uid_file = _run_do_install(tmp_path / "default")
    assert result.returncode == 0, result.stderr
    assert uid_file.exists() and not uid_file.is_symlink()
    assert uid_file.read_text() == "1505\n"
    assert stat.S_IMODE(uid_file.lstat().st_mode) == 0o644
    gate = tmp_path / "default/image/usr/libexec/albox/albox-tty1-getty"
    assert gate.is_file() and stat.S_IMODE(gate.stat().st_mode) == 0o755

    # Literal command_user=albox-bus:albox-bus -> 1505
    result, uid_file = _run_do_install(
        tmp_path / "literal",
        initd_text="command_user=albox-bus:albox-bus\n",
        passwd_text="albox-bus:!:1505:1505::/:/bin/false\n",
    )
    assert result.returncode == 0, result.stderr
    assert uid_file.read_text() == "1505\n"

    # Missing command_user=
    result, _ = _run_do_install(tmp_path / "missing_cmd", initd_text="name=broker\n")
    assert result.returncode != 0 and "bbfatal:" in result.stderr

    # Unresolved $MISSING_VAR
    result, _ = _run_do_install(tmp_path / "unresolved", initd_text="command_user=$MISSING_VAR\n")
    assert result.returncode != 0 and "bbfatal:" in result.stderr

    # User absent from passwd
    result, _ = _run_do_install(tmp_path / "missing_user", passwd_text="other:!:1234:1234::/:/bin/false\n")
    assert result.returncode != 0 and "bbfatal:" in result.stderr

    # Non-decimal UID
    result, _ = _run_do_install(tmp_path / "bad_uid", passwd_text="albox-sys:!:abc:1501::/:/bin/false\n")
    assert result.returncode != 0 and "bbfatal:" in result.stderr

    # Empty user after stripping :group suffix
    result, _ = _run_do_install(tmp_path / "empty_user", initd_text="command_user=:albox-sys\n")
    assert result.returncode != 0 and "bbfatal: cannot resolve command_user" in result.stderr


def _run_tty1_getty_gate(tmp_path: pathlib.Path, *, stop_flag: bool = False,
                         starting: int = 1, started: int = 1, crashed: int = 1,
                         create_stop_on_sleep: bool = False,
                         timeout: float = 2.0) -> tuple[bool, str, str]:
    root = tmp_path / "gate"
    for d in ("run/albox-recovery", "lib/rc/bin", "dev", "sbin"):
        (root / d).mkdir(parents=True, exist_ok=True)
    if stop_flag:
        (root / "run/albox-recovery/stop").touch()
    for name, code in (("service_starting", starting), ("service_started", started), ("service_crashed", crashed)):
        stub = root / "lib/rc/bin" / name
        stub.write_text(f"#!/bin/sh\nexit {code}\n")
        stub.chmod(0o755)
    tty1 = root / "dev/tty1"
    log = root / "getty.log"
    term_log = root / "term.log"
    getty = root / "sbin/getty"
    getty.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" > "{log}"\nprintf "%s\\n" "$TERM" > "{term_log}"\n')
    getty.chmod(0o755)
    sleep_stub = ""
    if create_stop_on_sleep:
        sleep_stub = f'sleep() {{ : > "{root}/run/albox-recovery/stop"; }}\n'
    text = (RECIPE / "files/albox-tty1-getty").read_text()
    text = text.replace("/run/albox-recovery/stop", str(root / "run/albox-recovery/stop"))
    text = text.replace("/lib/rc/bin", str(root / "lib/rc/bin"))
    text = text.replace("/dev/tty1", str(tty1))
    text = text.replace("/sbin/getty", str(getty))
    script = root / "albox-tty1-getty"
    script.write_text(text.replace("#!/bin/sh\n", "#!/bin/sh\n" + sleep_stub, 1))
    script.chmod(0o755)
    env = dict(os.environ, TERM="vt102")
    try:
        subprocess.run([BUSYBOX, "sh", str(script)], env=env, timeout=timeout, check=False,
                       capture_output=True, text=True)
        timed_out = False
    except subprocess.TimeoutExpired:
        timed_out = True
    tty1_data = tty1.read_text() if tty1.exists() else ""
    getty_args = log.read_text().strip() if log.exists() else ""
    getty_term = term_log.read_text().strip() if term_log.exists() else ""
    return timed_out, tty1_data, getty_args, getty_term


def test_tty1_getty_gate_cases(tmp_path: pathlib.Path) -> None:
    # 1. Compositor started & not crashed, no stop flag -> waits
    timed_out, tty1_data, getty_args, getty_term = _run_tty1_getty_gate(
        tmp_path / "c1", stop_flag=False, starting=1, started=0, crashed=1, timeout=0.6
    )
    assert timed_out and tty1_data == "" and getty_args == "" and getty_term == ""

    # 2. Stop flag created while waiting -> clears/restores cursor, execs getty
    timed_out, tty1_data, getty_args, getty_term = _run_tty1_getty_gate(
        tmp_path / "c2", stop_flag=False, starting=1, started=0, crashed=1, create_stop_on_sleep=True
    )
    assert not timed_out and tty1_data == "\033[H\033[2J\033[?25h" and getty_args == "38400 tty1" and getty_term == "linux"

    # 3. Supervisor itself died (started=0, crashed=0) -> opens
    timed_out, tty1_data, getty_args, getty_term = _run_tty1_getty_gate(
        tmp_path / "c3", stop_flag=False, starting=1, started=0, crashed=0
    )
    assert not timed_out and tty1_data == "\033[H\033[2J\033[?25h" and getty_args == "38400 tty1" and getty_term == "linux"

    # 4. Compositor gave up / stopped / disabled (starting=1, started=1) -> opens
    timed_out, tty1_data, getty_args, getty_term = _run_tty1_getty_gate(
        tmp_path / "c4", stop_flag=False, starting=1, started=1, crashed=1
    )
    assert not timed_out and tty1_data == "\033[H\033[2J\033[?25h" and getty_args == "38400 tty1" and getty_term == "linux"

    # 5. Compositor starting (starting=0, started=1) -> waits
    timed_out, tty1_data, getty_args, getty_term = _run_tty1_getty_gate(
        tmp_path / "c5", stop_flag=False, starting=0, started=1, crashed=1, timeout=0.6
    )
    assert timed_out and tty1_data == "" and getty_args == "" and getty_term == ""
