#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""Measure every Frank burst in an rtl_sdr capture: deviation, symbol levels, and which mode it looks like.

    devscan.py CAPTURE.iq [--fs 250000] [--chunk 50]      chunk = seconds per pass

Turns the four modes that are currently predictions into measurements, if the capture holds them. Reads the
file in chunks so a 300 MB capture does not have to fit in memory, finds carrier bursts by envelope, and
clusters the four C4FM symbol levels of each in kHz the way tools/symlevels.py does.
"""
import sys
import numpy as np

cap = sys.argv[1]
fs = float(sys.argv[sys.argv.index("--fs") + 1]) if "--fs" in sys.argv else 250000.0
chunk = float(sys.argv[sys.argv.index("--chunk") + 1]) if "--chunk" in sys.argv else 50.0
BAUD = 4800.0
N = int(fs * chunk) * 2                      # bytes per pass (uint8 I/Q)

# air-interface nominals the engine now asks for, kHz outer (src/fv_engine.h fv_dev_khz)
NOM = {"DMR": 1.944, "P25": 1.8, "NXDN": 1.05, "YSF": 3.0, "M17": 2.4, "DSTAR": 1.2}


def demod(b):
    x = b.astype(np.float32).view()
    x = (x - 127.4) / 128.0
    iq = x[0::2] + 1j * x[1::2]
    env = np.abs(iq)
    ph = np.angle(iq[1:] * np.conj(iq[:-1]))
    f = ph * fs / (2 * np.pi)                # instantaneous frequency, Hz
    return iq, env, f


def lpf(f, cut=8000.0):
    n = max(3, int(round(fs / cut)))
    k = np.hanning(n); k /= k.sum()
    return np.convolve(f, k, "same")


def levels(f, fs_in):
    """Four symbol levels in kHz at the best symbol phase, by k-means on the decisions."""
    sps = fs_in / BAUD
    best = None
    for ph in range(int(round(sps))):
        s = f[int(ph)::int(round(sps))]
        if len(s) < 200:
            continue
        lv = np.percentile(np.abs(s - np.median(s)), 97)
        e = np.mean(np.min(np.abs((s - np.median(s))[:, None] - (np.array([-1, -1/3, 1/3, 1]) * lv)[None, :]),
                           axis=1)) / max(lv, 1e-9)
        if best is None or e < best[0]:
            best = (e, s)
    if best is None:
        return None, None
    e, s = best
    c = np.percentile(s, [12.5, 37.5, 62.5, 87.5]).astype(float)
    for _ in range(80):
        lab = np.argmin(np.abs(s[:, None] - c[None, :]), axis=1)
        for i in range(4):
            if np.any(lab == i):
                c[i] = s[lab == i].mean()
        c.sort()
    return c / 1000.0, e


off = 0
pos = 0.0
print(f"{cap}  fs {fs/1e3:.0f} kS/s, {chunk:.0f} s per pass")
while True:
    with open(cap, "rb") as fh:
        fh.seek(off)
        b = np.frombuffer(fh.read(N), np.uint8)
    if len(b) < int(fs * 2):                 # under a second left
        break
    iq, env, f = demod(b)
    thr = max(np.percentile(env, 20) * 4, 0.02)
    on = env > thr
    # burst edges
    d = np.diff(on.astype(np.int8))
    starts = list(np.flatnonzero(d == 1) + 1)
    ends = list(np.flatnonzero(d == -1) + 1)
    if on[0]:
        starts.insert(0, 0)
    if on[-1]:
        ends.append(len(on) - 1)
    for a, z in zip(starts, ends):
        if (z - a) / fs < 0.3:
            continue
        seg = lpf(f[a:min(z, len(f))])
        mid = seg[int(0.05 * fs):]            # skip the carrier-up transient
        if len(mid) < 2000:
            continue
        dc = np.median(mid)
        c, e = levels(mid, fs)
        if c is None:
            continue
        c = c - dc / 1000.0
        outer, inner = (abs(c[0]) + abs(c[3])) / 2, (abs(c[1]) + abs(c[2])) / 2
        guess = min(NOM, key=lambda m: abs(NOM[m] - outer))
        print(f"  {pos + a/fs:7.2f}-{pos + z/fs:7.2f} s ({(z-a)/fs:5.2f} s)  offset {dc/1000:+7.2f} kHz  "
              f"outer +-{outer:.3f}  inner +-{inner:.3f}  ratio {outer/max(inner,1e-9):4.2f}  "
              f"clustering {e:.3f}  nearest nominal: {guess} ({NOM[guess]}) -> {outer/NOM[guess]:.3f}x")
    off += N
    pos += chunk
