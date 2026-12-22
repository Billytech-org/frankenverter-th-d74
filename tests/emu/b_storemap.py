#!/usr/bin/env python3
"""b_storemap.py - the install wizard's store map (docs/WIZARD.md, "Store map for the wizard (W1)"), on an emulated
radio.

    BEMU_IMG=/tmp/somewhere python3 tests/emu/b_storemap.py [--flash build/emu/flash.bcat.bin] [--tag T]

What it establishes, each from the radio's own behaviour rather than from the source:

 S1 Menu 610 My Callsign lives at 0x002B0: one selection byte, then six 12-byte entries (call sign 8, memo 4, NUL
    padded). Found by editing entry 2 through the radio's own editor and diffing the whole 0x50000-byte store.
 S2 The selected entry is what goes on the air: the D-STAR header's MY field after a key-up.
 S3 The same bytes written over USB (tools/fvmenu.py plan_mycall, FK P) are in force at the NEXT key-up, no restart.
 S4 Frank's v1 block written over USB in plan_v1's order reads back valid and the DSP takes it (fv_pub set_state 1).
 S5 Menu 999 Full Reset clears every Menu 610 entry and leaves Frank's favourites, extension and v1 block alone.
    "Are you sure?" is confirmed by a short [A/B] (its OK label), not ENT. The emulator then does not restart by
    itself and the screen does not change, which is why docs/LESSONS.md recorded that nothing confirmed it; but
    store byte 0 goes 0x04 -> 0xFF (the store marked for re-initialisation) and the DSP is put in reset, and the
    reset is carried out at the next boot, which this gate supplies with a machine reset.

The Frank menu items themselves (650-691) are covered by tests/emu/b_menu.py rows M3-M17; they are not repeated here.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from bemu import Radio, FV  # noqa: E402
import b_menu  # noqa: E402
import fkcat  # noqa: E402
import frankcfg  # noqa: E402
import fvmenu  # noqa: E402

CAT_PORT = 5585                        # its own: 5578/5579/5581-5584 are other gates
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
    r.cmd(f"pmemsave 0x{STORE:X} 0x{STORE_LEN:X} {name}")     # relative: QEMU runs in the run directory
    time.sleep(0.5)
    return open(p, "rb").read()


def runs(a, b):
    out, i = [], 0
    while i < len(a):
        if a[i] != b[i]:
            j = i
            while j < len(a) and a[j] != b[j]:
                j += 1
            out.append((i, b[i:j]))
            i = j
        else:
            i += 1
    return out


def typed(r, text):
    """The stock editor: Clear, then insert left to right (b_menu.type_value's rules, call-sign key rows)."""
    b_menu.type_value(r, text, rows=b_menu.ROWS_CALL)


def key_up_my(r):
    r.ptt(True)
    time.sleep(4)
    my = r.header()["my"]
    r.ptt(False)
    time.sleep(3)
    return my


def run(r, tag):
    area = lambda s: s[fvmenu.MYCALL_SEL:fvmenu.MYCALL_SEL + 1 + 72]

    # ---- S1: Menu 610 through the radio's own editor
    s0 = store(r, "s0.bin")
    b_menu.menu(r, "6", "1", "0", shot=f"w1_610_list{tag}")
    r.keys("DOWN")                                          # entry 2
    time.sleep(1)
    r.keys("AB")                                            # Edit
    time.sleep(1.5)
    typed(r, "N0QZ")
    r.keys("ENT")                                           # call sign stored; the memo field opens
    time.sleep(2)
    typed(r, "74")
    r.keys("ENT")
    time.sleep(2)
    r.shot(f"w1_610_edited{tag}")
    s1 = store(r, "s1.bin")
    moved = [(o, d) for o, d in runs(s0, s1) if o != 0x38C]   # 0x38C is the saved menu index (B14)
    check(moved == [(0x2BD, b"N0QZ"), (0x2C5, b"74")],
          "S1 entry 2 = store 0x2BD call / 0x2C5 memo, nothing else moved: %s" % [(hex(o), d) for o, d in moved])
    r.keys("ENT")                                           # select entry 2
    time.sleep(2)
    s2 = store(r, "s2.bin")
    check([o for o, _ in runs(s1, s2) if o != 0x38C] == [0x2B0] and s2[0x2B0] == 1,
          "S1 ENT on the list selects: store 0x2B0 = %d (0-based)" % s2[0x2B0])
    b_menu.leave_menu(r)

    # ---- S2: the selection is what goes on the air
    # DV with no Frank route (Auto: route byte 0 = 1, measured 2026-12-21): the key-up is plain D-STAR. MODE walks
    # FM -> (DR) -> Auto -> DMR ... M17 -> FM, so at most one lap finds it.
    for _ in range(10):
        if r.band(0)["class"] == 3 and r.rt()[0] == 1:
            break
        r.keys("MODE")
        time.sleep(2)
    r.settle()
    r.shot(f"w1_dv{tag}")
    check(r.band(0)["class"] == 3, "S2 band A is in DV: %s" % r.band(0))
    my = key_up_my(r)
    check(my == "N0QZ    ", "S2 the key-up's MY is the selected entry: %r" % my)

    # ---- S3: the same over USB, in force at the next key-up
    rad = fkcat.Radio("127.0.0.1:%d" % CAT_PORT)
    rad.drain()
    st = fvmenu.Store(rad)
    cur = st.read(fvmenu.MYCALL_SEL, 73)
    steps = fvmenu.plan_mycall(cur, "N0CALX", "", 0)
    t0 = time.time()
    rc = fvmenu.apply(st, steps)
    dt = time.time() - t0
    check(rc == 0, "S3 plan_mycall's %d byte(s) written by FK P, %.1f s" % (len(steps), dt))
    check(dt < 2.0 * len(steps), "S3 FK P replies are accepted (no 3-try timeouts): %.2f s a byte" % (dt / len(steps)))
    sel, ents = fvmenu.mycall_decode(st.read(fvmenu.MYCALL_SEL, 73))
    check(sel == 0 and ents[0] == ("N0CALX", ""), "S3 read back: entry %d %s" % (sel + 1, ents[sel]))
    my = key_up_my(r)
    check(my == "N0CALX  ", "S3 the next key-up carries it, no restart: %r" % my)

    # ---- S4: Frank's v1 block over USB, in plan_v1's order
    v1 = st.read(fvmenu.FRANK_V1, 16)
    old = frankcfg.parse(v1)
    rid = 3112346 if not old or old["id"] != 3112346 else 3112347
    want = frankcfg.build(True, True, 2, 0, rid)
    rc = fvmenu.apply(st, fvmenu.plan_v1(v1, want))
    back = st.read(fvmenu.FRANK_V1, 16)
    check(rc == 0 and back == want, "S4 v1 block written and read back: %s" % back.hex())
    time.sleep(6)
    p = r.pub()
    check(p["set_state"] == 1 and p["tx"] == 1, "S4 the DSP reads it as valid, transmit on: %s" % p)
    rad.close() if hasattr(rad, "close") else None

    # ---- S5: Full Reset
    favs_ext_v1 = bytes(store(r, "s3.bin")[0xF00:0x1000])
    b_menu.menu(r, "9", "9", "9")
    r.keys("DOWN")
    time.sleep(1.2)
    r.keys("DOWN")                                          # VFO, Partial, FULL: the cursor starts on VFO
    time.sleep(1.2)
    r.settle()
    r.shot(f"w1_999_full{tag}")
    r.keys("ENT")
    time.sleep(3)
    r.shot(f"w1_999_sure{tag}")
    r.keys("AB")                                            # OK is a short [A/B]; ENT does nothing here
    time.sleep(10)
    s4 = store(r, "s4.bin")
    check(s4[0] == 0xFF, "S5 the confirm took: store byte 0 = %02X (0x04 before)" % s4[0])
    r.warm_reset(wait=60)
    r.settle()
    r.shot(f"w1_999_after{tag}")
    s5 = store(r, "s5.bin")
    check(area(s5)[1:] == bytes(72), "S5 Full Reset cleared every Menu 610 entry: %s" % (fvmenu.mycall_decode(area(s5)),))
    check(s5[0xF00:0x1000] == favs_ext_v1, "S5 favourites, extension and v1 block (0xF00-0xFFF) kept")
    check(r.pub()["ok"], "S5 the radio boots after the reset")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="")
    ap.add_argument("--flash", default=os.path.join(FV, "build", "emu", "flash.bcat.bin"))
    ap.add_argument("--dir", default=os.path.join(FV, "build", "emu", "bstoremap"))
    a = ap.parse_args()
    tag = ("_" + a.tag) if a.tag else ""
    r = Radio(a.dir + tag, a.flash, cat=CAT_PORT, reboot=True)
    r.start()
    try:
        r.power_on()
        run(r, tag)
    finally:
        r.stop()
    print("\n%d check(s), %d failed" % (checks[0], len(fails)))
    for f in fails:
        print("  FAIL " + f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
