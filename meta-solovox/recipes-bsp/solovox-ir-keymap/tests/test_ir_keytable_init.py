#!/usr/bin/env python3
import os
import stat
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
RECIPE = ROOT / "meta-solovox/recipes-bsp/solovox-ir-keymap"
SCRIPT = RECIPE / "files/ir-keytable.initd"
OPENRC_RUN = ROOT / "meta-albox/recipes-init/openrc/tests/openrc_run.sh"
KEYMAP = RECIPE / "files/solovox-z8pro.toml"
BLUETOOTH_RULES = RECIPE / "files/70-mg4-remote.rules"
RC_MAPS_CFG = RECIPE / "files/rc_maps.cfg"
MACHINE_CONF = ROOT / "meta-solovox/conf/machine/solovox-z8pro.conf"
IMAGE_INC = ROOT / "meta-albox/recipes-core/images/albox-image-simple-graphics-common.inc"

SCANCODES = {
    "0x9f700": "KEY_UP",
    "0x9f701": "KEY_DOWN",
    "0x9f703": "KEY_LEFT",
    "0x9f702": "KEY_RIGHT",
    "0x9f71f": "KEY_ENTER",
    "0x9f71c": "KEY_ESC",
    "0x9f70c": "KEY_HOME",
    "0x9f71a": "KEY_MENU",
    "0x9f70a": "KEY_POWER",
    "0x9f758": "KEY_VOLUMEUP",
    "0x9f75d": "KEY_VOLUMEDOWN",
    "0x9f70d": "KEY_MUTE",
}

# HID usages of the MG4 Bluetooth remote and the infrared code of the same button.
BLUETOOTH_USAGES = {
    "c0041": "0x9f71f",
    "c0224": "0x9f71c",
    "c0223": "0x9f70c",
    "c002a": "0x9f71a",
}


def fail(message):
    raise AssertionError(message)


def check_static():
    text = SCRIPT.read_text()
    if "install" in text:
        fail("init script uses install")
    if "PROTO=${IR_PROTO:-nec}" not in text:
        fail("default protocol is not nec")

    keymap = KEYMAP.read_text()
    if "[[protocols]]" not in keymap:
        fail("keymap lacks [[protocols]]")
    if 'name = "solovox_z8pro"' not in keymap:
        fail("keymap lacks name")
    if 'protocol = "nec"' not in keymap:
        fail("keymap protocol is not nec")
    if "<proto>" in keymap:
        fail("keymap still has a placeholder")
    if "[protocols.scancodes]" not in keymap:
        fail("keymap lacks scancodes table")
    for scancode, key in SCANCODES.items():
        if f'{scancode} = "{key}"' not in keymap:
            fail(f"keymap lacks {scancode} = {key}")

    rules = BLUETOOTH_RULES.read_text()
    for usage, scancode in BLUETOOTH_USAGES.items():
        key = SCANCODES[scancode].removeprefix("KEY_").lower()
        if f'ENV{{KEYBOARD_KEY_{usage}}}="{key}"' not in rules:
            fail(f"Bluetooth rule lacks {usage} = {key}")

    if RC_MAPS_CFG.read_text().strip() != "* rc-empty /etc/rc_keymaps/solovox-z8pro.toml":
        fail("rc_maps.cfg content mismatch")
    if 'VIRTUAL-RUNTIME_ir-keytable-keymaps:solovox-z8pro = "solovox-ir-keymap"' not in MACHINE_CONF.read_text():
        fail("machine config lacks keymap override")
    image_install = IMAGE_INC.read_text()
    # ir-keytable depends on the keymap package that the machine config names.
    if "ir-keytable" not in image_install:
        fail("image install lacks ir-keytable")


def make_stub(path, body):
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def run_script(tmp, command="start", proto="nec", rc_dev_present=True, modprobe_ok=True, keytable_ok=True):
    bindir = tmp / "bin"
    log = tmp / "log"
    bindir.mkdir(exist_ok=True)
    stub_modprobe = bindir / "modprobe"
    stub_keytable = bindir / "ir-keytable"
    make_stub(stub_modprobe, f'echo "modprobe $*" >> "{log}"\n' + ("" if modprobe_ok else "exit 1\n"))
    make_stub(stub_keytable, f'echo "ir-keytable $*" >> "{log}"\n' + ("" if keytable_ok else "exit 1\n"))

    rc_dev = tmp / "rc0"
    if rc_dev_present:
        rc_dev.mkdir(exist_ok=True)

    rc_maps = tmp / "rc_maps.cfg"
    rc_maps.write_text(RC_MAPS_CFG.read_text())

    env = os.environ.copy()
    env.update({
        "PATH": f"{bindir}:{env['PATH']}",
        "IR_PROTO": proto,
        "IR_KEYTABLE": str(stub_keytable),
        "RC_MAPS": str(rc_maps),
        "RC_DEV_DIR": str(rc_dev),
        "MODPROBE": str(stub_modprobe),
    })
    result = subprocess.run(["busybox", "sh", str(OPENRC_RUN), str(SCRIPT), command], env=env, capture_output=True, text=True)
    lines = log.read_text().splitlines() if log.exists() else []
    return result, lines, rc_maps


def check_runtime():
    result, lines, rc_maps = run_script(Path(tempfile.mkdtemp()))
    if result.returncode != 0:
        fail(f"start failed: {result.stderr}")
    if lines != ["modprobe ir-nec-decoder", f"ir-keytable -a {rc_maps}"]:
        fail(f"unexpected start sequence: {lines}")

    for proto, decoder in (("rc-6", "ir-rc6-decoder"), ("rc-5", "ir-rc5-decoder"), ("rc-mm", "ir-rcmm-decoder")):
        _, lines, _ = run_script(Path(tempfile.mkdtemp()), proto=proto)
        if not lines or lines[0] != f"modprobe {decoder}":
            fail(f"wrong decoder for {proto}: {lines}")

    result, lines, _ = run_script(Path(tempfile.mkdtemp()), modprobe_ok=False)
    if result.returncode != 0 or len(lines) != 2:
        fail(f"built-in decoder case failed: {result.returncode} {lines}")

    result, lines, _ = run_script(Path(tempfile.mkdtemp()), rc_dev_present=False)
    if result.returncode != 0 or lines:
        fail(f"missing rc0 case failed: {result.returncode} {lines}")

    result, _, _ = run_script(Path(tempfile.mkdtemp()), keytable_ok=False)
    if result.returncode == 0:
        fail("ir-keytable failure did not propagate")

    result, lines, _ = run_script(Path(tempfile.mkdtemp()), command="stop")
    if result.returncode != 0 or lines:
        fail("stop failed")

    # The keymap must be there before anything reads keys.
    result, _, _ = run_script(Path(tempfile.mkdtemp()), command="depend")
    if "before seatd" not in result.stdout.splitlines():
        fail("not ordered before seatd")


def main():
    check_static()
    check_runtime()
    print("PASS")


if __name__ == "__main__":
    main()
