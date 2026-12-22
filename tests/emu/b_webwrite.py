#!/usr/bin/env python3
"""b_webwrite.py - the install wizard's USB write (tools/fvwrite.py, docs/WIZARD.md W4) against an emulated radio.

    BEMU_IMG=/tmp/somewhere python3 tests/emu/b_webwrite.py [--flash build/emu/flash.bcat.bin]

The web page runs tools/fvwrite.py under Pyodide over WebSerial; this runs the same file over the emulator's USB CAT
socket with synthetic values (N0CALL, DMR 3112345, NXDN 1234, one favourite), through the real FK P path of the
patched firmware, and checks the result against QEMU's own copy of the store (pmemsave of 0xC0C00000).

 X1 setup (the gate's own unguarded writes, not the path under test): Menu 610 entry 1 = N0CALX, selected; the
    Frank blocks and favourites as a full reset leaves them after a pre-Frank restore (0xF00-0xFFF all FF). A
    D-STAR key-up then carries MY = N0CALX.
 X2 plan: reads only (every command in fvread.READ_ONLY), nothing in the store moved, every change old -> new listed.
 X3 execute: every command sent is an allowed read or FK P to an offset of the plan; ok, every byte read back.
 X4 WHOLE-STORE DIFF before -> after: every byte that moved is a planned offset, or one that also moves on its own
    in a control interval of the same length with no write (the clock / saved-menu bytes); no unplanned byte in
    the wizard's regions moved; every planned offset holds its final value.
 X5 tools/fvread.py reads back every entered value; step 8's check (fvwrite.check) is all PASS.
 X6 observable effects, no restart: the next D-STAR key-up's MY field is N0CALL, and the DSP has taken the new v1
    block (fv_pub set_state 1, fv_stat set_id = 3112345 over FK S).
 X7 a second plan for the same values has no steps (nothing to write).

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from bemu import Radio, FV  # noqa: E402
import fkcat  # noqa: E402
import fvmenu  # noqa: E402
import fvread  # noqa: E402
import fvwrite  # noqa: E402

CAT_PORT = 5588                        # its own: not 1234 (IC-705), 1275 (gdb), nor 5578-5587 (other gates)
STORE, STORE_LEN = 0xC0C00000, 0x50000
RAW = {"call": "N0CALL", "memo": None, "entry": None, "dmr_id": "3112345", "p25_id": None, "nxdn_id": "1234",
       "slot": 2, "cc": "1", "favourites": [{"mode": "DMR", "value": "3100", "label": "USA"}]}
fails, checks = [], [0]


def check(c, what):
    checks[0] += 1
    print(("PASS " if c else "FAIL ") + what, flush=True)
    if not c:
        fails.append(what)


def store(r, name):
    p = os.path.join(r.d, name)
    if os.path.exists(p):
        os.remove(p)
    r.cmd(f"pmemsave 0x{STORE:X} 0x{STORE_LEN:X} {name}")
    time.sleep(0.5)
    return open(p, "rb").read()


def moved(a, b):
    return {i for i in range(STORE_LEN) if a[i] != b[i]}


def cat():
    rad = fkcat.Radio("127.0.0.1:%d" % CAT_PORT)
    rad.drain()
    return rad


def to_dv(r):
    """DV with no Frank route (b_storemap.py S2): the key-up is plain D-STAR."""
    for _ in range(10):
        if r.band(0)["class"] == 3 and r.rt()[0] == 1:
            break
        r.keys("MODE")
        time.sleep(2)
    r.settle()


def key_up_my(r):
    r.ptt(True)
    time.sleep(4)
    my = r.header()["my"]
    r.ptt(False)
    time.sleep(3)
    return my


def run(r):
    # ---- X1: setup, the gate's own writes
    rad = cat()
    st = fvmenu.Store(rad)
    steps = fvmenu.plan_mycall(st.read(fvmenu.MYCALL_SEL, 73), "N0CALX", "", 0)
    cur = st.read(0xF00, 0x100)
    steps += [(0xF00 + i, 0xFF) for i in range(0x100) if cur[i] != 0xFF]
    rc = fvmenu.apply(st, sorted(steps, key=lambda s: -s[0]))   # v1 version byte (0xFF2) goes before its check
    rad.close()
    check(rc == 0, "X1 setup: 610 entry 1 = N0CALX, 0xF00-0xFFF blank (%d byte(s))" % len(steps))
    to_dv(r)
    check(r.band(0)["class"] == 3, "X1 band A is in DV: %s" % r.band(0))
    my = key_up_my(r)
    check(my == "N0CALX  ", "X1 the key-up before the write carries MY %r" % my)
    time.sleep(3)

    # ---- control interval: what moves on its own with no write
    c0 = store(r, "c0.bin")
    time.sleep(20)
    c1 = store(r, "c1.bin")
    own = moved(c0, c1)

    # ---- X2: plan
    s0 = store(r, "s0.bin")
    t0 = time.time()
    rad = cat()
    p = fvwrite.plan(rad, RAW)
    sent = [b.decode("latin-1").strip() for b in rad.s.sent]
    rad.close()
    fvwrite.show_plan(p, out=lambda s: print("     " + s))
    check(sent and all(fvread.allowed(c) for c in sent), "X2 the plan sent %d command(s), all allowed reads" % len(sent))
    s_mid = store(r, "s_mid.bin")
    regions = {i for a, n in fvwrite.REGIONS for i in range(a, a + n)}
    check(not (moved(s0, s_mid) & regions), "X2 nothing in the wizard's regions moved while planning")
    fields = {c["field"]: (c["old"], c["new"]) for c in p["changes"]}
    check(fields.get("Menu 610 entry 1 call sign") == ("N0CALX", "N0CALL")
          and fields.get("DMR id (650)") == ("not set", "3112345") and fields.get("NXDN id (670)") == ("none", "1234")
          and fields.get("Favourites") == ("none", "*BM 3100 USA"),
          "X2 the plan lists 610, DMR id, NXDN id and the favourite old -> new (%d changes, %d steps)"
          % (len(p["changes"]), len(p["steps"])))

    # ---- X3: execute
    rad = cat()
    res = fvwrite.execute(rad, p)
    dt = time.time() - t0
    sent = [ln for b in rad.s.sent for ln in b.decode("latin-1").split("\r") if ln]
    rad.close()
    print("     " + res["message"])
    for line in res["state"] or []:
        print("     " + line)
    check(res["ok"], "X3 execute: %s (%d written, %d skipped, %.0f s with the plan)"
          % (res["kind"], res["written"], res["skipped"], dt))
    planned = set(p["offsets"])
    bad = [c for c in sent if not fvread.allowed(c)
           and not (c.startswith("FK P") and int(c[4:9], 16) in planned and len(c) == 13)]
    nput = sum(1 for c in sent if c.startswith("FK P"))
    check(not bad, "X3 %d command(s), %d FK P, every one a read or FK P to a planned offset %s" % (len(sent), nput, bad[:3]))

    # ---- X4: the whole-store diff
    s1 = store(r, "s1.bin")
    diff = moved(s0, s1)
    unplanned = sorted(diff - planned)
    explained = [i for i in unplanned if i in own or i == 0x38C]
    stray = sorted(set(unplanned) - set(explained))
    print("     whole store: %d byte(s) moved, %d planned, %d unplanned of which %d also move on their own %s"
          % (len(diff), len(diff & planned), len(unplanned), len(explained), [hex(i) for i in explained[:8]]))
    check(not stray, "X4 every moved byte is planned or moves on its own anyway: stray %s" % [hex(i) for i in stray[:8]])
    check(not (set(unplanned) & regions), "X4 no unplanned byte in the wizard's regions moved")
    final = {}
    for off, b in p["steps"]:
        final[off] = b
    wrong = [hex(o) for o, b in final.items() if s1[o] != b]
    check(not wrong, "X4 all %d planned offsets hold their final value %s" % (len(final), wrong[:4]))

    # ---- X5: fvread + step 8
    rad = cat()
    d, rows = fvwrite.read_and_check(rad, RAW)
    rad.close()
    for x in rows:
        print("     %s %-34s want %-16s radio %s" % ("PASS" if x["ok"] else "FAIL", x["field"], x["want"], x["got"]))
    check(rows and all(x["ok"] for x in rows), "X5 step 8: %d of %d rows PASS" % (sum(x["ok"] for x in rows), len(rows)))
    check((d["mycall"]["call"], d["dmr_id"], d["nxdn_id"], [f["row"] for f in d["favourites"]])
          == ("N0CALL", 3112345, 1234, ["*BM 3100 USA"]), "X5 fvread: N0CALL, 3112345, NXDN 1234, one favourite")

    # ---- X6: observable effects
    time.sleep(4)
    pub = r.pub()
    rad = cat()
    f = {n: i for n, i, _, _ in fkcat.LAYOUT}
    sid = rad.words(f["set_id"], 1)[0]
    rad.close()
    check(pub["set_state"] == 1 and sid == 3112345, "X6 the DSP took the new block: set_state %d, set_id %d"
          % (pub["set_state"], sid))
    my = key_up_my(r)
    check(my == "N0CALL  ", "X6 the next D-STAR key-up carries MY %r, no restart" % my)

    # ---- X7: nothing left to write
    rad = cat()
    p2 = fvwrite.plan(rad, RAW)
    rad.close()
    check(p2["steps"] == [] and p2["changes"] == [], "X7 a second plan has no steps")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--flash", default=os.path.join(FV, "build", "emu", "flash.bcat.bin"))
    ap.add_argument("--dir", default=os.path.join(FV, "build", "emu", "bwebwrite"))
    a = ap.parse_args()
    r = Radio(a.dir, a.flash, cat=CAT_PORT)
    r.start()
    try:
        r.power_on()
        run(r)
    finally:
        r.stop()
    print("\n%d check(s), %d failed" % (checks[0], len(fails)))
    for f in fails:
        print("  FAIL " + f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
