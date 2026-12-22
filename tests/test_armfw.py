# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import armfw  # noqa: E402

FLASH = os.path.join(os.environ.get("TH_D74", "../TH-D74"), "emu/build/flash.k.bin")  # stock firmware: user-supplied


class Synthetic(unittest.TestCase):
    def test_sum16(self):
        self.assertEqual(armfw.sum16(b"\x01\x00\x02\x00"), 3)
        self.assertEqual(armfw.sum16(b"\xff\xff\x02\x00"), 1)
        self.assertEqual(armfw.sum16(b"\x01"), 0xFF01)          # odd length: padded with 0xFF

    def test_segment_masks_banner_and_check(self):
        flash = bytearray(b"\x11" * (armfw.FW_FLASH + armfw.FW_LEN))
        seg = armfw.segment_from_flash(flash)
        self.assertEqual(len(seg), armfw.FW_LEN)
        self.assertEqual(bytes(seg[0x40:0x60]), b"\xff" * 32)
        self.assertEqual(bytes(seg[0x62:0x64]), b"\xff\xff")
        self.assertEqual((seg[0x3F], seg[0x60], seg[0x61], seg[0x64]), (0x11, 0x11, 0x11, 0x11))

    def test_sums_banner_only_in_cb(self):
        seg = bytearray(i & 0xFF for i in range(armfw.FW_LEN))
        banner = bytes(range(0x80, 0xA0))
        ca, cb = armfw.sums(seg, banner)
        self.assertEqual(ca, armfw.sum16(seg))
        self.assertEqual(cb, (ca - armfw.sum16(seg[0x40:0x60]) + armfw.sum16(banner)) & 0xFFFF)

    def test_ddr_to_seg(self):
        self.assertEqual(armfw.ddr_to_seg(0xC016DE24), 0x16DE24)
        self.assertEqual(armfw.ddr_to_seg(0xC027FFFC, 4), 0x27FFFC)
        with self.assertRaises(ValueError):
            armfw.ddr_to_seg(0xC027FFFE, 4)
        with self.assertRaises(ValueError):
            armfw.ddr_to_seg(0xBFFFFFFF)
        self.assertEqual(armfw.ddr_to_seg(0xC0000000), 0)
        with self.assertRaises(ValueError):
            armfw.ddr_to_seg(0xC0280000)
        with self.assertRaises(ValueError):
            armfw.ddr_to_seg(0xC0000000, 0)

    def test_free_runs(self):
        seg = b"\x01" * 10 + b"\xff" * 20 + b"\x02" + b"\x00" * 5 + b"\x00" * 9 + b"\x03" + b"\xff" * 7
        self.assertEqual(armfw.free_runs(seg, 8), [(10, 20, 0xFF), (31, 14, 0x00)])

    def test_free_runs_rejects_zero_min(self):
        with self.assertRaises(ValueError):
            armfw.free_runs(b"\xff" * 4, 0)


@unittest.skipUnless(os.path.exists(FLASH), "needs the local V1.11 flash image")
class StockV111(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(FLASH, "rb") as f:
            cls.flash = f.read()

    def test_sums(self):
        seg = armfw.segment_from_flash(self.flash)
        self.assertEqual(armfw.sums(seg, armfw.banner_from_flash(self.flash)), (0x244B, 0x6BF3))

    def test_tail_is_free(self):
        seg = armfw.segment_from_flash(self.flash)
        runs = armfw.free_runs(seg, 0x10000)
        self.assertIn((0x16DE24, 0x280000 - 0x16DE24, 0xFF), runs)


if __name__ == "__main__":
    unittest.main()
