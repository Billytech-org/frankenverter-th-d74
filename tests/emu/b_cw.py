#!/usr/bin/env python3
"""b_cw.py - CW on band B, step 1: find out what the stock radio already does.

Before any CW decoder is built, three things have to be established, and none of them is in the user manual:

  C1  Do menus 172/173/174 exist on a running V1.11, and what are they?  The string table holds `Break-In`,
      `Delay Time`, `Pitch Frequency`, `CW on FM` and `Reverse` at 0x201054-0x2010F4, each with a Japanese
      label like every shipped item, but Kenwood's manual documents only Pitch and Reverse.
  C2  Are they reachable with band B in FM, or only once band B is in CW?  A menu that only appears in CW
      tells us the mode reaches the ARM's menu layer, which is where a decoder's display would live.
  C3  What modes does band B actually step through, and is CW one of them in this emulator?

This probe changes nothing: it runs Kenwood's own image (emu/build/flash.k.call.bin), presses keys and takes
screenshots. Read the screenshots; there is no OCR here and inventing one would be the fourth way this repo
has fooled itself with a green test.

    python3 tests/emu/b_cw.py [--suffix S] [--flash PATH]

Screenshots: docs/journey/img/ch37_cw_*.png (never overwritten).
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bemu import Radio, TH  # noqa: E402
from b_picker import screen  # noqa: E402

AP = argparse.ArgumentParser()
AP.add_argument("--suffix", default="")
AP.add_argument("--flash", default=os.path.join(TH, "emu", "build", "flash.k.call.bin"))
A = AP.parse_args()
SUF = ("__" + A.suffix) if A.suffix else ""
RUN = os.path.join(TH, "emu", "run", "cw" + (A.suffix or ""))


def shot(r, name):
    r.settle()
    p = r.shot(f"ch37_cw_{name}{SUF}")
    print(f"  shot {os.path.basename(p)}")
    return p


def menu(r, *digits, gap=1.2):
    """MENU then the item number - R6 proved `MENU 6 1 0` opens Menu 610 directly."""
    r.keys("MENU")
    time.sleep(2.0)
    for d in digits:
        r.keys(d)
        time.sleep(gap)
    time.sleep(1.0)


def leave(r):
    """Back to the main screen, checking the screen each step (b_menu.leave_menu's rule).

    MENU steps out of lists and pages but NOT out of a text editor, where ENT does. The first run of this
    probe pressed MENU once and assumed; from item 171 on it was typing menu numbers into whatever screen it
    had walked into, and produced seven screenshots of the WX channel, the call channel and the message list.
    Nothing was wrong with the radio.
    """
    for _ in range(8):
        s = screen(r)
        if s == 0:
            return True
        if s == 8:
            r.keys("ENT")
            time.sleep(2.0)
            continue
        r.keys("MENU")
        time.sleep(1.5)
    return False


def main():
    r = Radio(RUN, A.flash, sim=True, card=False, debug="dsp,time,speaker")
    r.start()
    try:
        r.power_on()
        shot(r, "boot")

        # C1/C2 with band B as found. 170 is Pitch Frequency (first run, the one screenshot that was taken
        # before the navigation drifted), so the CW page is 16x/17x and both are walked. Every item gets its
        # own screenshot AND the screen type it left behind, so a drift like the first run's is visible in
        # the log rather than only in the images.
        for n in ("165", "166", "167", "168", "169", "170", "171", "172", "173", "174", "175"):
            menu(r, *n)
            shot(r, f"fm_{n}")
            ok = leave(r)
            print(f"    {n}: back to main={ok}")
            if not ok:
                print("    lost the main screen; stopping the sweep here")
                break

        # C3: band B's mode cycle. [A/B] selects the other band; MODE then steps that band. Eight presses is
        # more than the documented list (FM/NFM/AM/LSB/USB/CW/WFM) so the cycle is seen to close.
        r.keys("AB")
        time.sleep(1.5)
        shot(r, "bandb")
        for i in range(8):
            r.keys("MODE")
            time.sleep(1.8)
            shot(r, f"bandb_mode{i}")
        print(f"\n  {len(r.shots)} screenshots in docs/journey/img/")
    finally:
        r.stop()


if __name__ == "__main__":
    main()
