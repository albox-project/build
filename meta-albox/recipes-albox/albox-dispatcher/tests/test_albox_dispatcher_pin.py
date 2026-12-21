from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
RECIPE = ROOT / "meta-albox/recipes-albox/albox-dispatcher/albox-dispatcher_0.1.0.bb"


def test_dispatcher_recipe_pin_and_scope():
    text = RECIPE.read_text()
    assert 'SRCREV = "67622f623e99089099b727ddde36397cc8efbba3"' in text
    assert 'SRCREV_albox-ipc = "7c6b16f751f3d85df135907db172adfd800efb09"' in text
    assert 'file://com.albox.system.dispatcher.toml' in text
    assert 'install -m 0644 ${WORKDIR}/com.albox.system.dispatcher.toml' in text
    assert 'LICENSE = "Unlicense"' in text
    assert "fake-registry" not in text
    assert "launcher-fixture" not in text
    assert "setuid" not in text
    assert "install -m 0755" in text
