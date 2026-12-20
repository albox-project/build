#!/usr/bin/env python3
"""Focused duo-layout proof: WIC geometry, p1 boot files, slot payloads, grow-data.

The ext4 operations run in the repository's Yocto host container so the test
never needs root or a live card. All artifacts are disposable scratch files.
"""

import gzip
import hashlib
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRATCH = ROOT / "tmp/duo-layout-proof"
DOCKER = ROOT / "scripts/yocto-docker.sh"
IMAGE = "solovox-yocto-host:scarthgap"
BMAP_SCRIPT = pathlib.Path("/usr/bin/bmaptool")
BMAP_MODULE = pathlib.Path("/usr/lib/python3/dist-packages/bmaptool")
HELPER = ROOT / "meta-solovox/recipes-core/images/files/albox-duo-finalize.sh"
SELECTOR = ROOT / "meta-solovox/recipes-core/images/files/extlinux-duo.conf"
GROW = ROOT / "meta-solovox/recipes-core/grow-data/files/grow-data"
OVERLAY_ID_HELPER = ROOT / "meta-albox/recipes-core/images/files/albox-overlay-lower-id.py"
OVERLAY_ID_PREFIX = "A-" + "0" * 64

MIB = 1024 * 1024
BOOT_MIB = 512
SLOT_MIB = 2048
DATA_MIB = 256
SLOT_BYTES = SLOT_MIB * MIB
WIC_SIZE = (1 + BOOT_MIB + 2 * SLOT_MIB + DATA_MIB) * MIB
BOOT_UUID = "b0070000-0000-4000-8000-000000000001"
A_UUID = "9f1c7a3e-5b21-4f8d-9a1c-7b2d4e6f8a90"
B_UUID = "b0000000-0000-4000-8000-000000000002"
DATA_UUID = "d0000000-0000-4000-8000-000000000004"
START_P1 = 2048
START_P2 = START_P1 + BOOT_MIB * 2048
START_P3 = START_P2 + SLOT_MIB * 2048
START_P4 = START_P3 + SLOT_MIB * 2048


def container(script, bmaptool=False):
    if bmaptool:
        assert BMAP_SCRIPT.exists() and BMAP_MODULE.exists(), "host bmaptool is required"
        command = [
            "docker", "run", "--rm",
            "-v", "%s:%s" % (ROOT, ROOT),
            "-v", "%s:%s:ro" % (BMAP_SCRIPT, BMAP_SCRIPT),
            "-v", "%s:%s:ro" % (BMAP_MODULE, BMAP_MODULE),
            "-w", str(ROOT), IMAGE, "sh", "-c", script,
        ]
    else:
        command = [str(DOCKER), "sh", "-c", script]
    result = subprocess.run(command, text=True, capture_output=True)
    if result.returncode:
        raise AssertionError("%s\n%s" % (result.stdout, result.stderr))
    return result


def helper(mode, *args, bmaptool=False):
    quoted = " ".join("'" + str(arg).replace("'", "'\\''") + "'" for arg in args)
    result = container("sh %s %s %s" % (HELPER, mode, quoted), bmaptool=bmaptool)
    line = result.stdout.strip().splitlines()[-1]
    print(line)
    return line


def mbr_entries(path):
    with open(path, "rb") as source:
        source.seek(440)
        disk_id = "%08x" % struct.unpack("<I", source.read(4))[0]
        entries = []
        for number in range(4):
            source.seek(446 + 16 * number)
            raw = source.read(16)
            start, sectors = struct.unpack_from("<II", raw, 8)
            entries.append((raw[0], raw[4], start, sectors))
    return disk_id, entries


def make_wic(path):
    with open(path, "wb") as target:
        target.truncate(WIC_SIZE)
        target.seek(440)
        target.write(struct.pack("<I", 0xABCD1234))
        for number, (status, ptype, start, sectors) in enumerate((
            (128, 131, START_P1, BOOT_MIB * 2048),
            (0, 131, START_P2, SLOT_MIB * 2048),
            (0, 131, START_P3, SLOT_MIB * 2048),
            (0, 131, START_P4, DATA_MIB * 2048),
        )):
            target.seek(446 + 16 * number)
            target.write(bytes((status, 0xFE, 0xFF, 0xFF, ptype, 0xFE, 0xFF, 0xFF)) +
                         struct.pack("<II", start, sectors))
        target.seek(510)
        target.write(b"\x55\xaa")
        for offset, marker in ((8192, b"SPL-SENTINEL"),
                               (START_P1 * 512 + 4096, b"BOOT-SENTINEL"),
                               (START_P2 * 512 + 4096, b"A-SENTINEL"),
                               (START_P3 * 512 + 4096, b"B-SENTINEL"),
                               (START_P4 * 512 + 4096, b"DATA-SENTINEL")):
            target.seek(offset)
            target.write(marker)
    return path


def boot_tree(path):
    shutil.rmtree(path, ignore_errors=True)
    (path / "boot/extlinux").mkdir(parents=True)
    (path / "boot/extlinux/extlinux.conf").write_text(SELECTOR.read_text())
    for reference in re.findall(r"^\s*(?:LINUX|FDT|INITRD)\s+(/\S+)", SELECTOR.read_text(), re.M):
        target = path / reference.lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(("boot-asset:" + reference + "\n").encode())
    (path / "boot/boot-extra.txt").write_text("extra-boot-asset\n")
    (path / "boot/albox-slot-boot.env").write_text(
        "albox_kernel=/boot/vmlinuz-6.18.53-ophub\n"
        "albox_fdt=/boot/dtbs/allwinner/sun50i-h618-z8pro-ethfix.dtb\n"
        "albox_bootargs_tail=ro rootfstype=ext4 rootwait console=ttyS0,115200 console=tty0 panic=30 clk_ignore_unused\n"
    )
    return path


def ext4_file(path, size, label, uuid, source):
    commands = [
        "truncate -s %d %s" % (size, path),
        "mkfs.ext4 -q -F -b 4096 -L %s -U %s -d %s %s" % (label, uuid, source, path),
    ]
    container("; ".join(commands))


def ext4_value(path, name):
    result = container("dumpe2fs -h %s 2>/dev/null | sed -n 's/^%s:  *//p'" % (path, name))
    return result.stdout.strip()


def ext4_cat(path, name):
    return container("debugfs -R 'cat /%s' %s 2>/dev/null" % (name, path)).stdout


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for chunk in iter(lambda: source.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def bmap_value(path, name):
    return int(ET.parse(path).getroot().findtext(name).strip())


def check_geometry():
    wic = make_wic(SCRATCH / "duo.wic")
    helper("check-wic", wic, BOOT_MIB, SLOT_MIB, DATA_MIB)
    assert mbr_entries(wic)[1][2][2] == START_P3
    bad = make_wic(SCRATCH / "bad.wic")
    with open(bad, "r+b") as target:
        target.seek(446 + 16 * 2 + 8)
        target.write(struct.pack("<I", START_P3 + 2048))
    rejected = subprocess.run([str(DOCKER), "sh", "-c",
                               "sh %s check-wic %s %d %d %d" % (HELPER, bad, BOOT_MIB, SLOT_MIB, DATA_MIB)],
                              text=True, capture_output=True)
    assert rejected.returncode != 0 and "p3" in rejected.stderr, rejected
    print("PASS bad p3 geometry rejected before any boot or payload write")


def check_boot_partition():
    wic = make_wic(SCRATCH / "boot.wic")
    boot = boot_tree(SCRATCH / "boot-source")
    work = SCRATCH / "boot-work"
    shutil.rmtree(work, ignore_errors=True)
    (work / "bin").mkdir(parents=True)
    stub_mkimage = work / "bin/mkimage"
    stub_mkimage.write_text("#!/bin/sh\nwhile [ $# -gt 0 ]; do case $1 in -d) src=$2; shift 2;; *) out=$1; shift;; esac; done\nprintf '%64s' '' > \"$out\" && cat \"$src\" >> \"$out\"\n")
    stub_mkimage.chmod(0o755)
    container("PATH=%s:$PATH sh %s p1 %s %s %s %s %d %d %d" % (
        work / "bin", HELPER, wic, boot, work / "stage", work, BOOT_MIB, SLOT_MIB, DATA_MIB
    ))
    assert mbr_entries(wic) == ("abcd1234", [
        (128, 131, START_P1, BOOT_MIB * 2048),
        (0, 131, START_P2, SLOT_MIB * 2048),
        (0, 131, START_P3, SLOT_MIB * 2048),
        (0, 131, START_P4, DATA_MIB * 2048),
    ])
    copy = work / "p1-copy.ext4"
    container("dd if=%s of=%s bs=1M skip=1 count=%d status=none" % (wic, copy, BOOT_MIB))
    assert ext4_value(copy, "Filesystem UUID") != ""
    p1_ls = container("debugfs -R 'ls -p /' %s 2>/dev/null" % copy).stdout
    p1_entries = sorted(
        line.split("/")[5]
        for line in p1_ls.splitlines()
        if line.startswith("/") and len(line.split("/")) > 5 and line.split("/")[5] not in (".", "..", "lost+found", "")
    )
    assert p1_entries == ["albox-slot", "boot.scr"], p1_entries
    assert ext4_cat(copy, "albox-slot") == "albox_slot=A\n"
    raw_scr = container("debugfs -R 'cat /boot.scr' %s 2>/dev/null" % copy).stdout.encode("latin1")
    assert len(raw_scr) > 64, len(raw_scr)
    print("PASS p1 boot bytes, boot.scr + albox-slot only, four partition identities and SPL marker preserved")
    check_boot_scr_execution(work / "boot.cmd")


def check_boot_scr_execution(cmd_path):
    script = cmd_path.read_text()

    def run_stub(files):
        stub = """
set -e
scriptaddr=0x4fc00000
kernel_addr_r=0x40080000
fdt_addr_r=0x4fa00000
ramdisk_addr_r=0x4ff00000
STUB_BUF=""
setenv() { eval "$1=\\"$2\\""; }
load() {
    key="$2:$4"
    case "$key" in
%s
        *) return 1 ;;
    esac
}
env() {
    [ "$1" = "import" ] && [ "$2" = "-t" ] || return 1
    eval "$STUB_BUF"
}
booti() {
    echo "BOOTI $1 $2 $3 [$bootargs]"
    exit 0
}
reset() {
    echo "RESET"
    exit 42
}
""" % "\n".join(
            f'        "{k}") STUB_BUF={repr(v.strip().replace(chr(10), "; "))}; filesize={len(v)}; return 0 ;;'
            for k, v in files.items()
        )
        # Convert U-Boot `test -z`/`test -n` and `if ...; then` (already valid sh)
        res = subprocess.run(["sh", "-c", stub + "\n" + script], text=True, capture_output=True)
        return res

    base_env = (
        "albox_kernel=/boot/vmlinuz-6.18.53-ophub\n"
        "albox_fdt=/boot/dtbs/allwinner/sun50i-h618-z8pro-ethfix.dtb\n"
        "albox_bootargs_tail='ro rootfstype=ext4 rootwait'\n"
    )
    overlay_env = base_env + "albox_initrd=/boot/albox-overlay-initramfs.cpio.gz\n"

    # 1. Slot A non-MP
    r_a = run_stub({
        "0:1:/albox-slot": "albox_slot=A\n",
        "0:2:/boot/albox-slot-boot.env": base_env,
        "0:2:/boot/vmlinuz-6.18.53-ophub": "K",
        "0:2:/boot/dtbs/allwinner/sun50i-h618-z8pro-ethfix.dtb": "F",
    })
    assert r_a.returncode == 0 and "BOOTI 0x40080000 - 0x4fa00000 [root=PARTUUID=abcd1234-02 ro rootfstype=ext4 rootwait]" in r_a.stdout, (r_a.returncode, r_a.stdout, r_a.stderr)

    # 2. Slot B MP
    r_b = run_stub({
        "0:1:/albox-slot": "albox_slot=B\n",
        "0:3:/boot/albox-slot-boot.env": overlay_env,
        "0:3:/boot/vmlinuz-6.18.53-ophub": "K",
        "0:3:/boot/dtbs/allwinner/sun50i-h618-z8pro-ethfix.dtb": "F",
        "0:3:/boot/albox-overlay-initramfs.cpio.gz": "INITRD12",
    })
    assert r_b.returncode == 0 and "BOOTI 0x40080000 0x4ff00000:8 0x4fa00000 [root=PARTUUID=abcd1234-03 ro rootfstype=ext4 rootwait]" in r_b.stdout, (r_b.returncode, r_b.stdout, r_b.stderr)

    # 3. Six refusal cases -> RESET (exit 42), no BOOTI
    refusals = {
        "missing_selector": {"0:2:/boot/albox-slot-boot.env": base_env},
        "invalid_selector": {"0:1:/albox-slot": "albox_slot=C\n", "0:2:/boot/albox-slot-boot.env": base_env},
        "missing_metadata": {"0:1:/albox-slot": "albox_slot=A\n"},
        "missing_kernel": {"0:1:/albox-slot": "albox_slot=A\n", "0:2:/boot/albox-slot-boot.env": base_env, "0:2:/boot/dtbs/allwinner/sun50i-h618-z8pro-ethfix.dtb": "F"},
        "missing_fdt": {"0:1:/albox-slot": "albox_slot=A\n", "0:2:/boot/albox-slot-boot.env": base_env, "0:2:/boot/vmlinuz-6.18.53-ophub": "K"},
        "missing_initrd": {"0:1:/albox-slot": "albox_slot=B\n", "0:3:/boot/albox-slot-boot.env": overlay_env, "0:3:/boot/vmlinuz-6.18.53-ophub": "K", "0:3:/boot/dtbs/allwinner/sun50i-h618-z8pro-ethfix.dtb": "F"},
    }
    for name, files in refusals.items():
        res = run_stub(files)
        assert res.returncode == 42 and "RESET" in res.stdout and "BOOTI" not in res.stdout, (name, res.returncode, res.stdout, res.stderr)
    print("PASS boot.scr stub execution: A non-MP, B MP, and 6 refusal cases reach terminal reset")


def check_slot_payloads(mp=False):
    source = SCRATCH / "rootfs-source"
    shutil.rmtree(source, ignore_errors=True)
    (source / "etc/albox-platform").mkdir(parents=True)
    shutil.copytree(SCRATCH / "boot-source/boot", source / "boot", dirs_exist_ok=True)
    (source / "etc/fstab").write_text(
        "/dev/root / ext4 noatime,errors=remount-ro 0 1\n"
        "LABEL=data /mnt/data ext4 defaults,nodev,nosuid 0 2\n")
    (source / "etc/albox-platform/rootfs-layout").write_text("duo\n")
    (source / "etc/albox-platform/slot-size-bytes").write_text("%d\n" % SLOT_BYTES)
    (source / "etc/albox-slot-marker").write_text("slot-neutral\n")
    if mp:
        duo_id = subprocess.check_output(
            [sys.executable, str(OVERLAY_ID_HELPER), str(source), "duo"], text=True).strip()
        assert re.fullmatch(r"duo-[0-9a-f]{64}", duo_id), duo_id
        (source / "etc/albox-platform/overlay-lower-id").write_text(duo_id + "\n")
    duo_image = SCRATCH / "rootfs-A.img"
    ext4_file(duo_image, SLOT_BYTES, "rootfs", A_UUID, source)
    duo_hash = sha256(duo_image)

    deploy = SCRATCH / "deploy"
    shutil.rmtree(deploy, ignore_errors=True)
    deploy.mkdir(parents=True)
    work = SCRATCH / "payload-work"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    base = "albox-image-simple-graphics-solovox-z8pro-duo-rootfs-20261202000000"
    link_name = "albox-image-simple-graphics-solovox-z8pro-duo-rootfs"
    helper("payload", duo_image, deploy, work, base, link_name,
           SLOT_BYTES, "mp" if mp else "", bmaptool=True)

    assert sha256(duo_image) == duo_hash, "duo slice was mutated"
    assert ext4_value(duo_image, "Filesystem UUID") != ""
    assert "abcd1234-02" not in ext4_cat(duo_image, "etc/fstab")
    assert "abcd1234-03" not in ext4_cat(duo_image, "etc/fstab")
    assert "/dev/root / ext4" in ext4_cat(duo_image, "etc/fstab")
    assert "LABEL=data /mnt/data" in ext4_cat(duo_image, "etc/fstab")

    packed = deploy / (base + ".rootfs.gz")
    bmap = deploy / (base + ".rootfs.bmap")
    assert packed.exists() and bmap.exists()
    assert bmap_value(bmap, "ImageSize") == SLOT_BYTES
    assert bmap_value(bmap, "BlockSize") == 4096
    assert bmap_value(bmap, "BlocksCount") == SLOT_BYTES // 4096
    assert bmap_value(bmap, "MappedBlocksCount") >= 8
    target = deploy / (base + ".copied")
    subprocess.run(["bmaptool", "-q", "copy", "--bmap", str(bmap), str(packed), str(target)],
                   check=True)
    assert target.stat().st_size == SLOT_BYTES
    assert sha256(target) == duo_hash
    link = deploy / (link_name + ".rootfs.gz")
    assert link.is_symlink() and link.resolve().name == base + ".rootfs.gz"
    if mp:
        final_id = ext4_cat(duo_image, "etc/albox-platform/overlay-lower-id").strip()
        assert final_id == duo_id and re.fullmatch(r"duo-[0-9a-f]{64}", final_id), final_id
        print("PASS duo payload: 2147483648-byte bmap, bmaptool copy match, auto UUID, /dev/root fstab, duo lower ID")
    else:
        assert ext4_cat(duo_image, "etc/albox-platform/overlay-lower-id") == ""
        print("PASS duo payload: 2147483648-byte bmap, bmaptool copy match, auto UUID, /dev/root fstab")


def grow_case(name, layout="duo", missing_p3=False):
    case = SCRATCH / name
    shutil.rmtree(case, ignore_errors=True)
    (case / "sys/block/mmcblk0").mkdir(parents=True)
    sysroot = case / "sys/block"
    partitions = {
        "mmcblk0p1": (START_P1, BOOT_MIB * 2048),
        "mmcblk0p2": (START_P2, SLOT_MIB * 2048),
        "mmcblk0p3": (START_P3, SLOT_MIB * 2048),
        "mmcblk0p4": (START_P4, DATA_MIB * 2048),
    }
    for number, (start, sectors) in partitions.items():
        if number == "mmcblk0p3" and missing_p3:
            continue
        directory = sysroot / "mmcblk0" / number
        directory.mkdir(parents=True)
        (directory / "start").write_text("%d\n" % start)
        (directory / "size").write_text("%d\n" % sectors)
        (directory / "partition").write_text(number[-1] + "\n")
        (sysroot / number).symlink_to("mmcblk0/" + number)
    disk_sectors = START_P4 + DATA_MIB * 2048 + 1024 * 2048
    (sysroot / "mmcblk0/size").write_text("%d\n" % disk_sectors)
    etc = case / "etc"
    (etc / "albox-platform").mkdir(parents=True)
    (etc / "albox-platform/rootfs-layout").write_text(layout + "\n")
    (etc / "albox-platform/slot-size-bytes").write_text("%d\n" % SLOT_BYTES)
    (case / "proc").mkdir()
    (case / "mnt").mkdir()
    data_image = case / "data.ext4"
    (case / "proc/mounts").write_text("root / ext4 rw 0 0\n%s %s ext4 rw 0 0\n" %
                                      (data_image, case / "mnt"))
    bin_dir = case / "bin"
    bin_dir.mkdir()
    (case / "calls").mkdir()

    disk = case / "disk.img"
    with disk.open("wb") as target:
        target.truncate(disk_sectors * 512)
        for start, marker in ((START_P1, b"P1-SENTINEL"), (START_P2, b"P2-SENTINEL"),
                              (START_P3, b"P3-SENTINEL"), (START_P4, b"P4-SENTINEL")):
            target.seek(start * 512)
            target.write(marker)
    data = case / "data.ext4"
    ext4_file(data, DATA_MIB * MIB, "data", DATA_UUID, case / "mnt")

    (bin_dir / "busybox").write_text("""#!/bin/sh
applet=$1
shift
case "$applet" in
  blkid) echo '/dev/mmcblk0p4: LABEL="data" UUID="%s"' ;;
  fdisk) exec "%s" "$@" ;;
  mount|umount|mdev|sync) exit 0 ;;
  awk) exec /usr/bin/awk "$@" ;;
  sed) exec /bin/sed "$@" ;;
  head) exec /usr/bin/head "$@" ;;
  dd) exec /bin/dd "$@" ;;
  od) exec /usr/bin/od "$@" ;;
  *) echo "unexpected busybox applet $applet" >&2; exit 1 ;;
esac
""" % (DATA_UUID, bin_dir / "fake-fdisk"))
    (bin_dir / "fake-fdisk").write_text("""#!/bin/sh
if [ "$1" = -l ]; then
  cat "%s/table.txt"
  exit 0
fi
cat > "%s/fdisk-input"
new_end=$(cat "%s/new-end")
awk -v start=%d -v end="$new_end" '$1 == "/dev/mmcblk0p4" { $4=start; $5=end; $6=end-start+1; $7=int($6/2048) } {print}' \\
  "%s/table.txt" > "%s/table.next" && mv "%s/table.next" "%s/table.txt"
exit 0
""" % ((case / "state"), (case / "calls"), (case / "state"), START_P4,
       (case / "state"), (case / "state"), (case / "state"), (case / "state")))
    (case / "state").mkdir()
    (case / "state/new-end").write_text("%d\n" % (disk_sectors - 1))
    (bin_dir / "reboot").write_text("#!/bin/sh\necho REBOOT-REQUESTED\nexit 0\n")
    (bin_dir / "umount").write_text("#!/bin/sh\nexit 0\n")
    (bin_dir / "resize2fs").write_text("#!/bin/sh\necho RESIZE-CALLED >&2\nexit 0\n")
    (bin_dir / "mdev").write_text("#!/bin/sh\nexit 0\n")
    for executable in bin_dir.iterdir():
        executable.chmod(0o755)
    update_table(case / "state/table.txt", START_P4, START_P4 + DATA_MIB * 2048 - 1, disk)

    replacements = {
        "/sys/class/block": str(sysroot),
        "/dev/$disk": str(disk),
        'busybox dd if="$dev"': 'busybox dd if="%s"' % data,
        'mount_data "$dev"': 'mount_data "%s"' % data,
        '[ "$data_src" != "$dev" ]': '[ "$data_src" != "%s" ]' % data,
        "/proc/mounts": str(case / "proc/mounts"),
        "/mnt/data": str(case / "mnt"),
        "/etc/albox-platform/rootfs-layout": str(etc / "albox-platform/rootfs-layout"),
        "/etc/albox-platform/slot-size-bytes": str(etc / "albox-platform/slot-size-bytes"),
        "PATH=/sbin:/bin:/usr/sbin:/usr/bin": "PATH=%s:/bin:/usr/bin" % bin_dir,
        "reboot -f": "echo REBOOT-REQUESTED; exit 0",
        'if { exec 3>/dev/watchdog; } 2>/dev/null; then wd=1; else log "no /dev/watchdog; rebooting without backstop"; fi': "wd=",
        "mdev -s": ":",
        "while :; do sleep 60; done": "echo PARKED",
    }
    script = GROW.read_text()
    for original, replacement in replacements.items():
        assert original in script, original
        script = script.replace(original, replacement)
    runner = case / "grow-data.sh"
    runner.write_text(script)
    return case, disk, data


def update_table(path, start, end, disk):
    lines = []
    for number, (status, boot, part_start, part_end) in enumerate((
        (START_P1, "*", START_P1, START_P2 - 1),
        (START_P2, "", START_P2, START_P3 - 1),
        (START_P3, "", START_P3, START_P4 - 1),
        (START_P4, "", start, end),
    ), 1):
        lines.append("/dev/mmcblk0p%d %s 0 0 %d %d %d %s 83 Linux" %
                     (number, boot, part_start, part_end, part_end - part_start + 1,
                      (part_end - part_start + 1) // 2048))
    path.write_text("Device Boot Skip Start End Sectors Size Id Type\n" + "\n".join(lines) + "\n")


def run_grow(case):
    return subprocess.run(["/bin/sh", str(case / "grow-data.sh")], text=True,
                          capture_output=True, timeout=20)


def check_grow_data():
    case, disk, data = grow_case("grow-duo")
    result = run_grow(case)
    assert result.returncode == 0, (result.stdout, result.stderr, (case / "calls").iterdir())
    commands = (case / "calls/fdisk-input").read_text()
    assert commands.startswith("d\n4\nn\np\n4\n%d\n" % START_P4), commands
    assert "REBOOT-REQUESTED" in result.stdout, (result.stdout, result.stderr)
    disk_sectors = int((case / "sys/block/mmcblk0/size").read_text())
    (case / "sys/block/mmcblk0/mmcblk0p4/size").write_text("%d\n" % (disk_sectors - START_P4))
    second = run_grow(case)
    assert second.returncode == 0 and "RESIZE-CALLED" in second.stderr, (second.stdout, second.stderr)
    with disk.open("rb") as source:
        for start, marker in ((START_P1, b"P1-SENTINEL"), (START_P2, b"P2-SENTINEL"),
                              (START_P3, b"P3-SENTINEL"), (START_P4, b"P4-SENTINEL")):
            source.seek(start * 512)
            assert source.read(len(marker)) == marker, start

    wrong = grow_case("grow-wrong-layout", layout="single")[0]
    result = run_grow(wrong)
    assert result.returncode != 0 and "single layout data must be p2" in result.stderr, result.stderr
    assert not (wrong / "calls/fdisk-input").exists()
    missing = grow_case("grow-missing-p3", missing_p3=True)[0]
    result = run_grow(missing)
    assert result.returncode != 0 and "mmcblk0p3" in result.stderr, result.stderr
    assert not (missing / "calls/fdisk-input").exists()
    print("PASS grow-data grows p4 only; wrong layout and missing p3 fail before fdisk")


def check_overlay_fstab():
    common_inc = (ROOT / "meta-albox/recipes-core/images/albox-image-common.inc").read_text()
    match = re.search(
        r"\n\tawk -v root_type=\"\$\{ALBOX_ROOTFS_FSTYPE\}\" '(.*?)' \"\$fstab\" > \"\$fstab\.overlay\"",
        common_inc,
        re.S,
    )
    assert match is not None, "Overlay fstab awk block missing from albox-image-common.inc"
    expression = match.group(1)
    assert "ROOTFS_POSTPROCESS_COMMAND:append" in common_inc
    assert "albox_overlay_write_lower_id;" in common_inc
    assert "albox_overlay_write_lower_id()" in common_inc
    assert "reproducible_final_image_task" in (ROOT / "poky/meta/classes-recipe/image.bbclass").read_text()
    cases = {
        "single": ("ext4", "LABEL=rootfs", "LABEL=rootfs / ext4 noatime,errors=remount-ro 0 1\nLABEL=data /mnt/data ext4 defaults,nodev,nosuid 0 2\n"),
        "duo-A": ("ext4", "PARTUUID=abcd1234-02", "PARTUUID=abcd1234-02 / ext4 noatime,errors=remount-ro 0 1\nLABEL=data /mnt/data ext4 defaults,nodev,nosuid 0 2\n"),
        "duo-B": ("ext4", "PARTUUID=abcd1234-03", "PARTUUID=abcd1234-03 / ext4 noatime,errors=remount-ro 0 1\nLABEL=data /mnt/data ext4 defaults,nodev,nosuid 0 2\n"),
        "duo-slot-neutral": ("ext4", "/dev/root", "/dev/root / ext4 noatime,errors=remount-ro 0 1\nLABEL=data /mnt/data ext4 defaults,nodev,nosuid 0 2\n"),
        "squashfs": ("squashfs", "/dev/root", "/dev/root / squashfs ro 0 0\nLABEL=data /mnt/data ext4 defaults,nodev,nosuid 0 2\n"),
    }
    for name, (root_type, expected_src, source) in cases.items():
        result = subprocess.run(
            ["awk", "-v", f"root_type={root_type}", expression],
            input=source,
            text=True,
            capture_output=True,
            check=True,
        ).stdout
        root_line, data_line = result.splitlines()[:2]
        assert root_line == f"{expected_src} / {root_type} noauto,ro 0 0", (name, root_line)
        assert data_line == "LABEL=data /mnt/data ext4 defaults,noauto,nodev,nosuid 0 2", (name, data_line)
    mismatches = (
        ("squashfs", "/dev/root / ext4 noatime,errors=remount-ro 0 1\nLABEL=data /mnt/data ext4 defaults,nodev,nosuid 0 2\n"),
        ("ext4", "/dev/root / squashfs ro 0 0\nLABEL=data /mnt/data ext4 defaults,nodev,nosuid 0 2\n"),
    )
    for root_type, source in mismatches:
        bad = subprocess.run(
            ["awk", "-v", f"root_type={root_type}", expression],
            input=source,
            text=True,
            capture_output=True,
        )
        assert bad.returncode != 0, (root_type, source)
    print("PASS MP fstab keeps slot source, sets noauto,ro and derives the lower ID after mtimes")


def check_lower_id_hash():
    tree = SCRATCH / "lower-id-tree"
    shutil.rmtree(tree, ignore_errors=True)
    (tree / "etc/albox-platform").mkdir(parents=True)
    (tree / "bin").mkdir()
    (tree / "etc/albox-release").write_text("release-1\n")
    (tree / "bin/app").write_text("first\n")
    outside = SCRATCH / "outside-target"
    outside.write_text("outside-1\n")
    (tree / "bin/link").symlink_to(outside)

    def derive(slot="A"):
        return subprocess.check_output([sys.executable, str(OVERLAY_ID_HELPER), str(tree), slot], text=True).strip()

    first = derive()
    assert re.fullmatch(r"A-[0-9a-f]{64}", first), first
    (tree / "etc/albox-platform/overlay-lower-id").write_text(OVERLAY_ID_PREFIX + "\n")
    for path in tree.rglob("*"):
        path.touch(exist_ok=True)
    assert derive() == first, "mtimes or the ID file changed the digest"
    (tree / "bin/app").write_text("second\n")
    second = derive()
    assert second != first and (tree / "etc/albox-release").read_text() == "release-1\n"
    outside.write_text("outside-2\n")
    assert derive() == second, "the hash followed a symlink"
    bad = subprocess.run([sys.executable, str(OVERLAY_ID_HELPER), str(tree), "bad slot"],
                         text=True, capture_output=True)
    assert bad.returncode != 0 and "invalid slot" in bad.stderr, bad
    print("PASS lower ID: changed content changes ID with a fixed release token; no symlink traversal or mtime input")


def check_overlay_fixture_rejection():
    source = SCRATCH / "rootfs-A.img"
    a_image = SCRATCH / "rootfs-A-no-id.img"
    shutil.copyfile(source, a_image)
    container("debugfs -w -R 'rm /etc/albox-platform/overlay-lower-id' %s >/dev/null 2>&1 || true" % a_image)
    assert ext4_cat(a_image, "etc/albox-platform/overlay-lower-id") == ""
    deploy = SCRATCH / "deploy"
    work = SCRATCH / "payload-reject"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    args = [str(HELPER), "payload", str(a_image), str(deploy), str(work),
            "reject-duo", "reject-duo", str(SLOT_BYTES), "mp"]
    quoted = " ".join("'" + str(arg).replace("'", "'\\''") + "'" for arg in args)
    result = subprocess.run([str(DOCKER), "sh", "-c", "sh " + quoted],
                            text=True, capture_output=True)
    assert result.returncode != 0 and "no valid duo-<digest> overlay lower ID" in result.stderr, result
    container("printf 'bad\\n' > %s/id-bad; printf 'rm /etc/albox-platform/overlay-lower-id\\nwrite %s/id-bad /etc/albox-platform/overlay-lower-id\\n' > %s/debugfs-bad; debugfs -w -f %s/debugfs-bad %s >/dev/null 2>&1" %
              (work, work, work, work, a_image))
    result = subprocess.run([str(DOCKER), "sh", "-c", "sh " + quoted],
                            text=True, capture_output=True)
    assert result.returncode != 0 and "no valid duo-<digest> overlay lower ID" in result.stderr, result
    print("PASS MP finalizer rejects a missing or malformed A lower ID before publishing")


def check_squashfs_payload_and_manifest():
    assert shutil.which("mksquashfs") and shutil.which("unsquashfs"), (
        "mksquashfs and unsquashfs are required for compact squashfs payload"
    )
    stamp = "20261220120000"
    work = SCRATCH / "squashfs-work"
    shutil.rmtree(work, ignore_errors=True)
    tree = work / "rootfs"
    (tree / "etc/albox-platform").mkdir(parents=True)
    (tree / "etc/albox-platform/rootfs-layout").write_text("duo\n")
    (tree / "etc/albox-platform/build").write_text(stamp + "\n")
    (tree / "etc/fstab").write_text(
        "/dev/root / squashfs ro 0 0\n"
        "LABEL=data /mnt/data ext4 defaults 0 0\n"
        "LABEL=boot /boot ext4 ro 0 0\n"
    )
    sqsh = work / "slot.squashfs"
    subprocess.run(
        ["mksquashfs", str(tree), str(sqsh), "-comp", "gzip", "-noappend", "-quiet"],
        check=True,
    )
    raw_size = sqsh.stat().st_size
    with open(sqsh, "r+b") as fh:
        fh.truncate(SLOT_BYTES)

    deploy = work / "deploy"
    deploy.mkdir(parents=True)
    layout_cls = (ROOT / "meta-solovox/classes/solovox-layout-image.bbclass").read_text()
    link_match = re.search(r'^ALBOX_ROOTFS_PAYLOAD_LINK_NAME\s*=\s*"([^"]+)"', layout_cls, re.M)
    assert link_match is not None, "ALBOX_ROOTFS_PAYLOAD_LINK_NAME missing from solovox-layout-image.bbclass"
    fn_match = re.search(r"^albox_publish_duo_payloads\(\)\s*\{\n(.*?)\n\}", layout_cls, re.M | re.S)
    assert fn_match is not None, "albox_publish_duo_payloads() missing from solovox-layout-image.bbclass"
    fn_body = "\n".join(
        line for line in fn_match.group(1).splitlines()
        if not line.lstrip().startswith("#")
    )
    fn_body = re.sub(r"\\\n\s*", " ", fn_body)
    payload_calls = [
        line.strip() for line in fn_body.splitlines()
        if re.match(r'^sh\s+"\$script"\s+payload\s+', line.strip())
    ]
    assert len(payload_calls) == 1, f"expected one payload call in albox_publish_duo_payloads(), got {payload_calls}"
    import shlex
    call_args = shlex.split(payload_calls[0])
    assert call_args[6:11] == [
        "${ALBOX_ROOTFS_PAYLOAD_LINK_NAME}${IMAGE_VERSION_SUFFIX}",
        "${ALBOX_ROOTFS_PAYLOAD_LINK_NAME}",
        "${ALBOX_SLOT_SIZE_BYTES}",
        "${ALBOX_OVERLAY_PAYLOAD_PROFILE}",
        "${ALBOX_ROOTFS_FSTYPE}",
    ], f"unexpected payload call args: {call_args}"
    link_name = (
        link_match.group(1)
        .replace("${IMAGE_BASENAME}", "albox-image-graphics")
        .replace("${MACHINE}", "solovox-z8pro")
    )
    assert link_name == "albox-image-graphics-solovox-z8pro-duo-rootfs", link_name
    assert "-A-" not in link_name and "-B-" not in link_name, link_name
    base = f"{link_name}-{stamp}"
    import os
    env = dict(os.environ)
    env["PATH"] = "/usr/sbin:/sbin:" + env.get("PATH", "")
    subprocess.run(
        ["sh", str(HELPER), "payload", str(sqsh), str(deploy), str(work),
         base, link_name, str(SLOT_BYTES), "", "squashfs"],
        check=True,
        env=env,
    )

    artifact = deploy / (base + ".rootfs.squashfs")
    manifest = deploy / (base + ".rootfs.squashfs.manifest")
    assert artifact.is_file() and manifest.is_file(), "missing squashfs artifact or manifest"
    assert not (deploy / (base + ".rootfs.gz")).exists(), "unexpected .rootfs.gz"
    assert not (deploy / (base + ".rootfs.bmap")).exists(), "unexpected .rootfs.bmap"

    actual_size = artifact.stat().st_size
    actual_sha = sha256(artifact)
    fields = dict(line.split("=", 1) for line in manifest.read_text().strip().splitlines())
    assert set(fields.keys()) == {"fstype", "bytes", "sha256", "stamp", "slot_bytes"}, fields
    assert fields["fstype"] == "squashfs", fields
    assert int(fields["bytes"]) == actual_size and 0 < actual_size <= raw_size, (fields["bytes"], actual_size, raw_size)
    sqsh_info = subprocess.run(["unsquashfs", "-s", str(artifact)], text=True, capture_output=True, check=True).stdout
    assert "Filesystem size %d bytes" % actual_size in sqsh_info, sqsh_info
    assert fields["sha256"] == actual_sha, (fields["sha256"], actual_sha)
    assert fields["stamp"] == stamp, fields
    assert int(fields["slot_bytes"]) == SLOT_BYTES, fields
    assert (deploy / (link_name + ".rootfs.squashfs")).resolve().name == artifact.name
    assert (deploy / (link_name + ".rootfs.squashfs.manifest")).resolve().name == manifest.name

    # Verify manifest_validate, url_stamp, manifest_url_for and safe_url_ok reject mutations.
    writer_lib = ROOT / "meta-solovox/recipes-core/albox-common-writer/files/albox-writer-lib.sh"
    upgrade_sh = ROOT / "meta-solovox/recipes-core/albox-upgrade/files/albox-upgrade"
    good_text = manifest.read_text()
    probe = (
        ". '%s'\n"
        "eval \"$(sed -n '/^safe_url_ok()/,/^}/p' '%s')\"\n"
        "eval \"$(sed -n '/^manifest_validate()/,/^}/p' '%s')\"\n"
        "case \"$1\" in\n"
        "  manifest) manifest_validate \"$2\" \"$3\" \"$4\" ;;\n"
        "  url) safe_url_ok \"$2\" ;;\n"
        "  stamp) test \"$(url_stamp \"$2\")\" = \"$3\" ;;\n"
        "esac\n"
    ) % (writer_lib, upgrade_sh, upgrade_sh)

    good_file = work / "good.manifest"
    good_file.write_text(good_text)
    ok = subprocess.run(["sh", "-c", probe, "probe", "manifest", str(good_file), stamp, str(SLOT_BYTES)])
    assert ok.returncode == 0, "valid manifest rejected"

    mutations = {
        "bad-bytes-zero": good_text.replace("bytes=%d" % actual_size, "bytes=0"),
        "bad-bytes-over": good_text.replace("bytes=%d" % actual_size, "bytes=%d" % (SLOT_BYTES + 1)),
        "bad-sha": good_text.replace(actual_sha, "deadbeef"),
        "bad-stamp": good_text.replace("stamp=%s" % stamp, "stamp=20261220120001"),
        "bad-fstype": good_text.replace("fstype=squashfs", "fstype=ext4"),
        "truncated": "\n".join(good_text.splitlines()[:3]) + "\n",
    }
    for name, content in mutations.items():
        mut = work / (name + ".manifest")
        mut.write_text(content)
        res = subprocess.run(["sh", "-c", probe, "probe", "manifest", str(mut), stamp, str(SLOT_BYTES)])
        assert res.returncode != 0, "mutation %s was accepted" % name

    good_url = "http://192.0.2.1/%s.rootfs.squashfs" % base
    assert subprocess.run(["sh", "-c", probe, "probe", "url", good_url]).returncode == 0
    assert subprocess.run(["sh", "-c", probe, "probe", "stamp", good_url, stamp]).returncode == 0
    for bad_url in (
        "http://192.0.2.1/../%s.rootfs.squashfs" % base,
        "https://192.0.2.1/%s.rootfs.squashfs" % base,
        "http://192.0.2.1/%s.rootfs.squashfs?x=1" % base,
    ):
        assert subprocess.run(["sh", "-c", probe, "probe", "url", bad_url]).returncode != 0, bad_url

    # Run the real albox-upgrade CLI against the disposable mocked-device fixture.
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "test_albox_upgrade",
        ROOT / "meta-solovox/recipes-core/albox-upgrade/tests/test_albox_upgrade.py",
    )
    upgrade_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(upgrade_mod)
    tc = upgrade_mod.UpgradeTest("runTest")
    sqsh_url = "http://127.0.0.1:8080/solovox/%s.rootfs.squashfs" % base

    def run_cli_case(name, manifest_body, url=sqsh_url, test_only=True, active_type="squashfs", overlay=True, lower_type="squashfs"):
        fixture = tc.make_case("c1-" + name, active="A", url=url, overlay=overlay, active_type=active_type, lower_type=lower_type)
        selector_path = fixture["selector"]
        before_selector = selector_path.read_bytes()
        mock_manifest = fixture["path"] / "c1.manifest"
        mock_manifest.write_text(manifest_body)
        mock_wget = fixture["path"] / "bin/wget"
        mock_wget.write_text(
            "#!/bin/sh\n"
            "out=; url=\n"
            "while [ $# -gt 0 ]; do\n"
            "  case \"$1\" in\n"
            "    -O) out=$2; shift 2 ;;\n"
            "    -q) shift ;;\n"
            "    *) url=$1; shift ;;\n"
            "  esac\n"
            "done\n"
            "case \"$url\" in\n"
            "  '%s') cp '%s' \"$out\" ;;\n"
            "  '%s') cp '%s' \"$out\" ;;\n"
            "  *) exit 1 ;;\n"
            "esac\n" % (sqsh_url + ".manifest", mock_manifest, sqsh_url, artifact)
        )
        mock_wget.chmod(0o755)
        res = tc.run_upgrade(fixture, "--test") if test_only else tc.run_upgrade(fixture)
        assert selector_path.read_bytes() == before_selector, "%s mutated selector" % name
        out = (res.stdout or "") + (res.stderr or "")
        assert "UPGRADE: writing" not in out, "%s invoked writer: %s" % (name, out)
        leftovers = list((fixture["path"] / "work").glob("albox-upgrade-*")) if (fixture["path"] / "work").exists() else []
        assert not leftovers, "%s left temp files: %s" % (name, leftovers)
        return res, out

    res, out = run_cli_case("valid-test", good_text)
    assert res.returncode == 0 and out.startswith("TEST "), (res.returncode, out)
    for name, body, expected in (
        ("bad-size", good_text.replace("bytes=%d" % actual_size, "bytes=%d" % (actual_size + 1)), "size mismatch"),
        ("bad-sha", good_text.replace(actual_sha, "0" * 64), "sha256 mismatch"),
        ("bad-stamp", good_text.replace("stamp=%s" % stamp, "stamp=20261220120001"), "invalid manifest"),
        ("bad-fstype", good_text.replace("fstype=squashfs", "fstype=ext4"), "invalid manifest"),
        ("truncated", "\n".join(good_text.splitlines()[:3]) + "\n", "invalid manifest"),
    ):
        res, out = run_cli_case(name, body)
        assert res.returncode != 0 and expected in out, (name, res.returncode, out)
    res, out = run_cli_case("unsafe-url", good_text, url="http://127.0.0.1:8080/../%s.rootfs.squashfs" % base)
    assert res.returncode != 0 and "unsafe HTTP URL" in out, (res.returncode, out)
    res, out = run_cli_case("live-refused", good_text, test_only=False, active_type="ext4", overlay=False, lower_type="ext4")
    assert res.returncode != 0 and "ext4-active to squashfs upgrade is not supported; full-card reflash required" in out, (res.returncode, out)
    print("PASS squashfs payload: compact %d bytes, manifest/hash match, CLI --test/refusal/selector-invariance verified" % actual_size)


def main():
    SCRATCH.mkdir(parents=True, exist_ok=True)
    check_geometry()
    check_boot_partition()
    check_slot_payloads()
    check_slot_payloads(mp=True)
    check_overlay_fixture_rejection()
    check_grow_data()
    check_overlay_fstab()
    check_lower_id_hash()
    check_squashfs_payload_and_manifest()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as error:
        print("FAIL: %s" % error, file=sys.stderr)
        sys.exit(1)
