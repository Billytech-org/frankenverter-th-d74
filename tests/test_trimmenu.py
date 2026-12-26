#!/usr/bin/env python3
"""The two writers of settings v1 bytes +12..+13, held against each other byte for byte.

`tools/frankcfg.py` writes the block into a `.d74` file on a laptop; menu item 655 (`arm/patch/fv_menu.c` +
`arm/patch/fv_trim.h`) writes the same two bytes on the radio, through the stock settings-store API. They must agree,
or a block edited on the radio and then edited on the laptop would change meaning on the way. `build/trim_test --dump`
prints what the ARM-side writer produces; everything below compares it with `frankcfg.build()`.

There is exactly ONE intended difference, and it is pinned here rather than left to be discovered: frankcfg writes
0xFFFF for a trim of 0, so that a no-trim block stays byte-for-byte what it wrote before the field existed, while
the menu can also write a literal 0x0000 for "the user set it to zero". Both apply no trim; only the menu can tell
them apart on the screen. See arm/patch/fv_trim.h and docs/TRIM.md section 4.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import json
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import frankcfg  # noqa: E402

TRIM_TEST = os.path.join(HERE, "..", "build", "trim_test")
MENU_C = os.path.join(HERE, "..", "arm", "patch", "fv_menu.c")
TRIM_H = os.path.join(HERE, "..", "arm", "patch", "fv_trim.h")
PICK_H = os.path.join(HERE, "..", "src", "fv_pick.h")
HOOKS = os.path.join(HERE, "..", "arm", "patch", "hooks.json")
B_MENU = os.path.join(HERE, "emu", "b_menu.py")


def read(path):
    with open(path) as f:
        return f.read()


def flag_view(src, flag="FV_SKYCMD", on=False):
    """src as the compiler sees it with `flag` defined (on) or not: only #ifdef/#ifndef/#else/#endif blocks on that
    one macro are resolved, everything else is kept. fv_menu.c holds the Sky Command tables (items 657-659) in
    FV_SKYCMD branches next to the release ones, and these checks are about the release build."""
    out, stack = [], []                       # stack: (is_ours, keep_this_branch); None = someone else's #if
    for line in src.splitlines(keepends=True):
        t = line.strip()
        m = re.match(r"#\s*(ifdef|ifndef)\s+(\w+)", t)
        if m:
            if m.group(2) == flag:
                stack.append((True, on if m.group(1) == "ifdef" else not on))
                continue
            stack.append((False, True))
        elif re.match(r"#\s*if\b", t):
            stack.append((False, True))
        elif re.match(r"#\s*else\b", t) and stack and stack[-1][0]:
            stack[-1] = (True, not stack[-1][1])
            continue
        elif re.match(r"#\s*endif\b", t) and stack:
            if stack.pop()[0]:
                continue
        if all(keep for _, keep in stack):
            out.append(line)
    return "".join(out)


def arm_blocks():
    """{(hz, set): 16 bytes} as arm/patch/fv_trim.h writes them, via build/trim_test --dump."""
    out = subprocess.run([TRIM_TEST, "--dump"], capture_output=True, text=True, check=True).stdout
    blocks = {}
    for line in out.splitlines():
        hz, st, hexb = line.split()
        blocks[(int(hz), int(st))] = bytes.fromhex(hexb)
    return blocks


@unittest.skipUnless(os.path.exists(TRIM_TEST), "build/trim_test not built (make test builds it)")
class ArmAgainstFrankcfg(unittest.TestCase):
    """The same v1 block from both writers: id 3112345, slot 1, adj 0, rx and tx on, rx_invert unset."""

    @classmethod
    def setUpClass(cls):
        cls.arm = arm_blocks()

    def host_block(self, hz):
        # trim_test's v1_make: "FV", version 1, flags 0xFF, slot 1, rx_invert 0xFF (unset), adj 0, id 3112345
        return frankcfg.build(True, True, 1, 0, 3112345, 0, hz)

    def test_every_nonzero_value_is_byte_identical(self):
        for (hz, st), blk in self.arm.items():
            if not st or hz == 0:
                continue
            self.assertEqual(blk, self.host_block(hz), f"trim {hz}: the two writers disagree")

    def test_the_unset_encoding_matches_frankcfg_zero(self):
        """frankcfg's "no trim" and the menu's cleared field are the same sixteen bytes."""
        self.assertEqual(self.arm[(0, 0)], self.host_block(0))
        self.assertEqual(self.arm[(0, 0)][12:14], b"\xff\xff")

    def test_minus_one_is_the_unset_encoding_in_both(self):
        """The documented quirk: -1 Hz cannot be stored by either writer; both land on 0xFFFF."""
        self.assertEqual(self.arm[(-1, 1)], self.host_block(-1))
        self.assertEqual(self.arm[(-1, 1)][12:14], b"\xff\xff")

    def test_explicit_zero_is_the_one_state_frankcfg_cannot_write(self):
        explicit = self.arm[(0, 1)]
        unset = self.arm[(0, 0)]
        self.assertEqual(explicit[12:14], b"\x00\x00")
        self.assertNotEqual(explicit, unset)
        # it differs in the two trim bytes and the checksum, and nowhere else
        self.assertEqual(explicit[:12], unset[:12])
        self.assertEqual(explicit[14], unset[14])
        self.assertNotEqual(explicit[15], unset[15])
        # and both are valid blocks that apply no trim, read by the tool that did not write them
        for blk in (explicit, unset):
            v = frankcfg.parse(blk)
            self.assertTrue(v["check_ok"])
            self.assertEqual(v["tx_trim"], 0)
            self.assertEqual((v["version"], v["id"], v["slot"]), (1, 3112345, 1))

    def test_every_block_is_sealed_and_keeps_the_version(self):
        for (hz, st), blk in self.arm.items():
            self.assertEqual(sum(blk) & 0xFF, 0, f"trim {hz}/{st}: checksum")
            self.assertEqual(blk[2], 1, f"trim {hz}/{st}: a version of 2 turns transmit off in older modules")
            self.assertEqual(blk[14], 0xFF, f"trim {hz}/{st}: byte +14 stays reserved")
            self.assertEqual(blk[:2], b"FV")

    def test_the_arm_bytes_round_trip_through_frankcfg_parse(self):
        for (hz, st), blk in self.arm.items():
            want = 0 if (not st or hz == -1) else hz
            self.assertEqual(frankcfg.parse(blk)["tx_trim"], want, f"trim {hz}/{st}")

    def test_the_range_the_two_agree_on(self):
        """The editor refuses what frankcfg's argument parser refuses: the same +-FVP_TRIM_MAX."""
        src = read(TRIM_H) + read(PICK_H)
        m = re.search(r"#define\s+FVP_TRIM_MAX\s+(\d+)", src)
        self.assertEqual(int(m.group(1)), frankcfg.TRIM_MAX)
        m = re.search(r"#define\s+FVP_TRIM_UNSET\s+\((-?\d+)\)", src)
        self.assertEqual(int(m.group(1)), frankcfg.TRIM_UNSET)
        # "-1500" is five characters, so the field has to be five wide
        m = re.search(r"#define\s+FV_TRIM_FIELD\s+(\d+)", src)
        self.assertEqual(int(m.group(1)), len(str(-frankcfg.TRIM_MAX)))


SKY_HOOKS = os.path.join(HERE, "..", "arm", "skycmd", "hooks.json")


class SkyMenuTables(unittest.TestCase):
    """The FV_SKYCMD build of fv_menu.c: items 657-659 inserted after 656 (design notes). The same ripple
    as 656 - NITEMS, the pages, all three editor maps and the walker's bound/wrap, which arm/skycmd/hooks.json
    overrides by name (tools/armbuild.py). b_skymenu covers the screens; this covers the arithmetic."""

    def setUp(self):
        self.src = flag_view(read(MENU_C), on=True)
        self.hooks = {h["name"]: h for h in json.loads(read(HOOKS))["hooks"]}
        self.hooks.update({h["name"]: h for h in json.loads(read(SKY_HOOKS))["hooks"]})

    def n(self, name):
        return int(re.search(r"#define\s+%s\s+(\d+)" % name, self.src).group(1))

    def table(self, name):
        m = re.search(r"%s\[(\w+)\] = \{(.*?)\};" % name, self.src, re.S)
        size = m.group(1)
        return (int(size) if size.isdigit() else self.n(size)), m.group(2)

    def test_bound_and_wrap_follow_the_sky_item_count(self):
        item0, nitems = self.n("ITEM0"), self.n("NITEMS")
        self.assertEqual(nitems, 19)
        for site in ("items_bound1", "items_bound2"):
            self.assertEqual(bytes.fromhex(self.hooks[site]["new"])[0], item0 + nitems, site)
        self.assertEqual(bytes.fromhex(self.hooks["items_wrap"]["new"])[0], item0 + nitems - 1)

    def test_pages_cover_every_item_and_657_to_659_follow_656(self):
        _, pages = self.table("fv_pages_extra")
        sky_n = self.n("SKY_N")
        runs = [(int(f), eval(n.replace("SKY_N", str(sky_n))))
                for f, n in re.findall(r"\{\s*ITEM0 \+ (\d+),\s*FV_NAME\(\d+\),\s*([\d +SKY_N]+?),", pages)]
        self.assertEqual(runs[0], (0, 10), "page 65 holds 650-659")
        nxt = 0
        for first, n in runs:
            self.assertEqual(first, nxt)
            nxt += n
        self.assertEqual(nxt, self.n("NITEMS"))
        size, items = self.table("fv_items_extra")
        items = re.findall(r"IT\((\d+),\s*(\d+),\s*(KW_FMT_\w+)\)", items)
        self.assertEqual(len(items), size)
        self.assertEqual(items[7:10], [("21", "0", "KW_FMT_LIST"), ("22", "3", "KW_FMT_TEXT"), ("23", "3", "KW_FMT_TEXT")])

    def test_every_editor_map_matches_its_items_and_descriptors(self):
        _, items = self.table("fv_items_extra")
        kinds = [int(k) for _, k, _ in re.findall(r"IT\((\d+),\s*(\d+),\s*(KW_FMT_\w+)\)", items)]
        for table, kind, idname, desc in (("fv_listmap_extra", 0, "LIST_ID0", "fv_listdesc_extra"),
                                          ("fv_txtmap_extra", 3, "TXT_ID0", "fv_txtdesc_extra"),
                                          ("fv_nummap_extra", 2, "NUM_ID0", None)):
            size, body = self.table(table)
            entries = [(int(i), int(d)) for i, d in re.findall(r"\{\s*ITEM0 \+ (\d+),\s*%s \+ (\d+)," % idname, body)]
            self.assertEqual(size, len(entries) + 1, table + ": entries + the end marker")
            self.assertEqual(sorted(i for i, _ in entries), [i for i, k in enumerate(kinds) if k == kind], table)
            self.assertEqual(len({d for _, d in entries}), len(entries), table + ": one descriptor per item")
            if desc:
                self.assertEqual(self.table(desc)[0], len(entries), desc)
        _, body = self.table("fv_listmap_extra")
        self.assertIn("ITEM0 + 7, LIST_ID0 + 2", body, "657 -> the Sky list descriptor")


class MenuTables(unittest.TestCase):
    """Item 655 in arm/patch/fv_menu.c: the counts the stock tables are patched to must match the items added.

    These are plain source checks. What they are for is rule 2 of CLAUDE.md: the Frank item count lives in fv_menu.c
    as NITEMS and in hooks.json twice more, as the `cmp` bound and the wrap constant of the stock item walker, and
    nothing before this test compared them. Adding item 655 changed all three."""

    def setUp(self):
        self.src = flag_view(read(MENU_C))              # the release build (no FV_SKYCMD)
        self.hooks = {h["name"]: h for h in json.loads(read(HOOKS))["hooks"]}

    def n(self, name):
        return int(re.search(r"#define\s+%s\s+(\d+)" % name, self.src).group(1))

    def test_item_count_matches_the_bounds_patched_into_the_stock_walker(self):
        item0, nitems = self.n("ITEM0"), self.n("NITEMS")
        for site in ("items_bound1", "items_bound2"):
            # a Thumb `cmp rN, #imm8`: the immediate is the first byte of the halfword
            self.assertEqual(bytes.fromhex(self.hooks[site]["new"])[0], item0 + nitems, site)
            self.assertEqual(bytes.fromhex(self.hooks[site]["stock"])[0], item0, site + " (stock)")
        # the wrap is a `movs rN, #imm8` holding the LAST index, one below the bound
        self.assertEqual(bytes.fromhex(self.hooks["items_wrap"]["new"])[0], item0 + nitems - 1)
        self.assertEqual(bytes.fromhex(self.hooks["items_wrap"]["stock"])[0], item0 - 1)

    def test_the_pages_cover_every_item_exactly_once(self):
        pages = re.search(r"fv_pages_extra\[5\] = \{(.*?)\};", self.src, re.S).group(1)
        runs = [(int(f), int(n)) for f, n in re.findall(r"\{\s*ITEM0 \+ (\d+),\s*FV_NAME\(\d+\),\s*(\d+),", pages)]
        self.assertEqual(len(runs), 5)
        at = 0
        for first, n in runs:
            self.assertEqual(first, at, "the group-6 pages must be a contiguous run of items")
            at += n
        self.assertEqual(at, self.n("NITEMS"), "the pages and NITEMS disagree")

    def test_655_is_the_sixth_item_of_page_65_and_a_text_item(self):
        pages = re.search(r"fv_pages_extra\[5\] = \{(.*?)\};", self.src, re.S).group(1)
        first, n = re.findall(r"\{\s*ITEM0 \+ (\d+),\s*FV_NAME\(\d+\),\s*(\d+),", pages)[0]
        self.assertEqual((int(first), int(n)), (0, 7), "page 65 holds 650-656")
        items = re.findall(r"IT\((\d+),\s*(\d+),\s*(KW_FMT_\w+)\)",
                           re.search(r"fv_items_extra\[NITEMS\] = \{(.*?)\};", self.src, re.S).group(1))
        self.assertEqual(len(items), self.n("NITEMS"))
        self.assertEqual(items[5], ("10", "3", "KW_FMT_TEXT"), "item index 5 is 655, a kind-3 text item")

    def test_656_is_the_seventh_item_of_page_65_and_an_off_on_list(self):
        """QSO Log, added 2026-12-15. It is the second thing to be inserted into the middle of this table
        rather than appended, and inserting is what moves every index above it - the pages, both editor maps
        and the two hooks.json constants. The checks above cover the arithmetic; this one covers the item."""
        items = re.findall(r"IT\((\d+),\s*(\d+),\s*(KW_FMT_\w+)\)",
                           re.search(r"fv_items_extra\[NITEMS\] = \{(.*?)\};", self.src, re.S).group(1))
        self.assertEqual(items[6], ("11", "0", "KW_FMT_LIST"), "item index 6 is 656, a kind-0 list item")
        listmap = re.search(r"fv_listmap_extra\[(\d+)\] = \{(.*?)\};", self.src, re.S)
        entries = re.findall(r"\{\s*ITEM0 \+ (\d+),\s*LIST_ID0 \+ (\d+),", listmap.group(2))
        self.assertEqual(entries, [("4", "0"), ("6", "1")], "654 -> list 0, 656 -> list 1")
        descs = re.search(r"fv_listdesc_extra\[(\d+)\]", self.src).group(1)
        self.assertEqual(int(descs), len(entries), "every list descriptor needs a map entry and vice versa")
        self.assertEqual(int(listmap.group(1)), len(entries) + 1, "the list map needs its end marker")
        # both list items are Off/On on the stock option ids, and both are stored in the v1 flags byte
        self.assertEqual(len(re.findall(r"KW_OPTS_OFFON", self.src)), 1 + len(entries),
                         "each list descriptor names the stock Off/On option ids")
        self.assertIn("m_v1[3] & ~4u", self.src, "656 must write v1 flags bit 2")
        self.assertIn("(m_v1[3] >> 2) & 1", self.src, "656 must read v1 flags bit 2")

    def test_the_log_bit_is_the_same_bit_in_the_shared_header(self):
        """The menu writes the bit, src/fv_pick.h names it, and arm/patch/fv_log.c reads it back out of
        fv_stat. Three places, one bit."""
        pick = read(PICK_H)
        m = re.search(r"#define\s+FVP_V1_LOG_BIT\s+(\d+)", pick)
        self.assertIsNotNone(m, "FVP_V1_LOG_BIT is not defined in src/fv_pick.h")
        self.assertEqual(int(m.group(1)), 2)
        self.assertIn("(b[3] >> 2) & 1", pick, "fvp_v1_log must read the same bit the menu writes")
        log = read(os.path.join(HERE, "..", "arm", "patch", "fv_log.c"))
        self.assertIn("FVP_V1_LOG_BIT", log, "fv_log.c must use the named bit, not a literal")

    def test_655_is_mapped_to_the_appended_text_descriptor(self):
        txtmap = re.search(r"fv_txtmap_extra\[(\d+)\] = \{(.*?)\};", self.src, re.S)
        entries = re.findall(r"\{\s*ITEM0 \+ (\d+),\s*TXT_ID0 \+ (\d+),", txtmap.group(2))
        self.assertIn(("5", "8"), entries, "item index 5 (655) -> text descriptor TXT_ID0 + 8")
        descs = re.search(r"fv_txtdesc_extra\[(\d+)\]", self.src).group(1)
        self.assertEqual(int(descs), 9, "nine Frank text descriptors, ids TXT_ID0 + 0..8")
        self.assertEqual(len(entries), int(descs), "every text descriptor needs a map entry")
        # every mapped item index is a real item, and no index is mapped twice
        idx = [int(i) for i, _ in entries]
        self.assertEqual(len(set(idx)), len(idx))
        self.assertTrue(all(0 <= i < self.n("NITEMS") for i in idx))

    def test_the_emulator_row_types_on_the_same_charset_the_firmware_installs(self):
        """tests/emu/b_menu.py presses keys by its own copy of each charset. A copy that drifts from fv_menu.c's
        would type the wrong characters and blame the firmware for it (that is how ROWS_TG earned its comment)."""
        rows = re.search(r'fv_rows_signed = \{ \{ (.*?) \},', self.src).group(1)
        c_rows = [x.strip().strip('"') for x in rows.split(",")]
        emu = read(B_MENU)
        py_rows = [x.strip().strip('"') for x in
                   re.search(r"ROWS_SIGNED = \[(.*?)\]", emu).group(1).split(",")]
        self.assertEqual(len(c_rows), 11, "ten digit keys and the extra key")
        self.assertEqual(c_rows, py_rows, "b_menu.py's ROWS_SIGNED and fv_menu.c's fv_rows_signed disagree")
        self.assertEqual(c_rows[0], "0-", "the minus sign is key 0's second press")
        self.assertEqual(c_rows[10], "-", "and the extra key [*MHz], where the call-sign charset keeps its own")
        self.assertEqual(int(re.search(r"FV_TRIM_FIELD = (\d+)", emu).group(1)),
                         int(re.search(r"#define\s+FV_TRIM_FIELD\s+(\d+)", read(TRIM_H)).group(1)))

    def test_the_item_names_cover_every_page_and_item(self):
        names = re.findall(r'"([^"]*)"', re.search(r"fv_names\[\d+\]\[20\] = \{(.*?)\};", self.src, re.S).group(1))
        self.assertEqual(len(names), 5 + self.n("NITEMS"), "five page names, then one per item")
        self.assertEqual(int(re.search(r"fv_names\[(\d+)\]\[20\]", self.src).group(1)), len(names))
        self.assertEqual(int(re.search(r"k < (\d+)\)", self.src).group(1)), len(names), "the name hook's bound")
        self.assertEqual(names[5 + 5], "TX Freq Trim", "655's name follows 654's")
        for nm in names:
            self.assertLess(len(nm), 20, f"{nm!r} does not fit the 20-byte name copy")


if __name__ == "__main__":
    unittest.main()
