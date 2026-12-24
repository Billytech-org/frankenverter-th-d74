#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""b_chanimport.py - the release gate of wizard step 7 (docs/CHANNELS_IMPORT.md): a codeplug CSV imported by
web/py/fvchan.py into the radio's own Menu 800 backup, loaded with Menu 810, goes on the air as the CSV says.

    BEMU_IMG=build/<new empty dir> python3 tests/emu/b_chanimport.py [--flash build/emu/flash.b.bin]

  C1 setup: band A DV, Frank settings typed in (b_menu.enter_settings), Menu 610 = N0CALL; FM channels poked at
     10 and 499 (outside the Frank block, must survive) and 500 (inside, replaced by the import).
  C2 Menu 800 saves one whole .d74; fvchan.web (the page's own entry point, default request) writes the sample
     CSVs (Anytone Channel/TalkGroups/Zone + OpenGD77 Channels/Contacts/Zones) into a copy; the copy replaces the
     file on the emulated card, in place.
  C3 Menu 810 loads it; restart; one more power cycle.
  C4 store: channels 10 and 499 byte-identical to before; the Frank settings block (0xF00-0xFFF, 0xFF0 = the
     settings block) and Menu 610 unchanged; each planned channel holds the fvchan record.
  C5 for three channels (500, 501, the OpenGD77 CC7 TS2 hotspot): recall in MR, screenshot, PTT, decode: TG, CC
     and slot as the CSV says. (The samples hold no P25/NXDN row: fvchan imports DMR and FM only.)
  G  group names (docs/CHANNELS_IMPORT.md 3a): G1 a name poked into store slot 23 before Menu 800 is in the .d74 at
     0x14900 + 16*23 (the +0x100 rule, by file diff); fvchan names the groups the placed rows use (0 "Hotspot",
     2 from req names, 17 chars -> cut to 16); measurement-only slots 24-28 (charset strings) and 29 (all NUL) are
     patched into the file after fvchan; G2 after Menu 810 + power cycle: MEASURED, Menu 810 does not load group
     names, so every slot (named in the file or not, and Weather, slot 30) holds its pre-load value, slot 23 still
     the probe; Menu 201 screenshots ci_gn_*.
USB off (cat=None, flash.b.bin): Menu 800 on the bcat image ends in a SWRST (b_install.py).
"""
import argparse
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "web", "py"))
from bemu import Radio, FV, mic48  # noqa: E402
import b_install  # noqa: E402
from b_install import screen, menu, leave, poke, region, mycall, card_files, to_main_after_restart  # noqa: E402
import b_gate  # noqa: E402
from b_gate import sent  # noqa: E402
from b_menu import enter_settings  # noqa: E402
from b_picker import to_dv  # noqa: E402
import fvchan  # noqa: E402
import fvmenu  # noqa: E402
import fvd74  # noqa: E402

SAMPLES = os.path.join(FV, "web", "tests", "channels")
FILES = ("Channel.CSV", "TalkGroups.CSV", "Zone.CSV", "Channels.csv", "Contacts.csv", "Zones.csv")
KEEP = "Name,RX MHz,TX MHz,Mode,Colour Code,Slot,Talkgroup,Call Type,Group,Group Name,Tone TX,Tone RX\r\n" \
       "KEEP 10,145.5,145.5,FM,,,,,0,,,\r\nKEEP 499,146.0,146.0,FM,,,,,0,,,\r\nOLD 500,147.0,147.0,FM,,,,,0,,,\r\n"
GN_NAMES = {"2": "GD Zone (TS2)#1&+"}           # 17 chars: fvchan cuts it to 16
GN_PROBE = (23, b"M800 probe 23")
GN_MEASURE = {24: b"ABCDEFGHIJKLMNOP", 25: b"QRSTUVWXYZabcdef", 26: b"ghijklmnopqrstuv", 27: b"wxyz0123456789 -",
              28: b"./_()#&+!@$%*=?:", 29: b""}
fails, rows = b_gate.fails, []


def gslot(st, g):
    o = fvchan.GROUP_NAME_OFFSET + fvchan.GROUP_NAME_LEN * g
    return bytes(st[o:o + fvchan.GROUP_NAME_LEN])


def check(ok, what):
    print(("PASS " if ok else "FAIL ") + what, flush=True)
    if not ok:
        fails.append(what)


def chan_bytes(st, n):
    return tuple(bytes(st[o:o + ln]) for o, ln in ((fvchan.record_offset(n), fvchan.RECORD_LEN),
                                                    (fvchan.flag_offset(n), fvchan.FLAG_LEN),
                                                    (fvchan.name_offset(n), fvchan.NAME_LEN)))


def as_d74(st):
    h = bytearray(fvchan.HEADER_LEN)
    h[0x10:0x16] = b"TH-D74"
    return bytes(h) + st


def want_of(route):
    """'TG91 / DMR1C1' -> ('91', 'group', cc '1', slot 1)."""
    ur, rpt1 = [x.strip() for x in route.split("/")]
    m = re.match(r"DMR(\d?)C(\d+)$", rpt1)
    if ur.startswith("TG"):
        dst, kind = ur[2:], "group"
    elif ur.startswith("P"):
        dst, kind = ur[1:], "private"
    else:
        dst, kind = ur, "group"
    return dst, kind, m.group(2), int(m.group(1) or 0)


def recall(r, n):
    """MR, then step UP through the used channels until band A shows n."""
    r.keys("2")
    time.sleep(3)
    for _ in range(14):
        if r.band(0)["mem"] == n:
            return True
        r.keys("UP")
        time.sleep(3)
    return r.band(0)["mem"] == n


def run(r):
    mic = mic48()
    time.sleep(6)
    check(screen(r) == 0, "C1 main screen after boot")
    to_dv(r, "ci")
    enter_settings(r, "")
    area = bytearray(region(r, fvmenu.MYCALL_SEL, fvd74.MYCALL_AREA))
    for off, b in fvmenu.plan_mycall(bytes(area), "N0CALL", "", 0):
        area[off - fvmenu.MYCALL_SEL] = b
    poke(r, fvmenu.MYCALL_SEL, bytes(area))
    st0 = region(r, 0, fvchan.STORE_LEN)
    keep, _ = fvchan.import_files({"keep.csv": KEEP})
    fvchan.assign_groups(keep)
    pre = fvchan.apply_d74(as_d74(st0), list(zip((10, 499, 500), keep)))[fvchan.HEADER_LEN:]
    for n in (10, 499, 500):
        for (o, ln), b in zip(((fvchan.record_offset(n), fvchan.RECORD_LEN), (fvchan.flag_offset(n), fvchan.FLAG_LEN),
                               (fvchan.name_offset(n), fvchan.NAME_LEN)), chan_bytes(pre, n)):
            poke(r, o, b)
    g, txt = GN_PROBE
    poke(r, fvchan.GROUP_NAME_OFFSET + 16 * g, txt.ljust(16, b"\x00"))
    time.sleep(2)
    before = region(r, 0, fvchan.STORE_LEN)
    print("INFO group names before: " + " | ".join(f"{g}:{gslot(before, g).split(bytes(1))[0].decode('latin-1')}"
                                                   for g in range(31)), flush=True)
    check(all(chan_bytes(before, n) == chan_bytes(pre, n) for n in (10, 499, 500)), "C1 channels 10, 499, 500 poked")
    set_before, call_before = before[0xF00:0x1000], mycall(r)
    check(call_before[1][0][0] == "N0CALL", f"C1 Menu 610 entry 1 = N0CALL: {call_before}")
    r.shot("ci_main_before")

    # C2 Menu 800
    menu(r, "8", "0")
    r.keys("0")
    time.sleep(30)
    r.shot("ci_800_done")
    r.keys("AB")
    time.sleep(3)
    files = card_files(r)
    check(len(files) == 1 and files[0][1] == 0x50100, f"C2 Menu 800 wrote one whole .d74: {files}")
    if not files:
        return
    tmp = tempfile.mkdtemp(dir=r.d)
    subprocess.run(["7z", "e", "-y", "-o" + tmp, os.path.join(r.d, "card.img"), "*.d74", "-r"],
                   capture_output=True, check=True)
    name = files[0][0].split("/")[-1]
    saved = open(os.path.join(tmp, name), "rb").read()
    g, txt = GN_PROBE
    o = fvchan.HEADER_LEN + fvchan.GROUP_NAME_OFFSET + 16 * g
    check(o == 0x14900 + 16 * g and saved[o:o + 16] == txt.ljust(16, b"\x00")
          and all(saved[fvchan.HEADER_LEN:][fvchan.GROUP_NAME_OFFSET + 16 * k:][:16] == gslot(before, k) for k in range(32)),
          f"G1 Menu 800 file: group names at 0x14900 + 16*g (slot 23 probe {saved[o:o + 16]!r})")
    req = {"files": {n: open(os.path.join(SAMPLES, n), encoding="utf-8-sig").read() for n in FILES}, "names": GN_NAMES}
    outp = os.path.join(tmp, "out.d74")
    res = json.loads(fvchan.web(json.dumps(req), saved, outp))
    check(res["written"] and res["start"] == 500, f"C2 fvchan wrote {res['count']} channels from {res['start']}; "
          f"block used {res['block_used']} replaced {res['block_replaced']}; {res['plan_error']}")
    for x in res["group_names"]:
        print(f"INFO group {x['group']} name {x['name']!r} (from {x['source']!r}, was {x['old']!r}) {x['warnings']}",
              flush=True)
    written = {x["group"]: x["name"] for x in res["group_names"] if x["write"]}
    check(sorted(written) == sorted({x["group"] or 0 for x in res["rows"] if x["number"] is not None})
          and len(written.get(2, "")) == 16, f"G fvchan names the used groups: {written}")
    new = bytearray(open(outp, "rb").read())
    for g, txt in GN_MEASURE.items():                     # measurement only, not the fvchan path
        o = fvchan.HEADER_LEN + fvchan.GROUP_NAME_OFFSET + 16 * g
        new[o:o + 16] = txt.ljust(16, b"\x00")
    new = bytes(new)
    img_p = os.path.join(r.d, "card.img")
    img = open(img_p, "rb").read()
    at = img.find(saved)
    check(at >= 0 and img.find(saved, at + 1) < 0, f"C2 the saved file is one contiguous run in card.img at {at:#x}")
    if at < 0:
        return
    with open(img_p, "r+b") as f:
        f.seek(at)
        f.write(new)
    placed = [x for x in res["rows"] if x["number"] is not None]
    for x in placed:
        print(f"INFO plan ch {x['number']} {x['name']!r} {x['route']} group {x['group']}", flush=True)

    # C3 Menu 810, restart, power cycle
    menu(r, "8", "1", "0")
    check(screen(r) != 0, "C3 Menu 810 opened the card's file list")
    r.shot("ci_810_list")
    r.keys("ENT")
    time.sleep(75)
    r.shot("ci_810_done")
    r.keys("AB")
    time.sleep(6)
    if screen(r) != 0:
        to_main_after_restart(r, "after restore", limit=60)
    r.warm_reset(wait=45)                                   # the power cycle after a Menu 810 load
    to_main_after_restart(r, "after power cycle", limit=60)
    r.shot("ci_main_after")

    # C4 store
    after = region(r, 0, fvchan.STORE_LEN)
    nst = new[fvchan.HEADER_LEN:]
    for n in (10, 499):
        check(chan_bytes(after, n) == chan_bytes(before, n), f"C4 channel {n} (outside 500-999) unchanged")
    for x in placed:
        check(chan_bytes(after, x["number"]) == chan_bytes(nst, x["number"]),
              f"C4 channel {x['number']} holds the imported record ({fvchan.read_channel(as_d74(after), x['number'])['name']!r})")
    diff = [hex(0xF00 + i) for i in range(0x100) if after[0xF00 + i] != set_before[i]]
    check(not diff, f"C4 Frank settings block 0xF00-0xFFF survived ({diff[:8]})")
    check(mycall(r) == call_before, f"C4 Menu 610 survived: {mycall(r)}")

    # G2 group names in the store and in Menu 201
    print("INFO group names after: " + " | ".join(f"{g}:{gslot(after, g).split(bytes(1))[0].decode('latin-1')}"
                                                  for g in range(31)), flush=True)
    # MEASURED 2026-12-24 (build/ci_gn_run1.log): Menu 810 does NOT load the group names. The .d74 carries them
    # (G1), but after the load + power cycle every slot holds its pre-load value. G2 now asserts that measured
    # behaviour; the names reach the radio by Menu 201 or the USB store write (docs/CHANNELS_IMPORT.md 3a, 5c).
    for g in range(32):
        want = gslot(before, g)
        tag = " (named in the file)" if g in written or g in GN_MEASURE else ""
        check(gslot(after, g) == want, f"G2 Menu 810 leaves group slot {g} as it was{tag}: {gslot(after, g)!r}"
              + (" (Weather)" if g == 30 else ""))
    menu(r, "2", "0", "1")
    r.settle()
    r.shot("ci_gn_g00")
    for g in range(1, 30):
        r.keys("DOWN")
        time.sleep(1.2)
        r.settle()
        if g in (2, 3, 22, 23, 24, 25, 26, 27, 28, 29):
            r.shot(f"ci_gn_g{g:02d}")
    leave(r)
    time.sleep(2)

    # C5 on the air
    pick = [placed[0], placed[1]] + [x for x in placed if x["name"].startswith("GD Hotspot")]
    for x in pick:
        n = x["number"]
        ok = recall(r, n)
        check(ok, f"C5 recalled channel {n}: band {r.band(0)} work {r.work(0)}")
        r.settle()
        r.shot(f"ci_ch{n}")
        out, hr, dl, pb = sent(r, f"ci_tx{n}", mic)
        stt = r.fv_stat(96)
        m = re.search(r"\[(\w+)\] id: src (\d+) dst (\d+) \((\w+)\)\s+calls\s+->\s+cc (\d+)", out)
        dst, kind, cc, slot = want_of(x["route"])
        on = (f"{m.group(1)} TG{m.group(3)} ({m.group(4)}) CC{m.group(5)} TS{stt[55]}" if m else "NO DECODE")
        rows.append(f"ch {n} {x['name']}: CSV {kind} {dst} CC{cc} TS{slot} | air {on}")
        check(m and m.group(1) == "DMR" and m.group(3) == dst and m.group(4) == kind and m.group(5) == cc
              and (slot == 0 or stt[55] == slot), f"C5 ch {n}: {rows[-1]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--flash", default=os.path.join(FV, "build", "emu", "flash.b.bin"))
    ap.add_argument("--dir", default=os.path.join(FV, "build", "emu", "chanimport"))
    a = ap.parse_args()
    if not os.path.exists(os.path.join(FV, "build", "fv_host")):       # analyze.py decodes with it (run 1: NO DECODE)
        raise SystemExit("b_chanimport: build/fv_host missing: make build/fv_host first")
    b_install.fails = fails
    r = Radio(a.dir, a.flash, cat=None, reboot=True)
    r.start()
    try:
        r.power_on()
        run(r)
    finally:
        r.stop()
    print("==== b_chanimport rows")
    for l in rows:
        print(l)
    print(f"b_chanimport: {'ALL PASS' if not fails else str(len(fails)) + ' FAILED'}")
    for f in fails:
        print("  FAILED " + f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
