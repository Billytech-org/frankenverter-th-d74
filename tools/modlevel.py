#!/usr/bin/env python3
"""The four C4FM levels of a transmit capture, in full scale, the deviation scale they imply, and their ratio.

    python3 tools/modlevel.py <capture.raw> <MODE>          MODE: DMR P25 NXDN M17 YSF DSTAR

The capture is the emulator's McASP file (4 channels of s32, channel 1 = modulation, 48 kHz; tests/emu/bemu.py
Radio.transmit). Unlike an off-air measurement this signal is noiseless, so the symbol levels are exact: what
this measures is whether the image transmits at the deviation the engine was told to use. FV_TX_FS_PER_KHZ and
fv_dev_khz are read from src/fv_engine.h, so the expectation follows the source and not a number written twice.

Two things are asserted, not one: the outer level against the deviation asked for, and outer / inner against
C4FM's 3.00. Until 2026-12-12 only the level was, and a signal whose four levels had collapsed to two would
print `ratio 1.00` and still exit 0.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import os
import re
import sys

import numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
HDR = os.path.join(ROOT, "src", "fv_engine.h")
TXH = os.path.join(ROOT, "franken", "dv_tx.h")


def modes():
    """DV_MODE_* in declaration order, read out of franken/dv_tx.h.

    It used to be a tuple written here by hand, and it had M17 and YSF the wrong way round. Everything indexed
    by it was then wrong for those two modes: the shape factor this tool reports, the expectation in
    tests/emu/b_dsp.py, and a "fix" to fv_dev_khz[YSF] that silently changed M17 instead (docs/LESSONS.md,
    2026-12-12). A mode order is not a thing to write down twice.
    """
    m = re.search(r"enum \{ (DV_MODE_NONE[^}]*)\}", open(TXH).read()).group(1)
    return tuple(e.strip().split(" =")[0].replace("DV_MODE_", "") for e in m.split(","))


MODES = modes()


def engine_scale():
    """(FV_TX_FS_PER_KHZ, fv_dev_khz[]) as the engine has them now.

    fv_dev_khz is one labelled row per mode now, because an unlabelled row of seven bare numbers is how a
    measured YSF deviation ended up in M17's row (docs/LESSONS.md, 2026-12-12), so the comments come out here.
    """
    h = open(HDR).read()
    fs = float(re.search(r"#define FV_TX_FS_PER_KHZ\s+([0-9.]+)f", h).group(1))
    body = re.search(r"fv_dev_khz\[7\] = \{(.*?)\};", h, re.S).group(1)
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S).replace("f", "")
    dev = [float(v) for v in body.split(",") if v.strip()]
    if len(dev) != 7:
        raise ValueError(f"fv_dev_khz parsed as {dev}")
    return fs, dev


def levels(path, fs_hz=48000.0, baud=4800.0):
    """The four symbol levels in full scale, at the symbol phase that clusters best: (levels, error, symbols).

    Symbol slots with no modulation are dropped before clustering. DMR is TDMA: a transmission is 27.5 ms
    bursts with gaps between them, and the span from the first active sample to the last holds both. Left in,
    the gaps are about half the slots and sit at zero, so the two inner cluster centres are pulled onto them
    and the outer / inner ratio reads far too high - 5.208 on 2026-12-13, against the 3.000 of a C4FM signal
    that was in fact correct (PLAN T10 saw the same thing from the air: "a TDMA burst seen by a four-level
    clusterer reads low with a ratio over 4.4"). A gap is not a symbol.

    This hides nothing: a gap inside a transmission is a transmitter fault, and it is measured where it
    belongs, by b_dsp.py span_rec() and the engine's own mod_starve counter, not by a level histogram. A
    signal that sends only the outer two symbols still reads ratio 1.00 here, which is the check's purpose.
    """
    x = np.fromfile(path, "<i4")
    x = x[:len(x) // 4 * 4].reshape(-1, 4)[:, 1].astype(float) / 2 ** 31
    act = np.flatnonzero(np.abs(x) > 1e-4)
    if len(act) < 2000:
        return None, None, 0
    y = x[act[0]:act[-1] + 1]
    sps = int(round(fs_hz / baud))
    best = None
    for ph in range(sps):
        s = y[ph::sps]
        lv = np.percentile(np.abs(s), 97)
        s = s[np.abs(s) > 0.08 * lv]              # drop the gaps; an inner symbol sits at 0.333 of the outer
        if len(s) < 200:
            continue
        err = np.mean(np.min(np.abs(s[:, None] - (np.array([-1, -1 / 3, 1 / 3, 1]) * lv)[None, :]), axis=1)) / lv
        if best is None or err < best[0]:
            best = (err, s)
    if best is None:
        return None, None, 0
    err, s = best
    c = np.percentile(s, [12.5, 37.5, 62.5, 87.5])
    for _ in range(60):
        lab = np.argmin(np.abs(s[:, None] - c[None, :]), axis=1)
        for i in range(4):
            if np.any(lab == i):
                c[i] = s[lab == i].mean()
        c.sort()
    return c, err, len(s)


def outer_fs(path):
    """The outer symbol level in full scale (mean of the two extreme clusters), or None."""
    c, err, n = levels(path)
    return None if c is None else (abs(c[0]) + abs(c[3])) / 2


def ratio(path):
    """outer / inner, which is 3.00 for C4FM and 1.00 for a two-level signal. None if nothing was transmitted.

    The outer level alone does not say the signal is C4FM. A transmitter that emitted only the outer two symbols
    - every bit pair mapped to +-3 - measures the right outer level and the right deviation and is undecodable,
    and that is not a hypothetical: the dashboard reported ratio 1.01 on 2026-12-12 and the whole afternoon went
    into it (it was the dashboard's missing DC removal, but nothing in this file would have caught the real
    thing). So the ratio is measured and asserted next to the level, not printed beside it.
    """
    c, err, n = levels(path)
    if c is None:
        return None
    outer, inner = (abs(c[0]) + abs(c[3])) / 2, (abs(c[1]) + abs(c[2])) / 2
    return outer / max(inner, 1e-9)


if __name__ == "__main__":
    cap, mode = sys.argv[1], sys.argv[2].upper()
    fs, dev = engine_scale()
    m = MODES.index(mode)
    c, err, n = levels(cap)
    if c is None:
        print(f"{cap}: no modulation"); sys.exit(1)
    outer, inner = (abs(c[0]) + abs(c[3])) / 2, (abs(c[1]) + abs(c[2])) / 2
    want = dev[m] * fs
    print(f"{os.path.basename(cap)}  {mode}  {n} symbols, clustering error {err:.3f}")
    print("  levels (FS):  " + "   ".join(f"{v:+.5f}" for v in c))
    print(f"  outer {outer:.5f} FS, inner {inner:.5f} FS, ratio {outer / max(inner, 1e-9):.2f} (C4FM wants 3.00)")
    print(f"  the engine asks for {dev[m]} kHz x {fs} = {want:.5f} FS   ->  measured / asked = {outer / want:.3f}x")
    rat, c4fm = outer / max(inner, 1e-9), mode != "DSTAR"
    bad = []
    if abs(outer / want - 1) >= 0.15:
        bad.append(f"outer level {outer / want:.3f}x the asked {want:.5f} FS (want 1.000 +-0.15)")
    if c4fm and abs(rat / 3.0 - 1) >= 0.10:
        bad.append(f"outer / inner {rat:.2f} (C4FM wants 3.00 +-10%): the four levels are not where they belong")
    if not c4fm:
        print("  ratio not checked: D-STAR is two-level GMSK, not C4FM")
    for b in bad:
        print(f"  FAIL  {b}")
    print("  PASS" if not bad else "")
    sys.exit(2 if bad else 0)
