"""tools/fkcat.py's `FK C` reader: the one place the radio's CW answer is turned into numbers.

The field widths here and the put_hex calls in arm/patch/fv_cat.c are the same wire format written twice, in
two languages, and nothing but a test holds them together. The layout is:

    FK C <present 1> <on 1> <wpm 2> <margin 4> <windows 8> <lost 4> <stuck 4> <line to the end>

24 characters of fixed fields, the decoded line last so a host can take the rest at fixed offsets.
`stuck` was added 2026-12-16; the 20-character answer an older radio gives is still read, see
test_a_radio_older_than_the_stuck_count.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools"))
import fkcat  # noqa: E402


def frame(present=1, on=0, wpm=20, margin=0, windows=0, lost=0, stuck=0, line=""):
    return "FK C%d%d%02X%04X%08X%04X%04X%s" % (present, on, wpm, margin & 0xFFFF, windows, lost, stuck, line)


def old_frame(present=1, on=0, wpm=20, margin=0, windows=0, lost=0, line=""):
    """What a radio built before 2026-12-16 answers: the same fields without the stuck count."""
    return "FK C%d%d%02X%04X%08X%04X%s" % (present, on, wpm, margin & 0xFFFF, windows, lost, line)


class FkCatCw(unittest.TestCase):
    def test_a_whole_frame(self):
        f = fkcat.cw_fields(frame(1, 1, 22, 311, 123456, 7, 3, "CQ DE N0CALL K"))
        self.assertTrue(f["present"])
        self.assertTrue(f["on"])
        self.assertEqual(f["wpm"], 22)
        self.assertEqual(f["margin"], 311)
        self.assertEqual(f["windows"], 123456)
        self.assertEqual(f["lost"], 7)
        self.assertEqual(f["stuck"], 3)
        self.assertEqual(f["line"], "CQ DE N0CALL K")

    def test_the_line_is_taken_to_the_end_and_right_trimmed(self):
        """The radio pads the line with spaces to its full length; trailing padding is not text."""
        f = fkcat.cw_fields(frame(line="SOS" + " " * 45))
        self.assertEqual(f["line"], "SOS")

    def test_a_line_containing_c_is_not_mistaken_for_the_op(self):
        """The op character is anchored after "FK ". Searching for the first "C" anywhere would find the one in
        CQ and shift every field - which is exactly the bug this test was written for."""
        f = fkcat.cw_fields(frame(wpm=18, windows=99, line="CQ CQ CQ"))
        self.assertEqual(f["wpm"], 18)
        self.assertEqual(f["windows"], 99)
        self.assertEqual(f["line"], "CQ CQ CQ")

    def test_a_negative_margin_comes_back_negative(self):
        """margin is level - floor and goes below zero when the window is quieter than the tracked floor.
        fv_cat.c sends it as (margin & 0xFFFF), so the reader has to sign-extend 16 bits."""
        f = fkcat.cw_fields(frame(margin=-200))
        self.assertEqual(f["margin"], -200)

    def test_the_counters_use_their_full_width(self):
        f = fkcat.cw_fields(frame(windows=0xFFFFFFFF, lost=0xFFFF, stuck=0xFFFF))
        self.assertEqual(f["windows"], 0xFFFFFFFF)
        self.assertEqual(f["lost"], 0xFFFF)
        self.assertEqual(f["stuck"], 0xFFFF)

    def test_a_radio_older_than_the_stuck_count(self):
        """A 20-character answer has no stuck field, and the four characters at that offset are the start of
        the decoded line. stuck comes back None - unknown, not zero - and the line is not eaten."""
        f = fkcat.cw_fields(old_frame(wpm=24, line="CQ DE N0CALL K"))
        self.assertEqual(f["wpm"], 24)
        self.assertIsNone(f["stuck"])
        self.assertEqual(f["line"], "CQ DE N0CALL K")

    def test_an_old_answer_whose_line_begins_with_hex_is_misread(self):
        """The limit of that test, written down so it is a known cost and not a surprise: four hex characters
        at the head of an old radio's line are indistinguishable from a stuck count, and are taken as one.
        A caller that must be certain reads the raw answer. See cw_fields' docstring."""
        f = fkcat.cw_fields(old_frame(line="DEAD AIR"))
        self.assertEqual(f["stuck"], 0xDEAD)
        self.assertEqual(f["line"], " AIR")   # only the right is trimmed: the space is the line's

    def test_absent_detector(self):
        f = fkcat.cw_fields(frame(present=0))
        self.assertFalse(f["present"])

    def test_another_command_is_refused(self):
        """A reply to FK D must not be parsed as a CW frame: the fields would be nonsense and plausible."""
        self.assertIsNone(fkcat.cw_fields("FK D00" + "0123" * 16))

    def test_rubbish_is_refused(self):
        for bad in ("", "?", "FK", "FK C", "FK C10", "FK C1014", "OK C" + "0" * 20):
            self.assertIsNone(fkcat.cw_fields(bad), "accepted %r" % bad)

    def test_the_widths_match_the_arm_patch(self):
        """The authority for the format is arm/patch/fv_cat.c. Read its put_hex widths and check this reader
        agrees, so a change to one side cannot quietly leave the other behind."""
        src = open(os.path.join(os.path.dirname(HERE), "arm", "patch", "fv_cat.c"), encoding="utf-8").read()
        m = re.search(r"case 'C': \{(.*?)\n        \}", src, re.S)
        self.assertIsNotNone(m, "the FK C handler is no longer recognisable in fv_cat.c")
        body = m.group(1)
        flags = len(re.findall(r"\*p\+\+ = fv_cw_\w+\(\) \? '1' : '0';", body))
        widths = [int(w) for w in re.findall(r"put_hex\(p,.*?,\s*(\d+)\);", body)]
        self.assertEqual(flags, 2, "expected two flag characters, found %d" % flags)
        self.assertEqual(widths, [2, 4, 8, 4, 4], "fv_cat.c now sends widths %r" % widths)
        self.assertEqual(flags + sum(widths), 24, "the fixed fields are no longer 24 characters")


if __name__ == "__main__":
    unittest.main()


class CwLineFields(unittest.TestCase):
    """`FK L` - the CW line on the SCREEN. The answer has to distinguish three states that all look like a
    blank strip from the radio's front: no CW, CW but nothing decoded, and a TNC holding the rectangle."""

    def test_the_text_is_last_so_the_fixed_fields_stay_fixed(self):
        f = fkcat.cwline_fields("FK L25FCQ DE N0CALL")
        self.assertEqual(f["band"], "B")
        self.assertEqual(f["tnc"], 0x5F)
        self.assertEqual(f["shown"], "CQ DE N0CALL")

    def test_an_L_in_the_shown_text_does_not_confuse_the_parse(self):
        """Anchored on the first character after FK, not ans.find("L") - the same fault cw_fields had."""
        f = fkcat.cwline_fields("FK L15FLLLL")
        self.assertEqual(f["band"], "A")
        self.assertEqual(f["shown"], "LLLL")

    def test_up_zero_is_not_a_band(self):
        f = fkcat.cwline_fields("FK L05F")
        self.assertFalse(f["up"])
        self.assertIsNone(f["band"])
        self.assertEqual(f["shown"], "")

    def test_the_shipped_default_is_not_a_running_tnc(self):
        """0x5F is the off sentinel and it is ABOVE the 4..7 range: the bug this whole feature is written
        around, restated on the host side so both ends agree."""
        self.assertFalse(fkcat.cwline_fields("FK L05F")["tnc_running"])
        for c in range(4, 8):
            self.assertTrue(fkcat.cwline_fields("FK L0%02X" % c)["tnc_running"], "0x%02X" % c)
        for c in (0, 1, 2, 3, 8, 9, 0x10, 0xFF):
            self.assertFalse(fkcat.cwline_fields("FK L0%02X" % c)["tnc_running"], "0x%02X" % c)

    def test_why_names_the_tnc_when_it_is_the_reason(self):
        self.assertIn("TNC is running", fkcat.cwline_why(fkcat.cwline_fields("FK L004")))
        self.assertIn("no band in CW", fkcat.cwline_why(fkcat.cwline_fields("FK L05F")))
        self.assertIn("shows", fkcat.cwline_why(fkcat.cwline_fields("FK L15FCQ")))

    def test_a_radio_without_the_command_is_told_apart_from_a_bad_parse(self):
        self.assertIsNone(fkcat.cwline_fields("FK C0100"))
        self.assertIsNone(fkcat.cwline_fields("?"))
        self.assertIsNone(fkcat.cwline_fields("FK L"))
