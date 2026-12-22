# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import fvbadge  # noqa: E402


class Badge(unittest.TestCase):
    def test_font_complete_and_6x8(self):
        need = set("".join(fvbadge.drawn(lab) for lab, _f, _t in fvbadge.BADGES))
        self.assertLessEqual(need, set(fvbadge.FONT))
        for ch, g in fvbadge.FONT.items():
            self.assertEqual(len(g), fvbadge.GLYPH_H, ch)                      # the PTT box's 8 rows
            self.assertTrue(all(len(r) == fvbadge.GLYPH_W and set(r) <= {"#", "."} for r in g), ch)

    def test_strokes_are_two_pixels(self):
        """The point of this font: 2-px strokes, so it reads like the radio's own PTT box."""
        for ch, g in fvbadge.FONT.items():
            for y, row in enumerate(g):
                runs = [len(r) for r in row.replace(".", " ").split()]
                self.assertTrue(all(n >= 2 for n in runs), (ch, y, row))

    def test_colours_r8(self):
        want = {"DMR": (0x8A7A, 0xF79E), "P25": (0xE3C3, 0xF79E), "NXDN": (0x2CE9, 0xF79E), "YSF": (0x2BFA, 0xF79E),
                "M17": (0xD251, 0xF79E), "DSTR": (0xD585, 0x0000), "FRNK": (0xFCC5, 0x0000)}
        self.assertEqual({lab: (f, t) for lab, f, t in fvbadge.BADGES[1:]}, want)
        self.assertEqual([lab for lab, _f, _t in fvbadge.BADGES], ["", "DMR", "P25", "NXDN", "YSF", "M17", "DSTR",
                                                                   "FRNK"])  # = FVP_DMR..FVP_M17, FVP_DSTAR, 7

    def test_pill_fits_the_cell_and_the_stock_rows(self):
        p = fvbadge.pill()
        self.assertEqual(sum(p[0]) + sum(p[fvbadge.H - 1]), 0)                 # rows 20 and 31 stay background
        for y, x in ((fvbadge.PILL_TOP, 0), (fvbadge.PILL_TOP, fvbadge.W - 1),
                     (fvbadge.PILL_BOTTOM, 0), (fvbadge.PILL_BOTTOM, fvbadge.W - 1)):
            self.assertEqual(p[y][x], 0, (y, x))                               # cut corners
        rows = fvbadge.PILL_BOTTOM - fvbadge.PILL_TOP + 1
        self.assertEqual(rows, 10)                                             # the PTT box's own 10 rows
        self.assertEqual(sum(map(sum, p)), fvbadge.W * rows - 4)

    def test_three_letters_drawn_and_the_names_kept(self):
        """The pill holds three glyphs at this size; the names stay as everything else spells them."""
        self.assertEqual(fvbadge.DRAWN, {"NXDN": "NXD", "DSTR": "DST", "FRNK": "FRK"})
        for lab, _f, _t in fvbadge.BADGES[1:]:
            self.assertEqual(len(fvbadge.drawn(lab)), 3, lab)
            self.assertEqual(fvbadge.text_width(lab), 20, lab)                  # every label the same width
            self.assertLessEqual(fvbadge.text_width(lab), fvbadge.W - 4, lab)   # a pixel clear of both borders

    def test_text_inside_pill_off_border_centred(self):
        p, b = fvbadge.pill(), fvbadge.border()
        for lab, _f, _t in fvbadge.BADGES[1:]:
            t = fvbadge.text(lab)
            for y in range(fvbadge.H):
                for x in range(fvbadge.W):
                    if t[y][x]:
                        self.assertTrue(p[y][x] and not b[y][x], (lab, y, x))
            cols = [x for x in range(fvbadge.W) if any(t[y][x] for y in range(fvbadge.H))]
            self.assertEqual(cols[-1] - cols[0] + 1, fvbadge.text_width(lab), lab)
            left, right = cols[0], fvbadge.W - 1 - cols[-1]
            self.assertEqual((left, right), (2, 2), lab)      # border, then a clear pixel, on both sides
            rows = [y for y in range(fvbadge.H) if any(t[y][x] for x in range(fvbadge.W))]
            self.assertEqual((rows[0], rows[-1]), (fvbadge.TEXT_TOP, fvbadge.TEXT_TOP + fvbadge.GLYPH_H - 1), lab)

    def test_render_filled_and_outline(self):
        f, o = fvbadge.render(7, False), fvbadge.render(7, True)
        self.assertEqual(f[5][1], 0xFCC5)            # body
        self.assertEqual(o[5][1], 0x0000)            # outline: black inside
        self.assertEqual(o[5][0], 0xFCC5)            # border
        self.assertIsNone(f[1][0])                   # cut corner: the stock erase's background shows through
        self.assertIsNone(f[0][fvbadge.W - 1])
        ink = {f[y][x] for y in range(fvbadge.H) for x in range(fvbadge.W) if fvbadge.text("FRNK")[y][x]}
        self.assertEqual(ink, {0x0000})              # black text on FRNK (lead decision)

    def test_cell_is_the_stock_element(self):
        """Not a style choice: the firmware's tag dispatcher blits the row again after H1's draw, so a pill
        wider than the element it replaces is wiped a moment later (gdb watchpoint, 2026-12-11)."""
        self.assertEqual((fvbadge.W, fvbadge.H), (24, 12))
        self.assertEqual(fvbadge.BYTES, 3)

    def test_rows_hold_no_word_that_looks_like_a_local_ram_pointer(self):
        """armbuild refuses an image word pointing into ARM local RAM; mask rows must not form one.

        The rows are padded to STRIDE and 4-aligned so an aligned word can only come from one row's own
        pixels.  Packed rows put the end of one row and the start of the next in one word, and 0xF0, 0x00
        followed by 0xFF, 0xFF read as 0xFFFF00F0 - a mailbox pointer, to the builder."""
        self.assertEqual(fvbadge.STRIDE, 4)
        self.assertEqual(fvbadge.STRIDE % 4, 0)
        self.assertGreaterEqual(fvbadge.STRIDE, fvbadge.BYTES)
        bad = []
        for lab, _f, _t in fvbadge.BADGES:
            for name, m in (("pill", fvbadge.pill()), ("border", fvbadge.border()),
                            ("text", fvbadge.text(lab))):
                d = bytes(b for row in fvbadge.pack(m) for b in row)
                self.assertEqual(len(d), fvbadge.H * fvbadge.STRIDE, (lab, name))
                for i in range(0, len(d) - 3, 4):
                    w = int.from_bytes(d[i:i + 4], "little")
                    for sh in range(0, 9):               # armbuild also tests the word shifted left 1-8
                        v = (w << sh) & 0xFFFFFFFF
                        if 0xFFFF0000 <= v < 0xFFFF2000 and (w >> (32 - sh) if sh else 0) == 0:
                            bad.append((lab, name, i, hex(w), sh))
        self.assertEqual(bad, [])

    def test_header_deterministic(self):
        h = fvbadge.header()
        self.assertEqual(h, fvbadge.header())
        self.assertIn("#define FV_BADGE_N 8", h)
        self.assertIn("#define FV_BADGE_W 24", h)
        self.assertIn("#define FV_BADGE_BYTES 3", h)
        self.assertIn("#define FV_BADGE_STRIDE 4", h)
        self.assertIn("__attribute__((aligned(4)))", h)
        self.assertIn("0xFCC5", h)


if __name__ == "__main__":
    unittest.main()
