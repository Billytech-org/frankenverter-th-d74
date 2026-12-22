#!/usr/bin/env python3
"""The AMBE+2 opt-out: src/fv_voc_own.c must compile with the AMBE+2 headers PHYSICALLY ABSENT.

The project publishes franken/vox_ambe2.h, vox_ambe2_enc.h and vox_ambe2_tab.h with US 8,359,197 (in force until
2028-05-20) named in each (owner decision 2026-12-21, docs/PUBLIC.md). Anyone who prefers not to build them can
delete them or set FV_NO_AMBE2=1, and the rest of the project must still build and say plainly that AMBE+2 is absent.

Setting -DFV_NO_AMBE2=1 with the headers still on disk proves nothing: the compiler would happily resolve an
include we forgot to guard. So every test here copies the tree to a temporary directory, DELETES the three
headers, and compiles against that - which is the actual condition a public checkout is in.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _w(path, text):
    with open(path, "w") as fh:
        fh.write(text)
PRIVATE = ("vox_ambe2.h", "vox_ambe2_enc.h", "vox_ambe2_tab.h")


def public_tree(dst):
    """A copy of the tree as a public checkout would have it: no AMBE+2 coder."""
    for d in ("src", "franken"):
        shutil.copytree(os.path.join(ROOT, d), os.path.join(dst, d))
    removed = []
    for h in PRIVATE:
        p = os.path.join(dst, "franken", h)
        if os.path.exists(p):
            os.remove(p)
            removed.append(h)
    return removed


def cc(tree, src, out, *flags):
    return subprocess.run(
        ["gcc", "-std=c11", "-I", os.path.join(tree, "src"), "-I", os.path.join(tree, "franken"),
         *flags, "-c", os.path.join(tree, src), "-o", out],
        capture_output=True, text=True)


class PublicBuild(unittest.TestCase):
    def test_the_three_headers_exist_here_and_name_the_patent(self):
        """Guard the premise: if they were renamed, every other test would pass vacuously. Since the owner's
        2026-12-21 decision the coder is published with the patent named, so the headers carry a PATENT NOTICE
        instead of a PRIVATE marking."""
        for h in PRIVATE:
            p = os.path.join(ROOT, "franken", h)
            self.assertTrue(os.path.exists(p), "%s is gone - update docs/PUBLIC.md and this test together" % h)
        for h in PRIVATE:
            with open(os.path.join(ROOT, "franken", h)) as fh:
                text = fh.read(1200)
            self.assertIn("PATENT NOTICE", text, "%s lost its patent notice" % h)
            self.assertIn("8,359,197", text, "%s lost the patent number" % h)
            self.assertIn("2028-05-20", text, "%s lost the expiry date" % h)
            self.assertNotIn("PRIVATE", text, "%s still says PRIVATE: it is published" % h)

    def test_compiles_with_the_ambe2_headers_deleted(self):
        with tempfile.TemporaryDirectory() as t:
            removed = public_tree(t)
            if any(os.path.exists(os.path.join(ROOT, "franken", h)) for h in PRIVATE):
                self.assertEqual(sorted(removed), sorted(PRIVATE))
            r = cc(t, "src/fv_voc_own.c", os.path.join(t, "o.o"), "-DFV_NO_AMBE2=1")
            self.assertEqual(r.returncode, 0,
                             "public build failed:\n%s" % r.stderr[-3000:])
            self.assertTrue(os.path.exists(os.path.join(t, "o.o")))

    def test_without_the_guard_it_fails_so_the_guard_is_not_vacuous(self):
        """If this passed, FV_NO_AMBE2 would not be doing anything and the test above would prove nothing."""
        with tempfile.TemporaryDirectory() as t:
            public_tree(t)
            r = cc(t, "src/fv_voc_own.c", os.path.join(t, "o.o"))
            self.assertNotEqual(r.returncode, 0, "compiled without the headers AND without the guard")
            self.assertIn("vox_ambe2", r.stderr)

    def test_guarded_mask_offers_imbe_and_codec2_and_not_ambe2(self):
        """The mask is the public contract: a caller must learn AMBE+2 is absent, not get silence from it."""
        with tempfile.TemporaryDirectory() as t:
            public_tree(t)
            main = os.path.join(t, "m.c")
            _w(main,
                '#include "fv_voc.h"\n#include <stdio.h>\n'
                "int main(void){struct dv_vocoder*v=fv_voc_own();int m=v->codecs();"
                'printf("%d %d %d %d\\n", !!(m>>DV_VC_AMBE2_72&1), !!(m>>DV_VC_AMBE2_49&1),'
                "!!(m>>DV_VC_IMBE_144&1), !!(m>>DV_VC_C2_3200&1));return 0;}\n")
            exe = os.path.join(t, "m")
            r = subprocess.run(
                ["gcc", "-std=c11", "-DFV_NO_AMBE2=1", "-I", os.path.join(t, "src"),
                 "-I", os.path.join(t, "franken"), main, os.path.join(t, "src/fv_voc_own.c"),
                 "-o", exe, "-lm"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr[-3000:])
            out = subprocess.run([exe], capture_output=True, text=True).stdout.split()
            self.assertEqual(out, ["0", "0", "1", "1"],
                             "guarded mask should be IMBE + Codec 2 only, got %r" % (out,))

    def test_guarded_decode_and_encode_refuse_ambe2_rather_than_emitting_noise(self):
        with tempfile.TemporaryDirectory() as t:
            public_tree(t)
            main = os.path.join(t, "m.c")
            _w(main,
                '#include "fv_voc.h"\n#include <stdio.h>\n#include <string.h>\n'
                "int main(void){struct dv_vocoder*v=fv_voc_own();unsigned char b[144];short p[160];"
                "memset(b,0,sizeof b);memset(p,0,sizeof p);"
                "int d=v->decode(v->state,DV_VC_AMBE2_72,b,72,p,160);"
                "int e=v->encode(v->state,DV_VC_AMBE2_49,p,160,b,49);"
                'printf("%d %d\\n",d,e);return 0;}\n')
            exe = os.path.join(t, "m")
            r = subprocess.run(
                ["gcc", "-std=c11", "-DFV_NO_AMBE2=1", "-I", os.path.join(t, "src"),
                 "-I", os.path.join(t, "franken"), main, os.path.join(t, "src/fv_voc_own.c"),
                 "-o", exe, "-lm"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr[-3000:])
            out = subprocess.run([exe], capture_output=True, text=True).stdout.split()
            self.assertEqual(out, ["0", "0"], "AMBE+2 should return 0 samples / 0 bits, got %r" % (out,))


if __name__ == "__main__":
    unittest.main()
