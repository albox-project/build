from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
RECIPE = ROOT / "meta-albox/recipes-albox/albox-dispatcher/albox-dispatcher_0.1.0.bb"


def test_dispatcher_recipe_pin_and_scope():
    text = RECIPE.read_text()
    assert 'SRCREV = "a3a5bc3ce13cd1ba42ae8e7475409c59b0bb90de"' in text
    assert 'SRCREV_albox-ipc = "54ec144bbad3963bda885c8be28d2de11100377d"' in text
    assert 'file://com.albox.system.dispatcher.toml' in text
    assert 'install -m 0644 ${WORKDIR}/com.albox.system.dispatcher.toml' in text
    assert 'LICENSE = "Unlicense"' in text
    assert "fake-registry" not in text
    assert "launcher-fixture" not in text
    assert "setuid" not in text
    assert "install -m 0755" in text
