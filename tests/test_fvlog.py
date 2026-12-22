"""tools/fvlog.py: the contact log's wire format, and the ADIF it becomes.

The format is written twice - arm/patch/fv_log.c's fv_log_format builds it, tools/fvlog.py's parse_record takes
it apart - and nothing but a test holds the two together. The same arrangement as tests/test_fkcat_cw.py, for
the same reason: a field width changed on one side only would produce records that parse into plausible wrong
numbers rather than failing.

The identities here are the repo's test ones (3112345, N0CALL). The owner's real id and call belong in the
private repo and in memory, never in a test or a published chapter.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import fvlog  # noqa: E402


def frame(y=26, mo=12, d=15, h=16, mi=45, s=3, mode=1, flags=0, src=3112345, dst=91,
          freq=0, frames=500, lost=0, text="N0CALL", smeter=None):
    if smeter is not None:
        flags |= fvlog.F_SMETER
    return ("%02d%02d%02d%02d%02d%02d" % (y, mo, d, h, mi, s) + "%d" % mode + "%02X" % flags
            + "%08X" % src + "%08X" % dst + "%08X" % freq + "%04X" % frames + "%04X" % lost
            + ("%02X" % smeter if smeter is not None else "") + text)


class WireFormat(unittest.TestCase):
    def test_a_whole_record(self):
        r = fvlog.parse_record(frame())
        self.assertEqual((r["y"], r["mo"], r["d"]), (26, 12, 15))
        self.assertEqual((r["h"], r["mi"], r["s"]), (16, 45, 3))
        self.assertEqual(r["mode_name"], "DMR")
        self.assertEqual(r["src"], 3112345)
        self.assertEqual(r["dst"], 91)
        self.assertEqual(r["frames"], 500)
        self.assertEqual(r["text"], "N0CALL")
        self.assertIsNone(r["smeter"], "a record with no reading must not invent one")
        self.assertIsNone(r["smeter_name"])

    def test_every_mode_number_has_a_name(self):
        for n, name in enumerate(("none", "DMR", "P25", "NXDN", "YSF", "M17", "DSTAR", "CW")):
            self.assertEqual(fvlog.parse_record(frame(mode=n))["mode_name"], name)

    def test_a_text_containing_q_does_not_shift_the_fields(self):
        """The index and op characters are stripped by the caller, not searched for - a text of "QRZ" must not
        move anything."""
        r = fvlog.parse_record(frame(text="QRZ QRZ", frames=7))
        self.assertEqual(r["frames"], 7)
        self.assertEqual(r["text"], "QRZ QRZ")

    def test_the_optional_s_meter_does_not_move_the_text(self):
        """The field sits in FRONT of the variable-length text, which is only safe because the flag says
        whether it is there. Both shapes have to parse, because both are real: a radio flashed before
        2026-12-16 never sets the flag, and the text may itself start with hex digits."""
        r = fvlog.parse_record(frame(smeter=3, text="0F N0CALL"))
        self.assertEqual(r["smeter"], 3)
        self.assertEqual(r["smeter_name"], "S5")
        self.assertEqual(r["text"], "0F N0CALL")
        old = fvlog.parse_record(frame(text="0F N0CALL"))
        self.assertIsNone(old["smeter"])
        self.assertEqual(old["text"], "0F N0CALL")

    def test_every_s_meter_level_has_a_unit(self):
        for lv, unit in enumerate(("S0", "S1", "S3", "S5", "S7", "S9")):
            self.assertEqual(fvlog.parse_record(frame(smeter=lv))["smeter_name"], unit)
        # above the scale the radio clamps, and so does this, rather than indexing off the end
        self.assertEqual(fvlog.parse_record(frame(smeter=0x0F))["smeter_name"], "S9")

    def test_the_s_meter_reaches_adif_and_the_comment(self):
        text, n = fvlog.to_adif([fvlog.parse_record(frame(smeter=4))])
        self.assertEqual(n, 1)
        self.assertIn("APP_FRANK_SMETER", text)
        self.assertIn("S7", text)
        self.assertNotIn("RST_RCVD", text, "an S-meter is not an RST report and must not be filed as one")

    def test_short_and_malformed_records_are_refused(self):
        for bad in ("", "1", frame()[:46], "x" * 60):
            self.assertIsNone(fvlog.parse_record(bad), "accepted %r" % bad)

    def test_the_widths_match_the_arm_patch(self):
        """arm/patch/fv_log.c is the authority. Read its formatter and check the widths this parser assumes."""
        src = open(os.path.join(ROOT, "arm", "patch", "fv_log.c"), encoding="utf-8").read()
        body = src[src.index("int fv_log_format("):]
        body = body[:body.index("\n}")]
        self.assertEqual(len(re.findall(r"put2\(p,", body)), 6, "expected six two-digit decimal fields")
        widths = [int(w) for w in re.findall(r"puthex\(p,[^,]+,\s*(\d+)\)", body)]
        # The last one is the OPTIONAL S-meter field, written only when flags has FV_QSO_SMETER; everything
        # before it is unconditional. Both lengths this parser knows about are checked.
        self.assertEqual(widths, [2, 8, 8, 8, 4, 4, 2], "fv_log.c now writes hex widths %r" % widths)
        self.assertIn("FV_QSO_SMETER) p = puthex", body, "the last hex field must still be the optional one")
        # 6*2 decimal + 1 mode + the hex widths = the fixed part this parser skips before the text
        self.assertEqual(6 * 2 + 1 + sum(widths[:-1]), 47)
        self.assertEqual(6 * 2 + 1 + sum(widths), 49)
        # FV_QSO_TEXT moved from fv_log.c to src/fv_qso.h on 2026-12-16, when the record became shared with
        # the microSD writer. The guard follows the definition rather than the file it used to be in.
        hdr = open(os.path.join(ROOT, "src", "fv_qso.h"), encoding="utf-8").read()
        m = re.search(r"#define FV_QSO_TEXT\s+(\d+)", hdr)
        self.assertIsNotNone(m, "FV_QSO_TEXT is no longer defined in src/fv_qso.h")
        self.assertEqual(int(m.group(1)), 36, "FV_QSO_TEXT changed; fvlog.py's record length check follows it")


class Adif(unittest.TestCase):
    def test_a_digital_voice_contact(self):
        text, n = fvlog.to_adif([fvlog.parse_record(frame(mode=4, text="N0CALL"))],
                                freq_hz=446550000, station_call="N0TEST")
        self.assertEqual(n, 1)
        self.assertIn("<CALL:6>N0CALL", text)
        self.assertIn("<MODE:12>DIGITALVOICE", text)
        self.assertIn("<SUBMODE:4>C4FM", text)          # YSF is C4FM in ADIF
        self.assertIn("<BAND:4>70cm", text)
        self.assertIn("<FREQ:10>446.550000", text)
        self.assertIn("<STATION_CALLSIGN:6>N0TEST", text)
        self.assertIn("<EOR>", text)
        self.assertIn("<EOH>", text)

    def test_cw_is_mode_cw_and_the_decode_is_the_comment(self):
        """A CW record's text is decoded Morse, not a call sign: it must not become CALL."""
        text, _ = fvlog.to_adif([fvlog.parse_record(frame(mode=7, src=0, dst=0, frames=0,
                                                          text="CQ DE N0CALL K"))])
        self.assertIn("<MODE:2>CW", text)
        self.assertNotIn("<CALL:", text)
        self.assertIn("CW decode: CQ DE N0CALL K", text)

    def test_an_unset_clock_writes_no_date_at_all(self):
        """The radio parks an unset clock at 2020-01-01 and flags it. Writing that as a real date is the one
        outcome worse than writing none, because nobody would notice it."""
        text, _ = fvlog.to_adif([fvlog.parse_record(frame(flags=fvlog.F_NOTIME, y=20, mo=1, d=1))])
        self.assertNotIn("<QSO_DATE", text)
        self.assertNotIn("<TIME_ON", text)
        self.assertIn("radio clock was not set", text)

    def test_no_frequency_means_no_band(self):
        """A record whose freq_hz is 0 - the radio's range check refused what it read, or an older build that
        did not know the address - still must not be given a guessed band."""
        text, _ = fvlog.to_adif([fvlog.parse_record(frame())])
        self.assertNotIn("<BAND", text)
        self.assertNotIn("<FREQ", text)

    def test_the_radios_own_frequency_wins_over_the_option(self):
        """When freq_hz is finally filled on the radio, it is the better number: it was true at the time."""
        text, _ = fvlog.to_adif([fvlog.parse_record(frame(freq=145500000))], freq_hz=446550000)
        self.assertIn("<FREQ:10>145.500000", text)
        self.assertIn("<BAND:2>2m", text)

    def test_a_talkgroup_is_recorded_as_one(self):
        text, _ = fvlog.to_adif([fvlog.parse_record(frame(flags=fvlog.F_GROUP, dst=91))])
        self.assertIn("TG 91", text)
        self.assertIn("<APP_FRANK_DST_ID:2>91", text)

    def test_losses_reach_the_comment(self):
        """A contact decoded with holes in it is still a contact, but the log should say so."""
        text, _ = fvlog.to_adif([fvlog.parse_record(frame(lost=12))])
        self.assertIn("12 lost", text)

    def test_adif_lengths_are_the_real_byte_lengths(self):
        """<FIELD:n> says the data is exactly n bytes. ADIF allows whitespace between fields, so what follows
        the n bytes must be whitespace only - anything else means a length and its data disagree, which is what
        makes an importer reject a file."""
        text, _ = fvlog.to_adif([fvlog.parse_record(frame(text="N0CALL"))],
                                freq_hz=446550000, station_call="N0TEST", my_id="3112345")
        seen = 0
        for name, n, rest in re.findall(r"<([A-Z_0-9]+):(\d+)>([^<]*)", text):
            n = int(n)
            self.assertGreaterEqual(len(rest), n, "<%s:%d> has only %d bytes after it" % (name, n, len(rest)))
            self.assertEqual(rest[n:].strip(), "",
                             "<%s:%d> is followed by %r after its %d bytes" % (name, n, rest[n:], n))
            seen += 1
        self.assertGreater(seen, 5, "only %d fields found - the writer emitted almost nothing" % seen)


class SummaryFormat(unittest.TestCase):
    """`FK Q`'s own reply. arm/patch/fv_cat.c writes it, tools/fvlog.py reads it at fixed offsets, and the
    card fields were APPENDED on 2026-12-16 rather than inserted - so the one thing worth testing, beyond the
    offsets themselves, is that a radio flashed before that still parses."""

    def test_the_old_sixteen_character_reply_still_parses(self):
        s = fvlog.parse_summary("0003" + "00000005" + "0002")
        self.assertEqual((s["held"], s["ever"], s["dropped"]), (3, 5, 2))
        self.assertIsNone(s["card"], "an older radio must not be reported as having a card")
        self.assertIn("does not report it", "\n".join(fvlog.summary_lines(s)))

    def test_the_card_fields_read_where_the_radio_writes_them(self):
        s = fvlog.parse_summary("0003" + "00000005" + "0002" + "1" + "0004" + "0007" + "0009")
        self.assertEqual((s["held"], s["ever"], s["dropped"]), (3, 5, 2),
                         "appending the card fields must not move the three that were there")
        self.assertEqual((s["card"], s["lines"], s["nocard"], s["nomsg"]), (True, 4, 7, 9))
        text = "\n".join(fvlog.summary_lines(s))
        self.assertIn("4 line(s)", text)
        self.assertIn("7 dropped for want of a card", text)

    def test_the_stock_line_fields_are_appended_again_not_inserted(self):
        """`stock` and `fixed` went on the end for the same reason the card fields did: a host that knows
        nothing about them keeps reading everything before them at the offsets it already has."""
        base = "0003" + "00000005" + "0002" + "1" + "0004" + "0007" + "0009"
        s = fvlog.parse_summary(base)
        self.assertIsNone(s["fixed"], "an older radio must not be reported as correcting lines")
        s = fvlog.parse_summary(base + "000B" + "0002")
        self.assertEqual((s["held"], s["card"], s["lines"]), (3, True, 4),
                         "appending again must not move anything that was already there")
        self.assertEqual((s["stocks"], s["fixed"]), (11, 2))
        text = "\n".join(fvlog.summary_lines(s))
        self.assertIn("11 line(s) written by the firmware", text)
        self.assertIn("2 TX line(s) corrected", text)

    def test_not_ready_says_which_two_things_to_check(self):
        s = fvlog.parse_summary("0000" + "00000000" + "0000" + "0" + "0000" + "0000" + "0000")
        text = "\n".join(fvlog.summary_lines(s))
        self.assertIn("NOT ready", text)
        self.assertIn("Menu 180", text, "the reply must name the switch the owner has to look at")


if __name__ == "__main__":
    unittest.main()
