#!/usr/bin/env python3
"""fkshot.py - a screenshot of the REAL radio, read out over USB.

    tools/fkshot.py HOST:5590 radio.png              the whole 240x180 panel (~2,700 reads)
    tools/fkshot.py COM13 strip.png --rect 0 96 240 24         just band B's strip, which is 90 reads
    tools/fkshot.py COM13 - --rect 60 100 8 8 --text           print the pixels instead of writing a file

WHY. Every screenshot in this repo until now came from the emulator, and on 2026-12-16 that gap cost most of a
day: Frank drew the decoded CW line in hardcoded white, FK L said the draw happened, every emulator shot showed
the text, and the owner still could not see it. His Menu 906 Background Colour is White. No counter could show
that, because every counter said the draw had succeeded - the only witness was the glass, and nothing could
read the glass off a real radio. FK V can, so a bug that only exists on his radio can now be photographed
from here rather than described over a message.

It is read-only. The radio resolves every pixel through its own kw_fb_px, so this reads the page the panel is
actually scanning rather than whichever buffer happened to be live when a base address was cached.

A full screen is 43,200 pixels at 16 per read. Over the bench bridge that is about a minute and a half; a
--rect of the part you care about is usually seconds. Pass --rect Y X W H in panel pixels (0,0 top left).

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import struct
import sys
import time
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fkcat  # noqa: E402

W, H, PER = 240, 180, 16


def rgb(p):
    """RGB565 -> 8-bit RGB, scaled so 0x1F and 0x3F reach 255 rather than 248/252."""
    r, g, b = (p >> 11) & 0x1F, (p >> 5) & 0x3F, p & 0x1F
    return (r * 255 + 15) // 31, (g * 255 + 31) // 63, (b * 255 + 15) // 31


def png(path, rows):
    """A PNG with no dependencies: filter-0 scanlines, one IDAT, stored by zlib."""
    raw = b"".join(b"\0" + bytes(v for px in row for v in rgb(px)) for row in rows)
    w, h = len(rows[0]), len(rows)

    def chunk(tag, data):
        c = tag + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    open(path, "wb").write(b"\x89PNG\r\n\x1a\n"
                           + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(raw, 9))
                           + chunk(b"IEND", b""))


def read_px(r, first, n):
    """n pixels from panel offset `first`, in as few FK V reads as the radio allows."""
    out, off = [], first - (first % PER)
    skip = first - off
    while len(out) < skip + n:
        rep = r.ask_fast("FK V%05X" % off)
        if not rep.startswith("FK V%05X" % off):
            raise SystemExit("FK V answered %r at offset %d - is an image with the screen read flashed?"
                             % (rep, off))
        body = rep[9:]
        if len(body) < PER * 4:
            raise SystemExit("FK V%05X came back short: %r" % (off, rep))
        out += [int(body[i * 4:i * 4 + 4], 16) for i in range(PER)]
        off += PER
    return out[skip:skip + n]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("port")
    ap.add_argument("out", help="PNG to write, or - for none")
    ap.add_argument("--rect", nargs=4, type=int, metavar=("Y", "X", "W", "H"),
                    help="only this rectangle of the panel (default: all of it)")
    ap.add_argument("--text", action="store_true", help="also print the pixels as hex, row by row")
    a = ap.parse_args()

    y0, x0, w, h = a.rect if a.rect else (0, 0, W, H)
    if not (0 <= y0 and 0 <= x0 and w > 0 and h > 0 and y0 + h <= H and x0 + w <= W):
        raise SystemExit("--rect %d %d %d %d is not inside the %dx%d panel" % (y0, x0, w, h, W, H))

    r = fkcat.Radio(a.port)
    hello = r.ask("FK")
    if not hello.startswith("FK "):
        raise SystemExit("FK answered %r - is the patch flashed?" % hello)

    t0, rows = time.time(), []
    for y in range(y0, y0 + h):
        rows.append(read_px(r, y * W + x0, w))
        if h > 20 and (y - y0) % 20 == 19:
            print("  %d/%d rows  %.0fs" % (y - y0 + 1, h, time.time() - t0), file=sys.stderr, flush=True)

    if a.text:
        for i, row in enumerate(rows):
            print("%3d " % (y0 + i) + " ".join("%04X" % p for p in row))
    if a.out != "-":
        png(a.out, rows)
        print("%s  %dx%d at (%d,%d)  %.0fs" % (a.out, w, h, x0, y0, time.time() - t0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
