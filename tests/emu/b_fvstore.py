#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""b_fvstore.py - tools/fvstore.py over the emulated USB CAT (FK G / FK P), end to end.

    BEMU_IMG=build/<new empty dir> python3 tests/emu/b_fvstore.py [--dir build/emu/fvstore_N]

  S1 dump channels 0-29 + group names twice-read (timed: FK G rate); the first 4 empty channels are the range
  S2 edit: Frank DMR (TG3101 DMR1C1), Frank YSF (YSF0), FM repeater 146.94 -0.6 tone 100.0, D-STAR DV
     (N0RPTX B / N0RPTX G), all group 20, group 20 named "FVSTORE GATE"; plan; apply (timed: FK P rate)
  S3 dump again == new.bin; the whole store (HMP read of the RAM copy) differs from before only at planned bytes
  S4 INFO: recall WITHOUT a power cycle (screenshot fs_<n>_hot); run 2 measured 0/4 (MR list built at boot)
  S5 power cycle (a new QEMU on the flash the first one wrote): store still == new; recall + screenshot fs_<n>_cold;
     key the DMR one (DMR1C1 TG3101), decode on the air
  S6 revert; dump == the original dump; whole store == before
USB on: flash.bcat.bin, cat=CAT_PORT.
"""
import argparse
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "web", "py"))
from bemu import Radio, FV, mic48  # noqa: E402
import b_gate  # noqa: E402
from b_gate import sent  # noqa: E402
from b_picker import to_dv  # noqa: E402
from b_menu import enter_settings  # noqa: E402
from b_install import poke, region  # noqa: E402
import fvmenu  # noqa: E402
import fvd74  # noqa: E402
import fvstore  # noqa: E402
import fvchan  # noqa: E402

CAT_PORT = 5589                        # its own: not 1234 (IC-705), 1275 (gdb), nor 5578-5588 (other gates)
STORE = 0xC0C00000
GROUP, GNAME = 20, "FVSTORE GATE"
CHIRP = ("Location,Name,Frequency,Duplex,Offset,Tone,rToneFreq,cToneFreq,DtcsCode,DtcsPolarity,RxDtcsCode,CrossMode,"
         "Mode,TStep,Skip,Power,Comment,URCALL,RPT1CALL,RPT2CALL,DVCODE\n"
         "2,FS FM RPT,146.940000,-,0.600000,Tone,100.0,88.5,023,NN,023,Tone->Tone,FM,5.00,,50W,,,,,\n"
         "3,FS DSTAR,145.380000,-,0.600000,,88.5,88.5,023,NN,023,Tone->Tone,DV,5.00,,50W,,CQCQCQ,N0RPTX B,N0RPTX G,\n")
FRANK = ("Group,Name,Sub Name,Route,Frequency,Shift,Offset,Destination\n"
         "BM,FS DMR,BM,DMR1C1,442.075,+,5,TG3101\nFusion,FS YSF,Fusion,YSF0,145.21,-,0.6,ALL\n")
fails, rows = b_gate.fails, []


def check(ok, what):
    rows.append(("PASS " if ok else "FAIL ") + what)
    print(rows[-1], flush=True)
    if not ok:
        fails.append(what)


def whole(r):
    out = bytearray()
    for o in range(0, fvchan.STORE_LEN, 0x10000):
        out += bytes(r.mem(STORE + o, 0x10000, "st.bin"))
    return bytes(out)


def recall(r, n, tag):
    r.keys("2")                                            # MR
    time.sleep(3)
    for _ in range(20):
        if r.band(0)["mem"] == n:
            break
        r.keys("UP")
        time.sleep(3)
    r.settle()
    r.shot(f"fs_{n}_{tag}")
    return r.band(0)["mem"] == n


def link():
    return "127.0.0.1:%d" % CAT_PORT


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.join(FV, "build", "emu", "fvstore"))
    a = ap.parse_args()
    work = os.path.join(a.dir, "files")
    os.makedirs(work, exist_ok=True)
    say = lambda *x: print(*x, flush=True)
    rngs = fvstore.channel_dump_ranges(0, 29, True)
    r = Radio(a.dir, os.path.join(FV, "build", "emu", "flash.bcat.bin"), cat=CAT_PORT)
    r.start()
    try:
        r.power_on()
        time.sleep(8)
        to_dv(r, "fs")
        # Frank settings + Menu 610 call, as b_chanimport C1 (run 3: the key-up was refused, ext_ok 0, MY empty).
        # Done BEFORE the 'before' snapshot, so they are not counted as stray writes and survive the power cycle.
        enter_settings(r, "")
        area = bytearray(region(r, fvmenu.MYCALL_SEL, fvd74.MYCALL_AREA))
        for off, b in fvmenu.plan_mycall(bytes(area), "N0CALL", "", 0):
            area[off - fvmenu.MYCALL_SEL] = b
        poke(r, fvmenu.MYCALL_SEL, bytes(area))
        time.sleep(15)                                      # let the store journal reach flash before the cycle
        before = whole(r)
        rad = fvstore.open_radio(link())
        st0, dt, k = fvstore.dump(rad, rngs, log=say)
        rad.close()
        say(f"RATE FK G: {k} windows x2 reads in {dt:.1f} s = {dt / (2 * k):.3f} s per FK G")
        cur = os.path.join(work, "cur.bin")
        fvstore.save(cur, st0, rngs)
        check(all(st0[o] == before[o] for a_, b_ in rngs for o in range(a_, b_)), "S1 FK G dump == RAM store")
        used = {n for n in fvchan.used_channels(bytes(256) + bytes(st0)) if n < 30}
        first = next(n for n in range(26) if all(m not in used for m in range(n, n + 4)))
        say(f"INFO used channels 0-29: {sorted(used)}; range {first}-{first + 3}")
        new, chans, groups, rep = fvstore.edit(st0, CHIRP.replace("\n2,", "\n0,").replace("\n3,", "\n1,"), FRANK,
                                               first=first, group=GROUP, frank_first=first + 2, frank_group=GROUP,
                                               frank_group_name=GNAME)
        check(chans == list(range(first, first + 4)), f"S2 edit placed {chans}")
        pl = fvstore.make_plan(st0, rngs, new, range(first, first + 4), [GROUP])
        pl["channels"] = [first, first + 3]
        newp = os.path.join(work, "new.bin")
        fvstore.save(newp, new, rngs)
        jn = os.path.join(work, "plan.journal")
        res = fvstore.apply(link(), pl, jn, go=True, log=say)
        say(f"RATE FK P: {res['sent']} writes in {res['seconds']:.1f} s = {res['per_write']:.3f} s per FK P, {res['lost']} lost and resent")
        check(res["ok"], f"S2 apply {res['sent']} writes, read-back matches")
        rad = fvstore.open_radio(link())
        st1, _, _ = fvstore.dump(rad, rngs, log=say)
        rad.close()
        check(bytes(st1) == bytes(new), "S3 dump after apply == new.bin")
        after = whole(r)
        planned = {o for o, _, _ in pl["writes"]}
        stray = [o for o in range(fvchan.STORE_LEN) if after[o] != before[o] and o not in planned]
        check(not stray, f"S3 every other store byte unchanged ({len(stray)} stray, first {stray[:4]})")
        hot = [recall(r, n, "hot") for n in chans]
        print(f"INFO S4 without a power cycle MR recalls {sum(hot)}/4 new channels (run 2: 0/4 - the in-use list "
              f"is built at boot; band {r.band(0)})", flush=True)
        time.sleep(5)
    finally:
        r.stop()
    keep = os.path.join(a.dir, "cycle_src.bin")
    shutil.copy(os.path.join(a.dir, "flash.bin"), keep)
    r = Radio(a.dir + "_cold", keep, cat=CAT_PORT)
    r.start()
    try:
        r.power_on()
        time.sleep(8)
        to_dv(r, "fs2")
        cold = whole(r)
        check(all(cold[o] == new[o] for o in planned), "S5 after a power cycle the store holds every planned byte")
        for n in chans:
            check(recall(r, n, "cold"), f"S5 after power cycle: channel {n} recalls (band {r.band(0)})")
        dmr = first + 2
        recall(r, dmr, "cold_tx")
        out, hr, dl, pb = sent(r, "fs_tx_cold", mic48())
        m = re.search(r"\[(\w+)\] id: src (\d+) dst (\d+) \((\w+)\)\s+calls\s+->\s+cc (\d+)", out)
        stt = r.fv_stat(96)
        on = f"{m.group(1)} TG{m.group(3)} ({m.group(4)}) CC{m.group(5)} TS{stt[55]}" if m else "NO DECODE"
        check(bool(m) and m.group(1) == "DMR" and m.group(3) == "3101" and m.group(5) == "1" and stt[55] == 1,
              f"S5 key channel {dmr} (DMR1C1 TG3101) after the power cycle: on the air {on}")
        time.sleep(5)
        pre = whole(r)            # run 4 compared with `cold` (before recall + key-up): 62 bytes the radio's own
        res = fvstore.apply(link(), pl, jn, go=True, log=say, revert=True)   # MR/TX state moved were counted
        check(res["ok"], f"S6 revert {res['sent']} writes, read-back matches")
        rad = fvstore.open_radio(link())
        st2, _, _ = fvstore.dump(rad, rngs, log=say)
        rad.close()
        check(bytes(st2) == bytes(st0), "S6 dump after revert == the original dump")
        fin = whole(r)
        moved = [hex(o) for o in range(fvchan.STORE_LEN) if pre[o] != cold[o]]
        print(f"INFO S5 bytes the radio itself changed during recall + key-up: {len(moved)} {moved[:24]}", flush=True)
        diff = [o for o in range(fvchan.STORE_LEN) if fin[o] != pre[o] and o not in planned]
        check(not diff, f"S6 revert touched nothing else ({len(diff)} {[hex(o) for o in diff[:8]]})")
    finally:
        r.stop()
    print("==== b_fvstore")
    for l in rows:
        print(l)
    print(f"b_fvstore: {'ALL PASS' if not fails else str(len(fails)) + ' FAILED'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
