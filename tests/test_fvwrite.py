"""tools/fvwrite.py, the install wizard's USB write (step 6) and check (step 8), docs/WIZARD.md W4, against the
byte-level fake radio with FK P compare-and-swap semantics (tests/fakeradio.py: 'C' on a wrong claim, 'E' on a byte
the store would not take, lost replies, a second writer).

What is proved: the plan is fvd74.plan's step list, byte for byte; only the planned bytes change; a refusal, a
failure, a lost reply and a second writer each stop (or resolve) exactly as documented, with the radio's state and
the Menu 800 / 810 recovery in the message; the write guard refuses everything but FK P to the plan's own offsets,
in Python and in web/writeguard.js (run under node), and the two carry the same regions and pattern.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)
import fakeradio  # noqa: E402
import fkcat  # noqa: E402
import fvd74  # noqa: E402
import fvread  # noqa: E402
import fvwrite  # noqa: E402
from test_fvread import WRITES  # noqa: E402

RAW = {"call": "N0CALL", "memo": None, "entry": None, "dmr_id": "3112345", "p25_id": None, "nxdn_id": "1234",
       "slot": 2, "cc": "1", "favourites": [{"mode": "DMR", "value": "3100", "label": "USA"}]}
# a radio straight after a full reset + a restore of a pre-Frank backup: 610 blank, Frank blocks never saved
NEW = dict(RAW, call="N0CALX", memo="D74", favourites=[{"mode": "DMR", "value": "3100", "label": "USA"},
                                                         {"mode": "YSF", "value": "2", "label": ""}])


def blank():
    p = fakeradio.FakePort("probe")
    p.store[0x2B0:0x2B0 + 73] = bytes(73)
    p.store[0xF00:0x1000] = b"\xff" * 0x100
    return p


def plan_on(port, raw=RAW):
    return fvwrite.plan(fkcat.Radio(port), raw)


def puts(port):
    return [x for x in port.lines if x.startswith("FK P")]


class Plan(unittest.TestCase):
    def test_same_step_list_as_the_file_route(self):
        for mk in (blank, lambda: fakeradio.FakePort("probe"), lambda: fakeradio.FakePort("full")):
            port = mk()
            p = plan_on(port, NEW)
            img = bytes(port.store)
            steps, _, _ = fvd74.plan(lambda o, n: img[o:o + n], fvd74.values(NEW))
            self.assertEqual([tuple(s) for s in p["steps"]], steps)
            self.assertTrue(all(fvwrite.in_regions(o) for o, _ in steps))

    def test_plan_reads_only(self):
        port = blank()
        before = bytes(port.store)
        p = plan_on(port, NEW)
        self.assertEqual(puts(port), [])
        self.assertTrue(all(fvread.allowed(x) for x in port.lines))
        self.assertEqual(bytes(port.store), before)
        fields = {c["field"]: (c["old"], c["new"]) for c in p["changes"]}
        self.assertEqual(fields["Menu 610 entry 1 call sign"], ("(blank)", "N0CALX"))
        self.assertEqual(fields["Frank settings block"], ("never saved", "valid"))
        self.assertEqual(fields["DMR id (650)"], ("not set", "3112345"))
        self.assertEqual(fields["NXDN id (670)"], ("none", "1234"))
        json.dumps(p)                                            # the page carries it as JSON

    def test_w1_order(self):
        p = plan_on(fakeradio.FakePort("full"), NEW)
        offs = [o for o, _ in p["steps"]]
        v1 = [i for i, o in enumerate(offs) if 0xFF0 <= o < 0x1000]
        self.assertEqual(p["steps"][v1[0]], [0xFF2, 0xFF])          # version byte to FF first
        self.assertEqual(offs[v1[-1]], 0xFF2)                       # and back last
        self.assertEqual(offs[v1[-2]], 0xFFF)                       # the check just before it
        fav = [i for i, o in enumerate(offs) if 0xF00 <= o < 0xFA0]
        self.assertEqual(offs[fav[0]], 0xF00)                       # favourites: magic cleared first
        self.assertEqual(offs[fav[-1]], 0xF00)                      # and written last
        mc = [i for i, o in enumerate(offs) if 0x2B0 <= o < 0x2B0 + 73]
        self.assertEqual(offs[mc[-1]], 0x2B0)                       # 610: selection byte last
        self.assertTrue(v1[-1] < fav[0] < mc[0], "Frank blocks, then favourites, then 610")

    def test_bad_values_refused(self):
        for bad in (dict(RAW, dmr_id="0"), dict(RAW, call="n0call!"), dict(RAW, nxdn_id="70000")):
            with self.assertRaises(ValueError):
                plan_on(fakeradio.FakePort("probe"), bad)


class Execute(unittest.TestCase):
    def write(self, port, raw=NEW, **kw):
        p = plan_on(port, raw)
        before = bytes(port.store)
        for k, v in kw.items():
            setattr(port, k, v)
        res = fvwrite.execute(fkcat.Radio(port), p)
        return p, res, before

    def test_writes_exactly_the_plan_and_checks(self):
        port = blank()
        p, res, before = self.write(port)
        self.assertTrue(res["ok"], res["message"])
        self.assertEqual(res["written"], len(p["steps"]))
        diff = {i for i in range(fakeradio.SET_LEN) if before[i] != port.store[i]}
        self.assertTrue(diff and diff <= set(p["offsets"]), "only planned bytes changed")
        sent = puts(port)
        self.assertEqual(len(sent), len(p["steps"]))
        for line, (off, b) in zip(sent, p["steps"]):
            self.assertEqual(line[:9] + line[11:], "FK P%05X%02X" % (off, b))
        rows = fvwrite.read_and_check(fkcat.Radio(port), NEW)[1]
        self.assertTrue(all(x["ok"] for x in rows), rows)
        self.assertIn("Favourites", [x["field"] for x in rows])

    def test_second_run_writes_nothing(self):
        port = blank()
        self.write(port)
        n = len(puts(port))
        p = plan_on(port, NEW)
        self.assertEqual((p["steps"], p["changes"]), ([], []))
        res = fvwrite.execute(fkcat.Radio(port), p)
        self.assertTrue(res["ok"])
        self.assertEqual((res["written"], len(puts(port))), (0, n))

    def test_lost_replies_are_resolved_by_reading(self):
        for drop in (1, 3):                                       # every reply lost; every third
            port = blank()
            _, res, _ = self.write(port, drop=drop)
            self.assertTrue(res["ok"], res["message"])
            self.assertTrue(all(x["ok"] for x in fvwrite.read_and_check(fkcat.Radio(port), NEW)[1]))

    def test_refusal_stops_at_once(self):
        port = blank()
        p = plan_on(port, NEW)
        target = p["steps"][10][0]                                # another writer changes a byte the plan writes
        port.tamper = [(5, target, 0x5A)]
        res = fvwrite.execute(fkcat.Radio(port), p)
        self.assertFalse(res["ok"])
        self.assertEqual(res["kind"], "refused")
        self.assertIn("REFUSED", res["message"])
        self.assertEqual(res["at"]["offset"], "0x%05X" % target)
        self.assertEqual(res["written"], 10)
        self.assertEqual(port.store[target], 0x5A, "the other writer's byte was not overwritten")
        self.assertEqual(len(puts(port)), 11, "nothing sent after the refusal")
        self.assertIn("Menu 810", res["recovery"])
        self.assertIn("Menu 800", res["recovery"])
        self.assertTrue(res["state"] and any("Frank" in s for s in res["state"]))

    def test_store_failure_stops(self):
        port = blank()
        p = plan_on(port, NEW)
        bad = p["steps"][3][0]
        port.fail_offsets = {bad}
        res = fvwrite.execute(fkcat.Radio(port), p)
        self.assertEqual((res["ok"], res["kind"], res["written"]), (False, "failed", 3))
        self.assertIn("status E", res["message"])
        self.assertEqual(len(puts(port)), 4, "the step was tried once and nothing after it")

    def test_partial_write_never_reads_valid(self):
        """Stopped half way through a v1 rewrite, the radio reads the block as bad (transmit off), never a mixture."""
        port = fakeradio.FakePort("full")
        p = plan_on(port, dict(RAW, dmr_id="3112399"))
        mid = [o for o, _ in p["steps"]].index(0xFF8)
        port.fail_offsets = {0xFF8}
        res = fvwrite.execute(fkcat.Radio(port), p)
        self.assertFalse(res["ok"])
        self.assertEqual(res["written"], mid)
        d = fvread.read_radio(fkcat.Radio(port))
        self.assertEqual(d["v1"], "bad")
        self.assertIn("transmit OFF", " ".join(res["state"]))

    def test_changed_before_the_first_write(self):
        port = blank()
        p = plan_on(port, NEW)
        port.store[0xF50] ^= 0x01                                  # the radio's own menu, between plan and write
        res = fvwrite.execute(fkcat.Radio(port), p)
        self.assertEqual((res["ok"], res["kind"], res["written"]), (False, "changed_before", 0))
        self.assertIn("Nothing was written", res["message"])
        self.assertEqual(puts(port), [])

    def test_unplanned_change_found_at_the_end(self):
        port = blank()
        p = plan_on(port, NEW)
        port.tamper = [(len(p["steps"]) - 1, 0x2F0, 0x41)]        # outside the plan, inside the range
        res = fvwrite.execute(fkcat.Radio(port), p)
        self.assertEqual((res["ok"], res["kind"]), (False, "mismatch"))
        self.assertEqual(res["unexpected"], [0x2F0])

    def test_edited_plan_refused(self):
        port = blank()
        p = plan_on(port, NEW)
        n = len(port.lines)
        p["steps"] = p["steps"] + [[0xFF5, 0x02]]
        res = fvwrite.execute(fkcat.Radio(port), p)
        self.assertEqual((res["ok"], res["kind"]), (False, "bad_plan"))
        self.assertEqual(len(port.lines), n, "nothing sent at all")
        p = plan_on(port, NEW)
        p["snapshot"] = {"002B0": "00"}
        with self.assertRaises(ValueError):
            fvwrite.execute(fkcat.Radio(port), p)


class Guard(unittest.TestCase):
    OFFS = [0x2B0, 0x2B1, 0xF00, 0xFF2, 0xFFF]

    def test_refuses_everything_but_planned_fk_p(self):
        port = fakeradio.FakePort("probe")
        r = fvwrite.write_guard(fkcat.Radio(port), self.OFFS)
        before = bytes(port.store)
        refused = [w for w in WRITES if not re.fullmatch(r"FK P002B00001", w)]
        refused += ["FK P00FF5FF02", "FK P00FA0FF01", "FK P003000000", "FK P50000FF00", "FK P002B0000", "FK P002B00001X",
                    "FK P002B00001\rFK A", "MD 0,1", "FK T", "FK N00"]
        for c in refused:
            with self.assertRaises(fvread.WriteRefused, msg=c):
                r.s.write((c + "\r").encode())
        self.assertEqual((port.lines, bytes(port.store)), ([], before))
        for c in ("FK P002B00001", "FK P00FF2FFFF", "FK G00FF0", "ID", "FK"):
            r.s.write((c + "\r").encode())
        self.assertEqual(len(port.lines), 5)

    def test_cannot_be_built_outside_the_store_map(self):
        for bad in ([0x2AF], [0x2B0 + 73], [0xEFF], [0x1000], [0x00000], [0x50000]):
            with self.assertRaises(fvread.WriteRefused):
                fvwrite.WritePort(fakeradio.FakePort("probe"), bad)

    def test_read_only_stays_the_default(self):
        self.assertFalse(fvread.allowed("FK P002B00001"))
        r = fkcat.Radio(fakeradio.FakePort("probe"))
        fvread.guard(r)
        with self.assertRaises(fvread.WriteRefused):
            r.ask("FK P002B00001")
        self.assertIsInstance(fvwrite.write_guard(r, [0x2B0]).s, fvwrite.WritePort)
        self.assertNotIsInstance(r.s._port, (fvwrite.WritePort, fvread.ReadOnlyPort))

    def test_js_carries_the_same_rule(self):
        js = open(os.path.join(ROOT, "web", "writeguard.js")).read()
        m = re.search(r"export const REGIONS = (\[.*?\]);", js)
        regions = json.loads(re.sub(r"0x([0-9a-fA-F]+)", lambda x: str(int(x.group(1), 16)), m.group(1)))
        self.assertEqual([tuple(x) for x in regions], list(fvwrite.REGIONS))
        self.assertEqual(re.search(r'export const WRITE_ONE = "([^"]+)";', js).group(1), fvwrite.WRITE_ONE)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_js_guard_refuses_in_node(self):
        cases = {c: False for c in WRITES if c != "FK P002B00001"}
        cases.update({"FK P00FF5FF02": False, "FK P003000000": False, "FK P002B00001\rFK A": False,
                      "FK P002B00001": True, "FK P00FF2FFFF": True, "FK G00FF0": True, "ID": True, "FK": True})
        script = """
const { writeGuard } = await import(%s);
const cases = %s, out = {};
const g = writeGuard(%s);
for (const c of Object.keys(cases)) { try { g(c + "\\r"); out[c] = true; } catch (e) { out[c] = false; } }
let outside = 0;
for (const o of [0x2af, 0x2f9, 0xeff, 0x1000, 0]) { try { writeGuard([[o, 0]]); } catch (e) { outside++; } }
let unterminated = false; try { g("FK P002B00001"); } catch (e) { unterminated = true; }
console.log(JSON.stringify({ out, outside, unterminated }));
""" % (json.dumps("file://" + os.path.join(ROOT, "web", "writeguard.js")), json.dumps(cases),
       json.dumps([[o, 0] for o in self.OFFS]))
        r = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertEqual(got["out"], cases)
        self.assertEqual(got["outside"], 5)
        self.assertTrue(got["unterminated"])


class Check(unittest.TestCase):
    def test_rows_fail_on_a_wrong_value(self):
        d = fvread.read_radio(fkcat.Radio(fakeradio.FakePort("full")))
        rows = {x["field"]: x for x in fvwrite.check(d, RAW)}
        self.assertFalse(rows["DMR timeslot (653)"]["ok"])           # full has slot 1
        self.assertFalse(rows["Frank transmit (654)"]["ok"])         # and Frank TX off
        self.assertFalse(rows["NXDN id (670)"]["ok"])
        self.assertTrue(rows["DMR id (650)"]["ok"])

    def test_cli_dry_run_writes_nothing(self):
        port = blank()
        orig = fkcat.Radio
        fkcat.Radio = lambda name: orig(port)
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = fvwrite.main(["x", "--call", "N0CALX", "--dmr-id", "3112345", "--nxdn-id", "1234",
                                   "--fav", "DMR:3100:USA", "--dry-run"])
            self.assertEqual(rc, 0)
            self.assertIn("dry run: nothing written", out.getvalue())
            self.assertIn("N0CALX", out.getvalue())
            self.assertEqual(puts(port), [])
            with contextlib.redirect_stdout(io.StringIO()) as o2:
                rc = fvwrite.main(["x", "--call", "N0CALX", "--dmr-id", "3112345", "--nxdn-id", "1234",
                                   "--fav", "DMR:3100:USA", "--yes"])
            self.assertEqual(rc, 0, o2.getvalue())
            self.assertIn("rows pass", o2.getvalue())
            with contextlib.redirect_stdout(io.StringIO()) as o3:
                rc = fvwrite.main(["x", "--call", "N0CALX", "--dmr-id", "3112345", "--nxdn-id", "1234",
                                   "--fav", "DMR:3100:USA", "--yes"])
            self.assertIn("nothing to write", o3.getvalue())
        finally:
            fkcat.Radio = orig


class ChannelGuard(unittest.TestCase):
    """Wizard step 7: the channel session passes only reads, `ME nnn` for a planned number and the planned lines."""
    LINE5 = "ME 005," + ",".join(["0"] * 21)
    LINE9 = "ME 009," + ",".join(["1"] * 22)

    def cases(self):
        return {self.LINE5: True, self.LINE9: True, "ME 005": True, "ME 009": True, "ID": True, "FK G00FF0": True,
                "ME 006": False, "ME 005,": False, self.LINE5 + ",0": False, self.LINE9.replace("ME 009", "ME 010"): False,
                "FK P002B00001": False, "FK A": False, "MD 1,0": False, self.LINE5 + "\rFK A": False}

    def test_python_guard(self):
        g = fvwrite.ChannelPort(io.BytesIO(), [self.LINE5, self.LINE9])
        for line, ok in self.cases().items():
            self.assertEqual(all(g.allowed(x) for x in line.split("\r")), ok, line)
        for bad in (["ME 005,1,2"], ["ME 1000," + ",".join(["0"] * 21)], [self.LINE5, self.LINE5], ["FK P002B00001"]):
            with self.assertRaises(fvread.WriteRefused):
                fvwrite.ChannelPort(io.BytesIO(), bad)
        with self.assertRaises(fvread.WriteRefused):
            g.write(b"FK P002B00001\r")

    def test_js_carries_the_same_channel_rule(self):
        js = open(os.path.join(ROOT, "web", "writeguard.js")).read()
        for name in ("CHANNEL_READ", "CHANNEL_WRITE"):
            self.assertEqual(json.loads('"%s"' % re.search(r'export const %s = "([^"]+)";' % name, js).group(1)),
                             getattr(fvwrite, name))
        self.assertEqual(int(re.search(r"export const CHANNEL_MIN_FIELDS = (\d+);", js).group(1)),
                         fvwrite.CHANNEL_MIN_FIELDS)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_js_channel_guard_in_node(self):
        cases = self.cases()
        script = """
const { channelGuard } = await import(%s);
const cases = %s, out = {};
const g = channelGuard(%s);
for (const c of Object.keys(cases)) { try { g(c + "\\r"); out[c] = true; } catch (e) { out[c] = false; } }
let refused = 0;
for (const p of %s) { try { channelGuard(p); } catch (e) { refused++; } }
console.log(JSON.stringify({ out, refused }));
""" % (json.dumps("file://" + os.path.join(ROOT, "web", "writeguard.js")), json.dumps(cases),
       json.dumps([self.LINE5, self.LINE9]),
       json.dumps([["ME 005,1,2"], ["ME 1000," + ",".join(["0"] * 21)], [self.LINE5, self.LINE5], ["FK P002B00001"]]))
        r = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertEqual(got["out"], cases)
        self.assertEqual(got["refused"], 4)


if __name__ == "__main__":
    unittest.main()
