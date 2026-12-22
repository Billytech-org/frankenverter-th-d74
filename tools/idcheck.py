#!/usr/bin/env python3
"""idcheck.py - are the IDs on the radio YOUR IDs?

Frank has twice gone on the air under an NXDN unit ID issued to another amateur: once a DMR ID truncated to
sixteen bits, and once a number that reached the radio by hand and belonged to somebody else. Neither number
appears in any source file, because both lived only in the radio's settings store, where no test reads them and
no build checks them. See docs/LESSONS.md, 2026-12-17.

The check that would have caught both costs a grep, and the registries are already on the hotspot:
`/usr/local/etc/DMRIds.dat` (tab separated, DMR and P25 share one RadioID number) and
`/usr/local/etc/NXDN.csv` (comma separated with a header; NXDN IDs come from a separate sixteen-bit range).
This reads the live blocks off the radio over CAT, looks every ID up, and says whose each one is.

    tools/idcheck.py PORT --call N0CALL
    tools/idcheck.py PORT --call N0CALL --ssh 'ssh -i KEY pi-star@HOST'
    tools/idcheck.py --id 3112345 --nxdn-id 1234 --call N0CALL      (no radio: check numbers directly)

PORT is anything tools/fkcat.py accepts, including the `pipe:` transport. The lookup host comes from --ssh or
the FV_HOTSPOT_SSH environment variable; nothing is hardcoded, so no credential lives in this file.

Exit status is 1 if any ID resolves to somebody else or to nobody, so this can gate a configuration change.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import shlex
import struct
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import frankcfg                                                      # noqa: E402

DMR_DAT = "/usr/local/etc/DMRIds.dat"
NXDN_CSV = "/usr/local/etc/NXDN.csv"


def read_block(r, off, n):
    """n bytes of the settings store over FK G, which answers 32 at a time."""
    out = b""
    while len(out) < n:
        a = off + len(out)
        ans = r.ask("FK G%05X" % a)
        body = ans.split()[-1] if ans else ""
        if not body.startswith("G") or len(body) < 6:
            raise SystemExit("idcheck: FK G%05X answered %r" % (a, ans))
        if int(body[1:6], 16) != a:
            raise SystemExit("idcheck: FK G%05X answered for %s" % (a, body[1:6]))
        out += bytes.fromhex(body[6:])
    return out[:n]


def lookup(ssh, ids):
    """{id: (callsign, rest)} for the ids wanted, from the two registries on the hotspot.

    One ssh invocation for both files: a lookup that costs a round trip per ID is a lookup people skip."""
    want_rid = sorted({i for kind, i in ids if kind != "nxdn" and i})
    want_nx = sorted({i for kind, i in ids if kind == "nxdn" and i})
    script = ""
    if want_rid:
        script += "grep -E '^(%s)\t' %s || true; " % ("|".join(str(i) for i in want_rid), DMR_DAT)
    if want_nx:
        script += "grep -E '^(%s),' %s || true; " % ("|".join(str(i) for i in want_nx), NXDN_CSV)
    if not script:
        return {}
    out = subprocess.run(shlex.split(ssh) + [script], capture_output=True, text=True).stdout
    found = {}
    for line in out.splitlines():
        if "\t" in line:
            f = line.split("\t")
        elif "," in line:
            f = line.split(",")
        else:
            continue
        try:
            found[int(f[0])] = (f[1].strip(), " ".join(x.strip() for x in f[2:] if x.strip()))
        except (ValueError, IndexError):
            continue
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("port", nargs="?", help="the radio; omit to check numbers given on the command line")
    ap.add_argument("--call", required=True, help="the call sign every ID must belong to")
    ap.add_argument("--ssh", default=os.environ.get("FV_HOTSPOT_SSH", ""),
                    help="ssh command reaching the hotspot that holds the registries")
    ap.add_argument("--id", type=int, help="DMR ID, if no radio is given")
    ap.add_argument("--p25-id", type=int)
    ap.add_argument("--nxdn-id", type=int)
    a = ap.parse_args()
    if not a.ssh:
        sys.exit("idcheck: no --ssh and no FV_HOTSPOT_SSH; the registries live on the hotspot")

    ids = []
    if a.port:
        from fkcat import Radio
        r = Radio(a.port)
        base = frankcfg.parse(read_block(r, frankcfg.OFF, 16))
        ext = frankcfg.parse_ext(read_block(r, frankcfg.EXT_OFF, frankcfg.EXT_LEN))
        if base is None:
            raise SystemExit("idcheck: the base settings block is not Frank's (no 'FV' magic)")
        if ext is None:
            raise SystemExit("idcheck: the extended settings block is not Frank's")
        if not base["check_ok"] or not ext["check_ok"]:
            print("** a settings block's checksum is wrong (base %s, ext %s) - the radio may ignore it"
                  % (base["check_ok"], ext["check_ok"]))
        ids = [("dmr", base["id"]), ("p25", ext["p25_id"]), ("nxdn", ext["nxdn_id"])]
        print("read from the radio: DMR %d, P25 %d, NXDN %d  (RAN %d, DMR TG %s, P25 TG %d, NXDN TG %d)"
              % (base["id"], ext["p25_id"], ext["nxdn_id"], ext["ran"], ext["dmr_tg"][0], ext["p25_tg"],
                 ext["nxdn_tg"]))
    else:
        ids = [("dmr", a.id), ("p25", a.p25_id), ("nxdn", a.nxdn_id)]

    ids = [(k, v) for k, v in ids if v]
    if not ids:
        sys.exit("idcheck: nothing to check")
    found = lookup(a.ssh, ids)
    want = a.call.strip().upper()
    bad = 0
    print()
    for kind, i in ids:
        who, rest = found.get(i, (None, ""))
        if who is None:
            print("  %-4s %-8d NOT IN THE REGISTRY - unissued, or the registry is stale" % (kind.upper(), i))
            bad += 1
        elif who.upper() != want:
            print("  %-4s %-8d ** %s %s ** - NOT %s" % (kind.upper(), i, who, rest, want))
            bad += 1
        else:
            print("  %-4s %-8d %s %s" % (kind.upper(), i, who, rest))
    # NXDN's field is sixteen bits, so a RadioID number cannot go in it; say so before somebody truncates one.
    for kind, i in ids:
        if kind == "nxdn" and i == (a.id or 0) & 0xFFFF and a.id:
            print("\n  NXDN %d is the DMR ID truncated to sixteen bits. That is not an NXDN ID; it is whoever\n"
                  "  else holds that number. NXDN IDs are issued from their own range." % i)
    print("\n%s" % ("all %d IDs belong to %s" % (len(ids), want) if not bad
                    else "** %d of %d IDs do not belong to %s **" % (bad, len(ids), want)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
