from __future__ import annotations

import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import time
import sys
import textwrap
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

LAYER = Path(__file__).resolve().parents[3]
RECIPE_DIR = Path(__file__).resolve().parents[1]
RECIPE = RECIPE_DIR / "albox-launcher-fixture_0.1.0.bb"
GENERATOR = LAYER / "files/generate-spawn-table.py"
SPAWN_CLASS = LAYER / "classes/albox-spawn-table.bbclass"


def write_app(apps: Path, dirname: str, app_id: str, command: str) -> None:
    app = apps / dirname
    app.mkdir(parents=True)
    (app / "app.toml").write_text(
        f'id = "{app_id}"\nname = "{app_id}"\ncommand = "{command}"\n'
    )


def test_pinned_dispatcher_revision() -> None:
    text = RECIPE.read_text()
    assert 'SRCREV = "de271d9f2605ff096d4cf2bc00b6e8c48ac4a118"' in text
    assert "file://session.toml" not in text
    assert not (RECIPE_DIR / "files/session.toml").exists()
    assert "/usr/apps/com.albox.app.launcher-fixture" in text


def test_spawn_table_matches_spawn_core_format(tmp_path: Path) -> None:
    apps = tmp_path / "usr/apps"
    write_app(apps, "com.albox.app.launcher-fixture", "com.albox.app.launcher-fixture", "/usr/apps/com.albox.app.launcher-fixture/run --demo")
    write_app(apps, "com.albox.app.alpha-app", "com.albox.app.alpha-app", "/usr/apps/com.albox.app.alpha-app/start arg")
    output = tmp_path / "etc/albox-dispatch/spawn.table"
    result = subprocess.run(
        [sys.executable, str(GENERATOR), str(apps), str(output)], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    assert output.read_text() == (
        "com.albox.app.alpha-app\t/usr/apps/com.albox.app.alpha-app/start\targ\n"
        "com.albox.app.launcher-fixture\t/usr/apps/com.albox.app.launcher-fixture/run\t--demo\n"
    )
    assert output.stat().st_mode & 0o777 == 0o644

    (apps / "com.albox.app.launcher-fixture/app.toml").write_text(
        'id = "different-id"\nname = "Mismatch"\n'
        'command = "/usr/apps/com.albox.app.launcher-fixture/run"\n'
    )
    failed = subprocess.run(
        [sys.executable, str(GENERATOR), str(apps), str(output)], capture_output=True, text=True
    )
    assert failed.returncode != 0
    assert "must match directory com.albox.app.launcher-fixture" in failed.stderr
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
    write_app(apps, "com.albox.app.launcher-fixture", "com.albox.app.launcher-fixture", "/usr/apps/com.albox.app.launcher-fixture/run")
    write_app(apps, "com.albox.app.alpha-app", "com.albox.app.alpha-app", "/usr/apps/com.albox.app.alpha-app/start")
    run_rootfs_task(tmp_path / "image")
    table = tmp_path / "image/etc/albox-dispatch/spawn.table"
    assert table.read_text() == (
        "com.albox.app.alpha-app\t/usr/apps/com.albox.app.alpha-app/start\n"
        "com.albox.app.launcher-fixture\t/usr/apps/com.albox.app.launcher-fixture/run\n"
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
    write_app(apps, "com.albox.app.alpha-app", "wrong-id", "/usr/apps/com.albox.app.alpha-app/start")
    with pytest.raises(FatalError, match="must match directory com.albox.app.alpha-app"):
        run_rootfs_task(tmp_path / "image")


def test_recipe_and_class_wiring_and_no_old_launcher() -> None:
    recipe = RECIPE.read_text()
    spawn_class = SPAWN_CLASS.read_text()
    assert "/etc/albox-dispatch/spawn.table" not in recipe
    assert "etc/albox-dispatch/spawn.table" in spawn_class
    assert "etc/" + "albox/spawn.table" not in spawn_class
    assert "ROOTFS_POSTPROCESS_COMMAND:append" in spawn_class
    assert "do_rootfs[file-checksums]" in spawn_class
    all_files = [path for path in RECIPE_DIR.rglob("*") if path.is_file()]
    relative_names = [path.relative_to(RECIPE_DIR).as_posix() for path in all_files]
    assert not any("albox-launcher-sgc" in name for name in relative_names)
    assert not any(Path(name).name in {"albox-launcher", "launcher"} for name in relative_names)
    print("FIXTURE_NOT_OLD_LAUNCHER PASS")


def parse_dispatcher_manifest(text: str) -> dict[str, object]:
    """Strictly model catalog.rs AppManifest with serde(deny_unknown_fields)."""
    manifest = tomllib.loads(text)
    allowed = {"id", "name", "icon", "command", "preferences"}
    unknown = set(manifest) - allowed
    if unknown:
        field = sorted(unknown)[0]
        raise ValueError(f"unknown field `{field}`")
    required = {"id", "name", "icon", "command"}
    missing = required - set(manifest)
    if missing:
        raise ValueError(f"missing field `{sorted(missing)[0]}`")
    for field in required:
        if not isinstance(manifest[field], str):
            raise ValueError(f"field `{field}` must be a string")
    if "preferences" in manifest and not isinstance(manifest["preferences"], dict):
        raise ValueError("field `preferences` must be a table")
    return manifest


def test_shipped_manifest_matches_dispatcher_schema() -> None:
    manifest_path = RECIPE_DIR / "files/app.toml"
    manifest = parse_dispatcher_manifest(manifest_path.read_text())
    assert {"id", "name", "icon", "command"} <= set(manifest)
    # Match AppManifest's serde(deny_unknown_fields) schema; TOML accepts the
    # same primitive/container values represented by this manifest.
    assert isinstance(manifest["id"], str)
    assert manifest["id"] == "com.albox.app.launcher-fixture"
    assert isinstance(manifest["name"], str)
    assert isinstance(manifest["icon"], str)
    assert isinstance(manifest["command"], str)
    if "preferences" in manifest:
        assert isinstance(manifest["preferences"], dict)

    # AppManifest uses deny_unknown_fields; this is the exact rejection that
    # broke the shipped fixture before the version field was removed.
    rejected = manifest_path.read_text() + '\nversion = "0.1.0"\n'
    with pytest.raises(ValueError, match="unknown field `version`"):
        parse_dispatcher_manifest(rejected)
    print("FIXTURE_MANIFEST_SCHEMA PASS")


def test_spawn_generator_combined_graphics_layout(tmp_path: Path) -> None:
    apps = tmp_path / "usr/apps"
    write_app(apps, "com.albox.app.launcher", "com.albox.app.launcher", "/usr/apps/com.albox.app.launcher/albox-launcher")
    write_app(apps, "com.albox.app.alpha-test", "com.albox.app.alpha-test", "/usr/apps/com.albox.app.alpha-test/alpha-test")
    write_app(apps, "com.albox.app.second-test", "com.albox.app.second-test", "/usr/apps/com.albox.app.second-test/second-test")
    launcher_dir = apps / "com.albox.app.launcher"
    for helper in ("launcher-smoke-wrapper", "launcher-smoke-probe", "launcher-smoke-input"):
        (launcher_dir / helper).write_text("")
    (launcher_dir / ".debug").mkdir()
    output = tmp_path / "etc/albox-dispatch/spawn.table"
    result = subprocess.run([sys.executable, str(GENERATOR), str(apps), str(output)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert output.read_text() == (
        "com.albox.app.alpha-test\t/usr/apps/com.albox.app.alpha-test/alpha-test\n"
        "com.albox.app.launcher\t/usr/apps/com.albox.app.launcher/albox-launcher\n"
        "com.albox.app.second-test\t/usr/apps/com.albox.app.second-test/second-test\n"
    )
    bad = apps / "com.albox.app.launcher-fixture/.debug"
    bad.mkdir(parents=True)
    (bad / "launcher-fixture").write_text("")
    failed = subprocess.run([sys.executable, str(GENERATOR), str(apps), str(output)], capture_output=True, text=True)
    assert failed.returncode != 0


def test_spawn_generator_rejects_legacy_and_malformed_ids(tmp_path: Path) -> None:
    apps = tmp_path / "apps"
    for invalid in ("launcher-fixture", "com.albox.app.bad_name", "com.albox.app.", "com.albox.app.UPPER"):
        app = apps / invalid
        app.mkdir(parents=True)
        (app / "app.toml").write_text(f'id = "{invalid}"\ncommand = "/usr/apps/{invalid}/run"\n')
        result = subprocess.run([sys.executable, str(GENERATOR), str(apps), str(tmp_path / "table")], capture_output=True, text=True)
        assert result.returncode != 0
        (app / "app.toml").unlink()
        app.rmdir()


def test_smoke_apps_and_helpers_are_packaged() -> None:
    recipe = RECIPE.read_text()
    wrapper = (RECIPE_DIR / "files/launcher-smoke-wrapper.c").read_text()
    image = (LAYER / "recipes-core/images/albox-image-graphics.bb").read_text()
    assert 'PACKAGE_DEBUG_SPLIT_STYLE = "debug-file-directory"' in recipe
    assert '#define ALBOX_LAUNCHER_PATH "/usr/apps/com.albox.app.launcher/albox-launcher"' in wrapper
    for name in ("alpha-test.toml", "second-test.toml", "launcher-smoke-wrapper.c",
                 "launcher-smoke-probe.c", "launcher-smoke-input.c"):
        assert f"file://{name}" in recipe
    assert "albox-launcher-smoke-apps albox-launcher-smoke-tools" in image
    assert "albox-launcher-fixture" not in image
    for package in ("albox-launcher-smoke-apps", "albox-launcher-smoke-tools"):
        assert f"PACKAGES =+ " in recipe and package in recipe
        assert f"FILES:{package} =" in recipe
    for app_id, tool in (("com.albox.app.alpha-test", "alpha-test"), ("com.albox.app.second-test", "second-test")):
        manifest = tomllib.loads((RECIPE_DIR / "files" / f"{tool}.toml").read_text())
        assert manifest == {
            "id": app_id,
            "name": f"{tool.split('-')[0].title()} Test",
            "icon": "icon.svg",
            "command": f"/usr/apps/{app_id}/{tool}",
        }
    print("SMOKE_APPS_PACKAGED PASS")


def compile_helper(source: Path, output: Path, define: str | None = None) -> None:
    command = ["gcc", "-O2", "-Wall", "-Wextra"]
    if define:
        command.append(define)
    command += ["-o", str(output), str(source)]
    subprocess.run(command, check=True)


def test_observer_exec_preserves_fd3_and_logs_only_in_owned_path(tmp_path: Path) -> None:
    files = RECIPE_DIR / "files"
    target_source = tmp_path / "target.c"
    target_source.write_text(
        "#include <stdio.h>\n#include <stdlib.h>\n#include <sys/socket.h>\n#include <unistd.h>\n"
        "int main(void){int type=0;socklen_t n=sizeof(type);"
        "if(getsockopt(3,SOL_SOCKET,SO_TYPE,&type,&n)!=0)return 2;"
        "printf(\"CHILD_ENV WAYLAND_SOCKET=%s ALBOX_WAYLAND_SMOKE=%s FD3_TYPE=%d\\n\","
        "getenv(\"WAYLAND_SOCKET\"),getenv(\"ALBOX_WAYLAND_SMOKE\"),type);"
        "fprintf(stderr,\"CHILD_STDERR\\n\");fflush(stdout);fflush(stderr);sleep(5);return 0;}\n")
    target = tmp_path / "target"
    compile_helper(target_source, target)
    observer = tmp_path / "observer"
    compile_helper(files / "launcher-smoke-wrapper.c", observer, f'-DALBOX_LAUNCHER_PATH="{target}"')
    for source in ("launcher-smoke-probe.c", "launcher-smoke-input.c"):
        subprocess.run(["gcc", "-O2", "-Wall", "-Wextra", "-fsyntax-only", str(files / source)], check=True)

    log = tmp_path / "owned.log"
    log.write_text("")
    log.chmod(0o600)
    reader, writer = socket.socketpair()
    pid = os.fork()
    if pid == 0:
        os.close(reader.fileno())
        os.dup2(writer.fileno(), 3)
        os.close(writer.fileno())
        os.execve(str(observer), [str(observer), str(log)],
                  {"WAYLAND_SOCKET": "3", "ALBOX_WAYLAND_SMOKE": "1"})
    os.close(writer.fileno())
    try:
        deadline = time.monotonic() + 10
        while "CHILD_STDERR" not in log.read_text() and time.monotonic() < deadline:
            time.sleep(0.05)
        text = log.read_text()
        assert "CHILD_ENV WAYLAND_SOCKET=3 ALBOX_WAYLAND_SMOKE=1 FD3_TYPE=1" in text, text
        assert "CHILD_STDERR" in text, text
        assert os.readlink(f"/proc/{pid}/exe") == str(target)
    finally:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        os.waitpid(pid, 0)
        reader.close()

    link = tmp_path / "linked.log"
    link.symlink_to(log)
    assert subprocess.run([str(observer), str(link)], capture_output=True).returncode == 2
    assert subprocess.run([str(observer), "relative.log"], capture_output=True).returncode == 2
    bad_mode = tmp_path / "bad-mode.log"
    bad_mode.write_text("")
    bad_mode.chmod(0o644)
    assert subprocess.run([str(observer), str(bad_mode)], capture_output=True).returncode == 2
    print("OBSERVER_EXEC_INTEGRATION PASS")


def extract_do_compile_append() -> str:
    recipe = RECIPE.read_text()
    match = re.search(r"^do_compile:append\(\) \{\n(.*?)^\}", recipe, re.M | re.S)
    assert match, "recipe must define do_compile:append()"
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
                f"-fdebug-prefix-map={builddir}=/usr/src/debug/albox-launcher-fixture/0.1.0 "
                f"-fmacro-prefix-map={builddir}=/usr/src/debug/albox-launcher-fixture/0.1.0"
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
    body = extract_do_compile_append()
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


def test_uinput_helper_cli_validation(tmp_path: Path) -> None:
    helper = tmp_path / "launcher-smoke-input"
    compile_helper(RECIPE_DIR / "files/launcher-smoke-input.c", helper)

    res = subprocess.run([str(helper), "--bogus"], capture_output=True, text=True)
    assert res.returncode == 2 and "usage:" in res.stderr

    res = subprocess.run([str(helper), "--hold"], capture_output=True, text=True)
    assert res.returncode == 2 and "usage:" in res.stderr

    res = subprocess.run([str(helper), "--hold", "relative/dir"], capture_output=True, text=True)
    assert res.returncode == 2 and "must be an absolute path" in res.stderr

    bad_mode = tmp_path / "cmd-bad-mode"
    bad_mode.mkdir(mode=0o755)
    bad_mode.chmod(0o755)
    res = subprocess.run([str(helper), "--hold", str(bad_mode)], capture_output=True, text=True)
    assert res.returncode == 2 and "mode must be 0700" in res.stderr

    link_dir = tmp_path / "cmd-link"
    good_dir = tmp_path / "cmd-good"
    good_dir.mkdir(mode=0o700)
    good_dir.chmod(0o700)
    link_dir.symlink_to(good_dir)
    res = subprocess.run([str(helper), "--hold", str(link_dir)], capture_output=True, text=True)
    assert res.returncode == 2 and "must not contain symlinks" in res.stderr
    print("UINPUT_HELPER_CLI_VALIDATION PASS")


# ---- --serve mode (standing debug key helper) ---------------------------

SERVE_VOCAB = {
    "Up": 103, "Down": 108, "Left": 105, "Right": 106, "Enter": 28, "Ok": 28,
    "Back": 1, "Esc": 1, "Home": 102, "Menu": 139, "M": 50,
}
EVENT_SIZE = struct.calcsize("llHHi")


def build_serve_helper(tmp_path: Path) -> SimpleNamespace:
    """Compile the helper for the host: no /dev/uinput, no udev, log dir owned by us."""
    base = tmp_path / "serve"
    keys_dir = base / "keys"
    log_dir = base / "dbg"
    keys_dir.mkdir(parents=True, mode=0o700)
    keys_dir.chmod(0o700)
    log_dir.mkdir(mode=0o755)
    log_dir.chmod(0o755)
    uinput = base / "uinput.out"
    uinput.write_bytes(b"")
    fifo = keys_dir / "keys.fifo"
    os.mkfifo(fifo, 0o600)
    binary = base / "launcher-smoke-input"
    subprocess.run(
        ["gcc", "-O2", "-Wall", "-Wextra", "-DKEYS_HOST_TEST",
         f'-DKEYS_UINPUT_PATH="{uinput}"', f'-DKEYS_LOG_DIR="{log_dir}"',
         "-o", str(binary), str(RECIPE_DIR / "files/launcher-smoke-input.c")],
        check=True, capture_output=True,
    )
    return SimpleNamespace(binary=binary, keys_dir=keys_dir, log_dir=log_dir, uinput=uinput,
                           fifo=fifo, log=log_dir / "keys.log")


def precreate_keys_log(env: SimpleNamespace, mode: int = 0o600) -> None:
    env.log.write_text("")
    env.log.chmod(mode)


def start_serve(env: SimpleNamespace) -> subprocess.Popen:
    proc = subprocess.Popen([str(env.binary), "--serve", str(env.fifo)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    deadline = time.monotonic() + 5
    while not (env.keys_dir / "ready").exists():
        assert proc.poll() is None, proc.stderr.read()
        assert time.monotonic() < deadline, "helper never wrote ready"
        time.sleep(0.02)
    return proc


def send_tokens(env: SimpleNamespace, text: str) -> None:
    fd = os.open(env.fifo, os.O_WRONLY | os.O_NONBLOCK)
    try:
        os.write(fd, text.encode())
    finally:
        os.close(fd)


def read_events(env: SimpleNamespace) -> list[tuple[int, int, int]]:
    raw = env.uinput.read_bytes()
    assert len(raw) % EVENT_SIZE == 0
    events = []
    for off in range(0, len(raw), EVENT_SIZE):
        _, _, etype, code, value = struct.unpack("llHHi", raw[off:off + EVENT_SIZE])
        events.append((etype, code, value))
    return events


def wait_for(predicate, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "condition not reached"
        time.sleep(0.02)


def test_serve_vocabulary_table_matches_spec() -> None:
    source = (RECIPE_DIR / "files/launcher-smoke-input.c").read_text()
    body = source.split("static const struct key_name key_vocab[] = {", 1)[1].split("};", 1)[0]
    table = {name: int(code) for name, code in re.findall(r'\{"([A-Za-z]+)",\s*(\d+)\}', body)}
    assert table == SERVE_VOCAB


def test_serve_injects_vocabulary_and_logs(tmp_path: Path) -> None:
    env = build_serve_helper(tmp_path)
    precreate_keys_log(env)
    proc = start_serve(env)
    try:
        send_tokens(env, "gap=0 Up DOWN left\nRight enter OK back ESC home menu m key30 KEY255\n")
        names = ["Up", "Down", "Left", "Right", "Enter", "Ok", "Back", "Esc", "Home", "Menu", "M"]
        codes = [SERVE_VOCAB[n] for n in names] + [30, 255]
        wait_for(lambda: len(read_events(env)) >= 4 * len(codes))
        events = read_events(env)
        expected = []
        for code in codes:
            expected += [(1, code, 1), (0, 0, 0), (1, code, 0), (0, 0, 0)]
        assert events == expected
        lines = env.log.read_text().splitlines()
        assert re.fullmatch(r"KEYS_READY dev=event0 t_ms=\d+", lines[0]), lines[0]
        injects = [line for line in lines if line.startswith("KEYS_INJECT")]
        assert len(injects) == 2 * len(codes)
        assert re.fullmatch(r"KEYS_INJECT seq=1 key=Up code=103 state=press t_ms=\d+", injects[0]), injects[0]
        assert re.fullmatch(r"KEYS_INJECT seq=1 key=Up code=103 state=release t_ms=\d+", injects[1]), injects[1]
        assert re.fullmatch(r"KEYS_INJECT seq=12 key=key30 code=30 state=press t_ms=\d+", injects[-4]), injects[-4]
        stamps = [int(line.rsplit("t_ms=", 1)[1]) for line in lines]
        assert stamps == sorted(stamps)
        send_tokens(env, "quit\n")
        assert proc.wait(timeout=5) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def test_serve_bad_names_gap_and_quit(tmp_path: Path) -> None:
    env = build_serve_helper(tmp_path)
    precreate_keys_log(env)
    proc = start_serve(env)
    try:
        # unknown names, out-of-range raw codes and bad gaps are logged and skipped
        send_tokens(env, "gap=0 bogus key0 key256 key gap=2001 gap=x Up QUIT Down\n")
        assert proc.wait(timeout=5) == 0
        lines = env.log.read_text().splitlines()
        bad = [line.split(" t_ms=")[0] for line in lines if line.startswith("KEYS_BAD_NAME")]
        assert bad == ["KEYS_BAD_NAME name=bogus", "KEYS_BAD_NAME name=key0", "KEYS_BAD_NAME name=key256",
                       "KEYS_BAD_NAME name=key", "KEYS_BAD_NAME name=gap=2001", "KEYS_BAD_NAME name=gap=x"]
        # Up was injected, Down after quit was not
        assert [e for e in read_events(env) if e[0] == 1] == [(1, 103, 1), (1, 103, 0)]
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def test_serve_gap_and_sigterm(tmp_path: Path) -> None:
    env = build_serve_helper(tmp_path)
    precreate_keys_log(env)
    proc = start_serve(env)
    try:
        started = time.monotonic()
        send_tokens(env, "Up Down Left\n")
        wait_for(lambda: len(read_events(env)) >= 12)
        wait_for(lambda: len(env.log.read_text().splitlines()) >= 7)
        stamps = [int(line.rsplit("t_ms=", 1)[1]) for line in env.log.read_text().splitlines()
                  if "state=press" in line]
        # default 150 ms gap between keys
        assert stamps[1] - stamps[0] >= 140 and stamps[2] - stamps[1] >= 140, stamps
        assert time.monotonic() - started >= 0.28
        # a long gap is honoured and capped tokens are accepted up to 2000
        send_tokens(env, "gap=2000 Home\n")
        wait_for(lambda: len(read_events(env)) >= 16)
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=5) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def test_serve_log_rules_and_cap(tmp_path: Path) -> None:
    # no keys.log: nothing is created and injection still works
    env = build_serve_helper(tmp_path / "absent")
    proc = start_serve(env)
    try:
        send_tokens(env, "gap=0 Up\n")
        wait_for(lambda: len(read_events(env)) >= 4)
        assert not env.log.exists()
        send_tokens(env, "quit\n")
        assert proc.wait(timeout=5) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()

    # wrong mode and symlink: silent
    env = build_serve_helper(tmp_path / "mode")
    precreate_keys_log(env, mode=0o644)
    proc = start_serve(env)
    try:
        send_tokens(env, "gap=0 Up quit\n")
        assert proc.wait(timeout=5) == 0
        assert env.log.read_text() == ""
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    env = build_serve_helper(tmp_path / "link")
    target = env.log_dir / "target.log"
    target.write_text("")
    target.chmod(0o600)
    env.log.symlink_to(target)
    proc = start_serve(env)
    try:
        send_tokens(env, "gap=0 Up quit\n")
        assert proc.wait(timeout=5) == 0
        assert target.read_text() == ""
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()

    # cap: at most one DEBUG_LOG_CAP line, then silent
    env = build_serve_helper(tmp_path / "cap")
    precreate_keys_log(env)
    env.log.write_text("x" * 1048576)
    proc = start_serve(env)
    try:
        send_tokens(env, "gap=0 Up Down Left\n")
        wait_for(lambda: len(read_events(env)) >= 12)
        text = env.log.read_text()
        assert text.count("DEBUG_LOG_CAP") == 1, text[1048576:]
        assert re.fullmatch(r"DEBUG_LOG_CAP file=keys cap=1048576 t_ms=\d+\n", text[1048576:]), text[1048576:]
        # a fresh file at the same path restarts the counter
        env.log.unlink()
        precreate_keys_log(env)
        send_tokens(env, "gap=0 Right\n")
        wait_for(lambda: "KEYS_INJECT seq=4 key=Right" in env.log.read_text())
        send_tokens(env, "quit\n")
        assert proc.wait(timeout=5) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def test_serve_cap_drops_the_crossing_line(tmp_path: Path) -> None:
    cap = 1048576
    env = build_serve_helper(tmp_path)
    precreate_keys_log(env)
    env.log.write_text("x" * (cap - 10))
    proc = start_serve(env)
    try:
        send_tokens(env, "gap=0 Up Down\n")
        wait_for(lambda: len(read_events(env)) >= 8)
        time.sleep(0.2)
        data = env.log.read_bytes()
        tail = data[cap - 10:]
        # the first line (KEYS_READY) would cross the cap: dropped, marker instead
        assert b"KEYS_READY" not in tail and b"KEYS_INJECT" not in tail, tail
        assert data.count(b"DEBUG_LOG_CAP") == 1, tail
        assert re.fullmatch(rb"DEBUG_LOG_CAP file=keys cap=1048576 t_ms=\d+\n", tail), tail
        assert len(data) <= cap + len(tail)
        assert len(data) <= cap + 80
        send_tokens(env, "quit\n")
        assert proc.wait(timeout=5) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def test_serve_rejects_bad_fifo_paths(tmp_path: Path) -> None:
    env = build_serve_helper(tmp_path)
    run = lambda *args: subprocess.run([str(env.binary), "--serve", *args], capture_output=True, text=True, timeout=5)
    assert run("relative/fifo").returncode == 2
    regular = env.keys_dir / "plain"
    regular.write_text("")
    assert run(str(regular)).returncode == 2
    loose = tmp_path / "loose"
    loose.mkdir(mode=0o755)
    loose.chmod(0o755)
    os.mkfifo(loose / "keys.fifo", 0o600)
    res = run(str(loose / "keys.fifo"))
    assert res.returncode == 2 and "mode must be 0700" in res.stderr


def test_serve_device_name_and_existing_strings_unchanged() -> None:
    source = (RECIPE_DIR / "files/launcher-smoke-input.c").read_text()
    smoke = (LAYER / "recipes-core/images/tests/smoke_graphics_z8.sh").read_text()
    assert 'snprintf(setup.name, sizeof(setup.name), "albox-debug-keys");' in source
    assert 'snprintf(setup.name, sizeof(setup.name), "albox-smoke-keys");' in source
    assert "albox-debug-keys" != "albox-smoke-keys"
    pattern = re.search(r'BOARD_INPUT_DEVICE_ADDED name=\\"albox-smoke-keys\\"[^"]*', smoke)
    assert pattern, "smoke script must still match the albox-smoke-keys device"
    assert not re.search(pattern.group(0).replace('\\"', '"').replace("$UINPUT_DEV", "event9"),
                         'BOARD_INPUT_DEVICE_ADDED name="albox-debug-keys" sysname=event9 keyboard=true')
    # argc==1 and --hold success strings are byte-identical
    assert 'printf("BOARD_INPUT_KEY key=%s source=uinput\\n", label);' in source
    assert 'printf("READY dev=%s minor=%u\\n", event_name, minor);' in source
    assert 'fprintf(stderr, "usage: launcher-smoke-input [--hold <abs_cmd_dir> | --serve <abs_fifo_path>]\\n");' in source


def test_debug_capable_marker_packaging() -> None:
    recipe = RECIPE.read_text()
    assert "install -m 0644 /dev/null ${D}/etc/albox/debug-capable" in recipe
    files_line = re.search(r"^FILES:albox-launcher-smoke-tools = \"(.*)\"$", recipe, re.M).group(1)
    assert "/etc/albox/debug-capable" in files_line.split()
    for package in ("FILES:${PN}", "FILES:albox-launcher-smoke-apps"):
        line = re.search(rf"^{re.escape(package)} \+?= \"(.*)\"$", recipe, re.M).group(1)
        assert "/etc/albox" not in line
    owners = [p for p in LAYER.rglob("*.bb") if "debug-capable" in p.read_text()]
    assert owners == [RECIPE]
    essential = LAYER / "recipes-core/images/albox-image-essential.bb"
    assert "albox-launcher-smoke-tools" not in essential.read_text()
    for image in LAYER.rglob("albox-image-essential*"):
        assert "albox-launcher-smoke-tools" not in image.read_text()


def test_debug_keys_service_is_ready_before_the_compositor(tmp_path: Path) -> None:
    recipe = RECIPE.read_text()
    assert 'OPENRC_SERVICES:albox-launcher-smoke-tools = "albox-debug-keys"' in recipe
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
