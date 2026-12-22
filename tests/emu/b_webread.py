#!/usr/bin/env python3
"""b_webread.py - the install wizard's read path (tools/fvread.py, docs/WIZARD.md W2) against an emulated radio.

    BEMU_IMG=/tmp/somewhere python3 tests/emu/b_webread.py [--flash build/emu/flash.bcat.bin]

The web page runs tools/fvread.py under Pyodide over WebSerial; this runs the same file over the emulator's USB CAT
socket, and checks what it decodes against the emulated store itself (QEMU pmemsave of the RAM copy at 0xC0C00000),
decoded independently with fvmenu / frankcfg / fvfav. Read only: it sends nothing but allow-listed reads, and the
store must be byte-for-byte the same before and after.

 R1 ID / FK answer: model TH-D74, Frank present
 R2 every panel value equals the store's own bytes (Menu 610 entry, call, memo; DMR / P25 / NXDN ids; slot; rx/tx;
    favourites)
 R3 every command sent is in READ_ONLY, and the store did not change
 R4 the gate then SEEDS the store itself (its own unguarded fvmenu / fvfav writes, the way b_storemap.py S3/S4 do:
    Menu 610 entry 2 = N0CALL /D74 selected, DMR 3112345, slot 1, Frank TX off, NXDN 12345, three favourites) and
    R1-R3 run again, now with every panel row holding a value, each also checked against the value seeded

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
import frankcfg  # noqa: E402
import fvfav  # noqa: E402
import fvmenu  # noqa: E402
import fvread  # noqa: E402

CAT_PORT = 5587                        # its own: not 1234 (IC-705), 1275 (gdb), nor 5578-5586 (other gates)
STORE, STORE_LEN = 0xC0C00000, 0x50000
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


def read_and_check(r, label):
    s0 = store(r, "s0_%s.bin" % label)
    rad = fkcat.Radio("127.0.0.1:%d" % CAT_PORT)
    rad.drain()
    t0 = time.time()
    try:
        d = fvread.read_radio(rad)
    except fvread.ReadError as e:
        check(False, "R1 read: %s: %s" % (e.kind, e))
        return None
    dt = time.time() - t0
    sent = [b.decode("latin-1").strip() for b in rad.s.sent]
    rad.close()
    print(fvread.describe(d))
    check(d["model"] == "TH-D74" and d["frank"]["module"], "R1 ID %s, FK %s (%.1f s for the whole read)"
          % (d["model"], d["frank"], dt))

    sel = s0[fvmenu.MYCALL_SEL]
    _, ents = fvmenu.mycall_decode(s0[fvmenu.MYCALL_SEL:fvmenu.MYCALL_SEL + fvread.MYCALL_AREA])
    check(d["mycall"]["selected"] == sel + 1 and (d["mycall"]["call"], d["mycall"]["memo"]) == ents[sel],
          "R2 Menu 610: entry %d %r == store" % (sel + 1, ents[sel]))
    v1 = frankcfg.parse(s0[0xFF0:0x1000])
    if v1 and v1["check_ok"]:
        check((d["dmr_id"] or 0, d["slot"], d["rx"], d["tx"]) == (v1["id"], v1["slot"], v1["rx"], v1["tx"]),
              "R2 DMR id %s, slot %s, rx %s, tx %s == store" % (d["dmr_id"], d["slot"], d["rx"], d["tx"]))
    else:
        check(d["v1"] != "valid", "R2 v1 block not valid in the store, and the read says %s" % d["v1"])
    ext = s0[0xFA0:0xFF0]
    if frankcfg.ext_ok(ext):
        e = frankcfg.parse_ext(ext)
        check((d["p25_id"] or 0, d["nxdn_id"] or 0) == (e["p25_id"], e["nxdn_id"]),
              "R2 P25 id %s, NXDN id %s == store" % (d["p25_id"], d["nxdn_id"]))
    else:
        check(d["ext"] != "valid", "R2 extension not valid in the store, and the read says %s" % d["ext"])
    favs = [f.row() for f in fvfav.decode(s0[0xF00:0xFA0])]
    check([f["row"] for f in d["favourites"]] == favs, "R2 favourites %s == store" % favs)

    bad = [c for c in sent if not fvread.allowed(c)]
    check(sent and not bad, "R3 %d commands sent, all allowed reads %s" % (len(sent), bad))
    s1 = store(r, "s1_%s.bin" % label)
    moved = [i for i in range(STORE_LEN) if s0[i] != s1[i]]
    mine = [i for i in moved if fvmenu.MYCALL_SEL <= i < fvmenu.MYCALL_SEL + fvread.MYCALL_AREA or 0xF00 <= i < 0x1000]
    check(not mine, "R3 nothing the read covers moved in the store (%s); elsewhere %d byte(s) moved on their own %s"
          % ([hex(i) for i in mine[:8]], len(moved), [hex(i) for i in moved[:8]]))
    return d


def seed():
    """The gate's own setup writes, NOT the read path: an unguarded Radio, compare-and-swap, safe order."""
    rad = fkcat.Radio("127.0.0.1:%d" % CAT_PORT)
    rad.drain()
    st = fvmenu.Store(rad)
    steps = fvmenu.plan_mycall(st.read(fvmenu.MYCALL_SEL, fvread.MYCALL_AREA), "N0CALL", "D74", 1)
    steps += fvmenu.plan_v1(st.read(fvmenu.FRANK_V1, 16), frankcfg.build(True, False, 1, 0, 3112345))
    e = frankcfg.parse_ext(frankcfg.ext_defaults())
    e.update(nxdn_id=12345, p25_id=0)
    steps += fvmenu.plan_ext(st.read(fvmenu.FRANK_EXT, frankcfg.EXT_LEN), frankcfg.build_ext(e))
    favs = fvfav.encode([fvfav.Fav("DMR", 3100, "USA"), fvfav.Fav("YSF", 21), fvfav.Fav("M17", "M17-USA")])
    steps += [(fvfav.OFF + i, v) for i, v in fvfav.plan(st.read(fvfav.OFF, fvfav.LEN), favs)]
    t0 = time.time()
    rc = fvmenu.apply(st, steps)
    rad.close()
    check(rc == 0, "R4 seeded %d byte(s) by FK P in %.0f s" % (len(steps), time.time() - t0))


def run(r):
    read_and_check(r, "blank")
    seed()
    time.sleep(3)
    d = read_and_check(r, "seeded")
    if d is None:
        return
    got = (d["mycall"]["selected"], d["mycall"]["call"], d["mycall"]["memo"], d["dmr_id"], d["slot"], d["rx"],
           d["tx"], d["p25_id_used"], d["nxdn_id"], [f["row"] for f in d["favourites"]])
    want = (2, "N0CALL", "D74", 3112345, 1, True, False, 3112345, 12345, ["*BM 3100 USA", "*YSF21", "*M17 M17-USA"])
    check(got == want, "R4 the read shows what was seeded: %s" % (got,))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--flash", default=os.path.join(FV, "build", "emu", "flash.bcat.bin"))
    ap.add_argument("--dir", default=os.path.join(FV, "build", "emu", "bwebread"))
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
