"""tests/test_fvusbch.py - web/py/fvusbch.py (wizard step 7, Write over USB) against tests/fakeradio.py, and the
page's JavaScript gate web/writeguard.js storeGuard (run under node) against the same whitelist as tools/fvstore.py.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.path.insert(0, os.path.join(ROOT, "web", "py"))
import fakeradio  # noqa: E402
import fvchan  # noqa: E402
import fvstore  # noqa: E402
import fvusbch  # noqa: E402

CH = os.path.join(ROOT, "web", "tests", "channels")


def req(**kw):
    files = {f: open(os.path.join(CH, f), encoding="utf-8-sig").read() for f in ("Channel.CSV", "TalkGroups.CSV",
                                                                                   "Zone.CSV")}
    d = {"files": files, "overwrite": True}
    d.update(kw)
    return json.dumps(d)


def empty_radio():
    p = fakeradio.FakePort("probe")
    for n in range(fvchan.CHANNEL_COUNT):         # empty channels the way the real radio reads them
        o = fvchan.flag_offset(n)
        p.store[o:o + 4] = b"\xff\xff\xff\xff"
        o = fvchan.record_offset(n)
        p.store[o:o + 40] = b"\xff" * 4 + fvchan.BLANK_RECORD[4:]
    for g in range(fvchan.GROUP_COUNT + 1):
        o = fvchan.group_name_offset(0) + 16 * g
        p.store[o:o + 16] = (b"Weather" if g == 30 else b"").ljust(16, b"\0")
    p.store[fvchan.flag_offset(3)] = 0           # channel 3 (outside the Frank block) is in use
    p.store[fvchan.name_offset(3):fvchan.name_offset(3) + 5] = b"HOME3"
    return p


class T(unittest.TestCase):
    def setUp(self):
        self.p = empty_radio()
        self.orig = bytes(self.p.store)
        self.tmp = tempfile.mkdtemp()
        self.out = os.path.join(self.tmp, "o.d74")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def plan(self, **kw):
        r = json.loads(fvusbch.plan(self.p, req(**kw), out_path=self.out))
        self.assertTrue(r["ok"], r)
        return r

    def write(self, pl, **kw):
        return json.loads(fvusbch.write(self.p, json.dumps(pl), journal=os.path.join(self.tmp, "j"), **kw))

    def test_plan_is_read_only_and_whitelisted(self):
        r = self.plan()
        self.assertEqual(self.p.puts, 0)
        self.assertFalse([l for l in self.p.lines if l.startswith("FK P")])
        ok = fvstore.allowed_offsets(range(500, 1000), r["groups"])
        self.assertTrue(all(o in ok for o, _, _ in r["plan"]["writes"]))
        self.assertNotIn(30, r["groups"])
        self.assertTrue(r["changed"] and min(r["changed"]) >= 500)
        self.assertGreater(r["seconds"], 0)

    def test_write_verify_undo(self):
        r = self.plan()
        pl = r["plan"]
        res = self.write(pl)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["kind"], "done")
        want = bytearray(self.orig)
        for o, _, b in pl["writes"]:
            want[o] = b
        self.assertEqual(bytes(self.p.store), bytes(want))     # only planned bytes moved
        self.assertEqual(len(res["journal"].splitlines()), res["sent"])
        n = r["changed"][0]                                     # the first DMR channel keys on its own route
        rec = self.p.store[fvchan.record_offset(n):fvchan.record_offset(n) + 40]
        self.assertEqual(rec[fvchan.R_MODE], fvchan.MODE_BYTE["DMR"])
        self.assertEqual(rec[fvchan.R_RPT2:fvchan.R_RPT2 + 8], fvchan.FRANK_MARK.encode())
        self.assertEqual(json.loads(fvusbch.plan(self.p, req(), out_path=self.out))["writes"], 0)
        u = self.write(pl, revert=True)
        self.assertTrue(u["ok"], u)
        self.assertEqual(bytes(self.p.store), self.orig)

    def test_lost_reply_resend(self):
        pl = self.plan()["plan"]
        self.p.drop = 5
        res = self.write(pl)
        self.assertTrue(res["ok"], res)
        for o, _, b in pl["writes"]:
            self.assertEqual(self.p.store[o], b)

    def test_stop_and_resume(self):
        pl = self.plan()["plan"]
        k = [0]

        def stop():
            k[0] += 1
            return k[0] > 50
        res = self.write(pl, stop=stop)
        self.assertEqual(res["kind"], "stopped")
        self.assertEqual(res["done"], 50)
        self.assertEqual(len(res["journal"].splitlines()), 50)
        res = self.write(pl)                                   # the same plan carries on
        self.assertTrue(res["ok"])
        self.assertEqual(res["todo"], len(pl["writes"]) - 50)

    def test_undo_after_stop(self):
        pl = self.plan()["plan"]
        k = [0]
        self.write(pl, stop=lambda: (k.__setitem__(0, k[0] + 1), k[0] > 300)[1])
        self.assertTrue(self.write(pl, revert=True)["ok"])
        self.assertEqual(bytes(self.p.store), self.orig)

    def test_refused_outside_whitelist(self):
        pl = self.plan()["plan"]
        bad = json.loads(json.dumps(pl))
        bad["writes"].append([fvchan.flag_offset(3), 0, 0xFF])         # channel 3: outside 500-999
        r = self.write(bad)
        self.assertEqual(r["kind"], "refused")
        bad = json.loads(json.dumps(pl))
        bad["writes"].append([fvchan.group_name_offset(0) + 16 * 30, ord("W"), 0x41])   # Weather slot
        r = self.write(bad)
        self.assertEqual(r["kind"], "refused")
        self.assertEqual(self.p.puts, 0)
        self.assertEqual(bytes(self.p.store), self.orig)

    def test_other_writer_stops(self):
        pl = self.plan()["plan"]
        o = pl["writes"][0][0]
        self.p.store[o] ^= 0x55
        r = self.write(pl)
        self.assertEqual(r["kind"], "refused")
        self.assertEqual(self.p.puts, 0)

    def test_values_error(self):
        r = json.loads(fvusbch.plan(self.p, req(start=100), out_path=self.out))
        self.assertFalse(r["ok"])
        self.assertEqual(r["kind"], "values")

    def test_payload_lists_every_import(self):
        sh = open(os.path.join(ROOT, "web", "tools", "sync-payload.sh")).read()
        wk = open(os.path.join(ROOT, "web", "radio-worker.js")).read()
        for m in ("fvstore.py", "fkcat.py"):
            self.assertIn(m, sh)
            self.assertIn('"%s"' % m, wk)
        self.assertIn("py/fvusbch.py", wk)

    # ---- the page's gate ---------------------------------------------------------------------------------------
    def test_js_constants_match(self):
        js = open(os.path.join(ROOT, "web", "writeguard.js")).read()
        for name, v in (("FLAGS_OFFSET", fvchan.FLAGS_OFFSET), ("RECORD_OFFSET", fvchan.RECORD_OFFSET),
                        ("NAME_OFFSET", fvchan.NAME_OFFSET), ("GROUP_NAME_OFFSET", fvchan.GROUP_NAME_OFFSET)):
            self.assertIn("%s = 0x%x" % (name, v), js)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_js_store_guard_in_node(self):
        pl = self.plan()["plan"]
        w = pl["writes"]
        o, a, b = w[0]
        f3 = fvchan.flag_offset(3)
        cases = [["FK G%05X" % fvchan.flag_offset(500), True, False],
                 ["FK P%05X%02X%02X" % (o, a, b), True, False],
                 ["FK P%05X%02X%02X" % (o, b, a), False, False],      # the undo's line is not the write's
                 ["FK P%05X%02X%02X" % (o, b, a), True, True],
                 ["FK P%05X%02X%02X" % (o, a, (b + 1) & 0xFF), False, False],
                 ["FK P%05XFF00" % f3, False, False], ["FK A", False, False], ["FK T1", False, False],
                 ["ME 500,0", False, False]]
        js = os.path.join(ROOT, "web", "writeguard.js")
        script = r"""
import { storeGuard, storeAllowed } from %s;
const w = %s, cases = %s, out = [];
for (const [line, want, rev] of cases) {
  const g = storeGuard(w, rev);
  let ok = true; try { g(line + "\r"); } catch (e) { ok = false; }
  out.push([line, ok === want]);
}
const thrown = (f) => { try { f(); return false; } catch (e) { return /refused/.test(e.message); } };
out.push(["outside", thrown(() => storeGuard([[%d, 0, 255]]))]);
out.push(["weather", thrown(() => storeGuard([[%d, 0, 65]]))]);
out.push(["ch499", thrown(() => storeGuard([[%d, 0, 255]]))]);
out.push(["ch500", !thrown(() => storeGuard([[%d, 255, 0]]))]);
out.push(["g29", storeAllowed(%d) && !storeAllowed(%d)]);
console.log(JSON.stringify(out));
""" % (json.dumps("file://" + js), json.dumps(w[:400]), json.dumps(cases), f3,
            fvchan.GROUP_NAME_OFFSET + 16 * 30, fvchan.flag_offset(499), fvchan.flag_offset(500),
            fvchan.GROUP_NAME_OFFSET + 16 * 29 + 15, fvchan.GROUP_NAME_OFFSET + 16 * 30)
        r = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        res = json.loads(r.stdout)
        self.assertEqual([x for x in res if not x[1]], [])

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_js_whitelist_equals_python(self):
        js = os.path.join(ROOT, "web", "writeguard.js")
        script = r"""
import { storeAllowed } from %s;
const out = [];
for (let o = 0; o < 0x15000; o++) if (storeAllowed(o)) out.push(o);
console.log(JSON.stringify(out));
""" % json.dumps("file://" + js)
        r = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        py = fvstore.allowed_offsets(range(500, 1000), range(30))
        self.assertEqual(set(json.loads(r.stdout)), py)


if __name__ == "__main__":
    unittest.main()
