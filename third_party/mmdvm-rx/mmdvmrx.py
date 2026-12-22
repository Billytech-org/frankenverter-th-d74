#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
#
# A transcription into Python of the YSF receive path of the MMDVM modem firmware:
#   YSFRX.cpp, YSFDefines.h and the RRC_0_2_FILTER taps of IO.cpp
#   Copyright (C) 2009-2017, 2020, 2024 by Jonathan Naylor G4KLX
#   https://github.com/g4klx/MMDVM  (GNU General Public License, version 2 or later)
# The algorithm, the constants and the structure are his; this file exists so that Frank's transmitter can be
# held to the receiver's terms rather than our own, and is GPL-2.0-or-later for that reason - it lives under
# third_party/ and not tools/ because it is derived work, not ours to relicense.
"""Replay a transmission through the MMDVM modem's own YSF receiver, and say whether it would acquire.

A faithful transcription of CYSFRX::samples / processNone / processData / correlateSync / calculateLevels /
samplesToBits from MMDVM (YSFRX.cpp, commit 1a3b2ec) and the RRC_0_2_FILTER the YSF path runs first (IO.cpp).
My own decoder re-hunts the sync word every frame and slices in floating point, so it decodes signals the modem
refuses; this does exactly what the modem does, including the part that matters - initial acquisition allows only
MAX_SYNC_BIT_START_ERRS = 2 bit errors out of the sync word's 40, against 4 once locked.

Validated on 2026-12-13 against an off-air capture holding three transmitters: the FT2D and the hotspot's own
transmission, both of which the hotspot really decoded, acquire here and deliver 40 and 41 frames at exactly
100 ms - and only in the polarity the firmware's convention predicts, which is the check that the transcription
is faithful rather than merely permissive.

Input is either the emulator's own McASP transmit capture (fv_host's 4-channel int32 at 48 kHz, channel 1, which
is what tests/emu/b_dsp.py records) or a bare stream of 24 kHz discriminator samples. In the McASP buffer dv_mod
emits the +3 symbol as a negative sample, which is the sign the firmware wants, so that input needs no inversion;
an off-air capture demodulated with positive deviation as positive does, hence --invert.

  mmdvmrx.py build/emu/.../ch36_t3_vfo_reply_ysf.raw
  mmdvmrx.py --invert burst.s16
"""
import sys

import numpy as np

FRAME_SAMPLES, SYM_LEN, FRAME_SYMS = 2400, 5, 480
SYNC_SAMPLES, SYNC_SYMS = 100, 20
SYNC_SYMBOLS, SYNC_MASK, MAX_SYM_ERRS = 0x0007B5AD, 0x000FFFFF, 3
SYNC_BYTES = [0xD4, 0x71, 0xC9, 0x63, 0x4D]
SYM_VALUES = [-3, +3, +3, +1, +3, -3, +1, +3, -3, +1, -1, +3, +3, -1, +3, -3, +3, +1, -3, +3]
SCALING_FACTOR, MAX_START_ERRS, MAX_RUN_ERRS, MAX_SYNC_FRAMES = 18750, 2, 4, 5
NOAVE, NOEND = 99, 9999
RRC = [401, 104, -340, -731, -847, -553, 112, 909, 1472, 1450, 683, -675, -2144, -3040, -2706, -770, 2667, 6995,
       11237, 14331, 15464, 14331, 11237, 6995, 2667, -770, -2706, -3040, -2144, -675, 683, 1450, 1472, 909, 112,
       -553, -847, -731, -340, 104, 401, 0]

def fir_q15(x):
    """arm_fir_fast_q15: accumulate in q31, shift down 15, saturate."""
    y = np.convolve(x.astype(np.int64), np.array(RRC, dtype=np.int64))[: len(x)] >> 15
    return np.clip(y, -32768, 32767).astype(np.int32)

class YSFRX:
    def __init__(self):
        self.state = 0                      # 0 = NONE, 1 = DATA
        self.bitBuffer = [0] * SYM_LEN
        self.buffer = [0] * FRAME_SAMPLES
        self.bitPtr = self.dataPtr = 0
        self.startPtr = self.endPtr = self.syncPtr = NOEND
        self.minSyncPtr = self.maxSyncPtr = NOEND
        self.maxCorr = 0
        self.lostCount = self.countdown = 0
        self.centre = [0] * 16
        self.threshold = [0] * 16
        self.centreVal = self.thresholdVal = 0
        self.averagePtr = NOAVE
        self.frames = []                    # sample index of every frame handed up
        self.attempts = []                  # (symbol errors, corr, bit errors, accepted) at every gate pass
        self.n = 0
        self.lost = []

    def samplesToBits(self, start, count, centre, threshold):
        out = []
        p = start
        for _ in range(count):
            s = self.buffer[p] - centre
            if s < -threshold:
                out += [0, 1]
            elif s < 0:
                out += [0, 0]
            elif s < threshold:
                out += [1, 0]
            else:
                out += [1, 1]
            p = (p + SYM_LEN) % FRAME_SAMPLES
        return out

    def correlateSync(self):
        symerrs = bin((self.bitBuffer[self.bitPtr] & SYNC_MASK) ^ SYNC_SYMBOLS).count("1")
        if symerrs > MAX_SYM_ERRS:
            return False
        ptr = (self.dataPtr + FRAME_SAMPLES - SYNC_SAMPLES + SYM_LEN) % FRAME_SAMPLES
        corr, mn, mx = 0, 16000, -16000
        for i in range(SYNC_SYMS):
            val = self.buffer[ptr]
            mx = max(mx, val)
            mn = min(mn, val)
            corr -= SYM_VALUES[i] * val
            ptr = (ptr + SYM_LEN) % FRAME_SAMPLES
        if corr <= self.maxCorr:
            return False
        if self.averagePtr == NOAVE:
            self.centreVal = (mx + mn) >> 1
            self.thresholdVal = ((mx - self.centreVal) * SCALING_FACTOR) >> 15
        startPtr = (self.dataPtr + FRAME_SAMPLES - SYNC_SAMPLES + SYM_LEN) % FRAME_SAMPLES
        bits = self.samplesToBits(startPtr, SYNC_SYMS, self.centreVal, self.thresholdVal)
        got = [int("".join(str(b) for b in bits[i * 8:(i + 1) * 8]), 2) for i in range(5)]
        errs = sum(bin(a ^ b).count("1") for a, b in zip(got, SYNC_BYTES))
        maxErrs = MAX_START_ERRS if self.state == 0 else MAX_RUN_ERRS
        ok = errs <= maxErrs
        self.attempts.append((symerrs, corr, errs, ok, self.state))
        if ok:
            self.maxCorr = corr
            self.lostCount = MAX_SYNC_FRAMES
            self.syncPtr = self.dataPtr
            self.startPtr = startPtr
            self.endPtr = (self.dataPtr + FRAME_SAMPLES - SYNC_SAMPLES - 1) % FRAME_SAMPLES
            return True
        return False

    def calculateLevels(self, start, count):
        maxPos, minPos, maxNeg, minNeg = -16000, 16000, 16000, -16000
        p = start
        for _ in range(count):
            s = self.buffer[p]
            if s > 0:
                maxPos = max(maxPos, s)
                minPos = min(minPos, s)
            else:
                maxNeg = min(maxNeg, s)
                minNeg = max(minNeg, s)
            p = (p + SYM_LEN) % FRAME_SAMPLES
        posThresh = (maxPos + minPos) >> 1
        negThresh = (maxNeg + minNeg) >> 1
        centre = (posThresh + negThresh) >> 1
        threshold = posThresh - centre
        if self.averagePtr == NOAVE:
            self.centre = [centre] * 16
            self.threshold = [threshold] * 16
            self.averagePtr = 0
        else:
            self.centre[self.averagePtr] = centre
            self.threshold[self.averagePtr] = threshold
            self.averagePtr = (self.averagePtr + 1) % 16
        self.centreVal = sum(self.centre) >> 4
        self.thresholdVal = sum(self.threshold) >> 4

    def processNone(self):
        if self.correlateSync():
            if self.countdown == 0:
                self.averagePtr = NOAVE
                self.countdown = 5
        if self.countdown > 0:
            self.countdown -= 1
        if self.countdown == 1:
            self.minSyncPtr = (self.syncPtr + FRAME_SAMPLES - 1) % FRAME_SAMPLES
            self.maxSyncPtr = (self.syncPtr + 1) % FRAME_SAMPLES
            self.state = 1
            self.countdown = 0

    def processData(self):
        if self.minSyncPtr < self.maxSyncPtr:
            if self.minSyncPtr <= self.dataPtr <= self.maxSyncPtr:
                self.correlateSync()
        else:
            if self.dataPtr >= self.minSyncPtr or self.dataPtr <= self.maxSyncPtr:
                self.correlateSync()
        if self.dataPtr == self.endPtr:
            if self.lostCount == MAX_SYNC_FRAMES:
                self.minSyncPtr = (self.syncPtr + FRAME_SAMPLES - 1) % FRAME_SAMPLES
                self.maxSyncPtr = (self.syncPtr + 1) % FRAME_SAMPLES
            self.calculateLevels(self.startPtr, FRAME_SYMS)
            self.lostCount -= 1
            if self.lostCount == 0:
                self.lost.append(self.n)
                self.state = 0
                self.endPtr = NOEND
                self.averagePtr = NOAVE
                self.countdown = 0
                self.maxCorr = 0
            else:
                self.frames.append(self.n)
                self.maxCorr = 0

    def run(self, x):
        for s in x:
            s = int(s)
            self.bitBuffer[self.bitPtr] = ((self.bitBuffer[self.bitPtr] << 1) | (1 if s < 0 else 0)) & 0xFFFFFFFF
            self.buffer[self.dataPtr] = s
            if self.state == 1:
                self.processData()
            else:
                self.processNone()
            self.dataPtr = (self.dataPtr + 1) % FRAME_SAMPLES
            self.bitPtr = (self.bitPtr + 1) % SYM_LEN
            self.n += 1

def load(path):
    """24 kHz discriminator samples, from either input form."""
    if path.endswith(".raw"):
        x = np.fromfile(path, "<i4")
        x = x[: len(x) // 4 * 4].reshape(-1, 4)[:, 1].astype(float) / 2 ** 31
        idx = np.flatnonzero(np.abs(x) > 1e-4)
        if idx.size:
            x = x[int(idx[0]): int(idx[-1]) + 1]
        x = x[::2]                                   # 48 kHz -> the firmware's 24 kHz
        return np.round(x * 12000).astype(np.int32)  # a sensible fraction of the ADC's range
    return np.fromfile(path, np.int16).astype(np.int32)


def replay(path, invert):
    x = load(path)
    if invert:
        x = -x
    rx = YSFRX()
    rx.run(fir_q15(x))
    return rx


def report(path, invert):
    x = load(path)
    if invert:
        x = -x
    y = fir_q15(x)
    rx = YSFRX()
    rx.run(y)
    att = rx.attempts
    acc = [a for a in att if a[3]]
    start_fail = [a for a in att if not a[3] and a[4] == 0]
    name = path.split("/")[-1].replace(".s16", "").replace(".raw", "")
    print(f"  {name:34s} inv={int(invert)}  frames handed up: {len(rx.frames):3d}   lock losses: {len(rx.lost)}"
          f"   sync accepted: {len(acc):3d}  rejected: {len(att) - len(acc):4d}")
    if start_fail:
        e = np.array([a[2] for a in start_fail])
        print(f"  {'':9s}          acquisition attempts that passed the sign gate but failed the 2-bit test: "
              f"{len(start_fail)}, bit errors median {np.median(e):.0f} min {e.min()} "
              f"(allowed {MAX_START_ERRS})")
    if rx.frames:
        g = np.diff(rx.frames) / 24000.0 * 1000
        print(f"  {'':9s}          gaps between delivered frames (ms): "
              f"{', '.join(f'{v:.0f}' for v in g[:12])}{' ...' if len(g) > 12 else ''}")

if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if "--invert" in sys.argv:
        for a in args:
            report(a, True)
    elif "--both" in sys.argv or not args:
        for a in args:
            for inv in (False, True):
                report(a, inv)
    else:
        for a in args:
            report(a, False)
