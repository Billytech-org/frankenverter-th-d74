# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""tools/fvlogo.py against a synthetic IMAGE DATA bank built to the layout in docs/BOOTLOGO.md.

The real segment is Kenwood firmware and is never committed, so these tests build a bank of their own with the
same header words, the same self-describing tables and the same 0xFF slot padding, and hold the tool to it.
What they can check is the part that would silently corrupt a radio: that a replacement never leaves its slot,
that the tables still read back, and that extract -> replace --raw is byte-exact.
"""
import io
import os
import struct
import sys
import tempfile
import unittest
import zlib

TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools")
sys.path.insert(0, TOOLS)
import fvlogo  # noqa: E402


def read(path):
    with open(path, "rb") as f:
        return f.read()


def write(path, data):
    with open(path, "wb") as f:
        f.write(data)


def quiet(argv, buf=None):
    """fvlogo.main with its chatter captured: these tests check bytes, not prose."""
    keep, sys.stdout = sys.stdout, buf or io.StringIO()
    try:
        return fvlogo.main(argv)
    finally:
        sys.stdout = keep


def png(w, h, colours=4, seed=0):
    """A minimal 8-bit colour-type-3 PNG, the shape the bank uses."""
    rows = b"".join(b"\0" + bytes((x * 7 + y * 3 + seed) % colours for x in range(w)) for y in range(h))
    out = bytearray(fvlogo.PNG_SIG)
    for kind, body in ((b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 3, 0, 0, 0)),
                       (b"PLTE", bytes((i * 17 % 256) for i in range(colours * 3))),
                       (b"IDAT", zlib.compress(rows, 9)),
                       (b"IEND", b"")):
        out += struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
    return bytes(out)


def bank(pics, slack=64, pals=(8, 12)):
    """A whole IMAGE DATA segment holding `pics`, each in a slot `slack` bytes longer than it needs."""
    itab = fvlogo.HDR + 0x10
    first = itab + 4 * len(pics)
    offs, off = [], first
    for p in pics:
        offs.append(off)
        off += (len(p) + slack + 3) // 4 * 4
    ptab = (off + 3) // 4 * 4
    poffs, po = [], ptab + 4 * len(pals)
    for n in pals:
        poffs.append(po)
        po += 2 * n
    used = (po + 3) // 4 * 4
    d = bytearray(b"\xff" * fvlogo.SEG_LEN)
    d[0:11] = b"1.00.01.00\0"
    struct.pack_into("<4I", d, fvlogo.HDR, used, 1, itab, ptab)
    struct.pack_into(f"<{len(offs)}I", d, itab, *offs)
    for o, p in zip(offs, pics):
        d[o:o + len(p)] = p
    struct.pack_into(f"<{len(poffs)}I", d, ptab, *poffs)
    for o, n in zip(poffs, pals):
        d[o:o + 2 * n] = bytes(2 * n)
    d[po:used] = b"\0" * (used - po)
    return bytes(d)


class Bank(unittest.TestCase):
    def setUp(self):
        self.pics = [png(8, 8, 4, 1), png(240, 180, 16, 2), png(16, 12, 8, 3)]
        self.seg = bank(self.pics)
        self.b = fvlogo.Bank(self.seg)

    def test_tables_read_back(self):
        self.assertEqual(len(self.b.images), 3)
        self.assertEqual(len(self.b.palettes), 2)
        self.assertEqual(self.b.version, "1.00.01.00")
        for i, p in enumerate(self.pics):
            self.assertEqual(self.b.blob(i), p)
            n = self.b.info(i)
            self.assertEqual((n["depth"], n["colour"]), (8, 3))
        self.assertEqual((self.b.info(1)["w"], self.b.info(1)["h"]), (240, 180))

    def test_png_len_walks_chunks(self):
        """It must find the end by walking chunks, not by searching for 'IEND': a picture whose pixel data
        happens to contain those four bytes would otherwise be truncated."""
        off, end = self.b.slot(0)
        self.assertEqual(fvlogo.png_len(self.b.data, off, end, "t"), len(self.pics[0]))

    def test_replace_stays_in_its_slot(self):
        off, end = self.b.slot(1)
        new = png(240, 180, 3, 9)
        self.b.put(1, new)
        self.assertEqual(self.b.blob(1), new)
        self.assertTrue(all(c == 0xFF for c in self.b.data[off + len(new):end]))
        # every other picture, and both tables, are untouched
        again = fvlogo.Bank(bytes(self.b.data))
        self.assertEqual(again.images, self.b.images)
        self.assertEqual(again.palettes, self.b.palettes)
        self.assertEqual(again.blob(0), self.pics[0])
        self.assertEqual(again.blob(2), self.pics[2])
        self.assertEqual(bytes(self.b.data[:off]), self.seg[:off])
        self.assertEqual(bytes(self.b.data[end:]), self.seg[end:])

    def test_replace_refuses_to_overflow(self):
        with self.assertRaises(SystemExit):
            self.b.put(0, b"\x00" * (self.b.slot(0)[1] - self.b.slot(0)[0] + 1))

    def test_round_trip_is_byte_exact(self):
        with tempfile.TemporaryDirectory() as t:
            seg, out, pic = (os.path.join(t, n) for n in ("seg.bin", "out.bin", "p.png"))
            write(seg, self.seg)
            self.assertEqual(quiet(["extract", seg, "1", "-o", pic]), 0)
            self.assertEqual(read(pic), self.pics[1])
            self.assertEqual(quiet(["replace", seg, "1", pic, "--raw", "-o", out]), 0)
            self.assertEqual(read(out), self.seg)

    def test_flash_mode_touches_only_the_segment(self):
        flash = bytearray(b"\xa5" * (fvlogo.SEG_FLASH + fvlogo.SEG_LEN + 0x1000))
        flash[fvlogo.SEG_FLASH:fvlogo.SEG_FLASH + fvlogo.SEG_LEN] = self.seg
        with tempfile.TemporaryDirectory() as t:
            fin, out, pic = (os.path.join(t, n) for n in ("f.bin", "o.bin", "p.png"))
            write(fin, bytes(flash))
            write(pic, png(240, 180, 2, 5))
            self.assertEqual(quiet(["replace", fin, "1", pic, "--flash", "--raw", "-o", out]), 0)
            got = read(out)
            self.assertEqual(len(got), len(flash))
            self.assertEqual(got[:fvlogo.SEG_FLASH], bytes(flash[:fvlogo.SEG_FLASH]))
            self.assertEqual(got[fvlogo.SEG_FLASH + fvlogo.SEG_LEN:], bytes(flash[fvlogo.SEG_FLASH + fvlogo.SEG_LEN:]))

    def test_verify_catches_a_broken_picture(self):
        d = bytearray(self.seg)
        off = self.b.images[2]
        d[off + 40] ^= 0xFF                                         # corrupt an IDAT byte
        with tempfile.TemporaryDirectory() as t:
            seg = os.path.join(t, "s.bin")
            write(seg, bytes(d))
            buf = io.StringIO()
            rc = quiet(["verify", seg], buf)
            self.assertEqual(rc, 1)
            self.assertIn("picture 2", buf.getvalue())


class Artwork(unittest.TestCase):
    def test_make_is_a_stock_shaped_png(self):
        c = fvlogo.splash(240, 180)
        p = c.png()
        self.assertEqual(p[:8], fvlogo.PNG_SIG)
        w, h, bd, ct = struct.unpack_from(">IIBB", p, 16)
        self.assertEqual((w, h, bd, ct), (240, 180, 8, 3))
        self.assertEqual(fvlogo.png_len(p + b"\xff" * 8, 0, len(p) + 8, "make"), len(p))
        self.assertLessEqual(len(c.pal), 256)

    def test_make_fits_the_splash_slot(self):
        """592's slot is 31,744 bytes; our own artwork must be nowhere near it."""
        self.assertLess(len(fvlogo.splash().png()), 31744)

    def test_no_transparent_key_in_the_artwork(self):
        """0xF81F is the blit's transparent colour: a splash that used it would show holes."""
        for r, g, b in fvlogo.splash().pal:
            self.assertNotEqual((r >> 3) << 11 | (g >> 2) << 5 | b >> 3, fvlogo.TRANSPARENT)


if __name__ == "__main__":
    unittest.main()
