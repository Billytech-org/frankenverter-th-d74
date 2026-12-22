#!/usr/bin/env python3
"""fvread.py - read the radio's identity and Frank settings over USB, and NOTHING else.

    fvread.py COM13          model, Frank present, Menu 610, DMR / P25 / NXDN ids, timeslot, rx / tx, favourites
    fvread.py COM13 --json   the same as JSON (what the web page shows, web/py/fvradio.py)

This is the read path of the install wizard (docs/WIZARD.md, milestone W2). The web page runs this very file under
Pyodide with a WebSerial transport; the host runs it with pyserial. It decodes with fvmenu.py's named fields,
frankcfg.py's block parser and fvfav.py's favourites decoder, so the page and the command line cannot disagree.

READ-ONLY, ENFORCED. `guard()` wraps the transport so that every line written to the radio must match READ_ONLY
(fullmatch, one command per line) or the write raises WriteRefused before a byte goes out. `FK P` (store write),
`FK A` / `FK T` / `FK K` (transmit), `FK N` (pick a destination), `FK Y` / `FK U` (key presses) and every stock
set command (`MD 0,1` ...) are refused. The page's own JavaScript repeats the same list in web/readonly.js as the
last gate before the port, and tests/test_fvread.py holds the two lists equal and proves both refuse the writes.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fvmenu  # noqa: E402
import frankcfg  # noqa: E402
import fvfav  # noqa: E402

# Every command this module may send. Each is a READ on the radio (arm/patch/fv_cat.c, Kenwood's own CAT):
#   ID           model                          TY       radio type
#   FV / FV n    firmware version               MD 0/1   band A / B mode (MD 0,1 would SET it: not matched)
#   FK           Frank present, magic, words    FK G     32 bytes of the settings store
#   FK S         8 fv_stat words
# web/readonly.js carries the same strings; tests/test_fvread.py fails if they differ.
READ_ONLY = ("ID", "TY", "FV", "FV [0-9]", "MD [01]", "FK", "FK G[0-9A-F]{5}", "FK S[0-9A-F]{2}")
_ALLOWED = [re.compile(p) for p in READ_ONLY]


class WriteRefused(Exception):
    """A command outside READ_ONLY was about to be sent. Nothing was written."""


def allowed(cmd):
    return any(p.fullmatch(cmd) for p in _ALLOWED)


def check_bytes(b):
    """Every CR-terminated line in `b` must be an allowed read. Raises WriteRefused otherwise."""
    text = b.decode("latin-1") if isinstance(b, (bytes, bytearray)) else str(b)
    lines = text.split("\r")
    if lines[-1]:
        raise WriteRefused("unterminated command %r: refused, nothing sent" % lines[-1])
    for line in lines[:-1]:
        if not allowed(line):
            raise WriteRefused("%r is not a read command: refused, nothing sent" % line)


class ReadOnlyPort:
    """Wraps a transport; write() refuses anything that is not an allowed read. Everything else passes through."""

    def __init__(self, port):
        object.__setattr__(self, "_port", port)
        object.__setattr__(self, "sent", [])

    def write(self, b):
        check_bytes(b)
        self.sent.append(bytes(b))
        return self._port.write(b)

    def __getattr__(self, name):
        return getattr(self._port, name)

    def __setattr__(self, name, value):
        setattr(self._port, name, value)


def guard(radio):
    """Put the read-only gate between a fkcat.Radio and its transport. Returns the radio."""
    if not isinstance(radio.s, ReadOnlyPort):
        radio.s = ReadOnlyPort(radio.s)
    return radio


class ReadError(Exception):
    """kind: no_answer, not_thd74, no_frank, no_store. The message is for the user."""

    def __init__(self, kind, message):
        Exception.__init__(self, message)
        self.kind = kind


def parse_fk(ans):
    """`FK <magic:8><words:2><present:1>` (arm/patch/fv_cat.c) -> dict, or None."""
    m = re.fullmatch(r"FK ([0-9A-F]{8})([0-9A-F]{2})([01])", ans or "")
    if not m:
        return None
    magic = int(m.group(1), 16)
    return {"magic": m.group(1), "tag": magic.to_bytes(4, "little").decode("latin-1"),
            "words": int(m.group(2), 16), "module": m.group(3) == "1"}


MYCALL_AREA = 1 + fvmenu.MYCALL_N * fvmenu.MYCALL_LEN          # the selection byte and six 12-byte entries
FRANK_AREA = (fvmenu.FRANK_FAV, 0x1000 - fvmenu.FRANK_FAV)     # favourites, extension, v1 block


def hello(r, tries=3):
    """ID and FK, separating "no radio" from "no Frank" as fkcat.main does."""
    ident = ""
    for _ in range(tries):
        ident = r.ask("ID", tries=2)
        if ident:
            break
    if not ident or ident == "?":
        raise ReadError("no_answer", "The radio did not answer (ID: %r). Is it switched on? The USB port stays "
                                     "listed while the radio is off, so a listed port proves nothing." % ident)
    model = ident[3:].strip() if ident.startswith("ID ") else ident
    if model != "TH-D74":
        raise ReadError("not_thd74", "This is not a TH-D74: it answers ID with %r." % ident)
    fk = ""
    for _ in range(tries):
        fk = r.ask("FK", tries=2)
        if fk.startswith("FK ") or fk == "?":
            break
    info = parse_fk(fk)
    if info is None:
        raise ReadError("no_frank", "Frank not installed: the radio answers as a %s but not to Frank's FK command "
                                    "(it said %r). This looks like stock Kenwood firmware." % (model, fk))
    return model, info


def read_radio(r):
    """Everything the panel shows, as a dict of plain values. `r` is a fkcat.Radio; guard() is applied here."""
    guard(r)
    model, fk = hello(r)
    st = fvmenu.Store(r)
    try:
        area = st.read(fvmenu.MYCALL_SEL, MYCALL_AREA)
        blk = st.read(*FRANK_AREA)
    except RuntimeError as e:
        raise ReadError("no_store", "Frank is installed but this build cannot read the settings store (FK G): "
                                    "%s. Update to a build with the USB settings store." % e)
    base = fvmenu.FRANK_FAV
    _, ents = fvmenu.mycall_decode(area)
    sel = fvmenu.field(area, "mycall_sel", fvmenu.MYCALL_SEL)
    v1 = blk[fvmenu.FRANK_V1 - base:fvmenu.FRANK_V1 - base + 16]
    ext = blk[fvmenu.FRANK_EXT - base:fvmenu.FRANK_EXT - base + frankcfg.EXT_LEN]
    favb = blk[:fvfav.LEN]

    p = frankcfg.parse(v1)
    v1_state = "absent" if p is None else ("valid" if p["check_ok"] and p["version"] == 1 else "bad")
    ext_state = "valid" if frankcfg.ext_ok(ext) else ("absent" if ext[0] == 0xFF else "bad")
    f = lambda name: fvmenu.field(blk, name, base)          # noqa: E731 - every value through the field map

    out = {"model": model, "frank": fk, "v1": v1_state, "ext": ext_state}
    out["mycall"] = {"selected": sel + 1 if sel < fvmenu.MYCALL_N else None,
                     "entries": [{"call": c, "memo": m} for c, m in ents]}
    if sel < fvmenu.MYCALL_N:
        out["mycall"]["call"], out["mycall"]["memo"] = ents[sel]
    else:
        out["mycall"]["call"], out["mycall"]["memo"] = "", ""

    if v1_state == "valid":
        flags = int(f("v1_flags"), 16)
        dmr = f("dmr_id")
        out.update(dmr_id=dmr or None, slot=f("slot"), rx=bool(flags & 1), tx=bool(flags & 2))
    else:
        # docs/WIZARD.md: a bad block reads as receive on, transmit off; an absent one has never been saved.
        out.update(dmr_id=None, slot=None, rx=True if v1_state == "bad" else None,
                   tx=False if v1_state == "bad" else None)
    if ext_state == "valid":
        out.update(p25_id=f("p25_id") or None, nxdn_id=f("nxdn_id") or None, cc=f("cc"))
    else:
        out.update(p25_id=None, nxdn_id=None, cc=None)
    # what the radio falls back to when an id is 0 (docs/WIZARD.md store map, 660 / 670)
    out["p25_id_used"] = out["p25_id"] or out["dmr_id"]
    out["nxdn_id_used"] = out["nxdn_id"] or (out["dmr_id"] & 0xFFFF if out["dmr_id"] else None)

    favs = fvfav.decode(favb)
    out["fav_state"] = ("valid" if fvfav.block_ok(favb) else
                        "absent" if favb == b"\xff" * fvfav.LEN else "bad")
    out["favourites"] = [{"mode": x.mode, "dest": x.dest(), "label": x.label, "row": x.row()} for x in favs]
    out["sent"] = [b.decode("latin-1").strip() for b in r.s.sent]
    return out


def describe(d):
    """The panel as text, for the command line."""
    rows = [("Model", d["model"]),
            ("Frank", "installed (%s, %d status words)" % (d["frank"]["tag"], d["frank"]["words"]))]
    mc = d["mycall"]
    rows.append(("Menu 610", ("entry %d: %s%s" % (mc["selected"], mc["call"] or "(blank)",
                                                 " /" + mc["memo"] if mc["memo"] else ""))
                 if mc["selected"] else "selection byte out of range"))
    rows.append(("DMR id", d["dmr_id"] or "not set"))
    rows.append(("P25 id", d["p25_id"] or "uses the DMR id (%s)" % (d["p25_id_used"] or "not set")))
    rows.append(("NXDN id", d["nxdn_id"] or "uses the DMR id's low 16 bits (%s)" % (d["nxdn_id_used"] or "not set")))
    rows.append(("Timeslot", d["slot"] or "-"))
    yn = lambda v: "-" if v is None else ("on" if v else "off")   # noqa: E731
    rows.append(("Frank receive / transmit", "%s / %s" % (yn(d["rx"]), yn(d["tx"]))))
    rows.append(("Settings blocks", "v1 %s, extension %s, favourites %s" % (d["v1"], d["ext"], d["fav_state"])))
    rows.append(("Favourites", "%d" % len(d["favourites"])))
    lines = ["%-26s %s" % r for r in rows]
    lines += ["  %d  %s" % (i + 1, x["row"]) for i, x in enumerate(d["favourites"])]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("port", help="COM13, or host:port of a tools/catbridge.py")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    import fkcat
    r = fkcat.Radio(a.port)
    try:
        d = read_radio(r)
    except ReadError as e:
        print("%s: %s" % (e.kind, e), file=sys.stderr)
        return 1
    finally:
        r.close()
    print(json.dumps(d, indent=1) if a.json else describe(d))
    return 0


if __name__ == "__main__":
    sys.exit(main())
