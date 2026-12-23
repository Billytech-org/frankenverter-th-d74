#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""b_cid3p.py - the caller's country from the CALL-SIGN PREFIX (2026-12-23) for YSF and M17 calls, which carry the
caller's call sign and no id number (docs/CALLERID.md section 6.3, arm/patch/fv_pfx.h, tools/fvpfx.py).

The stimuli are synthetic air files made by build/fv_host with FV_TX_CALL set; no RadioID data is involved, so
the image can be either emulator build (`make build/emu/flash.cwrx.bin`, default, or flash.b.bin).

Rows, on Menu 906 Black and White:
  * YSF from N0PFXX  -> MY N0PFXX, then the US flag in the box;
  * YSF from DL1PFXX -> the German flag;
  * M17 from G4PFXX  -> the letters GB (a Union canton is refused as a glyph);
  * M17 from VK2PFXX -> the letters AU;
and on Black only:
  * YSF from DL/N0PFXX (portable in Germany) -> DE: the leading prefix wins over the US call;
  * M17 from N0PFXX/MM (maritime mobile)     -> no flag;
  * YSF from 3112345 (a DMR id relayed into a YSF field) -> no flag.
Every row reads MY from fv_stat.hdr, screenshots the stock call screen (cid3p_*, TH-D74 journey images) and crops
the flag box 4x into docs/journey/img/.

    python3 tests/emu/b_cid3p.py [--image cwrx|b]
"""
import argparse
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from bemu import Radio, FV  # noqa: E402
import b_dsp  # noqa: E402
from b_badge import settings, to_dv, to_main, check, fails  # noqa: E402
from b_cid3a import set_bg  # noqa: E402
import b_cid3c  # noqa: E402
import b_cid3d  # noqa: E402
from b_cid3d import present  # noqa: E402
import frankcfg  # noqa: E402
import fvpfx  # noqa: E402

ST = os.path.join(FV, "build", "st")
say = b_cid3d.say


def stimulus(mode, call):
    path = os.path.join(ST, f"{mode.upper()}_pfx_{call.replace('/', '_')}.pcm")
    if not os.path.exists(path):
        mic = os.path.join(ST, "mic48_4s.pcm")
        if not os.path.exists(mic):
            with open(os.path.join(ST, "mic48.pcm"), "rb") as f, open(mic, "wb") as o:
                o.write(f.read(48000 * 2 * 4))
        subprocess.run([os.path.join(FV, "build", "fv_host"), "tx", mode, mic, path], check=True,
                       env=dict(os.environ, FV_TX_CALL=call), stdout=subprocess.DEVNULL)
    return path


b_cid3d.stimulus = stimulus                                     # present() plays these: (mode, call) not (mode, id)


def pfx_row(r, col, mode, call, iso):
    tag = f"{col} {mode.upper()} {call}"
    check(fvpfx.resolve(call) == iso, f"{tag}: tools/fvpfx.py resolves {call} to {fvpfx.resolve(call)}, want {iso}")
    name = f"cid3p_{col}_{mode}_{call.replace('/', '_').lower()}"
    present(r, mode, call, tag, call[:8], shoot=name)
    # On White the stock call screen can still be up, or up again, after present() closed it (2026-12-23: the
    # box then holds the call screen's green for the whole wait, and the flag correctly stays under it). Close it
    # again before judging the box: the flag's own rule is that the call screen owns the box.
    for _ in range(3):
        if not b_cid3c.is_callscreen(b_cid3c.box(r)):
            break
        say(f"INFO {tag}: the call screen is up again; closing it")
        to_main(r, seconds=b_cid3c.radio_s(14))
    if iso is None:
        b_cid3c.blank(r, f"{tag}: no flag", limit=b_cid3c.radio_s(4))
        say(f"ROW {tag}: no flag")
    elif b_cid3c.wait_flag(r, iso, f"{tag}: {iso} after the call", limit=b_cid3c.radio_s(8)):
        b_cid3c.row(r, name + "_box", f"{call} -> {iso}")
        say(f"ROW {tag}: {iso} in the box after the call")
    b_cid3c.wait_quiet(r)


def colour_pass(r, col):
    pfx_row(r, col, "ysf", "N0PFXX", "US")
    pfx_row(r, col, "ysf", "DL1PFXX", "DE")
    pfx_row(r, col, "m17", "G4PFXX", "GB")
    pfx_row(r, col, "m17", "VK2PFXX", "AU")
    if col == "white":
        return
    pfx_row(r, col, "ysf", "DL/N0PFXX", "DE")
    pfx_row(r, col, "m17", "N0PFXX/MM", None)
    pfx_row(r, col, "ysf", "3112345", None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default="cwrx")
    a = ap.parse_args()
    for m, c in (("ysf", "N0PFXX"), ("ysf", "DL1PFXX"), ("m17", "G4PFXX"), ("m17", "VK2PFXX"), ("ysf", "DL/N0PFXX"),
                 ("m17", "N0PFXX/MM"), ("ysf", "3112345")):
        stimulus(m, c)
    r = Radio(os.path.join(FV, "build", "emu", "cid3p"), os.path.join(FV, "build", "emu", f"flash.{a.image}.bin"))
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
        b_cid3c.blank(r, "boot: box blank before any call")
        colour_pass(r, "black")
        set_bg(r, True)
        colour_pass(r, "white")
        set_bg(r, False)                                         # leave the emulator flash as found (black)
        a_ = r.astat()
        say(f"INFO astat flag_draws {a_['flag_draws']} flag_posts {a_['flag_posts']}")
        for t in (6, 0x10, 0xF):
            m = r.stack_margin(t)
            check(m >= 256, f"stack of task {t:#x}: {m} bytes never touched")
    finally:
        r.stop()
    say("b_cid3p: " + ("ALL PASS" if not fails else f"{len(fails)} FAILED: {fails}"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
