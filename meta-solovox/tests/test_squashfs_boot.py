#!/usr/bin/env python3
"""Unprivileged stub checks for squashfs duo ext4 p1 boot staging."""
import os
import pathlib
import struct
import subprocess
import tempfile
import unittest

from layout_files import rendered_copy

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / 'meta-albox/recipes-core/images/files/albox-duo-finalize.sh'

class BootProof(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = pathlib.Path(self.temp.name)
        self.root = self.base / 'root'
        self.script = rendered_copy(SCRIPT, self.base / 'script')
        self.work = self.base / 'work'
        self.stage = self.base / 'stage'
        self.bin = self.base / 'bin'
        for folder in (self.root / 'boot/dtbs/allwinner', self.root / 'etc/albox-platform', self.work, self.bin):
            folder.mkdir(parents=True)
        self.stamp = '20261220120000'
        (self.root / 'etc/albox-platform/build').write_text(self.stamp + '\n')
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
        return subprocess.run(['sh', str(self.script), 'p1', str(self.wic), str(self.root),
                               str(self.stage), str(self.work), '8', '8', '8', kind],
                              env=env, text=True, capture_output=True)

    def test_stages_assets_and_stamped_slots(self):
        result = self.run_p1()
        self.assertIn('p1 copy', result.stderr)
        for slot in ('A', 'B'):
            prefix = self.stage / 'slots' / slot / self.stamp
            for ref in self.refs:
                self.assertEqual((self.root / ref[1:]).read_bytes(),
                                 (prefix / ref[1:]).read_bytes())
            self.assertEqual(self.meta.read_bytes(), (prefix / 'boot/albox-slot-boot.env').read_bytes())
            self.assertEqual((self.stage / 'slots' / slot / 'stamp').read_text(),
                             'albox_stamp=%s\n' % self.stamp)
        self.assertFalse(any(p.is_symlink() for p in self.stage.rglob('*')))
        boot = (self.work / 'boot.cmd').read_text()
        self.assertIn('PARTUUID=abcd1234-02', boot)
        self.assertIn('PARTUUID=abcd1234-03', boot)
        self.assertNotIn('mmc 0:2', boot)
        self.assertNotIn('mmc 0:3', boot)
        self.assertEqual(boot.count('load mmc 0:1'), 6)
        self.stub('du', 'echo "393217\t$2"')
        oversize = self.run_p1()
        self.assertNotEqual(oversize.returncode, 0)
        self.assertIn('p1 staged size 393217 KiB + 131072 KiB reserve exceeds 524288 KiB', oversize.stderr)
        (self.bin / 'du').unlink()

    def test_script_stub_a_and_b_boot_and_missing_or_mismatch_resets(self):
        self.run_p1()
        script = (self.work / 'boot.cmd').read_text()
        def invoke(slot='A', stamp=None, missing=None):
            stamp = self.stamp if stamp is None else stamp
            files = {
                '/albox-slot': 'albox_slot=' + slot + '\n',
                '/slots/%s/stamp' % slot: 'albox_stamp=' + stamp + '\n',
                '/slots/%s/%s/boot/albox-slot-boot.env' % (slot, self.stamp): (
                    'albox_kernel=/boot/vmlinuz; albox_fdt=/boot/dtbs/allwinner/board.dtb; '
                    'albox_initrd=/boot/initrd; albox_bootargs_tail="ro rootfstype=squashfs rootwait"'),
                '/slots/%s/%s/boot/vmlinuz' % (slot, self.stamp): 'K',
                '/slots/%s/%s/boot/dtbs/allwinner/board.dtb' % (slot, self.stamp): 'F',
                '/slots/%s/%s/boot/initrd' % (slot, self.stamp): 'INITRD',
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
        for slot, partuuid in (('A', 'abcd1234-02'), ('B', 'abcd1234-03')):
            good = invoke(slot=slot)
            self.assertEqual(good.returncode, 0, (slot, good.stdout, good.stderr))
            self.assertIn('BOOTI root=PARTUUID=%s ro rootfstype=squashfs' % partuuid, good.stdout)
        for slot, stamp, missing in (
            ('C', None, None),
            ('A', None, '/slots/A/stamp'),
            ('A', '20261220120001', None),
            ('A', None, '/slots/A/%s/boot/initrd' % self.stamp),
            ('B', None, '/slots/B/%s/boot/albox-slot-boot.env' % self.stamp),
        ):
            bad = invoke(slot, stamp, missing)
            self.assertEqual(bad.returncode, 42, (slot, stamp, missing, bad.stdout, bad.stderr))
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
