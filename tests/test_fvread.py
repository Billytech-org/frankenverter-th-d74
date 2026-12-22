"""tools/fvread.py, the install wizard's read path (docs/WIZARD.md, W2), against a fake radio at the byte level.

The fake (tests/fakeradio.py) answers from the real 2026-12-21 probe transcript with a synthetic call sign and DMR id,
and the read goes through fkcat.Radio's own framing with a transport object plugged in - the same path the web page
runs under Pyodide with a WebSerial bridge. The other half is the read-only guarantee: the allow-list refuses every
write and key command before a byte leaves, and the page's JavaScript copy of it is the same list.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)
import fkcat  # noqa: E402
import fvread  # noqa: E402
import fakeradio  # noqa: E402

# Every write / key / transmit command fv_cat.c knows, and stock set commands. None may pass.
WRITES = ["FK P00FF0FF00", "FK P002B00001", "FK A", "FK T", "FK K", "FK R", "FK Z", "FK N03", "FK Y12", "FK U12",
          "MD 0,1", "FV 0,1", "ID TH-D74", "FK G00FF0\rFK P00FF0FF00", "FK G00FF", "FK G00FF0X", "fk g00ff0",
          "FK S0", "FK D00", "FK W", "FK C", "FK L", "FK V00000", "TX", "RX", "BC 1", "SR", "", " ID", "ID "]
READS = ["ID", "TY", "FV", "FV 0", "MD 0", "MD 1", "FK", "FK G00000", "FK G4FFE0", "FK S00", "FK S5F"]


def radio(kind):
    port = fakeradio.FakePort(kind)
    return fkcat.Radio(port), port


class Transport(unittest.TestCase):
    def test_radio_takes_a_transport_object(self):
        r, port = radio("probe")
        self.assertIs(r.s, port)
        self.assertEqual(r.ask("ID"), "ID TH-D74")
        self.assertEqual(r.ask("FK"), "FK 33484B46601")

    def test_string_ports_unchanged(self):
        """A COM port name still goes to pyserial (imported where it is used, so Pyodide can import fkcat)."""
        with open(os.path.join(ROOT, "tools", "fkcat.py")) as f:
            src = f.read()
        self.assertNotRegex(src, r"(?m)^import serial")
        self.assertIn("serial.Serial(port, 9600, timeout=timeout)", src)

    def test_fake_matches_the_probe_transcript(self):
        """The fixture's replies are the owner's 2026-12-21 transcript, ids swapped for the synthetic ones."""
        p = fakeradio.FakePort("probe")
        self.assertEqual(p.answer("FK G00FF0")[:39], "FK G00FF0465601FF02FF0000997D2F00FFFFFF")
        self.assertEqual(p.answer("FK G002A0"),
                         "FK G002A0" + "FF" * 16 + "00" + "N0CALL".encode().hex().upper() + "00" * 9)
        self.assertEqual(p.answer("FK G002C0"), "FK G002C0" + "00" * 32)
        self.assertEqual((fakeradio.CALL, fakeradio.DMR_ID), ("N0CALL", 3112345))     # synthetic, never the owner's


class ReadPath(unittest.TestCase):
    def test_probe(self):
        r, port = radio("probe")
        d = fvread.read_radio(r)
        self.assertEqual(d["model"], "TH-D74")
        self.assertEqual(d["frank"]["words"], 96)
        self.assertTrue(d["frank"]["module"])
        self.assertEqual(d["mycall"]["selected"], 1)
        self.assertEqual((d["mycall"]["call"], d["mycall"]["memo"]), ("N0CALL", ""))
        self.assertEqual(d["v1"], "valid")
        self.assertEqual(d["dmr_id"], 3112345)
        self.assertEqual(d["slot"], 2)
        self.assertEqual((d["rx"], d["tx"]), (True, True))
        self.assertEqual((d["ext"], d["p25_id"], d["nxdn_id"]), ("absent", None, None))
        self.assertEqual(d["p25_id_used"], 3112345)
        self.assertEqual(d["nxdn_id_used"], 3112345 & 0xFFFF)
        self.assertEqual((d["fav_state"], d["favourites"]), ("absent", []))
        self.assertTrue(all(fvread.allowed(c) for c in port.lines), port.lines)

    def test_full(self):
        d = fvread.read_radio(radio("full")[0])
        self.assertEqual(d["mycall"]["selected"], 2)
        self.assertEqual((d["mycall"]["call"], d["mycall"]["memo"]), ("N0CALL", "D74"))
        self.assertEqual(d["mycall"]["entries"][0], {"call": "N0CALX", "memo": ""})
        self.assertEqual((d["slot"], d["rx"], d["tx"]), (1, True, False))
        self.assertEqual((d["ext"], d["p25_id"], d["nxdn_id"]), ("valid", None, 12345))
        self.assertEqual(d["nxdn_id_used"], 12345)
        self.assertEqual([f["row"] for f in d["favourites"]], ["*BM 3100 USA", "*YSF21", "*M17 M17-USA"])
        text = fvread.describe(d)
        self.assertIn("entry 2: N0CALL /D74", text)
        self.assertIn("on / off", text)

    def test_bad_v1_reads_as_transmit_off(self):
        d = fvread.read_radio(radio("bad_v1")[0])
        self.assertEqual((d["v1"], d["dmr_id"], d["rx"], d["tx"]), ("bad", None, True, False))

    def test_stock_firmware(self):
        with self.assertRaises(fvread.ReadError) as c:
            fvread.read_radio(radio("stock")[0])
        self.assertEqual(c.exception.kind, "no_frank")
        self.assertIn("Frank not installed", str(c.exception))

    def test_silent(self):
        with self.assertRaises(fvread.ReadError) as c:
            fvread.read_radio(radio("silent")[0])
        self.assertEqual(c.exception.kind, "no_answer")

    def test_reads_only(self):
        r, port = radio("full")
        before = bytes(port.store)
        fvread.read_radio(r)
        self.assertEqual(bytes(port.store), before)
        self.assertEqual(sorted(set(c.split("G")[0] for c in port.lines)), ["FK", "FK ", "ID"])


class ReadOnly(unittest.TestCase):
    def test_allow_list_blocks_writes(self):
        for c in WRITES:
            self.assertFalse(fvread.allowed(c), c)
        for c in READS:
            self.assertTrue(fvread.allowed(c), c)

    def test_guard_refuses_before_sending(self):
        r, port = radio("full")
        fvread.guard(r)
        before = bytes(port.store)
        for c in WRITES:
            n = len(port.lines)
            with self.assertRaises(fvread.WriteRefused, msg=c):
                r.s.write((c + "\r").encode())
            self.assertEqual(len(port.lines), n, "%r reached the port" % c)
        with self.assertRaises(fvread.WriteRefused):
            r.ask("FK P00FF0FF00")                       # through fkcat's own ask(), not just the raw port
        with self.assertRaises(fvread.WriteRefused):
            r.s.write(b"FK")                             # unterminated
        self.assertEqual(bytes(port.store), before)
        self.assertEqual(port.lines, [])

    def test_guard_is_idempotent_and_forwards(self):
        r, port = radio("probe")
        fvread.guard(r)
        fvread.guard(r)
        self.assertIsInstance(r.s, fvread.ReadOnlyPort)
        self.assertNotIsInstance(r.s._port, fvread.ReadOnlyPort)
        r.close()                                        # sets dtr through the guard
        self.assertFalse(port.dtr)

    def test_javascript_list_is_the_same(self):
        """web/readonly.js is the last gate before the port in the browser. Same strings, same meaning."""
        with open(os.path.join(ROOT, "web", "readonly.js")) as f:
            js = f.read()
        m = re.search(r"(?m)^export const READ_ONLY = (\[.*\]);$", js)
        self.assertIsNotNone(m)
        self.assertEqual(tuple(json.loads(m.group(1))), fvread.READ_ONLY)
        self.assertIn('new RegExp("^(?:" + p + ")$")', js)   # anchored both ends, like fullmatch

    def test_no_write_command_in_the_page_code(self):
        """Nothing under web/ that talks to the radio spells a write or key command."""
        for f in ("radio.js", "radio-worker.js", "readonly.js", "wizard.js", os.path.join("py", "fvradio.py")):
            with open(os.path.join(ROOT, "web", f)) as fh:
                src = fh.read()
            for bad in ("FK P", "FK A", "FK T", "FK K", "FK N", "FK Y", "FK U"):
                self.assertNotIn(bad, src, "%s mentions %s" % (f, bad))
        # W4: the write gate names the one write it lets through (FK P, by pattern) and nothing else
        with open(os.path.join(ROOT, "web", "writeguard.js")) as fh:
            src = fh.read()
        for bad in ("FK A", "FK T", "FK K", "FK N", "FK Y", "FK U"):
            self.assertNotIn(bad + '"', src, "writeguard.js spells %s" % bad)


if __name__ == "__main__":
    unittest.main()
