#!/usr/bin/env python3
"""armfw.py - the TH-D74 ARM program (updater segment FIRMWARE, ET 6) and where it runs.

* Flash 0x200000-0x47FFFF holds FIRMWARE. At power-on the boot program copies flash 0x200000-0x6FFFFF (0x500000
  bytes) to DDR 0xC0000000 and starts there (load record in the header at flash 0x200080), so FIRMWARE offset X
  runs at 0xC0000000 + X.
* The updater's FIRMWARE segment equals flash except the 32-byte banner at 0x40 and the FC check bytes at 0x62
  (each written by its own record); both are 0xFF in the segment.
* CA = 16-bit little-endian word sum of the segment; CB = the same with the banner in place.

    armfw.py FLASH.bin [MIN_RUN]      print CA / CB and the free runs (0xFF / 0x00) of at least MIN_RUN bytes

The firmware stays local: never commit an input or an output.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import re
import struct
import sys

FW_FLASH = 0x200000
FW_LEN = 0x280000
DDR_BASE = 0xC0000000
LOAD_LEN = 0x500000
BANNER_OFF, BANNER_LEN = 0x40, 0x20
CHECK_OFF, CHECK_LEN = 0x62, 2


def sum16(b):
    b = bytes(b)
    if len(b) & 1:
        b += b"\xff"
    return sum(struct.unpack(f"<{len(b) // 2}H", b)) & 0xFFFF


def segment_from_flash(flash):
    """FIRMWARE as the updater carries it (banner and check bytes 0xFF)."""
    if len(flash) < FW_FLASH + FW_LEN:
        raise ValueError("flash image too short for FIRMWARE")
    seg = bytearray(flash[FW_FLASH:FW_FLASH + FW_LEN])
    seg[BANNER_OFF:BANNER_OFF + BANNER_LEN] = b"\xff" * BANNER_LEN
    seg[CHECK_OFF:CHECK_OFF + CHECK_LEN] = b"\xff" * CHECK_LEN
    return seg


def banner_from_flash(flash):
    if len(flash) < FW_FLASH + FW_LEN:
        raise ValueError("flash image too short for FIRMWARE")
    return bytes(flash[FW_FLASH + BANNER_OFF:FW_FLASH + BANNER_OFF + BANNER_LEN])


def sums(seg, banner):
    """(CA, CB) of a FIRMWARE segment."""
    if len(seg) != FW_LEN or len(banner) != BANNER_LEN:
        raise ValueError("segment or banner has the wrong length")
    final = bytearray(seg)
    final[BANNER_OFF:BANNER_OFF + BANNER_LEN] = banner
    return sum16(seg), sum16(final)


def ddr_to_seg(addr, n=1):
    if n < 1 or not (DDR_BASE <= addr and addr + n <= DDR_BASE + FW_LEN):
        raise ValueError(f"0x{addr:08X}+0x{n:X} is outside FIRMWARE in DDR")
    return addr - DDR_BASE


def free_runs(seg, min_len):
    """Runs of 0xFF or 0x00 of at least min_len bytes: [(offset, length, fill)]."""
    if min_len < 1:
        raise ValueError("min_len must be >= 1")
    return [(m.start(), m.end() - m.start(), m.group()[0]) for m in re.finditer(rb"\xff+|\x00+", bytes(seg))
            if m.end() - m.start() >= min_len]


def main():
    if len(sys.argv) not in (2, 3):
        raise SystemExit("usage: armfw.py FLASH.bin [MIN_RUN]")
    with open(sys.argv[1], "rb") as f:
        flash = f.read()
    min_len = int(sys.argv[2], 0) if len(sys.argv) == 3 else 0x1000
    seg = segment_from_flash(flash)
    ca, cb = sums(seg, banner_from_flash(flash))
    print(f"FIRMWARE CA 0x{ca:04X} CB 0x{cb:04X}")
    for off, n, fill in free_runs(seg, min_len):
        print(f"seg 0x{off:06X} +0x{n:06X} fill 0x{fill:02X}  DDR 0x{DDR_BASE + off:08X}-0x{DDR_BASE + off + n - 1:08X}")


if __name__ == "__main__":
    main()
