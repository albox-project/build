"""Executable BusyBox tests for the session-board smoke script.

smoke_graphics_z8.sh is sourced into BusyBox and run unchanged against real STUB
processes (one Python program, one role per daemon). The driver replaces only
the script's board seams: user switching, uid/gid and socket-owner reads. Every
process, signal, socket, clock read and log line is real.
"""
from pathlib import Path
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time

import pytest

ROOT = Path(__file__).resolve().parents[4]
RECIPE_DIR = ROOT / "meta-albox/recipes-albox/albox-launcher-fixture"
SCRIPT = Path(__file__).with_name("smoke_graphics_z8.sh")
SUPERVISE = ROOT / "meta-albox/recipes-core/albox-session-init/files/albox-supervise"
RECIPE = ROOT / "meta-albox/recipes-albox/albox-compositor/albox-compositor_0.1.0.bb"
BUSYBOX = shutil.which("busybox")
needs_busybox = pytest.mark.skipif(BUSYBOX is None, reason="busybox not installed")
PIN = "22c806a3131b6cac93948d8b08092dbcea6f1d0b"
SEAMS = {"as_root", "as_sys", "as_app", "user_uid", "proc_status", "sock_stat",
         "now_ms", "tty_evidence", "tty_active", "getty_pids", "signal_process",
         "exe_of", "fd3_target", "uinput_present", "regular_file", "file_mode",
         "launcher_pid_list", "app_pid_list"}
ROLES = ("seatd", "broker", "spawn", "registry", "compositor", "dispatcher")

STUB = r'''import os, select, signal, socket, struct, sys, time, sqlite3, fcntl, json, re, shlex

MODE = os.environ.get("STUB_MODE", "")
RUN_ROOT = os.environ.get("RUN_ROOT", "")
STATE = os.environ.get("STUB_STATE", "")
FIXTURE = os.environ.get("FIXTURE_PATH", "")
LAUNCHER_ID = "com.albox.app.launcher"
SECOND_ID = "com.albox.app.second-test"
IDS = ["com.albox.app.alpha-test", LAUNCHER_ID, SECOND_ID]
UID = int(os.environ.get("STUB_UID", "1501"))
PLANT_ROOT = os.environ.get("PLANT_ROOTS", "").split()[0] if os.environ.get("PLANT_ROOTS") else ""
# Case -> the reason code the dispatcher logs for it.
REASONS = {"corrupt": "registry_corrupt", "unknown": "unknown_key", "locked": "registry_locked",
           "not_in_catalog": "unknown_launcher_id", "bad_decl": "registry_bad_declaration",
           "type_mismatch": "registry_type_mismatch"}
HERE = os.path.abspath(__file__)
ROLE = sys.argv[1] if len(sys.argv) > 1 else ""
STOP = []


def log(line):
    print(line, flush=True)


def mark(role):
    open(f"{STATE}/{role}-{os.getpid()}.pid", "w").close()


def listen(path, mode, unlink=True):
    s = socket.socket(socket.AF_UNIX)
    if MODE == f"no_socket_{ROLE}":  # the role runs but never binds its socket
        s.listen(8)
        return s
    if unlink and os.path.exists(path):
        os.unlink(path)
    s.bind(path)
    os.chmod(path, mode)
    s.listen(8)
    return s


def arg(flag, default=""):
    return sys.argv[sys.argv.index(flag) + 1] if flag in sys.argv else default


def on_term(*_):
    STOP.append(1)


def serve(listener, on_conn=None, on_data=None, on_eof=None, tick=None):
    """Select loop until SIGTERM; conns maps socket -> peer state."""
    conns = {}
    while not STOP:
        for dead in [s for s in conns if s.fileno() < 0]:  # a callback may close a registered peer
            del conns[dead]
        ready, _, _ = select.select([listener, *conns], [], [], 0.01)
        for s in ready:
            if s is listener:
                c, _ = s.accept()
                state = on_conn(c) if on_conn else None
                conns[c] = state  # a peer on_conn refused is closed; pruned before select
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
    s = listen(f"{RUN_ROOT}/seatd.sock", 0o770)
    serve(s)


def check_registry_access(decl, db):
    """Model the image's albox-sys permissions for root-created fixtures."""
    if os.environ.get("STUB_UID") != "1501":
        return
    try:
        decl_mode = os.stat(decl).st_mode & 0o777
        if not decl_mode & 0o001:
            raise ValueError("registry_bad_declaration")
        for name in os.listdir(decl):
            file_mode = os.stat(os.path.join(decl, name)).st_mode & 0o777
            if name.endswith(".toml") and not file_mode & 0o004:
                raise ValueError("registry_bad_declaration")
        dbdir = os.path.dirname(db)
        db_mode = os.stat(dbdir).st_mode & 0o777
        if (db_mode & 0o700) != 0o700:
            raise ValueError("registry_corrupt")
        run_root = os.path.realpath(RUN_ROOT)
        parent = os.path.realpath(os.path.dirname(dbdir))
        while parent == run_root or parent.startswith(run_root + os.sep):
            mode = os.stat(parent).st_mode
            # persist-state is intentionally owned by albox-sys; the other
            # runtime parents are root-owned and must be searchable by others.
            needed = 0o100 if os.path.basename(parent) == "persist-state" else 0o001
            if not mode & needed:
                raise ValueError("registry_corrupt")
            if parent == run_root:
                break
            parent = os.path.dirname(parent)
    except OSError:
        raise ValueError("registry_corrupt")


def declarations(directory):
    result = {}
    for name in os.listdir(directory):
        if not name.endswith(".toml"):
            continue
        owner = name[:-5]
        text = open(os.path.join(directory, name)).read()
        if re.search(r"^owner\s*=", text, re.M):
            raise ValueError("registry_bad_declaration")
        for match in re.finditer(r'^\["([a-z_]+\.[a-z_]+)"\](.*?)(?=^\["|\Z)', text, re.M | re.S):
            body = match.group(2)
            typ = re.search(r'^type\s*=\s*"([^"]+)"', body, re.M)
            default = re.search(r'^default\s*=\s*(.+)$', body, re.M)
            if re.search(r"^invalid\s*=", body, re.M) or not typ or not default or not re.search(r'^read\s*=', body, re.M) or not re.search(r'^write\s*=', body, re.M):
                raise ValueError("registry_bad_declaration")
            raw = default.group(1).strip()
            val = raw.strip('"') if typ.group(1) in ("string", "enum") else int(raw)
            result[owner + "." + match.group(1)] = (typ.group(1), val)
        if not re.search(r'^\["', text, re.M):
            raise ValueError("registry_bad_declaration")
    if "system.boot.launcher_app_id" not in result:
        return result
    return result


def registry_open(db, decl):
    check_registry_access(decl, db)
    try:
        props = declarations(decl)
    except Exception:
        raise ValueError("registry_bad_declaration")
    os.makedirs(os.path.dirname(db), exist_ok=True)
    if os.path.exists(db) and os.path.getsize(db):
        with open(db, "rb") as f:
            if f.read(16) != b"SQLite format 3\x00":
                if MODE == "registry_mutates_corrupt":
                    with open(db, "wb") as broken: broken.write(b"mutated")
                raise ValueError("registry_corrupt")
    with open(db, "a+b") as f:
        try:
            fcntl.lockf(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.lockf(f.fileno(), fcntl.LOCK_UN)
        except OSError:
            raise ValueError("registry_locked")
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE IF NOT EXISTS prefs (key TEXT PRIMARY KEY, value TEXT, type TEXT)")
    for key, (typ, value) in props.items():
        prior = conn.execute("SELECT type FROM prefs WHERE key=?", (key,)).fetchone()
        if prior and prior[0] != typ:
            conn.close(); raise ValueError("registry_type_mismatch")
        conn.execute("INSERT OR IGNORE INTO prefs VALUES (?, ?, ?)", (key, json.dumps(value), typ))
    conn.commit(); conn.close()
    os.chmod(db, 0o600); os.chmod(os.path.dirname(db), 0o700)


def role_broker():
    path = arg("--socket")
    counter = os.path.join(STATE, "broker-start-count")
    count = int(open(counter).read()) if os.path.exists(counter) else 0
    open(counter, "w").write(str(count + 1))
    s = listen(path, 0o600 if MODE == "broker_socket_mode" else 0o666)
    # The broker tracks one registry connection; requests from dispatcher/CLI route through it.
    peers = {}; registry = [None]

    def reply(conn, payload):
        try: conn.sendall(payload); return True
        except OSError:
            if registry[0] is conn: registry[0] = None
            peers.pop(conn, None)
            conn.close()
            return False

    while not STOP:
        ready, _, _ = select.select([s, *peers], [], [], 0.02)
        for conn in ready:
            if conn is s:
                c, _ = s.accept(); peers[c] = b""; continue
            if conn not in peers: continue
            try: data = conn.recv(4096)
            except OSError: data = b""
            if not data:
                if registry[0] is conn: registry[0] = None
                peers.pop(conn, None); conn.close(); continue
            peers[conn] += data
            while b"\n" in peers[conn]:
                line, peers[conn] = peers[conn].split(b"\n", 1)
                msg = line.decode().split(" ", 2)
                if msg[0] == "register":
                    previous = registry[0]
                    if previous is not None and previous is not conn:
                        peers.pop(previous, None)
                        try: previous.close()
                        except OSError: pass
                    registry[0] = conn
                    if not reply(conn, b"ready\n"): break
                elif msg[0] in ("get", "set", "list") and registry[0] is not None:
                    request = {
                        "get": "get " + msg[1] + " " + (msg[2] if len(msg) > 2 else ""),
                        "set": "set " + msg[1] + " " + (msg[2] if len(msg) > 2 else ""),
                        "list": "list",
                    }[msg[0]]
                    try:
                        registry[0].sendall((request + "\n").encode())
                        response = registry[0].recv(4096)
                    except OSError:
                        registry[0] = None
                        response = b"err registry_unavailable\n"
                    if not reply(conn, response): break
                elif not reply(conn, b"err registry_unavailable\n"): break
    for conn in peers: conn.close()
    s.close()


def registry_query(sock, cmd):
    c = socket.socket(socket.AF_UNIX); c.settimeout(1); c.connect(sock)
    c.sendall((cmd + " " + str(int(os.environ.get("STUB_UID", "0"))) + "\n").encode()); data = c.recv(4096).decode().strip(); c.close()
    return data


def role_regctl():
    sock = arg("--bus")
    args = [a for a in sys.argv[2:] if a not in ("--json", "--bus", sock)]
    json_mode = "--json" in sys.argv
    if MODE == "registry_get_without_service" and args[:2] == ["get", "system.boot.launcher_app_id"]:
        print("OK system.boot.launcher_app_id = com.albox.app.launcher"); return
    if MODE == "registry_set_failed" and args[0] == "set": sys.exit(1)
    if MODE == "registry_get_failed" and args[:2] == ["get", "system.boot.launcher_app_id"]: sys.exit(1)
    try:
        response = registry_query(sock, " ".join(args))
    except OSError:
        print('{"code":"bus_unreachable","reason":"unreachable"}' if json_mode else "FAILED bus_unreachable: unreachable")
        sys.exit(1 if MODE == "unreachable_wrong_rc" else 3)
    if response.startswith("err "):
        code = response.split()[1]
        print(json.dumps({"code":code,"reason":"denied"}) if json_mode else f"FAILED {code}: denied")
        sys.exit(3 if code == "registry_unavailable" else 1)
    if args[0] == "list":
        rows = json.loads(response[3:])
        if MODE == "list_corrupt": rows = []
        print(json.dumps({"keys":rows}, separators=(",", ":")) if json_mode else "\n".join(f"OK {row['key']} = {row['value']}" for row in rows))
        return
    value = json.loads(response.split(" ", 1)[1])
    if MODE == "registry_value_missing": value = "wrong"
    if MODE == "persist_lost" and args[:2] == ["get", "compositor.example.abc"]:
        starts = os.path.join(STATE, "registry-start-count")
        if os.path.exists(starts) and int(open(starts).read()) >= 2: value = "abc"
    if MODE == "json_corrupt" and json_mode: value = "wrong"
    print(json.dumps({"key":args[1],"value":value}, separators=(",", ":")) if json_mode else f"OK {args[1]} = {value}")


def role_registry():
    decl, db, sock = arg("--decl-dir"), arg("--db"), arg("--bus")
    error = None
    try: registry_open(db, decl)
    except (ValueError, sqlite3.Error) as e:
        error = str(e)
        if not isinstance(e, ValueError):
            error = "registry_locked" if "locked" in str(e).lower() else "registry_corrupt"
        log(f"registry startup degraded: {error}")
    if MODE == "no_socket_registry": return
    if MODE in ("registry_never_register", "persist_lost"):
        counter = os.path.join(STATE, "registry-start-count")
        count = int(open(counter).read()) if os.path.exists(counter) else 0
        open(counter, "w").write(str(count + 1))
        if MODE == "registry_never_register" and count >= 1:
            while not STOP: time.sleep(0.05)
            return
    while True:
        try: c = connect_to(sock, 2); break
        except OSError:
            if STOP: sys.exit(1)
    c.sendall(b"register\n"); c.recv(64)
    log("registry registered")
    while not STOP:
        try: ready, _, _ = select.select([c], [], [], 0.1)
        except OSError: sys.exit(1)
        if not ready: continue
        try: data = c.recv(4096)
        except OSError: data = b""
        if not data: sys.exit(0 if MODE == "broker_client_zero" else 1)
        cmd = data.decode().split()
        if error: reply = f"err {error}\n"
        elif cmd[0] == "list":
            conn = sqlite3.connect(db)
            rows = [{"key":k,"value":json.loads(v)} for k,v in conn.execute("SELECT key,value FROM prefs ORDER BY key")]
            conn.close(); reply = "ok " + json.dumps(rows) + "\n"
        else:
            key = cmd[1]; conn = sqlite3.connect(db)
            row = conn.execute("SELECT value,type FROM prefs WHERE key=?", (key,)).fetchone()
            if row is None: reply = "err unknown_key\n"
            elif cmd[0] == "get" and UID != 0 and key == "system.boot.launcher_app_id" and (len(cmd) < 3 or cmd[2] not in ("0", "dispatcher")) and MODE != "bad_acl":
                reply = "err permission_denied\n"
            elif cmd[0] == "set":
                conn.execute("UPDATE prefs SET value=? WHERE key=?", (json.dumps(cmd[2]), key)); conn.commit()
                reply = "ok " + json.dumps(cmd[2]) + "\n"
            else: reply = "ok " + row[0] + "\n"
            conn.close()
        c.sendall(reply.encode())
    c.close()
    if MODE == "registry_broker_die":
        for pf in os.listdir(STATE):
            if pf.startswith("broker-") and pf.endswith(".pid"):
                os.kill(int(pf.split("-")[-1][:-4]), signal.SIGKILL)
    sys.exit(0)

def role_launcher():
    log("LAUNCHER_RENDERER_REQUEST gl-first")
    spawn_path = arg("--spawn")
    spawn_conn = None
    pending = b""

    def select_tile():
        if MODE == "no_tile_selection":
            return
        log(f"LAUNCHER_TILE_SELECTED id={SECOND_ID}")

    def dispatch():
        nonlocal spawn_conn
        if MODE == "no_dispatch_request":
            return
        log(f"LAUNCHER_DISPATCH_REQUEST op=launch id={SECOND_ID}")
        if MODE not in ("no_present", "focus_only_on_activate"):
            open(os.path.join(STATE, "present-second"), "w").close()
        if spawn_path and spawn_conn is None:
            spawn_conn = socket.socket(socket.AF_UNIX)
            spawn_conn.connect(spawn_path)
            spawn_conn.sendall(f"launch {SECOND_ID}\n".encode())
            if MODE != "no_launch_ack":
                with open(os.path.join(STATE, "probe-ops"), "a") as stream:
                    stream.write(f"DISPATCHER_REQUEST from={LAUNCHER_ID} op=launch id={SECOND_ID} result=ok\n")

    while not STOP:
        try:
            ready, _, _ = select.select([3], [], [], 0.05)
        except OSError:
            break
        if 3 in ready:
            data = os.read(3, 64)
            if not data:
                break
            pending += data
            order = (dispatch, select_tile) if MODE == "reversed_order" else (select_tile, dispatch)
            for marker, action in ((b"R", order[0]), (b"E", order[1])):
                if marker in pending:
                    pending = pending.replace(marker, b"", 1)
                    action()
    while not STOP:
        time.sleep(0.05)


def role_fixture():
    while True:
        signal.pause()


role_linger = role_fixture


def role_second():
    role_fixture()


def role_alpha():
    role_fixture()


def role_probe():
    op = sys.argv[2] if len(sys.argv) > 2 else ""
    app_id = sys.argv[3] if len(sys.argv) > 3 else ""
    if op == "list":
        if MODE == "wrong_list":
            order = ["com.albox.app.alpha-test", LAUNCHER_ID]
        elif MODE == "extra_list_id":
            order = IDS + ["com.albox.app.extra-test"]
        elif MODE == "dup_list_id":
            order = IDS + [SECOND_ID]
        elif MODE == "permuted_list":
            order = [SECOND_ID, LAUNCHER_ID, "com.albox.app.alpha-test"]
        else:
            order = IDS
        print(json.dumps({"apps": [{"id": item, "name": item, "icon": "icon.svg"} for item in order]}, separators=(",", ":")))
    elif op == "snapshot":
        running = [LAUNCHER_ID]
        if not os.path.exists(os.path.join(STATE, "second-stopped")):
            running.append(SECOND_ID)
        print(json.dumps({"running": running}, separators=(",", ":")))
    elif op in ("stop", "activate"):
        if MODE == "activate_hang" and op == "activate":
            with open(os.path.join(STATE, f"activate-hang-{os.getpid()}.pid"), "w") as stream:
                stream.write(f"{os.getpid()}\n")
            time.sleep(30)
            sys.exit(2)
        if MODE == "stop_hang" and op == "stop":
            with open(os.path.join(STATE, f"stop-hang-{os.getpid()}.pid"), "w") as stream:
                stream.write(f"{os.getpid()}\n")
            time.sleep(30)
            sys.exit(2)
        if op == "activate" and MODE == "activate_always_unavailable":
            sys.stderr.write(
                '{"version":{"major":1,"minor":1},"id":2,"kind":"error","op":"activate",'
                '"payload":{"code":"refused","message":"app_unavailable"},"fd":false,'
                '"from":"com.albox.system.dispatcher"}\n'
            )
            sys.exit(2)
        if op == "activate" and MODE == "activate_transient":
            flag = os.path.join(STATE, "activate-retried")
            if not os.path.exists(flag):
                open(flag, "w").close()
                sys.stderr.write(
                    '{"version":{"major":1,"minor":1},"id":2,"kind":"error","op":"activate",'
                    '"payload":{"code":"refused","message":"app_unavailable"},"fd":false,'
                    '"from":"com.albox.system.dispatcher"}\n'
                )
                sys.exit(2)
        if MODE == "probe_refused" or (MODE == "probe_stop_refused" and op == "stop"):
            sys.stderr.write('{"kind":"error","payload":{"code":"refused"}}\n')
            sys.exit(1)
        if op == "activate" and MODE == "focus_only_on_activate":
            open(os.path.join(STATE, "present-second"), "w").close()
        if op == "stop" and MODE != "stop_no_effect":
            open(os.path.join(STATE, "stop-second"), "w").close()
            open(os.path.join(STATE, "second-stopped"), "w").close()
        if not (MODE == "stop_no_ack" and op == "stop"):
            with open(os.path.join(STATE, "probe-ops"), "a") as stream:
                stream.write(f"DISPATCHER_REQUEST from=root op={op} id={app_id} result=ok\n")
        print(json.dumps({"kind": "reply", "payload": {"id": app_id}}, separators=(",", ":")))
    else:
        sys.exit(2)


def role_spawn():
    path = arg("--socket")
    client_uid = int(arg("--client-uid", "0"))
    s = listen(path, 0o666 if MODE == "spawn_socket_mode" else 0o600)
    py = sys.executable
    wrapper = os.environ.get("WRAPPER_PATH", "")
    log_path = os.environ.get("LAUNCHER_LOG", "")
    alpha = os.environ.get("ALPHA_PATH", "")
    second = os.environ.get("SECOND_PATH", "")
    peers = {}
    sent = set()
    lid_of = {}

    def launch(lid):
        if lid == LAUNCHER_ID and client_uid == 1500:
            return []  # launch.rs:123 refuses a client uid equal to the target uid
        argv = []
        if lid == LAUNCHER_ID:
            argv = [FIXTURE, "-I", HERE, "fixture"] if os.environ.get("SPAWN_TEST_FIXTURE") else [wrapper, log_path]
        elif lid == "com.albox.app.alpha-test":
            argv = [alpha, "-I", HERE, "alpha"]
        elif lid == SECOND_ID:
            argv = [second, "-I", HERE, "second"]
        if lid == "evil":
            run = f"{PLANT_ROOT}/evil/run"
            argv = {"plant_launched": [py, "-I", HERE, "linger", run], "plant_witness": [run]}.get(MODE)
        if not argv or (MODE == "no_second_start" and lid == SECOND_ID):
            log(f"SPAWN_REFUSED lid={lid}")
            return []
        log(f"SPAWN_LAUNCH lid={lid}")
        kids = []
        for _ in range(2 if MODE == "two_fixtures" and lid == LAUNCHER_ID else 1):
            wayland = None
            if lid == LAUNCHER_ID and not os.environ.get("SPAWN_TEST_FIXTURE"):
                wayland = socket.socketpair()
                os.set_inheritable(wayland[1].fileno(), True)
            pid = os.fork()
            if pid == 0:
                try:
                    if wayland is not None:
                        os.close(wayland[0].fileno())
                        os.dup2(wayland[1].fileno(), 3)
                        if wayland[1].fileno() != 3:
                            os.close(wayland[1].fileno())
                    child_env = dict(os.environ, STUB_UID="1501")
                    os.execve(argv[0] if lid != "evil" or MODE == "plant_witness" else py, argv, child_env)
                except BaseException as error:
                    log(f"SPAWN_EXEC_FAILED lid={lid} error={error}")
                finally:
                    os._exit(1)
            if wayland is not None:
                peers[pid] = wayland[0]
                os.close(wayland[1].fileno())
            kids.append(pid)
            lid_of[pid] = lid
        return kids

    def kill_kids(kids):
        for pid in kids:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            peer = peers.pop(pid, None)
            if peer is not None:
                peer.close()
            lid_of.pop(pid, None)
        kids.clear()

    def on_data(c, kids, data):
        for line in data.decode().splitlines():
            cmd = line.split()
            if cmd[:1] == ["launch"]:
                kids.extend(launch(cmd[1]))
            elif cmd[:1] == ["stop_all"] and MODE not in ("fixture_survives", "compositor_fixture_survives"):
                kill_kids(kids)

    def on_eof(c, kids):
        forget(c, kids)
        if MODE in ("fixture_survives", "no_kill_on_disconnect", "compositor_fixture_survives"):
            return
        if MODE == "broker_fixture_survives":
            counter = os.path.join(STATE, "spawn-eof-count")
            n = int(open(counter).read()) if os.path.exists(counter) else 0
            open(counter, "w").write(str(n+1))
            if n >= 1: return
        kill_kids(kids)
        if MODE == "spawn_exit_on_disconnect":
            sys.exit(0)

    def reap():
        if MODE != "spawn_no_reap":
            try:
                while True:
                    pid, _ = os.waitpid(-1, os.WNOHANG)
                    if not pid:
                        break
                    peer = peers.pop(pid, None)
                    if peer is not None:
                        peer.close()
                    lid_of.pop(pid, None)
                    for c, kids in list(serve_conns.items()):
                        if pid in kids:
                            kids.remove(pid)
                            try:
                                c.sendall(f"exited {pid}\n".encode())
                            except (BrokenPipeError, ConnectionResetError):
                                pass  # the peer closed first; EBADF must surface
                            break
            except ChildProcessError:
                pass
        for name, byte in (("input-right", b"R"), ("input-enter", b"E")):
            markers = [os.path.join(STATE, name), os.path.join(os.environ.get("RUN_DIR", ""), name)]
            if any(os.path.exists(path) for path in markers) and name not in sent:
                sent.add(name)
                log(f"SPAWN_INPUT name={name} peers={len(peers)}")
                for peer in peers.values():
                    try:
                        peer.sendall(byte)
                    except OSError:
                        pass
        stop_marker = os.path.join(STATE, "stop-second")
        if os.path.exists(stop_marker) and "stop-second" not in sent:
            sent.add("stop-second")
            for c, kids in list(serve_conns.items()):
                for pid in [p for p in kids if lid_of.get(p) == SECOND_ID]:
                    kids.remove(pid)
                    kill_kids([pid])

    serve_conns = {}
    def remember(c):
        # daemon.rs:77: only the configured client uid is served; uid 0 never matches.
        if client_uid == 0 or peer_uid(c) != client_uid:
            c.close()
            return None
        kids = []
        serve_conns[c] = kids
        return kids
    def forget(c, kids):
        serve_conns.pop(c, None)

    serve(s, on_conn=remember, on_data=on_data, on_eof=on_eof, tick=reap)
    if MODE != "spawn_socket_left" and os.path.exists(path):
        os.unlink(path)
    sys.exit(1 if MODE == "spawn_nonzero_exit" else 0)


def peer_uid(c):
    pid = struct.unpack("3i", c.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))[0]
    try:
        for item in open(f"/proc/{pid}/environ", "rb").read().split(b"\0"):
            if item.startswith(b"STUB_UID="):
                return int(item[9:])
    except OSError:
        pass
    return -1


def flip(kind):
    log(f"BOARD_DRM_FLIP_COMPLETE id=5 kind={kind}")


def role_compositor():
    if "--version" in sys.argv:
        print(os.environ["STUB_VERSION"])
        return
    s = listen(f"{RUN_ROOT}/albox-compositor/control.sock",
               0o666 if MODE == "control_mode" else 0o600)
    if MODE != "no_mode_line":
        log("MANAGED_MODE public_socket=off epoch=1")
    if MODE == "no_content_after_restart":
        counter = os.path.join(STATE, "compositor-start-count")
        count = int(open(counter).read()) if os.path.exists(counter) else 0
        open(counter, "w").write(str(count+1))
    if MODE == "dup_mode":
        log("MANAGED_MODE public_socket=off epoch=1")
    if MODE == "public_socket":
        listen(f"{RUN_ROOT}/wayland-0", 0o600)
    if MODE == "xdg_socket":
        listen(os.environ["XDG_RUNTIME_DIR"] + "/x.sock", 0o600)
    sess, error, buf = None, None, b""
    presented = False
    uinput_right = False
    uinput_enter = False
    # Snapshot uinput device discovery once at compositor startup (models libinput udev_assign_seat).
    if os.path.exists(os.path.join(STATE, "uinput-ready")) and MODE != "uinput_no_device_added":
        if MODE == "uinput_wrong_event":
            log('BOARD_INPUT_DEVICE_ADDED name="albox-smoke-keys" sysname=event10 keyboard=true')
        elif MODE == "uinput_malformed_device_line":
            log('prefix BOARD_INPUT_DEVICE_ADDED name="albox-smoke-keys" sysname=event9 keyboard=true suffix')
        else:
            log('BOARD_INPUT_DEVICE_ADDED name="albox-smoke-keys" sysname=event9 keyboard=true')
    while not STOP:
        # The real compositor accepts a connection only while it has no session.
        ready, _, _ = select.select([sess or s], [], [], 0.05)
        if not uinput_right and os.path.exists(os.path.join(STATE, "input-right")):
            uinput_right = True
            if MODE != "uinput_no_comp_key":
                log("BOARD_INPUT_KEY xkb=114 evdev=106 state=Pressed active=true focused=true routed=true")
        if not uinput_enter and os.path.exists(os.path.join(STATE, "input-enter")):
            uinput_enter = True
            if MODE not in ("uinput_no_comp_key", "uinput_no_comp_enter"):
                log("BOARD_INPUT_KEY xkb=36 evdev=28 state=Pressed active=true focused=true routed=true")
        if not presented and os.path.exists(os.path.join(STATE, "present-second")):
            presented = True
            if MODE != "no_present":
                log(f"CONTROL_APP_FOCUS label={SECOND_ID}")
                log(f"CONTROL_APP_PRESENTED label={SECOND_ID}")
        trigger = f"{STATE}/chord_trigger"
        if os.path.exists(trigger):
            stop = f"{RUN_ROOT}/albox/stop"
            open(stop, "w").close()
            if MODE != "no_stop_flag_log": log(f"RECOVERY_STOP_FLAG_WRITTEN path={stop}")
            if MODE == "stop_flag_duplicated": log(f"RECOVERY_STOP_FLAG_WRITTEN path={stop}")
            if MODE != "no_shutdown_log": log("BOARD_SHUTDOWN signal=chord")
            if MODE != "no_teardown_log": log("BOARD_DRM_TEARDOWN connector=HDMI-A-1")
            if MODE != "compositor_no_exit_on_chord":
                sys.exit(1 if MODE == "compositor_nonzero_exit" else 0)
        for r in ready:
            if r is s:
                c, _ = s.accept()
                if peer_uid(c) == 1501 or MODE == "root_accepted":
                    sess, buf = c, b""
                    c.sendall(b"ready\n")
                else:
                    c.close()  # a foreign peer is dropped with no event
                continue
            data = r.recv(4096)
            if not data:
                # Worst case for a teardown: the session's end repaints. The real compositor flips
                # only when reset changes elements (drm.rs:419). The error state outlives the session.
                flip("ERROR_SCREEN" if error else "CLIENT_CONTENT")
                r.close()
                sess = None
                continue
            buf += data
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                cmd, _, arg_ = line.decode().partition(" ")
                if cmd == "error" and arg_ != error:
                    error = arg_
                    flip("ERROR_SCREEN")
                elif cmd == "clear" and MODE != "error_not_cleared":
                    error = None
                    flip("CLEAR_ONLY")
                elif cmd == "quit":
                    STOP.append(1)
                elif cmd == "content":
                    flip("ERROR_SCREEN" if error else "CLIENT_CONTENT")

    if MODE != "no_shutdown_log": log("BOARD_SHUTDOWN signal=term")
    if MODE != "no_teardown_log": log("BOARD_DRM_TEARDOWN connector=HDMI-A-1")


def control_connect():
    """Connect to the compositor and wait for `ready`; a rejection before ready reconnects silently."""
    path = os.environ["ALBOX_COMPOSITOR_CONTROL"]
    while not STOP:
        if UID not in (0, 1501) and MODE != "foreign_allowed" and not os.stat(os.path.dirname(path)).st_mode & 1:
            log("dispatcher control connect failed: Permission denied (os error 13)")
            time.sleep(0.05)
            continue
        c = socket.socket(socket.AF_UNIX)
        try:
            c.connect(path)
            while not STOP:
                if select.select([c], [], [], 0.1)[0]:
                    if c.recv(64).startswith(b"ready"):
                        return c
                    break
        except OSError:
            time.sleep(0.05)
        c.close()
    sys.exit(0)


def registry_id():
    end = time.time() + int(os.environ.get("ALBOX_REGISTRY_BUDGET_MS", "3000")) / 1000
    code = "registry_unavailable"
    while True:
        try:
            r = socket.socket(socket.AF_UNIX)
            r.settimeout(1)
            r.connect(os.environ["ALBOX_BUS"])
            r.sendall(b"get system.boot.launcher_app_id dispatcher\n")
            word = r.recv(256).decode().strip().split(" ", 1)
            if word[0] == "ok":
                return json.loads(word[1]), None
            code = word[1]
        except (OSError, IndexError):
            code = "registry_unavailable"
        if time.time() >= end or STOP:
            return None, code
        time.sleep(0.05)


def role_dispatcher():
    if MODE == "sigterm_hang":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    if MODE == "root_probe_exited" and UID == 0:
        sys.exit(1)
    if MODE == "foreign_no_denial_log" and UID == 1500:
        sys.exit(1)
    if UID not in (1501,) and not (MODE == "foreign_allowed" and UID == 1500) and not (MODE == "root_accepted" and UID == 0):
        log("DISPATCHER_BUS_UNAVAILABLE identity_refused")
        sys.exit(1)
    try:
        d, _keep = socket.socketpair()  # dispatcher communicates via the broker, not a listener
    except OSError as e:
        log(f"dispatcher broker connect failed: {e}")
        d, _keep = socket.socketpair()
    ctl = control_connect()
    bus = connect_to(os.environ["ALBOX_BUS"], 0.5)
    sp = None
    try:
        sp = connect_to(os.environ["ALBOX_SPAWN_SOCKET"], 0.5)
    except OSError:
        pass
    if MODE == "early_first_buffer":
        ctl.sendall(b"content\n")
        time.sleep(0.3)
    reason = lid = None
    if sp is None:
        reason = "stop_all_failed"
    else:
        sp.sendall(b"stop_all\n")
        lid, reason = registry_id()
        if MODE == "registry_broker_die" and reason == "registry_unavailable":
            for pf in os.listdir(STATE):
                if pf.startswith("broker-") and pf.endswith(".pid"):
                    os.kill(int(pf.split("-")[-1][:-4]), signal.SIGKILL)
        if lid == "evil" and MODE == "manifest_wrong_reason":
            reason = "registry_corrupt"
        elif lid and lid not in ("com.albox.app.launcher",) + (("evil",) if MODE in ("plant_launched", "plant_witness") else ()):
            reason = "unknown_launcher_id"
    if reason:
        for case, code in REASONS.items():
            if MODE == f"wrong_reason_{case}" and reason == code:
                reason = "wrong_code"
        log(f"DISPATCHER_LAUNCHER_FAILED reason={reason}")
        if MODE == "second_wrong_reason":
            log("DISPATCHER_LAUNCHER_FAILED reason=other")
        if MODE not in ("no_error", "no_error_registry_down") and not (MODE == "no_error_unknown" and reason == "unknown_key") \
                and not (MODE == "no_error_bad_decl" and reason == "registry_bad_declaration") \
                and not (MODE == "no_error_type_mismatch" and reason == "registry_type_mismatch"):
            ctl.sendall(f"error {reason}\n".encode())
        if MODE == "plant_extra_file" and lid == "evil":
            open(f"{PLANT_ROOT}/other", "w").close()
        if MODE in ("fixture_no_fallback", "registry_fixture_fallback") and sp:
            sp.sendall(b"launch com.albox.app.launcher\n")
    elif MODE != "no_fixture":
        sp.sendall(f"launch {lid}\n".encode())
        time.sleep(0.2)
        ctl.sendall(b"clear\n")
        if MODE != "no_content" and not (MODE == "no_content_after_broker" and int(open(os.path.join(STATE,"broker-start-count")).read()) >= 2) and not (MODE == "no_content_after_restart" and int(open(os.path.join(STATE,"compositor-start-count")).read()) >= 2):
            ctl.sendall(b"content\n")
    if MODE == "stale_error_screen": ctl.sendall(b"error stale-pre-k6\n")
    if MODE == "sigterm_hang":
        while True:
            time.sleep(1)
    scale = float(os.environ.get("STUB_TIME_SCALE", "1"))
    fast_s = float(os.environ.get("FAST_FAILURE_S", "10"))
    launched_at = time.monotonic()
    step, fast_fails, relaunch_at, crashed, sp_buf, die_at = 0, [], None, False, b"", None
    conns = {}
    probe_ops, probe_seen = os.path.join(STATE, "probe-ops"), 0
    while not STOP:
        if os.path.exists(probe_ops):
            lines = open(probe_ops).read().splitlines()
            for line in lines[probe_seen:]:
                log(line)
            probe_seen = len(lines)
        readers = [d, bus, ctl, *conns]
        if sp is not None:
            readers.append(sp)
        ready, _, _ = select.select(readers, [], [], 0.01)
        for r in ready:
            if r is bus:
                if not bus.recv(64):
                    if MODE == "broker_client_hang":
                        while not STOP: time.sleep(0.05)
                    if MODE == "broker_compositor_exit": ctl.sendall(b"quit\n")
                    sys.exit(0 if MODE == "broker_client_zero" else 1)
            elif r is ctl:
                if not ctl.recv(64):
                    if MODE == "other_service_die":
                        for pf in os.listdir(STATE):
                            if pf.startswith("broker-") and pf.endswith(".pid"):
                                os.kill(int(pf.split("-")[-1][:-4]), signal.SIGKILL)
                    if sp is not None and MODE != "compositor_fixture_survives": sp.sendall(b"stop_all\n")
                    sys.exit(1)
            elif r is d:
                c, _ = d.accept(); conns[c] = None
            elif r is sp:
                data = sp.recv(4096)
                if not data:
                    sp.close(); sp = None
                else:
                    sp_buf += data
                    while b"\n" in sp_buf:
                        line, sp_buf = sp_buf.split(b"\n", 1)
                        if line.startswith(b"exited ") and not crashed and relaunch_at is None:
                            now = time.monotonic()
                            lived = (now - launched_at) * scale
                            if lived < fast_s:
                                fast_fails = [t for t in fast_fails if (now-t)*scale <= 60]
                                fast_fails.append(now)
                                if len(fast_fails) >= 3:
                                    crashed = True
                                    if MODE not in ("no_crash_loop_error", "stale_error_screen"): ctl.sendall(b"error launcher-crash-loop\n")
                                    if MODE == "restart_during_crash_loop": relaunch_at = now + 0.1 / scale
                            else:
                                fast_fails = []
                            if MODE == "no_restart_backoff":
                                crashed = True
                            if not crashed:
                                delay = [0.25, 1.0, 5.0][min(step, 2)]
                                if MODE == "backoff_too_fast": delay = 0.05
                                if MODE == "backoff_too_slow": delay = 2.0
                                if lived < fast_s: step += 1
                                relaunch_at = now + delay / scale
            else:
                data = r.recv(4096)
                if not data:
                    conns.pop(r, None); r.close()
        if relaunch_at is not None and time.monotonic() >= relaunch_at and sp is not None and not STOP:
            relaunch_at = None; launched_at = time.monotonic()
            sp.sendall(f"launch {lid}\n".encode())
            if MODE == "die_after_slow_failure" and step >= 2: die_at = launched_at + 0.2
        if die_at is not None and time.monotonic() >= die_at and sp is not None:
            die_at = None; crashed = True
            sp.sendall(b"stop_all\n")
    if sp:
        try: sp.sendall(b"stop_all\n")
        except OSError: pass


def connect_to(path, secs):
    end = time.time() + secs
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


def main():
    role = sys.argv[1]
    if "--version" not in sys.argv:
        mark(role)
    if role != "dispatcher" or MODE != "sigterm_hang":
        signal.signal(signal.SIGTERM, on_term)
    if role == "dispatcher": os.environ["ALBOX_BUS"] = arg("--bus")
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
        owner = {"seatd.sock": "root:seatd", "albox-spawn": "root:root", "spawn.sock": "albox-sys:root"}.get(base, "albox-sys:albox-sys")
        if base == "registry.db": owner = "albox-sys:albox-sys"
        if base == "launcher.log": owner = "albox:albox"
        mode = st.st_mode & 0o7777
        if (base, MODE) == ("db", "registry_db_dir_mode"): mode = 0o755
        if base == "launcher.log" and MODE == "launcher_log_mode": mode = 0o644
        if base == "registry.db" and MODE == "registry_db_file_mode": mode = 0o644
        if base == "registry.db" and MODE == "registry_ownership_changed":
            counter = os.path.join(STATE, "registry-db-stat-count")
            count = int(open(counter).read()) if os.path.exists(counter) else 0
            count += 1; open(counter, "w").write(str(count))
            if count > 1: mode = 0o644
        if base == "albox-spawn" and MODE == "spawn_dir":
            owner = "albox-sys:albox-sys"
        if (base, MODE) in (("seatd.sock", "seatd_socket_group"), ("albox-compositor", "control_dir_mode"),
                            ("ipc-broker.sock", "broker_socket_owner"), ("registry.db", "registry_db_owner")):
            owner = "root:root"
        print(f"{owner} {mode:o}")
        return 0
    try:
        text = open(f"/proc/{a}/status").read()
        argv = open(f"/proc/{a}/cmdline", "rb").read().split(b"\0")
    except OSError:
        return 1
    argv = [x.decode() for x in argv]
    role = seam_role(argv)
    if role == "":
        sys.stdout.write(text)
        return 0
    uid = {"seatd": 0, "spawn": 0, "fixture": 1500, "launcher": 1500, "second": 1500,
           "alpha": 1500, "regctl": int(os.environ.get("STUB_UID", "0"))}.get(role, 1501)
    if role == "compositor" and MODE == "compositor_root":
        uid = 0
    if role in ("fixture", "launcher") and MODE == "fixture_uid":
        uid = 0
    gid = 1500 if role in ("fixture", "launcher", "second", "alpha") else uid
    if role in ("fixture", "launcher") and MODE == "fixture_gid":
        gid = 1000
    groups = "10" if MODE == "fixture_groups" and role in ("fixture", "launcher") else ""
    nnp = "0" if MODE == "fixture_nnp" and role in ("fixture", "launcher") else "1"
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


ROLE_PATHS = {"launcher": "FAKE_LAUNCHER_PATH", "second": "FAKE_SECOND_PATH", "alpha": "FAKE_ALPHA_PATH"}


def seam_role(argv):
    for role, key in ROLE_PATHS.items():
        if os.environ.get(key) and os.environ[key] in argv:
            return role
    if HERE in argv:
        return argv[argv.index(HERE) + 1]
    return ""


def seam_pids(kind):
    wanted = {"launcher": "launcher", "second": "second", "alpha": "alpha"}.get(kind, "")
    if kind.startswith("/"):
        for role, key in ROLE_PATHS.items():
            if kind == os.environ.get(key):
                wanted = role
    for entry in os.listdir("/proc"):
        if not entry.isdigit() or entry == str(os.getpid()):
            continue
        try:
            argv = [x.decode() for x in open(f"/proc/{entry}/cmdline", "rb").read().split(b"\0")]
            state = open(f"/proc/{entry}/stat").read().rsplit(")", 1)[1].split()[0]
            if state != "Z" and seam_role(argv) == wanted:
                print(entry)
        except (OSError, IndexError):
            pass


def seam_path(cmd, pid):
    argv = [x.decode() for x in open(f"/proc/{pid}/cmdline", "rb").read().split(b"\0")]
    role = seam_role(argv)
    if cmd == "exe":
        if MODE == "wrong_exe" and role in ("fixture", "launcher"):
            print(os.environ.get("FAKE_SECOND_PATH", ""))
            return 0
        if MODE == "second_wrong_exe" and role == "second":
            print("/nonexistent/second-app")
            return 0
        for name, key in (("launcher", "FAKE_LAUNCHER_PATH"), ("fixture", "FAKE_LAUNCHER_PATH"),
                          ("second", "FAKE_SECOND_PATH"), ("alpha", "FAKE_ALPHA_PATH")):
            if role == name and os.environ.get(key):
                print(os.environ[key])
                return 0
        print(os.readlink(f"/proc/{pid}/exe"))
        return 0
    if MODE == "no_fd3" and role in ("fixture", "launcher"):
        print("/dev/null")
    else:
        print(os.readlink(f"/proc/{pid}/fd/3"))
    return 0


if sys.argv[1] == "lock":
    exclusive = "-x" in sys.argv
    path = sys.argv[sys.argv.index("-x") + 1] if exclusive else sys.argv[-1]
    f = open(path, "a+"); fcntl.lockf(f.fileno(), fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
    command = sys.argv[sys.argv.index("sh"):]
    os.set_inheritable(f.fileno(), True)
    os.execvp(command[0], command)
if sys.argv[1] in ("uid", "stat", "status"):
    sys.exit(helper(sys.argv[1], sys.argv[2]))
if sys.argv[1] in ("exe", "fd3"):
    sys.exit(seam_path(sys.argv[1], sys.argv[2]))
if sys.argv[1] == "pids":
    seam_pids(sys.argv[2])
    sys.exit(0)
main()
'''

DRIVER = r'''
SMOKE_SOURCE_ONLY=1
[ -z "${SMOKE_UMASK:-}" ] || umask "$SMOKE_UMASK"
. "$SMOKE"
as_root(){ $SEAM_EXEC env STUB_UID=0 "$@"; }
as_sys(){ $SEAM_EXEC env STUB_UID=1501 sh -c "$1"; }
as_app(){ $SEAM_EXEC env STUB_UID=1500 sh -c "$1"; }
user_uid(){ "$PYTHON" -I -S "$STUB" uid "$1"; }
proc_status(){ [ -r "/proc/$1/status" ] && "$PYTHON" -I -S "$STUB" status "$1" || :; }
sock_stat(){ "$PYTHON" -I -S "$STUB" stat "$1"; }
regular_file(){ [ -f "$1" ]; }
file_mode(){ case "$STUB_MODE" in app_mode) echo 644 ;; *) echo 755 ;; esac; }
exe_of(){ [ -r "/proc/$1/status" ] && "$PYTHON" -I -S "$STUB" exe "$1" || :; }
fd3_target(){ [ -r "/proc/$1/status" ] && "$PYTHON" -I -S "$STUB" fd3 "$1" || :; }
uinput_present(){ [ "${STUB_REAL_UINPUT:-}" = 1 ] && return 0; case "$STUB_MODE" in real_uinput|missing_right|missing_enter|uinput_*) return 0 ;; *) return 1 ;; esac; }
launcher_pid_list(){ "$PYTHON" -I -S "$STUB" pids launcher; }
app_pid_list(){ "$PYTHON" -I -S "$STUB" pids "$1"; }
now_ms(){ awk -v s="${STUB_TIME_SCALE:-1}" '{printf "%.0f\n",$1*1000*s}' /proc/uptime; }
signal_process(){
 if [ "$STUB_MODE" = compositor_kill_denied ] && [ "$1" = KILL ] && [ "$2" = "${compositor_PID:-}" ] && [ ! -e "$STUB_STATE/kill-once" ]; then
  : > "$STUB_STATE/kill-once"; return 1
 fi
 if [ "$STUB_MODE" = compositor_zero_on_kill ] && [ "$1" = KILL ] && [ "$2" = "${compositor_PID:-}" ] && [ ! -e "$STUB_STATE/kill-once" ]; then
  : > "$STUB_STATE/kill-once"; as_root kill -TERM "$2"; return 0
 fi
 if [ "$STUB_MODE" = compositor_hung_kill ] && [ "$1" = KILL ] && [ "$2" = "${compositor_PID:-}" ] && [ ! -e "$STUB_STATE/kill-once" ]; then
  : > "$STUB_STATE/kill-once"; return 0
 fi
 as_root kill "-$1" "$2" 2>/dev/null
}
tty_evidence(){ :; }
tty_active(){ [ "$STUB_MODE" = wrong_tty ] && echo tty2 || echo tty1; }
getty_pids(){ [ "$STUB_MODE" = missing_getty ] || echo 42; }
trap cleanup EXIT INT TERM
eval "${DRIVER_TAIL:-run_phases}"
'''

PIDS_TAIL = r'''check_build; mkdir -p "$RUN_DIR"; : > "$DETAILS"; preflight; setup_runtime; start_stack
for n in seatd broker spawn registry compositor dispatcher; do eval "pid=\$${n}_PID"; echo "DAEMON $n $(tr '\000' ' ' < /proc/$pid/cmdline)"; done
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


def run_smoke(tmp_path, mode="", env=None, stock=False, setup=None, tail=None, keep=()):
    work = tmp_path / "w"
    work.mkdir()
    run, etc, binp, fix, shims, state = (work / n for n in ("run", "etc", "bin", "fixture", "shims", "state"))
    apps = work / "apps"
    for d in (run, etc / "albox-compositor", etc / "albox-dispatch", etc / "albox-platform", etc / "albox-preference", etc / "init.d", binp, fix, shims, state,
              apps / "com.albox.app.launcher", apps / "com.albox.app.alpha-test", apps / "com.albox.app.second-test"):
        d.mkdir(parents=True)
    stub = work / "stub.py"
    stub.write_text(STUB)
    py = os.path.realpath(sys.executable)
    (etc / "albox-platform/build").write_text("build-1\n")
    (etc / "inittab").write_text("::sysinit:/bin/true\n")
    (etc / "albox-compositor/compositor-session.toml").write_text("session = true\n")
    (etc / "albox-preference/compositor.toml").write_text('["example.abc"]\ntype = "string"\npersistence = "persistent"\ndefault = "abc"\nread = "public"\nwrite = []\n')
    (etc / "albox-preference/system.toml").write_text('["boot.launcher_app_id"]\ntype = "string"\npersistence = "persistent"\ndefault = "com.albox.app.launcher"\nread = "private"\nread_access = ["com.albox.system.dispatcher"]\nwrite = []\n')

    fixture = fix / "com.albox.app.launcher"
    fixture.symlink_to(py)
    (fix / "app.toml").write_text(f'id = "com.albox.app.launcher"\ncommand = "{fixture}"\n')
    alpha = apps / "com.albox.app.alpha-test" / "alpha-test"
    second = apps / "com.albox.app.second-test" / "second-test"
    for path, app_id, name in ((alpha, "com.albox.app.alpha-test", "alpha-test"),
                               (second, "com.albox.app.second-test", "second-test")):
        path.symlink_to(py)
        (path.parent / "app.toml").write_text(f'id = "{app_id}"\nname = "{name}"\nicon = "icon.svg"\ncommand = "{path}"\n')
        (path.parent / "icon.svg").write_text("<svg/>\n")

    launch_dir = apps / "com.albox.app.launcher"
    launcher_bin = launch_dir / "albox-launcher"
    (launch_dir / "app.toml").write_text(f'id = "com.albox.app.launcher"\nname = "Launcher"\nicon = "icon.svg"\ncommand = "{launcher_bin}"\n')
    spawn_socket = run / "albox-spawn/spawn.sock"
    launcher_bin.write_text(
        f"#!{py}\nimport sys\nsys.argv = [{str(stub)!r}, 'launcher', '--spawn', {str(spawn_socket)!r}]\n"
        f"exec(open({str(stub)!r}).read(), {{'__name__': '__main__', '__file__': {str(stub)!r}}})\n")
    observer = launch_dir / "launcher-smoke-wrapper"
    subprocess.run(["gcc", "-O2", "-Wall", "-Wextra", f'-DALBOX_LAUNCHER_PATH="{launcher_bin}"',
                    "-o", str(observer), str(RECIPE_DIR / "files/launcher-smoke-wrapper.c")], check=True)
    probe = launch_dir / "launcher-smoke-probe"
    probe.write_text(f"#!/bin/sh\nexec {py} -I {stub} probe \"$@\"\n")
    input_helper = launch_dir / "launcher-smoke-input"
    input_helper.write_text(
        "#!/bin/sh\n"
        f'STATE={state}\n'
        'if [ "${1:-}" = "--hold" ]; then\n'
        '  cmd_dir=$2\n'
        '  echo $$ > "$STATE/input-helper.pid"\n'
        '  if [ "$STUB_MODE" = uinput_start_failed ]; then\n'
        '    echo "launcher-smoke-input: missing regular udev db file /run/udev/data/c13:99" >&2\n'
        '    exit 2\n'
        '  fi\n'
        '  if [ "$STUB_MODE" = uinput_early_exit ]; then\n'
        '    exit 1\n'
        '  fi\n'
        '  if [ "$STUB_MODE" = uinput_ready_stall ]; then\n'
        '    while :; do sleep 0.1; done\n'
        '  fi\n'
        '  : > "$STATE/uinput-ready"\n'
        '  echo "READY dev=event9 minor=99"\n'
        '  while [ ! -f "$cmd_dir/1-right" ] && [ ! -f "$cmd_dir/3-quit" ]; do sleep 0.05; done\n'
        '  if [ -f "$cmd_dir/3-quit" ]; then exit 0; fi\n'
        '  if [ "$STUB_MODE" = uinput_right_stall ]; then\n'
        '    while :; do sleep 0.1; done\n'
        '  fi\n'
        '  if [ "$STUB_MODE" != missing_right ]; then\n'
        '    : > "$STATE/input-right"\n'
        '    echo "BOARD_INPUT_KEY key=RIGHT source=uinput"\n'
        '  fi\n'
        '  while [ ! -f "$cmd_dir/2-enter" ] && [ ! -f "$cmd_dir/3-quit" ]; do sleep 0.05; done\n'
        '  if [ -f "$cmd_dir/3-quit" ]; then exit 0; fi\n'
        '  : > "$STATE/saw-2-enter"\n'
        '  if [ "$STUB_MODE" = uinput_enter_stall ]; then\n'
        '    while :; do sleep 0.1; done\n'
        '  fi\n'
        '  if [ "$STUB_MODE" != missing_enter ]; then\n'
        '    : > "$STATE/input-enter"\n'
        '    echo "BOARD_INPUT_KEY key=ENTER source=uinput"\n'
        '  fi\n'
        '  while [ ! -f "$cmd_dir/3-quit" ]; do sleep 0.05; done\n'
        '  if [ "$STUB_MODE" = uinput_quit_stall ]; then\n'
        '    while :; do sleep 0.1; done\n'
        '  fi\n'
        '  if [ "$STUB_MODE" = uinput_quit_nonzero ]; then exit 7; fi\n'
        '  exit 0\n'
        'fi\n'
        f'[ "$STUB_MODE" = missing_right ] || {{ : > {state}/input-right; echo "BOARD_INPUT_KEY key=RIGHT source=uinput"; }}\n'
        f'[ "$STUB_MODE" = missing_enter ] || {{ : > {state}/input-enter; echo "BOARD_INPUT_KEY key=ENTER source=uinput"; }}\n')
    (etc / "albox-dispatch/spawn.table").write_text(
        f"com.albox.app.alpha-test\t{alpha}\n"
        f"com.albox.app.launcher\t{launcher_bin}\n"
        f"com.albox.app.second-test\t{second}\n")
    identity = etc / "albox-ipc-broker/identity.d"
    identity.mkdir(parents=True)
    for role in ("dispatcher", "registry", "alboxregctl"):
        (identity / f"com.albox.system.{role}.toml").write_text(f'id = "com.albox.system.{role}"\n')
    for role in ("seatd", "compositor", "dispatcher"):
        (binp / ("albox-" + role if role != "seatd" else "seatd")).write_text(
            WRAPPER.format(py=py, stub=stub, role=role))
    (binp / "albox-spawn").write_text(WRAPPER.format(py=py, stub=stub, role="spawn"))
    (binp / "albox-ipc-broker").write_text(WRAPPER.format(py=py, stub=stub, role="broker"))
    (binp / "alboxregctl").write_text(WRAPPER.format(py=py, stub=stub, role="regctl"))
    (binp / "albox-registry").write_text(WRAPPER.format(py=py, stub=stub, role="registry"))
    (binp / "fcntl-lock").write_text("#!/bin/sh\nexec " + py + " -I " + str(stub) + ' lock "$@"\n')
    for name, body in SHIMS.items():
        (shims / name).write_text(body)
    (etc / "init.d/seatd").write_text(INIT_SEATD)
    for f in (*binp.iterdir(), *shims.iterdir(), etc / "init.d/seatd", launcher_bin, probe, input_helper):
        f.chmod(0o755)
    if stock:
        (state / "stock_seatd").write_text("")
    if setup:
        setup(work)
    environ = dict(
        os.environ, SMOKE=str(SCRIPT), PYTHON=py, STUB=str(stub), STUB_MODE=mode, STUB_STATE=str(state),
        STUB_VERSION=f"albox-compositor 0.1.0 {PIN}", PATH=f"{shims}:{os.environ['PATH']}",
        RUN_ROOT=str(run), BIN_DIR=str(binp), ETC_DIR=str(etc), FIXTURE_PATH=str(fixture),
        RUN_DIR=str(run / "graphics-smoke-host"), DETAILS=str(run / "graphics-smoke-host/details"),
        LAUNCHER_LOG=str(run / "graphics-smoke-host/launcher.log"),
        APPS_ROOT=str(apps), LAUNCHER_PATH=str(launcher_bin), ALPHA_PATH=str(alpha), SECOND_PATH=str(second),
        WRAPPER_PATH=str(observer), PROBE_PATH=str(probe), INPUT_PATH=str(input_helper),
        FAKE_LAUNCHER_PATH=str(launcher_bin), FAKE_ALPHA_PATH=str(alpha), FAKE_SECOND_PATH=str(second),
        PLANT_ROOTS=f"{work}/plant1 {work}/plant2/apps",
        EXPECTED_BUILD="build-1", EXPECTED_COMPOSITOR_HASH=PIN, SUPERVISOR_BIN=str(SUPERVISE), SUPERVISOR_CLIENT_WAIT_S="0.1", SUPERVISOR_WAIT_S="12000",
        FAST_FAILURE_S="3", STUB_TIME_SCALE="5", FIXTURE_UP_S="20", REAP_WAIT_S="5", STOP_WAIT_S="5", PROBE_S="1", ROOT_PROBE_S="1",
        REASON_WAIT_S="5", NO_START_OBSERVE_S="5", CRASH_LOOP_OBSERVE_S="3", REAP_AFTER_KILL_S="5", CHORD_WAIT_S="5", CONFIRM_WAIT_S="5", INPUT_WAIT_S="5", ALBOX_REGISTRY_BUDGET_MS="300",
    )
    if tail:
        environ["DRIVER_TAIL"] = tail
    environ.update({k: v.replace("@WORK@", str(work)) for k, v in (env or {}).items()})
    proc = subprocess.Popen([BUSYBOX, "sh", "-c", DRIVER], env=environ, text=True, start_new_session=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    output = []
    def answer_tty(path):
        time.sleep(float(environ.get("TTY_DELAY_S", "0.1")))
        try:
            with open(path, "w") as f: f.write(environ.get("TTY_ANSWER", "y") + "\n")
        except FileNotFoundError:
            pass  # a deliberately timed-out confirmation already cleaned its scratch directory
    def read_output():
        for line in proc.stdout:
            output.append(line)
            if line.startswith("CHORD_PROMPT ") and mode != "chord_timeout":
                (state / "chord_trigger").touch()
            if line.startswith("BOARD_INPUT_PROMPT ") and mode != "no_input":
                (run / "graphics-smoke-host/input-right").touch()
                (run / "graphics-smoke-host/input-enter").touch()
            if line.startswith("TTY_PROMPT "):
                path = line.strip().split("write y or n to ", 1)[-1]
                threading.Thread(target=answer_tty, args=(path,), daemon=True).start()
    reader = threading.Thread(target=read_output, daemon=True); reader.start()
    try:
        proc.wait(timeout=150); reader.join(timeout=2); err = proc.stderr.read(); out = "".join(output)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        raise
    argv0s = {str(path).encode() for path in (fixture, launcher_bin, alpha, second)}
    leaks = alive_pids(lambda d: os.path.realpath(d / "exe") == py and
                       (d / "cmdline").read_bytes().split(b"\0")[0] in argv0s)
    for pidfile in state.glob("*.pid"):
        if pidfile.name == "input-helper.pid":
            continue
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
    leaks = [p for p in leaks if p not in keep]
    assert not leaks, f"leaked processes {leaks}\n{out}{err}"
    result = subprocess.CompletedProcess(proc.args, proc.returncode, out, err)
    result.state = state
    return result


SUCCESS_MARKERS = (
    "BUILD_OK", "PACKAGES_OK", "PREFLIGHT_OK", "MANAGED_UIDS_OK", "SOCKETS_OK",
    "PUBLIC_SOCKET_OFF PASS", "SPAWN_DROP_PRIVS PASS", "LAUNCHER_FIRST_BUFFER PASS",
    "CLEAN_STOP PASS", "BOARD_UID_TABLE seatd=0 spawn=0",
    "LAUNCHER_BACKOFF_TIMING ms=", "LAUNCHER_BACKOFF PASS", "LAUNCHER_CRASH_LOOP_ERROR PASS",
    "RECOVERY_SKIPPED chord+HDMI-tty1 (not tested)", "BROKER_UP PASS", "LAUNCHER_START PASS", "BROKER_DOWN_RECOVERY PASS", "REGISTRY_DOWN_ERROR PASS", "SUPERVISOR_GIVE_UP PASS", "COMPOSITOR_EXIT_TTY PASS", "GRAPHICS_SMOKE_OK build=build-1",
    "FIRST_FRAME_DELTA ms=", "MANAGED_LABEL_DENY PASS", "SPAWN_KILL_ON_DISCONNECT PASS", "APP_REAP PASS",
    "ALBOXREGCTL PASS", "REGISTRY_PERSISTENCE PASS", "NO_START_CYCLE PASS", "NO_FALLBACK_ERROR PASS", "MANIFEST_ONLY PASS",
    "DISPATCHER_APP_LIST com.albox.app.alpha-test com.albox.app.launcher com.albox.app.second-test",
    "APP_STOP_ACTIVATE PASS", "LAUNCHER_DISPATCHER_ONLY PASS", "SECOND_APP_TILE PASS",
)


def init_log(result):
    path = result.state / "seatd-init.log"
    return path.read_text().split() if path.exists() else []


def assert_success(result):
    out = result.stdout
    assert result.returncode == 0, out + result.stderr
    assert "compositor.log" not in result.stderr, result.stderr  # log_offset on a missing file
    assert "details" not in result.stderr and "nonexistent directory" not in result.stderr, result.stderr
    for marker in SUCCESS_MARKERS:
        assert out.count(marker) == 1, (marker, out)
    assert "RECOVERY_STOP_FLAG PASS" not in out and "RECOVERY_TTY PASS" not in out
    assert "SMOKE_FAIL" not in out and out.rstrip().endswith("GRAPHICS_SMOKE_OK build=build-1")


def out_has_once(result, marker):
    return result.stdout.count(marker) == 1 and "SMOKE_FAIL" not in result.stdout


def assert_fails(result, message):
    assert result.returncode not in (0, 3), result.stdout + result.stderr
    fails = [l for l in result.stdout.splitlines() if l.startswith("SMOKE_FAIL")]
    parts = (message,) if isinstance(message, str) else message
    assert len(fails) == 1 and all(m in fails[0] for m in parts), result.stdout + result.stderr
    assert "GRAPHICS_SMOKE_PARTIAL" not in result.stdout and "GRAPHICS_SMOKE_OK" not in result.stdout


def assert_fails_no_pass(result, message):
    assert_fails(result, message)
    assert "LAUNCHER_DISPATCHER_ONLY PASS" not in result.stdout
    assert "SECOND_APP_TILE PASS" not in result.stdout


def test_smoke_syntax_and_pins():
    subprocess.run([BUSYBOX, "sh", "-n", str(SCRIPT)], check=True)
    script, recipe = SCRIPT.read_text(), RECIPE.read_text()
    rev = re.search(r'^SRCREV\s*=\s*"([0-9a-f]+)"', recipe, re.M)
    assert rev and f"COMPOSITOR_PIN={rev.group(1)}" in script and rev.group(1) == PIN
    expected = {
        "FAST_FAILURE_S": "10", "PROBE_S": "12", "ROOT_PROBE_S": "12",
        "CRASH_LOOP_OBSERVE_S": "8", "NO_START_OBSERVE_S": "5",
        "FIXTURE_UP_S": "35", "REASON_WAIT_S": "10", "REAP_WAIT_S": "3",
        "REAP_AFTER_KILL_S": "1", "CHORD_WAIT_S": "120", "CONFIRM_WAIT_S": "120",
        "STOP_WAIT_S": "5", "INPUT_WAIT_S": "20",
    }
    for key, value in expected.items():
        assert f"{key}=${{{key}:-{value}}}" in script
    for default in ('RUN_ROOT=${RUN_ROOT:-/run}', 'BIN_DIR=${BIN_DIR:-/usr/bin}', 'ETC_DIR=${ETC_DIR:-/etc}',
                    'LAUNCHER_PATH=${LAUNCHER_PATH:-/usr/apps/$LAUNCHER_ID/albox-launcher}',
                    'WRAPPER_PATH=${WRAPPER_PATH:-$APPS_ROOT/$LAUNCHER_ID/launcher-smoke-wrapper}',
                    'PLANT_ROOTS=${PLANT_ROOTS:-"/mnt/data/apps /opt/apps"}', "SEAM_EXEC=${SEAM_EXEC:-}"):
        assert default in script
    assert "de271d9f2605ff096d4cf2bc00b6e8c48ac4a118" in script
    assert "$ETC_DIR/albox-dispatch/spawn.table" in script
    assert "$ETC_DIR/albox-compositor/compositor-session.toml" in script
    assert "$ETC_DIR/" + "albox/spawn.table" not in script
    assert "$ETC_DIR/" + "albox/compositor-session.toml" not in script
    assert "GRAPHICS_SMOKE_PARTIAL" not in script and "GRAPHICS_SMOKE_OK" in script
    seams = subprocess.run(["rg", "-n", r"su -s|/proc/|kill -0|kill -KILL", str(SCRIPT)],
                           text=True, capture_output=True).stdout.splitlines()
    allowed = ("as_sys()", "as_app()", "proc_status()", "now_ms()", "for d in /proc/", "for fd in /proc/", "getty_pids()", '/proc/$pid/cmdline', "awk", "compositor_drm_fds()", "exe_of()", "fd3_target()")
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


def test_spawn_refuses_foreign_peer_uid(tmp_path):
    stub = tmp_path / "stub.py"
    stub.write_text(STUB)
    (tmp_path / "state").mkdir()
    sock = tmp_path / "spawn.sock"
    env = {**os.environ, "RUN_ROOT": str(tmp_path), "STUB_STATE": str(tmp_path / "state"), "STUB_UID": "0"}
    probe = ("import socket,sys;s=socket.socket(socket.AF_UNIX);s.connect(sys.argv[1]);s.settimeout(1)\n"
             "try: print('eof' if s.recv(1)==b'' else 'data')\n"
             "except socket.timeout: print('open')")
    daemon = subprocess.Popen([sys.executable, "-I", str(stub), "spawn", "--socket", str(sock),
                               "--client-uid", "1501"], env=env)
    try:
        for _ in range(100):
            if sock.exists():
                break
            time.sleep(0.05)

        def peer(uid):
            return subprocess.run([sys.executable, "-c", probe, str(sock)], env={**env, "STUB_UID": uid},
                                  capture_output=True, text=True, timeout=10).stdout.strip()

        assert peer("1500") == "eof"   # foreign uid refused
        assert peer("0") == "eof"      # root is not the client either
        assert daemon.poll() is None   # refusal does not take the daemon down
        assert peer("1501") == "open"  # the configured client is served
    finally:
        daemon.kill()
        daemon.wait()


def test_spawn_forgets_disconnected_peer(tmp_path):
    # on_eof must forget the peer: a surviving child of a disconnected client is reaped without
    # writing "exited" to the closed socket (EBADF), which would take the daemon down.
    stub = tmp_path / "stub.py"
    stub.write_text(STUB)
    (tmp_path / "state").mkdir()
    fixture = tmp_path / "fixture.sh"
    pidfile = tmp_path / "fixture.pid"
    fixture.write_text(f"#!/bin/sh\necho $$ > {pidfile}\nexec sleep 60\n")
    fixture.chmod(0o755)
    sock = tmp_path / "spawn.sock"
    env = {**os.environ, "RUN_ROOT": str(tmp_path), "STUB_STATE": str(tmp_path / "state"), "STUB_UID": "1501",
           "STUB_MODE": "no_kill_on_disconnect", "FIXTURE_PATH": str(fixture), "SPAWN_TEST_FIXTURE": "1"}
    probe = ("import socket,sys;s=socket.socket(socket.AF_UNIX);s.connect(sys.argv[1]);s.settimeout(1)\n"
             "if len(sys.argv)>2: s.sendall(b'launch com.albox.app.launcher\\n'); import time; time.sleep(1)\n"
             "else:\n"
             " try: print('eof' if s.recv(1)==b'' else 'data')\n"
             " except socket.timeout: print('open')")
    daemon = subprocess.Popen([sys.executable, "-I", str(stub), "spawn", "--socket", str(sock),
                               "--client-uid", "1501"], env=env)
    try:
        for _ in range(100):
            if sock.exists():
                break
            time.sleep(0.05)
        # c1 launches the fixture, then disconnects; the fixture survives (no_kill_on_disconnect).
        subprocess.run([sys.executable, "-c", probe, str(sock), "launch"], env=env, timeout=10)
        for _ in range(100):
            if pidfile.exists() and pidfile.read_text().strip():
                break
            time.sleep(0.05)
        pid = int(pidfile.read_text())
        time.sleep(0.3)  # let serve() process the EOF
        os.kill(pid, signal.SIGKILL)
        time.sleep(0.5)  # let reap() see the exit
        assert daemon.poll() is None  # reap must not have written to the closed peer
        out = subprocess.run([sys.executable, "-c", probe, str(sock)], env=env,
                             capture_output=True, text=True, timeout=10).stdout.strip()
        assert out == "open"  # a later client is still served
    finally:
        daemon.kill()
        daemon.wait()


def test_serve_prunes_closed_registered_peer(tmp_path):
    # serve() must survive a callback closing an already registered peer.
    driver = tmp_path / "driver.py"
    driver.write_text(STUB.rstrip().removesuffix("main()") + """
peers = []
def on_conn(c):
    peers.append(c)
def on_data(s, state, data):
    for p in peers:
        if p is not s:
            p.close()
    if data == b"done":
        STOP.append(1)
serve(listen(sys.argv[2], 0o600), on_conn, on_data)
""")
    sock = tmp_path / "s.sock"
    daemon = subprocess.Popen([sys.executable, "-I", str(driver), "x", str(sock)])
    try:
        for _ in range(100):
            if sock.exists():
                break
            time.sleep(0.05)
        clients = []
        for payload in (None, b"close", b"done"):
            c = socket.socket(socket.AF_UNIX)
            c.connect(str(sock))
            clients.append(c)
            if payload:
                c.sendall(payload)
                time.sleep(0.3)
        assert daemon.wait(timeout=10) == 0
    finally:
        daemon.kill()
        daemon.wait()
        for c in clients:
            c.close()


@needs_busybox
def test_proc_status_skips_stub_for_missing_pid(tmp_path):
    spy_log = tmp_path / "spy.log"
    spy = tmp_path / "spy.sh"
    spy.write_text(
        "#!/bin/sh\n"
        'echo "$*" >> "$SPY_LOG"\n'
        f'exec "{sys.executable}" "$@"\n'
    )
    spy.chmod(0o755)
    result = run_smoke(
        tmp_path,
        env={"PYTHON": str(spy), "SPY_LOG": str(spy_log)},
        tail=(
            'true & dead=$!; wait "$dead"; out=$(proc_status "$dead"); '
            'echo "DEAD=[$out]"; '
            'live=$$; out=$(proc_status "$live"); '
            'echo "LIVE_PID=$live"; '
            "printf '%s\\n' \"$out\" | grep -q '^Uid:' && echo LIVE_OK"
        ),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "DEAD=[]" in result.stdout and "LIVE_OK" in result.stdout, result.stdout
    calls = spy_log.read_text().splitlines()
    status_calls = [line for line in calls if line.startswith("-I -S ") and " status " in line]
    live_pid = next(line.split("=", 1)[1] for line in result.stdout.splitlines() if line.startswith("LIVE_PID="))
    assert len(status_calls) == 1 and status_calls[0].endswith(" status " + live_pid), calls


def test_driver_overrides_only_seams():
    defined = set(re.findall(r"^(\w+)\(\)\{", DRIVER, re.M))
    assert defined and defined <= SEAMS, defined - SEAMS
    script = SCRIPT.read_text()
    for name in defined:
        assert f"\n{name}(){{" in script, name
    for name in ("start_daemon", "stop_daemon", "kill_daemon", "log_offset", "lines_after", "fixture_pids",
                 "user_id", "is_alive", "stock_seatd", "as_root_run", "as_sys_run", "as_app_run"):
        assert f"{name}()" not in DRIVER


@needs_busybox
def test_smoke_success(tmp_path):
    result = run_smoke(tmp_path, env={"STUB_TIME_SCALE":"3"})
    assert_success(result)
    assert init_log(result) == []
    assert not (tmp_path / "w/plant1").exists() and not (tmp_path / "w/plant2").exists()


@needs_busybox
def test_smoke_opt_in_human_recovery(tmp_path):
    result = run_smoke(tmp_path, env={"STUB_TIME_SCALE": "3", "SKIP_HUMAN_RECOVERY": "0"})
    assert result.returncode == 0, result.stdout + result.stderr
    for marker in ("BROKER_UP PASS", "ALBOXREGCTL PASS", "BROKER_DOWN_RECOVERY PASS",
                   "REGISTRY_DOWN_ERROR PASS", "SUPERVISOR_GIVE_UP PASS", "COMPOSITOR_EXIT_TTY PASS",
                   "RECOVERY_STOP_FLAG PASS", "RECOVERY_TTY PASS", "CLEAN_STOP PASS"):
        assert result.stdout.count(marker) == 1, (marker, result.stdout)
    assert "RECOVERY_SKIPPED" not in result.stdout
    assert result.stdout.rstrip().endswith("GRAPHICS_SMOKE_OK build=build-1")


@needs_busybox
def test_smoke_umask_0077_permissions(tmp_path):
    layout = (
        'printf "UMASK_LAYOUT reg-state=%s reg-db=%s persist-state=%s persist-db=%s '
        'corrupt-state=%s corrupt-db=%s bad-decl=%s bad-session=%s bad-conflict=%s '
        'mismatch-state=%s mismatch-db=%s unknown-state=%s unknown-db=%s '
        'unknown-decl=%s unknown-ui=%s\n" '
        '"$(stat -c %a "$RUN_DIR/reg-state")" "$(stat -c %a "$RUN_DIR/reg-state/db")" '
        '"$(stat -c %a "$RUN_DIR/reg-state")" "$(stat -c %a "$RUN_DIR/reg-state/db")" '
        '"$(stat -c %a "$RUN_DIR/corrupt-state")" "$(stat -c %a "$RUN_DIR/corrupt-state/db")" '
        '"$(stat -c %a "$RUN_DIR/decl-bad")" "$(stat -c %a "$RUN_DIR/decl-bad/system.toml")" '
        '"$(stat -c %a "$RUN_DIR/decl-bad/conflict.toml")" '
        '"$(stat -c %a "$RUN_DIR/mismatch-state")" "$(stat -c %a "$RUN_DIR/mismatch-state/db")" '
        '"$(stat -c %a "$RUN_DIR/unknown-state")" "$(stat -c %a "$RUN_DIR/unknown-state/db")" '
        '"$(stat -c %a "$RUN_DIR/decl-unknown")" "$(stat -c %a "$RUN_DIR/decl-unknown/compositor.toml")"'
    )
    result = run_smoke(
        tmp_path,
        env={"SMOKE_UMASK": "077", "FIXTURE_UP_S": "20"},
        tail=CORE + "; check_registry_persistence; check_no_fallback; " + layout,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "UMASK_LAYOUT reg-state=711 reg-db=700 persist-state=711 persist-db=700 " \
           "corrupt-state=711 corrupt-db=700 bad-decl=755 bad-session=644 bad-conflict=644 " \
           "mismatch-state=711 mismatch-db=700 unknown-state=711 unknown-db=700 " \
           "unknown-decl=755 unknown-ui=644" in result.stdout, result.stdout + result.stderr
    assert "NO_FALLBACK_ERROR PASS" in result.stdout

@needs_busybox
def test_smoke_success_stock_seatd(tmp_path):
    result = run_smoke(tmp_path, stock=True, tail=CORE + "; check_clean_stop")  # stock seatd handling is phase-independent
    assert result.returncode == 0 and "CLEAN_STOP PASS" in result.stdout, result.stdout + result.stderr
    assert init_log(result) == ["stop", "start"]


@needs_busybox
def test_early_first_buffer_success(tmp_path):
    result = run_smoke(tmp_path, "early_first_buffer", tail=CORE + "; check_clean_stop")
    assert result.returncode == 0 and out_has_once(result, "LAUNCHER_FIRST_BUFFER PASS"), result.stdout + result.stderr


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
    ("dup_mode", "dup_mode", "session mode marker missing or duplicated"),
    ("no_mode", "no_mode_line", "session mode marker missing or duplicated"),
    ("no_fixture", "no_fixture", "launcher did not start"),
    ("two_fixtures", "two_fixtures", "launcher count is not one"),
    ("fixture_uid", "fixture_uid", "launcher uid mismatch"),
    ("fixture_groups", "fixture_groups", "launcher supplementary groups not empty"),
    ("fixture_nnp", "fixture_nnp", "launcher NoNewPrivs missing"),
    ("no_content", "no_content", "CLIENT_CONTENT flip missing"),
    ("dispatcher_sigterm_hang", "sigterm_hang", "dispatcher did not stop cleanly"),
    ("spawn_socket_left", "spawn_socket_left", "spawn socket left after stop"),
    ("spawn_nonzero_exit", "spawn_nonzero_exit", "spawn exited nonzero"),
    ("fail_with_live_fixture", "fixture_survives", "launcher remains after dispatcher stop"),
    ("socket_missing_spawn", "no_socket_spawn", ("socket missing: ", "albox-spawn/spawn.sock")),
    ("socket_missing_broker", "no_socket_broker", ("socket missing: ", "albox/ipc-broker.sock")),
    ("socket_missing_control", "no_socket_compositor", ("socket missing: ", "albox-compositor/control.sock")),
    ("seatd_socket_missing", "no_socket_seatd", "seatd socket missing"),
    ("seatd_socket_group", "seatd_socket_group", "seatd socket group mismatch"),
    ("spawn_socket_mode", "spawn_socket_mode", "spawn socket owner or mode mismatch"),
    ("control_dir_mode", "control_dir_mode", "control directory owner or mode mismatch"),
    ("broker_socket_owner", "broker_socket_owner", "broker socket owner or mode mismatch"),
    ("xdg_socket", "xdg_socket", "socket present in compositor XDG directory"),
    ("fixture_gid", "fixture_gid", "launcher gid mismatch"),
]


@needs_busybox
def test_no_content_failure_dumps_daemon_and_launcher_diagnostics_before_failure(tmp_path):
    result = run_smoke(tmp_path, "no_content", env={"FIXTURE_UP_S": "1"}, tail=CORE)
    assert_fails(result, "CLIENT_CONTENT flip missing")
    lines = result.stdout.splitlines()
    failure = next(i for i, line in enumerate(lines) if line.startswith("SMOKE_FAIL"))
    for name in ("compositor", "dispatcher", "spawn", "registry"):
        indices = [i for i, line in enumerate(lines) if line.startswith(f"DIAG {name}.log: ")]
        assert indices and max(indices) < failure, result.stdout + result.stderr
    launcher_line = "DIAG launcher.log: LAUNCHER_RENDERER_REQUEST gl-first"
    assert launcher_line in lines and lines.index(launcher_line) < failure, result.stdout + result.stderr


@needs_busybox
@pytest.mark.parametrize("name,mode,message", FAILURES, ids=[f[0] for f in FAILURES])
def test_failure_rows(tmp_path, name, mode, message):
    tail = {"dispatcher_sigterm_hang": CORE + LABEL, "fail_with_live_fixture": CORE + LABEL,
            "spawn_socket_left": CORE + "; check_clean_stop", "spawn_nonzero_exit": CORE + "; check_clean_stop"}
    # Rows that wait out the full bound for something that never appears use the shortest integer bound.
    wait_out = {"no_fixture", "no_content"} | {f[0] for f in FAILURES if f[0].startswith("socket_missing_")}
    env = {"FIXTURE_UP_S": "1"} if name in wait_out else None
    assert_fails(run_smoke(tmp_path, mode, env=env, tail=tail.get(name)), message)


STOCK_ROWS = [("stock_seatd_wont_stop", "stock seatd will not stop"),
              ("stock_seatd_stop_failed", "stock seatd stop failed")]


@needs_busybox
@pytest.mark.parametrize("mode,message", STOCK_ROWS, ids=[r[0] for r in STOCK_ROWS])
def test_stock_seatd_failures(tmp_path, mode, message):
    result = run_smoke(tmp_path, mode, stock=True)
    assert_fails(result, message)
    assert init_log(result) == ["stop", "start"]  # cleanup still restores it


CORE = ('check_build; preflight; mkdir -p "$RUN_DIR"; RUN_DIR_CREATED=1; chmod 0711 "$RUN_DIR"; : > "$DETAILS"; FIXTURE_ERR_CREATED=1; setup_runtime; start_stack; '
        'check_fixture_up "$CONTENT_START_OFFSET"')
SPAWN_KILL = "; check_spawn_kill_on_disconnect"
LABEL = "; check_label_deny"
MANIFEST = "; check_manifest_only"


def cases(*names):
    table = {"corrupt": "corrupt corrupt com.albox.app.launcher registry_corrupt",
             "unknown": "unknown unknown com.albox.app.launcher unknown_key",
             "locked": "locked locked com.albox.app.launcher registry_locked",
             "not_in_catalog": "not_in_catalog normal not-in-catalog unknown_launcher_id",
             "bad_decl": "bad_decl @DECL@ @DB@ registry_bad_declaration",
             "type_mismatch": "type_mismatch @DECL@ @DB@ registry_type_mismatch"}
    return "".join(f"; no_fallback_case {table[n]}" for n in names)


def no_id_line(work):
    path = work / "apps/com.albox.app.alpha-test/app.toml"
    path.write_text(path.read_text() + 'command = "/usr/apps/com.albox.app.alpha-test/other"\n')


def reason(case):
    return ("launcher failure reason mismatch case=", case)


C2_ROWS = [
    ("foreign_allowed", "foreign_allowed", {}, None, LABEL, "foreign dispatcher probe did not exit"),
    ("foreign_no_denial_log", "foreign_no_denial_log", {}, None, LABEL, "foreign dispatcher probe was not denied"),
    ("root_probe_accepted_no_session", "root_accepted", {}, None, LABEL, "root dispatcher probe did not exit"),
    ("root_probe_exited", "root_probe_exited", {}, None, LABEL, "root dispatcher probe was accepted"),
    ("no_reap", "no_kill_on_disconnect", {}, None, SPAWN_KILL, "launcher survived dispatcher disconnect"),
    ("fixture_zombie", "spawn_no_reap", {}, None, SPAWN_KILL, "launcher left as zombie"),
    ("spawn_died_on_disconnect", "spawn_exit_on_disconnect", {}, None, SPAWN_KILL,
     "spawn or compositor died after dispatcher disconnect"),
    ("teardown_fixture_survives", "no_kill_on_disconnect", {}, None, cases("corrupt"),
     "launcher survived launcher teardown"),
    ("wrong_reason_corrupt", "wrong_reason_corrupt", {}, None, cases("corrupt"), reason("corrupt")),
    ("wrong_reason_unknown", "wrong_reason_unknown", {}, None, cases("unknown"), reason("unknown")),
    ("wrong_reason_locked", "wrong_reason_locked", {}, None, cases("locked"), reason("locked")),
    ("wrong_reason_not_in_catalog", "wrong_reason_not_in_catalog", {}, None, cases("not_in_catalog"),
     reason("not_in_catalog")),
    ("wrong_reason_bad_decl", "wrong_reason_bad_decl", {}, None, "; check_no_fallback",
     reason("bad_decl")),
    ("wrong_reason_type_mismatch", "wrong_reason_type_mismatch", {}, None, "; check_no_fallback",
     reason("type_mismatch")),
    ("second_wrong_reason", "second_wrong_reason", {}, None, cases("corrupt"), reason("corrupt")),
    ("reason_after_wait", "", {"ALBOX_REGISTRY_BUDGET_MS": "3000"}, None, cases("corrupt"), reason("corrupt")),
    ("fixture_started_no_fallback", "fixture_no_fallback", {}, None, cases("corrupt"),
     "launcher started in no-fallback case=corrupt"),
    ("no_error_screen", "no_error", {}, None, cases("corrupt"), "error screen missing after case=corrupt"),
    ("no_error_bad_decl", "no_error_bad_decl", {}, None, "; check_no_fallback",
     "error screen missing after case=bad_decl"),
    ("no_error_type_mismatch", "no_error_type_mismatch", {}, None, "; check_no_fallback",
     "error screen missing after case=type_mismatch"),
    ("no_error_screen_second", "no_error_unknown", {}, None, cases("corrupt", "unknown"),
     "error screen missing after case=unknown"),
    ("error_not_cleared", "error_not_cleared", {}, None, cases("corrupt", "unknown"),
     "error screen not cleared before case=unknown"),
    ("manifest_plant_launched_no_witness", "plant_launched", {}, None, MANIFEST,
     "planted app process running case=manifest"),
    ("manifest_plant_witness", "plant_witness", {}, None, MANIFEST, "planted app ran case=manifest"),
    ("manifest_wrong_reason", "manifest_wrong_reason", {}, None, MANIFEST, reason("manifest")),
    ("plant_parents_left", "plant_extra_file", {}, None, MANIFEST, "plant path left: "),
    ("manifest_template", "", {}, no_id_line, MANIFEST, "manifest template did not rewrite id and command"),
]


@needs_busybox
@pytest.mark.parametrize("name,mode,env,setup,tail,message", C2_ROWS, ids=[r[0] for r in C2_ROWS])
def test_c2_rows(tmp_path, name, mode, env, setup, tail, message):
    assert_fails(run_smoke(tmp_path, mode, env, setup=setup, tail=CORE + tail), message)


def plant(work):
    (work / "plant1/evil").mkdir(parents=True)


def runtime_dir(work):
    (work / "run/albox").mkdir()


def supervisor(work):
    (work / "etc/inittab").write_text("::respawn:/sbin/albox-supervise\n")


def no_table_line(work):
    (work / "etc/albox-dispatch/spawn.table").write_text("")


def no_dispatcher(work):
    (work / "bin/albox-dispatcher").unlink()

def no_registry(work):
    (work / "bin/albox-registry").unlink()

def no_lock_helper(work):
    (work / "bin/fcntl-lock").unlink()

def no_preferences(work):
    (work / "etc/albox-preference/compositor.toml").unlink()

def missing_smoke_helper(work):
    (work / "apps/com.albox.app.launcher/launcher-smoke-input").unlink()


def no_launcher_table_line(work):
    path = work / "etc/albox-dispatch/spawn.table"
    path.write_text("".join(line for line in path.read_text().splitlines(True)
                            if not line.startswith("com.albox.app.launcher\t")))


def missing_fixture_binary(work):
    (work / "apps/com.albox.app.alpha-test/alpha-test").unlink()

def missing_manifest(work):
    (work / "apps/com.albox.app.alpha-test/app.toml").unlink()

def wrong_manifest_id(work):
    (work / "apps/com.albox.app.alpha-test/app.toml").write_text('id = "other"\n')

def missing_identity(work):
    (work / "etc/albox-ipc-broker/identity.d/com.albox.system.registry.toml").unlink()

def obsolete_socket(work):
    (work / "run/albox").mkdir()
    (work / "run/albox/registry.sock").touch()


def legacy_albox(work):
    (work / "etc/albox").mkdir()


def marker_only_albox(work):
    (work / "etc/albox").mkdir()
    (work / "etc/albox/debug-capable").write_text("")


def marker_plus(name, kind="file"):
    def setup(work):
        marker_only_albox(work)
        extra = work / "etc/albox" / name
        if kind == "dir":
            extra.mkdir()
        else:
            extra.write_text("x")
    return setup


def other_only_albox(work):
    (work / "etc/albox").mkdir()
    (work / "etc/albox/other.conf").write_text("x")


def marker_is_dir_albox(work):
    (work / "etc/albox").mkdir()
    (work / "etc/albox/debug-capable").mkdir()


def marker_is_symlink_albox(work):
    (work / "etc/albox").mkdir()
    (work / "etc/albox/debug-capable").symlink_to("/nonexistent-target")


def no_config(work):
    (work / "etc/albox-compositor/compositor-session.toml").unlink()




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
    ("uid_mismatch", "uid_mismatch", {}, None, "session user uid mismatch"),
    ("running_proc", "running_proc", {}, None, "already running: albox-compositor"),
    ("supervisor_enabled", "", {}, supervisor, "session supervisor is enabled; refuse to race init"),
    ("runtime_dir_exists", "", {}, runtime_dir, ("runtime path already exists: ", "/albox")),
    ("spawn_table_missing", "", {}, no_table_line, "spawn.table launcher entry missing"),
    ("plant_exists", "", {}, plant, ("plant path already exists: ", "/plant1/evil")),
    ("build_unset", "", {"EXPECTED_BUILD": ""}, None, "EXPECTED_BUILD is unset"),
    ("version_mismatch", "", {"STUB_VERSION": "albox-compositor 0.1.0 " + "0" * 40}, None,
     "compositor version mismatch"),
    ("missing_binary", "", {}, no_dispatcher, "missing compositor, dispatcher, registry, broker, cli, or lock helper"),
    ("missing_registry", "", {}, no_registry, "missing compositor, dispatcher, registry, broker, cli, or lock helper"),
    ("missing_lock_helper", "", {}, no_lock_helper, "missing compositor, dispatcher, registry, broker, cli, or lock helper"),
    ("launcher_executable_missing", "", {}, lambda w: (w / "apps/com.albox.app.launcher/albox-launcher").unlink(),
     "com.albox.app.launcher executable missing or not a regular file"),
    ("launcher_manifest_bad_command", "", {}, lambda w: (w / "apps/com.albox.app.launcher/app.toml").write_text(
        'id = "com.albox.app.launcher"\nname = "Launcher"\nicon = "icon.svg"\ncommand = "/usr/bin/albox-launcher"\n'),
     "com.albox.app.launcher manifest command mismatch"),
    ("missing_preferences", "", {}, no_preferences, "preference declarations missing"),
    ("legacy_albox", "", {}, legacy_albox, "legacy /etc/albox exists"),
    ("albox_marker_plus_file", "", {}, marker_plus("other.conf"), "legacy /etc/albox exists"),
    ("albox_marker_plus_hidden", "", {}, marker_plus(".hidden"), "legacy /etc/albox exists"),
    ("albox_marker_plus_dir", "", {}, marker_plus("sub", "dir"), "legacy /etc/albox exists"),
    ("albox_other_only", "", {}, other_only_albox, "legacy /etc/albox exists"),
    ("albox_marker_is_dir", "", {}, marker_is_dir_albox, "legacy /etc/albox exists"),
    ("albox_marker_is_symlink", "", {}, marker_is_symlink_albox, "legacy /etc/albox exists"),
    ("smoke_helper_missing", "", {}, missing_smoke_helper, "smoke helper executable missing"),
    ("fixture_executable_missing", "", {}, missing_fixture_binary, "alpha-test executable missing or not a regular file"),
    ("manifest_missing", "", {}, missing_manifest, "alpha-test manifest missing"),
    ("manifest_bad_id", "", {}, wrong_manifest_id, "alpha-test manifest id mismatch"),
    ("broker_identity_missing", "", {}, missing_identity, "identity missing: com.albox.system.registry"),
    ("config_missing", "", {}, no_config, "session compositor config missing"),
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
    if name == "diagnostics_exists":
        assert (tmp_path / "w/existing-err").read_text() == "operator diagnostics"


PREFLIGHT_ONLY = 'check_build; mkdir -p "$RUN_DIR"; : > "$DETAILS"; preflight'


@needs_busybox
def test_preflight_accepts_debug_marker_only(tmp_path):
    result = run_smoke(tmp_path, setup=marker_only_albox, tail=PREFLIGHT_ONLY)
    assert result.returncode == 0, result.stdout + result.stderr
    assert out_has_once(result, "PREFLIGHT_OK"), result.stdout
    assert "SMOKE_FAIL" not in result.stdout


@needs_busybox
def test_smoke_success_with_debug_marker(tmp_path):
    result = run_smoke(tmp_path, env={"STUB_TIME_SCALE": "3"}, setup=marker_only_albox)
    assert_success(result)


@needs_busybox
def test_missing_launcher_line_refuses_scratch_table(tmp_path):
    result = run_smoke(
        tmp_path, setup=no_launcher_table_line,
        tail='mkdir -p "$RUN_DIR"; : > "$DETAILS"; setup_runtime',
    )
    assert_fails_no_pass(result, "scratch spawn table rewrite failed")


@needs_busybox
@pytest.mark.skipif(os.geteuid() == 0, reason="euid 0 ignores read-only modes")
@pytest.mark.parametrize("name,env,setup,locked,message", PERMISSION, ids=[p[0] for p in PERMISSION])
def test_permission_refusals(tmp_path, name, env, setup, locked, message):
    try:
        result = run_smoke(tmp_path, "", env, setup=setup)
    finally:
        (tmp_path / "w" / locked).chmod(0o755)
    assert_fails(result, message)


FIXTURE_RUNNING = "launcher already running"
SLEEP = "import time; time.sleep(60)"


@needs_busybox
def test_preflight_refusal_keeps_existing_plant_files(tmp_path):
    def setup(work):
        (work / "plant1/evil").mkdir(parents=True)
        (work / "plant1/evil/app.toml").write_text("operator manifest\n")
        (work / "plant1/evil/run").write_text("operator run\n")
    assert_fails(run_smoke(tmp_path, setup=setup), ("plant path already exists: ", "/plant1/evil"))
    assert (tmp_path / "w/plant1/evil/app.toml").read_text() == "operator manifest\n"
    assert (tmp_path / "w/plant1/evil/run").read_text() == "operator run\n"


@needs_busybox
def test_existing_run_dir_is_not_removed(tmp_path):
    result = run_smoke(tmp_path, tail='mkdir -p "$RUN_DIR"; : > "$RUN_DIR/keep"; run_phases')
    assert_fails(result, "cannot create run directory")
    keeps = list((tmp_path / "w/run").glob("graphics-smoke-*/keep"))
    assert len(keeps) == 1
    assert "rm:" not in result.stdout + result.stderr


@needs_busybox
def test_running_fixture_is_refused_and_survives(tmp_path):
    procs, pids = [], []

    def setup(work):
        env = {**os.environ, "STUB_STATE": str(work / "state"), "STUB_MODE": "",
               "FAKE_LAUNCHER_PATH": str(work / "apps/com.albox.app.launcher/albox-launcher")}
        procs.append(subprocess.Popen([str(work / "apps/com.albox.app.launcher/albox-launcher")], env=env))
        pids.append(procs[0].pid)
    try:
        result = run_smoke(tmp_path, setup=setup, keep=pids)
        alive = [p.poll() is None for p in procs]
    finally:
        for p in procs:
            p.kill()
            p.wait()
    assert alive == [True]
    assert_fails(result, FIXTURE_RUNNING)


@needs_busybox
def test_aliased_plant_roots_planted_once(tmp_path):
    def setup(work):
        (work / "real_apps").mkdir()
        (work / "alias_apps").symlink_to(work / "real_apps", target_is_directory=True)

    result = run_smoke(tmp_path, env={
        "PLANT_ROOTS": "@WORK@/real_apps @WORK@/alias_apps @WORK@/distinct_apps"
    }, setup=setup, tail=CORE + MANIFEST)
    assert result.returncode == 0, result.stdout + result.stderr
    assert out_has_once(result, "MANIFEST_ONLY PASS"), result.stdout + result.stderr
    assert (tmp_path / "w/real_apps").is_dir()
    assert not (tmp_path / "w/real_apps/evil").exists()
    assert not (tmp_path / "w/distinct_apps").exists()


@needs_busybox
def test_legit_app_under_plant_root_untouched(tmp_path):
    procs = []
    root = f"{tmp_path}/w/plant3"

    def setup(work):
        (work / "plant3/other").mkdir(parents=True)
        procs.append(subprocess.Popen([os.path.realpath(sys.executable), "-c", SLEEP, f"{work}/plant3/other/app"]))
    try:
        result = run_smoke(tmp_path, env={"PLANT_ROOTS": "@WORK@/plant1 @WORK@/plant2/apps @WORK@/plant3"},
                           setup=setup, tail=CORE + MANIFEST)
        alive = [p.poll() is None for p in procs]
    finally:
        for p in procs:
            p.kill()
            p.wait()
    assert alive == [True]
    assert out_has_once(result, "MANIFEST_ONLY PASS"), result.stdout + result.stderr
    assert not Path(root, "evil").exists() and Path(root, "other").is_dir()


@needs_busybox
def test_obsolete_socket_refused(tmp_path):
    result = run_smoke(tmp_path, tail=CORE + '; : > "$RUN_ROOT/albox/registry.sock"; check_sockets')
    assert_fails(result, "obsolete service socket present")

@needs_busybox
@pytest.mark.parametrize("phase", ("check_broker_down", "check_compositor_exit"))
def test_live_stop_flag_refused(tmp_path, phase):
    result = run_smoke(tmp_path, tail=CORE + '; : > "$RUN_ROOT/albox/stop"; ' + phase)
    assert_fails(result, "unexpected production stop flag")


NEW_FAULTS = [
    ("broker_fixture_survives", CORE + "; check_broker_down", "launcher survived broker loss", {}),
    ("no_content_after_broker", CORE + "; check_broker_down", "broker recovery did not restore content", {}),
    ("registry_broker_die", CORE + "; check_registry_down", "stack died on registry loss", {}),
    ("fixture_survives", CORE + "; check_registry_down", "launcher survived dispatcher stop", {}),
    ("other_service_die", CORE + "; check_compositor_exit", "other services died after compositor exit", {}),
    ("no_content_after_restart", CORE + "; check_compositor_exit", "compositor restart content missing", {"FIXTURE_UP_S":"2"}),
    ("supervisor_fifth_timeout", CORE + "; check_supervisor_give_up", "supervisor fifth restart timed out", {"SUPERVISOR_WAIT_S":"1500"}),
    ("supervisor_sixth", CORE + "; check_supervisor_give_up", "supervisor restart count mismatch: albox-ipc-broker", {}),
    ("supervisor_missing_pid", CORE + "; check_supervisor_give_up", "supervisor stub pid missing: seatd", {}),
    ("supervisor_stub_hang", CORE + "; check_supervisor_give_up", "supervisor did not finish after owned stub stop", {"STOP_WAIT_S":"1"}),
    ("bad_acl", CORE + "; check_alboxregctl", "alboxregctl private ACL failed", {}),
    ("json_corrupt", CORE + "; check_alboxregctl", "alboxregctl json failed", {}),
    ("list_corrupt", CORE + "; check_alboxregctl", "alboxregctl list failed", {}),
    ("persist_lost", CORE + "; check_alboxregctl", "alboxregctl persistence failed", {}),
    ("unreachable_wrong_rc", CORE + "; check_alboxregctl", "alboxregctl unreachable rc mismatch", {}),
    ("registry_never_register", CORE + "; check_alboxregctl", "registry did not register on broker", {"FIXTURE_UP_S":"2"}),
    ("broker_client_zero", CORE + "; check_broker_down", "exited zero after broker loss", {}),
    ("broker_client_hang", CORE + "; check_broker_down", "survived broker exit", {}),
    ("broker_compositor_exit", CORE + "; check_broker_down", "compositor died after broker loss", {}),
    ("registry_fixture_fallback", CORE + "; check_registry_down", "launcher started in no-fallback case=registry_down", {}),
    ("no_error_registry_down", CORE + "; check_registry_down", "error screen missing after case=registry_down", {}),
    ("compositor_kill_denied", CORE + "; check_compositor_exit", "compositor SIGKILL failed", {}),
    ("compositor_zero_on_kill", CORE + "; check_compositor_exit", "compositor exited zero after SIGKILL", {}),
    ("compositor_hung_kill", CORE + "; check_compositor_exit", "compositor survived SIGKILL", {"STOP_WAIT_S":"1"}),
    ("compositor_fixture_survives", CORE + "; check_compositor_exit", "launcher survived compositor exit", {}),
    ("missing_getty", CORE + "; check_compositor_exit", "tty1 getty missing", {}),
    ("wrong_tty", CORE + "; check_compositor_exit", "tty0 not active on tty1", {}),
    ("no_shutdown_log", CORE + "; check_clean_stop", "clean compositor shutdown log missing", {}),
    ("no_teardown_log", CORE + "; check_clean_stop", "clean compositor drm teardown missing", {}),
]

@needs_busybox
@pytest.mark.parametrize("mode,tail,message,env", NEW_FAULTS, ids=[r[0] for r in NEW_FAULTS])
def test_new_failure_rows(tmp_path, mode, tail, message, env):
    assert_fails(run_smoke(tmp_path, mode, env=env, tail=tail), message)


def _spy_setup(work):
    (work / "debug-capable").write_text("")
    spy = work / "spy-helper"
    spy.write_text(f"#!/bin/sh\necho ran > {work}/spy-ran\nexec sleep 60\n")
    spy.chmod(0o755)


@needs_busybox
def test_supervisor_stage_ignores_debug_marker(tmp_path):
    # An outer debug marker plus a spy key helper stand in for the board's live
    # /etc/albox/debug-capable. The isolated stage must override the marker, so
    # the real albox-supervise never starts the helper.
    result = run_smoke(tmp_path, tail=CORE + "; check_supervisor_give_up", setup=_spy_setup,
                       env={"ALBOX_SUPERVISE_DEBUG_MARKER": "@WORK@/debug-capable",
                            "ALBOX_SUPERVISE_KEYS_HELPER": "@WORK@/spy-helper"})
    work = tmp_path / "w"
    assert "SUPERVISOR_GIVE_UP PASS" in result.stdout, result.stdout + result.stderr
    assert not (work / "spy-ran").exists()
    assert not list(work.glob("run/graphics-smoke-*/supervisor/run/albox-debug-keys"))


def test_supervisor_stage_source_overrides_debug_marker():
    assert 'ALBOX_SUPERVISE_DEBUG_MARKER=$isolate/' in SCRIPT.read_text()


LAUNCHER_ROWS = [
    ("wrong_list", "dispatcher list ids mismatch"),
    ("extra_list_id", "dispatcher list ids mismatch"),
    ("dup_list_id", "dispatcher list ids mismatch"),
    ("no_tile_selection", "second tile selection missing"),
    ("no_dispatch_request", "launcher dispatch request missing"),
    ("no_launch_ack", "dispatcher did not accept launcher launch"),
    ("no_present", "compositor focus for second app missing"),
    ("focus_only_on_activate", "compositor focus for second app missing"),
    ("no_second_start", "second test app did not start"),
    ("second_wrong_exe", "second app /proc exe mismatch"),
    ("no_input", "physical key input timeout"),
    ("probe_refused", "dispatcher probe failed: activate"),
    ("probe_stop_refused", "dispatcher probe failed: stop"),
    ("stop_no_effect", "second app survived dispatcher stop"),
    ("stop_no_ack", "dispatcher did not stop second app"),
    ("reversed_order", "tile selection did not precede dispatch request"),
    ("missing_right", "uinput RIGHT event missing"),
    ("missing_enter", "uinput ENTER event missing"),
    ("wrong_exe", "launcher /proc exe mismatch"),
    ("no_fd3", "launcher Wayland fd 3 missing"),
    ("launcher_log_mode", "launcher log owner or mode mismatch"),
    ("app_mode", "alpha-test executable mode mismatch"),
]


@needs_busybox
@pytest.mark.parametrize("mode,message", LAUNCHER_ROWS, ids=[r[0] for r in LAUNCHER_ROWS])
def test_launcher_and_dispatcher_failure_rows(tmp_path, mode, message):
    assert_fails_no_pass(run_smoke(tmp_path, mode, tail=CORE + "; check_dispatcher_tiles_and_launch"), message)


@needs_busybox
def test_real_uinput_branch_success(tmp_path):
    result = run_smoke(tmp_path, "real_uinput", tail=CORE + "; check_dispatcher_tiles_and_launch")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "BOARD_INPUT_PROMPT" not in result.stdout
    assert "source=physical" not in result.stdout
    expected_chain = [
        "READY dev=event9",
        'BOARD_INPUT_DEVICE_ADDED name="albox-smoke-keys" sysname=event9 keyboard=true',
        "BOARD_INPUT_KEY key=RIGHT source=uinput",
        "evdev=106",
        "LAUNCHER_TILE_SELECTED id=com.albox.app.second-test",
        "BOARD_INPUT_KEY key=ENTER source=uinput",
        "evdev=28",
        "LAUNCHER_DISPATCH_REQUEST op=launch id=com.albox.app.second-test",
        "DISPATCHER_REQUEST from=com.albox.app.launcher op=launch",
        "CONTROL_APP_FOCUS",
        "CONTROL_APP_PRESENTED",
        "DISPATCHER_REQUEST from=root op=activate",
        "DISPATCHER_REQUEST from=root op=stop",
        "APP_STOP_ACTIVATE PASS",
        "LAUNCHER_DISPATCHER_ONLY PASS",
        "SECOND_APP_TILE PASS",
    ]
    pos = -1
    for marker in expected_chain:
        nxt = result.stdout.find(marker, pos + 1)
        assert nxt > pos, f"missing or out-of-order marker {marker!r} in:\n{result.stdout}"
        pos = nxt
    assert out_has_once(result, "LAUNCHER_DISPATCHER_ONLY PASS")
    assert out_has_once(result, "SECOND_APP_TILE PASS")


@needs_busybox
def test_physical_branch_success(tmp_path):
    result = run_smoke(tmp_path, "normal", tail=CORE + "; check_dispatcher_tiles_and_launch")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "READY dev=" not in result.stdout
    assert "BOARD_INPUT_DEVICE_ADDED" not in result.stdout
    assert "source=uinput" not in result.stdout
    expected_chain = [
        "BOARD_INPUT_KEY key=RIGHT source=physical",
        "BOARD_INPUT_KEY key=ENTER source=physical",
        "LAUNCHER_TILE_SELECTED id=com.albox.app.second-test",
        "LAUNCHER_DISPATCH_REQUEST op=launch id=com.albox.app.second-test",
        "DISPATCHER_REQUEST from=com.albox.app.launcher op=launch",
        "CONTROL_APP_FOCUS",
        "CONTROL_APP_PRESENTED",
        "DISPATCHER_REQUEST from=root op=activate",
        "DISPATCHER_REQUEST from=root op=stop",
        "APP_STOP_ACTIVATE PASS",
        "LAUNCHER_DISPATCHER_ONLY PASS",
        "SECOND_APP_TILE PASS",
    ]
    pos = -1
    for marker in expected_chain:
        nxt = result.stdout.find(marker, pos + 1)
        assert nxt > pos, f"missing or out-of-order marker {marker!r} in:\n{result.stdout}"
        pos = nxt


UINPUT_HOLD_ROWS = [
    ("uinput_no_device_added", "uinput device not discovered by compositor", {"FIXTURE_UP_S": "1"}, None),
    ("uinput_no_comp_key", "compositor did not receive RIGHT key", {"FIXTURE_UP_S": "1"}, None),
    ("uinput_start_failed", "uinput helper failed: exited before READY", {}, "DIAG input.err:"),
    ("uinput_early_exit", "uinput helper failed: exited before READY", {}, None),
    ("uinput_ready_stall", "uinput helper failed: timed out waiting for READY", {"UINPUT_READY_WAIT_S": "1"}, None),
    ("uinput_right_stall", "uinput RIGHT event missing", {"STOP_WAIT_S": "1"}, None),
    ("uinput_enter_stall", "uinput ENTER event missing", {"STOP_WAIT_S": "1"}, None),
    ("uinput_quit_stall", "uinput helper did not stop cleanly", {"STOP_WAIT_S": "1"}, None),
    ("uinput_no_comp_enter", "compositor did not receive ENTER key", {"FIXTURE_UP_S": "1"}, "evdev=106"),
    ("uinput_quit_nonzero", "uinput helper exited nonzero rc=7", {"STOP_WAIT_S": "1"}, None),
]


@needs_busybox
@pytest.mark.parametrize("mode,message,env,diag_marker", UINPUT_HOLD_ROWS)
def test_uinput_hold_lifecycle_and_stalls(tmp_path, mode, message, env, diag_marker):
    run_env = {"STUB_REAL_UINPUT": "1", **env}
    result = run_smoke(tmp_path, mode, env=run_env, tail=CORE + "; check_dispatcher_tiles_and_launch")
    assert_fails_no_pass(result, message)
    if diag_marker:
        assert diag_marker in result.stdout, result.stdout
    pid_file = result.state / "input-helper.pid"
    assert pid_file.exists(), f"expected input-helper.pid to exist for mode={mode}"
    pid = int(pid_file.read_text().strip())
    assert not Path(f"/proc/{pid}").exists() or "State:\tZ" in Path(f"/proc/{pid}/status").read_text()


@needs_busybox
@pytest.mark.parametrize("mode", ["uinput_wrong_event", "uinput_malformed_device_line"])
def test_uinput_device_line_anchoring(tmp_path, mode):
    spy = (
        'send_uinput_step(){ : > "$STUB_STATE/published-$1"; '
        ': > "$INPUT_CMD_DIR/.tmp.$$" && mv "$INPUT_CMD_DIR/.tmp.$$" "$INPUT_CMD_DIR/$1"; }; '
    )
    result = run_smoke(
        tmp_path,
        mode,
        env={"STUB_REAL_UINPUT": "1", "FIXTURE_UP_S": "1"},
        tail=CORE + "; " + spy + "check_dispatcher_tiles_and_launch",
    )
    assert_fails_no_pass(result, "uinput device not discovered by compositor")
    assert not (result.state / "published-1-right").exists(), "1-right must not be published on bad device line"
    pid_file = result.state / "input-helper.pid"
    assert pid_file.exists()
    pid = int(pid_file.read_text().strip())
    assert not Path(f"/proc/{pid}").exists() or "State:\tZ" in Path(f"/proc/{pid}/status").read_text()


@needs_busybox
def test_uinput_no_tile_after_right(tmp_path):
    spy = (
        'send_uinput_step(){ : > "$STUB_STATE/published-$1"; '
        ': > "$INPUT_CMD_DIR/.tmp.$$" && mv "$INPUT_CMD_DIR/.tmp.$$" "$INPUT_CMD_DIR/$1"; }; '
    )
    result = run_smoke(
        tmp_path,
        "no_tile_selection",
        env={"STUB_REAL_UINPUT": "1", "FIXTURE_UP_S": "1"},
        tail=CORE + "; " + spy + "check_dispatcher_tiles_and_launch",
    )
    assert_fails_no_pass(result, "second tile selection missing")
    assert "DIAG launcher.log head:" in result.stdout, result.stdout
    assert (result.state / "published-1-right").exists(), "expected 1-right to be published"
    assert not (result.state / "published-2-enter").exists(), "2-enter must never be published without tile selection"
    assert not (result.state / "saw-2-enter").exists(), "2-enter should never be consumed without tile selection"
    pid_file = result.state / "input-helper.pid"
    assert pid_file.exists()
    pid = int(pid_file.read_text().strip())
    assert not Path(f"/proc/{pid}").exists() or "State:\tZ" in Path(f"/proc/{pid}/status").read_text()


@needs_busybox
def test_uinput_signal_cleanup(tmp_path):
    result = run_smoke(
        tmp_path,
        "uinput_signal_cleanup",
        env={"STUB_REAL_UINPUT": "1"},
        tail=(
            CORE
            + '; [ -n "${input_PID:-}" ] || fail "input helper missing"; '
            + 'sh -c "sleep 0.1; kill -TERM $$" >/dev/null 2>&1 & '
            + 'wait "$!" || :; sleep 0.2; exit 99'
        ),
    )
    assert result.returncode == 143, f"expected TERM exit status 143, got {result.returncode}: {result.stdout + result.stderr}"
    pid_file = result.state / "input-helper.pid"
    assert pid_file.exists()
    pid = int(pid_file.read_text().strip())
    assert not Path(f"/proc/{pid}").exists() or "State:\tZ" in Path(f"/proc/{pid}/status").read_text()


@needs_busybox
@pytest.mark.parametrize("mode", ["permuted_list", "activate_transient"])
def test_permuted_list_and_activate_transient_success(tmp_path, mode):
    result = run_smoke(tmp_path, mode, tail=CORE + "; check_dispatcher_tiles_and_launch")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "DISPATCHER_APP_LIST com.albox.app.alpha-test com.albox.app.launcher com.albox.app.second-test" in result.stdout
    assert out_has_once(result, "APP_STOP_ACTIVATE PASS")
    assert out_has_once(result, "LAUNCHER_DISPATCHER_ONLY PASS")
    assert out_has_once(result, "SECOND_APP_TILE PASS")


@needs_busybox
def test_activate_always_unavailable_times_out_with_diag(tmp_path):
    result = run_smoke(
        tmp_path,
        "activate_always_unavailable",
        env={"PROBE_CALL_S": "1", "ACTIVATE_WAIT_S": "2"},
        tail=CORE + "; check_dispatcher_tiles_and_launch",
    )
    assert_fails_no_pass(result, "dispatcher activate timed out: com.albox.app.second-test")
    assert "DIAG activate-err:" in result.stdout
    assert "app_unavailable" in result.stdout


@needs_busybox
def test_activate_hang_kills_probe_and_prints_diag(tmp_path):
    result = run_smoke(
        tmp_path,
        "activate_hang",
        env={"PROBE_CALL_S": "1", "ACTIVATE_WAIT_S": "3"},
        tail=CORE + "; check_dispatcher_tiles_and_launch",
    )
    assert_fails_no_pass(result, "dispatcher probe timed out: activate com.albox.app.second-test")
    assert "DIAG " in result.stdout
    pid_files = list(result.state.glob("activate-hang-*.pid"))
    assert len(pid_files) == 1
    pid = int(pid_files[0].read_text().strip())
    assert not Path(f"/proc/{pid}").exists() or "State:\tZ" in Path(f"/proc/{pid}/status").read_text()


@needs_busybox
@pytest.mark.parametrize(
    "mode,message,markers",
    [
        ("no_tile_selection", "second tile selection missing", ("DIAG input.log:", "DIAG launcher.log:", "DIAG compositor.log")),
        ("probe_refused", "dispatcher probe failed: activate", ("DIAG activate-err:",)),
    ],
)
def test_input_and_probe_failures_emit_diagnostics(tmp_path, mode, message, markers):
    result = run_smoke(tmp_path, mode, tail=CORE + "; check_dispatcher_tiles_and_launch")
    assert_fails_no_pass(result, message)
    fail_pos = result.stdout.index(f"SMOKE_FAIL {message}")
    for marker in markers:
        assert marker in result.stdout[:fail_pos], result.stdout


@needs_busybox
def test_preflight_before_run_dir_has_no_details_stderr(tmp_path):
    result = run_smoke(tmp_path, "happy", tail="check_build; preflight")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "details" not in result.stderr
    assert "nonexistent directory" not in result.stderr


@needs_busybox
def test_stop_probe_refused_and_timeout_emit_diagnostics(tmp_path):
    refused = run_smoke(tmp_path, "probe_stop_refused", tail=CORE + "; check_dispatcher_tiles_and_launch")
    assert_fails_no_pass(refused, "dispatcher probe failed: stop com.albox.app.second-test")
    assert refused.stdout.index("DIAG ") < refused.stdout.index("SMOKE_FAIL dispatcher probe failed: stop")


@needs_busybox
def test_stop_probe_timeout_kills_probe_and_prints_diag(tmp_path):
    result = run_smoke(
        tmp_path,
        "stop_hang",
        env={"PROBE_CALL_S": "1"},
        tail=CORE + "; check_dispatcher_tiles_and_launch",
    )
    assert_fails_no_pass(result, "dispatcher probe timed out: stop com.albox.app.second-test")
    assert result.stdout.index("DIAG ") < result.stdout.index("SMOKE_FAIL dispatcher probe timed out: stop")
    pid_files = list(result.state.glob("stop-hang-*.pid"))
    assert len(pid_files) == 1
    pid = int(pid_files[0].read_text().strip())
    assert not Path(f"/proc/{pid}").exists() or "State:\tZ" in Path(f"/proc/{pid}/status").read_text()


@needs_busybox
@pytest.mark.parametrize("mode,message", [("missing_getty", "tty1 getty missing"), ("wrong_tty", "tty0 not active on tty1")])
def test_tty_failures_emit_diagnostics(tmp_path, mode, message):
    result = run_smoke(tmp_path, mode, tail=CORE + "; check_compositor_exit")
    assert_fails(result, message)
    assert result.stdout.index("DIAG tty_active=") < result.stdout.index(f"SMOKE_FAIL {message}")



@needs_busybox
def test_compositor_already_gone_refused(tmp_path):
    result = run_smoke(tmp_path, tail=CORE + '; kill_daemon compositor; check_compositor_exit')
    assert_fails(result, "compositor not alive before SIGKILL")


@needs_busybox
def test_owned_compositor_drm_fd_leak_refused(tmp_path):
    # Inject a reported fd after the actual compositor is killed and reaped.
    result = run_smoke(tmp_path, tail=CORE + '; compositor_drm_fds(){ echo /dev/dri/card0; }; check_compositor_exit')
    assert_fails(result, "compositor DRM fd remains after exit")

@needs_busybox
def test_invalid_recovery_switch_refused(tmp_path):
    result = run_smoke(tmp_path, env={"STUB_TIME_SCALE":"3", "SKIP_HUMAN_RECOVERY":"bad"})
    assert_fails(result, "invalid SKIP_HUMAN_RECOVERY switch")


def refusal_fragments():
    """Literal fragments (4+ chars) of every fail message, split at shell expansions."""
    for m in re.finditer(r"""\bfail\s+('[^']*'|"[^"]*")""", SCRIPT.read_text()):
        text = m.group(1)[1:-1]
        parts = re.split(r"\$\{[^}]*\}|\$\([^)]*\)|\$\w+", text)
        yield text, [p.strip() for p in parts if len(p.strip()) >= 4]


BACKOFF = "; check_backoff"
RECOVERY = "; check_recovery"
C3_ROWS = [
 ("backoff_too_fast", "backoff_too_fast", {}, BACKOFF, "backoff too fast "),
 ("backoff_too_slow", "backoff_too_slow", {}, BACKOFF, "backoff too slow "),
 ("no_crash_loop_error", "no_crash_loop_error", {}, BACKOFF, "crash loop error screen missing"),
 ("stale_error_screen", "stale_error_screen", {}, BACKOFF, "crash loop error screen missing"),
 ("fixture_not_reaped_after_kill", "spawn_no_reap", {"REAP_AFTER_KILL_S":"1"}, BACKOFF, "launcher not reaped after kill"),
 ("fixture_no_restart_backoff", "no_restart_backoff", {"REAP_AFTER_KILL_S":"1"}, BACKOFF, "launcher did not restart during backoff"),
 ("fixture_died_after_slow_failure", "die_after_slow_failure", {}, BACKOFF, "launcher did not stay alive after slow failure"),
 ("fixture_restarted_crash_loop", "restart_during_crash_loop", {}, BACKOFF, "launcher restarted during crash loop"),
 ("chord_timeout", "chord_timeout", {}, RECOVERY, "chord timeout"),
 ("stop_flag_duplicated", "stop_flag_duplicated", {}, RECOVERY, "recovery stop flag missing or duplicated"),
 ("no_stop_flag_log", "no_stop_flag_log", {}, RECOVERY, "recovery stop flag missing or duplicated"),
 ("no_shutdown_log", "no_shutdown_log", {}, RECOVERY, 'compositor shutdown log missing or duplicated'),
 ("no_teardown_log", "no_teardown_log", {}, RECOVERY, "compositor drm teardown missing or duplicated"),
 ("compositor_nonzero_exit", "compositor_nonzero_exit", {}, RECOVERY, "compositor exited nonzero rc="),
 ("compositor_did_not_exit_after_chord", "compositor_no_exit_on_chord", {"STOP_WAIT_S":"1"}, RECOVERY, "compositor did not exit after chord"),
 ("tty_not_confirmed", "", {"TTY_ANSWER":"n"}, RECOVERY, "tty not confirmed answer=n"),
 ("tty_confirm_garbage", "", {"TTY_ANSWER":"garbage"}, RECOVERY, "tty not confirmed answer=garbage"),
 ("tty_confirm_timeout", "", {"TTY_DELAY_S":"20"}, RECOVERY, "tty confirm timeout"),
 ("confirm_after_deadline", "", {"CONFIRM_WAIT_S":"2", "TTY_DELAY_S":"0.8"}, RECOVERY, "tty confirm timeout"),
]

@needs_busybox
@pytest.mark.parametrize("name,mode,env,tail,message", C3_ROWS, ids=[r[0] for r in C3_ROWS])
def test_c3_rows(tmp_path, name, mode, env, tail, message):
    if tail == BACKOFF:
        env = {**env, "STUB_TIME_SCALE": "3"}
    assert_fails(run_smoke(tmp_path, mode, env=env, tail=CORE + tail), message)

@needs_busybox
def test_confirm_late_inside_deadline(tmp_path):
    result = run_smoke(tmp_path, tail=CORE + RECOVERY, env={"CONFIRM_WAIT_S":"10", "TTY_DELAY_S":"0.4"})
    assert result.returncode == 0 and out_has_once(result, "RECOVERY_STOP_FLAG PASS")
    assert out_has_once(result, "RECOVERY_TTY PASS")

@needs_busybox
def test_late_fail_full_flow(tmp_path):
    result = run_smoke(tmp_path, "spawn_socket_left", env={"STUB_TIME_SCALE":"3"})
    assert_fails(result, "spawn socket left after stop")




PERSISTENCE_FAILURES = [
    ("registry_persistence_db_mode", "registry_db_file_mode", "registry database owner or mode mismatch"),
    ("registry_db_directory_mode", "registry_db_dir_mode", "registry database directory owner or mode mismatch"),
    ("registry_set_failed", "registry_set_failed", "alboxregctl set failed"),
    ("registry_get_failed", "registry_get_failed", "alboxregctl root get failed"),
    ("registry_value_missing", "registry_value_missing", "alboxregctl root get failed"),
    ("registry_ownership_changed", "registry_ownership_changed", "registry database ownership changed"),
]

@needs_busybox
@pytest.mark.parametrize("name,mode,message", PERSISTENCE_FAILURES, ids=[x[0] for x in PERSISTENCE_FAILURES])
def test_registry_persistence_failure_rows(tmp_path, name, mode, message):
    assert_fails(run_smoke(tmp_path, mode, tail=CORE + "; check_registry_persistence"), message)

@needs_busybox
def test_registry_get_without_service_refusal(tmp_path):
    result = run_smoke(tmp_path, "registry_get_without_service", tail=CORE + "; check_no_start_cycle")
    assert_fails(result, "registry get succeeded without service")

@needs_busybox
def test_registry_read_value_without_dispatcher(tmp_path):
    result = run_smoke(tmp_path, "registry_value_missing", tail=CORE + "; check_no_start_cycle")
    assert_fails(result, "registry value changed without dispatcher")

@needs_busybox
def test_corrupt_registry_bytes_preserved(tmp_path):
    result = run_smoke(tmp_path, "registry_mutates_corrupt", tail=CORE + "; check_no_fallback")
    assert_fails(result, "corrupt registry bytes changed")


NEW_DEFENSIVE = [
    "$id manifest command mismatch", "$id icon missing",
    "system launcher preference mismatch", "spawn.table alpha entry missing",
    "spawn.table second entry missing", "smoke observer in production spawn.table",
    "dispatcher snapshot has no launcher", "dispatcher list ids mismatch: $ids",
    "second test app count is not one", "second test app already running",
    "second app uid mismatch", "second app /proc exe mismatch",
    "alpha test app started without input", "compositor presentation for second app missing",
    "uinput helper failed: $out", "physical key input timeout",
    "dispatcher activate was refused", "dispatcher did not activate second app",
    "uinput helper failed: cannot create command dir",
    "uinput helper failed: cannot write $step",
]


def test_every_refusal_has_row():
    rows = [r[2] for r in NEW_FAULTS] + [r[1] for r in LAUNCHER_ROWS] + ["scratch spawn table rewrite failed", "dispatcher stop was refused", "dispatcher probe timed out: $*", "dispatcher probe failed: $*", "dispatcher probe timed out: activate com.albox.app.second-test", "dispatcher probe failed: activate com.albox.app.second-test", "dispatcher activate timed out: com.albox.app.second-test"] + [r[-1] for r in C2_ROWS] + [r[2] for r in FAILURES] + [r[-1] for r in C3_ROWS] + [p[4] for p in PREFLIGHT] + [p[4] for p in PERMISSION] + [r[1] for r in STOCK_ROWS] + [x[2] for x in PERSISTENCE_FAILURES] + NEW_DEFENSIVE + [FIXTURE_RUNNING, "registry get succeeded without service", "corrupt registry bytes changed", "obsolete service socket present", "registry value changed without dispatcher", "unexpected production stop flag", "survived broker exit", "exited zero after broker loss", "compositor DRM fd remains after exit", "invalid SKIP_HUMAN_RECOVERY switch", "compositor not alive before SIGKILL"] + [r[1] for r in UINPUT_HOLD_ROWS]
    texts = ["\0".join((r,) if isinstance(r, str) else r) for r in rows]
    unmatched = [t for t, frags in refusal_fragments() if frags and not any(all(f in x for f in frags) for x in texts)]
    # A supervisor returned nonzero with all owned children gone, or returned
    # zero while retaining an owned live stub, cannot be produced by its real
    # wait/exit contract. Keep these defensive refusals as explicit exceptions.
    uninjectable = {"supervisor exit nonzero", "supervisor stub leaked: $n"}
    assert set(unmatched) <= uninjectable, unmatched


def test_debug_keys_device_is_invisible_to_the_smoke_input_pattern() -> None:
    script = SCRIPT.read_text()
    source = (RECIPE_DIR / "files/launcher-smoke-input.c").read_text()
    pattern = re.search(r'\^BOARD_INPUT_DEVICE_ADDED name=\\"albox-smoke-keys\\" sysname=\$UINPUT_DEV keyboard=true\$', script)
    assert pattern, "smoke_graphics_z8.sh must keep matching the albox-smoke-keys device only"
    regex = re.compile(r'^BOARD_INPUT_DEVICE_ADDED name="albox-smoke-keys" sysname=event9 keyboard=true$')
    assert regex.search('BOARD_INPUT_DEVICE_ADDED name="albox-smoke-keys" sysname=event9 keyboard=true')
    assert not regex.search('BOARD_INPUT_DEVICE_ADDED name="albox-debug-keys" sysname=event9 keyboard=true')
    assert '"albox-debug-keys"' in source and '"albox-smoke-keys"' in source


def test_debug_capable_marker_only_in_smoke_tools_package() -> None:
    recipes = sorted((ROOT / "meta-albox").rglob("*.bb"))
    marker_users = [p.name for p in recipes if "/etc/albox/debug-capable" in p.read_text()]
    assert marker_users == ["albox-launcher-fixture_0.1.0.bb"]
    fixture = (RECIPE_DIR / "albox-launcher-fixture_0.1.0.bb").read_text()
    files_line = re.search(r'^FILES:albox-launcher-smoke-tools = "(.*)"$', fixture, re.M).group(1)
    assert "/etc/albox/debug-capable" in files_line.split()
    pullers = [p.name for p in recipes if "albox-launcher-smoke-tools" in p.read_text() and p != RECIPE_DIR / "albox-launcher-fixture_0.1.0.bb"]
    assert pullers == ["albox-image-graphics.bb"]
    supervise = SUPERVISE.read_text()
    assert "/etc/albox/debug-capable" in supervise
