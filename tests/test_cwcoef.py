"""tools/cwcoef.py: the CW coefficient table the ARM carries must match the header the DSP uses.

The table is generated on a host with a real cosine; the header computes the same numbers with a five-term
Taylor series, which is what a host test and the emulator use. If the two ever drift, the DSP filters at a
frequency the ARM does not think it is filtering at, and the only symptom is a decoder that is quietly deaf.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import os
import re
import struct
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "cwcoef.py")


class CwCoef(unittest.TestCase):
    def test_header_and_table_agree(self):
        r = subprocess.run(["python3", TOOL, "--check"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("0 mismatches", r.stdout)

    def test_emits_a_usable_table(self):
        out = subprocess.run(["python3", TOOL], capture_output=True, text=True, check=True).stdout
        n = int(re.search(r"#define FV_CW_PITCH_N (\d+)", out).group(1))
        lo = int(re.search(r"#define FV_CW_PITCH_MIN (\d+)", out).group(1))
        step = int(re.search(r"#define FV_CW_PITCH_STEP (\d+)", out).group(1))
        rows = re.findall(r"\{ ((?:0x[0-9A-F]{8}UL(?:, )?){9}) \}", out)
        self.assertEqual(len(rows), n)
        # Menu 170's own range and step must be reachable: 800 Hz is the default and 100 Hz is its step.
        self.assertLessEqual(lo, 300)
        self.assertEqual(100 % step, 0)
        self.assertEqual((800 - lo) % step, 0)
        self.assertGreaterEqual(lo + step * (n - 1), 1200)
        # Row for 800 Hz: the centre bin's 2cos(w) must be 2cos(2*pi*800/48000).
        import math
        row = [int(x, 16) for x in rows[(800 - lo) // step].replace("UL", "").split(", ")]
        got = struct.unpack("<f", struct.pack("<I", row[3]))[0]
        self.assertAlmostEqual(got, 2 * math.cos(2 * math.pi * 800 / 48000), places=6)
        # and the three bins must be 250 Hz apart, which is the window's own bin spacing (48000 / 192).
        for i, hz in enumerate((800 - 250, 800, 800 + 250)):
            c = struct.unpack("<f", struct.pack("<I", row[3 * i + 1]))[0]
            self.assertAlmostEqual(c, math.cos(2 * math.pi * hz / 48000), places=6)


if __name__ == "__main__":
    unittest.main()
