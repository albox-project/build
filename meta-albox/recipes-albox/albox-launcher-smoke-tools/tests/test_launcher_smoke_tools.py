from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest

LAYER = Path(__file__).resolve().parents[3]
RECIPE_DIR = Path(__file__).resolve().parents[1]
RECIPE = RECIPE_DIR / "albox-launcher-smoke-tools_0.1.0.bb"
GENERATOR = LAYER / "files/generate-spawn-table.py"
SPAWN_CLASS = LAYER / "classes/albox-spawn-table.bbclass"


def write_app(apps: Path, dirname: str, app_id: str, *command: str) -> None:
    app = apps / dirname
    app.mkdir(parents=True)
    (app / "app.toml").write_text(
        f'id = "{app_id}"\nname = "{app_id}"\ncommand = {json.dumps(command)}\n'
    )


def test_spawn_table_matches_spawn_core_format(tmp_path: Path) -> None:
    apps = tmp_path / "usr/apps"
    write_app(apps, "com.albox.app.settings", "com.albox.app.settings", "/usr/apps/com.albox.app.settings/run", "--demo")
    write_app(apps, "com.albox.app.player", "com.albox.app.player", "/usr/apps/com.albox.app.player/start", "arg")
    output = tmp_path / "etc/albox-dispatch/spawn.table"
    result = subprocess.run(
        [sys.executable, str(GENERATOR), str(apps), str(output)], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert output.read_text() == (
        "com.albox.app.player\t/usr/apps/com.albox.app.player/start\targ\n"
        "com.albox.app.settings\t/usr/apps/com.albox.app.settings/run\t--demo\n"
    )
    assert output.stat().st_mode & 0o777 == 0o644

    (apps / "com.albox.app.settings/app.toml").write_text(
        'id = "different-id"\nname = "Mismatch"\n'
        'command = ["/usr/apps/com.albox.app.settings/run"]\n'
    )
    failed = subprocess.run(
        [sys.executable, str(GENERATOR), str(apps), str(output)], capture_output=True, text=True
    )
    assert failed.returncode != 0
    assert "must match directory com.albox.app.settings" in failed.stderr

    (apps / "com.albox.app.settings/app.toml").write_text(
        'id = "com.albox.app.settings"\ncommand = "/usr/apps/com.albox.app.settings/run"\n'
    )
    failed = subprocess.run(
        [sys.executable, str(GENERATOR), str(apps), str(output)], capture_output=True, text=True
    )
    assert failed.returncode != 0 and "invalid argv" in failed.stderr, "command must be a list"
    print("SPAWN_TABLE_MATCH PASS")


def load_rootfs_task():
    source = SPAWN_CLASS.read_text()
    match = re.search(r"^python albox_generate_spawn_table\(\) \{\n(.*?)^\}", source, re.M | re.S)
    assert match, "class must define albox_generate_spawn_table"
    body = textwrap.dedent(match.group(1))
    namespace: dict[str, object] = {}
    exec("def task(d):\n" + textwrap.indent(body, "    "), namespace)
    return namespace["task"]


class Data:
    def __init__(self, image_root: Path, generator: Path = GENERATOR):
        self.values = {"IMAGE_ROOTFS": str(image_root), "ALBOX_SPAWN_TABLE_GENERATOR": str(generator)}

    def getVar(self, key: str) -> str:
        return self.values[key]


class FatalError(Exception):
    pass


def run_rootfs_task(image_root: Path, *, fatal_on_error: bool = True) -> None:
    fake_bb = SimpleNamespace(fatal=lambda message: (_ for _ in ()).throw(FatalError(message)))
    task = load_rootfs_task()
    task.__globals__["bb"] = fake_bb
    task(Data(image_root))


def test_rootfs_class_generates_aggregate_table(tmp_path: Path) -> None:
    apps = tmp_path / "image/usr/apps"
    write_app(apps, "com.albox.app.settings", "com.albox.app.settings", "/usr/apps/com.albox.app.settings/run")
    write_app(apps, "com.albox.app.player", "com.albox.app.player", "/usr/apps/com.albox.app.player/start")
    run_rootfs_task(tmp_path / "image")
    table = tmp_path / "image/etc/albox-dispatch/spawn.table"
    assert table.read_text() == (
        "com.albox.app.player\t/usr/apps/com.albox.app.player/start\n"
        "com.albox.app.settings\t/usr/apps/com.albox.app.settings/run\n"
    )
    assert table.stat().st_mode & 0o777 == 0o644
    print("ROOTFS_SPAWN_TABLE_MULTI_APP PASS")


def test_rootfs_class_writes_empty_table_without_apps_dir(tmp_path: Path) -> None:
    image = tmp_path / "image"
    run_rootfs_task(image)
    table = image / "etc/albox-dispatch/spawn.table"
    assert table.read_text() == ""
    assert table.stat().st_mode & 0o777 == 0o644
    print("ROOTFS_SPAWN_TABLE_EMPTY PASS")


def test_rootfs_class_fails_on_mismatched_app_id(tmp_path: Path) -> None:
    apps = tmp_path / "image/usr/apps"
    write_app(apps, "com.albox.app.player", "wrong-id", "/usr/apps/com.albox.app.player/start")
    with pytest.raises(FatalError, match="must match directory com.albox.app.player"):
        run_rootfs_task(tmp_path / "image")


def test_recipe_and_class_wiring() -> None:
    recipe = RECIPE.read_text()
    spawn_class = SPAWN_CLASS.read_text()
    assert "/etc/albox-dispatch/spawn.table" not in recipe
    assert "etc/albox-dispatch/spawn.table" in spawn_class
    assert "etc/" + "albox/spawn.table" not in spawn_class
    assert "ROOTFS_POSTPROCESS_COMMAND:append" in spawn_class
    assert "do_rootfs[file-checksums]" in spawn_class
def test_spawn_generator_combined_graphics_layout(tmp_path: Path) -> None:
    apps = tmp_path / "usr/apps"
    write_app(apps, "com.albox.app.launcher", "com.albox.app.launcher", "/usr/apps/com.albox.app.launcher/albox-launcher")
    launcher_dir = apps / "com.albox.app.launcher"
    for helper in ("launcher-smoke-wrapper", "launcher-smoke-probe", "launcher-smoke-input"):
        (launcher_dir / helper).write_text("")
    (launcher_dir / ".debug").mkdir()
    output = tmp_path / "etc/albox-dispatch/spawn.table"
    result = subprocess.run([sys.executable, str(GENERATOR), str(apps), str(output)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert output.read_text() == (
        "com.albox.app.launcher\t/usr/apps/com.albox.app.launcher/albox-launcher\n"
    )
    bad = apps / "com.albox.app.settings/.debug"
    bad.mkdir(parents=True)
    (bad / "settings").write_text("")
    failed = subprocess.run([sys.executable, str(GENERATOR), str(apps), str(output)], capture_output=True, text=True)
    assert failed.returncode != 0


def test_spawn_generator_rejects_legacy_and_malformed_ids(tmp_path: Path) -> None:
    apps = tmp_path / "apps"
    for invalid in ("settings", "com.albox.app.bad_name", "com.albox.app.", "com.albox.app.UPPER"):
        app = apps / invalid
        app.mkdir(parents=True)
        (app / "app.toml").write_text(f'id = "{invalid}"\ncommand = ["/usr/apps/{invalid}/run"]\n')
        result = subprocess.run([sys.executable, str(GENERATOR), str(apps), str(tmp_path / "table")], capture_output=True, text=True)
        assert result.returncode != 0
        (app / "app.toml").unlink()
        app.rmdir()


def test_smoke_tools_are_packaged_without_test_apps() -> None:
    recipe = RECIPE.read_text()
    wrapper = (RECIPE_DIR / "files/launcher-smoke-wrapper.c").read_text()
    assert 'PACKAGE_DEBUG_SPLIT_STYLE = "debug-file-directory"' in recipe
    assert '#define ALBOX_LAUNCHER_PATH "/usr/apps/com.albox.app.launcher/albox-launcher"' in wrapper
    for name in ("launcher-smoke-wrapper.c", "launcher-smoke-probe.c", "launcher-smoke-input.c"):
        assert f"file://{name}" in recipe
    # The one test app is a vendor app the user installs, so nothing here is an app.
    assert "app.toml" not in recipe
    assert not list((RECIPE_DIR / "files").glob("*.toml"))
    print("SMOKE_TOOLS_PACKAGED PASS")


def extract_do_compile() -> str:
    recipe = RECIPE.read_text()
    match = re.search(r"^do_compile\(\) \{\n(.*?)^\}", recipe, re.M | re.S)
    assert match, "recipe must define do_compile()"
    return textwrap.dedent(match.group(1))


def run_helper_compile(
    body: str, workdir: Path, builddir: Path, *, missing_source: str | None = None
) -> subprocess.CompletedProcess[str]:
    workdir.mkdir(parents=True, exist_ok=True)
    builddir.mkdir(parents=True, exist_ok=True)
    sources = ("launcher-smoke-wrapper.c", "launcher-smoke-probe.c", "launcher-smoke-input.c")
    for name in sources:
        target = workdir / name
        if name == missing_source:
            target.unlink(missing_ok=True)
            continue
        shutil.copy2(RECIPE_DIR / "files" / name, target)
    env = os.environ.copy()
    env.update(
        {
            "WORKDIR": str(workdir),
            "B": str(builddir),
            "CC": "gcc -Wl,--hash-style=sysv -Wl,-z,norelro -Wl,-z,lazy",
            "CFLAGS": (
                "-O2 -g -fstack-protector-strong -D_FORTIFY_SOURCE=2 "
                "-Wformat -Wformat-security -Werror=format-security "
                f"-fdebug-prefix-map={builddir}=/usr/src/debug/albox-launcher-smoke-tools/0.1.0 "
                f"-fmacro-prefix-map={builddir}=/usr/src/debug/albox-launcher-smoke-tools/0.1.0"
            ),
            "LDFLAGS": "-Wl,-O1 -Wl,--hash-style=gnu -Wl,--as-needed -Wl,-z,relro,-z,now",
        }
    )
    return subprocess.run(
        ["sh", "-eu", "-c", body],
        cwd=builddir,
        env=env,
        capture_output=True,
        text=True,
    )


def inspect_helper_elf(elf: Path) -> tuple[str, str, bytes]:
    dynamic = subprocess.run(["readelf", "-d", str(elf)], capture_output=True, text=True, check=True).stdout
    segments = subprocess.run(["readelf", "-l", str(elf)], capture_output=True, text=True, check=True).stdout
    return dynamic, segments, elf.read_bytes()


def test_smoke_helper_compile_qa_flags_and_no_buildpaths(tmp_path: Path) -> None:
    assert "INSANE_SKIP" not in RECIPE.read_text()
    body = extract_do_compile()
    helpers = ("launcher-smoke-wrapper", "launcher-smoke-probe", "launcher-smoke-input")

    good_work = tmp_path / "good/work"
    good_build = tmp_path / "good/build"
    result = run_helper_compile(body, good_work, good_build)
    assert result.returncode == 0, result.stderr
    for name in helpers:
        elf = good_build / name
        assert elf.is_file(), f"missing compiled helper {elf}"
        dynamic, segments, raw = inspect_helper_elf(elf)
        assert "GNU_HASH" in dynamic, f"{name} missing GNU_HASH"
        assert "BIND_NOW" in dynamic, f"{name} missing BIND_NOW"
        assert "GNU_RELRO" in segments, f"{name} missing GNU_RELRO"
        assert str(tmp_path).encode() not in raw, f"{name} embeds build path {tmp_path}"

    # Red mutation (a): dropping ${LDFLAGS} must lose GNU_HASH, BIND_NOW, and GNU_RELRO.
    no_ldflags_body = body.replace("${LDFLAGS} ", "")
    assert no_ldflags_body != body
    red_a_build = tmp_path / "red-ldflags/build"
    red_a = run_helper_compile(no_ldflags_body, tmp_path / "red-ldflags/work", red_a_build)
    assert red_a.returncode == 0, red_a.stderr
    dynamic_a, segments_a, _ = inspect_helper_elf(red_a_build / "launcher-smoke-wrapper")
    assert "GNU_HASH" not in dynamic_a
    assert "BIND_NOW" not in dynamic_a
    assert "GNU_RELRO" not in segments_a

    # Red mutation (b): compiling directly from ${WORKDIR}/${tool}.c must embed tmp_path.
    direct_src_body = body.replace("-o ${B}/${tool} ${B}/${tool}.c", "-o ${B}/${tool} ${WORKDIR}/${tool}.c")
    assert direct_src_body != body
    red_b_build = tmp_path / "red-buildpath/build"
    red_b = run_helper_compile(direct_src_body, tmp_path / "red-buildpath/work", red_b_build)
    assert red_b.returncode == 0, red_b.stderr
    _, _, raw_b = inspect_helper_elf(red_b_build / "launcher-smoke-wrapper")
    assert str(tmp_path).encode() in raw_b

    # Red mutation (c): missing helper source must exit non-zero.
    red_c = run_helper_compile(
        body,
        tmp_path / "red-missing/work",
        tmp_path / "red-missing/build",
        missing_source="launcher-smoke-input.c",
    )
    assert red_c.returncode != 0
    print("SMOKE_HELPER_COMPILE_QA PASS")


def test_debug_capable_marker_packaging() -> None:
    recipe = RECIPE.read_text()
    assert "install -m 0644 /dev/null ${D}/etc/albox/debug-capable" in recipe
    files_line = re.search(r"^FILES:\$\{PN\} = \"(.*)\"$", recipe, re.M).group(1)
    assert "/etc/albox/debug-capable" in files_line.split()
    owners = [p for p in LAYER.rglob("*.bb") if "debug-capable" in p.read_text()]
    assert owners == [RECIPE]
    essential = LAYER / "recipes-core/images/albox-image-essential.bb"
    assert "albox-launcher-smoke-tools" not in essential.read_text()
    for image in LAYER.rglob("albox-image-essential*"):
        assert "albox-launcher-smoke-tools" not in image.read_text()


def test_debug_keys_service_is_ready_before_the_compositor(tmp_path: Path) -> None:
    recipe = RECIPE.read_text()
    assert 'OPENRC_SERVICES:${PN} = "albox-debug-keys"' in recipe
    keys = tmp_path / "albox-debug-keys"
    service = tmp_path / "albox-debug-keys.initd"
    source = (RECIPE_DIR / "files/albox-debug-keys.initd").read_text()
    service.write_text(source.replace("/run/albox-debug-keys", str(keys)))
    stubs = tmp_path / "stubs"
    waits = tmp_path / "waits"
    keys.mkdir()
    (keys / "ready").touch()  # left by an earlier run

    def start(sleep: str) -> subprocess.CompletedProcess:
        waits.write_text("")
        stubs.write_text(f"sleep() {{ echo wait >> '{waits}'; {sleep}; }}\n")
        return subprocess.run(
            ["busybox", "sh", str(LAYER / "recipes-init/openrc/tests/openrc_run.sh"), str(service), "start"],
            env={"PATH": "/usr/bin:/bin", "STUBS": str(stubs)}, capture_output=True, text=True, timeout=30)

    result = start(f"touch '{keys}/ready'")
    assert result.returncode == 0, result.stderr
    assert f"run /usr/apps/com.albox.app.launcher/launcher-smoke-input --serve {keys}/keys.fifo" in result.stdout
    assert waits.read_text() == "wait\n"
    assert (keys / "keys.fifo").is_fifo() and (keys / "keys.fifo").stat().st_mode & 0o777 == 0o600
    assert keys.stat().st_mode & 0o777 == 0o700
    # A keyboard that never gets ready must not keep the session down.
    result = start(":")
    assert result.returncode == 0, result.stderr
    assert len(waits.read_text().splitlines()) == 50


def test_smoke_probe_as_launch_and_frame_filtering(tmp_path: Path) -> None:
    import socket
    import struct
    import threading

    sock_path = tmp_path / "broker.sock"
    probe_bin = tmp_path / "launcher-smoke-probe"
    subprocess.run(
        ["cc", "-O2", "-Wall", "-Wextra", f'-DALBOX_SMOKE_BUS="{sock_path}"',
         "-o", str(probe_bin), str(RECIPE_DIR / "files/launcher-smoke-probe.c")],
        check=True,
    )

    def serve(hello_ok: bool, stray_req: bool, disp_ok: bool) -> tuple[threading.Thread, list[dict]]:
        received: list[dict] = []
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(sock_path))
        srv.listen(1)

        def send_frame(conn: socket.socket, obj: dict) -> None:
            data = json.dumps(obj, separators=(",", ":")).encode()
            conn.sendall(struct.pack("<I", len(data)) + data)

        def recv_frame(conn: socket.socket) -> dict:
            hdr = conn.recv(4)
            length = struct.unpack("<I", hdr)[0]
            buf = b""
            while len(buf) < length:
                buf += conn.recv(length - len(buf))
            return json.loads(buf)

        def worker() -> None:
            try:
                conn, _ = srv.accept()
                with conn:
                    hello = recv_frame(conn)
                    received.append(hello)
                    if not hello_ok:
                        send_frame(conn, {"version": {"major": 1, "minor": 1}, "id": 1, "kind": "error", "error": {"code": "permission_denied", "message": "bad uid"}})
                        return
                    send_frame(conn, {"version": {"major": 1, "minor": 1}, "id": 1, "kind": "reply", "payload": {"id": hello["payload"]["id"]}})
                    req = recv_frame(conn)
                    received.append(req)
                    if stray_req:
                        send_frame(conn, {"version": {"major": 1, "minor": 1}, "id": 2, "kind": "request", "op": "list_clients", "payload": {}})
                    if disp_ok:
                        send_frame(conn, {"version": {"major": 1, "minor": 1}, "id": 2, "kind": "reply", "payload": {"ok": True}})
                    else:
                        send_frame(conn, {"version": {"major": 1, "minor": 1}, "id": 2, "kind": "error", "error": {"code": "permission_denied", "message": "caller not allowed"}})
            finally:
                srv.close()
                sock_path.unlink(missing_ok=True)

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        return t, received

    # Default invocation uses root
    t, rec = serve(hello_ok=True, stray_req=False, disp_ok=True)
    res = subprocess.run([str(probe_bin), "list"], capture_output=True, text=True, timeout=5)
    t.join(timeout=5)
    assert res.returncode == 0, res.stderr
    assert rec[0]["payload"]["id"] == "root"
    assert rec[1]["op"] == "list"

    # --as + launch + stray incoming request with id=2
    t, rec = serve(hello_ok=True, stray_req=True, disp_ok=True)
    res = subprocess.run(
        [str(probe_bin), "--as", "com.albox.system.compositor", "launch", "org.freedesktop.kmscube"],
        capture_output=True, text=True, timeout=5,
    )
    t.join(timeout=5)
    assert res.returncode == 0, res.stderr
    assert rec[0]["payload"]["id"] == "com.albox.system.compositor"
    assert rec[1]["op"] == "launch"
    assert rec[1]["payload"] == {"id": "org.freedesktop.kmscube"}
    assert '"kind":"reply"' in res.stdout

    # hello refused
    t, _ = serve(hello_ok=False, stray_req=False, disp_ok=False)
    res = subprocess.run([str(probe_bin), "list"], capture_output=True, text=True, timeout=5)
    t.join(timeout=5)
    assert res.returncode == 2
    assert "hello refused" in res.stderr
    assert "permission_denied" in res.stderr

    # dispatcher refused
    t, _ = serve(hello_ok=True, stray_req=False, disp_ok=False)
    res = subprocess.run(
        [str(probe_bin), "--as", "com.albox.system.compositor", "stop", "org.freedesktop.kmscube"],
        capture_output=True, text=True, timeout=5,
    )
    t.join(timeout=5)
    assert res.returncode == 2
    assert "dispatcher refused request" in res.stderr
    assert "hello refused" not in res.stderr
    assert "caller not allowed" in res.stderr

    # Invalid --as and missing launch arg
    assert subprocess.run([str(probe_bin), "--as", "BAD ID", "list"], capture_output=True).returncode == 2
    assert subprocess.run([str(probe_bin), "launch"], capture_output=True).returncode == 2
