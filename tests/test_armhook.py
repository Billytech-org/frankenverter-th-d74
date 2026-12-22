# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import armfw  # noqa: E402
import armhook  # noqa: E402

BASE = armfw.DDR_BASE


def seg_with_bl(site, target):
    seg = bytearray(b"\xff" * armfw.FW_LEN)
    off = site - BASE
    seg[off:off + 4] = armhook.bl_encode(site, target)
    return seg


class Encode(unittest.TestCase):
    def test_known_pairs(self):
        self.assertEqual(armhook.bl_encode(0xC0000000, 0xC0000004), bytes.fromhex("00F000F8"))
        self.assertEqual(armhook.bl_encode(0xC0000100, 0xC0000000), bytes.fromhex("FFF77EFF"))

    def test_gas_vectors(self):
        # checked with arm-none-eabi-as -mthumb -march=armv5te (fixed address via ld -Ttext, or "bl .+4+N")
        self.assertEqual(armhook.bl_encode(0xC016E002, 0xC0002000), bytes.fromhex("93F6FDFF"))
        self.assertEqual(armhook.bl_encode(0xC0800000, 0xC0800000 + 4 + 0x3FFFFE), bytes.fromhex("FFF3FFFF"))
        self.assertEqual(armhook.bl_encode(0xC0800000, 0xC0800000 + 4 - 0x400000), bytes.fromhex("00F400F8"))

    def test_round_trip(self):
        for site, target in [(0xC0001000, 0xC0002000), (0xC0002000, 0xC0001000), (0xC0010002, 0xC016E000),
                             (0xC0000100, 0xC0000100 + 4), (0xC0100000, 0xC0100004 - 0x400000),
                             (0xC0000000, 0xC0000004 + 0x3FFFFE)]:
            b = armhook.bl_encode(site, target)
            self.assertEqual(len(b), 4)
            self.assertEqual(armhook.bl_decode(site, b), target)

    def test_limits(self):
        site = 0xC0800000
        armhook.bl_encode(site, site + 4 + 0x3FFFFE)
        armhook.bl_encode(site, site + 4 - 0x400000)
        with self.assertRaises(SystemExit):
            armhook.bl_encode(site, site + 4 + 0x400000)
        with self.assertRaises(SystemExit):
            armhook.bl_encode(site, site + 4 - 0x400002)

    def test_odd_refused(self):
        with self.assertRaises(SystemExit):
            armhook.bl_encode(0xC0000000, 0xC0000005)
        with self.assertRaises(SystemExit):
            armhook.bl_encode(0xC0000001, 0xC0000004)

    def test_decode_non_bl(self):
        self.assertIsNone(armhook.bl_decode(0xC0000000, b"\x00\x00\x00\x00"))
        self.assertIsNone(armhook.bl_decode(0xC0000000, b"\xff\xff\xff\xff"))
        self.assertIsNone(armhook.bl_decode(0xC0000000, bytes.fromhex("00F000E8")))   # BLX is not BL


class Hooks(unittest.TestCase):
    SITE = 0xC0001000
    TARGET = 0xC0002000
    SYMS = {"fv_picker": (0xC016E101, "FUNC"), "__patch_start": (0xC016E000, "NOTYPE"),
            "__patch_end": (0xC016F000, "NOTYPE")}

    def syms(self, **kw):
        d = dict(self.SYMS)
        d.update(kw)
        return d

    def hooks(self, **kw):
        h = {"name": "picker", "type": "bl", "site": "0xC0001000", "call": "fv_picker"}
        h.update(kw)
        return [h]

    def test_origsyms(self):
        seg = seg_with_bl(self.SITE, self.TARGET)
        asm = armhook.origsyms(self.hooks(), seg)
        for line in (".syntax unified", ".thumb", ".global orig_picker", ".thumb_set orig_picker, 0xC0002000"):
            self.assertIn(line, asm.splitlines())
        self.assertNotIn("orig_", armhook.origsyms([], seg))

    def test_sites(self):
        seg = seg_with_bl(self.SITE, self.TARGET)
        out = armhook.sites(self.hooks(), seg, self.SYMS)
        self.assertEqual(len(out), 1)
        self.assertEqual(int(out[0]["addr"], 0), self.SITE)
        self.assertEqual(out[0]["stock"], armhook.bl_encode(self.SITE, self.TARGET).hex())
        self.assertEqual(armhook.bl_decode(self.SITE, bytes.fromhex(out[0]["new"])), 0xC016E100)

    def test_site_not_bl(self):
        seg = bytearray(b"\xff" * armfw.FW_LEN)
        with self.assertRaises(SystemExit):
            armhook.origsyms(self.hooks(), seg)
        with self.assertRaises(SystemExit):
            armhook.sites(self.hooks(), seg, self.SYMS)

    def test_symbol_problems(self):
        seg = seg_with_bl(self.SITE, self.TARGET)
        with self.assertRaises(SystemExit):
            armhook.sites(self.hooks(), seg, {k: v for k, v in self.SYMS.items() if k != "fv_picker"})
        for bad in ((0xC016E100, "FUNC"),                         # ARM state (bit 0 clear)
                    (0xC016E101, "OBJECT"),                       # not a function
                    (0xC056E101, "FUNC"),                         # out of BL range
                    (0xC0002001, "FUNC"),                         # outside the blob (stock code)
                    (0xC016F001, "FUNC")):                        # at __patch_end
            with self.assertRaises(SystemExit, msg=str(bad)):
                armhook.sites(self.hooks(), seg, self.syms(fv_picker=bad))

    def test_bad_hooks(self):
        seg = seg_with_bl(self.SITE, self.TARGET)
        for bad in (self.hooks(type="b"), self.hooks(name="a b"), self.hooks(site="0xC0001001"),
                    self.hooks(site="0x1000"), self.hooks() + self.hooks()):
            with self.assertRaises(SystemExit):
                armhook.origsyms(bad, seg)


def put(seg, addr, b):
    off = armfw.ddr_to_seg(addr, len(b))
    seg[off:off + len(b)] = b


class Types(unittest.TestCase):
    SYMS = {"fv_show": (0xC016E201, "FUNC"), "fv_tab": (0xC016E400, "OBJECT"),
            "fv_copy_kinds": (0xC016E500, "OBJECT"), "fv_kinds_extra": (0xC016E550, "OBJECT"),
            "__patch_start": (0xC016E000, "NOTYPE"), "__patch_end": (0xC016F000, "NOTYPE")}

    def seg(self):
        s = bytearray(b"\xff" * armfw.FW_LEN)
        put(s, 0xC0002000, (0xC0003001).to_bytes(4, "little"))     # a Thumb function pointer
        put(s, 0xC0002004, (0xC0004000).to_bytes(4, "little"))     # a data pointer
        put(s, 0xC0002010, bytes.fromhex("c92d"))                   # cmp r5, #0xc9
        put(s, 0xC0005000, bytes(range(80)))                        # a table
        return s

    def test_word_function_pointer(self):
        h = [{"name": "show", "type": "word", "site": "0xC0002000", "stock": "0xC0003001", "value": "fv_show"}]
        self.assertIn(".thumb_set orig_show, 0xC0003000", armhook.origsyms(h, self.seg()).splitlines())
        self.assertEqual(armhook.sites(h, self.seg(), self.SYMS),
                         [{"addr": "0xC0002000", "stock": "013000c0", "new": "01e216c0"}])

    def test_word_data_pointer(self):
        h = [{"name": "tab", "type": "word", "site": "0xC0002004", "stock": "0xC0004000", "value": "fv_tab"}]
        self.assertNotIn("orig_tab", armhook.origsyms(h, self.seg()))
        self.assertEqual(armhook.sites(h, self.seg(), self.SYMS)[0]["new"], "00e416c0")

    def test_word_odd_data(self):
        s = self.seg()
        put(s, 0xC0002008, (0x00030007).to_bytes(4, "little"))     # odd, but a table's first word
        h = [{"name": "tabstart", "type": "word", "site": "0xC0002008", "stock": "0x00030007", "value": "fv_tab",
              "ptr": "data"}]
        self.assertNotIn("orig_tabstart", armhook.origsyms(h, s))
        self.assertEqual(armhook.sites(h, s, self.SYMS)[0]["new"], "00e416c0")
        with self.assertRaises(SystemExit):                           # without "ptr" it is taken as a function
            armhook.sites([{k: v for k, v in h[0].items() if k != "ptr"}], s, self.SYMS)
        with self.assertRaises(SystemExit):                           # "func" with an even stock word
            armhook.origsyms([{"name": "x", "type": "word", "site": "0xC0002004", "stock": "0xC0004000",
                               "value": "fv_show", "ptr": "func"}], s)

    def test_word_refusals(self):
        base = {"name": "w", "type": "word", "site": "0xC0002000", "stock": "0xC0003001", "value": "fv_show"}
        cases = {"function pointer to a data object": dict(base, value="fv_tab"),
                 "data pointer to a function": dict(base, site="0xC0002004", stock="0xC0004000"),
                 "stock differs": dict(base, stock="0xC0003005"),
                 "not 4-aligned": dict(base, site="0xC0002002"),
                 "missing symbol": dict(base, value="fv_missing")}
        for what, bad in cases.items():
            with self.subTest(what):
                with self.assertRaises(SystemExit):
                    armhook.origsyms([bad], self.seg())
                    armhook.sites([bad], self.seg(), self.SYMS)

    def test_word_messages(self):
        base = {"name": "w", "type": "word", "site": "0xC0002000", "stock": "0xC0003001", "value": "fv_show"}

        def msg(h, syms=None, seg=None):
            with self.assertRaises(SystemExit) as c:
                armhook.sites([h], seg or self.seg(), syms or self.SYMS)
            return str(c.exception)
        self.assertIn("not 4-aligned", msg(dict(base, site="0xC0002002")))
        self.assertNotIn("32-bit", msg(dict(base, site="0xC0002002")))
        m = msg(dict(base, stock="0x1C0003001"))
        self.assertIn("32-bit", m)
        self.assertNotIn("4-aligned", m)
        m = msg(base, dict(self.SYMS, fv_show=(0xC016E201, "FUNC", "LOCAL")))
        self.assertIn("local", m)
        self.assertNotIn("not in the ELF", m)
        self.assertIn("type OBJECT", msg(base, dict(self.SYMS, fv_show=(0xC016E400, "OBJECT"))))
        data = dict(base, site="0xC0002004", stock="0xC0004000", value="fv_tab")
        self.assertIn("type NOTYPE", msg(data, dict(self.SYMS, fv_tab=(0xC016E400, "NOTYPE"))))

    def test_copy_from_message(self):
        with self.assertRaises(SystemExit) as c:
            armhook.origsyms([{"name": "k", "type": "copy", "from": "0x1000", "len": 16}], self.seg())
        self.assertIn("from", str(c.exception))
        self.assertNotIn("site", str(c.exception))

    def test_hex_whitespace(self):
        h = {"name": "b", "type": "bytes", "site": "0xC0002010", "stock": "c92d", "new": "d62d"}
        for bad in (dict(h, stock="c9 2d"), dict(h, new="d6 2d"), dict(h, stock=" c92d", new=" d62d"),
                    dict(h, stock="c92d\n", new="d62d\n"), dict(h, stock="c92", new="d62")):
            with self.subTest(str(bad)):
                with self.assertRaises(SystemExit):
                    armhook.origsyms([bad], self.seg())

    def test_word_symbol_safety(self):
        base = {"name": "w", "type": "word", "site": "0xC0002000", "stock": "0xC0003001", "value": "fv_show"}
        data = dict(base, site="0xC0002004", stock="0xC0004000", value="fv_tab")
        for h, sym in ((base, (0xC016E201, "NOTYPE")),             # NOTYPE / ABS symbol
                       (base, (0xC016E200, "FUNC")),                # Thumb function pointer without bit 0
                       (base, (0xC0003001, "FUNC")),                # points into stock code, outside the patch
                       (base, (0xC016F001, "FUNC")),                # at __patch_end
                       (data, (0xC016E400, "NOTYPE")),
                       (data, (0xC0004000, "OBJECT")),              # data pointer outside the patch
                       (data, (0xC016F000, "OBJECT"))):
            name = h["value"]
            with self.assertRaises(SystemExit, msg=str((h, sym))):
                armhook.sites([h], self.seg(), dict(self.SYMS, **{name: sym}))

    def test_word_stock_must_fit_32_bits_and_be_a_number(self):
        base = {"name": "w", "type": "word", "site": "0xC0002000", "stock": "0xC0003001", "value": "fv_show"}
        for bad in (dict(base, stock="0x1C0003001"), dict(base, stock="-1"), dict(base, stock="zz"),
                    dict(base, stock=None), dict(base, value="1x"), dict(base, ptr="both")):
            with self.assertRaises(SystemExit, msg=str(bad)):
                armhook.origsyms([bad], self.seg())

    def test_bytes(self):
        h = [{"name": "bound", "type": "bytes", "site": "0xC0002010", "stock": "c92d", "new": "d62d"}]
        armhook.origsyms(h, self.seg())
        self.assertEqual(armhook.sites(h, self.seg(), self.SYMS),
                         [{"addr": "0xC0002010", "stock": "c92d", "new": "d62d"}])
        for bad in (dict(h[0], stock="c82d"), dict(h[0], new="d6"), dict(h[0], site="0xC0002011"),
                    dict(h[0], stock="zz", new="zz"), dict(h[0], stock="", new=""),
                    dict(h[0], stock="00" * 65, new="00" * 65), dict(h[0], new=None)):
            with self.assertRaises(SystemExit, msg=str(bad)):
                armhook.origsyms([bad], self.seg())

    def test_bytes_outside_firmware(self):
        for site in (hex(armfw.DDR_BASE + armfw.FW_LEN - 2), hex(armfw.DDR_BASE + 0x10), hex(0x1000)):
            h = [{"name": "b", "type": "bytes", "site": site, "stock": "ffffffff", "new": "00000000"}]
            with self.assertRaises(SystemExit, msg=site):
                armhook.origsyms(h, self.seg())

    def test_copy(self):
        h = [{"name": "kinds", "type": "copy", "from": "0xC0005000", "len": 80}]
        asm = armhook.origsyms(h, self.seg())
        self.assertIn('.section .rodata.fv_tab_kinds.0,"a",%progbits', asm)
        self.assertIn("fv_copy_kinds:", asm)
        self.assertIn(".byte 0x00,0x01,0x02,0x03,0x04,0x05,0x06,0x07,0x08,0x09,0x0A,0x0B,0x0C,0x0D,0x0E,0x0F", asm)
        self.assertEqual(armhook.sites(h, self.seg(), self.SYMS), [])
        with self.assertRaises(SystemExit):                          # the extra is not right after the copy
            armhook.sites(h, self.seg(), dict(self.SYMS, fv_kinds_extra=(0xC016E554, "OBJECT")))
        for bad in (dict(h[0], len=0), dict(h[0], len=6), dict(h[0], len=0x10004)):
            with self.assertRaises(SystemExit, msg=str(bad)):
                armhook.origsyms([bad], self.seg())

    def test_copy_source_range(self):
        end = armfw.DDR_BASE + armfw.FW_LEN
        ok = {"name": "k", "type": "copy", "from": hex(end - 16), "len": 16}
        armhook.origsyms([ok], self.seg())                            # the last 16 bytes are inside
        for bad in (dict(ok, **{"from": hex(end - 12)}),              # runs past the end
                    dict(ok, **{"from": hex(end)}),
                    dict(ok, **{"from": hex(armfw.DDR_BASE)}),         # below the reserved start
                    dict(ok, **{"from": "0x1000"}),
                    dict(ok, **{"from": hex(end - 15)}),               # odd
                    dict(ok, **{"from": None})):
            with self.assertRaises(SystemExit, msg=str(bad)):
                armhook.origsyms([bad], self.seg())

    def test_copy_extra_symbol_required(self):
        h = [{"name": "kinds", "type": "copy", "from": "0xC0005000", "len": 80}]
        no_extra = {k: v for k, v in self.SYMS.items() if k != "fv_kinds_extra"}
        for what, syms in (("missing", no_extra),
                           ("misspelled", dict(no_extra, fv_kind_extra=(0xC016E550, "OBJECT"))),
                           ("static", dict(no_extra, fv_kinds_extra=(0xC016E550, "OBJECT", "LOCAL"))),
                           ("elsewhere", dict(no_extra, fv_kinds_extra=(0xC016E554, "OBJECT")))):
            with self.subTest(what):
                with self.assertRaises(SystemExit):
                    armhook.sites(h, self.seg(), syms)
        with self.assertRaises(SystemExit) as c:
            armhook.sites(h, self.seg(), dict(no_extra, fv_kinds_extra=(0xC016E550, "OBJECT", "LOCAL")))
        self.assertIn("local", str(c.exception))
        # an explicit "extra": 0 is the only way to have none
        none = [dict(h[0], extra=0)]
        self.assertEqual(armhook.sites(none, self.seg(), no_extra), [])
        with self.assertRaises(SystemExit):                          # extra 0 but a symbol exists
            armhook.sites(none, self.seg(), self.SYMS)
        with self.assertRaises(SystemExit):
            armhook.origsyms([dict(h[0], extra="no")], self.seg())

    def test_two_copies_each_with_its_extra(self):
        h = [{"name": "kinds", "type": "copy", "from": "0xC0005000", "len": 80},
             {"name": "more", "type": "copy", "from": "0xC0005000", "len": 16}]
        syms = dict(self.SYMS, fv_copy_more=(0xC016E600, "OBJECT"), fv_more_extra=(0xC016E610, "OBJECT"))
        self.assertEqual(armhook.sites(h, self.seg(), syms), [])
        for bad in (dict(syms, fv_more_extra=(0xC016E550, "OBJECT")),      # the other copy's extra
                    {k: v for k, v in syms.items() if k != "fv_more_extra"}):
            with self.assertRaises(SystemExit):
                armhook.sites(h, self.seg(), bad)

    def test_copy_source_may_be_a_site(self):
        h = [{"name": "kinds", "type": "copy", "from": "0xC0002000", "len": 16},
             {"name": "first", "type": "word", "site": "0xC0002000", "stock": "0xC0003001", "value": "fv_show"}]
        armhook.origsyms(h, self.seg())                               # copies read stock bytes: no overlap

    def test_overlap(self):
        h = [{"name": "a", "type": "bytes", "site": "0xC0002002", "stock": "00c0", "new": "00c0"},
             {"name": "b", "type": "word", "site": "0xC0002000", "stock": "0xC0003001", "value": "fv_show"}]
        with self.assertRaises(SystemExit):
            armhook.origsyms(h, self.seg())

    def test_overlap_with_a_long_site_over_two_short_ones(self):
        s = self.seg()
        put(s, 0xC0002020, bytes(range(64)))
        h = [{"name": "long", "type": "bytes", "site": "0xC0002020", "stock": bytes(range(64)).hex(),
              "new": "00" * 64},
             {"name": "mid", "type": "bytes", "site": "0xC0002022", "stock": "0201", "new": "0000"},
             {"name": "late", "type": "bytes", "site": "0xC0002030", "stock": "1011", "new": "0000"}]
        with self.assertRaises(SystemExit):                           # long overlaps late, not only mid
            armhook.origsyms([h[0], h[2]], s)
        with self.assertRaises(SystemExit):
            armhook.origsyms(h, s)

    def test_overlap_message_names_both(self):
        h = [{"name": "alpha", "type": "bytes", "site": "0xC0002002", "stock": "00c0", "new": "00c0"},
             {"name": "beta", "type": "word", "site": "0xC0002000", "stock": "0xC0003001", "value": "fv_show"}]
        s = self.seg()
        put(s, 0xC0002002, bytes.fromhex("00c0"))
        with self.assertRaises(SystemExit) as c:
            armhook.origsyms(h, s)
        for x in ("alpha", "beta", "C0002000", "C0002002"):
            self.assertIn(x, str(c.exception))

    def test_bl_and_word_overlap(self):
        s = self.seg()
        put(s, 0xC0002002, armhook.bl_encode(0xC0002002, 0xC0003000))
        h = [{"name": "c", "type": "bl", "site": "0xC0002002", "call": "fv_show"},
             {"name": "d", "type": "word", "site": "0xC0002000", "stock": "0xC0003001", "value": "fv_show"}]
        with self.assertRaises(SystemExit):
            armhook.origsyms(h, s)

    def test_bytes_and_bl_overlap(self):
        s = self.seg()
        put(s, 0xC0002100, armhook.bl_encode(0xC0002100, 0xC0003000))
        h = [{"name": "c", "type": "bl", "site": "0xC0002100", "call": "fv_show"},
             {"name": "d", "type": "bytes", "site": "0xC0002102", "stock": "ffff", "new": "0000"}]
        with self.assertRaises(SystemExit):
            armhook.origsyms(h, s)

    def test_needed_symbols(self):
        h = [{"name": "p", "type": "bl", "site": "0xC0001000", "call": "fv_picker"},
             {"name": "show", "type": "word", "site": "0xC0002000", "stock": "0xC0003001", "value": "fv_show"},
             {"name": "kinds", "type": "copy", "from": "0xC0005000", "len": 16}]
        self.assertEqual(armhook.needed_symbols(h), ["fv_picker", "fv_show", "fv_copy_kinds"])


if __name__ == "__main__":
    unittest.main()
