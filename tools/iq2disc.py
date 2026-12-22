#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""iq2disc.py - an off-air I/Q burst -> 48 kHz 16-bit discriminator PCM for `fv_host rx`.

    iq2disc.py CAPTURE FS OUT.pcm t0:t1 [--outer N] [--invert] [--bw HZ] [--dc FRAC]

This is how the receiver gets tested against real transmitters instead of against our own
modulator (tests/air_rx.sh, docs/LESSONS.md 2026-12-14). CAPTURE is rtl_sdr 8-bit I/Q at FS
samples/s; the window t0:t1 is demodulated, the carrier removed, resampled to 48 kHz and scaled
so the outer C4FM symbol lands on --outer counts.

  --outer N   int16 amplitude of the outer symbol (default 3400, what fv_tx's own YSF output
              measures, so the fixture matches the selftest's level). The receiver estimates
              gain, so it decodes over at least a 540:1 range; sweep this to prove that.
  --invert    negate the samples. The receiver auto-detects polarity; sweep this to prove it.
  --bw HZ     low-pass the complex baseband at +-HZ before demodulating, i.e. simulate a
              receive IF filter 2*HZ wide. Decoding needs >= 5 kHz (FT2D needs 7 kHz, the
              MMDVM modem 5 kHz); a 6 kHz D-STAR-grade filter passes both.
  --dc FRAC   add FRAC * outer of DC, as a receiver tuned off frequency would see. A reference
              N Hz low reads an on-frequency carrier as N Hz of deviation. Survives +-2.0.

Carrier removal is the envelope-weighted mean instantaneous frequency. NOT median(IF): that
returned exactly +0.000 kHz on two different captures and is not a measurement.
"""
import argparse
import numpy as np
from fractions import Fraction
from scipy.signal import firwin, resample_poly, lfilter

FS2 = 48000.0
p = argparse.ArgumentParser()
p.add_argument("capture"); p.add_argument("fs", type=float); p.add_argument("out")
p.add_argument("window", help="t0:t1 in seconds")
p.add_argument("--outer", type=float, default=3400.0)
p.add_argument("--invert", action="store_true")
p.add_argument("--bw", type=float, default=7000.0)
p.add_argument("--dc", type=float, default=0.0)
a = p.parse_args()
t0, t1 = (float(v) for v in a.window.split(":"))

raw = np.memmap(a.capture, dtype=np.uint8, mode="r")
s = raw[2 * int(t0 * a.fs):2 * int(t1 * a.fs)].astype(np.float32) - 127.5
z = (s[0::2] + 1j * s[1::2]).astype(np.complex64)

inst = np.angle(z[1:] * np.conj(z[:-1])) * a.fs / (2 * np.pi)
w = np.abs(z[1:]) ** 2
off = float(np.sum(inst * w) / np.sum(w))
z = z * np.exp(-2j * np.pi * off * np.arange(len(z)) / a.fs).astype(np.complex64)

fr = Fraction(int(FS2), int(a.fs)).limit_denominator(100000)
z = resample_poly(z, fr.numerator, fr.denominator)
z = lfilter(firwin(127, min(a.bw, FS2 / 2 - 1000) / (FS2 / 2)), 1.0, z)[64:]

f = np.angle(z[1:] * np.conj(z[:-1])) * FS2 / (2 * np.pi)
f = f - np.median(f)
outer_hz = (abs(np.percentile(f, 99.0)) + abs(np.percentile(f, 1.0))) / 2
x = f / outer_hz * a.outer * (-1.0 if a.invert else 1.0) + a.dc * a.outer
np.clip(x, -32767, 32767).astype(np.int16).tofile(a.out)
print(f"{t0:.2f}-{t1:.2f}s carrier {off:+.0f} Hz, outer {outer_hz:.0f} Hz, {len(x)/FS2:.2f} s "
      f"-> outer {a.outer:.0f}{', INVERTED' if a.invert else ''}, IF {2*a.bw/1000:.1f} kHz wide, "
      f"DC {a.dc:+.2f} outer -> {a.out}")
