"""The status byte fv_cat_fk leaves for the stock CAT dispatcher (arm/patch/fv_cat.c, FK_SYNC).

Status 1 tells the dispatcher another task will post "CAT done" and drain the line queue; status 2 = done now. An FK
answer is synchronous, and returning 1 left every FK line in the stock 24-slot ring, so a later drain or status-2 pop
re-ran an old line (`FK A`, `FK T` keyed twice). Every synchronous FK answer must return 2; only FK T / R / Z keep 1,
because Kenwood's TX / RX handler they call posts "CAT done" itself. Fails on the source before 2026-12-26.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import os
import re
import shutil
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "arm", "patch", "fv_cat.c")


def fk_body():
    """fv_cat_fk's body after the preprocessor (comments gone, FK_SYNC expanded, no includes)."""
    text = re.sub(r"^#include.*$", "", open(SRC).read(), flags=re.M)
    cpp = shutil.which("cpp") or shutil.which("gcc")
    args = [cpp] + (["-E"] if cpp.endswith("gcc") else []) + ["-P", "-x", "c", "-"]
    out = subprocess.run(args, input=text, capture_output=True, text=True, check=True).stdout
    i = out.index("int fv_cat_fk(const volatile uint8_t *cmd, int len, volatile uint8_t *ctx)\n{")
    depth, j = 0, out.index("{", i)
    for k in range(j, len(out)):
        depth += {"{": 1, "}": -1}.get(out[k], 0)
        if depth == 0:
            return out[j:k + 1]
    raise AssertionError("unbalanced fv_cat_fk")


class TestCatStatus(unittest.TestCase):
    def test_answers_are_done_now(self):
        stores = [s.strip() for s in re.findall(r"\*ctx = ([^;]+);", fk_body())]
        self.assertGreater(len(stores), 10)
        self.assertNotIn("1", stores, "a synchronous FK answer returns status 1: the line stays queued and is re-run")
        cond = [s for s in stores if "?" in s]
        self.assertEqual(len(cond), 1, stores)
        self.assertRegex(cond[0], r"op == 'T' \|\| op == 'R' \|\| op == 'Z'\) \? 1 : 2")


if __name__ == "__main__":
    unittest.main()
