#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""b_sdlog.py - a Frank contact reaches the microSD card, in the radio's own QSO log.

This is the gate the whole microSD question comes down to: not "does the code look right" but "is the line
on the card afterwards". It boots the CW receiver image with a blank card attached, switches the radio's own
Menu 180 QSO Log On, plays a YSF call into the receiver, stops the radio, and then opens the card's FAT
partition and reads KENWOOD/TH-D74/QSO_LOG/*.tsv back.

What it checks, in the order that matters:

    S1  the radio made a file at all, with the stock 194-byte column header at the front
    S2  every record in it is 222 bytes and ends where the stock format says it does
    S3  one of them is OURS: Mode is a Frank mode, not DV, and TX/RX says RX
    S4  the counters agree with the file - fv_sd_lines records written, nothing dropped for want of a card
    S5  with Menu 180 Off nothing is written at all, and no file is created
    S6  a decoded CW line reaches the card too - but ONLY with band B in CW. The detector is a tone detector
        on the speaker, so in any other mode an open squelch decodes noise as a string of E's; the first run
        of this gate put 183 of those on the card around one real call, which is why fv_log.c checks the mode

    S7  the radio's OWN TX line, which a Frank key-up makes the firmware write: its Mode column says the
        mode that actually went out instead of DV, Caller and Called are Frank's identities instead of the
        D-STAR route, and RPT2 no longer holds the Frank mark - while the date, the frequency, the RF power
        and the S meter stay Kenwood's, because those were already right

    python3 tests/emu/b_sdlog.py [--suffix S] [--only on|off|cw|tx]

Sessions, one QEMU at a time: `on` (Menu 180 On, S1-S4), `off` (Menu 180 Off, S5), `cw` (S6), `tx` (S7).
"""
import argparse
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from bemu import Radio, FV  # noqa: E402
import b_gate  # noqa: E402
from b_gate import check, log  # noqa: E402
from b_gates import settings_poke  # noqa: E402
from b_gate import MARK, route, ext  # noqa: E402
from bemu import SET_EXT, SET_V1  # noqa: E402
import frankcfg  # noqa: E402
from b_menu import menu, leave_menu  # noqa: E402
from b_cwline import to_cw, say, line_offset, KW_CLASS, CLASS_CW  # noqa: E402

AP = argparse.ArgumentParser()
AP.add_argument("--suffix", default="")
AP.add_argument("--only", default="", help="run one session: on, off, cw or tx")
A = AP.parse_args()
if A.suffix:
    os.environ["BEMU_SHOT_SUFFIX"] = A.suffix

ST = os.path.join(FV, "build", "st")
YSF = os.path.join(ST, "YSF_air.pcm")
FLASH = os.path.join(FV, "build", "emu", "flash.cwrx.bin")
HDR_LEN, REC_LEN = 194, 222
MODES = {b"DMR", b"P25", b"NXD", b"YSF", b"M17", b"CW"}

# The counters, read out of the patch's own symbols (bemu.arm_sym maps a name to its address).
from bemu import arm_sym  # noqa: E402


def counters(r):
    out = {}
    for n in ("fv_sd_lines", "fv_sd_hdrs", "fv_sd_nocard", "fv_sd_nomsg", "fv_qso_next",
              "fv_sd_stocks", "fv_sd_fixed"):
        out[n] = r.u32s(arm_sym(n), 1)[0]
    return out


def card_files(d):
    """Every QSO_LOG file on the card image, as (name, bytes). 7z reads the FAT partition."""
    out = os.path.join(d, "cardout")
    subprocess.run(["rm", "-rf", out], check=False)
    subprocess.run(["7z", "x", f"-o{out}", os.path.join(d, "card.img"), "KENWOOD/TH-D74/QSO_LOG/*"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    got = []
    for root, _, names in os.walk(out):
        for n in sorted(names):
            if n.lower().endswith(".tsv"):
                got.append((n, open(os.path.join(root, n), "rb").read()))
    return got


def records(blob):
    """The records of one QSO log file: the header, then 222 bytes each."""
    body = blob[HDR_LEN:]
    return [body[i:i + REC_LEN] for i in range(0, len(body) - REC_LEN + 1, REC_LEN)]


def field(rec, off, n):
    s = rec[off:off + n]
    return s.split(b"\x00")[0].rstrip()


def hear_a_call(r):
    r.keys("MODE")                                               # band A: FM -> DV
    time.sleep(6)
    b_gate.hear(r, YSF, wait=30)
    time.sleep(6)


def session_on():
    c = {}
    d = os.path.join(FV, "build", "emu", "sdlog_on")
    r = Radio(d, FLASH)
    r.start()
    try:
        r.power_on()
        settings_poke(r)
        menu(r, "1", "8", "0")                                   # Menu 180 QSO Log
        r.keys("DOWN")
        time.sleep(1.5)
        r.keys("ENT")                                            # On
        time.sleep(2.5)
        r.shot("m56_menu180_on")
        leave_menu(r)
        time.sleep(2)
        on = r.xp(0xC235E218, 1)[0]
        check(on == 1, f"S0 Menu 180 QSO Log reads On in the radio's own byte: {on}")
        hear_a_call(r)
        c = counters(r)
        log(f"counters: {c}")
    finally:
        r.stop()

    files = card_files(d)
    check(len(files) == 1, f"S1 one QSO log file on the card: {[n for n, _ in files]}")
    if not files:
        return
    name, blob = files[0]
    check(blob[:5] == b"TX/RX" and blob[HDR_LEN - 2:HDR_LEN] == b"\r\n",
          f"S1 {name} starts with the stock 194-byte column header")
    recs = records(blob)
    check(len(blob) == HDR_LEN + REC_LEN * len(recs) and recs,
          f"S2 the file is the header and {len(recs)} whole 222-byte records ({len(blob)} bytes)")
    shape = all(rec[-2:] == b"\r\n" and rec[2:3] == b"\t" and rec[0x1F:0x20] == b"\t" for rec in recs)
    check(shape, "S2 every record ends CRLF and carries the stock format's tabs")
    for rec in recs:
        log(f"  {field(rec, 0, 2)!r} {field(rec, 3, 16)!r} {field(rec, 0x14, 11)!r} {field(rec, 0x20, 3)!r} "
            f"caller={field(rec, 0x51, 8)!r} called={field(rec, 0x5F, 8)!r} msg={field(rec, 0x7A, 20)!r}")
    noise = [rec for rec in recs if field(rec, 0x20, 3) == b"CW"]
    check(not noise, f"S3 no CW record was written with band B in DV - the detector hears the call as noise "
                     f"and decodes E's; {len(noise)} of {len(recs)} records are CW")
    ours = [rec for rec in recs if field(rec, 0x20, 3) in MODES]
    check(ours, f"S3 a record of ours is in the file: modes {[field(x, 0x20, 3) for x in recs]}")
    if ours:
        check(field(ours[0], 0, 2) == b"RX", "S3 ours is an RX line - a call the radio heard")
        # The S METER. The emulator has no RSSI model and pins the meter at full scale, so the VALUE here is
        # not a measurement of anything; what this row proves is that a reading reaches the column at all and
        # that it is one of the six characters the radio's own formatter can produce. The number itself is
        # for the radio to confirm (docs/STATE.md).
        sm = field(ours[0], 0x4F, 1)
        check(sm in (b"0", b"1", b"3", b"5", b"7", b"9"),
              f"S3 the S Meter column holds one of the radio's own six characters: {sm!r}")
        check(field(ours[0], 0x49, 5) == b"",
              f"S3 RF Power is EMPTY on a line of ours - it describes a transmission: "
              f"{field(ours[0], 0x49, 5)!r}")
    check(c["fv_sd_lines"] == len(ours),
          f"S4 fv_sd_lines {c['fv_sd_lines']} matches the {len(ours)} Frank records on the card")
    check(c["fv_sd_hdrs"] == 1, f"S4 the column header was written once: fv_sd_hdrs {c['fv_sd_hdrs']}")
    check(c["fv_sd_nocard"] == 0 and c["fv_sd_nomsg"] == 0,
          f"S4 nothing was dropped: nocard {c['fv_sd_nocard']}, nomsg {c['fv_sd_nomsg']}")


def session_off():
    """Menu 180 Off. The ring still records; the card must stay untouched, and no file may appear."""
    c = {}
    d = os.path.join(FV, "build", "emu", "sdlog_off")
    r = Radio(d, FLASH)
    r.start()
    try:
        r.power_on()
        settings_poke(r)
        off = r.xp(0xC235E218, 1)[0]
        check(off == 0, f"S5 Menu 180 QSO Log is Off at boot, as it ships: {off}")
        hear_a_call(r)
        c = counters(r)
        log(f"counters: {c}")
    finally:
        r.stop()
    check(c["fv_qso_next"] >= 1, f"S5 the contact IS in the ring: fv_qso_next {c['fv_qso_next']}")
    check(c["fv_sd_lines"] == 0 and c["fv_sd_hdrs"] == 0,
          f"S5 and nothing went to the card: lines {c['fv_sd_lines']}, headers {c['fv_sd_hdrs']}")
    check(not card_files(d), "S5 no QSO log file was created on the card")


def session_cw():
    """Band B into CW, a decoded line poked into the ARM decoder (as b_cwline.py does), and the record it
    makes. Poking the line rather than feeding tones keeps this about the CARD: the decode itself has its
    own gates."""
    c = {}
    d = os.path.join(FV, "build", "emu", "sdlog_cw")
    off, _ = line_offset()
    r = Radio(d, FLASH)
    r.start()
    try:
        r.power_on()
        settings_poke(r)
        menu(r, "1", "8", "0")
        r.keys("DOWN")
        time.sleep(1.5)
        r.keys("ENT")
        time.sleep(2.5)
        leave_menu(r)
        time.sleep(2)
        check(to_cw(r, 1), "S6 band B is in CW")
        nib = r.xp(0xC235C1A0 + 40 + 9, 1)[0] >> 4
        check(nib == 5, f"S6 and the working record's mode nibble for CW is 5, which is what fv_log.c tests: {nib}")
        check(r.xp(KW_CLASS(1), 1)[0] == CLASS_CW, "S6 the class byte agrees")
        time.sleep(20)                                       # an idle CW band, decoding its own noise
        before = counters(r)
        check(before["fv_sd_lines"] == 0,
              f"S6 an idle CW band writes NOTHING: the detector's E's are not contacts "
              f"(lines {before['fv_sd_lines']}, ring {before['fv_qso_next']})")
        say(r, "CQ DE N0TEST", off)
        time.sleep(12)                                       # FV_CW_SETTLE is 30 looks of 100 ms, plus slack
        c = counters(r)
        log(f"counters: {before} -> {c}")
    finally:
        r.stop()
    check(c.get("fv_sd_lines", 0) == 1, f"S6 the decoded line went to the card: fv_sd_lines {c.get('fv_sd_lines')}")
    files = card_files(d)
    recs = records(files[0][1]) if files else []
    cw = [rec for rec in recs if field(rec, 0x20, 3) == b"CW"]
    check(len(cw) == 1, f"S6 exactly one CW record, not one per tick: {len(cw)} of {len(recs)}")
    if cw:
        check(field(cw[0], 0x7A, 20) == b"CQ DE N0TEST", f"S6 the decoded line is in Message: {field(cw[0], 0x7A, 20)!r}")
        check(field(cw[0], 0x51, 8) == b"", "S6 and Caller is empty - a decoded line names nobody")
        sm = field(cw[0], 0x4F, 1)
        check(sm in (b"0", b"1", b"3", b"5", b"7", b"9"),
              f"S6 a CW record carries a signal report too - the sliding peak, not the silence after it: {sm!r}")


def session_tx():
    """S7: THE RADIO'S OWN TX LINE, corrected. Frank rides the D-STAR transmitter, so a Frank key-up makes the
    stock logger write a TX line of its own - with "DV" in the Mode column, MY and UR in Caller and Called,
    and "FRANK  G" in RPT2, because that is what a Frank route leaves in the working record. Frank adds no
    second line; it corrects that one on its way to the card (arm/patch/fv_sd.c fv_sd_stock).

    Nothing here is poked into the line: the radio is put into Frank DMR exactly as the PTT gate's own tests
    do it (settings, a DMR route carrying the mark, band A in DV), the PTT is pressed, and the file is read
    back off the card afterwards."""
    c = {}
    d = os.path.join(FV, "build", "emu", "sdlog_tx")
    r = Radio(d, FLASH)
    r.start()
    try:
        r.power_on()
        menu(r, "1", "8", "0")                                   # Menu 180 QSO Log On
        r.keys("DOWN")
        time.sleep(1.5)
        r.keys("ENT")
        time.sleep(2.5)
        leave_menu(r)
        time.sleep(2)
        check(r.xp(0xC235E218, 1)[0] == 1, "S7 Menu 180 QSO Log is On")

        r.keys("MODE")                                           # band A: FM -> DV
        time.sleep(8)
        check(r.band(0)["class"] == 3, f"S7 band A is in DV: {r.band(0)}")
        r.poke(SET_V1, bytes(frankcfg.build(True, True, 2, 0, 3112345)))
        r.poke(SET_EXT, bytes(ext(dmr_tg=(91, True))))
        time.sleep(20)                                           # the module re-reads the settings at idle
        route(r, 0, "CQCQCQ", "DMR2C1", MARK)                    # a Frank DMR route: RPT2 is the mark
        time.sleep(2)
        r.shot("m56_frank_dmr_ready")                            # the badge before the key-up
        a0 = r.astat()
        r.ptt(True)
        time.sleep(6)
        r.shot("m56_frank_dmr_tx")
        r.ptt(False)
        time.sleep(6)
        r.shot("m56_frank_dmr_after")
        d1 = r.astat()
        forced = d1["txb_forced"] - a0["txb_forced"]
        p = r.pub()
        log(f"S7 txb_forced {forced}; pub key_frank {p['key_frank']} key_mode {p['key_mode']}")
        check(forced == 1 and p["key_frank"] == 1 and p["key_mode"] == 1,
              f"S7 Frank Mode took the transmission, in DMR: txb_forced {forced}, pub {p}")
        c = counters(r)
        log(f"counters: {c}")
    finally:
        r.stop()

    check(c.get("fv_sd_stocks", 0) >= 1,
          f"S7 the firmware wrote a QSO line of its own: fv_sd_stocks {c.get('fv_sd_stocks')}")
    check(c.get("fv_sd_fixed", 0) == 1,
          f"S7 exactly one of them was corrected - one key-up, one line: fv_sd_fixed {c.get('fv_sd_fixed')}")
    files = card_files(d)
    recs = records(files[0][1]) if files else []
    for rec in recs:
        log(f"  {field(rec, 0, 2)!r} {field(rec, 0x20, 3)!r} pwr={field(rec, 0x49, 5)!r} "
            f"s={field(rec, 0x4F, 1)!r} caller={field(rec, 0x51, 8)!r} called={field(rec, 0x5F, 8)!r} "
            f"rpt1={field(rec, 0x68, 8)!r} rpt2={field(rec, 0x71, 8)!r}")
    tx = [rec for rec in recs if field(rec, 0, 2) == b"TX"]
    check(len(tx) == 1, f"S7 one TX line on the card: {len(tx)} of {len(recs)} records")
    if tx:
        t = tx[0]
        check(field(t, 0x20, 3) == b"DMR", f"S7 its Mode column says DMR, not DV: {field(t, 0x20, 3)!r}")
        check(field(t, 0x51, 8) == b"3112345", f"S7 Caller is our DMR id: {field(t, 0x51, 8)!r}")
        check(field(t, 0x5F, 8) == b"TG91", f"S7 Called is the talkgroup: {field(t, 0x5F, 8)!r}")
        check(field(t, 0x68, 8) == b"" and field(t, 0x71, 8) == b"",
              f"S7 RPT1 and RPT2 are cleared - RPT2 held the Frank mark: "
              f"{field(t, 0x68, 8)!r} {field(t, 0x71, 8)!r}")
        check(field(t, 0x49, 5) != b"", f"S7 RF Power is Kenwood's and survived: {field(t, 0x49, 5)!r}")
        check(field(t, 3, 16) != b"", f"S7 so did the date: {field(t, 3, 16)!r}")
        check(t[-2:] == b"\r\n" and t[0x1F:0x20] == b"\t" and t[0x59:0x5A] == b"\t" and t[0x67:0x68] == b"\t",
              "S7 and the correction left every tab where the format puts it")


if __name__ == "__main__":
    if not os.path.exists(FLASH):
        raise SystemExit(f"b_sdlog: {FLASH} is missing - make build/emu/flash.cwrx.bin")
    only = A.only.lower()
    if only in ("", "on"):
        session_on()
    if only in ("", "off"):
        session_off()
    if only in ("", "cw"):
        session_cw()
    if only in ("", "tx"):
        session_tx()
    print(("FAILED: " + "; ".join(b_gate.fails)) if b_gate.fails else "b_sdlog: all rows passed")
    sys.exit(1 if b_gate.fails else 0)
