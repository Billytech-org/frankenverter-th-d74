#!/usr/bin/env python3
"""fvd74.py - the install wizard's Menu 800 backup: check a .d74, and write the wizard's settings into a copy of it.

    fvd74.py BACKUP.d74                          what the file is and what it holds   (--json: the page's form)
    fvd74.py BACKUP.d74 -o NEW.d74 --call N0CALL --dmr-id 3112345 [--memo D74] [--entry 1-6] [--p25-id N]
             [--nxdn-id N] [--slot 1|2] [--cc 0-15] [--fav MODE:VALUE[:LABEL]]... [--no-favs]

This is the wizard's step 2 (validate the backup) and step 6's fallback for a browser without WebSerial
(docs/WIZARD.md, W3): the user's own Menu 800 file comes back with their call sign and ids in it, to be copied to the
card and loaded with Menu 810. The web page runs this very file under Pyodide (web/py/fvradio.py); nothing of it is
rewritten in JavaScript.

A .d74 is the radio's 320 KiB settings store behind a 0x100-byte header (`TH-D74`, the firmware version at 8,
`TH-D74` again at 0x10, the two identity bytes at 0x80 that Menu 810 compares). The file has no checksum of its own;
the Frank blocks carry theirs. Store offsets are file offset - 0x100.

WHAT IT WRITES, AND NOTHING ELSE. The fields are fvmenu.FIELDS / the W1 store map; the encoders are the tools that
already own them, and the order is the one a USB write must take (docs/WIZARD.md "The order a write must take"), so
`plan()` is the very list of (store offset, byte) steps W4 will send with FK P:

  1. Frank v1 block 0x00FF0 (fvmenu.plan_v1): DMR id (Menu 650), timeslot (653), receive and transmit on (654).
     An existing valid block keeps every other byte - polarity, slot timing, the TX trim. A blank block is created
     with frankcfg.build's defaults.
  2. extension 0x00FA0 (fvmenu.plan_ext): P25 id (660; 0 = use the DMR id, which is what "no P25 id" means), NXDN id
     (670) only when one is given - it is NEVER derived from the DMR id - and the DMR colour code (652) when given.
     The `entered` byte and the check are re-derived (frankcfg.seal_ext); everything else is kept.
  3. favourites 0x00F00 (fvfav.encode / fvfav.plan), only when a list is given; an empty list clears them.
  4. Menu 610 (fvmenu.plan_mycall): the entry's call sign and memo, then the selection byte last.

`edit()` applies the steps to a copy of the file, decodes the copy again with the same decoders and refuses to hand
it back unless every entered value reads back exactly.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import json
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import frankcfg  # noqa: E402
import fvfav  # noqa: E402
import fvmenu  # noqa: E402

HDR, SIZE = frankcfg.HDR, frankcfg.SIZE          # 0x100-byte header + the 0x50000-byte store
FILE_LEN = HDR + SIZE                            # 327,936
MODEL = b"TH-D74"
TARGET_VERSION = "V1.11"                         # the firmware the patch is built for (docs/WEBPATCH.md)
MYCALL_AREA = 1 + fvmenu.MYCALL_N * fvmenu.MYCALL_LEN
ID_MAX = 0xFFFFFF                                # DMR / P25 ids: 24 bits (frankcfg --id, --p25-id)
NXDN_MAX = 0xFFFF                                # NXDN ids: 16 bits, their own range


class BadFile(Exception):
    """The file is not a TH-D74 Menu 800 backup this tool can use. The message is for the user."""


# ------------------------------------------------------------------------------------------------ reading

def _text(b):
    return b.split(b"\xff")[0].split(b"\0")[0].decode("latin-1")


def check_file(data):
    """Header, size and structure. Raises BadFile; returns (version, identity)."""
    n = len(data)
    if n != FILE_LEN:
        raise BadFile("this file is %s bytes; a TH-D74 Menu 800 backup (.d74) is exactly %s bytes"
                      % (format(n, ","), format(FILE_LEN, ",")))
    if bytes(data[:6]) != MODEL:
        raise BadFile("this file does not start with TH-D74, so it is not a TH-D74 Menu 800 backup")
    version = _text(bytes(data[8:16]))
    if not re.fullmatch(r"V\d\.\d\d", version):
        raise BadFile("this file has no firmware version after its TH-D74 header (offset 8 reads %r)" % version)
    if bytes(data[0x10:0x16]) != MODEL:
        raise BadFile("the model name at offset 0x10 is not TH-D74; the radio's loader would refuse this file")
    store = bytes(data[HDR:])
    if store.count(0xFF) == SIZE or store.count(0) == SIZE:
        raise BadFile("the settings in this file are blank (all %s); it is not a saved configuration"
                      % ("0xFF" if store[0] == 0xFF else "zero"))
    ident = bytes(data[0x80:0x82])
    return version, ident


def decode(store):
    """The wizard's fields as the radio would read them, out of a whole store (bytes, store offsets)."""
    sel, ents = fvmenu.mycall_decode(store[fvmenu.MYCALL_SEL:fvmenu.MYCALL_SEL + MYCALL_AREA])
    v1 = store[fvmenu.FRANK_V1:fvmenu.FRANK_V1 + 16]
    ext = store[fvmenu.FRANK_EXT:fvmenu.FRANK_EXT + frankcfg.EXT_LEN]
    favb = store[fvfav.OFF:fvfav.OFF + fvfav.LEN]
    p = frankcfg.parse(v1)
    v1_state = "absent" if p is None and v1 == b"\xff" * 16 else "foreign" if p is None else \
        "valid" if p["check_ok"] and p["version"] == 1 else "bad"
    e = frankcfg.parse_ext(ext)
    ext_state = "valid" if frankcfg.ext_ok(ext) else "absent" if ext == b"\xff" * frankcfg.EXT_LEN else \
        "bad" if e is not None else "foreign"
    out = {
        "mycall": {"selected": sel + 1 if sel < fvmenu.MYCALL_N else None,
                   "entries": [{"call": c, "memo": m} for c, m in ents]},
        "v1": v1_state, "ext": ext_state,
        "fav_state": "valid" if fvfav.block_ok(favb) else "absent" if favb == b"\xff" * fvfav.LEN else "bad",
        "favourites": [{"mode": f.mode, "value": f.dest(), "label": f.label, "row": f.row()}
                       for f in fvfav.decode(favb)],
    }
    mc = out["mycall"]
    mc["call"], mc["memo"] = ents[sel] if sel < fvmenu.MYCALL_N else ("", "")
    if v1_state == "valid":
        out.update(dmr_id=p["id"] or None, slot=p["slot"], rx=p["rx"], tx=p["tx"], adj=p["adj"],
                   rx_invert=p["rx_invert"], tx_trim=p["tx_trim"])
    else:
        out.update(dmr_id=None, slot=None, rx=None, tx=None)
    if ext_state == "valid":
        out.update(p25_id=e["p25_id"] or None, nxdn_id=e["nxdn_id"] or None, cc=e["cc"], nac=e["nac"],
                   ran=e["ran"], dmr_tg=e["dmr_tg"][0], p25_tg=e["p25_tg"], nxdn_tg=e["nxdn_tg"], dgid=e["dgid"],
                   can=e["can"], m17_dest=e["m17_dest"])
    else:
        out.update(p25_id=None, nxdn_id=None, cc=None)
    return out


def inspect(data):
    """check_file + decode, plus what the page tells the user. Raises BadFile."""
    version, ident = check_file(data)
    d = decode(bytes(data[HDR:]))
    d["version"] = version
    d["identity"] = ident.decode("latin-1") if all(0x20 <= c < 0x7F for c in ident) else ident.hex().upper()
    d["size"] = len(data)
    notes = []
    if version != TARGET_VERSION:
        notes.append("saved by firmware %s, not %s. Menu 810 does not check the version, but whether %s's "
                     "settings layout matches %s's has not been tested" % (version, TARGET_VERSION, version,
                                                                          TARGET_VERSION))
    if d["mycall"]["selected"] is None:
        notes.append("the Menu 610 selection byte is out of range; the wizard will select the entry it writes")
    for what, key in (("Frank settings block", "v1"), ("Frank extension", "ext")):
        if d[key] == "foreign":
            notes.append("the bytes where the %s lives are in use by something else; this file cannot take the "
                         "wizard's settings" % what)
        elif d[key] == "bad":
            notes.append("the %s fails its check (the radio ignores it); the wizard replaces it" % what)
    if d["fav_state"] == "bad":
        notes.append("the favourites block fails its check (the radio shows none)")
    d["frank"] = d["v1"] != "absent" or d["ext"] != "absent" or d["fav_state"] != "absent"
    d["notes"] = notes
    return d


# ------------------------------------------------------------------------------------------------ the values

def _int(v, what, lo, hi):
    if isinstance(v, bool):
        raise ValueError("%s must be a number" % what)
    try:
        n = int(str(v).strip(), 10)
    except ValueError:
        raise ValueError("%s must be a number (got %r)" % (what, v))
    if not lo <= n <= hi:
        raise ValueError("%s %d is out of range %d-%d" % (what, n, lo, hi))
    return n


def values(raw):
    """The page's form (a dict) -> checked values. Raises ValueError with a message for the user.

    call (required), memo (None = keep the entry's memo), entry (1-6, None = choose), dmr_id (required), p25_id
    (None = use the DMR id), nxdn_id (None = leave the file's as it is; never derived), slot (1 / 2, default 2),
    cc (None = leave it), favourites (None = leave them; a list, up to 8, replaces them)."""
    v = {}
    call = str(raw.get("call") or "").strip().upper()
    fvmenu.mycall_entry(call)                          # the editor's character set and length; raises ValueError
    v["call"] = call
    memo = raw.get("memo")
    v["memo"] = None if memo is None else str(memo).rstrip(" ")
    if v["memo"] is not None:
        fvmenu.mycall_entry(call, v["memo"])
    entry = raw.get("entry")
    v["entry"] = None if entry in (None, "", 0, "0", "auto") else _int(entry, "Menu 610 entry", 1, fvmenu.MYCALL_N)
    v["dmr_id"] = _int(raw.get("dmr_id"), "DMR id", 1, ID_MAX)
    p25 = raw.get("p25_id")
    v["p25_id"] = None if p25 in (None, "") else _int(p25, "P25 id", 1, ID_MAX)
    nx = raw.get("nxdn_id")
    v["nxdn_id"] = None if nx in (None, "") else _int(nx, "NXDN id", 1, NXDN_MAX)
    v["slot"] = _int(raw.get("slot", 2) or 2, "DMR timeslot", 1, 2)
    cc = raw.get("cc")
    v["cc"] = None if cc in (None, "") else _int(cc, "DMR colour code", 0, 15)
    favs = raw.get("favourites")
    if favs is None:
        v["favourites"] = None
    else:
        if len(favs) > fvfav.N:
            raise ValueError("at most %d favourites" % fvfav.N)
        out = []
        for i, f in enumerate(favs):
            try:
                x = fvfav.Fav(str(f.get("mode", "")), f.get("value", ""), str(f.get("label") or ""))
            except ValueError as e:
                raise ValueError("favourite %d: %s" % (i + 1, e))
            if x in out:
                raise ValueError("favourite %d repeats favourite %d" % (i + 1, out.index(x) + 1))
            out.append(x)
        v["favourites"] = out
    return v


def choose_entry(area, call):
    """The Menu 610 entry (0-based) the wizard writes: the one already holding this call sign, else the one in use,
    else entry 1. Writing into the entry in use is what replacing one's call sign means."""
    sel, ents = fvmenu.mycall_decode(area)
    for k, (c, _) in enumerate(ents):
        if c == call:
            return k
    return sel if sel < fvmenu.MYCALL_N else 0


# ------------------------------------------------------------------------------------------------ the plan

def _v1_want(cur, v):
    p = frankcfg.parse(cur)
    if p is not None and p["check_ok"] and p["version"] == 1:
        w = bytearray(cur)                             # keep polarity, slot timing, trim, the other flag bits
        w[3] |= 0x03                                   # bit 0 receive, bit 1 transmit (Menu 654)
        w[4] = v["slot"]
        struct.pack_into("<I", w, 8, v["dmr_id"])
        w[15] = 0
        w[15] = (-sum(w)) & 0xFF
        return bytes(w), None
    if cur == b"\xff" * 16:
        return frankcfg.build(True, True, v["slot"], 0, v["dmr_id"]), "created the Frank settings block"
    if cur[:2] == b"FV":
        return (frankcfg.build(True, True, v["slot"], 0, v["dmr_id"]),
                "replaced a Frank settings block whose check failed (its other values were not trusted)")
    raise BadFile("the bytes where the Frank settings block lives (store 0x00FF0) are in use in this file; "
                  "not writing")


def _ext_want(cur, v):
    note = None
    if frankcfg.ext_ok(cur):
        w = bytearray(cur)
    elif cur == b"\xff" * frankcfg.EXT_LEN or cur[0] == 1:
        w = bytearray(frankcfg.ext_defaults())
        note = "created the Frank extension with its defaults" if cur[0] == 0xFF else \
            "replaced a Frank extension whose check failed by its defaults"
    else:
        raise BadFile("the bytes where the Frank extension lives (store 0x00FA0) are in use in this file; "
                      "not writing")
    struct.pack_into("<I", w, 8, v["p25_id"] or 0)     # 0 = the radio uses the DMR id for P25
    if v["nxdn_id"] is not None:
        struct.pack_into("<H", w, 16, v["nxdn_id"])
    if v["cc"] is not None:
        w[2] = v["cc"]
    if cur == b"\xff" * frankcfg.EXT_LEN and v["p25_id"] is None and v["nxdn_id"] is None and v["cc"] is None:
        return cur, None                               # nothing entered for it: leave it never-saved
    return frankcfg.seal_ext(w), note


def plan(get, v):
    """([(store offset, byte)] in the order a USB write must take, [notes], the values as written).

    `get(off, n)` reads n bytes of the store; `v` comes from values()."""
    steps, notes = [], []

    cur = get(fvmenu.FRANK_V1, 16)
    want, note = _v1_want(cur, v)
    steps += fvmenu.plan_v1(cur, want)
    notes += [note] if note else []

    cur = get(fvmenu.FRANK_EXT, frankcfg.EXT_LEN)
    want, note = _ext_want(cur, v)
    steps += fvmenu.plan_ext(cur, want)
    notes += [note] if note else []

    if v["favourites"] is not None:
        cur = get(fvfav.OFF, fvfav.LEN)
        if v["favourites"] or fvfav.block_ok(cur):
            steps += [(fvfav.OFF + i, b) for i, b in fvfav.plan(cur, fvfav.encode(v["favourites"]))]

    area = get(fvmenu.MYCALL_SEL, MYCALL_AREA)
    k = choose_entry(area, v["call"]) if v["entry"] is None else v["entry"] - 1
    memo = v["memo"]
    if memo is None:                                   # keep the memo the entry has, if it is a memo the editor takes
        _, ents = fvmenu.mycall_decode(area)
        memo = ents[k][1] if fvmenu.MEMO_OK.match(ents[k][1]) else ""
    steps += fvmenu.plan_mycall(area, v["call"], memo, k)
    return steps, notes, dict(v, entry=k + 1, memo=memo)


def expected(v):
    """What decode() must read back after the edit."""
    return {"call": v["call"], "memo": v["memo"], "entry": v["entry"], "dmr_id": v["dmr_id"],
            "p25_id": v["p25_id"], "nxdn_id": v["nxdn_id"], "slot": v["slot"], "cc": v["cc"],
            "favourites": None if v["favourites"] is None else
            [{"mode": f.mode, "value": f.dest(), "label": f.label} for f in v["favourites"]]}


def readback(d, want):
    """[mismatches] between decode() of the new file and expected(); empty when every entered value is there."""
    bad = []
    mc = d["mycall"]
    got = {"call": mc["call"], "memo": mc["memo"], "entry": mc["selected"], "dmr_id": d["dmr_id"],
           "slot": d["slot"]}
    for k, g in got.items():
        if g != want[k]:
            bad.append("%s reads %r, not %r" % (k, g, want[k]))
    if (d["rx"], d["tx"]) != (True, True):
        bad.append("Frank receive / transmit read %r / %r, not on / on" % (d["rx"], d["tx"]))
    if d["p25_id"] != want["p25_id"]:
        bad.append("P25 id reads %r, not %r" % (d["p25_id"], want["p25_id"]))
    if want["nxdn_id"] is not None and d["nxdn_id"] != want["nxdn_id"]:
        bad.append("NXDN id reads %r, not %r" % (d["nxdn_id"], want["nxdn_id"]))
    if want["cc"] is not None and d["cc"] != want["cc"]:
        bad.append("colour code reads %r, not %r" % (d["cc"], want["cc"]))
    if want["favourites"] is not None:
        got = [{"mode": f["mode"], "value": f["value"], "label": f["label"]} for f in d["favourites"]]
        if got != want["favourites"]:
            bad.append("favourites read %r, not %r" % (got, want["favourites"]))
    return bad


def edit(data, raw):
    """(new file bytes, report). The input is not changed. Raises BadFile or ValueError."""
    check_file(data)
    v = values(raw)
    new = bytearray(data)
    get = lambda off, n: bytes(new[HDR + off:HDR + off + n])      # noqa: E731
    steps, notes, v = plan(get, v)
    for off, b in steps:
        if not 0 <= off < SIZE:
            raise RuntimeError("a step outside the store: 0x%X" % off)
        new[HDR + off] = b
    d = decode(bytes(new[HDR:]))
    bad = readback(d, expected(v))
    if bad:
        raise RuntimeError("the edited file does not read back as entered: " + "; ".join(bad))
    changed = [i for i in range(len(data)) if data[i] != new[i]]
    report = {"steps": len(steps), "changed": len(changed),
              "offsets": ["0x%05X" % i for i in changed], "notes": notes, "values": d,
              "entry": v["entry"], "memo": v["memo"]}
    return bytes(new), report


# ------------------------------------------------------------------------------------------------ command line

def describe(d):
    mc = d["mycall"]
    lines = ["TH-D74 Menu 800 backup, firmware %s, identity %s, %s bytes" % (d["version"], d["identity"],
                                                                            format(d["size"], ","))]
    for k, e in enumerate(mc["entries"]):
        lines.append("  610 entry %d%s %-8s %s" % (k + 1, " *" if mc["selected"] == k + 1 else "  ", e["call"] or "-",
                                                  ("/" + e["memo"]) if e["memo"] else ""))
    lines.append("  Frank block %s, extension %s, favourites %s" % (d["v1"], d["ext"], d["fav_state"]))
    lines.append("  DMR id %s, slot %s, P25 id %s, NXDN id %s, colour code %s"
                 % (d["dmr_id"] or "-", d["slot"] or "-", d["p25_id"] or "-", d["nxdn_id"] or "-",
                    "-" if d["cc"] is None else d["cc"]))
    lines += ["  favourite %d  %s" % (i + 1, f["row"]) for i, f in enumerate(d["favourites"])]
    lines += ["  note: " + n for n in d["notes"]]
    return "\n".join(lines)


def fav_arg(s):
    parts = s.split(":", 2)
    if len(parts) < 2:
        raise argparse.ArgumentTypeError("MODE:VALUE[:LABEL], e.g. DMR:3100:USA")
    return {"mode": parts[0], "value": parts[1], "label": parts[2] if len(parts) > 2 else ""}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("file")
    ap.add_argument("-o", "--out")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--call")
    ap.add_argument("--memo")
    ap.add_argument("--entry", type=int)
    ap.add_argument("--dmr-id", dest="dmr_id")
    ap.add_argument("--p25-id", dest="p25_id")
    ap.add_argument("--nxdn-id", dest="nxdn_id")
    ap.add_argument("--slot", type=int, default=2)
    ap.add_argument("--cc")
    ap.add_argument("--fav", action="append", type=fav_arg)
    ap.add_argument("--no-favs", action="store_true", help="clear the favourites")
    a = ap.parse_args(argv)
    with open(a.file, "rb") as f:
        data = f.read()
    try:
        if not a.out:
            d = inspect(data)
            print(json.dumps(d, indent=1) if a.json else describe(d))
            return 0
        if not a.call or not a.dmr_id:
            ap.error("-o needs at least --call and --dmr-id")
        raw = {"call": a.call, "memo": a.memo, "entry": a.entry, "dmr_id": a.dmr_id, "p25_id": a.p25_id,
               "nxdn_id": a.nxdn_id, "slot": a.slot, "cc": a.cc,
               "favourites": [] if a.no_favs else a.fav}
        new, rep = edit(data, raw)
    except (BadFile, ValueError) as e:
        print("fvd74: %s" % e, file=sys.stderr)
        return 2
    frankcfg.write_atomic(a.out, new)
    print("%s: %d byte(s) changed in %d write step(s); read back and verified" % (a.out, rep["changed"],
                                                                                rep["steps"]))
    for n in rep["notes"]:
        print("  note: " + n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
