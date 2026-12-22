#!/usr/bin/env python3
"""destrun.py - key the radio ONCE in whatever Frank mode and destination the picker has left it in, and
say what the hotspot heard.

    tools/destrun.py --row 10 --secs 6              pick row 10 over CAT, then key up
    tools/destrun.py --label "picked by hand" --secs 6     key whatever the keypad left selected
    tools/destrun.py --battery                      every row this file knows is worth keying, unattended

Unlike nightrun.py it does not arm a mode on the hotspot: every mode is left enabled and the radio decides.
With --row it picks the row over CAT (FK N -> the same fv_pick_set the keypad calls), which is what lets the
whole destination list be tested without a person at the radio; without --row it keys whatever the keypad
was left on. The radio refuses FK N unless it is sitting on the main screen.

It records, per key-up: the route Frank published (route_mode, tx_dst, tx_slot, the on-air header), the
hotspot's log bracketed BY BYTE OFFSET (never timestamp - WPSD's clock is not ours), and whether the END of
the transmission reached the air. Output is one JSON file per run plus a line on the terminal.

The radio's own 5 ms tick ends any key-up at the 10 s ceiling or after 2 s of our silence, so killing this
script cannot leave the transmitter up; it still sends FK R in a finally.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fkcat  # noqa: E402

import fvbench  # noqa: E402  hosts, keys and ports come from the environment (tools/fvbench.py)
HOT = fvbench.hotspot_ssh(10)
# MMDVMHost and every gateway name their log by UTC date, not the Pi's local date. The Pi runs CST, so from
# 18:00 local onwards `date +%Y-%m-%d` names YESTERDAY's file - which still exists, is never written to again,
# and therefore reads as a radio that said nothing. That is indistinguishable from a real failure, and on
# 2026-12-17 it cost three NXDN key-ups that were reported as "the hotspot logged NOTHING" when the live log
# held "received RF late entry from <the call sign>". nightrun.py hit the same thing on 2026-12-14 and fixed it there;
# this file was missed. So: always the newest file by mtime, never a name we computed ourselves.
LOGS = {n: "$(ls -t /var/log/pi-star/%s-*.log 2>/dev/null | head -1)" % n
        for n in ("MMDVM", "DGIdGateway", "DMRGateway", "P25Gateway", "NXDNGateway", "M17Gateway")}
WANT = ("stat_before", "stat_after")


def hot(cmd, secs=60):
    r = subprocess.run(HOT + [cmd], capture_output=True, text=True, timeout=secs)
    return "\n".join(l for l in r.stdout.splitlines() if "setlocale" not in l)


def marks():
    """{name: byte length} for every log, in one ssh round trip."""
    script = "; ".join('printf "%%s " %s; wc -c < %s 2>/dev/null || echo 0' % (n, p) for n, p in LOGS.items())
    out, m = hot(script), {}
    for line in out.splitlines():
        p = line.split()
        if len(p) == 2 and p[1].isdigit():
            m[p[0]] = int(p[1])
    return m


def since(m):
    """Everything each log gained past its mark."""
    script = "; ".join('echo "== %s"; tail -c +%d %s 2>/dev/null' % (n, m.get(n, 0) + 1, p)
                       for n, p in LOGS.items())
    out, cur, got = hot(script), None, {}
    for line in out.splitlines():
        if line.startswith("== "):
            cur = line[3:].strip()
            got[cur] = []
        elif cur:
            got[cur].append(line)
    return {k: v for k, v in got.items() if v}


def fields(r, names):
    w = r.words(0, fkcat.NWORDS)
    out, lay = {}, fkcat.layout()[0]
    for nm, first, n, kind in lay:
        if nm not in names:
            continue
        if kind == "c":
            out[nm] = "".join(chr(b) for wd in w[first:first + n]
                              for b in wd.to_bytes(4, "little")).rstrip("\x00 ")
        else:
            out[nm] = w[first]
    return out


STAT = ("route_mode", "route_fixed", "tx_dst", "tx_slot", "tx_mode", "tx_state", "tx_voices", "vframes",
        "gate_state", "gate_why", "my_call", "set_id", "band_a_mode", "tx_rec_mode", "route_hdr", "last_mode")


# Row numbers are FV_PICK_N order: 6 modes, 5 YSF DG-IDs, 8 DMR, 3 P25, 2 NXDN, 3 M17. frankdest.py prints the
# same order, and FK N reports the count so a wrong table here is caught rather than acted on.
BATTERY = [(10, "YSF9 Parrot"), (6, "YSF0 XX-Alabama Link"), (18, "DMR Parrot 9990"),
           (19, "P25 P25 Parrot 10100"), (22, "NXDN North America 10200"), (26, "M17 M17-M17")]


def pick(r, row):
    """FK N<nn>: the keypad's own fv_pick_set, reached from here. Returns (row now, rows that exist)."""
    rep = r.ask("FK N%02X" % row)
    if not rep.startswith("FK N"):
        raise SystemExit("FK N answered %r - is an image with the CAT pick flashed?" % rep)
    got, cnt = int(rep[6:8], 16), int(rep[8:10], 16)
    why = {0xFF: "row out of range", 0xFE: "band B has control", 0xFD: "band A is not in a DV class",
           0xFC: "a screen is open over the main one"}.get(got)
    if why:
        raise SystemExit("the radio refused row %d: %s" % (row, why))
    return got, cnt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=fvbench.CAT_PORT)
    ap.add_argument("--label", help="what was picked, for the record (default: the row's own name)")
    ap.add_argument("--row", type=int, help="pick this row over CAT before keying (FK N)")
    ap.add_argument("--battery", action="store_true", help="every row in BATTERY, in order")
    ap.add_argument("--secs", type=float, default=6.0)
    ap.add_argument("--settle", type=float, default=6.0, help="seconds to keep reading the logs after release")
    ap.add_argument("--out", default="build/destrun")
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    r = fkcat.Radio(a.port)
    hello = r.ask("FK")
    if not hello.startswith("FK "):
        print("FK answered %r - is the patch flashed?" % hello, file=sys.stderr)
        return 1

    if a.battery:
        plan = list(BATTERY)
    elif a.row is not None:
        plan = [(a.row, a.label or "row %d" % a.row)]
    else:
        plan = [(None, a.label or "whatever the keypad left selected")]

    bad = 0
    for row, label in plan:
        if not one(r, a, row, label):
            bad += 1
        if len(plan) > 1:
            time.sleep(4)
    if len(plan) > 1:
        print("\n# %d of %d key-ups produced nothing on the hotspot" % (bad, len(plan)))
    return 1 if bad else 0


def one(r, a, row, label):
    """One pick (optional) and one key-up. True if the hotspot logged anything at all."""
    if row is not None:
        got, cnt = pick(r, row)
        time.sleep(1.0)
        print("# row %d of %d -> %s" % (got, cnt, label))
    else:
        print("# %s" % label)

    before = fields(r, STAT)
    m = marks()

    keyed = 0.0
    try:
        r.ask("FK A")
        t0 = time.time()
        r.ask("FK T")
        while time.time() - t0 < a.secs:
            time.sleep(0.5)
            r.ask("FK K")
        keyed = time.time() - t0
    finally:
        r.ask("FK R")
        r.ask("FK Z")
    time.sleep(a.settle)

    after = fields(r, STAT)
    logs = since(m)
    rec = {"label": label, "row": row, "when": time.strftime("%Y-%m-%dT%H:%M:%S"), "keyed_s": round(keyed, 2),
           "before": before, "after": after, "logs": logs}
    name = "".join(c if c.isalnum() else "_" for c in label)[:40]
    path = os.path.join(a.out, "%s_%s.json" % (time.strftime("%H%M%S"), name))
    json.dump(rec, open(path, "w"), indent=1)

    # route_mode / tx_dst are written by the TRANSMIT path, so they describe the key-up that has just
    # happened and are meaningless before it: printing `before` here reported the PREVIOUS transmission's
    # destination against this one's label. Measured again 2026-12-17 on the flashed radio, where picking a
    # mode over FK N left route_mode at 0 until something keyed.
    print("  route_mode %s  tx_dst %s  my_call %r"
          % (fkcat.MODES[after["route_mode"]] if after["route_mode"] < len(fkcat.MODES) else after["route_mode"],
             after.get("tx_dst"), after.get("my_call")))
    print("  keyed %.1fs  tx_voices %s -> %s  vframes %s -> %s  gate_why %s"
          % (keyed, before["tx_voices"], after["tx_voices"], before["vframes"], after["vframes"],
             after["gate_why"]))
    for k, v in logs.items():
        print("  --- %s" % k)
        for line in v[-14:]:
            print("    " + line)
    if not logs:
        print("  --- the hotspot logged NOTHING")
    print("  -> %s" % path)
    return bool(logs)


if __name__ == "__main__":
    sys.exit(main())
