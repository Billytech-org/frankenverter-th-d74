"""tests/test_fvstore.py - tools/fvstore.py against tests/fakeradio.py (FK G / FK P compare-and-swap semantics).

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import fakeradio  # noqa: E402
import fvstore  # noqa: E402
import fvchan  # noqa: E402

CHIRP = ("Location,Name,Frequency,Duplex,Offset,Tone,rToneFreq,cToneFreq,DtcsCode,DtcsPolarity,RxDtcsCode,CrossMode,"
         "Mode,TStep,Skip,Power,Comment,URCALL,RPT1CALL,RPT2CALL,DVCODE\n"
         "2,RPT FM,146.940000,-,0.600000,Tone,100.0,88.5,023,NN,023,Tone->Tone,FM,5.00,,50W,,,,,\n"
         "3,DSTAR,145.380000,-,0.600000,,88.5,88.5,023,NN,023,Tone->Tone,DV,5.00,,50W,,CQCQCQ,N0RPTX B,N0RPTX G,\n")
FRANK = ("Group,Name,Sub Name,Route,Frequency,Shift,Offset,Destination\n"
         "BM,DMR Rptr,BM,DMR1C1,442.075,+,5,TG3101\nFusion,YSF Rptr,Fusion,YSF0,145.21,-,0.6,ALL\n")


def radio(port):
    return fvstore.open_radio(port)


class T(unittest.TestCase):
    def setUp(self):
        self.p = fakeradio.FakePort("probe")
        for n in range(0, 20):                    # empty channels the way the real radio reads them
            o = fvchan.flag_offset(n)
            self.p.store[o:o + 4] = b"\xff\xff\xff\xff"
            o = fvchan.record_offset(n)
            self.p.store[o:o + 40] = b"\xff" * 4 + fvchan.BLANK_RECORD[4:]
        self.orig = bytes(self.p.store)

    def make(self, groups_from=None):
        cur, _ = fvstore.dump(radio(self.p), fvstore.channel_dump_ranges(0, 19, True), log=lambda *a: None)[0], None
        new, ch, gs, rep = fvstore.edit(cur, CHIRP, FRANK, first=0, group=1, frank_first=10, frank_group=4,
                                        frank_group_name="Frank Rptrs", groups_from=groups_from)
        return cur, new, ch, gs, rep

    def test_roundtrip(self):
        cur, new, ch, gs, _ = self.make()
        self.assertEqual(ch, [2, 3, 10, 11])
        rngs = fvstore.channel_dump_ranges(0, 19, True)
        pl = fvstore.make_plan(cur, rngs, new, range(0, 20), [1, 4])
        pl["channels"] = [0, 19]
        j = tempfile.mktemp()
        dry = fvstore.apply(self.p, pl, j, go=False, log=lambda *a: None)
        self.assertEqual(self.p.puts, 0)
        self.assertEqual(dry["todo"], len(pl["writes"]))
        res = fvstore.apply(self.p, pl, j, go=True, log=lambda *a: None)
        self.assertTrue(res["ok"])
        want = bytearray(self.orig)
        for o, a, b in pl["writes"]:
            want[o] = b
        self.assertEqual(bytes(self.p.store), bytes(want))
        d74 = bytes(fakeradio.D74_HEADER) + bytes(self.p.store)
        c = fvchan.read_channel(d74, 10)
        self.assertEqual((c["ur"], c["rpt1"], c["rpt2"], c["group"], c["name"]),
                         ("TG3101", "DMR1C1", "FRANK  G", 4, "DMR Rptr"))
        self.assertEqual(c["tx_hz"], 447_075_000)
        c = fvchan.read_channel(d74, 2)
        self.assertEqual((c["tx_hz"], c["tone_flags"], c["tone"], c["group"]), (146_340_000, 0x80, 100.0, 1))
        c = fvchan.read_channel(d74, 3)
        self.assertEqual((c["mode_byte"], c["rpt1"], c["rpt2"]), (0x18, "N0RPTX B", "N0RPTX G"))
        self.assertEqual(fvchan.read_group_name(d74, 4), "Frank Rptrs")
        # flag byte 0 of each channel is its last write
        offs = [o for o, _, _ in pl["writes"]]
        for n in ch:
            f0 = fvchan.flag_offset(n)
            mine = [o for o in offs if any(a <= o < a + ln for a, ln in fvstore.chan_ranges(n))]
            self.assertEqual(mine[-1], f0)
        # a rerun sends nothing; revert restores the original exactly
        n = self.p.puts
        fvstore.apply(self.p, pl, j, go=True, log=lambda *a: None)
        self.assertEqual(self.p.puts, n)
        res = fvstore.apply(self.p, pl, j, go=True, log=lambda *a: None, revert=True)
        self.assertTrue(res["ok"])
        self.assertEqual(bytes(self.p.store), self.orig)

    def test_whitelist(self):
        cur, new, *_ = self.make()
        rngs = fvstore.channel_dump_ranges(0, 19, True)
        with self.assertRaises(fvstore.Refused):
            fvstore.make_plan(cur, rngs, new, range(0, 5), [1, 4])        # 10, 11 not allowed
        with self.assertRaises(fvstore.Refused):
            fvstore.make_plan(cur, rngs, new, range(0, 20), [1])          # group 4's name not allowed
        bad = bytearray(new)
        bad[0xFF0] ^= 1                                                   # the Frank block
        with self.assertRaises(fvstore.Refused):
            fvstore.make_plan(cur, rngs, bad, range(0, 20), [1, 4])
        with self.assertRaises(ValueError):
            fvstore.allowed_offsets([], [30])                             # Weather

    def test_unread_refused(self):
        cur, new, *_ = self.make()
        with self.assertRaises(fvstore.Refused):
            fvstore.make_plan(cur, [(0x2000, 0x2100)], new, range(0, 20), [1, 4])

    def test_guard_blocks_other_writes(self):
        r = fvstore.open_radio(self.p, {0x4000})
        with self.assertRaises(fvstore.Refused):
            r.s.write(b"FK P0FF0FF00\r")
        with self.assertRaises(fvstore.Refused):
            r.s.write(b"ME 001,0\r")
        self.assertEqual(self.p.puts, 0)

    def plan(self):
        cur, new, *_ = self.make()
        pl = fvstore.make_plan(cur, fvstore.channel_dump_ranges(0, 19, True), new, range(0, 20), [1, 4])
        pl["channels"] = [0, 19]
        return pl

    def test_stop_on_E_and_resume(self):
        pl = self.plan()
        bad = pl["writes"][30][0]
        self.p.fail_offsets = {bad}
        j = tempfile.mktemp()
        with self.assertRaises(fvstore.Refused):
            fvstore.apply(self.p, pl, j, go=True, log=lambda *a: None)
        self.assertEqual(self.p.puts, 31)
        self.assertEqual(len(open(j).read().splitlines()), 31)
        self.p.fail_offsets = set()
        res = fvstore.apply(self.p, pl, j, go=True, log=lambda *a: None)
        self.assertTrue(res["ok"])
        self.assertEqual(res["sent"], len(pl["writes"]) - 30)

    def test_other_writer_stops_before_write(self):
        pl = self.plan()
        o = pl["writes"][5][0]
        self.p.store[o] ^= 0x5A
        with self.assertRaises(fvstore.Refused):
            fvstore.apply(self.p, pl, tempfile.mktemp(), go=True, log=lambda *a: None)
        self.assertEqual(self.p.puts, 0)

    def test_lost_reply_resolved(self):
        pl = self.plan()
        self.p.drop = 7
        res = fvstore.apply(self.p, pl, tempfile.mktemp(), go=True, log=lambda *a: None)
        self.assertTrue(res["ok"])

    def test_groups_from_image(self):
        img = bytearray(fakeradio.D74_HEADER) + bytearray(self.orig)
        st = memoryview(img)[fvchan.HEADER_LEN:]
        st[fvchan.group_name_offset(7):fvchan.group_name_offset(7) + 16] = b"Huntsville".ljust(16, b"\0")
        st[fvchan.flag_offset(2):fvchan.flag_offset(2) + 4] = bytes([5, 0, 7, 0xFF])
        st[fvchan.record_offset(2):fvchan.record_offset(2) + 4] = (146_940_000).to_bytes(4, "little")
        cur, _ = fvstore.dump(radio(self.p), fvstore.channel_dump_ranges(0, 19, True), log=lambda *a: None)[0], 0
        new, ch, gs, rep = fvstore.edit(cur, CHIRP, None, groups_from=bytes(img))
        d74 = bytes(fakeradio.D74_HEADER) + bytes(new)
        self.assertEqual(fvchan.read_channel(d74, 2)["group"], 7)
        self.assertEqual(fvchan.read_group_name(d74, 7), "Huntsville")
        self.assertIn(7, gs)

    def test_from_image_clone_size(self):
        """A CHIRP clone image is store + 0x100 header and LONGER (0x7A400): group names at image 0x14900 + 16g."""
        img = bytearray(fakeradio.D74_HEADER) + bytearray(self.orig) + bytearray(0x7A400 - 0x50100)
        st = memoryview(img)[fvchan.HEADER_LEN:fvchan.HEADER_LEN + fvchan.STORE_LEN]
        img[0x14900 + 16 * 3:0x14900 + 16 * 4] = b"EMA".ljust(16, b"\0")
        img[0x14800:0x14810] = b"Call VHF (FM)".ljust(16, b"\0")                     # another table (store 0x14700)
        st[fvchan.flag_offset(5):fvchan.flag_offset(5) + 4] = bytes([5, 0, 3, 0xFF])
        st[fvchan.record_offset(5):fvchan.record_offset(5) + 40] = bytes(range(40))
        st[fvchan.name_offset(5):fvchan.name_offset(5) + 16] = b"IMG CH5".ljust(16, b"\0")
        names, grp, _ = fvstore.image_groups(bytes(img))
        self.assertEqual((names[3], {n: g for n, g in grp.items() if n < 20}), ("EMA", {5: 3}))
        cur = bytes(self.p.store)
        new, ch, gs, rep = fvstore.edit(cur, None, FRANK, frank_first=10, frank_group=15,
                                        frank_group_name="DMR-YSF Rptrs", from_image=bytes(img), image_channels=(0, 9))
        self.assertEqual(ch, [5, 10, 11])
        self.assertEqual(gs, [3, 15])
        for a, ln in fvstore.chan_ranges(5):
            self.assertEqual(new[a:a + ln], bytes(st[a:a + ln]))
        for n in range(0, 10):                       # empty image channels keep the radio's bytes
            if n != 5:
                for a, ln in fvstore.chan_ranges(n):
                    self.assertEqual(new[a:a + ln], cur[a:a + ln])
        d74 = bytes(fakeradio.D74_HEADER) + bytes(new)
        self.assertEqual(fvchan.read_group_name(d74, 15), "DMR-YSF Rptrs")
        fvstore.make_plan(cur, [(0, fvchan.STORE_LEN)], new, range(0, 12), gs)

    def test_cli_files(self):
        d = tempfile.mkdtemp()
        cur = os.path.join(d, "cur.bin")
        st, _, _ = fvstore.dump(radio(self.p), fvstore.channel_dump_ranges(0, 19, True), log=lambda *a: None)
        fvstore.save(cur, st, fvstore.channel_dump_ranges(0, 19, True))
        open(os.path.join(d, "f.csv"), "w").write(FRANK)
        self.assertEqual(fvstore.main(["edit", cur, os.path.join(d, "new.bin"), "--frank", os.path.join(d, "f.csv"),
                                       "--frank-first", "12", "--frank-group", "4"]), 0)
        self.assertEqual(fvstore.main(["plan", cur, os.path.join(d, "new.bin"), os.path.join(d, "p.json"),
                                       "--allow-channels", "12-13", "--allow-groups", "4"]), 0)
        self.assertEqual(fvstore.main(["plan", cur, os.path.join(d, "new.bin"), os.path.join(d, "q.json"),
                                       "--allow-channels", "12-12"]), 2)
        self.assertTrue(json.load(open(os.path.join(d, "p.json")))["writes"])


if __name__ == "__main__":
    unittest.main()
