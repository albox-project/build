"""Executable BusyBox tests for the managed-board smoke script.

smoke_managed_z8.sh is sourced into BusyBox and run unchanged against real STUB
processes (one Python program, one role per daemon). The driver replaces only
the script's board seams: user switching, uid/gid and socket-owner reads. Every
process, signal, socket, clock read and log line is real.
"""
from pathlib import Path
import os
import re
import shutil
import signal
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[4]
SCRIPT = Path(__file__).with_name("smoke_managed_z8.sh")
SUPERVISE = ROOT / "meta-albox/recipes-core/albox-managed-init/files/albox-supervise"
RECIPE = ROOT / "meta-albox/recipes-graphics/albox-compositor/albox-compositor_0.1.0.bb"
BUSYBOX = shutil.which("busybox")
needs_busybox = pytest.mark.skipif(BUSYBOX is None, reason="busybox not installed")
PIN = "9b57675796393c2eb17c063bc7ddd5192c6eb660"
SEAMS = {"as_root", "as_sys", "as_app", "user_uid", "proc_status", "sock_stat",
         "now_ms", "wait_chord", "tty_evidence"}
ROLES = ("seatd", "spawn", "registry", "compositor", "dispatcher")

STUB = r'''import os, select, signal, socket, sys, time

MODE = os.environ.get("STUB_MODE", "")
RUN_ROOT = os.environ.get("RUN_ROOT", "")
STATE = os.environ.get("STUB_STATE", "")
FIXTURE = os.environ.get("FIXTURE_PATH", "")
HERE = os.path.abspath(__file__)
ROLE = sys.argv[1] if len(sys.argv) > 1 else ""
STOP = []


def log(line):
    print(line, flush=True)


def mark(role):
    open(f"{STATE}/{role}-{os.getpid()}.pid", "w").close()


def listen(path, mode):
    s = socket.socket(socket.AF_UNIX)
    if MODE == f"no_socket_{ROLE}":  # the role runs but never binds its socket
        s.listen(8)
        return s
    if os.path.exists(path):
        os.unlink(path)
    s.bind(path)
    os.chmod(path, mode)
    s.listen(8)
    return s


def connect(path):
    end = time.time() + 10
    while True:
        try:
            s = socket.socket(socket.AF_UNIX)
            s.connect(path)
            return s
        except OSError:
            s.close()
            if time.time() > end:
                raise
            time.sleep(0.05)


def arg(flag, default=""):
    return sys.argv[sys.argv.index(flag) + 1] if flag in sys.argv else default


def on_term(*_):
    STOP.append(1)


def serve(listener, on_conn=None, on_data=None, on_eof=None, tick=None):
    """Select loop until SIGTERM; conns maps socket -> peer state."""
    conns = {}
    while not STOP:
        ready, _, _ = select.select([listener, *conns], [], [], 0.05)
        for s in ready:
            if s is listener:
                c, _ = s.accept()
                conns[c] = on_conn(c) if on_conn else None
            else:
                data = s.recv(4096)
                if data:
                    if on_data:
                        on_data(s, conns[s], data)
                else:
                    if on_eof:
                        on_eof(s, conns[s])
                    del conns[s]
                    s.close()
        if tick:
            tick()


def role_seatd():
    s = listen(f"{RUN_ROOT}/seatd.sock", 0o660)
    serve(s)


def role_registry():
    s = listen(arg("--socket"), 0o600)
    serve(s)


def role_fixture():
    while True:
        signal.pause()


def role_spawn():
    path = arg("--socket")
    s = listen(path, 0o666 if MODE == "spawn_socket_mode" else 0o600)

    def launch(conn):
        kids = []
        for _ in range(2 if MODE == "two_fixtures" else 1):
            pid = os.fork()
            if pid == 0:
                os.execv(FIXTURE, [FIXTURE, "-I", HERE, "fixture"])
            kids.append(pid)
        return kids

    def on_data(c, kids, data):
        if b"launch" in data and not kids:
            kids.extend(launch(c))

    def on_eof(c, kids):
        if MODE == "fixture_survives":
            return
        for pid in kids:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def reap():
        try:
            while os.waitpid(-1, os.WNOHANG)[0]:
                pass
        except ChildProcessError:
            pass

    serve(s, on_conn=lambda c: [], on_data=on_data, on_eof=on_eof, tick=reap)
    if MODE != "spawn_socket_left" and os.path.exists(path):
        os.unlink(path)
    sys.exit(1 if MODE == "spawn_nonzero_exit" else 0)


def role_compositor():
    if "--version" in sys.argv:
        print(os.environ["STUB_VERSION"])
        return
    s = listen(f"{RUN_ROOT}/albox-compositor/control.sock",
               0o666 if MODE == "control_mode" else 0o600)
    if MODE != "no_mode_line":
        log("MANAGED_MODE public_socket=off epoch=1")
    if MODE == "dup_mode":
        log("MANAGED_MODE public_socket=off epoch=1")
    if MODE == "public_socket":
        listen(f"{RUN_ROOT}/wayland-0", 0o600)
    if MODE == "xdg_socket":
        listen(os.environ["XDG_RUNTIME_DIR"] + "/x.sock", 0o600)

    def on_data(c, _, data):
        for _b in data:
            log("BOARD_DRM_FLIP_COMPLETE id=5 kind=CLIENT_CONTENT")

    serve(s, on_conn=lambda c: None, on_data=on_data)


def role_dispatcher():
    if MODE == "sigterm_hang":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    d = listen(os.environ["ALBOX_DISPATCHER_SOCKET"], 0o600)
    ctl = connect(os.environ["ALBOX_COMPOSITOR_CONTROL"])
    sp = connect(os.environ["ALBOX_SPAWN_SOCKET"])
    if MODE == "early_first_buffer":
        ctl.send(b"c")
        time.sleep(0.3)
        sp.send(b"launch")
    elif MODE == "no_fixture":
        pass
    else:
        sp.send(b"launch")
        time.sleep(0.2)
        if MODE != "no_content":
            ctl.send(b"c")
    if MODE == "sigterm_hang":
        while True:
            time.sleep(1)
    serve(d)


def main():
    role = sys.argv[1]
    if "--version" not in sys.argv:
        mark(role)
    if role != "dispatcher" or MODE != "sigterm_hang":
        signal.signal(signal.SIGTERM, on_term)
    globals()["role_" + role]()


def helper(cmd, a):
    """Host-side seam bodies: real /proc and stat data with board identities."""
    if cmd == "uid":
        print(1000 if (a == "albox" and MODE == "uid_mismatch") else {"albox": 1500, "albox-sys": 1501}.get(a, ""))
        return 0
    if cmd == "stat":
        try:
            st = os.stat(a)
        except OSError:
            return 1
        base = os.path.basename(a)
        owner = {"seatd.sock": "root:seatd", "albox-spawn": "root:root"}.get(base, "albox-sys:albox-sys")
        if base == "albox-spawn" and MODE == "spawn_dir":
            owner = "albox-sys:albox-sys"
        if (base, MODE) in (("seatd.sock", "seatd_socket_group"), ("albox-compositor", "control_dir_mode"),
                            ("registry.sock", "registry_socket_owner")):
            owner = "root:root"
        print(f"{owner} {st.st_mode & 0o7777:o}")
        return 0
    try:
        text = open(f"/proc/{a}/status").read()
        argv = open(f"/proc/{a}/cmdline", "rb").read().split(b"\0")
    except OSError:
        return 1
    argv = [x.decode() for x in argv]
    role = argv[argv.index(HERE) + 1] if HERE in argv else ""
    if role == "":
        sys.stdout.write(text)
        return 0
    uid = {"seatd": 0, "spawn": 0, "fixture": 1500}.get(role, 1501)
    if role == "compositor" and MODE == "compositor_root":
        uid = 0
    if role == "fixture" and MODE == "fixture_uid":
        uid = 0
    gid = 1500 if role == "fixture" else uid
    if role == "fixture" and MODE == "fixture_gid":
        gid = 1000
    groups = "10" if (role == "fixture" and MODE == "fixture_groups") else ""
    nnp = "0" if MODE == "fixture_nnp" else "1"
    out = []
    for line in text.splitlines():
        if line.startswith("Uid:"):
            line = f"Uid:\t{uid}\t{uid}\t{uid}\t{uid}"
        elif line.startswith("Gid:"):
            line = f"Gid:\t{gid}\t{gid}\t{gid}\t{gid}"
        elif line.startswith("Groups:"):
            line = f"Groups:\t{groups}"
        elif line.startswith("NoNewPrivs:"):
            line = f"NoNewPrivs:\t{nnp}"
        out.append(line)
    print("\n".join(out))
    return 0


if sys.argv[1] in ("uid", "stat", "status"):
    sys.exit(helper(sys.argv[1], sys.argv[2]))
main()
'''

DRIVER = r'''
SMOKE_SOURCE_ONLY=1
. "$SMOKE"
as_root(){ $SEAM_EXEC "$@"; }
as_sys(){ $SEAM_EXEC sh -c "$1"; }
as_app(){ $SEAM_EXEC sh -c "$1"; }
user_uid(){ "$PYTHON" -I -S "$STUB" uid "$1"; }
proc_status(){ "$PYTHON" -I -S "$STUB" status "$1"; }
sock_stat(){ "$PYTHON" -I -S "$STUB" stat "$1"; }
trap cleanup EXIT INT TERM
eval "${DRIVER_TAIL:-run_phases}"
'''

PIDS_TAIL = r'''check_build; mkdir -p "$RUN_DIR"; : > "$DETAILS"; preflight; setup_runtime; start_stack
for n in seatd spawn registry compositor dispatcher; do eval "pid=\$${n}_PID"; echo "DAEMON $n $(tr '\000' ' ' < /proc/$pid/cmdline)"; done
exit 0'''

WRAPPER = '#!/bin/sh\nexec "{py}" -I "{stub}" {role} "$@"\n'
SHIMS = {
    "opkg": '#!/bin/sh\n[ "$STUB_MODE" = missing_pkg ] && [ "$2" = albox-dispatcher ] && exit 1\n'
            "echo 'Status: install ok installed'\n",
    "id": '#!/bin/sh\necho "${STUB_EUID:-0}"\n',
    "chown": "#!/bin/sh\nexit 0\n",
    "pidof": '#!/bin/sh\ncase "$1" in\n'
             '  seatd) [ -e "$STUB_STATE/stock_seatd" ] && { echo 98; exit 0; }; exit 1 ;;\n'
             '  albox-compositor) [ "$STUB_MODE" = running_proc ] && { echo 99; exit 0; }; exit 1 ;;\n'
             "  *) exit 1 ;;\nesac\n",
}
INIT_SEATD = ('#!/bin/sh\necho "$1" >> "$STUB_STATE/seatd-init.log"\ncase "$1" in\n'
              '  stop) [ "$STUB_MODE" = stock_seatd_stop_failed ] && exit 1; '
              '[ "$STUB_MODE" = stock_seatd_wont_stop ] || rm -f "$STUB_STATE/stock_seatd" ;;\n'
              '  start) : > "$STUB_STATE/stock_seatd" ;;\nesac\n')


def alive_pids(match):
    found = []
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            state = (d / "stat").read_text().rsplit(")", 1)[1].split()[0]
            if state != "Z" and match(d):
                found.append(int(d.name))
        except (OSError, IndexError):
            pass
    return found


def run_smoke(tmp_path, mode="", env=None, stock=False, setup=None, tail=None):
    work = tmp_path / "w"
    work.mkdir()
    run, etc, binp, fix, shims, state = (work / n for n in ("run", "etc", "bin", "fixture", "shims", "state"))
    for d in (run, etc / "albox", etc / "init.d", binp, fix, shims, state):
        d.mkdir(parents=True)
    stub = work / "stub.py"
    stub.write_text(STUB)
    py = os.path.realpath(sys.executable)
    (etc / "albox-build").write_text("build-1\n")
    (etc / "inittab").write_text("::sysinit:/bin/true\n")
    (etc / "albox/compositor-managed.toml").write_text("managed = true\n")
    # Distinct argv0 per test: the fixture is a symlink to the interpreter.
    fixture = fix / "launcher-fixture"
    fixture.symlink_to(py)
    (etc / "albox/spawn.table").write_text(f"launcher-fixture\t{fixture}\n")
    for role in ("seatd", "compositor", "dispatcher"):
        (binp / ("albox-" + role if role != "seatd" else "seatd")).write_text(
            WRAPPER.format(py=py, stub=stub, role=role))
    (binp / "albox-spawn").write_text(WRAPPER.format(py=py, stub=stub, role="spawn"))
    registry = run / "fake-registry"
    registry.write_text(WRAPPER.format(py=py, stub=stub, role="registry"))
    for name, body in SHIMS.items():
        (shims / name).write_text(body)
    (etc / "init.d/seatd").write_text(INIT_SEATD)
    for f in (*binp.iterdir(), *shims.iterdir(), registry, etc / "init.d/seatd"):
        f.chmod(0o755)
    if stock:
        (state / "stock_seatd").write_text("")
    if setup:
        setup(work)
    environ = dict(
        os.environ, SMOKE=str(SCRIPT), PYTHON=py, STUB=str(stub), STUB_MODE=mode, STUB_STATE=str(state),
        STUB_VERSION=f"albox-compositor 0.1.0 {PIN}", PATH=f"{shims}:{os.environ['PATH']}",
        RUN_ROOT=str(run), BIN_DIR=str(binp), ETC_DIR=str(etc), FIXTURE_PATH=str(fixture),
        PLANT_ROOTS=f"{work}/plant1 {work}/plant2/apps", FAKE_REGISTRY=str(registry),
        EXPECTED_BUILD="build-1", EXPECTED_COMPOSITOR_HASH=PIN,
        FIXTURE_UP_S="2", REAP_WAIT_S="1", STOP_WAIT_S="1",
    )
    if tail:
        environ["DRIVER_TAIL"] = tail
    environ.update({k: v.replace("@WORK@", str(work)) for k, v in (env or {}).items()})
    proc = subprocess.Popen([BUSYBOX, "sh", "-c", DRIVER], env=environ, text=True, start_new_session=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        out, err = proc.communicate(timeout=40)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        raise
    leaks = alive_pids(lambda d: os.path.realpath(d / "exe") == py and
                       str(fixture).encode() == (d / "cmdline").read_bytes().split(b"\0")[0])
    for pidfile in state.glob("*.pid"):
        pid = int(pidfile.stem.rsplit("-", 1)[1])
        leaks += alive_pids(lambda d, pid=pid: d.name == str(pid))
    try:
        os.killpg(proc.pid, signal.SIGKILL)  # backstop, only after the leak check
    except ProcessLookupError:
        pass
    for pid in leaks:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    assert not leaks, f"leaked processes {leaks}\n{out}{err}"
    result = subprocess.CompletedProcess(proc.args, proc.returncode, out, err)
    result.state = state
    return result


SUCCESS_MARKERS = (
    "BUILD_OK", "PACKAGES_OK", "PREFLIGHT_OK", "MANAGED_UIDS_OK", "SOCKETS_OK",
    "PUBLIC_SOCKET_OFF PASS", "SPAWN_DROP_PRIVS PASS", "FIXTURE_FIRST_BUFFER PASS",
    "CLEAN_STOP PASS", "MANAGED_SMOKE_PARTIAL", "BOARD_UID_TABLE seatd=0 spawn=0",
    "FIRST_FRAME_DELTA ms=",
)


def init_log(result):
    path = result.state / "seatd-init.log"
    return path.read_text().split() if path.exists() else []


def assert_success(result):
    out = result.stdout
    assert result.returncode == 3, out + result.stderr
    for marker in SUCCESS_MARKERS:
        assert out.count(marker) == 1, (marker, out)
    assert "SMOKE_FAIL" not in out and "MANAGED_SMOKE_OK" not in out
    assert "phases=preflight,uids,sockets,public_socket_off,fixture_up,clean_stop" in out


def assert_fails(result, message):
    assert result.returncode not in (0, 3), result.stdout + result.stderr
    fails = [l for l in result.stdout.splitlines() if l.startswith("SMOKE_FAIL")]
    parts = (message,) if isinstance(message, str) else message
    assert len(fails) == 1 and all(m in fails[0] for m in parts), result.stdout + result.stderr
    assert "MANAGED_SMOKE_PARTIAL" not in result.stdout and "MANAGED_SMOKE_OK" not in result.stdout


@needs_busybox
def test_smoke_syntax_and_pins():
    subprocess.run([BUSYBOX, "sh", "-n", str(SCRIPT)], check=True)
    script, recipe = SCRIPT.read_text(), RECIPE.read_text()
    rev = re.search(r'^SRCREV\s*=\s*"([0-9a-f]+)"', recipe, re.M)
    assert rev and f"COMPOSITOR_PIN={rev.group(1)}" in script and rev.group(1) == PIN
    expected = {
        "FAST_FAILURE_S": "10", "PROBE_S": "3", "ROOT_PROBE_S": "6",
        "CRASH_LOOP_OBSERVE_S": "8", "NO_START_OBSERVE_S": "5",
        "FIXTURE_UP_S": "35", "REASON_WAIT_S": "10", "REAP_WAIT_S": "3",
        "REAP_AFTER_KILL_S": "1", "CHORD_WAIT_S": "120", "CONFIRM_WAIT_S": "120",
        "STOP_WAIT_S": "5",
    }
    for key, value in expected.items():
        assert f"{key}=${{{key}:-{value}}}" in script
    for default in ('RUN_ROOT=${RUN_ROOT:-/run}', 'BIN_DIR=${BIN_DIR:-/usr/bin}', 'ETC_DIR=${ETC_DIR:-/etc}',
                    'FIXTURE_PATH=${FIXTURE_PATH:-/usr/apps/launcher-fixture/launcher-fixture}',
                    'PLANT_ROOTS=${PLANT_ROOTS:-"/mnt/data/apps /opt/apps"}', "SEAM_EXEC=${SEAM_EXEC:-}"):
        assert default in script
    assert "b9f5a1e" in script
    assert "MANAGED_SMOKE_OK" not in script and "check_managed_contract" not in script
    seams = subprocess.run(["rg", "-n", r"su -s|/proc/|kill -0|kill -KILL", str(SCRIPT)],
                           text=True, capture_output=True).stdout.splitlines()
    allowed = ("as_sys()", "as_app()", "proc_status()", "now_ms()", "for d in /proc/")
    assert all(any(a in line for a in allowed) for line in seams), seams
    # setup_runtime must create the runtime tree exactly as albox-supervise does.
    body = script.split("setup_runtime(){", 1)[1].split("\n}", 1)[0]
    for line in SUPERVISE.read_text().splitlines():
        if line.startswith(("mkdir -p \"$RUN_ROOT/albox\"", "chown ", "chmod ")) and "$RUN_ROOT" in line:
            assert line in body, line
    if shutil.which("shellcheck"):
        subprocess.run(["shellcheck", "-s", "sh", str(SCRIPT)], check=True)
    else:
        pytest.skip("shellcheck is not installed")


def test_driver_overrides_only_seams():
    defined = set(re.findall(r"^(\w+)\(\)\{", DRIVER, re.M))
    assert defined and defined <= SEAMS, defined - SEAMS
    script = SCRIPT.read_text()
    for name in defined:
        assert f"\n{name}(){{" in script, name
    for name in ("start_daemon", "stop_daemon", "kill_daemon", "log_offset", "lines_after", "fixture_pids",
                 "user_id", "is_alive", "signal_process", "stock_seatd", "as_root_run", "as_sys_run", "as_app_run"):
        assert f"{name}()" not in DRIVER


@needs_busybox
def test_smoke_success(tmp_path):
    result = run_smoke(tmp_path)
    assert_success(result)
    assert init_log(result) == []


@needs_busybox
def test_smoke_success_stock_seatd(tmp_path):
    result = run_smoke(tmp_path, stock=True)
    assert_success(result)
    assert init_log(result) == ["stop", "start"]


@needs_busybox
def test_early_first_buffer_success(tmp_path):
    assert_success(run_smoke(tmp_path, "early_first_buffer"))


@needs_busybox
def test_daemon_pids_are_daemons(tmp_path):
    result = run_smoke(tmp_path, tail=PIDS_TAIL)
    assert result.returncode == 0, result.stdout + result.stderr
    for role in ROLES:
        line = next(l for l in result.stdout.splitlines() if l.startswith(f"DAEMON {role} "))
        assert re.search(rf"stub\.py {role}( |$)", line), line


FAILURES = [
    ("compositor_root", "compositor_root", "uid mismatch compositor=0"),
    ("control_mode", "control_mode", "control socket owner or mode mismatch"),
    ("spawn_dir", "spawn_dir", "spawn directory owner or mode mismatch"),
    ("public_socket", "public_socket", "public compositor socket present"),
    ("dup_mode", "dup_mode", "managed mode marker missing or duplicated"),
    ("no_mode", "no_mode_line", "managed mode marker missing or duplicated"),
    ("no_fixture", "no_fixture", "fixture did not start"),
    ("two_fixtures", "two_fixtures", "fixture count is not one"),
    ("fixture_uid", "fixture_uid", "fixture uid mismatch"),
    ("fixture_groups", "fixture_groups", "fixture supplementary groups not empty"),
    ("fixture_nnp", "fixture_nnp", "fixture NoNewPrivs missing"),
    ("no_content", "no_content", "CLIENT_CONTENT flip missing"),
    ("dispatcher_sigterm_hang", "sigterm_hang", "dispatcher did not stop cleanly"),
    ("spawn_socket_left", "spawn_socket_left", "spawn socket left after stop"),
    ("spawn_nonzero_exit", "spawn_nonzero_exit", "spawn exited nonzero"),
    ("fail_with_live_fixture", "fixture_survives", "fixture remains after dispatcher stop"),
    ("socket_missing_spawn", "no_socket_spawn", ("socket missing: ", "albox-spawn/spawn.sock")),
    ("socket_missing_registry", "no_socket_registry", ("socket missing: ", "albox/registry.sock")),
    ("socket_missing_control", "no_socket_compositor", ("socket missing: ", "albox-compositor/control.sock")),
    ("socket_missing_dispatcher", "no_socket_dispatcher", ("socket missing: ", "albox/dispatcher.sock")),
    ("seatd_socket_missing", "no_socket_seatd", "seatd socket missing"),
    ("seatd_socket_group", "seatd_socket_group", "seatd socket group mismatch"),
    ("spawn_socket_mode", "spawn_socket_mode", "spawn socket owner or mode mismatch"),
    ("control_dir_mode", "control_dir_mode", "control directory owner or mode mismatch"),
    ("registry_socket_owner", "registry_socket_owner", ("socket owner mismatch: ", "albox/registry.sock")),
    ("xdg_socket", "xdg_socket", "socket present in compositor XDG directory"),
    ("fixture_gid", "fixture_gid", "fixture gid mismatch"),
]


@needs_busybox
@pytest.mark.parametrize("name,mode,message", FAILURES, ids=[f[0] for f in FAILURES])
def test_failure_rows(tmp_path, name, mode, message):
    assert_fails(run_smoke(tmp_path, mode), message)


STOCK_ROWS = [("stock_seatd_wont_stop", "stock seatd will not stop"),
              ("stock_seatd_stop_failed", "stock seatd stop failed")]


@needs_busybox
@pytest.mark.parametrize("mode,message", STOCK_ROWS, ids=[r[0] for r in STOCK_ROWS])
def test_stock_seatd_failures(tmp_path, mode, message):
    result = run_smoke(tmp_path, mode, stock=True)
    assert_fails(result, message)
    assert init_log(result) == ["stop", "start"]  # cleanup still restores it


def plant(work):
    (work / "plant1/evil").mkdir(parents=True)


def runtime_dir(work):
    (work / "run/albox").mkdir()


def supervisor(work):
    (work / "etc/inittab").write_text("::respawn:/sbin/albox-supervise\n")


def no_table_line(work):
    (work / "etc/albox/spawn.table").write_text("")


def no_dispatcher(work):
    (work / "bin/albox-dispatcher").unlink()


def no_config(work):
    (work / "etc/albox/compositor-managed.toml").unlink()


def not_executable(work):
    (work / "run/dev-registry").write_text("#!/bin/sh\n")


def readonly_ancestor(work):
    (work / "ro").mkdir()
    (work / "ro").chmod(0o555)


def readonly_run_root(work):
    (work / "run").chmod(0o555)


PREFLIGHT = [
    ("not_root", "", {"STUB_EUID": "1000"}, None, "run as root"),
    ("missing_pkg", "missing_pkg", {}, None, "package not installed: albox-dispatcher"),
    ("build_mismatch", "", {"EXPECTED_BUILD": "other"}, None, "build stamp mismatch observed="),
    ("hash_mismatch", "", {"EXPECTED_COMPOSITOR_HASH": "0" * 40}, None, "compositor hash does not match recipe pin"),
    ("uid_mismatch", "uid_mismatch", {}, None, "managed user uid mismatch"),
    ("running_proc", "running_proc", {}, None, "already running: albox-compositor"),
    ("registry_outside", "", {"FAKE_REGISTRY": "/bin/true"}, None, "FAKE_REGISTRY must be under RUN_ROOT"),
    ("supervisor_enabled", "", {}, supervisor, "managed supervisor is enabled; refuse to race init"),
    ("runtime_dir_exists", "", {}, runtime_dir, ("runtime path already exists: ", "/albox")),
    ("spawn_table_missing", "", {}, no_table_line, "spawn.table fixture entry missing"),
    ("plant_exists", "", {}, plant, ("plant path already exists: ", "/plant1/evil")),
    ("build_unset", "", {"EXPECTED_BUILD": ""}, None, "EXPECTED_BUILD is unset"),
    ("version_mismatch", "", {"STUB_VERSION": "albox-compositor 0.1.0 " + "0" * 40}, None,
     "compositor version mismatch"),
    ("missing_binary", "", {}, no_dispatcher, "missing compositor or dispatcher"),
    ("config_missing", "", {}, no_config, "managed compositor config missing"),
    ("registry_not_executable", "", {"FAKE_REGISTRY": "@WORK@/run/dev-registry"}, not_executable,
     "FAKE_REGISTRY must name an executable dev registry"),
    ("registry_under_usr", "", {"FAKE_REGISTRY": "/usr/bin/env"}, None,
     "FAKE_REGISTRY must be outside /usr and /etc"),
]
# Permission rows cannot run as root: root ignores the read-only mode.
PERMISSION = [
    ("plant_ancestor_readonly", {"PLANT_ROOTS": "@WORK@/ro/a"}, readonly_ancestor, "ro",
     ("plant ancestor is not writable: ", "/w/ro")),
    ("run_dir_uncreatable", {}, readonly_run_root, "run", "cannot create run directory"),
]


@needs_busybox
@pytest.mark.parametrize("name,mode,env,setup,message", PREFLIGHT, ids=[p[0] for p in PREFLIGHT])
def test_preflight_refusals(tmp_path, name, mode, env, setup, message):
    assert_fails(run_smoke(tmp_path, mode, env, setup=setup), message)


@needs_busybox
@pytest.mark.skipif(os.geteuid() == 0, reason="euid 0 ignores read-only modes")
@pytest.mark.parametrize("name,env,setup,locked,message", PERMISSION, ids=[p[0] for p in PERMISSION])
def test_permission_refusals(tmp_path, name, env, setup, locked, message):
    try:
        result = run_smoke(tmp_path, "", env, setup=setup)
    finally:
        (tmp_path / "w" / locked).chmod(0o755)
    assert_fails(result, message)


def refusal_fragments():
    """Literal fragments (4+ chars) of every fail message, split at shell expansions."""
    for m in re.finditer(r"""\bfail\s+('[^']*'|"[^"]*")""", SCRIPT.read_text()):
        text = m.group(1)[1:-1]
        parts = re.split(r"\$\{[^}]*\}|\$\([^)]*\)|\$\w+", text)
        yield text, [p for p in parts if len(p) >= 4]


def test_every_refusal_has_row():
    rows = [r[2] for r in FAILURES] + [p[4] for p in PREFLIGHT] + [p[4] for p in PERMISSION] + [r[1] for r in STOCK_ROWS]
    texts = ["\0".join((r,) if isinstance(r, str) else r) for r in rows]
    unmatched = [t for t, frags in refusal_fragments() if frags and not any(all(f in x for f in frags) for x in texts)]
    assert not unmatched, unmatched
