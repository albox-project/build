from pathlib import Path
import os
import re
import stat
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[4]
IMAGE = ROOT / "meta-albox/recipes-core/images/albox-image-managed-dev.bb"

def test_managed_image_composition():
	text = IMAGE.read_text()
	assert "require recipes-core/images/albox-image-headless.bb" in text
	for package in ("albox-dispatcher", "albox-compositor", "albox-launcher-fixture", "albox-managed-init"):
		assert package in text
	assert "inherit albox-spawn-table" in text
	assert "albox-launcher-wayland" not in text
	assert "fake-registry" not in text
	print("NO_OLD_LAUNCHER_IN_MANAGED PASS")

def managed_script():
	text = IMAGE.read_text()
	match = re.search(r"^ALBOX_MANAGED_SUID_STRIP = \"([^\"]+)\"$", text, re.M)
	body = re.search(r"albox_managed_strip_privilege_bits\(\) \{\n(.*?)\n\}", text, re.S)
	assert match and body
	assert "ROOTFS_POSTPROCESS_COMMAND:prepend = \"albox_managed_strip_privilege_bits; \"" in text
	assert "ROOTFS_POSTPROCESS_COMMAND:append = \"albox_managed_strip_privilege_bits" not in text
	script = "bbfatal() { echo \"$*\" >&2; exit 1; }\nalbox_managed_strip_privilege_bits() {\n" + body.group(1) + "\n}\nalbox_managed_strip_privilege_bits\n"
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
	env = dict(os.environ, IMAGE_ROOTFS=str(root), ALBOX_MANAGED_SUID_STRIP=listed)
	if path is not None:
		env["PATH"] = path
	return subprocess.run(["/bin/sh", "-c", script], env=env, capture_output=True, text=True)

def test_managed_image_strips_privilege_bits():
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
	print("MANAGED_NO_PRIV_BITS PASS")
