# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""tools/fvupdater.py --img: the IMAGE DATA segment (the power-on splash, docs/BOOTLOGO.md section 7).

Two halves. `ImgDiff` holds img_diff - the guard that decides whether a new bank may go into an updater at all -
to a synthetic bank built the way tests/test_fvlogo.py builds one (the real segment is Kenwood's and is never
committed), so it always runs. `ImgUpdater` builds real updaters from Kenwood's V1.11 updater when one is on this
machine and decodes them again, independently of the tool, segment by segment and token by token.
"""
import os
import shutil
import struct
import sys
import tempfile
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import fvlogo  # noqa: E402
import fvupdater as U  # noqa: E402
from test_fvlogo import bank, png  # noqa: E402
from test_fvupdater import SAME, decode, fc_lines, leftover_tmp, read, run_tool, sha, write  # noqa: E402

TH = os.environ.get("TH_D74", "../TH-D74")  # the Kenwood updater: user-supplied
STOCK = SAME if os.path.exists(SAME) else os.path.join(TH, "firmware", "updater_v111", "TH-D74_V111_e.exe")
FW_SA, IMG_SA, DSP_SA, CHK_SA, BANNER_SA = 0x60200000, 0x60600000, 0x60E00000, 0x60200062, 0x60200040
SPLASH = fvlogo.SPLASH


def splice(seg, idx, pic):
    b = fvlogo.Bank(seg)
    b.put(idx, pic)
    return bytes(b.data)


class ImgDiff(unittest.TestCase):
    """The guard on its own: a sound bank, the stock length, and a diff no wider than picture 592's slot."""

    @classmethod
    def setUpClass(cls):
        pics = [png(4, 4, 4, i % 7) for i in range(SPLASH)] + [png(240, 180, 16, 2), png(4, 4, 4, 1)]
        cls.stock = bank(pics)
        cls.off, cls.end = fvlogo.Bank(cls.stock).slot(SPLASH)

    def refused(self, new, what):
        with self.assertRaises(SystemExit) as e:
            U.img_diff(self.stock, new)
        self.assertIn("REFUSED", str(e.exception))
        self.assertIn(what, str(e.exception))

    def test_new_splash_accepted(self):
        new = splice(self.stock, SPLASH, png(240, 180, 3, 9))
        off, end, n = U.img_diff(self.stock, new)
        self.assertEqual((off, end), (self.off, self.end))
        self.assertGreater(n, 0)

    def test_identity_accepted(self):
        self.assertEqual(U.img_diff(self.stock, self.stock), (self.off, self.end, 0))

    def test_slot_filled_to_the_last_byte_accepted(self):
        """A PNG that fills the slot to within the 4-byte alignment is legal; the budget is the slot."""
        pic = png(240, 180, 3, 9)
        room = (self.end - self.off) - len(pic) - 12          # one ancillary chunk's header and CRC
        room -= room % 4
        body = b"x" * room
        chunk = struct.pack(">I", len(body)) + b"tEXt" + body + struct.pack(">I", zlib.crc32(b"tEXt" + body))
        big = pic[:-12] + chunk + pic[-12:]                   # before IEND
        self.assertLessEqual(self.end - self.off - len(big), 3)
        U.img_diff(self.stock, splice(self.stock, SPLASH, big))

    def test_change_in_another_picture_refused(self):
        self.refused(splice(self.stock, SPLASH + 1, png(4, 4, 4, 2)), "outside picture 592")

    def test_change_in_picture_0_refused(self):
        self.refused(splice(self.stock, 0, png(4, 4, 4, 6)), "outside picture 592")

    def test_table_word_refused(self):
        new = bytearray(self.stock)
        struct.pack_into("<I", new, fvlogo.HDR + 4, 2)        # the 'unknown, preserved' word
        self.refused(bytes(new), "differ")

    def test_erased_tail_refused(self):
        new = bytearray(self.stock)
        new[-1] = 0
        self.refused(bytes(new), "not erased")

    def test_wrong_size_refused(self):
        self.refused(self.stock[:-4], "bytes")
        self.refused(self.stock + b"\xff" * 4, "bytes")

    def test_broken_png_refused(self):
        new = bytearray(splice(self.stock, SPLASH, png(240, 180, 3, 9)))
        new[self.off + 40] ^= 0xFF                             # inside IDAT: its CRC no longer matches
        self.refused(bytes(new), "not a valid bank")

    def test_slot_padding_refused(self):
        pic = png(240, 180, 3, 9)
        new = bytearray(splice(self.stock, SPLASH, pic))
        new[self.end - 1] = 0
        self.refused(bytes(new), "not a valid bank")

    def test_wrong_dimensions_refused(self):
        self.refused(splice(self.stock, SPLASH, png(200, 180, 3, 9)), "200x180")

    def test_not_8_bit_refused(self):
        pic = bytearray(png(240, 180, 3, 9))
        pic[24] = 4                                            # IHDR bit depth; the CRC is now wrong as well
        new = bytearray(self.stock)
        new[self.off:self.off + len(pic)] = pic
        self.refused(bytes(new), "not a valid bank")

    def test_not_a_bank_refused(self):
        self.refused(b"\xff" * fvlogo.SEG_LEN, "")


@unittest.skipUnless(os.path.exists(STOCK), f"needs Kenwood's V1.11 updater ({STOCK})")
class ImgUpdater(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.stock_sha = sha(STOCK)
        cls.t0, cls.segs0 = decode(STOCK)
        cls.img0 = bytes(U.image(cls.t0, cls.segs0[IMG_SA]))
        cls.off, cls.end = fvlogo.Bank(cls.img0).slot(SPLASH)
        cls.new = splice(cls.img0, SPLASH, png(240, 180, 16, 3))
        cls.new_path = os.path.join(cls.tmp, "seg1.new.bin")
        write(cls.new_path, cls.new)

    def tearDown(self):
        self.assertEqual(sha(STOCK), self.stock_sha, "the stock updater changed")

    def assertRefused(self, args, out, what):
        write(out, b"stale")
        r = run_tool(*args)
        msg = r.stdout + r.stderr
        self.assertNotEqual(r.returncode, 0, msg)
        self.assertIn("REFUSED", msg)
        self.assertIn(what, msg)
        self.assertNotIn("Traceback", r.stderr)
        self.assertFalse(os.path.exists(out))
        self.assertEqual(leftover_tmp(out), [])

    def test_stock_image_is_a_bank_of_the_documented_size(self):
        self.assertEqual(len(self.img0), fvlogo.SEG_LEN)
        self.assertEqual(int(self.segs0[IMG_SA]["hdr"]["CL"], 16), fvlogo.SEG_LEN)
        self.assertEqual(fvlogo.problems(fvlogo.Bank(self.img0)), [])
        self.assertEqual((self.off, self.end), (0x3AAFC, 0x426FC))

    def test_splash_updater(self):
        out = os.path.join(self.tmp, "splash.exe")
        r = run_tool("--img", self.new_path, STOCK, "stock", out)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("IMAGE DATA: picture 592", r.stdout)
        self.assertEqual(leftover_tmp(out), [])
        t, segs = decode(out)

        # every segment: the changed one is the input, the rest are stock
        self.assertEqual(set(segs), set(self.segs0))
        self.assertEqual(bytes(U.image(t, segs[IMG_SA])), self.new)
        for sa in (FW_SA, DSP_SA, 0x61000000, 0x61500000, BANNER_SA):
            self.assertEqual(U.image(t, segs[sa]), U.image(self.t0, self.segs0[sa]), hex(sa))
            self.assertEqual(segs[sa]["hdr"], self.segs0[sa]["hdr"], hex(sa))

        # the check words, from the formula and nothing else
        ca = U.sum16(self.new, fvlogo.SEG_LEN)
        self.assertEqual(ca, fvlogo.sum16(self.new))
        self.assertEqual(int(segs[IMG_SA]["hdr"]["CA"], 16), ca)
        self.assertEqual(int(segs[IMG_SA]["hdr"]["CB"], 16), ca)
        fc = (int(segs[FW_SA]["hdr"]["CB"], 16) + ca + int(segs[DSP_SA]["hdr"]["CA"], 16)) & 0xFFFF
        self.assertEqual(fc_lines(t), [f"#FC=0x{fc:04X}".encode()])
        self.assertEqual(bytes(U.image(t, segs[CHK_SA])[:2]), struct.pack("<H", fc))
        chk = U.sum16(struct.pack("<H", fc), 0x10000)
        self.assertEqual(int(segs[CHK_SA]["hdr"]["CA"], 16), chk)

        # token by token: only IMAGE DATA records inside the slot, IMAGE CA / CB, #FC and the check bytes
        img0, chk0 = self.segs0[IMG_SA], self.segs0[CHK_SA]
        block, inside = 0, set()
        for i in img0["data"]:
            p = self.t0[i][2]
            n, a, typ = p[0], p[1] << 8 | p[2], p[3]
            if typ == 4:
                block = p[4] << 8 | p[5]
            elif typ == 0 and block * 0x10000 + a < self.end and self.off < block * 0x10000 + a + n:  # overlaps
                inside.add(i)
        allowed = inside | {img0["hidx"]["CA"], img0["hidx"]["CB"], chk0["hidx"]["CA"], chk0["hidx"]["CB"]}
        allowed |= {i for i in chk0["data"] if self.t0[i][2][3] == 0}
        allowed |= {i for i, (_, _, p) in enumerate(self.t0) if p.startswith(b"#FC=")}
        self.assertEqual([x[0] for x in t], [x[0] for x in self.t0])
        changed = {i for i, (x, y) in enumerate(zip(self.t0, t)) if x[1] != y[1]}
        self.assertTrue(changed <= allowed, sorted(changed - allowed)[:5])
        self.assertTrue(changed & inside)
        exe0, exe = read(STOCK), read(out)
        r0, rn = U.resource(exe0)
        self.assertEqual(len(exe), len(exe0))
        self.assertEqual(exe[:r0], exe0[:r0])
        self.assertEqual(exe[r0 + rn:], exe0[r0 + rn:])

    def test_stock_image_reproduces_stock_updater(self):
        """--img with Kenwood's own bank is the way back: the result is Kenwood's updater, byte for byte."""
        p = os.path.join(self.tmp, "seg1.stock.bin")
        write(p, self.img0)
        out = os.path.join(self.tmp, "same.exe")
        r = run_tool("--img", p, STOCK, "stock", out)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(read(out), read(STOCK))

    def test_change_outside_slot_refused(self):
        """A sound bank in which picture 593 (the satellite) is also replaced: one picture too wide."""
        new = splice(self.new, SPLASH + 1, png(240, 180, 4, 1))
        self.assertEqual(fvlogo.problems(fvlogo.Bank(new)), [])
        p = os.path.join(self.tmp, "seg1.outside.bin")
        write(p, new)
        out = os.path.join(self.tmp, "outside.exe")
        self.assertRefused(["--img", p, STOCK, "stock", out], out, "outside picture 592")

    def test_fast_refusals(self):
        out = os.path.join(self.tmp, "fast.exe")
        p = os.path.join(self.tmp, "seg1.short.bin")
        write(p, self.new[:-2])
        self.assertRefused(["--img", p, STOCK, "stock", out], out, "exactly")
        bad = bytearray(self.new)
        bad[self.off + 40] ^= 0xFF
        write(p, bytes(bad))
        self.assertRefused(["--img", p, STOCK, "stock", out], out, "not a valid bank")
        bad = bytearray(self.new)
        bad[self.end] ^= 0x01                                  # the first byte of picture 593: no PNG there now
        write(p, bytes(bad))
        self.assertRefused(["--img", p, STOCK, "stock", out], out, "no PNG signature")
        missing = os.path.join(self.tmp, "nope.bin")
        self.assertRefused(["--img", missing, STOCK, "stock", out], out, "cannot read")
        self.assertRefused(["--img", "", STOCK, "stock", out], out, "empty img")

    def test_out_is_img_refused(self):
        p = os.path.join(self.tmp, "seg1.out.bin")
        write(p, self.new)
        before = sha(p)
        r = run_tool("--img", p, STOCK, "stock", p)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("REFUSED", r.stdout + r.stderr)
        self.assertEqual(sha(p), before)


if __name__ == "__main__":
    unittest.main()
