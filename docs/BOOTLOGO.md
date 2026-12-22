# The boot logo: where it is, what it is, and how to replace it

Written 2026-12-15, from the V1.11 image and the emulator. Everything here was measured; the one thing that was
*not* found is in section 6 and is marked as such.

`docs/BUDGET.md` said a boot logo "lands in the IMAGE_DATA segment, separate from both [FVDDR and the ARM patch
region]" and therefore fits. That is right, and this file is the detail: the segment is self-describing, the
pictures in it are **PNG files**, and the splash can be swapped without moving a single other byte.

## 1. Two different pictures, and only one of them is the splash

A TH-D74 power-on shows two things in sequence, and they are not the same mechanism:

| | what it is | where it comes from |
|---|---|---|
| **The KENWOOD wordmark** | the first frame, ~1 s, black lettering with a red mark on white | **not found** — see section 6 |
| **The power-on splash** | the handheld beside the Earth, with the opening message (`HELLO !!`) over it | **picture 592** of the IMAGE DATA bank |

The emulator makes the order plain. On a radio with initialised settings the splash is on screen about a second
in, and the main screen follows; on a *first* boot with a blank settings store the firmware never gets that far
and sits on the wordmark, which is why TH-D74 chapters 4 and 5 call the wordmark "the logo".

**The splash is the one worth replacing**: it is what the owner sees at every normal power-on, and it is the one
in a format we can write.

## 2. The IMAGE DATA bank

Flash `0x600000`, CPU `0x60600000`, `0x60000` bytes (393,216). Updater segment 1, version `1.00.01.00`.

```
0x00     "1.00.01.00\0", then 0xFF to 0x20
0x20  u32 0x57800    bytes of the segment in use; the rest is erased
0x24  u32 1          unknown, preserved
0x28  u32 0x30       offset of the picture table
0x2C  u32 0x56C74    offset of the palette table (= the end of the picture blobs)
0x30  u32 x 848      picture offsets.  The first entry points at the table's own end, so the count is implied
         ...         each picture is a complete PNG file, padded with 0xFF to a 4-byte boundary
0x56C74 u32 x 18     palette offsets, the same self-describing trick, then a 0x0000 stop
         ...         each palette is little-endian RGB565, 4 to 128 entries
```

848 pictures, 18 palettes, **34,816 bytes of erased tail**. Thirty-seven distinct sizes. Every picture is
8-bit; 588 are colour type 0 (greyscale) and 260 are colour type 3 (palette). Nothing else appears.

**Colour type 0 means "palette index", not "grey".** The byte is an index and the colours come from one of the
18 shared palettes, chosen per draw by the blit descriptor's palette byte. Colour type 3 pictures carry their
own `PLTE` and that is what is used (section 3 shows why).

The four full-screen pictures:

| idx | offset | size | what |
|---|---|---|---|
| 341 | 0x014584 | 274 B, type 0 | the screen background: a gradient title bar over a flat field |
| 342 | 0x014698 | 258 B, type 0 | a flat field |
| **592** | **0x03AAFC** | **31,741 B, type 3** | **the power-on splash** — handheld and Earth |
| 593 | 0x0426FC | 32,026 B, type 3 | the satellite, the bank's other piece of artwork |

## 3. How a picture reaches the screen

| | |
|---|---|
| PNG decoder | libpng — its error strings are at `0xC00D9F60`, `Missing IHDR before IDAT` at `0xC00D90B0` |
| row → RGB565 | `0xC0078EE0`, with `0xC00B305E` packing R,G,B to a halfword |
| source formats it accepts | a byte in the decode context: **0** = 3 bytes/pixel RGB, **1** = 4 bytes/pixel RGBA, **2** = 1 byte/pixel through a firmware palette |
| blit | `0xC0078BE2`; descriptor `{base, _, _, stride, srcx, srcy, w, h, dst, dstx, dsty, 240, 180, mode, _, pal}` |
| transparent key | **0xF81F** (magenta), the literal at `0xC0078E20`; the blit skips any source halfword equal to it |
| framebuffer | `0xC22C7818`, 240 x 180, RGB565, stride 480 (`kw_fb_px` = `0xC00788C2`, already in `arm/patch/fv_stock.S`) |
| background layer | 8-bit indices at `0xC0D00000`, two pages 0xA8C0 apart (picture 341 decodes into page 0) |

A colour-type-3 picture is expanded by libpng to RGB before the converter sees it (the converter was caught on
its 3-bytes-per-pixel path with the splash on screen), so **a replacement's own PLTE is what is drawn**. That is
the whole reason an ordinary picture can be dropped in: no firmware palette has to be matched.

The splash's own path, read off a breakpoint on `0xC0078BE2` during a normal power-on:

```
BLIT base=c0d00000 stride=240 w=240 h=180 dst=c22c7818 dx=0 dy=0 mode=0 pal=8   <- the background
BLIT base=c0dbc490 stride=240 w=240 h=180 dst=c22c7818 dx=0 dy=0 mode=1 pal=0   <- the splash
```

`0xC0DBC490` is the 86,400-byte picture buffer the converter fills. Dumping it a second into a normal boot
gives picture 592 back, pixel for pixel.

## 4. Replacing in place

Every offset in the bank is absolute, so a picture that grew would move all 848 of them. `tools/fvlogo.py`
therefore only ever writes **inside a picture's existing slot** — its offset to the next one — and pads with
0xFF, which is exactly what Kenwood's own packer does. Nothing else moves, the diff is one picture wide, and
`verify` on the result re-reads the same table.

| slot | bytes | stock PNG | free |
|---|---|---|---|
| 592 | 31,744 | 31,741 | 3 |
| 593 | 32,028 | 32,026 | 2 |

The budget is the slot, not the segment, and 31 KB is a great deal for a logo. The splash
`tools/fvlogo.py make` draws is **999 bytes**; re-encoding Kenwood's own photograph at 128 colours comes to
26,699, so even photographic artwork fits with room to spare.

**Cost to the radio: zero.** No DSP bytes (`FVDDR` has 1,181 free and is untouched), no ARM patch bytes, no
code at all. The only thing that changes is `0x3AAFC`–`0x426FC` of segment 1.

## 5. The tool

```sh
tools/fvlogo.py list    SEG1.bin [--sizes]        the bank: pictures, palettes, free space
tools/fvlogo.py show    SEG1.bin 592              one picture's header, slot and headroom
tools/fvlogo.py extract SEG1.bin 592 -o stock.png the stock bytes, unchanged
tools/fvlogo.py extract SEG1.bin --all DIR        all 848
tools/fvlogo.py make    fv_splash.png             our own splash: no Pillow, no external font, no third-party mark
tools/fvlogo.py replace SEG1.bin 592 x.png -o OUT.bin          convert (Pillow) and splice
tools/fvlogo.py replace SEG1.bin 592 x.png --raw -o OUT.bin    splice an already-shaped PNG unchanged
tools/fvlogo.py verify  SEG1.bin                  re-parse, CRC every chunk, inflate every IDAT
```

`--flash` makes any of them work on a 32 MiB flash image instead, with segment 1 at `0x600000`, which is how
the emulator test below is built. `extract` then `replace --raw` restores a stock picture byte for byte — that
round trip was run and the flash came back identical.

`make` needs nothing installed: it draws the wordmark from `tools/fvbadge.py`'s glyphs (plus `A`, `E`, `V`,
which that font lacks), colours the five mode chips from the same `BADGES` table the on-screen badge uses, and
writes the PNG itself. The artwork is ours; there is no Kenwood or third-party mark in it.

**Verified in the emulator, which is the only thing that counts:**

```sh
tools/fvlogo.py make build/logo/fv_splash.png
tools/fvlogo.py replace FLASH.bin 592 build/logo/fv_splash.png --flash --raw -o FLASH.LOGO.bin
emu/hmp_run.py --flash FLASH.LOGO.bin "sleep 1" "screendump fv1.png" "sleep 10" "screendump fv12.png"
```

The splash comes up with the stock opening message drawn over it, and the radio goes on to its main screen:
`build/logo/emu_splash_frankenverter.png`, against `build/logo/emu_splash_stock.png`.

## 6. What is not known: the KENWOOD wordmark

The frame before the splash has **not** been located, and this section exists so nobody repeats the search.

What was ruled out, all by measurement:

* It is not one of the 848 pictures. The bank holds no 180 x 30 picture, and none of the four 240 x 180 ones is
  it.
* It is not a raw raster anywhere in the five flash segments. A pattern search over all 6.9 MB for the drawn
  row — 92 background and 88 ink pixels — at 1, 4, 8, 16 and 24 bits per pixel found one hit, and it was a
  coincidence inside code.
* It is not compressed in flash. Every zlib stream in all five segments was inflated; the only ones are the
  PNGs' own IDATs.
* It never exists as a raster in RAM. 64 MB of DDR, dumped at 1 s and at 3 s with the wordmark on screen,
  contains it in no bit depth.
* It does not go through the framebuffer at `0xC22C7818`: a watchpoint on a pixel inside a letter never fires
  on a first boot (it fires at once on a normal boot, for the splash).
* It does not go through libpng or the row converter: a breakpoint at `0xC0078EE0` is never reached on a first
  boot.
* The full-screen push `0xC00B27A0` (the one `emu/stock_lcd.py` exercises) is never reached either.

So the wordmark is produced by something earlier than the display task and is pushed to the panel without ever
being assembled — most likely row by row, from an encoding nobody has read, by the LCD bring-up itself. The
literals for the LCD bus (`0x64000000` command, `0x65000000` data) sit together at `0xC00E81E0`–`0xC00E81F4`,
which is where a next session should start.

**It is also not worth much.** The wordmark is on screen for about a second before the splash, and on a radio
with settings the owner barely sees it. The splash is the feature.

## 7. Not yet shipped

`tools/fvupdater.py` swaps the DSP segment and, with `--fw`, the FIRMWARE segment. It already *parses* the
IMAGE DATA segment (`img_seg` by `IMG_SA`) but has no option to replace it. Carrying a boot logo onto a radio
needs that option: a new segment image, its `CB`/`CA` recomputed as the 16-bit little-endian word sum, and
`FC = CB(FIRMWARE) + CA(IMAGE DATA) + CA(DSP)` re-added at `0x200062` — the formula fvupdater already
implements for the other two. `fvlogo.py` prints the segment's word sum after every change so the two can be
cross-checked. **That change has not been made**, and no updater has been built.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
