#!/usr/bin/env python3
"""b_table.py - part B Task 10: the spec's behaviour table (section 2) end to end, by keys only, with the mode
badge checked on every row and the persistence and channel-change rules of decision D-B2.

    python3 tests/emu/b_table.py [--randram SEED]

One Radio on build/emu/flash.b.bin; the settings are entered through the Frank menu at the start (b_menu's
enter_settings), so no pick ever lacks the information it needs. Screenshots ch36_t10_*.

Rows T1-T10 are the spec's rows. The rest were renumbered once the radio was measured, and three of the spec's
rows are proved in other suites, so nothing in section 2 is unchecked:
  spec T11 (a memory pick is temporary) - there is no memory pick: the list is put on the screen through the
      stock STEP function, which is a VFO function (b_picker P8). T11 here checks that instead.
  spec T12, T13  -> T12, T13 here (Memory In over a channel; a VFO pick through MR / VFO and a power cycle).
  spec T14 (Auto puts the D-STAR route back)   -> b_picker P7.
  spec T15 (a CALL pick is temporary)          -> b_picker P9: the list does not open on CALL either.
  spec T16 (Frank transmit off: outline badge) -> b_badge K7, through Menu 654.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from bemu import Radio, FV, mic48  # noqa: E402
import b_badge  # noqa: E402
import b_dsp  # noqa: E402
import b_gate  # noqa: E402
from b_gate import check, has_id, log, on_air, sent  # noqa: E402
from b_menu import enter_settings  # noqa: E402
import b_picker  # noqa: E402
from b_picker import open_list, pick, screen, to_dv, to_plain_dv  # noqa: E402

ST = os.path.join(FV, "build", "st")
YSF, DSTAR = os.path.join(ST, "YSF_air.pcm"), os.path.join(ST, "dstar_n0test.pcm")
MARK = "FRANK  G"
DMR_ID, DMR_TG, CC = 3112345, 91, 3
fails = b_gate.fails


def badge(r, tag, label, outline=False, wait=3):
    """The badge column of the table; b_badge counts its own failures, which main() adds to ours."""
    b_badge.badge(r, f"ch36_t10_{tag}", label, outline=outline, wait=wait)


def route(r):
    w = r.work(0)
    return w["ur"], w["rpt1"], w["rpt2"]


def ptt(r, tag, mic):
    out, hr, dl, pb = sent(r, f"ch36_t10_{tag}", mic)
    return out, hr, dl, pb


def stock_dstar(out, hr, dl, what):
    h = on_air(out)
    check(h and h["rpt1"] == "DIRECT  " and h["rpt2"] == "DIRECT  " and h["crc"] and dl["txb_forced"] == 0,
          f"{what}: stock D-STAR DIRECT / DIRECT, not forced: {h} {dl}")


def chan_step(r):
    """A channel change: the lock and any temporary pick go with it (decision D-B2)."""
    r.keys("UP")
    time.sleep(3)
    r.keys("DOWN")
    time.sleep(3)


def memory_in(r, tag):
    """F + [2MR]: store the working channel. The emulator's Memory In opens on the first free channel."""
    r.keys("F")
    time.sleep(1.5)
    r.keys("2")
    time.sleep(2.5)
    r.shot(f"ch36_t10_{tag}_memory_in")
    r.keys("ENT")
    time.sleep(2)
    r.keys("ENT")
    time.sleep(4)
    r.shot(f"ch36_t10_{tag}_stored")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--randram")
    ap.add_argument("--suffix", default="")
    a = ap.parse_args()
    tag = (f"_rand{a.randram}" if a.randram else "") + a.suffix
    mic = mic48()
    set_before = None                                          # T13: Frank's settings as the first session left them
    d = os.path.join(FV, "build", "emu", "b10" + tag)
    r = Radio(d, os.path.join(FV, "build", "emu", "flash.b.bin"), randram=a.randram)
    r.start()
    try:
        r.power_on()
        r.shot(f"ch36_t10_boot{tag}")
        to_dv(r, "t10")
        b0, t0 = b_dsp.blocks(r), time.time()
        time.sleep(10)
        b_badge.RATE[0] = (b_dsp.blocks(r) - b0) / 2000.0 / (time.time() - t0)
        log(f"INFO DSP time / wall time {b_badge.RATE[0]:.3f}")
        enter_settings(r, tag)                                 # every ID, TG and code, through the menu
        dstar_route = route(r)
        log(f"INFO the D-STAR route the VFO starts with: {dstar_route}")

        # T1 VFO Auto, nothing heard: stock D-STAR, FRNK filled
        badge(r, f"t1_before{tag}", "FRNK")
        out, hr, dl, pb = ptt(r, f"t1{tag}", mic)
        stock_dstar(out, hr, dl, "T1")
        check(pb["key_how"] == 0, f"T1 pub key_how 0 (stock): {pb}")
        badge(r, f"t1_after{tag}", "FRNK")

        # T2 a YSF call heard, then PTT: auto-match
        t_ysf = time.time()
        r.call(YSF, seconds=12)
        r.squelch(False)
        badge(r, f"t2_before{tag}", "YSF")
        out, hr, dl, pb = ptt(r, f"t2{tag}", mic)
        check(pb["key_how"] == 2 and pb["key_mode"] == 4, f"T2 auto-match YSF: pub {pb}")

        # T3 a channel change clears the lock. The call file must have played out first: it plays in the radio's
        # own time, so frames arriving after the channel change would re-arm what the change is meant to clear.
        b_badge.wait_audio_end(r, YSF, t_ysf)
        chan_step(r)
        badge(r, f"t3_before{tag}", "FRNK")
        out, hr, dl, pb = ptt(r, f"t3{tag}", mic)
        stock_dstar(out, hr, dl, "T3")
        check(pb["key_how"] == 0, f"T3 the channel change cleared the lock: pub {pb}")

        # T4 a DMR pick, nothing heard
        pick(r, 1, f"t10_t4{tag}")
        badge(r, f"t4_before{tag}", "DMR")
        out, hr, dl, pb = ptt(r, f"t4{tag}", mic)
        check(has_id(out, "DMR", DMR_ID, DMR_TG) and pb["key_how"] == 1,
              f"T4 the pick transmits DMR {DMR_ID} -> TG{DMR_TG}: pub {pb}")

        # T5 a FRESH pick outranks a heard call until the channel changes (452ba68, 2026-12-17, the owner's on-air
        # fault: NXDN went to 65000 and a call logged YSF under an M17 badge). Owner confirmed 2026-12-23 (decision A).
        t_ysf = time.time()
        r.call(YSF, seconds=12)
        r.squelch(False)
        badge(r, f"t5_before{tag}", "DMR")
        out, hr, dl, pb = ptt(r, f"t5{tag}", mic)
        check(has_id(out, "DMR", DMR_ID, DMR_TG) and pb["key_how"] == 1,
              f"T5 a fresh pick outranks the heard call: pub {pb}")

        # T5b after a channel change the pick is no longer fresh: a heard call wins while it is recent
        b_badge.wait_audio_end(r, YSF, t_ysf)
        chan_step(r)
        t_ysf = time.time()
        r.call(YSF, seconds=12)
        r.squelch(False)
        badge(r, f"t5b_before{tag}", "YSF")
        out, hr, dl, pb = ptt(r, f"t5b{tag}", mic)
        check(pb["key_how"] == 2 and pb["key_mode"] == 4, f"T5b after a channel step the heard call wins: pub {pb}")

        # T6 a channel change brings the pick back (again: after the call file has played out)
        b_badge.wait_audio_end(r, YSF, t_ysf)
        chan_step(r)
        badge(r, f"t6_before{tag}", "DMR")
        out, hr, dl, pb = ptt(r, f"t6{tag}", mic)
        check(has_id(out, "DMR", DMR_ID, DMR_TG) and pb["key_how"] == 1, f"T6 back to the pick: pub {pb}")

        # T7 and the window alone brings it back, with no key at all
        r.call(YSF, seconds=12)
        r.squelch(False)
        q = b_badge.wait_quiet(r)
        check(q is not None, f"T7 the heard-call window closes on its own ({q if q is None else round(q)} s "
                             f"wall after the call started, the file itself is 12 radio seconds long)")
        badge(r, f"t7_before{tag}", "DMR", wait=1)
        out, hr, dl, pb = ptt(r, f"t7{tag}", mic)
        check(has_id(out, "DMR", DMR_ID, DMR_TG) and pb["key_how"] == 1 and pb["recent_mode"] == 0,
              f"T7 the window expired, the pick is back: pub {pb}")

        # T8 a D-STAR call heard: PTT sends stock D-STAR, not the pick (3.4 radio seconds of audio)
        r.call(DSTAR, seconds=12)
        r.squelch(False)
        badge(r, f"t8_before{tag}", "DSTR")
        out, hr, dl, pb = ptt(r, f"t8{tag}", mic)
        stock_dstar(out, hr, dl, "T8")

        # T9 Memory In stores the Frank route
        pick(r, 1, f"t10_t9{tag}")
        memory_in(r, f"t9{tag}")
        b = r.band(0)
        log(f"INFO T9 band A after Memory In: {b}")
        check(b["mode"] == 1, f"T9 band A is on a memory channel: {b}")
        w = route(r)
        check(w[2] == MARK and w[1].startswith("DMR"), f"T9 the memory holds the Frank route: {w}")
        badge(r, f"t9{tag}", "DMR")

        # T10 the memory route wins over a call just heard
        r.call(YSF, seconds=12)
        r.squelch(False)
        out, hr, dl, pb = ptt(r, f"t10{tag}", mic)
        check(pb["key_how"] == 1 and pb["key_mode"] == 1, f"T10 the memory's route wins: pub {pb}")

        # T11 the list does not open on a memory channel: it is put on the screen through the stock STEP
        # function, and STEP is a VFO function (b_picker P8). The channel keeps the route it was stored with.
        w0 = route(r)
        open_list(r, f"ch36_t10_t11_flist{tag}")
        check(screen(r) != 0x0D and route(r) == w0,
              f"T11 no list on a memory channel, and the stored route is untouched: screen {screen(r):#x} {w0}")
        b_picker.to_main(r)                                    # the F list is still open after the rejected key
        b_badge.to_main(r)
        badge(r, f"t11_after{tag}", "DMR")
        out, hr, dl, pb = ptt(r, f"t11{tag}", mic)
        check(pb["key_mode"] == 1, f"T11 the memory still transmits DMR: pub {pb}")
        log("INFO T11 a memory channel's mode is changed on the VFO and stored with Memory In (T12); "
            "OWNER_TEST_B.md item 14.")

        # T12 so the way to change a memory channel's mode is: pick on the VFO, Memory In over it
        r.keys("1")                                            # the VFO
        time.sleep(3)
        to_plain_dv(r)
        pick(r, 2, f"t10_t12{tag}")
        memory_in(r, f"t12{tag}")
        chan_step(r)
        w = route(r)
        check(w[1].startswith("P25") and w[2] == MARK, f"T12 the stored pick survives a channel step: {w}")
        badge(r, f"t12{tag}", "P25")

        # T13 a VFO pick persists through MR / VFO and a power cycle
        r.keys("1")                                            # back to the VFO ([1VFO] lands in DR, LESSONS)
        time.sleep(3)
        to_plain_dv(r)
        pick(r, 3, f"t10_t13{tag}")
        r.keys("2")                                            # MR
        time.sleep(3)
        r.keys("1")                                            # VFO again
        time.sleep(3)
        to_plain_dv(r)
        w = route(r)
        check(w[1].startswith("NXD") and w[2] == MARK, f"T13 the VFO pick is still there: {w}")
        badge(r, f"t13{tag}", "NXDN")
        set_before = tuple(bytes(x) for x in r.settings())      # what the restart below has to bring back
    finally:
        r.stop()

    # What follows is a *battery pull*, not a power cycle: this emulator cannot be switched off. The power key
    # does not reach the stock block-save path (0xC001CC0C / 0xC001D0AA are NOT REACHED in audit T1), and a
    # probe on 2026-12-11 pressed it on a radio with an NXDN pick and watched the session's flash.bin stay
    # byte-identical for thirty seconds afterwards; the reboot then came up on DIRECT / DIRECT. The VFO's route
    # is the stock working channel, which Kenwood's firmware writes to flash when the radio is switched off, so
    # whether the pick survives a real power cycle is item 15 of OWNER_TEST_B.md and not a claim this suite can
    # make. What the restart *does* prove is the division of labour: Frank's own settings block is written by
    # the module as each value is entered, so it is on the flash already and comes back; the pick is not.
    r2 = Radio(os.path.join(FV, "build", "emu", "b10cycle" + tag), os.path.join(d, "flash.bin"))
    r2.start()
    try:
        r2.power_on()
        r2.shot(f"ch36_t10_t13_after_power_cycle{tag}")
        w = (r2.work(0)["ur"], r2.work(0)["rpt1"], r2.work(0)["rpt2"])
        log(f"INFO T13 after a battery pull the VFO route reads {w}; the stock firmware never ran its "
            f"power-off save, so this says nothing about a real power cycle (OWNER_TEST_B.md item 15)")
        v1, e = (bytes(x) for x in r2.settings())
        check((v1, e) == set_before,
              f"T13 Frank's own settings block survives the restart: v1 {v1.hex()} ext {e.hex()}")
    finally:
        r2.stop()

    fails.extend(b_badge.fails)
    print(f"b_table: {'ALL PASS' if not fails else str(len(fails)) + ' FAILED'}")
    for f in fails:
        print("  FAILED " + f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
