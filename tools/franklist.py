#!/usr/bin/env python3
"""franklist.py - the standard Frank channel list (docs/ROUTES.md, "Standard Frank channel list"): a plain CSV of
Frank entries and talkgroups -> the TH-D74's Repeater List and Callsign List files, to load with Menu 812 / 813.

    tools/franklist.py channels.csv [talkgroups.csv] -o OUTDIR [--base KWD_yyyymmdd_E.tsv] [--tz +00:00]

channels.csv (header row; one row per entry):
    Group,Name,Sub Name,Route,Frequency,Shift,Offset,Destination
      Group        network or site, shown under DR > Frank > <mode> (Hotspot, Brandmeister, ...)
      Name         up to 16 characters
      Route        the route string: DMR2C1, DMR1C12, P25293, NXD1, YSF0, M17C0 (the mode comes from it)
      Frequency    MHz (438.8)
      Shift        "", "+" or "-"; Offset MHz (0, 0.6, 5)
      Destination  optional: the UR to put in a matching Callsign List entry (TG3100, P3112345, ALL)
talkgroups.csv (optional): Name,Callsign,Memo  (Callsign = TG3100 / P3112345 / ALL / a callsign)

The Repeater List rows get World Region "Frank", Country = the mode, Callsign = the route string, Gateway =
"FRANK  G", Mode Digital. Value formats follow Kenwood's own list (KWD_20261128_E.tsv from kenwood.com): trimmed
MHz ("438.8"), Shift "Off" / "+" / "-", tones "Off", Position "Invalid" with zero coordinates, "On" / "Off" per
model. Region, country and group numbers (Wn, Cn, Gn) are numbered across the whole file and stay small (Kenwood's
list: Wn 1-6, Cn 1-93, Gn 1-255, so Gn is probably one byte); Frank takes the next free numbers after --base, or
starts at 1 without it. An import replaces the radio's whole list: --base appends the
Frank rows to a Repeater List file (Kenwood's, or one the radio exported with Menu 802). Files are UTF-16LE with a
byte-order mark, tabs and CRLF, as the radio exports them.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse, csv, os, re, sys

RPT_COLS = ["Wn", "World Region", "Cn", "Country", "Gn", "Group", "Callsign", "Gateway", "Lockout", "Name", "Sub Name",
            "Frequency", "Shift", "Offset", "Mode", "Uplink Tone", "Downlink Tone", "Position", "Lat DD", "Lat MM.mm",
            "N/S", "Lon DDD", "Lon MM.mm", "E/W", "Time Zone", "TH-D74A", "TH-D74E", "TH-D74", "Aux 1", "Aux 2", "Aux 3"]
CS_COLS = ["Name", "Callsign", "Memo"]
CHARS = re.compile(r"^[0-9A-Z/ ]*$")
MODES = [("DMR", re.compile(r"^DMR[12]?C([0-9]|1[0-5])$")), ("P25", re.compile(r"^P25[0-9A-F]{3}$")),
         ("NXDN", re.compile(r"^NXD([0-9]|[1-5][0-9]|6[0-3])$")), ("YSF", re.compile(r"^YSF([0-9]|[1-9][0-9]|1[01][0-9]|12[0-7])$")),
         ("M17", re.compile(r"^M17C([0-9]|1[0-5])$"))]
MARK = "FRANK  G"


def route_mode(r):
    for m, rx in MODES:
        if rx.match(r):
            return m
    return None


def call8(s, what):
    s = s.upper()
    if len(s) > 8 or not CHARS.match(s):
        sys.exit(f"{what} {s!r}: at most 8 characters of 0-9 A-Z / and space")
    return s.ljust(8)


def mhz(s):
    v = f"{float(s or 0):.6f}".rstrip("0").rstrip(".")
    return v or "0"


def write_tsv(path, cols, rows):
    with open(path, "w", encoding="utf-16", newline="") as f:      # "utf-16" writes the BOM, little-endian here
        f.write("\t".join(cols) + "\r\n")
        for r in rows:
            f.write("\t".join(str(r.get(c, "")) for c in cols) + "\r\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("channels"); ap.add_argument("talkgroups", nargs="?")
    ap.add_argument("-o", "--outdir", required=True)
    ap.add_argument("--base", help="a Repeater List file to append the Frank rows to (Kenwood's list, or an export)")
    ap.add_argument("--tz", default="+00:00", help="Time Zone column (default +00:00)")
    a = ap.parse_args()
    cols, base = RPT_COLS, []
    if a.base:
        lines = open(a.base, encoding="utf-16", newline="").read().split("\r\n")
        cols = lines[0].split("\t")
        base = [dict(zip(cols, l.split("\t"))) for l in lines[1:] if l]
        base = [r for r in base if r.get("World Region") != "Frank"]       # replace an earlier Frank part
    rows, cs, groups, seen = [], [], {}, set()
    countries = [m for m, _ in MODES]
    used = lambda c: {int(r[c]) for r in base if r.get(c, "").isdigit()}
    wn, cn0 = max(used("Wn"), default=0) + 1, max(used("Cn"), default=0) + 1
    free_gn = [n for n in range(1, 256) if n not in used("Gn")]
    for i, r in enumerate(csv.DictReader(open(a.channels, newline="")), 2):
        route = r["Route"].strip().upper()
        m = route_mode(route)
        if not m:
            sys.exit(f"{a.channels}:{i}: route {route!r} is not a Frank route string (docs/ROUTES.md)")
        g = r.get("Group", "").strip() or "Frank"
        if (m, g) not in groups:
            if not free_gn:
                sys.exit(f"{a.channels}:{i}: no free group number (Gn 1-255) left")
            groups[(m, g)] = free_gn.pop(0)
        gn = groups[(m, g)]
        name = r.get("Name", "").strip()[:16]
        shift = r.get("Shift", "").strip() or "Off"
        if shift not in ("Off", "+", "-"):
            sys.exit(f"{a.channels}:{i}: Shift {shift!r}: empty, +, -")
        rows.append({"Wn": wn, "World Region": "Frank", "Cn": cn0 + countries.index(m), "Country": m, "Gn": gn, "Group": g,
                     "Callsign": call8(route, "route"), "Gateway": MARK, "Lockout": "Off", "Name": name,
                     "Sub Name": r.get("Sub Name", "").strip()[:16], "Frequency": mhz(r["Frequency"]),
                     "Shift": shift, "Offset": mhz(r.get("Offset", "0") if shift != "Off" else "0"), "Mode": "Digital",
                     "Uplink Tone": "Off", "Downlink Tone": "Off", "Position": "Invalid", "Lat DD": 0, "Lat MM.mm": 0,
                     "N/S": "N", "Lon DDD": 0, "Lon MM.mm": 0, "E/W": "E", "Time Zone": a.tz,
                     "TH-D74A": "On", "TH-D74E": "On", "TH-D74": "On", "Aux 1": "FRK", "Aux 2": m, "Aux 3": ""})
        d = r.get("Destination", "").strip().upper()
        if d and d not in seen:
            seen.add(d); cs.append({"Name": name, "Callsign": call8(d, "destination").rstrip(), "Memo": route})
    if a.talkgroups:
        for i, r in enumerate(csv.DictReader(open(a.talkgroups, newline="")), 2):
            d = r["Callsign"].strip().upper()
            if d in seen:
                continue
            seen.add(d); cs.append({"Name": r.get("Name", "").strip()[:16], "Callsign": call8(d, "callsign").rstrip(), "Memo": r.get("Memo", "").strip()})
    os.makedirs(a.outdir, exist_ok=True)
    write_tsv(os.path.join(a.outdir, "frank_rpt.tsv"), cols, base + rows)
    write_tsv(os.path.join(a.outdir, "frank_callsign.tsv"), CS_COLS, cs)
    print(f"{len(rows)} Frank entries (+{len(base)} from --base), {len(cs)} Callsign List entries -> {a.outdir}")


if __name__ == "__main__":
    main()
