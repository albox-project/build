#!/usr/bin/env python3
"""Unprivileged stub checks for proof-only ext4 p1 boot staging."""
import os
import pathlib
import struct
import subprocess
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / 'meta-solovox/recipes-core/images/files/albox-duo-finalize.sh'

class BootProof(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = pathlib.Path(self.temp.name)
        self.root = self.base / 'root'
        self.work = self.base / 'work'
        self.stage = self.base / 'stage'
        self.bin = self.base / 'bin'
        for folder in (self.root / 'boot/dtbs/allwinner', self.work, self.bin):
            folder.mkdir(parents=True)
        self.refs = ('/boot/vmlinuz', '/boot/dtbs/allwinner/board.dtb', '/boot/initrd')
        for ref in self.refs:
            (self.root / ref[1:]).write_bytes(('asset ' + ref).encode())
        self.meta = self.root / 'boot/albox-slot-boot.env'
        self.meta.write_text(('albox_kernel=%s\nalbox_fdt=%s\nalbox_initrd=%s\n'
                              'albox_bootargs_tail=ro rootfstype=squashfs rootwait\n') % self.refs)
        self.wic = self.base / 'disk.wic'
        with self.wic.open('wb') as stream:
            stream.truncate(33 * 1048576)
            stream.seek(440)
            stream.write(struct.pack('<I', 0xabcd1234))
            for n in range(4):
                stream.seek(446 + n * 16)
                stream.write(bytes((128 if n == 0 else 0, 0, 0, 0, 131, 0, 0, 0)) +
                             struct.pack('<II', 2048 + n * 16384, 16384))
        self.stub('mkimage', 'exit 0')
        self.stub('mk' + 'fs.ext4', 'exit 0')
        self.stub('dumpe2fs', 'echo "Filesystem UUID: fake-uuid"')
        self.stub('debugfs', 'exit 0')

    def stub(self, name, body):
        path = self.bin / name
        path.write_text('#!/bin/sh\n' + body + '\n')
        path.chmod(0o755)

    def run_p1(self, kind='squashfs'):
        env = dict(os.environ, PATH=str(self.bin) + ':' + os.environ['PATH'])
        return subprocess.run(['sh', str(SCRIPT), 'p1', str(self.wic), str(self.root),
                               str(self.stage), str(self.work), '8', '8', '8', kind],
                              env=env, text=True, capture_output=True)

    def test_stages_assets_and_a_only_script(self):
        result = self.run_p1()
        self.assertIn('p1 copy', result.stderr)
        for ref in self.refs:
            self.assertEqual((self.root / ref[1:]).read_bytes(),
                             (self.stage / ref[1:]).read_bytes())
        self.assertEqual(self.meta.read_bytes(), (self.stage / 'boot/albox-slot-boot.env').read_bytes())
        boot = (self.work / 'boot.cmd').read_text()
        self.assertIn('if test "${albox_slot}" != "A"', boot)
        self.assertNotIn('mmc 0:2', boot)
        self.assertNotIn('mmc 0:3', boot)
        self.assertEqual(boot.count('load mmc 0:1'), 5)
        self.assertIn('root=PARTUUID=abcd1234-02', boot)

    def test_script_stub_a_boots_and_b_or_missing_asset_resets(self):
        self.run_p1()
        script = (self.work / 'boot.cmd').read_text()
        def invoke(slot='A', missing=None):
            files = {
                '/albox-slot': 'albox_slot=' + slot + '\n',
                '/boot/albox-slot-boot.env': (
                    'albox_kernel=/boot/vmlinuz; albox_fdt=/boot/dtbs/allwinner/board.dtb; '
                    'albox_initrd=/boot/initrd; albox_bootargs_tail="ro rootfstype=squashfs rootwait"'),
                '/boot/vmlinuz': 'K', '/boot/dtbs/allwinner/board.dtb': 'F',
                '/boot/initrd': 'INITRD',
            }
            files.pop(missing, None)
            stub = """
scriptaddr=scriptaddr
kernel_addr_r=kernel_addr_r
fdt_addr_r=fdt_addr_r
ramdisk_addr_r=ramdisk_addr_r
setenv() { eval "$1=\\\"$2\\\""; }
load() { case "$4" in
%s
*) return 1 ;; esac; }
env() { eval "$STUB_BUF"; }
booti() { echo "BOOTI $bootargs"; exit 0; }
reset() { echo RESET; exit 42; }
""" % '\n'.join('"%s") STUB_BUF=%s; filesize=%d; return 0 ;;' %
                                     (path, repr(data.strip().replace("\n", "; ")), len(data)) for path, data in files.items())
            return subprocess.run(['sh', '-c', stub + '\n' + script], capture_output=True, text=True, timeout=3)
        good = invoke()
        self.assertEqual(good.returncode, 0, (good.stdout, good.stderr))
        self.assertIn('BOOTI root=PARTUUID=abcd1234-02 ro rootfstype=squashfs', good.stdout)
        for slot, missing in (('B', None), ('A', '/boot/initrd'), ('A', '/boot/albox-slot-boot.env')):
            bad = invoke(slot, missing)
            self.assertEqual(bad.returncode, 42, (slot, missing, bad.stdout, bad.stderr))
            self.assertIn('RESET', bad.stdout)
            self.assertNotIn('BOOTI', bad.stdout)

    def test_missing_and_unsafe_assets_fail_before_boot_script(self):
        (self.root / self.refs[0][1:]).unlink()
        result = self.run_p1()
        self.assertIn('references missing', result.stderr)
        self.assertFalse((self.work / 'boot.cmd').exists())
        self.meta.write_text(self.meta.read_text().replace('/boot/vmlinuz', '/boot/../escape'))
        result = self.run_p1()
        self.assertIn('unsafe boot asset path', result.stderr)

    def test_ext4_script_still_loads_from_selected_slot(self):
        result = self.run_p1('ext4')
        self.assertIn('p1 copy', result.stderr)
        self.assertIn('mmc 0:${albox_part}', (self.work / 'boot.cmd').read_text())
        self.assertFalse((self.stage / 'boot/albox-slot-boot.env').exists())

if __name__ == '__main__':
    unittest.main()
