#!/usr/bin/env python3
"""fvlog.py - read the radio's contact log and write ADIF.

    python3 tools/fvlog.py COM13                      list what the radio holds
    python3 tools/fvlog.py COM13 --adif out.adi       and write an ADIF file
    python3 tools/fvlog.py COM13 --adif out.adi --freq 446550000 --station-call N0CALL
    python3 tools/fvlog.py --from-file dump.txt --adif out.adi      replay a saved dump

ADIF is the format every logging program imports, so it is the one worth emitting. The radio keeps a ring of
records (arm/patch/fv_log.c) written the moment each contact happens; this reads them with `FK Q` and turns
them into ADIF records.

TWO THINGS THE RADIO CANNOT TELL YOU, and this tool does not invent:

  * THE FREQUENCY. The radio's record carries a freq_hz field and it is 0, because no address has been
    verified to hold the live VFO frequency (arm/patch/fv_log.c's header says what is known). Pass --freq to
    fill it. Without it the ADIF has no FREQ or BAND field, which most loggers will accept and flag rather
    than silently file under the wrong band.
  * YOUR OWN CALL SIGN. Pass --station-call for STATION_CALLSIGN. Frank knows the call it is configured with
    (Menu 610) but that is the call it TRANSMITS, which is not necessarily the one you log under.

A record whose timestamp is flagged "no time" is written with no QSO_DATE or TIME_ON rather than with the
radio's 2020-01-01 placeholder. The radio parks an unset clock there and says it is unset; a log that admits
it has no date can be fixed by hand, one that quietly says 2020 cannot be spotted.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

MODES = ("none", "DMR", "P25", "NXDN", "YSF", "M17", "DSTAR", "CW")

F_GROUP, F_NOTIME, F_CUT, F_TX, F_SMETER = 0x01, 0x02, 0x04, 0x08, 0x10

# The S Meter column holds one character and the radio's own formatter is `level * 2 + 0x2F`, so a level of
# 0..5 reads as S0, S1, S3, S5, S7, S9 - the odd units of a five-segment meter. The same table is in
# src/fv_qso.h (fv_qso_smeter_char), which is what writes the microSD line.
S_UNITS = ("S0", "S1", "S3", "S5", "S7", "S9")

# ADIF carries digital voice as MODE=DIGITALVOICE with a SUBMODE. C4FM is the ADIF name for Yaesu System
# Fusion; DMR, DSTAR and M17 are themselves submode names. P25 and NXDN are NOT in every ADIF version's
# enumeration - they are emitted as the submode anyway, because a logger that rejects the submode still files
# the contact as digital voice, which is better than calling it something it is not.
ADIF_SUBMODE = {"DMR": "DMR", "P25": "P25", "NXDN": "NXDN", "YSF": "C4FM", "M17": "M17", "DSTAR": "DSTAR"}

BANDS = ((1800000, 2000000, "160m"), (3500000, 4000000, "80m"), (7000000, 7300000, "40m"),
         (10100000, 10150000, "30m"), (14000000, 14350000, "20m"), (18068000, 18168000, "17m"),
         (21000000, 21450000, "15m"), (24890000, 24990000, "12m"), (28000000, 29700000, "10m"),
         (50000000, 54000000, "6m"), (144000000, 148000000, "2m"), (222000000, 225000000, "1.25m"),
         (420000000, 450000000, "70cm"), (902000000, 928000000, "33cm"), (1240000000, 1300000000, "23cm"))


def band_of(hz):
    for lo, hi, name in BANDS:
        if lo <= hz <= hi:
            return name
    return None


def parse_record(payload):
    """One `FK Q<nn>` payload, after the "Q" and the two index digits. Layout: arm/patch/fv_log.c fv_log_format.

        yy mo dd hh mi ss   12 decimal
        mode                 1
        flags                2 hex
        src dst freq         8 hex each
        frames lost          4 hex each
        smeter               2 hex, only when flags has F_SMETER (0x10)
        text              rest

    The S-meter field is optional and self-describing: the flag says whether it is there, so a record from a
    radio flashed before 2026-12-16 (which never sets the flag) parses with the text starting at 47, and one
    from a newer radio with a reading parses with it at 49. Nothing has to know which build it is talking to.
    """
    if len(payload) < 47:
        return None
    try:
        flags = int(payload[13:15], 16)
        off = 49 if flags & F_SMETER else 47
        if len(payload) < off:
            return None
        d = dict(y=int(payload[0:2]), mo=int(payload[2:4]), d=int(payload[4:6]),
                 h=int(payload[6:8]), mi=int(payload[8:10]), s=int(payload[10:12]),
                 mode=int(payload[12]),
                 flags=flags,
                 src=int(payload[15:23], 16), dst=int(payload[23:31], 16),
                 freq=int(payload[31:39], 16),
                 frames=int(payload[39:43], 16), lost=int(payload[43:47], 16),
                 smeter=int(payload[47:49], 16) if flags & F_SMETER else None,
                 text=payload[off:].rstrip())
    except ValueError:
        return None
    if d["smeter"] is not None and d["smeter"] > 5:
        d["smeter"] = 5                       # the column holds one character; so does the radio's own
    d["smeter_name"] = S_UNITS[d["smeter"]] if d["smeter"] is not None else None
    d["mode_name"] = MODES[d["mode"]] if d["mode"] < len(MODES) else "?"
    return d


def adif_field(name, value):
    value = str(value)
    return "<%s:%d>%s" % (name, len(value), value)


def to_adif(recs, freq_hz=None, station_call=None, my_id=None):
    out = ["Frank Mode contact log, written by tools/fvlog.py", "<ADIF_VER:5>3.1.4",
           adif_field("PROGRAMID", "FrankenVerter"), "<EOH>", ""]
    written = 0
    for r in recs:
        f = []
        if not (r["flags"] & F_NOTIME):
            f.append(adif_field("QSO_DATE", "20%02d%02d%02d" % (r["y"], r["mo"], r["d"])))
            f.append(adif_field("TIME_ON", "%02d%02d%02d" % (r["h"], r["mi"], r["s"])))
        call = r["text"] if r["mode_name"] != "CW" else ""
        if call:
            f.append(adif_field("CALL", call))
        if r["mode_name"] == "CW":
            f.append(adif_field("MODE", "CW"))
        elif r["mode_name"] in ADIF_SUBMODE:
            f.append(adif_field("MODE", "DIGITALVOICE"))
            f.append(adif_field("SUBMODE", ADIF_SUBMODE[r["mode_name"]]))
        hz = r["freq"] or freq_hz
        if hz:
            f.append(adif_field("FREQ", "%.6f" % (hz / 1e6)))
            b = band_of(hz)
            if b:
                f.append(adif_field("BAND", b))
        if station_call:
            f.append(adif_field("STATION_CALLSIGN", station_call))
        if my_id:
            f.append(adif_field("APP_FRANK_MY_ID", my_id))
        # The S-meter has no standard ADIF home: RST_RCVD is a readability-strength-tone report and this is
        # neither, so putting "S5" there would be a wrong value in a field loggers trust. It goes in an
        # application field, which is what they are for, and into the comment below so it is readable.
        if r.get("smeter_name"):
            f.append(adif_field("APP_FRANK_SMETER", r["smeter_name"]))
        # Everything the radio knew that ADIF has no field for goes in the comment, so nothing is thrown away.
        notes = []
        if r["mode_name"] == "CW":
            notes.append("CW decode: " + r["text"])
        if r["src"]:
            notes.append("src %d" % r["src"])
        if r["dst"]:
            notes.append(("TG %d" if r["flags"] & F_GROUP else "to %d") % r["dst"])
        if r["frames"]:
            notes.append("%d frames" % r["frames"])
        if r["lost"]:
            notes.append("%d lost" % r["lost"])
        if r.get("smeter_name"):
            notes.append("S-meter " + r["smeter_name"])
        if r["flags"] & F_CUT:
            notes.append("text truncated")
        if r["flags"] & F_NOTIME:
            notes.append("radio clock was not set")
        if notes:
            f.append(adif_field("COMMENT", "; ".join(notes)))
        if r["src"]:
            f.append(adif_field("APP_FRANK_SRC_ID", r["src"]))
        if r["dst"]:
            f.append(adif_field("APP_FRANK_DST_ID", r["dst"]))
        out.append("".join(f) + "<EOR>")
        written += 1
    out.append("")
    return "\n".join(out), written


def parse_summary(h):
    """`FK Q`'s own reply, after the "Q": <held 4><ever 8><dropped 4>, and since 2026-12-16 the microSD half
    <card 1><lines 4><nocard 4><nomsg 4> appended at the END. A radio flashed before that answers sixteen
    characters and the card fields come back None, which is the whole point of appending rather than
    inserting: this tool keeps working against the older build."""
    out = {"held": int(h[0:4], 16), "ever": int(h[4:12], 16), "dropped": int(h[12:16], 16),
           "card": None, "lines": None, "nocard": None, "nomsg": None,
           "stocks": None, "fixed": None}
    if len(h) >= 29:
        out.update(card=h[16] == "1", lines=int(h[17:21], 16),
                   nocard=int(h[21:25], 16), nomsg=int(h[25:29], 16))
    if len(h) >= 37:
        out.update(stocks=int(h[29:33], 16), fixed=int(h[33:37], 16))
    return out


def summary_lines(s):
    out = ["# radio holds %d record(s); %d written since power-on; %d scrolled out of the ring"
           % (s["held"], s["ever"], s["dropped"])]
    if s["card"] is None:
        out.append("# microSD: this build does not report it (flashed before 2026-12-16)")
    else:
        out.append("# microSD: %s; %d line(s) written to the radio's own QSO log%s"
                   % ("ready - a card is mounted and Menu 180 QSO Log is On" if s["card"] else
                      "NOT ready - no card, or Menu 180 QSO Log is Off", s["lines"],
                      "" if not (s["nocard"] or s["nomsg"]) else
                      "; %d dropped for want of a card, %d for want of a message block"
                      % (s["nocard"], s["nomsg"])))
    if s["fixed"] is not None:
        out.append("# the radio's own log: %d line(s) written by the firmware, %d TX line(s) corrected to "
                   "the Frank mode" % (s["stocks"], s["fixed"]))
    return out


def read_from_radio(port, limit=None):
    import fkcat
    r = fkcat.Radio(port)
    ans = r.ask("FK Q", want="FK")
    h = ans[2:].lstrip()
    if not h.startswith("Q"):
        raise RuntimeError("FK Q answered %r - is a contact-log build flashed?" % ans)
    h = h[1:]
    sm = parse_summary(h)
    held = sm["held"]
    for line in summary_lines(sm):
        print(line)
    recs = []
    n = held if limit is None else min(held, limit)
    for i in range(n):
        a = r.ask("FK Q%02X" % i, want="FK")
        p = a[2:].lstrip()
        if not p.startswith("Q"):
            print("# record %d: %r" % (i, a), file=sys.stderr)
            continue
        rec = parse_record(p[3:])          # skip "Q" and the two index digits
        if rec is None:
            print("# record %d unparsable: %r" % (i, a), file=sys.stderr)
            continue
        recs.append(rec)
    return recs


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("port", nargs="?", help="COM port, or host:port of a catbridge")
    ap.add_argument("--from-file", help="read FK Q replies from a file instead of a radio (one per line)")
    ap.add_argument("--adif", help="write ADIF here")
    ap.add_argument("--freq", type=int, help="hertz, for records the radio could not stamp with one")
    ap.add_argument("--station-call", help="STATION_CALLSIGN for every record")
    ap.add_argument("--my-id", help="your own DMR/NXDN id, recorded as APP_FRANK_MY_ID")
    ap.add_argument("--limit", type=int, help="read at most this many records")
    a = ap.parse_args()

    if a.from_file:
        recs = []
        for line in open(a.from_file):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            p = line[2:].lstrip() if line.startswith("FK") else line
            if p.startswith("Q"):
                p = p[3:]
            rec = parse_record(p)
            if rec:
                recs.append(rec)
    elif a.port:
        recs = read_from_radio(a.port, a.limit)
    else:
        ap.error("give a port, or --from-file")
        return 2

    if not recs:
        print("no records")
        return 0

    print("%-19s %-6s %-10s %-10s %6s %5s %3s  %s"
          % ("when", "mode", "src", "dst", "frames", "lost", "sig", "text"))
    for r in recs:
        when = "clock not set" if r["flags"] & F_NOTIME else \
            "20%02d-%02d-%02d %02d:%02d:%02d" % (r["y"], r["mo"], r["d"], r["h"], r["mi"], r["s"])
        print("%-19s %-6s %-10s %-10s %6d %5d %3s  %s"
              % (when, r["mode_name"], r["src"] or "-",
                 ("TG%d" % r["dst"]) if (r["flags"] & F_GROUP and r["dst"]) else (r["dst"] or "-"),
                 r["frames"], r["lost"], r["smeter_name"] or "-", r["text"]))

    if a.adif:
        text, n = to_adif(recs, a.freq, a.station_call, a.my_id)
        with open(a.adif, "w", encoding="utf-8") as f:
            f.write(text)
        print("\n%d record(s) -> %s" % (n, a.adif))
        if not a.freq and not any(r["freq"] for r in recs):
            print("note: no frequency. The radio does not know it yet (arm/patch/fv_log.c); pass --freq.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
