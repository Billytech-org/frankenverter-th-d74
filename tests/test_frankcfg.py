#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""tests for tools/frankcfg.py: the v1 block (store 0x00FF0) and the part-B extension (store 0x00FA0)."""
import os
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import frankcfg  # noqa: E402

TOOL = os.path.join(HERE, "..", "tools", "frankcfg.py")
PICK_TEST = os.path.join(HERE, "..", "build", "pick_test")


def blank_d74():
    d = bytearray(b"\xff" * (frankcfg.HDR + frankcfg.SIZE))
    d[:16] = b"TH-D74".ljust(16, b"\x00")
    return d


class Ext(unittest.TestCase):
    def test_defaults_layout(self):
        e = frankcfg.ext_defaults()
        self.assertEqual(len(e), 80)
        self.assertEqual(e[0], 1)
        self.assertEqual(e[2], 1)                                  # CC 1
        self.assertEqual(e[3], 0xFF)                               # reserved
        self.assertEqual(struct.unpack_from("<H", e, 12)[0], 0x293)
        self.assertEqual(e[18], 1)                                 # RAN 1
        self.assertEqual(e[23:31], b"ALL     ")
        self.assertEqual(e[31], 0xFF)
        self.assertEqual(e[55], 0xFF)
        self.assertEqual(sum(e) & 0xFF, 0)
        self.assertTrue(frankcfg.ext_ok(e))

    def test_entered_bits_follow_values(self):
        f = frankcfg.parse_ext(frankcfg.ext_defaults())
        self.assertEqual(f["entered"], 0)
        e = frankcfg.build_ext(dict(f, dmr_tg=(91, True), p25_tg=10200, nxdn_id=1234, nxdn_tg=5, p25_id=7))
        self.assertEqual(e[1], 1 | 2 | 4 | 8 | 16)
        self.assertTrue(frankcfg.ext_ok(e))

    def test_private_dmr_destination(self):
        f = frankcfg.parse_ext(frankcfg.ext_defaults())
        e = frankcfg.build_ext(dict(f, dmr_tg=(3112345, False)))
        self.assertEqual(struct.unpack_from("<I", e, 4)[0], 0x80000000 | 3112345)
        self.assertEqual(frankcfg.parse_ext(e)["dmr_tg"], (3112345, False))

    def test_bad_check_and_version(self):
        e = bytearray(frankcfg.ext_defaults())
        e[5] ^= 1
        self.assertFalse(frankcfg.ext_ok(bytes(e)))
        self.assertFalse(frankcfg.ext_ok(b"\xff" * 80))
        self.assertFalse(frankcfg.ext_ok(b"\x00" * 80))

    def test_tg_argument(self):
        self.assertEqual(frankcfg.tg_arg("91"), (91, True))
        self.assertEqual(frankcfg.tg_arg("TG3100"), (3100, True))
        self.assertEqual(frankcfg.tg_arg("P3112345"), (3112345, False))
        self.assertEqual(frankcfg.tg_arg("none"), (0, True))
        for bad in ("TG", "P", "16777216", "-1", "x"):
            with self.assertRaises(Exception):
                frankcfg.tg_arg(bad)

    @unittest.skipUnless(os.path.exists(PICK_TEST), "build/pick_test not built (make test builds it)")
    def test_same_defaults_as_fv_pick_h(self):
        out = subprocess.run([PICK_TEST, "--defaults"], capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(bytes.fromhex(out[0]), frankcfg.ext_defaults())


@unittest.skipUnless(os.path.exists(PICK_TEST), "build/pick_test not built (make test builds it)")
class CrossParse(unittest.TestCase):
    """a non-default file written by frankcfg, read back by fv_pick.h (pick_test --parse)"""
    def test_parse_matches(self):
        tmp = tempfile.mkdtemp(prefix="frankcfg-")
        inp, out = os.path.join(tmp, "in.d74"), os.path.join(tmp, "out.d74")
        open(inp, "wb").write(blank_d74())
        r = subprocess.run([sys.executable, TOOL, inp, "-o", out, "--id", "3112345", "--slot", "1", "--tx", "on",
                            "--tx-trim", "450",
                            "--dmr-tg", "P7654321", "--cc", "3", "--p25-id", "777", "--nac", "F7E", "--p25-tg", "10200",
                            "--nxdn-id", "1234", "--ran", "5", "--nxdn-tg", "65000", "--dgid", "42", "--can", "7"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        got = subprocess.run([PICK_TEST, "--parse", out], capture_output=True, text=True, check=True).stdout.splitlines()
        self.assertEqual(got, [
            "v1_state=1 rx=1 tx=1 id=3112345 slot=1 trim=450",
            "ext_ok=1",
            "mode1 own_id=3112345 dest=7654321 group=0",
            "mode2 own_id=777 dest=10200 group=1",
            "mode3 own_id=1234 dest=65000 group=1",
            "pick1=DMR1C3", "pick2=P25F7E", "pick3=NXD5", "pick4=YSF42", "pick5=M17C7"])
        d = open(out, "rb").read()                                      # and the Python parse agrees
        f = frankcfg.parse_ext(d[frankcfg.HDR + frankcfg.EXT_OFF:frankcfg.HDR + frankcfg.EXT_OFF + 80])
        self.assertEqual((f["dmr_tg"], f["p25_id"], f["nac"], f["nxdn_tg"]), ((7654321, False), 777, 0xF7E, 65000))


class Cli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="frankcfg-")
        self.inp = os.path.join(self.tmp, "in.d74")
        self.out = os.path.join(self.tmp, "out.d74")
        open(self.inp, "wb").write(blank_d74())

    def run_tool(self, *args, ok=True):
        r = subprocess.run([sys.executable, TOOL, self.inp, "-o", self.out, *args], capture_output=True, text=True)
        self.assertEqual(r.returncode == 0, ok, r.stdout + r.stderr)
        return r

    def ext(self):
        d = open(self.out, "rb").read()
        return d[frankcfg.HDR + frankcfg.EXT_OFF:frankcfg.HDR + frankcfg.EXT_OFF + 80]

    def test_set_fields(self):
        self.run_tool("--id", "3112345", "--dmr-tg", "91", "--cc", "3", "--nac", "F7E", "--p25-tg", "10200",
                      "--nxdn-id", "1234", "--ran", "5", "--nxdn-tg", "65000", "--dgid", "12", "--can", "7",
                      "--m17-dest", "N0CALL")
        f = frankcfg.parse_ext(self.ext())
        self.assertTrue(f["check_ok"])
        self.assertEqual((f["cc"], f["nac"], f["p25_tg"], f["nxdn_id"], f["ran"], f["nxdn_tg"], f["dgid"], f["can"]),
                         (3, 0xF7E, 10200, 1234, 5, 65000, 12, 7))
        self.assertEqual(f["m17_dest"], "N0CALL")
        d = open(self.out, "rb").read()
        v1 = frankcfg.parse(d[frankcfg.HDR + frankcfg.OFF:frankcfg.HDR + frankcfg.OFF + 16])
        self.assertEqual((v1["version"], v1["id"], v1["check_ok"]), (1, 3112345, True))

    def test_ranges_refused(self):
        for args in (["--cc", "16"], ["--ran", "64"], ["--dgid", "100"], ["--can", "16"], ["--nac", "1000"],
                     ["--nxdn-id", "65536"], ["--m17-dest", "TOOLONGXX"], ["--m17-dest", "bad!"]):
            self.run_tool(*args, ok=False)

    def test_tx_trim_set_and_shown(self):
        r = self.run_tool("--id", "3112345", "--tx-trim", "450")
        self.assertIn("'tx_trim': 450", r.stdout)
        d = open(self.out, "rb").read()
        v1 = frankcfg.parse(d[frankcfg.HDR + frankcfg.OFF:frankcfg.HDR + frankcfg.OFF + 16])
        self.assertEqual((v1["tx_trim"], v1["id"], v1["check_ok"]), (450, 3112345, True))

    def test_tx_trim_range_refused(self):
        for args in (["--tx-trim", "1501"], ["--tx-trim", "-1501"], ["--tx-trim", "x"], ["--tx-trim", "5000"]):
            self.run_tool(*args, ok=False)

    def test_tx_trim_survives_an_unrelated_v1_edit(self):
        """The trap rx_invert already fell into: an edit of any other v1 field rebuilds the whole block, so a
        field the edit does not mention has to be carried through from the block that is there."""
        self.run_tool("--id", "3112345", "--tx-trim", "-450", "--rx-invert", "inverted")
        self.inp, self.out = self.out, os.path.join(self.tmp, "out2.d74")
        self.run_tool("--slot", "1")
        d = open(self.out, "rb").read()
        v1 = frankcfg.parse(d[frankcfg.HDR + frankcfg.OFF:frankcfg.HDR + frankcfg.OFF + 16])
        self.assertEqual((v1["tx_trim"], v1["rx_invert"], v1["slot"], v1["id"]), (-450, -1, 1, 3112345))

    def test_tx_trim_zero_removes_it(self):
        self.run_tool("--tx-trim", "600")
        self.inp, self.out = self.out, os.path.join(self.tmp, "out2.d74")
        self.run_tool("--tx-trim", "0")
        d = open(self.out, "rb").read()
        blk = d[frankcfg.HDR + frankcfg.OFF:frankcfg.HDR + frankcfg.OFF + 16]
        self.assertEqual(blk[12:15], b"\xff\xff\xff")
        self.assertEqual(frankcfg.parse(blk)["tx_trim"], 0)

    def test_clear_ext(self):
        self.run_tool("--cc", "2")
        self.inp, self.out = self.out, os.path.join(self.tmp, "out2.d74")
        self.run_tool("--clear-ext")
        self.assertEqual(self.ext(), b"\xff" * 80)

    def test_refuses_foreign_bytes(self):
        d = blank_d74()
        d[frankcfg.HDR + frankcfg.EXT_OFF + 10] = 0x42          # not 0xFF, not our extension
        open(self.inp, "wb").write(d)
        self.run_tool("--cc", "2", ok=False)

    def test_show_only(self):
        r = subprocess.run([sys.executable, TOOL, self.inp], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        self.assertIn("no extension", r.stdout)


class Offsets(unittest.TestCase):
    def test_literal_file_offsets(self):
        self.assertEqual(frankcfg.HDR + frankcfg.EXT_OFF, 0x10A0)
        self.assertEqual(frankcfg.HDR + frankcfg.OFF, 0x10F0)

    def test_field_offsets_pinned(self):
        f = dict(frankcfg.parse_ext(frankcfg.ext_defaults()), cc=9, dmr_tg=(0x123456, False), p25_id=0x0A0B0C,
                 nac=0xABC, p25_tg=0x1234, nxdn_id=0x5678, ran=0x2A, nxdn_tg=0x9ABC, dgid=0x63, can=0x0F)
        e = frankcfg.build_ext(f)
        self.assertEqual(e[:23], bytes([1, 0x1F, 9, 0xFF, 0x56, 0x34, 0x12, 0x80, 0x0C, 0x0B, 0x0A, 0x00,
                                        0xBC, 0x0A, 0x34, 0x12, 0x78, 0x56, 0x2A, 0xBC, 0x9A, 0x63, 0x0F]))

    def test_trim_bytes_pinned(self):
        """+12..+13 int16 LE, +14 still reserved, and a trim of 0 written as the 0xFFFF an older block holds."""
        b = frankcfg.build(True, True, 2, 0, 3112345, 0, 450)
        self.assertEqual(b[12:15], bytes([0xC2, 0x01, 0xFF]))
        self.assertEqual(frankcfg.build(True, True, 2, 0, 3112345, 0, -450)[12:15],
                         bytes([0x3E, 0xFE, 0xFF]))
        self.assertEqual(frankcfg.build(True, True, 2, 0, 3112345, 0, 0)[12:15], b"\xff\xff\xff")
        # byte-for-byte what the tool wrote before the field existed
        self.assertEqual(frankcfg.build(True, True, 2, 0, 3112345, 0, 0),
                         frankcfg.build(True, True, 2, 0, 3112345, 0))
        self.assertEqual(sum(b) & 0xFF, 0)

    def test_trim_decode_rules(self):
        """0xFFFF is "never written", and an out-of-range value is clamped rather than dropped - the same rules
        fvp_trim_decode applies in src/fv_pick.h, which tests/pick_test.c checks on the C side."""
        self.assertEqual(frankcfg.trim_decode(-1), 0)
        self.assertEqual(frankcfg.trim_decode(0), 0)
        self.assertEqual(frankcfg.trim_decode(450), 450)
        self.assertEqual(frankcfg.trim_decode(9000), frankcfg.TRIM_MAX)
        self.assertEqual(frankcfg.trim_decode(-9000), -frankcfg.TRIM_MAX)
        self.assertEqual(frankcfg.TRIM_MAX, 1500)

    def test_trim_round_trip_through_a_block(self):
        for hz in (-1500, -450, -2, 0, 1, 2, 450, 1500):
            b = frankcfg.build(True, True, 1, -3, 3112345, -1, hz)
            v = frankcfg.parse(b)
            self.assertTrue(v["check_ok"], hz)
            self.assertEqual(v["tx_trim"], hz, hz)
            self.assertEqual((v["slot"], v["adj"], v["id"], v["rx_invert"]), (1, -3, 3112345, -1), hz)
        # the one quirk, stated rather than hidden: -1 Hz IS the "unset" encoding and reads back as 0
        self.assertEqual(frankcfg.parse(frankcfg.build(True, True, 2, 0, 0, 0, -1))["tx_trim"], 0)

    def test_m17_latin1_round_trip(self):
        e = bytearray(frankcfg.ext_defaults())
        e[23:31] = b"N0\xe9\xa0\x85  Z"
        e = frankcfg.seal_ext(e)
        self.assertEqual(frankcfg.build_ext(frankcfg.parse_ext(e)), e)


class CliFixes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="frankcfg-")
        self.inp = os.path.join(self.tmp, "in.d74")
        self.out = os.path.join(self.tmp, "out.d74")
        with open(self.inp, "wb") as f:
            f.write(blank_d74())

    def tool(self, *args, inp=True):
        a = [sys.executable, TOOL] + ([self.inp] if inp else []) + list(args)
        r = subprocess.run(a, capture_output=True, text=True)
        self.assertNotIn("Traceback", r.stderr)
        return r

    def data(self, path=None):
        with open(path or self.out, "rb") as f:
            return f.read()

    def put(self, d):
        with open(self.inp, "wb") as f:
            f.write(d)

    def test_v1_untouched_by_ext_edit(self):
        self.assertEqual(self.tool("-o", self.out, "--id", "77", "--slot", "1", "--tx", "off").returncode, 0)
        before = self.data()
        self.inp, self.out = self.out, os.path.join(self.tmp, "o2.d74")
        self.assertEqual(self.tool("-o", self.out, "--cc", "4").returncode, 0)
        after = self.data()
        o = frankcfg.HDR + frankcfg.OFF
        self.assertEqual(before[o:o + 16], after[o:o + 16])
        e = frankcfg.HDR + frankcfg.EXT_OFF
        self.assertEqual(before[:e], after[:e])
        self.assertEqual(before[e + 80:], after[e + 80:])

    def bad_check_input(self):
        self.assertEqual(self.tool("-o", self.out, "--cc", "2").returncode, 0)
        d = bytearray(self.data())
        d[frankcfg.HDR + frankcfg.EXT_OFF + 5] ^= 1
        self.put(d)

    def test_bad_check_refused_then_reset(self):
        self.bad_check_input()
        r = self.tool("-o", self.out, "--cc", "3")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("frankcfg:", r.stderr)
        self.assertIn("--reset-ext", r.stderr)
        r = self.tool("-o", self.out, "--cc", "3", "--reset-ext")
        self.assertEqual(r.returncode, 0, r.stderr)
        e = self.data()[frankcfg.HDR + frankcfg.EXT_OFF:][:80]
        f = frankcfg.parse_ext(e)
        self.assertTrue(f["check_ok"])
        self.assertEqual((f["cc"], f["nac"], f["dmr_tg"]), (3, 0x293, (0, True)))

    def test_bad_check_shown(self):
        self.bad_check_input()
        r = self.tool()
        self.assertIn("extension present but check bad (ignored by the radio)", r.stdout)

    def test_bad_v1_shown(self):
        d = blank_d74()
        o = frankcfg.HDR + frankcfg.OFF
        d[o:o + 16] = frankcfg.build(True, True, 2, 0, 5)
        d[o + 8] ^= 1
        self.put(d)
        r = self.tool()
        self.assertIn("check bad", r.stdout.split("\n")[0])

    def foreign(self, off):
        d = blank_d74()
        d[frankcfg.HDR + off] = 0x42
        self.put(d)

    def test_clear_ext_refuses_foreign(self):
        self.foreign(frankcfg.EXT_OFF + 10)
        r = self.tool("-o", self.out, "--clear-ext")
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(self.out))

    def test_clear_refuses_foreign(self):
        self.foreign(frankcfg.OFF + 9)
        r = self.tool("-o", self.out, "--clear")
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(self.out))

    def test_ranges_are_argparse_errors(self):
        for ok, bad in ((("--cc", "15"), ("--cc", "16")), (("--dgid", "99"), ("--dgid", "100")),
                        (("--adj", "-32768"), ("--adj", "32768")), (("--adj", "32767"), ("--adj", "-32769"))):
            self.assertEqual(self.tool("-o", self.out, *ok).returncode, 0, ok)
            r = self.tool("-o", self.out, *bad)
            self.assertEqual(r.returncode, 2, bad)
            self.assertIn("usage:", r.stderr)

    def test_options_need_output(self):
        for args in (["--cc", "2"], ["--id", "5"], ["--clear"], ["--clear-ext"]):
            r = self.tool(*args)
            self.assertEqual(r.returncode, 2, args)
            self.assertIn("-o", r.stderr)

    def test_clear_with_tx_trim(self):
        r = self.tool("-o", self.out, "--clear", "--tx-trim", "450")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--tx-trim", r.stderr)

    def test_clear_with_v1_options(self):
        r = self.tool("-o", self.out, "--clear", "--id", "5")
        self.assertEqual(r.returncode, 2)
        self.assertIn("--clear", r.stderr)

    def test_oserror_status_2(self):
        r = self.tool(os.path.join(self.tmp, "missing.d74"), inp=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("frankcfg:", r.stderr)
        r = self.tool("-o", os.path.join(self.tmp, "nodir", "x.d74"), "--cc", "2")
        self.assertEqual(r.returncode, 2)
        self.assertIn("frankcfg:", r.stderr)

    def test_atomic_write_leaves_no_temp(self):
        self.assertEqual(self.tool("-o", self.out, "--cc", "2").returncode, 0)
        self.assertEqual(sorted(os.listdir(self.tmp)), ["in.d74", "out.d74"])


if __name__ == "__main__":
    unittest.main()
