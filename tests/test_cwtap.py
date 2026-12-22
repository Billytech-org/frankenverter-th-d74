"""fkcat.py's `tap`: reading the speaker capture back out of a -DFV_CWTAP=1 module.

The capture itself can only be taken on the real radio (docs/CW.md section 6 step 1 - the emulator can play into
band B's FM detector and nowhere else), so what can be tested here is everything between the CAT reply and the
answer: that 16-sample chunks are reassembled in order and sign-extended, that the WAV is 8 kHz mono, that the
dominant frequency is found, and that a keyed tone comes back as marks and spaces rather than a solid line.

A fake radio stands in for the port. It answers FK D<nn> out of a buffer this test built, which is exactly what
the module will put there if the speaker stream carries CW audio - and if it does not, `tap` has to say so
rather than print a confident wrong number, which is why the silence case is checked too.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import math
import os
import struct
import sys
import tempfile
import unittest
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import fkcat  # noqa: E402

AT = {nm: f for nm, f, _, _ in fkcat.LAYOUT}


class FakeRadio:
    """Answers the two things `tap` asks: the whole of fv_stat, and FK D<nn>."""

    def __init__(self, samples):
        self.samples = samples
        self.ws = [0] * fkcat.NWORDS
        self.ws[AT["dbg_n"]] = len(samples)
        self.ws[AT["dbg_cap"]] = 4000
        self.asked = []

    def words(self, first, n):
        return self.ws[first:first + n]

    def ask(self, cmd, want=None):
        self.asked.append(cmd)
        k = int(cmd[4:6], 16)
        out = "FK D%02X" % k
        for i in range(16):
            j = k * 16 + i
            v = self.samples[j] if j < len(self.samples) else 0
            out += "%04X" % (v & 0xFFFF)
        return out


def keyed(pitch=800.0, rate=8000, pattern=((1, 60), (0, 60), (1, 180), (0, 60), (1, 60))):
    """A tone keyed to a pattern of (mark, milliseconds): "A" at 20 WPM, in round numbers."""
    xs, ph = [], 0.0
    for mark, ms in pattern:
        for _ in range(int(ms * rate / 1000)):
            ph += 2 * math.pi * pitch / rate
            xs.append(int(9000 * math.sin(ph)) if mark else 0)
    return xs


class Tap(unittest.TestCase):
    def run_tap(self, samples, pitch=800.0):
        r = FakeRadio(samples)
        buf, path = [], os.path.join(tempfile.mkdtemp(), "tap.wav")
        out = sys.stdout
        try:
            import io
            sys.stdout = io.StringIO()
            rc = fkcat.tap(r, path, pitch)
            text = sys.stdout.getvalue()
        finally:
            sys.stdout = out
        return rc, text, path, r

    def test_chunks_are_reassembled_in_order(self):
        xs = keyed()
        rc, text, path, r = self.run_tap(xs)
        self.assertEqual(rc, 0, text)
        with wave.open(path) as w:
            self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate()), (1, 2, 8000))
            got = struct.unpack("<%dh" % w.getnframes(), w.readframes(w.getnframes()))
        self.assertEqual(list(got), xs)
        self.assertEqual(r.asked[0], "FK D00")
        self.assertEqual(len(r.asked), (len(xs) + 15) // 16)

    def test_negative_samples_survive_the_hex(self):
        xs = [-9000, -1, 0, 1, 9000] + [0] * 11
        rc, text, path, _ = self.run_tap(xs)
        with wave.open(path) as w:
            got = struct.unpack("<%dh" % w.getnframes(), w.readframes(w.getnframes()))
        self.assertEqual(list(got)[:5], xs[:5])

    def test_it_finds_the_pitch(self):
        for hz in (600, 800, 1000):
            _, text, _, _ = self.run_tap(keyed(pitch=hz))
            self.assertIn("strongest %d Hz" % hz, text, text)

    def test_the_keying_trace_shows_marks_and_spaces(self):
        _, text, _, _ = self.run_tap(keyed())
        trace = [l for l in text.splitlines() if l.startswith("  ")][0][2:]
        self.assertIn("#", trace)
        self.assertIn(" ", trace)
        # A dit, a gap, a dah, a gap, a dit: five runs, the middle one the longest.
        runs = []
        for c in trace:
            k = "#" if c == "#" else " "
            if runs and runs[-1][0] == k:
                runs[-1][1] += 1
            else:
                runs.append([k, 1])
        marks = [n for k, n in runs if k == "#"]
        self.assertGreaterEqual(len(marks), 3, trace)
        self.assertGreater(max(marks), 2 * min(marks), "a dah should be about three dits: %s" % trace)

    def test_an_unarmed_capture_says_so_instead_of_guessing(self):
        r = FakeRadio([])
        import io
        out = sys.stdout
        try:
            sys.stdout = io.StringIO()
            rc = fkcat.tap(r, os.path.join(tempfile.mkdtemp(), "x.wav"), 800.0)
            text = sys.stdout.getvalue()
        finally:
            sys.stdout = out
        self.assertEqual(rc, 1)
        self.assertIn("never armed", text)
        self.assertEqual(r.asked, [])


if __name__ == "__main__":
    unittest.main()
