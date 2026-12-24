#!/usr/bin/env python3
"""fvwrite.py - the install wizard's step 6 over USB: write the user's call sign, ids and favourites into the radio
with FK P compare-and-swap, and step 8's check (docs/WIZARD.md, W4).

    fvwrite.py PORT --call N0CALL --dmr-id 3112345 [--nxdn-id 1234] [--p25-id N] [--slot 2] [--cc 1] [--memo M]
               [--entry 1-6] [--fav MODE:VALUE[:LABEL]]... [--no-favs]            plan, show old -> new, ask, write
    fvwrite.py PORT ... --dry-run                                                  plan and show it; writes nothing
    fvwrite.py PORT ... --check                                                    step 8 only: read and compare

WHAT IT WRITES. Exactly the (store offset, byte) steps tools/fvd74.py plan() makes for a .d74 file - the same
function, run on the bytes read from the radio instead of a file - so the file route and the USB route cannot
disagree about a single byte or its order (docs/WIZARD.md "The order a write must take": Frank blocks version byte
FF first, data, check, version last; favourites magic cleared first, written last; Menu 610 entry bytes first, the
selection byte last).

HOW. A write is three phases, and the page runs them the same way (web/py/fvradio.py):

  plan()     reads 0x002B0.. (Menu 610) and 0x00F00..0x00FFF (favourites, extension, v1 block) with FK G only, under
             tools/fvread.py's READ-ONLY guard, and returns the steps, the snapshot it planned from, and every field
             that will change (old -> new) for the user to confirm;
  execute()  checks the plan is still the plan its snapshot gives, puts the WRITE guard on the link (FK P only to the
             plan's own offsets, plus the reads), RE-READS the whole range and stops before the first write if any
             byte differs from the snapshot (two writers: the radio's own menu, another program), then sends each step
             as `FK P<off><cc><nn>` where cc is the byte the radio must hold now - the snapshot with the earlier steps
             applied, never a fresh read, so a byte another writer changed is a REFUSAL, not an overwrite. A step whose
             byte already holds its value is skipped (nothing sent). The reply carries the byte as the radio read it
             back; a lost reply is resolved by reading the byte (FK G). It stops at the first refusal, failure or
             mismatch, re-reads the range and says what state the radio is in and how to recover. At the end it
             re-reads the whole range and compares every byte with what it should be.
  check()    step 8: tools/fvread.py's read (read-only guard), compared field by field with the entered values.

THE GUARD. tools/fvread.py's READ_ONLY list stays the default for every other use. A write session gets a second
guard, WritePort: every line must be an allowed read, or `FK P` to an offset in the set the plan computed - and that
set must lie inside REGIONS (the W1 store map), or the guard refuses to be built. FK A/T/K (transmit), FK N, FK Y/U
(keys), MD/FV/... set commands and FK P anywhere else are refused before a byte leaves. web/writeguard.js is the
same rule as the last gate before the port in the browser; tests/test_fvwrite.py holds the two equal.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fvd74  # noqa: E402
import fvfav  # noqa: E402
import fvmenu  # noqa: E402
import fvread  # noqa: E402

# The only store ranges the wizard writes (docs/WIZARD.md, W1 store map): Menu 610 (selection + six 12-byte entries),
# and favourites + extension + v1 block. web/writeguard.js carries the same numbers.
REGIONS = ((0x002B0, 73), (0x00F00, 0x100))
# The one write command a write session may send, offset group 1. web/writeguard.js carries the same string.
WRITE_ONE = "FK P([0-9A-F]{5})([0-9A-F]{2})([0-9A-F]{2})"
_WRITE = re.compile(WRITE_ONE)
IMG_LEN = 0x1000                               # every region lies below this; the image is a sparse store prefix

RECOVER = ("To finish: leave the radio on its main screen, close anything else that uses its USB port, and press "
           "Write over USB again. It reads the radio afresh and writes only what is still different. "
           "To put the radio back exactly as it was: Menu 810, pick the backup you saved with Menu 800 in step 2, "
           "and the radio restarts with it.")


def in_regions(off):
    return any(a <= off < a + n for a, n in REGIONS)


class WritePort:
    """Wraps a transport for ONE write session. write() passes an allowed read (fvread.READ_ONLY) or `FK P` to an
    offset in `offsets`, and raises fvread.WriteRefused before a byte goes out for anything else."""

    def __init__(self, port, offsets):
        offsets = frozenset(offsets)
        bad = sorted(o for o in offsets if not in_regions(o))
        if bad:
            raise fvread.WriteRefused("the plan writes outside the wizard's settings (%s): refused, nothing sent"
                                      % ", ".join("0x%05X" % o for o in bad[:4]))
        object.__setattr__(self, "_port", port)
        object.__setattr__(self, "offsets", offsets)
        object.__setattr__(self, "sent", [])

    def allowed(self, line):
        if fvread.allowed(line):
            return True
        m = _WRITE.fullmatch(line)
        return bool(m) and int(m.group(1), 16) in self.offsets

    def write(self, b):
        text = b.decode("latin-1") if isinstance(b, (bytes, bytearray)) else str(b)
        lines = text.split("\r")
        if lines[-1]:
            raise fvread.WriteRefused("unterminated command %r: refused, nothing sent" % lines[-1])
        for line in lines[:-1]:
            if not self.allowed(line):
                raise fvread.WriteRefused("%r is not a read or a planned store write: refused, nothing sent" % line)
        self.sent.append(bytes(b))
        return self._port.write(b)

    def __getattr__(self, name):
        return getattr(self._port, name)

    def __setattr__(self, name, value):
        setattr(self._port, name, value)


# ---- channel writes (wizard step 7, docs/CHANNELS_IMPORT.md section 5) ------------------------------------------
# A separate session from the FK P one. web/writeguard.js carries the same three constants (channelGuard).
CHANNEL_READ = "ME ([0-9]{3})"
CHANNEL_WRITE = "ME ([0-9]{3}),([^\\r]*)"
CHANNEL_MIN_FIELDS = 21
_CH_READ = re.compile(CHANNEL_READ)
_CH_WRITE = re.compile(CHANNEL_WRITE)


class ChannelPort(WritePort):
    """Wraps a transport for ONE channel write session, built from the plan's exact `ME nnn,...` lines. write()
    passes an allowed read, `ME nnn` for a planned number, or the planned line itself; everything else (FK P
    included) raises fvread.WriteRefused before a byte goes out."""

    def __init__(self, port, lines):
        planned = {}
        for line in lines:
            m = _CH_WRITE.fullmatch(line)
            if not m:
                raise fvread.WriteRefused("%r is not a channel write: refused, nothing sent" % (line,))
            n = int(m.group(1))
            if len(m.group(2).split(",")) < CHANNEL_MIN_FIELDS:
                raise fvread.WriteRefused("the plan's line for channel %03d is too short to be a whole channel: "
                                          "refused, nothing sent" % n)
            if n in planned:
                raise fvread.WriteRefused("channel %03d is planned twice: refused, nothing sent" % n)
            planned[n] = line
        object.__setattr__(self, "_port", port)
        object.__setattr__(self, "offsets", frozenset())
        object.__setattr__(self, "channels", planned)
        object.__setattr__(self, "sent", [])

    def allowed(self, line):
        if fvread.allowed(line):
            return True
        m = _CH_READ.fullmatch(line)
        if m:
            return int(m.group(1)) in self.channels
        m = _CH_WRITE.fullmatch(line)
        return bool(m) and self.channels.get(int(m.group(1))) == line


def channel_guard(radio, lines):
    """Put the channel-session guard between a fkcat.Radio and its transport (replacing any other guard)."""
    port = radio.s
    while isinstance(port, (fvread.ReadOnlyPort, WritePort)):
        port = port._port
    radio.s = ChannelPort(port, lines)
    return radio


def write_guard(radio, offsets):
    """Put the write-session guard between a fkcat.Radio and its transport (replacing a read-only one)."""
    port = radio.s
    while isinstance(port, (fvread.ReadOnlyPort, WritePort)):
        port = port._port
    radio.s = WritePort(port, offsets)
    return radio


# ------------------------------------------------------------------------------------------------ reading

def snapshot(st):
    """{offset: bytes} of every region, read with FK G."""
    return {a: st.read(a, n) for a, n in REGIONS}


def image(snap):
    """A sparse store prefix holding the regions, for fvd74.plan / decode (which only look inside them)."""
    img = bytearray(IMG_LEN)
    for a, b in snap.items():
        img[a:a + len(b)] = b
    return img


def _snap_json(snap):
    return {"%05X" % a: b.hex().upper() for a, b in snap.items()}


def _snap_from_json(j):
    snap = {int(k, 16): bytes.fromhex(v) for k, v in j.items()}
    if sorted((a, len(b)) for a, b in snap.items()) != sorted(REGIONS):
        raise ValueError("the plan's snapshot does not cover the wizard's regions")
    return snap


# ------------------------------------------------------------------------------------------------ the plan

def _fmt(v, none="-"):
    return none if v is None or v == "" else str(v)


def _onoff(v):
    return "-" if v is None else ("on" if v else "off")


def describe_fields(d):
    """{label: text} of what the radio reads for the wizard's fields (fvd74.decode of an image)."""
    mc = d["mycall"]
    out = {"Menu 610 entry in use": _fmt(mc["selected"], "out of range")}
    for k, e in enumerate(mc["entries"]):
        out["Menu 610 entry %d call sign" % (k + 1)] = e["call"] or "(blank)"
        out["Menu 610 entry %d memo" % (k + 1)] = e["memo"] or "(none)"
    blk = {"valid": "valid", "absent": "never saved", "bad": "fails its check", "foreign": "not Frank's"}
    out["Frank settings block"] = blk[d["v1"]]
    out["DMR id (650)"] = _fmt(d["dmr_id"], "not set")
    out["DMR timeslot (653)"] = _fmt(d["slot"])
    out["Frank receive"] = _onoff(d["rx"])
    out["Frank transmit (654)"] = _onoff(d["tx"])
    out["Frank extension"] = blk[d["ext"]]
    out["P25 id (660)"] = _fmt(d["p25_id"], "uses the DMR id")
    out["NXDN id (670)"] = _fmt(d["nxdn_id"], "none")
    out["DMR colour code (652)"] = _fmt(d["cc"])
    out["Favourites"] = " / ".join(f["row"] for f in d["favourites"]) or "none"
    return out


def changes(before, after):
    """[{field, old, new}] for every field that differs between two images."""
    a, b = describe_fields(fvd74.decode(bytes(before))), describe_fields(fvd74.decode(bytes(after)))
    return [{"field": k, "old": a[k], "new": b[k]} for k in a if a[k] != b[k]]


def make_plan(snap, raw):
    """The plan for these values against this snapshot. Raises ValueError (bad values) or fvd74.BadFile (the
    radio's bytes at Frank's offsets are not Frank's)."""
    v = fvd74.values(raw)
    img = image(snap)
    steps, notes, v = fvd74.plan(lambda off, n: bytes(img[off:off + n]), v)
    bad = [off for off, _ in steps if not in_regions(off)]
    if bad:
        raise RuntimeError("the plan steps outside the wizard's regions: %s" % bad)
    after = bytearray(img)
    for off, b in steps:
        after[off] = b
    exp = fvd74.expected(v)
    wrong = fvd74.readback(fvd74.decode(bytes(after)), exp)
    if wrong:
        raise RuntimeError("the plan would not read back as entered: " + "; ".join(wrong))
    return {"steps": [[off, b] for off, b in steps], "offsets": sorted(set(off for off, _ in steps)),
            "changes": changes(img, after), "notes": notes, "entry": v["entry"], "memo": v["memo"],
            "snapshot": _snap_json(snap), "raw": raw}


def plan(r, raw):
    """Read the radio (READ-ONLY guard) and plan. Returns the plan dict (JSON-able)."""
    fvread.guard(r)
    fvread.hello(r)
    return make_plan(snapshot(fvmenu.Store(r)), raw)


# ------------------------------------------------------------------------------------------------ the write

def radio_state(img):
    """What the radio does with the bytes it now holds, for the user, as a list of lines."""
    d = fvd74.decode(bytes(img))
    mc = d["mycall"]
    out = []
    if mc["selected"]:
        out.append("Menu 610: entry %d in use, call sign %s%s" % (mc["selected"], mc["call"] or "(blank)",
                                                                   " /" + mc["memo"] if mc["memo"] else ""))
    else:
        out.append("Menu 610: the selection byte is out of range")
    out.append({"valid": "Frank settings block: valid (DMR id %s, timeslot %s, receive %s, transmit %s)"
                % (_fmt(d["dmr_id"], "not set"), d["slot"], _onoff(d["rx"]), _onoff(d["tx"])),
                "bad": "Frank settings block: incomplete, so the radio reads it as receive on, transmit OFF "
                       "(Frank will not transmit)",
                "absent": "Frank settings block: never saved (Frank's built-in defaults)",
                "foreign": "Frank settings block: not Frank's bytes"}[d["v1"]])
    out.append({"valid": "Frank extension: valid (P25 id %s, NXDN id %s, colour code %s)"
                % (_fmt(d["p25_id"], "= DMR id"), _fmt(d["nxdn_id"], "none"), _fmt(d["cc"])),
                "bad": "Frank extension: incomplete, so the radio ignores it (no P25 / NXDN ids, colour code default)",
                "absent": "Frank extension: never saved (the radio uses its defaults)",
                "foreign": "Frank extension: not Frank's bytes"}[d["ext"]])
    out.append({"valid": "Favourites: %d saved" % len(d["favourites"]),
                "absent": "Favourites: none saved",
                "bad": "Favourites: incomplete, so the radio shows none"}[d["fav_state"]])
    return out


def _fail(kind, message, at, done, total, skipped, st, expect, log):
    """A stop: re-read the range (if the link still answers) and say what the radio now holds."""
    state, now = None, None
    try:
        now = image(snapshot(st))
        state = radio_state(now)
    except Exception as e:                         # the link itself may be what failed
        state = ["The radio could not be read after the stop (%s). Assume the settings are partly written." % e]
    if now is not None:
        diffs = [i for a, n in REGIONS for i in range(a, a + n) if now[i] != expect[i]]
    else:
        diffs = None
    return {"ok": False, "kind": kind, "message": message, "at": at, "written": done, "total": total,
            "skipped": skipped, "state": state, "recovery": RECOVER, "unexpected": diffs, "log": log}


def execute(r, the_plan, progress=None):
    """Carry out a plan made by plan() / make_plan(). Returns a result dict (ok, kind, message, written, ...)."""
    snap = _snap_from_json(the_plan["snapshot"])
    again = make_plan(snap, the_plan["raw"])
    if again["steps"] != [list(s) for s in the_plan["steps"]]:
        return {"ok": False, "kind": "bad_plan", "written": 0, "total": len(the_plan["steps"]), "skipped": 0,
                "message": "The plan does not match the values and the radio it was made from. Nothing was written.",
                "state": None, "recovery": "", "log": [], "at": None, "unexpected": None}
    steps = [(int(o), int(b)) for o, b in the_plan["steps"]]
    write_guard(r, [o for o, _ in steps])
    st = fvmenu.Store(r)
    img = image(snap)
    expect = bytearray(img)
    for off, b in steps:
        expect[off] = b
    total, done, skipped, log = len(steps), 0, 0, []

    # two writers: the whole range must still be what the plan was made from
    fvread.hello(r)
    now = image(snapshot(st))
    moved = [i for a, n in REGIONS for i in range(a, a + n) if now[i] != img[i]]
    if moved:
        return {"ok": False, "kind": "changed_before", "written": 0, "total": total, "skipped": 0, "at": None,
                "message": "The radio's settings changed after the plan was made (%d byte(s), first at 0x%05X). "
                           "Something else wrote to it: the radio's own menu, or another program. Nothing was "
                           "written." % (len(moved), moved[0]),
                "state": radio_state(now), "recovery": RECOVER, "unexpected": moved, "log": log}

    for i, (off, v) in enumerate(steps):
        cc = img[off]
        if progress:
            progress(i, total, off)
        if cc == v:                                  # already holds it (e.g. a version byte already FF)
            skipped += 1
            log.append("%05X = %02X  already" % (off, v))
            continue
        cmd = "FK P%05X%02X%02X" % (off, cc, v)
        ans = r.ask(cmd, want="FK P%05X" % off)
        got = fvmenu.parse_put(ans, off)
        at = {"step": i + 1, "offset": "0x%05X" % off, "was": "%02X" % cc, "want": "%02X" % v}
        if got is None:                              # the reply was lost: the byte itself says what happened
            back = st.read(off, 1)[0]
            at["now"] = "%02X" % back
            if back != v:
                log.append("%05X <- %02X  no reply, byte %02X" % (off, v, back))
                return _fail("no_answer" if back == cc else "refused",
                             "Step %d of %d (store 0x%05X): the radio did not answer and the byte is %02X, not %02X. "
                             "Stopped." % (i + 1, total, off, back, v), at, done, total, skipped, st, expect, log)
            status = "R"
        else:
            cur, status, _rc = got
            at["now"] = "%02X" % cur
            if cur != v:
                log.append("%05X <- %02X  %s, byte %02X" % (off, v, status, cur))
                if status == "C":
                    msg = ("Step %d of %d (store 0x%05X): REFUSED. The radio holds %02X there, not the %02X this "
                           "write was planned on, so something else changed it while the page was writing. "
                           "Stopped; the byte was not touched." % (i + 1, total, off, cur, cc))
                    return _fail("refused", msg, at, done, total, skipped, st, expect, log)
                msg = ("Step %d of %d (store 0x%05X): the radio could not store the byte (status %s, it still reads "
                       "%02X). Stopped." % (i + 1, total, off, status, cur))
                return _fail("failed", msg, at, done, total, skipped, st, expect, log)
            # status 0, or C with the byte already right: an earlier try landed and its reply was lost
        img[off] = v
        done += 1
        log.append("%05X <- %02X  %s" % (off, v, status))
    if progress:
        progress(total, total, None)

    final = image(snapshot(st))
    wrong = [i for a, n in REGIONS for i in range(a, a + n) if final[i] != expect[i]]
    if wrong:
        return {"ok": False, "kind": "mismatch", "written": done, "total": total, "skipped": skipped, "at": None,
                "message": "Every write was accepted, but reading the whole range back, %d byte(s) are not what was "
                           "written (first at 0x%05X). Something else is writing to the radio." % (len(wrong), wrong[0]),
                "state": radio_state(final), "recovery": RECOVER, "unexpected": wrong, "log": log}
    return {"ok": True, "kind": "done", "written": done, "total": total, "skipped": skipped, "at": None,
            "message": "%d byte(s) written and read back%s; the whole range re-read matches."
                       % (done, (", %d already right" % skipped) if skipped else ""),
            "state": radio_state(final), "recovery": "", "unexpected": [], "log": log}


# ------------------------------------------------------------------------------------------------ step 8

def check(d, raw):
    """Step 8: [{field, want, got, ok}] comparing fvread.read_radio's dict with the entered values."""
    v = fvd74.values(raw)
    mc = d["mycall"]
    rows = []

    def row(field, want, got):
        rows.append({"field": field, "want": _fmt(want), "got": _fmt(got), "ok": want == got})

    row("Menu 610 call sign (entry in use)", v["call"], mc["call"])
    if v["entry"] is not None:
        row("Menu 610 entry in use", v["entry"], mc["selected"])
    if v["memo"] is not None:
        row("Menu 610 memo", v["memo"], mc["memo"])
    row("Frank settings block", "valid", d["v1"])
    row("DMR id (650)", v["dmr_id"], d["dmr_id"])
    row("DMR timeslot (653)", v["slot"], d["slot"])
    row("Frank receive", "on", _onoff(d["rx"]))
    row("Frank transmit (654)", "on", _onoff(d["tx"]))
    if v["p25_id"] is not None or v["nxdn_id"] is not None or v["cc"] is not None or d["ext"] != "absent":
        row("Frank extension", "valid", d["ext"])
        row("P25 id (660)", _fmt(v["p25_id"], "uses the DMR id"), _fmt(d["p25_id"], "uses the DMR id"))
    if v["nxdn_id"] is not None:
        row("NXDN id (670)", v["nxdn_id"], d["nxdn_id"])
    if v["cc"] is not None:
        row("DMR colour code (652)", v["cc"], d.get("cc"))
    if v["favourites"] is not None:
        want = [[f.mode, f.dest(), f.label] for f in v["favourites"]]
        got = [[f["mode"], f["dest"], f["label"]] for f in d["favourites"]]
        rows.append({"field": "Favourites", "want": " / ".join(f.row() for f in v["favourites"]) or "none",
                     "got": " / ".join(f["row"] for f in d["favourites"]) or "none", "ok": want == got})
    return rows


def read_and_check(r, raw):
    """fvread.read_radio (read-only guard) + check(). Returns (radio dict, rows)."""
    d = fvread.read_radio(r)
    return d, check(d, raw)


# ------------------------------------------------------------------------------------------------ command line

def show_plan(p, out=print):
    out("# %d byte(s) to write, %d field(s) change" % (len(p["steps"]), len(p["changes"])))
    for c in p["changes"]:
        out("  %-34s %s  ->  %s" % (c["field"], c["old"], c["new"]))
    for n in p["notes"]:
        out("  note: " + n)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("port", help="COM13, or host:port of a tools/catbridge.py / the emulator's CAT socket")
    ap.add_argument("--call", required=True)
    ap.add_argument("--memo")
    ap.add_argument("--entry", type=int)
    ap.add_argument("--dmr-id", dest="dmr_id", required=True)
    ap.add_argument("--p25-id", dest="p25_id")
    ap.add_argument("--nxdn-id", dest="nxdn_id")
    ap.add_argument("--slot", type=int, default=2)
    ap.add_argument("--cc")
    ap.add_argument("--fav", action="append", type=fvd74.fav_arg)
    ap.add_argument("--no-favs", action="store_true", help="clear the favourites")
    ap.add_argument("--dry-run", action="store_true", help="plan and show old -> new; write nothing")
    ap.add_argument("--check", action="store_true", help="step 8 only: read and compare; write nothing")
    ap.add_argument("--yes", action="store_true", help="do not ask before writing")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    raw = {"call": a.call, "memo": a.memo, "entry": a.entry, "dmr_id": a.dmr_id, "p25_id": a.p25_id,
           "nxdn_id": a.nxdn_id, "slot": a.slot, "cc": a.cc, "favourites": [] if a.no_favs else a.fav}
    import fkcat
    r = fkcat.Radio(a.port)
    try:
        r.drain()
        if a.check:
            _, rows = read_and_check(r, raw)
            for x in rows:
                print("%-4s %-34s want %-20s radio %s" % ("PASS" if x["ok"] else "FAIL", x["field"], x["want"],
                                                          x["got"]))
            return 0 if all(x["ok"] for x in rows) else 1
        p = plan(r, raw)
        show_plan(p)
        if a.dry_run or not p["steps"]:
            print("# dry run: nothing written" if a.dry_run else "# nothing to write: the radio already holds it")
            return 0
        if not a.yes and input("write these %d byte(s)? type yes: " % len(p["steps"])).strip() != "yes":
            print("# not written")
            return 1
        res = execute(r, p, lambda i, n, off: sys.stderr.write("\r  %d / %d" % (i, n)))
        sys.stderr.write("\n")
        print(json.dumps(res, indent=1) if a.json else res["message"])
        if not res["ok"]:
            for line in res["state"] or []:
                print("  " + line)
            print(res["recovery"])
            return 1
        r.s = r.s._port                             # drop the write guard: step 8 reads under the read-only one
        _, rows = read_and_check(r, raw)
        bad = [x for x in rows if not x["ok"]]
        print("# step 8: %d of %d rows pass" % (len(rows) - len(bad), len(rows)))
        for x in bad:
            print("  FAIL %s: want %s, radio %s" % (x["field"], x["want"], x["got"]))
        return 1 if bad else 0
    except (ValueError, fvd74.BadFile, fvread.ReadError) as e:
        print("fvwrite: %s" % e, file=sys.stderr)
        return 2
    finally:
        r.close()


if __name__ == "__main__":
    sys.exit(main())
