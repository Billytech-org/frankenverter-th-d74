"""The polarity detector is load-bearing, so it gets its own tests.

tools/c4fm_sync.py is now the only thing standing between an inverted transmitter and the air: our own receiver
auto-detects polarity (src/dv_rx.h), so no decode test can judge the sign of what we transmit (docs/LESSONS.md,
2026-12-12). The detector it replaced, tests/emu/ysf_demod.py, found 4 of about 159 frames in an FT2D
transmission that a hotspot decodes at 0.1-0.3 % BER - a detector that cannot see a working signal cannot
convict a broken one. These tests build a signal whose polarity is known by construction and check that the
detector reports it, in both directions, at every symbol phase, and with noise and clock drift present.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import os
import sys

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import c4fm_sync  # noqa: E402

FS, BAUD, SPS = 48000.0, 4800.0, 10
PER = 480                       # symbols in one 100 ms YSF frame


def ysf_signal(pol=1, frames=20, phase=0, drift_ppm=0.0, noise=0.0, seed=7):
    """A YSF-shaped symbol stream: the frame sync word every 100 ms, random dibits elsewhere.

    The convention is defined here in terms of the symbol levels, not in terms of the detector's answer, so
    that these tests are not circular: a stream built with pol=p carries each symbol as level*p, so p is the
    sign a reader must apply to recover dv_tx's levels. Returned in the emulator's McASP layout, which is what
    both the detector and modlevel read: 4 channels of s32 with the modulation in channel 1.
    """
    rng = np.random.default_rng(seed)
    t = c4fm_sync.template()
    sym = rng.choice(np.array([-3.0, -1.0, 1.0, 3.0]), frames * PER)
    for f in range(frames):
        sym[f * PER:f * PER + len(t)] = t
    x = np.repeat(sym, SPS) * pol             # level*pol: a reader must apply pol to get the levels back
    if drift_ppm:                             # a transmitter clocked slightly off ours
        n = len(x)
        x = np.interp(np.arange(n) * (1 + drift_ppm * 1e-6), np.arange(n), x)
    if noise:
        x = x + rng.normal(0, noise, len(x))
    x = np.concatenate([np.zeros(phase), x, np.zeros(SPS)])
    y = np.zeros((len(x), 4), "<i4")
    y[:, 1] = np.clip(x / 8.0, -1, 1) * (2 ** 31 - 1)
    return y


def write(tmp_path, y, name="cap.raw"):
    p = os.path.join(str(tmp_path), name)
    y.tofile(p)
    return p


@pytest.mark.parametrize("pol", (1, -1))
def test_reports_the_polarity_it_was_given(tmp_path, pol):
    r = c4fm_sync.scan(write(tmp_path, ysf_signal(pol=pol)))
    assert r is not None
    assert r["pol"] == pol
    assert r["hit"] == r["frames"] >= 19
    assert r["median"] > 0.99


@pytest.mark.parametrize("pol", (1, -1))
def test_the_wrong_polarity_finds_nothing(tmp_path, pol):
    """Forcing the other sign must not merely score lower - it must find no frames at all, which is what the
    on-air comparison showed for both the reference radio and ours (docs/ONAIR_20261212.md)."""
    cap = write(tmp_path, ysf_signal(pol=pol))
    assert c4fm_sync.scan(cap, force=-pol)["hit"] == 0


@pytest.mark.parametrize("phase", range(SPS))
def test_every_symbol_phase(tmp_path, phase):
    r = c4fm_sync.scan(write(tmp_path, ysf_signal(pol=-1, phase=phase)))
    assert r["pol"] == -1 and r["hit"] == r["frames"] >= 19


def test_survives_noise_and_clock_drift(tmp_path):
    """A free-running transmitter is not locked to our clock. A fixed frame grid made a real FT2D look
    unframed (mean correlation 0.120); the tracking grid read 109 of 159 frames in the same capture."""
    r = c4fm_sync.scan(write(tmp_path, ysf_signal(pol=-1, frames=60, drift_ppm=120.0, noise=0.35)))
    assert r["pol"] == -1
    assert r["hit"] >= 0.9 * r["frames"] >= 50


def test_silence_is_reported_as_nothing(tmp_path):
    assert c4fm_sync.scan(write(tmp_path, np.zeros((48000, 4), "<i4"))) is None
