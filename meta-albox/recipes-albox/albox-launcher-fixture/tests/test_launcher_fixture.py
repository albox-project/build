from __future__ import annotations

import os
import re
import shutil
import subprocess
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
