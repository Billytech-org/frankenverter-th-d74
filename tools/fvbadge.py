#!/usr/bin/env python3
"""fvbadge.py - the Frank mode badges (R8, part B plan Task 9): 24x12 1-bpp masks from a built-in 6x8 pixel font,
the pill and its 1-px border, and the RGB565 colour table, written as a C header for arm/patch/fv_badge.c.

The glyphs are the size of the radio's own PTT box text - eight rows tall with 2-px strokes - so the badge
reads at arm's length (owner, 2026-12-11).  Three of them fill the pill, so the four-letter modes are drawn
abbreviated (see DRAWN): the cell cannot grow.  It is exactly the stock mode-tag element, 24 x 12 at (52,20),
and that is not a style choice but a measurement - a gdb watchpoint on the pixel at (76,25) on 2026-12-11 caught
a write (0xC00785B6) putting black over a 35-px pill the module had just drawn.  CORRECTED 2026-12-14: that
write is the store-advance inside the erase-to-background loop of 0xC0078498 (mode 0) - the ordinary erase every
element draw begins with, bounded to that element's own rect - and NOT, as this docstring and three other files
said, a blit from a "tag dispatcher at 0xC00788D2", which is in fact the palette resolver and writes nothing.
What owns x 76-101 in DV is element 42 or 43, rect (76, 20, 26, 12) in the digital-line tables.  The cell below
is still the right cell, for the same practical reason; see docs/CALLERID_DISPLAY.md sections 2 and 3 and
docs/LESSONS.md for what a wider badge would actually take.

    python3 tools/fvbadge.py OUT.h                 write the header (armbuild does this at every build)
    python3 tools/fvbadge.py --preview OUT.png     an 8x preview of every badge, filled and outline (needs PIL)

No external font: the glyphs below are the only source. Badge index = the fv_pick.h mode number (1 DMR .. 5 M17),
6 = D-STAR, 7 = FRNK (Auto); 0 = none (stock tag).
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import sys

W, H = 24, 12                          # the stock mode-tag element, and all the module may paint (see above)
BYTES = (W + 7) // 8                   # 3 bytes of mask a row ...
STRIDE = 4                             # ... stored 4 bytes apart, 4-aligned: see pack()
PILL_TOP, PILL_BOTTOM = 1, 10          # rows 21-30 on screen, the stock 10-px glyph band (R8 section 5)
TEXT_TOP = 2                           # 8-row glyphs on rows 2-9, level with the PTT box's letters
GLYPH_W, GLYPH_H, GAP = 6, 8, 1        # every glyph 6 px: three of them and two gaps = 20, a pixel clear of
                                       # the pill's border on each side, which the outline badges need

FONT = {                               # 6x8 with 2-px strokes, the size of the PTT box's own letters
    "1": ["..##..", ".###..", "####..", "..##..", "..##..", "..##..", "..##..", "######"],
    "2": [".####.", "######", "##..##", "...##.", "..##..", ".##...", "######", "######"],
    "5": ["######", "######", "##....", "#####.", ".#####", "....##", "######", "#####."],
    "7": ["######", "######", "....##", "...##.", "..##..", "..##..", ".##...", ".##..."],
    "D": ["#####.", "######", "##..##", "##..##", "##..##", "##..##", "######", "#####."],
    "F": ["######", "######", "##....", "##....", "#####.", "#####.", "##....", "##...."],
    "K": ["##..##", "##.##.", "#####.", "####..", "#####.", "##.##.", "##..##", "##..##"],
    "M": ["##..##", "######", "######", "##..##", "##..##", "##..##", "##..##", "##..##"],   # as the 4x7 M was
    "N": ["##..##", "###.##", "###.##", "######", "##.###", "##.###", "##..##", "##..##"],
    "P": ["#####.", "######", "##..##", "##..##", "######", "#####.", "##....", "##...."],
    "R": ["#####.", "######", "##..##", "######", "#####.", "##.##.", "##..##", "##..##"],
    "S": [".#####", "######", "##....", "#####.", ".#####", "....##", "######", "#####."],
    "T": ["######", "######", "..##..", "..##..", "..##..", "..##..", "..##..", "..##.."],
    "X": ["##..##", "##..##", ".####.", "..##..", "..##..", ".####.", "##..##", "##..##"],
    "Y": ["##..##", "##..##", ".####.", "..##..", "..##..", "..##..", "..##..", "..##.."],
}
# What each badge draws: at this size three glyphs fill the pill (DMR is 21 px of the 22 the border leaves), so
# the four-letter modes lose a letter.  The names stay as they are everywhere else - they key FILL in bemu.py,
# the behaviour table and the chapters - and only these three are abbreviated on the screen.
DRAWN = {"NXDN": "NXD", "DSTR": "DST", "FRNK": "FRK"}
# index: (label, fill RGB565, text RGB565). Fills from the IC-705 mode table (R8 section 6); text white 0xF79E (the
# stock palette-5 white), black 0x0000 on the two light fills (lead decision R8 9.2).
BADGES = [
    ("", 0x0000, 0x0000),
    ("DMR", 0x8A7A, 0xF79E),
    ("P25", 0xE3C3, 0xF79E),
    ("NXDN", 0x2CE9, 0xF79E),
    ("YSF", 0x2BFA, 0xF79E),
    ("M17", 0xD251, 0xF79E),
    ("DSTR", 0xD585, 0x0000),
    ("FRNK", 0xFCC5, 0x0000),
]


def blank():
    return [[0] * W for _ in range(H)]


def drawn(label):
    """The letters the pill actually holds: three at this size (DRAWN)."""
    return DRAWN.get(label, label)


def text_width(label):
    return len(drawn(label)) * GLYPH_W + (len(drawn(label)) - 1) * GAP if label else 0


def pill():
    """Rows PILL_TOP..PILL_BOTTOM, all columns, the four corner pixels cut."""
    m = blank()
    for y in range(PILL_TOP, PILL_BOTTOM + 1):
        for x in range(W):
            corner = y in (PILL_TOP, PILL_BOTTOM) and x in (0, W - 1)
            m[y][x] = 0 if corner else 1
    return m


def border():
    """The pill's 1-px edge: a pill pixel with a 4-neighbour outside the pill."""
    p, m = pill(), blank()
    for y in range(H):
        for x in range(W):
            if p[y][x]:
                nb = [(y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)]
                m[y][x] = int(any(not (0 <= j < H and 0 <= i < W) or not p[j][i] for j, i in nb))
    return m


def text(label):
    """The label centred in the pill, glyph rows TEXT_TOP..TEXT_TOP+GLYPH_H-1, a pixel clear of the border."""
    m = blank()
    if not label:
        return m
    x = (W - text_width(label)) // 2
    for ch in drawn(label):
        g = FONT[ch]
        for gy in range(GLYPH_H):
            for gx in range(GLYPH_W):
                if g[gy][gx] == "#":
                    m[TEXT_TOP + gy][x + gx] = 1
        x += GLYPH_W + GAP
    return m


def pack(m):
    """H rows x STRIDE bytes (BYTES of mask, then a zero), MSB = leftmost pixel.

    The padding byte is not decoration.  armbuild refuses an image holding an aligned word that points into ARM
    local RAM 0xFFFF0000-0xFFFF1FFF (the boot-mode mailbox is at the top of it), because it cannot tell a
    pointer from a number, and three-byte rows put the end of one row and the start of the next in one aligned
    word: a solid pill row after another read as 0xFFFF00F0 on 2026-12-11 and stopped the build.  Rows four
    bytes apart and 4-aligned can only make words out of their own pixels, and no pill, border or label does
    (test_fvbadge checks every one, shifts included)."""
    out = []
    for row in m:
        b = [0] * STRIDE
        for x, v in enumerate(row):
            if v:
                b[x >> 3] |= 0x80 >> (x & 7)
        out.append(b)
    return out


def c_rows(m):
    return "{ " + ", ".join("{ " + ", ".join(f"0x{v:02X}" for v in r) + " }" for r in pack(m)) + " }"


def header():
    lines = ["/* fv_badge_data.h - GENERATED by tools/fvbadge.py at build time; do not edit or commit. */",
             "#ifndef FV_BADGE_DATA_H", "#define FV_BADGE_DATA_H", "#include <stdint.h>",
             f"#define FV_BADGE_N {len(BADGES)}",
             f"#define FV_BADGE_W {W}", f"#define FV_BADGE_H {H}", f"#define FV_BADGE_BYTES {BYTES}",
             f"#define FV_BADGE_STRIDE {STRIDE}",
             f"static const uint8_t fv_badge_pill[{H}][{STRIDE}]"
             f" __attribute__((aligned(4))) = {c_rows(pill())};",
             f"static const uint8_t fv_badge_border[{H}][{STRIDE}]"
             f" __attribute__((aligned(4))) = {c_rows(border())};",
             f"static const uint8_t fv_badge_text[FV_BADGE_N][{H}][{STRIDE}]"
             " __attribute__((aligned(4))) = {"]
    lines += [f"    {c_rows(text(lab))},   /* {i} {lab or 'none'} */" for i, (lab, _f, _t) in enumerate(BADGES)]
    lines.append("};")
    lines.append("static const uint16_t fv_badge_fill[FV_BADGE_N] = { "
                 + ", ".join(f"0x{f:04X}" for _l, f, _t in BADGES) + " };")
    lines.append("static const uint16_t fv_badge_ink[FV_BADGE_N] = { "
                 + ", ".join(f"0x{t:04X}" for _l, _f, t in BADGES) + " };")
    lines.append("#endif")
    return "\n".join(lines) + "\n"


def render(i, outline, bg=0x0000):
    """RGB565 pixels of badge i as fv_badge.c draws them (None = untouched background).

    `bg` is the background the firmware's erase left in the rectangle, which fv_badge_draw reads out of the
    framebuffer: the hollow of an outlined badge is painted with it, not with a hardcoded black. Menu 906
    Background Color = White makes that difference visible (2026-12-16)."""
    p, b, t = pill(), border(), text(BADGES[i][0])
    fill, ink = BADGES[i][1], BADGES[i][1] if outline else BADGES[i][2]
    out = [[None] * W for _ in range(H)]
    for y in range(H):
        for x in range(W):
            if p[y][x]:
                out[y][x] = ink if t[y][x] else fill if (not outline or b[y][x]) else bg
    return out


def preview(path, scale=8):
    from PIL import Image
    img = Image.new("RGB", (W * scale * 2 + scale, (H + 1) * scale * (len(BADGES) - 1)), (0, 0, 0))
    for i in range(1, len(BADGES)):
        for col, outline in enumerate((False, True)):
            px = render(i, outline)
            for y in range(H):
                for x in range(W):
                    c = px[y][x]
                    if c is None:
                        continue
                    rgb = ((c >> 11) << 3, ((c >> 5) & 63) << 2, (c & 31) << 3)
                    x0, y0 = (col * (W + 1) + x) * scale, ((i - 1) * (H + 1) + y) * scale
                    img.paste(rgb, (x0, y0, x0 + scale, y0 + scale))
    img.save(path)


def main(a):
    if len(a) == 2 and a[0] == "--preview":
        preview(a[1])
    elif len(a) == 1:
        with open(a[0], "w") as f:
            f.write(header())
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
