from pathlib import Path
import os
import re
import stat
import subprocess
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[4]
IMAGE = ROOT / "meta-albox/recipes-core/images/albox-image-graphics.bb"
ESSENTIAL = ROOT / "meta-albox/recipes-core/images/albox-image-essential.bb"
SIMPLE = ROOT / "meta-albox/recipes-core/images/albox-image-simple-graphics.bb"
DISTRO = ROOT / "meta-albox/conf/distro/albox.conf"
COMPOSITOR = ROOT / "meta-albox/recipes-albox/albox-compositor/albox-compositor_0.1.0.bb"
CRATES = COMPOSITOR.with_name('albox-compositor-crates.inc')
COMMIT = '1952c56ee77e67584fe1717074abe6e416947962'
IPC_REV = 'b1ad625239705bd519aaaf1ee21141a031398961'

def test_graphics_image_composition():
	text = IMAGE.read_text()
	assert "require recipes-core/images/albox-image-essential.bb" in text
	for package in ("albox-dispatcher", "albox-compositor", "albox-launcher-fixture", "albox-managed-init"):
		assert package in text
	assert "inherit albox-spawn-table" in text
	assert "albox-launcher-sgc" not in text
	assert "fake-registry" not in text
	print("NO_OLD_LAUNCHER_IN_GRAPHICS PASS")

def managed_script():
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
	listed, script = managed_script()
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

    for feature in ('systemd', 'x11', 'bluetooth'):

        assert feature in removal[0]

def test_compositor_source_is_pinned_git_revision():

    text = COMPOSITOR.read_text()

    archive = COMPOSITOR.parent / 'files' / f'albox-compositor-{COMPOSITOR.stem.split("_")[1]}.tar.gz'

    assert f'SRCREV = "{COMMIT}"' in text

    assert f'export ALBOX_GIT_HASH = "{COMMIT}"' in text

    assert 'git://github.com/lulkien/albox-compositor.git;protocol=https;branch=main' in text

    assert f'SRCREV_albox-ipc = "{IPC_REV}"' in text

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

    assert 'git://github.com/albox-project/albox-ipc;protocol=https;name=albox-ipc;branch=main;rev=${SRCREV_albox-ipc}' in crates

    assert crates.count('crate://crates.io/') == crates.count('.sha256sum] =')

def test_compositor_ships_managed_config():

    import tomllib

    text = COMPOSITOR.read_text()

    assert 'file://compositor-managed.toml' in text

    assert '${D}${sysconfdir}/albox-compositor/compositor-managed.toml' in text

    assert '${sysconfdir}/albox-compositor/compositor-managed.toml' in text.split('FILES:${PN} +=', 1)[1]
    assert '${sysconfdir}/' + 'albox/' not in text

    config = tomllib.loads((COMPOSITOR.parent / 'files/compositor-managed.toml').read_text())

    assert config == {

        'control': {'socket': '/run/albox-compositor/control.sock', 'uid': 1501},

        'public_socket': {'enabled': False},

        'recovery': {'stop_flag': '/run/albox/stop'},

    }

    passwd = ROOT / 'meta-albox/recipes-core/albox-managed-init/files/passwd'

    albox_sys = next(line for line in passwd.read_text().splitlines()

                     if line.startswith('albox-sys:'))

    assert config['control']['uid'] == int(albox_sys.split(':')[2])

def test_compositor_ships_roleless_default_config():

    import tomllib

    text = COMPOSITOR.read_text()

    assert 'file://compositor.toml' in text

    assert '${D}${sysconfdir}/albox-compositor/compositor.toml' in text
    assert '${sysconfdir}/' + 'albox/' not in text

    cfg = tomllib.loads((COMPOSITOR.parent / 'files/compositor.toml').read_text())

    assert len(cfg['apps']) == 1

    assert 'role' not in cfg['apps'][0]

    assert cfg['apps'][0]['command'] == '/usr/bin/albox-launcher'

def test_essential_does_not_autostart_compositor():

    text = ESSENTIAL.read_text()

    assert 'albox-compositor' not in text

    install_lines = [line for line in IMAGE.read_text().splitlines()

                     if line.startswith('IMAGE_INSTALL')]

    assert all('rc' not in line and 'init.d' not in line for line in install_lines)

def test_simple_graphics_image_keeps_sgc():

    text = SIMPLE.read_text()

    assert 'sgc-examples' in text

    assert 'albox-image-simple-graphics-common.inc' in text


def test_registry_only_in_graphics_and_build_time_check():
    text = IMAGE.read_text()
    assert "albox-registry" in text.split("IMAGE_INSTALL:append", 1)[1].splitlines()[0]
    assert "fake-registry" not in text and "albox-launcher-sgc" not in text
    assert 'do_rootfs[depends] += "albox-registry-native:do_populate_sysroot"' in text
    assert 'ROOTFS_POSTPROCESS_COMMAND:append = " albox_graphics_check_preferences; "' in text
    assert 'albox-registry check --allow-nonroot-owner "${IMAGE_ROOTFS}${sysconfdir}/albox-preference"' in text
    for other in (ESSENTIAL, SIMPLE):
        assert "albox-registry" not in other.read_text()
    pref = ROOT / "meta-albox/recipes-albox/albox-registry/files/ui.toml"
    fixture = ROOT / "meta-albox/recipes-albox/albox-launcher-fixture/files/session.toml"
    assert tomllib.loads(pref.read_text())["properties"]["language"]["allowed"]["values"] == ["en", "vi"]
    assert tomllib.loads(fixture.read_text())["properties"]["launcher_id"]["default"] == "launcher-fixture"
    print("NO_OLD_LAUNCHER_IN_GRAPHICS PASS")


def _check_preferences_function() -> str:
    text = IMAGE.read_text()
    match = re.search(r"^albox_graphics_check_preferences\(\) \{\n(.*?)^\}", text, re.M | re.S)
    assert match, "graphics image must run registry declaration validation"
    return "bbfatal() { echo \"$*\" >&2; exit 1; }\nalbox_graphics_check_preferences() {\n" + match.group(1) + "\n}\nalbox_graphics_check_preferences\n"

def test_preference_conflict_rejected_by_rootfs_hook(tmp_path):
    candidates = list((ROOT / "tmp/sysroots-components").glob("**/usr/bin/albox-registry"))
    assert candidates, "build albox-registry-native before testing the real declaration checker"
    checker = candidates[0]

    path_dir = tmp_path / "check-bin"
    path_dir.mkdir()
    (path_dir / "albox-registry").symlink_to(checker)
    script = tmp_path / "check.sh"
    script.write_text(_check_preferences_function())
    clean = tmp_path / "clean/etc/albox-preference"
    clean.mkdir(parents=True)
    (clean / "ui.toml").write_text((ROOT / "meta-albox/recipes-albox/albox-registry/files/ui.toml").read_text())
    (clean / "session.toml").write_text((ROOT / "meta-albox/recipes-albox/albox-launcher-fixture/files/session.toml").read_text())
    conflict = tmp_path / "conflict/etc/albox-preference"
    conflict.mkdir(parents=True)
    (conflict / "ui.toml").write_text((clean / "ui.toml").read_text())
    (conflict / "other.toml").write_text(
        'owner = "ui"\n\n[properties.language]\ntype = "string"\ndefault = "en"\n'
    )

    def run(root):
        env = dict(os.environ, IMAGE_ROOTFS=str(root.parents[1]), sysconfdir="/etc")
        env["PATH"] = str(path_dir) + ":" + env.get("PATH", "")
        return subprocess.run(["/bin/sh", str(script)], env=env, capture_output=True, text=True)

    clean_result = run(clean)
    assert clean_result.returncode == 0, clean_result.stderr
    conflict_result = run(conflict)
    assert conflict_result.returncode != 0 and "preference declaration check failed" in conflict_result.stderr
    print("PREF_DECL_CONFLICT_REJECTED PASS")
