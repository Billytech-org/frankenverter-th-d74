#!/usr/bin/env python3
"""b_picker.py - part B Task 7: F + [*MHz] on band A in DV opens the Frank mode list (screen 0xD, kind 5) with the
title FRANK MODE and the rows Auto / DMR / P25 / NXDN / YSF / M17; ENT writes the mode's route into the working
record (and, on the VFO, into the VFO record and the saved D-STAR route in the settings extension); Auto puts the
D-STAR route back; a memory or CALL pick is temporary; FM, AM, DR and band B keep the stock FINE key; the stock
pickers (kind 0 F + [7REV], kind 3 F + [#PF2] STEP) are unchanged, pixel for pixel, although all seven references
to the kind table now point at the relocated copy (audit B7 / B8).

    python3 tests/emu/b_picker.py [--randram SEED] [--suffix S] [--only ref|pick]

Two emulator sessions, one QEMU at a time:
  ref   the stock image (emu/build/flash.k.call.bin): reference screenshots of the kind-0 picker, for row P16
  pick  build/emu/flash.b.bin (module + ARM patch): rows P1-P17
Uses make emu-flash and make emu-dsp outputs. Screenshots ch36_t7_* (never overwritten).
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from bemu import Radio, FV, SET_EXT, SET_V1, TH, mic48  # noqa: E402
import b_dsp  # noqa: E402
import b_gate  # noqa: E402  (check / log / route / sent / on_air / has_id, all Task 6's)
import frankcfg  # noqa: E402
from b_gate import check, ext, has_id, log, on_air, sent  # noqa: E402

PICKSTATE = 0xC235E27C                              # screen 0xD: {kind, value now, top row} (fv_picker.c)
SCREEN = 0xC235DB20
F_BLOCK = 0xC235E154          # +4 -> the F state block; byte 0 is the F list cursor (R1 2.2, 0xC0068AAE)
VFOREC = 0xC2354D2C                                 # 40 bytes per VFO record (R5)
MARK = "FRANK  G"
MODES = ("Auto", "DMR", "P25", "NXDN", "YSF", "M17")
fails = b_gate.fails                                # one list, so main() sees every check


def pickstate(r):
    b = r.xp(PICKSTATE, 3)
    return {"kind": b[0], "value": b[1], "top": b[2]}


def screen(r):
    return r.xp(SCREEN, 1)[0]


def vforec(r, b=0):
    w = r.xp(VFOREC + 40 * r.band(b)["vfo"], 40)
    t = lambda o: w[o:o + 8].decode("ascii", "replace")
    return {"ur": t(15), "rpt1": t(23), "rpt2": t(31)}


def saved_route(r, b=0):
    """The D-STAR route the picker kept in the settings extension (ext 31-54 band A, 55-78 band B)."""
    e = r.settings()[1]
    o = 31 + 24 * b
    t = lambda k: e[o + 8 * k:o + 8 * k + 8].decode("ascii", "replace")
    return {"ur": t(0), "rpt1": t(1), "rpt2": t(2)}


def shown_msg(r):
    """The text pop-up 3 last showed: fv_pp_text in fv_gate.c, the buffer fv_show_msg draws from. The pending
    pointer fv_once.msg is no use here - the picker sets it and fv_popup3 clears it as it draws - and the
    buffer is rewritten in full before every use, so the popups delta is what ties the text to this pick."""
    return r.fv_shown()


def to_main(r, tries=3):
    """Leave whatever is open and come back to the main screen. LEFT backs out of a picker to the F list and
    cancels the F list itself (R1 2.3, fn 0x30). Needed because a *rejected* F + key leaves the list open (row
    P10), and a plain `F` press then cancels F instead of opening the list - the first symptom was row P16
    reporting screen 0x0 where it expected the list."""
    for _ in range(tries):
        if screen(r) == 0:
            return True
        r.keys("LEFT")
        time.sleep(1.5)
    check(screen(r) == 0, f"back on the main screen: screen {screen(r):#x}")
    return screen(r) == 0


def f_list(r, cursor):
    """Open the F list (screen 0xC) and put its cursor on `cursor` (0 My Position, 2 Memory In, 7 SHIFT, 11 STEP
    Frequency; R1 2.2). **The list remembers where it was**: the second open of the first b_picker run started on
    SHIFT and seven more DOWNs landed on Memory In, which stored the VFO into a memory channel. So the cursor is
    read from RAM (0xC235E154 + 4 points at the F block; byte 0 is the cursor, 0xC0068AAE) and only the missing
    steps are pressed, wrapping at 12 items. The caller presses ENT."""
    to_main(r)
    r.keys("F")
    time.sleep(1.5)
    check(screen(r) == 0xC, f"F list open: screen {screen(r):#x}")
    blk = r.u32s(F_BLOCK + 4, 1)[0]
    cur = r.xp(blk, 1)[0]
    for _ in range((cursor - cur) % 12):
        r.keys("DOWN")
        time.sleep(0.5)
    time.sleep(0.8)
    now = r.xp(blk, 1)[0]
    check(now == cursor, f"F list cursor on item {cursor} (was {cur}, now {now})")
    return now


def open_list(r, shot=None):
    """F + [*MHz]: the Frank list. Starts from the main screen: a rejected F + key leaves the F list open."""
    to_main(r)
    r.keys("F")
    time.sleep(1.5)
    r.keys("MHZ")
    time.sleep(2.5)
    if shot:
        r.shot(shot)
    return pickstate(r)


def pick(r, mode, tag, expect_screen=0):
    """Open the list, move the cursor to mode (0 = Auto, 5 = M17), ENT. Returns (astat delta, state before ENT).
    The list opens on the mode in force, not on Auto (fv_pick_build sets the cursor from fv_pick_get), so the
    steps are counted from where it opened - the first run of this test picked P25 when it meant DMR."""
    open_list(r)
    cur = pickstate(r)["value"]
    for _ in range(abs(mode - cur)):
        r.keys("DOWN" if mode > cur else "UP")
        time.sleep(0.8)
    st = pickstate(r)
    check(st["value"] == mode, f"pick {MODES[mode]}: cursor on {mode} (opened on {cur}, now {st['value']})")
    a0 = r.astat()
    r.shot(f"ch36_t7_{tag}_cursor")
    r.keys("ENT")
    time.sleep(2.5)
    r.shot(f"ch36_t7_{tag}_after")
    a1 = r.astat()
    d = {k: a1[k] - a0[k] for k in ("picks", "popups", "pp_calls")}
    d["pick_mode"] = a1["pick_mode"]
    d["pick_need"] = a1["pick_need"]                   # what the setter found missing: 0 = nothing
    log(f"INFO pick {MODES[mode]}: state before ENT {st}; astat {d}; screen {screen(r):#x}; work {r.work(0)}")
    return d, st


BADGE_BOX = (104, 40, 152, 64)       # band A's mode tag in a 2x screenshot: cell (52, 20), 24 x 12 LCD pixels
# The transmit-power letter of each band, in 2x screenshot coordinates: LCD x 41-48, y 21-31 (band A)
# and y 120-130 (band B). Measured 2026-12-11 by differencing two boots of the same image row by row -
# the only pixels that differed below the status bar were these two glyphs, `H` against `L`.
TXPWR_CELLS = [(80, 40, 100, 64), (80, 238, 100, 262)]


def same_below_status(a, b, skip_badge=False, mask=()):
    """True when two screenshots match below the status bar (the clock differs).

    `skip_badge` leaves band A's mode tag out of the comparison: on a main screen the patched image draws the
    Frank badge there on purpose, so only the rest of the screen can be identical to the stock one.
    `mask` blanks further boxes, to ask what a difference is made of rather than whether there is one."""
    from PIL import Image, ImageChops
    ia, ib = Image.open(a).convert("RGB"), Image.open(b).convert("RGB")
    boxes = ([BADGE_BOX] if skip_badge else []) + list(mask)
    if boxes:
        ia, ib = ia.copy(), ib.copy()
        for im in (ia, ib):
            for box in boxes:
                im.paste((0, 0, 0), box)
    box = (0, 40, ia.width, ia.height)
    return ImageChops.difference(ia.crop(box), ib.crop(box)).getbbox() is None


def stock_picker_fm(r, tag):
    """Rows P15 / P16, part 1: the stock kind-0 picker, SHIFT. It is NOT on a key of its own: F + [7REV] is the
    SHIFT / reverse toggle (fn 0x5B, R1 2.3). The picker is item 7 of the F list (screen 0xC): F, seven DOWNs,
    ENT opens screen 0xD kind 0 (R1 2.4: the entry reads the F cursor to pick the kind; proven in the emulator,
    2026-12-10). This row only draws it: ENT on SHIFT + or - commits and then opens the offset-frequency editor
    (screen 0x10, first run 2026-12-10), which is a second screen and a changed setting for nothing. The commit
    path through the relocated table is checked on the STEP picker instead, which closes to the main screen.
    LEFT leaves the picker for the F list; a second LEFT leaves the list. Band A is in FM here, before to_dv()."""
    out = {}
    f_list(r, 7)                                    # F list, cursor on SHIFT
    r.keys("ENT")
    time.sleep(2.5)
    out["shift_open"] = r.shot(f"ch36_t7_{tag}_shift_open")
    out["shift_state"] = pickstate(r)
    check(screen(r) == 0xD, f"{tag}: SHIFT picker open: screen {screen(r):#x}")
    r.keys("DOWN")
    time.sleep(1.0)
    out["shift_down"] = r.shot(f"ch36_t7_{tag}_shift_down")
    out["shift_down_state"] = pickstate(r)
    r.keys("LEFT")                                  # back to the F list: change nothing
    time.sleep(2.0)
    r.keys("LEFT")                                  # leave the F list
    time.sleep(2.0)
    out["shift_after"] = r.shot(f"ch36_t7_{tag}_shift_after")
    log(f"INFO {tag} SHIFT: {out['shift_state']} -> DOWN {out['shift_down_state']}")
    check(screen(r) == 0, f"{tag}: back on the main screen after the SHIFT rows: screen {screen(r):#x}")
    return out


def stock_picker_dv(r, tag):
    """Rows P15 / P16, part 2: the stock kind-3 picker, STEP (F + [#PF2], fn 0x35), which opens in DV (R1 [P]).
    This row also takes the stock commit path through the relocated kind table: ENT calls the entry's +8 setter
    (0xC006C2B8 reads kinds[kind].set through the adr this patch redirects) and the stock setter's own apply
    closes the screen. The step is put back afterwards, so the radio ends as it started."""
    out = {}
    to_main(r)
    r.keys("F")
    time.sleep(1.5)
    r.keys("HASH")
    time.sleep(2.5)
    out["step_open"] = r.shot(f"ch36_t7_{tag}_step_open")
    out["step_state"] = pickstate(r)
    check(screen(r) == 0xD, f"{tag}: STEP picker open: screen {screen(r):#x}")
    r.keys("DOWN")
    time.sleep(1.0)
    out["step_down"] = r.shot(f"ch36_t7_{tag}_step_down")
    r.keys("ENT")                                   # commit: the stock setter closes the picker
    time.sleep(3.0)
    out["step_ent"] = r.shot(f"ch36_t7_{tag}_step_ent")
    out["step_ent_state"] = pickstate(r)
    check(screen(r) == 0, f"{tag}: the stock picker closed on ENT: screen {screen(r):#x}")
    to_main(r)
    r.keys("F")                                     # put the old step back
    time.sleep(1.5)
    r.keys("HASH")
    time.sleep(2.5)
    r.keys("UP")
    time.sleep(1.0)
    r.keys("ENT")
    time.sleep(3.0)
    out["step_back"] = r.shot(f"ch36_t7_{tag}_step_back")
    out["step_back_state"] = pickstate(r)
    log(f"INFO {tag} STEP: {out['step_state']} -> ENT {out['step_ent_state']} -> restored {out['step_back_state']}")
    check(screen(r) == 0, f"{tag}: back on the main screen after the STEP rows: screen {screen(r):#x}")
    return out


def to_dv(r, tag):
    """MODE: band A FM -> DV. A hard failure: every row after it needs DV, so the run stops here rather than
    reporting thirty rows that could not run (the first b_picker run, 2026-12-10)."""
    r.keys("MODE")
    time.sleep(8)
    b = r.band(0)
    check(b["class"] == 3, f"{tag}: band A DV on the VFO: {b}")
    if b["class"] != 3:
        r.shot(f"ch36_t7_{tag}_to_dv_failed")
        raise SystemExit(f"{tag}: band A is not in DV (class {b['class']}, screen {screen(r):#x}): stopping")


def to_plain_dv(r, tries=6):
    """Band A back to plain DV on the VFO.

    [1VFO] turns DV into DR (chapter 34, fn 0x62) but does **not** turn it back: pressing it again in DR leaves
    the radio in DR. MODE is the way out - in DR it goes to FM, and the next MODE to DV (measured on the running
    radio, 2026-12-10). This presses MODE until band A is plain DV again."""
    for _ in range(tries):
        to_main(r)
        b = r.band(0)
        if b["class"] == 3 and b["mode"] == 0:
            return True
        r.keys("MODE")
        time.sleep(4)
    return r.band(0)["class"] == 3 and r.band(0)["mode"] == 0


# ------------------------------------------------------------------------------------------------ session ref
def ref_session(tag, randram):
    """The stock image: the kind-0 picker and the STEP list as the radio draws them without the patch."""
    r = Radio(os.path.join(FV, "build", "emu", "b7ref" + tag),
              os.path.join(TH, "emu", "build", "flash.k.call.bin"), randram=randram, sim=False)
    r.start()
    try:
        r.power_on()
        boot = r.shot(f"ch36_t7_ref_boot{tag}")
        check(r.band(0)["class"] == 0, f"ref: band A in FM at boot: {r.band(0)}")
        out = {"boot": boot}
        out.update(stock_picker_fm(r, f"p16_ref{tag}"))
        to_dv(r, "ref")
        out.update(stock_picker_dv(r, f"p16_ref{tag}"))
        return out
    finally:
        r.stop()


# ------------------------------------------------------------------------------------------------ session pick
def pick_session(tag, randram, mic, ref):
    r = Radio(os.path.join(FV, "build", "emu", "b7" + tag), os.path.join(FV, "build", "emu", "flash.b.bin"),
              randram=randram)
    r.start()
    try:
        r.power_on()
        boot = r.shot(f"ch36_t7_boot{tag}")
        check(r.band(0)["class"] == 0, f"pick: band A in FM at boot: {r.band(0)}")
        # Before any key: do the two radios even start in the same state? P16's pixel comparison can only mean
        # something if they do. On 2026-12-11 the stock session booted showing TX power `L` where the patched
        # one showed `H` - eight pixels at x41-48, nothing to do with the patch - and three P16 rows failed as
        # though the patched image had drawn something. The two images carry the same settings - flash.b.bin
        # and flash.k.call.bin are byte-identical below 0x200000, so every stored value the radio reads at boot
        # is the same - which leaves the sessions themselves: the reference runs with the DSP simulator off
        # (sim=False, below), the patched one with it on. Not proved, and not the badge.
        # Two kinds of different start, and they do not deserve the same verdict. If masking the two
        # transmit-power letters makes the boots identical, the difference is Q17 and nothing else - say so
        # and carry on. Any other difference is unexplained, and the row fails on it.
        same_start = same_below_status(ref["boot"], boot, skip_badge=True)
        txpwr_only = not same_start and same_below_status(ref["boot"], boot, skip_badge=True, mask=TXPWR_CELLS)
        if txpwr_only:
            log(f"NOTE P16 the two sessions differ at boot only in the transmit-power letter "
                f"({os.path.basename(ref['boot'])} vs {os.path.basename(boot)}) - the open question Q17, not "
                f"the patch. The main-screen comparisons below are not run.")
        else:
            check(same_start, f"P16 both sessions start in the same radio state: "
                              f"{os.path.basename(ref['boot'])} vs {os.path.basename(boot)} identical below "
                              f"the status bar, outside the mode tag")
        # P10 FM: the stock FINE key. In FM, before anything else, so the band state matches the stock run's.
        a0, w0 = r.astat(), r.work(0)
        st = open_list(r, f"ch36_t7_p10_fm{tag}")
        a1 = r.astat()
        check(screen(r) != 0x0D and a1["picks"] == a0["picks"] and r.work(0) == w0,
              f"P10 band A in FM: no Frank list, no pick: screen {screen(r):#x} picks {a0['picks']} -> "
              f"{a1['picks']} work {r.work(0)}")
        # P15 / P16 the stock pickers, in the same state as the stock run: SHIFT in FM, STEP in DV
        got = stock_picker_fm(r, f"p16{tag}")
        to_dv(r, "pick")
        got.update(stock_picker_dv(r, f"p16{tag}"))
        check(got["shift_state"] == ref["shift_state"] and got["shift_down_state"] == ref["shift_down_state"]
              and got["step_state"] == ref["step_state"] and got["step_ent_state"] == ref["step_ent_state"]
              and got["step_back_state"] == ref["step_back_state"],
              f"P16 the stock pickers' state matches the stock image: SHIFT {got['shift_state']} -> "
              f"{got['shift_down_state']} vs {ref['shift_state']} -> {ref['shift_down_state']}; STEP "
              f"{got['step_state']} -> {got['step_ent_state']} -> {got['step_back_state']} vs "
              f"{ref['step_state']} -> {ref['step_ent_state']} -> {ref['step_back_state']}")
        for k in ("shift_open", "shift_down", "shift_after",
                  "step_open", "step_down", "step_ent", "step_back"):
            # shift_after, step_ent and step_back are main screens: the badge is drawn there by design (R8), so
            # they are compared with band A's mode tag masked out. The picker screens are compared whole.
            main = k in ("shift_after", "step_ent", "step_back")
            if main and not same_start:               # the whole main screen, including what diverged at boot
                log(f"INFO P16 {k}: not compared - the two sessions started in different radio states")
                continue
            check(same_below_status(ref[k], got[k], skip_badge=main),
                  f"P16 {k}: pixel-identical to the stock image" + (" (outside the mode tag)" if main else ""))
        b0, t0 = b_dsp.blocks(r), time.time()
        time.sleep(10)
        rate = (b_dsp.blocks(r) - b0) / 2000.0 / (time.time() - t0)
        wait = b_dsp.settle(rate)
        log(f"INFO DSP time / wall time {rate:.3f}; settings settle {wait:.1f} s")

        def settings(v1, e, keep=True):
            """Write the ids. The picker's saved D-STAR route (ext 31-78) is the radio's, not the test's: a poke
            that dropped it made row P7 (Auto puts the route back) fail with a blank route, because a factory
            extension says `nothing saved` (0xFF). It is carried over and the extension re-sealed."""
            if keep:
                live = r.settings()[1]
                e = frankcfg.seal_ext(bytes(e[:31]) + bytes(live[31:79]) + bytes(e[79:]))
            r.poke(SET_V1, v1)
            r.poke(SET_EXT, e)
            time.sleep(wait)

        # P1 the list opens, titled FRANK MODE, six rows, cursor on Auto (no Frank route yet)
        settings(frankcfg.build(True, True, 2, 0, 0), frankcfg.ext_defaults(), keep=False)
        dstar = r.work(0)                                  # the D-STAR route the VFO starts with
        log(f"INFO VFO D-STAR route before any pick: {dstar}")
        a0 = r.astat()
        st = open_list(r, f"ch36_t7_list_auto{tag}")
        a1 = r.astat()
        check(screen(r) == 0x0D and st == {"kind": 5, "value": 0, "top": 0} and a1["picks"] - a0["picks"] == 1
              and r.once()["picking"] == 0,
              f"P1 F + [*MHz] in DV opens kind 5 on Auto: screen {screen(r):#x} {st} picks "
              f"{a1['picks'] - a0['picks']} once {r.once()}")
        # P2 the cursor steps through all six rows
        seen = []
        for i, m in enumerate(MODES[1:], 1):
            r.keys("DOWN")
            time.sleep(0.8)
            seen.append(pickstate(r)["value"])
            r.shot(f"ch36_t7_list_{m.lower()}{tag}")
        check(seen == [1, 2, 3, 4, 5], f"P2 DOWN steps Auto -> DMR -> ... -> M17: {seen}")
        r.keys("DOWN")                                     # at the last row the stock list wraps or holds: record it
        time.sleep(0.8)
        log(f"INFO P2 one DOWN past M17: {pickstate(r)}")
        # P14 LEFT (back) writes nothing
        w0, a0 = r.work(0), r.astat()
        r.keys("LEFT")
        time.sleep(2.0)
        r.shot(f"ch36_t7_list_back{tag}")
        a1 = r.astat()
        check(screen(r) != 0x0D and r.work(0) == w0 and a1["pick_mode"] == a0["pick_mode"]
              and a1["chan_calls"] == a0["chan_calls"],
              f"P14 back from the list changes nothing: screen {screen(r):#x} work {r.work(0)} "
              f"pick_mode {a0['pick_mode']} -> {a1['pick_mode']}")
        # P3 DMR with no ids: the route is written, the pop-up names what is missing
        d, st = pick(r, 1, f"p3_dmr_missing{tag}")
        w, v, sv = r.work(0), vforec(r), saved_route(r)
        msg = shown_msg(r)
        check(w["rpt2"] == MARK and w["rpt1"].startswith("DMR2C1") and w["ur"] == "CQCQCQ  ",
              f"P3 working record: CQCQCQ / DMR2C1 / {MARK}: {w}")
        check(v == {"ur": w["ur"], "rpt1": w["rpt1"], "rpt2": w["rpt2"]}, f"P3 VFO record written too: {v}")
        check(sv["ur"] == dstar["ur"] and sv["rpt1"] == dstar["rpt1"] and sv["rpt2"] == dstar["rpt2"],
              f"P3 the D-STAR route kept in the extension: {sv} (was {dstar})")
        check(d["popups"] == 1 and msg == "FRANK: set DMR ID (650)" and r.rt()[0] & 0x80,
              f"P3 pop-up for the missing DMR id: astat {d} text {msg!r} rt {r.rt().hex()}")
        check(screen(r) != 0x0D and d["pick_mode"] == 1,
              f"P17 ENT reached the relocated +8 and closed the list: screen {screen(r):#x} "
              f"pick_mode {d['pick_mode']}")
        # P4 with the ids entered: no pop-up, the same route
        settings(frankcfg.build(True, True, 2, 0, 3112345), ext(dmr_tg=(91, True)))
        d, st = pick(r, 1, f"p4_dmr{tag}")
        w = r.work(0)
        check(d["popups"] == 0 and w["rpt1"].startswith("DMR2C1") and w["rpt2"] == MARK and not r.rt()[0] & 0x80,
              f"P4 DMR with ids: no pop-up, route written, missing bit clear: astat {d} work {w} rt {r.rt().hex()}")
        # P5 PTT transmits DMR
        out, hr, dl, pb = sent(r, f"ch36_t7_p5_dmr_tx{tag}", mic)
        check(has_id(out, "DMR", 3112345, 91) and pb["key_mode"] == 1 and pb["key_how"] == 1,
              f"P5 the pick transmits DMR 3112345 -> TG91: pub {pb}")
        # P6 YSF (no ids needed, MY = N0CALL)
        d, st = pick(r, 4, f"p6_ysf{tag}")
        w = r.work(0)
        check(d["popups"] == 0 and w["rpt1"].startswith("YSF") and w["rpt2"] == MARK,
              f"P6 YSF route: {w} astat {d}")
        out, hr, dl, pb = sent(r, f"ch36_t7_p6_ysf_tx{tag}", mic)
        check("call [YSF]" in out and pb["key_mode"] == 4, f"P6 YSF transmitted: pub {pb}; {on_air(out)}")
        # P7 Auto puts the saved D-STAR route back, and PTT goes out stock
        d, st = pick(r, 0, f"p7_auto{tag}")
        w = r.work(0)
        check(w["ur"] == dstar["ur"] and w["rpt1"] == dstar["rpt1"] and w["rpt2"] == dstar["rpt2"],
              f"P7 Auto restores the D-STAR route: {w} (was {dstar})")
        out, hr, dl, pb = sent(r, f"ch36_t7_p7_auto_tx{tag}", mic)
        h = on_air(out)
        check(h and h["rpt1"] == "DIRECT  " and h["rpt2"] == "DIRECT  " and h["crc"] and dl["txb_forced"] == 0,
              f"P7 Auto: stock D-STAR DIRECT / DIRECT: {h} {dl}")
        # P12 DR: the stock FINE key (the [1VFO] key toggles DV and DR, R1)
        r.keys("1")
        time.sleep(4)
        r.shot(f"ch36_t7_p12_dr{tag}")
        cls = r.band(0)["class"]
        if cls == 2:
            a0, w0 = r.astat(), r.work(0)
            open_list(r, f"ch36_t7_p12_dr_fine{tag}")
            a1 = r.astat()
            check(screen(r) != 0x0D and a1["picks"] == a0["picks"] and r.work(0) == w0,
                  f"P12 DR: no Frank list, no pick: screen {screen(r):#x} picks {a0['picks']} -> {a1['picks']}")
            to_main(r)                                     # the rejected key left the F list open
            check(to_plain_dv(r), f"P12 back to DV: {r.band(0)}")
        else:
            log(f"SKIP P12: [1VFO] did not put band A in DR (class {cls}); row not proven in this run")
        r.shot(f"ch36_t7_p12_after{tag}")
        # P8 a memory channel: the pick is temporary (Memory In stores the plain D-STAR VFO into channel 0)
        to_main(r)
        check(r.band(0)["class"] == 3, f"P8 band A in DV before Memory In: {r.band(0)}")
        r.keys("F")
        time.sleep(1.5)
        r.keys("2")
        time.sleep(2)
        r.shot(f"ch36_t7_p8_memory_in{tag}")
        r.keys("ENT")
        time.sleep(2)
        r.keys("ENT")
        time.sleep(4)
        r.shot(f"ch36_t7_p8_mr{tag}")
        b = r.band(0)
        check(b["mode"] == 1 and b["class"] == 3, f"P8 band A on a DV memory: {b}")
        # The key does not reach Frank here: `F` + `[*MHz]` is the stock FINE Mode item, and FINE is a VFO
        # function - on a memory channel the stock firmware lists the item and does nothing when it is chosen
        # (measured by hand, 2026-12-10: ENT on `FINE Mode` leaves the F list open and `picks` at 0). So a pick
        # is made on the VFO and stored with Memory In; this row records the limit rather than pretending.
        a0, w0 = r.astat(), r.work(0)
        open_list(r, f"ch36_t7_p8_mem_flist{tag}")
        a1 = r.astat()
        check(screen(r) != 0x0D and r.work(0) == w0,
              f"P8 on a memory channel the list does not open and nothing is written: screen {screen(r):#x} "
              f"picks {a0['picks']} -> {a1['picks']} work {r.work(0)}")
        # ... and the stock STEP picker does not open there either, which is why Frank's does not: the list is
        # opened by calling the stock STEP function, and STEP is a VFO function.
        f_list(r, 11)                                      # [#] STEP Frequency
        r.keys("ENT")
        time.sleep(2.5)
        r.shot(f"ch36_t7_p8_mem_step{tag}")
        check(screen(r) != 0x0D,
              f"P8 the stock STEP picker does not open on a memory channel either: screen {screen(r):#x}")
        log("INFO P8 open question Q15: the hook is reached on a memory channel (the pick counter moves), but the "
            "list does not open: it is opened through the stock STEP function, and STEP is a VFO function the "
            "firmware refuses on a memory channel and on CALL. Picks are made on the VFO and stored with Memory "
            "In; OWNER_TEST_B.md item 14 asks the owner whether that is enough.")
        to_main(r)
        a0 = r.astat()
        r.keys("UP")
        time.sleep(3)
        r.keys("DOWN")
        time.sleep(3)
        r.shot(f"ch36_t7_p8_mem_after_step{tag}")
        w, a1 = r.work(0), r.astat()
        check(a1["chan_calls"] > a0["chan_calls"],
              f"P8 a channel step on a memory channel reaches the module: {w} chan_calls {a0['chan_calls']} -> "
              f"{a1['chan_calls']}")
        # P9 the CALL channel: temporary as well
        r.keys("3")
        time.sleep(3)
        r.shot(f"ch36_t7_p9_call{tag}")
        check(r.band(0)["call"] == 1, f"P9 band A on the CALL channel: {r.band(0)}")
        a0, w0 = r.astat(), r.work(0)                      # the same limit as P8: the list opens through STEP
        open_list(r, f"ch36_t7_p9_call_flist{tag}")
        a1 = r.astat()
        check(screen(r) != 0x0D and r.work(0) == w0,
              f"P9 on the CALL channel the list does not open: screen {screen(r):#x} picks {a0['picks']} -> "
              f"{a1['picks']} work {r.work(0)}")
        to_main(r)
        r.keys("1")                                        # back to the VFO ([1VFO] lands in DR, LESSONS)
        time.sleep(3)
        to_plain_dv(r)
        r.shot(f"ch36_t7_p9_vfo_again{tag}")
        w = r.work(0)
        check(r.band(0)["mode"] == 0 and r.band(0)["call"] == 0 and r.band(0)["class"] == 3,
              f"P9 back on the VFO in DV after CALL: {r.band(0)} {w}")
        # P13 band B selected: the key stays stock
        r.keys("AB")
        time.sleep(3)
        a0, w0 = r.astat(), r.work(0)
        open_list(r, f"ch36_t7_p13_band_b{tag}")
        a1 = r.astat()
        check(a1["picks"] == a0["picks"] and screen(r) != 0x0D and r.work(0) == w0,
              f"P13 band B has the cursor: stock FINE: screen {screen(r):#x} picks {a0['picks']} -> {a1['picks']}")
        r.keys("AB")
        time.sleep(3)
        # P11 the other band-A modes (FINE's own modes): MODE around the cycle, the key stays stock in each
        p11 = []
        for i in range(8):
            r.keys("MODE")
            time.sleep(6)
            cls = r.band(0)["class"]
            r.shot(f"ch36_t7_p11_mode{i}_class{cls}{tag}")
            if cls not in (0, 2, 3) and cls not in [c for c, _ in p11]:
                a0, w0 = r.astat(), r.work(0)
                open_list(r, f"ch36_t7_p11_class{cls}_fine{tag}")
                a1 = r.astat()
                ok = screen(r) != 0x0D and a1["picks"] == a0["picks"] and r.work(0) == w0
                p11.append((cls, ok))
                log(f"INFO P11 class {cls}: Frank list {'not opened' if ok else 'OPENED (wrong)'}")
            if cls == 0 and i:
                break
        if p11:
            check(all(ok for _, ok in p11), f"P11 band A in {[c for c, _ in p11]} (not FM / DV / DR): stock FINE")
        else:
            log("SKIP P11: no other band-A mode was reached with the MODE key; row not proven in this run")
        m = r.stack_margin(0x10)
        check(m >= 256, f"picker: task 0x10 stack {m} bytes never touched after every row (>= 256)")
        r.shot(f"ch36_t7_end{tag}")
    finally:
        r.stop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--randram")
    ap.add_argument("--suffix", default="")
    ap.add_argument("--only", choices=("ref", "pick"))
    a = ap.parse_args()
    tag = (f"_rand{a.randram}" if a.randram else "") + a.suffix
    ref = None
    if a.only != "pick":
        ref = ref_session(tag, a.randram)
    if a.only != "ref":
        if ref is None:
            raise SystemExit("b_picker: --only pick needs the ref run's screenshots; run without --only")
        pick_session(tag, a.randram, mic48(), ref)
    print("b_picker: " + ("ALL PASS" if not fails else f"{len(fails)} FAILED"))
    for f in fails:
        print("  FAILED " + f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
