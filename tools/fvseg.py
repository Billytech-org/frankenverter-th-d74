#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""Put the Frank Mode DSP module into the TH-D74's DSP program (flash segment 2).

The ARM's DSP loader copies segment 2 in three pieces (TH-D74 emulator chapters 14-15):

    seg2 0x00000-0x3FFFF -> 0x11800000  L2 RAM
    seg2 0x40000-0x5FFFF -> 0x80000000  shared RAM
    seg2 0x60000-0xFFFFF -> 0xC2000000  DDR

Every allocated section of build/hook/fv_hook.out lands in one of them (the stubs in L2 and shared RAM, the module
in the unused DDR tail from 0xC2025AA0), so the module can travel inside segment 2 instead of being loaded by the
emulator's overlay option. NOBITS parts (.bss) are written as zeros; the DDR tail is zeros in the stock image, and
the tool checks that every byte it overwrites outside the stub addresses was zero.

    fvseg.py SEG2.bin fv_hook.out OUT.bin          patch a 1 MiB segment-2 file
    fvseg.py --flash FLASH.bin fv_hook.out OUT.bin  patch a copy of a 32 MiB flash image (segment 2 at 0xE00000)
    --rx-only                                       leave the transmit patch points stock (type-2 table entries
                                                    0x01 / 0x04 / 0x22, the converter, the work runner): Frank
                                                    Mode receives and shows calls; the radio transmits stock D-STAR

Prints each section, the bytes changed and the segment's updater header check (16-bit little-endian word sum over
the segment, TH-D74 emulator chapter 28). The firmware stays local: never commit an input or an output.
"""
import argparse
import struct
import sys

PIECES = [(0x00000, 0x40000, 0x11800000), (0x40000, 0x20000, 0x80000000), (0x60000, 0xA0000, 0xC2000000)]
SEG2_FLASH = 0xE00000
SEG2_LEN = 0x100000
STUBS = [(0x118077E0, 0x20), (0x8000BE80, 0x20), (0x1181FB60, 0x20), (0x11815120, 0x20), (0x1181FC60, 0x20),
         (0x8000D0FC, 4), (0x8000D108, 4), (0x8000D180, 4), (0x8000D27C, 4)]


TX_STUBS = {0x11815120, 0x1181FC60, 0x8000D0FC, 0x8000D108, 0x8000D180}


def seg_off(addr, n):
    for off, size, base in PIECES:
        if base <= addr and addr + n <= base + size:
            return off + addr - base
    raise SystemExit(f"fvseg: 0x{addr:08X}+0x{n:X} is outside the pieces the ARM copies")


def is_stub(addr, n):
    return any(a <= addr and addr + n <= a + l for a, l in STUBS)


def load_sections(elf):
    """Allocated PROGBITS / NOBITS sections. Not PT_LOAD segments: TI's linker merges .fvt2a and .fvt2b into one
    segment and fills the 8 bytes between them with zeros, which would wipe two entries of the stock table."""
    if elf[:4] != b"\x7fELF" or elf[4] != 1 or elf[5] != 1:
        raise SystemExit("fvseg: need a 32-bit little-endian ELF file")
    shoff, = struct.unpack_from("<I", elf, 32)
    shentsize, shnum = struct.unpack_from("<HH", elf, 46)
    out = []
    for i in range(shnum):
        name, typ, flags, addr, off, size = struct.unpack_from("<6I", elf, shoff + i * shentsize)
        if not flags & 2 or typ not in (1, 8) or not size:
            continue
        out.append((addr, elf[off:off + size] if typ == 1 else bytes(size)))
    return out


def sum16(b):
    if len(b) & 1:
        b += b"\xff"
    return sum(struct.unpack(f"<{len(b) // 2}H", b)) & 0xFFFF


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--flash", action="store_true", help="input and output are whole flash images")
    ap.add_argument("--rx-only", action="store_true", help="leave the transmit patch points stock")
    ap.add_argument("image")
    ap.add_argument("module")
    ap.add_argument("out")
    a = ap.parse_args()

    img = bytearray(open(a.image, "rb").read())
    base = SEG2_FLASH if a.flash else 0
    if len(img) < base + SEG2_LEN:
        raise SystemExit("fvseg: input too short for segment 2")
    stock = bytes(img[base:base + SEG2_LEN])
    seg = bytearray(stock)

    changed = 0
    for addr, data in load_sections(open(a.module, "rb").read()):
        if a.rx_only and addr in TX_STUBS:
            print(f"0x{addr:08X} +0x{len(data):05X}  transmit stub: left stock (--rx-only)")
            continue
        off = seg_off(addr, len(data))
        old = seg[off:off + len(data)]
        if not is_stub(addr, len(data)) and any(old):
            raise SystemExit(f"fvseg: 0x{addr:08X}+0x{len(data):X} would overwrite non-zero stock bytes")
        seg[off:off + len(data)] = data
        n = sum(x != y for x, y in zip(old, data))
        changed += n
        print(f"0x{addr:08X} +0x{len(data):05X} -> seg2 0x{off:05X}  {'stub' if is_stub(addr, len(data)) else 'module'}"
              f"  {n} bytes changed")

    img[base:base + SEG2_LEN] = seg
    open(a.out, "wb").write(img)
    print(f"{changed} bytes changed; seg2 sum16 stock 0x{sum16(stock):04X}, patched 0x{sum16(bytes(seg)):04X}")


if __name__ == "__main__":
    sys.exit(main())
