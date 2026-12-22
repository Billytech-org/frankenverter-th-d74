#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""b_skeleton.py - part B Task 5: the ARM patch boots, the channel hook runs, fv_rt follows VFO / MR / CALL, the
DSP sees the ARM header, the boot epoch clears one-shot state once per start (audit A4 / T10).
python3 tests/emu/b_skeleton.py [--randram SEED] [--warm] [--swrst] [--tag T]"""
import argparse
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bemu import Radio, FV, EPOCH, MAILBOX, arm_sym  # noqa: E402

fails = []


def check(c, what):
    print(("PASS " if c else "FAIL ") + what)
    if not c:
        fails.append(what)


def want_rt(r, b):
    """The runtime byte band b should have: FVP_RT_VFO on the VFO and not on CALL (fv_on_vfo)."""
    s = r.band(b)
    return 1 if s["mode"] == 0 and s["call"] == 0 else 0


def rt_rows(r, what):
    rt = r.rt()
    check(rt[0] == want_rt(r, 0) and rt[1] == want_rt(r, 1),
          f"{what}: rt {rt.hex()}, band A {r.band(0)}, band B {r.band(1)}")


def epoch_rows(r, tag):
    """A4 without a reset: a stale flag plus a cleared epoch word must be cleared by the next hook call."""
    b0 = r.astat()["boots"]
    check(r.xp(EPOCH, 4) == b"FVB1", f"epoch word set after boot: {r.xp(EPOCH, 4)!r}")
    once = arm_sym("fv_once")
    r.poke(once, struct.pack("<III", arm_sym("fv_hdr"), 1, 1))      # msg -> some text, txb_frank, picking
    r.poke(EPOCH, bytes(4))                                         # what the DSP loader leaves at a new start
    r.keys("UP")                                                    # chan hook -> fv_boot_check
    time.sleep(3)
    o = r.once()
    check(o["msg"] == 0 and o["txb_frank"] == 0 and o["picking"] == 0, f"one-shot state cleared: {o}")
    check(r.astat()["boots"] == b0 + 1 and r.xp(EPOCH, 4) == b"FVB1", f"boots {b0}->{r.astat()['boots']}")
    r.keys("DOWN")
    time.sleep(3)
    check(r.astat()["boots"] == b0 + 1, "no second clear while the epoch word holds")
    r.shot(f"ch36_t5_epoch{tag}")
    rt_rows(r, "after the epoch rows")


def reload_row(r, tag):
    """Review item 1: a new epoch in mid-session (a DSP reload rewrites the epoch line) reached first from band B's
    channel hook must leave band A's VFO bit set (both bands recomputed, not zeroed)."""
    b0 = r.astat()["boots"]
    r.keys("AB")                                                    # band B is the control band
    time.sleep(2)
    r.poke(EPOCH, bytes(4))
    r.keys("UP")                                                    # band B channel change: chan hook(1)
    time.sleep(3)
    r.shot(f"ch36_t5_reload_band_b_step{tag}")
    s = r.astat()
    check(s["chan_band"] == 1 and s["boots"] == b0 + 1, f"band B hook ran the new epoch: band {s['chan_band']}, "
                                                        f"boots {b0}->{s['boots']}")
    check(r.rt()[0] == 1, f"band A's VFO bit kept after a mid-session epoch: rt {r.rt().hex()}")
    rt_rows(r, "after the mid-session epoch")
    r.keys("DOWN")
    r.keys("AB")
    time.sleep(2)


def dr_rows(r, tag):
    """Review M6: band A in DR is not on the VFO (rt 0); MODE leaves DR for the VFO (rt 1)."""
    r.keys("MODE")                                                  # band A FM -> DV
    time.sleep(6)
    r.shot(f"ch36_t5_dv{tag}")
    rt_rows(r, "DV on the VFO")
    r.keys("1")                                                     # [VFO] in DV: DR (chapter 34 5.3, fn 0x62)
    time.sleep(6)
    r.shot(f"ch36_t5_dr{tag}")
    check(r.band(0)["mode"] == 2 and r.rt()[0] == 0, f"DR: rt {r.rt().hex()} band {r.band(0)}")
    r.keys("MODE")                                                  # MODE in DR: VFO in FM (chapter 34 5.3; [VFO]
    time.sleep(6)                                                   # in DR stays in DR)
    r.shot(f"ch36_t5_dr_mode_vfo{tag}")
    check(r.band(0)["mode"] == 0 and r.rt()[0] == 1, f"MODE from DR, VFO: rt {r.rt().hex()} band {r.band(0)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--randram")
    ap.add_argument("--warm", action="store_true")
    ap.add_argument("--swrst", action="store_true", help="machine reset that keeps RAM (audit T10)")
    ap.add_argument("--tag", default="", help="suffix for the run directory and screenshot names")
    a = ap.parse_args()
    tag = (f"_rand{a.randram}" if a.randram else "") + ("_warm" if a.warm else "") + ("_swrst" if a.swrst else "") + ("_" + a.tag if a.tag else "")
    r = Radio(os.path.join(FV, "build", "emu", "b5" + tag), os.path.join(FV, "build", "emu", "flash.b.bin"),
              randram=a.randram, reboot=a.swrst or a.warm)          # a reset restarts QEMU instead of ending it
    r.start()
    try:
        r.power_on()
        if a.warm:
            r.warm_reset()
        r.shot(f"ch36_t5_boot{tag}")
        hdr = r.xp(0xC016E000, 8)
        check(hdr[:4] == b"FVA1", f"ARM header {hdr.hex()}")
        s = r.astat()
        check(s["chan_calls"] > 0, f"channel hook ran at boot: {s['chan_calls']}")
        check(s["boots"] >= 1, f"boot epoch set: {s['boots']} (>= 1: a DSP reload also starts an epoch, LESSONS B5)")
        check(r.rt()[0] == 1 and r.band(0)["mode"] == 0, f"VFO: rt {r.rt().hex()} band {r.band(0)}")
        rt_rows(r, "both bands at boot")
        time.sleep(3)
        p = r.pub()
        check(p["ok"] and p["arm_present"] == 1 and p["arm_rt"] == 1, f"DSP sees the ARM: {p}")
        n0 = r.astat()["chan_calls"]
        r.keys("UP")
        time.sleep(3)
        r.shot(f"ch36_t5_vfo_step{tag}")
        n1 = r.astat()["chan_calls"]
        check(1 <= n1 - n0 <= 4, f"VFO step: {n1 - n0} hook calls (R5: about 2)")
        r.keys("DOWN")
        r.keys("2")                                     # [MR]
        time.sleep(3)
        r.shot(f"ch36_t5_mr{tag}")
        check(r.band(0)["mode"] == 1 and r.rt()[0] == 0, f"MR: rt {r.rt().hex()} band {r.band(0)}")
        time.sleep(3)
        check(r.pub()["arm_rt"] == 0, "DSP sees rt 0 on MR")
        r.keys("1")                                     # back to VFO ([VFO], as in Task 3)
        time.sleep(3)
        check(r.rt()[0] == 1, f"VFO again: rt {r.rt().hex()}")
        r.keys("3")                                     # [CALL]
        time.sleep(3)
        r.shot(f"ch36_t5_call{tag}")
        check(r.band(0)["call"] == 1 and r.rt()[0] == 0, f"CALL: rt {r.rt().hex()} band {r.band(0)}")
        r.keys("3")
        time.sleep(3)
        check(r.rt()[0] == 1, "CALL off: rt 1")
        r.keys("AB")                                    # band B selected: band A's bit unchanged
        time.sleep(3)
        check(r.rt()[0] == 1, f"band B selected: rt {r.rt().hex()}")
        r.shot(f"ch36_t5_band_b{tag}")
        rt_rows(r, "band B selected, both bands")
        r.keys("AB")
        epoch_rows(r, tag)
        reload_row(r, tag)
        dr_rows(r, tag)
        if a.swrst:
            r.poke(arm_sym("fv_once"), struct.pack("<I", arm_sym("fv_hdr")))   # a stale pop-up text
            r.swrst()
            r.shot(f"ch36_t5_after_swrst{tag}")
            check(r.once()["msg"] == 0, "after SWRST: fv_once.msg cleared")
            check(r.astat()["boots"] >= 1 and r.xp(EPOCH, 4) == b"FVB1", f"after SWRST: boots {r.astat()['boots']}")
            check(r.xp(MAILBOX, 1)[0] in (0, 1, 2), f"mailbox after SWRST: {r.xp(MAILBOX, 1).hex()} (normal start)")
            check(r.rt()[0] == 1, f"after SWRST: rt {r.rt().hex()}")
        log = open(os.path.join(r.d, "qemu.log"), errors="replace").read()
        resets = log.count("firmware requested a software reset")
        check(resets == 0, f"no firmware software resets: {resets}")
    finally:
        r.stop()
    print("b_skeleton: " + ("ALL PASS" if not fails else f"{len(fails)} FAILED"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
