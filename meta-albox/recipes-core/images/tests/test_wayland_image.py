#!/usr/bin/env python3
"""Static regression checks for the albox Wayland PoC image."""
from pathlib import Path
import hashlib
import tarfile

ROOT = Path(__file__).resolve().parents[4]
IMAGE = ROOT / 'meta-albox/recipes-core/images/albox-image-wayland.bb'
HEADLESS = ROOT / 'meta-albox/recipes-core/images/albox-image-headless.bb'
SIMPLE = ROOT / 'meta-albox/recipes-core/images/albox-image-simple-graphics.bb'
DISTRO = ROOT / 'meta-albox/conf/distro/albox.conf'
COMPOSITOR = ROOT / 'meta-albox/recipes-graphics/albox-compositor/albox-compositor_0.1.0.bb'
CRATES = COMPOSITOR.with_name('albox-compositor-crates.inc')
TARBALL = COMPOSITOR.parent / 'files/albox-compositor-0.1.0.tar.gz'
LAUNCHER = ROOT / 'meta-albox/recipes-albox/albox-launcher/albox-launcher-wayland_0.1.0.bb'
LAUNCHER_TARBALL = LAUNCHER.parent / 'files/albox-launcher-wayland-0.1.0.tar.gz'
LAUNCHER_COMMIT = '2880dd79ff47b35ecb6d7552a727a7318d6d4db8'
COMMIT = 'b01d3666aa999d85e8fa3ba8a7ea0bc1984e83e4'
TARBALL_SHA256 = '47818801be6ad300180c6d3e755f31eb831e596d517800222176e71b214a968f'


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
                    'albox-launcher-wayland', 'ttf-dejavu-sans'):
        assert package in text
    for forbidden in ('sgc-examples', 'flutter-drm-sgc-backend', 'flutter-drm-sgc-so'):
        assert forbidden not in text
    assert 'albox-launcher' not in text.replace('albox-launcher-wayland', '')
    assert 'rc5.d' not in text
    common = (IMAGE.parent / 'albox-image-common.inc').read_text()
    assert 'albox_overlay_rootfs()' in common
    boot_code = [line for line in text.splitlines() if 'albox_overlay' in line or 'mount -t' in line]
    assert not boot_code


def test_compositor_source_is_pinned_archive():
    text = COMPOSITOR.read_text()
    assert COMMIT in text
    assert 'git://' not in text and 'SRCREV' not in text
    assert 'file://albox-compositor-${PV}.tar.gz' in text
    expected = hashlib.sha256(TARBALL.read_bytes()).hexdigest()
    assert expected == TARBALL_SHA256
    assert f'SRC_URI[sha256sum] = "{expected}"' in text
    assert f'export ALBOX_GIT_HASH = "{COMMIT}"' in text
    with tarfile.open(TARBALL, 'r:gz') as archive:
        names = archive.getnames()
    for path in ('Cargo.lock', 'Cargo.toml', 'LICENSE', 'bins/albox-compositor/Cargo.toml',
                 'crates/albox-compositor-core/Cargo.toml'):
        assert any(name.endswith('/' + path) for name in names), path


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
    assert crates.count('crate://crates.io/') == crates.count('.sha256sum] =')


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
    assert 'RCONFLICTS:${PN} = "albox-launcher"' in text
    assert 'init.d' not in text and 'rc5.d' not in text
    assert 'albox-launcher-wayland-crates.inc' in text
