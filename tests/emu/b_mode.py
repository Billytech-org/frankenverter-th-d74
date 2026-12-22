#!/usr/bin/env python3
"""b_mode.py - the [MODE] key on band A walks the Frank modes (arm/patch/fv_picker.c fv_mode_step / fv_mode_key).

    python3 tests/emu/b_mode.py [--randram SEED] [--suffix S]

Rows:
  M1  band A, band B in FM: MODE steps FM -> DV (Auto) -> DMR -> P25 -> NXDN -> YSF -> M17 -> FM, and the
      working record carries the same route the mode list writes for each mode
  M2  entering DV always starts at Auto (the route is put back when M17 is left)
  M3  band B's own MODE cycle is untouched (FM -> DV -> AM -> ...)
  M4  with band B in DV, band A cannot have DV at all - the stock firmware refuses the step in silence - and the
      radio says why: the pop-up "FRANK: DV is on band B"
  M5  the mode list still opens on F + [*MHz] and its first row reads "Auto (D-STAR)"
  M6  with the record's DR flag set - DV/DR Select = DR, as the owner's radio had it - the digital half of band
      A's two-entry cycle is DR, not DV (user manual: "Band A: FM/NFM -> DR (DV) -> (Returns to FM/NFM)")
  M7  and then one more press turns that DR into DV at Auto, through the firmware's own DV/DR switch
  M8  leaving M17 hands DV/DR Select back to DR and lands on FM
  M9  so the next lap offers DR again, and the one after it DV at Auto

Uses make emu-flash output (build/emu/flash.b.bin). Screenshots ch40_m*_ (never overwritten; chapter 39 kept the ch39_ set).
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from bemu import Radio, FV, CLASS, WORK  # noqa: E402

MARK = "FRANK  G"
KW_DR = 2
CLS = {0: "FM", 1: "NFM", 2: "DR", 3: "DV", 4: "LSB", 5: "USB", 6: "CW", 7: "AM", 8: "WFM"}
ROUTE = ("DIRECT", "DMR", "P25", "NXD", "YSF", "M17")          # RPT1's prefix per mode (fv_route_pick)
fails = []


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what, flush=True)
    if not cond:
        fails.append(what)


def log(*a):
    print(*a, flush=True)


def cls(r, b=0):
    return r.xp(CLASS + 20 * b + 2, 1)[0]


def mode_of(r):
    """The Frank mode band A's working record holds: 0 Auto, 1 DMR ... 5 M17, or -1 for anything else."""
    w = r.work(0)
    if w["rpt2"] != MARK:
        return 0
    for i, p in enumerate(ROUTE[1:], 1):
        if w["rpt1"].startswith(p):
            return i
    return -1


def session(tag, randram):
    d = os.path.join(FV, "build", "emu", "b_mode")
    r = Radio(d, os.path.join(FV, "build", "emu", "flash.b.bin"), randram=randram)
    r.start()
    try:
        r.power_on()
        check(cls(r) == 0 and cls(r, 1) == 0, f"M0 both bands start in FM: A {CLS.get(cls(r))} B {CLS.get(cls(r, 1))}")

        # M1 / M2: the whole cycle, twice round, so the return to Auto is checked as well as the first entry
        want = [(3, 0), (3, 1), (3, 2), (3, 3), (3, 4), (3, 5), (0, 0)]        # (class, Frank mode) per press
        for lap in range(2):
            for i, (wc, wm) in enumerate(want, 1):
                r.keys("MODE", gap=0.6)
                c, m = cls(r), mode_of(r)
                if lap == 0:
                    r.shot(f"ch40_m1_{i:02d}{tag}")
                row = "M1" if lap == 0 else "M2"
                check(c == wc and m == wm,
                      f"{row} lap {lap} press {i}: class {CLS.get(c, c)} mode {m} (want {CLS.get(wc)} {wm})")

        # M3: band B steps as it always did, and band A's route is not touched by it
        before = r.work(0)
        r.keys("AB", gap=0.8)
        bcls = [cls(r, 1)]
        for _ in range(2):
            r.keys("MODE", gap=0.8)
            bcls.append(cls(r, 1))
        log("INFO band B classes:", [CLS.get(x, x) for x in bcls])
        check(bcls[0] == 0 and bcls[1] == 3 and bcls[2] not in (0, 3) and r.work(0) == before,
              f"M3 band B cycles on its own ({[CLS.get(x, x) for x in bcls]}) and band A's route is untouched")

        # M4: band B holds DV -> band A cannot step into DV, and the radio says so
        r.keys("MODE", gap=0.8)                                 # band B back towards FM
        while cls(r, 1) != 3:
            r.keys("MODE", gap=0.8)
        r.keys("AB", gap=0.8)                                   # back to band A
        while cls(r) != 0:                                      # leave band A in FM
            r.keys("MODE", gap=0.8)
        a0 = r.astat()
        r.keys("MODE", gap=0.2)
        shot = r.shot(f"ch40_m4_dv_on_b{tag}")
        a1 = r.astat()
        c = cls(r)
        log(f"INFO after the refused press: A {CLS.get(c, c)} B {CLS.get(cls(r, 1))}; "
            f"pop-ups {a0['popups']} -> {a1['popups']} ({shot})")
        check(c == 0 and a1["popups"] - a0["popups"] == 1 and a1["pp_calls"] - a0["pp_calls"] == 1,
              f"M4 band A stays in FM while band B holds DV, with one pop-up ({CLS.get(c, c)}, "
              f"{a1['popups'] - a0['popups']} pop-ups)")

        # M5: the list still opens and reads Auto (D-STAR)
        r.keys("AB", gap=0.8)                                   # band B ...
        while cls(r, 1) != 0:                                   # ... back to FM, so band A may have DV again
            r.keys("MODE", gap=0.8)
        r.keys("AB", gap=0.8)
        while cls(r) != 3:
            r.keys("MODE", gap=0.8)
        r.keys("F", gap=0.6)
        r.keys("MHZ", gap=0.6)
        st = r.xp(0xC235E27C, 3)
        r.shot(f"ch40_m5_list{tag}")
        check(st[0] == 5, f"M5 F + [*MHz] still opens Frank's list (kind {st[0]})")
        r.keys("ENT", gap=0.8)                                  # take Auto: the list closes, band A stays in DV

        # M6 / M7 / M8: the owner's radio, where the MODE key could not reach DV at all. Kenwood's cycle for
        # band A is two entries wide - "FM/NFM -> DR (DV) -> (Returns to FM/NFM)" - and which of DV and DR that
        # one slot holds is the Digital Function Menu's DV/DR Select, not a step of the key. The handler
        # (0xC008D738) turns its stepped DV into DR when
        #    DV/DR Select == 0 (the byte 0xC0011E32 reads, 1 = DV, 0 = DR, written by 0xC0011E2A), and
        #    a DR repeater is selected (0xC001717E != 0xFFFF; 0xC0011950 refuses mode 7 without one).
        # The two pokes below are that setting and that selection - what F + [MODE] -> DV/DR Select and the DR
        # list do on the radio - so the firmware's own code produces the DR step, not the test.
        while cls(r) != 0:                                      # band A back to FM
            r.keys("MODE", gap=0.8)
        sel = struct.unpack("<I", r.xp(WORK + 0x58, 4))[0]       # 0xC235C1F8 -> the DV/DR Select byte
        rpt = struct.unpack("<I", r.xp(0xC235BC94 + 0x24, 4))[0]  # -> the selected DR repeater (halfword)
        ok = 0xC2000000 <= sel < 0xC2400000 and 0xC2000000 <= rpt < 0xC2400000
        log(f"INFO DV/DR Select byte at {sel:#010x}" + (f" = {r.xp(sel, 1)[0]}" if ok else " (not RAM)") +
            f", DR repeater halfword at {rpt:#010x}" +
            (f" = {struct.unpack('<H', r.xp(rpt, 2))[0]:#06x}" if ok else " (not RAM)"))
        check(ok, f"M6a both pointers are in RAM (DV/DR Select {sel:#010x}, DR repeater {rpt:#010x})")
        if ok:
            r.poke(rpt, b"\x00\x00")                            # a DR repeater is selected
            r.poke(sel, b"\x00")                                 # DV/DR Select = DR
        a0 = r.astat()
        r.keys("MODE", gap=0.8)
        c = cls(r)
        r.shot(f"ch40_m6_dr{tag}")
        check(c == KW_DR, f"M6 with DV/DR Select = DR the digital half of band A's cycle is DR "
                          f"(class {CLS.get(c, c)})")

        r.keys("MODE", gap=0.8)
        c, m, a1 = cls(r), mode_of(r), r.astat()
        r.shot(f"ch40_m7_dv_from_dr{tag}")
        check(c == 3 and m == 0 and a1["mode_dv"] - a0["mode_dv"] == 1,
              f"M7 the next press turns DR into DV at Auto (class {CLS.get(c, c)} mode {m}, "
              f"mode_dv {a1['mode_dv'] - a0['mode_dv']})")

        for _ in range(5):                                      # Auto -> DMR -> P25 -> NXDN -> YSF -> M17
            r.keys("MODE", gap=0.6)
        check(mode_of(r) == 5 and cls(r) == 3, f"M8a the walk still reaches M17 (mode {mode_of(r)})")
        # Leaving M17 steps out of DV - which always works - and gives DV/DR Select back as a setting only, so
        # the DR step comes back at the next lap without this press landing in DR (see fv_picker.c).
        rsel = struct.unpack("<I", r.xp(WORK + 0x58, 4))[0]
        log(f"INFO before the last press: DV/DR Select {rsel:#010x} = "
            f"{r.xp(rsel, 1)[0] if 0xC2000000 <= rsel < 0xC2400000 else -1}")
        r.keys("MODE", gap=1.0)
        rsel = struct.unpack("<I", r.xp(WORK + 0x58, 4))[0]
        c, selnow = cls(r), (r.xp(rsel, 1)[0] if 0xC2000000 <= rsel < 0xC2400000 else -1)
        r.shot(f"ch40_m8_back_to_fm{tag}")
        check(c == 0 and selnow == 0,
              f"M8 leaving M17 lands on FM with DV/DR Select handed back to DR (class {CLS.get(c, c)}, "
              f"DV/DR Select {selnow})")

        # M9: and the next lap offers DR again, so nothing of the owner's was taken away
        r.keys("MODE", gap=0.8)
        c = cls(r)
        r.shot(f"ch40_m9_dr_again{tag}")
        check(c == KW_DR, f"M9 the next lap's digital step is DR again (class {CLS.get(c, c)})")
        r.keys("MODE", gap=0.8)
        check(cls(r) == 3 and mode_of(r) == 0,
              f"M9b and the one after it is DV at Auto again (class {CLS.get(cls(r), cls(r))} mode {mode_of(r)})")
    finally:
        r.stop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--randram")
    ap.add_argument("--suffix", default="")
    a = ap.parse_args()
    session((f"_rand{a.randram}" if a.randram else "") + a.suffix, a.randram)
    print("b_mode: " + ("ALL PASS" if not fails else f"{len(fails)} FAILED"))
    for f in fails:
        print("  FAILED " + f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
