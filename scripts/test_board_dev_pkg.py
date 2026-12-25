#!/usr/bin/env python3
"""Sandbox checks for `board-debug.sh pkg-*` on a real overlay root.

The deployed graphics rootfs is unpacked and booted in an unprivileged user and
mount namespace: its own BusyBox and opkg run through qemu-user binfmt, the
tree's albox-overlay-state picks the upper, and a stub ssh runs each remote
command in a chroot of the overlay. No board, no build, no host /dev.

ALBOX_TEST_SQUASHFS overrides the image (a git worktree has no tmp/).
"""

import io
import os
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "board-debug.sh"
DOC = ROOT / "docs" / "board-debug.md"
STATE = ROOT / "meta-albox/recipes-core/images/files/albox-overlay-state"
SQUASHFS = Path(os.environ.get("ALBOX_TEST_SQUASHFS") or ROOT / (
    "tmp/deploy/images/solovox-z8pro/"
    "albox-image-graphics-solovox-z8pro-duo-rootfs.rootfs.squashfs"))
SCRATCH = Path("/mnt/spare-tmp/scratch")

MARKER = "etc/albox/debug-capable"
ID_FILE = "etc/albox-platform/overlay-lower-id"
REAL_OPKG = "/usr/libexec/albox-overlay/opkg"

SSH_STUB = """#!/bin/sh
for cmd; do :; done
echo call >>"$SANDBOX/ssh.log"
echo $$ >"$SANDBOX/ssh.pid"
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
if [ -n "${TRUNCATE:-}" ]; then
    head -c "$TRUNCATE" | chroot "$SANDBOX/merged" /bin/sh -c "$cmd"
else
    exec chroot "$SANDBOX/merged" /bin/sh -c "$cmd"
fi
"""


def run(*cmd, **kw):
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)


def must(*cmd, **kw):
    r = run(*cmd, **kw)
    if r.returncode != 0:
        raise AssertionError(f"{cmd} -> {r.returncode}\n{r.stdout}{r.stderr}")
    return r


# --- outside the namespace --------------------------------------------------

def unpack(dest):
    r = run("unsquashfs", "-no-progress", "-d", dest, SQUASHFS)
    errors = [line for line in r.stderr.splitlines() if line.strip()]
    # A normal user cannot create dev/console; nothing else may fail.
    if r.returncode != 0 and not (r.returncode == 2 and all("dev/console" in e for e in errors)):
        raise SystemExit(f"FAIL: unsquashfs exit {r.returncode}:\n{r.stderr}")
    for f in ("bin/busybox.nosuid", REAL_OPKG[1:], "usr/bin/opkg", MARKER, ID_FILE):
        if not os.path.lexists(dest / f):
            raise SystemExit(f"FAIL: {f} is missing from {SQUASHFS}")


def force_remove(path):
    for directory, _, _ in os.walk(path):
        os.chmod(directory, 0o700)
    shutil.rmtree(path)


def main():
    for tool in ("unsquashfs", "unshare", "ar", "tar", "zstd"):
        if not shutil.which(tool):
            raise SystemExit(f"FAIL: missing tool {tool}")
    if not SQUASHFS.is_file():
        raise SystemExit(f"FAIL: missing squashfs {SQUASHFS}")
    if not SCRATCH.is_dir():
        raise SystemExit(f"FAIL: missing scratch directory {SCRATCH}")
    work = Path(tempfile.mkdtemp(prefix="board-dev-pkg-", dir=SCRATCH))
    try:
        unpack(work / "lower")
        env = dict(os.environ, DEV_PKG_WORK=str(work))
        return subprocess.run(["unshare", "-Urm", sys.executable, __file__, *sys.argv[1:]],
                              env=env).returncode
    finally:
        force_remove(work)


# --- inside the namespace ---------------------------------------------------

class Sandbox:
    def __init__(self, work):
        self.work = work
        self.lower = work / "lower"
        self.base = work / "root"
        self.merged = self.base / "merged"
        self.data = self.base / "data"
        self.lower_id = (self.lower / ID_FILE).read_text().strip()
        reboot = self.lower / "sbin/reboot"
        reboot.unlink()
        reboot.write_text("#!/bin/sh\n: >/tmp/rebooted\n")
        reboot.chmod(0o755)

        self.base.mkdir()
        must("mount", "-t", "tmpfs", "-o", "mode=755", "none", self.base)
        for name in ("oldroot", "data", "merged", "proc", "dev"):
            (self.base / name).mkdir()
        must("mount", "--bind", self.lower, self.base / "oldroot")
        for name in ("bin", "sbin", "lib", "usr"):
            (self.base / name).symlink_to(f"oldroot/{name}")
        must("mount", "-t", "tmpfs", "-o", "mode=755", "none", self.data)
        must("mount", "-t", "tmpfs", "-o", "mode=755", "none", self.base / "dev")
        (self.base / "dev/null").touch(mode=0o666)
        (self.base / "dev/console").touch()
        must("mount", "--rbind", "/proc", self.base / "proc")
        shutil.copy(STATE, self.base / "state.sh")

        bindir = work / "bin"
        bindir.mkdir()
        (bindir / "ssh").write_text(SSH_STUB)
        (bindir / "ssh").chmod(0o755)
        self.env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}",
                        SANDBOX=str(self.base), ALBOX_BOARD="board.test")
        self.booted = False

    def boot(self, slot="A"):
        self.halt()
        must("chroot", self.base, "/bin/sh", "-c", f"""
            export PATH=/usr/sbin:/usr/bin:/sbin:/bin
            . /state.sh
            OVERLAY_DATA=/data OVERLAY_LOWER=/oldroot OVERLAY_SLOT={slot}
            overlay_select_upper || exit 1
            mount -t overlay -o "lowerdir=/oldroot,upperdir=$OVERLAY_UPPER,workdir=$OVERLAY_WORK,userxattr" overlay /merged
        """)
        self.booted = True
        m = self.merged
        for d in ("mnt/albox-lower", "mnt/data"):
            (m / d).mkdir(parents=True, exist_ok=True)
        must("mount", "--rbind", self.base / "proc", m / "proc")
        must("mount", "--rbind", self.base / "dev", m / "dev")
        must("mount", "--bind", self.base / "oldroot", m / "mnt/albox-lower")
        must("mount", "--bind", self.data, m / "mnt/data")
        for d in ("tmp", "run", "var/volatile"):
            must("mount", "-t", "tmpfs", "-o", "mode=755", "none", m / d)
        for d in ("var/volatile/log", "var/volatile/tmp"):
            (m / d).mkdir()

    def halt(self):
        if self.booted:
            # Lazy detach takes every submount along; -R trips over /proc.
            must("umount", "-l", self.merged)
            self.booted = False

    def fresh(self):
        """Boot slot A with no overlay state at all."""
        self.halt()
        shutil.rmtree(self.data / "overlay", ignore_errors=True)
        self.boot()

    def upper(self, slot="A"):
        return self.data / "overlay/root" / slot / "ids" / self.lower_id / "upper"

    def shell(self, script):
        return run("chroot", self.merged, "/bin/sh", "-c",
                   "export PATH=/usr/sbin:/usr/bin:/sbin:/bin\n" + script)


def add(tar, name, kind=tarfile.REGTYPE, data=b"", mode=0o644, link=""):
    info = tarfile.TarInfo(name)
    info.type, info.mode, info.linkname, info.size = kind, mode, link, len(data)
    info.uname = info.gname = "root"
    tar.addfile(info, io.BytesIO(data))


def make_ipk(path, name, files=None, links=None, control="", conffiles="",
             postinst="", modes=None, fifos=(), devices=None):
    """A root-owned ipk; files and links are keyed by path without './'."""
    build = Path(tempfile.mkdtemp(dir=path))
    (build / "debian-binary").write_text("2.0\n")
    meta = f"Package: {name}\nVersion: 1.0\nArchitecture: all\n{control}"
    with tarfile.open(build / "control.tar.gz", "w:gz", format=tarfile.GNU_FORMAT) as tar:
        add(tar, "./control", data=meta.encode())
        if conffiles:
            add(tar, "./conffiles", data=conffiles.encode())
        if postinst:
            add(tar, "./postinst", data=postinst.encode(), mode=0o755)
    with tarfile.open(build / "data.tar.gz", "w:gz", format=tarfile.GNU_FORMAT) as tar:
        for rel, content in (files or {}).items():
            add(tar, f"./{rel}", data=content.encode(), mode=(modes or {}).get(rel, 0o644))
        for rel, target in (links or {}).items():
            add(tar, f"./{rel}", tarfile.SYMTYPE, link=target, mode=0o777)
        for rel in fifos:
            add(tar, f"./{rel}", tarfile.FIFOTYPE)
        for rel, kind in (devices or {}).items():
            add(tar, f"./{rel}", kind)
    ipk = build / f"{name}.ipk"
    must("ar", "rc", ipk, "debian-binary", "control.tar.gz", "data.tar.gz", cwd=build)
    return ipk


class DevPkgTest(unittest.TestCase):
    box: Sandbox

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=self.box.work)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.addCleanup(self.box.halt)
        self.box.fresh()

    def ipk(self, name, files=None, **kw):
        return make_ipk(self.tmp, name, files, **kw)

    def debug(self, *args, **env):
        return run("sh", SCRIPT, *args, env=dict(self.box.env, **env))

    def install(self, ipk, rc=0, **env):
        r = self.debug("pkg-install", ipk, **env)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        self.assert_no_leftovers()
        return r.stdout + r.stderr

    def pkg_list(self):
        r = self.debug("pkg-list")
        self.assertEqual(r.returncode, 0, r.stderr)
        return sorted(r.stdout.splitlines())

    def line(self, state, status, name, slot="A"):
        return f"{state} {status} {name} {slot}/ids/{self.box.lower_id}"

    def assert_no_leftovers(self):
        self.assertNotIn(" /tmp/pkg.", self.box.shell("cat /proc/mounts").stdout)
        self.assertEqual(list((self.box.merged / "tmp").glob("pkg.*")), [])

    def assert_not_installed(self, name):
        info = self.box.upper() / "var/lib/opkg/info"
        self.assertFalse(os.path.lexists(info / f"{name}.control"))

    def read(self, rel):
        return (self.box.merged / rel).read_text()

    def test_install_survives_reboot(self):
        ipk = self.ipk("devdemo", {"usr/share/devdemo/a file": "one\n"},
                       links={"usr/bin/devdemo-link": "/usr/share/devdemo/a file"})
        self.install(ipk)
        self.box.boot()
        self.assertEqual(self.read("usr/share/devdemo/a file"), "one\n")
        self.assertEqual(os.readlink(self.box.merged / "usr/bin/devdemo-link"),
                         "/usr/share/devdemo/a file")
        self.assertIn("Status: install ok installed", self.box.shell("opkg status devdemo").stdout)
        self.assertEqual(self.pkg_list(), [self.line("active", "installed", "devdemo")])

    def test_same_version_new_content_wins(self):
        for content in ("one\n", "two\n"):
            self.install(self.ipk("devdemo", {"usr/share/devdemo/f": content}))
        self.assertEqual(self.read("usr/share/devdemo/f"), "two\n")

    def test_marker_only_in_upper_is_refused(self):
        marker = self.box.lower / MARKER
        saved = marker.read_bytes()
        self.box.halt()
        marker.unlink()
        self.addCleanup(marker.write_bytes, saved)
        self.addCleanup(self.box.halt)
        self.box.boot()
        (self.box.merged / MARKER).parent.mkdir(parents=True, exist_ok=True)
        (self.box.merged / MARKER).write_text("")
        ipk = self.ipk("devdemo", {"usr/share/devdemo/f": "x"})
        self.assertIn("not debug-capable", self.install(ipk, rc=1))
        r = self.debug("pkg-reset")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not debug-capable", r.stderr)
        self.assertTrue(self.box.upper().is_dir())
        self.assert_not_installed("devdemo")
        shutil.copy(ipk, self.box.merged / "tmp/plain.ipk")
        r = self.box.shell("opkg install /tmp/plain.ipk")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("refused", r.stderr)
        self.assert_not_installed("devdemo")

    def test_symlink_marker_is_refused(self):
        marker = self.box.lower / MARKER
        saved = marker.read_bytes()

        def restore():
            marker.unlink()
            marker.write_bytes(saved)

        self.box.halt()
        marker.unlink()
        marker.symlink_to(os.path.relpath(self.box.lower / ID_FILE, marker.parent))
        self.addCleanup(restore)
        self.addCleanup(self.box.halt)
        self.box.boot()
        ipk = self.ipk("devdemo", {"usr/share/devdemo/f": "x"})
        self.assertIn("not debug-capable", self.install(ipk, rc=1))
        self.assert_not_installed("devdemo")

    def test_unexpected_overlay_is_refused(self):
        # The lower's ID no longer matches the mounted upper.
        id_file = self.box.lower / ID_FILE
        saved = id_file.read_bytes()
        id_file.write_text("another-id\n")
        self.addCleanup(id_file.write_bytes, saved)
        ipk = self.ipk("devdemo", {"usr/share/devdemo/f": "x"})
        for args in (("pkg-install", ipk), ("pkg-list",), ("pkg-reset",)):
            with self.subTest(args[0]):
                r = self.debug(*args)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("/ is not the expected overlay", r.stderr)
        self.assert_not_installed("devdemo")
        self.assertTrue(self.box.upper().is_dir())
        self.assertFalse((self.box.merged / "tmp/rebooted").exists())

    def test_list(self):
        self.assertEqual(self.pkg_list(), ["no dev packages"])
        self.box.boot("B")
        self.install(self.ipk("inb", {"usr/share/inb/f": "b"}))
        self.box.boot("A")
        self.install(self.ipk("ina", {"usr/share/ina/f": "a"}))
        r = self.box.shell(f"{REAL_OPKG} remove --force-depends albox-nftables")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        expected = sorted([
            self.line("active", "installed", "ina"),
            self.line("active", "removed", "albox-nftables"),
            self.line("dormant", "installed", "inb", slot="B"),
        ])
        self.assertEqual(self.pkg_list(), expected)
        self.box.boot()
        self.assertEqual(self.pkg_list(), expected)

    def test_reset_returns_to_the_image(self):
        nft = self.box.merged / "etc/nftables.conf"
        self.box.boot("B")
        self.install(self.ipk("inb", {"usr/share/inb/f": "b"}))
        self.box.boot("A")
        self.install(self.ipk("ina", {"usr/share/ina/f": "a"}))
        r = self.box.shell(f"{REAL_OPKG} remove --force-depends albox-nftables")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        nft.unlink(missing_ok=True)
        (self.box.data / "keep").write_text("kept")
        r = self.debug("pkg-reset")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("EVERYTHING", r.stdout)
        self.assertTrue((self.box.merged / "tmp/rebooted").is_file())
        r = self.debug("pkg-reset")
        self.assertEqual(r.returncode, 1)
        self.assertIn("reset is pending", r.stderr)
        self.box.boot()
        self.assertFalse((self.box.merged / "usr/share/ina/f").exists())
        self.assertTrue(nft.is_file())
        self.assertEqual(self.read("var/lib/opkg/status"),
                         (self.box.lower / "var/lib/opkg/status").read_text())
        self.assertEqual((self.box.data / "keep").read_text(), "kept")
        self.assertEqual(self.pkg_list(), [self.line("dormant", "installed", "inb", slot="B")])

    def mounted_over(self, rel, ipk, *mount):
        target = self.box.merged / rel
        must("mount", *mount, target)
        try:
            out = self.install(ipk, rc=1)
        finally:
            must("umount", target)
        return out

    def test_check_tmpfs_on_directory(self):
        (self.box.merged / "usr/share/dirt").mkdir()
        ipk = self.ipk("dirt", {"usr/share/dirt/f": "x"})
        out = self.mounted_over("usr/share/dirt", ipk, "-t", "tmpfs", "none")
        self.assertIn("./usr/share/dirt/f", out)
        self.install(ipk)
        self.box.boot()
        self.assertEqual(self.read("usr/share/dirt/f"), "x")

    def test_check_var_log_file(self):
        out = self.install(self.ipk("vlog", {"var/log/v.txt": "x"}), rc=1)
        self.assertIn("./var/log/v.txt", out)

    def test_check_symlink_only_in_var_tmp(self):
        out = self.install(self.ipk("vtmp", links={"var/tmp/l": "/etc/hostname"}), rc=1)
        self.assertIn("./var/tmp/l: link", out)

    def test_check_file_bind_mount(self):
        self.install(self.ipk("bindf", {"usr/share/bindf/f": "one"}))
        other = self.tmp / "other"
        other.write_text("mounted")
        ipk = self.ipk("bindf", {"usr/share/bindf/f": "two"})
        out = self.mounted_over("usr/share/bindf/f", ipk, "--bind", other)
        self.assertIn("./usr/share/bindf/f", out)
        self.install(ipk)
        self.assertEqual(self.read("usr/share/bindf/f"), "two")

    def test_check_edited_conffile(self):
        def pkg(content):
            return self.ipk("cf", {"etc/cf.conf": content}, conffiles="/etc/cf.conf\n")

        self.install(pkg("one\n"))
        (self.box.merged / "etc/cf.conf").write_text("edited\n")
        ipk = pkg("two\n")
        self.assertIn("./etc/cf.conf: FAILED", self.install(ipk, rc=1))
        self.assertEqual(self.read("etc/cf.conf"), "edited\n")
        (self.box.merged / "etc/cf.conf").unlink()
        self.install(ipk)
        self.assertEqual(self.read("etc/cf.conf"), "two\n")

    def test_check_sha256sum_failure_without_output(self):
        # A failing check that prints no FAILED line must still fail.
        broken = self.box.merged / "usr/bin/sha256sum"
        broken.unlink()
        broken.write_text("#!/bin/sh\nexit 1\n")
        broken.chmod(0o755)
        ipk = self.ipk("nosum", {"usr/share/nosum/f": "x"})
        self.assertIn("sha256sum: exit 1", self.install(ipk, rc=1))

    def test_truncated_stream_installs_nothing(self):
        # Incompressible, so the later cuts fall inside pkg.ipk, whose data
        # starts at byte 2048 of the stream.
        ipk = self.ipk("cut", {"usr/share/cut/f": os.urandom(50000).hex()})
        self.assertGreater(ipk.stat().st_size, 16384)
        for size in (700, 1536, 4096, 16384):
            out = self.install(ipk, rc=1, TRUNCATE=str(size))
            self.assertIn("nothing was installed", out)
            self.assert_not_installed("cut")

    def test_missing_dependency(self):
        ipk = self.ipk("dep", {"usr/share/dep/f": "x"}, control="Depends: no-such-package\n")
        self.assertIn("install failed", self.install(ipk, rc=1))
        self.assertEqual(self.pkg_list(), ["no dev packages"])

    def test_failed_postinst_lists_unpacked(self):
        ipk = self.ipk("post", {"usr/share/post/f": "x"}, postinst="#!/bin/sh\nexit 1\n")
        self.install(ipk, rc=1)
        self.assertEqual(self.pkg_list(), [self.line("active", "unpacked", "post")])

    def test_refused_without_ssh(self):
        plain = {"usr/share/r/f": "x"}
        truncated = self.ipk("trunc", {"usr/share/r/f": "x" * 100000})
        truncated.write_bytes(truncated.read_bytes()[:-200])
        # Matched on the message: the host cannot create device nodes, so
        # unpacking would refuse them too, for another reason.
        special = {
            "setuid": self.ipk("suid", plain, modes={"usr/share/r/f": 0o4755}),
            "setgid": self.ipk("sgid", plain, modes={"usr/share/r/f": 0o2755}),
            "fifo": self.ipk("fifo", fifos=["usr/share/r/p"]),
            "char device": self.ipk("cdev", devices={"usr/share/r/c": tarfile.CHRTYPE}),
            "block device": self.ipk("bdev", devices={"usr/share/r/b": tarfile.BLKTYPE}),
        }
        cases = {
            **special,
            "boot": self.ipk("boot", {"boot/x": "x"}),
            "inittab": self.ipk("inittab", {"etc/inittab": "x"}),
            "root service": self.ipk("rootsvc", {"etc/init.d/root": "x"}),
            "udev service": self.ipk("udevsvc", {"etc/init.d/udev-trigger": "x"}),
            "openrc": self.ipk("openrc", {"lib/rc/sh/functions.sh": "x"}),
            "truncated": truncated,
            "dropbear": self.ipk("dropbear", {"usr/sbin/dropbearmulti": "x",
                                              "etc/init.d/dropbear": "x"}),
            "alternative": self.ipk(
                "bash", {"bin/bash.bash": "x"},
                postinst="#!/bin/sh\nset -e\n"
                         "\tupdate-alternatives --install /bin/sh sh /bin/bash.bash 100\n"),
        }
        log = self.box.base / "ssh.log"
        for label, ipk in cases.items():
            with self.subTest(label):
                log.unlink(missing_ok=True)
                r = self.debug("pkg-install", ipk)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("pkg: refused", r.stderr)
                if label in special:
                    self.assertIn("device node, fifo, setuid or setgid", r.stderr)
                self.assertFalse(log.exists(), "ssh was called")

    def test_usr_bin_login_passes_and_etc_is_printed(self):
        out = self.install(self.ipk("ok", {"usr/bin/login": "x", "etc/ok.conf": "y"}))
        self.assertIn("pkg: ships ./etc/ok.conf", out)

    def test_documented_recovery_line(self):
        self.install(self.ipk("rec", {"usr/share/rec/f": "x"}))
        lines = [line for line in DOC.read_text().splitlines()
                 if line.startswith("cd /mnt/data/overlay/root/A/ids && mv ")]
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].endswith(" && reboot"))
        r = self.box.shell(lines[0].removesuffix(" && reboot"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.box.boot()
        self.assertFalse((self.box.merged / "usr/share/rec/f").exists())
        self.assertEqual(self.pkg_list(), ["no dev packages"])

    def test_signal_during_check_leaves_nothing(self):
        ipk = self.ipk("sig", {"usr/share/sig/f": "x"})
        for sig in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM, signal.SIGPIPE):
            with self.subTest(sig.name):
                self.box.fresh()
                slow = self.box.merged / "usr/bin/sha256sum"
                slow.unlink()
                slow.write_text("#!/bin/sh\n: >/var/ready\nsleep 2\n")
                slow.chmod(0o755)
                ready = self.box.merged / "var/ready"
                proc = subprocess.Popen(
                    ["sh", str(SCRIPT), "pkg-install", str(ipk)], env=self.box.env,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
                deadline = time.monotonic() + 60
                while not ready.exists() and proc.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertTrue(ready.exists(), "the check never started")
                os.kill(int((self.box.base / "ssh.pid").read_text()), sig)
                self.assertNotEqual(proc.wait(timeout=60), 0)
                self.assert_no_leftovers()


if __name__ == "__main__":
    if "DEV_PKG_WORK" not in os.environ:
        sys.exit(main())
    DevPkgTest.box = Sandbox(Path(os.environ["DEV_PKG_WORK"]))
    unittest.main()
