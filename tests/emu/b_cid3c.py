#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""b_cid3c.py - caller ID layer 3 step (c): the caller's country in DV elements 42/43's box, (76,20,26,12), on
band A, under the owner's conditions (docs/CALLERID_ELEMENTS.md "Owner decision", arm/patch/fv_flag.c).

Rows, on Menu 906 Black and then White:
  * a DMR call from a US id (3112345 -> MCC 311) -> the US flag, pixel for pixel against tools/fvflag.py;
  * a DMR call from a German id (2621234, a flag) and a British one (2341234, letters only: GB);
  * a second call arriving while a flag is up -> the stock received-call screen owns the box (no flag drawn on it);
  * the recent-call window over -> the box is blank background again;
  * Menu 620 Code / Callsign with a call -> the stock DCS / CCS, no flag; and Code switched on with the flag up
    -> the flag yields and DCS is drawn.
Every row reads the framebuffer of the box, the element states, the squelch byte and the patch's own fv_flag
state, takes a screenshot cid3c_* (TH-D74 journey images) and a 4x crop into this repo's docs/journey/img/.

The stimuli are DMR air files made by build/fv_host with FV_TX_ID set (4 s of build/st/mic48.pcm):
    FV_TX_ID=2621234 build/fv_host tx dmr build/st/mic48_4s.pcm build/st/DMR_cid_2621234.pcm
This script makes any that are missing.

    python3 tests/emu/b_cid3c.py [--image cwrx|b]
"""
import argparse
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from bemu import Radio, FV, arm_sym  # noqa: E402
import b_dsp  # noqa: E402
from b_badge import settings, to_dv, check, fails  # noqa: E402
from b_cid3a import X, Y, W, H, CROPS, elem, sqbyte, set_dsq, set_bg  # noqa: E402
import frankcfg  # noqa: E402
import fvflag  # noqa: E402

GX, GY, LX, LY = 5, 0, 6, 2                                     # arm/patch/fv_flag.c FV_FLAG_GX/GY/LX/LY
CALL_GREENS = (0x5C89, 0xC78C)                                  # the call screen on Black / on White (b_cid3a)
SCREEN = 0xC235DB20
ST = os.path.join(FV, "build", "st")
RATE = [0.15]
SHIP, _ = fvflag.decide()
COUNTRIES = sorted({iso for _, iso in fvflag.MCC})
log = []


def say(s):
    print(s, flush=True)
    log.append(s)


def stimulus(dmr_id):
    path = os.path.join(ST, f"DMR_cid_{dmr_id}.pcm")
    if not os.path.exists(path):
        mic = os.path.join(ST, "mic48_4s.pcm")
        if not os.path.exists(mic):
            with open(os.path.join(ST, "mic48.pcm"), "rb") as f, open(mic, "wb") as o:
                o.write(f.read(48000 * 2 * 4))
        subprocess.run([os.path.join(FV, "build", "fv_host"), "tx", "dmr", mic, path], check=True,
                       env=dict(os.environ, FV_TX_ID=str(dmr_id)), stdout=subprocess.DEVNULL)
    return path


def box(r):
    return r.fb_rect(X, Y, W, H)


def flagvars(r):
    out = {}
    for n in ("fv_flag_want", "fv_flag_drawn", "fv_flag_up"):
        out[n[8:]] = r.xp(arm_sym(n, local=True), 1)[0]
    return out


def iso_of(code):
    return COUNTRIES[code - 1] if code else "-"


def matches(r, iso, px=None):
    """The box holds iso's flag (exactly the generator's pixels) or, for a country without one, its two letters
    in an ink that contrasts with the box's background. Returns (ok, detail)."""
    px = px or box(r)
    bg = px[0][0]
    if iso in SHIP or fvflag.ALIAS.get(iso) in SHIP:
        g = SHIP.get(iso) or SHIP[fvflag.ALIAS[iso]]
        bad = sum(px[GY + y][GX + x] != g[y][x] for y in range(fvflag.H) for x in range(fvflag.W))
        return bad == 0, f"flag {iso}: {bad} of {fvflag.H * fvflag.W} pixels differ"
    font = dict(fvflag.pack_font())
    want = {}
    for i, ch in enumerate(iso):
        for y, bits in enumerate(font[ch]):
            for x in range(fvflag.GLYPH_W):
                if bits & (0x80 >> x):
                    want[(LY + y, LX + i * (fvflag.GLYPH_W + 1) + x)] = 1
    lum = (bg >> 11) + ((bg >> 5) & 0x3F) + (bg & 0x1F)
    ink = 0x0000 if lum > 62 else 0xFFFF
    bad = sum((px[y][x] == ink) != ((y, x) in want) for y in range(H) for x in range(W))
    return bad == 0, f"letters {iso} in {ink:#06x} on {bg:#06x}: {bad} pixels wrong"


def is_callscreen(px):
    flat = [v for row in px for v in row]
    return sum(v in CALL_GREENS for v in flat) * 2 > len(flat)


def crop(png, name):
    from PIL import Image
    im = Image.open(png).convert("RGB")
    c = im.crop((X * 2, Y * 2, (X + W) * 2, (Y + H) * 2)).resize((W * 4, H * 4), Image.NEAREST)
    out = os.path.join(CROPS, name + os.environ.get("BEMU_SHOT_SUFFIX", "") + ".png")   # a re-run: throwaway names
    if os.path.exists(out):
        raise SystemExit(f"b_cid3c: {out} exists; not overwriting")
    c.save(out)
    return out


def row(r, name, note=""):
    px = box(r)
    bg = px[0][0]
    nonbg = sum(v != bg for rr in px for v in rr)
    png = r.shot(name)
    c = crop(png, name + "_x4")
    say(f"ROW {name}: sq {sqbyte(r, 0):#04x} elem42 {elem(r, 0, 42):#06x} elem43 {elem(r, 0, 43):#06x} "
        f"flag {flagvars(r)} pub recent {r.pub()['recent_mode']} | box bg {bg:#06x} non-bg px {nonbg} "
        f"| {note} | {png} | {c}")
    return px


def radio_s(seconds):
    return seconds / max(RATE[0], 0.05)


def call_and_watch(r, dmr_id, tag, shoot_callscreen=None):
    """Play a DMR call, watch the call screen come and go, and fail if the patch drew in the box meanwhile.
    Returns once the main screen is back."""
    d0 = r.astat()["flag_draws"]
    r.call(stimulus(dmr_id), seconds=2)
    t0, seen = time.time(), None
    while time.time() - t0 < radio_s(12):
        px = box(r)
        if is_callscreen(px):
            seen = time.time() - t0
            break
        time.sleep(2)
    check(seen is not None, f"{tag}: the stock call screen came up for the call from {dmr_id}")
    if seen is not None:
        d1 = r.astat()["flag_draws"]
        px = box(r)
        if shoot_callscreen:
            px = row(r, shoot_callscreen, "call screen up")
        check(is_callscreen(px), f"{tag}: the call screen owns the box (no flag over it)")
        tries = 0
        t1 = time.time()
        while time.time() - t1 < radio_s(10):
            px = box(r)
            if not is_callscreen(px) and r.xp(SCREEN, 1)[0] == 0:
                break
            check(r.astat()["flag_draws"] == d1, f"{tag}: no flag draw while the call screen is up")
            if time.time() - t1 > radio_s(3) and tries < 2:
                r.keys("ENT")                                  # OK closes the call screen (b_badge.to_main)
                tries += 1
            time.sleep(1.5)
        say(f"INFO {tag}: call screen seen {seen:.0f} s after the start; flag draws during it "
            f"{r.astat()['flag_draws'] - d1} (before it {d1 - d0})")
    r.squelch(False)


def wait_flag(r, iso, tag, limit=40):
    t0 = time.time()
    ok, why = False, ""
    while time.time() - t0 < limit:
        ok, why = matches(r, iso)
        if ok:
            break
        time.sleep(1)
    check(ok, f"{tag}: {why} (fv_flag {flagvars(r)}, astat draws {r.astat()['flag_draws']} "
              f"posts {r.astat()['flag_posts']})")
    return ok


def wait_quiet(r, limit=400):
    t0 = time.time()
    while time.time() - t0 < limit:
        if r.pub()["recent_mode"] == 0:
            return time.time() - t0
        time.sleep(2)
    return None


def blank(r, tag, limit=20):
    t0 = time.time()
    while time.time() - t0 < limit:
        px = box(r)
        n = sum(v != px[0][0] for rr in px for v in rr)
        if n == 0:
            break
        time.sleep(1)
    check(n == 0, f"{tag}: box blank background ({n} other pixels; fv_flag {flagvars(r)})")


def stock_marker(r, tag, which):
    """DCS (elem 43) or CCS (elem 42) drawn by stock: the element is on and the box matches no flag."""
    time.sleep(3)
    e = 43 if which == "DCS" else 42
    px = box(r)
    n = sum(v != px[0][0] for rr in px for v in rr)
    on = elem(r, 0, e) & 6 == 2
    fl = any(matches(r, iso, px)[0] for iso in ("US", "DE", "GB"))
    check(on and n in (136, 140) and not fl and flagvars(r)["up"] == 0,
          f"{tag}: stock {which} (elem{e} {elem(r, 0, e):#x}, {n} non-bg px, a flag matched: {fl})")


def colour_pass(r, col):
    """One background's rows."""
    white = col == "white"
    # 1: a flag country
    call_and_watch(r, 2621234 if not white else 3112345, f"{col} first call")
    iso1 = "DE" if not white else "US"
    if wait_flag(r, iso1, f"{col} {iso1} after the call"):
        row(r, f"cid3c_{col}_{iso1.lower()}", f"{iso1} flag")
    # 2: a second call arriving while the flag is up: the call screen must own the box
    second = 3112345 if not white else 2621234
    call_and_watch(r, second, f"{col} call over the flag", shoot_callscreen=f"cid3c_{col}_callscreen")
    iso2 = "US" if not white else "DE"
    if wait_flag(r, iso2, f"{col} {iso2} after the second call"):
        row(r, f"cid3c_{col}_{iso2.lower()}", f"{iso2} flag")
    # 3: the window ends: blank
    q = wait_quiet(r)
    say(f"INFO {col}: recent_mode 0 after {q if q is None else round(q)} s wall")
    blank(r, f"{col} after the window")
    row(r, f"cid3c_{col}_cleared", "window over")
    # 4: letters only
    call_and_watch(r, 2341234, f"{col} GB call")
    if wait_flag(r, "GB", f"{col} GB letters"):
        row(r, f"cid3c_{col}_gb", "GB letters")
    wait_quiet(r)
    blank(r, f"{col} after GB")
    # 5: Menu 620 Code and Callsign, set before the call: the stock marker, never a flag
    for v, which in ((1, "DCS"), (2, "CCS")):
        set_dsq(r, v)
        call_and_watch(r, 3112345, f"{col} 620 {which}")
        stock_marker(r, f"{col} 620 {which} after a US call", which)
        row(r, f"cid3c_{col}_620_{which.lower()}", f"Menu 620 {which}: stock marker")
        wait_quiet(r)
    set_dsq(r, 0)
    blank(r, f"{col} 620 back to Off")
    # 6: the flag is up and the operator switches Code Squelch on: the flag must yield to DCS
    y0 = r.astat()["flag_yields"]
    call_and_watch(r, 3112345, f"{col} yield")
    if wait_flag(r, "US", f"{col} US before the yield"):
        up_recent = r.pub()["recent_mode"]
        set_dsq(r, 1)
        stock_marker(r, f"{col} 620 Code with the flag up", "DCS")
        dy = r.astat()["flag_yields"] - y0
        say(f"INFO {col} yield: recent_mode {up_recent} when the menu opened; flag_yields +{dy} "
            f"({'the tick handed the box back' if dy else 'the window lapsed or a menu-exit repaint did it first'})")
        row(r, f"cid3c_{col}_yield_dcs", f"Code switched on over the flag; yields +{dy}")
        set_dsq(r, 0)
    wait_quiet(r)
    blank(r, f"{col} end")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default="cwrx")
    a = ap.parse_args()
    for i in (3112345, 2621234, 2341234):
        stimulus(i)
    r = Radio(os.path.join(FV, "build", "emu", "cid3c"), os.path.join(FV, "build", "emu", f"flash.{a.image}.bin"))
    r.start()
    try:
        r.power_on()
        to_dv(r, "boot")
        time.sleep(4)
        b0, t0 = b_dsp.blocks(r), time.time()
        time.sleep(10)
        RATE[0] = (b_dsp.blocks(r) - b0) / 2000.0 / (time.time() - t0)
        say(f"INFO DSP time / wall time {RATE[0]:.3f}")
        settings(r, frankcfg.build(True, True, 2, 0, 0), frankcfg.ext_defaults())   # Frank on, route Auto
        r.settle()
        check(sqbyte(r, 0) == 6, f"Menu 620 starts Off (squelch byte {sqbyte(r, 0):#x})")
        blank(r, "boot: box blank before any call")
        colour_pass(r, "black")
        set_bg(r, True)
        colour_pass(r, "white")
        set_bg(r, False)                                         # leave the emulator flash as found (black)
        a_ = r.astat()
        say(f"INFO astat flag_draws {a_['flag_draws']} flag_posts {a_['flag_posts']} "
            f"flag_yields {a_['flag_yields']} flag_relost {a_['flag_relost']} badge_posts {a_['badge_posts']}")
        for t in (6, 0x10, 0xF):
            m = r.stack_margin(t)
            check(m >= 256, f"stack of task {t:#x}: {m} bytes never touched")
    finally:
        r.stop()
    say("b_cid3c: " + ("ALL PASS" if not fails else f"{len(fails)} FAILED: {fails}"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
