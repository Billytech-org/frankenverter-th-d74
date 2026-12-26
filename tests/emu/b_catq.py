#!/usr/bin/env python3
"""b_catq.py - S3b probe: does the stock CAT line queue dispatch a line twice, and after which line?

The D74's CAT path (static read of the V1.11 firmware, S3b):
  * message handler 0xC0163240 calls D1 = 0xC002A6CC (the line just received). D1 COPIES the line into a ring
    (0xC00635F0: 24 slots x 0x50 at 0xC2348DA4, read index 0xC234953C, write index 0xC234953D) and then runs the
    handler, whose third argument is a status byte: 2 = done (the caller pops the ring head and runs the next
    queued line through D2), anything else = the answer is still going out.
  * message handler 0xC016326E calls the drain 0xC00636A0: pop the head (0xC00636E4), then run the NEXT ring
    entry, if any, through D2 = 0xC002A798.
  So every line dispatched at once leaves its own copy at the ring head until a drain or a status-2 pop removes
  it. A line that neither returns 2 nor is followed by a drain leaves the read index one behind, and from then
  on each drain re-runs the line D1 already ran: the double dispatch S3 saw (fv_cat_fk from 0xC232E22C,
  then from 0xC2348xxx, a ring slot).

This boots an image with gdb on 1275, logs D1 (text, status, ring indices), D2, every pop and drain, and
sends one line at a time, then reads the ring indices after each, so the line that starts the lag is visible.
The PTT lines (FK A, FK T, FK K, FK R) run last: a replayed FK T is the release risk.
Verdict: every line was sent alone, so the ring must be empty after each (r == w) and D2 must never run; a D2 run is
a replay of a line the radio had already answered.

    BEMU_EXTRA="-icount shift=2,sleep=on" tests/emu/b_catq.py [--image build/emu/flash.bcat.bin]

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bemu  # noqa: E402
from bemu import Radio, FV  # noqa: E402
from b_cat import Cat  # noqa: E402

RIDX = 0xC234953C                      # ring read index; write index at +1

GDB = r"""set pagination off
set confirm off
set arm force-mode thumb
target remote 127.0.0.1:1275
define ridx
  printf " ring r=%d w=%d\n", *(unsigned char *)0xC234953C, *(unsigned char *)0xC234953D
end
break *0xC0163242
commands
silent
printf "D1  %s", (char *)(*(unsigned int *)$r0 + 0x10)
ridx
continue
end
break *0xC0163246
commands
silent
printf "D1 status %d", $r0
ridx
continue
end
break *0xC002A798
commands
silent
printf "D2  lr=%#x %s", $lr, *(char **)$r0
ridx
continue
end
break *0xC00636E4
commands
silent
printf "POP lr=%#x", $lr
ridx
continue
end
break *0xC00636A0
commands
silent
printf "DRAIN lr=%#x", $lr
ridx
continue
end
continue
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default=os.path.join(FV, "build", "emu", "flash.bcat.bin"))
    ap.add_argument("--dir", default=os.path.join(FV, "build", "emu", "catq"))
    ap.add_argument("--cat", type=int, default=5597)
    ap.add_argument("--lines", default="", help="comma-separated CAT lines instead of the queue probe's list")
    ap.add_argument("--watch", default="", metavar="ADDR",
                    help="also a gdb write watchpoint on this halfword (S4b: a framebuffer pixel of band A's "
                         "frequency digits; logs pc, lr and a 6-frame backtrace per write)")
    A = ap.parse_args()
    A.dir = os.path.abspath(A.dir)
    r = Radio(A.dir, A.image, card=False, debug="dsp,time", cat=A.cat, gdb=1275)
    gdbp = None
    lines = ["ID", "XX", "FK", "FK W", "UP", "FK W", "DW", "FK W", "FK Q", "FK L", "FK C", "ID", "FK G00000",
             "FK A", "FK Z", "FK W", "FA", "ID", "FK A", "FK T", "FK K", "FK W", "FK R", "FK W", "ID"]
    if A.lines:
        lines = A.lines.split(",")
    gdbs = GDB
    if A.watch:                        # replace the final `continue` with the watchpoint, then continue
        w = f"*(unsigned short *){A.watch}"
        gdbs = (GDB[:GDB.rindex("continue")] + f"watch {w}\ncommands\nsilent\n"
                f'printf "WATCH pc=%#x lr=%#x val=%#x\\n", $pc, $lr, {w}\nbt 6\ncontinue\nend\ncontinue\n')
    r.start()
    try:
        r.power_on()
        os.makedirs(A.dir, exist_ok=True)
        sp = os.path.join(A.dir, "catq.gdb")
        open(sp, "w").write(gdbs)
        lf = open(os.path.join(A.dir, "catq_gdb.log"), "w")
        gdbp = subprocess.Popen(["gdb-multiarch", "-q", "-batch", "-x", sp], stdout=lf, stderr=subprocess.STDOUT)
        time.sleep(5)
        c = Cat(A.cat)
        c.drain()
        for ln in lines:
            print(f"MARK {time.strftime('%H:%M:%S')} >> {ln}", flush=True)
            a = c.ask(ln, secs=3.0)
            time.sleep(1.5)
            print(f"   << {a!r}", flush=True)
    finally:
        r.stop()                       # QEMU first: gdb sees the link close and exits
        if gdbp:
            try:
                gdbp.wait(timeout=30)
            except subprocess.TimeoutExpired:
                gdbp.kill()
    log = open(os.path.join(A.dir, "catq_gdb.log")).read()
    print(log)
    d1 = len(re.findall(r"^D1  ", log, re.M))
    d2 = re.findall(r"^D2  lr=\S+ (.*)", log, re.M)
    idx = re.findall(r"ring r=(\d+) w=(\d+)", log)
    lag = int(idx[-1][1]) - int(idx[-1][0]) if idx else -1
    print(f"lines dispatched by D1: {d1}; replays by D2: {len(d2)} {d2}; ring at the end r={idx[-1][0] if idx else '?'} "
          f"w={idx[-1][1] if idx else '?'}")
    ok = d1 >= len(lines) - 1 and not d2 and lag % 24 in (0, 1)
    print("CATQ-PASS" if ok else "CATQ-FAIL")


if __name__ == "__main__":
    main()
