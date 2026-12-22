#!/usr/bin/env python3
"""frankdest.py - the radio's destination lists, generated from the hotspot that will actually carry the call.

    tools/frankdest.py --fetch [--host USER@HOTSPOT] [--key PATH] -o OUTDIR
    tools/frankdest.py --from DUMPDIR -o OUTDIR [--freq 446.55] [--tgs 9,91,...]

It writes `channels.csv` and `talkgroups.csv` in the format `tools/franklist.py` reads, so the pair is:

    tools/frankdest.py --fetch -o build/dest
    tools/franklist.py build/dest/channels.csv build/dest/talkgroups.csv -o build/dest/card \\
        [--base KWD_yyyymmdd_E.tsv]

and the two files under `build/dest/card` go on the microSD and load with **Menu 812** (Repeater List) and
**Menu 813** (Callsign List).

WHY GENERATE IT RATHER THAN TYPE IT. One of the five modes cannot be given a free destination list at all.
Frank's YSF transmission is voice only and never carries WiresX, so the radio can reach exactly the rooms the
hotspot's **DGIdGateway** has been configured with, addressed by the DG-ID in Menu 680 and by nothing else
(`docs/YSF_ROUTING.md` sections 4.1 and 5). A YSF list on the radio is therefore a *copy of*
`/etc/dgidgateway`, and a copy that has drifted is worse than no list: a DG-ID with no matching block is not
refused, it is silently dropped, which on the air is indistinguishable from the hotspot being deaf. So the
YSF rows are read from the live config every time, and `--from` keeps the dump that produced them.

The other modes are not like that. DMR, P25 and NXDN take a talkgroup NUMBER that Frank sends directly
(Menus 651 / 662 / 672), so any number works and the list is a convenience; D-STAR is not Frank's at all —
reflector linking is the stock UR-callsign mechanism, and those rows go in the Callsign List exactly as they
would for an unmodified radio.

WHAT IT READS on the hotspot (WPSD):
    /etc/dgidgateway            the DG-ID -> room map: the only YSF destinations that exist
    /etc/mmdvmhost              [Info] RX/TXFrequency, and which modes are enabled at all
    /usr/local/etc/TGList_BM.txt    BrandMeister talkgroup names, for the DMR rows
    /usr/local/etc/YSFHosts.txt     checked against, so a DG-ID naming a room that is not in the
                                    list is reported here instead of failing silently on the air

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import csv
import os
import re
import subprocess
import sys

# The DMR talkgroups, GROUPED (owner's choice 2026-12-19: "more built-in DMR talkgroups ... grouped so the list
# stays usable"). Each group becomes one heading row in the picker ("[DMR World]") followed by its talkgroups, so
# eighty-odd rows read as five short lists. The first group is the old eight-row list in all but order.
#
# Why these. The owner is in the US, his hotspot's YSF startup room is XX-Alabama Link and his on-air records use
# 91, 9 and 9990 (docs/ONAIR_*.md); so: the world-wide staples, the US-wide ones (the bridge, the TACs, the
# emergency and POTA groups), Alabama's own BrandMeister talkgroups (3101 and the 3101x local ones), the US
# regional groups, and every US state (3101-3156), which is what a traveller reaches for. Every number is checked
# against the hotspot's TGList_BM.txt: a talkgroup not in it is DROPPED with a warning (9990, the parrot, is the
# one exception: BrandMeister does not list it, and it is the first thing to test with).
#
# A group entry is a number, or a (first, last) range meaning "every talkgroup in TGList_BM.txt in that range";
# a range is how "every state" stays right when BrandMeister adds or retires one.
DEFAULT_GROUPS = [
    ("World", [9, 91, 93, 913, 9990]),
    ("USA", [3100, (310, 319), 9911, 31000, 3181, 3199]),
    ("Alabama", [3101, (31010, 31019)]),
    ("Regions", [3174, 3169, 3172, 3173, 3175, 3176, 3177]),
    ("States", [(3101, 3156)]),
]
# WIRES-X v1 (docs/WIRESX.md, owner 2026-12-19: "the listed defaults"): the rooms the picker offers a Connect row
# for, under a [Wires-X] heading below the YSF rooms, with a status row and a Disconnect row above them. 00001 is
# YSFGateway's own parrot, which is not in YSFHosts.txt; every other id is checked against it like a DG-ID's room,
# and its name comes from there. The commands go to YSFGateway behind DG-ID 0 (option A), whatever the room.
WX_ROOMS = [(1, "Parrot"), (2034, None), (112, None), (10200, None)]
WX_KIND = {"STATUS": 0, "DISC": 1, "CONN": 2}       # arm/patch/fv_picker.c FV_WX_ROW_*

# The legacy flat list, for --tgs-less runs with --flat (and the shape the list had until 2026-12-19).
DEFAULT_TGS = [9, 91, 93, 310, 311, 3100, 3101, 9990]
TG_FALLBACK = {9: "LOCAL", 9990: "PARROT"}

# The files worth pulling. Anything absent is reported, not fatal: a hotspot with DMR never configured still
# has a usable YSF map, and the point of the tool is to emit what is really there.
FILES = {
    "dgidgateway": "/etc/dgidgateway",
    "mmdvmhost": "/etc/mmdvmhost",
    "TGList_BM.txt": "/usr/local/etc/TGList_BM.txt",
    "YSFHosts.txt": "/usr/local/etc/YSFHosts.txt",
    "P25Hosts.txt": "/usr/local/etc/P25Hosts.txt",
    "NXDNHosts.txt": "/usr/local/etc/NXDNHosts.txt",
    "M17Hosts.txt": "/usr/local/etc/M17Hosts.txt",
}


def fetch(host, key, out):
    """Pull the hotspot's files into `out`, so a later run can be reproduced with --from."""
    os.makedirs(out, exist_ok=True)
    ssh = ["ssh", "-o", "ConnectTimeout=15"]
    if key:
        ssh += ["-i", os.path.expanduser(key)]
    if os.environ.get("FV_HOTSPOT_KNOWN"):
        ssh += ["-o", "UserKnownHostsFile=%s" % os.path.expanduser(os.environ["FV_HOTSPOT_KNOWN"])]
    for name, path in FILES.items():
        r = subprocess.run(ssh + [host, "sudo cat %s" % path], capture_output=True, text=True)
        dst = os.path.join(out, name)
        if r.returncode == 0 and r.stdout:
            open(dst, "w").write(r.stdout)
            print("fetched %-16s %6d bytes" % (name, len(r.stdout)))
        else:
            print("MISSING %-16s (%s)" % (name, (r.stderr or "empty").strip().splitlines()[-1:] or "empty"))
    return out


def ini_sections(text):
    """[section] -> {key: value}, last value wins, which is how MMDVMHost and the gateways read them too."""
    out, cur = {}, None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            cur = line[1:-1]
            out.setdefault(cur, {})
        elif cur and "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            out[cur][k.strip()] = v.strip()
    return out


def read_dgids(dump):
    """[(dgid, type, name, static)] from /etc/dgidgateway, in DG-ID order."""
    p = os.path.join(dump, "dgidgateway")
    if not os.path.exists(p):
        return [], False
    sec = ini_sections(open(p).read())
    enabled = sec.get("Enabled", {}).get("Enabled") == "1"
    rows = []
    for name, kv in sec.items():
        m = re.match(r"^DGId=(\d+)$", name)
        if m:
            rows.append((int(m.group(1)), kv.get("Type", "?"), kv.get("Name", ""), kv.get("Static") == "1"))
    return sorted(rows), enabled


def read_ysf_rooms(dump):
    """The room names YSFHosts.txt actually offers, for checking the DG-ID map against."""
    p = os.path.join(dump, "YSFHosts.txt")
    if not os.path.exists(p):
        return None
    names = set()
    for line in open(p, encoding="utf-8", errors="replace"):
        if line.startswith("#"):
            continue
        f = line.split(";")
        if len(f) > 1:
            names.add(f[1])
    return names


def read_ysf_ids(dump):
    """{"02034": "XX-Alabama Link"} from YSFHosts.txt, for the WIRES-X rows."""
    p = os.path.join(dump, "YSFHosts.txt")
    if not os.path.exists(p):
        return None
    ids = {}
    for line in open(p, encoding="utf-8", errors="replace"):
        f = line.split(";")
        if not line.startswith("#") and len(f) > 1:
            ids[f[0]] = f[1]
    return ids


def read_tg_names(dump):
    """{number: NAME} from TGList_BM.txt (`91;0;WORLD-WIDE;TG91`)."""
    p = os.path.join(dump, "TGList_BM.txt")
    out = {}
    if not os.path.exists(p):
        return out
    for line in open(p, encoding="utf-8", errors="replace"):
        if line.startswith("#"):
            continue
        f = line.strip().split(";")
        if len(f) >= 3 and f[0].isdigit():
            out[int(f[0])] = f[2]
    return out


def read_info(dump):
    """The hotspot's own frequency and which modes it will even demodulate."""
    p = os.path.join(dump, "mmdvmhost")
    if not os.path.exists(p):
        return None, {}
    sec = ini_sections(open(p).read())
    hz = sec.get("Info", {}).get("TXFrequency")
    freq = round(int(hz) / 1e6, 5) if hz and hz.isdigit() else None
    modes = {m: sec.get(m, {}).get("Enable") == "1"
             for m in ("D-Star", "DMR", "System Fusion", "P25", "NXDN", "M17")}
    return freq, modes


# The non-DMR destinations. P25 and NXDN reflectors are numbers in WPSD's P25Hosts.txt / NXDNHosts.txt with no
# names in the file, so the names here are the published ones for those well-known reflectors and the tool
# checks each number really is in the list rather than trusting them. M17 is a callsign, not a number, and
# FVP_E_M17_DST is eight bytes - which is why the reflector entries carry no module letter: "M17-ALL C" is
# nine characters and would not fit. ALL is the broadcast destination and is always first.
EXTRA = {
    "P25":  [(10100, "P25 Parrot"), (10200, "North America"), (10300, "Worldwide")],
    "NXDN": [(10200, "North America"), (65000, "Worldwide")],
    "M17":  [("ALL", "Broadcast"), ("M17-ALL", "M17-ALL"), ("M17-M17", "M17-M17")],
}
HOSTFILE = {"P25": "P25Hosts.txt", "NXDN": "NXDNHosts.txt", "M17": "M17Hosts.txt"}
FVP = {"DMR": 1, "P25": 2, "NXDN": 3, "YSF": 4, "M17": 5, "WX": 7}   # WX: arm/patch/fv_picker.c FV_DEST_WX


def read_hostnums(dump, mode):
    """The first column of a WPSD host file: the reflector numbers (or M17 names) that really exist."""
    p = os.path.join(dump, HOSTFILE[mode])
    if not os.path.exists(p):
        return None
    out = set()
    for line in open(p, encoding="utf-8", errors="replace"):
        line = line.strip()
        if line and not line.startswith("#"):
            out.add(line.split()[0])
    return out


def name16(s):
    """The radio's Name column is 16 characters and the list importer is not forgiving about it."""
    return s[:16]


# The picker's bounds (arm/patch/fv_picker.c): six mode rows, then FVF_N favourites (src/fv_fav.h), then this
# table. FK N carries a row in one byte and uses FB-FF for its refusals, so the list may not reach row 0xF0.
PICK_MODES, FAV_N, PICK_MAX = 6, 8, 0xF0


def heading(mode, group):
    """The text of a group's heading row - brackets, so it cannot be read as a destination."""
    return name16("[%s %s]" % (mode, group))


# Rows are labelled by NETWORK (owner, 2026-12-20: "ysf alabama link in the menu - is that brandmeister?"). The DMR
# talkgroups are BrandMeister's, so their headings say BM and the picker draws each row as "BM 3101 Alabama"
# (arm/patch/fv_picker.c fv_dest_text); the YSF rows are DG-IDs of the hotspot's DGIdGateway under a heading of
# their own, each named for what that DG-ID reaches. A row is 19 characters on the glass.
NET_DMR = "BM"
YSF_HEAD = "[YSF by DG-ID]"


def ysf_label(typ, name):
    """What a DG-ID row says after "YSF<n> ". A YSF reflector by its YSFHosts.txt name, without the "XX-" that only
    means "no country" (XX-Alabama Link -> "Alabama Link", so "YSF1 Alabama Link" fits the row); the gateway
    DG-ID as what it is since 2026-12-20, the Wires-X room (nowhere until a CONNECT, docs/WIRESX.md); the parrot
    as the hotspot's own; anything else by its name or its type."""
    if typ == "YSF":
        return name16(name[3:] if name.startswith("XX-") and len(name) > 3 else name)
    if typ == "Gateway":
        return "Wires-X room"
    if typ == "Parrot":
        return "Parrot (local)"
    return name16(name or typ)


def expand_groups(groups, tgnames, strict=True):
    """[(name, [tg or (first, last)])] -> ([(name, [tg])], warnings).

    A range is every talkgroup TGList_BM.txt has inside it. A single number not in TGList_BM.txt is dropped
    with a warning when strict (the grouped default), and kept with a warning otherwise (--tgs: the operator
    typed it, so it is theirs to keep) - TG_FALLBACK's numbers are known and never warned about."""
    out, warn = [], []
    for name, members in groups:
        tgs = []
        for m in members:
            if isinstance(m, tuple):
                got = sorted(t for t in tgnames if m[0] <= t <= m[1])
                if not got:
                    warn.append("group %s: no talkgroup in TGList_BM.txt between %d and %d" % (name, m[0], m[1]))
                tgs += [t for t in got if t not in tgs]
            elif m in tgnames or m in TG_FALLBACK:
                if m not in tgs:
                    tgs.append(m)
            elif strict:
                warn.append("TG %d is not in TGList_BM.txt - DROPPED from group %s" % (m, name))
            else:
                warn.append("TG %d is not in TGList_BM.txt - included anyway, but check the number" % m)
                tgs.append(m)
        if tgs:
            out.append((name, tgs))
    return out, warn


def write_header(path, dests):
    """fv_dest_data.h - the destination table the ARM picker draws.

    Committed rather than generated at build time, unlike fv_badge_data.h: its input is a hotspot over the
    network, so generating it during a build would make the build depend on a machine being switched on.
    Re-run frankdest.py --fetch after changing the hotspot and commit the result.

    One u32 carries the value for every mode: a talkgroup for DMR/P25/NXDN, a DG-ID for YSF, and for M17 an
    index into the string table instead, because M17's destination is a callsign (FVP_E_M17_DST, 8 bytes).
    """
    out = ["/* fv_dest_data.h - GENERATED by tools/frankdest.py from the hotspot; re-run it, do not hand-edit.",
           " * Frank's destination list: what the F + [*MHz] picker offers below the six mode rows and the favourites.",
           " * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */",
           "#ifndef FV_DEST_DATA_H", "#define FV_DEST_DATA_H", "#include <stdint.h>", "",
           "#define FV_DEST_N %d" % len(dests),
           "#define FV_DEST_LABEL 17",
           "",
           "struct fv_dest { uint8_t mode; uint8_t txt; uint32_t value; char label[FV_DEST_LABEL]; };",
           "",
           "/* mode = FVP_DMR..FVP_M17; value = talkgroup / DG-ID; txt = index into fv_dest_txt for M17.",
           " * mode 0 = a group's heading row: drawn as its label, and choosing it does nothing.",
           " * mode 7 = a WIRES-X row: txt 0 status, 1 disconnect, 2 connect to room `value` (arm/patch/fv_picker.c). */",
           "static const struct fv_dest fv_dest_tab[FV_DEST_N] = {"]
    txt, rows = [], []
    for mode, val, label in dests:
        if mode == "HEAD":
            rows.append('    { 0,  0,          0, "%s" },' % label)
        elif mode == "WX":                         # value = (kind, room): txt carries the row's kind
            rows.append('    { %d, %2d, %10d, "%s" },' % (FVP[mode], WX_KIND[val[0]], val[1], label))
        elif mode == "M17":
            if val not in txt:
                txt.append(val)
            rows.append('    { %d, %2d, %10d, "%s" },' % (FVP[mode], txt.index(val), 0, label))
        else:
            rows.append('    { %d, %2d, %10d, "%s" },' % (FVP[mode], 0, int(val), label))
    out += rows
    out.append("};")
    out.append("")
    out.append("#define FV_DEST_HEADS %d" % sum(1 for d in dests if d[0] == "HEAD"))
    out.append("#define FV_DEST_TXT_N %d" % len(txt))
    out.append("static const char fv_dest_txt[FV_DEST_TXT_N][9] = { %s };"
               % ", ".join('"%-8s"' % t for t in txt))
    out += ["", "#endif", ""]
    open(path, "w").write("\n".join(out))
    print("\nwrote %s (%d rows: %d destinations + %d headings, %d M17 callsigns)"
          % (path, len(dests), sum(1 for d in dests if d[0] != "HEAD"), sum(1 for d in dests if d[0] == "HEAD"),
             len(txt)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch", action="store_true", help="pull the files from the hotspot first")
    ap.add_argument("--host", default=os.environ.get("FV_HOTSPOT", "pi-star@pi-star.local"))
    ap.add_argument("--key", default=os.environ.get("FV_HOTSPOT_KEY", ""))
    ap.add_argument("--from", dest="dump", help="read a dump made by an earlier --fetch instead")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--freq", type=float, help="override the hotspot frequency in MHz")
    ap.add_argument("--tgs", help="comma-separated DMR talkgroups, one flat list with no headings "
                                  "(default: the groups in DEFAULT_GROUPS)")
    ap.add_argument("--flat", action="store_true",
                    help="the pre-2026-12-19 flat list of eight: %s" % ",".join(str(t) for t in DEFAULT_TGS))
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    dump = a.dump or os.path.join(a.out, "hotspot")
    if a.fetch:
        fetch(a.host, a.key, dump)
    if not os.path.isdir(dump):
        raise SystemExit("frankdest: no dump at %s - run with --fetch" % dump)

    freq, modes = read_info(dump)
    if a.freq:
        freq = a.freq
    if freq is None:
        raise SystemExit("frankdest: no frequency in the dump and no --freq")
    dgids, dgid_on = read_dgids(dump)
    rooms = read_ysf_rooms(dump)
    tgnames = read_tg_names(dump)
    tgs = [int(x) for x in a.tgs.split(",")] if a.tgs else (DEFAULT_TGS if a.flat else None)

    print("\nhotspot %.5f MHz   modes enabled: %s"
          % (freq, ", ".join(k for k, v in modes.items() if v) or "NONE"))

    chans, cslist, warn, dests = [], [], [], []

    # ---- YSF: one channel per DG-ID, and ONLY per DG-ID. This is the whole reason the tool exists.
    if dgids:
        print("\nYSF   DGIdGateway %s, %d DG-ID(s):" % ("ENABLED" if dgid_on else "**DISABLED**", len(dgids)))
        if not dgid_on:
            warn.append("dgidgateway has [Enabled] Enabled=0 - Menu 680 selects nothing until it is started")
        dests.append(("HEAD", 0, YSF_HEAD))
        for n, typ, nm, static in dgids:
            label = ysf_label(typ, nm)
            ok = typ != "YSF" or rooms is None or nm in rooms          # checked by the FULL name, as the hotspot has it
            if not ok:
                warn.append("DG-ID %d names YSF room %r, which is NOT in YSFHosts.txt - it will never link" % (n, nm))
            print("  %-3d %-8s %-24s-> YSF%d %s%s%s" % (n, typ, nm or typ, n, label, "  static" if static else "",
                                                       "" if ok else "   *** NOT IN HOST LIST ***"))
            chans.append({"Group": "Hotspot", "Name": label, "Sub Name": "DG-ID %d" % n,
                          "Route": "YSF%d" % n, "Frequency": freq, "Shift": "", "Offset": 0,
                          "Destination": "ALL"})
            dests.append(("YSF", n, label))
    else:
        warn.append("no [DGId=n] blocks found - YSF has no selectable destination at all")

    # ---- WIRES-X (docs/WIRESX.md v1): commands to the gateway behind DG-ID 0, not destinations of their own
    ysf_ids = read_ysf_ids(dump)
    print("\nWX    status, disconnect and %d room(s), via DG-ID 0:" % len(WX_ROOMS))
    dests.append(("HEAD", 0, "[Wires-X]"))
    dests.append(("WX", ("STATUS", 0), "Status"))
    dests.append(("WX", ("DISC", 0), "Disconnect"))
    for room, nm in WX_ROOMS:
        key = "%05d" % room
        if nm is None:
            nm = (ysf_ids or {}).get(key)
            if nm is None:
                warn.append("WIRES-X room %s is not in YSFHosts.txt - YSFGateway cannot connect to it" % key)
                nm = key
        print("  %s  %s" % (key, nm))
        dests.append(("WX", ("CONN", room), name16(nm)))

    # ---- DMR: the number goes out as typed, so the list is a convenience and any TG not here still works.
    #      Grouped by default: one heading row per group, then its talkgroups. --tgs gives the old flat list.
    groups, gwarn = expand_groups([("", tgs)] if tgs is not None else DEFAULT_GROUPS, tgnames,
                                  strict=tgs is None)
    warn += gwarn
    seen = set()
    print("\nDMR   %d BrandMeister talkgroup(s) in %d group(s) on TS2 CC1 (rows 'BM <tg> <name>'):"
          % (sum(len(g[1]) for g in groups), len([g for g in groups if g[0]])))
    for gname, members in groups:
        if gname:
            print("  [%s]" % gname)
            dests.append(("HEAD", 0, heading(NET_DMR, gname)))
        for t in members:
            nm = tgnames.get(t) or TG_FALLBACK.get(t) or "TG%d" % t
            print("  %-7d %s" % (t, nm))
            dests.append(("DMR", t, name16(nm.title())))
            if t in seen:                              # a TG in two groups (3101: Alabama and States) is one
                continue                               # channel and one Callsign List entry on the card
            seen.add(t)
            chans.append({"Group": "Brandmeister", "Name": name16(nm.title()), "Sub Name": "TG%d" % t,
                          "Route": "DMR2C1", "Frequency": freq, "Shift": "", "Offset": 0,
                          "Destination": "TG%d" % t})
            cslist.append({"Name": name16(nm.title()), "Callsign": "TG%d" % t, "Memo": "BrandMeister %d" % t})

    # ---- P25, NXDN, M17. Each number is checked against the hotspot's own host file, because a reflector
    #      that is not in the list is one the gateway cannot resolve and the key-up goes nowhere.
    for mode in ("P25", "NXDN", "M17"):
        have = read_hostnums(dump, mode)
        print("\n%-5s %d destination(s)%s:" % (mode, len(EXTRA[mode]),
                                               "" if have is not None else "  (no host file in the dump)"))
        for val, label in EXTRA[mode]:
            key = str(val)
            known = have is None or key in have or (mode == "M17" and val == "ALL")
            if not known:
                warn.append("%s %s is not in %s - it may not resolve on the hotspot" % (mode, key, HOSTFILE[mode]))
            print("  %-9s %s%s" % (key, label, "" if known else "   *** not in host file ***"))
            dests.append((mode, val, name16(label)))
            route = {"P25": "P25293", "NXDN": "NXD1", "M17": "M17C0"}[mode]
            chans.append({"Group": "Reflector", "Name": name16(label), "Sub Name": key,
                          "Route": route, "Frequency": freq, "Shift": "", "Offset": 0,
                          "Destination": key if mode == "M17" else "TG%s" % key})

    rows = PICK_MODES + FAV_N + len(dests)
    print("\npicker: %d mode rows + up to %d favourites + %d destination rows (%d headings) = %d of %d"
          % (PICK_MODES, FAV_N, len(dests), sum(1 for d in dests if d[0] == "HEAD"), rows, PICK_MAX))
    if rows > PICK_MAX:
        raise SystemExit("frankdest: %d rows do not fit the picker (%d at most: FK N's row byte, with FB-FF "
                         "kept for its refusals) - drop a group" % (rows, PICK_MAX))
    write_header(os.path.join(a.out, "fv_dest_data.h"), dests)

    with open(os.path.join(a.out, "channels.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, ["Group", "Name", "Sub Name", "Route", "Frequency", "Shift", "Offset",
                               "Destination"])
        w.writeheader()
        w.writerows(chans)
    with open(os.path.join(a.out, "talkgroups.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, ["Name", "Callsign", "Memo"])
        w.writeheader()
        w.writerows(cslist)

    print("\nwrote %s/channels.csv (%d) and %s/talkgroups.csv (%d)"
          % (a.out, len(chans), a.out, len(cslist)))
    for m, on in (("System Fusion", modes.get("System Fusion")), ("DMR", modes.get("DMR"))):
        if on is False:
            warn.append("[%s] Enable=0 in mmdvmhost - the hotspot will not demodulate it" % m)
    if warn:
        print("\n%d warning(s):" % len(warn))
        for w_ in warn:
            print("  ! " + w_)
    return 0


if __name__ == "__main__":
    sys.exit(main())
