#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""The documentation's screenshots, taken from the build being documented.

docs/MANUAL.md and docs/QUICKREF.md tell an operator to press things. Every one of those screens ought to be
a picture of THIS firmware rather than a description of it, and taking them by hand means they rot the moment
a menu moves. This takes them all in one run, from the Frank CW image, and names them so the manual can link
them directly.

It is a photographer, not a gate: it asserts only the few things that would make a picture a LIE - that the
menu it opened is the menu it says it is, and that the radio is on the main screen when it claims to be. A
screenshot of the wrong screen is worse than no screenshot, because it gets believed. On 2026-12-15 a probe
that pressed MENU once and assumed produced seven pictures of the WX channel and nothing was wrong with the
radio (see b_cw.leave).

    python3 tests/emu/b_shots.py [--suffix X] [--image cwrx]
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bemu import Radio, FV, TH  # noqa: E402

AP = argparse.ArgumentParser()
AP.add_argument("--suffix", default="")
AP.add_argument("--image", default="cwrx")
A = AP.parse_args()
SUF = A.suffix

# Every shot this run owns, cleared first so a re-run cannot half-overwrite an earlier set (bemu.shot
# refuses to overwrite, which is right, but it makes a committed photographer un-runnable - m54).
# Only what THIS run takes. The CW line's own pictures (m54_emu_cw_*) belong to tests/emu/b_cwline.py and
# are cleared there; listing them here as well would have one gate delete the other's evidence.
SHOTS = ["m55_main_fm", "m55_menu170_pitch", "m55_menu610_dv", "m55_menu656_qsolog", "m55_menu670_nxdn"]

fails = []


def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        fails.append(what)


def clear(tag):
    from bemu import IMG
    for n in SHOTS:
        p = os.path.join(IMG, n + tag + ".png")
        if os.path.exists(p):
            os.unlink(p)


def shot(r, name):
    r.settle()
    p = r.shot(name + SUF)
    print(f"  shot {os.path.basename(p)}", flush=True)
    return p


def screen(r):
    """The display-mode byte: 0 is the main screen. b_menu and b_cw both read it the same way."""
    return r.xp(0xC235E2FC, 1)[0]


def menu(r, *digits, gap=1.2):
    r.keys("MENU")
    time.sleep(2.0)
    for d in digits:
        r.keys(d)
        time.sleep(gap)
    time.sleep(1.2)


def leave(r):
    """Back to the main screen, checking each step.

    MENU steps out of lists and pages; an editor needs ENT. The editor is NOT always display mode 8. Kenwood's
    text editor is 8, which is what b_menu.leave_menu and b_cw.leave were written against, but **Frank's own
    numeric editor is mode 1** - measured 2026-12-16 on Menu 670, which those two would never have opened. On
    mode 1 MENU does nothing at all, so a loop that presses MENU until the screen changes never terminates;
    that is how this photographer failed its own check on its first run while taking a perfectly good picture.

    So do not key off the mode number, which is a map nobody has all of. Press MENU, and if the screen did not
    move, press ENT. That is true of every editor whatever its number, and it cannot loop: ENT either opens
    something (the screen moves, and MENU gets another go) or stores and steps out.
    """
    for _ in range(10):
        s = screen(r)
        if s == 0:
            return True
        r.keys("MENU")
        time.sleep(1.6)
        if screen(r) == s:                 # MENU was ignored: this is an editor, whatever mode it reports
            r.keys("ENT")
            time.sleep(2.0)
    return False


def main():
    clear(SUF)
    flash = os.path.join(FV, "build", "emu", f"flash.{A.image}.bin")
    if not os.path.exists(flash):
        raise SystemExit(f"b_shots: {flash} is missing - make build/emu/flash.{A.image}.bin")
    r = Radio(os.path.join(FV, "build", "emu", "shots" + SUF), flash)
    r.start()
    try:
        r.power_on()
        time.sleep(9)
        check(screen(r) == 0, "the radio is on the main screen after boot")
        shot(r, "m55_main_fm")

        for num, name, what in (("170", "m55_menu170_pitch", "Menu 170, the CW pitch"),
                                ("610", "m55_menu610_dv", "Menu 610, the DV mode Frank rides"),
                                ("656", "m55_menu656_qsolog", "Menu 656, the contact log"),
                                ("670", "m55_menu670_nxdn", "Menu 670, the NXDN id")):
            menu(r, *num)
            check(screen(r) != 0, f"{what} opened a menu screen, not the main screen")
            shot(r, name)
            check(leave(r), f"and the radio came back to the main screen from {what}")

        print("b_shots: " + ("all shots taken" if not fails
                             else f"FAILED: {len(fails)} of them cannot be trusted"), flush=True)
    finally:
        r.stop()
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
