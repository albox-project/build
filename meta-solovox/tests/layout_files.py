"""The shared layout files of meta-albox, with the Z8Pro settings filled in."""

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
SETTINGS = [ROOT / "meta-solovox/conf/machine/solovox-z8pro.conf",
            ROOT / "meta-solovox/conf/machine/include/soc-allwinner-h618.inc",
            ROOT / "meta-albox/conf/machine/include/albox-rootfs-layout.inc"]


def setting(name):
    for path in SETTINGS:
        match = re.search(r'^%s\s*\?*=\s*"([^"]*)"' % name, path.read_text(), re.M)
        if match:
            return match.group(1)
    raise AssertionError("no machine setting for %s" % name)


def render(path):
    """The text of a file as the recipes install it."""
    return re.sub(r"@(ALBOX_[A-Z_]+)@", lambda match: setting(match.group(1)), path.read_text())


def rendered_copy(path, directory):
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / path.name
    target.write_text(render(path))
    return target
