# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import armfw  # noqa: E402
import armpatch  # noqa: E402

FLASH_K = os.path.join(os.environ.get("TH_D74", "../TH-D74"), "emu/build/flash.k.bin")  # stock firmware: user-supplied
HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "tools", "armpatch.py")
R7_MANIFEST = os.path.join(HERE, "..", "patches", "r7_string.json")


def seg_with():
    seg = bytearray(b"\x00" * armfw.FW_LEN)
    seg[0x200000:0x210000] = b"\xff" * 0x10000          # a free code-space window
    seg[0x149754:0x14975D] = b"Memory In"
    seg[armpatch.VERSION_OFF:armpatch.VERSION_OFF + 4] = b"TEST"     # the version text the manifests name
    return seg


def manifest(tmp, sites=(), blobs=(), space=(("0xC0200000", "0x10000"),), firmware="TEST"):
    seg = seg_with()
    ca, cb = armfw.sums(seg, b"\xff" * 32)
    m = {"firmware": firmware, "fw_ca": f"0x{ca:04X}", "fw_cb": f"0x{cb:04X}", "code_space": [list(s) for s in space],
         "sites": list(sites), "blobs": list(blobs)}
    p = os.path.join(tmp, "m.json")
    with open(p, "w") as f:
        json.dump(m, f)
    return p


class Apply(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_site_and_blob(self):
        blob = os.path.join(self.tmp, "b.bin")
        with open(blob, "wb") as f:
            f.write(b"\x01\x02\x03\x04")
        m = armpatch.load(manifest(self.tmp, sites=[{"addr": "0xC0149754", "stock": b"Memory In".hex(),
                                                      "new": b"FRANK TST".hex()}],
                                   blobs=[{"addr": "0xC0200010", "file": blob}]), self.tmp)
        seg = seg_with()
        new = armpatch.apply(seg, m, b"\xff" * 32)
        self.assertEqual(bytes(new[0x149754:0x14975D]), b"FRANK TST")
        self.assertEqual(bytes(new[0x200010:0x200014]), b"\x01\x02\x03\x04")
        self.assertEqual(bytes(seg[0x149754:0x14975D]), b"Memory In")      # input untouched
        armpatch.check_diff(seg, new, m)                                    # inside the windows: no exception

    def test_blob_sha256(self):
        blob = os.path.join(self.tmp, "b.bin")
        with open(blob, "wb") as f:
            f.write(b"\x01\x02\x03\x04")
        good = hashlib.sha256(b"\x01\x02\x03\x04").hexdigest()
        armpatch.load(manifest(self.tmp, blobs=[{"addr": "0xC0200010", "file": blob, "sha256": good}]), self.tmp)
        with self.assertRaises(SystemExit):
            armpatch.load(manifest(self.tmp, blobs=[{"addr": "0xC0200010", "file": blob,
                                                     "sha256": "00" * 32}]), self.tmp)
        with self.assertRaises(SystemExit):
            armpatch.load(manifest(self.tmp, blobs=[{"addr": "0xC0200010", "file": blob, "sha256": 5}]), self.tmp)

    def test_wrong_stock_bytes_refused(self):
        m = armpatch.load(manifest(self.tmp, sites=[{"addr": "0xC0149754", "stock": b"Memory Ix".hex(),
                                                      "new": b"FRANK TST".hex()}]), self.tmp)
        with self.assertRaises(SystemExit):
            armpatch.apply(seg_with(), m, b"\xff" * 32)

    def test_wrong_firmware_refused(self):
        m = armpatch.load(manifest(self.tmp), self.tmp)
        seg = seg_with()
        seg[0] = 0x55
        with self.assertRaises(SystemExit):
            armpatch.apply(seg, m, b"\xff" * 32)

    def test_firmware_text_mismatch_refused(self):
        m = armpatch.load(manifest(self.tmp, firmware="V9.99.000"), self.tmp)
        with self.assertRaises(SystemExit) as e:
            armpatch.apply(seg_with(), m, b"\xff" * 32)
        self.assertIn("version text", str(e.exception))
        m = armpatch.load(manifest(self.tmp, firmware=""), self.tmp)       # empty: CA / CB alone bind it
        armpatch.apply(seg_with(), m, b"\xff" * 32)

    def test_blob_outside_code_space_refused(self):
        blob = os.path.join(self.tmp, "b.bin")
        with open(blob, "wb") as f:
            f.write(b"\x01" * 8)
        m = armpatch.load(manifest(self.tmp, blobs=[{"addr": "0xC020FFFC", "file": blob}]), self.tmp)
        with self.assertRaises(SystemExit):
            armpatch.apply(seg_with(), m, b"\xff" * 32)

    def test_blob_over_non_ff_refused(self):
        blob = os.path.join(self.tmp, "b.bin")
        with open(blob, "wb") as f:
            f.write(b"\x01" * 4)
        seg = seg_with()
        m = armpatch.load(manifest(self.tmp, blobs=[{"addr": "0xC0200000", "file": blob}]), self.tmp)
        seg[0x200001] = 0
        m["fw_ca"], m["fw_cb"] = armfw.sums(seg, b"\xff" * 32)
        with self.assertRaises(SystemExit):
            armpatch.apply(seg, m, b"\xff" * 32)

    def test_check_diff_outside_windows_refused(self):
        m = armpatch.load(manifest(self.tmp), self.tmp)
        seg = seg_with()
        new = bytearray(seg)
        new[0x100] ^= 1
        with self.assertRaises(SystemExit):
            armpatch.check_diff(seg, new, m)

    def test_window_in_segment_header_refused(self):
        with self.assertRaises(SystemExit):
            armpatch.load(manifest(self.tmp, space=(("0xC0000040", "0x20"),)), self.tmp)
        with self.assertRaises(SystemExit):
            armpatch.load(manifest(self.tmp, sites=[{"addr": "0xC00000A0", "stock": "56", "new": "57"}]), self.tmp)

    def test_window_outside_firmware_refused(self):
        with self.assertRaises(SystemExit):
            armpatch.load(manifest(self.tmp, space=(("0xC0280000", "0x1000"),)), self.tmp)

    def blobfile(self, data, name="b.bin"):
        p = os.path.join(self.tmp, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def test_site_site_overlap_refused(self):
        s = [{"addr": "0xC0149754", "stock": b"Memory".hex(), "new": b"FRANKS".hex()},
             {"addr": "0xC0149758", "stock": b"ry In".hex(), "new": b"XX YY".hex()}]
        with self.assertRaises(SystemExit):
            armpatch.load(manifest(self.tmp, sites=s), self.tmp)

    def test_adjacent_sites_accepted(self):
        s = [{"addr": "0xC0149754", "stock": b"Memo".hex(), "new": b"FRAN".hex()},
             {"addr": "0xC0149758", "stock": b"ry In".hex(), "new": b"K TST".hex()}]
        m = armpatch.load(manifest(self.tmp, sites=s), self.tmp)
        new = armpatch.apply(seg_with(), m, b"\xff" * 32)
        self.assertEqual(bytes(new[0x149754:0x14975D]), b"FRANK TST")

    def test_blob_site_overlap_refused(self):
        b = self.blobfile(b"\x01" * 4)
        s = [{"addr": "0xC0200004", "stock": "ffff", "new": "0102"}]
        m = armpatch.load(manifest(self.tmp, sites=s, blobs=[{"addr": "0xC0200002", "file": b}]), self.tmp)
        with self.assertRaises(SystemExit):
            armpatch.apply(seg_with(), m, b"\xff" * 32)

    def test_blob_blob_overlap_refused(self):
        b = self.blobfile(b"\x01" * 4)
        m = armpatch.load(manifest(self.tmp, blobs=[{"addr": "0xC0200000", "file": b},
                                                     {"addr": "0xC0200002", "file": b}]), self.tmp)
        with self.assertRaises(SystemExit):
            armpatch.apply(seg_with(), m, b"\xff" * 32)

    def test_blob_across_adjacent_windows(self):
        b = self.blobfile(b"\x01" * 4)
        m = armpatch.load(manifest(self.tmp, blobs=[{"addr": "0xC020FFFE", "file": b}],
                                   space=(("0xC0200000", "0x10000"), ("0xC0210000", "0x10"))), self.tmp)
        seg = seg_with()
        seg[0x210000:0x210010] = b"\xff" * 16
        m["fw_ca"], m["fw_cb"] = armfw.sums(seg, b"\xff" * 32)
        new = armpatch.apply(seg, m, b"\xff" * 32)
        self.assertEqual(bytes(new[0x20FFFE:0x210002]), b"\x01" * 4)

    def test_check_diff_non_ff_code_space_refused(self):
        m = armpatch.load(manifest(self.tmp), self.tmp)
        seg = seg_with()
        seg[0x200005] = 0
        new = bytearray(seg)
        new[0x200005] = 7
        with self.assertRaises(SystemExit):
            armpatch.check_diff(seg, new, m)

    def test_check_diff_length_mismatch_refused(self):
        m = armpatch.load(manifest(self.tmp), self.tmp)
        seg = seg_with()
        with self.assertRaises(SystemExit):
            armpatch.check_diff(seg, seg[:-1], m)
        with self.assertRaises(SystemExit):
            armpatch.check_diff(seg[:-1], seg, m)

    def test_check_diff_below_0x100_refused(self):
        m = {"code_space": [(armfw.DDR_BASE, 0x1000)], "sites": [], "blobs": []}
        seg = seg_with()
        new = bytearray(seg)
        new[0x10] ^= 1
        with self.assertRaises(SystemExit):
            armpatch.check_diff(seg, new, m)

    def test_empty_blob_refused(self):
        b = self.blobfile(b"")
        with self.assertRaises(SystemExit):
            armpatch.load(manifest(self.tmp, blobs=[{"addr": "0xC0200000", "file": b}]), self.tmp)

    def test_bool_length_refused(self):
        with self.assertRaises(SystemExit):
            armpatch.load(manifest(self.tmp, space=(("0xC0200000", True),)), self.tmp)

    def test_bad_manifest_input_refused(self):
        for site in ({"addr": "0xC0149754", "stock": "abc", "new": "abc"}, {"addr": "0xC0149754"},
                     {"addr": "zz", "stock": "00", "new": "01"}):
            with self.assertRaises(SystemExit):
                armpatch.load(manifest(self.tmp, sites=[site]), self.tmp)
        with self.assertRaises(SystemExit):
            armpatch.load(manifest(self.tmp, blobs=[{"addr": "0xC0200000", "file": "missing.bin"}]), self.tmp)
        b = self.blobfile(b"\x01" * 8)
        for addr in ("0xC0000000", "0xC00000FC", "0xC027FFFC"):
            with self.assertRaises(SystemExit):
                armpatch.load(manifest(self.tmp, blobs=[{"addr": addr, "file": b}]), self.tmp)


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class Cli(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """A synthetic 32 MiB flash image and a manifest (one site, one blob) for it."""
        cls.tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        img = bytearray(b"\xff" * 0x2000000)
        img[armfw.FW_FLASH + 0x149754:armfw.FW_FLASH + 0x14975D] = b"Memory In"
        img[armfw.FW_FLASH + 0x40:armfw.FW_FLASH + 0x60] = b"V1.11.000".ljust(32, b"\x20")
        img[armfw.FW_FLASH + 0x62:armfw.FW_FLASH + 0x64] = b"\x34\x12"
        cls.img = bytes(img)
        cls.ca, cls.cb = armfw.sums(armfw.segment_from_flash(img), armfw.banner_from_flash(img))
        cls.src = os.path.join(cls.tmp, "in.bin")
        with open(cls.src, "wb") as f:
            f.write(img)
        cls.blob = os.path.join(cls.tmp, "b.bin")
        with open(cls.blob, "wb") as f:
            f.write(b"\x01\x02\x03\x04")
        cls.mp = os.path.join(cls.tmp, "m.json")
        with open(cls.mp, "w") as f:
            json.dump({"fw_ca": cls.ca, "fw_cb": cls.cb, "code_space": [["0xC0200000", "0x100"]],
                       "sites": [{"addr": "0xC0149754", "stock": b"Memory In".hex(), "new": b"FRANK TST".hex()}],
                       "blobs": [{"addr": "0xC0200000", "file": "b.bin"}]}, f)

    def assertOutIsInputRefused(self, out):
        before = sha(out)
        r = subprocess.run([sys.executable, TOOL, self.src, self.mp, out], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("REFUSED", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(sha(out), before)
        self.assertEqual(glob.glob(os.path.join(self.tmp, ".armpatch-*.tmp")), [])

    def test_cli_out_is_manifest_refused(self):
        self.assertOutIsInputRefused(self.mp)

    def test_cli_out_is_blob_refused(self):
        self.assertOutIsInputRefused(self.blob)

    def test_cli_updates_fc_and_refuses_in_place(self):
        src, mp, cb, img = self.src, self.mp, self.cb, self.img
        out = os.path.join(self.tmp, "out.bin")
        r = subprocess.run([sys.executable, TOOL, src, mp, out], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(glob.glob(os.path.join(self.tmp, ".armpatch-*.tmp")), [])
        with open(out, "rb") as f:
            res = f.read()
        self.assertEqual(res[armfw.FW_FLASH + 0x149754:armfw.FW_FLASH + 0x14975D], b"FRANK TST")
        self.assertEqual(res[armfw.FW_FLASH + 0x200000:armfw.FW_FLASH + 0x200004], b"\x01\x02\x03\x04")
        _, cb_new = armfw.sums(armfw.segment_from_flash(res), armfw.banner_from_flash(res))
        fc = res[armfw.FW_FLASH + 0x62] | (res[armfw.FW_FLASH + 0x63] << 8)
        self.assertEqual(fc, (0x1234 - cb + cb_new) & 0xFFFF)
        r = subprocess.run([sys.executable, TOOL, src, mp, src], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("REFUSED", r.stderr)
        with open(src, "rb") as f:
            self.assertEqual(f.read(), bytes(img))

    def test_cli_missing_flash_refused(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        tool = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "armpatch.py")
        r = subprocess.run([sys.executable, tool, os.path.join(tmp, "none.bin"), "m.json", os.path.join(tmp, "o.bin")],
                           capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("REFUSED", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    @unittest.skipUnless(os.path.exists(FLASH_K), "needs " + FLASH_K)
    def test_cli_v111_string_patch(self):
        """The committed proof manifest, through the CLI, on the V1.11 flash image."""
        m = armpatch.load(R7_MANIFEST)
        self.assertEqual((m["firmware"], m["fw_ca"], m["fw_cb"]), ("V1.11.000", 0x244B, 0x6BF3))
        out = os.path.join(self.tmp, "v111.bin")
        self.addCleanup(lambda: os.path.exists(out) and os.remove(out))
        r = subprocess.run([sys.executable, TOOL, FLASH_K, R7_MANIFEST, out], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(FLASH_K, "rb") as f:
            a = f.read()
        with open(out, "rb") as f:
            b = f.read()
        self.assertEqual(len(a), len(b))
        self.assertEqual(b[0x200062] | (b[0x200063] << 8), 0x38D5)
        diff = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
        self.assertTrue(all(i in (0x200062, 0x200063) or 0x349754 <= i < 0x34975D for i in diff))
        self.assertEqual(b[0x349754:0x34975D], b"FRANK TST")


if __name__ == "__main__":
    unittest.main()
