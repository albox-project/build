from __future__ import annotations

import io
import os
import pathlib
import platform
import random
import re
import signal
import stat
import string
import subprocess
import time

import pytest
import tarfile

ROOT = pathlib.Path(__file__).resolve().parents[4]
RECIPE = pathlib.Path(__file__).resolve().parents[1]
BUSYBOX = "/usr/bin/busybox"


def _fake_bin(directory: pathlib.Path, name: str, body: str) -> None:
    path = directory / name
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)


def _run_wrapper(tmp_path: pathlib.Path, *, stop: bool = False, limit: int = 3, mounted: bool = True, umask: int | None = None, env_extra: dict[str, str] | None = None):
    run_root = tmp_path / "run"
    bin_dir = tmp_path / "bin"
    (run_root / "albox").mkdir(parents=True)
    bin_dir.mkdir()
    if stop:
        (run_root / "albox/stop").touch()
    for name in ("albox-ipc-broker", "seatd", "albox-compositor", "albox-registry", "albox-dispatcher", "albox-spawn"):
        # order.txt interleaves chown calls and daemon starts so ordering is assertable.
        _fake_bin(bin_dir, name, f'echo start >> "{tmp_path}/{name}.log"\necho "start {name} $# ${{XDG_RUNTIME_DIR-}}|${{LIBSEAT_BACKEND-}}|${{ALBOX_COMPOSITOR_CONFIG-}}" >> "{tmp_path}/order.txt"\nexit 1\n')
    _fake_bin(bin_dir, "chown", f'echo "chown $*" >> "{tmp_path}/order.txt"\nexit 0\n')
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
    env.update(env_extra or {})
    result = subprocess.run(
        [BUSYBOX, "sh", str(RECIPE / "files/albox-supervise")],
        env=env, capture_output=True, text=True, timeout=15,
        preexec_fn=(lambda: os.umask(umask)) if umask is not None else None,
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
        f"-s /bin/sh albox-sys -c ALBOX_COMPOSITOR_CONFIG=/etc/albox-compositor/compositor-session.toml LIBSEAT_BACKEND=seatd XDG_RUNTIME_DIR={result.run_root}/albox-xdg exec {root}/bin/albox-compositor",
        f"-s /bin/sh albox-sys -c {root}/bin/albox-ipc-broker --socket {result.run_root}/albox/ipc-broker.sock --identity-dir /etc/albox-ipc-broker/identity.d",
        f"-s /bin/sh albox-sys -c {root}/bin/albox-registry serve --db {result.data_root}/albox/registry/registry.db --bus {result.run_root}/albox/ipc-broker.sock",
        f"-s /bin/sh albox-sys -c {root}/bin/albox-dispatcher --bus {result.run_root}/albox/ipc-broker.sock",
    ])
    assert "--dispatcher-socket" not in "\n".join(commands)
    # Registry, dispatcher and spawn keep their defaults: no extra flags or env.
    joined = "\n".join(commands)
    assert "--decl-dir" not in joined
    assert "ALBOX_" not in "\n".join(c for c in commands if "albox-dispatcher" in c)
    spawn_starts = [l for l in (root / "order.txt").read_text().splitlines() if l.startswith("start albox-spawn ")]
    assert spawn_starts and all(l.startswith("start albox-spawn 0 ") for l in spawn_starts)
    recipe = (RECIPE / "albox-session-init_0.1.0.bb").read_text()
    assert 'RDEPENDS:${PN} = "busybox busybox-mdev seatd base-passwd albox-ipc-broker"' in recipe
    with capsys.disabled():
        print("SUPERVISE_BROKER_FIRST PASS", flush=True)


def _timed_supervise(tmp_path: pathlib.Path, name: str, duration: int | list[int], *, stop_after: int | None = None, stale: tuple[str, ...] = ()) -> int:
    """Run the real supervise_one function with a deterministic clock under BusyBox."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    run_root = tmp_path / "run"
    (run_root / "albox").mkdir(parents=True)
    if stale:
        (run_root / "albox-xdg").mkdir()
        for stale_name in stale:
            (run_root / "albox-xdg" / stale_name).touch()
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


def test_boot_script_link_and_tty1_getty() -> None:
    recipe_text = (RECIPE / "albox-session-init_0.1.0.bb").read_text()
    assert "file://albox-session \\" in recipe_text
    assert "install -D -m 0755 ${WORKDIR}/albox-session ${D}${sysconfdir}/init.d/albox-session" in recipe_text
    assert "ln -s ../init.d/albox-session ${D}${sysconfdir}/rc5.d/S90albox-session" in recipe_text
    assert not (RECIPE / "files/session-inittab").exists()
    assert "inittab" not in recipe_text
    assert stat.S_IMODE((RECIPE / "files/albox-session").stat().st_mode) == 0o755
    source = (ROOT / "poky/meta/recipes-core/busybox/files/inittab").read_text()
    recipe = (ROOT / "poky/meta/recipes-core/busybox/busybox-inittab_1.36.1.bb").read_text()
    assert "tty1::respawn:/sbin/getty" not in source
    assert "tty$n:12345:respawn:${base_sbindir}/getty 38400 tty$n" in recipe
    assert 'USE_VT ?= "1"' in recipe and 'SYSVINIT_ENABLED_GETTYS ?= "1"' in recipe
    print("GETTY_TTY1 PASS")


SESSION_RUN_DIRS = ("", "-compositor", "-dispatcher", "-spawn", "-xdg", "-debug-keys")


class _Session:
    """The real albox-session and albox-supervise over stub daemons.

    albox-session kills by process name, and other suites run stubs with the real
    names on this host, so every name is replaced in copies of both scripts.
    """

    def __init__(self, tmp_path: pathlib.Path, *, ignores_term: str | None = None) -> None:
        word = "".join(random.choice(string.ascii_lowercase) for _ in range(5))
        self.word = word
        self.seatd = "s" + word[:4]
        self.helper = word + "-smoke-input"
        self.supervise_name = word + "-supervise"
        self.run_root = tmp_path / "run"
        self.order = tmp_path / "order.txt"
        bin_dir = tmp_path / "bin"
        tools = tmp_path / "tools"
        for directory in (self.run_root, bin_dir, tools):
            directory.mkdir()
        for name in ("sh", "pidof", "start-stop-daemon"):
            (tools / name).symlink_to(BUSYBOX)
        shebang = f"#!{tools / 'sh'}"

        def script(path: pathlib.Path, text: str) -> None:
            path.write_text(text)
            path.chmod(0o755)

        def rename(text: str) -> str:
            text = text.replace("albox", word)
            text = text.replace("launcher-smoke-input", self.helper)
            return re.sub(r"\bseatd\b", self.seatd, text)

        self.daemons = [rename(name) for name in DAEMONS]
        for name in self.daemons:
            trap = f'trap \'echo "term {name}" >> "{self.order}"; exit 0\' TERM'
            if ignores_term and name == rename(ignores_term):
                trap = "trap '' TERM"
            script(bin_dir / name, f'{shebang}\n{trap}\nwhile :; do sleep .05; done\n')
        script(tools / "chown", f"{shebang}\nexit 0\n")
        script(tools / "su", f'{shebang}\nwhile [ "$1" != "-c" ]; do shift; done; shift; exec {tools / "sh"} -c "$1"\n')

        supervise = rename((RECIPE / "files/albox-supervise").read_text())
        self.supervise = tmp_path / self.supervise_name
        script(self.supervise, supervise.replace("#!/bin/sh", shebang, 1))
        session = rename((RECIPE / "files/albox-session").read_text())
        # No process survives KILL, so "does not stop" is made by dropping every
        # signal the script sends to the PID named in this file.
        self.stuck = tmp_path / "stuck"
        kill = (f'kill() {{\n\tstuck=none\n\t[ ! -f "{self.stuck}" ] || read -r stuck < "{self.stuck}"\n'
                '\tcase " $* " in *" $stuck "*) return 0 ;; esac\n\tcommand kill "$@"\n}')
        session = session.replace("#!/bin/sh", f"{shebang}\n{kill}", 1)
        session, n = re.subn(r"^SUPERVISE=.*$", f"SUPERVISE={self.supervise}", session, flags=re.M)
        assert n == 1
        session, n = re.subn(r"^RUN=.*$", f"RUN={self.run_root}", session, flags=re.M)
        assert n == 1
        self.session = tmp_path / (word + "-session")
        script(self.session, session)

        data = tmp_path / "data"
        data.mkdir()
        (tmp_path / "mounts").write_text("")
        # rename() only touched lower case; these variables keep their names.
        prefix = "ALBOX_SUPERVISE_"
        self.env = {
            "PATH": f"{tools}:/usr/bin:/bin",
            prefix + "RUN_ROOT": str(self.run_root),
            prefix + "BIN_DIR": str(bin_dir),
            prefix + "DATA_ROOT": str(data),
            prefix + "PROC_MOUNTS": str(tmp_path / "mounts"),
            prefix + "DEBUG_MARKER": str(tmp_path / "no-marker"),
        }

    def run(self, action: str) -> subprocess.CompletedProcess:
        # The daemonised supervisor must not hold a pipe of the test open.
        out = self.session.with_suffix(".out")
        with out.open("w") as stream:
            result = subprocess.run([str(self.session), action], env=self.env,
                                    stdout=stream, stderr=subprocess.STDOUT, timeout=60)
        result.stdout = out.read_text()
        return result

    def pids(self, name: str) -> list[int]:
        found = subprocess.run([BUSYBOX, "pidof", name], capture_output=True, text=True).stdout
        return [int(pid) for pid in found.split()]

    def counts(self) -> list[int]:
        return [len(self.pids(name)) for name in self.daemons]

    def wait_one_of_each(self) -> None:
        deadline = time.monotonic() + 10
        while self.counts() != [1] * len(self.daemons) and time.monotonic() < deadline:
            time.sleep(0.05)
        # A second stack would need a moment to show up.
        time.sleep(0.5)
        assert self.counts() == [1] * len(self.daemons), (self.daemons, self.counts())

    def cleanup(self) -> None:
        for name in [self.supervise_name, *self.daemons]:
            for pid in self.pids(name):
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass


def test_session_start_stop_restart(tmp_path: pathlib.Path) -> None:
    session = _Session(tmp_path)
    compositor = session.daemons[2]
    try:
        assert session.run("start").returncode == 0
        session.wait_one_of_each()
        first = [session.pids(name) for name in session.daemons]

        again = session.run("start")
        assert again.returncode == 0 and "already running" in again.stdout, again.stdout
        session.wait_one_of_each()
        assert [session.pids(name) for name in session.daemons] == first

        # The recovery chord: stop flag set, compositor ended.
        (session.run_root / session.word / "stop").touch()
        os.kill(session.pids(compositor)[0], signal.SIGTERM)
        deadline = time.monotonic() + 10
        while session.pids(compositor) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not session.pids(compositor)
        assert session.run("restart").returncode == 0
        session.wait_one_of_each()

        # Every supervisor process killed: the daemons stay behind.
        for pid in session.pids(session.supervise_name):
            os.kill(pid, signal.SIGKILL)
        deadline = time.monotonic() + 10
        while session.pids(session.supervise_name) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not session.pids(session.supervise_name)
        assert session.counts() == [1] * len(session.daemons)
        assert session.run("start").returncode == 0
        session.wait_one_of_each()

        session.order.write_text("")
        (session.run_root / f"{session.word}-debug-keys").mkdir(exist_ok=True)
        stopped = session.run("stop")
        assert stopped.returncode == 0, stopped.stdout
        assert not session.pids(session.supervise_name)
        assert session.counts() == [0] * len(session.daemons)
        for suffix in SESSION_RUN_DIRS:
            assert not (session.run_root / (session.word + suffix)).exists(), suffix
        order = session.order.read_text().splitlines()
        assert order.index(f"term {compositor}") < order.index(f"term {session.seatd}"), order
    finally:
        session.cleanup()
    print("SESSION_START_STOP PASS")


def test_session_stop_kills_a_daemon_that_ignores_term(tmp_path: pathlib.Path) -> None:
    session = _Session(tmp_path, ignores_term="albox-registry")
    try:
        assert session.run("start").returncode == 0
        session.wait_one_of_each()
        started = time.monotonic()
        stopped = session.run("stop")
        elapsed = time.monotonic() - started
        assert stopped.returncode == 0, stopped.stdout
        assert session.counts() == [0] * len(session.daemons)
        # TERM gets 5 s before KILL.
        assert elapsed >= 5, elapsed
    finally:
        session.cleanup()
    print("SESSION_KILL_AFTER_TERM PASS")


@pytest.mark.parametrize("action", ["restart", "start"])
def test_session_gives_up_on_a_daemon_that_does_not_stop(tmp_path: pathlib.Path, action: str) -> None:
    session = _Session(tmp_path)
    stuck = session.daemons[3]
    try:
        assert session.run("start").returncode == 0
        session.wait_one_of_each()
        if action == "start":
            # start only reaches stop when no supervisor is left.
            for pid in session.pids(session.supervise_name):
                os.kill(pid, signal.SIGKILL)
            deadline = time.monotonic() + 10
            while session.pids(session.supervise_name) and time.monotonic() < deadline:
                time.sleep(0.05)
        pid = session.pids(stuck)
        session.stuck.write_text(f"{pid[0]}\n")
        started = time.monotonic()
        result = session.run(action)
        elapsed = time.monotonic() - started
        assert result.returncode == 1, result.stdout
        assert f": {stuck} does not stop" in result.stdout, result.stdout
        assert 8 <= elapsed < 30, elapsed
        # No new stack over the survivor, and nothing after it was touched.
        time.sleep(0.5)
        assert not session.pids(session.supervise_name)
        assert session.pids(stuck) == pid
        # broker, seatd, compositor, registry, dispatcher, spawn
        assert session.counts() == [1, 1, 0, 1, 0, 0]
    finally:
        session.cleanup()
    print("SESSION_DOES_NOT_STOP PASS")


def test_session_usage(tmp_path: pathlib.Path) -> None:
    session = _Session(tmp_path)
    result = session.run("status")
    assert result.returncode == 1 and "Usage:" in result.stdout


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


DAEMONS = ("albox-ipc-broker", "seatd", "albox-compositor", "albox-registry", "albox-dispatcher", "albox-spawn")


def _run_debug_supervise(
    tmp_path: pathlib.Path,
    *,
    marker: bool = True,
    helper: str | None = "ready",
    mounted: bool = True,
    keys_wait: int = 2,
    limit: int = 1,
    cap: int | None = None,
    prepare=None,
    timeout: int = 40,
):
    """Run the real albox-supervise under BusyBox with stub daemons and a stub helper.

    helper: "ready" touches <keys dir>/ready, "silent" never does, "fail" exits 1 at
    once, None means no helper binary exists.
    """
    run_root = tmp_path / "run"
    bin_dir = tmp_path / "bin"
    (run_root / "albox").mkdir(parents=True)
    bin_dir.mkdir()
    order = tmp_path / "order.txt"
    keys_dir = run_root / "albox-debug-keys"
    for name in DAEMONS:
        body = f'echo {name} >> "{order}"\n'
        if name == "albox-compositor":
            body += f'[ -e "{keys_dir}/ready" ] && echo compositor-saw-ready >> "{order}"\n'
        _fake_bin(bin_dir, name, body + "exit 1\n")
    _fake_bin(bin_dir, "chown", "exit 0\n")
    _fake_bin(bin_dir, "su", 'while [ "$1" != "-c" ]; do shift; done; shift; exec /bin/sh -c "$1"\n')
    helper_path = tmp_path / "helper/launcher-smoke-input"
    if helper is not None:
        helper_path.parent.mkdir()
        body = f'echo "helper $*" >> "{order}"\n'
        if helper == "ready":
            body += f'touch "$(dirname "$2")/ready"\n'
        _fake_bin(helper_path.parent, helper_path.name, body + "exit 1\n")
    marker_path = tmp_path / "debug-capable"
    if marker:
        marker_path.write_text("")
    data_root = tmp_path / "data"
    data_root.mkdir()
    proc_mounts = tmp_path / "mounts"
    proc_mounts.write_text(f"/dev/test {data_root} ext4 rw 0 0\n" if mounted else "")
    if prepare:
        prepare(run_root)
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "ALBOX_SUPERVISE_RUN_ROOT": str(run_root),
        "ALBOX_SUPERVISE_BIN_DIR": str(bin_dir),
        "ALBOX_SUPERVISE_DATA_ROOT": str(data_root),
        "ALBOX_SUPERVISE_PROC_MOUNTS": str(proc_mounts),
        "ALBOX_SUPERVISE_RESPAWN_LIMIT": str(limit),
        "ALBOX_SUPERVISE_DEBUG_MARKER": str(marker_path),
        "ALBOX_SUPERVISE_KEYS_HELPER": str(helper_path),
        "ALBOX_SUPERVISE_KEYS_WAIT": str(keys_wait),
    }
    if cap is not None:
        env["ALBOX_SUPERVISE_DEBUG_CAP"] = str(cap)
    started = time.monotonic()
    result = subprocess.run([BUSYBOX, "sh", str(RECIPE / "files/albox-supervise")],
                            env=env, capture_output=True, text=True, timeout=timeout)
    result.elapsed = time.monotonic() - started
    result.run_root = run_root
    result.data_root = data_root
    result.keys_dir = keys_dir
    result.order = order.read_text().splitlines() if order.exists() else []
    return result


def _assert_all_daemons_started(result) -> None:
    assert result.returncode == 0, result.stderr
    for name in DAEMONS:
        assert name in result.order, (name, result.order)


def test_supervise_marker_absent_has_no_helper(tmp_path: pathlib.Path) -> None:
    result = _run_debug_supervise(tmp_path, marker=False)
    _assert_all_daemons_started(result)
    assert not any(line.startswith("helper") for line in result.order)
    assert not result.keys_dir.exists()
    assert "compositor-saw-ready" not in result.order
    # Without the marker the helper binary alone must not start anything.
    assert result.elapsed < 2 + 1, result.elapsed


def test_supervise_marker_present_starts_helper_before_compositor(tmp_path: pathlib.Path) -> None:
    result = _run_debug_supervise(tmp_path, keys_wait=4)
    _assert_all_daemons_started(result)
    fifo = result.keys_dir / "keys.fifo"
    assert result.order.index(f"helper --serve {fifo}") < result.order.index("albox-compositor")
    assert "compositor-saw-ready" in result.order
    assert stat.S_ISFIFO(fifo.stat().st_mode) and fifo.stat().st_mode & 0o777 == 0o600
    assert result.keys_dir.stat().st_mode & 0o777 == 0o700
    # ready was honoured: the compositor did not sit out the whole 4 s wait.
    assert result.elapsed < 4, result.elapsed


def test_supervise_helper_never_ready_still_starts_compositor(tmp_path: pathlib.Path) -> None:
    result = _run_debug_supervise(tmp_path, helper="silent", keys_wait=2)
    _assert_all_daemons_started(result)
    assert "compositor-saw-ready" not in result.order
    comp = result.order.index("albox-compositor")
    assert result.order.index("albox-registry") < comp
    assert result.order.index("albox-dispatcher") < comp
    assert result.order.index("albox-ipc-broker") < comp
    assert result.elapsed >= 2, result.elapsed


def test_supervise_data_unmounted_with_marker(tmp_path: pathlib.Path) -> None:
    result = _run_debug_supervise(tmp_path, mounted=False)
    _assert_all_daemons_started(result)
    assert not (result.data_root / "albox/registry").exists()


def test_supervise_broken_debug_setup_never_blocks_daemons(tmp_path: pathlib.Path) -> None:
    # (a) the keys dir path is a regular file
    def keys_is_file(run_root: pathlib.Path) -> None:
        (run_root / "albox-debug-keys").write_text("x")

    a = _run_debug_supervise(tmp_path / "a", prepare=keys_is_file)
    _assert_all_daemons_started(a)
    assert not any(line.startswith("helper") for line in a.order)
    assert a.keys_dir.is_file()

    # (b) the helper exits 1 at once and never writes ready
    b = _run_debug_supervise(tmp_path / "b", helper="fail", keys_wait=1)
    _assert_all_daemons_started(b)
    assert any(line.startswith("helper") for line in b.order)

    # (c) the supervise.log path is a directory
    def log_is_dir(run_root: pathlib.Path) -> None:
        (run_root / "albox-debug/supervise.log").mkdir(parents=True)

    c = _run_debug_supervise(tmp_path / "c", prepare=log_is_dir)
    _assert_all_daemons_started(c)
    assert (c.run_root / "albox-debug/supervise.log").is_dir()

    # (d) the helper binary is missing although the marker exists
    d = _run_debug_supervise(tmp_path / "d", helper=None)
    _assert_all_daemons_started(d)
    assert not d.keys_dir.exists()


def _precreate_supervise_log(run_root: pathlib.Path) -> None:
    log_dir = run_root / "albox-debug"
    log_dir.mkdir(parents=True)
    log = log_dir / "supervise.log"
    log.write_text("")
    log.chmod(0o600)


def test_supervise_log_lines_and_cap(tmp_path: pathlib.Path) -> None:
    pattern = re.compile(r"^SUPERVISE_(START name=[a-z-]+|EXIT name=[a-z-]+ status=\d+) t_ms=\d+$")
    full = _run_debug_supervise(tmp_path / "full", marker=False, limit=2, prepare=_precreate_supervise_log)
    _assert_all_daemons_started(full)
    full_lines = (full.run_root / "albox-debug/supervise.log").read_text().splitlines()
    # six daemons, two starts each, one START and one EXIT per start
    assert len(full_lines) == 24, full_lines
    assert all(pattern.match(line) for line in full_lines), full_lines
    assert sum(" status=1 " in line for line in full_lines) == 12

    capped = _run_debug_supervise(tmp_path / "cap", marker=False, limit=2, cap=200, prepare=_precreate_supervise_log)
    _assert_all_daemons_started(capped)
    log = capped.run_root / "albox-debug/supervise.log"
    lines = log.read_text().splitlines()
    assert 0 < len(lines) < 24, lines
    # the cap lowers the count: normal lines, then exactly one marker as the last line
    assert re.fullmatch(r"DEBUG_LOG_CAP file=supervise cap=200 t_ms=\d+", lines[-1]), lines
    assert all(pattern.match(line) for line in lines[:-1]), lines
    assert sum("DEBUG_LOG_CAP" in line for line in lines) == 1, lines
    # a crossing line is never kept: the file stays within the cap plus the marker line
    assert log.stat().st_size <= 200 + len(lines[-1]) + 1, log.stat().st_size


def test_supervise_log_drops_the_crossing_line(tmp_path: pathlib.Path) -> None:
    cap = 200

    def prefill(run_root: pathlib.Path) -> None:
        _precreate_supervise_log(run_root)
        # one full-width filler line, ten bytes below the cap
        (run_root / "albox-debug/supervise.log").write_text("f" * (cap - 11) + "\n")

    result = _run_debug_supervise(tmp_path / "cross", marker=False, limit=2, cap=cap, prepare=prefill)
    _assert_all_daemons_started(result)
    log = result.run_root / "albox-debug/supervise.log"
    lines = log.read_text().splitlines()
    assert lines[0] == "f" * (cap - 11), lines
    # every SUPERVISE_ line would cross the cap: all dropped, exactly one marker
    assert len(lines) == 2, lines
    assert re.fullmatch(r"DEBUG_LOG_CAP file=supervise cap=200 t_ms=\d+", lines[1]), lines
    assert log.stat().st_size <= cap + len(lines[1]) + 1


def test_supervise_log_never_created_and_symlink_ignored(tmp_path: pathlib.Path) -> None:
    result = _run_debug_supervise(tmp_path / "none", marker=False)
    _assert_all_daemons_started(result)
    assert not (result.run_root / "albox-debug").exists()

    def symlink_log(run_root: pathlib.Path) -> None:
        log_dir = run_root / "albox-debug"
        log_dir.mkdir(parents=True)
        target = run_root.parent / "elsewhere.log"
        target.write_text("")
        (log_dir / "supervise.log").symlink_to(target)

    linked = _run_debug_supervise(tmp_path / "link", marker=False, prepare=symlink_log)
    _assert_all_daemons_started(linked)
    assert (tmp_path / "link/elsewhere.log").read_text() == ""


def test_supervise_one_body_untouched_and_date_free_additions() -> None:
    script = (RECIPE / "files/albox-supervise").read_text()
    head, tail = script.split("# Runtime directories:", 1)
    assert "supervise_one albox-ipc-broker &" in tail
    assert tail.index("supervise_one albox-ipc-broker &") < tail.index("keys_setup; then")
    assert "{ supervise_one albox-debug-keys & wait_keys_ready; supervise_one albox-compositor; wait; } &" in tail
    # every new function is defined below the runtime-directories marker and date-free
    new_functions = tail.split("supervise_one albox-ipc-broker &", 1)[0]
    for fn in ("keys_setup()", "wait_keys_ready()", "supervise_log()", "supervise_logged()"):
        assert fn in new_functions
    assert "date" not in new_functions
    assert head.count("started=$(date +%s)") == 1


def _order(root: pathlib.Path) -> list[str]:
    return (root / "order.txt").read_text().splitlines()


def test_compositor_gets_session_env_under_busybox(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    # The fake su runs the generated command string, so the env prefix is executed.
    result, root = _run_wrapper(tmp_path, limit=1)
    assert result.returncode == 0, result.stderr
    starts = [l for l in _order(root) if l.startswith("start albox-compositor ")]
    assert starts == [
        f"start albox-compositor 0 {result.run_root}/albox-xdg|seatd|/etc/albox-compositor/compositor-session.toml"
    ]
    assert (result.run_root / "albox-xdg").stat().st_mode & 0o777 == 0o700
    with capsys.disabled():
        print("SUPERVISE_COMPOSITOR_ENV PASS", flush=True)


def test_runtime_and_data_chowns_precede_their_daemons(tmp_path: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    result, root = _run_wrapper(tmp_path, limit=1)
    assert result.returncode == 0, result.stderr
    order = _order(root)
    xdg_chown = order.index(f"chown albox-sys:albox-sys {result.run_root}/albox-xdg")
    parent_chown = order.index(f"chown root:albox-sys {result.data_root}/albox")
    assert xdg_chown < next(i for i, l in enumerate(order) if l.startswith("start albox-compositor "))
    assert parent_chown < next(i for i, l in enumerate(order) if l.startswith("start albox-registry "))
    with capsys.disabled():
        print("SUPERVISE_CHOWN_ORDER PASS", flush=True)


def test_unmounted_data_root_is_untouched(tmp_path: pathlib.Path) -> None:
    result, root = _run_wrapper(tmp_path, limit=1, mounted=False)
    assert result.returncode == 0, result.stderr
    assert not any(str(result.data_root) in l for l in _order(root) if l.startswith("chown "))
    assert not (result.data_root / "albox").exists()


@pytest.mark.parametrize("umask", [0o077, 0o022])
def test_data_parent_mode_is_caller_independent(tmp_path: pathlib.Path, umask: int) -> None:
    result, _ = _run_wrapper(tmp_path, limit=1, umask=umask)
    assert result.returncode == 0, result.stderr
    assert (result.data_root / "albox").stat().st_mode & 0o777 == 0o710
    assert (result.data_root / "albox/registry").stat().st_mode & 0o777 == 0o700


def test_compositor_start_removes_only_stale_wayland_files(tmp_path: pathlib.Path) -> None:
    assert _timed_supervise(tmp_path, "albox-compositor", 0, stop_after=1,
                            stale=("albox-compositor-0", "albox-compositor-0.lock", "keep-me")) == 1
    xdg = tmp_path / "run/albox-xdg"
    assert not (xdg / "albox-compositor-0").exists()
    assert not (xdg / "albox-compositor-0.lock").exists()
    assert (xdg / "keep-me").exists()
