#!/usr/bin/env python3
"""tools/fvd74.py: the wizard's backup check (step 2) and its .d74 edit (step 6's fallback), docs/WIZARD.md W3.

Synthetic files only (tests/fakeradio.py d74(): N0CALL, DMR 3112345, NXDN 1234 - never a real backup, never real
ids). The proof the wizard rests on:

  * the edited file decodes back - with the radio-side decoders (fvmenu.mycall_decode, frankcfg.parse/parse_ext,
    fvfav.decode), not fvd74's own - to exactly the values entered;
  * NOTHING outside the written fields changes: the byte diff is a subset of the fields' offsets plus the blocks'
    check / derived bytes, the header included, for every fixture;
  * the steps are the USB write order (v1 / extension, favourites, Menu 610 with the selection last), and every
    intermediate state of the Frank blocks reads as invalid or as the old block, never a mixture.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import os
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)
import fakeradio  # noqa: E402
import frankcfg  # noqa: E402
import fvd74  # noqa: E402
import fvfav  # noqa: E402
import fvmenu  # noqa: E402

H = fvd74.HDR
CALL, DMR, NXDN = "N0CALL", 3112345, 1234                       # synthetic (CLAUDE.md)
V1, EXT, FAV, SEL, ENT0 = fvmenu.FRANK_V1, fvmenu.FRANK_EXT, fvfav.OFF, fvmenu.MYCALL_SEL, fvmenu.MYCALL_OFF
FAVS = [{"mode": "DMR", "value": "3100", "label": "USA"}, {"mode": "YSF", "value": "2", "label": ""},
        {"mode": "P25", "value": "10200", "label": "NA"}, {"mode": "NXDN", "value": "65000", "label": "WW"}]


def form(**kw):
    f = {"call": CALL, "dmr_id": str(DMR), "nxdn_id": str(NXDN), "slot": 2, "cc": 1, "favourites": FAVS}
    f.update(kw)
    return f


def rng(a, n):
    return set(range(a, a + n))


def independent(new):
    """The entered values, read with the radio-side decoders only (not fvd74.decode)."""
    s = new[H:]
    sel, ents = fvmenu.mycall_decode(s[SEL:SEL + 73])
    v1 = frankcfg.parse(s[V1:V1 + 16])
    ext = s[EXT:EXT + 80]
    e = frankcfg.parse_ext(ext) if frankcfg.ext_ok(ext) else None
    return {"selected": sel, "call": ents[sel][0], "memo": ents[sel][1], "v1_ok": v1["check_ok"],
            "rx": v1["rx"], "tx": v1["tx"], "slot": v1["slot"], "dmr_id": v1["id"],
            "p25_id": e and e["p25_id"], "nxdn_id": e and e["nxdn_id"], "cc": e and e["cc"],
            "favs": [(f.mode, f.dest(), f.label) for f in fvfav.decode(s[FAV:FAV + fvfav.LEN])]}


class TestCheck(unittest.TestCase):
    def test_fixtures_are_synthetic_and_valid(self):
        for k in ("prefrank", "probe", "full", "bad_ext"):
            d = fvd74.inspect(fakeradio.d74(k))
            self.assertEqual((d["version"], d["identity"], d["size"]), ("V1.11", "K2", 327936))
            for e in d["mycall"]["entries"]:
                self.assertIn(e["call"], ("", "N0CALL", "N0CALX"))
        self.assertFalse(fvd74.inspect(fakeradio.d74("prefrank"))["frank"])
        self.assertTrue(fvd74.inspect(fakeradio.d74("probe"))["frank"])

    def test_reports_what_the_backup_holds(self):
        d = fvd74.inspect(fakeradio.d74("full"))
        self.assertEqual(d["mycall"]["selected"], 2)
        self.assertEqual((d["mycall"]["call"], d["mycall"]["memo"]), ("N0CALL", "D74"))
        self.assertEqual((d["v1"], d["ext"], d["fav_state"]), ("valid", "valid", "valid"))
        self.assertEqual((d["dmr_id"], d["nxdn_id"], d["p25_id"], d["slot"], d["tx"]), (DMR, 12345, None, 1, False))
        self.assertEqual([f["row"] for f in d["favourites"]], ["*BM 3100 USA", "*YSF21", "*M17 M17-USA"])
        d = fvd74.inspect(fakeradio.d74("prefrank"))
        self.assertEqual((d["v1"], d["ext"], d["fav_state"], d["dmr_id"]), ("absent", "absent", "absent", None))

    def test_refusals(self):
        good = fakeradio.d74("probe")
        cases = {
            "327,935 bytes": good[:-1],
            "327,937 bytes": good + b"\xff",
            "does not start with TH-D74": b"TH-D75" + good[6:],
            "no firmware version": good[:8] + b"\xff" * 8 + good[16:],
            "model name at offset 0x10": good[:0x10] + b"XX" + good[0x12:],
            "blank": good[:H] + b"\xff" * fvd74.SIZE,
            "0 bytes": b"",
        }
        for says, data in cases.items():
            with self.assertRaises(fvd74.BadFile, msg=says) as cm:
                fvd74.inspect(data)
            self.assertIn(says, str(cm.exception))

    def test_other_version_is_a_note_not_a_refusal(self):
        d = fakeradio.d74("probe")
        d = d[:8] + b"V1.10" + d[13:]
        r = fvd74.inspect(d)
        self.assertEqual(r["version"], "V1.10")
        self.assertTrue(any("V1.10" in n for n in r["notes"]))


class TestValues(unittest.TestCase):
    def test_ranges(self):
        bad = [dict(call=""), dict(call="N0CALL!"), dict(call="N0CALLXYZ"), dict(dmr_id="0"),
               dict(dmr_id="16777216"), dict(dmr_id="abc"), dict(nxdn_id="65536"), dict(nxdn_id="0"),
               dict(p25_id="16777216"), dict(slot=3), dict(cc="16"), dict(memo="TOOLONG"),
               dict(favourites=[{"mode": "YSF", "value": "100"}]), dict(favourites=[{"mode": "P25", "value": "65536"}]),
               dict(favourites=[{"mode": "DMR", "value": "91", "label": "ELEVENCHARS"}]),
               dict(favourites=[{"mode": "DMR", "value": str(i)} for i in range(1, 10)]),
               dict(favourites=[{"mode": "DMR", "value": "91"}, {"mode": "DMR", "value": "91"}])]
        for b in bad:
            with self.assertRaises(ValueError, msg=str(b)):
                fvd74.values(form(**b))
        v = fvd74.values(form(call="n0call", p25_id="", nxdn_id=""))
        self.assertEqual((v["call"], v["p25_id"], v["nxdn_id"]), ("N0CALL", None, None))

    def test_fvfav_limits_are_the_limits(self):
        self.assertEqual(fvfav.N, 8)
        fvd74.values(form(favourites=[{"mode": "DMR", "value": str(i)} for i in range(1, 9)]))
        fvd74.values(form(favourites=[{"mode": "M17", "value": "m17-m17"}, {"mode": "WX", "value": "21080"}]))


class TestEdit(unittest.TestCase):
    def edited(self, kind, **kw):
        old = fakeradio.d74(kind)
        new, rep = fvd74.edit(old, form(**kw))
        self.assertEqual(len(new), len(old))
        return old, new, rep

    def diff(self, old, new):
        return {i for i in range(len(old)) if old[i] != new[i]}

    def allowed(self, old, entry, favs=True):
        """File offsets the edit may touch: the fields plus each block's check / derived bytes; a block created from
        blank (all 0xFF) or replaced (bad check) may change as a whole."""
        s = old[H:]
        a = rng(SEL, 1) | rng(ENT0 + 12 * entry, 12)
        if frankcfg.parse(s[V1:V1 + 16]) and frankcfg.parse(s[V1:V1 + 16])["check_ok"]:
            a |= rng(V1 + 3, 1) | rng(V1 + 4, 1) | rng(V1 + 8, 4) | rng(V1 + 15, 1)
        else:
            a |= rng(V1, 16)
        if frankcfg.ext_ok(s[EXT:EXT + 80]):
            a |= rng(EXT + 1, 1) | rng(EXT + 2, 1) | rng(EXT + 8, 4) | rng(EXT + 16, 2) | rng(EXT + 79, 1)
        else:
            a |= rng(EXT, 80)
        if favs:
            a |= rng(FAV, fvfav.LEN)
        return {H + x for x in a}

    def test_decodes_back_to_exactly_the_entered_values(self):
        for kind in ("prefrank", "probe", "full", "bad_ext"):
            old, new, rep = self.edited(kind)
            got = independent(new)
            self.assertEqual(got["call"], CALL, kind)
            self.assertEqual((got["dmr_id"], got["nxdn_id"], got["slot"], got["cc"]), (DMR, NXDN, 2, 1), kind)
            self.assertEqual(got["p25_id"], 0, kind)                     # 0 = the radio uses the DMR id for P25
            self.assertTrue(got["v1_ok"] and got["rx"] and got["tx"], kind)
            self.assertEqual(got["favs"], [("DMR", "3100", "USA"), ("YSF", "2", ""), ("P25", "10200", "NA"),
                                           ("NXDN", "65000", "WW")], kind)
            self.assertEqual(fvd74.decode(new[H:])["favourites"][0]["row"], "*BM 3100 USA")

    def test_byte_diff_is_limited_to_the_written_fields(self):
        for kind in ("prefrank", "probe", "full", "bad_ext"):
            old, new, rep = self.edited(kind)
            entry = independent(new)["selected"]
            d = self.diff(old, new)
            extra = sorted(d - self.allowed(old, entry))
            self.assertEqual(extra, [], "%s: bytes outside the written fields changed: %s" % (
                kind, ["0x%05X" % x for x in extra[:8]]))
            self.assertEqual(old[:H], new[:H], kind + ": header changed")
            self.assertEqual(rep["changed"], len(d))
            self.assertEqual(rep["offsets"], ["0x%05X" % x for x in sorted(d)])

    def test_a_valid_frank_block_keeps_everything_not_entered(self):
        old, new, _ = self.edited("full", favourites=None)
        s0, s1 = old[H:], new[H:]
        b0, b1 = frankcfg.parse(s0[V1:V1 + 16]), frankcfg.parse(s1[V1:V1 + 16])
        for k in ("adj", "rx_invert", "tx_trim", "version"):
            self.assertEqual(b0[k], b1[k], k)
        e0, e1 = frankcfg.parse_ext(s0[EXT:EXT + 80]), frankcfg.parse_ext(s1[EXT:EXT + 80])
        for k in ("dmr_tg", "nac", "p25_tg", "ran", "nxdn_tg", "dgid", "can", "m17_dest", "raw_routes"):
            self.assertEqual(e0[k], e1[k], k)
        self.assertEqual(s0[FAV:FAV + fvfav.LEN], s1[FAV:FAV + fvfav.LEN], "favourites=None leaves them")
        # exact: flags (TX bit), slot, check; NXDN id, check. The DMR id, colour code and `entered` were already so.
        want = {H + x for x in (V1 + 3, V1 + 4, V1 + 15, EXT + 16, EXT + 17, EXT + 79)}
        self.assertEqual(self.diff(old, new), want)

    def test_tx_trim_and_polarity_survive(self):
        old = bytearray(fakeradio.d74("full"))
        blk = frankcfg.build(True, False, 1, -12, DMR, rx_invert=-1, tx_trim=-450)
        old[H + V1:H + V1 + 16] = blk
        new, _ = fvd74.edit(bytes(old), form())
        p = frankcfg.parse(new[H + V1:H + V1 + 16])
        self.assertEqual((p["tx_trim"], p["rx_invert"], p["adj"], p["tx"], p["slot"]), (-450, -1, -12, True, 2))

    def test_nxdn_id_is_never_derived(self):
        for kind in ("prefrank", "full"):
            old, new, _ = self.edited(kind, nxdn_id="")
            self.assertEqual(old[H + EXT + 16:H + EXT + 18] if kind == "full" else b"\0\0",
                             new[H + EXT + 16:H + EXT + 18], kind)
            self.assertNotEqual(independent(new)["nxdn_id"], DMR & 0xFFFF, kind)
        _, new, _ = self.edited("prefrank")
        self.assertEqual(struct.unpack_from("<H", new, H + EXT + 16)[0], NXDN)

    def test_p25_id_given_and_not(self):
        _, new, _ = self.edited("full", p25_id="3112346")
        self.assertEqual(independent(new)["p25_id"], 3112346)
        _, new, _ = self.edited("full", p25_id="")
        self.assertEqual(independent(new)["p25_id"], 0)

    def test_menu_610_entry_choice(self):
        # prefrank: entry 1 (in use) holds N0CALX /OLD -> replaced, memo kept unless given
        _, new, rep = self.edited("prefrank")
        g = independent(new)
        self.assertEqual((g["selected"], g["call"], g["memo"], rep["entry"]), (0, CALL, "OLD", 1))
        _, new, _ = self.edited("prefrank", memo="")
        self.assertEqual(independent(new)["memo"], "")
        # full: entry 2 already holds N0CALL and is selected -> nothing written to 610
        old, new, rep = self.edited("full")
        self.assertEqual(old[H + SEL:H + SEL + 73], new[H + SEL:H + SEL + 73])
        self.assertEqual(rep["entry"], 2)
        # an explicit entry
        old, new, rep = self.edited("full", entry=4, memo="D74")
        g = independent(new)
        self.assertEqual((g["selected"], g["call"], g["memo"]), (3, CALL, "D74"))
        self.assertEqual(self.diff(old, new) & {H + x for x in rng(SEL, 73)},
                         {H + SEL} | {H + ENT0 + 36 + i for i in range(12) if (CALL + "\0\0D74\0")[i] != "\0"})

    def test_empty_list_clears_favourites_none_leaves_them(self):
        old, new, _ = self.edited("full", favourites=[])
        self.assertEqual(fvfav.decode(new[H + FAV:H + FAV + fvfav.LEN]), [])
        old, new, _ = self.edited("full", favourites=None)
        self.assertEqual(old[H + FAV:H + FAV + fvfav.LEN], new[H + FAV:H + FAV + fvfav.LEN])
        old, new, _ = self.edited("prefrank", favourites=[])
        self.assertEqual(old[H + FAV:H + FAV + fvfav.LEN], b"\xff" * fvfav.LEN)
        self.assertEqual(new[H + FAV:H + FAV + fvfav.LEN], b"\xff" * fvfav.LEN)

    def test_idempotent(self):
        for kind in ("prefrank", "full"):
            _, once, _ = self.edited(kind)
            twice, rep = fvd74.edit(once, form())
            self.assertEqual(once, twice)
            self.assertEqual((rep["steps"], rep["changed"]), (0, 0))

    def test_foreign_bytes_refused(self):
        with self.assertRaises(fvd74.BadFile):
            fvd74.edit(fakeradio.d74("foreign"), form())

    def test_input_not_changed(self):
        old = fakeradio.d74("prefrank")
        keep = bytes(old)
        fvd74.edit(old, form())
        self.assertEqual(old, keep)

    def test_steps_take_the_usb_order(self):
        old = fakeradio.d74("full")
        get = lambda o, n: old[H + o:H + o + n]                  # noqa: E731
        steps, _, _ = fvd74.plan(get, fvd74.values(form(entry=3)))
        zone = lambda o: "frank" if o >= EXT else "fav" if o >= FAV else "610"   # noqa: E731
        order = [zone(o) for o, _ in steps]
        self.assertEqual(order, sorted(order, key=["frank", "fav", "610"].index), "v1/ext, favourites, 610")
        self.assertEqual(steps[-1][0], SEL, "the Menu 610 selection byte goes last")
        # every intermediate state of each Frank block is the old block or reads as not valid
        s = bytearray(old[H:])
        olds = (bytes(s[V1:V1 + 16]), bytes(s[EXT:EXT + 80]))
        new_v1 = new_ext = None
        for o, b in steps:
            s[o] = b
            v1, ext = bytes(s[V1:V1 + 16]), bytes(s[EXT:EXT + 80])
            p = frankcfg.parse(v1)
            v1_valid = bool(p and p["check_ok"] and p["version"] == 1)
            if v1_valid and v1 != olds[0]:
                new_v1 = new_v1 or v1
                self.assertEqual(v1, new_v1, "a mixture of old and new v1 read as valid")
            if frankcfg.ext_ok(ext) and ext != olds[1]:
                new_ext = new_ext or ext
                self.assertEqual(ext, new_ext, "a mixture of old and new extension read as valid")
        self.assertEqual(steps, fvd74.plan(get, fvd74.values(form(entry=3)))[0], "deterministic")

    def test_command_line(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = os.path.join(d, "a.d74"), os.path.join(d, "b.d74")
            with open(a, "wb") as f:
                f.write(fakeradio.d74("prefrank"))
            tool = [sys.executable, os.path.join(ROOT, "tools", "fvd74.py")]
            r = subprocess.run(tool + [a, "-o", b, "--call", CALL, "--dmr-id", str(DMR), "--nxdn-id", str(NXDN),
                                       "--fav", "DMR:3100:USA"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("read back and verified", r.stdout)
            with open(b, "rb") as f:
                g = independent(f.read())
            self.assertEqual((g["call"], g["dmr_id"], g["nxdn_id"], g["favs"]), (CALL, DMR, NXDN,
                                                                                 [("DMR", "3100", "USA")]))
            r = subprocess.run(tool + [b], capture_output=True, text=True)
            self.assertIn("DMR id 3112345, slot 2, P25 id -, NXDN id 1234", r.stdout)
            r = subprocess.run(tool + [a, "-o", b, "--call", CALL, "--dmr-id", "0"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
