#!/usr/bin/env python3
"""Static regression checks for the albox Wayland PoC image."""
from pathlib import Path
import hashlib

ROOT = Path(__file__).resolve().parents[4]
IMAGE = ROOT / 'meta-albox/recipes-core/images/albox-image-wayland.bb'
HEADLESS = ROOT / 'meta-albox/recipes-core/images/albox-image-headless.bb'
SIMPLE = ROOT / 'meta-albox/recipes-core/images/albox-image-simple-graphics.bb'
DISTRO = ROOT / 'meta-albox/conf/distro/albox.conf'
COMPOSITOR = ROOT / 'meta-albox/recipes-graphics/albox-compositor/albox-compositor_0.1.0.bb'
CRATES = COMPOSITOR.with_name('albox-compositor-crates.inc')
LAUNCHER = ROOT / 'meta-albox/recipes-albox/albox-launcher/albox-launcher_0.1.0.bb'
LAUNCHER_TARBALL = LAUNCHER.parent / 'files/albox-launcher-0.1.0.tar.gz'
SGC_LAUNCHER = ROOT / 'meta-albox/recipes-albox/albox-launcher/albox-launcher-sgc_0.1.0.bb'
LAUNCHER_COMMIT = '2880dd79ff47b35ecb6d7552a727a7318d6d4db8'
COMMIT = '62c5cb28b4e72b4033f1c6841dccabc0441c10a3'
IPC_REV = 'b1ad625239705bd519aaaf1ee21141a031398961'


def test_distro_enables_wayland_without_removing_it():
    text = DISTRO.read_text()
    features = [line for line in text.splitlines() if line.startswith('DISTRO_FEATURES = ')]
    assert len(features) == 1 and 'wayland' in features[0].split('"')[1].split()
    removal = [line for line in text.splitlines() if line.startswith('DISTRO_FEATURES:remove')]
    assert len(removal) == 1
    assert 'wayland' not in removal[0]
    for feature in ('systemd', 'x11', 'bluetooth'):
        assert feature in removal[0]


def test_image_reuses_headless_with_overlay_dev_profile():
    text = IMAGE.read_text()
    assert 'require recipes-core/images/albox-image-headless.bb' in text
    assert 'simple-graphics-common.inc' not in text
    assert 'ALBOX_BOOT_PROFILE:solovox-z8pro = "dev"' in text
    assert 'IMAGE_FEATURES:remove:solovox-z8pro = "read-only-rootfs"' in text
    for package in ('seatd', 'wayland', 'wayland-utils', 'libinput', 'libdrm', 'libgbm',
                    'mesa-megadriver', 'libegl-mesa', 'libgles2-mesa', 'libxkbcommon',
                    'xkeyboard-config', 'ir-keytable', 'solovox-ir-keymap', 'albox-compositor',
                    'albox-launcher', 'ttf-dejavu-sans'):
        assert package in text
    for forbidden in ('sgc-examples', 'flutter-drm-sgc-backend', 'flutter-drm-sgc-so'):
        assert forbidden not in text
    assert 'albox-launcher-sgc' not in text
    assert 'rc5.d' not in text
    common = (IMAGE.parent / 'albox-image-common.inc').read_text()
    assert 'albox_overlay_rootfs()' in common
    boot_code = [line for line in text.splitlines() if 'albox_overlay' in line or 'mount -t' in line]
    assert not boot_code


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
    assert '${D}${sysconfdir}/albox/compositor-managed.toml' in text
    assert '${sysconfdir}/albox/compositor-managed.toml' in text.split('FILES:${PN} +=', 1)[1]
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
    assert '${D}${sysconfdir}/albox/compositor.toml' in text
    cfg = tomllib.loads((COMPOSITOR.parent / 'files/compositor.toml').read_text())
    assert len(cfg['apps']) == 1
    assert 'role' not in cfg['apps'][0]
    assert cfg['apps'][0]['command'] == '/usr/bin/albox-launcher'


def test_headless_does_not_autostart_compositor():
    text = HEADLESS.read_text()
    assert 'albox-compositor' not in text
    install_lines = [line for line in IMAGE.read_text().splitlines()
                     if line.startswith('IMAGE_INSTALL')]
    assert all('rc' not in line and 'init.d' not in line for line in install_lines)


def test_old_graphics_image_keeps_sgc():
    text = SIMPLE.read_text()
    assert 'sgc-examples' in text
    assert 'albox-image-simple-graphics-common.inc' in text


def test_sgc_launcher_conflicts_with_wayland_recipe():
    text = SGC_LAUNCHER.read_text()
    assert 'RCONFLICTS:${PN} = "albox-launcher"' in text


def test_wayland_launcher_recipe():
    text = LAUNCHER.read_text()
    assert LAUNCHER_COMMIT in text
    assert 'git://' not in text and 'SRCREV' not in text
    expected = hashlib.sha256(LAUNCHER_TARBALL.read_bytes()).hexdigest()
    assert f'SRC_URI[sha256sum] = "{expected}"' in text
    assert '--no-default-features --features backend-wayland,renderer-femtovg,renderer-software' in text
    for dep in ('wayland', 'libxkbcommon', 'libgbm', 'libegl-mesa', 'libgles2-mesa',
                'mesa-megadriver', 'ttf-dejavu-sans'):
        assert dep in text.split('RDEPENDS:${PN}')[1].splitlines()[0]
    assert 'RCONFLICTS:${PN} = "albox-launcher-sgc"' in text
    assert 'init.d' not in text and 'rc5.d' not in text
    assert 'albox-launcher-crates.inc' in text


# --- Board smoke script: executed under BusyBox sh against stub processes ----

import os
import shutil
import subprocess
import sys

import pytest

SMOKE = Path(__file__).with_name('smoke_wayland_z8.sh')
BUSYBOX = shutil.which('busybox')

STUB_COMPOSITOR = r'''#!/usr/bin/env python3
import os, signal, socket, subprocess, sys, time

def say(line):
    print(line, flush=True)

state = os.environ['STUB_STATE']
modes = os.environ['STUB_MODES'].split(',')
n = len(os.listdir(state))
open(os.path.join(state, str(n)), 'w').close()
mode = modes[min(n, len(modes) - 1)]

runtime = os.environ['XDG_RUNTIME_DIR']
path = os.path.join(runtime, 'albox-compositor-0')
srv = socket.socket(socket.AF_UNIX)
srv.bind(path)
say('BOARD_DRM_HDMI connector=HDMI-A-1 mode=1920x1080')
say('BOARD_DRM_MODE connector=HDMI-A-1 1920x1080')
if mode == 'pre_stale':
    say('BOARD_DRM_TEARDOWN connector=HDMI-A-1 card=/dev/dri/card0')
if mode == 'pre_fatal':
    say('BOARD_DRM_FATAL something')
sleep = ['sleep', '3' if mode == 'launcher_alive' else '600']
def die_with_parent():
    import ctypes
    ctypes.CDLL(None).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG

launcher = subprocess.Popen(sleep, preexec_fn=None if mode == 'launcher_alive' else die_with_parent)
say('LAUNCHER_SPAWNED pid=%d index=0 program=/usr/bin/albox-launcher' % launcher.pid)
if mode == 'restart':
    say('LAUNCHER_SPAWNED pid=%d index=0 program=/usr/bin/albox-launcher' % launcher.pid)

def shutdown(signum, frame):
    if mode == 'hang':
        return
    if mode != 'no_shutdown':
        say('BOARD_SHUTDOWN signal')
    reaped = 'LAUNCHER_REAPED signal=15 code=-1 index=0 program=/usr/bin/albox-launcher'
    teardown = 'BOARD_DRM_TEARDOWN connector=HDMI-A-1 card=/dev/dri/card0'
    if mode != 'launcher_alive':
        launcher.terminate()
        launcher.wait()
    if mode == 'out_of_order':
        say(teardown)
        say(reaped)
    else:
        if mode != 'missing_reaped':
            say(reaped)
        say(teardown)
        if mode == 'duplicate_teardown':
            say(teardown)
    os.unlink(path)
    sys.exit(3 if mode == 'nonzero' else 0)

signal.signal(signal.SIGTERM, shutdown)
signal.signal(signal.SIGINT, shutdown)
while True:
    time.sleep(0.05)
'''

DRIVER = r'''
SMOKE_SOURCE_ONLY=1
. "$SMOKE"
RUN_DIR="$WORK/run"
DETAILS="$RUN_DIR/details"
mkdir -p "$RUN_DIR"
compositor="$WORK/compositor"
client=/bin/true
seatd_running() { return 0; }
SHUTDOWN_POLLS=15
%s
'''


def run_smoke(tmp_path, body, modes='ok'):
    work = tmp_path
    stub = work / 'compositor'
    stub.write_text(STUB_COMPOSITOR)
    stub.chmod(0o755)
    (work / 'state').mkdir(exist_ok=True)
    env = dict(os.environ, SMOKE=str(SMOKE), WORK=str(work), STUB_STATE=str(work / 'state'),
               STUB_MODES=modes)
    return subprocess.run([BUSYBOX, 'sh', '-c', DRIVER % body], env=env, text=True,
                          capture_output=True, timeout=120)


needs_busybox = pytest.mark.skipif(BUSYBOX is None, reason='busybox not installed')
SUCCESS_MARKERS = ('SHUTDOWN_SIGTERM_OK', 'SHUTDOWN_SIGINT_OK', 'COMPOSITOR_LINK_START_OK')
FULL = 'run_shutdown_checks && note "COMPOSITOR_LINK_START_OK build=1"'


def test_smoke_script_syntax_and_pin():
    if BUSYBOX:
        subprocess.run([BUSYBOX, 'sh', '-n', str(SMOKE)], check=True)
    assert f'COMPOSITOR_PIN="{COMMIT}"' in SMOKE.read_text()


@needs_busybox
def test_smoke_term_and_int_success(tmp_path):
    result = run_smoke(tmp_path, FULL)
    out = result.stdout
    assert result.returncode == 0, out + result.stderr
    for text in ('RUN_TERM LAUNCHER_REAPED', 'RUN_TERM BOARD_DRM_TEARDOWN',
                 'RUN_INT LAUNCHER_REAPED', 'RUN_INT BOARD_DRM_TEARDOWN',
                 'RUN_TERM_PASSED', 'RUN_INT_PASSED', *SUCCESS_MARKERS):
        assert text in out, text
    assert out.index('SHUTDOWN_SIGTERM_OK') > out.index('RUN_INT_PASSED')


@needs_busybox
@pytest.mark.parametrize('mode,message', [
    ('missing_reaped', 'LAUNCHER_REAPED'),
    ('duplicate_teardown', 'BOARD_DRM_TEARDOWN'),
    ('no_shutdown', 'BOARD_SHUTDOWN'),
    ('out_of_order', 'out of order'),
    ('pre_stale', 'before signal'),
    ('pre_fatal', 'before signal'),
    ('restart', 'exactly one LAUNCHER_SPAWNED'),
    ('nonzero', 'status 3'),
    ('hang', 'SIGKILL'),
    ('launcher_alive', 'still alive'),
])
def test_smoke_bad_run_fails_closed(tmp_path, mode, message):
    result = run_smoke(tmp_path, FULL, modes=mode)
    out = result.stdout
    assert result.returncode != 0
    assert 'SMOKE_FAIL' in out and message in out, out
    for marker in SUCCESS_MARKERS:
        assert marker not in out


@needs_busybox
def test_smoke_good_first_run_bad_second_run(tmp_path):
    result = run_smoke(tmp_path, FULL, modes='ok,nonzero')
    out = result.stdout
    assert result.returncode != 0
    assert 'RUN_TERM_PASSED' in out and 'SMOKE_FAIL INT: compositor exited with status 3' in out
    for marker in SUCCESS_MARKERS:
        assert marker not in out


@needs_busybox
def test_smoke_stamp_pin_and_version_checks(tmp_path):
    good = 'albox-compositor 0.1.0 ' + COMMIT
    other = 'c' * 40
    body = f'''
check_stamp 2026 2026 && echo stamp_ok
check_stamp 2025 2026 || echo stamp_wrong
check_stamp "" "" || echo stamp_empty
EXPECTED_COMPOSITOR_HASH={COMMIT}; check_pin && echo pin_ok
EXPECTED_COMPOSITOR_HASH={other}; check_pin || echo pin_wrong
check_version "{good}" && echo version_ok
check_version "albox-compositor 0.1.0 {other}" || echo version_wrong_hash
check_version "albox-compositor 0.1.0 unknown" || echo version_unknown
'''
    result = run_smoke(tmp_path, body)
    assert result.stdout.split() == ['stamp_ok', 'stamp_wrong', 'stamp_empty', 'pin_ok',
                                     'pin_wrong', 'version_ok', 'version_wrong_hash',
                                     'version_unknown']
