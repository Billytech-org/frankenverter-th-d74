"""fvusbch.py - wizard step 7's "Write over USB": the imported channels and group names written into the radio's
settings store with tools/fvstore.py (FK G read twice, FK P compare-and-swap, journal, read-back), from the page's
worker (web/radio-worker.js). docs/CHANNELS_IMPORT.md section 5c; docs/WIZARD.md W5.

Two calls, each its own connection, like step 6:

    plan(port, req_json[, log])        READ ONLY: reads channels 500-999 (flags, records, names) and the 30 group
                                       name slots, twice per window; builds the new store with fvchan.web (the
                                       same request step 7 already sends) and returns fvstore's plan
    write(port, plan_json, revert, progress, stop)
                                       the confirmed plan (or, with revert, its undo), behind fvstore's guard

What may change: the record, flag and name of channels 500-999 and the name slots 0-29 of the groups those
channels use. fvstore.make_plan refuses any other differing byte, the write path's StorePort refuses any FK P off
the plan, and the page's own gate (web/writeguard.js storeGuard) refuses the same again before a byte leaves.
`port` is the page's bridge (wrapped in fvradio.JSPort) or, in the host tests, a pyserial-shaped object.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import json
import os

import fvchan
import fvstore

FIRST, LAST = fvchan.FRANK_FIRST, fvchan.FRANK_LAST
PER_WRITE_S = 0.07          # measured 0.062 s per FK P on the owner's radio (2026-12-24), rounded up
PER_WINDOW_S = 0.06         # one FK G
OUT = "/fv/work/usbch.d74" if os.path.isdir("/fv/work") else None
JOURNAL = "/fv/work/usbch.journal"


def _port(p):
    if isinstance(p, str) or hasattr(p, "read_until"):    # a "host:port" / device name, or a pyserial-shaped object
        return p
    import fvradio                                  # the page's bridge
    return fvradio.JSPort(p, timeout=1.0)


def ranges():
    return fvstore.channel_dump_ranges(FIRST, LAST, groups=True)


def windows(rs):
    return sum((b - a + fvstore.WIN - 1) // fvstore.WIN for a, b in rs)


def _err(kind, msg, **kw):
    d = {"ok": False, "kind": kind, "message": msg}
    d.update(kw)
    return json.dumps(d)


def build(cur, req_json, out_path):
    """(new store, fvchan.web's result) for the request against the store `cur` (0x50000, 0xFF where unread)."""
    base = bytearray(fvchan.HEADER_LEN) + cur
    base[0x10:0x16] = b"TH-D74"
    res = json.loads(fvchan.web(req_json, bytes(base), out_path))
    if not res.get("written"):
        return None, res
    with open(out_path, "rb") as f:
        new = bytearray(f.read()[fvchan.HEADER_LEN:])
    os.unlink(out_path)
    return new, res


def make(cur, rs, req_json, out_path):
    """The plan for `req_json` against a dump (cur, its read ranges): {"ok": true, "plan", ...} as a dict."""
    new, res = build(cur, req_json, out_path)
    if new is None:
        return {"ok": False, "kind": "values", "message": res.get("plan_error") or res.get("group_error")
                or "no channel to write"}
    groups = [g for g in range(fvchan.GROUP_COUNT)
              if new[fvchan.group_name_offset(g):fvchan.group_name_offset(g) + 16]
              != cur[fvchan.group_name_offset(g):fvchan.group_name_offset(g) + 16]]
    pl = fvstore.make_plan(cur, rs, new, range(FIRST, LAST + 1), groups)
    pl["channels"] = [FIRST, LAST]
    pl["tool"] = "fvusbch plan (wizard step 7)"
    touched = sorted({n for n in range(FIRST, LAST + 1)
                      if any(cur[a:a + ln] != new[a:a + ln] for a, ln in fvstore.chan_ranges(n))})
    nw = len(pl["writes"])
    wins = len({min(o - o % fvstore.WIN, fvstore.LEN - fvstore.WIN) for o, _, _ in pl["writes"]})
    return {"ok": True, "plan": pl, "count": res["count"], "start": res["start"], "changed": touched,
            "groups": groups, "writes": nw, "windows": wins,
            "seconds": round(nw * PER_WRITE_S + 4 * wins * PER_WINDOW_S)}


def plan(port, req_json, log=None, out_path=None):
    """Step 7, phase 1 (READ ONLY): JSON {"ok": true, "plan": .., "writes": n, "seconds": estimate, "read": ..}."""
    say = (lambda m: log(m)) if log else (lambda m: None)
    try:
        r = fvstore.open_radio(_port(port))         # no offsets: FK G, ID and FK only
        idn = r.ask_fast("ID")
        if "TH-D74" not in (idn or ""):
            return _err("not_thd74", "The radio did not answer as a TH-D74 (%r). Nothing was written." % idn)
        rs = ranges()
        say("reading channels %d-%d and the group names (%d windows, each read twice)" % (FIRST, LAST, windows(rs)))
        st, dt, k = fvstore.dump(r, rs, log=say)
    except fvstore.Refused as e:
        return _err("no_frank" if "no answer" in str(e) else "refused", str(e) + " Nothing was written.")
    except Exception as e:
        return _err("link", "The radio's USB connection failed while reading (%s). Nothing was written." % _msg(e))
    cur = bytearray(b"\xff" * fvstore.LEN)
    for a, b in rs:
        cur[a:b] = st[a:b]
    try:
        out = make(cur, rs, req_json, out_path or OUT or "/tmp/fvusbch.d74")
    except (fvstore.Refused, ValueError, RuntimeError) as e:
        return _err("refused", "The plan was refused (%s). Nothing was written." % e)
    out["read"] = {"windows": k, "seconds": round(dt, 1)}
    return json.dumps(out)


def _msg(e):
    s = str(e)
    return s.splitlines()[-1] if s else repr(e)


def write(port, plan_json, revert=False, progress=None, stop=None, journal=None):
    """Step 7, phase 2: the confirmed plan (or its undo). JSON: fvstore.run_writes' result plus "journal" (the lines
    of this run: off cur new status time) and "kind": done | stopped | mismatch | refused | link."""
    jpath = journal or (JOURNAL if os.path.isdir("/fv/work") else "/tmp/fvusbch.journal")
    if os.path.exists(jpath):
        os.unlink(jpath)
    try:
        p = json.loads(plan_json)
    except ValueError as e:
        return _err("bad_plan", "The plan is not usable (%s). Nothing was written." % e, journal="")
    cb = (lambda k, n: progress(k, n)) if progress else None
    sp = (lambda: bool(stop())) if stop else None

    def jtext():
        return open(jpath).read() if os.path.exists(jpath) else ""
    try:
        res = fvstore.apply(_port(port), p, jpath, go=True, log=lambda m: None, revert=bool(revert),
                            progress=cb, stop=sp)
    except fvstore.Refused as e:
        return _err("refused", str(e), journal=jtext())
    except Exception as e:
        return _err("link", "The radio's USB connection failed (%s). Some bytes may be written: connect again and "
                    "press the same button; it carries on from where it stopped." % _msg(e), journal=jtext())
    res["kind"] = "stopped" if res.get("stopped") else "done" if res.get("ok") else "mismatch"
    res["ok"] = bool(res.get("ok"))
    res["revert"] = bool(revert)
    res["journal"] = jtext()
    return json.dumps(res)
