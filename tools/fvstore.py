#!/usr/bin/env python3
"""fvstore.py - memory channels and group names written straight into the settings store over USB with Frank's
own CAT commands (FK G read, FK P one-byte compare-and-swap through Kenwood's journaled kw_set_write; arm/patch/
fv_cat.c). The stock ME write cannot set RPT1/RPT2, the name or the group (docs/CHANNELS_IMPORT.md 5a); clone
mode is abandoned (5b). This reaches every field.

    fvstore.py dump PORT out.bin [--range A-B[,A-B..]] [--channels A-B] [--groups] [--once]
    fvstore.py edit cur.bin new.bin [--chirp F.csv] [--frank F.csv --frank-first N --frank-group G]
                    [--group G] [--group-name NAME] [--groups-from IMAGE.d74] [--first N]
    fvstore.py plan cur.bin new.bin plan.json --allow-channels A-B [--allow-groups g,..]
    fvstore.py apply PORT plan.json [--go]          dry run without --go
    fvstore.py revert PORT plan.json [--go]

IMAGES. A store image is always 0x50000 bytes (a .d74 / clone image, 0x50100, is read with its 0x100 header
dropped). A dump of part of the store keeps the unread bytes 0 and names what WAS read in IMAGE.json
({"ranges": [[a, b], ..], "sha256": ..}); plan refuses any write whose byte was not read.

GUARD. plan refuses a differing byte outside the record (40 B), flag (4 B) and name (16 B) of an allowed channel
and the 16-byte name slot of an allowed group (0-29; Weather, slot 30, never). apply re-checks the same whitelist
and wraps the port so that only FK G and FK P to the plan's own offsets can leave.

ORDER. Per channel: name, record, flag bytes 3..1, flag byte 0 (in use / band) LAST, so a channel never shows as in
use half written; group names after. revert runs the list backwards (flag byte 0 back to FF first).

RESUME. Before the first write apply reads every touched 32-byte window: each byte must hold its plan value `cur`
or already its `new` (done by an earlier run) - anything else is another writer and stops it. Bytes already new
are skipped, so an interrupted run is simply run again; revert works the same from any partial state. Every write
is appended to PLAN.journal (off cur new status time).

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "web", "py"))
import fvchan  # noqa: E402

LEN = fvchan.STORE_LEN
WIN = 32
HDR = fvchan.HEADER_LEN
_G = re.compile(r"FK G([0-9A-F]{5})([0-9A-F]{64})$")
_P = re.compile(r"FK P([0-9A-F]{5})([0-9A-F]{2})([0CE])([0-9A-F]{2})$")
WRITE_RE = re.compile(r"FK P([0-9A-F]{5})([0-9A-F]{2})([0-9A-F]{2})")
READ_RE = re.compile(r"FK G([0-9A-F]{5})|ID|FK")


class Refused(Exception):
    pass


# ---- the whitelist -----------------------------------------------------------------------------------------
def chan_ranges(n):
    return [(fvchan.name_offset(n), fvchan.NAME_LEN), (fvchan.record_offset(n), fvchan.RECORD_LEN),
            (fvchan.flag_offset(n), fvchan.FLAG_LEN)]


def allowed_offsets(channels, groups):
    ok = set()
    for n in channels:
        if not 0 <= n < fvchan.CHANNEL_COUNT:
            raise Refused("channel %d: 0-999" % n)
        for a, ln in chan_ranges(n):
            ok.update(range(a, a + ln))
    for g in groups:
        o = fvchan.group_name_offset(g)            # raises for 30 (Weather) and past it
        ok.update(range(o, o + fvchan.GROUP_NAME_LEN))
    return ok


def parse_span(s):
    a, _, b = s.partition("-")
    a = int(a, 0)
    return a, int(b, 0) if b else a


def channel_dump_ranges(a, b, groups=False):
    """The store windows that hold channels a..b (flags, records, names) and, with groups, the group names."""
    rs = [(fvchan.flag_offset(a), fvchan.flag_offset(b) + fvchan.FLAG_LEN),
          (fvchan.record_offset(a) & ~0xFF, (fvchan.record_offset(b) & ~0xFF) + fvchan.BLOCK_LEN),
          (fvchan.name_offset(a), fvchan.name_offset(b) + fvchan.NAME_LEN)]
    if groups:
        rs.append((fvchan.GROUP_NAME_OFFSET, fvchan.GROUP_NAME_OFFSET + fvchan.GROUP_NAME_LEN * fvchan.GROUP_COUNT))
    return rs


# ---- images ------------------------------------------------------------------------------------------------
def sha(b):
    return hashlib.sha256(bytes(b)).hexdigest()


def as_store(b):
    """A raw store (0x50000) as is; a Menu 800 .d74 (0x50100) or a clone image (store + 0x100 header, CHIRP's is
    0x7A400 long) -> the 0x50000 bytes after the header."""
    if len(b) == LEN:
        return b
    if len(b) >= LEN + HDR:
        return b[HDR:HDR + LEN]
    return b


def load(path):
    """(store bytes, read ranges)."""
    b = as_store(open(path, "rb").read())
    if len(b) != LEN:
        raise Refused("%s: %d bytes, not a store (0x50000) or a .d74 (0x50100)" % (path, len(b)))
    meta = path + ".json"
    ranges = [(0, LEN)]
    if os.path.exists(meta):
        ranges = [tuple(r) for r in json.load(open(meta))["ranges"]]
    return bytearray(b), ranges


def save(path, st, ranges, extra=None):
    with open(path, "wb") as f:
        f.write(bytes(st))
    j = {"ranges": [list(r) for r in ranges], "sha256": sha(st)}
    j.update(extra or {})
    with open(path + ".json", "w") as f:
        json.dump(j, f, indent=1)
    return j["sha256"]


def covered(ranges, off):
    return any(a <= off < b for a, b in ranges)


# ---- the link ----------------------------------------------------------------------------------------------
class StorePort:
    """The transport for one store session: FK G anywhere, FK P only to `offsets`; anything else raises before a
    byte goes out."""

    def __init__(self, port, offsets=()):
        object.__setattr__(self, "_port", port)
        object.__setattr__(self, "offsets", frozenset(offsets))

    def write(self, b):
        text = b.decode("latin-1") if isinstance(b, (bytes, bytearray)) else str(b)
        lines = text.split("\r")
        if lines[-1]:
            raise Refused("unterminated command %r" % lines[-1])
        for line in lines[:-1]:
            m = WRITE_RE.fullmatch(line)
            if READ_RE.fullmatch(line):
                continue
            if not (m and int(m.group(1), 16) in self.offsets):
                raise Refused("%r is not FK G or a planned FK P: refused, nothing sent" % line)
        return self._port.write(b)

    def __getattr__(self, name):
        return getattr(self._port, name)

    def __setattr__(self, name, value):
        setattr(self._port, name, value)


def open_radio(port, offsets=()):
    import fkcat
    if isinstance(port, str):
        r = fkcat.Radio(port, timeout=1.5)
    else:
        r = fkcat.Radio(port)
    r.s = StorePort(r.s, offsets)
    return r


def g_read(r, off, tries=4):
    off = min(off, LEN - WIN)
    for _ in range(tries):
        a = r.ask_fast("FK G%05X" % off)
        m = _G.match(a)
        if m and int(m.group(1), 16) == off:
            return bytes.fromhex(m.group(2))
    raise Refused("FK G%05X: no answer (%r)" % (off, a))


def g_read_sure(r, off, once=False):
    a = g_read(r, off)
    if once:
        return a
    for _ in range(3):
        b = g_read(r, off)
        if a == b:
            return a
        a = b
    raise Refused("FK G%05X: two reads disagree three times" % off)


def p_write(r, off, cc, nn):
    """(st, cur): st '0' ok, 'C' cur != cc (nothing written), 'E' failed, '?' no reply (resolved by a read)."""
    cmd = "FK P%05X%02X%02X" % (off, cc, nn)
    r.s.write((cmd + "\r").encode())               # once: a write is never resent blind
    r.s.flush()
    for _ in range(6):
        line = r.s.read_until(b"\r").decode("latin-1").strip()
        if not line:
            break
        m = _P.match(line)
        if m and int(m.group(1), 16) == off:
            return m.group(3), int(m.group(2), 16)
    w = min(off, LEN - WIN)
    return "?", g_read(r, w)[off - w]


# ---- dump --------------------------------------------------------------------------------------------------
def dump(r, ranges, once=False, log=print):
    st = bytearray(LEN)
    total = sum((b - a + WIN - 1) // WIN for a, b in ranges)
    k, t0 = 0, time.time()
    for a, b in ranges:
        off = a
        while off < b:
            o = min(off, LEN - WIN)
            st[o:o + WIN] = g_read_sure(r, o, once)
            off += WIN
            k += 1
            if k % 100 == 0:
                log("dump %d/%d windows, %.1f s" % (k, total, time.time() - t0))
    return st, time.time() - t0, k


# ---- plan --------------------------------------------------------------------------------------------------
def write_order(offs):
    """Channel by channel: name, record, flag 3..1, flag 0 last; then group names."""
    def key(off):
        if fvchan.FLAGS_OFFSET <= off < fvchan.FLAGS_OFFSET + fvchan.FLAG_LEN * fvchan.CHANNEL_COUNT:
            n, i = divmod(off - fvchan.FLAGS_OFFSET, fvchan.FLAG_LEN)
            return (0, n, 2, 3 - i if i else 99)        # flag 3,2,1 then 0 last
        if fvchan.NAME_OFFSET <= off < fvchan.NAME_OFFSET + fvchan.NAME_LEN * fvchan.CHANNEL_COUNT:
            n, i = divmod(off - fvchan.NAME_OFFSET, fvchan.NAME_LEN)
            return (0, n, 0, i)
        if fvchan.RECORD_OFFSET <= off < fvchan.GROUP_NAME_OFFSET and off < fvchan.NAME_OFFSET:
            blk, rest = divmod(off - fvchan.RECORD_OFFSET, fvchan.BLOCK_LEN)
            j, i = divmod(rest, fvchan.RECORD_LEN)
            return (0, blk * fvchan.RECORDS_PER_BLOCK + j, 1, i)
        return (1, off, 0, 0)
    return sorted(offs, key=key)


def make_plan(cur, cur_ranges, new, channels, groups):
    ok = allowed_offsets(channels, groups)
    diff = [i for i in range(LEN) if cur[i] != new[i]]
    bad = [i for i in diff if i not in ok]
    if bad:
        raise Refused("%d differing byte(s) outside the allowed channels/groups, first %s: refused"
                      % (len(bad), ", ".join("0x%05X" % i for i in bad[:6])))
    unread = [i for i in diff if not covered(cur_ranges, i)]
    if unread:
        raise Refused("%d write(s) to bytes the dump did not read, first 0x%05X" % (len(unread), unread[0]))
    writes = [[o, cur[o], new[o]] for o in write_order(diff)]
    return {"tool": "fvstore plan", "channels": [min(channels), max(channels)] if channels else None,
            "groups": sorted(groups), "cur_sha256": sha(cur), "new_sha256": sha(new), "writes": writes}


def plan_channels(p):
    return range(p["channels"][0], p["channels"][1] + 1) if p["channels"] else ()


# ---- apply / revert ----------------------------------------------------------------------------------------
def run_writes(r, writes, journal, go=False, log=print, verify=True, progress=None, stop=None):
    """writes: [(off, from, to)]. Returns a dict with counts and the verdict. progress(k, n) after each byte;
    stop() is asked before each byte: true ends the run there (the journal holds every byte sent, the write order
    keeps each channel unused until its flag byte 0), {"stopped": True, "ok": None}; run it again to continue."""
    wins = sorted({min(o - o % WIN, LEN - WIN) for o, _, _ in writes})
    have = {}
    for w in wins:
        for i, b in enumerate(g_read_sure(r, w)):
            have[w + i] = b
    todo, bad = [], []
    for o, a, b in writes:
        if have[o] == b:
            continue
        if have[o] != a:
            bad.append((o, have[o], a, b))
        todo.append((o, a, b))
    if bad:
        o, h, a, b = bad[0]
        raise Refused("%d byte(s) hold neither the plan's old nor new value (another writer?), first 0x%05X holds "
                      "%02X, plan %02X -> %02X: nothing written" % (len(bad), o, h, a, b))
    log("%d write(s) planned, %d already done, %d to send" % (len(writes), len(writes) - len(todo), len(todo)))
    if not go:
        for o, a, b in todo[:20]:
            log("  FK P%05X%02X%02X" % (o, a, b))
        if len(todo) > 20:
            log("  ... %d more" % (len(todo) - 20))
        log("dry run: nothing sent (add --go)")
        return {"sent": 0, "todo": len(todo), "ok": None}
    t0, sent, lost = time.time(), 0, 0
    with open(journal, "a") as jf:
        for k, (o, a, b) in enumerate(todo, 1):
            if stop and stop():
                dt = time.time() - t0
                log("stopped by the user after %d of %d write(s)" % (k - 1, len(todo)))
                return {"sent": sent, "lost": lost, "seconds": dt, "per_write": dt / sent if sent else 0,
                        "stopped": True, "done": k - 1, "todo": len(todo), "ok": None}
            for attempt in range(3):
                st, cur = p_write(r, o, a, b)
                sent += 1
                jf.write("%05X %02X %02X %s %.3f\n" % (o, a, b, st, time.time()))
                jf.flush()
                if cur == b and st in "?C":                # lost reply / an earlier copy landed: the byte is new
                    st = "0"
                if not (st == "?" and cur == a):          # a lost command (byte untouched) is resent: the CAS
                    break                                  # makes a late duplicate harmless
                lost += 1
            if st != "0":
                raise Refused("FK P%05X%02X%02X -> %s (radio holds %02X) at write %d of %d: stopped. Run the same "
                              "command again to continue, or revert." % (o, a, b, st, cur, k, len(todo)))
            if progress:
                progress(k, len(todo))
            if k % 100 == 0:
                log("write %d/%d, %.1f s (%.3f s each)" % (k, len(todo), time.time() - t0, (time.time() - t0) / k))
    dt = time.time() - t0
    res = {"sent": sent, "lost": lost, "seconds": dt, "per_write": dt / sent if sent else 0, "done": len(todo),
           "todo": len(todo)}
    if verify:
        mism = []
        for w in wins:
            got = g_read_sure(r, w)
            for i, x in enumerate(got):
                for o, _, b in writes:
                    if o == w + i and x != b:
                        mism.append(o)
        res["ok"] = not mism
        res["mismatch"] = mism[:20]
        log("verify: %d window(s) read back, %s" % (len(wins), "all match" if not mism else
                                                    "%d byte(s) differ, first 0x%05X" % (len(mism), mism[0])))
    return res


def guarded(port, p):
    ok = allowed_offsets(plan_channels(p), p["groups"])
    offs = {o for o, _, _ in p["writes"]}
    if not offs <= ok:
        raise Refused("the plan writes outside its own allowed channels/groups: refused")
    return open_radio(port, offs)


def apply(port, p, journal, go=False, log=print, revert=False, progress=None, stop=None):
    r = guarded(port, p)                           # a port name or a transport: always behind the plan's guard
    w = [(o, a, b) for o, a, b in p["writes"]]
    if revert:
        w = [(o, b, a) for o, a, b in reversed(w)]
    return run_writes(r, w, journal, go, log, progress=progress, stop=stop)


# ---- edit --------------------------------------------------------------------------------------------------
def _rows(text):
    return list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))


def _call8(s):
    return (s or "").encode("ascii")[:8].ljust(8, b"\x00")


def _shift_tx(rx, shift, off):
    return rx + off if shift == "+" else rx - off if shift == "-" else rx


def chirp_chans(text):
    """[(location, Chan, (ur, rpt1, rpt2) or None)] from a CHIRP TH-D74 CSV."""
    rows = _rows(text)
    out = []
    for r in rows:
        if not (r.get("Location") or "").strip():
            continue
        mode = (r.get("Mode") or "FM").strip().upper()
        one = io.StringIO()
        w = csv.DictWriter(one, list(r.keys()))
        w.writeheader()
        w.writerow(dict(r, Mode="FM" if mode == "DV" else mode))
        c = fvchan.parse_chirp(one.getvalue(), "chirp")[0]
        c.name = (r.get("Name") or "").strip()
        route = None
        if mode == "DV":
            route = ((r.get("URCALL") or "CQCQCQ").strip() or "CQCQCQ", (r.get("RPT1CALL") or "").strip() or "DIRECT",
                     (r.get("RPT2CALL") or "").strip() or "DIRECT")
            c.tone_tx = c.tone_rx = None
        fvchan.check(c)
        out.append((int(r["Location"]), c, route))
    return out


def frank_chans(text):
    out = []
    for i, r in enumerate(_rows(text)):
        rx = int(round(float(r["Frequency"]) * 1e6))
        sh = (r.get("Shift") or "").strip()
        off = int(round(float(r.get("Offset") or 0) * 1e6))
        c = fvchan.Chan(name=(r.get("Name") or "").strip(), rx_hz=rx, tx_hz=_shift_tx(rx, sh, off), mode="FM",
                        source="frank:%d" % (i + 2), zone=(r.get("Group") or "").strip())
        route = (r.get("Route") or "").strip()
        dest = (r.get("Destination") or "").strip() or "CQCQCQ"
        if not route or len(route) > 8 or len(dest) > 8:
            raise Refused("Frank row %d: route %r / destination %r: 1-8 characters" % (i + 2, route, dest))
        fvchan.check(c)
        out.append((i, c, (dest, route, fvchan.FRANK_MARK)))
    return out


def record_for(c, route):
    rec = bytearray(fvchan.build_record(c))
    if route:
        rec[fvchan.R_MODE] = fvchan.MODE_BYTE["DMR"]       # DV, narrow (measured ch.44)
        rec[fvchan.R_TONEFLAGS] &= 0x03                    # no tone on a digital channel, keep the shift
        ur, r1, r2 = route
        rec[fvchan.R_UR:fvchan.R_UR + 8] = _call8(ur)
        rec[fvchan.R_RPT1:fvchan.R_RPT1 + 8] = _call8(r1)
        rec[fvchan.R_RPT2:fvchan.R_RPT2 + 8] = _call8(r2)
    return bytes(rec)


def put_channel(st, n, c, route, group):
    rec = record_for(c, route)
    st[fvchan.record_offset(n):fvchan.record_offset(n) + fvchan.RECORD_LEN] = rec
    st[fvchan.flag_offset(n):fvchan.flag_offset(n) + fvchan.FLAG_LEN] = bytes([fvchan.band_index(c.rx_hz), 0,
                                                                                group, 0xFF])
    st[fvchan.name_offset(n):fvchan.name_offset(n) + fvchan.NAME_LEN] = \
        fvchan.radio_name(c).encode("ascii").ljust(fvchan.NAME_LEN, b"\x00")


def put_group_name(st, g, name):
    o = fvchan.group_name_offset(g)
    txt = fvchan.group_name_fit(name)[0]
    st[o:o + fvchan.GROUP_NAME_LEN] = txt.encode("ascii").ljust(fvchan.GROUP_NAME_LEN, b"\x00")


def image_groups(img):
    """From a CHIRP / Menu 800 image (store + 0x100 header): ({g: name}, {channel: group} for used channels,
    {channel: rx_hz})."""
    st = as_store(img)
    names = {g: st[fvchan.group_name_offset(g):fvchan.group_name_offset(g) + 16].split(b"\0")[0]
             .decode("latin-1").replace("\xff", "") for g in range(fvchan.GROUP_COUNT)}
    grp, freq, nm = {}, {}, {}
    for n in range(fvchan.CHANNEL_COUNT):
        f = st[fvchan.flag_offset(n):fvchan.flag_offset(n) + 4]
        if f[0] != fvchan.EMPTY:
            grp[n] = f[2]
            freq[n] = int.from_bytes(st[fvchan.record_offset(n):fvchan.record_offset(n) + 4], "little")
            nm[n] = st[fvchan.name_offset(n):fvchan.name_offset(n) + 16].split(b"\0")[0].decode("latin-1").strip()
    image_groups.names = nm
    return names, grp, freq


def image_group_of(loc, c, ggrp, gfreq):
    """The image's group for CSV row `loc`: same number and frequency; else the one image channel with the same
    frequency and name; else the one with the same frequency; else None."""
    if gfreq.get(loc) == c.rx_hz:
        return ggrp[loc], "number"
    nm = getattr(image_groups, "names", {})
    same = [n for n, f in gfreq.items() if f == c.rx_hz]
    named = [n for n in same if nm.get(n, "").upper() == fvchan.radio_name(c).strip().upper()]
    for cand, how in ((named, "frequency+name"), (same, "frequency")):
        if len({ggrp[n] for n in cand}) == 1:
            return ggrp[cand[0]], how
    return None, "no match"


def edit(cur, chirp=None, frank=None, first=0, group=None, group_name=None, frank_first=None, frank_group=None,
         frank_group_name=None, groups_from=None, from_image=None, image_channels=None, log=print):
    """new store from cur. Returns (new, channels touched, groups touched, report lines)."""
    st, chans, groups, rep = bytearray(cur), [], set(), []
    if from_image is not None:
        im = as_store(from_image)
        if len(im) != LEN:
            raise Refused("--from-image: not a store / .d74 / clone image")
        lo, hi = image_channels or (0, fvchan.CHANNEL_COUNT - 1)
        used = 0
        for n in range(lo, hi + 1):                    # record, flags, name of each IN-USE channel: byte-exact.
            if im[fvchan.flag_offset(n)] == fvchan.EMPTY:  # An empty one keeps the radio's own empty bytes (the
                continue                               # image's empties are not the radio's: 41,000 writes for nothing)
            for a, ln in chan_ranges(n):
                st[a:a + ln] = im[a:a + ln]
            chans.append(n)
            used += 1
        for g in range(fvchan.GROUP_COUNT):            # group names 0-29 byte-exact (Weather, 30, never)
            o = fvchan.group_name_offset(g)
            if st[o:o + 16] != im[o:o + 16]:
                st[o:o + 16] = im[o:o + 16]
                groups.add(g)
        rep.append("image: channels %d-%d copied (%d in use), %d group name slot(s) differ" % (lo, hi, used,
                                                                                            len(groups)))
    gnames, ggrp, gfreq = image_groups(groups_from) if groups_from else ({}, {}, {})
    if chirp:
        mism, hows = 0, {}
        for loc, c, route in chirp_chans(chirp):
            if c.errors:
                rep.append("CHIRP %d %s: skipped, %s" % (loc, c.name, c.errors[0]))
                continue
            n = first + loc
            if loc >= fvchan.CHANNEL_COUNT:
                rep.append("CHIRP %d %s: a special channel (1000+), not a memory channel: skipped" % (loc, c.name))
                continue
            if not 0 <= n < fvchan.CHANNEL_COUNT:
                raise Refused("CHIRP row %d lands on channel %d: 0-999" % (loc, n))
            g = group if group is not None else 0
            if group is None and groups_from:
                g, how = image_group_of(loc, c, ggrp, gfreq)
                hows[how] = hows.get(how, 0) + 1
                if g is None:
                    g = 0
                    mism += 1
                    rep.append("CHIRP %d %s: no channel in the image matches, group 0" % (loc, c.name))
            put_channel(st, n, c, route, g)
            chans.append(n)
            groups.add(g)
        if groups_from:
            rep.append("image: %d used channels; CSV rows matched by %s; %d unmatched" % (len(ggrp), hows, mism))
    if frank:
        fg = frank_group if frank_group is not None else group
        if fg is None:
            raise Refused("--frank needs --frank-group (or --group)")
        n0 = frank_first if frank_first is not None else first
        for i, c, route in frank_chans(frank):
            if not 0 <= n0 + i < fvchan.CHANNEL_COUNT:
                raise Refused("Frank row %d lands on channel %d: 0-999" % (i, n0 + i))
            if c.errors:
                rep.append("Frank %d %s: skipped, %s" % (i, c.name, c.errors[0]))
                continue
            put_channel(st, n0 + i, c, route, fg)
            chans.append(n0 + i)
            groups.add(fg)
        if frank_group_name:
            put_group_name(st, fg, frank_group_name)
    if groups_from:
        for g in sorted(groups):
            if gnames.get(g) and g != frank_group:
                put_group_name(st, g, gnames[g])
    if group is not None and group_name:
        put_group_name(st, group, group_name)
        groups.add(group)
    if from_image is not None and frank:              # Frank rows may land inside the copied range
        chans = sorted(set(chans))
    if len(set(chans)) != len(chans):
        raise Refused("two rows land on the same channel number")
    return st, sorted(chans), sorted(groups), rep


# ---- main --------------------------------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sp = ap.add_subparsers(dest="cmd", required=True)
    d = sp.add_parser("dump")
    d.add_argument("port"); d.add_argument("out")
    d.add_argument("--range", default=None); d.add_argument("--channels", default=None)
    d.add_argument("--groups", action="store_true"); d.add_argument("--once", action="store_true")
    e = sp.add_parser("edit")
    e.add_argument("cur"); e.add_argument("new")
    e.add_argument("--chirp"); e.add_argument("--frank"); e.add_argument("--first", type=int, default=0)
    e.add_argument("--group", type=int); e.add_argument("--group-name")
    e.add_argument("--frank-first", type=int); e.add_argument("--frank-group", type=int)
    e.add_argument("--frank-group-name"); e.add_argument("--groups-from")
    e.add_argument("--from-image"); e.add_argument("--channels", default=None)
    p = sp.add_parser("plan")
    p.add_argument("cur"); p.add_argument("new"); p.add_argument("plan")
    p.add_argument("--allow-channels", required=True); p.add_argument("--allow-groups", default="")
    for name in ("apply", "revert"):
        x = sp.add_parser(name)
        x.add_argument("port"); x.add_argument("plan"); x.add_argument("--go", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "dump":
            if a.channels:
                lo, hi = parse_span(a.channels)
                ranges = channel_dump_ranges(lo, hi, a.groups)
            elif a.range:
                ranges = [parse_span(s) for s in a.range.split(",")]
                ranges = [(lo, hi) for lo, hi in ranges]
            else:
                ranges = [(0, LEN)]
            r = open_radio(a.port)
            st, dt, k = dump(r, ranges, a.once)
            h = save(a.out, st, ranges, {"seconds": round(dt, 1), "windows": k, "reads_per_window": 1 if a.once else 2})
            print("dump: %d windows in %.1f s (%.3f s per window), sha256 %s" % (k, dt, dt / max(k, 1), h))
        elif a.cmd == "edit":
            cur, ranges = load(a.cur)
            rd = lambda f: open(f, encoding="utf-8-sig").read() if f else None
            gi = open(a.groups_from, "rb").read() if a.groups_from else None
            fi = open(a.from_image, "rb").read() if a.from_image else None
            new, chans, groups, rep = edit(cur, rd(a.chirp), rd(a.frank), a.first, a.group, a.group_name,
                                           a.frank_first, a.frank_group, a.frank_group_name, gi, fi,
                                           parse_span(a.channels) if a.channels else None)
            for l in rep:
                print(l)
            h = save(a.new, new, ranges, {"channels": chans, "groups": groups})
            gs = ",".join(map(str, groups))
            print("whitelist: --allow-channels %d-%d%s" % (chans[0], chans[-1], " --allow-groups " + gs if gs else ""))
            print("edit: %d channel(s) %s, group(s) %s, sha256 %s" % (len(chans),
                  "%d-%d" % (chans[0], chans[-1]) if chans else "-", groups, h))
        elif a.cmd == "plan":
            cur, cr = load(a.cur)
            new, _ = load(a.new)
            lo, hi = parse_span(a.allow_channels)
            gs = [int(g) for g in a.allow_groups.split(",") if g.strip()]
            pl = make_plan(cur, cr, new, range(lo, hi + 1), gs)
            pl["channels"] = [lo, hi]
            json.dump(pl, open(a.plan, "w"))
            print("plan: %d byte write(s), channels %d-%d, groups %s" % (len(pl["writes"]), lo, hi, gs))
        else:
            pl = json.load(open(a.plan))
            res = apply(a.port, pl, a.plan + ".journal", a.go, revert=a.cmd == "revert")
            print("%s: %s" % (a.cmd, json.dumps(res)))
            if res.get("ok") is False:
                return 1
    except Refused as x:
        print("fvstore: %s" % x, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
