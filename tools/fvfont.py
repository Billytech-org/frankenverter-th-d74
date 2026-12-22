#!/usr/bin/env python3
"""fvfont.py - generate arm/patch/fv_cwfont_data.h, the 5x7 font the CW line is drawn in.

WHY A FONT OF OUR OWN, when the radio has one. seg4 FONT_DATA holds Kenwood's, and drawing the CW line in it
would look native and cost zero bytes of patch space. Two things stopped that: its format is undecoded (an
unknown-size reverse-engineering job standing between here and a feature that is otherwise finished), and the
glyphs are Kenwood artwork, so while USING them at runtime out of the radio's own flash is nobody's business
but the radio's, a generator that bakes them into our source is exactly the thing docs/LICENSING.md says not
to do. 320 bytes against 1,099,396 free is not a trade worth thinking about.

THE SOURCE IS ASCII ART, not a hex table, for one reason: a hex table hides its typos. A wrong bit in
0x7E 0x11 0x11 0x11 0x7E looks exactly like a right one, and the first time anybody finds out is a wrong
letter on a radio. Below, a wrong bit is a crooked letter you can see. The generator renders every glyph back
out when run with --show, which is the check that the art became the bytes.

ENCODING. 5 columns x 7 rows, one byte per column, bit 0 = top row. Column-major because the draw loop walks
x and tests one shifted bit per pixel, which is the cheapest thing the ARM can do per pixel and this runs
inside the display task.

COVERAGE. ASCII 0x20..0x5F - space, punctuation, digits, uppercase. That is exactly the set fv_morse_tree can
emit (letters, digits, and & + = / ( ) ? _ " . @ ' - ; ! , :), plus the '*' fv_morse puts in for a pattern it
cannot resolve. Lowercase does not exist in Morse, so 0x60..0x7F is not carried.

    tools/fvfont.py --show          render the art back from the bytes, to check it
    tools/fvfont.py -o arm/patch/fv_cwfont_data.h
"""
import argparse
import sys

# 5 wide, 7 tall. '#' is ink. Each glyph is exactly 7 lines of exactly 5 characters.
ART = {
    ' ': "....." ".....\n....." "\n.....\n.....\n.....\n.....\n.....",
}

# Written as a flat table: the key, then seven 5-character rows. Kept in ASCII order so a missing
# character is obvious.
_ROWS = """
  (space)
      .....  .....  .....  .....  .....  .....  .....
! ..#..  ..#..  ..#..  ..#..  .....  .....  ..#..
" .#.#.  .#.#.  .....  .....  .....  .....  .....
# .#.#.  .#.#.  ##### .#.#.  ##### .#.#.  .#.#.
$ ..#..  .####  #.#..  .###.  ..#.#  ####.  ..#..
% ##...  ##..#  ...#.  ..#..  .#...  #..##  ...##
& .##..  #..#.  #.#..  .#...  #.#.#  #..#.  .##.#
' ..#..  ..#..  .....  .....  .....  .....  .....
( ...#.  ..#..  .#...  .#...  .#...  ..#..  ...#.
) .#...  ..#..  ...#.  ...#.  ...#.  ..#..  .#...
* .....  #.#.#  .###.  ##### .###.  #.#.#  .....
+ .....  ..#..  ..#..  ##### ..#..  ..#..  .....
, .....  .....  .....  .....  .##..  .##..  .#...
- .....  .....  .....  ##### .....  .....  .....
. .....  .....  .....  .....  .....  .##..  .##..
/ ....#  ...#.  ...#.  ..#..  .#...  .#...  #....
0 .###.  #...#  #..##  #.#.#  ##..#  #...#  .###.
1 ..#..  .##..  ..#..  ..#..  ..#..  ..#..  .###.
2 .###.  #...#  ....#  ...#.  ..#..  .#...  #####
3 #####  ...#.  ..#..  ...#.  ....#  #...#  .###.
4 ...#.  ..##.  .#.#.  #..#.  ##### ...#.  ...#.
5 #####  #....  ####.  ....#  ....#  #...#  .###.
6 ..##.  .#...  #....  ####.  #...#  #...#  .###.
7 #####  #...#  ....#  ...#.  ..#..  ..#..  ..#..
8 .###.  #...#  #...#  .###.  #...#  #...#  .###.
9 .###.  #...#  #...#  .####  ....#  ...#.  .##..
: .....  .##..  .##..  .....  .##..  .##..  .....
; .....  .##..  .##..  .....  .##..  .##..  .#...
< ...#.  ..#..  .#...  #....  .#...  ..#..  ...#.
= .....  .....  ##### .....  ##### .....  .....
> .#...  ..#..  ...#.  ....#  ...#.  ..#..  .#...
? .###.  #...#  ....#  ...#.  ..#..  .....  ..#..
@ .###.  #...#  #.###  #.#.#  #.###  #....  .###.
A ..#..  .#.#.  #...#  #...#  ##### #...#  #...#
B ####.  #...#  #...#  ####.  #...#  #...#  ####.
C .###.  #...#  #....  #....  #....  #...#  .###.
D ###..  #..#.  #...#  #...#  #...#  #..#.  ###..
E #####  #....  #....  ####.  #....  #....  #####
F #####  #....  #....  ####.  #....  #....  #....
G .###.  #...#  #....  #.###  #...#  #...#  .####
H #...#  #...#  #...#  ##### #...#  #...#  #...#
I .###.  ..#..  ..#..  ..#..  ..#..  ..#..  .###.
J ....#  ....#  ....#  ....#  #...#  #...#  .###.
K #...#  #..#.  #.#..  ##...  #.#..  #..#.  #...#
L #....  #....  #....  #....  #....  #....  #####
M #...#  ##.##  #.#.#  #.#.#  #...#  #...#  #...#
N #...#  ##..#  ##..#  #.#.#  #..##  #..##  #...#
O .###.  #...#  #...#  #...#  #...#  #...#  .###.
P ####.  #...#  #...#  ####.  #....  #....  #....
Q .###.  #...#  #...#  #...#  #.#.#  #..#.  .##.#
R ####.  #...#  #...#  ####.  #.#..  #..#.  #...#
S .####  #....  #....  .###.  ....#  ....#  ####.
T #####  ..#..  ..#..  ..#..  ..#..  ..#..  ..#..
U #...#  #...#  #...#  #...#  #...#  #...#  .###.
V #...#  #...#  #...#  #...#  #...#  .#.#.  ..#..
W #...#  #...#  #...#  #.#.#  #.#.#  ##.##  #...#
X #...#  #...#  .#.#.  ..#..  .#.#.  #...#  #...#
Y #...#  #...#  .#.#.  ..#..  ..#..  ..#..  ..#..
Z #####  ....#  ...#.  ..#..  .#...  #....  #####
[ .###.  .#...  .#...  .#...  .#...  .#...  .###.
\\ #....  .#...  .#...  ..#..  ...#.  ...#.  ....#
] .###.  ...#.  ...#.  ...#.  ...#.  ...#.  .###.
^ ..#..  .#.#.  #...#  .....  .....  .....  .....
_ .....  .....  .....  .....  .....  .....  #####
"""

W, H = 5, 7
FIRST, LAST = 0x20, 0x5F


def parse():
    glyphs = {}
    for line in _ROWS.strip("\n").split("\n"):
        if not line.strip():
            continue
        if line.strip() == "(space)":
            continue
        # the key is the first character; "  (space)" is handled above, and the space glyph is the
        # line that begins with two spaces
        if line.startswith("      "):
            key, rest = " ", line
        else:
            key, rest = line[0], line[1:]
            if key == "\\" and line[1] == "\\":
                rest = line[2:]
        rows = rest.split()
        if len(rows) != H:
            raise SystemExit("glyph %r has %d rows, want %d: %r" % (key, len(rows), H, rows))
        for r in rows:
            if len(r) != W or set(r) - set(".#"):
                raise SystemExit("glyph %r has a bad row %r" % (key, r))
        glyphs[key] = rows
    return glyphs


def columns(rows):
    """rows (7 strings of 5) -> 5 bytes, bit 0 = top row."""
    out = []
    for x in range(W):
        b = 0
        for y in range(H):
            if rows[y][x] == "#":
                b |= 1 << y
        out.append(b)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--out")
    ap.add_argument("--show", action="store_true", help="render every glyph back from its bytes")
    a = ap.parse_args()

    glyphs = parse()
    missing = [chr(c) for c in range(FIRST, LAST + 1) if chr(c) not in glyphs]
    if missing:
        raise SystemExit("no art for: %r" % missing)

    table = []
    for c in range(FIRST, LAST + 1):
        table.append(columns(glyphs[chr(c)]))

    if a.show:
        for i, cols in enumerate(table):
            ch = chr(FIRST + i)
            print("%s  0x%02X   %s" % (ch, FIRST + i, " ".join("0x%02X" % b for b in cols)))
            for y in range(H):
                print("        " + "".join("#" if cols[x] >> y & 1 else "." for x in range(W)))
        return 0

    lines = [
        "/* fv_cwfont_data.h - GENERATED by tools/fvfont.py. Do not edit; edit the art in the generator.",
        " * 5 x 7, ASCII 0x20..0x5F, one byte per column, bit 0 = top row.",
        " * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */",
        "#ifndef FV_CWFONT_DATA_H",
        "#define FV_CWFONT_DATA_H",
        "",
        "/* COLS/ROWS, not W/H: FV_<name>_W is reserved in this tree for fv_stat word indices, and",
        " * tests/test_statlayout.py reads every #define FV_..._W in arm/patch as one. */",
        "#define FV_CWFONT_COLS  %d" % W,
        "#define FV_CWFONT_ROWS  %d" % H,
        "#define FV_CWFONT_FIRST 0x%02X" % FIRST,
        "#define FV_CWFONT_LAST  0x%02X" % LAST,
        "",
        "static const unsigned char fv_cwfont[%d][%d] = {" % (LAST - FIRST + 1, W),
    ]
    for i, cols in enumerate(table):
        ch = chr(FIRST + i)
        shown = "space" if ch == " " else ("backslash" if ch == "\\" else ch)
        lines.append("    { %s },   /* %s */" % (", ".join("0x%02X" % b for b in cols), shown))
    lines += ["};", "", "#endif"]
    text = "\n".join(lines) + "\n"
    if a.out:
        open(a.out, "w").write(text)
        sys.stderr.write("wrote %s: %d glyphs\n" % (a.out, len(table)))
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
