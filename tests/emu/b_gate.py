#!/usr/bin/env python3
"""b_gate.py - part B Task 6: the PTT gate refuses Frank routes with missing information; the route hook makes a DV
PTT on band A carry a Frank route (RPT1 / RPT2) exactly as a DR PTT would; stock TX Inhibit, band B, plain D-STAR,
Direct Reply, Auto Reply and DR stay stock; the gate refuses real PTT only (tx_check called from 0xC0028512), never
an Auto Reply (0xC00285CE), and an absent, garbage or torn fv_pub means stock PTT.

    python3 tests/emu/b_gate.py [--randram SEED] [--only hdr|gate] [--suffix S]

Two emulator sessions (one QEMU each):
  hdr   build/emu/flash.armonly.bin: the ARM patch over the STOCK DSP, with a valid fv_pub poked (Frank TX on), so the
        ARM decides "Frank" while the stock DSP sends what the ARM built: every header is decoded off the air with
        its CRC (rows H0-H13, G13a, G13b; the R6b proof repeated with the real patch).
  gate  build/emu/flash.b.bin: the full image (module + patch): refusals, Frank Mode decodes, rows G0-G12, G14 (the
        module heals a garbage fv_pub), G15 (torn seq: stock).
Uses make emu-flash and make emu-dsp outputs. Screenshots ch36_t6_* (never overwritten).
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import re
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from bemu import Radio, FV, PUB, SET_EXT, SET_V1, TH, WORK, TXHDR, decode, mic48, arm_sym  # noqa: E402
import b_dsp  # noqa: E402
import frankcfg  # noqa: E402

YSF = os.path.join(FV, "build", "st", "YSF_air.pcm")
MARK = "FRANK  G"
REPLY = 0xC235D614                                   # the reply buffer (R6b): +8 UR, +0x10 RPT2, +0x18 RPT1
fails = []


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what, flush=True)
    if not cond:
        fails.append(what)


def log(*a):
    print(*a, flush=True)


def ext(**kw):
    return frankcfg.build_ext(dict(frankcfg.parse_ext(frankcfg.ext_defaults()), **kw))


def delta(a0, a1):
    return {k: a1[k] - a0[k] for k in a0 if k in ("gate_calls", "gate_refused", "txb_calls", "txb_forced", "popups",
                                                    "pub_torn")}


def rlog(r):
    b = r.xp(arm_sym("fv_rlog"), 4)
    return {"band": b[0], "sel": b[1], "mode_in": b[2], "mode_out": b[3]}


def glog(r):
    b = r.xp(arm_sym("fv_glog"), 4)
    return {"band": b[0], "ptt": b[1], "need": b[2], "other": b[3]}


def on_air(out):
    """The D-STAR header dstar_rx decoded from a capture: dict or None."""
    m = re.search(r"header: flags (\w+)\s+RPT2 '(.{8})' RPT1 '(.{8})' UR '(.{8})' MY '([^']*)'\s+(CRC ok)?", out)
    if not m:
        return None
    return {"flags": m.group(1), "rpt2": m.group(2), "rpt1": m.group(3), "ur": m.group(4), "my": m.group(5),
            "crc": bool(m.group(6))}


def hdr_ram(r):
    """The header the ARM handed the DSP (0x80000644): flags and fields."""
    h = r.header()
    h["flags"] = r.xp(TXHDR, 3).hex()
    return h


def route(r, b, ur, rpt1, rpt2, shot=None):
    r.set_route(b, ur, rpt1, rpt2)
    r.keys("F", "F", gap=1.5)                          # redraw (chapter 34 5.4 c)
    time.sleep(2)
    if shot:
        r.shot(shot)


def ptt(r, name, seconds=4, mic=None):
    """One PTT with a capture; returns (decode text, on-air header, RAM header, astat delta, rlog)."""
    a0 = r.astat()
    raw = r.transmit(name, seconds=seconds, mic=mic, tail=4)
    a1 = r.astat()
    out = decode(raw)
    h, hr, d, rl = on_air(out), hdr_ram(r), delta(a0, a1), rlog(r)
    log(f"INFO {name}: on air {h}; RAM header {hr}; astat {d}; rlog {rl}")
    time.sleep(3)                                      # DV PTT presses at least 6 s apart
    return out, h, hr, d, rl


def menu_list(r, item, down, tag):
    """A list item of the stock menu (Menu 110 TX Inhibit, 619 Break Call: Off / On): open, move, ENT, leave."""
    r.keys("MENU", *item)
    time.sleep(2)
    r.shot(f"ch36_t6_menu{item}_{tag}_open")
    r.keys("DOWN" if down else "UP")
    r.shot(f"ch36_t6_menu{item}_{tag}_choice")
    r.keys("ENT")
    time.sleep(1)
    r.shot(f"ch36_t6_menu{item}_{tag}_set")
    r.keys("MENU")                                     # from the item list to the main screen
    time.sleep(2)
    r.shot(f"ch36_t6_menu{item}_{tag}_main")


def auto_reply(r, on, tag):
    """Digital Function Menu item 9 Auto Reply: Off / On / On(Voice). Key path checked by hand (ch36_t6_x_*
    screenshots): F + MODE opens the menu (ENT alone starts frequency entry), 9 opens item 9's list at once, DOWN /
    UP, ENT sets it and returns to the menu, MENU leaves to the main screen."""
    r.keys("F", "MODE")
    time.sleep(2)
    r.shot(f"ch36_t6_g13_dfm_{tag}")
    r.keys("9")
    time.sleep(1)
    r.keys("DOWN" if on else "UP")
    r.shot(f"ch36_t6_g13_autoreply_{tag}_choice")
    r.keys("ENT")
    time.sleep(1)
    r.shot(f"ch36_t6_g13_autoreply_{tag}_set")
    r.keys("MENU")
    time.sleep(2)
    r.shot(f"ch36_t6_g13_autoreply_{tag}_main")


def pub_bytes(tx, seq):
    """A valid struct fvp_pub (src/fv_pick.h) for the stock-DSP session: magic FVD1, seq even, nothing heard."""
    return b"FVD1" + struct.pack("<I", seq) + bytes([tx, 0, 0, 1, 1, 1, 1, 0, 0, 0, 0, 0]) + bytes(12)


def call_file(name, **kw):
    path = os.path.join(FV, "build", "st", name)
    if not os.path.exists(path):
        cmd = [sys.executable, os.path.join(TH, "emu", "dstar_call.py"), path]
        for k, v in kw.items():
            cmd += [f"--{k}", v]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    return path


def hear(r, path, wait=10):
    r.squelch(True)
    r.audio_in(path)
    time.sleep(wait)
    r.squelch(False)


# ------------------------------------------------------------------------------------------------ session hdr
def hdr_session(tag, randram):
    # a simplex call: a call heard through a repeater (RPT2 N0TEST G) arms neither Direct Reply nor Auto Reply in DV
    # (first run: no reply icon, reply buffer empty, the next PTT was an ordinary one), so only a simplex call tests them
    to_me = call_file("dstar_to_n0call.pcm", ur="N0CALL", my="N0TEST")
    r = Radio(os.path.join(FV, "build", "emu", "b6h" + tag), os.path.join(FV, "build", "emu", "flash.armonly.bin"),
              randram=randram)
    r.start()
    try:
        r.power_on()
        r.shot(f"ch36_t6_h_boot{tag}")
        r.keys("MODE")                                 # band A FM -> DV
        time.sleep(8)
        check(r.band(0)["class"] == 3, f"band A DV: {r.band(0)}")
        absent = r.xp(PUB, 32)                         # the stock DSP image's bytes there: no module
        check(absent[:4] != b"FVD1", f"no fv_pub on the stock DSP: {absent[:8].hex()}")
        r.poke(SET_V1, frankcfg.build(True, True, 2, 0, 3112345))
        r.poke(SET_EXT, ext(dmr_tg=(91, True)))
        r.poke(PUB, pub_bytes(1, 2))
        r.shot(f"ch36_t6_h_dv{tag}")
        # H1 plain DV
        out, h, hr, d, rl = ptt(r, f"ch36_t6_h1_dv_plain{tag}")
        check(h and h["flags"] == "000000" and h["rpt1"] == "DIRECT  " and h["rpt2"] == "DIRECT  " and h["crc"],
              f"H1 plain DV: DIRECT / DIRECT, CRC ok: {h}")
        check(d["txb_calls"] == 1 and d["txb_forced"] == 0 and rl == {"band": 0, "sel": 1, "mode_in": 0x11,
                                                                       "mode_out": 0x11}, f"H1 hook: {d} {rl}")
        g = glog(r)
        check(g["band"] == 0 and g["ptt"] == 1 and g["need"] == 0, f"H1 gate saw real PTT (tx_check from 0xC0028512): {g}")
        # H2 RPT2 not the mark
        route(r, 0, "CQCQCQ", "DMR2C1", "FRANK  X", f"ch36_t6_h2_rpt2_not_mark{tag}")
        out, h, hr, d, rl = ptt(r, f"ch36_t6_h2_not_mark{tag}")
        check(h and h["rpt1"] == "DIRECT  " and h["rpt2"] == "DIRECT  " and h["crc"] and d["txb_forced"] == 0,
              f"H2 FRANK  X: unchanged: {h} {d}")
        # H3 the mark: the header carries the route, as in DR
        route(r, 0, "CQCQCQ", "DMR2C1", MARK, f"ch36_t6_h3_mark{tag}")
        out, h, hr, d, rl = ptt(r, f"ch36_t6_h3_mark_forced{tag}")
        check(h and h["flags"] == "400000" and h["rpt2"] == MARK and h["rpt1"] == "DMR2C1  " and
              h["ur"] == "CQCQCQ  " and h["crc"], f"H3 mark: FRANK  G / DMR2C1, flags 0x40, CRC ok: {h}")
        check(d["txb_forced"] == 1 and rl == {"band": 0, "sel": 1, "mode_in": 0x11, "mode_out": 0x71},
              f"H3 hook forced the copy: {d} {rl}")
        w9 = r.xp(WORK + 9, 1)[0]
        check(w9 == 0x11 and r.band(0)["mode"] == 0 and r.band(0)["class"] == 3,
              f"H3 the working record stays DV (byte 9 {w9:#x}), band state VFO / DV: {r.band(0)}")
        # H4 Frank TX off in fv_pub: Frank Mode will not act, the header stays stock
        r.poke(PUB, pub_bytes(0, 4))
        out, h, hr, d, rl = ptt(r, f"ch36_t6_h4_pub_tx_off{tag}")
        check(h and h["rpt2"] == "DIRECT  " and d["txb_forced"] == 0, f"H4 pub tx 0: unchanged: {h} {d}")
        r.poke(PUB, pub_bytes(1, 6))
        # H5 required information missing: the gate refuses (no header at all)
        r.poke(SET_V1, frankcfg.build(True, True, 2, 0, 0))
        a0 = r.astat()
        raw = r.transmit(f"ch36_t6_h5_refused{tag}", seconds=4, tail=4)
        d = delta(a0, r.astat())
        out = decode(raw)
        check(d["gate_refused"] == 1 and d["txb_calls"] == 0 and d["popups"] == 1,
              f"H5 no DMR id: refused before the route, Frank's pop-up shown: {d}")
        g, msg = glog(r), r.fv_shown_wait("FRANK: set DMR ID (650)")   # what was drawn: the pending pointer is
        check(g["ptt"] == 1 and g["need"] != 0 and msg == "FRANK: set DMR ID (650)",  # cleared by fv_popup3
              f"H5 gate {g}, text {msg!r}")
        check(on_air(out) is None and "modulation peak 0.0000 FS" in out, f"H5 nothing keyed: {out[-200:]!r}")
        time.sleep(3)
        # H0 the same settings (DMR id missing) with no module (fv_pub absent): stock PTT, allowed, no abort
        r.poke(PUB, absent)
        out, h, hr, d, rl = ptt(r, f"ch36_t6_h0_pub_absent{tag}")
        check(h and h["flags"] == "000000" and h["rpt1"] == "DIRECT  " and h["rpt2"] == "DIRECT  " and h["crc"] and
              d["gate_refused"] == 0 and d["txb_forced"] == 0 and d["txb_calls"] == 1 and rl["mode_out"] == 0x11,
              f"H0 fv_pub absent: stock PTT DIRECT / DIRECT, CRC ok: {h} {d} {rl}")
        # H11 garbage at fv_pub (no module here, so nothing rewrites it) and H12 a torn one (seq odd): stock, allowed
        for row, junk in (("h11_pub_garbage", b"JUNK" + bytes(range(0xA0, 0xBC))), ("h12_pub_torn", pub_bytes(1, 9))):
            r.poke(PUB, junk)
            out, h, hr, d, rl = ptt(r, f"ch36_t6_{row}{tag}")
            check(h and h["flags"] == "000000" and h["rpt1"] == "DIRECT  " and h["rpt2"] == "DIRECT  " and h["crc"] and
                  d["gate_refused"] == 0 and d["txb_forced"] == 0 and d["txb_calls"] == 1 and
                  (row != "h12_pub_torn" or d["pub_torn"] >= 1),
                  f"{row[:3].upper()} {row[4:]}: stock PTT DIRECT / DIRECT, CRC ok, not refused: {h} {d}")
        r.poke(PUB, pub_bytes(1, 8))
        r.poke(SET_V1, frankcfg.build(True, True, 2, 0, 3112345))
        time.sleep(3)
        # H6 Break Call (Menu 619 On) with the mark
        menu_list(r, "619", True, f"on{tag}")
        out, h, hr, d, rl = ptt(r, f"ch36_t6_h6_break_call_mark{tag}")
        log(f"INFO H6 Break Call with the mark sends: {h}")
        check(h and h["rpt2"] == MARK and h["rpt1"] == "DMR2C1  " and h["crc"] and int(h["flags"], 16) & 0x200000
              and d["txb_forced"] == 1, f"H6 Break Call: route and break flag: {h} {d}")
        menu_list(r, "619", False, f"off{tag}")
        time.sleep(3)
        # H7 Direct Reply with the mark: the reply's route comes from the received header (the reply buffer), never
        # forced; the proof is the hook's selector 0 and nothing forced (a forced reply would show byte 9 0x71)
        hear(r, to_me, 10)
        r.shot(f"ch36_t6_h7_heard_to_n0call{tag}")
        rb = r.xp(REPLY, 0x20)
        log(f"INFO H7 reply buffer {rb.hex(' ')} {rb!r}")
        out, h, hr, d, rl = ptt(r, f"ch36_t6_h7_direct_reply{tag}")
        r.shot(f"ch36_t6_h7_after_reply{tag}")
        check(h and h["ur"] == "N0TEST  " and h["rpt1"] == "DIRECT  " and h["rpt2"] == "DIRECT  " and h["crc"],
              f"H7 Direct Reply: UR N0TEST, DIRECT / DIRECT: {h}")
        check(d["txb_forced"] == 0 and rl["sel"] == 0 and rl["mode_in"] == rl["mode_out"] == 0x11,
              f"H7 hook saw the reply selector 0: {d} {rl}")
        time.sleep(6)
        # G13a / G13b Auto Reply with the mark (audit T8): Auto Reply builds its route elsewhere (kind 7, R6b) and
        # passes tx_check from 0xC00285CE, so the gate never refuses it (G13b: DMR id missing) and the route hook is
        # not reached (no forced header)
        auto_reply(r, True, f"on{tag}")
        for row, dmr_id in (("G13a", 3112345), ("G13b", 0)):
            r.poke(SET_V1, frankcfg.build(True, True, 2, 0, dmr_id))
            a0, g0 = r.astat(), glog(r)
            raw = os.path.join(r.d, f"{row.lower()}_auto_reply{tag}.raw")
            r.audio_out(raw)
            hear(r, to_me, 10)
            r.shot(f"ch36_t6_{row.lower()}_heard{tag}")
            time.sleep(15)                             # the reply goes out by itself
            r.shot(f"ch36_t6_{row.lower()}_after_reply{tag}")
            d, g = delta(a0, r.astat()), glog(r)
            out = decode(raw)
            replies = [on_air(l) for l in out.splitlines() if "header:" in l]
            log(f"INFO {row}: astat {d}; glog {g0} -> {g}; headers {replies}")
            check(bool(replies) and all(x and x["rpt1"] == "DIRECT  " and x["rpt2"] == "DIRECT  " and x["ur"] == "N0TEST  "
                                        and x["flags"] == "060000" and x["crc"] for x in replies),
                  f"{row} auto reply sent, UR N0TEST, DIRECT / DIRECT, flags 0x06, CRC ok: {replies}")
            check(d["txb_forced"] == 0 and d["gate_refused"] == 0 and d["gate_calls"] >= 1 and g["ptt"] == 0 and
                  g["other"] == (g0["other"] + d["gate_calls"]) % 256, f"{row} gate: pre-built path, not refused: {d} {g}")
            time.sleep(6)
        r.poke(SET_V1, frankcfg.build(True, True, 2, 0, 3112345))
        auto_reply(r, False, f"off{tag}")
        time.sleep(6)
        # H8 DR: stock (nibble 7), the hook never changes it
        r.keys("1")                                    # [VFO] in DV: DR (chapter 34 5.3)
        time.sleep(6)
        r.shot(f"ch36_t6_h8_dr{tag}")
        check(r.band(0)["class"] == 2, f"band A in DR: {r.band(0)}")
        out, h, hr, d, rl = ptt(r, f"ch36_t6_h8_dr_plain{tag}")
        check(h and h["crc"] and d["txb_forced"] == 0 and rl["mode_in"] >> 4 == 7 and rl["mode_out"] == rl["mode_in"],
              f"H8 DR plain: stock {h} {d} {rl}")
        route(r, 0, "CQCQCQ", "DMR2C1", MARK, f"ch36_t6_h8_dr_mark{tag}")
        out, h, hr, d, rl = ptt(r, f"ch36_t6_h8_dr_mark_tx{tag}")
        check(h and h["flags"] == "400000" and h["rpt2"] == MARK and h["rpt1"] == "DMR2C1  " and h["crc"] and
              d["txb_forced"] == 0 and rl["mode_out"] == rl["mode_in"], f"H8 DR with the mark: stock DR {h} {d} {rl}")
        r.keys("MODE")                                 # DR -> VFO in FM
        time.sleep(6)
        r.keys("MODE")                                 # FM -> DV
        time.sleep(6)
        r.shot(f"ch36_t6_h8_back_dv{tag}")
        # H9 band B with the mark (FM): the route builder is not on the FM path
        r.keys("AB")
        time.sleep(3)
        route(r, 1, "CQCQCQ", "DMR2C1", MARK, f"ch36_t6_h9_band_b_mark{tag}")
        out, h, hr, d, rl0 = ptt(r, f"ch36_t6_h9_band_b_fm{tag}")
        check(h is None and d["txb_calls"] == 0 and d["gate_calls"] == 1 and d["gate_refused"] == 0,
              f"H9 band B FM: no D-STAR, route hook not reached: {h} {d}")
        g = glog(r)
        check(g["band"] == 1 and g["ptt"] == 1, f"H9 gate: band B, real PTT: {g}")
        # H10 band B with its mode byte poked to DV (a state the radio never makes): the hook runs with band 1 and
        # must leave the copy alone
        r.poke(WORK + 40 + 9, b"\x11")
        time.sleep(1)
        r.shot(f"ch36_t6_h10_band_b_dv_poked{tag}")
        out, h, hr, d, rl = ptt(r, f"ch36_t6_h10_band_b_poked{tag}")
        log(f"INFO H10 band B poked DV sends: {h}")
        check(d["txb_calls"] == 1 and d["txb_forced"] == 0 and rl == {"band": 1, "sel": 1, "mode_in": 0x11,
                                                                       "mode_out": 0x11},
              f"H10 band B: hook ran with band 1, copy unchanged: {d} {rl}")
        check(h is None or (h["rpt2"] != MARK), f"H10 band B: no Frank route on air: {h}")
        r.poke(WORK + 40 + 9, b"\x01")
        r.set_route(1, "CQCQCQ", "DIRECT", "DIRECT")
        r.keys("AB")
        time.sleep(3)
        # H13 (review fix 1) a Frank memory with no DMR id: a plain PTT is refused, a Direct Reply is not (its route
        # is the received one and goes out stock). Memory In (F, [2MR], ENT stores into channel 0; ENT recalls it).
        route(r, 0, "CQCQCQ", "DMR2C1", MARK, f"ch36_t6_h13_vfo_mark{tag}")
        r.poke(SET_V1, frankcfg.build(True, True, 2, 0, 0))
        r.keys("F")
        time.sleep(1)
        r.shot(f"ch36_t6_h13_f{tag}")
        r.keys("2")
        time.sleep(2)
        r.shot(f"ch36_t6_h13_memory_in{tag}")
        r.keys("ENT")
        time.sleep(2)
        r.shot(f"ch36_t6_h13_memory_list{tag}")
        r.keys("ENT")
        time.sleep(4)
        r.shot(f"ch36_t6_h13_mr_frank_memory{tag}")
        b, w = r.band(0), r.work(0)
        check(b["mode"] == 1 and b["class"] == 3 and w["rpt2"] == MARK and w["rpt1"].startswith("DMR2C1") and
              r.rt()[0] & 1 == 0, f"H13 band A on a DV memory with the Frank route: {b} {w} rt {r.rt().hex()}")
        a0 = r.astat()
        r.ptt(True)
        time.sleep(2)
        r.shot(f"ch36_t6_h13_plain_ptt_refused{tag}")
        msg = r.fv_shown_wait("FRANK: set DMR ID (650)")
        r.ptt(False)
        time.sleep(2)
        d = delta(a0, r.astat())
        check(d["gate_refused"] == 1 and d["popups"] == 1 and d["txb_calls"] == 0 and msg == "FRANK: set DMR ID (650)",
              f"H13a memory, no id: plain PTT refused with Frank's text: {d} {msg!r}")
        time.sleep(6)
        hear(r, to_me, 10)
        r.shot(f"ch36_t6_h13_heard_to_n0call{tag}")
        out, h, hr, d, rl = ptt(r, f"ch36_t6_h13_direct_reply_no_id{tag}")
        g = glog(r)
        check(h and h["flags"] == "000000" and h["ur"] == "N0TEST  " and h["rpt1"] == "DIRECT  " and
              h["rpt2"] == "DIRECT  " and h["crc"], f"H13b Direct Reply on the Frank memory, no id: sent DIRECT / DIRECT, "
              f"UR N0TEST, CRC ok: {h}")
        check(d["gate_refused"] == 0 and d["popups"] == 0 and d["txb_forced"] == 0 and rl["sel"] == 0 and g["ptt"] == 2,
              f"H13b gate let the reply through (glog ptt 2), hook sel 0: {d} {rl} {g}")
        m = r.stack_margin(0x10)
        check(m >= 256, f"hdr: task 0x10 stack {m} bytes never touched after every row (>= 256)")
        r.shot(f"ch36_t6_h_end{tag}")
    finally:
        r.stop()


# ------------------------------------------------------------------------------------------------ session gate
def refused(r, name, text):
    """PTT on a Frank route with missing information: no key-up, the Frank text in the status bar.

    The text is read from fv_pp_text, the buffer fv_show_msg draws from, not from the pending pointer: pop-up 3
    clears that as it draws, so a row that also counts the pop-up could never see it. The popups check below is
    what ties the text to this refusal."""
    a0, k0 = r.astat(), r.pub()["keyups"]
    r.ptt(True)
    time.sleep(2)
    r.shot(name)
    msg = r.fv_shown_wait(text)
    r.ptt(False)
    time.sleep(2)
    a1, k1 = r.astat(), r.pub()["keyups"]
    check(a1["gate_refused"] == a0["gate_refused"] + 1, f"{name}: gate_refused {a0['gate_refused']}->{a1['gate_refused']}")
    check(msg == text, f"{name}: the text drawn was {msg!r}")
    check(k1 == k0 and a1["txb_calls"] == a0["txb_calls"], f"{name}: no key-up reached the DSP ({k0}->{k1})")
    check(a1["popups"] == a0["popups"] + 1, f"{name}: the pop-up hook showed Frank's text (popups {a0['popups']}->{a1['popups']})")
    time.sleep(4)


def sent(r, name, mic, seconds=10):
    """PTT that must go out; returns (decode text, RAM header, astat delta, pub)."""
    a0 = r.astat()
    raw = r.transmit(name, seconds=seconds, mic=mic, tail=6)
    a1 = r.astat()
    out = decode(raw)
    hr, p = hdr_ram(r), r.pub()
    log(f"INFO {name}: RAM header {hr}; astat {delta(a0, a1)}; pub {p}; on air {on_air(out)}")
    time.sleep(4)
    return out, hr, delta(a0, a1), p


def has_id(out, mode, src, dst):
    return any(f"[{mode}]" in l and " id:" in l and f"src {src} dst {dst} (group)" in l for l in out.splitlines())


def gate_session(tag, randram, mic):
    r = Radio(os.path.join(FV, "build", "emu", "b6g" + tag), os.path.join(FV, "build", "emu", "flash.b.bin"),
              randram=randram)
    r.start()
    try:
        r.power_on()
        r.shot(f"ch36_t6_g_boot{tag}")
        # G0 (must not refuse) band A in FM with the mark and no DMR id: Frank acts in DV / DR only, so PTT keys FM.
        # No D-STAR header with a good CRC (dstar_rx can false-sync on FM voice and print a CRC-failed "header")
        r.poke(SET_V1, frankcfg.build(True, True, 2, 0, 0))
        r.poke(SET_EXT, frankcfg.ext_defaults())
        route(r, 0, "CQCQCQ", "DMR2C1", MARK, f"ch36_t6_g0_fm_mark{tag}")
        check(r.band(0)["class"] == 0, f"G0 band A in FM: {r.band(0)}")
        out, hr, d, p = sent(r, f"ch36_t6_g0_fm_mark_no_id{tag}", mic)
        m = re.search(r"modulation peak ([0-9.]+) FS", out)
        check(d["gate_calls"] == 1 and d["gate_refused"] == 0 and d["popups"] == 0 and d["txb_calls"] == 0 and
              not (on_air(out) or {}).get("crc") and m and float(m.group(1)) > 0.01,
              f"G0 FM with the mark, no id: keyed FM (modulation peak {m and m.group(1)}), not refused: {d}")
        r.keys("MODE")                                 # band A FM -> DV
        time.sleep(8)
        check(r.band(0)["class"] == 3 and r.rt()[0] == 1, f"band A DV on VFO: {r.band(0)} rt {r.rt().hex()}")
        b0, t0 = b_dsp.blocks(r), time.time()
        time.sleep(10)
        rate = (b_dsp.blocks(r) - b0) / 2000.0 / (time.time() - t0)
        wait = b_dsp.settle(rate)
        log(f"INFO DSP time / wall time {rate:.3f}; settings settle {wait:.1f} s")

        def settings(v1, e):
            r.poke(SET_V1, v1)
            r.poke(SET_EXT, e)
            time.sleep(wait)

        settings(frankcfg.build(True, True, 2, 0, 0), frankcfg.ext_defaults())
        r.shot(f"ch36_t6_g_dv{tag}")
        # G1 DMR route, no ids
        route(r, 0, "CQCQCQ", "DMR2C1", MARK, f"ch36_t6_g1_route_dmr{tag}")
        refused(r, f"ch36_t6_g1_refused_dmr_id{tag}", "FRANK: set DMR ID (650)")
        check(r.rt()[0] & 0x80, f"G1 runtime byte: missing bit set: {r.rt().hex()}")
        # G2 ids -> DMR; the header handed to the DSP carries the route
        settings(frankcfg.build(True, True, 2, 0, 3112345), ext(dmr_tg=(91, True)))
        out, hr, d, p = sent(r, f"ch36_t6_g2_dmr{tag}", mic)
        check(hr["rpt1"] == "DMR2C1  " and hr["rpt2"] == MARK and hr["flags"] == "400000", f"G2 header {hr}")
        check(d["txb_forced"] == 1 and d["gate_refused"] == 0 and p["key_frank"] == 1 and p["key_mode"] == 1,
              f"G2 astat {d} pub {p}")
        check(has_id(out, "DMR", 3112345, 91), "G2 DMR 3112345 -> TG91 decoded")
        check(not r.rt()[0] & 0x80, f"G2 runtime byte: missing bit cleared: {r.rt().hex()}")
        # G3 P25 route, no TG
        route(r, 0, "CQCQCQ", "P25293", MARK)
        refused(r, f"ch36_t6_g3_refused_p25_tg{tag}", "FRANK: set P25 TG (662)")
        # G4 P25 TG 10200 (own id: the DMR id)
        settings(frankcfg.build(True, True, 2, 0, 3112345), ext(dmr_tg=(91, True), p25_tg=10200))
        out, hr, d, p = sent(r, f"ch36_t6_g4_p25{tag}", mic)
        check(hr["rpt1"] == "P25293  " and d["txb_forced"] == 1 and p["key_mode"] == 2 and p["key_frank"] == 1,
              f"G4 {hr} {d} {p}")
        check(has_id(out, "P25", 3112345, 10200), "G4 P25 3112345 -> TG10200 decoded")
        # G5 NXDN route, no NXDN id
        route(r, 0, "CQCQCQ", "NXD1", MARK)
        refused(r, f"ch36_t6_g5_refused_nxdn_id{tag}", "FRANK: set NXDN ID (670)")
        # G6 YSF, G7 M17: no ids needed (MY = N0CALL)
        route(r, 0, "CQCQCQ", "YSF0", MARK)
        out, hr, d, p = sent(r, f"ch36_t6_g6_ysf{tag}", mic)
        check(d["txb_forced"] == 1 and p["key_mode"] == 4 and p["key_frank"] == 1, f"G6 {hr} {d} {p}")
        ysf = [l.strip() for l in out.splitlines() if l.strip().startswith("frames ")]
        log("INFO G6 " + (ysf[0] if ysf else "no YSF frames decoded"))
        check(bool(ysf) and "FICH CRC errors 0;" in ysf[0], "G6 YSF decoded")
        route(r, 0, "CQCQCQ", "M17C0", MARK)
        out, hr, d, p = sent(r, f"ch36_t6_g7_m17{tag}", mic)
        check(d["txb_forced"] == 1 and p["key_mode"] == 5 and p["key_frank"] == 1, f"G7 {hr} {d} {p}")
        check("call [M17]" in out and "N0CALL" in out, "G7 M17 from N0CALL decoded")
        # G8 Frank TX off: stock D-STAR, the header stays DIRECT / DIRECT
        settings(frankcfg.build(True, False, 2, 0, 3112345), ext(dmr_tg=(91, True), p25_tg=10200))
        route(r, 0, "CQCQCQ", "DMR2C1", MARK)
        out, hr, d, p = sent(r, f"ch36_t6_g8_tx_off_dstar{tag}", mic)
        h = on_air(out)
        check(p["tx"] == 0 and d["txb_forced"] == 0 and h and h["rpt1"] == "DIRECT  " and h["rpt2"] == "DIRECT  "
              and h["crc"], f"G8 stock D-STAR, DIRECT / DIRECT: {h} {d} pub tx {p['tx']}")
        # G8b (must not refuse) Frank TX off and no DMR id: the gate does not apply, stock D-STAR keys
        settings(frankcfg.build(True, False, 2, 0, 0), ext(dmr_tg=(91, True), p25_tg=10200))
        out, hr, d, p = sent(r, f"ch36_t6_g8b_tx_off_no_id{tag}", mic)
        h = on_air(out)
        check(p["tx"] == 0 and d["gate_refused"] == 0 and d["popups"] == 0 and d["txb_forced"] == 0 and h and
              h["rpt1"] == "DIRECT  " and h["rpt2"] == "DIRECT  " and h["flags"] == "000000" and h["crc"],
              f"G8b Frank TX off, no id: stock D-STAR DIRECT / DIRECT, CRC ok, not refused: {h} {d}")
        settings(frankcfg.build(True, True, 2, 0, 3112345), ext(dmr_tg=(91, True), p25_tg=10200))
        # G9 stock TX Inhibit wins, with the stock text
        menu_list(r, "110", True, f"on{tag}")
        a0, k0 = r.astat(), r.pub()["keyups"]
        r.ptt(True)
        time.sleep(2)
        r.shot(f"ch36_t6_g9_tx_inhibit{tag}")
        msg = r.fv_msg()
        r.ptt(False)
        time.sleep(2)
        a1 = r.astat()
        check(msg == "" and a1["gate_refused"] == a0["gate_refused"] and a1["gate_calls"] == a0["gate_calls"] + 1
              and r.pub()["keyups"] == k0 and a1["popups"] == a0["popups"],
              f"G9 stock refusal (stock pop-up text, Frank's hook not used): fv_msg {msg!r}, astat {delta(a0, a1)}")
        menu_list(r, "110", False, f"off{tag}")
        time.sleep(4)
        # G10 band B FM: the gate runs and lets it go
        r.keys("AB")
        time.sleep(3)
        a0 = r.astat()
        r.ptt(True)
        time.sleep(4)
        r.shot(f"ch36_t6_g10_band_b_fm{tag}")
        r.ptt(False)
        time.sleep(2)
        d = delta(a0, r.astat())
        check(d["gate_calls"] == 1 and d["gate_refused"] == 0 and d["txb_calls"] == 0, f"G10 band B: {d}")
        r.keys("AB")
        time.sleep(3)
        # G11 no route, nothing heard: stock D-STAR
        route(r, 0, "CQCQCQ", "", "")
        out, hr, d, p = sent(r, f"ch36_t6_g11_plain_dstar{tag}", mic)
        h = on_air(out)
        check(h and h["rpt1"] == "DIRECT  " and h["rpt2"] == "DIRECT  " and h["crc"] and d["txb_forced"] == 0,
              f"G11 header {h} {d}")
        # G14 / G15 (audit T12). With the module running, a garbage magic does not last: fv__publish compares its own
        # copy, sees the magic wrong and rewrites the line at its next idle pass (milliseconds), so the ARM side of
        # "garbage" is tested on the stock DSP (H11). G14 checks the heal; G15 holds a torn seq (the module does not
        # look at seq) through a PTT: stock, DMR route and ids notwithstanding.
        route(r, 0, "CQCQCQ", "DMR2C1", MARK)
        p0 = r.pub()
        r.poke(PUB, b"JUNK")
        time.sleep(1)
        p = r.pub()
        check(p["ok"] and p["seq"] > p0["seq"], f"G14 garbage magic healed by the module within 1 s: seq {p0['seq']} -> {p}")
        r.poke(PUB + 4, struct.pack("<I", p["seq"] | 1))
        out, hr, d, p = sent(r, f"ch36_t6_g15_pub_torn{tag}", mic)
        h = on_air(out)
        check(hr["rpt2"] == "DIRECT  " and d["txb_forced"] == 0 and d["pub_torn"] >= 1 and d["gate_refused"] == 0 and
              h and h["rpt1"] == "DIRECT  " and h["rpt2"] == "DIRECT  " and h["flags"] == "000000" and h["crc"],
              f"G15 torn fv_pub: stock D-STAR DIRECT / DIRECT, CRC ok: {hr} {d} on air {h}")
        # G12 YSF heard -> lock YSF; no route, ids cleared: the lock decides and needs nothing
        settings(frankcfg.build(True, True, 2, 0, 0), frankcfg.ext_defaults())
        route(r, 0, "CQCQCQ", "", "")
        play = os.path.getsize(YSF) / 2 / 48000.0 / max(rate, 0.1) + 2
        r.call(YSF, seconds=play)
        r.squelch(False)
        r.shot(f"ch36_t6_g12_ysf_heard{tag}")
        w = max(30.0, 14.0 / max(rate, 0.1))
        log(f"INFO G12 waiting {w:.0f} s for the recent window to pass")
        time.sleep(w)
        p = r.pub()
        # KNOWN FAILURE, and not a fault in the radio (2026-12-14). FV_RECENT is 480000 samples of E.now - 10 s of
        # ENGINE time, which advances only while fv_rx / fv_tx are actually processing audio. This row stops the
        # signal with r.squelch(False) and then waits in WALL-CLOCK time, so with the audio path idle E.now barely
        # moves and recent_mode stays latched however long the sleep is. Deterministic: two runs gave byte-identical
        # pub blocks (seq 39, keyups 10). The mechanism itself is confirmed working on the owner's real radio the
        # same day - ch_recent went 4 -> 0 and the NXDN lock took over, which is what this row is trying to assert.
        # The fix is to express the wait in engine time (keep feeding the receivers, or drive e.clk_ext), not to
        # lengthen the sleep.
        check(p["lock_mode"] == 4 and p["recent_mode"] == 0, f"G12 lock YSF, nothing recent: {p}")
        out, hr, d, p = sent(r, f"ch36_t6_g12_lock_ysf{tag}", mic)
        check(d["gate_refused"] == 0 and d["txb_forced"] == 0 and p["key_mode"] == 4 and p["key_how"] == 2
              and p["key_frank"] == 1, f"G12 YSF by the lock, header stock: {hr} {d} {p}")
        m = r.stack_margin(0x10)
        check(m >= 256, f"gate: task 0x10 stack {m} bytes never touched after every row (>= 256)")
        r.shot(f"ch36_t6_g_end{tag}")
    finally:
        r.stop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--randram")
    ap.add_argument("--only", choices=("hdr", "gate"))
    ap.add_argument("--suffix", default="")
    a = ap.parse_args()
    tag = (f"_rand{a.randram}" if a.randram else "") + a.suffix
    if a.only != "gate":
        hdr_session(tag, a.randram)
    if a.only != "hdr":
        gate_session(tag, a.randram, mic48())
    allf = fails + b_dsp.fails
    print("b_gate: " + ("ALL PASS" if not allf else f"{len(allf)} FAILED"))
    return 1 if allf else 0


if __name__ == "__main__":
    sys.exit(main())
