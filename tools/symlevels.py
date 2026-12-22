#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""The four C4FM symbol levels in kHz, at the symbol timing that decodes."""
import os
import re
import sys

import numpy as np

cap, fs = sys.argv[1], 250000.0
a, b = float(sys.argv[2]), float(sys.argv[3])
raw = np.fromfile(cap, np.uint8)
raw = raw[: len(raw) // 2 * 2]
z = (raw[0::2].astype(np.float32) - 127.5) + 1j * (raw[1::2].astype(np.float32) - 127.5)
z = z[int(a * fs):int(b * fs)]
n = int(fs / 8000 * 8) | 1
t = (np.arange(n) - n // 2) / fs
h = np.sinc(2 * 8000 * t) * np.hamming(n); h /= h.sum()
d = np.convolve(np.angle(z[1:] * np.conj(z[:-1])) * fs / (2 * np.pi), h, "same")
d -= np.median(d)
tt = np.arange(len(d)) / fs
d48 = np.interp(np.arange(0, tt[-1], 1 / 48000.0), tt, d)      # 10 samples per symbol at 4800 Bd

best = None
for ph in range(10):
    s = d48[ph::10]
    lv = np.percentile(np.abs(s), 97)
    tgt = np.array([-1, -1/3, 1/3, 1]) * lv
    err = np.mean(np.min(np.abs(s[:, None] - tgt[None, :]), axis=1)) / lv
    if best is None or err < best[0]:
        best = (err, ph, s)
err, ph, s = best
print(f"best symbol phase {ph}, clustering error {err:.3f}, {len(s)} symbols")
# k-means on 4 levels
c = np.percentile(s, [12.5, 37.5, 62.5, 87.5])
for _ in range(60):
    lab = np.argmin(np.abs(s[:, None] - c[None, :]), axis=1)
    for i in range(4):
        if np.any(lab == i):
            c[i] = s[lab == i].mean()
    c.sort()
share = [np.mean(lab == i) * 100 for i in range(4)]
print("measured symbol levels (kHz):  " + "   ".join(f"{v/1e3:+.3f}" for v in c))
print("population per level (%):      " + "   ".join(f"{v:5.1f}" for v in share))
outer = (abs(c[0]) + abs(c[3])) / 2 / 1e3
inner = (abs(c[1]) + abs(c[2])) / 2 / 1e3
print(f"\nouter |level| {outer:.3f} kHz, inner {inner:.3f} kHz, ratio {outer/max(inner,1e-9):.2f} (C4FM wants 3.00)")
print(f"YSF nominal outer: 2.400 kHz  ->  measured / nominal = {outer/2.4:.3f}x")
# the constant the capture was transmitted with, read from the engine rather than written here twice
hdr = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "fv_engine.h")).read()
now = float(re.search(r"#define FV_TX_FS_PER_KHZ\s+([0-9.]+)f", hdr).group(1))
print(f"so tx_fs_per_khz should be {now:.5f} / {outer/2.4:.3f} = {now/(outer/2.4):.5f}"
      f"   (FV_TX_FS_PER_KHZ is {now:.5f} now; a capture made with a different value needs that one here)")
