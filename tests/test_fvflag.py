#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""tests for tools/fvflag.py: the DMR ID country allocation table, and which flags survive 16 x 11.

Two kinds of test here.  The first kind pins the ALLOCATION TABLE against the published sources named in
docs/CALLERID.md section 5 - that the USA really does hold 310-317, that Germany holds 262, 263 and 264, that
the United Kingdom holds 234 and 235.  Those are facts somebody fetched, and a later edit that quietly changes
one should fail.

The second kind pins the DECISION: which glyphs ship, and that every pair of shipping glyphs really is
distinguishable at this size.  Rule F1 is a measurement, so the test is the same measurement, and the ship list
is written down so that a change to a colour or a primitive cannot silently add an unreadable flag.
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import fvflag  # noqa: E402
import fvcid  # noqa: E402

TOOL = os.path.join(HERE, "..", "tools", "fvflag.py")


class Allocation(unittest.TestCase):
    def test_sorted_and_unique(self):
        mccs = [m for m, _iso in fvflag.MCC]
        self.assertEqual(mccs, sorted(mccs))
        self.assertEqual(len(mccs), len(set(mccs)))
        self.assertEqual(len(mccs), 237)

    def test_every_code_is_three_digits_and_every_country_two_letters(self):
        for mcc, iso in fvflag.MCC:
            self.assertTrue(100 <= mcc <= 999, mcc)
            self.assertTrue(re.fullmatch(r"[A-Z]{2}", iso), (mcc, iso))

    def test_the_usa_block(self):
        """DMR-MARC: 'the USA has 3 prefixes ranging from 310-316'; W9CR adds 317 as one DMR invented."""
        d = dict(fvflag.MCC)
        for mcc in range(310, 318):
            self.assertEqual(d.get(mcc), "US", mcc)
        self.assertNotIn(318, d)
        self.assertNotIn(309, d)
        for mcc, iso in ((330, "PR"), (332, "VI"), (535, "GU"), (544, "AS")):
            self.assertEqual(d[mcc], iso, mcc)          # the territories have their own codes

    def test_the_codes_dmr_invented(self):
        """W9CR: 263, 264 (DE), 313, 314, 315, 317 (US), 535, 658 - eight codes not issued for these countries."""
        d = dict(fvflag.MCC)
        for mcc, iso in ((263, "DE"), (264, "DE"), (313, "US"), (314, "US"), (315, "US"), (317, "US"),
                         (535, "GU"), (658, "SH")):
            self.assertEqual(d[mcc], iso, mcc)

    def test_the_spot_checks_the_brief_named(self):
        d = dict(fvflag.MCC)
        self.assertEqual(d[302], "CA")
        self.assertEqual(d[234], "GB")
        self.assertEqual(d[235], "GB")
        self.assertEqual(d[262], "DE")

    def test_iceland_and_the_faroes_are_not_swapped(self):
        """274 is Iceland and 288 the Faroes.  The ITU table's shared-code cell lists both against 274, and a
        parser that takes the first link gets this wrong - which it did, once."""
        d = dict(fvflag.MCC)
        self.assertEqual(d[274], "IS")
        self.assertEqual(d[288], "FO")

    def test_population_keys_are_all_in_the_table(self):
        known = {iso for _m, iso in fvflag.MCC}
        self.assertLessEqual(set(fvflag.POP), known)
        self.assertEqual(fvflag.POP["US"], 131825)      # radioid.net via N6JET, August 2026
        self.assertEqual(sum(fvflag.POP.values()), 307840)

    def test_alias_targets_exist(self):
        known = {iso for _m, iso in fvflag.MCC}
        for a, real in fvflag.ALIAS.items():
            self.assertIn(a, known, a)
            self.assertIn(real, known, real)

    def test_the_tool_and_the_converter_see_the_same_table(self):
        self.assertEqual(fvcid.MCC_TO_ISO, dict(fvflag.MCC))
        self.assertEqual(fvcid.COUNTRIES, sorted({iso for _m, iso in fvflag.MCC}))


class Country(unittest.TestCase):
    """fvcid.mcc_of mirrors fv_cid_mcc; cid_test.c checks the C side of the same arithmetic."""

    def test_seven_and_six_digit_ids(self):
        self.assertEqual(fvcid.mcc_of(3112345), 311)
        self.assertEqual(fvcid.mcc_of(2340001), 234)
        self.assertEqual(fvcid.mcc_of(310123), 310)     # a repeater
        self.assertEqual(fvcid.mcc_of(1000000), 100)
        self.assertEqual(fvcid.mcc_of(9999999), 999)

    def test_outside_the_scheme(self):
        for rid in (0, 1, 99999, 10000000, 0xFFFFFF):
            self.assertEqual(fvcid.mcc_of(rid), 0, rid)
            self.assertIsNone(fvcid.country_of(rid)[1], rid)

    def test_every_allocated_code_resolves_from_an_id(self):
        for mcc, iso in fvflag.MCC:
            self.assertEqual(fvcid.country_of(mcc * 10000 + 1234)[1], iso, mcc)     # a subscriber id
            self.assertEqual(fvcid.country_of(mcc * 1000 + 12)[1], iso, mcc)        # a repeater id

    def test_cc_index_round_trips(self):
        for mcc, iso in fvflag.MCC:
            cc, got = fvcid.country_of(mcc * 10000)
            self.assertEqual(got, iso, mcc)
            self.assertEqual(fvcid.COUNTRIES[cc], iso, mcc)
        self.assertNotEqual(fvcid.CC_NONE, 0, "country index 0 is a real country (Andorra)")
        self.assertGreater(fvcid.CC_NONE, len(fvcid.COUNTRIES))


class Glyphs(unittest.TestCase):
    def setUp(self):
        self.ship, self.refuse = fvflag.decide()

    def test_the_ship_list_is_what_the_docs_say(self):
        """Pinned on purpose: a change to a colour or a primitive that adds or drops a flag has to be deliberate."""
        self.assertEqual(sorted(self.ship), sorted(
            ["AM", "BD", "BE", "BG", "CH", "CI", "CM", "CR", "DE", "DK", "EE", "ES", "FI", "FO", "FR", "GN",
             "HU", "IE", "IN", "IR", "IS", "JP", "LT", "NG", "NO", "PL", "PT", "PW", "RS", "SE", "TH", "UA",
             "US"]))
        self.assertEqual(len(self.ship), 33)

    def test_the_collapses_the_brief_asked_about(self):
        """The families that collapse, and the fact that the whole family is refused rather than one winner."""
        for group in (("IT", "MX"),                     # green-white-red: only the eagle tells them apart
                      ("CA", "PE"),                     # red-white-red: only the maple leaf
                      ("NL", "LU", "HR"),               # red-white-blue, two of them only a shade of blue apart
                      ("RU", "SK", "SI"),               # white-blue-red, the others' arms are off-centre
                      ("RO", "MD", "AD", "TD"),         # blue-yellow-red, exactly the example in the brief
                      ("CO", "EC", "VE"),               # yellow-blue-red (VE survives only on its band widths)
                      ("AT", "LV"),                     # red-white-red: only the band widths differ
                      ("ID", "MC", "SG"),               # red over white
                      ("EG", "IQ", "SY", "YE"),
                      ("ML", "SN"), ("GH", "BO")):
            refused = [i for i in group if i in self.refuse]
            shipped = [i for i in group if i in self.ship]
            self.assertTrue(refused, group)
            self.assertLessEqual(len(shipped), 1, "two members of %r both shipped" % (group,))
            for i in refused:
                self.assertIn("F1", self.refuse[i], (i, self.refuse[i]))

    def test_one_in_a_hundred_lets_the_big_one_through(self):
        """The US keeps its flag against Liberia (65,912x) and India against Niger; the rule is quantified."""
        self.assertIn("US", self.ship)
        self.assertIn("LR", self.refuse)
        self.assertIn("MY", self.refuse)
        self.assertIn("IN", self.ship)
        self.assertIn("NE", self.refuse)
        for i in ("LR", "MY", "NE"):
            self.assertIn("the population", self.refuse[i], i)

    def test_flags_with_a_charge_are_never_drawn(self):
        """A saltire, a crescent, a star, an emblem or a triangle has no primitive, so it cannot be drawn."""
        for iso in ("GB", "AU", "NZ", "CN", "TR", "BR", "KR", "PH", "CL", "GR", "CZ", "ZA", "IL", "CY", "PK"):
            self.assertNotIn(iso, self.ship, iso)
            self.assertNotIn(iso, fvflag.FLAG, iso)
            self.assertIn(iso, fvflag.REFUSED, "%s is refused but nothing says why" % iso)

    def test_every_pair_really_is_distinguishable(self):
        """Rule F1, measured again from the other side: no two shipping glyphs are within DIFF_MIN."""
        isos = sorted(self.ship)
        for a in range(len(isos)):
            for b in range(a + 1, len(isos)):
                d = fvflag.differ(fvflag.key(self.ship[isos[a]]), fvflag.key(self.ship[isos[b]]))
                self.assertGreaterEqual(d, fvflag.DIFF_MIN, "%s and %s differ in only %.1f %% of pixels"
                                        % (isos[a], isos[b], 100 * d))

    def test_no_band_under_two_pixels(self):
        for iso, spec in fvflag.FLAG.items():
            bands = fvflag.bands_of(spec)
            if iso in self.ship and bands:
                self.assertGreaterEqual(min(bands), 2, iso)
                self.assertEqual(sum(bands), fvflag.H if spec[0] in ("hbands", "stripes") else fvflag.W, iso)

    def test_four_colours_and_the_right_shape(self):
        for iso, g in self.ship.items():
            self.assertEqual(len(g), fvflag.H, iso)
            self.assertTrue(all(len(r) == fvflag.W for r in g), iso)
            self.assertLessEqual(len({c for r in g for c in r}, ), 1 << fvflag.BPP, iso)
            self.assertTrue(all(0 <= c <= 0xFFFF for r in g for c in r), iso)

    def test_a_row_is_four_bytes_and_cannot_form_a_local_ram_word(self):
        """tools/fvbadge.py's trap: armbuild refuses an image holding an aligned word in 0xFFFF0000-0xFFFF1FFF.
        A 16-px row at 2 bpp is exactly four bytes and is aligned, so a word can only be made of one row's own
        pixels - but that still has to be checked, not assumed."""
        self.assertEqual(fvflag.ROW_BYTES, 4)
        for iso, g in self.ship.items():
            pal = sorted({c for r in g for c in r})
            for n, row in enumerate(fvflag.pack_glyph(g, pal)):
                w = int.from_bytes(bytes(row), "little")
                self.assertFalse(0xFFFF0000 <= w <= 0xFFFF1FFF, (iso, n, hex(w)))
                for shift in range(1, 9):               # and the shifted forms armbuild also rejects
                    if w >> (32 - shift) == 0:
                        self.assertFalse(0xFFFF0000 <= (w << shift) & 0xFFFFFFFF <= 0xFFFF1FFF,
                                         (iso, n, shift, hex(w)))

    def test_the_us_canton_is_where_a_canton_goes(self):
        g = self.ship["US"]
        self.assertEqual(g[0][0], fvflag.NAVY)
        self.assertNotEqual(g[0][fvflag.W - 1], fvflag.NAVY)
        self.assertNotEqual(g[fvflag.H - 1][0], fvflag.NAVY)

    def test_the_nordic_cross_is_off_centre_and_the_swiss_one_is_not(self):
        dk = fvflag.render(fvflag.nordic(fvflag.RED, fvflag.WHITE))
        ch = self.ship["CH"]
        self.assertEqual(dk[0][4:7], [fvflag.WHITE] * 3)         # reaches the top edge, toward the hoist
        self.assertEqual(ch[0][6:9], [fvflag.RED] * 3)           # a free-standing plus: touches no edge
        self.assertEqual(ch[fvflag.H - 1][6:9], [fvflag.RED] * 3)


class Font(unittest.TestCase):
    def test_a_to_z_at_6x8_with_two_pixel_strokes(self):
        self.assertEqual(sorted(fvflag.FONT), [chr(c) for c in range(ord("A"), ord("Z") + 1)])
        for ch, g in fvflag.FONT.items():
            self.assertEqual(len(g), fvflag.GLYPH_H, ch)
            self.assertTrue(all(len(r) == fvflag.GLYPH_W and set(r) <= {"#", "."} for r in g), ch)
            for y, row in enumerate(g):
                runs = [len(r) for r in row.replace(".", " ").split()]
                self.assertTrue(all(n >= 2 for n in runs), (ch, y, row))

    def test_it_is_the_same_typeface_as_the_mode_badge(self):
        """A country code and a mode badge sit on the same row: they must be the same letters, not near-misses."""
        import fvbadge
        shared = set(fvbadge.FONT) & set(fvflag.FONT)
        self.assertGreaterEqual(len(shared), 11)
        for ch in shared:
            self.assertEqual(fvflag.FONT[ch], fvbadge.FONT[ch], ch)

    def test_two_letters_fit_the_sixteen_pixel_slot(self):
        self.assertLessEqual(2 * fvflag.GLYPH_W + 1, fvflag.W)


class Generated(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.out = os.path.join(self.tmp, "fv_flag_data.h")
        r = subprocess.run([sys.executable, TOOL, self.out], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(self.out) as f:
            self.src = f.read()

    def test_the_header_has_every_table_and_the_right_counts(self):
        ship, _ = fvflag.decide()
        for want in ("#define FV_FLAG_COLS 16", "#define FV_FLAG_ROWS 11", "#define FV_FLAG_ROWB 4",
                     "#define FV_FLAG_N %d" % len(ship), "#define FV_MCC_N 237",
                     "fv_mcc[FV_MCC_N]", "fv_mcc_cc[FV_MCC_N]", "fv_cc_iso[FV_CC_N][2]",
                     "fv_cc_glyph[FV_CC_N]", "fv_flag_pal[FV_FLAG_N]", "fv_flag_px[FV_FLAG_N]",
                     "fv_font_az[26][FV_FONT_ROWS]", "__attribute__((aligned(4)))"):
            self.assertIn(want, self.src, want)

    def test_it_compiles(self):
        c = os.path.join(self.tmp, "t.c")
        want = [m for m, _i in fvflag.MCC].index(311)
        with open(c, "w") as f:
            f.write('#include "fv_flag_data.h"\n'
                           '#include "%s/../src/fv_cid.h"\n'
                           'int main(void){ return fv_cid_mcc_index(fv_mcc, FV_MCC_N, 311) == %d'
                           ' && fv_mcc_cc[%d] == fv_mcc_cc[%d] ? 0 : 1; }\n'
                           % (HERE.replace("\\", "/"), want, want,
                              [m for m, _i in fvflag.MCC].index(310)))
        exe = os.path.join(self.tmp, "t")
        r = subprocess.run(["gcc", "-O1", "-Wall", "-Wextra", "-Wno-unused-function", "-I", self.tmp, c,
                            "-o", exe], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(subprocess.run([exe]).returncode, 0,
                         "the generated table must find 311 where Python puts it, under the same country as 310")

    def test_the_byte_cost(self):
        c = fvflag.cost()
        print("\n  layer 2 on the ARM: %s" % ", ".join("%s %d" % (k, v) for k, v in c.items()))
        self.assertEqual(c["glyphs"], len(fvflag.decide()[0]) * 11 * 4)
        self.assertEqual(c["font"], 208)
        self.assertLess(c["total"], 8192)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp)


class Committed(unittest.TestCase):
    """arm/patch/fv_flag_data.h is GENERATED and committed (as arm/patch/fv_cwfont_data.h is): the ARM build and
    tests/flag_test.c compile it, so a table edited in tools/fvflag.py and not regenerated would ship the old
    flags while every test of the generator passed."""

    def test_the_committed_header_is_what_the_generator_writes(self):
        with open(os.path.join(HERE, "..", "arm", "patch", "fv_flag_data.h")) as f:
            have = f.read()
        self.assertEqual(have, fvflag.header(),
                         "arm/patch/fv_flag_data.h is stale: python3 tools/fvflag.py arm/patch/fv_flag_data.h")

    def test_no_word_of_the_tables_points_into_arm_local_ram(self):
        """The armbuild lint, applied to every table the header defines, laid out as the compiler lays them
        out (each array 4-aligned on its own). The first build of fv_flag.c was refused for fv_cc_glyph's -1s."""
        import struct
        import armbuild
        ship, _ = fvflag.decide()
        order = sorted(ship, key=lambda i: (-fvflag.POP.get(i, 0), i))
        tables = re.findall(r"static const (\w+) (\w+)\[[^=]*= \{(.*?)\n\};", fvflag.header(), re.S)
        self.assertGreaterEqual(len(tables), 7)
        fmt = {"uint8_t": "B", "int8_t": "b", "uint16_t": "H", "char": "c"}
        for ctype, name, body in tables:
            body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
            if ctype == "char":
                vals = [c.encode() for c in re.findall(r"'(.)'", body)]
            else:
                vals = [int(v, 0) for v in re.findall(r"-?0x[0-9A-Fa-f]+|-?\d+", body)]
            data = struct.pack("<%d%s" % (len(vals), fmt[ctype]), *vals)
            data += bytes(-len(data) % 4)
            self.assertEqual(armbuild.local_ram_words(data), [], name)
        self.assertTrue(order)


if __name__ == "__main__":
    unittest.main()
