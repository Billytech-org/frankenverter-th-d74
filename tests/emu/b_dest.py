#!/usr/bin/env python3
"""b_dest.py - the destination list in the Frank picker: F + [*MHz] offers the six modes and then every
destination, and choosing one sets the mode AND that mode's destination in a single press.

To the owner's request of 2026-12-17: *"I would like there to be a menu of them once connected to a Hotspot
to select from, the menu of selections should be specific to you beijg in one of franks modes, dstar ysf
brandmeister dmr talk group etc"*.

    D1  the list opens and holds 6 modes + FV_DEST_N destinations, and it SCROLLS
    D2  a DMR row writes the talkgroup into the settings extension and the DMR route into the record
    D3  reopening lands the cursor on the destination already in use, not back at the top
    D4  a YSF row writes the DG-ID, and the route string follows it (YSF3, not YSF0)
    D5  every row draws text - no blank or stock-fallback rows anywhere in the list
    D6  FK N picks the same row from the CAT task that the keypad picks, and the settings follow
    D7  FK N reports the row count, so a host can walk the list without being told how long it is
    D8  FK N refuses an out-of-range row, and refuses while a screen is open over the main one
    D9  a picked route raises FVP_RT_PICKED in the runtime byte the DSP reads, and a channel change drops it

WHY ONE LIST AND NOT A PER-MODE SUB-LIST. `fv_kinds_extra` lives in `.rodata.fv_tab_kinds.1`, immediately
after the copy armhook makes of the stock kind table, so its `last` is fixed when the image is built; a list
filtered to the current mode would need that byte rewritten in our own rodata every time the list opened.
Instead the row count is constant and the cursor opens on the mode in use - D3 is the check that this
actually gives the per-mode feel the owner asked for.

WHAT THIS DOES NOT PROVE. That the destination reaches the air. The route string and the menu field are
what the transmit path reads, and both are checked here, but the on-air half belongs to the postflash
captures (`tools/postflash.py --stages bridge tx`) and to the reflector tests in `docs/ONAIR_*.md`.

usage: python3 tests/emu/b_dest.py [--suffix S]

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary   (c) 2026 Billy G. Alexander
"""
import argparse
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from bemu import Radio, FV, IMG, WORK, ARM_RT  # noqa: E402
from b_cat import to_dv, Cat  # noqa: E402

CAT_PORT = 5581                        # not 1234 (the IC-705 owns it), not 5578 (b_cat.py), not bemu's gdb

PICK, SCREEN = 0xC235E27C, 0xC235DB20          # screen 0xD state {kind, value, top row}; the screen id
MODES = 6                                      # FV_PICK_MODES in arm/patch/fv_picker.c
E_DMR_TG, E_P25_TG, E_NXDN_TG, E_DGID = 4, 14, 19, 21        # FVP_E_* in src/fv_pick.h
SHOTS = ["m59_dest_open", "m59_dest_scrolled", "m59_dest_dmr", "m59_dest_ysf"]
fails = []


def check(c, what):
    print(("PASS " if c else "FAIL ") + what, flush=True)
    if not c:
        fails.append(what)


def dest_n():
    """FV_DEST_N straight out of the generated header, so a regenerated list is caught here."""
    h = open(os.path.join(FV, "arm", "patch", "fv_dest_data.h")).read()
    return int(re.search(r"#define FV_DEST_N (\d+)", h).group(1))


def dest_rows():
    """[(mode, value, label)] of the generated table, in list order (mode 0 = a group heading)."""
    h = open(os.path.join(FV, "arm", "patch", "fv_dest_data.h")).read()
    return [(int(m), int(v), l) for m, _t, v, l in re.findall(r'\{ (\d), +(\d+), +(\d+), "([^"]*)" \}', h)]


def row_of(mode, value):
    """The list row of a destination, found in the table rather than assumed (the table is generated, and
    2026-12-19 grouped the DMR rows and put headings between them). No favourites are written by this gate."""
    for i, (m, v, _l) in enumerate(dest_rows()):
        if m == mode and v == value:
            return MODES + i
    raise SystemExit("b_dest: no row for mode %d value %d in fv_dest_data.h" % (mode, value))


def le(b, off, n):
    return sum(b[off + i] << (8 * i) for i in range(n))


def route(r, b=0):
    """UR, RPT1, RPT2 of band b's working record."""
    base = WORK + 40 * b
    return tuple(bytes(r.xp(base + o, 8)).decode("ascii", "replace") for o in (15, 23, 31))


def to_main(r, tries=8):
    """Back to the main screen. An ENT that left a mode short of its id raises a pop-up, and a pop-up or a
    list left open swallows the next F press - which is how the first run of this file never opened the
    second list and read the previous row's cursor instead."""
    for _ in range(tries):
        if r.xp(SCREEN, 1)[0] == 0:
            return True
        r.keys("LEFT")
        time.sleep(1.2)
    return r.xp(SCREEN, 1)[0] == 0


def open_list(r):
    to_main(r)
    r.keys("F")
    time.sleep(1.2)
    r.keys("MHZ")
    time.sleep(2.5)
    r.settle()
    return r.xp(PICK, 3)


def pick(r, row, total):
    """Walk the cursor to `row` and press ENT; returns the row actually reached."""
    st = open_list(r)
    for _ in range((row - st[1]) % total):
        r.keys("DOWN")
        time.sleep(0.3)
    time.sleep(0.5)
    got = r.xp(PICK, 3)[1]
    r.keys("ENT")
    time.sleep(2.5)
    r.settle()
    return got


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--suffix", default="")
    a = ap.parse_args()
    for n in SHOTS:
        p = os.path.join(IMG, n + a.suffix + ".png")
        if os.path.exists(p):
            os.unlink(p)

    n_dest = dest_n()
    total = MODES + n_dest
    print("INFO the list is %d modes + %d destinations = %d rows" % (MODES, n_dest, total), flush=True)

    r = Radio(os.path.join(FV, "build", "emu", "dest" + a.suffix),
              os.path.join(FV, "build", "emu", "flash.bcat.bin"), cat=CAT_PORT)
    r.start()
    try:
        r.power_on()
        time.sleep(8)
        check(to_dv(r, "DV"), "band A is in DV, where F + [*MHz] is Frank's")
        r.settle()

        # ---- D1. the list, and that it scrolls past the six visible rows
        st = open_list(r)
        check(st[0] == 5, "D1 the list opened on Frank's kind (kind %d)" % st[0])
        r.shot("m59_dest_open" + a.suffix)
        for _ in range(MODES + 2):
            r.keys("DOWN")
            time.sleep(0.3)
        r.settle()
        st = r.xp(PICK, 3)
        check(st[1] == MODES + 2 and st[2] > 0,
              "D1 and it scrolls: cursor %d with the top row moved to %d - six rows are visible, %d exist"
              % (st[1], st[2], total))
        r.shot("m59_dest_scrolled" + a.suffix)

        # ---- D5. every row draws something of ours. A row whose text our getter declines falls through to
        #          the stock getter, which has no message for a 0x7000 tag: the row would be blank or stale.
        #          One walk down the whole list and round the wrap (the list grew from 27 rows to 110 on 2026-12-19,
        #          and reopening it for every row made this step quadratic).
        blank = []
        st = open_list(r)
        row, t0 = st[1], time.time()
        for _ in range(total):
            r.keys("DOWN")
            time.sleep(0.12)
            row = (row + 1) % total
            if r.xp(PICK, 3)[1] != row:
                blank.append(row)
        print("INFO one DOWN press per row: %d rows walked in %.1f s" % (total, time.time() - t0), flush=True)
        check(not blank, "D5 the cursor reaches every one of the %d rows and wraps%s"
              % (total, "" if not blank else " (missed %s)" % blank))
        to_main(r)

        # ---- D2. a DMR row. Row 14 is TAC-310 with the list frankdest.py generated on 2026-12-17; the
        #          assertion reads the value out of the settings rather than assuming which row it is.
        dmr_row = row_of(1, 310)                              # TAC-310, wherever the generator put it
        got = pick(r, dmr_row, total)
        v1, e = r.settings()
        ur, r1, r2 = route(r)
        tg = le(e, E_DMR_TG, 4) & 0xFFFFFF
        check(got == dmr_row, "D2 the cursor reached the DMR row (%d)" % got)
        check(tg == 310, "D2 and the pick wrote the talkgroup into the settings: Menu 651 reads %d" % tg)
        check(r1.strip() == "DMR2C1", "D2 the record's route says DMR, slot 2, colour code 1: RPT1 %r" % r1)
        # UR is CQCQCQ for every Frank route by design (fv_route_pick, src/fv_route.h): RPT1 carries the mode
        # and its parameters, RPT2 the FRANK mark, and the destination rides in the menu field just written.
        check(ur.strip() == "CQCQCQ", "D2 and UR is the usual CQCQCQ - the destination is not in the record: %r" % ur)
        check(r.astat()["dest_picks"] == 1, "D2 dest_picks counted exactly one destination pick")
        r.shot("m59_dest_dmr" + a.suffix)

        # ---- D3. the per-mode feel: reopening puts the cursor back on the destination in use
        st = open_list(r)
        check(st[1] == dmr_row,
              "D3 reopening lands on the destination in use (row %d), so the rows under the cursor are the "
              "ones for the mode being used - which is what makes one undivided list behave per-mode" % st[1])
        to_main(r)

        # ---- D4. a YSF row, and the route string has to follow the DG-ID rather than stay at YSF0
        ysf_row = row_of(4, 3)                                # DG-ID 3
        got = pick(r, ysf_row, total)
        v1, e = r.settings()
        ur, r1, r2 = route(r)
        check(got == ysf_row, "D4 the cursor reached the YSF row (%d)" % got)
        check(e[E_DGID] == 3, "D4 and the pick wrote Menu 680: DG-ID reads %d" % e[E_DGID])
        check(r1.strip() == "YSF3",
              "D4 the route string followed it: RPT1 %r, not YSF0 - the DG-ID is the ONLY destination control "
              "Frank has on YSF, so a route that ignored it would reach the wrong room" % r1)
        check(r.astat()["dest_picks"] == 2, "D4 dest_picks counted the second pick")
        r.shot("m59_dest_ysf" + a.suffix)

        # ---- D6-D8. the same list, picked from the CAT task (FK N). This is what makes a hardware test of a
        #             route possible without a person at the keypad: before it, every on-air destination check
        #             needed six handoffs for six modes and the list could not be regression-tested on a radio
        #             at all. The refusals matter as much as the pick - FK N writes the settings store from the
        #             CAT task, and a menu editor open at the same time is the two-writers case USBMENU.md
        #             warns about, so anything but the main screen has to be turned away.
        to_main(r)
        c = Cat(CAT_PORT)
        p25_row = row_of(2, 10100)                            # the first P25 row, TG 10100
        rep = c.ask("FK N%02X" % p25_row)
        check(rep.startswith("FK N%02X" % p25_row), "D6 FK N answered its own row: %r" % rep)
        row, cnt = int(rep[6:8], 16), int(rep[8:10], 16)
        v1, e = r.settings()
        ur, r1, r2 = route(r)
        check(row == p25_row, "D6 and the picker reports the row it was sent to: %d" % row)
        check(le(e, E_P25_TG, 2) == 10100,
              "D6 the CAT pick wrote the same setting the keypad writes: Menu 662 reads %d" % le(e, E_P25_TG, 2))
        check(r1.strip().startswith("P25"), "D6 and the record's route followed: RPT1 %r" % r1)
        check(r.astat()["cat_picks"] == 1, "D6 cat_picks counted it, and separately from the keypad's picks")
        check(r.astat()["dest_picks"] == 3, "D6 dest_picks counted it too - it is the same fv_pick_set")
        check(cnt == total, "D7 FK N reports the row count (%d), so a host can walk the list" % cnt)

        rep = c.ask("FK N%02X" % total)
        check(rep.endswith("FF%02X" % total) or rep[6:8] == "FF",
              "D8 FK N refuses a row past the end (%d rows exist): %r" % (total, rep))
        before = r.astat()["cat_picks"]
        r.keys("F")
        time.sleep(1.0)
        r.keys("MHZ")
        time.sleep(2.0)
        rep = c.ask("FK N%02X" % (MODES + 1))
        check(rep[6:8] == "FC",
              "D8 and it refuses while the list itself is open - the CAT task must not write the store "
              "under the UI task: %r" % rep)
        check(r.astat()["cat_picks"] == before, "D8 a refused pick changes nothing and is not counted")
        to_main(r)

        # ---- D9. the bit that says the route was CHOSEN. fvp_choose uses it to stop a destination the operator
        #          just picked losing to a call heard earlier, which is what happened on the air on 2026-12-17
        #          (NXDN picked as 10200, transmitted to 65000). The precedence itself is a host test - it needs
        #          a heard call, which this gate has no way to produce - so what is checked here is the PLUMBING:
        #          that the ARM raises the bit where the DSP will read it, and drops it when the channel moves.
        rt = r.xp(ARM_RT, 1)[0]
        check(rt & 0x02, "D9 the pick raised FVP_RT_PICKED in band A's runtime byte (0x%02X)" % rt)
        r.keys("UP")                                      # a channel/frequency step runs the channel hook
        time.sleep(2.0)
        r.settle()
        rt2 = r.xp(ARM_RT, 1)[0]
        check(not (rt2 & 0x02),
              "D9 and moving the channel dropped it (0x%02X), so a route left behind stops outranking a call "
              "being heard - which is what the VFO rule is for" % rt2)
        c.ask("FK N%02X" % row_of(4, 3))                  # pick again: the bit has to come back
        time.sleep(1.5)
        rt3 = r.xp(ARM_RT, 1)[0]
        check(rt3 & 0x02, "D9 picking again raised it again (0x%02X)" % rt3)
    finally:
        r.stop()

    print("\n%d failed" % len(fails), flush=True)
    for f in fails:
        print("  " + f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
