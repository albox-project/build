from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
RECIPE = ROOT / "meta-albox/recipes-albox/albox-dispatcher/albox-dispatcher_0.1.0.bb"


def test_dispatcher_recipe_pin_and_scope():
    text = RECIPE.read_text()
    assert 'SRCREV = "5138d254ffcea6ac76eb602536d813b8e3f298a5"' in text
    assert 'LICENSE = "Unlicense"' in text
    assert "fake-registry" not in text
    assert "launcher-fixture" not in text
    assert "setuid" not in text
    assert "install -m 0755" in text
