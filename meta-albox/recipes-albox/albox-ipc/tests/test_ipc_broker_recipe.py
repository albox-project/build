from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
RECIPES = ROOT / "meta-albox/recipes-albox"
BROKER = RECIPES / "albox-ipc/albox-ipc-broker_0.1.0.bb"
CRATES = RECIPES / "albox-ipc/albox-ipc-broker-crates.inc"


def test_broker_recipe_and_lockfile_pins() -> None:
    recipe = BROKER.read_text()
    crates = CRATES.read_text()
    assert 'SRCREV = "7c6b16f751f3d85df135907db172adfd800efb09"' in recipe
    assert '--bin albox-ipc-broker' in recipe
    assert 'install -D -m 0755 ${B}/target/${TARGET_SYS}/release/albox-ipc-broker' in recipe
    assert 'install -d -m 0755 ${D}${sysconfdir}/albox-ipc-broker/identity.d' in recipe
    assert 'alboxctl' not in recipe and 'SRCREV_albox-ipc' not in recipe
    assert 'alboxctl' not in crates and '.rlib' not in crates
    assert crates.count('crate://crates.io/') == 20
    assert crates.count('.sha256sum] =') == 20
    assert 'crate://crates.io/toml/0.8.23' in crates
    print("IPC_BROKER_RECIPE PASS")


def test_identity_files_match_albox_sys_and_recipes() -> None:
    files = list(RECIPES.glob('*/files/com.albox.system.*.toml'))
    expected = {
        'com.albox.system.registry.toml',
        'com.albox.system.alboxregctl.toml',
        'com.albox.system.dispatcher.toml',
    }
    assert {path.name for path in files} == expected
    passwd = (ROOT / 'meta-albox/recipes-core/albox-session-init/files/passwd').read_text()
    sys_user = next(line for line in passwd.splitlines() if line.startswith('albox-sys:'))
    uid = int(sys_user.split(':')[2])
    for path in files:
        identity = tomllib.loads(path.read_text())
        assert set(identity) == {'id', 'exe', 'uid'}
        assert path.stem == identity['id']
        assert re.fullmatch(r'com\.albox\.system\.[a-z0-9-]+', identity['id'])
        assert identity['uid'] == uid
        assert identity['exe'].startswith('/usr/bin/')
        owner_dir = path.parent.parent
        recipe = next(owner_dir.glob('*.bb'))
        text = recipe.read_text()
        assert identity['exe'].rsplit('/', 1)[1] in text
        assert f'file://{path.name}' in text
        assert 'install -m 0644' in text
        assert '${sysconfdir}/albox-ipc-broker/identity.d' in text
    print("IDENTITY_FILES PASS")
