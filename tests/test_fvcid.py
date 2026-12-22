#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""tests for tools/fvcid.py and src/fv_cid.h: the caller-ID database, its converter and its lookup.

The interesting one is test_c_and_python_agree: build/cid_test resolves ids out of the same file the Python
reader does, and the two answers are compared field by field.  The C is what would run on the radio and the
Python is what builds the card, so they are the two halves of the format and they have to meet in the middle.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import fvcid  # noqa: E402

TOOL = os.path.join(HERE, "..", "tools", "fvcid.py")
CID_TEST = os.path.join(HERE, "..", "build", "cid_test")
FIXTURE = os.path.join(HERE, "data", "cid_fixture.csv")
SRC = os.path.join(HERE, "..", "src", "fv_cid.h")


def build_fixture(tmp, **kw):
    out = os.path.join(tmp, "FRANKEN.CID")
    rows = fvcid.read_csv(FIXTURE, kw.pop("limit", 0))
    blob, st = fvcid.build(rows, epoch=kw.pop("epoch", 1765670400))
    with open(out, "wb") as f:
        f.write(blob)
    return out, st, rows


class Fixture(unittest.TestCase):
    """The committed fixture is synthetic, and it stays that way."""

    def test_no_real_identities(self):
        with open(FIXTURE) as f:
            text = f.read().upper()
        # every call sign in the fixture is a synthetic N0... one, so no real operator's identity is in it
        for row in fvcid.read_csv(FIXTURE):
            self.assertTrue(row[1].startswith("N0"), row[1])

    def test_the_standing_test_identity_is_there(self):
        ids = {}
        for r in fvcid.read_csv(FIXTURE):
            ids.setdefault(r[0], r)   # the FIRST row of a duplicated id, as build() keeps
        self.assertEqual(ids[3112345][1], "N0CALL")      # the repo's convention (CLAUDE.md)

    def test_no_database_is_committed(self):
        """A converted .CID or a downloaded user.csv must never be committed: both are other people's data."""
        root = os.path.join(HERE, "..")
        out = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True).stdout.split()
        for p in out:
            self.assertFalse(p.lower().endswith(".cid"), p)
            self.assertNotIn("user.csv", p.lower())


class Convert(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_build_and_verify(self):
        out, st, rows = build_fixture(self.tmp)
        self.assertEqual(st["dupes"], 2)                               # the fixture has two duplicated ids
        self.assertEqual(st["count"], len(rows) - 2)
        c, probs = fvcid.verify(out)
        self.assertEqual(probs, [])
        self.assertEqual(c.count, st["count"])
        self.assertEqual(c.index_count, (c.count + 15) // 16)
        self.assertEqual(c.epoch, 1765670400)
        self.assertEqual(os.path.getsize(out) % 512, 0)
        self.assertEqual(c.data_off % 512, 0)
        self.assertEqual(c.index_off, 512)

    def test_sorted_ascending_and_unique(self):
        out, _st, _rows = build_fixture(self.tmp)
        ids = [rid for rid, _r in fvcid.Cid(out).records()]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(len(ids), len(set(ids)))

    def test_duplicate_keeps_the_first_row(self):
        """A stable sort is the whole reason the duplicate rule is predictable: the CSV's first row wins."""
        out, _st, _rows = build_fixture(self.tmp)
        c = fvcid.Cid(out)
        self.assertEqual(c.find(3112345)["call"], "N0CALL")            # not N0DUPE, which comes later in the CSV
        self.assertEqual(c.find(2340001)["call"], "N0GBA")             # not N0DUPF, which is also out of order

    def test_index_names_each_blocks_first_record(self):
        out, _st, _rows = build_fixture(self.tmp)
        c = fvcid.Cid(out)
        recs = [rid for rid, _r in c.records()]
        c.f.seek(c.index_off)
        idx = c.f.read(c.index_count * 4)
        for i in range(c.index_count):
            self.assertEqual(int.from_bytes(idx[4 * i:4 * i + 4], "little"), recs[i * 16], i)

    def test_truncation_is_flagged_not_hidden(self):
        out, _st, _rows = build_fixture(self.tmp)
        c = fvcid.Cid(out)
        long_call = c.find(3100003)
        self.assertEqual(long_call["call"], "N0VERYLONG")              # cut at ten
        self.assertTrue(long_call["flags"] & fvcid.F_CTRUNC)
        long_name = c.find(3112346)
        self.assertTrue(long_name["flags"] & fvcid.F_NTRUNC)
        self.assertLessEqual(len(long_name["name"]), 16)
        self.assertEqual(long_name["name"], "Nolan A")                 # the surname initialled, not chopped
        self.assertEqual(c.find(208001)["flags"] & fvcid.F_RPT, fvcid.F_RPT)   # six digits = a repeater
        self.assertEqual(c.find(3112345)["flags"], 0)

    def test_country_comes_from_the_id(self):
        out, _st, _rows = build_fixture(self.tmp)
        c = fvcid.Cid(out)
        for rid, iso in ((3112345, "US"), (2340001, "GB"), (2350007, "GB"), (2620100, "DE"), (2630100, "DE"),
                         (2640100, "DE"), (3022001, "CA"), (5050001, "AU"), (3300001, "PR"), (3320001, "VI"),
                         (5350001, "GU"), (6580001, "SH"), (3170001, "US"), (208001, "FR")):
            self.assertEqual(c.find(rid)["iso"], iso, rid)
        for rid in (1234, 9999999):                                    # outside the allocation scheme
            self.assertEqual(c.find(rid)["cc"], fvcid.CC_NONE, rid)
            self.assertEqual(c.find(rid)["iso"], "--", rid)

    def test_empty_csv_builds_an_empty_database(self):
        src = os.path.join(self.tmp, "empty.csv")
        with open(src, "w") as f:
            f.write("RADIO_ID,CALLSIGN,FIRST_NAME,LAST_NAME\n")
        out = os.path.join(self.tmp, "E.CID")
        self.assertEqual(fvcid.main(["fvcid.py", "build", src, out]), 0)
        c, probs = fvcid.verify(out)
        self.assertEqual((c.count, c.index_count, probs), (0, 0, []))
        self.assertIsNone(c.find(3112345))

    def test_corrupt_header_is_refused(self):
        out, _st, _rows = build_fixture(self.tmp)
        with open(out, "rb") as f:
            good = f.read()
        for off, what in ((0, b"X"), (7, b"\x01")):
            b = bytearray(good)
            b[off:off + 1] = what
            with open(out, "wb") as f:
                f.write(bytes(b))
            with self.assertRaises(ValueError):
                fvcid.Cid(out)
        b = bytearray(good)                                            # a flipped bit with the CRC left alone
        b[12] ^= 0x55
        with open(out, "wb") as f:
            f.write(bytes(b))
        with self.assertRaisesRegex(ValueError, "CRC"):
            fvcid.Cid(out)

    def test_truncated_file_is_caught_by_verify(self):
        out, _st, _rows = build_fixture(self.tmp)
        with open(out, "rb") as f:
            good = f.read()
        with open(out, "wb") as f:
            f.write(good[:-512])
        _c, probs = fvcid.verify(out)
        self.assertTrue(probs, "a file a block short must not verify")
        self.assertTrue(any("short" in p or "crc_data" in p for p in probs), probs)

    def test_cli_round_trip(self):
        out = os.path.join(self.tmp, "C.CID")
        r = subprocess.run([sys.executable, TOOL, "build", FIXTURE, out, "--epoch", "1765670400"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("verify: OK", r.stdout)
        r = subprocess.run([sys.executable, TOOL, "verify", out], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = subprocess.run([sys.executable, TOOL, "lookup", out, "3112345"], capture_output=True, text=True)
        self.assertIn("N0CALL", r.stdout)
        self.assertIn("1 read", r.stdout)
        r = subprocess.run([sys.executable, TOOL, "stats", out], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class Lookup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path, _st, self.rows = build_fixture(self.tmp)
        self.ids = sorted({r[0] for r in self.rows})

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_every_record_and_both_neighbours(self):
        c = fvcid.Cid(self.path)
        have = set(self.ids)
        for rid in self.ids:
            self.assertIsNotNone(c.find(rid), rid)
            for n in (rid - 1, rid + 1):
                if n not in have and n > 0:
                    self.assertIsNone(c.find(n), n)

    def test_first_last_and_outside(self):
        c = fvcid.Cid(self.path)
        self.assertEqual(c.find(self.ids[0])["id"], self.ids[0])
        self.assertEqual(c.find(self.ids[-1])["id"], self.ids[-1])
        self.assertIsNone(c.find(self.ids[0] - 1))
        self.assertIsNone(c.find(self.ids[-1] + 1))
        self.assertIsNone(c.find(1))
        self.assertIsNone(c.find(0xFFFFFF))

    def test_one_read_with_the_index_resident(self):
        c = fvcid.Cid(self.path, stride=1)
        for rid in self.ids:
            c.reads = 0
            c.find(rid)
            self.assertEqual(c.reads, 1, rid)
        for rid in self.ids:                                           # and a miss costs the same
            c.reads = 0
            c.find(rid + 1)
            self.assertLessEqual(c.reads, 1, rid)

    def test_every_stride_agrees(self):
        base = {rid: fvcid.Cid(self.path, stride=1).find(rid) for rid in self.ids}
        for stride in (1, 2, 4, 8, 64, 0):
            c = fvcid.Cid(self.path, stride=stride)
            for rid in self.ids:
                self.assertEqual(c.find(rid), base[rid], (stride, rid))
            self.assertIsNone(c.find(self.ids[0] - 1), stride)
            self.assertIsNone(c.find(self.ids[-1] + 1), stride)

    @unittest.skipUnless(os.path.exists(CID_TEST), "build/cid_test not built")
    def test_c_and_python_agree(self):
        """The reader that would run on the radio and the writer that builds the card, on the same bytes."""
        probe = []
        for rid in self.ids:
            probe += [rid - 1, rid, rid + 1]
        probe += [0, 1, 99999, 100000, 1000000, 9999999, 0xFFFFFF]
        probe = [str(p) for p in probe if p > 0]
        r = subprocess.run([CID_TEST, self.path] + probe, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = r.stdout.strip().splitlines()
        self.assertEqual(len(lines), len(probe))
        c = fvcid.Cid(self.path, stride=1)
        for line, want_id in zip(lines, probe):
            rid, verdict, call, name, cc, flags, mcc, reads = line.split("|")
            self.assertEqual(rid, want_id)
            got = c.find(int(want_id))
            self.assertEqual(int(mcc), fvcid.mcc_of(int(want_id)), line)
            if verdict == "OK":
                self.assertIsNotNone(got, line)
                self.assertEqual((call, name, int(cc), int(flags)),
                                 (got["call"], got["name"], got["cc"], got["flags"]), line)
                self.assertLessEqual(int(reads), 1, line)   # 0 when the probe before it shared the block
            else:
                self.assertEqual(verdict, "MISS", line)
                self.assertIsNone(got, line)
        c.close()


class Arithmetic(unittest.TestCase):
    """The numbers docs/CALLERID.md quotes, checked rather than asserted."""

    def test_record_fits_a_block_exactly(self):
        self.assertEqual(fvcid.BLK % fvcid.REC, 0)
        self.assertEqual(fvcid.PER_BLK, 16)
        self.assertEqual(4 + fvcid.CALL_W + fvcid.NAME_W + 2, fvcid.REC)

    def test_250k_sizes(self):
        n = 250000
        blocks = (n + 15) // 16
        idx_bytes = blocks * 4
        idx_padded = (idx_bytes + 511) // 512 * 512
        self.assertEqual(blocks, 15625)
        self.assertEqual(n * fvcid.REC, 8000000)
        self.assertEqual(idx_bytes, 62500)
        self.assertEqual(idx_padded, 62976)
        self.assertEqual(512 + idx_padded + n * fvcid.REC, 8063488)

    def test_308k_sizes(self):
        n = 307840                                       # the measured August 2026 population
        blocks = (n + 15) // 16
        idx_padded = (blocks * 4 + 511) // 512 * 512
        self.assertEqual((blocks, blocks * 4, idx_padded), (19240, 76960, 77312))
        self.assertEqual(512 + idx_padded + n * fvcid.REC, 9928704)

    def test_reads_bound_matches_the_table(self):
        """One read at stride 1, and ceil(log2 stride) + 1 beyond it - the table in docs/CALLERID.md 2.4."""
        import math
        for stride, reads in ((1, 1), (4, 3), (16, 5), (64, 7)):
            self.assertEqual(int(math.ceil(math.log2(stride))) + 1, reads, stride)
            self.assertEqual((15625 * 4) // stride, {1: 62500, 4: 15625, 16: 3906, 64: 976}[stride], stride)


class Header(unittest.TestCase):
    def test_crc32_is_the_standard_one(self):
        self.assertEqual(zlib.crc32(b"123456789") & 0xFFFFFFFF, 0xCBF43926)

    def test_c_header_constants_match_the_tool(self):
        import re
        with open(SRC) as f:
            src = f.read()
        for name, want in (("FV_CID_BLK", fvcid.BLK), ("FV_CID_REC", fvcid.REC), ("FV_CID_HDR_USED", fvcid.HDR_USED),
                           ("FV_CID_VERSION", fvcid.VERSION), ("FV_CID_CALL", fvcid.CALL_W),
                           ("FV_CID_NAME", fvcid.NAME_W)):
            m = re.search(r"^#define\s+%s\s+(\w+)" % name, src, re.M)
            self.assertIsNotNone(m, name)
            self.assertEqual(m.group(1), "%du" % want, name)
        self.assertIsNotNone(re.search(r"^#define\s+FV_CID_CC_NONE\s+0xFFu", src, re.M))
        self.assertEqual(fvcid.CC_NONE, 0xFF)

    def test_packed_header_is_what_the_c_parses(self):
        """fv_cid_pack_hdr and pack_hdr have to produce the same 48 bytes, CRC included."""
        h = fvcid.pack_hdr(42, 512, 3, 1024, 42 * 32, 1765670400, 0x11223344, 0x55667788)
        self.assertEqual(len(h), 48)
        self.assertEqual(h[0:8], fvcid.MAGIC)
        self.assertEqual(int.from_bytes(h[44:48], "little"), zlib.crc32(h[:44]) & 0xFFFFFFFF)


class ArmCost(unittest.TestCase):
    """What the lookup costs in the patch region, measured with the patch's own compiler and flags."""

    FLAGS = ["-mthumb", "-mcpu=arm926ej-s", "-Os", "-mno-unaligned-access", "-ffreestanding",
             "-ffunction-sections", "-fdata-sections", "-Wall", "-Wextra", "-Werror"]

    @unittest.skipUnless(shutil.which("arm-none-eabi-gcc"), "arm-none-eabi-gcc not installed")
    def test_compiles_for_the_patch_and_needs_no_libc(self):
        tmp = tempfile.mkdtemp()
        try:
            c = os.path.join(tmp, "probe.c")
            with open(c, "w") as f:
                f.write(PROBE)
            o = os.path.join(tmp, "probe.o")
            r = subprocess.run(["arm-none-eabi-gcc"] + self.FLAGS + ["-I", os.path.join(HERE, ".."), "-c", c,
                                                                     "-o", o], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            # the patch links without libc: only the compiler's own helpers may be undefined (Makefile cross-check)
            u = subprocess.run(["arm-none-eabi-nm", "-u", o], capture_output=True, text=True).stdout.split("\n")
            bad = [ln.split()[-1] for ln in u if ln.strip().startswith("U")
                   and not ln.split()[-1].startswith(("__aeabi_", "__gnu_thumb1_"))]
            self.assertEqual(bad, [], "undefined symbols the patch has no libc for: %r" % bad)
            size = subprocess.run(["arm-none-eabi-size", "-A", o], capture_output=True, text=True).stdout
            total = sum(int(ln.split()[1]) for ln in size.splitlines()
                        if ln.startswith((".text", ".rodata")) and len(ln.split()) > 1)
            print("\n  fv_cid.h on the ARM: %d bytes of .text + .rodata (of 1,099,396 free)" % total)
            self.assertLess(total, 4096, "the lookup should be about a kilobyte, not four")
        finally:
            shutil.rmtree(tmp)


PROBE = """
#include "src/fv_cid.h"
#define N __attribute__((noinline))
N int p_hdr(const uint8_t *b, uint32_t fb, struct fv_cid_hdr *h) { return fv_cid_parse_hdr(b, fb, h); }
N int p_open(struct fv_cid *c, fv_cid_read_fn r, void *x, uint32_t n) { return fv_cid_open(c, r, x, n); }
N void p_idx(struct fv_cid *c, const uint8_t *i, uint32_t n, uint32_t s) { fv_cid_set_index(c, i, n, s); }
N int p_find(struct fv_cid *c, uint32_t id, struct fv_cid_ent *e) { return fv_cid_find(c, id, e); }
N uint32_t p_crc(const void *p, uint32_t n) { return fv_cid_crc32(0, p, n); }
N unsigned p_mcc(uint32_t id) { return fv_cid_mcc(id); }
N int p_mccidx(const uint16_t *t, unsigned n, unsigned m) { return fv_cid_mcc_index(t, n, m); }
N void p_pack(uint8_t *r, uint32_t id, const char *c, const char *nm) { fv_cid_pack(r, id, c, nm, 1, 2); }
N void p_packh(uint8_t *b, const struct fv_cid_hdr *h) { fv_cid_pack_hdr(b, h); }
"""


if __name__ == "__main__":
    unittest.main()
