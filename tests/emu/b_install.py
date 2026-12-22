#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""b_install.py - the radio screens of docs/INSTALL_GUIDE.md (wizard W5), taken from the emulator.

A photographer in the style of b_shots.py: it walks the radio side of the install wizard in the order a user does
it and saves every screen the guide shows, on one Menu 906 background per run (run it twice: --bg black, --bg
white). It checks only what would make a picture lie: the screen it opened is a menu or list and not the main
screen, the save wrote one whole file with no SWRST, the reset and the restore really happened (store bytes), and
the store holds the step-1 values the Frank menus are photographed with.

    BEMU_IMG=docs/journey/img python3 tests/emu/b_install.py --bg black --flash .../build/emu/flash.b.bin
    BEMU_IMG=docs/journey/img python3 tests/emu/b_install.py --bg white --flash .../build/emu/flash.b.bin

The journey, with synthetic values only (N0CALL, DMR 3112345, NXDN 1234):

  1  the radio after the update, Menu 610 holding N0CALL (poked: the call sign the user already had)
  2  Menu 800: save to the card
  4  Menu 999: Full Reset, both DOWNs, ENT, the confirm, a short [A/B]. The emulator does not restart by itself (the
     radio does): one machine reset leaves it on the KENWOOD splash with the DSP held in reset, a second boots to the
     main screen (measured 2026-12-22). Menu 610 is blank after it, and Menu 906 is back on Black.
  5  Menu 810: load the file from step 2. *It will restart now* + [A/B] leaves the dialog up in the emulator; one
     machine reset boots with Menu 610 (and Menu 906 White) restored
  6  what the page's USB write leaves (poked with tools/fvd74.py's plan, the page's own step list): Menus 650, 653,
     654, 660, 670 and 610, and F + [*MHz] with the starred favourites

Image flash.b.bin, USB off: on the bcat image (emulated USB on, store 0x4FFF0 = 0) Menu 800 ends in a firmware SWRST
part way through the save, stock image too (docs/LESSONS.md 2026-12-19).
"""
import argparse
import os
import subprocess
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bemu import Radio, FV  # noqa: E402
import fvd74  # noqa: E402
import fvmenu  # noqa: E402

STORE = 0xC0C00000
SCREEN = 0xC235E2FC                    # display mode byte: 0 = the main screen (b_shots.py, b_menu.py)
VALUES = {"call": "N0CALL", "dmr_id": 3112345, "nxdn_id": 1234, "slot": 2, "cc": 1,
          "favourites": [{"mode": "DMR", "value": "91", "label": "World"},
                         {"mode": "YSF", "value": "1", "label": "Home"}]}
fails = []


def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        fails.append(what)


def screen(r):
    return r.xp(SCREEN, 1)[0]


def shot(r, name):
    r.settle()
    p = r.shot("install_%s_%s" % (A.bg, name))
    print("  shot " + os.path.basename(p), flush=True)
    return p


def menu(r, *digits):
    r.keys("MENU")
    time.sleep(2.0)
    for d in digits:
        r.keys(d)
        time.sleep(1.2)
    time.sleep(1.5)


def leave(r):
    """b_shots.leave: MENU, and ENT when MENU was ignored (an editor)."""
    for _ in range(10):
        s = screen(r)
        if s == 0:
            return True
        r.keys("MENU")
        time.sleep(1.6)
        if screen(r) == s:
            r.keys("ENT")
            time.sleep(2.0)
    return False


def poke(r, off, data):
    for i in range(0, len(data), 64):
        r.poke(STORE + off + i, data[i:i + 64])


def region(r, off, n):
    return bytes(r.mem(STORE + off, n, "reg.bin"))


def mycall(r):
    return fvmenu.mycall_decode(region(r, fvmenu.MYCALL_SEL, fvd74.MYCALL_AREA))


def set_bg(r, white):
    """Menu 906 Background Color: the list is Black, White (b_cwstay.py C8)."""
    menu(r, "9", "0", "6")
    if white:
        shot(r, "906_list")
    r.keys("DOWN" if white else "UP", gap=0.8)
    r.keys("ENT", gap=1.5)
    leave(r)
    time.sleep(4)


def to_main_after_restart(r, what, limit=90):
    """Wait for the main screen after a reset or a restore; machine-reset again when the boot stalls.

    Measured 2026-12-22: after a confirmed Full Reset and one machine reset the emulator holds the DSP in reset and
    stays on the KENWOOD splash (screen byte 0x24) for minutes; a second machine reset boots to the main screen with
    the store re-initialised. The radio restarts by itself; the emulator needs the resets supplied."""
    for n in range(4):
        t0 = time.time()
        while time.time() - t0 < limit:
            if screen(r) == 0:
                print("INFO %s: main screen after %d machine reset(s)" % (what, n), flush=True)
                time.sleep(4)
                return n
            time.sleep(2)
        r.warm_reset(wait=30)
    check(False, "%s: never reached the main screen" % what)
    return None


def card_files(r):
    """[(name, size)] of the .d74 files on the card; a whole save is 0x50100 bytes (docs/WIZARD.md)."""
    out = subprocess.run(["7z", "l", os.path.join(r.d, "card.img")], capture_output=True, text=True).stdout
    return [(n, int(sz)) for sz, n in re.findall(r"\s(\d+)\s+\d+\s+(\S+\.d74)", out)]


def journey(r):
    white = A.bg == "white"
    time.sleep(8)
    check(screen(r) == 0, "the radio is on the main screen after boot")
    if white:
        set_bg(r, True)

    # ---- 1. the user's call sign, as their radio had it before the update
    area = bytearray(region(r, fvmenu.MYCALL_SEL, fvd74.MYCALL_AREA))
    for off, b in fvmenu.plan_mycall(bytes(area), "N0CALL", "", 0):
        area[off - fvmenu.MYCALL_SEL] = b
    poke(r, fvmenu.MYCALL_SEL, bytes(area))
    check(mycall(r)[1][0][0] == "N0CALL", "Menu 610 entry 1 = N0CALL before the backup: %s" % (mycall(r),))
    shot(r, "main_before")

    # ---- 2. Menu 800
    r.keys("MENU")
    time.sleep(2.0)
    for d in "80":
        r.keys(d)
        time.sleep(1.2)
    shot(r, "800_page")                                    # MENU 8 0: the SD Card page, Export highlighted
    r.keys("0")
    time.sleep(4.0)
    r.shot("install_%s_800_saving" % A.bg)                 # no settle: it is moving
    time.sleep(25)
    shot(r, "800_done")
    r.keys("AB")
    time.sleep(3)
    check(screen(r) == 0, "Menu 800: a short [A/B] closes the completed dialog (screen %#x)" % screen(r))
    files = card_files(r)
    check(len(files) == 1 and files[0][1] == 0x50100, "Menu 800 wrote one whole .d74 to the card: %s" % files)
    log = open(os.path.join(r.d, "qemu.log"), errors="replace").read()
    check("SWRST" not in log, "no firmware software reset during the save (qemu.log)")

    # ---- 4. Full Reset
    menu(r, "9", "9", "9")
    check(screen(r) != 0, "MENU 9 9 9 opened the reset list")
    shot(r, "999_vfo")
    r.keys("DOWN")
    time.sleep(1.2)
    shot(r, "999_partial")
    r.keys("DOWN")
    time.sleep(1.2)
    shot(r, "999_full")
    r.keys("ENT")
    time.sleep(3)
    shot(r, "999_sure")
    r.keys("AB")
    time.sleep(10)
    b0 = region(r, 0, 1)[0]
    check(b0 == 0xFF, "the confirm took: store byte 0 = %02X" % b0)
    r.warm_reset(wait=45)
    to_main_after_restart(r, "after reset")
    shot(r, "main_after_reset")
    sel, ents = mycall(r)
    check(all(c == "" for c, _ in ents), "Full Reset cleared every Menu 610 entry: %s" % (ents,))
    menu(r, "6", "1", "0")
    check(screen(r) != 0, "Menu 610 opened after the reset")
    shot(r, "610_after_reset")
    leave(r)

    # ---- 5. Menu 810
    menu(r, "8", "1", "0")
    check(screen(r) != 0, "Menu 810 opened the card's file list (screen %#x)" % screen(r))
    shot(r, "810_list")
    r.keys("ENT")
    time.sleep(2)
    time.sleep(40)
    shot(r, "810_done")
    r.keys("AB")
    time.sleep(6)
    print("INFO after [A/B]: screen %#x, 610 %s" % (screen(r), mycall(r)), flush=True)
    if screen(r) != 0:
        to_main_after_restart(r, "after restore", limit=60)
    shot(r, "main_after_restore")
    sel, ents = mycall(r)
    check(ents[0][0] == "N0CALL" and sel == 0, "Menu 810 put Menu 610 back: entry %d %s" % (sel + 1, ents))
    menu(r, "6", "1", "0")
    shot(r, "610_after_restore")
    leave(r)

    # ---- 6. what the page's USB write leaves: fvd74.plan's own steps, applied to the regions
    v = fvd74.values(VALUES)
    regs = {o: bytearray(region(r, o, n)) for o, n in ((fvmenu.MYCALL_SEL, fvd74.MYCALL_AREA), (0xF00, 0x100))}

    def get(off, n):
        for o, b in regs.items():
            if o <= off and off + n <= o + len(b):
                return bytes(b[off - o:off - o + n])
        raise SystemExit("b_install: no region for %#x" % off)
    steps, notes, _ = fvd74.plan(get, v)
    for off, b in steps:
        for o, buf in regs.items():
            if o <= off < o + len(buf):
                buf[off - o] = b
    for o, buf in regs.items():
        poke(r, o, bytes(buf))
    time.sleep(3)
    d = fvd74.decode(region(r, 0, 0x1000))
    got = (d["mycall"]["call"], d["dmr_id"], d["nxdn_id"], d["slot"], len(d["favourites"]))
    check(got == ("N0CALL", 3112345, 1234, 2, 2), "the store holds the step-1 values: %s" % (got,))
    for num, what in (("650", "dmr_id"), ("653", "slot"), ("654", "frank_tx"), ("660", "p25_id"),
                      ("670", "nxdn_id"), ("610", "mycall")):
        menu(r, *num)
        check(screen(r) != 0, "Menu %s opened" % num)
        shot(r, "%s_after_write" % num)
        check(leave(r), "back to the main screen from Menu %s" % num)

    # ---- the destination list, band A in DV
    for _ in range(8):
        if r.band(0)["class"] == 3 and r.band(0)["mode"] == 0:
            break
        r.keys("MODE")
        time.sleep(3)
    shot(r, "main_dv")
    r.keys("F")
    time.sleep(1.2)
    r.keys("MHZ")
    time.sleep(2.5)
    check(screen(r) != 0, "F + [*MHz] opened the list")
    shot(r, "dest_open")
    for _ in range(6):                                   # past the six mode rows: the first favourite
        r.keys("DOWN")
        time.sleep(0.5)
    shot(r, "dest_fav")
    for _ in range(4):
        if screen(r) == 0:
            break
        r.keys("LEFT")
        time.sleep(1.2)


def main():
    global A
    ap = argparse.ArgumentParser()
    ap.add_argument("--bg", choices=("black", "white"), required=True)
    ap.add_argument("--flash", default=os.path.join(FV, "build", "emu", "flash.b.bin"))
    ap.add_argument("--dir", default=os.path.join(FV, "build", "emu", "binstall"))
    A = ap.parse_args()
    r = Radio(A.dir + "_" + A.bg, A.flash, cat=None, reboot=True)
    r.start()
    try:
        r.power_on()
        journey(r)
    finally:
        r.stop()
    print("\n%d failed" % len(fails))
    for f in fails:
        print("  FAIL " + f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
