#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""b_usbch.py - wizard step 7's Write over USB (web/py/fvusbch.py, the code the page's worker runs) over the
emulated USB CAT, end to end. Same steps as b_fvstore.py, but the plan is the one the PAGE builds: fvusbch.plan
reads channels 500-999 + group names (twice) and plans from a CSV with fvchan.web; fvusbch.write writes it.

    BEMU_IMG=build/<new empty dir> python3 tests/emu/b_usbch.py [--dir build/emu/usbch_N] [--flash F]

  U1 plan: no FK P; every write inside 500-999 / groups 0-29; dump == RAM store
  U2 write (fvusbch.write); read-back ok; whole store differs from before only at planned bytes
  U3 power cycle: store holds every planned byte; channels 500.. recall; key the TG3101 CC1 TS1 one, decode
  U4 undo (fvusbch.write revert); whole store == before at every planned byte, nothing else touched
"""
import argparse
import json
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "web", "py"))
from bemu import Radio, FV, mic48, qemu_count  # noqa: E402
import b_gate  # noqa: E402
from b_gate import sent  # noqa: E402
from b_picker import to_dv  # noqa: E402
from b_menu import enter_settings  # noqa: E402
from b_install import poke, region  # noqa: E402
import fvmenu  # noqa: E402
import fvd74  # noqa: E402
import fvstore  # noqa: E402
import fvchan  # noqa: E402
import fvusbch  # noqa: E402

CAT_PORT = 5591                        # its own: not 1234, 1275, nor 5578-5589 (other gates)
STORE = 0xC0C00000
CSV = ("Name,RX MHz,TX MHz,Mode,Colour Code,Slot,Talkgroup,Call Type,Group,Group Name,Tone TX,Tone RX\r\n"
       "US DMR 3101,442.075,447.075,DMR,1,1,3101,Group,20,USB GATE,,\r\n"
       "US Parrot,442.075,447.075,DMR,1,2,9990,Private,20,USB GATE,,\r\n")
REQ = json.dumps({"files": {"usb.csv": CSV}, "overwrite": True, "merge": {"USB GATE": 20}})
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
    for _ in range(40):
        if r.band(0)["mem"] == n:
            break
        r.keys("UP")
        time.sleep(3)
    r.settle()
    r.shot(f"us_{n}_{tag}")
    return r.band(0)["mem"] == n


def link():
    return "127.0.0.1:%d" % CAT_PORT


def wait_host(deadline=1800):
    t0 = time.time()
    while qemu_count() >= 2:
        if time.time() - t0 > deadline:
            raise SystemExit("b_usbch: two TH-D74 QEMUs still running after 30 min; not started")
        print("waiting for a free emulator slot", flush=True)
        time.sleep(30)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.join(FV, "build", "emu", "usbch"))
    ap.add_argument("--flash", default=os.path.join(FV, "build", "emu", "flash.bcat.bin"))
    a = ap.parse_args()
    work = os.path.join(a.dir, "files")
    os.makedirs(work, exist_ok=True)
    say = lambda *x: print(*x, flush=True)
    wait_host()
    r = Radio(a.dir, a.flash, cat=CAT_PORT)
    r.start()
    try:
        r.power_on()
        time.sleep(8)
        to_dv(r, "us")
        enter_settings(r, "")
        area = bytearray(region(r, fvmenu.MYCALL_SEL, fvd74.MYCALL_AREA))
        for off, b in fvmenu.plan_mycall(bytes(area), "N0CALL", "", 0):
            area[off - fvmenu.MYCALL_SEL] = b
        poke(r, fvmenu.MYCALL_SEL, bytes(area))
        time.sleep(15)
        before = whole(r)
        t0 = time.time()
        res = json.loads(fvusbch.plan(link(), REQ, log=say, out_path=os.path.join(work, "o.d74")))
        check(res["ok"], f"U1 plan ok: {res.get('writes')} writes, est {res.get('seconds')} s, read "
              f"{res.get('read')} in {time.time() - t0:.0f} s ({res.get('message', '')})")
        pl = res["plan"]
        json.dump(pl, open(os.path.join(work, "plan.json"), "w"))
        ok = fvstore.allowed_offsets(range(500, 1000), range(30))
        check(all(o in ok for o, _, _ in pl["writes"]) and all(before[o] == c for o, c, _ in pl["writes"]),
              "U1 every write inside 500-999 / groups 0-29, old values == RAM store")
        chans = res["changed"]
        check(chans == [500, 501] and res["groups"] == [20], f"U1 channels {chans}, groups {res['groups']}")
        w = json.loads(fvusbch.write(link(), json.dumps(pl), journal=os.path.join(work, "j1")))
        say(f"RATE {w.get('sent')} FK P in {w.get('seconds', 0):.1f} s, lost {w.get('lost')}")
        check(w["ok"] and w["kind"] == "done", f"U2 write {w.get('sent')} bytes, read-back matches ({w.get('message', '')})")
        after = whole(r)
        planned = {o for o, _, _ in pl["writes"]}
        stray = [o for o in range(fvchan.STORE_LEN) if after[o] != before[o] and o not in planned]
        check(not stray and all(after[o] == b for o, _, b in pl["writes"]),
              f"U2 store == plan, nothing else moved ({len(stray)} stray)")
        time.sleep(15)
    finally:
        r.stop()
    keep = os.path.join(a.dir, "cycle_src.bin")
    shutil.copy(os.path.join(a.dir, "flash.bin"), keep)
    wait_host()
    r = Radio(a.dir + "_cold", keep, cat=CAT_PORT)
    r.start()
    try:
        r.power_on()
        time.sleep(8)
        to_dv(r, "us2")
        cold = whole(r)
        check(all(cold[o] == b for o, _, b in pl["writes"]), "U3 after a power cycle the store holds every planned byte")
        for n in chans:
            check(recall(r, n, "cold"), f"U3 after power cycle: channel {n} recalls (band {r.band(0)})")
        recall(r, 500, "cold_tx")
        out, hr, dl, pb = sent(r, "us_tx_cold", mic48())
        m = re.search(r"\[(\w+)\] id: src (\d+) dst (\d+) \((\w+)\)\s+calls\s+->\s+cc (\d+)", out)
        stt = r.fv_stat(96)
        on = f"{m.group(1)} TG{m.group(3)} ({m.group(4)}) CC{m.group(5)} TS{stt[55]}" if m else "NO DECODE"
        check(bool(m) and m.group(1) == "DMR" and m.group(3) == "3101" and m.group(5) == "1" and stt[55] == 1,
              f"U3 key channel 500 (TG3101 CC1 TS1) after the power cycle: on the air {on}")
        time.sleep(5)
        pre = whole(r)
        u = json.loads(fvusbch.write(link(), json.dumps(pl), revert=True, journal=os.path.join(work, "j2")))
        check(u["ok"], f"U4 undo {u.get('sent')} writes, read-back matches ({u.get('message', '')})")
        fin = whole(r)
        check(all(fin[o] == c for o, c, _ in pl["writes"]), "U4 every planned byte back to its old value")
        diff = [o for o in range(fvchan.STORE_LEN) if fin[o] != pre[o] and o not in planned]
        check(not diff, f"U4 undo touched nothing else ({len(diff)})")
    finally:
        r.stop()
    print("==== b_usbch")
    for l in rows:
        print(l)
    print(f"b_usbch: {'ALL PASS' if not fails else str(len(fails)) + ' FAILED'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
