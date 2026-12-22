#!/usr/bin/env python3
"""b_cwpitch_store.py - where Menu 170 `Pitch Frequency` is kept.

`b_cwpitch.py` asked whether changing the pitch sends the DSP anything and found that it does not: neither a
mailbox message nor a word in the shared window. That settled its question and left this one open, and this
one is what the CW decoder actually needs. The decoder's tone filter has to be built for the pitch the
operator has set, and the coefficients are a table on the ARM side (`tools/cwcoef.py`), so the ARM only needs
to READ the setting. It does not need the DSP to hear about it.

So: differential, like chapter 44's channel record. Put band B in CW, snapshot the settings store, change the
pitch from the keypad, snapshot again, and keep the bytes that moved.

    python3 tests/emu/b_cwpitch_store.py [--suffix S]

Two notes paid for on 2026-12-15 and worth keeping attached to any HMP work:

  * `pmemsave` takes a FILENAME but the monitor parses the preceding size as an EXPRESSION, so an absolute
    path makes `0x50000 /tmp/x.bin` a division and the monitor answers "invalid char 't' in expression"
    without writing anything. `bemu.fb_rect` already uses a relative name because QEMU runs in the session
    directory; this does the same.
  * A wrapper that throws away the monitor's reply turns that into "the file is missing" with no reason.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bemu import Radio, TH  # noqa: E402

AP = argparse.ArgumentParser()
AP.add_argument("--suffix", default="")
AP.add_argument("--flash", default=os.path.join(TH, "emu", "build", "flash.k.call.bin"))
AP.add_argument("--debug", default="time")
A = AP.parse_args()
SUF = A.suffix
RUN = os.path.join(TH, "emu", "run", "cwpitch_store" + SUF)

STORE, STORE_LEN = 0xC0C00000, 0x50000


def snapshot(r, name):
    """The whole settings store, through a RELATIVE pmemsave path - see the module docstring."""
    out = r.cmd(f'pmemsave 0x{STORE:08x} 0x{STORE_LEN:x} {name}')
    if "invalid" in out.lower() or "error" in out.lower():
        raise SystemExit(f"pmemsave refused: {out.strip()!r}")
    path = os.path.join(r.d, name)
    for _ in range(60):
        if os.path.exists(path) and os.path.getsize(path) == STORE_LEN:
            return open(path, "rb").read()
        time.sleep(0.5)
    raise SystemExit(f"pmemsave wrote nothing to {path}")


def main():
    r = Radio(RUN, A.flash, sim=True, card=False, debug=A.debug)
    r.start()
    try:
        r.power_on()
        r.volume(0xC0)
        time.sleep(2)
        r.keys("AB")                               # operate band B
        time.sleep(1.5)
        for _ in range(5):                         # FM -> DV -> AM -> LSB -> USB -> CW (b_cw.py)
            r.keys("MODE")
            time.sleep(1.8)
        r.settle()
        r.shot(f"ch37_cwps_cw{SUF}")

        before = snapshot(r, "store_before.bin")
        print(f"  store snapshot: {len(before)} bytes", flush=True)

        r.keys("MENU")
        time.sleep(2.0)
        for d in "170":
            r.keys(d)
            time.sleep(1.2)
        r.settle()
        r.shot(f"ch37_cwps_open{SUF}")

        for _ in range(4):                         # 800 Hz -> 400 Hz, four 100 Hz steps
            r.keys("DOWN")
            time.sleep(1.2)
        r.settle()
        r.shot(f"ch37_cwps_changed{SUF}")
        r.keys("ENT")                              # store it
        time.sleep(2.0)
        r.keys("MENU")                             # and leave, so the store is written
        time.sleep(2.5)
        r.settle()
        r.shot(f"ch37_cwps_after{SUF}")

        after = snapshot(r, "store_after.bin")
        diff = [i for i in range(len(before)) if before[i] != after[i]]
        print(f"\n  {len(diff)} byte(s) of the store changed:", flush=True)
        for off in diff[:40]:
            print("    0x%05X  %02X -> %02X" % (off, before[off], after[off]), flush=True)
        if not diff:
            print("    none - the pitch is not in this store, or it is written later than this snapshot")
        # A pitch of 400 or 800, or an index into 100 Hz steps, is what to look for among those bytes.
        for off in diff[:40]:
            b0, b1 = before[off], after[off]
            if (b0, b1) == (8, 4) or (b0, b1) == (800 & 0xFF, 400 & 0xFF):
                print("    ^ 0x%05X looks like the pitch itself" % off)
    finally:
        r.stop()


if __name__ == "__main__":
    main()
