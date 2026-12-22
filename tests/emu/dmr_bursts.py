#!/usr/bin/env python3
"""T1: list DMR bursts in an audio-out capture by their 48-bit sync (MS/BS voice and data), with the slot type's
colour code and data type read from the 20 slot-type bits around a data sync (no FEC needed for a clean signal).
    dmr_bursts.py CAPTURE.raw
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import sys, numpy as np
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from ysf_demod import rrc, LV
SY = {0x7F7D5DD57DFD: "MS voice", 0xD5D7F77FD757: "MS data", 0x755FD7DF75F7: "BS voice", 0xDFF57D75DF5D: "BS data"}
DT = {1: "Voice LC header", 2: "Terminator with LC", 3: "CSBK", 6: "Data header", 9: "Idle"}
x = np.fromfile(sys.argv[1], "<i4"); x = x[:len(x)//4*4].reshape(-1, 4)[:, 1].astype(float) / 2**31
y = np.convolve(x, rrc(), mode="same")
best = None
for pol in (1, -1):
    for ph in range(10):
        s = pol * y[ph::10]; a = np.abs(s[np.abs(s) > 0.2*np.abs(s).max()]); l3 = np.percentile(a, 95)
        q = np.clip(np.round((s/l3*3+3)/2)*2-3, -3, 3).astype(int); d = np.array([LV[v] for v in q])
        b = np.zeros(2*len(d), np.uint8); b[0::2] = d >> 1; b[1::2] = d & 1
        hits = []
        for i in range(0, len(b)-48, 2):
            w = int("".join(map(str, b[i:i+48])), 2)
            for k, n in SY.items():
                if bin(w ^ k).count("1") <= 2: hits.append((i, n))
        if best is None or len(hits) > len(best[0]): best = (hits, b, pol, ph)
hits, b, pol, ph = best
print(f"polarity {'+' if pol > 0 else '-'}, {len(hits)} syncs")
cnt = {}
for i, n in hits:
    t = (i//2*10 + ph) / 48000
    extra = ""
    if "data" in n and i >= 108:
        st = list(b[i-10:i]) + list(b[i+48:i+58])
        cc = int("".join(map(str, st[0:4])), 2); dt = int("".join(map(str, st[4:8])), 2)
        extra = f"  CC {cc} data type {dt} ({DT.get(dt, '?')})"
    cnt[n] = cnt.get(n, 0) + 1
    if "data" in n or cnt[n] <= 2: print(f"  {t:7.3f} s  {n}{extra}")
gaps = np.diff([i for i, n in hits]) / 2 * 10 / 48000
print("sync counts:", cnt, "; burst spacing (s):", sorted(set(np.round(gaps, 3)))[:6])
