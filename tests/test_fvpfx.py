#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""tests for tools/fvpfx.py and arm/patch/fv_pfx.h: the caller's country from the call-sign prefix (ITU Radio
Regulations Appendix 42), for YSF / Wires-X / M17 calls and NXDN records without a country.

Three kinds of test. The TABLE: the ITU series as fetched (docs/CALLERID.md section 6.3), every series either a
country of tools/fvflag.py's list or deliberately unmapped with a reason, no two-character start allocated twice
except where the ITU itself lists one twice. The RULES: portable forms, suffixes, the split series, the
whole-letter rule, against hand-written expectations. The C: arm/patch/fv_pfx.h compiled and run over every
two-character start and the edge cases, against tools/fvpfx.py resolve(); and its cost on the ARM.
"""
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
import fvflag  # noqa: E402
import fvpfx  # noqa: E402

PATCH = os.path.join(HERE, "..", "arm", "patch")

EDGES = {
    # call field                -> ISO, or None
    "N0DEF": "US", "N0DEF     ": "US", "n0def": "US", "K0CALL": "US", "W4XYZ": "US", "AA1AA": "US",
    "KP4AA": "US",                 # a territory resolves to the administration the ITU allocated it to
    "DL0CALL": "DE", "DA0XYZ": "DE", "Y21AB": "DE", "G0CALL": "GB", "M0ABC": "GB", "2E0ABC": "GB", "VP9AB": "GB",
    "VK2ABC": "AU", "JA1XYZ": "JP", "VE3CALL": "CA", "F5ABC": "FR", "I2ABC": "IT", "R3AB": "RU", "UA9ABC": "RU",
    "EA4ABC": "ES", "PA3ABC": "NL", "PJ2AB": "NL", "P40A": "AW", "VR2XX": "HK", "XX9AB": "MO", "E51AB": "CK",
    "9A1AB": "HR", "4X1AB": "IL", "A65AB": "AE", "ZL1AB": "NZ", "ZS6AB": "ZA", "PY2AB": "BR", "LU1AB": "AR",
    "3DA0X": "SZ", "3DM1A": "SZ", "3DN1A": "FJ", "SSA1": "EG", "SSN1": "SD", "SU1AB": "EG", "ST2AB": "SD",
    "3D2AG": None,                 # a split series with a digit third: ambiguous by the table
    # portable forms
    "DL/N0CALL": "DE", "N0CALL/DL": "DE", "G/N0CALL": "GB", "F/DL0CALL": "FR", "EA8/DL0CALL": "ES",
    "VE3/N0CALL": "CA", "N0CALL/VE3": "CA", "N0CALL/4": "US", "N0CALL/P": "US", "N0CALL/M": "US",
    "N0CALL/QRP": "US", "N0CALL/A": "US", "DL0CALL/P": "DE", "N0CALL/MM": None, "N0CALL/AM": None,
    "DL/N0CALL/P": "DE", "DL/N0CALL/MM": None,
    # field noise: Wires-X node suffixes, M17 module letters, padding
    "N0DEF-ND": "US", "N0CALL M": "US", "DL0CALL.": "DE",
    # nothing
    "": None, "      ": None, "3112345": None, "/": None, "//P": None, "?": None, "-N0CALL": None,
    "Q1ABC": None, "01ABC": None, "1A1AB": None, "4U1UN": None, "4U1ITU": None, "C7A": None, "HV0A": None,
    "E44AB": None, "BV2AA": None, "BX1AB": None, "BU2AB": None, "YZ1AB": None, "4N1AB": None, "Z61AB": None,
    "U1ABC": None,                 # U is split among several administrations: U + digit names none
    "BA1AB": "CN", "BY1AB": "CN",
}


class Table(unittest.TestCase):
    def test_the_fetch_as_transcribed(self):
        self.assertEqual(len(fvpfx.ITU_SERIES), 310)
        self.assertEqual(len({n for _s, n in fvpfx.ITU_SERIES}), 205)
        names = {n for _s, n in fvpfx.ITU_SERIES}
        self.assertEqual(sorted(names), sorted(fvpfx.ITU_ISO), "every ITU name mapped, and nothing else")

    def test_spot_checks_against_the_itu_table(self):
        own = {s2: n for s2, lo, hi, n in fvpfx.series() if (lo, hi) == ("A", "Z")}
        for s2, name in (("KA", "United States of America"), ("NZ", "United States of America"),
                         ("WZ", "United States of America"), ("AA", "United States of America"),
                         ("DL", "Germany (Federal Republic of)"), ("GZ", "United Kingdom of Great Britain and "
                                                                       "Northern Ireland"),
                         ("VK", "Australia"), ("JA", "Japan"), ("VE", "Canada"), ("4X", "Israel (State of)"),
                         ("VR", "China (People's Republic of) - Hong Kong"), ("ZS", "South Africa (Republic of)")):
            self.assertEqual(own[s2], name, s2)

    def test_a_partition_apart_from_pj(self):
        seen = {}
        for s2, lo, hi, name in fvpfx.series():
            for k in range(fvpfx.ALPHA.index(lo), fvpfx.ALPHA.index(hi) + 1):
                seen.setdefault(s2 + fvpfx.ALPHA[k], set()).add(name)
        dup = {k: v for k, v in seen.items() if len(v) > 1}
        self.assertEqual(sorted({k[:2] for k in dup}), ["PJ"], dup)
        self.assertTrue(all(len(v) == 3 for v in dup.values()))

    def test_only_two_series_split_on_the_third_letter(self):
        _g, split = fvpfx.tables()
        self.assertEqual(sorted({fvpfx.ALPHA[r] + fvpfx.ALPHA[c] for r, c, *_ in split}), ["3D", "SS"])

    def test_every_series_is_a_known_country_or_deliberately_unmapped(self):
        for s2, lo, hi, name in fvpfx.series():
            iso = fvpfx.iso_of(s2, name)
            if iso:
                self.assertIn(iso, fvpfx.COUNTRIES, (s2, name))
            else:
                self.assertTrue(s2 in fvpfx.UNMAPPED or name in fvpfx.UNMAPPED,
                                "%s%s-%s%s (%s) resolves to nothing and UNMAPPED does not say why"
                                % (s2, lo, s2, hi, name))

    def test_every_iso_the_itu_names_is_drawable_or_explained(self):
        for name, iso in fvpfx.ITU_ISO.items():
            if iso is None or iso not in fvpfx.COUNTRIES:
                self.assertIn(name, fvpfx.UNMAPPED, name)

    def test_the_numbering_is_fvflags(self):
        for iso in ("US", "DE", "GB", "AU"):
            n = fvpfx.number(iso)
            self.assertEqual(n, 1 + sorted({c for _, c in fvflag.MCC}).index(iso))
        self.assertLessEqual(max(max(r) for r in fvpfx.tables()[0]), fvpfx.SPLIT)

    def test_whole_letters(self):
        g, _ = fvpfx.tables()
        whole = [fvpfx.ALPHA[r] for r in range(36) if g[r][0]]
        self.assertEqual(whole, ["2", "F", "G", "I", "K", "M", "N", "R", "W"])


class Rules(unittest.TestCase):
    def test_edges(self):
        bad = {c: (fvpfx.resolve(c), w) for c, w in EDGES.items() if fvpfx.resolve(c) != w}
        self.assertEqual(bad, {})


class Committed(unittest.TestCase):
    def test_the_committed_header_is_what_the_generator_writes(self):
        with open(os.path.join(PATCH, "fv_pfx_data.h")) as f:
            self.assertEqual(f.read(), fvpfx.header(),
                             "arm/patch/fv_pfx_data.h is stale: python3 tools/fvpfx.py arm/patch/fv_pfx_data.h")

    def test_no_word_points_into_arm_local_ram(self):
        import armbuild
        for name, body in re.findall(r"static const uint8_t (\w+)\[[^=]*= \{(.*?)\n\};", fvpfx.header(), re.S):
            vals = [int(v) for v in re.findall(r"\d+", re.sub(r"/\*.*?\*/", "", body, flags=re.S))]
            self.assertNotIn(0xFF, vals, name)
            data = struct.pack("<%dB" % len(vals), *vals)
            self.assertEqual(armbuild.local_ram_words(data + bytes(-len(data) % 4)), [], name)


PROBE = r"""
#include <stdio.h>
#include <string.h>
#include "fv_flag_data.h"
#include "fv_pfx.h"
int main(void)
{
    char line[64];
    while (fgets(line, sizeof line, stdin)) {
        size_t n = strlen(line);
        if (n && line[n - 1] == '\n') line[--n] = 0;
        char f[16];
        memset(f, 0, sizeof f);
        memcpy(f, line, n < 16 ? n : 16);
        int c = fv_pfx_country(f, sizeof f);
        if (c) printf("%c%c\n", fv_cc_iso[c - 1][0], fv_cc_iso[c - 1][1]); else printf("-\n");
    }
    return 0;
}
"""


class C(unittest.TestCase):
    """The C that runs on the radio, against the reference."""

    def corpus(self):
        out = list(EDGES)
        a = fvpfx.ALPHA
        for x in a:
            out += [x + "1ABC", x + "/N0CALL", "N0CALL/" + x]
            for y in a:
                out += [x + y + "1AB", x + y + "A1B", x + y + "N1B", x + y]
        return [c for c in out if len(c) <= 16]

    def test_c_matches_python(self):
        tmp = tempfile.mkdtemp()
        try:
            c = os.path.join(tmp, "p.c")
            with open(c, "w") as f:
                f.write(PROBE)
            exe = os.path.join(tmp, "p")
            r = subprocess.run(["gcc", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-I", PATCH,
                                c, "-o", exe], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            calls = self.corpus()
            got = subprocess.run([exe], input="\n".join(calls) + "\n", capture_output=True, text=True).stdout.split()
            self.assertEqual(len(got), len(calls))
            bad = [(k, g, fvpfx.resolve(k)) for k, g in zip(calls, got) if g != (fvpfx.resolve(k) or "-")]
            self.assertEqual(bad[:20], [], "%d of %d differ" % (len(bad), len(calls)))
        finally:
            shutil.rmtree(tmp)

    @unittest.skipUnless(shutil.which("arm-none-eabi-gcc"), "arm-none-eabi-gcc not installed")
    def test_arm_cost(self):
        tmp = tempfile.mkdtemp()
        try:
            c = os.path.join(tmp, "a.c")
            with open(c, "w") as f:
                f.write('#include "fv_flag_data.h"\n#include "fv_pfx.h"\n'
                        'int p(const char *s) { return fv_pfx_country(s, 12); }\n')
            o = os.path.join(tmp, "a.o")
            r = subprocess.run(["arm-none-eabi-gcc", "-mthumb", "-mcpu=arm926ej-s", "-Os", "-mno-unaligned-access",
                                "-ffreestanding", "-ffunction-sections", "-fdata-sections", "-Wall", "-Wextra",
                                "-Wno-unused-function", "-Wno-unused-const-variable", "-I", PATCH, "-c", c, "-o", o],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            u = subprocess.run(["arm-none-eabi-nm", "-u", o], capture_output=True, text=True).stdout.split()
            self.assertEqual([s for s in u if s != "U" and not s.startswith(("__aeabi_", "__gnu_thumb1_"))], [])
            size = subprocess.run(["arm-none-eabi-size", "-A", o], capture_output=True, text=True).stdout
            secs = {ln.split()[0]: int(ln.split()[1]) for ln in size.splitlines()
                    if ln.startswith((".text", ".rodata")) and len(ln.split()) > 1}
            code = sum(v for k, v in secs.items() if k.startswith(".text"))
            data = secs.get(".rodata.fv_pfx2", 0) + secs.get(".rodata.fv_pfx3", 0)
            print("\n  fv_pfx.h on the ARM: code %d bytes, table %d bytes" % (code, data))
            self.assertEqual(data, 36 * 36 + 5 * 4)
            self.assertLess(code, 512)
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
