from pathlib import Path
import os
import re
import stat
import subprocess
import tempfile
import tomllib
import pytest

ROOT = Path(__file__).resolve().parents[4]
IMAGE = ROOT / "meta-albox/recipes-core/images/albox-image-graphics.bb"
ESSENTIAL = ROOT / "meta-albox/recipes-core/images/albox-image-essential.bb"
SIMPLE = ROOT / "meta-albox/recipes-core/images/albox-image-simple-graphics.bb"
SIMPLE_COMMON = SIMPLE.with_name("albox-image-simple-graphics-common.inc")
SGC_RECIPE = ROOT / "meta-albox/recipes-graphics/simple-graphics-controller/simple-graphics-controller_0.3.0.bb"
DISTRO = ROOT / "meta-albox/conf/distro/albox.conf"
COMPOSITOR = ROOT / "meta-albox/recipes-albox/albox-compositor/albox-compositor_0.1.0.bb"
CRATES = COMPOSITOR.with_name('albox-compositor-crates.inc')
COMMIT = '546b6b9e18dd94009919572b34706e7a62e69f6e'

def test_graphics_image_composition():
	text = IMAGE.read_text()
	assert "require recipes-core/images/albox-image-essential.bb" in text
	for package in ("albox-dispatcher", "albox-compositor", "albox-launcher", "albox-session-init", "albox-install", "albox-syslog", "albox-clock"):
		assert package in text
	# Vendor apps are installed on the box, never built into the image.
	assert "com.albox.app." not in text.split("ALBOX_BOOT_LAUNCHER_APP_ID")[0]
	assert "albox-" + "man" + "aged-init" not in text
	assert "inherit albox-spawn-table" in text
	assert "albox-launcher-sgc" not in text
	assert "fake-registry" not in text
	print("NO_OLD_LAUNCHER_IN_GRAPHICS PASS")


def test_graphics_image_installs_smoke_tools_but_no_test_apps():
	line = next(line for line in IMAGE.read_text().splitlines()
	            if line.startswith("IMAGE_INSTALL:append"))
	packages = line.split('"')[1].split()
	for package in ("albox-launcher", "albox-launcher-smoke-tools"):
		assert package in packages
	assert "albox-launcher-smoke-apps" not in packages
	assert "squashfs" not in packages and "ext4" not in packages
	print("SMOKE_TOOLS_IN_GRAPHICS PASS")

def graphics_script():
	text = IMAGE.read_text()
	match = re.search(r"^ALBOX_GRAPHICS_SUID_STRIP = \"([^\"]+)\"$", text, re.M)
	body = re.search(r"albox_graphics_strip_privilege_bits\(\) \{\n(.*?)\n\}", text, re.S)
	assert match and body
	assert "ROOTFS_POSTPROCESS_COMMAND:prepend = \"albox_graphics_strip_privilege_bits; \"" in text
	assert "ROOTFS_POSTPROCESS_COMMAND:append = \"albox_graphics_strip_privilege_bits" not in text
	script = "bbfatal() { echo \"$*\" >&2; exit 1; }\nalbox_graphics_strip_privilege_bits() {\n" + body.group(1) + "\n}\nalbox_graphics_strip_privilege_bits\n"
	return match.group(1), script

def make_tree(root, rogue=False):
	(root / "bin").mkdir(parents=True)
	(root / "usr/bin").mkdir(parents=True)
	for name, mode in (("bin/busybox.suid", 0o4755), ("usr/bin/passwd.shadow", 0o6755), ("usr/bin/tool", 0o755)):
		path = root / name
		path.write_text("x")
		path.chmod(mode)
	(root / "bin/busybox-link").symlink_to("busybox.suid")
	if rogue:
		path = root / "usr/bin/rogue"
		path.write_text("x")
		path.chmod(0o4755)

def run_strip(root, listed, script, path=None):
	env = dict(os.environ, IMAGE_ROOTFS=str(root), ALBOX_GRAPHICS_SUID_STRIP=listed)
	if path is not None:
		env["PATH"] = path
	return subprocess.run(["/bin/sh", "-c", script], env=env, capture_output=True, text=True)

def test_graphics_image_strips_privilege_bits():
	listed, script = graphics_script()
	with tempfile.TemporaryDirectory() as temp:
		root = Path(temp)
		make_tree(root)
		result = run_strip(root, listed, script)
		assert result.returncode == 0, result.stderr
		for name in ("bin/busybox.suid", "usr/bin/passwd.shadow", "usr/bin/tool"):
			assert stat.S_IMODE((root / name).stat().st_mode) == 0o755
		assert (root / "bin/busybox-link").is_symlink()
	with tempfile.TemporaryDirectory() as temp:
		root = Path(temp)
		make_tree(root, rogue=True)
		result = run_strip(root, listed, script)
		assert result.returncode != 0 and "usr/bin/rogue" in result.stderr
	with tempfile.TemporaryDirectory() as temp:
		root = Path(temp)
		make_tree(root)
		stub = root / "stubbin"
		stub.mkdir()
		chmod = stub / "chmod"
		chmod.write_text("#!/bin/sh\nexit 0\n")
		chmod.chmod(0o755)
		path = str(stub) + ":" + os.environ["PATH"]
		result = run_strip(root, listed, script, path)
		assert result.returncode != 0 and "busybox.suid" in result.stderr
	print("GRAPHICS_NO_PRIV_BITS PASS")

def test_distro_enables_wayland_without_removing_it():

    text = DISTRO.read_text()

    features = [line for line in text.splitlines() if line.startswith('DISTRO_FEATURES = ')]

    assert len(features) == 1 and 'wayland' in features[0].split('"')[1].split()

    removal = [line for line in text.splitlines() if line.startswith('DISTRO_FEATURES:remove')]

    assert len(removal) == 1

    assert 'wayland' not in removal[0]

    for feature in ('systemd', 'x11'):

        assert feature in removal[0]

def test_compositor_source_is_pinned_git_revision():

    text = COMPOSITOR.read_text()

    archive = COMPOSITOR.parent / 'files' / f'albox-compositor-{COMPOSITOR.stem.split("_")[1]}.tar.gz'

    assert f'SRCREV = "{COMMIT}"' in text

    assert f'export ALBOX_GIT_HASH = "{COMMIT}"' in text

    assert 'git://github.com/albox-project/albox-compositor.git;protocol=https;branch=main' in text

    assert 'SRCREV_albox-ipc' not in text

    assert 'file://albox-compositor-${PV}.tar.gz' not in text

    assert not archive.exists()

def test_compositor_build_and_crate_checksums():

    text = COMPOSITOR.read_text()

    assert 'inherit cargo pkgconfig' in text

    assert 'cargo-update-recipe-crates' in text

    assert '--no-default-features --features drm' in text

    assert '-p albox-compositor' in text

    assert 'albox-compositor-crates.inc' in text

    crates = CRATES.read_text()

    assert 'crate://crates.io/smithay/0.7.0' in crates

    assert 'SRC_URI[smithay-0.7.0.sha256sum]' in crates

    assert 'crate://crates.io/albox-ipc/0.3.0' in crates
    assert 'crate://crates.io/albox-ipc-codegen/0.2.0' in crates

    assert crates.count('crate://crates.io/') == crates.count('.sha256sum] =')

def test_compositor_ships_session_config():

    import tomllib

    text = COMPOSITOR.read_text()

    assert 'file://compositor-session.toml' in text

    assert '${D}${sysconfdir}/albox-compositor/compositor-session.toml' in text

    assert '${sysconfdir}/albox-compositor/compositor-session.toml' in text.split('FILES:${PN} +=', 1)[1]
    assert 'compositor-' + 'man' + 'aged.toml' not in text
    assert '${sysconfdir}/' + 'albox/' not in text

    config = tomllib.loads((COMPOSITOR.parent / 'files/compositor-session.toml').read_text())

    assert config == {

        'control': {'bus': '/run/albox/ipc-broker.sock'},

        'recovery': {'stop_flag': '/run/albox-recovery/stop'},

    }

def test_compositor_ships_roleless_default_config():

    import tomllib

    text = COMPOSITOR.read_text()

    assert 'file://compositor.toml' in text

    assert '${D}${sysconfdir}/albox-compositor/compositor.toml' in text
    assert '${sysconfdir}/' + 'albox/' not in text

    cfg = tomllib.loads((COMPOSITOR.parent / 'files/compositor.toml').read_text())

    assert cfg == {'control': {'bus': '/run/albox/ipc-broker.sock'}}

def test_essential_does_not_autostart_compositor():

    text = ESSENTIAL.read_text()

    assert 'albox-compositor' not in text

    install_lines = [line for line in IMAGE.read_text().splitlines()

                     if line.startswith('IMAGE_INSTALL')]

    assert all('rc' not in line and 'init.d' not in line for line in install_lines)

def test_registry_only_in_graphics_and_build_time_check():
    text = IMAGE.read_text()
    assert 'do_rootfs[depends] += "albox-registry-native:do_populate_sysroot"' in text
    assert 'do_rootfs[vardeps] += "ALBOX_BOOT_LAUNCHER_APP_ID"' in text
    assert 'ALBOX_BOOT_LAUNCHER_APP_ID ?= "com.albox.app.launcher"' in text
    assert 'ROOTFS_POSTPROCESS_COMMAND:append = " albox_graphics_generate_system_preference; albox_graphics_check_preferences; albox_graphics_check_identities; albox_graphics_check_ipc_policy; albox_graphics_check_broker_uid; "' in text
    assert 'albox-registry check --allow-nonroot-owner --apps-root "${IMAGE_ROOTFS}/usr/apps" "${IMAGE_ROOTFS}${sysconfdir}/albox-preference"' in text
    for other in (ESSENTIAL, SIMPLE):
        assert "albox-registry" not in other.read_text()
    registry = ROOT / "meta-albox/recipes-albox/albox-registry"
    assert not (registry / "files/ui.toml").exists()
    assert "ui.toml" not in next(registry.glob("*.bb")).read_text()
    compositor = COMPOSITOR.read_text()
    assert "compositor-" + "preference" not in compositor
    assert "albox-preference" not in compositor
    assert not (COMPOSITOR.parent / ("files/compositor-" + "preference.toml")).exists()
    launcher = (ROOT / "meta-albox/recipes-albox/albox-launcher/albox-launcher_0.1.0.bb").read_text()
    assert "install -D -m 0644 ${S}/files/albox-ipc/launcher-preference.toml ${D}${sysconfdir}/albox-preference/launcher.toml" in launcher
    assert "${sysconfdir}/albox-preference/launcher.toml" in launcher.split("FILES:${PN}", 1)[1]
    print("NO_OLD_LAUNCHER_IN_GRAPHICS PASS")


def _python_hook(name):
    import textwrap
    match = re.search(r"^python " + name + r"\(\) \{\n(.*?)^\}", IMAGE.read_text(), re.M | re.S)
    assert match, name
    namespace = {}
    exec("def task(d):\n" + textwrap.indent(textwrap.dedent(match.group(1)), "    "), namespace)
    return namespace["task"]


class HookFatal(Exception):
    pass


def run_python_hook(name, root, app_id="com.albox.app.launcher"):
    from types import SimpleNamespace
    task = _python_hook(name)
    task.__globals__["bb"] = SimpleNamespace(fatal=lambda msg: (_ for _ in ()).throw(HookFatal(msg)))
    class Data:
        def getVar(self, key):
            return {"IMAGE_ROOTFS": str(root), "sysconfdir": "/etc", "datadir": "/usr/share", "libexecdir": "/usr/libexec", "ALBOX_BOOT_LAUNCHER_APP_ID": app_id}[key]
    task(Data())


def install_manifest(root, app_id, manifest_id=None):
    app = root / "usr/apps" / app_id
    app.mkdir(parents=True)
    (app / "app.toml").write_text(f'id = "{manifest_id or app_id}"\ncommand = ["/usr/apps/{app_id}/run"]\n')
    return app


def test_system_preference_generation_and_invalid_launchers(tmp_path):
    default = "com.albox.app.launcher"
    alternate = "com.albox.app.alternate"
    install_manifest(tmp_path, default)
    install_manifest(tmp_path, alternate)
    run_python_hook("albox_graphics_generate_system_preference", tmp_path)
    system = tmp_path / "etc/albox-preference/system.toml"
    expected = {"type": "string", "default": default, "persistence": "persistent", "read": "private", "read_access": ["com.albox.system.dispatcher"], "write": []}
    assert tomllib.loads(system.read_text()) == {"boot.launcher_app_id": expected}
    run_python_hook("albox_graphics_generate_system_preference", tmp_path, alternate)
    expected["default"] = alternate
    assert tomllib.loads(system.read_text()) == {"boot.launcher_app_id": expected}
    assert system.read_text().count('default = ') == 1
    for invalid in ("launcher-fixture", "com.albox.app.", "com.albox.app.bad_name", "com.albox.app.UPPER", "com.albox.app." + "a" * 51):
        with pytest.raises(HookFatal, match="invalid ALBOX_BOOT_LAUNCHER_APP_ID"):
            run_python_hook("albox_graphics_generate_system_preference", tmp_path, invalid)
    with pytest.raises(HookFatal, match="missing"):
        run_python_hook("albox_graphics_generate_system_preference", tmp_path, "com.albox.app.uninstalled")
    (tmp_path / "usr/apps" / alternate / "app.toml").write_text('id = "com.albox.app.wrong"\n')
    with pytest.raises(HookFatal, match="does not match"):
        run_python_hook("albox_graphics_generate_system_preference", tmp_path, alternate)
    (tmp_path / "usr/apps" / alternate / "app.toml").write_text('id = [\n')
    with pytest.raises(HookFatal, match="invalid launcher"):
        run_python_hook("albox_graphics_generate_system_preference", tmp_path, alternate)
    (tmp_path / "usr/apps" / alternate / "app.toml").unlink()
    (tmp_path / "usr/apps" / alternate / "app.toml").symlink_to(tmp_path / "usr/apps" / default / "app.toml")
    with pytest.raises(HookFatal, match="symlink"):
        run_python_hook("albox_graphics_generate_system_preference", tmp_path, alternate)


def _write_ipc_policy_tree(root):
    iface_dir = root / "usr/share/albox-ipc/interfaces"
    acl_dir = root / "etc/albox-ipc-broker/acl.d"
    ident_dir = root / "etc/albox-ipc-broker/identity.d"
    iface_dir.mkdir(parents=True, exist_ok=True)
    acl_dir.mkdir(parents=True, exist_ok=True)
    ident_dir.mkdir(parents=True, exist_ok=True)
    (ident_dir / "com.albox.system.registry.toml").write_text('id = "com.albox.system.registry"\nuid = 1501\nexe = "/usr/bin/albox-registry"\n')
    (ident_dir / "com.albox.system.dispatcher.toml").write_text('id = "com.albox.system.dispatcher"\nuid = 1501\nexe = "/usr/bin/albox-dispatcher"\n')
    (iface_dir / "com.albox.system.ipc-broker.toml").write_text('service = "com.albox.system.ipc-broker"\n[requests.hello]\n[events]\n')
    (iface_dir / "com.albox.system.registry.toml").write_text('service = "com.albox.system.registry"\n[requests.get]\n[events.changed]\n')
    (iface_dir / "com.albox.system.dispatcher.toml").write_text('service = "com.albox.system.dispatcher"\n[requests.identify_pid]\n[events.state]\n')
    (acl_dir / "com.albox.system.registry.toml").write_text(
        'service = "com.albox.system.registry"\n'
        '[requests]\nget = ["com.albox.system.dispatcher", "com.albox.app.launcher"]\n'
        '[events.changed]\nto = ["com.albox.app.*", "com.albox.system.ipc-broker"]\n'
    )
    (acl_dir / "com.albox.system.dispatcher.toml").write_text(
        'service = "com.albox.system.dispatcher"\n'
        '[requests]\nidentify_pid = ["com.albox.system.registry", "com.albox.app.*"]\n'
        '[events.state]\nto = ["any", "root", "com.albox.system.*"]\n'
    )
    install_manifest(root, "com.albox.app.launcher")
    return iface_dir, acl_dir, ident_dir


def test_ipc_policy_cross_check(tmp_path):
    # Valid tree passes
    good = tmp_path / "good"
    _write_ipc_policy_tree(good)
    run_python_hook("albox_graphics_check_ipc_policy", good)

    # Empty interfaces/
    case = tmp_path / "empty_iface"
    iface_dir, _, _ = _write_ipc_policy_tree(case)
    for f in iface_dir.glob("*.toml"):
        f.unlink()
    with pytest.raises(HookFatal, match="no IPC interface files"):
        run_python_hook("albox_graphics_check_ipc_policy", case)

    # ACL for broker
    case = tmp_path / "broker_acl"
    _, acl_dir, _ = _write_ipc_policy_tree(case)
    (acl_dir / "com.albox.system.ipc-broker.toml").write_text('service = "com.albox.system.ipc-broker"\n[requests]\n[events]\n')
    with pytest.raises(HookFatal, match="broker must not have an ACL file"):
        run_python_hook("albox_graphics_check_ipc_policy", case)

    # ACL referencing unknown service
    case = tmp_path / "unknown_service"
    _, acl_dir, _ = _write_ipc_policy_tree(case)
    (acl_dir / "com.albox.system.ghost.toml").write_text('service = "com.albox.system.ghost"\n[requests]\n[events]\n')
    with pytest.raises(HookFatal, match="unknown interface service"):
        run_python_hook("albox_graphics_check_ipc_policy", case)

    # Missing ACL file for non-broker service
    case = tmp_path / "missing_acl"
    _, acl_dir, _ = _write_ipc_policy_tree(case)
    (acl_dir / "com.albox.system.dispatcher.toml").unlink()
    with pytest.raises(HookFatal, match="missing IPC ACL file"):
        run_python_hook("albox_graphics_check_ipc_policy", case)

    # Interface request op missing from ACL
    case = tmp_path / "missing_req_op"
    _, acl_dir, _ = _write_ipc_policy_tree(case)
    (acl_dir / "com.albox.system.registry.toml").write_text(
        'service = "com.albox.system.registry"\n[requests]\n[events.changed]\nto = ["any"]\n'
    )
    with pytest.raises(HookFatal, match="missing request ops"):
        run_python_hook("albox_graphics_check_ipc_policy", case)

    # Interface event op missing from ACL
    case = tmp_path / "missing_evt_op"
    _, acl_dir, _ = _write_ipc_policy_tree(case)
    (acl_dir / "com.albox.system.registry.toml").write_text(
        'service = "com.albox.system.registry"\n[requests]\nget = ["any"]\n[events]\n'
    )
    with pytest.raises(HookFatal, match="missing event ops"):
        run_python_hook("albox_graphics_check_ipc_policy", case)

    # ACL referencing unknown request op
    case = tmp_path / "unknown_req_op"
    _, acl_dir, _ = _write_ipc_policy_tree(case)
    (acl_dir / "com.albox.system.registry.toml").write_text(
        'service = "com.albox.system.registry"\n[requests]\nget = ["any"]\nbogus = ["any"]\n[events.changed]\nto = ["any"]\n'
    )
    with pytest.raises(HookFatal, match="unknown request op"):
        run_python_hook("albox_graphics_check_ipc_policy", case)

    # ACL referencing unknown event op
    case = tmp_path / "unknown_evt_op"
    _, acl_dir, _ = _write_ipc_policy_tree(case)
    (acl_dir / "com.albox.system.registry.toml").write_text(
        'service = "com.albox.system.registry"\n[requests]\nget = ["any"]\n[events.changed]\nto = ["any"]\n[events.bogus]\nto = ["any"]\n'
    )
    with pytest.raises(HookFatal, match="unknown event op"):
        run_python_hook("albox_graphics_check_ipc_policy", case)

    # ACL referencing unknown system identity
    case = tmp_path / "unknown_sys_id"
    _, acl_dir, _ = _write_ipc_policy_tree(case)
    (acl_dir / "com.albox.system.registry.toml").write_text(
        'service = "com.albox.system.registry"\n[requests]\nget = ["com.albox.system.missing"]\n[events.changed]\nto = ["any"]\n'
    )
    with pytest.raises(HookFatal, match="unknown system identity"):
        run_python_hook("albox_graphics_check_ipc_policy", case)

    # ACL referencing unknown app
    case = tmp_path / "unknown_app_id"
    _, acl_dir, _ = _write_ipc_policy_tree(case)
    (acl_dir / "com.albox.system.registry.toml").write_text(
        'service = "com.albox.system.registry"\n[requests]\nget = ["com.albox.app.missing"]\n[events.changed]\nto = ["any"]\n'
    )
    with pytest.raises(HookFatal, match="unknown app"):
        run_python_hook("albox_graphics_check_ipc_policy", case)

    # Invalid pattern ("unbound")
    case = tmp_path / "invalid_pattern"
    _, acl_dir, _ = _write_ipc_policy_tree(case)
    (acl_dir / "com.albox.system.registry.toml").write_text(
        'service = "com.albox.system.registry"\n[requests]\nget = ["unbound"]\n[events.changed]\nto = ["any"]\n'
    )
    with pytest.raises(HookFatal, match="invalid ACL pattern"):
        run_python_hook("albox_graphics_check_ipc_policy", case)

    # Invalid TOML (load_toml)
    case = tmp_path / "invalid_toml"
    iface_dir, _, _ = _write_ipc_policy_tree(case)
    (iface_dir / "com.albox.system.registry.toml").write_text("service = [\n")
    with pytest.raises(HookFatal, match="invalid IPC interface"):
        run_python_hook("albox_graphics_check_ipc_policy", case)

    # Interface without service
    case = tmp_path / "iface_no_service"
    iface_dir, _, _ = _write_ipc_policy_tree(case)
    (iface_dir / "com.albox.system.registry.toml").write_text("[requests.get]\n[events.changed]\n")
    with pytest.raises(HookFatal, match="missing service in IPC interface"):
        run_python_hook("albox_graphics_check_ipc_policy", case)

    # Duplicate interface service
    case = tmp_path / "dup_iface"
    iface_dir, _, _ = _write_ipc_policy_tree(case)
    (iface_dir / "dup.toml").write_text('service = "com.albox.system.registry"\n[requests.get]\n[events.changed]\n')
    with pytest.raises(HookFatal, match="duplicate IPC interface service"):
        run_python_hook("albox_graphics_check_ipc_policy", case)

    # Interface requests/events not tables
    case = tmp_path / "iface_bad_tables"
    iface_dir, _, _ = _write_ipc_policy_tree(case)
    (iface_dir / "com.albox.system.registry.toml").write_text('service = "com.albox.system.registry"\nrequests = []\n[events.changed]\n')
    with pytest.raises(HookFatal, match="invalid requests/events in IPC interface"):
        run_python_hook("albox_graphics_check_ipc_policy", case)

    # Identity without id
    case = tmp_path / "ident_no_id"
    _, _, ident_dir = _write_ipc_policy_tree(case)
    (ident_dir / "com.albox.system.registry.toml").write_text('uid = 1501\nexe = "/usr/bin/albox-registry"\n')
    with pytest.raises(HookFatal, match="missing id in broker identity"):
        run_python_hook("albox_graphics_check_ipc_policy", case)

    # ACL without service
    case = tmp_path / "acl_no_service"
    _, acl_dir, _ = _write_ipc_policy_tree(case)
    (acl_dir / "com.albox.system.registry.toml").write_text('[requests]\nget = ["any"]\n')
    with pytest.raises(HookFatal, match="missing service in IPC ACL"):
        run_python_hook("albox_graphics_check_ipc_policy", case)

    # Duplicate ACL service
    case = tmp_path / "dup_acl"
    _, acl_dir, _ = _write_ipc_policy_tree(case)
    (acl_dir / "dup.toml").write_text('service = "com.albox.system.registry"\n[requests]\nget = ["any"]\n[events.changed]\nto = ["any"]\n')
    with pytest.raises(HookFatal, match="duplicate IPC ACL service"):
        run_python_hook("albox_graphics_check_ipc_policy", case)

    # ACL pattern not a string
    case = tmp_path / "non_str_pattern"
    _, acl_dir, _ = _write_ipc_policy_tree(case)
    (acl_dir / "com.albox.system.registry.toml").write_text(
        'service = "com.albox.system.registry"\n[requests]\nget = [123]\n[events.changed]\nto = ["any"]\n'
    )
    with pytest.raises(HookFatal, match="invalid ACL pattern"):
        run_python_hook("albox_graphics_check_ipc_policy", case)

    # ACL requests/events not tables
    case = tmp_path / "acl_bad_tables"
    _, acl_dir, _ = _write_ipc_policy_tree(case)
    (acl_dir / "com.albox.system.registry.toml").write_text(
        'service = "com.albox.system.registry"\nrequests = []\n[events.changed]\nto = ["any"]\n'
    )
    with pytest.raises(HookFatal, match="invalid requests/events in IPC ACL"):
        run_python_hook("albox_graphics_check_ipc_policy", case)

    # Request callers not a list
    case = tmp_path / "callers_not_list"
    _, acl_dir, _ = _write_ipc_policy_tree(case)
    (acl_dir / "com.albox.system.registry.toml").write_text(
        'service = "com.albox.system.registry"\n[requests]\nget = "any"\n[events.changed]\nto = ["any"]\n'
    )
    with pytest.raises(HookFatal, match="request callers must be a list"):
        run_python_hook("albox_graphics_check_ipc_policy", case)

    # Event rule without list `to`
    case = tmp_path / "evt_no_to_list"
    _, acl_dir, _ = _write_ipc_policy_tree(case)
    (acl_dir / "com.albox.system.registry.toml").write_text(
        'service = "com.albox.system.registry"\n[requests]\nget = ["any"]\n[events.changed]\nto = "any"\n'
    )
    with pytest.raises(HookFatal, match="event rule must have list 'to'"):
        run_python_hook("albox_graphics_check_ipc_policy", case)


    # reply_fd must be a bool when present on a request spec.
    case = tmp_path / "reply_fd"
    iface_dir, acl_dir, _ = _write_ipc_policy_tree(case)
    (iface_dir / "com.albox.system.registry.toml").write_text(
        'service = "com.albox.system.registry"\n[requests.get]\nreply_fd = true\n[events.changed]\n'
    )
    (acl_dir / "com.albox.system.registry.toml").write_text(
        'service = "com.albox.system.registry"\n[requests]\nget = ["any"]\n[events.changed]\nto = ["any"]\n'
    )
    run_python_hook("albox_graphics_check_ipc_policy", case)
    (iface_dir / "com.albox.system.registry.toml").write_text(
        'service = "com.albox.system.registry"\n[requests.get]\nreply_fd = false\n[events.changed]\n'
    )
    run_python_hook("albox_graphics_check_ipc_policy", case)
    for bad_reply_fd in ('"true"', '1'):
        (iface_dir / "com.albox.system.registry.toml").write_text(
            f'service = "com.albox.system.registry"\n[requests.get]\nreply_fd = {bad_reply_fd}\n[events.changed]\n'
        )
        with pytest.raises(HookFatal, match="reply_fd must be a bool"):
            run_python_hook("albox_graphics_check_ipc_policy", case)
    (iface_dir / "com.albox.system.registry.toml").write_text(
        'service = "com.albox.system.registry"\n[requests]\nget = "not-a-table"\n[events.changed]\n'
    )
    with pytest.raises(HookFatal, match="invalid request spec"):
        run_python_hook("albox_graphics_check_ipc_policy", case)


def test_identity_exe_validation(tmp_path):
    identity_dir = tmp_path / "etc/albox-ipc-broker/identity.d"
    identity_dir.mkdir(parents=True)
    identity = identity_dir / "test.toml"
    exe = tmp_path / "usr/bin/daemon"
    exe.parent.mkdir(parents=True)
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    passwd = tmp_path / "etc/passwd"
    passwd.write_text(
        "albox:!:1500:1500::/nonexistent:/bin/false\n"
        "albox-sys:!:1501:1501::/nonexistent:/bin/false\n"
        "albox-compositor:!:1503:1503::/nonexistent:/bin/false\n"
        "albox-bus:!:1505:1505::/nonexistent:/bin/false\n"
    )
    broker_uid = tmp_path / "etc/albox-ipc-broker/broker-uid"
    broker_uid.write_text("1505\n")
    # Valid non-albox-sys unique UID
    identity.write_text('id = "com.albox.system.compositor"\nexe = "/usr/bin/daemon"\nuid = 1503\n')
    run_python_hook("albox_graphics_check_identities", tmp_path)
    # Non-int / bool UID
    for uid in ('uid = "1503"\n', "uid = 1503.0\n", "uid = true\n", ""):
        identity.write_text('id = "com.albox.system.compositor"\nexe = "/usr/bin/daemon"\n' + uid)
        with pytest.raises(HookFatal, match="broker identity uid must be an integer"):
            run_python_hook("albox_graphics_check_identities", tmp_path)
    # UID missing from passwd
    identity.write_text('id = "com.albox.system.compositor"\nexe = "/usr/bin/daemon"\nuid = 1999\n')
    with pytest.raises(HookFatal, match="not in image passwd"):
        run_python_hook("albox_graphics_check_identities", tmp_path)
    # Collision with broker-uid
    identity.write_text('id = "com.albox.system.compositor"\nexe = "/usr/bin/daemon"\nuid = 1505\n')
    with pytest.raises(HookFatal, match="duplicate broker uid 1505"):
        run_python_hook("albox_graphics_check_identities", tmp_path)
    # Duplicate UID across identities
    identity.write_text('id = "com.albox.system.compositor"\nexe = "/usr/bin/daemon"\nuid = 1503\n')
    other = identity_dir / "other.toml"
    other.write_text('id = "com.albox.system.other"\nexe = "/usr/bin/daemon"\nuid = 1503\n')
    with pytest.raises(HookFatal, match="duplicate broker uid 1503"):
        run_python_hook("albox_graphics_check_identities", tmp_path)
    other.unlink()
    # Missing / invalid broker-uid
    broker_uid.write_text("bad\n")
    with pytest.raises(HookFatal, match="invalid broker-uid"):
        run_python_hook("albox_graphics_check_identities", tmp_path)
    broker_uid.write_text("1999\n")
    with pytest.raises(HookFatal, match="broker-uid not in image passwd"):
        run_python_hook("albox_graphics_check_identities", tmp_path)
    broker_uid.unlink()
    with pytest.raises(HookFatal, match="missing or non-regular broker-uid"):
        run_python_hook("albox_graphics_check_identities", tmp_path)
    broker_uid.write_text("1505\n")
    # Existing exe checks
    exe.unlink()
    with pytest.raises(HookFatal, match="missing"):
        run_python_hook("albox_graphics_check_identities", tmp_path)
    for path in ("/usr/bin/../bin/daemon", "/../../etc/passwd"):
        identity.write_text(f'id = "com.albox.system.compositor"\nexe = "{path}"\nuid = 1503\n')
        with pytest.raises(HookFatal, match="invalid"):
            run_python_hook("albox_graphics_check_identities", tmp_path)
    identity.write_text('id = "com.albox.system.compositor"\nexe = "/usr/bin/daemon"\nuid = 1503\n')
    exe.symlink_to("/bin/sh")
    with pytest.raises(HookFatal, match="missing"):
        run_python_hook("albox_graphics_check_identities", tmp_path)


def _check_preferences_function() -> str:
    match = re.search(r"^albox_graphics_check_preferences\(\) \{\n(.*?)^\}", IMAGE.read_text(), re.M | re.S)
    assert match
    return 'bbfatal() { echo "$*" >&2; exit 1; }\nalbox_graphics_check_preferences() {\n' + match.group(1) + '\n}\nalbox_graphics_check_preferences\n'


def test_preference_conflict_rejected_by_rootfs_hook(tmp_path):
    stubdir = tmp_path / "bin"
    stubdir.mkdir()
    argv = tmp_path / "argv"
    stub = stubdir / "albox-registry"
    stub.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\" > \"$ARGV_LOG\"\n[ \"$1\" = check ] && [ \"$2\" = --allow-nonroot-owner ] && [ \"$3\" = --apps-root ] || exit 2\n[ -f \"$5/system.toml\" ] && [ -f \"$5/launcher.toml\" ] || exit 3\n[ ! -f \"$5/conflict.toml\" ] || exit 4\n")
    stub.chmod(0o755)
    script = tmp_path / "check.sh"
    script.write_text(_check_preferences_function())
    root = tmp_path / "image"
    install_manifest(root, "com.albox.app.launcher")
    run_python_hook("albox_graphics_generate_system_preference", root)
    pref = root / "etc/albox-preference"
    (pref / "launcher.toml").write_text('["apps.favorites"]\ntype = "string"\ndefault = ""\n')
    env = dict(os.environ, IMAGE_ROOTFS=str(root), sysconfdir="/etc", ARGV_LOG=str(argv), PATH=str(stubdir) + ":" + os.environ["PATH"])
    result = subprocess.run(["/bin/sh", str(script)], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert argv.read_text().splitlines() == ["check", "--allow-nonroot-owner", "--apps-root", str(root / "usr/apps"), str(pref)]
    (pref / "conflict.toml").write_text('["apps.favorites"]\ntype = "string"\n')
    result = subprocess.run(["/bin/sh", str(script)], env=env, capture_output=True, text=True)
    assert result.returncode != 0 and "preference declaration check failed" in result.stderr
    print("PREF_DECL_CONFLICT_REJECTED PASS")


def test_real_launcher_archive_and_install():
    import gzip
    import hashlib
    import io
    import tarfile

    directory = ROOT / "meta-albox/recipes-albox/albox-launcher"
    recipe = (directory / "albox-launcher_0.1.0.bb").read_text()
    crates = (directory / "albox-launcher-crates.inc").read_text()
    archive = directory / "files/albox-launcher-0.1.0.tar.gz"
    assert f'SRC_URI[sha256sum] = "{hashlib.sha256(archive.read_bytes()).hexdigest()}"' in recipe
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(archive.read_bytes()))) as tar:
        names = tar.getnames()
        assert "albox-launcher-0.1.0/assets/home-wallpaper.jpg" in names
        assert "albox-launcher-0.1.0/data/tiles.toml" in names
        wallpaper = tar.extractfile("albox-launcher-0.1.0/assets/home-wallpaper.jpg").read()
        assert hashlib.sha256(wallpaper).hexdigest() == "d43307e2cc4dbd805232038439768ec3b074112c29577f9b3bd0a76b0fdd08bb"
        cargo = tar.extractfile("albox-launcher-0.1.0/Cargo.toml").read().decode()
        assert tomllib.loads(cargo)["dependencies"]["albox-ipc"] == "0.2.2"
    assert "e30e205f5bb45f32f589c873d68aa3dd99f05f88" in recipe
    assert "file://app.toml" not in recipe
    assert not (directory / "files/app.toml").exists()
    assert "--features backend-wayland,renderer-skia-opengl,renderer-software" in recipe
    assert "renderer-femtovg" not in recipe
    assert ";name=skia;unpack=0" in recipe
    assert "SRC_URI[skia.sha256sum]" in recipe
    assert 'export SKIA_BINARIES_URL = "file://${DL_DIR}/${SKIA_ARCHIVE}"' in recipe
    # Whole lines, so a dropped or commented out step is seen.
    lines = [line.strip() for line in recipe.splitlines()]
    assert 'RUSTFLAGS:append = " -C link-arg=${B}/skia-musl-shim.o"' in lines
    assert re.search(r'sha256sum -c - \\\n\s*\|\| bbfatal "Skia archive', recipe)
    licenses = "${D}${datadir}/albox-launcher/licenses"
    assert f"install -d {licenses}" in lines
    assert f"tar -xzf ${{DL_DIR}}/${{SKIA_ARCHIVE}} -O skia-binaries/LICENSE_SKIA > {licenses}/skia-LICENSE" in lines
    for source, name in (
        ("${COMMON_LICENSE_DIR}/libpng-2.0", "libpng"),
        ("${COMMON_LICENSE_DIR}/MIT", "expat"),
        ("${COMMON_LICENSE_DIR}/Zlib", "zlib"),
        ("${WORKDIR}/skia-vma-LICENSE", "vulkanmemoryallocator"),
        ("${WORKDIR}/skia-NOTICE", "NOTICE"),
    ):
        assert f"install -m 0644 {source} {licenses}/{name}" in lines
    assert "file://skia-vma-LICENSE" in recipe
    assert "file://skia-musl-shim.c" in recipe
    assert "file://skia-NOTICE" in recipe
    shim = (directory / "files/skia-musl-shim.c").read_text()
    assert re.sub(r"/\*.*?\*/", "", shim, flags=re.S).strip() == "char __libc_single_threaded = 0;"
    assert "${datadir}/albox-launcher/licenses" in recipe
    assert 'SRCREV_albox-ipc' not in recipe
    assert 'crate://crates.io/albox-ipc/0.2.2' in crates
    assert 'crate://crates.io/albox-ipc-codegen/0.1.0' in crates
    assert "mv ${D}${bindir}/albox-launcher ${D}/usr/apps/com.albox.app.launcher/albox-launcher" in recipe
    assert "rmdir ${D}${bindir} 2>/dev/null || true" in recipe
    assert "${S}/files/albox-ipc/app.toml ${D}/usr/apps/com.albox.app.launcher/app.toml" in recipe
    assert "${S}/assets/home-wallpaper.jpg ${D}${datadir}/albox-launcher/home-wallpaper.jpg" in recipe
    assert "/usr/apps/com.albox.app.launcher/albox-launcher /usr/apps/com.albox.app.launcher/app.toml ${datadir}/albox-launcher/home-wallpaper.jpg" in recipe
    assert "init.d/albox-launcher" not in recipe and "OPENRC_SERVICES" not in recipe
    import sys
    generator = ROOT / "meta-albox/files/generate-spawn-table.py"
    with tempfile.TemporaryDirectory() as tmp:
        apps = Path(tmp) / "usr/apps"
        bundle = apps / "com.albox.app.launcher"
        bundle.mkdir(parents=True)
        (bundle / "app.toml").write_text(
            'id = "com.albox.app.launcher"\nname = "Albox Launcher"\nicon = "x"\n'
            'command = ["/usr/apps/com.albox.app.launcher/albox-launcher"]\n'
            '[env]\nWAYLAND_SOCKET = "3"\n')
        table = Path(tmp) / "spawn.table"
        result = subprocess.run([sys.executable, str(generator), str(apps), str(table)], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        assert table.read_text() == "com.albox.app.launcher\t/usr/apps/com.albox.app.launcher/albox-launcher\n"

def configure_body(path):
    match = re.search(r"^do_configure:append\(\) \{\n(.*?)^\}", path.read_text(), re.M | re.S)
    assert match, path
    return match.group(1)


def test_real_launcher_uses_released_upstream_slint(tmp_path):
    import tarfile

    directory = ROOT / "meta-albox/recipes-albox/albox-launcher"
    recipe = (directory / "albox-launcher_0.1.0.bb").read_text()
    crates = (directory / "albox-launcher-crates.inc").read_text()
    for text in (recipe, crates, (directory / "albox-launcher-common.inc").read_text()):
        assert "sg-project" not in text and "SRCREV_slint" not in text

    source = tmp_path / "albox-launcher-0.1.0"
    source.mkdir()
    with tarfile.open(directory / "files/albox-launcher-0.1.0.tar.gz") as tar:
        for name in ("Cargo.toml", "Cargo.lock"):
            (source / name).write_bytes(tar.extractfile(f"albox-launcher-0.1.0/{name}").read())

    cargo = tomllib.loads((source / "Cargo.toml").read_text())
    slint = cargo["dependencies"]["slint"]
    assert "git" not in slint and "path" not in slint
    version = slint["version"]
    assert cargo["build-dependencies"]["slint-build"] == version
    assert "backend-sgc" not in cargo["features"]

    # Cargo runs with --frozen: the recipe must fetch exactly the locked crates.
    locked = {}
    for package in tomllib.loads((source / "Cargo.lock").read_text())["package"]:
        if "source" in package:
            assert package["source"] == "registry+https://github.com/rust-lang/crates.io-index", package
            locked[package["name"], package["version"]] = package["checksum"]
        else:
            assert package["name"] == "albox-launcher", package
    assert ("slint", version) in locked
    assert not any("sgc" in name for name, _ in locked)
    assert set(re.findall(r"crate://crates\.io/([^/\s]+)/(\S+)", crates)) == set(locked)
    sums = dict(re.findall(r'^SRC_URI\[(\S+)\.sha256sum\] = "([0-9a-f]{64})"', crates, re.M))
    assert sums == {f"{name}-{ver}": checksum for (name, ver), checksum in locked.items()}


def test_sgc_launcher_keeps_the_slint_fork(tmp_path):
    recipe = ROOT / "meta-albox/recipes-albox/albox-launcher/albox-launcher-sgc_0.1.0.bb"
    text = recipe.read_text()
    rev = re.search(r'^SRCREV_slint = "([0-9a-f]{40})"', text, re.M).group(1)
    assert "git://github.com/sg-project/slint.git;" in text
    git = f'git = "https://github.com/sg-project/slint", rev = "{rev}"'
    (tmp_path / "Cargo.toml").write_text(
        f'[dependencies]\nslint = {{ {git}, default-features = false }}\n'
        f'[build-dependencies]\nslint-build = {{ {git} }}\n')
    (tmp_path / "Cargo.lock").write_text(f'source = "git+https://github.com/sg-project/slint?rev={rev}#{rev}"\n')
    env = dict(os.environ, S=str(tmp_path))
    result = subprocess.run(["/bin/sh", "-ec", configure_body(recipe)], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    cargo = tomllib.loads((tmp_path / "Cargo.toml").read_text())
    assert cargo["dependencies"]["slint"]["path"] == "../slint/api/rs/slint"
    assert cargo["build-dependencies"]["slint-build"] == {"path": "../slint/api/rs/build"}
    assert (tmp_path / "Cargo.lock").read_text() == ""


def test_simple_graphics_launcher_startup_remains_separate():
    directory = ROOT / "meta-albox/recipes-albox/albox-launcher"
    common = (directory / "albox-launcher-common.inc").read_text()
    sgc = (directory / "albox-launcher-sgc_0.1.0.bb").read_text()
    assert "${S}/data/tiles.toml" in common
    assert 'OPENRC_SERVICES:${PN} = "albox-launcher"' in sgc
    assert "albox-launcher-sgc" in (ROOT / "meta-albox/recipes-core/images/albox-image-simple-graphics-common.inc").read_text()


def sgc_check_script():
	text = IMAGE.read_text()
	body = re.search(r"^albox_graphics_check_no_sgc\(\) \{\n(.*?)\n\}", text, re.M | re.S)
	assert body, "no SGC check in the graphics image recipe"
	assert 'ROOTFS_POSTPROCESS_COMMAND:append = " albox_graphics_check_no_sgc; "' in text
	return ("bbfatal() { echo \"$*\" >&2; exit 1; }\nalbox_graphics_check_no_sgc() {\n"
	        + body.group(1) + "\n}\nalbox_graphics_check_no_sgc\n")

def run_sgc_check(root, packages, script, link=False):
	(root / "etc/runlevels/default").mkdir(parents=True)
	if link:
		# Dangling inside the test tree, as an absolute link is in a rootfs.
		(root / "etc/runlevels/default/simple-graphics-controller").symlink_to("/etc/init.d/simple-graphics-controller")
	if packages is not None:
		status = root / "var/lib/opkg/status"
		status.parent.mkdir(parents=True)
		status.write_text("".join(f"Package: {name}\n{extra}\n" for name, extra in packages))
	env = dict(os.environ, IMAGE_ROOTFS=str(root))
	return subprocess.run(["/bin/sh", "-c", script], env=env, capture_output=True, text=True)

def test_graphics_image_refuses_sgc():
	script = sgc_check_script()
	clean = [("albox-launcher", "Conflicts: albox-launcher-sgc\n"), ("busybox", ""), ("seatd", "")]
	cases = {
		"clean": (clean, False, True),
		"controller": (clean + [("simple-graphics-controller", "")], False, False),
		"backend": (clean + [("flutter-drm-sgc-backend", "")], False, False),
		"so-dbg": (clean + [("flutter-drm-sgc-so-dbg", "")], False, False),
		"app-runner": (clean + [("moonfin-bundle", "Depends: moonfin-runner-sgc\n"), ("moonfin-runner-sgc", "")], False, False),
		"link": (clean, True, False),
		"no-status": (None, False, False),
	}
	for name, (packages, link, passes) in cases.items():
		with tempfile.TemporaryDirectory() as temp:
			result = run_sgc_check(Path(temp), packages, script, link)
			assert (result.returncode == 0) is passes, (name, result.stderr)
	for line in IMAGE.read_text().splitlines():
		if line.startswith("IMAGE_INSTALL"):
			for package in line.split('"')[1].split():
				assert "sgc" not in package and "simple-graphics" not in package, package
	print("GRAPHICS_NO_SGC PASS")

def test_shared_images_name_no_board():
	# A board is described by the capability variables in its machine config.
	machines = {path.stem for path in ROOT.glob("meta-*/conf/machine/*.conf")}
	assert machines, "no machine configs found"
	recipes = [path for path in IMAGE.parent.rglob("*") if path.suffix in (".bb", ".bbappend", ".inc")]
	assert IMAGE in recipes
	check = re.compile(r"""getVar\(\s*['"]MACHINE['"]|\$\{?MACHINE\b""")
	for path in recipes:
		text = path.read_text()
		assert not check.search(text), f"{path.name} tests MACHINE"
		for machine in machines:
			assert not re.search(r"(?<![\w-])" + re.escape(machine) + r"(?![\w-])", text), f"{path.name} names {machine}"
	print("SHARED_IMAGES_NAME_NO_BOARD PASS")

def test_simple_graphics_image_keeps_sgc():
	installed = set()
	for recipe in (SIMPLE, SIMPLE_COMMON):
		for line in recipe.read_text().splitlines():
			if line.startswith(("IMAGE_INSTALL", "ALBOX_SGC_PACKAGES")):
				installed.update(re.findall(r"[\w-]+", line.split('"')[1]))
	for package in ("simple-graphics-controller", "albox-launcher-sgc", "flutter-engine",
	                "flutter-drm-sgc-backend", "sgc-examples"):
		assert package in installed, package
	for package in ("seatd", "albox-compositor", "albox-dispatcher", "albox-registry", "albox-session-init"):
		assert package not in installed, package
	assert 'OPENRC_SERVICES:${PN} = "simple-graphics-controller"' in SGC_RECIPE.read_text()
	print("SIMPLE_KEEPS_SGC PASS")


def test_broker_uid_validation(tmp_path, monkeypatch):
    def setup(base, *, initd='command_user="$ALBOX_USER"\n', svc='ALBOX_USER=albox-sys:albox-sys\n',
              passwd='albox-sys:!:1501:1501::/:/bin/false\n', uid_data=b'1501\n', mode=0o644):
        (base / "etc/init.d").mkdir(parents=True, exist_ok=True)
        (base / "usr/libexec/albox").mkdir(parents=True, exist_ok=True)
        (base / "etc/albox-ipc-broker").mkdir(parents=True, exist_ok=True)
        (base / "etc/init.d/albox-ipc-broker").write_text(initd)
        (base / "usr/libexec/albox/albox-service.sh").write_text(svc)
        (base / "etc/passwd").write_text(passwd)
        uid_file = base / "etc/albox-ipc-broker/broker-uid"
        if uid_data is not None:
            uid_file.write_bytes(uid_data)
            uid_file.chmod(mode)
        return uid_file

    # Valid with trailing newline
    d1 = tmp_path / "valid_nl"
    setup(d1)
    run_python_hook("albox_graphics_check_broker_uid", d1)

    # Valid without trailing newline
    d2 = tmp_path / "valid_nonl"
    setup(d2, uid_data=b"1501")
    run_python_hook("albox_graphics_check_broker_uid", d2)

    # Valid literal command_user
    d3 = tmp_path / "literal"
    setup(d3, initd="command_user=albox-bus:albox-bus\n",
          passwd="albox-bus:!:1505:1505::/:/bin/false\n", uid_data=b"1505\n")
    run_python_hook("albox_graphics_check_broker_uid", d3)

    # Wrong UID value
    d4 = tmp_path / "wrong_uid"
    setup(d4, uid_data=b"1500\n")
    with pytest.raises(HookFatal, match="does not match"):
        run_python_hook("albox_graphics_check_broker_uid", d4)

    # Missing broker-uid
    d5 = tmp_path / "missing"
    setup(d5, uid_data=None)
    with pytest.raises(HookFatal, match="missing or unreadable"):
        run_python_hook("albox_graphics_check_broker_uid", d5)

    # Symlink broker-uid
    d6 = tmp_path / "symlink"
    uf = setup(d6, uid_data=None)
    target = d6 / "real"
    target.write_bytes(b"1501\n")
    uf.symlink_to(target)
    with pytest.raises(HookFatal, match="regular file"):
        run_python_hook("albox_graphics_check_broker_uid", d6)

    # Wrong mode
    d7 = tmp_path / "mode"
    setup(d7, mode=0o664)
    with pytest.raises(HookFatal, match="0644"):
        run_python_hook("albox_graphics_check_broker_uid", d7)

    # Malformed content
    for idx, bad in enumerate((b"1501 \n", b"abc\n", b"", b"1501\n\n")):
        db = tmp_path / f"bad_{idx}"
        setup(db, uid_data=bad)
        with pytest.raises(HookFatal, match="malformed"):
            run_python_hook("albox_graphics_check_broker_uid", db)

    # Missing / unresolved command_user and missing user in passwd
    dm = tmp_path / "no_cmd"
    setup(dm, initd="name=broker\n")
    with pytest.raises(HookFatal, match="command_user"):
        run_python_hook("albox_graphics_check_broker_uid", dm)

    du = tmp_path / "unresolved"
    setup(du, initd="command_user=$MISSING_VAR\n")
    with pytest.raises(HookFatal, match="MISSING_VAR"):
        run_python_hook("albox_graphics_check_broker_uid", du)

    dp = tmp_path / "no_user"
    setup(dp, passwd="other:!:1234:1234::/:/bin/false\n")
    with pytest.raises(HookFatal, match="numeric UID"):
        run_python_hook("albox_graphics_check_broker_uid", dp)

    # Wrong owner via monkeypatched os.lstat
    do = tmp_path / "owner"
    uf = setup(do)
    real_lstat = os.lstat
    def fake_lstat(path):
        st = real_lstat(path)
        if str(path) == str(uf):
            class FakeStat:
                st_mode = st.st_mode
                st_uid = os.geteuid() + 1
            return FakeStat()
        return st
    monkeypatch.setattr(os, "lstat", fake_lstat)
    with pytest.raises(HookFatal, match="owner"):
        run_python_hook("albox_graphics_check_broker_uid", do)

    # Symlink albox-ipc-broker directory
    ds = tmp_path / "dir_symlink"
    (ds / "etc/init.d").mkdir(parents=True)
    (ds / "usr/libexec/albox").mkdir(parents=True)
    (ds / "etc/init.d/albox-ipc-broker").write_text('command_user="$ALBOX_USER"\n')
    (ds / "usr/libexec/albox/albox-service.sh").write_text("ALBOX_USER=albox-sys:albox-sys\n")
    (ds / "etc/passwd").write_text("albox-sys:!:1501:1501::/:/bin/false\n")
    real_dir = ds / "real_broker_dir"
    real_dir.mkdir()
    (real_dir / "broker-uid").write_bytes(b"1501\n")
    (real_dir / "broker-uid").chmod(0o644)
    (ds / "etc/albox-ipc-broker").symlink_to(real_dir)
    with pytest.raises(HookFatal, match="must not be a symlink"):
        run_python_hook("albox_graphics_check_broker_uid", ds)

    # Unreadable initd, albox-service.sh, passwd
    di = tmp_path / "initd_unreadable"
    setup(di)
    (di / "etc/init.d/albox-ipc-broker").unlink()
    with pytest.raises(HookFatal, match="cannot read .*albox-ipc-broker"):
        run_python_hook("albox_graphics_check_broker_uid", di)

    dv = tmp_path / "svc_unreadable"
    setup(dv)
    (dv / "usr/libexec/albox/albox-service.sh").unlink()
    with pytest.raises(HookFatal, match="cannot read .*albox-service\\.sh"):
        run_python_hook("albox_graphics_check_broker_uid", dv)

    dpw = tmp_path / "passwd_unreadable"
    setup(dpw)
    (dpw / "etc/passwd").unlink()
    with pytest.raises(HookFatal, match="cannot read .*passwd"):
        run_python_hook("albox_graphics_check_broker_uid", dpw)

    # Empty user after stripping :group
    de = tmp_path / "empty_user"
    setup(de, initd="command_user=:albox-sys\n")
    with pytest.raises(HookFatal, match="empty broker user"):
        run_python_hook("albox_graphics_check_broker_uid", de)

    # Unreadable broker-uid content (open fails with OSError after lstat succeeds)
    dc = tmp_path / "content_unreadable"
    uf_c = setup(dc)
    real_open = open
    def fake_open(path, *args, **kwargs):
        if str(path) == str(uf_c):
            raise OSError("permission denied")
        return real_open(path, *args, **kwargs)
    monkeypatch.setattr("builtins.open", fake_open)
    with pytest.raises(HookFatal, match="cannot read broker-uid content"):
        run_python_hook("albox_graphics_check_broker_uid", dc)


def test_boot_splash_capability_and_tty1_getty_gate(tmp_path):
    common = (ROOT / "meta-albox/recipes-core/images/albox-image-common.inc").read_text()
    assert 'ALBOX_BOOT_SPLASH_SUPPORTED ??= ""' in common
    image_text = IMAGE.read_text()
    assert 'do_rootfs[vardeps] += "ALBOX_BOOT_SPLASH_SUPPORTED"' in image_text
    wire = re.search(
        r'^ROOTFS_POSTPROCESS_COMMAND:append = " \$\{@(.+?)\}"$',
        image_text,
        re.M,
    )
    assert wire and "albox_graphics_gate_tty1_getty;" in wire.group(1), "missing gate ROOTFS_POSTPROCESS_COMMAND wiring"
    for splash, layout, expected in (
        ("1", "duo", "albox_graphics_gate_tty1_getty;"),
        ("1", "single", ""),
        ("", "duo", ""),
        ("", "single", ""),
    ):
        class _D:
            def getVar(self, key):
                return {"ALBOX_BOOT_SPLASH_SUPPORTED": splash, "ALBOX_ROOTFS_LAYOUT": layout}[key]
        assert eval(wire.group(1), {"__builtins__": {}}, {"d": _D()}) == expected, (splash, layout)
    match = re.search(r"^albox_graphics_gate_tty1_getty\(\) \{\n(.*?)^\}", image_text, re.M | re.S)
    assert match, "missing albox_graphics_gate_tty1_getty"
    script = (
        'bbfatal() { echo "$*" >&2; exit 1; }\n'
        "albox_graphics_gate_tty1_getty() {\n" + match.group(1) + "\n}\n"
        "albox_graphics_gate_tty1_getty\n"
    )

    def run(root):
        env = dict(os.environ, IMAGE_ROOTFS=str(root), sysconfdir="/etc", libexecdir="/usr/libexec")
        return subprocess.run(["/bin/sh", "-c", script], env=env, capture_output=True, text=True)

    # Valid tree
    good = tmp_path / "good"
    (good / "etc").mkdir(parents=True)
    (good / "usr/libexec/albox").mkdir(parents=True)
    inittab = good / "etc/inittab"
    inittab.write_text("ttyS0::respawn:/sbin/getty 115200 - vt102\ntty1::respawn:/sbin/getty 38400 -\n")
    helper = good / "usr/libexec/albox/albox-tty1-getty"
    helper.write_text("#!/bin/sh\n")
    helper.chmod(0o755)
    res = run(good)
    assert res.returncode == 0, res.stderr
    assert inittab.read_text() == (
        "ttyS0::respawn:/sbin/getty 115200 - vt102\n"
        "::respawn:/usr/libexec/albox/albox-tty1-getty\n"
    )

    # Missing inittab
    no_inittab = tmp_path / "no_inittab"
    (no_inittab / "etc").mkdir(parents=True)
    (no_inittab / "usr/libexec/albox").mkdir(parents=True)
    h = no_inittab / "usr/libexec/albox/albox-tty1-getty"
    h.write_text("#!/bin/sh\n")
    h.chmod(0o755)
    res = run(no_inittab)
    assert res.returncode != 0 and "missing inittab" in res.stderr

    # Missing anchor
    missing_anchor = tmp_path / "missing_anchor"
    (missing_anchor / "etc").mkdir(parents=True)
    (missing_anchor / "usr/libexec/albox").mkdir(parents=True)
    (missing_anchor / "etc/inittab").write_text("ttyS0::respawn:/sbin/getty 115200 - vt102\n")
    h = missing_anchor / "usr/libexec/albox/albox-tty1-getty"
    h.write_text("#!/bin/sh\n")
    h.chmod(0o755)
    assert run(missing_anchor).returncode != 0

    # Duplicate anchor
    dup = tmp_path / "dup"
    (dup / "etc").mkdir(parents=True)
    (dup / "usr/libexec/albox").mkdir(parents=True)
    (dup / "etc/inittab").write_text("tty1::respawn:/sbin/getty 38400 -\ntty1::respawn:/sbin/getty 38400 -\n")
    h = dup / "usr/libexec/albox/albox-tty1-getty"
    h.write_text("#!/bin/sh\n")
    h.chmod(0o755)
    assert run(dup).returncode != 0

    # Missing helper
    no_helper = tmp_path / "no_helper"
    (no_helper / "etc").mkdir(parents=True)
    (no_helper / "etc/inittab").write_text("tty1::respawn:/sbin/getty 38400 -\n")
    assert run(no_helper).returncode != 0


def test_hostname_and_shell_prompt(tmp_path):
    base_files = (ROOT / "meta-solovox/recipes-core/base-files/base-files_%.bbappend").read_text()
    assert 'hostname:solovox-z8pro = "albox"' in base_files
    assert 'hostname:solovox-z8pro = "solovox"' not in base_files

    machine = (ROOT / "meta-solovox/conf/machine/solovox-z8pro.conf").read_text()
    assert 'ALBOX_BOX_NAME = "z8pro"' in machine

    common = (ROOT / "meta-albox/recipes-core/images/albox-image-common.inc").read_text()
    assert 'ALBOX_BOX_NAME ??= ""' in common
    assert 'ROOTFS_POSTPROCESS_COMMAND += " albox_install_profile_prompt;"' in common
    assert 'do_rootfs[vardeps] += "ALBOX_BOX_NAME IMAGE_BASENAME albox_install_profile_prompt"' in common
    assert 'ROOTFS_POSTPROCESS_COMMAND:append = " ${@\'albox_overlay_write_lower_id;\'' in common

    match = re.search(r"^albox_install_profile_prompt\(\) \{\n(.*?)^\}", common, re.M | re.S)
    assert match, "missing albox_install_profile_prompt"
    script = "albox_install_profile_prompt() {\n" + match.group(1) + "\n}\nalbox_install_profile_prompt\n"

    def install(root, image_basename, box_name):
        env = dict(
            os.environ,
            IMAGE_ROOTFS=str(root),
            sysconfdir="/etc",
            IMAGE_BASENAME=image_basename,
            ALBOX_BOX_NAME=box_name,
        )
        res = subprocess.run(["/bin/sh", "-e", "-c", script], env=env, capture_output=True, text=True)
        assert res.returncode == 0, res.stderr
        return root / "etc/profile.d/albox-prompt.sh"

    # With box name (solovox-z8pro)
    r1 = tmp_path / "z8pro"
    r1.mkdir()
    p1 = install(r1, "albox-image-graphics", "z8pro")
    assert stat.S_IMODE(p1.stat().st_mode) == 0o644
    text1 = p1.read_text()
    assert '_albox_tag="-graphics-z8pro"' in text1

    # Without box name (e.g. raspberrypi5)
    r2 = tmp_path / "pi"
    r2.mkdir()
    p2 = install(r2, "albox-image-graphics", "")
    assert stat.S_IMODE(p2.stat().st_mode) == 0o644
    assert '_albox_tag="-graphics"' in p2.read_text()

    # Empty image_short (empty IMAGE_BASENAME)
    r3 = tmp_path / "empty_img"
    r3.mkdir()
    p3 = install(r3, "", "z8pro")
    assert '_albox_tag="-z8pro"' in p3.read_text()

    # Execute generated snippet in busybox ash with a build stamp file (no trailing newline)
    build_file = tmp_path / "build"
    build_file.write_text("20261230224500")
    snippet = p1.read_text().replace("/etc/albox-platform/build", str(build_file))
    probe = tmp_path / "probe.sh"
    probe.write_text(f"PS1='initial '\n. {tmp_path}/snip.sh\nprintf '%s\\n' \"$PS1\"\n")
    (tmp_path / "snip.sh").write_text(snippet)
    ash = subprocess.run(["/usr/bin/busybox", "ash", str(probe)], capture_output=True, text=True, check=True)
    assert ash.stdout == "\\u@\\h-graphics-z8pro-20261230224500:\\w\\$ \n"

    # Empty stamp file omits the trailing dash
    build_file.write_text("")
    ash_empty_stamp = subprocess.run(["/usr/bin/busybox", "ash", str(probe)], capture_output=True, text=True, check=True)
    assert ash_empty_stamp.stdout == "\\u@\\h-graphics-z8pro:\\w\\$ \n"
    assert ash_empty_stamp.stderr == ""

    # Missing stamp file omits the trailing dash with empty stderr
    build_file.unlink()
    ash_missing_stamp = subprocess.run(["/usr/bin/busybox", "ash", str(probe)], capture_output=True, text=True, check=True)
    assert ash_missing_stamp.stdout == "\\u@\\h-graphics-z8pro:\\w\\$ \n"
    assert ash_missing_stamp.stderr == ""

    # Non-interactive (empty PS1) leaves PS1 empty
    probe_empty = tmp_path / "probe_empty.sh"
    probe_empty.write_text(f"PS1=''\n. {tmp_path}/snip.sh\nprintf '<%s>\\n' \"$PS1\"\n")
    ash_empty = subprocess.run(["/usr/bin/busybox", "ash", str(probe_empty)], capture_output=True, text=True, check=True)
    assert ash_empty.stdout == "<>\n"
