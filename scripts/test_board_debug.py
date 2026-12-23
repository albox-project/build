#!/usr/bin/env python3
"""Offline checks for scripts/board-debug.sh with a stub ssh (no real board)."""

import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "board-debug.sh"
DOC = ROOT / "docs" / "board-debug.md"
C_TOOL = ROOT / "meta-albox/recipes-albox/albox-launcher-fixture/files/launcher-smoke-input.c"
SUPERVISE = ROOT / "meta-albox/recipes-core/albox-session-init/files/albox-supervise"

PINNED = [
    "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
    "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
    "root@board.test",
]

STUB = """#!/usr/bin/env python3
import json, os, sys
with open(os.environ["STUB_LOG"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
cmd = sys.argv[-1]
d = os.environ.get("STUB_DIR", "")
if cmd.startswith("cat /run/albox-debug/"):
    p = os.path.join(d, os.path.basename(cmd.split()[1]))
    if os.path.exists(p):
        sys.stdout.write(open(p).read())
elif "marker=" in cmd and os.environ.get("STUB_PS"):
    import subprocess
    part = cmd.split("; if [ -e")[0]
    env = dict(os.environ, PATH=os.environ["STUB_FAKEBIN"] + ":" + os.environ["PATH"])
    sys.stdout.write(subprocess.run(["sh", "-c", part], capture_output=True, text=True, env=env).stdout)
    sys.stdout.write("marker=present\\ndebug_dir=present\\n")
elif "marker=" in cmd:
    sys.stdout.write(os.environ.get("STUB_STATUS", ""))
"""


FAKE_PS = """#!/usr/bin/env python3
import os, sys
lines = open(os.environ["PS_LINES"]).read().splitlines()
if sys.argv[1:] in (["w"], ["-w"]):
    print("\\n".join(lines))
else:
    print("\\n".join(l[:79] for l in lines))
"""

HELPER = ("  627 root      1184 S    /usr/apps/com.albox.app.launcher/"
          "launcher-smoke-input --serve /run/albox-debug-keys/keys.fifo")
SELF = ("  901 root      2000 S    sh -c echo helper=$(ps w | grep -c "
        "'[l]auncher-smoke-input --serve'); if [ -e /etc/albox/debug-capable ]")


class BoardDebugTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        bindir = self.tmp / "bin"
        bindir.mkdir()
        ssh = bindir / "ssh"
        ssh.write_text(STUB)
        ssh.chmod(ssh.stat().st_mode | stat.S_IXUSR)
        self.log = self.tmp / "ssh.log"
        self.files = self.tmp / "files"
        self.files.mkdir()
        self.env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}",
                        STUB_LOG=str(self.log), STUB_DIR=str(self.files),
                        ALBOX_BOARD="board.test")

    def run_script(self, *args, **env):
        e = dict(self.env, **env)
        return subprocess.run(["sh", str(SCRIPT), *args], capture_output=True, text=True, env=e)

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_unset_board_exits_2(self):
        env = {k: v for k, v in self.env.items() if k != "ALBOX_BOARD"}
        r = subprocess.run(["sh", str(SCRIPT), "enable"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 2)
        self.assertIn("usage", r.stderr)
        self.assertEqual(self.calls(), [])

    def test_unknown_command_exits_2(self):
        self.assertEqual(self.run_script("bogus").returncode, 2)

    def test_pkg_usage_errors_exit_2_without_ssh(self):
        ipk = self.tmp / "a.ipk"
        ipk.write_text("x")
        for args in (["pkg-install"], ["pkg-install", str(self.tmp / "missing.ipk")],
                     ["pkg-install", str(self.files)], ["pkg-install", str(ipk), "extra"],
                     ["pkg-list", "extra"], ["pkg-reset", "extra"]):
            with self.subTest(args=args):
                r = self.run_script(*args)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn("usage", r.stderr)
        self.assertEqual(self.calls(), [])

    def test_pkg_unreadable_ipk_is_refused_without_ssh(self):
        ipk = self.tmp / "bad.ipk"
        ipk.write_text("not an archive")
        r = self.run_script("pkg-install", str(ipk))
        self.assertEqual(r.returncode, 1)
        self.assertIn("unreadable ipk", r.stderr)
        self.assertEqual(self.calls(), [])

    def test_pkg_list_and_reset_use_one_pinned_call(self):
        for command in ("pkg-list", "pkg-reset"):
            with self.subTest(command):
                self.log.unlink(missing_ok=True)
                self.assertEqual(self.run_script(command).returncode, 0)
                calls = self.calls()
                self.assertEqual(len(calls), 1)
                self.assertEqual(calls[0][:-1], PINNED)
                self.assertIn("MARKER=/etc/albox/debug-capable\n", calls[0][-1])

    def test_pkg_ssh_failure_exits_1(self):
        (self.tmp / "bin" / "ssh").write_text("#!/bin/sh\nexit 255\n")
        for command in ("pkg-list", "pkg-reset"):
            with self.subTest(command):
                self.assertEqual(self.run_script(command).returncode, 1)

    def test_pinned_ssh_options(self):
        self.assertEqual(self.run_script("disable").returncode, 0)
        calls = self.calls()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][:-1], PINNED)
        self.assertEqual(calls[0][-1], "rm -rf /run/albox-debug")

    def test_enable_dir_and_precreate(self):
        self.assertEqual(self.run_script("enable").returncode, 0)
        cmd = self.calls()[0][-1]
        self.assertIn("mkdir -p /run/albox-debug", cmd)
        self.assertIn("chown root:root /run/albox-debug", cmd)
        self.assertIn("chmod 0755 /run/albox-debug", cmd)
        for name, owner in [("compositor", "albox-sys"), ("dispatcher", "albox-sys"),
                            ("launcher", "albox"), ("spawn", "root"),
                            ("supervise", "root"), ("keys", "root")]:
            f = f"/run/albox-debug/{name}.log"
            self.assertIn(f"touch {f} && chown {owner}:{owner} {f} && chmod 0600 {f}", cmd)
        self.assertNotIn("registry.log", cmd)
        self.assertNotIn(">", cmd)  # never truncates

    def test_clear_removes_then_recreates(self):
        self.assertEqual(self.run_script("clear").returncode, 0)
        cmd = self.calls()[0][-1]
        rm = cmd.index("rm -f")
        touch = cmd.index("touch /run/albox-debug/compositor.log")
        self.assertLess(rm, touch)
        self.assertIn("/run/albox-debug/launcher.log", cmd[rm:touch])
        self.assertIn("chmod 0600 /run/albox-debug/keys.log", cmd)
        self.assertNotIn("registry.log", cmd)

    def test_logs_filter_and_sort(self):
        (self.files / "compositor.log").write_text(
            "COMPOSITOR_FOCUS from=a to=b t_ms=300\nCOMPOSITOR_KEY_ROUTE evdev=1 t_ms=100\n")
        (self.files / "launcher.log").write_text(
            "LAUNCHER_ACTION name=x t_ms=200\nLAUNCHER_IDLE after=x t_ms=100\n")
        r = self.run_script("logs")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), [
            "COMPOSITOR_KEY_ROUTE evdev=1 t_ms=100",  # file order kept on ties
            "LAUNCHER_IDLE after=x t_ms=100",
            "LAUNCHER_ACTION name=x t_ms=200",
            "COMPOSITOR_FOCUS from=a to=b t_ms=300",
        ])
        # Filter is applied on the host: every ssh call is a plain cat.
        for c in self.calls():
            self.assertEqual(c[:-1], PINNED)
            self.assertTrue(c[-1].startswith("cat /run/albox-debug/"))
        r = self.run_script("logs", "^LAUNCHER_")
        self.assertEqual(r.stdout.splitlines(), [
            "LAUNCHER_IDLE after=x t_ms=100", "LAUNCHER_ACTION name=x t_ms=200"])
        for c in self.calls():
            self.assertNotIn("LAUNCHER_", c[-1])

    def test_status_marker_present(self):
        r = self.run_script("status", STUB_STATUS="helper=1\nmarker=present\ndebug_dir=present\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("key helper processes: 1", r.stdout)
        self.assertIn("present", r.stdout)
        self.assertNotIn("no key helper", r.stdout)
        self.assertIn("ps w | grep -c '[l]auncher-smoke-input --serve'", self.calls()[0][-1])

    def status_with_ps(self, lines, ps_arg_ok=True):
        fakebin = self.tmp / "fakebin"
        fakebin.mkdir(exist_ok=True)
        ps = fakebin / "ps"
        ps.write_text(FAKE_PS)
        ps.chmod(ps.stat().st_mode | stat.S_IXUSR)
        pl = self.tmp / "ps.lines"
        pl.write_text("\n".join(lines) + "\n")
        return self.run_script("status", STUB_PS="1", STUB_FAKEBIN=str(fakebin), PS_LINES=str(pl))

    def test_status_helper_counts_untruncated_ps(self):
        self.assertNotIn("--serve", HELPER[:79])  # fixture must stay truncating
        r = self.status_with_ps([HELPER])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("key helper processes: 1", r.stdout)
        self.assertIn("ps w", self.calls()[0][-1])

    def test_status_helper_ignores_own_sh_line(self):
        r = self.status_with_ps([HELPER, SELF])
        self.assertIn("key helper processes: 1", r.stdout)

    def test_status_helper_absent_counts_zero(self):
        r = self.status_with_ps(["    1 root      1000 S    init"])
        self.assertIn("key helper processes: 0", r.stdout)

    def test_status_marker_absent(self):
        r = self.run_script("status", STUB_STATUS="helper=0\nmarker=absent\ndebug_dir=absent\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("no key helper (image not debug-capable)", r.stdout)

    def test_keys_command(self):
        self.assertEqual(self.run_script("keys", "Down Enter").returncode, 0)
        cmd = self.calls()[0][-1]
        self.assertIn("/run/albox-debug-keys/keys.fifo", cmd)
        self.assertIn("'Down Enter'", cmd)
        self.assertIn("KEYS_INJECT", cmd)
        self.assertEqual(self.run_script("keys", "Down; reboot").returncode, 2)
        self.assertEqual(self.run_script("keys").returncode, 2)

    def test_constants_match(self):
        doc = DOC.read_text()
        c = C_TOOL.read_text()
        sh = SUPERVISE.read_text()
        def lines(text):
            return text.splitlines()

        # launcher-smoke-input.c: exact #define lines and t_ms key format.
        self.assertIn('#define KEYS_LOG_DIR "/run/albox-debug"', lines(c))
        self.assertIn("#define KEYS_LOG_CAP 1048576u", lines(c))
        self.assertIn('" t_ms=%llu\\n",', c)
        # albox-supervise: exact dir and both cap sites, each checked alone.
        self.assertIn('DEBUG_DIR="$RUN_ROOT/albox-debug"', lines(sh))
        self.assertIn("DEBUG_CAP=${ALBOX_SUPERVISE_DEBUG_CAP:-1048576}", lines(sh))
        self.assertIn("    ''|*[!0-9]*) DEBUG_CAP=1048576 ;;", lines(sh))
        self.assertIn('echo "DEBUG_LOG_CAP file=supervise cap=$DEBUG_CAP t_ms=$up_ms"', sh)
        # docs table cells, exact rows.
        self.assertIn("| DEBUG_DIR | `/run/albox-debug` |", lines(doc))
        self.assertIn("| Per-file cap | 1048576 bytes;", doc)
        self.assertIn("| Time key | `t_ms=` (last field of every line) |", lines(doc))
        self.assertIn("DEBUG_LOG_CAP file=<name> cap=1048576 t_ms=<n>", doc)
        # cap semantics documented: crossing line dropped, one marker, then silent.
        self.assertIn("is dropped", doc)
        self.assertIn("cap + one marker line", doc)
        script = SCRIPT.read_text()
        self.assertIn("DEBUG_DIR=/run/albox-debug\n", script)
        for tag in ("KEYS_", "COMPOSITOR_KEY_ROUTE", "COMPOSITOR_FOCUS", "DISPATCHER_OP",
                    "DISPATCHER_APP_EXIT", "SPAWN_", "SUPERVISE_", "LAUNCHER_ANIM", "LAUNCHER_IDLE"):
            self.assertIn(tag, doc)


if __name__ == "__main__":
    unittest.main()
