#!/usr/bin/env python3
"""b_cwpitch.py - CW on band B, step 3: does the pitch setting reach the DSP?

b_cwaudio.py found that in CW mode band B's detector stream (AXR0 slot 1) is **absent** from the speaker:
RMS 1.3e5 against FM's 7.8e8 for the same injected chirp, four orders of magnitude down. So either CW audio
is demodulated somewhere this experiment cannot see, or it arrives on a stream the emulator does not feed.

Menu 170 `Pitch Frequency` is the lever that settles it. A pitch is a BFO offset; if the CW demodulator is
in the DSP, changing the pitch must send the DSP a message. This run changes it and reads the ARM -> DSP
mailbox log around the moment, which costs one emulator session and no disassembly.

    python3 tests/emu/b_cwpitch.py [--suffix S]

Prints the messages seen while the setting was changed, and leaves screenshots of the editor.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bemu import Radio, TH  # noqa: E402
from b_picker import screen  # noqa: E402

AP = argparse.ArgumentParser()
AP.add_argument("--suffix", default="")
# The pitch reaches neither the DSP mailbox nor the shared window, so the next question is whether it
# leaves the ARM at all - over SPI or I2C to the RF board, or to the sub-MPU. Those categories are off
# by default because they are noisy; this is what they are for.
AP.add_argument("--debug", default="dsp,time,speaker")
AP.add_argument("--flash", default=os.path.join(TH, "emu", "build", "flash.k.call.bin"))
A = AP.parse_args()
SUF = ("__" + A.suffix) if A.suffix else ""
RUN = os.path.join(TH, "emu", "run", "cwpitch" + (A.suffix or ""))
LOG = os.path.join(RUN, "qemu.log")
SHARED = 0x80000000          # the ARM/DSP shared window (the volume byte is 0x80000478)
SHARED_LEN = 0x1000
MSG = re.compile(r"^\s*([\d.]+)\s+\[dsp\].*?(type \d+ cmd 0x[0-9a-f]+)")


def marks():
    """Every ARM -> DSP mailbox line in the log so far, as (guest seconds, text)."""
    if not os.path.exists(LOG):
        return []
    out = []
    for line in open(LOG, errors="replace"):
        m = MSG.search(line)
        if m:
            out.append((float(m.group(1)), m.group(2)))
    return out


def since(n):
    seen = marks()[n:]
    from collections import Counter
    return seen, Counter(t for _, t in seen)


def leave(r):
    for _ in range(8):
        s = screen(r)
        if s == 0:
            return True
        r.keys("ENT" if s == 8 else "MENU")
        time.sleep(1.8)
    return False


def main():
    r = Radio(RUN, A.flash, sim=True, card=False, debug=A.debug)
    r.start()
    try:
        r.power_on()
        r.volume(0xC0)
        r.squelch(True, band=1)
        time.sleep(2)
        r.keys("AB")                               # operate band B
        time.sleep(1.5)
        for _ in range(5):                         # FM -> DV -> AM -> LSB -> USB -> CW (b_cw.py)
            r.keys("MODE")
            time.sleep(1.8)
        r.settle()
        r.shot(f"ch37_cwp_cw{SUF}")

        base = len(marks())
        time.sleep(4)
        _, quiet = since(base)
        print(f"  idle in CW, 4 s: {dict(quiet) or 'nothing'}")

        # Menu 170, then step the value down and store it.
        r.keys("MENU")
        time.sleep(2.0)
        for d in "170":
            r.keys(d)
            time.sleep(1.2)
        r.settle()
        r.shot(f"ch37_cwp_170_open{SUF}")
        base = len(marks())
        for _ in range(4):
            r.keys("DOWN")
            time.sleep(1.2)
        r.settle()
        r.shot(f"ch37_cwp_170_down{SUF}")
        seen, edit = since(base)
        print(f"  four DOWN presses in the editor: {dict(edit) or 'nothing'}")

        # Shared RAM before the store. If the pitch reaches the DSP at all and not as a mailbox message, it
        # has to arrive as a word the DSP polls, and the shared window is where every other such word lives
        # (the volume byte is 0x80000478). 800 Hz is 0x320 and 400 Hz is 0x190, so the change is searchable.
        before = r.xp(SHARED, SHARED_LEN)

        base = len(marks())
        nlines = sum(1 for _ in open(LOG, errors="replace")) if os.path.exists(LOG) else 0
        r.keys("ENT")
        time.sleep(3.0)
        seen, store = since(base)
        tail = open(LOG, errors="replace").read().splitlines()[nlines:]
        print(f"  --- every log line while the pitch was stored ({len(tail)}) ---")
        for line in tail[:120]:
            print("      " + line.rstrip())
        print(f"  ENT (store):                     {dict(store) or 'nothing'}")
        for t, m in seen:
            print(f"      {t:8.3f}  {m}")
        after = r.xp(SHARED, SHARED_LEN)
        diff = [i for i in range(SHARED_LEN) if before[i] != after[i]]
        print(f"  shared RAM 0x{SHARED:08X}+0x{SHARED_LEN:X}: {len(diff)} bytes changed")
        for i in diff[:40]:
            print(f"      +0x{i:04X} (0x{SHARED + i:08X})  {before[i]:02X} -> {after[i]:02X}")
        for name, blob in (("before", before), ("after", after)):
            for v, tag in ((800, "800 Hz"), (400, "400 Hz")):
                hit = [i for i in range(SHARED_LEN - 1)
                       if int.from_bytes(blob[i:i + 2], "little") == v]
                print(f"      {name}: {tag} as a 16-bit word at {[hex(SHARED + i) for i in hit][:8]}")

        leave(r)
        r.settle()
        r.shot(f"ch37_cwp_after{SUF}")

        # Control: the same four presses on a setting that is NOT the DSP's business, so "a menu edit always
        # produces a message" cannot be mistaken for "the pitch reaches the DSP". 171 Reverse is a list.
        r.keys("MENU")
        time.sleep(2.0)
        for d in "171":
            r.keys(d)
            time.sleep(1.2)
        base = len(marks())
        r.keys("DOWN")
        time.sleep(1.2)
        r.keys("ENT")
        time.sleep(3.0)
        seen, rev = since(base)
        print(f"  171 Reverse -> Reverse:          {dict(rev) or 'nothing'}")
        for t, m in seen:
            print(f"      {t:8.3f}  {m}")
        r.settle()
        r.shot(f"ch37_cwp_171{SUF}")
        leave(r)
    finally:
        r.stop()


if __name__ == "__main__":
    main()
