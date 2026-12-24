#!/usr/bin/env python3
"""b_memch.py - memory channels as a codeplug: does a channel's own route (talkgroup, colour code, slot, NAC, RAN)
go on the air, or do the Frank menus (651/652/653 ...) win? Owner's question, 2026-12-23.

    python3 tests/emu/b_memch.py [--suffix S]

One Radio on build/emu/flash.b.bin (not bcat: the CAT socket ends in a SWRST, LESSONS 2026-12-21) (read only; the session gets its own copy). Settings entered through the
Frank menu (b_menu.enter_settings: DMR 3112345 TG91, P25 NAC F7E TG10200, NXDN 1234 TG5). Screenshots m64_mc_*.

  M1  front panel: VFO, DMR pick, Memory In; then Menus 651/652/653 changed; recall, key up. Who wins?
      + the 40-byte record of the stored channel, dumped from the settings store (0xC0C00000).
  M2  a destination row (BM TG 3100) on the VFO, Memory In; 651 changed after; recall, key up.
  M3  a CHIRP-style DV channel: the record's UR / RPT1 / RPT2 written directly (UR TG3120, RPT1 DMR1C5,
      RPT2 FRANK  G), recalled, key up.
  M5  the same for P25 (P25293 / TG10201) and NXDN (NXD9 / TG77).
  M6  a memory channel with a talkgroup (UR TG91 RPT1 DMR2C3 RPT2 FRANK  G) hears a YSF call; PTT within 10 s
      still goes out as the channel says (DMR TG91), not in the heard mode (owner, 2026-12-23).
  (M4, a DR Repeater List entry from franklist.py, is not in this file yet.)

Every row prints "channel says X, menu says Y, on the air Z" and is an INFO plus a check() of what the owner
expects (the channel wins), so a FAIL here is a finding, not a broken test.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import re
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from bemu import Radio, FV, mic48  # noqa: E402
import b_gate  # noqa: E402
from b_gate import check, log, sent  # noqa: E402
from b_menu import enter_settings, menu, type_value, leave_menu, settings, ROWS_TG  # noqa: E402
import frankcfg  # noqa: E402
import b_picker  # noqa: E402
from b_picker import pick, to_dv, to_plain_dv  # noqa: E402
import b_dest  # noqa: E402
import b_badge  # noqa: E402

STORE = 0xC0C00000
MARK = "FRANK  G"
CAT_PORT = 5583
fails = b_gate.fails
ROWS = []                                  # the summary table


def rec_off(n):
    return 0x4000 + (n // 6) * 0x100 + (n % 6) * 40      # chrec_channel_record.txt section 0


def record(r, n):
    return bytes(r.xp(STORE + rec_off(n), 40))


def rec_text(rec):
    t = lambda o: rec[o:o + 8].decode("latin-1").replace("\0", ".")
    return (f"freq {struct.unpack_from('<I', rec, 0)[0]} off {struct.unpack_from('<I', rec, 4)[0]} "
            f"mode {rec[9] >> 4} shift {rec[10] & 3} UR '{t(15)}' RPT1 '{t(23)}' RPT2 '{t(31)}' hex {rec.hex()}")


def ext(r):
    return frankcfg.parse_ext(settings(r)[1])


def menus(r):
    e, v1 = ext(r), frankcfg.parse(settings(r)[0])
    return (f"651 TG{e['dmr_tg'][0]} 652 CC{e['cc']} 653 TS{v1.get('slot') if isinstance(v1, dict) else v1} "
            f"662 TG{e['p25_tg']} 661 NAC{e['nac']:03X} 671 RAN{e['ran']} 672 TG{e['nxdn_tg']}")


def air(r, tag, mic):
    """Key up; returns a short 'mode src dst cc/nac/ran slot' string from the decode and fv_stat."""
    out, hr, dl, pb = sent(r, f"m64_mc_{tag}", mic)
    st = r.fv_stat(96)
    rh = b"".join(struct.pack("<I", w) for w in st[56:62]).decode("latin-1")
    m = re.search(r"\[(\w+)\] id: src (\d+) dst (\d+) \((\w+)\)\s+calls\s+->\s+cc (\d+) nac (\w+) ran (\d+)", out)
    s = (f"{m.group(1)} src {m.group(2)} TG{m.group(3)} cc {m.group(5)} nac {m.group(6)} ran {m.group(7)}"
         if m else "NO FRANK DECODE")
    s += f" | DSP tx_dst {st[54]} tx_slot {st[55]} key-up hdr RPT1 '{rh[0:8]}' RPT2 '{rh[8:16]}' UR '{rh[16:24]}'"
    s += f" | pub how {pb['key_how']} mode {pb['key_mode']} need {pb['key_need']}"
    air.pb = pb                                            # the key-up's pub, for rows that check it (M6)
    return s, m


def row(name, chan, menu_s, on):
    line = f"{name}: channel says [{chan}], menu says [{menu_s}], on the air [{on}]"
    ROWS.append(line)
    log("ROW " + line)


def memory_in(r, tag):
    """F + [2MR] ENT ENT: store the working channel into the first free channel (b_table.memory_in)."""
    r.keys("F")
    time.sleep(1.5)
    r.keys("2")
    time.sleep(2.5)
    r.shot(f"m64_mc_{tag}_memory_in")
    r.keys("ENT")
    time.sleep(2)
    r.keys("ENT")
    time.sleep(4)
    r.shot(f"m64_mc_{tag}_stored")
    return r.band(0)


def set_menu_text(r, item, text):
    menu(r, *item)
    type_value(r, text, 9, ROWS_TG)
    r.keys("ENT")
    time.sleep(2.5)
    leave_menu(r)


def set_menu_ups(r, item, ups):
    menu(r, *item)
    for _ in range(ups):
        r.keys("UP")
        time.sleep(0.5)
    r.keys("ENT")
    time.sleep(2.5)
    leave_menu(r)


def recall(r, n):
    """Go to memory channel n by stepping (MR is already selected): UP / DOWN until band A shows n."""
    for _ in range(6):
        if r.band(0)["mem"] == n:
            break
        r.keys("UP")
        time.sleep(3)
    r.keys("UP")                                           # step off and back: a real recall from the store
    time.sleep(3)
    for _ in range(6):
        if r.band(0)["mem"] == n:
            break
        r.keys("DOWN")
        time.sleep(3)
    return r.band(0)


def poke_record(r, n, ur, rpt1, rpt2):
    for off, s in ((15, ur), (23, rpt1), (31, rpt2)):
        r.poke(STORE + rec_off(n) + off, s.encode("ascii").ljust(8)[:8])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--suffix", default="")
    ap.add_argument("--rows", default="12356")
    a = ap.parse_args()
    tag = a.suffix
    mic = mic48()
    r = Radio(os.path.join(FV, "build", "emu", "memch" + tag), os.path.join(FV, "build", "emu", "flash.b.bin"))

    r.start()
    try:
        r.power_on()
        to_dv(r, "mc")
        enter_settings(r, "")
        log(f"INFO menus at start: {menus(r)}")
        chans = []

        if "1" in a.rows:
            # M1 front panel DMR pick on the VFO, Memory In
            pick(r, 1, f"mc_m1{tag}")
            w = r.work(0)
            log(f"INFO M1 VFO after DMR pick: {w}")
            b = memory_in(r, f"m1{tag}")
            n1 = b["mem"]
            chans.append(n1)
            rec = record(r, n1)
            log(f"INFO M1 band after Memory In {b}; record ch {n1}: {rec_text(rec)}")
            chan = f"UR '{rec[15:23].decode('latin-1')}' RPT1 '{rec[23:31].decode('latin-1')}'"
            # change the menus: TG 3100, CC +3, slot toggled
            set_menu_text(r, "651", "3100")
            set_menu_ups(r, "652", 3)
            set_menu_ups(r, "653", 1)
            ms = menus(r)
            b = recall(r, n1)
            log(f"INFO M1 recalled {b} work {r.work(0)}")
            on, m = air(r, f"m1{tag}", mic)
            row("M1 front-panel DMR pick -> Memory In", chan, ms, on)
            check(m and m.group(3) == "91", "M1 the channel's talkgroup (TG91, the 651 value when stored) goes out")

        if "2" in a.rows:
            # M2 destination row BM 3100 on the VFO, then Memory In; then 651 changed to 91
            r.keys("1")
            time.sleep(3)
            to_plain_dv(r)
            total = b_dest.MODES + b_dest.dest_n()
            got = b_dest.pick(r, b_dest.row_of(1, 3100), total)
            log(f"INFO M2 dest row {got}: work {r.work(0)} ext 651 {ext(r)['dmr_tg']}")
            b = memory_in(r, f"m2{tag}")
            n2 = b["mem"]
            chans.append(n2)
            rec = record(r, n2)
            log(f"INFO M2 record ch {n2}: {rec_text(rec)}")
            chan = f"UR '{rec[15:23].decode('latin-1')}' RPT1 '{rec[23:31].decode('latin-1')}' (picked TG3100)"
            set_menu_text(r, "651", "91")
            ms = menus(r)
            b = recall(r, n2)
            on, m = air(r, f"m2{tag}", mic)
            row("M2 destination row BM 3100 -> Memory In", chan, ms, on)
            check(m and m.group(3) == "3100", "M2 the channel's picked talkgroup (TG3100) goes out")

        if "3" in a.rows and chans:
            n = chans[0]
            poke_record(r, n, "TG3120", "DMR1C5", MARK)
            log(f"INFO M3 record ch {n} written: {rec_text(record(r, n))}")
            ms = menus(r)
            b = recall(r, n)
            log(f"INFO M3 recalled {b} work {r.work(0)}")
            on, m = air(r, f"m3{tag}", mic)
            row("M3 CHIRP-style DV channel UR TG3120 RPT1 DMR1C5", "TG3120 CC5 TS1", ms, on)
            check(m and m.group(3) == "3120" and m.group(5) == "5", "M3 TG3120 CC5 from the channel go out")

        if "5" in a.rows and chans:
            n = chans[0]
            for mode, ur, r1, want in (("P25", "TG10201", "P25293", ("10201", "293")),
                                       ("NXDN", "TG77", "NXD9", ("77", "9"))):
                poke_record(r, n, ur, r1, MARK)
                ms = menus(r)
                recall(r, n)
                log(f"INFO M5 {mode} work {r.work(0)}")
                on, m = air(r, f"m5_{mode.lower()}{tag}", mic)
                row(f"M5 {mode} channel UR {ur} RPT1 {r1}", f"{ur} {r1}", ms, on)
                ok = m and m.group(3) == want[0] and (m.group(6).upper() == want[1] if mode == "P25"
                                                      else m.group(7) == want[1])
                check(ok, f"M5 {mode}: the channel's {ur} / {r1} go out")

        if "6" in a.rows and chans:
            # M6 a memory channel's route is fixed: a YSF call heard just before PTT does not take the key-up
            n = chans[0]
            poke_record(r, n, "TG91", "DMR2C3", MARK)
            ms = menus(r)
            b = recall(r, n)
            log(f"INFO M6 recalled {b} work {r.work(0)}")
            r.call(b_badge.YSF, seconds=12)
            r.squelch(False)
            on, m = air(r, f"m6{tag}", mic)
            pb = air.pb
            row("M6 memory TG91 DMR2C3, YSF heard, PTT within 10 s", "TG91 CC3", ms, on)
            check(pb["recent_mode"] == 4, f"M6 the YSF call was heard (recent_mode 4): pub {pb}")
            check(m and m.group(3) == "91" and pb["key_how"] == 1 and pb["key_mode"] == 1,
                  f"M6 the channel's DMR TG91 goes out, not YSF: {on}")
    finally:
        r.stop()

    print("==== b_memch rows")
    for l in ROWS:
        print(l)
    print(f"b_memch: {'ALL PASS' if not fails else str(len(fails)) + ' FAILED'}")
    for f in fails:
        print("  FAILED " + f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
