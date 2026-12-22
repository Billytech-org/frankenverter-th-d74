#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""b_badge.py - part B Task 9: the Frank mode badge in band A's mode tag (R8). Framebuffer and LCD checks of the
24x12 cell at (52,20), screenshots ch36_r8b_*.

The cell is the stock mode-tag element exactly. The letters are the size of the radio's own PTT box text, so
three fill the pill and NXDN, DSTR and FRNK are drawn NXD, DST and FRK (fvbadge.DRAWN); the names below are
still the mode names, which is what FILL is keyed by. Nothing may be painted outside the element: the
firmware's tag dispatcher blits the row again after H1's draw and wipes it (2026-12-11).

    python3 tests/emu/b_badge.py [--image b|brx|armonly] [--randram SEED]
"""
import argparse
import math
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from bemu import Radio, FV, FILL, SET_EXT, SET_V1, near, shot_rgb  # noqa: E402
import b_dsp  # noqa: E402
from b_menu import leave_menu, menu  # noqa: E402  (the menu keys proven by Task 8)
import frankcfg  # noqa: E402
import fvbadge  # noqa: E402  (the same geometry the build generates the masks from)

CELL_X, CELL_Y, CELL_W, CELL_H = 52, 20, fvbadge.W, fvbadge.H

PICKSTATE = 0xC235E27C                                         # screen 0xD: {kind, value now, top row}
RATE = [0.15]                                                  # DSP seconds per wall second, measured at the start

ST = os.path.join(FV, "build", "st")
YSF, DSTAR = os.path.join(ST, "YSF_air.pcm"), os.path.join(ST, "dstar_n0test.pcm")   # Task 6's captures
TONE = os.path.join(ST, "fm_tone_1k.pcm")
MARK = "FRANK  G"
fails = []


def check(c, what):
    print(("PASS " if c else "FAIL ") + what, flush=True)
    if not c:
        fails.append(what)


def tone_file(path, seconds=20, f=1000, level=0.3):
    """1 kHz tone, 48 kHz s16le: the air-input format dstar_gen.py writes."""
    with open(path, "wb") as o:
        o.write(b"".join(struct.pack("<h", int(32767 * level * math.sin(2 * math.pi * f * i / 48000)))
                         for i in range(48000 * seconds)))


def cell_px(r):
    return r.fb_rect(CELL_X, CELL_Y, CELL_W, CELL_H)


def cell(r):
    px = cell_px(r)
    return px[5][0], px[5][1]                                  # border, body


SCREEN = 0xC235DB20                                            # the screen the radio is showing


CALL_GREEN = 0x5C89                                            # the stock received-call screen's background


def on_call_screen(r):
    """The stock call screen covers the badge cell with its green. The screen variable at 0xC235DB20 still reads
    0 (main) while it is up - it is drawn over the main screen, not pushed as a screen - so the cell itself is
    what says it is there (row K5, 2026-12-10)."""
    px = [v for row in cell_px(r) for v in row]
    return sum(v == CALL_GREEN for v in px) * 2 > len(px)      # the screen's own text takes some of the cell


def to_main(r, seconds=40):
    """Wait for the main screen with band A's tag on it. A call that has just been received leaves the stock
    call screen up (the green one with Back / OK); it goes away by itself a few radio seconds after the call,
    and ENT closes it sooner."""
    t0 = time.time()
    tried = 0
    while time.time() - t0 < seconds:
        if r.xp(SCREEN, 1)[0] == 0 and not on_call_screen(r):
            return True
        if on_call_screen(r) and time.time() - t0 > seconds / 3 and tried < 2:
            r.keys("ENT")                                      # OK closes the call screen
            tried += 1
        time.sleep(2)
    r.keys("ENT")
    time.sleep(2)
    return r.xp(SCREEN, 1)[0] == 0 and not on_call_screen(r)


def badge(r, tag, label, outline=False, wait=3, settle=20):
    """Band A shows `label` (filled or outline) in the framebuffer and on the LCD.

    After the wait the cell is polled rather than read once: the stock call screen hands the main screen back
    before the firmware has repainted band A's tag, and row K5 read the call screen's green out of the cell on
    2026-12-10 even though the screen variable already said `main`. A badge that never arrives still fails, at
    the end of `settle` seconds."""
    time.sleep(wait)
    to_main(r)
    want = FILL[label]
    t0 = time.time()
    while time.time() - t0 < settle:
        if cell(r) == (want, 0 if outline else want):
            break
        time.sleep(1)
    border, body = cell(r)
    check(border == want and body == (0 if outline else want),
          f"{tag}: {label} {'outline' if outline else 'filled'} (border {border:#06x} body {body:#06x})")
    px = cell_px(r)
    check(px[5][CELL_W - 1] == want,
          f"{tag}: the pill's right edge at x{CELL_X + CELL_W - 1} is {px[5][CELL_W - 1]:#06x}")
    png = r.shot(tag)
    check(near(shot_rgb(png, CELL_X, 25), want), f"{tag}: LCD border pixel {shot_rgb(png, CELL_X, 25)}")
    check(near(shot_rgb(png, CELL_X + CELL_W - 1, 25), want),
          f"{tag}: LCD pixel at the pill's right edge x{CELL_X + CELL_W - 1} "
          f"{shot_rgb(png, CELL_X + CELL_W - 1, 25)}")


def stock(r, tag, wait=3):
    """No badge colour anywhere in the cell."""
    time.sleep(wait)
    to_main(r)
    px = cell_px(r)
    used = {c for row in px for c in row} & set(FILL.values())
    check(not used, f"{tag}: stock tag, no badge colour ({sorted(hex(c) for c in used)})")
    r.shot(tag)


def settings(r, v1, e):
    r.poke(SET_V1, v1)
    r.poke(SET_EXT, e)
    time.sleep(3)


def ext(**kw):
    f = frankcfg.parse_ext(frankcfg.ext_defaults())
    f.update(kw)
    return frankcfg.build_ext(f)


def radio_s(seconds):
    """Wall seconds for `seconds` of the radio's own time (the emulator runs slower; b_picker measures the same)."""
    return seconds / max(RATE[0], 0.05)


def audio_seconds(path):
    """The length of a 48 kHz mono s16 call file, in the radio's own seconds."""
    return os.path.getsize(path) / 2.0 / 48000.0


def wait_audio_end(r, path, started, margin=3.0):
    """Sleep until a call file started at wall time `started` has played out.

    The file plays at the emulated DSP's rate, so a 12-second call takes about 85 wall seconds here. A test
    that changes channel "after the call" while the file is still playing gets new frames after the change,
    which is exactly what the channel change is supposed to invalidate (rows T3 and K7, 2026-12-11)."""
    left = started + radio_s(audio_seconds(path)) + margin - time.time()
    if left > 0:
        time.sleep(left)


def wait_quiet(r, limit=300):
    """Wait until the DSP reports no *recent* call, and return how long that took in wall seconds (None on
    timeout). `lock_mode` is deliberately not part of this: the lock is cleared by a channel change, not by
    time (spec section 2), while the ten-second window is what brings a pick back.

    `Radio.call(path, seconds)` sets the audio file playing and sleeps `seconds` of **wall** time, but the file
    plays in the radio's own time - about seven times slower here - so a 12-second call is still being decoded
    80 seconds later, and every frame of it restarts the ten-second window. Sleeping a fixed time after `call`
    therefore measured nothing; rows K7 and T7 both failed that way on 2026-12-11. Ask the radio instead."""
    t0 = time.time()
    while time.time() - t0 < limit:
        if r.pub()["recent_mode"] == 0:
            return time.time() - t0
        time.sleep(2)
    return None


def pick(r, n):
    """F + [*MHz], step to mode n, ENT (0 Auto, 1 DMR, 2 P25, 3 NXDN, 4 YSF, 5 M17). The list opens on the mode in
    force, not on Auto, so the steps are counted from where it opened (the same trap as row P-pick in b_picker)."""
    for _ in range(3):                                         # a rejected F + key leaves the F list open
        if r.xp(0xC235DB20, 1)[0] == 0:
            break
        r.keys("LEFT")
        time.sleep(1.5)
    r.keys("F")
    time.sleep(1.2)
    r.keys("MHZ")
    time.sleep(2.0)
    cur = r.xp(PICKSTATE, 3)[1]
    for _ in range(abs(n - cur)):
        r.keys("DOWN" if n > cur else "UP")
        time.sleep(0.7)
    now = r.xp(PICKSTATE, 3)[1]
    check(now == n, f"pick: cursor on {n} (opened on {cur}, now {now})")
    r.keys("ENT")
    time.sleep(2.5)


def band_class(r):
    return r.band(0)["class"]


def to_dv(r, what, tries=6):
    """Band A to plain DV. MODE toggles FM and DV, and is also the way **out** of DR (measured 2026-12-10:
    [1VFO] goes into DR and nothing takes it back; from DR, MODE gives FM and the next MODE gives DV)."""
    for _ in range(tries + 1):                 # the last press is checked too (see to_fm)
        b = r.band(0)
        if b["class"] == 3 and b["mode"] == 0:
            return True
        if _ == tries:
            break
        r.keys("MODE")
        time.sleep(4)
    check(False, f"{what}: band A is not plain DV: {r.band(0)}")
    return False


def to_fm(r, what, tries=6):
    # The check has to come after the LAST press as well as before each one. It did not, so a press that landed
    # while the loop was running out of tries failed a radio that was in FM - and said so while printing
    # "class: 0", which is FM. Seen on 2026-12-13 with the emulator at 0.144 DSP time per wall second under load;
    # band A's MODE cycle has two positions, so six presses is already a wide margin.
    for _ in range(tries + 1):
        if band_class(r) == 0:
            return True
        if _ == tries:
            break
        r.keys("MODE")
        time.sleep(4)
    check(False, f"{what}: band A is not in FM: {r.band(0)}")
    return False


def to_dr(r, what):
    """[1VFO] on a DV channel turns it into DR (chapter 34, fn 0x62)."""
    to_dv(r, what + " (DV first)")
    r.keys("1")
    time.sleep(4)
    ok = band_class(r) == 2
    check(ok, f"{what}: band A in DR: {r.band(0)}")
    return ok


def menu_item(r, item, keys):
    """Open Menu <item>, press `keys`, ENT, and come back to the main screen (Task 8's menu helpers)."""
    menu(r, *item)
    for k in keys:
        r.keys(k)
        time.sleep(0.8)
    r.keys("ENT")
    time.sleep(2.5)
    leave_menu(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default="b", choices=["b", "brx", "armonly"])
    ap.add_argument("--randram")
    ap.add_argument("--suffix", default="")
    a = ap.parse_args()
    tag = ("" if a.image == "b" else "_" + a.image) + (f"_rand{a.randram}" if a.randram else "") + a.suffix
    if not os.path.exists(TONE):
        tone_file(TONE)
    for f in (YSF, DSTAR):
        if not os.path.exists(f):
            raise SystemExit(f"b_badge: {f} is missing (make the Task 6 stimulus first)")
    r = Radio(os.path.join(FV, "build", "emu", "b9" + tag), os.path.join(FV, "build", "emu", f"flash.{a.image}.bin"),
              randram=a.randram)
    r.start()
    p = lambda n: f"ch36_r8b_{n}{tag}"
    try:
        r.power_on()
        r.keys("MODE")                                          # band A FM -> DV
        time.sleep(8)
        b0, t0 = b_dsp.blocks(r), time.time()                   # the emulator's speed, for the recency waits
        time.sleep(10)
        RATE[0] = (b_dsp.blocks(r) - b0) / 2000.0 / (time.time() - t0)
        print(f"INFO DSP time / wall time {RATE[0]:.3f}; 10 radio seconds = {radio_s(10):.0f} s wall", flush=True)
        ids = frankcfg.build(True, True, 2, 0, 3112345)
        settings(r, frankcfg.build(True, True, 2, 0, 0), frankcfg.ext_defaults())
        if a.image == "armonly":                                # K17
            stock(r, p("k17_armonly"))
            check(r.astat()["badge_draws"] == 0, "K17 no badge draws without the part-B DSP module")
            return
        if a.image == "brx":                                    # K16
            badge(r, p("k16_brx_frnk"), "FRNK", outline=True)
            pick(r, 4)
            badge(r, p("k16_brx_ysf"), "YSF", outline=True)
            return
        # K1: Frank on and transmit on, no DMR ID yet, the route on Auto, nothing heard - so fvp_choose answers
        # FVP_STOCK and a key-up would send stock D-STAR. FRNK filled is exactly that state, which is why making
        # the badge read DSTR here (tried 2026-12-13) also turned K5, K7, K9-K13 into DSTR. The reason is checked
        # alongside the colour so the row says which state it is standing for.
        how = b_dsp.fv_stat_word(r, 82)                                         # ch_how: FVP_STOCK = 0
        check(how == 0, f"K1 the picker answers FVP_STOCK with no ID, Auto and nothing heard (ch_how {how})")
        badge(r, p("k1_frnk"), "FRNK")                                          # K1
        pick(r, 1)
        badge(r, p("k2_dmr_outline"), "DMR", outline=True)                     # K2
        n0 = r.astat()["badge_posts"]
        settings(r, ids, ext(dmr_tg=(91, True), p25_tg=10200))                 # K3: no key
        badge(r, p("k3_dmr_filled_nokey"), "DMR")
        check(r.astat()["badge_posts"] > n0, "K3 H4 forced the redraw")
        for n, lab, out, name in ((2, "P25", False, "k4_p25"), (3, "NXDN", True, "k4_nxdn_outline"),
                                  (4, "YSF", False, "k4_ysf"), (5, "M17", False, "k4_m17")):
            pick(r, n)
            badge(r, p(name), lab, outline=out)                                 # K4
        pick(r, 0)
        r.call(DSTAR, seconds=12)
        r.squelch(False)                                                        # K5
        badge(r, p("k5_dstr"), "DSTR", wait=4)
        badge(r, p("k5_back_frnk"), "FRNK", wait=radio_s(14))
        r.call(YSF, seconds=25)
        r.squelch(False)
        badge(r, p("k6_ysf_lock"), "YSF", wait=radio_s(14))                              # K6
        menu_item(r, "654", ("UP",))                                            # K7: Off
        badge(r, p("k7_ysf_rx_only"), "YSF", outline=True)
        r.keys("UP", "DOWN")                                                    # a channel step clears the lock
        q = wait_quiet(r)                                                       # ... and the call must have ended
        print(f"INFO K7 no recent call after {q if q is None else round(q)} s wall", flush=True)
        badge(r, p("k7_frnk_rx_only"), "FRNK", outline=True, wait=2)
        menu_item(r, "654", ("DOWN",))                                          # On
        badge(r, p("k7_frnk_on"), "FRNK")
        to_dr(r, "K8")                                                          # K8: [1VFO] turns DV into DR
        r.set_route(0, "CQCQCQ", "DMR2C1", MARK)
        badge(r, p("k8_dr_frank"), "DMR")
        r.set_route(0, "CQCQCQ", "", "")
        stock(r, p("k8_dr_stock"))
        to_dv(r, "K8 back")                                                     # DR -> FM -> DV
        r.keys("AB")                                                            # K9
        badge(r, p("k9_b_control"), "FRNK")
        r.keys("AB")
        d0 = r.astat()["badge_draws"]
        r.call(TONE, seconds=6)                                                 # K10
        for k in "ab":
            r.shot(p(f"k10_fm_blink_{k}"))
            time.sleep(0.6)
        e = [int.from_bytes(bytes(r.xp(0xC235A324 + 2 * n, 2)), "little") for n in (8, 9, 10)]
        check(r.astat()["badge_draws"] == d0, "K10 an FM signal on a DV channel causes no badge draw")
        print(f"INFO K10 the stock FM-detect blink does not happen in this emulator: tag elements NFM/DR/DV "
              f"{[hex(x) for x in e]} unchanged while the tone played. H1 only draws when the element being "
              f"drawn is DV or DR, so the blink's own element passes through untouched, but that is reasoning, "
              f"not a measurement: it is item 13 of docs/OWNER_TEST_B.md.", flush=True)
        r.squelch(False)
        badge(r, p("k10_back"), "FRNK")
        to_fm(r, "K11")                                                         # K11: MODE turns DV into FM
        menu_item(r, "103", ("DOWN",))
        stock(r, p("k11_nfm"))
        to_dv(r, "K11 back")
        badge(r, p("k11_dv"), "FRNK")
        menu_item(r, "103", ("UP",))
        menu_item(r, "700", ("DOWN",))                                          # K12
        r.shot(p("k12_fm_radio"))
        n0 = r.astat()["badge_posts"]
        settings(r, frankcfg.build(False, True, 2, 0, 3112345), ext(dmr_tg=(91, True)))   # Frank RX off
        time.sleep(5)
        check(r.astat()["badge_posts"] == n0, "K12 no post on the FM-radio screen")
        menu_item(r, "700", ("UP",))
        stock(r, p("k12_back"))
        settings(r, ids, ext(dmr_tg=(91, True), p25_tg=10200))
        badge(r, p("k12_rx_on"), "FRNK")
        r.keys("MENU")                                                          # K13
        time.sleep(2)
        d0 = r.astat()["badge_draws"]
        settings(r, frankcfg.build(True, False, 2, 0, 3112345), ext(dmr_tg=(91, True), p25_tg=10200))  # TX off
        check(r.astat()["badge_draws"] == d0, "K13 no draw while the menu is open")
        r.keys("MENU")
        badge(r, p("k13_menu_closed"), "FRNK", outline=True)
        settings(r, ids, ext(dmr_tg=(91, True), p25_tg=10200))                 # TX on again
        pick(r, 1)                                                              # K14
        r.ptt(True)
        time.sleep(4)
        r.shot(p("k14_tx"))
        r.ptt(False)
        badge(r, p("k14_after"), "DMR", wait=8)
        pick(r, 0)
        r.call(YSF, seconds=10)                                                 # K15
        r.shot(p("k15_popup"))
        r.squelch(False)
        badge(r, p("k15_after"), "YSF", wait=6)
        for t in (6, 0x10, 0xF):                                                # K18
            m = r.stack_margin(t)
            check(m >= 256, f"K18 stack of task {t:#x}: {m} bytes never touched")
    finally:
        r.stop()
    print("b_badge: " + ("ALL PASS" if not fails else f"{len(fails)} FAILED"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
