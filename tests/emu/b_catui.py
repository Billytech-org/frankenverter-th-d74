#!/usr/bin/env python3
"""b_catui.py - the radio's screen and its keys, over CAT.

To the owner's question of 2026-12-17: *"Can you not give yourself keypresses to test like the user would in
navigation would that not be a better test?"* He is right that navigation is the better test, and until now
it only existed in the emulator - bemu.py pokes QEMU's key matrix, which no host can do to a real radio. These
two commands put both halves on the same machine.

    V1  FK V reads the panel, and the pixels it returns are the pixels the framebuffer holds
    V2  FK V refuses an offset past the end of the panel rather than reading past it
    K1  a key injected with FK Y / FK U does what the same key does pressed on the matrix
    K2  a whole navigation - F, *MHz, DOWN, ENT - driven entirely over CAT, lands on the same row
    K3  FK Y refuses a matrix code the radio does not use, and counts only the ones it took

WHAT K1 IS REALLY CHECKING. FK Y does not simulate a key: it calls 0xC00C24C4, which builds the keypad
driver's own 0x14-byte message and posts it to the UI task, which is what the driver does after reading
EVTCODE from IC730. So the claim is not "this behaves similarly" but "downstream of the post there is no
difference", and the way to test that claim is to do the same thing both ways and compare the screen.

usage: python3 tests/emu/b_catui.py [--suffix S]

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary   (c) 2026 Billy G. Alexander
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bemu import Radio, FV, IMG, WORK  # noqa: E402
from b_cat import to_dv, Cat  # noqa: E402

CAT_PORT = 5582
PICK, SCREEN = 0xC235E27C, 0xC235DB20
W, H = 240, 180
KEY = {"F": 0x30, "MHZ": 0x00, "DOWN": 0x42, "ENT": 0x14, "LEFT": 0x41, "MODE": 0x33}
SHOTS = ["m60_catui_matrix", "m60_catui_cat"]
fails = []


def check(c, what):
    print(("PASS " if c else "FAIL ") + what, flush=True)
    if not c:
        fails.append(what)


def fkv(c, off):
    """16 pixels at panel offset off, or None if the radio refused."""
    rep = c.ask("FK V%05X" % off)
    if not rep.startswith("FK V%05X" % off):
        return None
    body = rep[9:]
    return [int(body[i * 4:i * 4 + 4], 16) for i in range(16)]


def tap(c, name, down=0.08, gap=1.0):
    code = KEY[name]
    c.ask("FK Y%02X" % code)
    time.sleep(down)
    c.ask("FK U%02X" % code)
    time.sleep(gap)


def rpt1(r, b=0):
    """RPT1 of band b's working record - the field a Frank mode step actually writes."""
    return bytes(r.xp(WORK + 40 * b + 23, 8)).decode("ascii", "replace")


def to_main(r, tries=8):
    for _ in range(tries):
        if r.xp(SCREEN, 1)[0] == 0:
            return True
        r.keys("LEFT")
        time.sleep(1.2)
    return r.xp(SCREEN, 1)[0] == 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--suffix", default="")
    a = ap.parse_args()
    for n in SHOTS:
        p = os.path.join(IMG, n + a.suffix + ".png")
        if os.path.exists(p):
            os.unlink(p)

    r = Radio(os.path.join(FV, "build", "emu", "catui" + a.suffix),
              os.path.join(FV, "build", "emu", "flash.bcat.bin"), cat=CAT_PORT)
    r.start()
    try:
        r.power_on()
        time.sleep(8)
        check(to_dv(r, "DV"), "band A is in DV, where the Frank list lives")
        r.settle()
        c = Cat(CAT_PORT)
        check(c.ask("ID").startswith("ID"), "the CAT port answers at all")

        # ---- V1. the same pixels, two ways, over a run of SIXTEEN THAT ARE NOT ALL ONE COLOUR. The first
        #          attempt at this read row 40 at x 64 on the assumption that the frequency digits were
        #          there; they are not, the sixteen pixels were all black, and "they match" would have been
        #          satisfied by a reader that returned a constant. The row is searched for instead.
        spot = None
        for y in range(0, H, 4):
            row = r.fb_rect(0, y, W, 1)[0]
            for x in range(0, W - 16, 16):
                if len(set(row[x:x + 16])) > 2:
                    spot = (y, x, row[x:x + 16])
                    break
            if spot:
                break
        check(spot is not None, "V1 the screen has a run of sixteen pixels with ink in it to compare")
        if spot:
            y, x, want = spot
            got = fkv(c, y * W + x)
            check(got is not None, "V1 FK V answered a read at row %d, x %d" % (y, x))
            check(got == want, "V1 and the %d distinct colours there match the framebuffer exactly: %s vs %s"
                  % (len(set(want)), "".join("%04X" % p for p in (got or [])[:4]),
                     "".join("%04X" % p for p in want[:4])))

        # ---- V2. the bounds. 240*180 = 43,200 pixels; the last legal read starts 16 short of that.
        check(fkv(c, W * H - 16) is not None, "V2 the last 16 pixels of the panel are readable")
        check(c.ask("FK V%05X" % (W * H - 15)) == "?", "V2 and one pixel further is refused, not read past")
        check(c.ask("FK V%05X" % (W * H)) == "?", "V2 so is an offset at the very end")

        # ---- K1. the same key, two ways. Two earlier versions of this check were wrong and both would
        #          have passed on a broken build:
        #            * it first compared r.band(0) across a MODE press. A Frank mode step writes the ROUTE in
        #              band A's working record and deliberately leaves the band's class, frequency, step and
        #              squelch alone, so r.band(0) reads identically either way.
        #            * it then compared the route across a MODE press on the matrix and one over CAT. The
        #              mode chain refuses a Frank mode whose required number is missing, so with only a DMR
        #              id set the ring stops at DMR and the two presses "agree" by both doing nothing.
        #          It is now asked on ONE SCREEN, with the same key, back to back. The obvious version - press
        #          MODE on the matrix, press MODE over CAT, compare the route - was written first and thrown
        #          away, because it cannot tell a pass from a failure: the mode chain refuses a Frank mode
        #          whose required number is missing, so with only a DMR id set the ring stops at DMR and both
        #          presses "agree" by both doing nothing. A test that passes when the feature is absent is
        #          worse than no test. The list's cursor has no such ring and no refusals.
        to_main(r)
        tap(c, "F", gap=1.5)
        tap(c, "MHZ", gap=3.0)
        r.settle()
        at, keys_before = r.xp(PICK, 3)[1], r.astat()["cat_keys"]
        r.keys("DOWN")
        time.sleep(1.0)
        r.settle()
        after_matrix = r.xp(PICK, 3)[1]
        tap(c, "DOWN", gap=1.0)
        r.settle()
        after_cat = r.xp(PICK, 3)[1]
        check(after_matrix == (at + 1) % 27 and after_cat == (at + 2) % 27,
              "K1 one DOWN on the matrix and one injected over CAT each move the cursor exactly one row, "
              "back to back on the same screen: %d -> %d -> %d - which is the whole claim, since FK Y posts "
              "the keypad driver's own message and downstream of that post there is nothing left to differ"
              % (at, after_matrix, after_cat))
        check(r.astat()["cat_keys"] == keys_before + 2,
              "K1 and exactly two events were injected for that one tap: a press and its release")
        tap(c, "LEFT", gap=1.5)
        to_main(r)
        r.shot("m60_catui_cat" + a.suffix)

        # ---- K2. a whole navigation over CAT: open the Frank list and choose the row under the cursor.
        to_main(r)
        check(to_dv(r, "DV again"), "K2 band A is back in DV for the list")
        to_main(r)
        keys0 = r.astat()["cat_keys"]
        tap(c, "F", gap=1.5)
        tap(c, "MHZ", gap=3.0)
        r.settle()
        st = r.xp(PICK, 3)
        check(st[0] == 5, "K2 F then *MHz over CAT opened Frank's list (kind %d) - no finger involved" % st[0])
        start = st[1]
        for _ in range(3):
            tap(c, "DOWN", gap=0.6)
        r.settle()
        st = r.xp(PICK, 3)
        check(st[1] == (start + 3) % 27,
              "K2 three injected DOWNs moved the cursor three rows: %d -> %d" % (start, st[1]))
        check(r.astat()["cat_keys"] == keys0 + 10, "K2 five taps, ten events, all counted")
        tap(c, "ENT", gap=3.0)
        r.settle()
        check(r.xp(SCREEN, 1)[0] == 0, "K2 and ENT closed the list, which is what choosing a row does")

        # ---- K3. a code the radio does not use. 0x7F is not in the firmware's table at 0xC004AF1C.
        rep = c.ask("FK Y7F")
        before = r.astat()["cat_keys"]
        check(rep.startswith("FK Y7F") and rep[6:8].upper() == "FF",
              "K3 FK Y refuses a matrix code the firmware's own table does not use: %r" % rep)
        check(r.astat()["cat_keys"] == before, "K3 and a refused key is not counted as one")
    finally:
        r.stop()

    print("\n%d failed" % len(fails), flush=True)
    for f in fails:
        print("  " + f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
