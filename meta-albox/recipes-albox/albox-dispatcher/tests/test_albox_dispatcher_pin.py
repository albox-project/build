from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
RECIPE = ROOT / "meta-albox/recipes-albox/albox-dispatcher/albox-dispatcher_0.1.0.bb"


def test_dispatcher_recipe_pin_and_scope():
    text = RECIPE.read_text()
    assert 'SRCREV = "e4b54fab72d7c65f414bc51794e0517c1663ca46"' in text
    assert 'SRCREV_albox-ipc' not in text
    crates = (RECIPE.parent / 'albox-dispatcher-crates.inc').read_text()
    assert 'crate://crates.io/albox-ipc/0.2.2' in crates
    assert 'crate://crates.io/albox-ipc-codegen/0.1.0' in crates
    assert 'SRC_URI[albox-ipc-codegen-0.1.0.sha256sum] = "c4647255ec6ffae0d0c28f8165a6934704a142903eaecfff697bc48f18186710"' in crates
    assert 'file://com.albox.system.dispatcher.toml' not in text
    assert 'install -m 0644 ${S}/files/albox-ipc/com.albox.system.dispatcher.toml' in text
    assert 'install -m 0644 ${S}/albox-dispatcher-api/files/albox-ipc/com.albox.system.dispatcher.interface.toml ${D}${datadir}/albox-ipc/interfaces/com.albox.system.dispatcher.toml' in text
    assert 'install -m 0644 ${S}/files/albox-ipc/com.albox.system.dispatcher.acl.toml ${D}${sysconfdir}/albox-ipc-broker/acl.d/com.albox.system.dispatcher.toml' in text
    assert 'LICENSE = "Unlicense"' in text
    assert "fake-registry" not in text
    assert "setuid" not in text
    assert "install -m 0755" in text
