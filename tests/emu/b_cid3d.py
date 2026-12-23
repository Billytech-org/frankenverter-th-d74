#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""b_cid3d.py - caller ID layer 3 step (d): the caller's CALL SIGN in MY on the stock call screen (DMR and P25).

The image is the emulator's CW receiver build (`make build/emu/flash.cwrx.bin`), whose ARM patch carries the call
sign table generated from the SYNTHETIC tests/data/cs_fixture.csv (3112345 = N0CALL, 3112347 = N0CALP;
3112346 is not in it). The owner's image carries the RadioID table instead; the code is the same.

Rows, on Menu 906 Black (all) and White (the two DMR rows):
  * DMR from an id IN the table   -> MY = N0CALL; the call sign answer counted; the flag (step c) still the US one;
  * DMR from an id NOT in it      -> MY = the number, as before step (d);
  * P25 from an id in the table   -> MY = N0CALL;
  * NXDN 12345 (not in the NXDN fixture) -> MY = the number, one answer under the NXDN key, none found
    (tests/emu/b_cid3n.py has the NXDN rows that find a call sign);
  * YSF (N0CALL in its own header) -> MY as before, and no call sign answer published;
  * the race, staged by poking the block (src/fv_csb.h) with a TORN answer for the caller - id right, check word
    wrong, call sign "JUNK1":
      - left torn: the DSP waits FV_CS_WAIT and presents the NUMBER; "JUNK1" never reaches MY;
      - repaired (seq made odd: the ARM's tick re-publishes) -> the next call from that id shows its call sign;
      - torn again, and repaired only once the DSP is seen WAITING for it (fv_stat.pres_state 5): a LATE answer,
        staged for the id the ARM already holds so that its tick leaves the poke alone -> that same call shows the
        call sign.
Every row reads MY from fv_stat.hdr (the header the DSP sent), screenshots the stock call screen while it is up
(cid3d_*, TH-D74 journey images) and crops its station lines 4x into docs/journey/img/.

    python3 tests/emu/b_cid3d.py [--image cwrx|b]
"""
import argparse
import os
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from bemu import Radio, FV  # noqa: E402
import b_dsp  # noqa: E402
from b_badge import settings, to_dv, to_main, check, fails  # noqa: E402
from b_cid3a import CROPS, set_bg  # noqa: E402
import b_cid3c  # noqa: E402
import fkcat  # noqa: E402
import frankcfg  # noqa: E402

CSB = 0xC016E180                                                # src/fv_csb.h FVS_CSB_ADDR
CSB_MAGIC = 0x31534346
ST = os.path.join(FV, "build", "st")
LAYOUT = {n: w for n, w, _k, _t in fkcat.layout()[0]}
log = []


def say(s):
    print(s, flush=True)
    log.append(s)


def stimulus(mode, rid):
    path = os.path.join(ST, f"{mode.upper()}_cid_{rid}.pcm")
    if not os.path.exists(path):
        subprocess.run([os.path.join(FV, "build", "fv_host"), "tx", mode, os.path.join(ST, "mic48_4s.pcm"), path],
                       check=True, env=dict(os.environ, FV_TX_ID=str(rid)), stdout=subprocess.DEVNULL)
    return path


def stat_word(r, name, n=1):
    return r.u32s(0xC209FD80 + 4 * LAYOUT[name], n)


def my_sent(r):
    hdr = struct.pack("<11I", *stat_word(r, "hdr", 11))
    return hdr[27:35].decode("ascii", "replace")


def csb(r):
    m, s, i, w0, w1, c, _a, _b = r.u32s(CSB, 8)
    return {"magic": m, "seq": s, "id": i, "call": struct.pack("<II", w0, w1).rstrip(b"\0").decode("ascii", "replace"),
            "chk": c}


def chk(seq, rid, w0, w1):
    rot = lambda v, k: ((v << k) | (v >> (32 - k))) & 0xFFFFFFFF
    return CSB_MAGIC ^ seq ^ rot(rid, 7) ^ w0 ^ rot(w1, 13)


def poke_torn(r, rid):
    """An answer for rid that the DSP must refuse: whole-looking, even seq, but the check word is off by one bit."""
    w0, w1 = struct.unpack("<II", b"JUNK1\0\0\0")
    seq = 0x100
    r.poke(CSB, struct.pack("<6I", CSB_MAGIC, seq, rid, w0, w1, chk(seq, rid, w0, w1) ^ 1))


def held(r, rid, tag):
    """The staged torn answer is still in the block a moment later (the ARM did not replace it)."""
    time.sleep(2)
    b = csb(r)
    check(b["id"] == rid and b["seq"] == 0x100 and b["call"] == "JUNK1", f"{tag}: the staged torn answer held: {b}")


def repair(r):
    """seq odd: the ARM's next 5 ms tick sees an unfinished answer and publishes the real one."""
    r.poke(CSB + 4, struct.pack("<I", 0x101))


def crop(png, name):
    """The call screen's station lines (RPT2, frequency, MY / suffix), 4x the LCD."""
    from PIL import Image
    im = Image.open(png).convert("RGB")
    c = im.crop((0, 44, 480, 184)).resize((960, 280), Image.NEAREST)
    out = os.path.join(CROPS, name + os.environ.get("BEMU_SHOT_SUFFIX", "") + ".png")
    if os.path.exists(out):
        raise SystemExit(f"b_cid3d: {out} exists; not overwriting")
    c.save(out)
    return out


def present(r, mode, rid, tag, want, shoot=None, late=None, waits=None):
    """Play a call and return (MY as the DSP sent it, cs_pub delta). late: called the moment the DSP is seen
    waiting for the call sign (pres_state 5); waits: True/False to require that the wait was / was not seen."""
    pc0, _ = stat_word(r, "pres_calls", 2)
    pub0 = r.astat()["cs_pub"]
    r.call(stimulus(mode, rid), seconds=0)
    t0, presented, waited, repaired_at = time.time(), None, None, None
    while time.time() - t0 < b_cid3c.radio_s(12):
        pc, ps = stat_word(r, "pres_calls", 2)
        if ps == 5 and waited is None:
            waited = time.time() - t0
            if late:
                late()
                repaired_at = time.time() - t0
        if pc != pc0:
            presented = time.time() - t0
            break
        time.sleep(0.05 if (late or waits) else 0.5)
    check(presented is not None, f"{tag}: the call was presented (pres_calls {pc0} -> {pc})")
    my = my_sent(r).rstrip()
    pub1 = r.astat()["cs_pub"]
    check(my == want, f"{tag}: MY {my!r}, want {want!r}")
    if waits is not None:
        check((waited is not None) == waits, f"{tag}: the DSP {'was' if waits else 'was not'} seen waiting for the "
                                             f"call sign (pres_state 5 at {waited} s wall)")
    if late:
        check(repaired_at is not None, f"{tag}: the answer was repaired while the DSP waited (at {repaired_at} s, "
                                       f"header at {presented} s)")
    shot = None
    if shoot:
        t1 = time.time()
        while time.time() - t1 < b_cid3c.radio_s(8):
            if b_cid3c.is_callscreen(b_cid3c.box(r)):
                break
            time.sleep(1)
        up = b_cid3c.is_callscreen(b_cid3c.box(r))
        check(up, f"{tag}: the stock call screen came up")
        png = r.shot(shoot)
        shot = f"{png} | {crop(png, shoot + '_x4')}"
    r.squelch(False)
    rnd = lambda v: v if v is None else round(v, 2)
    say(f"ROW {tag}: {mode} {rid} -> MY {my!r} | block {csb(r)} | cs_pub {pub0:#x} -> {pub1:#x} | presented "
        f"{rnd(presented)} s wall, waiting seen at {rnd(waited)}"
        + (f", repaired at {rnd(repaired_at)}" if late else "") + (f" | {shot}" if shot else ""))
    check(to_main(r, seconds=b_cid3c.radio_s(14)), f"{tag}: back to the main screen")
    return my, pub1 - pub0


def colour_pass(r, col):
    white = col == "white"
    my, dp = present(r, "dmr", 3112345, f"{col} DMR in the table", "N0CALL", shoot=f"cid3d_{col}_dmr_n0call")
    check(dp == 0x10001 or (dp == 0 and csb(r)["id"] == 3112345),
          f"{col} DMR in the table: one answer, a call sign found (cs_pub +{dp:#x})")
    if b_cid3c.wait_flag(r, "US", f"{col} the flag after the call"):
        say(f"ROW {col} flag: US flag in the box after the call (step c unchanged)")
    my, dp = present(r, "dmr", 3112346, f"{col} DMR not in the table", "3112346", shoot=f"cid3d_{col}_dmr_number")
    check(dp == 0x1, f"{col} DMR not in the table: one answer, none found (cs_pub +{dp:#x})")
    if white:
        return
    present(r, "p25", 3112345, f"{col} P25 in the table", "N0CALL", shoot=f"cid3d_{col}_p25_n0call")
    # NXDN since 2026-12-22 (docs/CALLERID.md 6.2): looked up in the NXDN table under its own key; 12345 is not in
    # the fixture, so one answer, none found, and MY keeps the number (tests/emu/b_cid3n.py has the found rows)
    my, dp = present(r, "nxdn", 12345, f"{col} NXDN", "12345")
    check(csb(r)["id"] == 12345 | 0x01000000 and (dp == 0x1 or dp == 0),
          f"{col} NXDN not in the NXDN table: answered under the NXDN key, none found (cs_pub +{dp:#x}, {csb(r)})")
    b0 = csb(r)
    my, dp = present(r, "ysf", 3112345, f"{col} YSF", "N0CALL")
    check(dp == 0 and csb(r)["seq"] == b0["seq"], f"{col} YSF: no call sign answer (cs_pub +{dp:#x})")
    # the race. The ARM re-publishes whenever fv_stat's DMR/P25 caller differs from the block's id, so a torn
    # answer is staged only for the id the ARM already holds, or while the last call was not DMR/P25 (here: YSF).
    poke_torn(r, 3112347)
    held(r, 3112347, f"{col} torn")
    my, _ = present(r, "dmr", 3112347, f"{col} torn answer, left torn", "3112347", shoot=f"cid3d_{col}_torn_number",
                    waits=True)
    check("JUNK" not in my, f"{col} torn: the junk call sign never reached MY")
    repair(r)
    time.sleep(2)
    b = csb(r)
    check(b["id"] == 3112347 and b["call"] == "N0CALP" and b["seq"] % 2 == 0, f"{col} the ARM re-published: {b}")
    present(r, "dmr", 3112347, f"{col} after the repair", "N0CALP")
    poke_torn(r, 3112347)                                      # the id the ARM holds: it leaves the poke alone
    held(r, 3112347, f"{col} late")
    present(r, "dmr", 3112347, f"{col} late answer", "N0CALP", late=lambda: repair(r), waits=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default="cwrx")
    a = ap.parse_args()
    for m, i in (("dmr", 3112345), ("dmr", 3112346), ("dmr", 3112347), ("p25", 3112345),
                 ("nxdn", 12345), ("ysf", 3112345)):
        stimulus(m, i)
    r = Radio(os.path.join(FV, "build", "emu", "cid3d"), os.path.join(FV, "build", "emu", f"flash.{a.image}.bin"))
    r.start()
    try:
        r.power_on()
        to_dv(r, "boot")
        time.sleep(4)
        b0, t0 = b_dsp.blocks(r), time.time()
        time.sleep(10)
        b_cid3c.RATE[0] = (b_dsp.blocks(r) - b0) / 2000.0 / (time.time() - t0)
        say(f"INFO DSP time / wall time {b_cid3c.RATE[0]:.3f}")
        settings(r, frankcfg.build(True, True, 2, 0, 0), frankcfg.ext_defaults())   # Frank on, route Auto
        r.settle()
        b = csb(r)
        check(b["magic"] == CSB_MAGIC and b["seq"] == 0 and b["id"] == 0, f"boot: the block is the image's: {b}")
        colour_pass(r, "black")
        set_bg(r, True)
        colour_pass(r, "white")
        set_bg(r, False)                                         # leave the emulator flash as found (black)
        a_ = r.astat()
        say(f"INFO astat cs_pub {a_['cs_pub']:#x} (answers {a_['cs_pub'] & 0xFFFF}, found {a_['cs_pub'] >> 16}) "
            f"flag_draws {a_['flag_draws']} flag_posts {a_['flag_posts']}")
        for t in (6, 0x10, 0xF):
            m = r.stack_margin(t)
            check(m >= 256, f"stack of task {t:#x}: {m} bytes never touched")
    finally:
        r.stop()
    say("b_cid3d: " + ("ALL PASS" if not fails else f"{len(fails)} FAILED: {fails}"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
