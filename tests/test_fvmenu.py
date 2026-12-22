"""tools/fvmenu.py against a radio that behaves the way arm/patch/fv_cat.c does.

The store path is written twice - `FK G` / `FK P` in fv_cat.c build the replies, fvmenu.py takes them apart - so
this holds the two together the way tests/test_fvlog.py does for the contact log. The fake radio below is the C
code's contract restated: 32 bytes per read, one byte per write, and the write refused unless the caller states
the byte that is there now.

The compare-and-swap is the whole safety argument for letting a host write 327,680 settings bytes, so most of
what is checked here is that a wrong claim changes nothing.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import fvmenu  # noqa: E402


class FakeRadio:
    """fv_cat.c's two store commands, in Python. Deliberately strict about widths."""

    def __init__(self, store=None, writes_fail=False):
        self.store = bytearray(store if store is not None else bytes(fvmenu.SET_LEN))
        self.writes_fail = writes_fail
        self.asked = []

    def drain(self, quiet=0.25):
        pass

    def ask(self, cmd, want=None, tries=3):
        """fkcat.Radio.ask's contract too: a reply that does not start with `want` (default: the whole command) is
        skipped, and ask() returns "". Leaving that out is how a filter that threw away every FK P reply passed
        here for five days (found in the emulator 2026-12-21)."""
        ans = self._answer(cmd)
        return ans if ans == "?" or ans.startswith(want or cmd) else ""

    def _answer(self, cmd):
        self.asked.append(cmd)
        m = re.fullmatch(r"FK G([0-9A-F]{5})", cmd)
        if m:
            off = int(m.group(1), 16)
            if off + fvmenu.READ > fvmenu.SET_LEN:
                return "?"
            return "FK G%05X%s" % (off, self.store[off:off + fvmenu.READ].hex().upper())
        m = re.fullmatch(r"FK P([0-9A-F]{5})([0-9A-F]{2})([0-9A-F]{2})", cmd)
        if m:
            off, want_b, val = (int(g, 16) for g in m.groups())
            if off >= fvmenu.SET_LEN:
                return "?"
            cur = self.store[off]
            if cur != want_b:
                return "FK P%05X%02XC00" % (off, cur)
            if not self.writes_fail:
                self.store[off] = val
            cur = self.store[off]
            return "FK P%05X%02X%s00" % (off, cur, "0" if cur == val else "E")
        return "?"


class TestRead(unittest.TestCase):
    def setUp(self):
        self.s = bytearray(fvmenu.SET_LEN)
        for i in range(0x1000, 0x1100):
            self.s[i] = i & 0xFF
        self.r = FakeRadio(self.s)
        self.st = fvmenu.Store(self.r)

    def test_aligned_read(self):
        self.assertEqual(self.st.read(0x1000, 32), bytes(self.s[0x1000:0x1020]))
        self.assertEqual(self.r.asked, ["FK G01000"])

    def test_unaligned_single_byte(self):
        """Menu 170 is one byte at 0x01024: the tool must ask for the block that holds it and cut it out."""
        self.assertEqual(self.st.read(0x1024, 1), bytes([0x24]))
        self.assertEqual(self.r.asked, ["FK G01020"])

    def test_read_spanning_two_blocks(self):
        self.assertEqual(self.st.read(0x101E, 8), bytes(self.s[0x101E:0x1026]))
        self.assertEqual(self.r.asked, ["FK G01000", "FK G01020"])

    def test_read_at_the_very_end_clamps(self):
        """The radio refuses a read whose last byte is past the store, so the tool asks lower and trims."""
        self.r.store[fvmenu.SET_LEN - 1] = 0x5A      # the radio's copy; FakeRadio copies what it is given
        got = self.st.read(fvmenu.SET_LEN - 1, 1)
        self.assertEqual(got, bytes([0x5A]))
        self.assertTrue(all(a != "FK G4FFFF" for a in self.r.asked), self.r.asked)

    def test_a_short_or_wrong_reply_is_an_error(self):
        class Bad(FakeRadio):
            def ask(self, cmd, want=None, tries=3):
                return "FK G00000DEAD"
        with self.assertRaises(RuntimeError):
            fvmenu.Store(Bad()).read(0, 1)

    def test_reply_for_another_offset_is_an_error(self):
        class Wrong(FakeRadio):
            def ask(self, cmd, want=None, tries=3):
                return "FK G00020" + "00" * fvmenu.READ
        with self.assertRaises(RuntimeError):
            fvmenu.Store(Wrong()).read(0, 1)


class TestWrite(unittest.TestCase):
    def setUp(self):
        self.s = bytearray(fvmenu.SET_LEN)
        self.s[0x1024] = 0x04
        self.r = FakeRadio(self.s)
        self.st = fvmenu.Store(self.r)

    def test_write_sends_the_byte_it_read(self):
        self.assertEqual(self.st.write(0x1024, 0x00), "0")
        self.assertEqual(self.r.store[0x1024], 0x00)
        self.assertEqual(self.r.asked, ["FK G01020", "FK P010240400"])

    def test_writing_the_value_already_there_sends_nothing(self):
        self.assertEqual(self.st.write(0x1024, 0x04), "=")
        self.assertEqual([a for a in self.r.asked if a.startswith("FK P")], [])

    def test_a_byte_that_moved_under_us_is_refused_and_changes_nothing(self):
        class Moving(FakeRadio):
            def ask(self, cmd, want=None, tries=3):
                ans = FakeRadio.ask(self, cmd, want, tries)
                if cmd.startswith("FK G"):
                    self.store[0x1024] = 0x09          # somebody turned the knob between read and write
                return ans
        r = Moving(self.s)
        self.assertEqual(fvmenu.Store(r).write(0x1024, 0x00), "C")
        self.assertEqual(r.store[0x1024], 0x09)

    def test_a_store_that_does_not_take_it_reports_E(self):
        r = FakeRadio(self.s, writes_fail=True)
        self.assertEqual(fvmenu.Store(r).write(0x1024, 0x00), "E")
        self.assertEqual(r.store[0x1024], 0x04)

    def test_set_stops_at_the_first_failure(self):
        r = FakeRadio(self.s, writes_fail=True)
        a = type("A", (), {"offset": 0x1024, "bytes": ["00", "11", "22"]})()
        import io as _io
        from contextlib import redirect_stdout
        with redirect_stdout(_io.StringIO()):
            self.assertEqual(fvmenu.cmd_set(fvmenu.Store(r), a), 1)
        self.assertEqual(len([x for x in r.asked if x.startswith("FK P")]), 1)


class TestStoreMap(unittest.TestCase):
    """The wizard's named fields and write ordering (docs/WIZARD.md, "Store map for the wizard (W1)")."""

    def setUp(self):
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import frankcfg
        self.fc = frankcfg

    def test_a_write_that_landed_is_status_0_not_R(self):
        """The reply quotes the byte as it now is, not the claim, so it cannot start with the command."""
        s = bytearray(fvmenu.SET_LEN)
        r = FakeRadio(s)
        self.assertEqual(fvmenu.Store(r).write(0x2B0, 0x02), "0")
        self.assertEqual(len([a for a in r.asked if a.startswith("FK P")]), 1)

    def test_offsets_match_frankcfg_and_fv_pick(self):
        h = open(os.path.join(ROOT, "src", "fv_pick.h")).read()
        self.assertEqual(fvmenu.FRANK_V1, self.fc.OFF)
        self.assertEqual(fvmenu.FRANK_EXT, self.fc.EXT_OFF)
        for name, macro in (("cc", "FVP_E_CC"), ("dmr_tg", "FVP_E_DMR_TG"), ("p25_id", "FVP_E_P25_ID"),
                            ("nac", "FVP_E_NAC"), ("p25_tg", "FVP_E_P25_TG"), ("nxdn_id", "FVP_E_NXDN_ID"),
                            ("ran", "FVP_E_RAN"), ("nxdn_tg", "FVP_E_NXDN_TG"), ("dgid", "FVP_E_DGID"),
                            ("can", "FVP_E_CAN"), ("m17_dest", "FVP_E_M17_DST"), ("ext_check", "FVP_E_CHECK")):
            m = re.search(r"#define %s\s+(\d+)" % macro, h)
            self.assertIsNotNone(m, macro)
            self.assertEqual(fvmenu.FIELDS[name][0] - fvmenu.FRANK_EXT, int(m.group(1)), name)
        self.assertIn("#define FVP_V1_TRIM     %d" % (fvmenu.FIELDS["tx_trim"][0] - fvmenu.FRANK_V1), h)

    def test_fields_decode_a_frankcfg_block(self):
        v1 = self.fc.build(True, True, 1, 0, 3112345, tx_trim=-450)
        f = dict(cc=3, dmr_tg=(91, True), p25_id=0, nac=0xF7E, p25_tg=10200, nxdn_id=1234, ran=7, nxdn_tg=65000,
                 dgid=12, can=3, m17_dest="N0CALL")
        e = self.fc.build_ext(f)
        blk = e + v1
        self.assertEqual(fvmenu.field(blk, "dmr_id", fvmenu.FRANK_EXT), 3112345)
        self.assertEqual(fvmenu.field(blk, "slot", fvmenu.FRANK_EXT), 1)
        self.assertEqual(fvmenu.field(blk, "tx_trim", fvmenu.FRANK_EXT), -450)
        self.assertEqual(fvmenu.field(blk, "nxdn_id", fvmenu.FRANK_EXT), 1234)
        self.assertEqual(fvmenu.field(blk, "nxdn_tg", fvmenu.FRANK_EXT), 65000)
        self.assertEqual(fvmenu.field(blk, "dgid", fvmenu.FRANK_EXT), 12)
        self.assertEqual(fvmenu.field(blk, "nac", fvmenu.FRANK_EXT), "7E0F")
        self.assertEqual(fvmenu.field(blk, "m17_dest", fvmenu.FRANK_EXT), "N0CALL  ")

    # ---- Menu 610
    def test_mycall_entry_is_nul_padded_like_the_editor(self):
        """Emulator, 2026-12-21: N0QZ / t7 typed in entry 2 stored as 4B 41 31 42 00 00 00 00 74 37 00 00."""
        self.assertEqual(fvmenu.mycall_entry("N0QZ", "t7"), bytes.fromhex("4E30515A000000007437 0000".replace(" ", "")))
        self.assertEqual(fvmenu.mycall_entry("n0call"), b"N0CALL\0\0\0\0\0\0")
        for bad in ("", "TOOLONGCALL", "N0CALL!"):
            with self.assertRaises(ValueError):
                fvmenu.mycall_entry(bad)
        with self.assertRaises(ValueError):
            fvmenu.mycall_entry("N0CALL", "TOOLONG")

    def test_plan_mycall_selects_last(self):
        area = bytearray(1 + 72)
        area[1:7] = b"N0CALL"
        steps = fvmenu.plan_mycall(area, "W1AW", "D74", entry=2)
        self.assertEqual(steps[-1], (fvmenu.MYCALL_SEL, 2))
        self.assertTrue(all(fvmenu.MYCALL_OFF + 24 <= o < fvmenu.MYCALL_OFF + 36 for o, _ in steps[:-1]))
        for o, v in steps:
            area[o - fvmenu.MYCALL_SEL] = v
        self.assertEqual(fvmenu.mycall_decode(area), (2, [("N0CALL", ""), ("", ""), ("W1AW", "D74"),
                                                          ("", ""), ("", ""), ("", "")]))
        self.assertEqual(fvmenu.plan_mycall(area, "W1AW", "D74", entry=2), [])

    def test_mycall_over_the_fake_radio(self):
        s = bytearray(fvmenu.SET_LEN)
        s[fvmenu.MYCALL_OFF:fvmenu.MYCALL_OFF + 6] = b"N0CALL"
        st = fvmenu.Store(FakeRadio(s))
        a = type("A", (), {"call": "KM0ABC", "memo": "", "entry": 1})()
        import io
        from contextlib import redirect_stdout
        with redirect_stdout(io.StringIO()):
            self.assertEqual(fvmenu.cmd_mycall(st, a), 0)
        self.assertEqual(bytes(st.r.store[fvmenu.MYCALL_OFF:fvmenu.MYCALL_OFF + 12]), b"KM0ABC" + bytes(6))

    def test_fields_command_reads_both_areas(self):
        s = bytearray(fvmenu.SET_LEN)
        s[fvmenu.MYCALL_OFF:fvmenu.MYCALL_OFF + 6] = b"N0CALL"
        s[fvmenu.FRANK_V1:fvmenu.FRANK_V1 + 16] = self.fc.build(True, True, 1, 0, 3112345)
        s[fvmenu.FRANK_EXT:fvmenu.FRANK_EXT + 80] = self.fc.ext_defaults()
        import io
        from contextlib import redirect_stdout
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(fvmenu.cmd_fields(fvmenu.Store(FakeRadio(s)), None), 0)
        t = out.getvalue()
        self.assertIn("610 My Callsign 1 *  N0CALL", t)
        self.assertRegex(t, r"dmr_id +00FF8 +3112345")
        self.assertIn("# v1 block valid, extension valid", t)

    # ---- the checksummed Frank blocks
    @staticmethod
    def v1_state(b):
        """fvp_v1_state in src/fv_pick.h: 0 absent, 1 valid, 2 bad (transmit off)."""
        if b[0:2] != b"FV":
            return 0
        return 2 if (sum(b) & 0xFF or b[2] != 1) else 1

    def walk(self, cur, want, planner, base, valid):
        """Apply the plan one byte at a time; return the validity of every intermediate state."""
        b = bytearray(cur)
        seen = []
        for off, v in planner(bytes(cur), want):
            b[off - base] = v
            seen.append(valid(bytes(b)))
        self.assertEqual(bytes(b), want)
        return seen

    def test_v1_change_is_never_valid_half_way(self):
        cur = self.fc.build(True, True, 2, 0, 3112345)
        for rid in (3112346, 3112347, 1, 16777215):
            for slot in (1, 2):
                for trim in (0, 450, -1500):
                    want = self.fc.build(True, True, slot, 0, rid, tx_trim=trim)
                    seen = self.walk(cur, want, fvmenu.plan_v1, fvmenu.FRANK_V1, self.v1_state)
                    self.assertEqual(seen[-1], 1)
                    self.assertTrue(all(s == 2 for s in seen[:-1]), seen)   # transmit off throughout

    def test_v1_created_from_blank_reads_absent_until_whole(self):
        want = self.fc.build(True, True, 2, 0, 3112345)
        seen = self.walk(b"\xff" * 16, want, fvmenu.plan_v1, fvmenu.FRANK_V1, self.v1_state)
        self.assertEqual(seen[-1], 1)
        self.assertTrue(all(s == 0 for s in seen[:-1]), seen)
        self.assertEqual(fvmenu.plan_v1(b"\xff" * 16, want)[-1], (fvmenu.FRANK_V1, ord("F")))

    def test_ext_change_is_never_valid_half_way(self):
        base = dict(cc=1, dmr_tg=(0, True), p25_id=0, nac=0x293, p25_tg=0, nxdn_id=0, ran=1, nxdn_tg=0, dgid=0,
                    can=0, m17_dest="ALL")
        for cur in (self.fc.ext_defaults(), b"\xff" * 80):
            want = self.fc.build_ext(dict(base, nxdn_id=1234, dmr_tg=(91, True), dgid=12))
            seen = self.walk(cur, want, fvmenu.plan_ext, fvmenu.FRANK_EXT, self.fc.ext_ok)
            self.assertTrue(seen[-1])
            self.assertFalse(any(seen[:-1]), seen)
            self.assertEqual(fvmenu.plan_ext(cur, want)[-1], (fvmenu.FRANK_EXT, 1))

    def test_nothing_to_do_is_no_steps(self):
        v = self.fc.build(True, True, 2, 0, 1)
        self.assertEqual(fvmenu.plan_v1(v, v), [])


class TestDiff(unittest.TestCase):
    def test_runs_are_grouped_and_offset_by_base(self):
        import tempfile
        d = tempfile.mkdtemp()
        a, b = os.path.join(d, "a.bin"), os.path.join(d, "b.bin")
        x = bytearray(64)
        y = bytearray(64)
        y[4] = 1
        y[10], y[11], y[12] = 1, 2, 3
        open(a, "wb").write(bytes(x))
        open(b, "wb").write(bytes(y))
        import io
        from contextlib import redirect_stdout
        out = io.StringIO()
        with redirect_stdout(out):
            rc = fvmenu.cmd_diff(type("A", (), {"a": a, "b": b, "base": 0x1000})())
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertIn("01004", text)
        self.assertIn("0100A", text)
        self.assertIn("2 run(s), 4 byte(s)", text)

    def test_identical_dumps_say_so(self):
        import tempfile, io
        from contextlib import redirect_stdout
        d = tempfile.mkdtemp()
        a, b = os.path.join(d, "a.bin"), os.path.join(d, "b.bin")
        open(a, "wb").write(bytes(8))
        open(b, "wb").write(bytes(8))
        out = io.StringIO()
        with redirect_stdout(out):
            rc = fvmenu.cmd_diff(type("A", (), {"a": a, "b": b, "base": 0})())
        self.assertEqual(rc, 1)
        self.assertIn("nothing moved", out.getvalue())


class TestAgainstTheC(unittest.TestCase):
    """The constants and reply widths live in two files; this is the only thing holding them together."""

    def setUp(self):
        self.c = open(os.path.join(ROOT, "arm", "patch", "fv_cat.c")).read()

    def test_store_length_and_read_width_match(self):
        self.assertIn("#define FV_SET_LEN   0x%05Xu" % fvmenu.SET_LEN, self.c)
        self.assertIn("#define FV_SET_READ  %du" % fvmenu.READ, self.c)

    def test_the_command_lengths_match_the_widths_the_tool_sends(self):
        # "FK G" + 5 hex + CR, and "FK P" + 5 + 2 + 2 + CR
        self.assertEqual(len("FK G%05X" % 0) + 1, 10)
        self.assertEqual(len("FK P%05X%02X%02X" % (0, 0, 0)) + 1, 14)
        self.assertIn("len == 10 && cmd[3] == 'G'", self.c)
        self.assertIn("len == 14 && cmd[3] == 'P'", self.c)

    def test_the_write_reads_the_byte_back_rather_than_trusting_the_return(self):
        self.assertIn("cur = r[0];", self.c)
        self.assertIn("if (cur == (unsigned)val) { st = '0'", self.c)

    def test_the_bound_covers_the_whole_read(self):
        self.assertIn("(cmd[3] == 'G' ? FV_SET_READ : 1u) > FV_SET_LEN", self.c)

    def test_the_store_base_is_the_one_the_emulator_snapshots(self):
        pick = open(os.path.join(ROOT, "src", "fv_pick.h")).read()
        m = re.search(r"#define FVP_SET_RAM\s+(0x[0-9A-Fa-f]+)u", pick)
        self.assertIsNotNone(m)
        emu = open(os.path.join(ROOT, "tests", "emu", "b_cwpitch_store.py")).read()
        m2 = re.search(r"STORE, STORE_LEN = (0x[0-9A-Fa-f]+), (0x[0-9A-Fa-f]+)", emu)
        self.assertIsNotNone(m2)
        self.assertEqual(int(m.group(1), 16), int(m2.group(1), 16))
        self.assertEqual(int(m2.group(2), 16), fvmenu.SET_LEN)


if __name__ == "__main__":
    unittest.main()
