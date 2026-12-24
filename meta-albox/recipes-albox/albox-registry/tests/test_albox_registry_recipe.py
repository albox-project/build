import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
RECIPES = ROOT / "meta-albox/recipes-albox"
RECIPE = RECIPES / "albox-registry/albox-registry_0.1.0.bb"


def test_registry_pin_and_client_install() -> None:
    text = RECIPE.read_text()
    assert 'SRCREV = "c4691681d1569e5e85449caef336e15761582407"' in text
    assert 'SRCREV_albox-ipc' not in text
    assert 'crate://crates.io/albox-ipc/0.1.0' in (RECIPE.parent / 'albox-registry-crates.inc').read_text()
    build_flags = re.search(
        r'^CARGO_BUILD_FLAGS:append:class-target = "([^"]+)"$', text, re.MULTILINE
    )
    assert build_flags is not None
    assert set(build_flags.group(1).split()) == {"-p", "registry-daemon", "alboxregctl"}
    assert 'BBCLASSEXTEND = "native"' in text
    print("REGISTRY_RECIPE PASS")


def test_registry_albox_sys_group_is_available_during_packaging() -> None:
    text = RECIPE.read_text()
    assert "inherit cargo pkgconfig cargo-update-recipe-crates useradd" in text
    assert 'USERADDEXTENSION = "useradd-staticids"' in text
    assert 'USERADD_GID_TABLES = "${THISDIR}/../../recipes-core/albox-session-init/files/group"' in text
    assert 'USERADD_PACKAGES = "${PN}"' in text
    assert 'GROUPADD_PARAM:${PN} = "--system albox-sys"' in text
    group_file = (RECIPE.parent / "../../recipes-core/albox-session-init/files/group").resolve()
    albox_sys = next(line for line in group_file.read_text().splitlines() if line.startswith("albox-sys:"))
    assert int(albox_sys.split(":")[2]) == 1501


def test_registry_alboxregctl_install_keeps_packaged_owner_and_mode() -> None:
    text = RECIPE.read_text()
    assert 'install -m 0750 -o root -g 1501 ${B}/target/${TARGET_SYS}/release/alboxregctl ${D}${bindir}/alboxregctl' in text
    assert "${bindir}/alboxregctl" in text
    print("REGISTRY_ALBOXREGCTL_INSTALL PASS")
