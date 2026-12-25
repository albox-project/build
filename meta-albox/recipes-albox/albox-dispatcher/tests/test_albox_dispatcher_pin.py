from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
RECIPE = ROOT / "meta-albox/recipes-albox/albox-dispatcher/albox-dispatcher_0.1.0.bb"


def test_dispatcher_recipe_pin_and_scope():
    text = RECIPE.read_text()
    assert 'SRCREV = "269adec812b0cd627f977dcaf59de3bb7c1866fc"' in text
    assert 'SRCREV_albox-ipc' not in text
    assert 'crate://crates.io/albox-ipc/0.1.0' in (RECIPE.parent / 'albox-dispatcher-crates.inc').read_text()
    assert 'file://com.albox.system.dispatcher.toml' in text
    assert 'install -m 0644 ${WORKDIR}/com.albox.system.dispatcher.toml' in text
    assert 'LICENSE = "Unlicense"' in text
    assert "fake-registry" not in text
    assert "launcher-fixture" not in text
    assert "setuid" not in text
    assert "install -m 0755" in text
