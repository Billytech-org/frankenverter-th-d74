#!/usr/bin/env python3
"""b_stack.py - how much of task Bb's stack a gated key-up uses.

fv_badge_h4, and so fv_ptt_tick, runs on SYS/BIOS task "Bb" (priority 4), whose stack is 0x400 bytes at
0xC23503BC - and task "Ado", the audio task, owns the 0x400 bytes immediately BELOW it (0xC234FFBC + 0x400 =
0xC23503BC). So anything Bb overruns lands in the audio task's stack, which during a DV key-up is the busiest
task in the radio.

That matters because fv_ptt_tick calls Kenwood's `RX` handler, which allocates a kernel message and posts it to
queue 0x1A. That handler is written to run on task "Com", whose own stack is only 0x200 - so it is not a deep
call in itself - but on Bb it is reached on top of the whole ADC-scan chain rather than from a task entry.

Method: fill the unused low half of Bb's stack with a pattern while the radio is idle, run a gated key-up and let
the dead-man release it, then find the lowest address where the pattern still stands. The difference is the
high-water mark. This project has been here before: the DSP's Idle task had a 0x400 stack that fv_idle_prep had
to widen for exactly this reason.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bemu                                                    # noqa: E402
from b_cat import Cat, CAT_PORT                                 # noqa: E402

BB_BASE, BB_SIZE = 0xC23503BC, 0x400
ADO_BASE, ADO_SIZE = 0xC234FFBC, 0x400
def highwater(r, base, size):
    """The deepest address this task's stack has ever reached, and how many bytes that is.

    Nothing needs to be written first: Kenwood's startup fills every task stack with a byte of its own (Bb's is
    0x0F, Ado's below it is 0x0D), so the untouched part still carries the fill and the first byte that is not
    the fill marks the high-water mark. That is the ordinary SYS/BIOS way to read stack depth, and it is better
    than painting a pattern here - a poke can only be placed where the stack is not currently live, which is
    precisely the part a deep call is about to use."""
    b = r.xp(base, size)
    fill = b[0]
    i = 0
    while i < len(b) and b[i] == fill:
        i += 1
    return base + i, size - i, fill


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="")
    ap.add_argument("--dv", action="store_true", help="key in DV rather than FM")
    a = ap.parse_args()
    FV = bemu.FV
    r = bemu.Radio(os.path.join(FV, "build", "emu", "bstack_" + a.tag),
                   os.path.join(FV, "build", "emu", "flash.bcat.bin"), cat=CAT_PORT)
    r.start()
    try:
        r.power_on()
        c = Cat(CAT_PORT)
        try:
            print("FK:", c.ask("FK"), flush=True)
            if a.dv:
                from b_cat import to_dv
                to_dv(r, "stack test")
            time.sleep(3)

            mark, used, fill = highwater(r, BB_BASE, BB_SIZE)
            print("Bb  idle : fill 0x%02X, deepest %08X, used %d of %d, headroom %d"
                  % (fill, mark, used, BB_SIZE, mark - BB_BASE), flush=True)
            amark, aused, afill = highwater(r, ADO_BASE, ADO_SIZE)
            print("Ado idle : fill 0x%02X, deepest %08X, used %d of %d" % (afill, amark, aused, ADO_SIZE),
                  flush=True)

            print("arm :", c.ask("FK A"), flush=True)
            print("key :", c.ask("FK T", want="FK T"), flush=True)
            t0 = time.time()
            while r.ptt_gate()["key"] and time.time() - t0 < 40:
                time.sleep(0.5)
            print("released after %.1f s, gate now %s" % (time.time() - t0, r.ptt_gate()), flush=True)
            time.sleep(2)

            mark2, used2, _ = highwater(r, BB_BASE, BB_SIZE)
            print("Bb  after: deepest %08X, used %d of %d, headroom %d  (grew %d bytes)"
                  % (mark2, used2, BB_SIZE, mark2 - BB_BASE, used2 - used), flush=True)
            amark2, aused2, _ = highwater(r, ADO_BASE, ADO_SIZE)
            print("Ado after: deepest %08X, used %d of %d" % (amark2, aused2, ADO_SIZE), flush=True)
            if mark2 <= BB_BASE:
                print("OVERRUN  : Bb reached the bottom of its own stack - the next byte down is task Ado's",
                      flush=True)
            else:
                print("VERDICT  : %d bytes of Bb's %d-byte stack still unused at the deepest point"
                      % (mark2 - BB_BASE, BB_SIZE), flush=True)
            print("radio still answers:", bool(c.ask("ID")), flush=True)
        finally:
            c.close()
    finally:
        r.stop()


if __name__ == "__main__":
    sys.exit(main() or 0)
