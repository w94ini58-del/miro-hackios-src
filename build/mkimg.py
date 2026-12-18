#!/usr/bin/env python3
"""Build a miro (REDMI K80 Pro) boot image that carries the XNU loader as an XNUP payload.

Layout, identical to what Mu-Silicium's miro.toml produces, with the payload container
inserted right after the UEFI FD:

    kernel part = gzip(BootShim.bin + SILICIUM_UEFI.fd + XNUP container) + Resources/DTBs/miro.dtb
    header_version = 4, ramdisk = Resources/ramdisk

The container is built with ../hk/xnuloader/mkpayload.py, so once an XNU kernel exists the
same command builds a bootable iOS image:

    ./mkimg.py -o Mu-miro-ios.img --kernel mach.development.bcm2837 --ramdisk system.apfs

Without --kernel the payload only carries the loader: the phone shows the HackiOS boot menu
and stays on USB (`product: xnuloader`) for `fastboot oem ...` commands.

Requires (env or flags): MUSH (Mu-Silicium tree, default /home/user/mush),
HK (hackios-xnu-kernel tree, default /home/user/hk).
"""
import argparse, gzip, struct, subprocess, sys, os
from pathlib import Path

MUSH = Path(os.environ.get("MUSH", "/home/user/mush"))
HK = Path(os.environ.get("HK", "/home/user/hk"))
CAP = 0x03700000          # miroPkg MemoryMapLib: f0000000-f3800000, minus the 1 MiB panic tail
FD_SIZE = 0x300000


def align16(n):
    return (n + 15) & ~15


def validate(data):
    """The same strict check mkxnuimg.py applies with PAYLOAD_CAP."""
    if data[:4] != b"XNUP":
        raise SystemExit("payload: not an XNUP container")
    n, = struct.unpack_from("<I", data, 4)
    if 8 + n != len(data):
        raise SystemExit(f"payload: header size {n:#x} + 8 != {len(data):#x}")
    L = align16(8 + n)
    if L > CAP:
        raise SystemExit(f"payload: copy length {L:#x} exceeds the window {CAP:#x}")
    pos, end = 8, 8 + n
    while True:
        hdr = data[pos:pos + 24]
        if hdr[0] == 0:
            if hdr != b"\0" * 24 or pos + 24 != end:
                raise SystemExit("payload: bad terminator")
            break
        size, = struct.unpack_from("<I", hdr, 16)
        pos += 24 + align16(size)
    return n, L


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--output", required=True)
    ap.add_argument("--loader", default=None, help="loader EFI (default: hk/xnuloader/loader-phone.efi)")
    ap.add_argument("--kernel", default=None, help="XNU mach kernel (macOS build)")
    ap.add_argument("--ramdisk", default=None, help="root/system image for /dev/md0")
    ap.add_argument("--rdimage", default=None, help="resident boot volume (flashboot.apfs) for /dev/md1")
    ap.add_argument("--cmdline", default="", help="XL_CMDLINE-style boot-args")
    ap.add_argument("--checkpoint", default="", help="loader checkpoint (999 = self test)")
    ap.add_argument("--usb", action="store_true", default=True, help="loader stays resident on USB (default)")
    args = ap.parse_args()

    loader = Path(args.loader) if args.loader else HK / "xnuloader/loader-phone.efi"
    for p in (loader, MUSH / "BootShim/BootShim.bin", MUSH / "Build/miroPkg/RELEASE_CLANGPDB/FV/SILICIUM_UEFI.fd"):
        if not p.is_file():
            raise SystemExit(f"missing: {p}")

    items = [f"loader.efi={loader}"]
    if args.kernel:
        items.append(f"kernel={args.kernel}")
    if args.ramdisk:
        items.append(f"ramdisk={args.ramdisk}")
    if args.rdimage:
        items.append(f"rdimage={args.rdimage}")
    container = Path(args.output).with_suffix(".payload~")
    cmd = [sys.executable, str(HK / "xnuloader/mkpayload.py"), "-o", str(container)] + items
    if args.cmdline:
        cmd += ["--cmdline", args.cmdline]
    if args.checkpoint:
        cmd += ["--checkpoint", args.checkpoint]
    if args.usb:
        cmd += ["--usb"]
    subprocess.check_call(cmd)

    data = container.read_bytes()
    n, L = validate(data)

    shim = (MUSH / "BootShim/BootShim.bin").read_bytes()
    fd = (MUSH / "Build/miroPkg/RELEASE_CLANGPDB/FV/SILICIUM_UEFI.fd").read_bytes()
    if len(fd) != FD_SIZE:
        raise SystemExit(f"SILICIUM_UEFI.fd is {len(fd):#x}, expected {FD_SIZE:#x}")
    if len(shim + fd) % 16:
        raise SystemExit("shim + FD must be 16-aligned for the payload copy rule")

    blob = shim + fd + data + b"\0" * (L - len(data))
    kernel = Path(args.output).with_suffix(".kernel~")
    dtb = (MUSH / "Resources/DTBs/miro.dtb").read_bytes()
    # mtime=0: the same inputs must give the same image, or the recorded SHA-256 means nothing
    gz = gzip.compress(blob, 6, mtime=0)
    kernel.write_bytes(gz + dtb)
    try:
        subprocess.check_call([sys.executable, str(MUSH / "Resources/Scripts/mkbootimg.py"),
                               "--kernel", str(kernel), "--ramdisk", str(MUSH / "Resources/ramdisk"),
                               "--header_version", "4", "-o", args.output])
    finally:
        kernel.unlink()
        container.unlink()
    print(f"shim {len(shim)} + fd {len(fd):#x} + container N={n:#x} (copy {L:#x}) + dtb {len(dtb)} "
          f"-> {args.output} {Path(args.output).stat().st_size} bytes")


if __name__ == "__main__":
    main()
