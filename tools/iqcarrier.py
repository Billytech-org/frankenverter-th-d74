"""Measure a capture's carrier frequency from its UNMODULATED segments only.

iqmeas estimates the centre from the whole burst, which for 4FSK is only as unbiased as the payload's symbol
balance - and NXDN's and YSF's differ, so comparing two captures that way mixes two different biases in. Frank's
transmissions end with ~312 ms of unmodulated carrier (the ARM holds the carrier after the PTT release), and an
unmodulated carrier has no symbol statistics to be biased by at all.

Reports every quiet stretch's mean frequency offset, relative to wherever the SDR was tuned.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import sys
import numpy as np

path = sys.argv[1]
fs = 250000.0
raw = np.fromfile(path, np.uint8).astype(np.float32) - 127.5
iq = raw[0::2] + 1j * raw[1::2]

env = np.abs(iq)
k = 2048
sm = np.convolve(env, np.ones(k) / k, "same")
on = sm > (sm.max() * 0.35)

# instantaneous frequency
ph = np.angle(iq[1:] * np.conj(iq[:-1]))
f = ph * fs / (2 * np.pi)
on = on[1:]

win = int(0.020 * fs)                       # 20 ms windows
rows = []
for s in range(0, len(f) - win, win):
    seg = f[s:s + win]
    if not on[s:s + win].all():
        continue
    rows.append((s / fs, float(np.mean(seg)), float(np.std(seg))))

if not rows:
    print("no carrier found"); sys.exit(0)
stds = np.array([r[2] for r in rows])
# Pick the genuinely unmodulated windows by RANK, not by a threshold. The first attempt used
# max(p5*2, 150) Hz, which on a 4FSK burst admitted every window (std 700-2300 Hz is modulation, not noise) and
# so reported the biased mean while claiming it was unmodulated - a selector that selects everything is not a
# selector. An unmodulated carrier's instantaneous-frequency std is an order of magnitude below a modulated
# one's, so the gap shows up in the sorted list rather than at any fixed value.
order = np.argsort(stds)
qn = max(3, int(0.03 * len(rows)))
quiet = [rows[i] for i in order[:qn]]
print(f"{path.split('/')[-1]}: {len(rows)} keyed 20 ms windows, "
      f"std min={stds.min():.0f} p5={np.percentile(stds,5):.0f} p50={np.percentile(stds,50):.0f} Hz")
m = np.array([r[1] for r in quiet])
print(f"  quietest {qn} windows (std {quiet[0][2]:.0f}-{quiet[-1][2]:.0f} Hz):")
print(f"  carrier offset = {np.mean(m):+.1f} Hz   (sd {np.std(m):.1f})")
print(f"  at {[f'{r[0]:.2f}s' for r in sorted(quiet)[:6]]}")
m_all = np.array([r[1] for r in rows])
print(f"  all-keyed mean (modulation-biased) = {np.mean(m_all):+.1f} Hz")
