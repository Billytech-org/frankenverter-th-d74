#!/usr/bin/env python3
"""b_cwline.py - the decoded CW line on the screen, in the emulator, on real firmware.

WHAT THIS ADDS THAT tests/cwline_test.c CANNOT. The host test compiles arm/patch/fv_cwline.c and checks the
drawing RULES - 410 checks, seven mutants killed. What it cannot check is the half that belongs to Kenwood:
that posting element 49 actually reaches 0xC00764C4, that the firmware's erase runs first, that H1 is called
with our image id and our rectangle, and that the pixels land where the element table says. That is what this
file is for, and it is the half that has historically gone wrong (the badge, 2026-12-11).

THE STIMULUS IS POKED, AND SAYS SO. The emulator cannot produce CW audio for the detector - b_cwaudio.py
measured band B's detector stream at four orders of magnitude below FM's for the same injected chirp, which is
the whole reason the CWTAP build had to go to a real radio. So this file does not try. It writes a decoded line
straight into the ARM decoder's buffer and sets fv_cw_ready, which stands in for "the DSP decoded this", and
then lets every line of production code downstream of that run for real: the 100 ms tick, the band and
indicator-line gates, the TNC yield, kw_elem_post, the firmware's erase, H1, and the font.

The offset of the decoded line inside struct fv_cwrx is COMPUTED, by compiling src/fv_cwrx.h on the host, not
written down here. A hard-coded offset is a test that passes after the struct moves.

    python3 tests/emu/b_cwline.py [--image cwrx] [--suffix S]

Needs build/emu/flash.cwrx.bin (make build/emu/flash.cwrx.bin) - the CW-receiver DSP module plus the ARM patch,
with the CAT factory byte cleared.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from bemu import Radio, FV, IMG, arm_sym  # noqa: E402
import fvfont  # noqa: E402  (the same art the build generated arm/patch/fv_cwfont_data.h from)

# m54: the TNC indicator strip, analog table. Band A y 20; band B y 78 (variant 1) or 119 (variant 0).
STRIP_X, STRIP_W, STRIP_H = 166, 70, 12
BAND_Y = {0: 20, 1: 78}
TNC_BYTE = 0xC235DB44
KW_CLASS = lambda b: 0xC235D3C8 + 20 * b + 2
CLASS_CW = 6

MSG = "CQ DE N0TEST"                                   # never the owner's call: published runs use N0TEST
CHARS, CELL, PAD_X, PAD_Y = 11, 6, 2, 2                # fv_cwline.c's geometry, restated so a change is caught
fails = []


def expected_ink(text):
    """The (x, y) offsets inside the strip that fv_cwline.c must light for `text`, from the SAME art the build
    generated its font table from. This is the check that the glyphs, the 6 px cell, the two-pixel centring and
    the rectangle origin all agree - and it does not care what the text is, which matters here because the
    emulator's decoder produces text nobody chose (see the INFO in step 3)."""
    glyphs = fvfont.parse()
    want = set()
    for i, ch in enumerate(text[:CHARS]):
        if ch not in glyphs:
            ch = "*"
        cols = fvfont.columns(glyphs[ch])
        for cx in range(fvfont.W):
            for cy in range(fvfont.H):
                if cols[cx] >> cy & 1:
                    want.add((PAD_X + i * CELL + cx, PAD_Y + cy))
    return want


def check(c, what):
    print(("PASS " if c else "FAIL ") + what, flush=True)
    if not c:
        fails.append(what)


def line_offset():
    """offsetof(struct fv_cwrx, morse.line), compiled from the real header."""
    src = ('#include <stdio.h>\n#include <stddef.h>\n#include <stdint.h>\n'
           '#include "%s/src/fv_cwrx.h"\n'
           'int main(void){printf("%%zu %%zu\\n", offsetof(struct fv_cwrx, morse)'
           ' + offsetof(struct fv_morse_rx, line), sizeof(struct fv_cwrx));return 0;}\n' % FV)
    with tempfile.TemporaryDirectory() as d:
        c = os.path.join(d, "o.c")
        open(c, "w").write(src)
        subprocess.run(["cc", "-O0", c, "-o", os.path.join(d, "o")], check=True)
        out = subprocess.run([os.path.join(d, "o")], capture_output=True, text=True, check=True).stdout
    off, size = (int(x) for x in out.split())
    return off, size


def strip(r, band):
    return r.fb_rect(STRIP_X, BAND_Y[band], STRIP_W, STRIP_H)


def ink_at(px):
    """The (x, y) offsets that are not the background the firmware's erase left."""
    bg = px[0][0]
    return {(x, y) for y, row in enumerate(px) for x, v in enumerate(row) if v != bg}


def ink(px):
    """Pixels that are not the background the firmware's erase left. The background is whatever the corners
    are - read, not assumed, because the strip sits on the band line's own backdrop."""
    bg = px[0][0]
    return sum(1 for row in px for v in row if v != bg)


def flat(px):
    return tuple(v for row in px for v in row)


def say(r, text, off):
    """Put `text` in the ARM decoder's line and mark the decoder present, as a decode would."""
    base = arm_sym("fv_cw_rx", local=True)
    r.poke(base + off, text.encode("ascii") + b"\0")
    r.poke(arm_sym("fv_cw_ready"), b"\x01")


def to_cw(r, band, tries=8):
    """Band `band` into CW with the MODE key. Band B's cycle reaches CW five presses from FM (ch37)."""
    if band == 1:
        r.keys("AB")
    for _ in range(tries):
        if r.xp(KW_CLASS(band), 1)[0] == CLASS_CW:
            return True
        r.keys("MODE")
        time.sleep(1.0)
    return r.xp(KW_CLASS(band), 1)[0] == CLASS_CW


# The screenshots this gate OWNS. bemu.shot() refuses to overwrite, which is right - one chapter's
# images must not be clobbered by another's gate. But a gate that aborts half way through on its
# second run is useless, and a stale image from a FAILED run is worse than no image, so this gate
# clears its own names (and only its own) before it starts.
SHOTS = ["m54_emu_cw_blank", "m54_emu_cw_noise", "m54_emu_cw_line", "m54_emu_cw_yield",
         "m54_emu_cw_back"]


def clear_own_shots(tag):
    for name in SHOTS:
        out = os.path.join(IMG, name + tag + ".png")
        if os.path.exists(out):
            os.unlink(out)
            print(f"INFO cleared stale {out}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default="cwrx")
    ap.add_argument("--suffix", default="")
    a = ap.parse_args()
    tag = a.suffix
    clear_own_shots(tag)
    off, size = line_offset()
    print(f"INFO struct fv_cwrx is {size} B; the decoded line is at +{off}", flush=True)

    flash = os.path.join(FV, "build", "emu", f"flash.{a.image}.bin")
    if not os.path.exists(flash):
        raise SystemExit(f"b_cwline: {flash} is missing - make build/emu/flash.cwrx.bin")
    r = Radio(os.path.join(FV, "build", "emu", "cwline" + tag), flash)
    r.start()
    try:
        r.power_on()
        time.sleep(8)

        # 1. At rest the byte is the OFF SENTINEL, and it is above the 4..7 range. The whole feature is
        #    written around this value; if it is ever not 0x5F here, the yield test needs re-reading.
        tnc = r.xp(TNC_BYTE, 1)[0]
        check(tnc == 0x5F, f"the TNC byte at rest is 0x5F (the off sentinel, ABOVE 4..7), read 0x{tnc:02X}")

        # 2. Both bands FM, nothing decoded: Frank must not have touched either strip.
        a_rest, b_rest = flat(strip(r, 0)), flat(strip(r, 1))
        check(ink(strip(r, 0)) == 0, "band A's strip is untouched with both bands in FM")
        check(ink(strip(r, 1)) == 0, "band B's strip is untouched with both bands in FM")

        # 3. Band B into CW.
        check(to_cw(r, 1), "band B reaches CW with the MODE key")
        r.settle()
        time.sleep(4)
        noise = r.cstr(arm_sym("fv_cwl_drawn", local=True), 12)
        print(f"INFO with band B in CW and NO signal, the strip shows {noise!r}", flush=True)
        print("INFO   The emulator carries no CW audio to the detector (b_cwaudio.py: band B's detector stream",
              flush=True)
        print("INFO   is four orders of magnitude below FM's for the same chirp), so the Goertzel runs on",
              flush=True)
        print("INFO   near-silence and the slicer turned a burst of it into these dits. It then STOPS: the DSP's",
              flush=True)
        print("INFO   window counter does not advance any further, and this line is byte-identical over seconds",
              flush=True)
        print("INFO   with the squelch open or closed (probed 2026-12-16). A hardware CW reader does decode noise",
              flush=True)
        print("INFO   as dits. THE REAL RADIO ANSWERED THIS ON 2026-12-16 AND THE ANSWER WAS NOT DITS: with the",
              flush=True)
        print("INFO   squelch open its slicer LATCHED key-down and froze the line at the first thing it decoded",
              flush=True)
        print("INFO   (docs/CW.md 3.7). So the emulator's dits are an emulator artefact of near-silence, and what",
              flush=True)
        print("INFO   the radio needed was not a signal gate but the stuck-mark watchdog in src/fv_cwrx.h.",
              flush=True)
        r.shot("m54_emu_cw_noise" + tag)

        # 4+5. A decoded line of OUR choosing, and its pixels.
        #
        #    THE POKE STAYS PUT, which was worth measuring rather than assuming: the emulator's detector decodes
        #    a short burst of noise early in the run and then stops, and a poked line then survives unchanged for
        #    as long as you care to watch it (probed 2026-12-16 - the line was byte-identical over 3 s with band
        #    B's squelch open AND closed, and a poked line was still there 4 s later). So there is no race here.
        #    Three earlier versions of this check were written to beat one, with sleeps and freezes, and all they
        #    ever proved was that the harness was looking in the wrong place: what was actually wrong was the
        #    FEATURE - a text change with the strip already up posted state 1 over state 1, which the display
        #    task deduplicates away, so the glass froze at the first line it ever drew. cwl_posts went 1 -> 44
        #    while cwl_draws stayed at 1. That is now fixed (erase, then draw) and THIS is the check that fails
        #    if it regresses, with tests/cwline_test.c check 8 as its host-side twin.
        #
        #    The pixel comparison lives here, on OUR text, because 'Q DE N0TEST' exercises eight distinct glyphs
        #    including a digit and a zero; the noise line would only ever prove 'E' and a space.
        say(r, MSG, off)
        got = None
        for _ in range(20):
            time.sleep(0.3)                        # one fv_cwline_tick is 20 x 5 ms = 100 ms
            d = r.cstr(arm_sym("fv_cwl_drawn", local=True), 12)
            if d == MSG[-11:]:
                got = d
                break
        check(got == MSG[-11:], f"H1 recorded drawing {MSG[-11:]!r} (last read {got!r}) - "
                                f"a text change with the strip ALREADY UP reaches the glass")
        posts, draws = (r.astat()[k] for k in ("cwl_posts", "cwl_draws"))
        check(draws >= 2, f"and it drew: cwl_draws {draws} after {posts} posts - a post count that climbs "
                          f"while the draw count stands still is the deduplicated-post bug")
        bandv = r.xp(arm_sym("fv_cwl_band", local=True), 1)[0]
        check(bandv == 1, f"and it recorded band {bandv}, want 1")
        check(ink(strip(r, 0)) == 0, "and band A's strip stays clean")

        # THE PIXELS, against the font the build generated its table from. fv_cwl_drawn is written by H1 itself -
        # by the draw LANDING, not by the decision - so this compares the hook's own account of what it drew with
        # what is on the glass, glyph by glyph. Both reads happen with the machine STOPPED: the decoder is quiet
        # in this emulator, but this comparison must not depend on that being true.
        r.cmd("stop")
        try:
            px = strip(r, 1)
            drawn = r.cstr(arm_sym("fv_cwl_drawn", local=True), 12)
        finally:
            r.cmd("cont")
        want = expected_ink(drawn)
        have = ink_at(px)
        check(have == want,
              f"the strip's pixels are exactly the font's rendering of {drawn!r} "
              f"({len(have)} lit, {len(want)} wanted, {len(have ^ want)} differ)")
        r.shot("m54_emu_cw_line" + tag)

        # 6. Every ink pixel inside the rectangle. A glyph that runs over is a glyph in someone else's box,
        #    and the band line is crowded - the next element to the left ends at x 150.
        wide = r.fb_rect(STRIP_X - 16, BAND_Y[1], STRIP_W + 16, STRIP_H)
        left = sum(1 for row in wide for v in row[:16] if v != wide[0][0])
        check(left == 0, f"{left} ink pixels in the 16 px that belong to nobody at x 150..166")

        # 7. THE YIELD. APRS on: the stock indicator must come back, and it must be the STOCK pixels.
        r.keys("F", "5")
        r.settle()
        tnc = r.xp(TNC_BYTE, 1)[0]
        check(tnc == 4, f"F + [5 LIST] puts the TNC byte at 4 (APRS 1200), read 0x{tnc:02X}")
        aprs = strip(r, 0)
        check(ink(aprs) > 0, "the stock APRS indicator draws on band A")
        t0 = time.time()
        while time.time() - t0 < 20 and ink(strip(r, 1)) != 0:
            time.sleep(1)
        check(ink(strip(r, 1)) == 0, "and Frank has given band B's strip back - blank, not overdrawn")
        r.shot("m54_emu_cw_yield" + tag)

        # 8. Off again: the line must come back by itself, with no key press but the TNC's own.
        r.keys("F", "5")      # -> KISS
        r.settle()
        r.keys("F", "5")      # -> off
        r.settle()
        tnc = r.xp(TNC_BYTE, 1)[0]
        check(tnc not in (4, 5, 6, 7), f"the TNC is off again (byte 0x{tnc:02X})")
        t0 = time.time()
        while time.time() - t0 < 25 and ink(strip(r, 1)) == 0:
            time.sleep(1)
        check(ink(strip(r, 1)) > 0, "the CW line returns on its own once the TNC is off")
        r.shot("m54_emu_cw_back" + tag)

        # 9. Out of CW: the strip is handed back and left exactly as it was found.
        r.keys("MODE")
        r.settle()
        t0 = time.time()
        while time.time() - t0 < 20 and ink(strip(r, 1)) != 0:
            time.sleep(1)
        check(flat(strip(r, 1)) == b_rest, "leaving CW restores band B's strip to the pixels it started with")
        check(r.cstr(arm_sym("fv_cwl_drawn", local=True), 12) == "", "and the hook's shadow is cleared with it")
        check(flat(strip(r, 0)) == a_rest, "and band A's strip was never different from its starting pixels")
    finally:
        r.stop()
    print(("FAILED: " + "; ".join(fails)) if fails else "b_cwline: all checks passed", flush=True)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
