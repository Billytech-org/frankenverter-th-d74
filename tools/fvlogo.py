#!/usr/bin/env python3
"""fvlogo.py - the TH-D74's picture bank (flash segment 1, IMAGE DATA): list it, take pictures out, put new
ones in.  The power-on splash lives here, so this is how a FrankenVerter boot logo is made.

    python3 tools/fvlogo.py list   SEG1.bin                      the 848 pictures, the 18 palettes, the free space
    python3 tools/fvlogo.py list   FLASH.bin --flash             same, reading segment 1 out of a 32 MiB image
    python3 tools/fvlogo.py show   SEG1.bin 592                   one picture's header, slot and headroom
    python3 tools/fvlogo.py extract SEG1.bin 592 -o stock592.png  the stock bytes, unchanged (for restoring)
    python3 tools/fvlogo.py extract SEG1.bin --all DIR            all 848, as NNN.png
    python3 tools/fvlogo.py replace SEG1.bin 592 mylogo.png -o OUT.bin      convert and splice
    python3 tools/fvlogo.py replace FLASH.bin 592 x.png --flash -o OUT.bin  ... into a flash image
    python3 tools/fvlogo.py replace SEG1.bin 592 stock592.png --raw -o OUT.bin   restore, byte for byte
    python3 tools/fvlogo.py verify SEG1.bin                       re-parse everything and check it
    python3 tools/fvlogo.py make   OUT.png                        draw the FrankenVerter splash (no Pillow)

`make` needs nothing installed: it draws its own artwork from the glyphs in tools/fvbadge.py and writes the
PNG itself, in exactly the shape the bank uses, so `replace --raw` can splice it.  `replace` of any *other*
picture - a photograph, a drawing - needs Pillow to resize and quantise it.

## The bank (read out of V1.11 on 2026-12-15; nothing here was assumed)

Flash 0x600000, CPU 0x60600000, 0x60000 bytes.  It is self-describing:

    0x00  "1.00.01.00\\0" then 0xFF to 0x20          the version the updater's VA record carries
    0x20  u32  0x57800   bytes of the segment in use (the rest is erased)
    0x24  u32  1         unknown; preserved
    0x28  u32  0x30      offset of the picture table
    0x2C  u32  0x56C74   offset of the palette table (= the end of the picture blobs)
    0x30  u32 x 848      picture offsets; the first one is the table's own end, so the count is implied
          ...            each picture is a complete PNG file, padded with 0xFF to a 4-byte boundary
    0x56C74 u32 x 18     palette offsets, same self-describing trick, then a 0x0000 stop
          ...            each palette is little-endian RGB565, 4 to 128 entries

Pictures are **PNG**: 588 are 8-bit greyscale (colour type 0) whose "grey" is an index into one of those 18
palettes - which palette is chosen per draw, by the blit descriptor's palette byte - and 260 are 8-bit
palettised (colour type 3) carrying their own PLTE.  No other colour type or bit depth appears.  The firmware
decodes them with libpng (its error strings are at 0xC00D9F60) into a row buffer near 0xC22DF000, then
0xC0078EE0 packs each row to RGB565 (0xC00B305E does the packing) into a picture buffer, and 0xC0078BE2 blits
that buffer to the framebuffer at 0xC22C7818.  **0xF81F (magenta) is the transparent key** - the blit skips any
source halfword equal to it (the literal is at 0xC0078E20) - so keep it out of a picture that should be solid.

The power-on splash is **picture 592**, 240 x 180, the handheld beside the Earth; **593** is the satellite.
They are the only two full-screen pieces of artwork in the bank (341 and 342 are also 240 x 180 but are the
plain screen backgrounds).  On a normal power-on the firmware blits 592 full-screen and draws the opening
message over it; the emulator shows it about a second in.

**This does not touch the KENWOOD wordmark** that the radio shows before the splash on a cold boot.  That one is
not in this bank and has not been found; docs/BOOTLOGO.md section 6 lists what was ruled out, so that
search is not run twice.

## Replacing in place, and why

Every offset in the bank is absolute, so growing a picture would move all 848 of them.  This tool therefore only
ever writes **inside a picture's existing slot** (its offset to the next one) and pads with 0xFF, exactly as
Kenwood's own packer does.  Nothing else in the segment moves, the diff is one picture wide, and `verify` on the
result reads the same table.  Picture 592's slot is 31,744 bytes and 593's is 32,028, which is a great deal of
room for a logo: the budget is the slot, not the segment.

The segment itself is Kenwood firmware.  Inputs and outputs stay out of git - build/ only.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import struct
import sys
import zlib

SEG_FLASH = 0x600000                            # segment 1 in a 32 MiB flash image
SEG_LEN = 0x60000
HDR = 0x20                                      # the four header words start here
PNG_SIG = b"\x89PNG\r\n\x1a\n"
TRANSPARENT = 0xF81F                            # the blit's key colour (0xC0078E20)
SPLASH, SPLASH_ALT = 592, 593                   # the power-on splash and the satellite
PAD = b"\xff"


def fail(msg):
    """Exit 1 with the message on stderr.  The message travels in the exception, so a caller that imports this
    module (tools/fvupdater.py) can catch it and report it as its own refusal."""
    raise SystemExit(f"fvlogo: {msg}")


def sum16(b):
    """The updater's segment check: 16-bit little-endian word sum (tools/fvseg.py)."""
    if len(b) & 1:
        b += PAD
    return sum(struct.unpack(f"<{len(b) // 2}H", b)) & 0xFFFF


# ---------------------------------------------------------------- the bank

class Bank:
    """A parsed IMAGE DATA segment.  `data` is the segment's bytes; `base` is where it sat in the file it came
    from (0 for a segment file, 0x600000 for a flash image), so a write can be put back in the right place."""

    def __init__(self, data, base=0, origin="<segment>"):
        if len(data) != SEG_LEN:
            fail(f"{origin}: expected {SEG_LEN} bytes of IMAGE DATA, got {len(data)}")
        self.data, self.base, self.origin = bytearray(data), base, origin
        self.version = data[:data.find(b"\0", 0, 0x20)].decode("ascii", "replace")
        self.used, self.one, self.itab, self.ptab = struct.unpack_from("<4I", data, HDR)
        if self.itab != HDR + 0x10:
            fail(f"{origin}: picture table at 0x{self.itab:X}, expected 0x{HDR + 0x10:X}")
        if not (self.itab < self.ptab <= self.used <= SEG_LEN):
            fail(f"{origin}: header words out of order (used 0x{self.used:X}, palettes 0x{self.ptab:X})")
        self.images = self._table(self.itab)
        self.palettes = self._table(self.ptab)
        if self.images[0] != self.itab + 4 * len(self.images):
            fail(f"{origin}: the picture table does not end where its first entry points")

    def _table(self, off):
        first = struct.unpack_from("<I", self.data, off)[0]
        if not (off < first <= SEG_LEN) or (first - off) % 4:
            fail(f"{self.origin}: bad table at 0x{off:X} (first entry 0x{first:X})")
        n = (first - off) // 4
        t = list(struct.unpack_from(f"<{n}I", self.data, off))
        for i in range(n - 1):
            if t[i] >= t[i + 1]:
                fail(f"{self.origin}: table at 0x{off:X} is not ascending at entry {i}")
        return t

    def slot(self, idx):
        """(offset, end) of picture idx: everything up to the next picture, or up to the palette table."""
        if not 0 <= idx < len(self.images):
            fail(f"picture {idx} is outside 0..{len(self.images) - 1}")
        off = self.images[idx]
        end = self.images[idx + 1] if idx + 1 < len(self.images) else self.ptab
        return off, end

    def blob(self, idx):
        """The picture's own bytes, without the slot's 0xFF padding."""
        off, end = self.slot(idx)
        return bytes(self.data[off:off + png_len(self.data, off, end, f"picture {idx}")])

    def info(self, idx):
        off, end = self.slot(idx)
        w, h, bd, ct = struct.unpack_from(">IIBB", self.data, off + 16)
        return dict(idx=idx, off=off, end=end, slot=end - off, size=len(self.blob(idx)),
                    w=w, h=h, depth=bd, colour=ct)

    def put(self, idx, png):
        off, end = self.slot(idx)
        if len(png) > end - off:
            fail(f"picture {idx}: {len(png)} bytes do not fit its {end - off}-byte slot "
                 f"(reduce --colors, or pick a simpler picture)")
        self.data[off:end] = png + PAD * (end - off - len(png))


def png_len(data, off, end, what):
    """Length of the PNG at off, walking its chunks.  Refuses anything that is not one complete PNG."""
    if bytes(data[off:off + 8]) != PNG_SIG:
        fail(f"{what}: no PNG signature at 0x{off:X}")
    p = off + 8
    while True:
        if p + 8 > end:
            fail(f"{what}: ran off the end of the slot at 0x{p:X}")
        n, kind = struct.unpack_from(">I4s", data, p)
        p += 12 + n
        if p > end:
            fail(f"{what}: chunk {kind.decode('ascii', 'replace')} overruns the slot")
        if kind == b"IEND":
            return p - off


# ---------------------------------------------------------------- reading a file

def load(path, flash):
    raw = open(path, "rb").read()
    if flash:
        if len(raw) < SEG_FLASH + SEG_LEN:
            fail(f"{path}: {len(raw)} bytes is not a flash image")
        return Bank(raw[SEG_FLASH:SEG_FLASH + SEG_LEN], SEG_FLASH, path), raw
    return Bank(raw, 0, path), raw


def save(out, bank, whole, flash):
    if flash:
        body = bytearray(whole)
        body[SEG_FLASH:SEG_FLASH + SEG_LEN] = bank.data
    else:
        body = bank.data
    tmp = out + ".tmp"
    with open(tmp, "wb") as f:
        f.write(body)
    os.replace(tmp, out)


# ---------------------------------------------------------------- making a picture

def strip(png):
    """Keep only the chunks libpng needs: IHDR, PLTE, IDAT, IEND.  Saves bytes and removes anything a decoder
    in a radio has never been asked to parse."""
    keep, p, out = {b"IHDR", b"PLTE", b"IDAT", b"IEND"}, 8, bytearray(PNG_SIG)
    while p < len(png):
        n, kind = struct.unpack_from(">I4s", png, p)
        if kind in keep:
            out += png[p:p + 12 + n]
        p += 12 + n
    return bytes(out)


def encode(path, w, h, colors, fit, level):
    """An ordinary picture -> one 8-bit palettised PNG the size the slot expects."""
    try:
        from PIL import Image
    except ImportError:
        fail("converting a picture needs Pillow (list/extract/verify do not)")
    im = Image.open(path).convert("RGB")
    if im.size != (w, h):
        if fit == "stretch":
            im = im.resize((w, h), Image.LANCZOS)
        else:
            s = max(w / im.width, h / im.height) if fit == "cover" else min(w / im.width, h / im.height)
            r = im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.LANCZOS)
            canvas = Image.new("RGB", (w, h), (0, 0, 0))
            canvas.paste(r, ((w - r.width) // 2, (h - r.height) // 2))
            im = canvas
    q = im.quantize(colors=colors, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG)
    pal = q.getpalette()[:3 * colors]
    for i in range(0, len(pal), 3):                             # never hand the blit its transparent key
        if ((pal[i] >> 3) << 11 | (pal[i + 1] >> 2) << 5 | pal[i + 2] >> 3) == TRANSPARENT:
            pal[i + 1] = min(255, pal[i + 1] + 8)
    q.putpalette(pal)
    import io
    buf = io.BytesIO()
    q.save(buf, "PNG", optimize=True, compress_level=level)
    return strip(buf.getvalue())


# ---------------------------------------------------------------- our own artwork

# Three letters tools/fvbadge.py's font does not have; the rest of the alphabet comes from it, so the splash and
# the mode badges on the main screen are drawn with the same strokes.  Original, like everything in that file:
# there is no Kenwood or third-party mark anywhere in this picture.
EXTRA = {
    "A": [".####.", "######", "##..##", "##..##", "######", "######", "##..##", "##..##"],
    "E": ["######", "######", "##....", "#####.", "#####.", "##....", "######", "######"],
    "V": ["##..##", "##..##", "##..##", "##..##", "##..##", ".####.", ".####.", "..##.."],
}
WORDMARK = "FRANKENVERTER"
MODES = ["DMR", "P25", "NXD", "YSF", "M17"]                     # the badge names, as fvbadge.py draws them


def glyphs():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import fvbadge                                              # its FONT is the radio's badge lettering
    f = dict(fvbadge.FONT)
    f.update(EXTRA)
    return f, [fill for _, fill, _ in fvbadge.BADGES[1:6]]      # DMR..M17 fills, RGB565


def rgb565_to_rgb(v):
    r, g, b = (v >> 11) & 31, (v >> 5) & 63, v & 31
    return (r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2)


class Canvas:
    """An 8-bit indexed picture that allocates its palette as it is drawn."""

    def __init__(self, w, h):
        self.w, self.h, self.pal, self.rows = w, h, [], [bytearray(w) for _ in range(h)]

    def ink(self, rgb):
        if rgb not in self.pal:
            if len(self.pal) >= 256:
                fail("the splash wants more than 256 colours")
            self.pal.append(rgb)
        return self.pal.index(rgb)

    def px(self, x, y, i):
        if 0 <= x < self.w and 0 <= y < self.h:
            self.rows[y][x] = i

    def rect(self, x, y, w, h, i):
        for yy in range(y, y + h):
            for xx in range(x, x + w):
                self.px(xx, yy, i)

    def text(self, font, s, x, y, scale, i, gap=1):
        for ch in s:
            g = font.get(ch)
            if g is None:
                fail(f"no glyph for {ch!r}")
            for r, line in enumerate(g):
                for c, p in enumerate(line):
                    if p == "#":
                        self.rect(x + c * scale, y + r * scale, scale, scale, i)
            x += (len(g[0]) + gap) * scale
        return x

    def width(self, font, s, scale, gap=1):
        return sum((len(font[c][0]) + gap) * scale for c in s) - gap * scale

    def png(self, level=9):
        raw = b"".join(b"\0" + bytes(r) for r in self.rows)
        plte = b"".join(bytes(c) for c in self.pal)
        out = bytearray(PNG_SIG)
        for kind, body in ((b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 3, 0, 0, 0)),
                           (b"PLTE", plte),
                           (b"IDAT", zlib.compress(raw, level)),
                           (b"IEND", b"")):
            out += struct.pack(">I", len(body)) + kind + body
            out += struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
        return bytes(out)


def splash(w=240, h=180, steps=48):
    """The FrankenVerter power-on splash: a deep-blue fall to black, the wordmark, and the five modes."""
    font, fills = glyphs()
    c = Canvas(w, h)
    for s in range(steps):                                      # background, top to bottom
        t = s / (steps - 1)
        col = (round(4 + 10 * (1 - t) ** 2), round(8 + 22 * (1 - t) ** 2), round(20 + 64 * (1 - t) ** 2))
        c.rect(0, round(s * h / steps), w, round((s + 1) * h / steps) - round(s * h / steps), c.ink(col))
    white, rule = c.ink((247, 247, 247)), c.ink((60, 110, 190))
    scale = 2
    tw = c.width(font, WORDMARK, scale)
    while tw > w - 8 and scale > 1:
        scale -= 1
        tw = c.width(font, WORDMARK, scale)
    ty = h // 2 - 8 * scale // 2 - 8
    c.text(font, WORDMARK, (w - tw) // 2, ty, scale, white)
    c.rect((w - tw) // 2, ty + 8 * scale + 5, tw, 2, rule)       # a rule the width of the word
    pad, gap = 3, 4                                             # the five modes, each in its own colour
    widths = [c.width(font, m, 1) + 2 * pad for m in MODES]
    x = (w - sum(widths) - gap * (len(MODES) - 1)) // 2
    y = ty + 8 * scale + 18
    for m, bw, fill in zip(MODES, widths, fills):
        box = c.ink(rgb565_to_rgb(fill))
        c.rect(x, y - 2, bw, 12, box)
        c.rect(x, y - 2, bw, 1, box)
        c.text(font, m, x + pad, y, 1, c.ink((255, 255, 255)) if sum(rgb565_to_rgb(fill)) < 420 else c.ink((0, 0, 0)))
        x += bw + gap
    return c


# ---------------------------------------------------------------- commands


def cmd_make(a):
    w, h = (int(v) for v in a.size.lower().split("x"))
    c = splash(w, h)
    png = c.png(a.level)
    open(a.output, "wb").write(png)
    print(f"{w} x {h}, {len(c.pal)} colours, {len(png)} B -> {a.output}")
    print(f"  splice it with: tools/fvlogo.py replace SEG1.bin {SPLASH} {a.output} --raw -o OUT.bin")
    return 0

def cmd_list(a):
    bank, _ = load(a.segment, a.flash)
    print(f"{bank.origin}: version {bank.version}, {len(bank.images)} pictures, {len(bank.palettes)} palettes")
    print(f"  used 0x{bank.used:X}, pictures 0x{bank.itab:X}-0x{bank.ptab:X}, palettes 0x{bank.ptab:X}-"
          f"0x{bank.used:X}, erased tail {SEG_LEN - bank.used} B")
    if a.sizes:
        sizes = {}
        for i in range(len(bank.images)):
            n = bank.info(i)
            sizes.setdefault((n["w"], n["h"], n["colour"]), []).append(i)
        for k in sorted(sizes, key=lambda k: -k[0] * k[1]):
            w, h, ct = k
            v = sizes[k]
            print(f"  {w:3d} x {h:3d}  type {ct}  {len(v):3d} picture(s): "
                  f"{', '.join(str(i) for i in v[:8])}{' ...' if len(v) > 8 else ''}")
        return 0
    for i in range(len(bank.images)):
        n = bank.info(i)
        tag = "  <- power-on splash" if i == SPLASH else ("  <- satellite" if i == SPLASH_ALT else "")
        print(f"  {i:4d} 0x{n['off']:06X} {n['w']:3d}x{n['h']:<3d} depth {n['depth']} type {n['colour']} "
              f"{n['size']:6d} B in a {n['slot']:6d} B slot{tag}")
    return 0


def cmd_show(a):
    bank, _ = load(a.segment, a.flash)
    n = bank.info(a.index)
    print(f"picture {a.index}: {n['w']} x {n['h']}, bit depth {n['depth']}, colour type {n['colour']}")
    print(f"  bytes   0x{n['off']:06X} (CPU 0x{0x60600000 + n['off']:08X}), {n['size']} B of PNG")
    print(f"  slot    0x{n['off']:06X}-0x{n['end']:06X} = {n['slot']} B, headroom {n['slot'] - n['size']} B")
    print(f"  segment check (16-bit word sum) 0x{sum16(bytes(bank.data)):04X}")
    return 0


def cmd_extract(a):
    bank, _ = load(a.segment, a.flash)
    if a.all:
        os.makedirs(a.all, exist_ok=True)
        for i in range(len(bank.images)):
            open(os.path.join(a.all, f"{i:03d}.png"), "wb").write(bank.blob(i))
        print(f"wrote {len(bank.images)} pictures to {a.all}")
        return 0
    if a.index is None or not a.output:
        fail("extract needs an index and -o OUT.png, or --all DIR")
    blob = bank.blob(a.index)
    open(a.output, "wb").write(blob)
    n = bank.info(a.index)
    print(f"picture {a.index} ({n['w']}x{n['h']}, type {n['colour']}, {len(blob)} B) -> {a.output}")
    return 0


def cmd_replace(a):
    bank, whole = load(a.segment, a.flash)
    if not a.output:
        fail("replace needs -o OUT")
    if os.path.abspath(a.output) == os.path.abspath(a.segment):
        fail("refusing to write over the input")
    n = bank.info(a.index)
    before = bank.blob(a.index)
    if a.raw:
        png = open(a.picture, "rb").read()
        off, end = bank.slot(a.index)
        png = png[:png_len(png + PAD * 16, 0, len(png) + 16, a.picture)]
        w, h, bd, ct = struct.unpack_from(">IIBB", png, 16)
        if (w, h) != (n["w"], n["h"]):
            fail(f"{a.picture} is {w}x{h}; picture {a.index} is {n['w']}x{n['h']}")
    else:
        png = encode(a.picture, n["w"], n["h"], a.colors, a.fit, a.level)
    bank.put(a.index, png)
    Bank(bytes(bank.data), bank.base, "the result")             # it must still parse
    save(a.output, bank, whole, a.flash)
    off, end = bank.slot(a.index)
    print(f"picture {a.index}: {len(before)} B -> {len(png)} B in its {end - off} B slot "
          f"({end - off - len(png)} B of 0xFF padding)")
    print(f"  only 0x{off:06X}-0x{end:06X} changed; segment check 0x{sum16(bytes(bank.data)):04X} "
          f"(was 0x{sum16(bytes(load(a.segment, a.flash)[0].data)):04X})")
    print(f"wrote {a.output}")
    return 0


def problems(bank):
    """Everything `verify` checks, as a list of messages; empty means the bank is sound.  Bank() has already
    checked the header words and both tables by the time this runs."""
    bad = []
    for i in range(len(bank.images)):
        off, end = bank.slot(i)
        n = bank.info(i)
        if n["depth"] != 8 or n["colour"] not in (0, 3):
            bad.append(f"picture {i}: depth {n['depth']} colour type {n['colour']} - not a shape the stock bank uses")
        if (off + n["size"] + 3) // 4 * 4 > end:
            bad.append(f"picture {i}: no room for 4-byte alignment padding")
        if any(b != 0xFF for b in bank.data[off + n["size"]:end]):
            bad.append(f"picture {i}: slot padding is not 0xFF")
        try:
            idat = b""
            p = off + 8
            while p < off + n["size"]:
                ln, kind = struct.unpack_from(">I4s", bank.data, p)
                body = bytes(bank.data[p + 8:p + 8 + ln])
                if zlib.crc32(kind + body) & 0xFFFFFFFF != struct.unpack_from(">I", bank.data, p + 8 + ln)[0]:
                    raise ValueError(f"CRC of {kind.decode('ascii', 'replace')}")
                if kind == b"IDAT":
                    idat += body
                p += 12 + ln
            zlib.decompress(idat)
        except Exception as e:                                  # noqa: BLE001 - any failure is a failure
            bad.append(f"picture {i}: {e}")
    if any(b != 0xFF for b in bank.data[bank.used:]):
        bad.append(f"the tail past 0x{bank.used:X} is not erased")
    return bad


def cmd_verify(a):
    bank, _ = load(a.segment, a.flash)
    bad = problems(bank)
    for msg in bad:
        print(f"  {msg}")
    print(f"{bank.origin}: {len(bank.images)} pictures, {len(bank.palettes)} palettes, "
          f"{'OK' if not bad else str(len(bad)) + ' problem(s)'}")
    print(f"  segment check (16-bit word sum) 0x{sum16(bytes(bank.data)):04X}")
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def seg(p):
        p.add_argument("segment")
        p.add_argument("--flash", action="store_true",
                       help="the file is a 32 MiB flash image; segment 1 is at 0x600000 inside it")
        return p

    p = seg(sub.add_parser("list", help="every picture, or --sizes for the shapes"))
    p.add_argument("--sizes", action="store_true")
    p.set_defaults(fn=cmd_list)

    p = seg(sub.add_parser("show", help="one picture's header, slot and headroom"))
    p.add_argument("index", type=int, nargs="?", default=SPLASH)
    p.set_defaults(fn=cmd_show)

    p = seg(sub.add_parser("extract", help="a picture's stock bytes, or --all of them"))
    p.add_argument("index", type=int, nargs="?")
    p.add_argument("-o", "--output")
    p.add_argument("--all", metavar="DIR")
    p.set_defaults(fn=cmd_extract)

    p = seg(sub.add_parser("replace", help="convert a picture and splice it into a slot"))
    p.add_argument("index", type=int)
    p.add_argument("picture")
    p.add_argument("-o", "--output", required=True)
    p.add_argument("--colors", type=int, default=128, help="palette entries, 2-256 (default 128, as the stock "
                                                           "splash)")
    p.add_argument("--fit", choices=("cover", "contain", "stretch"), default="cover")
    p.add_argument("--level", type=int, default=9, help="zlib level")
    p.add_argument("--raw", action="store_true", help="the input is already a stock-shaped PNG: splice it "
                                                      "unchanged (this is how a stock picture is restored)")
    p.set_defaults(fn=cmd_replace)

    p = seg(sub.add_parser("verify", help="re-parse the bank and check every picture"))
    p.set_defaults(fn=cmd_verify)

    p = sub.add_parser("make", help="draw the FrankenVerter splash (original artwork, no Pillow)")
    p.set_defaults(flash=False)
    p.add_argument("output")
    p.add_argument("--size", default="240x180")
    p.add_argument("--level", type=int, default=9)
    p.set_defaults(fn=cmd_make)

    a = ap.parse_args(argv)
    if getattr(a, "colors", 128) and not 2 <= getattr(a, "colors", 128) <= 256:
        fail("--colors must be 2..256")
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
