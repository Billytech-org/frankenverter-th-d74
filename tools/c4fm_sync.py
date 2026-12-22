#!/usr/bin/env python3
"""Find YSF frame sync in a C4FM capture by matched correlation, and say how well the symbols fit.

    python3 tools/c4fm_sync.py <capture.raw> [--channel 1] [--baud 4800] [--fs 48000]

The capture is 4-channel s32le at 48 kHz (what tools/iqmeas.py --out writes from an SDR capture, and what the
emulator's own transmit capture is). Written because tests/emu/ysf_demod.py finds only 4 of ~159 frames in a
signal a real receiver decodes at BER 0.3 %: a detector has to pass a known-good reference before its verdict on
our own transmitter means anything. Correlation against the 20-symbol frame sync word, over both polarities and
every symbol phase, then the hard-decision errors at the chosen alignment.

The reported `pol` is the sign a reader must apply to the samples to recover dv_tx's symbol levels. That is the
OPPOSITE sign convention to dv_rx's own `pol`, which is +1 for a stream whose +3 symbol arrives as a negative
sample; both are correct and they disagree by construction, so name the convention whenever you quote a sign.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import sys

import numpy as np

SYNC = 0xD471C9634D                      # franken/dv_ysf.h YSF_SYNC, 40 bits
LV = {0: 1, 1: 3, 2: -1, 3: -3}          # dibit -> symbol level (dv_tx.h dv_dibit_level)


def template():
    bits = [(SYNC >> (39 - i)) & 1 for i in range(40)]
    return np.array([LV[bits[2 * k] << 1 | bits[2 * k + 1]] for k in range(20)], float)


def symbols(x, sps, phase, pol):
    s = x[phase::sps] * pol
    lv = np.percentile(np.abs(s), 97)
    return s / max(lv, 1e-12) * 3.0      # scale so the outer symbols sit near +-3


def scan(cap, ch=1, fs=48000.0, baud=4800.0, force=0):
    """Correlate the frame sync word over both polarities and every symbol phase, tracking the frame grid.
    Returns a dict: pol, phase, frames (grid positions), hit (correlation > 0.8), median, errors, offgrid."""
    sps = int(round(fs / baud))
    x = np.fromfile(cap, "<i4")
    x = x[:len(x) // 4 * 4].reshape(-1, 4)[:, ch].astype(float) / 2 ** 31
    act = np.flatnonzero(np.abs(x) > 1e-4)
    if len(act) < 10 * sps:
        return None
    x = x[act[0]:act[-1] + 1]
    per = int(round(0.1 * baud))          # 480 symbols = one 100 ms YSF frame
    t = template()
    t0 = (t - t.mean()) / np.linalg.norm(t - t.mean())
    # Track the grid instead of assuming it: a transmitter's symbol clock is not exactly ours, and over 16 s a
    # 100 ppm error is nearly 8 symbols of drift - enough to make a real signal look unframed on a fixed grid.
    def track(corr, start):
        idx, hits, pos = [], [], start
        while pos + 20 < len(corr):
            lo, hi = max(0, pos - 8), min(len(corr), pos + 9)
            k = lo + int(np.argmax(corr[lo:hi]))
            idx.append(k); hits.append(corr[k]); pos = k + per
        return np.array(idx), np.array(hits)

    best = None
    for pol in ((force,) if force else (+1, -1)):
        for ph in range(sps):
            s = symbols(x, sps, ph, pol)
            if len(s) < 40:
                continue
            w = np.lib.stride_tricks.sliding_window_view(s, 20)
            wc = w - w.mean(axis=1, keepdims=True)
            corr = (wc @ t0) / np.maximum(np.linalg.norm(wc, axis=1), 1e-12)
            # Two candidate starts for the first frame: the best fixed grid, and simply the strongest
            # correlation in the first frame period (which drift cannot spoil). Score each candidate by the
            # TRACKED mean, never by the fixed-grid mean: picking the polarity on a fixed grid is how this
            # function used to choose the wrong one outright at 120 ppm, with 57 of 60 frames sitting in the
            # polarity it rejected (tests/test_c4fm_sync.py).
            seeds = {int(np.argmax(corr[:min(per, len(corr))]))}
            fscore, foff = -9, 0
            for o in range(min(per, len(corr))):
                i = np.arange(o, len(corr), per)
                if len(i) >= 2 and corr[i].mean() > fscore:
                    fscore, foff = corr[i].mean(), o
            seeds.add(foff)
            for seed in seeds:
                idx, hits = track(corr, seed)
                score = float(hits.mean()) if len(hits) else -9
                if best is None or score > best[0]:
                    best = (score, pol, ph, seed, s, corr, idx, hits)
    score, pol, ph, off, s, corr, idx, hits = best
    idx, hits = np.array(idx), np.array(hits)
    lev = np.array([-3, -1, 1, 3])
    errs = [int(np.sum(lev[np.abs(s[i:i + 20][:, None] - lev[None, :]).argmin(axis=1)] != t))
            for i in idx[hits > 0.8]]
    return dict(dur=len(x) / fs, nsym=len(s), sps=sps, pol=pol, phase=ph, off=off, frames=len(idx),
                hit=int((hits > 0.8).sum()), hit5=int((hits > 0.5).sum()), mean=float(hits.mean()),
                median=float(np.median(hits)), lo=float(hits.min()), hi=float(hits.max()),
                errors=errs, offgrid=int((corr > 0.8).sum()) - int((hits > 0.8).sum()))


def main():
    cap = sys.argv[1]
    kw = dict(ch=int(sys.argv[sys.argv.index("--channel") + 1]) if "--channel" in sys.argv else 1,
              fs=float(sys.argv[sys.argv.index("--fs") + 1]) if "--fs" in sys.argv else 48000.0,
              baud=float(sys.argv[sys.argv.index("--baud") + 1]) if "--baud" in sys.argv else 4800.0,
              force=int(sys.argv[sys.argv.index("--pol") + 1]) if "--pol" in sys.argv else 0)
    r = scan(cap, **kw)
    if r is None:
        print("no modulation"); return 1
    print(f"{cap.split('/')[-1]}: {r['dur']:.2f} s, {r['nsym']} symbols, {r['sps']} samples/symbol")
    print(f"  polarity {'+' if r['pol'] > 0 else '-'}, symbol phase {r['phase']}, grid offset {r['off']}")
    print(f"  frames on the 100 ms grid: {r['frames']}")
    print(f"  sync correlation: mean {r['mean']:+.3f}, median {r['median']:+.3f}, "
          f"min {r['lo']:+.3f}, max {r['hi']:+.3f}")
    print(f"  frames with correlation > 0.8: {r['hit']} of {r['frames']}   > 0.5: {r['hit5']}")
    if r["errors"]:
        print(f"  hard-decision sync errors there (of 20 symbols): mean {np.mean(r['errors']):.2f}, "
              f"max {max(r['errors'])}, zero-error frames {r['errors'].count(0)}")
    print(f"  correlation > 0.8 off the grid: {r['offgrid']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
