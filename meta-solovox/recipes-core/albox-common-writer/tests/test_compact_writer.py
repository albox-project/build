#!/usr/bin/env python3
"""Verify compact slot streaming, exact-byte read-back hashing, and rejections."""

import hashlib
import os
import pathlib
import subprocess
import tempfile
import unittest


FILES = pathlib.Path(__file__).resolve().parents[1] / "files"
SOURCE = FILES / "albox-flash-stream.c"
LIB = FILES / "albox-writer-lib.sh"
SCRATCH = pathlib.Path("/tmp/agentboard/scratch")
STAMP = "20261220120000"


class CompactWriterTest(unittest.TestCase):
    def setUp(self):
        SCRATCH.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix="compact-writer-", dir=str(SCRATCH))
        self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        self.helper = self.root / "albox-flash-stream"
        subprocess.run(
            ["cc", "-O2", "-Wall", "-Wextra", str(SOURCE), "-o", str(self.helper)],
            check=True,
        )
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        for name, body in (
            ("wget", '#!/bin/sh\ncat "$TEST_STREAM"\n'),
            ("blockdev", '#!/bin/sh\nexit 0\n'),
            ("blkid", '#!/bin/sh\nprintf "%s\\n" "${TEST_FSTYPE:-squashfs}"\n'),
            ("mount", '#!/bin/sh\n[ "$1" = "-t" ] && [ "$2" = "squashfs" ] && [ "$3" = "-o" ] && [ "$4" = "ro" ] || exit 1\nexit 0\n'),
            ("umount", '#!/bin/sh\nexit 0\n'),
        ):
            path = self.bin_dir / name
            path.write_text(body)
            path.chmod(0o755)

        self.mnt = self.root / "mnt"
        meta = self.mnt / "etc/albox-platform"
        meta.mkdir(parents=True)
        (meta / "build").write_text(STAMP + "\n")
        (meta / "rootfs-layout").write_text("duo\n")
        (meta / "overlay-lower-id").write_text("deadbeef\n")

        self.payload = b"hsqs" + (b"compact-squashfs-block" * 300) + b"tail!"
        self.payload_len = len(self.payload)
        self.payload_sha = hashlib.sha256(self.payload).hexdigest()
        self.stream = self.root / "image.rootfs.squashfs"
        self.stream.write_bytes(self.payload)

        self.slot_len = 65536
        self.tail_marker = b"\xa5" * (self.slot_len - self.payload_len)
        self.target = self.root / "slot"
        self.target.write_bytes(b"\x00" * self.payload_len + self.tail_marker)

        self.work = self.root / "work"
        self.work.mkdir()
        self.env = os.environ.copy()
        self.env.update(
            ALBOX_STREAM_HELPER=str(self.helper),
            TEST_STREAM=str(self.stream),
            TEST_FSTYPE="squashfs",
            PATH=str(self.bin_dir) + ":" + self.env["PATH"],
        )

    def run_sh(self, script, env=None):
        return subprocess.run(
            ["/bin/sh", "-c", f'. "{LIB}"; {script}'],
            env=env or self.env,
            capture_output=True,
            text=True,
        )

    def test_exact_write_and_verify_no_tail_zeroing(self):
        res = self.run_sh(
            f'write_compact_slot http://example.invalid/a-{STAMP}.rootfs.squashfs '
            f'"{self.target}" {self.payload_len} "{self.work}"'
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(int((self.work / "stream.bytes").read_text()), self.payload_len)
        self.assertEqual(int((self.work / "stream.mapped").read_text()), self.payload_len)
        written = self.target.read_bytes()
        self.assertEqual(written[:self.payload_len], self.payload)
        self.assertEqual(written[self.payload_len:], self.tail_marker)

        vres = self.run_sh(
            f'verify_compact_slot "{self.target}" {self.payload_len} {self.payload_sha} '
            f'"{self.work}" "{self.mnt}" {STAMP}'
        )
        self.assertEqual(vres.returncode, 0, vres.stderr)

    def test_reject_short_stream(self):
        short = self.root / "short.squashfs"
        short.write_bytes(self.payload[:-17])
        env = dict(self.env, TEST_STREAM=str(short))
        res = self.run_sh(
            f'write_compact_slot http://example.invalid/a-{STAMP}.rootfs.squashfs '
            f'"{self.target}" {self.payload_len} "{self.work}"',
            env=env,
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertEqual((self.work / "write.step").read_text().strip(), "writer")

    def test_reject_long_stream(self):
        long_file = self.root / "long.squashfs"
        long_file.write_bytes(self.payload + b"extra")
        env = dict(self.env, TEST_STREAM=str(long_file))
        res = self.run_sh(
            f'write_compact_slot http://example.invalid/a-{STAMP}.rootfs.squashfs '
            f'"{self.target}" {self.payload_len} "{self.work}"',
            env=env,
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertEqual((self.work / "write.step").read_text().strip(), "writer")

    def test_reject_wrong_hash(self):
        self.target.write_bytes(self.payload + self.tail_marker)
        bad_sha = "0" * 64
        vres = self.run_sh(
            f'verify_compact_slot "{self.target}" {self.payload_len} {bad_sha} '
            f'"{self.work}" "{self.mnt}" {STAMP}'
        )
        self.assertNotEqual(vres.returncode, 0)
        self.assertEqual((self.work / "write.step").read_text().strip(), "hash")

    def test_reject_wrong_fstype(self):
        self.target.write_bytes(self.payload + self.tail_marker)
        env = dict(self.env, TEST_FSTYPE="ext4")
        vres = self.run_sh(
            f'verify_compact_slot "{self.target}" {self.payload_len} {self.payload_sha} '
            f'"{self.work}" "{self.mnt}" {STAMP}',
            env=env,
        )
        self.assertNotEqual(vres.returncode, 0)
        self.assertEqual((self.work / "write.step").read_text().strip(), "filesystem")

    def test_verify_slot_expected_fstype_arg(self):
        self.target.write_bytes(self.payload + self.tail_marker)
        ranges = self.root / "ranges"
        ranges.write_text("")
        env = dict(self.env, TEST_FSTYPE="ext4")
        vres = self.run_sh(
            f'verify_slot "{self.target}" "{ranges}" "{self.work}" "" "" squashfs',
            env=env,
        )
        self.assertNotEqual(vres.returncode, 0)
        self.assertEqual((self.work / "write.step").read_text().strip(), "filesystem")

    def test_reject_missing_mountpoint(self):
        self.target.write_bytes(self.payload + self.tail_marker)
        vres = self.run_sh(
            f'verify_compact_slot "{self.target}" {self.payload_len} {self.payload_sha} "{self.work}"'
        )
        self.assertNotEqual(vres.returncode, 0)
        self.assertEqual((self.work / "write.step").read_text().strip(), "mount")

    def test_reject_short_readback_with_matching_hash(self):
        short_bytes = b"0123456789abcdef01"
        short_target = self.root / "short-target"
        short_target.write_bytes(short_bytes)
        short_sha = hashlib.sha256(short_bytes).hexdigest()
        vres = self.run_sh(
            f'verify_compact_slot "{short_target}" {len(short_bytes) + 1} {short_sha} '
            f'"{self.work}" "{self.mnt}" {STAMP}'
        )
        self.assertNotEqual(vres.returncode, 0)
        self.assertEqual((self.work / "write.step").read_text().strip(), "read-size")

        block_bytes = b"B" * 4096
        block_target = self.root / "short-block-target"
        block_target.write_bytes(block_bytes)
        block_sha = hashlib.sha256(block_bytes).hexdigest()
        vres = self.run_sh(
            f'verify_compact_slot "{block_target}" 8192 {block_sha} '
            f'"{self.work}" "{self.mnt}" {STAMP}'
        )
        self.assertNotEqual(vres.returncode, 0)
        self.assertEqual((self.work / "write.step").read_text().strip(), "read-size")

if __name__ == "__main__":
    result = unittest.main(exit=False).result
    if result.wasSuccessful() and not result.skipped and result.testsRun == 8:
        print("PASS compact write: exact bytes/hash; short/long/wrong-hash/wrong-fstype rejected")
    if not result.wasSuccessful():
        raise SystemExit(1)
