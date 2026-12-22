"""Every table hooks.json relocates must have all of its static references hooked (audit B7 / B9 / B10).

tools/addrrefs.py (TH-D74) lists every way the firmware can reach an address range - literal pool word, `adr`,
a raw word in another table, a branch - and tests/refcover.py checks each one against the hook list. This test
runs that pair over every `copy` hook, so a table relocated later is covered without being listed here, and
records the numbers the documents quote.

Two raw words in the list-editor tables are font bitmap rows whose value happens to equal a table address
(their neighbours are glyph rows); they are named as data, not hooked.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import json
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FV = os.path.dirname(HERE)
TH = os.environ.get("TH_D74", "../TH-D74")
ADDRREFS = os.path.join(TH, "tools", "addrrefs.py")
HOOKS = os.path.join(FV, "arm", "patch", "hooks.json")
DATA_WORDS = ["0xC012C638", "0xC012C64C"]          # font bitmap rows, proved by their neighbours
MENU = ("items", "pages", "nummap", "numdesc", "txtmap", "txtdesc", "listmap", "listdesc")


def copies():
    for h in json.load(open(HOOKS))["hooks"]:
        if h["type"] == "copy":
            lo = int(h["from"], 16)
            yield h["name"], lo, lo + h["len"]


def cover(lo, hi):
    """(references, sites, missing lines) for one range."""
    refs = subprocess.run([sys.executable, ADDRREFS, hex(lo), hex(hi)], capture_output=True, text=True)
    out = subprocess.run([sys.executable, os.path.join(HERE, "refcover.py"), HOOKS, hex(lo), hex(hi)]
                         + sum((["--data", d] for d in DATA_WORDS), []),
                         input=refs.stdout, capture_output=True, text=True)
    m = re.search(r"(\d+) references, (\d+) sites", out.stdout)
    missing = [l for l in out.stdout.splitlines() if l.startswith("NOT HOOKED")]
    return int(m.group(1)), int(m.group(2)), missing


@unittest.skipUnless(os.path.exists(ADDRREFS), "needs the TH-D74 checkout for tools/addrrefs.py")
class Coverage(unittest.TestCase):
    def test_every_relocated_table_is_fully_hooked(self):
        total_refs = total_sites = 0
        menu_refs = menu_sites = 0
        for name, lo, hi in copies():
            refs, sites, missing = cover(lo, hi)
            self.assertEqual(missing, [], f"{name} ({lo:#x}-{hi:#x}): references with no hook: {missing}")
            total_refs, total_sites = total_refs + refs, total_sites + sites
            if name in MENU:
                menu_refs, menu_sites = menu_refs + refs, menu_sites + sites
        # the figures the chapter and PLAN.md quote; they change only when a table or a hook does
        self.assertEqual((menu_refs, menu_sites), (58, 37), "the menu's eight tables")
        self.assertEqual((total_refs, total_sites), (67, 44), "all ten relocated tables")
