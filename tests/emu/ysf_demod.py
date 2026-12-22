#!/usr/bin/env python3
"""Hard 4FSK demodulator for a YSF transmission in an emulator audio-out capture (s32le, 4 channels, 48 kHz).

    ysf_demod.py CAPTURE.raw OUT.bits [--channel 1]

Receive RRC (alpha 0.2, 10 samples per symbol), symbol phase chosen by eye opening, both polarities tried; frames
found by the 40-bit YSF sync D471C9634D (<= 3 bit errors). Writes each frame's 960 bits (one byte per bit) to OUT.bits
and prints per-frame position, polarity and sync errors. Written for this test (T1), independent of FrankenVerter's
receiver; its output feeds ysf_frames (FICH / DCH / V/D2 decode with franken/dv_ysf.h).
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import sys
import numpy as np

SYNC = 0xD471C9634D
LV = {1: 0, 3: 1, -1: 2, -3: 3}          # symbol level -> dibit (01 +3, 00 +1, 10 -1, 11 -3)


def rrc(alpha=0.2, sps=10, span=8):
    t = np.arange(-span * sps, span * sps + 1) / sps
    h = np.zeros_like(t)
    for i, x in enumerate(t):
        if abs(x) < 1e-9:
            h[i] = 1 - alpha + 4 * alpha / np.pi
        elif abs(abs(x) - 1 / (4 * alpha)) < 1e-9:
            h[i] = alpha / np.sqrt(2) * ((1 + 2 / np.pi) * np.sin(np.pi / (4 * alpha)) + (1 - 2 / np.pi) * np.cos(np.pi / (4 * alpha)))
        else:
            h[i] = (np.sin(np.pi * x * (1 - alpha)) + 4 * alpha * x * np.cos(np.pi * x * (1 + alpha))) / (np.pi * x * (1 - (4 * alpha * x) ** 2))
    return h / h.sum()


def main():
    cap, out = sys.argv[1], sys.argv[2]
    ch = int(sys.argv[sys.argv.index("--channel") + 1]) if "--channel" in sys.argv else 1
    x = np.fromfile(cap, "<i4")
    x = x[:len(x) // 4 * 4].reshape(-1, 4)[:, ch].astype(float) / 2 ** 31
    act = np.flatnonzero(np.abs(x) > 1e-4)
    if not len(act):
        print("no modulation"); return
    print(f"capture {len(x)/48000:.2f} s; modulation from {act[0]/48000:.3f} s to {act[-1]/48000:.3f} s; peak {np.abs(x).max():.4f} FS")
    y = np.convolve(x, rrc(), mode="same")
    frames = []
    best = None
    for pol in (1, -1):
        for ph in range(10):
            s = pol * y[ph::10]
            a = np.abs(s[np.abs(s) > 0.2 * np.abs(s).max()])
            if not len(a):
                continue
            lvl3 = np.percentile(a, 95)
            q = np.clip(np.round((s / lvl3 * 3 + 3) / 2) * 2 - 3, -3, 3).astype(int)
            bits = np.zeros(2 * len(q), np.uint8)
            d = np.array([LV[v] for v in q])
            bits[0::2] = d >> 1; bits[1::2] = d & 1
            sw = np.array([(SYNC >> (39 - i)) & 1 for i in range(40)], np.uint8)
            # A frame must lie entirely inside the modulation. The bit array runs to the end of the capture,
            # including the silence after the transmitter stops, so a sync word near the end used to produce a
            # "frame" whose later blocks were quiet: FICH fine, call sign arbitrary bytes. That cost a spurious
            # DCH CRC error in b_dsp's (c) case and crashed analyze.py outright when the garbage was printed as
            # text (2026-12-13). Every symbol of a real frame is at least a third of the outer level.
            amp = np.abs(s) > 0.10 * lvl3
            hits = []
            i = 0
            while i + 960 <= len(bits):
                e = int(np.sum(bits[i:i + 40] != sw))
                if e <= 3:
                    if amp[i // 2: i // 2 + 480].all():
                        hits.append((i, e))
                    i += 960
                else:
                    i += 2
            if best is None or len(hits) > len(best[2]):
                best = (pol, ph, hits, bits, lvl3)
    pol, ph, hits, bits, lvl3 = best
    print(f"polarity {'+' if pol > 0 else '-'} (relative to the capture), symbol phase {ph}, +3 level {lvl3:.4f} FS, {len(hits)} frames")
    with open(out, "wb") as f:
        for i, e in hits:
            f.write(bits[i:i + 960].tobytes())
            frames.append((i, e))
    t0 = None
    for k, (i, e) in enumerate(frames):
        t = (i // 2 * 10 + ph) / 48000
        if k < 3 or k >= len(frames) - 2:
            print(f"  frame {k}: t {t:.3f} s, sync errors {e}")
        if k == 3 and len(frames) > 5:
            print("  ...")


if __name__ == "__main__":
    main()
