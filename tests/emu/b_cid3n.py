#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""b_cid3n.py - caller ID for NXDN (2026-12-22): the caller's CALL SIGN in MY on the stock call screen, and the
caller's COUNTRY in the flag box afterwards, both from the NXDN table (docs/CALLERID.md section 6.2).

The image is the emulator's CW receiver build (`make build/emu/flash.cwrx.bin`), whose ARM patch carries the NXDN
table generated from the SYNTHETIC tests/data/nxdn_fixture.csv: 12346 = N0NXA (United States), 12347 = N0NXB
(Germany), 12348 = N0NXC (United Kingdom, letters); 12345 is not in it. A personal image carries its builder's own
RadioID nxdn.csv instead; the code is the same.

Rows, on Menu 906 Black and White:
  * NXDN from 12346 -> MY = N0NXA; one answer, found, under the NXDN key (src/fv_csb.h fvs_csb_key); the US flag;
  * NXDN from 12347 -> MY = N0NXB; the German flag;
  * NXDN from 12348 -> MY = N0NXC; the letters GB (Black only);
  * NXDN from 12345 -> MY = the number; one answer, none found; no flag (Black only);
  * P25 from 12346 (the same NUMBER in the DMR/P25 numbering, not in that table) -> MY = the number, an answer
    under the bare id: the NXDN registry never leaks into P25 (Black only).
Every row reads MY from fv_stat.hdr (the header the DSP sent), screenshots the stock call screen (cid3n_*, TH-D74
journey images) and crops its station lines 4x into docs/journey/img/.

    python3 tests/emu/b_cid3n.py [--image cwrx|b]
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from bemu import Radio, FV  # noqa: E402
import b_dsp  # noqa: E402
from b_badge import settings, to_dv, check, fails  # noqa: E402
from b_cid3a import set_bg  # noqa: E402
import b_cid3c  # noqa: E402
import b_cid3d  # noqa: E402
from b_cid3d import present, csb, CSB_MAGIC, stimulus  # noqa: E402
import frankcfg  # noqa: E402

NXDN = 0x01000000                                               # src/fv_csb.h FVS_CSB_NXDN
say = b_cid3d.say


def flag_row(r, iso, tag):
    if iso is None:
        b_cid3c.blank(r, f"{tag}: no flag", limit=b_cid3c.radio_s(4))
        say(f"ROW {tag}: no flag")
        return
    if b_cid3c.wait_flag(r, iso, f"{tag}: the {iso} flag after the call"):
        say(f"ROW {tag}: {iso} in the box after the call")


def nxdn_row(r, col, rid, want, iso, found):
    tag = f"{col} NXDN {rid}"
    my, dp = present(r, "nxdn", rid, tag, want, shoot=f"cid3n_{col}_{rid}")
    b = csb(r)
    check(b["id"] == (rid | NXDN), f"{tag}: the block answers the NXDN key {rid | NXDN:#x} ({b['id']:#x})")
    check(dp == (0x10001 if found else 0x1) or (dp == 0 and b["id"] == (rid | NXDN)),
          f"{tag}: one answer, {'found' if found else 'none found'} (cs_pub +{dp:#x})")
    flag_row(r, iso, tag)
    b_cid3c.wait_quiet(r)


def colour_pass(r, col):
    white = col == "white"
    nxdn_row(r, col, 12346, "N0NXA", "US", True)
    nxdn_row(r, col, 12347, "N0NXB", "DE", True)
    if white:
        return
    nxdn_row(r, col, 12348, "N0NXC", "GB", True)
    nxdn_row(r, col, 12345, "12345", None, False)
    tag = f"{col} P25 12346"
    my, dp = present(r, "p25", 12346, tag, "12346", shoot=f"cid3n_{col}_p25_12346")
    b = csb(r)
    check(b["id"] == 12346 and b["call"] == "" and dp == 0x1,
          f"{tag}: answered under the bare id, none found - the NXDN registry is not consulted ({b}, +{dp:#x})")
    b_cid3c.wait_quiet(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default="cwrx")
    a = ap.parse_args()
    for m, i in (("nxdn", 12345), ("nxdn", 12346), ("nxdn", 12347), ("nxdn", 12348), ("p25", 12346)):
        stimulus(m, i)
    r = Radio(os.path.join(FV, "build", "emu", "cid3n"), os.path.join(FV, "build", "emu", f"flash.{a.image}.bin"))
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
    say("b_cid3n: " + ("ALL PASS" if not fails else f"{len(fails)} FAILED: {fails}"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
