#!/usr/bin/env python3
"""b_cwaudio.py - CW on band B, step 2: find the audio.

Step 1 (b_cw.py) established what the radio offers: menu page 17 `<CW>` holds exactly two items, 170 Pitch
Frequency (800 Hz) and 171 Reverse, and band B steps FM -> DV -> AM -> LSB -> USB -> CW. What is still
unknown - and this is the thing that decides whether a CW decoder is possible at all - is **where the CW
audio is inside the DSP**. `docs/BUDGET.md` says a feature's cost depends on which processor it lands on;
before that question can even be asked, the signal has to be found.

The experiment, which needs no disassembly:

  * the emulator can play a file into **one McASP0 receive serializer and slot**: AXR0 slot 0 is band A's
    detector, slot 1 band B's (`qemu-machine/src/thd74_dsp.c`). `-global thd74-dsp.audio-in-slot=1` aims it
    at band B;
  * it can record **every McASP0 transmit word**: s32le frames of four, the first serializer's slots 0 and 1
    then the second's, and AXR1 slot 0 is the speaker;
  * so: put band B in CW, play a slow chirp into band B's input, and record the speaker.

If band B's CW demodulator runs in the DSP, a chirp in gives a chirp out, and the shape of the mapping says
what the demodulator is: a straight line means the input is already audio, a V with its vertex at the BFO
means a mixer, and silence means the CW audio is somewhere this experiment cannot see.

A control run in FM, with the same input, separates "the DSP is doing something mode-specific" from "the DSP
passes everything through".

    python3 tests/emu/b_cwaudio.py [--mode cw|fm|am|usb] [--seconds 12] [--suffix S]

Captures and screenshots stay in the run directory and docs/journey/img.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bemu import Radio, TH  # noqa: E402

# Band B's MODE cycle, measured by b_cw.py on Kenwood's own image, 2026-12-15.
BANDB_CYCLE = ["fm", "dv", "am", "lsb", "usb", "cw"]

AP = argparse.ArgumentParser()
AP.add_argument("--mode", default="cw", choices=BANDB_CYCLE)
AP.add_argument("--seconds", type=float, default=12.0)
AP.add_argument("--f0", type=float, default=100.0)
AP.add_argument("--f1", type=float, default=4000.0)
AP.add_argument("--amp", type=float, default=0.30)
AP.add_argument("--suffix", default="")
AP.add_argument("--flash", default=os.path.join(TH, "emu", "build", "flash.k.call.bin"))
A = AP.parse_args()
SUF = ("__" + A.suffix) if A.suffix else ""
RUN = os.path.join(TH, "emu", "run", "cwaudio" + A.mode + (A.suffix or ""))
RATE = 48000


def chirp(path, seconds, f0, f1, amp):
    """A linear chirp, s16le mono 48 kHz - what audio-in wants. Linear, not logarithmic, so that a straight
    line in the output spectrogram means a straight mapping and nothing else."""
    n = int(seconds * RATE)
    import math
    out = bytearray()
    phase = 0.0
    for i in range(n):
        f = f0 + (f1 - f0) * i / n
        phase += 2 * math.pi * f / RATE
        out += struct.pack("<h", int(amp * 32767 * math.sin(phase)))
    with open(path, "wb") as fh:
        fh.write(bytes(out))
    return path


def main():
    r = Radio(RUN, A.flash, sim=True, card=False, debug="dsp,time,speaker",
              extra=["-global", "thd74-dsp.audio-in-slot=1"])     # band B's detector, not band A's
    r.start()
    try:
        r.power_on()
        r.volume(0xC0)                                            # 192 of 200: well clear of the mute floor
        time.sleep(2)
        r.squelch(True, band=1)                                   # ADC CH7 is band B's noise reading
        time.sleep(1)
        r.keys("AB")                                              # operate band B
        time.sleep(1.5)
        r.settle()
        r.shot(f"ch37_cwa_{A.mode}_bandb{SUF}")

        steps = BANDB_CYCLE.index(A.mode)                         # band B is found in FM
        for _ in range(steps):
            r.keys("MODE")
            time.sleep(1.8)
        r.settle()
        r.shot(f"ch37_cwa_{A.mode}_mode{SUF}")
        print(f"  band B stepped {steps} times -> {A.mode}")

        src = os.path.join(RUN, "chirp.pcm")
        chirp(src, A.seconds, A.f0, A.f1, A.amp)
        cap = os.path.join(RUN, f"{A.mode}.raw")
        r.audio_out(cap)
        time.sleep(0.5)
        r.audio_in(src)
        time.sleep(A.seconds + 6)                                 # guest time runs slower; the tail is slack
        r.settle()
        r.shot(f"ch37_cwa_{A.mode}_during{SUF}")
        r.audio_out("")
        print(f"  capture {cap} ({os.path.getsize(cap) if os.path.exists(cap) else 0} bytes)")
        # The CW tap is the one Frank receive path tests/emu/b_audio.py does not exercise, and b_audio is where
        # the DSP stack high-water is read for docs/BUDGET.md's fv_wstack decision. Reading it here too closes
        # that gap: a figure used to justify shrinking a stack has to cover every path that runs on it.
        try:
            for k, v in sorted(r.dsp_wmark().items()):
                print("  %s: %d of %d used, %d never touched" % (k, v["used"], v["size"], v["margin"]))
        except SystemExit as e:                     # no paint = a build without the DSP module; not a CW failure
            print("  DSP stacks: not readable (%s)" % e)
    finally:
        r.stop()


if __name__ == "__main__":
    main()
