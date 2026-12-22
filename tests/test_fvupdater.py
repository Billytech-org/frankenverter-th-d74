# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
import glob
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import armfw  # noqa: E402
import armpatch  # noqa: E402
import fvupdater as U  # noqa: E402

RADIO = os.path.join(HERE, "..", "build", "radio")
SAME = os.path.join(RADIO, "same.exe")
SEG2_RX = os.path.join(RADIO, "seg2.rx.bin")
FRANK_RX = os.path.join(RADIO, "TH-D74_V111_FRANK_RX.exe")
TOOL = os.path.join(HERE, "..", "tools", "fvupdater.py")
R7_MANIFEST = os.path.join(HERE, "..", "patches", "r7_string.json")
FW_SA, IMG_SA, DSP_SA, CHK_SA, BANNER_SA = 0x60200000, 0x60600000, 0x60E00000, 0x60200062, 0x60200040


def read(path):
    with open(path, "rb") as f:
        return f.read()


def write(path, data):
    with open(path, "wb") as f:
        f.write(data)


def sha(path):
    return hashlib.sha256(read(path)).hexdigest()


INV = bytes(x ^ 0xFF for x in range(256))
SUB = [bytes((x - c) & 0xFF for x in range(256)) for c in range(256)]


def fast_decode(stream):
    """Same result as fvupdater.decode, written independently and faster: per line, every other byte (from the
    first) is inverted; then byte g of the whole stream has 39 * (g + 1) subtracted (mod 256), done as 256 strided
    translates."""
    toks = [(m.start(), m.group().decode("ascii")) for m in re.finditer(rb"\S+", stream)]
    lines = []
    for _, t in toks:
        b = bytearray.fromhex(t[1:1 + 2 * ((len(t) - 1) // 2)])
        b[0::2] = b[0::2].translate(INV)
        lines.append(b)
    g = bytearray().join(lines)
    for r in range(256):
        g[r::256] = g[r::256].translate(SUB[(39 * (r + 1)) & 0xFF])
    out, pos = [], 0
    for (start, t), b in zip(toks, lines):
        out.append((start, t, bytes(g[pos:pos + len(b)])))
        pos += len(b)
    return out


def decode(path):
    exe = read(path)
    r0, rn = U.resource(exe)
    t = fast_decode(exe[r0:r0 + rn])
    segs = {int(s["hdr"]["SA"], 16): s for s in U.segments(t)}
    return t, segs


def run_tool(*args):
    return subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True)


def leftover_tmp(out):
    return glob.glob(os.path.join(os.path.dirname(out), ".fvupdater-*.tmp"))


def fc_lines(t):
    return [p for _, _, p in t if p.startswith(b"#FC=")]


@unittest.skipUnless(os.path.exists(SAME), "needs build/radio/same.exe (local Kenwood V1.11 updater copy)")
class FirmwareSegment(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.same_sha = sha(SAME)
        cls.t0, cls.segs0 = decode(SAME)
        cls.fw = bytes(U.image(cls.t0, cls.segs0[FW_SA]))
        cls.banner = bytes(U.image(cls.t0, cls.segs0[BANNER_SA])[:32])
        cls.fw_path = os.path.join(cls.tmp, "fw.bin")
        write(cls.fw_path, cls.fw)
        ca, cb = armfw.sums(cls.fw, cls.banner)
        base = {"firmware": "V1.11.000", "fw_ca": f"0x{ca:04X}", "fw_cb": f"0x{cb:04X}",
                "code_space": [["0xC0200000", "0x100"]], "sites": [], "blobs": []}
        cls.manifest = cls.dump("m.json", base)
        write(os.path.join(cls.tmp, "blob.bin"), b"\x01\x02\x03\x04")
        cls.blob_manifest = cls.dump("mb.json", dict(base, blobs=[{"file": "blob.bin", "addr": "0xC0200000"}]))
        cls.other_manifest = cls.dump("mo.json", dict(base, fw_ca=f"0x{(ca + 1) & 0xFFFF:04X}"))
        cls.site_manifest = cls.dump("ms.json", dict(
            base, code_space=[["0xC016E000", "0x112000"]],
            sites=[{"addr": "0xC0149754", "stock": b"Memory In".hex(), "new": b"FRANK TST".hex()}]))

    @classmethod
    def dump(cls, name, m):
        path = os.path.join(cls.tmp, name)
        with open(path, "w") as f:
            json.dump(m, f)
        return path

    def tearDown(self):
        self.assertEqual(sha(SAME), self.same_sha, "build/radio/same.exe changed")

    def fw_args(self, fw, out, manifest=None):
        return ["--fw", fw, "--manifest", manifest or self.manifest, SAME, "stock", out]

    def build(self, fw, manifest, name):
        p = os.path.join(self.tmp, name + ".bin")
        write(p, fw)
        out = os.path.join(self.tmp, name + ".exe")
        r = run_tool(*self.fw_args(p, out, manifest))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(leftover_tmp(out), [])
        return out

    def assertRefused(self, args, out):
        """A refused run exits non-zero with REFUSED and leaves no OUT, even when an old OUT was there."""
        write(out, b"stale")
        r = run_tool(*args)
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("REFUSED", r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertFalse(os.path.exists(out))
        self.assertEqual(leftover_tmp(out), [])
        return r.stdout + r.stderr

    def assertRefusedIntact(self, args, path):
        """OUT is an input: refused, and the input still has its bytes."""
        before = sha(path)
        r = run_tool(*args)
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("REFUSED", r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(sha(path), before)
        self.assertEqual(leftover_tmp(path), [])

    def refuse_fw(self, fw, manifest, name):
        p = os.path.join(self.tmp, name + ".bin")
        write(p, fw)
        out = os.path.join(self.tmp, name + ".exe")
        return self.assertRefused(self.fw_args(p, out, manifest), out)

    def test_fast_decode_matches_tool(self):
        exe = read(SAME)
        r0, _ = U.resource(exe)
        cut = self.t0[6000][0]          # a token boundary well into the FIRMWARE records
        self.assertEqual(fast_decode(exe[r0:r0 + cut]), U.decode(exe[r0:r0 + cut]))

    def test_identity(self):
        out = os.path.join(self.tmp, "id.exe")
        r = run_tool(*self.fw_args(self.fw_path, out))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(read(out), read(SAME))

    def test_change_inside_window(self):
        fw = bytes(armpatch.apply(self.fw, armpatch.load(self.blob_manifest), self.banner))
        self.assertEqual(fw[0x200000:0x200004], b"\x01\x02\x03\x04")
        out = self.build(fw, self.blob_manifest, "fw2")
        t, segs = decode(out)
        self.assertEqual(bytes(U.image(t, segs[FW_SA])), fw)
        ca, cb = armfw.sums(fw, self.banner)
        self.assertEqual(int(segs[FW_SA]["hdr"]["CA"], 16), ca)
        self.assertEqual(int(segs[FW_SA]["hdr"]["CB"], 16), cb)
        fc = (cb + int(segs[IMG_SA]["hdr"]["CA"], 16) + int(segs[DSP_SA]["hdr"]["CA"], 16)) & 0xFFFF
        self.assertEqual(bytes(U.image(t, segs[CHK_SA])[:2]), fc.to_bytes(2, "little"))
        self.assertEqual(fc_lines(t), [f"#FC=0x{fc:04X}".encode()])

        # exactly these tokens change: the FIRMWARE record holding offset 0x200000, FIRMWARE CA / CB, #FC, the
        # check-byte data record and its CA / CB
        fw0, chk0 = self.segs0[FW_SA], self.segs0[CHK_SA]
        block, rec = 0, []
        for i in fw0["data"]:
            p = self.t0[i][2]
            n, a, typ = p[0], p[1] << 8 | p[2], p[3]
            if typ == 4:
                block = p[4] << 8 | p[5]
            elif typ == 0 and block * 0x10000 + a <= 0x200000 < block * 0x10000 + a + n:
                rec.append(i)
        self.assertEqual(len(rec), 1)
        chk_rec = [i for i in chk0["data"] if self.t0[i][2][3] == 0]
        fc_tok = [i for i, (_, _, p) in enumerate(self.t0) if p.startswith(b"#FC=")]
        want = set(rec) | set(chk_rec) | set(fc_tok) | {fw0["hidx"]["CA"], fw0["hidx"]["CB"],
                                                         chk0["hidx"]["CA"], chk0["hidx"]["CB"]}
        self.assertEqual(len(t), len(self.t0))
        self.assertEqual([x[0] for x in t], [x[0] for x in self.t0])
        changed = {i for i, (x, y) in enumerate(zip(self.t0, t)) if x[1] != y[1]}
        self.assertEqual(changed, want)
        exe0, exe = read(SAME), read(out)
        r0, rn = U.resource(exe0)
        self.assertEqual(len(exe), len(exe0))
        self.assertEqual(exe[:r0], exe0[:r0])
        self.assertEqual(exe[r0 + rn:], exe0[r0 + rn:])

    def test_site_change(self):
        fw = bytes(armpatch.apply(self.fw, armpatch.load(self.site_manifest), self.banner))
        self.assertEqual(fw[0x149754:0x14975D], b"FRANK TST")
        out = self.build(fw, self.site_manifest, "site")
        t, segs = decode(out)
        got = bytes(U.image(t, segs[FW_SA]))
        self.assertEqual(got, fw)
        self.assertEqual(got[0xA0:0xAF], b"V1.11.000      ")
        self.assertEqual(fc_lines(t), [b"#FC=0x38D5"])
        self.assertEqual(bytes(U.image(t, segs[CHK_SA])[:2]), struct.pack("<H", 0x38D5))

    @unittest.skipUnless(os.path.exists(SEG2_RX) and os.path.exists(R7_MANIFEST),
                         "needs build/radio/seg2.rx.bin and patches/r7_string.json")
    def test_rx_only_with_r7_firmware(self):
        """The committed proof manifest's FIRMWARE together with the RX-only DSP."""
        fw = bytes(armpatch.apply(self.fw, armpatch.load(R7_MANIFEST), self.banner))
        p = os.path.join(self.tmp, "r7fw.bin")
        write(p, fw)
        out = os.path.join(self.tmp, "r7rx.exe")
        r = run_tool("--rx-only", "--fw", p, "--manifest", R7_MANIFEST, SAME, SEG2_RX, out)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(leftover_tmp(out), [])
        t, segs = decode(out)
        self.assertEqual(bytes(U.image(t, segs[DSP_SA])), read(SEG2_RX))
        self.assertEqual(bytes(U.image(t, segs[FW_SA])), fw)
        self.assertEqual(fc_lines(t), [b"#FC=0xFCC4"])
        self.assertEqual(bytes(U.image(t, segs[CHK_SA])[:2]), struct.pack("<H", 0xFCC4))

    def test_change_outside_window_refused(self):
        fw = bytearray(self.fw)
        fw[0x200100] ^= 0xFF
        msg = self.refuse_fw(fw, self.manifest, "fw3")
        self.assertNotIn("REFUSED: armpatch: REFUSED", msg)

    def test_not_manifest_output_refused(self):
        fw = bytearray(self.fw)
        fw[0x200000:0x200004] = b"\x05\x06\x07\x08"
        self.refuse_fw(fw, self.blob_manifest, "fw4")

    def test_manifest_for_other_firmware_refused(self):
        self.refuse_fw(self.fw, self.other_manifest, "fw5")

    def test_wrong_length_refused(self):
        self.refuse_fw(self.fw[:-1], self.manifest, "short")

    def test_fw_without_manifest_refused(self):
        out = os.path.join(self.tmp, "nomanifest.exe")
        self.assertRefused(["--fw", self.fw_path, SAME, "stock", out], out)

    def test_empty_fw_path_refused(self):
        out = os.path.join(self.tmp, "emptyfw.exe")
        self.assertRefused(["--fw", "", "--manifest", self.manifest, SAME, "stock", out], out)

    def same_link(self, name):
        link = os.path.join(self.tmp, name)
        os.symlink(os.path.abspath(SAME), link)
        self.addCleanup(os.remove, link)
        return link

    def test_out_is_stock_refused(self):
        link = self.same_link("same_link.exe")     # the same path as STOCK and OUT
        self.assertRefusedIntact(["--fw", self.fw_path, "--manifest", self.manifest, link, "stock", link], SAME)
        self.assertTrue(os.path.islink(link))

    def test_out_symlink_to_stock_refused(self):
        link = self.same_link("out_link.exe")      # OUT resolves to STOCK
        self.assertRefusedIntact(["--fw", self.fw_path, "--manifest", self.manifest, SAME, "stock", link], SAME)
        self.assertTrue(os.path.islink(link))

    def test_out_is_manifest_refused(self):
        m = os.path.join(self.tmp, "m_out.json")
        shutil.copyfile(self.manifest, m)
        self.assertRefusedIntact(["--fw", self.fw_path, "--manifest", m, SAME, "stock", m], m)

    def test_out_is_fw_refused(self):
        p = os.path.join(self.tmp, "fw_out.bin")
        shutil.copyfile(self.fw_path, p)
        self.assertRefusedIntact(["--fw", p, "--manifest", self.manifest, SAME, "stock", p], p)

    def test_out_is_blob_refused(self):
        blob = os.path.join(self.tmp, "blob_out.bin")
        write(blob, b"\x01\x02\x03\x04")
        with open(self.blob_manifest) as f:
            m = json.load(f)
        m["blobs"] = [{"file": "blob_out.bin", "addr": "0xC0200000"}]
        mpath = self.dump("mb_out.json", m)
        self.assertRefusedIntact(["--fw", self.fw_path, "--manifest", mpath, SAME, "stock", blob], blob)

    def test_missing_inputs_refused(self):
        missing = os.path.join(self.tmp, "does_not_exist.bin")
        out = os.path.join(self.tmp, "missing.exe")
        self.assertRefused(["--fw", missing, "--manifest", self.manifest, SAME, "stock", out], out)
        self.assertRefused(["--fw", self.fw_path, "--manifest", missing, SAME, "stock", out], out)
        self.assertRefused([missing, "stock", out], out)
        self.assertRefused([SAME, missing, out], out)


@unittest.skipUnless(all(os.path.exists(p) for p in (SAME, SEG2_RX, FRANK_RX)),
                     "needs build/radio/same.exe, seg2.rx.bin and TH-D74_V111_FRANK_RX.exe")
class DspOnly(unittest.TestCase):
    def test_rx_only_reproduces_reference(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        out = os.path.join(tmp, "rx.exe")
        r = run_tool("--rx-only", SAME, SEG2_RX, out)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(read(out), read(FRANK_RX))


if __name__ == "__main__":
    unittest.main()
