"""tools/fvfav.py (the picker's favourites over USB) against src/fv_fav.h, and tools/frankdest.py's grouped list.

The favourites block is written by Python and read by the C the radio runs, so the two are held together the
strong way: every block the tool can produce, and a few thousand it cannot, are decoded by both - the C through
build/fav_test --dump - and must agree. The write path runs against a fake radio that implements FK G / FK P as
arm/patch/fv_cat.c does (tests/test_fvmenu.py's FakeRadio), including one that stops answering half way.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import contextlib
import io
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)
import fvfav  # noqa: E402
import fvmenu  # noqa: E402
import frankdest  # noqa: E402
from test_fvmenu import FakeRadio  # noqa: E402

FAV_TEST = os.path.join(ROOT, "build", "fav_test")
HEADER = open(os.path.join(ROOT, "src", "fv_fav.h")).read()
PICK_H = open(os.path.join(ROOT, "src", "fv_pick.h")).read()
DUMP = os.path.join(ROOT, "build", "dest", "hotspot")


def define(name, text=HEADER):
    m = re.search(r"#define %s\s+(\S+)" % name, text)
    return m.group(1)


def c_decode(block):
    """(ok, [(mode, value or m17, label)]) as the radio's C reads the block."""
    with tempfile.NamedTemporaryFile(delete=False) as f:
        f.write(block)
    try:
        out = subprocess.run([FAV_TEST, "--dump", f.name], capture_output=True, text=True, check=True).stdout
    finally:
        os.unlink(f.name)
    lines = out.splitlines()
    ok = int(lines[0].split()[1])
    rows = []
    for ln in lines[1:]:
        mode, rest = ln.split(" ", 1)
        val, label = rest.split("|", 1)
        rows.append((int(mode), val if int(mode) == 5 else int(val), label))
    return ok, rows


def py_decode(block):
    return [(fvfav.MODES[f.mode], f.value, f.label) for f in fvfav.decode(block)]


class FavRadio(FakeRadio):
    """A store with 0xFF where the favourites go, as every radio has it before the first write."""

    def __init__(self, stop_after=None):
        super().__init__(bytes(fvmenu.SET_LEN))
        self.store[fvfav.OFF:fvfav.OFF + fvfav.LEN] = b"\xff" * fvfav.LEN
        self.stop_after = stop_after
        self.puts = 0

    def ask(self, cmd, want=None, tries=3):
        if cmd.startswith("FK P"):
            self.puts += 1
            if self.stop_after is not None and self.puts > self.stop_after:
                raise RuntimeError("the cable came out")
        return super().ask(cmd, want, tries)


def run_tool(radio, *argv):
    """The CLI's main() with RadioStore bound to a fake radio."""
    class S(fvfav.RadioStore):
        def __init__(self, port):
            self.st = fvmenu.Store(radio)
    old = fvfav.RadioStore
    fvfav.RadioStore = S
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = fvfav.main(["fake"] + list(argv))
    finally:
        fvfav.RadioStore = old
    return rc, buf.getvalue()


@unittest.skipUnless(os.path.exists(FAV_TEST), "build/fav_test not built (make test builds it)")
class TestAgainstC(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(int(define("FVF_OFF").rstrip("u"), 16), fvfav.OFF)
        for py, c in ((fvfav.LEN, "FVF_LEN"), (fvfav.VERSION, "FVF_VERSION"), (fvfav.N, "FVF_N"),
                      (fvfav.HDR, "FVF_HDR"), (fvfav.ENT, "FVF_ENT"), (fvfav.DST, "FVF_DST"),
                      (fvfav.LABEL, "FVF_LABEL"), (fvfav.MAXV["YSF"], "FVF_DGID_MAX")):
            self.assertEqual(py, int(define(c)), c)
        self.assertEqual(fvfav.MAGIC, (define("FVF_MAGIC0") + define("FVF_MAGIC1")).replace("'", "").encode())
        enum = re.search(r"enum \{ FVP_NONE = 0, (.*?) \};", PICK_H).group(1)
        names = [n.strip()[4:] for n in enum.split(",")]
        for i, n in enumerate(names[:5]):
            self.assertEqual(fvfav.MODES[n], i + 1)

    def test_every_tool_block_decodes_the_same_in_c(self):
        favs = [fvfav.Fav("DMR", 3101, "Alabama"), fvfav.Fav("P25", 10200), fvfav.Fav("NXDN", 65000, "NXDN WW"),
                fvfav.Fav("YSF", 0, "1234567890"), fvfav.Fav("M17", "m17-all", "x"), fvfav.Fav("DMR", 0xFFFFFF),
                fvfav.Fav("YSF", 99), fvfav.Fav("M17", "A")]
        for n in range(len(favs) + 1):
            b = fvfav.encode(favs[:n])
            ok, rows = c_decode(b)
            self.assertEqual(ok, 1)
            self.assertEqual(rows, py_decode(b))
            self.assertEqual(len(rows), n)

    def test_garbage_decodes_the_same_in_c(self):
        rnd = random.Random(7)
        agreed = shown = 0
        for t in range(600):
            b = bytearray(rnd.getrandbits(8) for _ in range(fvfav.LEN))
            if t % 3:                                  # plausible: right header, small modes, printable labels
                b[0:4] = b"FA\x01\x00"
                for e in range(fvfav.N):
                    p = fvfav.HDR + e * fvfav.ENT
                    b[p] = rnd.randrange(8)
                    for k in range(p + 3, p + 9):
                        if rnd.random() < 0.8:
                            b[k] = 0x20 if b[p] == 5 else 0
                    for k in range(p + 9, p + 19):
                        b[k] = rnd.choice(b"ABC 019-/.\x00\x07")
                b[fvfav.CHECK] = 0
                b[fvfav.CHECK] = (0x100 - sum(b)) & 0xFF
            ok, rows = c_decode(bytes(b))
            self.assertEqual(rows, py_decode(bytes(b)), "block %d: %s" % (t, b.hex()))
            self.assertEqual(bool(ok), fvfav.block_ok(bytes(b)))
            agreed += 1
            shown += len(rows)
        self.assertGreater(shown, 50, "the garbage never produced a row, so the entry rules were not compared")

    def test_never_written_and_half_written(self):
        self.assertEqual(c_decode(b"\xff" * fvfav.LEN)[1], [])
        good = fvfav.encode([fvfav.Fav("DMR", 91)])
        for i in range(fvfav.LEN):                     # every single byte wrong: the check catches it
            b = bytearray(good)
            b[i] ^= 0x5A
            self.assertEqual(c_decode(bytes(b))[1], [], "byte %d" % i)


class TestTool(unittest.TestCase):
    def test_validation(self):
        for bad in (("DMR", 0), ("DMR", 0x1000000), ("P25", 65536), ("NXDN", 0), ("YSF", 100), ("YSF", -1),
                    ("M17", ""), ("M17", "TOOLONG12"), ("M17", "BAD!"), ("XYZ", 1), ("DMR", "abc")):
            with self.assertRaises(ValueError, msg=str(bad)):
                fvfav.Fav(*bad)
        with self.assertRaises(ValueError):
            fvfav.Fav("DMR", 91, "eleven char")
        with self.assertRaises(ValueError):
            fvfav.Fav("DMR", 91, "tab\there")
        self.assertEqual(fvfav.Fav("m17", "m17-all").value, "M17-ALL ")

    def test_rows(self):
        self.assertEqual(fvfav.Fav("DMR", 3101, "Alabama").row(), "*BM 3101 Alabama")
        self.assertEqual(fvfav.Fav("DMR", 3101).row(), "*BM 3101")
        self.assertEqual(fvfav.Fav("YSF", 3, "Home").row(), "*YSF3 Home")
        self.assertEqual(fvfav.Fav("YSF", 3).row(), "*YSF3")
        self.assertEqual(fvfav.Fav("M17", "M17-ALL").row(), "*M17 M17-ALL")
        self.assertEqual(fvfav.Fav("NXDN", 65000, "1234567890").row(), "*NXDN 1234567890")
        self.assertEqual(fvfav.Fav("WX", 21080, "America").row(), "*WX>21080 America")     # WIRES-X room (mode 6)
        self.assertEqual(fvfav.Fav("WX", 1).row(), "*WX>00001")
        with self.assertRaises(ValueError):
            fvfav.Fav("WX", 100000)

    def test_plan_order(self):
        old = fvfav.encode([fvfav.Fav("DMR", 91, "WW"), fvfav.Fav("P25", 10200)])
        new = fvfav.encode([fvfav.Fav("YSF", 3), fvfav.Fav("M17", "ALL"), fvfav.Fav("DMR", 9990, "Parrot")])
        steps = fvfav.plan(old, new)
        self.assertEqual(steps[0], (0, 0))
        self.assertEqual(steps[-1], (0, ord("F")))
        cur = bytearray(old)
        for i, v in steps[:-1]:                        # every state before the last write shows nothing
            cur[i] = v
            self.assertEqual(fvfav.decode(bytes(cur)), [], "after writing %d" % i)
        cur[0] = steps[-1][1]
        self.assertEqual(bytes(cur), new)
        # from a never-written store the magic is not cleared first (it already reads as nothing), still last
        steps = fvfav.plan(b"\xff" * fvfav.LEN, new)
        self.assertEqual(steps[-1], (0, ord("F")))
        self.assertNotIn((0, 0), steps)
        self.assertEqual(fvfav.plan(new, new), [])

    def test_cli_add_list_remove(self):
        r = FavRadio()
        rc, out = run_tool(r, "list")
        self.assertEqual(rc, 0)
        self.assertIn("empty (never written), 0 favourite(s)", out)
        rc, out = run_tool(r, "add", "DMR", "3101", "--label", "Alabama")
        self.assertEqual(rc, 0, out)
        self.assertIn("read back and verified", out)
        rc, out = run_tool(r, "add", "YSF", "3", "--label", "Home room")
        rc, out = run_tool(r, "add", "M17", "M17-ALL", "--at", "1")
        blk = bytes(r.store[fvfav.OFF:fvfav.OFF + fvfav.LEN])
        self.assertEqual([f.row() for f in fvfav.decode(blk)], ["*M17 M17-ALL", "*BM 3101 Alabama", "*YSF3 Home room"])
        if os.path.exists(FAV_TEST):
            self.assertEqual(c_decode(blk)[1], py_decode(blk))
        n = len(r.asked)
        rc, out = run_tool(r, "add", "DMR", "3101", "--label", "Alabama")
        self.assertIn("already slot 2", out)
        self.assertFalse(any(c.startswith("FK P") for c in r.asked[n:]), "a duplicate writes nothing")
        rc, out = run_tool(r, "remove", "1")
        self.assertEqual(rc, 0)
        blk = bytes(r.store[fvfav.OFF:fvfav.OFF + fvfav.LEN])
        self.assertEqual([f.row() for f in fvfav.decode(blk)], ["*BM 3101 Alabama", "*YSF3 Home room"])
        rc, out = run_tool(r, "clear")
        blk = bytes(r.store[fvfav.OFF:fvfav.OFF + fvfav.LEN])
        self.assertTrue(fvfav.block_ok(blk))
        self.assertEqual(fvfav.decode(blk), [])
        # only the block was ever touched
        self.assertEqual(r.store[:fvfav.OFF], bytes(fvfav.OFF))
        self.assertEqual(r.store[fvfav.OFF + fvfav.LEN:], bytes(fvmenu.SET_LEN - fvfav.OFF - fvfav.LEN))

    def test_cli_full(self):
        r = FavRadio()
        for tg in range(1, 9):
            self.assertEqual(run_tool(r, "add", "DMR", str(tg))[0], 0)
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                run_tool(r, "add", "DMR", "9")

    def test_interrupted_write_shows_nothing_and_a_rerun_finishes(self):
        r = FavRadio()
        run_tool(r, "add", "DMR", "91", "--label", "WW")
        r.stop_after, r.puts = 5, 0
        with self.assertRaises(RuntimeError):
            run_tool(r, "add", "P25", "10200", "--label", "NA")
        blk = bytes(r.store[fvfav.OFF:fvfav.OFF + fvfav.LEN])
        self.assertEqual(fvfav.decode(blk), [], "half a write must read as no favourites, not a mixture")
        if os.path.exists(FAV_TEST):
            self.assertEqual(c_decode(blk)[1], [])
        # the old list is gone from view, but the rest of it is still in the block: re-adding both completes it
        r.stop_after = None
        run_tool(r, "add", "DMR", "91", "--label", "WW")
        run_tool(r, "add", "P25", "10200", "--label", "NA")
        blk = bytes(r.store[fvfav.OFF:fvfav.OFF + fvfav.LEN])
        self.assertEqual([f.row() for f in fvfav.decode(blk)], ["*BM 91 WW", "*P25 NA"])

    def test_d74_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "x.d74")
            open(p, "wb").write(b"\x00" * 0x100 + b"\xff" * 0x50000)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(fvfav.main([p, "add", "NXDN", "10200", "--label", "NA"]), 0)
            data = open(p, "rb").read()
            blk = data[0x100 + fvfav.OFF:0x100 + fvfav.OFF + fvfav.LEN]
            self.assertEqual([f.row() for f in fvfav.decode(blk)], ["*NXDN NA"])
            self.assertEqual(data[:0x100 + fvfav.OFF], b"\x00" * 0x100 + b"\xff" * fvfav.OFF)
            self.assertEqual(data[0x100 + fvfav.OFF + fvfav.LEN:], b"\xff" * (0x50000 - fvfav.OFF - fvfav.LEN))


class TestFrankdest(unittest.TestCase):
    def test_groups_expand_and_drop(self):
        names = {9: "LOCAL", 91: "WORLD-WIDE", 3101: "ALABAMA", 3102: "ALASKA", 3156: "WYOMING", 31011: "GULF"}
        g, w = frankdest.expand_groups([("A", [9, 91, 12345]), ("B", [(3101, 3156)]), ("C", [(31010, 31019)]),
                                        ("D", [777])], names)
        self.assertEqual(g, [("A", [9, 91]), ("B", [3101, 3102, 3156]), ("C", [31011])])
        self.assertTrue(any("12345" in x and "DROPPED" in x for x in w))
        self.assertTrue(any("777" in x for x in w))
        g, w = frankdest.expand_groups([("", [9, 9990, 4242])], names, strict=False)
        self.assertEqual(g, [("", [9, 9990, 4242])], "--tgs keeps what the operator typed")
        self.assertEqual(frankdest.heading("BM", "States"), "[BM States]")

    @unittest.skipUnless(os.path.isdir(DUMP), "no kept hotspot dump at build/dest/hotspot")
    def test_committed_header_is_the_generators_output(self):
        """arm/patch/fv_dest_data.h is committed; it must be exactly what the kept dump generates today."""
        with tempfile.TemporaryDirectory() as d:
            subprocess.run([sys.executable, os.path.join(ROOT, "tools", "frankdest.py"), "--from", DUMP, "-o", d],
                           check=True, capture_output=True)
            got = open(os.path.join(d, "fv_dest_data.h")).read()
            tgs = open(os.path.join(d, "talkgroups.csv")).read().splitlines()
        self.assertEqual(got, open(os.path.join(ROOT, "arm", "patch", "fv_dest_data.h")).read())
        rows = re.findall(r'\{ (\d), +(\d+), +(\d+), "([^"]*)" \}', got)
        n = int(re.search(r"#define FV_DEST_N (\d+)", got).group(1))
        self.assertEqual(len(rows), n)
        heads = [r for r in rows if r[0] == "0"]
        self.assertEqual([h[3] for h in heads], ["[YSF by DG-ID]", "[Wires-X]", "[BM World]", "[BM USA]", "[BM Alabama]",
                                                 "[BM Regions]", "[BM States]"])
        # WIRES-X v1 (docs/WIRESX.md): status, disconnect, and the four listed rooms, right after the YSF rooms
        wx = [(int(r[1]), int(r[2]), r[3]) for r in rows if r[0] == "7"]
        self.assertEqual(wx, [(0, 0, "Status"), (1, 0, "Disconnect"), (2, 1, "Parrot"), (2, 2034, "XX-Alabama Link"),
                              (2, 112, "US-AMERICA"), (2, 10200, "US-North America")])
        dmr = [int(r[2]) for r in rows if r[0] == "1"]
        for must in (9, 91, 93, 310, 311, 3100, 3101, 9990):       # the old list is all still there
            self.assertIn(must, dmr)
        names = frankdest.read_tg_names(DUMP)
        for t in dmr:                                              # every one validated against the hotspot
            self.assertTrue(t in names or t in frankdest.TG_FALLBACK, t)
        self.assertLessEqual(frankdest.PICK_MODES + frankdest.FAV_N + n, frankdest.PICK_MAX)
        self.assertEqual(len(tgs) - 1, len(set(dmr)), "the card's Callsign List has each talkgroup once")
        for r in rows:
            self.assertLessEqual(len(r[3]), 16)
            self.assertTrue(all(0x20 <= ord(c) <= 0x7E for c in r[3]))

    def test_picker_bounds_agree(self):
        src = open(os.path.join(ROOT, "arm", "patch", "fv_picker.c")).read()
        self.assertEqual(int(re.search(r"#define FV_PICK_MODES (\d+)", src).group(1)), frankdest.PICK_MODES)
        self.assertEqual(int(define("FVF_N")), frankdest.FAV_N)
        self.assertIn("FV_PICK_MAX <= 0xF0", src)
        self.assertEqual(frankdest.PICK_MAX, 0xF0)


if __name__ == "__main__":
    unittest.main()
