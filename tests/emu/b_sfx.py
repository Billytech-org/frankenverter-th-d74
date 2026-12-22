#!/usr/bin/env python3
"""b_sfx.py - the receive field's mode suffix belongs to the call being received (TODO 2026-12-20: a YSF
reception showed `/M17` while the hotspot was also relaying M17 network traffic).

Frank presents a received call to the stock firmware as a D-STAR header whose 4-character suffix is the mode
(dsp/hook/fv_hook.c fv__names), and the stock call screen draws it after MY: `N0YSF   /YSF`. The two stimuli carry
different call signs (build/fv_host tx with FV_TX_CALL), so a header made from the wrong call's record shows.

Rows, on Menu 906 Black and then White:
  * M17 alone (N0MSV)                         -> one header, N0MSV /M17;
  * M17 then YSF back to back (one air file)  -> the YSF call is presented as N0YSF /YSF, and never as /M17;
  * M17, then YSF two seconds after it ends   -> the same;
  * YSF, then M17 two seconds later            -> N0YSF /YSF, then N0MSV /M17 (the order of the 2026-12-20 event:
    the hotspot relayed M17 network traffic over RF at 14:26:17-14:26:22 UTC, and the owner reported `/M17`
    at 14:26:54 - a real M17 reception, correctly labelled; see docs/LESSONS.md 2026-12-21).
Every header the DSP makes is read from fv_stat.hdr as it changes (pres_calls), so a header that was made and
replaced between two polls still counts. The call screen is shot once per row into /tmp/claude-1027/m17/ (never
the journey images).

    python3 tests/emu/b_sfx.py [--image b] [--black-only]

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from bemu import Radio, FV, HMP  # noqa: E402
import b_dsp  # noqa: E402
from b_badge import settings, to_dv, to_main, check, fails  # noqa: E402
from b_cid3a import set_bg  # noqa: E402
import b_cid3c  # noqa: E402
import fkcat  # noqa: E402
import frankcfg  # noqa: E402

ST = os.path.join(FV, "build", "st")
SHOTS = os.environ.get("B_SFX_SHOTS", "/tmp/claude-1027/m17")
LAYOUT = {n: w for n, w, _k, _t in fkcat.layout()[0]}
STAT = 0xC209FD80
MODES = ("-", "DMR", "P25", "NXDN", "YSF", "M17", "DSTAR")
CALLS = {"m17": "N0MSV", "ysf": "N0YSF"}


def stat_word(r, name, n=1):
    return r.u32s(STAT + 4 * LAYOUT[name], n)


def hdr(r):
    """(MY, suffix) of the header the DSP last made (fv_stat.hdr: flags[3], RPT2, RPT1, UR, MY, suffix)."""
    h = struct.pack("<11I", *stat_word(r, "hdr", 11))
    return h[27:35].decode("ascii", "replace").rstrip(), h[35:39].decode("ascii", "replace").rstrip()


def stimulus(mode):
    path = os.path.join(ST, f"{mode.upper()}_sfx_{CALLS[mode]}.pcm")
    if not os.path.exists(path):
        mic = os.path.join(ST, "mic48_4s.pcm")
        if not os.path.exists(mic):
            with open(os.path.join(ST, "mic48.pcm"), "rb") as f, open(mic, "wb") as o:
                o.write(f.read(48000 * 2 * 4))
        subprocess.run([os.path.join(FV, "build", "fv_host"), "tx", mode, mic, path], check=True,
                       env=dict(os.environ, FV_TX_CALL=CALLS[mode]), stdout=subprocess.DEVNULL)
    return path


def joined(gap_s, first="m17", then="ysf"):
    """Two calls in one air file, gap_s seconds of silence between them."""
    path = os.path.join(ST, f"{first.upper()}_{then.upper()}_sfx_gap{int(gap_s * 1000)}.pcm")
    if not os.path.exists(path):
        with open(path, "wb") as o:
            o.write(open(stimulus(first), "rb").read())
            o.write(b"\0\0" * int(48000 * gap_s))
            o.write(open(stimulus(then), "rb").read())
    return path


def shot(r, name):
    os.makedirs(SHOTS, exist_ok=True)
    out = os.path.join(SHOTS, name + ".png")
    if os.path.exists(out):
        os.remove(out)
    subprocess.run(HMP + ["shot", r.d, out], check=True, stdout=subprocess.DEVNULL)
    return out


def play(r, air, tag, want, shoot_on=None):
    """Play `air` and record every header the DSP makes, in order, until the call screen has gone again.
    want: the list of (MY, suffix) expected, in order. shoot_on: shoot the call screen once the header for this
    MY is up."""
    pc0 = stat_word(r, "pres_calls")[0]
    seen, shotp = [], None
    r.call(air, seconds=0)
    t0 = time.time()
    last_pc = pc0
    while time.time() - t0 < b_cid3c.radio_s(len(want) * 7 + 4):
        pc = stat_word(r, "pres_calls")[0]
        if pc != last_pc:
            h = hdr(r)
            if pc - last_pc > 1:
                seen.append(("?", f"{pc - last_pc - 1} header(s) missed between polls"))
            seen.append(h)
            last_pc = pc
            if shoot_on and h[0] == shoot_on and shotp is None:
                t1 = time.time()
                while time.time() - t1 < b_cid3c.radio_s(2) and not b_cid3c.is_callscreen(b_cid3c.box(r)):
                    time.sleep(0.3)
                time.sleep(b_cid3c.radio_s(0.6))
                shotp = shot(r, f"sfx_{tag}")
        if len(seen) >= len(want) and stat_word(r, "pres_state")[0] == 0:
            break
        time.sleep(0.2)
    r.squelch(False)
    lm = MODES[stat_word(r, "last_mode")[0]] if stat_word(r, "last_mode")[0] < len(MODES) else "?"
    print(f"ROW {tag}: headers {seen} (pres_calls {pc0} -> {last_pc}), last_mode {lm}"
          + (f" | {shotp}" if shotp else ""), flush=True)
    check(seen == want, f"{tag}: headers {seen}, want {want}")
    for my, sfx in seen:
        for mode, call in CALLS.items():
            if my == call:
                check(sfx == mode.upper(), f"{tag}: the {mode.upper()} caller {my} was presented with suffix /{sfx}")
    check(to_main(r, seconds=b_cid3c.radio_s(14)), f"{tag}: back to the main screen")
    return seen, shotp


def colour_pass(r, col):
    M, Y = (CALLS["m17"], "M17"), (CALLS["ysf"], "YSF")
    play(r, stimulus("m17"), f"{col}_m17", [M], shoot_on=M[0])
    play(r, joined(0.0), f"{col}_m17_ysf_b2b", [M, Y], shoot_on=Y[0])
    play(r, joined(2.0), f"{col}_m17_ysf_gap2", [M, Y], shoot_on=Y[0])
    # the order of the 2026-12-20 event: a YSF call, then the hotspot relaying an M17 network burst over RF
    play(r, joined(2.0, "ysf", "m17"), f"{col}_ysf_m17_gap2", [Y, M], shoot_on=M[0])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default="b")
    ap.add_argument("--black-only", action="store_true")
    a = ap.parse_args()
    for m in CALLS:
        stimulus(m)
    r = Radio(os.path.join(FV, "build", "emu", "sfx"), os.path.join(FV, "build", "emu", f"flash.{a.image}.bin"))
    r.start()
    try:
        r.power_on()
        to_dv(r, "boot")
        time.sleep(4)
        b0, t0 = b_dsp.blocks(r), time.time()
        time.sleep(10)
        b_cid3c.RATE[0] = (b_dsp.blocks(r) - b0) / 2000.0 / (time.time() - t0)
        print(f"INFO DSP time / wall time {b_cid3c.RATE[0]:.3f}", flush=True)
        settings(r, frankcfg.build(True, True, 2, 0, 0), frankcfg.ext_defaults())   # Frank on, route Auto
        r.settle()
        colour_pass(r, "black")
        if not a.black_only:
            set_bg(r, True)
            colour_pass(r, "white")
            set_bg(r, False)                                         # leave the emulator flash as found (black)
    finally:
        r.stop()
    print("b_sfx: " + ("ALL PASS" if not fails else f"{len(fails)} FAILED: {fails}"), flush=True)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
