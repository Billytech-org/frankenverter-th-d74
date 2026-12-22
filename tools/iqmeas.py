#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""Measure Frank Mode key-ups from an rtl_sdr capture (uint8 IQ).

    iqmeas.py CAPTURE.iq [--fs 250000] [--lpf 8000] [--out PREFIX]

Per carrier burst: deviation after a proper baseband low-pass (the T1 number), the four symbol levels, the
symbol rate by eye-opening search, and the zero-deviation gap structure. --out writes each burst's
discriminator at 48 kHz as 4-channel s32le (signal in channel 1), the format tests/emu/ysf_demod.py reads.
"""
import sys
import numpy as np

cap = sys.argv[1]
fs = float(sys.argv[sys.argv.index("--fs") + 1]) if "--fs" in sys.argv else 250000.0
lpf_hz = float(sys.argv[sys.argv.index("--lpf") + 1]) if "--lpf" in sys.argv else 8000.0
pre = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else None

raw = np.fromfile(cap, np.uint8)
raw = raw[: len(raw) // 2 * 2]
clip = np.mean((raw == 0) | (raw == 255)) * 100
z = (raw[0::2].astype(np.float32) - 127.5) + 1j * (raw[1::2].astype(np.float32) - 127.5)
print(f"capture {len(z)/fs:.2f} s at {fs/1e3:.0f} kS/s")
print(f"clipping: {clip:.3f} %  {'OVERLOAD' if clip > 0.5 else 'ok'}")

mag = np.abs(z)
env = np.convolve(mag, np.ones(501) / 501, "same")
floor, peak = np.percentile(env, 20), np.percentile(env, 99.5)
print(f"envelope: noise {floor:.1f}, peak {peak:.1f}  ({20*np.log10(max(peak,1e-9)/max(floor,1e-9)):.1f} dB)"
      f"  {'<-- low, raise gain' if peak < 25 else 'ok'}")
if peak < floor * 1.8:
    print("no carrier in this capture"); sys.exit(0)

on = env > floor + 0.25 * (peak - floor)
e = np.diff(on.astype(np.int8))
st = list(np.flatnonzero(e == 1) + 1); en = list(np.flatnonzero(e == -1) + 1)
if on[0]: st = [0] + st
if on[-1]: en = en + [len(on) - 1]
bursts = [(a, b) for a, b in zip(st, en) if (b - a) / fs > 0.3]
print(f"carrier bursts > 0.3 s: {len(bursts)}  at " +
      ", ".join(f"{a/fs:.1f}-{b/fs:.1f}s" for a, b in bursts))

# baseband low-pass for the discriminator: windowed sinc
n = int(fs / lpf_hz * 8) | 1
t = (np.arange(n) - n // 2) / fs
h = np.sinc(2 * lpf_hz * t) * np.hamming(n)
h /= h.sum()

d_all = np.angle(z[1:] * np.conj(z[:-1])) * fs / (2 * np.pi)

def eye(d, baud):
    """eye quality: how tightly samples cluster at symbol centres, best over phase"""
    sps = fs / baud
    best = -1
    for ph in np.linspace(0, sps, 12, endpoint=False):
        idx = (np.arange(int(len(d) / sps) - 2) * sps + ph + sps).astype(int)
        s = d[idx]
        if len(s) < 50:
            continue
        lv = np.percentile(np.abs(s), 90)
        if lv < 1e-9:
            continue
        # four-level clustering: distance of each sample to the nearest of +-1, +-1/3 of lv
        tgt = np.array([-1.0, -1 / 3, 1 / 3, 1.0]) * lv
        err = np.min(np.abs(s[:, None] - tgt[None, :]), axis=1) / lv
        q = 1 - np.mean(err) * 3
        best = max(best, q)
    return best

for k, (a, b) in enumerate(bursts, 1):
    d = np.convolve(d_all[a:b], h, "same")
    cut = int(fs * 0.01)
    d = d[cut:-cut] if len(d) > 4 * cut else d
    d = d - np.median(d)
    ad = np.abs(d)
    p95 = np.percentile(ad, 95)
    print(f"\n===== burst {k}: {a/fs:.2f}-{b/fs:.2f} s ({(b-a)/fs:.2f} s), LPF {lpf_hz/1e3:.0f} kHz =====")
    print(f"  deviation: p50 {np.percentile(ad,50)/1e3:.2f}  p90 {np.percentile(ad,90)/1e3:.2f}"
          f"  p99 {np.percentile(ad,99)/1e3:.2f}  max {ad.max()/1e3:.2f} kHz")
    print(f"  offset from 446.550: {np.median(d_all[a:b])/1e3:+.2f} kHz")
    hi, ed = np.histogram(d / 1e3, bins=60, range=(-5, 5))
    pk = [i for i in range(1, 59) if hi[i] >= hi[i-1] and hi[i] >= hi[i+1] and hi[i] > len(d) * 0.012]
    print("  level peaks (kHz): " + ("  ".join(f"{(ed[i]+ed[i+1])/2:+.2f}" for i in pk) if pk else "none clear"))
    for baud in (2400, 4800, 9600):
        print(f"  eye quality at {baud} Bd: {eye(d, baud):+.3f}")
    win = max(int(fs * 0.0003), 1)
    q = np.convolve(ad, np.ones(win) / win, "same")
    quiet = q < 0.18 * p95
    runs, i = [], 0
    while i < len(quiet):
        if quiet[i]:
            j = i
            while j < len(quiet) and quiet[j]:
                j += 1
            if (j - i) / fs > 0.0005:
                runs.append(((i + cut) / fs, (j - i) / fs * 1000))
            i = j
        else:
            i += 1
    print(f"  zero-deviation gaps > 0.5 ms: {len(runs)}")
    if runs:
        ms = np.array([r[1] for r in runs])
        print(f"    {ms.sum():.1f} ms of {len(d)/fs*1000:.0f} ms ({ms.sum()/(len(d)/fs*1000)*100:.2f} %);"
              f" median {np.median(ms):.2f}, max {ms.max():.2f} ms")
        print("    first 10 at +s: " + ", ".join(f"{r[0]:.4f}" for r in runs[:10]))
    if pre:
        # exact 48 kHz by interpolation, not integer decimation (250/48 is not an integer)
        tt = np.arange(len(d)) / fs
        k48 = np.interp(np.arange(0, tt[-1], 1 / 48000.0), tt, d)
        g = 0.10 / max(np.percentile(np.abs(k48), 99), 1e-9)
        four = np.zeros((len(k48), 4), np.int32)
        four[:, 1] = (np.clip(k48 * g, -1, 1) * (2**31 - 1)).astype(np.int32)
        fn = f"{pre}_b{k}.raw"
        four.tofile(fn)
        print(f"    wrote {fn} ({len(k48)/48000:.2f} s, 48 kHz, 4ch s32le, ch1)")
