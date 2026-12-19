#!/usr/bin/env python3
"""Generate spawn-core's tab-separated table from installed app bundles."""
import os
import re
import shlex
import sys
import tomllib


def generate(apps_root: str) -> str:
    entries = []
    for dirname in sorted(os.listdir(apps_root)):
        app_dir = os.path.join(apps_root, dirname)
        if not os.path.isdir(app_dir):
            continue
        manifest = os.path.join(app_dir, "app.toml")
        if not os.path.isfile(manifest):
            raise ValueError(f"app directory lacks app.toml: {dirname}")
        with open(manifest, "rb") as stream:
            app = tomllib.load(stream)
        app_id = app.get("id")
        command = app.get("command")
        argv = shlex.split(command) if isinstance(command, str) else command
        if not isinstance(app_id, str) or not re.fullmatch(r"com\.albox\.app\.[a-z0-9-]+", app_id) or app_id != dirname:
            raise ValueError(f"app id must match directory {dirname}")
        if not isinstance(argv, list) or not argv or any(
            not isinstance(arg, str) or any(ord(ch) < 32 or ord(ch) == 127 for ch in arg)
            for arg in argv
        ):
            raise ValueError(f"invalid argv in {manifest}")
        path = argv[0]
        if (
            not path.startswith("/usr/apps/")
            or any(part in ("", ".", "..") for part in path[len("/usr/apps/") :].split("/"))
            or any(ch in path for ch in "\t\n\r")
        ):
            raise ValueError(f"executable must be a normalized /usr/apps path in {manifest}")
        entries.append("\t".join([app_id, path, *argv[1:]]))
    return "".join(line + "\n" for line in entries)


def main() -> int:
    if len(sys.argv) != 3:
        print(f"usage: {sys.argv[0]} APPS_ROOT OUTPUT", file=sys.stderr)
        return 2
    try:
        table = generate(sys.argv[1])
        os.makedirs(os.path.dirname(sys.argv[2]), exist_ok=True)
        with open(sys.argv[2], "w", encoding="utf-8") as stream:
            stream.write(table)
        os.chmod(sys.argv[2], 0o644)
    except (OSError, UnicodeError, tomllib.TOMLDecodeError, ValueError) as error:
        print(f"spawn table: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
