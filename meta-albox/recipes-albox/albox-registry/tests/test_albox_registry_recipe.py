import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
RECIPES = ROOT / "meta-albox/recipes-albox"
RECIPE = RECIPES / "albox-registry/albox-registry_0.1.0.bb"


def test_registry_pin_and_client_install() -> None:
    text = RECIPE.read_text()
    assert 'SRCREV = "d1d152f03a5d66d615d8cca50dc11d8be75e3f54"' in text
    assert 'SRCREV_albox-ipc' not in text
    crates = (RECIPE.parent / 'albox-registry-crates.inc').read_text()
    assert 'crate://crates.io/albox-ipc/0.2.2' in crates
    assert 'crate://crates.io/albox-ipc-codegen/0.1.0' in crates
    assert 'SRC_URI[albox-ipc-codegen-0.1.0.sha256sum] = "c4647255ec6ffae0d0c28f8165a6934704a142903eaecfff697bc48f18186710"' in crates
    build_flags = re.search(
        r'^CARGO_BUILD_FLAGS:append:class-target = "([^"]+)"$', text, re.MULTILINE
    )
    assert build_flags is not None
    assert set(build_flags.group(1).split()) == {"-p", "registry-daemon", "alboxregctl"}
    assert 'BBCLASSEXTEND = "native"' in text
    print("REGISTRY_RECIPE PASS")


def test_registry_does_not_inherit_useradd() -> None:
    text = RECIPE.read_text()
    assert "useradd" not in text
    assert "GROUPADD_PARAM" not in text
    assert "com.albox.system.alboxregctl.toml" not in text


def test_registry_alboxregctl_install_keeps_packaged_owner_and_mode() -> None:
    text = RECIPE.read_text()
    assert 'install -m 0750 -o root -g root ${B}/target/${TARGET_SYS}/release/alboxregctl ${D}${bindir}/alboxregctl' in text
    assert "${bindir}/alboxregctl" in text
    print("REGISTRY_ALBOXREGCTL_INSTALL PASS")
