import io
import re
import subprocess
import tarfile
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
FILES = REPO / "meta-albox/recipes-albox/moonfin/files"
DEPLOY = REPO / "tmp/deploy/ipk/cortexa53"
APP_IPK = "moonfin_3.1.1-r0_cortexa53.ipk"
USR_IPK = "moonfin-usr_3.1.1-r0_cortexa53.ipk"
BUNDLE = REPO / "downloads/flutter-pub-cache-moonfin-bundle-1bb62c6e0d4835492a826850cdf743d8-3.50.1.tar.bz2"


def bundle_sources():
    if not BUNDLE.exists():
        return {}
    sources = {}
    with tarfile.open(BUNDLE, "r:bz2") as archive:
        for member in archive.getmembers():
            if (member.isfile() and member.name.endswith(".dart")
                    and "/test/" not in member.name
                    and "/example/" not in member.name):
                sources[member.name] = archive.extractfile(member).read().decode(
                    "utf-8", "replace")
    return sources


def bundle_pubspecs():
    if not BUNDLE.exists():
        return {}
    pubspecs = {}
    with tarfile.open(BUNDLE, "r:bz2") as archive:
        for member in archive.getmembers():
            if member.isfile() and member.name.endswith("/pubspec.yaml"):
                pubspecs[member.name] = archive.extractfile(member).read().decode(
                    "utf-8", "replace")
    return pubspecs


def data_tar(ipk):
    data = subprocess.run(
        ["sh", "-c", f'ar p "{ipk}" data.tar.zst | zstd -d -q'],
        check=True, capture_output=True).stdout
    return tarfile.open(fileobj=io.BytesIO(data))


def ipk_entries(ipk):
    with data_tar(ipk) as tar:
        return [(member.name.lstrip("./"), member.issym())
                for member in tar.getmembers()]


def app_toml(ipk):
    with data_tar(ipk) as tar:
        member = next(m for m in tar.getmembers()
                      if m.name.lstrip("./").endswith("/app.toml"))
        return tomllib.load(tar.extractfile(member))


def test_ipk_layout():
    path = DEPLOY / APP_IPK
    if not path.exists():
        pytest.skip(f"{path} not built")
    entries = ipk_entries(path)
    entry_map = dict(entries)
    assert "usr/apps/moonfin/app.toml" in entry_map
    assert not any(name.startswith("opt/apps/") for name, _ in entries)
    assert not (DEPLOY / USR_IPK).exists()
    assert not any(is_symlink for _, is_symlink in entries)
    manifest = app_toml(path)
    assert manifest["name"] == "Moonfin"
    assert manifest["version"] == "3.1.1"
    assert manifest["command"] == ["moonfin-runner-sgc", "-b", "${ALBOX_APP_DIR}"]
    assert manifest["env"] == {
        "HOME": "${ALBOX_DATA_DIR}",
        "XDG_DATA_HOME": "${ALBOX_DATA_DIR}",
        "XDG_CONFIG_HOME": "${ALBOX_DATA_DIR}",
        "XDG_CACHE_HOME": "${ALBOX_DATA_DIR}",
    }


RUNTIME_NEEDS = {
    "path_provider_linux": ("xdg_directories", "path_provider_linux_stub"),
    "connectivity_plus": ("package:nm/nm.dart", "connectivity_plus_stub"),
    "flutter_local_notifications_linux": ("package:dbus/dbus.dart", "flutter_local_notifications_linux_stub"),
    "wakelock_plus": ("package:dbus/dbus.dart", "wakelock_plus_stub"),
}


def test_dart_only_linux_plugins_with_runtime_needs_are_overridden():
    sources = bundle_pubspecs()
    assert sources, "bundle pubspecs are needed for source-derived coverage"
    override = (FILES / "pubspec_stub.patch").read_text(encoding="utf-8")
    recipe = (FILES.parent / "moonfin-bundle_3.1.1.bb").read_text(encoding="utf-8")
    found = set()
    for path, text in sources.items():
        if "hosted/pub.dev/" not in path or not path.endswith("/pubspec.yaml"):
            continue
        remainder = path.split("hosted/pub.dev/", 1)[1].removeprefix("./")
        if remainder.count("/") != 1:
            continue
        if "dartPluginClass:" not in text:
            continue
        package = re.sub(r"-\d[\w.+]*$", "", remainder.split("/", 1)[0])
        if package in RUNTIME_NEEDS:
            found.add(package)
    assert found == set(RUNTIME_NEEDS), f"unexpected plugin set: {sorted(found)}"
    library_sources = bundle_sources()
    for package, (need, stub) in RUNTIME_NEEDS.items():
        assert any(
            need in text
            for path, text in library_sources.items()
            if f"/{package}-" in path
        ), f"{package} has no {need} dependency in the bundle"
        pubspec = (FILES / stub / "pubspec.yaml").read_text(encoding="utf-8")
        assert f"name: {package}" in pubspec
        assert "dartPluginClass:" in pubspec
        assert f"  {package}:" in override
        assert f"    path: {stub}" in override
        assert f"file://{stub}/pubspec.yaml" in recipe
        assert f"'{stub}':" in recipe
        library = next((FILES / stub / "lib").glob("*.dart"))
        assert need not in library.read_text(encoding="utf-8")
