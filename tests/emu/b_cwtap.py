#!/usr/bin/env python3
"""b_cwtap.py - the CW tap's capture path, end to end in the emulator.

The tap itself (docs/CW.md section 6.1) exists to answer a question the emulator cannot answer: whether the
stock DSP puts CW audio on the speaker stream. What the emulator CAN answer, and what this proves, is that
everything around that question works - that a `-DFV_CWTAP=1` module arms on loudness, fills fv_dbg from the
speaker at 8 kHz, stops at the end of the buffer, and that `tools/fkcat.py tap`'s arithmetic reads it back as
the audio that went in. The emulator's only input is a band's FM detector output, which in FM reaches the
speaker and in CW does not (b_cwaudio.py measured it: RMS 7.80e8 against 1.29e5), so band A in FM is what is
used here.

If this passes and the radio then captures nothing, the capture is not what failed.

    python3 tests/emu/b_cwtap.py [--hz 800] [--seconds 6] [--suffix S]

Needs an FVCW=1 module in the flash: `FVCW=1 dsp/hook/build.sh && python3 tools/fvseg.py --flash <base>
build/hook-cwtap/fv_hook.out build/emu/flash.cwtap.bin`. The test says so and stops if the flash is missing.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import math
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bemu import Radio, FV  # noqa: E402

AP = argparse.ArgumentParser()
AP.add_argument("--hz", type=float, default=800.0)
AP.add_argument("--seconds", type=float, default=6.0)
AP.add_argument("--amp", type=float, default=0.35)
AP.add_argument("--suffix", default="")
AP.add_argument("--flash", default=os.path.join(FV, "build", "emu", "flash.cwtap.bin"))
A = AP.parse_args()
RUN = os.path.join(FV, "build", "emu", "cwtap" + (A.suffix or ""))
RATE = 48000
STAT = 0xC209FD80                      # dsp/hook/lnk_hook.cmd pins it; arm/patch/fv_cat.c reads it here
DBG_N, DBG_ADDR, DBG_CAP = 11, 91, 92  # word indices, tools/fkcat.py FIELDS
fails = []


def ok(cond, msg):
    print(("  PASS " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


def tone(path, seconds, hz, amp):
    """A keyed tone: 300 ms on, 300 ms off, so the capture has edges in it and not just a level."""
    out = bytearray()
    ph = 0.0
    for i in range(int(seconds * RATE)):
        on = (i // int(0.3 * RATE)) % 2 == 0
        ph += 2 * math.pi * hz / RATE
        out += struct.pack("<h", int(amp * 32767 * math.sin(ph)) if on else 0)
    open(path, "wb").write(bytes(out))
    return path


def main():
    if not os.path.exists(A.flash):
        raise SystemExit("b_cwtap: %s is missing. Build it with:\n"
                         "  FVCW=1 dsp/hook/build.sh && python3 tools/fvseg.py --flash "
                         "$TH/emu/build/flash.k.call.bin build/hook-cwtap/fv_hook.out %s" % (A.flash, A.flash))
    r = Radio(RUN, A.flash, sim=True, card=False, debug="dsp,time,speaker")
    r.start()
    try:
        r.power_on()
        r.volume(0xC0)
        time.sleep(2)
        r.squelch(True, band=0)                        # band A, which is where audio-in slot 0 lands
        time.sleep(1)
        r.settle()
        r.shot("ch37_cwtap_before" + (A.suffix or ""))

        ws = r.u32s(STAT, 96)
        ok(ws[0] == 0x33484B46, "the module is present (magic %08X)" % ws[0])
        ok(ws[DBG_N] == 0, "fv_dbg starts empty (dbg_n %d)" % ws[DBG_N])
        ok(ws[DBG_CAP] == 4000, "dbg_cap is 4000, got %d" % ws[DBG_CAP])
        addr = ws[DBG_ADDR]
        ok(0xC2025AA0 <= addr < 0xC209FD80, "dbg_addr 0x%08X is inside the module" % addr)

        r.audio_in(tone(os.path.join(RUN, "key.pcm"), A.seconds, A.hz, A.amp))
        time.sleep(A.seconds + 6)
        r.settle()
        r.shot("ch37_cwtap_after" + (A.suffix or ""))

        ws = r.u32s(STAT, 96)
        n = ws[DBG_N]
        ok(n > 0, "the capture armed (dbg_n %d; 0 = nothing passed the threshold)" % n)
        ok(n == 4000, "the capture filled and stopped (dbg_n %d of 4000)" % n)
        if not n:
            return
        xs = list(struct.unpack("<%dh" % n, r.xp(addr, 2 * n)))
        rms = math.sqrt(sum(float(v) * v for v in xs) / len(xs))
        ok(rms > 500, "the capture is audio, not silence (RMS %.0f)" % rms)

        best, bf = 0.0, 0
        for f in range(200, 2001, 25):
            re_ = sum(v * math.cos(2 * math.pi * f * i / 8000.0) for i, v in enumerate(xs))
            im_ = sum(v * math.sin(2 * math.pi * f * i / 8000.0) for i, v in enumerate(xs))
            p = re_ * re_ + im_ * im_
            if p > best:
                best, bf = p, f
        ok(abs(bf - A.hz) <= 50, "the tone came back at %d Hz, played %d" % (bf, A.hz))

        # The keying has to survive too: 0.5 s of a 300 ms on / 300 ms off pattern is at least one edge.
        cell = 80
        lv = []
        for i in range(0, len(xs) - cell, cell):
            re_ = sum(xs[i + j] * math.cos(2 * math.pi * A.hz * j / 8000.0) for j in range(cell))
            im_ = sum(xs[i + j] * math.sin(2 * math.pi * A.hz * j / 8000.0) for j in range(cell))
            lv.append(math.sqrt(re_ * re_ + im_ * im_))
        pk = max(lv) or 1.0
        trace = "".join("#" if v > pk / 2 else ("." if v > pk / 10 else " ") for v in lv)
        print("  trace [" + trace + "]")
        ok("#" in trace, "the capture holds a mark")
        # 300 ms on, 300 ms off: half a second starting at a mark is 30 cells of mark and the rest space. The
        # edge is the point - a capture that is all mark would also pass "holds a mark" and prove nothing about
        # the timing, which is what a CW decoder lives on.
        runs = []
        for c in trace:
            k = "#" if c == "#" else " "
            if runs and runs[-1][0] == k:
                runs[-1][1] += 1
            else:
                runs.append([k, 1])
        ok(len(runs) >= 2, "the capture holds an edge, not just a level: %r" % runs)
        ok(runs[0][0] == "#" and abs(runs[0][1] - 30) <= 4,
           "the first mark is %d cells, expected about 30 (300 ms)" % runs[0][1])
        with open(os.path.join(RUN, "capture.raw"), "wb") as fh:
            fh.write(struct.pack("<%dh" % len(xs), *xs))
        print("  wrote %s/capture.raw (%d samples at 8 kHz)" % (RUN, len(xs)))
    finally:
        r.stop()
    print(("b_cwtap: %d FAILED" % len(fails)) if fails else "b_cwtap: all checks passed")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
