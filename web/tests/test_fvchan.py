#!/usr/bin/env python3
"""Host tests for the channels importer (web/py/fvchan.py, docs/CHANNELS_IMPORT.md).

    python3 -m pytest web/tests/test_fvchan.py -v

Sample files in web/tests/channels/ are made up for these tests (call sign N0PFXX, ids 3199997-3199999); the .d74
is synthetic (header + a blank store), no radio file is read.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "py"))

import fvchan as fc  # noqa: E402

SAMPLES = os.path.join(HERE, "channels")


def load(*names):
    return {n: open(os.path.join(SAMPLES, n), encoding="utf-8").read() for n in names}


def by_name(chans):
    return {c.name: c for c in chans}


def fake_d74(extra=0x2A300):
    """A .d74-shaped file: MCP header, model at 0x10, every channel empty except 0, and trailing bytes kept."""
    head = bytearray(b"\xff" * fc.HEADER_LEN)
    head[0:7], head[0x10:0x16] = b"MCP-D74", b"TH-D74"
    store = bytearray(fc.STORE_LEN)
    for n in range(fc.CHANNEL_COUNT):
        store[fc.flag_offset(n):fc.flag_offset(n) + 4] = b"\xff\x00\x00\xff"
    store[fc.flag_offset(0):fc.flag_offset(0) + 4] = b"\x08\x00\x00\xff"
    store[fc.name_offset(0):fc.name_offset(0) + 8] = b"OLD ONE\x00"
    return bytes(head + store + b"\x5a" * extra)


# ---- formats -------------------------------------------------------------------------------------------
def test_detect_every_format():
    want = {"Channel.CSV": "anytone-channels", "TalkGroups.CSV": "anytone-talkgroups", "Zone.CSV": "anytone-zones",
            "Channels.csv": "opengd77-channels", "Contacts.csv": "opengd77-contacts", "Zones.csv": "opengd77-zones",
            "chirp.csv": "chirp"}
    files = load(*want)
    for name, fmt in want.items():
        assert fc.detect(files[name]) == fmt, name
    assert fc.detect(fc.TEMPLATE) == "generic"
    with pytest.raises(fc.FormatError):
        fc.detect("a,b,c\n1,2,3\n")


def test_anytone_set():
    chans, report = fc.import_files(load("Channel.CSV", "TalkGroups.CSV", "Zone.CSV"))
    assert [r[1] for r in report] == ["Anytone channels", "Anytone talk groups", "Anytone zones"]
    c = by_name(chans)
    assert fc.route(c["N0PFXX TG91"]) == ("TG91", "DMR1C1", "FRANK  G")
    assert fc.route(c["N0PFXX Local 2"]) == ("3199999", "DMR2C1", "FRANK  G")     # resolved from TalkGroups.CSV
    assert fc.route(c["N0PFXX Parrot"]) == ("P9990", "DMR2C1", "FRANK  G")
    assert c["N0PFXX Local 2"].unsupported == ["RX group list", "per-channel power", "per-channel radio ID"]
    assert any("cross-band" in e for e in c["Cross band bad"].errors)
    assert any("All Call" in e for e in c["All call bad"].errors)
    assert c["N0PFXX TG91"].zone == "Hotspot" and any("2 zones" in w for w in c["N0PFXX TG91"].warnings)
    assert c["N0PFXX FM Rpt"].mode == "FM" and c["N0PFXX FM Rpt"].tone_tx == "100.0"


def test_opengd77_set():
    chans, _ = fc.import_files(load("Channels.csv", "Contacts.csv", "Zones.csv"))
    c = by_name(chans)
    assert fc.route(c["GD Hotspot TG3199998"]) == ("3199998", "DMR2C7", "FRANK  G")
    assert fc.route(c["GD Repeater"]) == ("P3199997", "DMR1C3", "FRANK  G")
    assert c["GD Repeater"].tx_hz - c["GD Repeater"].rx_hz == 5_000_000
    assert c["GD FM"].tx_hz is None and any("RX only" in w for w in c["GD FM"].warnings)
    assert c["GD Repeater"].zone == "GD Zone" and c["GD FM"].zone == ""


def test_chirp():
    chans, _ = fc.import_files(load("chirp.csv"))
    c = by_name(chans)
    assert c["N0PFXX R"].tx_hz == 146_340_000 and c["N0PFXX R"].tone_tx == "103.5" and c["N0PFXX R"].tone_rx is None
    assert c["TSQL"].mode == "NFM" and c["TSQL"].tone_tx == c["TSQL"].tone_rx == "123.0"
    assert c["DTCS"].tone_tx == "D047N"
    assert c["DV"].errors


def test_template_round_trip():
    chans, _ = fc.import_files({"t.csv": fc.TEMPLATE})
    assert not any(c.errors for c in chans)
    fc.assign_groups(chans)
    placed = fc.plan(chans, 100)
    again, _ = fc.import_files({"r.csv": fc.result_csv(placed)})
    for (_, a), b in zip(placed, again):
        assert (a.name, a.rx_hz, a.tx_hz, a.mode, a.cc, a.slot, a.tg, a.call) == \
               (b.name, b.rx_hz, b.tx_hz, b.mode, b.cc, b.slot, b.tg, b.call)


# ---- mapping rules -------------------------------------------------------------------------------------
@pytest.mark.parametrize("tg,call,ur", [(91, "group", "TG91"), (999999, "group", "TG999999"),
                                        (3199999, "group", "3199999"), (31999999, "group", "31999999"),
                                        (3199999, "private", "P3199999")])
def test_ur(tg, call, ur):
    assert fc.ur_for(tg, call) == ur and fc.UR_RE.match(ur)


@pytest.mark.parametrize("tg,call", [(None, "group"), (0, "group"), (100000000, "group"),
                                     (31999999, "private"), (16777215, "group"), (91, "all")])
def test_ur_refused(tg, call):
    with pytest.raises(ValueError):
        fc.ur_for(tg, call)


def dmr(**kw):
    d = dict(name="N0PFXX", rx_hz=438_500_000, tx_hz=431_100_000, mode="DMR", cc=1, slot=2, tg=91)
    d.update(kw)
    return fc.check(fc.Chan(**d))


def test_dmr_checks():
    assert not dmr().errors
    assert dmr(rx_hz=50_000_000, tx_hz=50_000_000).errors                      # not band A
    assert dmr(cc=16).errors and dmr(slot=3).errors
    assert not dmr(slot=None).errors and any("menu slot" in w for w in dmr(slot=None).warnings)
    assert fc.route(dmr(slot=None))[1] == "DMRC1"
    assert dmr(tx_hz=145_000_000).errors                                       # cross-band
    assert any("cut to 16" in w for w in dmr(name="N0PFXX very long name here").warnings)


def test_record_bytes_dmr():
    rec = fc.build_record(dmr())
    assert int.from_bytes(rec[0:4], "little") == 438_500_000
    assert int.from_bytes(rec[4:8], "little") == 7_400_000
    assert rec[10] & 3 == 2                                                    # shift -
    assert rec[9] == 0x18                                                      # DV, as the radio writes it
    assert rec[8] >> 4 == fc.STEPS_HZ.index(12_500)
    assert rec[15:23] == b"TG91\0\0\0\0" and rec[23:31] == b"DMR2C1\0\0" and rec[31:39] == b"FRANK  G"


def test_record_bytes_fm_tones():
    fm = lambda **kw: fc.check(fc.Chan(**{**dict(name="F", rx_hz=147_240_000, tx_hz=147_840_000, mode="FM"), **kw}))
    r = fc.build_record(fm(tone_tx="100.0"))
    assert r[9] == 0 and r[10] == 0x80 | 1 and r[11] == fc.CTCSS_HZ.index(100.0)
    r = fc.build_record(fm(tone_tx="123.0", tone_rx="123.0", mode="NFM"))
    assert r[9] == 0x68 and r[10] & 0xF0 == 0x40 and r[12] == fc.CTCSS_HZ.index(123.0)
    r = fc.build_record(fm(tone_tx="D047N", tone_rx="D047N"))
    assert r[10] & 0xF0 == 0x20 and r[13] == fc.DCS_CODES.index(47)
    assert fm(tone_tx="100.1").errors
    with pytest.raises(ValueError):
        fc.build_record(fm(tone_tx="100.1"))


# ---- groups and plan -----------------------------------------------------------------------------------
def test_groups_from_zones_and_merge():
    chans, _ = fc.import_files(load("Channel.CSV", "TalkGroups.CSV", "Zone.CSV"))
    names = fc.assign_groups(chans)
    assert names == [(0, "Hotspot"), (1, "Analogue")]
    assert by_name(chans)["Simplex FM"].group == 1
    fc.assign_groups(chans, merge={"Analogue": 5})
    assert by_name(chans)["Simplex FM"].group == 5 and by_name(chans)["N0PFXX TG91"].group == 0


def test_more_than_30_zones_refused():
    chans = [dmr(name=f"C{i}") for i in range(31)]
    for i, c in enumerate(chans):
        c.zone = f"Z{i}"
    with pytest.raises(ValueError, match="merge"):
        fc.assign_groups(chans)
    fc.assign_groups(chans, merge={"Z0": 0, "Z30": 0})                         # the user merged two
    assert chans[30].group == chans[0].group == 0 and chans[29].group == 29


def test_plan_skips_used_and_errors():
    d = fake_d74()
    used = fc.used_channels(d)
    assert used == {0: "OLD ONE"}
    chans = [dmr(name="A"), dmr(name="bad", cc=99), dmr(name="B")]
    placed = fc.plan(chans, 0, used)
    assert [(n, c.name) for n, c in placed] == [(1, "A"), (2, "B")]
    assert [n for n, _ in fc.plan(chans, 0, used, overwrite=True)] == [0, 1]
    with pytest.raises(ValueError, match="do not fit"):
        fc.plan(chans, 999, used)


def test_apply_d74_moves_only_planned_bytes():
    d = fake_d74()
    chans, _ = fc.import_files(load("Channel.CSV", "TalkGroups.CSV", "Zone.CSV"))
    fc.assign_groups(chans)
    placed = fc.plan(chans, 0, fc.used_channels(d))
    out = fc.apply_d74(d, placed)
    assert len(out) == len(d) and out[:fc.HEADER_LEN] == d[:fc.HEADER_LEN] and out[-0x2A300:] == d[-0x2A300:]
    allowed = set()
    for n, _ in placed:
        for off, ln in ((fc.record_offset(n), 40), (fc.flag_offset(n), 4), (fc.name_offset(n), 16)):
            allowed.update(range(fc.HEADER_LEN + off, fc.HEADER_LEN + off + ln))
    moved = {i for i in range(len(d)) if d[i] != out[i]}
    assert moved and moved <= allowed
    assert fc.used_channels(out)[0] == "OLD ONE"
    for n, c in placed:
        got = fc.read_channel(out, n)
        assert got["used"] and got["rx_hz"] == c.rx_hz and got["name"] == fc.radio_name(c)
        assert got["group"] == c.group
        if c.mode == "DMR":
            assert (got["ur"], got["rpt1"], got["rpt2"]) == fc.route(c) and got["mode_byte"] == 0x18
        if c.tx_hz is not None:
            assert got["tx_hz"] == c.tx_hz
    rpt = by_name(c for _, c in placed)["N0PFXX FM Rpt"]
    num = next(n for n, c in placed if c is rpt)
    assert fc.read_channel(out, num)["tone_flags"] == 0x40 and fc.read_channel(out, num)["ctcss"] == 100.0


def test_apply_refuses_other_files():
    with pytest.raises(ValueError):
        fc.apply_d74(b"\0" * 1000, [])


def test_web_entry_point(tmp_path):
    import json
    files = load("Channel.CSV", "TalkGroups.CSV", "Zone.CSV")
    base = fake_d74()
    out = tmp_path / "out.d74"
    r = json.loads(fc.web(json.dumps({"files": files, "order": [2, 0, 1]}), base, str(out)))
    assert r["ok"] and r["written"] and r["start"] == fc.FRANK_FIRST == 500              # fixed Frank block
    assert [x["i"] for x in r["rows"][:3]] == [2, 0, 1] and r["rows"][0]["number"] == 500
    fm = [x for x in r["rows"] if x["mode"] != "DMR" and not x["errors"]]
    assert fm and all(not x["on"] for x in fm)                                   # analogue imported, unticked
    assert fc.read_channel(out.read_bytes(), 500)["ur"] == "P9990"
    r = json.loads(fc.web(json.dumps({"files": files, "analogue": True, "off": [0], "start": 600}), base))
    assert r["count"] == 4 and not r["written"] and r["rows"][0]["number"] is None
    fm_i = fm[0]["i"]
    r = json.loads(fc.web(json.dumps({"files": files, "on": [fm_i]}), base))      # one FM row ticked by hand
    assert r["count"] == 4 and next(x for x in r["rows"] if x["i"] == fm_i)["on"]
    assert fc.first_free_run({0: "", 1: "", 5: ""}, 3) == 2 and fc.first_free_run({3: ""}, 4) == 4


def test_web_frank_block(tmp_path):
    import json
    files = load("Channel.CSV", "TalkGroups.CSV", "Zone.CSV")
    base = bytearray(fake_d74())
    for n in (499, 500, 501):                                                   # occupied around the block edge
        base[fc.HEADER_LEN + fc.flag_offset(n)] = 0
    base = bytes(base)
    r = json.loads(fc.web(json.dumps({"files": files, "start": 499}), base))
    assert not r["ok"] and "500-999" in r["plan_error"]                         # never below the block
    r = json.loads(fc.web(json.dumps({"files": files, "start": 998}), base))
    assert not r["ok"] and "untick" in r["plan_error"]                          # never past 999
    out = tmp_path / "o.d74"
    r = json.loads(fc.web(json.dumps({"files": files}), base, str(out)))
    assert r["written"] and r["block_used"] == 2 and r["block_replaced"] == 2  # default: replace in the block
    o = out.read_bytes()
    for n in range(fc.CHANNEL_COUNT):
        if not 500 <= n <= 999:
            for off, ln in ((fc.record_offset(n), fc.RECORD_LEN), (fc.flag_offset(n), fc.FLAG_LEN),
                            (fc.name_offset(n), fc.NAME_LEN)):
                assert o[fc.HEADER_LEN + off:][:ln] == base[fc.HEADER_LEN + off:][:ln], n
    r = json.loads(fc.web(json.dumps({"files": files, "overwrite": False}), base))
    assert [x["number"] for x in r["rows"] if x["on"]][:1] == [502]               # skip occupied
    many_text = "Name,RX MHz,TX MHz,Mode,Colour Code,Slot,Talkgroup,Call Type,Group,Group Name,Tone TX,Tone RX\r\n" + \
        "".join(f"C{i},438.5,431.1,DMR,1,2,{i + 1},Group,0,,,\r\n" for i in range(501))
    r = json.loads(fc.web(json.dumps({"files": {"t.csv": many_text}}), base))
    assert not r["ok"] and "501 channels" in r["plan_error"]                     # more than 500 refused


# ---- group names (docs/CHANNELS_IMPORT.md 3a) ---------------------------------------------------------
def stock_names(d74):
    b = bytearray(d74)
    for g in range(30):
        o = fc.HEADER_LEN + fc.group_name_offset(g)
        b[o:o + 16] = f"GRP-{g}".encode().ljust(16, b"\x00")
    o = fc.HEADER_LEN + fc.GROUP_NAME_OFFSET + 16 * 30
    b[o:o + 32] = b"Weather".ljust(16, b"\x00") + b"\xff" * 16
    return bytes(b)


def test_group_name_layout_and_fit():
    assert fc.group_name_offset(0) == 0x14800 and fc.group_name_offset(29) == 0x149D0
    assert fc.HEADER_LEN + fc.group_name_offset(2) == 0x14920                       # .d74 = 0x14900 + 16*g
    with pytest.raises(ValueError):
        fc.group_name_offset(30)                                                    # Weather: never
    assert fc.group_name_fit("Hotspot") == ("Hotspot", [])
    txt, warn = fc.group_name_fit("GD Zone (TS2)#1&+")
    assert txt == "GD Zone (TS2)#1&" and len(warn) == 1 and "cut to 16" in warn[0]
    txt, warn = fc.group_name_fit("Zürich \u2013 Ost")
    assert txt == "Zurich - Ost" and len(warn) == 2
    assert fc.group_name_fit("\u65e5")[0] == "_"


def test_group_names_written_only_for_used_groups(tmp_path):
    import json
    files = load("Channel.CSV", "TalkGroups.CSV", "Zone.CSV", "Channels.csv", "Contacts.csv", "Zones.csv")
    base = stock_names(fake_d74())
    out = tmp_path / "g.d74"
    r = json.loads(fc.web(json.dumps({"files": files, "names": {"2": "GD Zone (TS2)#1&+", "1": "never"}}), base, str(out)))
    assert r["written"]
    used = sorted({x["group"] for x in r["rows"] if x["number"] is not None})
    assert [x["group"] for x in r["group_names"]] == used == [0, 2]               # group 1 (FM rows, unticked): not
    gn = {x["group"]: x for x in r["group_names"]}
    assert gn[0]["name"] == "Hotspot" and gn[0]["old"] == "GRP-0"
    assert gn[2]["name"] == "GD Zone (TS2)#1&" and gn[2]["warnings"]
    o = out.read_bytes()
    assert fc.read_group_name(o, 0) == "Hotspot" and fc.read_group_name(o, 2) == "GD Zone (TS2)#1&"
    assert o[0x14900:0x14910] == b"Hotspot".ljust(16, b"\x00")
    for g in range(32):
        if g not in (0, 2):
            sl = slice(0x14900 + 16 * g, 0x14910 + 16 * g)
            assert o[sl] == base[sl], g                                             # incl. Weather and the 0xFF row
    assert "Hotspot" in r["csv"]


def test_group_name_apply_rules():
    base = stock_names(fake_d74())
    c = fc.Chan(name="A", rx_hz=438_500_000, tx_hz=431_100_000, mode="DMR", cc=1, slot=2, tg=91, group=5)
    o = fc.apply_d74(base, [(500, c)], {5: "Five", 6: "not used", 4: ""})
    assert fc.read_group_name(o, 5) == "Five" and fc.read_group_name(o, 6) == "GRP-6"
    o = fc.apply_d74(base, [(500, c)], {5: ""})                                    # empty: the radio's name stays
    assert fc.read_group_name(o, 5) == "GRP-5"
    with pytest.raises(ValueError):
        fc.apply_d74(base, [(500, c)], {30: "x"})


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
