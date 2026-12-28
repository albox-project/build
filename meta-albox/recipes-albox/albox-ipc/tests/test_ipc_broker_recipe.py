from __future__ import annotations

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


def test_identity_files_come_from_the_component_sources() -> None:
    # The contents are tested in each component repo, the uid by the image hook.
    assert not list(RECIPES.glob('*/files/com.albox.system.*.toml'))
    owners = {
        'albox-dispatcher': ('com.albox.system.dispatcher',),
        'albox-registry': ('com.albox.system.registry', 'com.albox.system.alboxregctl'),
    }
    for component, names in owners.items():
        text = (RECIPES / component / f'{component}_0.1.0.bb').read_text()
        assert 'file://com.albox.system.' not in text
        assert '${sysconfdir}/albox-ipc-broker/identity.d' in text
        for name in names:
            assert (f'install -m 0644 ${{S}}/files/albox-ipc/{name}.toml '
                    '${D}${sysconfdir}/albox-ipc-broker/identity.d/') in text
    print("IDENTITY_FILES PASS")
