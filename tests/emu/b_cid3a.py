#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""b_cid3a.py - caller ID layer 3 step (a): what the stock firmware draws in DV elements 42/43, rect (76,20,26,12),
on the patched Frank image, under Menu 906 Background Color = Black and = White.

For each background: Menu 620 Digital Squelch Off / Code Squelch / Callsign Squelch on band A in DV (Frank on,
route Auto), then Code Squelch with a Frank mode picked (DMR) - the one thing m52 inferred instead of measuring.
Every row reads the element state array (0xC235A324 + band*0x6E + elem*2), the squelch byte
[0xC235D3C8 + band*20 + 0xC], the framebuffer of the rect, and takes a screenshot cid3a_* plus a 4x crop of the
rect into this repo's docs/journey/img/. Finally band B in DV with Code Squelch (m52 left band B unexercised).

    python3 tests/emu/b_cid3a.py [--image b]
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from bemu import Radio, FV, CLASS  # noqa: E402
from b_menu import leave_menu, menu  # noqa: E402
from b_badge import settings, to_dv, to_fm, pick, check, fails  # noqa: E402
import frankcfg  # noqa: E402

X, Y, W, H = 76, 20, 26, 12
ELEMS = 0xC235A324
CROPS = os.path.join(FV, "docs", "journey", "img")
SQ = {0: "off", 1: "code", 2: "callsign"}
log = []


def say(s):
    print(s, flush=True)
    log.append(s)


def elem(r, band, e):
    return int.from_bytes(r.xp(ELEMS + band * 0x6E + 2 * e, 2), "little")


def sqbyte(r, band):
    return r.xp(CLASS + 20 * band + 0xC, 1)[0]


def crop(png, name, band_y=Y):
    from PIL import Image
    im = Image.open(png).convert("RGB")
    c = im.crop((X * 2, band_y * 2, (X + W) * 2, (band_y + H) * 2)).resize((W * 4, H * 4), Image.NEAREST)
    out = os.path.join(CROPS, name + ".png")
    if os.path.exists(out):
        raise SystemExit(f"b_cid3a: {out} exists; not overwriting")
    c.save(out)
    return out


def region(r, y=Y):
    """Colours in the rect, and how many pixels differ from the top-left one (the background)."""
    px = [v for row in r.fb_rect(X, y, W, H) for v in row]
    bg = px[0]
    return bg, sorted({hex(v) for v in px}), sum(v != bg for v in px)


def set_dsq(r, want, band=0):
    """Menu 620 Digital Squelch -> Select Type = want (0 Off, 1 Code, 2 Callsign). The list opens on the value in
    force, so the steps are counted from the squelch byte (6/7/8)."""
    cur = sqbyte(r, band) - 6
    menu(r, "6", "2", "0")                              # opens the Select Type list itself (cid3a_menu620_select_type_list)
    for _ in range(abs(want - cur)):
        r.keys("DOWN" if want > cur else "UP", gap=0.8)
    r.keys("ENT", gap=1.5)
    leave_menu(r)
    time.sleep(4)
    r.settle()
    got = sqbyte(r, band)
    check(got == 6 + want, f"Menu 620 -> {SQ[want]}: squelch byte {got:#x} (want {6 + want:#x})")


def set_bg(r, white):
    menu(r, "9", "0", "6")
    r.keys("DOWN" if white else "UP", gap=0.8)
    r.keys("ENT", gap=1.5)
    leave_menu(r)
    time.sleep(4)
    r.settle()


def row(r, name, band=0, y=Y):
    e41, e42, e43 = (elem(r, band, e) for e in (41, 42, 43))
    bg, cols, n = region(r, y)
    png = r.shot(name)
    c = crop(png, name + "_x4", y)
    say(f"ROW {name}: band {band} sq byte {sqbyte(r, band):#04x} elem41 {e41:#06x} elem42 {e42:#06x} "
        f"elem43 {e43:#06x} | rect bg {bg:#06x} colours {cols} non-bg px {n} | {png} | {c}")
    return e42, e43, n


DISPMODE = 0xC235E2FC                                           # R8 2.2 step 4: element draws only while 0 or 6
CALL_GREEN = 0x5C89


def call_phase(r, white):
    """A received D-STAR call: while the stock call screen is up, who owns the rect, and would an element draw
    (the only way H1 is reached) be allowed at all?"""
    col = "white" if white else "black"
    if white:
        set_bg(r, True)
    base = [v for row in r.fb_rect(X, Y, W, H) for v in row]
    r.call(os.path.join(FV, "build", "st", "dstar_n0test.pcm"), seconds=2)
    seen = None
    t0 = time.time()
    while time.time() - t0 < 240:
        px = [v for row in r.fb_rect(X, Y, W, H) for v in row]
        n = sum(a != b for a, b in zip(px, base))
        say(f"POLL {time.time() - t0:5.0f}s rect changed px {n} green px {sum(v == CALL_GREEN for v in px)} "
            f"disp mode {r.xp(DISPMODE, 1)[0]:#04x} screen {r.xp(0xC235DB20, 1)[0]:#04x} pub {r.pub().get('recent_mode')}")
        if n > len(px) // 2:
            seen = time.time() - t0
            break
        time.sleep(3)
    say(f"INFO {col} call screen in the rect after {seen} s wall")
    for i in range(3):
        say(f"INFO {col} disp mode [0xC235E2FC] {r.xp(DISPMODE, 1)[0]:#04x} "
            f"screen [0xC235DB20] {r.xp(0xC235DB20, 1)[0]:#04x} elem43 {elem(r, 0, 43):#06x} "
            f"elem10 {elem(r, 0, 10):#06x}")
        time.sleep(1)
    row(r, f"cid3a_{col}_callscreen")
    r.squelch(False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default="b")
    ap.add_argument("--call", action="store_true", help="only the received-call phase")
    a = ap.parse_args()
    r = Radio(os.path.join(FV, "build", "emu", "cid3a" + ("c" if a.call else "")),
              os.path.join(FV, "build", "emu", f"flash.{a.image}.bin"))
    r.start()
    if a.call:
        try:
            r.power_on()
            to_dv(r, "boot")
            time.sleep(4)
            settings(r, frankcfg.build(True, True, 2, 0, 0), frankcfg.ext_defaults())
            r.settle()
            call_phase(r, True)
        finally:
            r.stop()
        return 0
    try:
        r.power_on()
        to_dv(r, "boot")
        time.sleep(4)
        settings(r, frankcfg.build(True, True, 2, 0, 0), frankcfg.ext_defaults())   # Frank on, as b_badge K1
        r.settle()
        for white in (False, True):
            col = "white" if white else "black"
            if white:
                set_bg(r, True)
            for v in (0, 1, 2):
                set_dsq(r, v)
                e42, e43, n = row(r, f"cid3a_{col}_dv_{SQ[v]}")
                want = {0: (0, 0), 1: (0, 2), 2: (2, 0)}[v]
                check((e42 & 6, e43 & 6) == want, f"{col} {SQ[v]}: elem42/43 state bits {(e42 & 6, e43 & 6)} "
                                                  f"want {want}")
                check((n == 0) == (v == 0), f"{col} {SQ[v]}: rect blank exactly when Off ({n} non-bg px)")
            # Frank mode: DMR picked, Code Squelch still on (m52's inference: Frank modes take the same line)
            set_dsq(r, 1)
            pick(r, 1)
            r.settle()
            say(f"INFO {col} DMR picked: band A {r.band(0)}")
            e42, e43, n = row(r, f"cid3a_{col}_dmr_code")
            check(e43 & 6 == 2 and n > 0, f"{col} DMR + Code Squelch: DCS shown (elem43 {e43:#x}, {n} px)")
            pick(r, 0)
            set_dsq(r, 0)
            e42, e43, n = row(r, f"cid3a_{col}_dmr_auto_off")
        # band B: band A back to FM, control to B, B to DV, Code Squelch on band B
        to_fm(r, "band B setup")
        r.keys("AB", gap=2)
        for _ in range(4):
            if r.band(1)["class"] == 3:
                break
            r.keys("MODE")
            time.sleep(4)
        say(f"INFO band B: {r.band(1)}")
        off = {yb: r.fb_rect(X, yb, W, H) for yb in (78, 119)}
        set_dsq(r, 1, band=1)
        on = {yb: r.fb_rect(X, yb, W, H) for yb in (78, 119)}
        diff = {yb: sum(a != b for ra, rb in zip(off[yb], on[yb]) for a, b in zip(ra, rb)) for yb in off}
        yb = max(diff, key=diff.get)
        say(f"INFO band B pixels changed by Code Squelch: y78 {diff[78]}, y119 {diff[119]} -> using y{yb}")
        row(r, "cid3a_white_bandB_code", band=1, y=yb)
        set_dsq(r, 0, band=1)
        row(r, "cid3a_white_bandB_off", band=1, y=yb)
        set_bg(r, False)                                 # leave the emulator flash as found (black)
    finally:
        r.stop()
    say("b_cid3a: " + ("ALL PASS" if not fails else f"{len(fails)} FAILED: {fails}"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
