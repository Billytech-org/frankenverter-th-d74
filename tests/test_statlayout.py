# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""The four places that describe fv_stat must agree, word for word - and it must still fit its region.

Appending dmr_pol / dmr_locked / dmr_try for m50 meant editing the struct in dsp/hook/fv_hook.c, FIELDS in
tools/fkcat.py, FV_STAT_WORDS in arm/patch/fv_cat.c and the word count asserted by dsp/hook/build.sh by hand,
any one of which could have been missed. A short count is worse than a crash: the ARM would answer FK R for
fewer words than the module publishes and every field after the gap would be read from the wrong offset, which
is exactly the class of bug that had pres_frames being read as a counter (m48).

tools/fkcat.py's FIELDS list used to credit build.sh with catching this; a note then said build.sh did no such
thing. The note was wrong - build.sh checks the .fvstat section length in the map, which is how the 97th word
was caught - but it is a TI-toolchain build, so it only runs where the CGT is installed. This test is the part
that runs everywhere.

FV_STAT_CAP is the ceiling, not a style rule: the FVSTAT region in dsp/hook/lnk_hook.cmd is 0x180 bytes and
fv_pub is pinned at 0xC209FF00 directly above it, so a 97th word cannot be placed at all. It fails the link,
not a test - and only on a machine with the CGT. Past 96 words, fv_stat has to move down and FV_STAT_ADDR in
arm/patch/fv_cat.c (and the module-DDR bounds that use the same address) have to move with it.
"""
import os, re, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import fkcat

SIZES = {"uint32_t": 4, "int32_t": 4, "float": 4, "char": 1}


def struct_bytes():
    """Size of struct fv_stat as the module declares it. No padding is possible: every member is 4-byte or a
    char array whose length is a multiple of 4 where it needs to be, which this test also checks."""
    src = open(os.path.join(ROOT, "dsp", "hook", "fv_hook.c")).read()
    body = re.search(r"struct fv_stat \{(.*?)\n\};", src, re.S).group(1)
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    total, members = 0, []
    for decl in (d.strip() for d in body.split(";")):
        if not decl:
            continue
        m = re.match(r"(uint32_t|int32_t|char|float)\s+(.*)$", decl, re.S)
        assert m, "cannot parse member %r" % decl[:60]
        ty, rest = m.group(1), m.group(2)
        for item in (i.strip() for i in rest.split(",")):
            a = re.match(r"(\w+)\s*(?:\[\s*(\d+)\s*\])?$", item)
            assert a, "cannot parse member %r" % item
            n = int(a.group(2)) if a.group(2) else 1
            total += n * SIZES[ty]
            members.append((a.group(1), ty, n))
    return total, members


class StatLayout(unittest.TestCase):
    def test_module_struct_is_a_whole_number_of_words(self):
        total, _ = struct_bytes()
        self.assertEqual(total % 4, 0, "struct fv_stat is %d bytes - not a whole number of words" % total)

    def test_all_four_descriptions_agree(self):
        total, _ = struct_bytes()
        words = total // 4
        cat = open(os.path.join(ROOT, "arm", "patch", "fv_cat.c")).read()
        fv_stat_words = int(re.search(r"#define FV_STAT_WORDS\s+(\d+)", cat).group(1))
        build = open(os.path.join(ROOT, "dsp", "hook", "build.sh")).read()
        build_words = int(re.search(r'\[ "\$\(\(n / 4\)\)" = "(\d+)" \]', build).group(1))
        self.assertEqual(
            (words, fkcat.NWORDS, fv_stat_words, build_words), (words, words, words, words),
            "fv_stat word count differs between dsp/hook/fv_hook.c (%d), tools/fkcat.py FIELDS (%d), "
            "arm/patch/fv_cat.c FV_STAT_WORDS (%d) and dsp/hook/build.sh (%d). Appending a field means "
            "editing all four." % (words, fkcat.NWORDS, fv_stat_words, build_words))

    def test_every_word_index_in_the_arm_patch_points_at_its_own_field(self):
        """arm/patch/fv_cat.c reads fv_stat by WORD INDEX, because the ARM has no copy of the C struct. Each
        index is written FV_<field>_W, so the field it means is in its own name and can be checked.

        This is the gap the rest of this file left open. FV_DBG_ADDR_W and FV_DBG_CAP_W were hand-maintained
        and checked by nothing: inserting a field anywhere before word 91 would have left them pointing at a
        neighbour, and the ARM would have answered a plausible wrong address for fv_dbg. The contact log
        (arm/patch/fv_log.c) reads nine more fields the same way, which made the gap worth closing rather than
        widening. A field APPENDED to fv_stat is safe; one inserted is what this catches."""
        import glob
        cat = ""
        for f in sorted(glob.glob(os.path.join(ROOT, "arm", "patch", "*.c"))
                        + glob.glob(os.path.join(ROOT, "arm", "patch", "*.h"))):
            cat += open(f).read()
        at = {nm: first for nm, first, _, _ in fkcat.LAYOUT}
        found = re.findall(r"#define\s+FV_([A-Z0-9_]+)_W\s+(\d+)", cat)
        self.assertTrue(found, "no FV_<field>_W constants found in arm/patch")
        wrong = []
        for name, idx in found:
            field = name.lower()
            if field not in at:
                wrong.append("FV_%s_W names no field in tools/fkcat.py FIELDS" % name)
            elif at[field] != int(idx):
                wrong.append("FV_%s_W is %s, but %s is word %d" % (name, idx, field, at[field]))
        self.assertEqual(wrong, [], "arm/patch word indices disagree with fv_stat: " + "; ".join(wrong))

    def test_the_arm_patch_reads_no_field_by_a_bare_number(self):
        """A reader that passes a literal to fv_stat_word() is the same bug with nowhere to check it."""
        for f in ("fv_cat.c", "fv_log.c"):
            path = os.path.join(ROOT, "arm", "patch", f)
            if not os.path.exists(path):
                continue
            src = open(path).read()
            bare = re.findall(r"(?:fv_)?stat_word\(\s*(\d+)\s*\)", src)
            self.assertEqual(bare, [], "%s calls stat_word with the literal(s) %s - use an FV_<field>_W name"
                             % (f, ", ".join(bare)))

    def test_fv_stat_still_fits_its_linker_region(self):
        """The FVSTAT region's own length, read from the linker command file, is the real limit."""
        lnk = open(os.path.join(ROOT, "dsp", "hook", "lnk_hook.cmd")).read()
        m = re.search(r"FVSTAT\s*:\s*origin\s*=\s*(0x[0-9A-Fa-f]+)\s*,\s*length\s*=\s*(0x[0-9A-Fa-f]+)", lnk)
        self.assertIsNotNone(m, "cannot find the FVSTAT region in dsp/hook/lnk_hook.cmd")
        origin, cap_words = int(m.group(1), 16), int(m.group(2), 16) // 4
        total, _ = struct_bytes()
        self.assertLessEqual(
            total // 4, cap_words,
            "fv_stat is %d words; FVSTAT in dsp/hook/lnk_hook.cmd holds %d. The TI link fails with "
            "\"placement with alignment fails for section .fvstat\" - the region cannot grow upward because "
            "fv_pub is pinned directly above it. Move fv_stat down and FV_STAT_ADDR with it."
            % (total // 4, cap_words))
        cat = open(os.path.join(ROOT, "arm", "patch", "fv_cat.c")).read()
        addr = int(re.search(r"#define FV_STAT_ADDR\s+(0x[0-9A-Fa-f]+)u", cat).group(1), 16)
        self.assertEqual(
            addr, origin,
            "FV_STAT_ADDR in arm/patch/fv_cat.c is 0x%08X but the FVSTAT region starts at 0x%08X. The ARM "
            "would read the module's data instead of fv_stat." % (addr, origin))

    # A literal name-and-order comparison was tried and dropped: fkcat legitimately spells C arrays
    # differently from the struct. blocks[2] becomes "blocks_a blocks_b" because two counters share one array,
    # and hdr[41] + pad[3] becomes "hdr:11" because the pad is folded into the field it pads. Encoding those
    # two exceptions would make the test fragile in the direction that matters least; the word counts above are
    # what actually breaks FK R, and the struct's own convention ("appended, so no word index above moves")
    # keeps the order safe without a test.


if __name__ == "__main__":
    unittest.main()
