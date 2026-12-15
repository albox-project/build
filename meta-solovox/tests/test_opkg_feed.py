#!/usr/bin/env python3

import gzip
import http.server
import os
import pathlib
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import types

ROOT = pathlib.Path(__file__).resolve().parents[2]
for poky_path in ("poky/bitbake/lib", "poky/meta/lib"):
    sys.path.insert(0, str(ROOT / poky_path))

from oe.package_manager.ipk import OpkgPM
from oe.rootfs import Rootfs

ARCHS = ("all", "cortexa53", "solovox_z8pro")
DEFAULT_URI = "http://10.21.50.2:8081"
OVERRIDE_URI = "http://feed.example.test:9999"
ARCH_PRIORITIES = {
    "all": 1,
    "any": 6,
    "noarch": 11,
    "aarch64": 16,
    "armv8a": 21,
    "armv8a-crc": 26,
    "cortexa53": 31,
    "solovox_z8pro": 36,
}


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def project_file(relative):
    return (ROOT / relative).read_text()


def check_static_files():
    distro = project_file("meta-albox/conf/distro/albox.conf")
    machine = project_file("meta-solovox/conf/machine/solovox-z8pro.conf")
    image_unit = project_file("scripts/yocto-images.service")
    ipk_unit = project_file("scripts/yocto-ipk.service")
    readme = project_file("README.md")
    essential_image = project_file("meta-albox/recipes-core/images/albox-image-essential.bb")

    require(f'ALBOX_OPKG_FEED_URI ??= "{DEFAULT_URI}"' in distro, "distro default feed URI missing")
    require('PACKAGE_FEED_URIS ?= "${ALBOX_OPKG_FEED_URI}"' in distro, "distro does not derive feed URIs")
    require('PACKAGE_FEED_BASE_PATHS ?= ""' in distro, "distro base feed paths missing")
    require(f'PACKAGE_FEED_ARCHS ?= "{" ".join(ARCHS)}"' in machine, "machine feed archs missing")
    require("--directory %h/Projects/yocto/tmp/deploy/images" in image_unit, "image server root changed")
    require("8080" in image_unit and "8081" not in image_unit, "image server port changed")
    require(
        "ExecStart=/usr/bin/python3 -m http.server 8081 --bind 0.0.0.0 --directory %h/Projects/yocto/tmp/deploy/ipk"
        in ipk_unit,
        "feed unit does not serve tmp/deploy/ipk on :8081",
    )
    require("Restart=on-failure" in ipk_unit and "WantedBy=default.target" in ipk_unit, "feed unit is incomplete")
    require("## Serve opkg package feeds" in readme, "README feed section missing")
    for text in ("scripts/yocto-ipk.service", "bitbake package-index", "ALBOX_OPKG_FEED_URI", "unsigned", "same checkout state"):
        require(text in readme, f"README omits {text}")
    require("package-management" in essential_image, "essential image lost package management")
    print("static files: :8080 server untouched, :8081 unit and README checked")


class FakeData:
    def __init__(self, feed_uris, feed_archs, image_features="package-management"):
        self.values = {
            "IMAGE_FEATURES": image_features,
            "PACKAGE_FEED_URIS": feed_uris,
            "PACKAGE_FEED_BASE_PATHS": "",
            "PACKAGE_FEED_ARCHS": feed_archs,
        }

    def getVar(self, name, expand=True):
        return self.values.get(name)

    def expand(self, value):
        return value


def generated_config(rootfs, data, feed_archs):
    pm = object.__new__(OpkgPM)
    pm.d = data
    pm.target_rootfs = str(rootfs)
    pm.pkg_archs = feed_archs
    Rootfs._insert_feed_uris(types.SimpleNamespace(d=data, pm=pm))
    config = pathlib.Path(rootfs) / "etc/opkg/base-feeds.conf"
    return config.read_text().splitlines() if config.exists() else []


def expected_lines(uri, archs):
    return [f"src/gz uri-{arch}-0 {uri.rstrip('/')}/{arch}" for arch in archs]


def check_poky_feed_generation(feed_archs):
    archs = feed_archs.split()
    require(archs == list(ARCHS), f"feed archs {archs!r} do not match {list(ARCHS)!r}")
    with tempfile.TemporaryDirectory(prefix="opkg-config-", dir="/tmp/agentboard/scratch") as tmp:
        base = pathlib.Path(tmp)
        default_lines = generated_config(base / "default", FakeData(DEFAULT_URI, feed_archs), feed_archs)
        require(default_lines == expected_lines(DEFAULT_URI, archs), f"default config wrong: {default_lines!r}")
        for line in default_lines:
            print(f"generated config: {line}")

        override_lines = generated_config(base / "override", FakeData(OVERRIDE_URI, feed_archs), feed_archs)
        require(override_lines == expected_lines(OVERRIDE_URI, archs), f"override config wrong: {override_lines!r}")
        for line in override_lines:
            print(f"override config: {line}")



def bitbake_environment(target="albox-image-simple-graphics", assignments=None):
    init = shlex.quote(str(ROOT / "poky/oe-init-build-env"))
    build_dir = shlex.quote(str(ROOT))
    target = shlex.quote(target)
    if not assignments:
        bitbake_command = f"bitbake -e {target}"
    else:
        lines = "".join(f'{name} = "{value}"\n' for name, value in assignments.items())
        bitbake_command = (
            'f=/dev/shm/albox-feed-override.conf; '
            f"printf '%s' {shlex.quote(lines)} > \"$f\"; "
            f'bitbake -R "$f" -e {target}; status=$?; rm -f "$f"; exit $status'
        )
    inner = f"set +u; . {init} {build_dir} >/dev/null; set -u; {bitbake_command}"
    result = subprocess.run(
        [str(ROOT / "scripts/yocto-docker.sh"), "bash", "-c", inner],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=600,
    )
    require(result.returncode == 0, f"bitbake -e failed: {result.stderr[-2000:]}")
    return result.stdout


def env_var(output, name):
    matches = re.findall(rf'^{re.escape(name)}="(.*)"$', output, re.MULTILINE)
    require(bool(matches), f"{name} missing from bitbake -e output")
    return matches[-1]


def check_bitbake_env():
    output = bitbake_environment()
    expected = {
        "ALBOX_OPKG_FEED_URI": DEFAULT_URI,
        "PACKAGE_FEED_URIS": DEFAULT_URI,
        "PACKAGE_FEED_BASE_PATHS": "",
        "PACKAGE_FEED_ARCHS": " ".join(ARCHS),
    }
    values = {name: env_var(output, name) for name in expected}
    for name, value in values.items():
        require(value == expected[name], f"{name}={value!r}, expected {expected[name]!r}")
        print(f'bitbake -e: {name}="{value}"')

    override_output = bitbake_environment(assignments={"ALBOX_OPKG_FEED_URI": OVERRIDE_URI})
    override_uri = env_var(override_output, "ALBOX_OPKG_FEED_URI")
    override_uris = env_var(override_output, "PACKAGE_FEED_URIS")
    require(override_uri == OVERRIDE_URI, f"override ALBOX_OPKG_FEED_URI={override_uri!r}")
    require(override_uris == OVERRIDE_URI, f"override PACKAGE_FEED_URIS={override_uris!r}")
    print(f'bitbake -e override: PACKAGE_FEED_URIS="{override_uris}"')

    return values["PACKAGE_FEED_ARCHS"]


def check_loopback_opkg_update(feed_archs):
    archs = feed_archs.split()
    opkg = ROOT / "tmp/sysroots-components/x86_64/opkg-native/usr/bin/opkg"
    libs = ROOT / "tmp/sysroots-components/x86_64"
    require(opkg.exists(), f"missing native opkg at {opkg}")
    with tempfile.TemporaryDirectory(prefix="opkg-loopback-", dir="/tmp/agentboard/scratch") as tmp:
        base = pathlib.Path(tmp)
        feed = base / "feed"
        for arch in archs:
            arch_dir = feed / arch
            arch_dir.mkdir(parents=True)
            package = f"feed-test-{arch}"
            index = (
                f"Package: {package}\n"
                "Version: 1.0\n"
                f"Architecture: {arch}\n"
                f"Filename: {package}_1.0_{arch}.ipk\n"
                "Description: loopback test package\n"
            )
            (arch_dir / "Packages").write_text(index)
            (arch_dir / "Packages.gz").write_bytes(gzip.compress(index.encode()))

        class QuietHandler(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, directory=str(feed), **kwargs)

            def log_message(self, format, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            base_uri = f"http://127.0.0.1:{port}"
            env = os.environ.copy()
            library_paths = [
                str(libs / "libsolv-native/usr/lib"),
                str(libs / "opkg-native/usr/lib"),
            ]
            if env.get("LD_LIBRARY_PATH"):
                library_paths.append(env["LD_LIBRARY_PATH"])
            env["LD_LIBRARY_PATH"] = ":".join(library_paths)

            def update_and_list(uri, label):
                rootfs = base / f"{label}-rootfs"
                lists = base / f"{label}-lists"
                lists.mkdir()
                feed_lines = generated_config(rootfs, FakeData(uri, feed_archs), feed_archs)
                require(feed_lines == expected_lines(uri, archs), f"{label} config wrong: {feed_lines!r}")
                conf = base / f"{label}-opkg.conf"
                conf.write_text(
                    "\n".join(
                        [
                            f"option lists_dir {lists}",
                            f"option status_file {base / (label + '-status')}",
                            f"option info_dir {base / (label + '-info')}",
                        ]
                        + [f"arch {arch} {priority}" for arch, priority in ARCH_PRIORITIES.items()]
                        + feed_lines
                    )
                    + "\n"
                )
                command = [str(opkg), "-f", str(conf), "-o", str(rootfs), "--volatile-cache"]
                update = subprocess.run(command + ["update"], capture_output=True, text=True, env=env, timeout=120)
                require(update.returncode == 0, f"{label} opkg update failed: {update.stdout}\n{update.stderr}")
                updated = [line for line in update.stdout.splitlines() if line.startswith("Updated source")]
                require(len(updated) == len(archs), f"{label} opkg updated {updated!r}, expected {len(archs)} feeds")
                print(f"{label} opkg update -> {updated[-1]}")
                listing = subprocess.run(command + ["list"], capture_output=True, text=True, env=env, timeout=120)
                require(listing.returncode == 0, f"{label} opkg list failed: {listing.stdout}\n{listing.stderr}")
                return listing.stdout

            plain_listing = update_and_list(base_uri, "plain")
            for arch in archs:
                package = f"feed-test-{arch}"
                matches = [line for line in plain_listing.splitlines() if line.startswith(package + " ")]
                require(bool(matches), f"{package} missing from plain opkg list")
                print(f"opkg list -> {matches[0]}")

        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


def main():
    pathlib.Path("/tmp/agentboard/scratch").mkdir(parents=True, exist_ok=True)
    check_static_files()
    feed_archs = check_bitbake_env()
    check_poky_feed_generation(feed_archs)
    check_loopback_opkg_update(feed_archs)
    print("opkg feed checks passed")


if __name__ == "__main__":
    main()
