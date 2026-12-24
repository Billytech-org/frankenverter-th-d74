#!/usr/bin/env python3
"""Channels import for the wizard (step 7): CPS CSV files in, TH-D74 memory channels out.

Reads Anytone (Channel.CSV + TalkGroups.CSV + Zone.CSV), OpenGD77 (Channels.csv + Contacts.csv + Zones.csv), CHIRP
and our own generic template, maps each row to a TH-D74 memory channel (a DMR row becomes a DV channel with the
Frank route RPT1 `DMR<slot>C<cc>`, UR `TG<n>` / `<n>` / `P<n>`, RPT2 `FRANK  G`), and writes the planned channels
into a copy of the user's .d74 for Menu 810. Design and the mapping table: docs/CHANNELS_IMPORT.md.

The record codec here is the part of franken-suite `core/d74.py` a new channel needs (same author, same licence),
cut down to building a record from the radio's own blank: an import never edits an existing record in place, it
replaces the whole record, flag and name of each planned channel and nothing else. One deliberate difference: a
Frank channel is DV here (d74.py makes it DR when RPT2 is set) because `ME` cannot write DR and the channel route is
measured on DV (memch M3).

Runs under CPython and Pyodide; standard library only. Formats are from public CPS documentation and the files
themselves; no CPS or CHIRP code was read or copied.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field

# ---- the store (franken-suite core/d74.py, chapter 44) ------------------------------------------------
HEADER_LEN = 0x100
STORE_LEN = 0x50000
FLAGS_OFFSET, FLAG_LEN = 0x2000, 4
RECORD_OFFSET, RECORD_LEN, RECORDS_PER_BLOCK, BLOCK_LEN = 0x4000, 40, 6, 0x100
NAME_OFFSET, NAME_LEN = 0x10000, 16
CHANNEL_COUNT = 1000
GROUP_COUNT = 30
EMPTY = 0xFF

STEPS_HZ = (5_000, 6_250, 8_330, 9_000, 10_000, 12_500, 15_000, 20_000, 25_000, 30_000, 50_000, 100_000)
STEP_PREFERENCE = (12_500, 6_250, 5_000, 25_000, 10_000)
CTCSS_HZ = (
    67.0, 69.3, 71.9, 74.4, 77.0, 79.7, 82.5, 85.4, 88.5, 91.5, 94.8, 97.4, 100.0, 103.5, 107.2, 110.9,
    114.8, 118.8, 123.0, 127.3, 131.8, 136.5, 141.3, 146.2, 151.4, 156.7, 159.8, 162.2, 165.5, 167.9,
    171.3, 173.8, 177.3, 179.9, 183.5, 186.2, 189.9, 192.8, 196.6, 199.5, 203.5, 206.5, 210.7, 218.1,
    225.7, 229.1, 233.6, 241.8, 250.3, 254.1,
)
DCS_CODES = (
    23, 25, 26, 31, 32, 36, 43, 47, 51, 53, 54, 65, 71, 72, 73, 74, 114, 115, 116, 122, 125, 131, 132, 134,
    143, 145, 152, 155, 156, 162, 165, 172, 174, 205, 212, 223, 225, 226, 243, 244, 245, 246, 251, 252, 255,
    261, 263, 265, 266, 271, 274, 306, 311, 315, 325, 331, 332, 343, 346, 351, 356, 364, 365, 371, 411, 412,
    413, 423, 431, 432, 445, 446, 452, 454, 455, 462, 464, 465, 466, 503, 506, 516, 523, 526, 532, 546, 565,
    606, 612, 624, 627, 631, 632, 654, 662, 664, 703, 712, 723, 731, 732, 734, 743, 754,
)
BAND_EDGES = (
    (0, 0x03), (1_710_000, 0x04), (29_700_000, 0x05), (76_000_000, 0x06), (108_000_000, 0x07),
    (136_000_000, 0x08), (174_000_000, 0x09), (216_000_000, 0x01), (260_000_000, 0x0A),
    (410_000_000, 0x0B), (470_000_000, 0x0C), (1_000_000_000, 0x0B),
)
#: Band A ranges a Frank (DMR) channel may sit in.
BAND_A = ((136_000_000, 174_000_000), (216_000_000, 260_000_000), (410_000_000, 470_000_000))
MAX_OFFSET_HZ = 100_000_000

# record bytes
R_FREQ, R_OFFSET, R_STEP, R_MODE, R_TONEFLAGS, R_TONE, R_CTCSS, R_DCS, R_CROSS = 0, 4, 8, 9, 10, 11, 12, 13, 14
R_UR, R_RPT1, R_RPT2, R_DSQ = 15, 23, 31, 39
CALL_LEN = 8
TONE_BIT, CTCSS_BIT, DCS_BIT = 0x80, 0x40, 0x20
MODE_BYTE = {"FM": 0x00, "NFM": 0x68, "DMR": 0x18}     # FM nibble 0; NFM nibble 6 + narrow; DV nibble 1 + narrow
#: What the radio writes for a channel it creates (d74.BLANK_RECORD, measured chapter 44).
BLANK_RECORD = b"\x00" * 15 + b"CQCQCQ\x00\x00" + b"DIRECT\x00\x00" + b"DIRECT\x00\x00" + b"\x00"
assert len(BLANK_RECORD) == RECORD_LEN
FRANK_MARK = "FRANK  G"
ALL_CALL = 16777215

# route validation, as tools/franklist.py MODES (DMR)
RPT1_RE = re.compile(r"^DMR[12]?C([0-9]|1[0-5])$")
UR_RE = re.compile(r"^(TG[0-9]{1,6}|[0-9]{7,8}|P[0-9]{1,7})$")


# Memory group names (docs/CHANNELS_IMPORT.md 3a, measured in the emulator 2026-12-24): store 0x14800 + 16*g,
# g 0-29, 16 bytes ASCII NUL-padded, no checksum. Slot 30 (0x149E0) is "Weather" (the WX group): never written.
GROUP_NAME_OFFSET = 0x14800
GROUP_NAME_LEN = 16
WEATHER_SLOT = 30
# The characters the radio shows from a written name (measured, docs/CHANNELS_IMPORT.md 3a); anything else -> MAP.
GROUP_NAME_CHARS = frozenset(chr(c) for c in range(0x20, 0x7F))
GROUP_NAME_MAP = {"\u2013": "-", "\u2014": "-", "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
                  "\t": " ", "\u00a0": " "}


def group_name_offset(g: int) -> int:
    if not 0 <= g < GROUP_COUNT:
        raise ValueError(f"group {g}: 0-{GROUP_COUNT - 1} (slot {WEATHER_SLOT} is the Weather group, never written)")
    return GROUP_NAME_OFFSET + GROUP_NAME_LEN * g


def group_name_fit(name: str) -> tuple[str, list]:
    """The name as the radio will hold it (mapped to GROUP_NAME_CHARS, cut to 16) and a warning per change."""
    import unicodedata
    warn, out = [], []
    for ch in name.strip():
        if ch in GROUP_NAME_CHARS:
            out.append(ch)
            continue
        alt = GROUP_NAME_MAP.get(ch) or unicodedata.normalize("NFKD", ch).encode("ascii", "ignore").decode()
        alt = "".join(x for x in alt if x in GROUP_NAME_CHARS)
        out.append(alt or "_")
        warn.append(f"{ch!r} -> {alt or '_'!r} (the radio cannot show it)")
    s = "".join(out).strip()
    if len(s) > GROUP_NAME_LEN:
        warn.append(f"cut to {GROUP_NAME_LEN} characters: {s[:GROUP_NAME_LEN]!r} (was {s!r})")
        s = s[:GROUP_NAME_LEN].rstrip()
    return s, warn


def record_offset(n: int) -> int:
    return RECORD_OFFSET + (n // RECORDS_PER_BLOCK) * BLOCK_LEN + (n % RECORDS_PER_BLOCK) * RECORD_LEN


def flag_offset(n: int) -> int:
    return FLAGS_OFFSET + n * FLAG_LEN


def name_offset(n: int) -> int:
    return NAME_OFFSET + n * NAME_LEN


def band_index(hz: int) -> int:
    band = BAND_EDGES[0][1]
    for edge, value in BAND_EDGES:
        if hz >= edge:
            band = value
    return band


def in_band_a(hz: int) -> bool:
    return any(lo <= hz < hi for lo, hi in BAND_A)


# ---- the imported channel -------------------------------------------------------------------------------
@dataclass
class Chan:
    name: str
    rx_hz: int
    tx_hz: int | None              # None = RX only / no TX given
    mode: str                      # DMR, FM, NFM
    cc: int | None = None
    slot: int | None = None
    tg: int | None = None
    call: str = "group"            # group / private / all
    zone: str = ""
    zones: list = field(default_factory=list)
    tone_tx: str | None = None     # "88.5" or "D023N"
    tone_rx: str | None = None
    source: str = ""
    group: int | None = None       # from the generic template, else set by assign_groups
    group_name: str = ""
    warnings: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    unsupported: list = field(default_factory=list)


class FormatError(ValueError):
    pass


def _norm(h: str) -> str:
    return re.sub(r"\s+", " ", (h or "").strip().strip('"').lstrip("﻿").strip()).lower()


def _rows(text: str):
    text = text.lstrip("﻿")
    first = text.splitlines()[0] if text.strip() else ""
    delim = max((",", ";", "\t"), key=first.count)
    rdr = csv.reader(io.StringIO(text), delimiter=delim)
    rows = [r for r in rdr if any(c.strip() for c in r)]
    if not rows:
        raise FormatError("the file is empty")
    head = [_norm(h) for h in rows[0]]
    return head, [dict(zip(head, (c.strip() for c in r))) for r in rows[1:]]


def _hz(s: str) -> int | None:
    s = (s or "").strip()
    if not s or s.lower() in ("off", "none", "-"):
        return None
    if "." not in s and s.isdigit() and int(s) > 1_000_000:
        return int(s)
    try:
        return int(round(float(s) * 1_000_000))
    except ValueError:
        raise FormatError(f"{s!r} is not a frequency") from None


def _tone(s: str) -> str | None:
    """Normalise a tone: None, '88.5' (CTCSS), or 'D023N' / 'D023I' (DCS)."""
    s = (s or "").strip().upper()
    if not s or s in ("OFF", "NONE", "0", "0.0"):
        return None
    m = re.match(r"^D?(\d{3})([NI])?$", s) if s.startswith("D") else None
    if m:
        return f"D{int(m.group(1)):03d}{m.group(2) or 'N'}"
    try:
        return f"{float(s.rstrip('HZ').strip()):.1f}"
    except ValueError:
        raise FormatError(f"{s!r} is not a tone") from None


def _int(s: str) -> int | None:
    s = (s or "").strip()
    return int(s) if s.isdigit() else None


# ---- format detection and parsers --------------------------------------------------------------------
SIGNATURES = {
    "anytone-channels": {"channel name", "receive frequency", "transmit frequency", "channel type", "color code"},
    "anytone-talkgroups": {"radio id", "name", "call type"},
    "anytone-zones": {"zone name", "zone channel member"},
    "opengd77-channels": {"channel name", "rx frequency", "tx frequency", "colour code", "timeslot"},
    "opengd77-contacts": {"contact name", "id", "id type"},
    "opengd77-zones": {"zone name", "channel1"},
    "chirp": {"location", "name", "frequency", "duplex", "offset", "tone"},
    "generic": {"name", "rx mhz", "tx mhz", "mode"},
}
FORMAT_LABEL = {
    "anytone-channels": "Anytone channels", "anytone-talkgroups": "Anytone talk groups",
    "anytone-zones": "Anytone zones", "opengd77-channels": "OpenGD77 channels",
    "opengd77-contacts": "OpenGD77 contacts", "opengd77-zones": "OpenGD77 zones", "chirp": "CHIRP",
    "generic": "Frank template",
}


def detect(text: str) -> str:
    head, _ = _rows(text)
    hs = set(head)
    for fmt, need in SIGNATURES.items():
        if need <= hs:
            return fmt
    raise FormatError("not a format this page reads (Anytone, OpenGD77, CHIRP or the Frank template)")


ANYTONE_UNSUPPORTED = [("receive group list", "RX group list"), ("busy lock/tx permit", "TX admit"),
                       ("aes digital encryption", "encryption"), ("digital encryption", "encryption"),
                       ("transmit power", "per-channel power"), ("radio id", "per-channel radio ID"),
                       ("scan list", "scan list"), ("talk around(simplex)", "talkaround"),
                       ("aprs rx", "APRS")]
_NOT_SET = {"", "off", "none", "normal encryption", "always", "0", "current", "1", "default"}


def _unsupported(row, pairs):
    out = []
    for col, label in pairs:
        v = row.get(col, "").strip().lower()
        if v and v not in _NOT_SET and label not in out:
            out.append(label)
    return out


def _call_type(s: str) -> str:
    s = (s or "").lower()
    if "private" in s:
        return "private"
    if s.replace(" ", "") in ("allcall", "all"):
        return "all"
    return "group"


def parse_anytone_channels(text, src, talkgroups):
    _, rows = _rows(text)
    out = []
    for i, r in enumerate(rows, 2):
        kind = r.get("channel type", "").upper()
        digital = kind.startswith("D") or "TX D" in kind
        bw = r.get("band width", "").upper()
        mode = "DMR" if digital else ("NFM" if bw.startswith("12") else "FM")
        c = Chan(name=r.get("channel name", ""), rx_hz=_hz(r.get("receive frequency")) or 0,
                 tx_hz=_hz(r.get("transmit frequency")), mode=mode, source=f"{src}:{i}")
        if "+" in kind:
            c.warnings.append(f"mixed A+D channel imported as {'DMR' if digital else 'analogue'} only")
        if digital:
            c.cc = _int(r.get("color code"))
            c.slot = _int(r.get("slot"))
            c.call = _call_type(r.get("contact call type"))
            c.tg = _int(r.get("contact tg/dmr id"))
            if c.tg is None:
                hit = talkgroups.get(r.get("contact", "").lower())
                if hit:
                    c.tg, c.call = hit
                elif r.get("contact"):
                    c.errors.append(f"contact {r.get('contact')!r} is not in the talk group file")
        else:
            c.tone_rx = _tone(r.get("ctcss/dcs decode"))
            c.tone_tx = _tone(r.get("ctcss/dcs encode"))
        c.unsupported = _unsupported(r, ANYTONE_UNSUPPORTED)
        out.append(c)
    return out


def parse_anytone_talkgroups(text):
    _, rows = _rows(text)
    return {r.get("name", "").lower(): (_int(r.get("radio id")), _call_type(r.get("call type")))
            for r in rows if _int(r.get("radio id")) is not None}


def parse_anytone_zones(text):
    _, rows = _rows(text)
    return [(r.get("zone name", ""), [m.strip() for m in r.get("zone channel member", "").split("|") if m.strip()])
            for r in rows]


def parse_opengd77_contacts(text):
    _, rows = _rows(text)
    return {r.get("contact name", "").lower(): (_int(r.get("id")), _call_type(r.get("id type")))
            for r in rows if _int(r.get("id")) is not None}


def parse_opengd77_zones(text):
    head, rows = _rows(text)
    cols = [h for h in head if re.match(r"^channel\d+$", h)]
    return [(r.get("zone name", ""), [r[c] for c in cols if r.get(c)]) for r in rows]


def parse_opengd77_channels(text, src, contacts):
    _, rows = _rows(text)
    out = []
    for i, r in enumerate(rows, 2):
        digital = r.get("channel type", "").lower().startswith("digital")
        bw = r.get("bandwidth (khz)", "")
        mode = "DMR" if digital else ("NFM" if bw.startswith("12") else "FM")
        c = Chan(name=r.get("channel name", ""), rx_hz=_hz(r.get("rx frequency")) or 0,
                 tx_hz=_hz(r.get("tx frequency")), mode=mode, source=f"{src}:{i}")
        if r.get("rx only", "").lower() in ("yes", "true", "1"):
            c.tx_hz = None
        if digital:
            c.cc = _int(r.get("colour code"))
            c.slot = _int(r.get("timeslot"))
            contact = r.get("contact", "")
            if contact and contact.lower() != "none":
                hit = contacts.get(contact.lower())
                if hit:
                    c.tg, c.call = hit
                else:
                    c.errors.append(f"contact {contact!r} is not in the contacts file")
            if r.get("tg list", "").lower() not in ("", "none"):
                c.unsupported.append("RX group list")
        else:
            c.tone_rx = _tone(r.get("rx tone"))
            c.tone_tx = _tone(r.get("tx tone"))
        if r.get("power", "").lower() not in ("", "master", "default"):
            c.unsupported.append("per-channel power")
        if r.get("dmr id", "").lower() not in ("", "none"):
            c.unsupported.append("per-channel radio ID")
        out.append(c)
    return out


def parse_chirp(text, src):
    _, rows = _rows(text)
    out = []
    for i, r in enumerate(rows, 2):
        rx = _hz(r.get("frequency")) or 0
        mode = r.get("mode", "FM").upper()
        c = Chan(name=r.get("name", ""), rx_hz=rx, tx_hz=rx, mode="NFM" if mode == "NFM" else "FM",
                 source=f"{src}:{i}")
        if mode not in ("FM", "NFM"):
            c.errors.append(f"CHIRP mode {mode} is not imported here (FM and NFM only)")
        duplex, off = r.get("duplex", ""), _hz(r.get("offset")) or 0
        if duplex == "+":
            c.tx_hz = rx + off
        elif duplex == "-":
            c.tx_hz = rx - off
        elif duplex == "split":
            c.tx_hz = off
        elif duplex == "off":
            c.tx_hz = None
        t = r.get("tone", "")
        if t == "Tone":
            c.tone_tx = _tone(r.get("rtonefreq"))
        elif t == "TSQL":
            c.tone_tx = c.tone_rx = _tone(r.get("ctonefreq"))
        elif t == "DTCS":
            pol = (r.get("dtcspolarity") or "NN")[:1]
            c.tone_tx = c.tone_rx = _tone(f"D{int(r.get('dtcscode') or 23):03d}{'I' if pol == 'R' else 'N'}")
        elif t == "Cross":
            c.tone_tx = _tone(r.get("rtonefreq"))
            c.warnings.append("CHIRP cross tone imported as Tone on TX only")
        out.append(c)
    return out


def parse_generic(text, src):
    _, rows = _rows(text)
    out = []
    for i, r in enumerate(rows, 2):
        mode = r.get("mode", "").upper()
        c = Chan(name=r.get("name", ""), rx_hz=_hz(r.get("rx mhz")) or 0, tx_hz=_hz(r.get("tx mhz")),
                 mode=mode, cc=_int(r.get("colour code")), slot=_int(r.get("slot")), tg=_int(r.get("talkgroup")),
                 call=_call_type(r.get("call type")), tone_tx=_tone(r.get("tone tx")),
                 tone_rx=_tone(r.get("tone rx")), source=f"{src}:{i}", group=_int(r.get("group")),
                 group_name=r.get("group name", ""))
        if mode not in ("DMR", "FM", "NFM"):
            c.errors.append(f"mode {mode!r}: DMR, FM or NFM")
        if c.group_name:
            c.zones = [c.group_name]
        out.append(c)
    return out


def import_files(files: dict) -> tuple[list, list]:
    """Parse several files at once ({filename: text}). Returns (channels, file report [(name, format or error)])."""
    kinds, report = {}, []
    for name, text in files.items():
        try:
            fmt = detect(text)
            kinds[name] = fmt
            report.append((name, FORMAT_LABEL[fmt]))
        except FormatError as e:
            report.append((name, f"not read: {e}"))
    tgs, contacts, zones, chans = {}, {}, [], []
    for name, fmt in kinds.items():
        if fmt == "anytone-talkgroups":
            tgs.update(parse_anytone_talkgroups(files[name]))
        elif fmt == "opengd77-contacts":
            contacts.update(parse_opengd77_contacts(files[name]))
        elif fmt in ("anytone-zones", "opengd77-zones"):
            zones += (parse_anytone_zones if fmt == "anytone-zones" else parse_opengd77_zones)(files[name])
    for name, fmt in kinds.items():
        if fmt == "anytone-channels":
            chans += parse_anytone_channels(files[name], name, tgs)
        elif fmt == "opengd77-channels":
            chans += parse_opengd77_channels(files[name], name, contacts)
        elif fmt == "chirp":
            chans += parse_chirp(files[name], name)
        elif fmt == "generic":
            chans += parse_generic(files[name], name)
    by_name = {}
    for c in chans:
        by_name.setdefault(c.name.lower(), []).append(c)
    for zname, members in zones:
        for m in members:
            for c in by_name.get(m.lower(), []):
                c.zones.append(zname)
    for c in chans:
        if c.zones and not c.zone:
            c.zone = c.zones[0]
            if len(c.zones) > 1:
                c.warnings.append(f"in {len(c.zones)} zones; the TH-D74 keeps one group per channel: "
                                  f"{c.zone!r} used")
        check(c)
    return chans, report


# ---- mapping --------------------------------------------------------------------------------------------
def ur_for(tg: int | None, call: str) -> str:
    if tg is None:
        raise ValueError("no talk group or contact")
    if call == "all" or tg == ALL_CALL:
        raise ValueError("All Call cannot be a channel route")
    if call == "private":
        if not 1 <= tg <= 9_999_999:
            raise ValueError(f"private id {tg}: at most 7 digits fit UR")
        return f"P{tg}"
    if not 1 <= tg <= 99_999_999:
        raise ValueError(f"talk group {tg}: 1 to 8 digits")
    return f"TG{tg}" if tg <= 999_999 else str(tg)


def _step(hz: int) -> int:
    for s in STEP_PREFERENCE:
        if hz % s == 0:
            return s
    return 0


def check(c: Chan) -> Chan:
    """Fill c.errors / c.warnings for the TH-D74 (idempotent: clears what it adds first)."""
    c.errors = [e for e in c.errors if not e.startswith("TH-D74:")]
    c.warnings = [w for w in c.warnings if not w.startswith("TH-D74:")]
    err, warn = (lambda s: c.errors.append("TH-D74: " + s)), (lambda s: c.warnings.append("TH-D74: " + s))
    if not 0 < c.rx_hz <= 1_300_000_000:
        err("no usable RX frequency")
        return c
    if c.tx_hz is None:
        warn("RX only in the source; TX is not inhibited on the TH-D74")
    elif band_index(c.tx_hz) != band_index(c.rx_hz):
        err("TX is on another band (cross-band); the memory record has no split frequency")
    elif abs(c.tx_hz - c.rx_hz) > MAX_OFFSET_HZ:
        err("offset over 100 MHz")
    if not _step(c.rx_hz):
        warn("frequency is off every 5/6.25 kHz step; stored as is with a 5 kHz step")
    if c.mode == "DMR":
        if not in_band_a(c.rx_hz):
            err("Frank digital modes are band A only (136-174, 216-260, 410-470 MHz)")
        if c.cc is None or not 0 <= c.cc <= 15:
            err(f"colour code {c.cc}: 0-15")
        if c.slot not in (1, 2):
            if c.slot is None:
                warn("no time slot; the channel uses the menu slot")
            else:
                err(f"time slot {c.slot}: 1 or 2")
        try:
            ur_for(c.tg, c.call)
        except ValueError as e:
            err(str(e))
    else:
        for t in (c.tone_tx, c.tone_rx):
            if t and not t.startswith("D") and float(t) not in CTCSS_HZ:
                err(f"tone {t} Hz is not in the radio's 50-tone table")
            if t and t.startswith("D") and int(t[1:4]) not in DCS_CODES:
                err(f"DCS {t} is not a standard code")
        if c.tone_rx and c.tone_rx != c.tone_tx:
            warn("different RX and TX tones: imported as Tone on TX only")
        if (c.tone_tx or "").endswith("I"):
            warn("inverted DCS is not kept")
    clean = re.sub(r"[^\x20-\x7e]", "", c.name)
    if len(clean) > NAME_LEN:
        warn(f"name cut to 16: {clean[:NAME_LEN]!r}")
    for u in c.unsupported:
        warn(f"not carried: {u}")
    return c


def radio_name(c: Chan) -> str:
    clean = re.sub(r"[^\x20-\x7e]", "", c.name).strip()
    return (clean or f"{c.rx_hz / 1e6:.4f}")[:NAME_LEN]


def route(c: Chan) -> tuple[str, str, str]:
    """(UR, RPT1, RPT2) for a DMR channel."""
    rpt1 = f"DMR{c.slot if c.slot in (1, 2) else ''}C{c.cc}"
    ur = ur_for(c.tg, c.call)
    assert RPT1_RE.match(rpt1) and UR_RE.match(ur), (rpt1, ur)
    return ur, rpt1, FRANK_MARK


def _call(s: str) -> bytes:
    return s.encode("ascii")[:CALL_LEN].ljust(CALL_LEN, b"\x00")


def build_record(c: Chan) -> bytes:
    """The 40-byte record for an imported channel, on the radio's own blank."""
    if c.errors:
        raise ValueError(f"{c.source}: {c.errors[0]}")
    rec = bytearray(BLANK_RECORD)
    rec[R_FREQ:R_FREQ + 4] = c.rx_hz.to_bytes(4, "little")
    tx = c.rx_hz if c.tx_hz is None else c.tx_hz
    rec[R_OFFSET:R_OFFSET + 4] = abs(tx - c.rx_hz).to_bytes(4, "little")
    step = _step(c.rx_hz) or 5_000
    rec[R_STEP] = STEPS_HZ.index(step) << 4
    rec[R_MODE] = MODE_BYTE[c.mode]
    flags = 0 if tx == c.rx_hz else (1 if tx > c.rx_hz else 2)
    rec[R_TONE], rec[R_CTCSS], rec[R_DCS] = 8, 8, 0          # the radio's defaults: 88.5 / 88.5 / 023
    if c.mode == "DMR":
        ur, rpt1, rpt2 = route(c)
        rec[R_UR:R_UR + 8], rec[R_RPT1:R_RPT1 + 8], rec[R_RPT2:R_RPT2 + 8] = _call(ur), _call(rpt1), _call(rpt2)
    else:
        t = c.tone_tx
        if t and t.startswith("D"):
            if c.tone_rx == t:
                flags |= DCS_BIT
                rec[R_DCS] = DCS_CODES.index(int(t[1:4]))
        elif t:
            if c.tone_rx == t:
                flags |= CTCSS_BIT
                rec[R_CTCSS] = CTCSS_HZ.index(float(t))
            else:
                flags |= TONE_BIT
            rec[R_TONE] = CTCSS_HZ.index(float(t))
    rec[R_TONEFLAGS] = flags
    return bytes(rec)


# ---- groups, numbers, plan ------------------------------------------------------------------------------
def assign_groups(chans: list, merge: dict | None = None) -> list:
    """Zone -> group 0-29 by first appearance; `merge` maps a zone name to a group number (the user's choice).
    Returns the group names [(number, name)]. Raises ValueError past 30 groups."""
    merge = dict(merge or {})
    names: dict[int, str] = {}
    for g, z in ((g, z) for z, g in merge.items()):
        names.setdefault(g, z)
    nxt = 0
    for c in chans:
        if c.group is not None and not c.zone:
            names.setdefault(c.group, c.group_name)
            continue
        if not c.zone:
            c.group = 0
            continue
        if c.zone not in merge:
            while nxt in names:
                nxt += 1
            if nxt >= GROUP_COUNT:
                raise ValueError(f"more than {GROUP_COUNT} zones: merge some (zone {c.zone!r} has no group left)")
            merge[c.zone] = nxt
            names[nxt] = c.zone
        c.group = merge[c.zone]
        if not 0 <= c.group < GROUP_COUNT:
            raise ValueError(f"group {c.group}: 0-29")
    return sorted(names.items())


def used_channels(d74: bytes) -> dict:
    """{number: name} for the channels that exist in a .d74 (flag byte 0 != 0xFF)."""
    st = d74[HEADER_LEN:]
    out = {}
    for n in range(CHANNEL_COUNT):
        if st[flag_offset(n)] != EMPTY:
            o = name_offset(n)
            out[n] = st[o:o + NAME_LEN].split(b"\x00")[0].decode("latin-1").replace("\xff", "").strip()
    return out


def plan(chans: list, start: int, used: dict | None = None, overwrite: bool = False, end: int = CHANNEL_COUNT - 1) -> list:
    """[(number, chan)] for the error-free channels in the order given, from `start`, skipping used numbers unless
    `overwrite`. Nothing is placed past `end`: raises ValueError if they do not fit."""
    used = used or {}
    n, out = start, []
    for c in chans:
        if c.errors:
            continue
        while not overwrite and n in used:
            n += 1
        if n > end:
            raise ValueError(f"the channels do not fit: {len(out)} placed, channel {end} reached")
        out.append((n, c))
        n += 1
    return out


def apply_d74(d74: bytes, placed: list, group_names: dict | None = None) -> bytes:
    """A copy of the .d74 with each planned channel's record, flag and name written, and the name of each group in
    `group_names` {g: name} that a placed channel uses (other groups, an empty name and slot 30 are never written;
    the name goes through group_name_fit, NUL-padded to 16). Nothing else changes."""
    if len(d74) < HEADER_LEN + STORE_LEN or d74[0x10:0x16] != b"TH-D74" and d74[:6] != b"TH-D74":
        raise ValueError("not a TH-D74 .d74 file")
    out = bytearray(d74)
    for n, c in placed:
        if not 0 <= n < CHANNEL_COUNT:
            raise ValueError(f"channel {n}: 0-999")
        b = HEADER_LEN
        out[b + record_offset(n):b + record_offset(n) + RECORD_LEN] = build_record(c)
        out[b + flag_offset(n):b + flag_offset(n) + FLAG_LEN] = bytes([band_index(c.rx_hz), 0, c.group or 0, 0xFF])
        out[b + name_offset(n):b + name_offset(n) + NAME_LEN] = radio_name(c).encode("ascii").ljust(NAME_LEN, b"\x00")
    used = {c.group or 0 for _, c in placed}
    for g, name in (group_names or {}).items():
        g = int(g)
        o = b + group_name_offset(g)
        txt = group_name_fit(name or "")[0]
        if g in used and txt:
            out[o:o + GROUP_NAME_LEN] = txt.encode("ascii").ljust(GROUP_NAME_LEN, b"\x00")
    return bytes(out)


def read_group_name(d74: bytes, g: int) -> str:
    o = HEADER_LEN + group_name_offset(g)
    return d74[o:o + GROUP_NAME_LEN].split(b"\x00")[0].decode("latin-1")


def read_channel(d74: bytes, n: int) -> dict:
    """Decode one channel back out of a .d74 (the fields an import writes), for the read-back check."""
    st = d74[HEADER_LEN:]
    r = st[record_offset(n):record_offset(n) + RECORD_LEN]
    f = st[flag_offset(n):flag_offset(n) + FLAG_LEN]
    txt = lambda b: b.split(b"\x00")[0].decode("latin-1")
    shift = r[R_TONEFLAGS] & 3
    off = int.from_bytes(r[R_OFFSET:R_OFFSET + 4], "little")
    rx = int.from_bytes(r[R_FREQ:R_FREQ + 4], "little")
    return {"used": f[0] != EMPTY, "rx_hz": rx, "tx_hz": rx + off if shift == 1 else rx - off if shift == 2 else rx,
            "mode_byte": r[R_MODE], "ur": txt(r[R_UR:R_UR + 8]), "rpt1": txt(r[R_RPT1:R_RPT1 + 8]),
            "rpt2": txt(r[R_RPT2:R_RPT2 + 8]), "group": f[2], "tone_flags": r[R_TONEFLAGS] & 0xF0,
            "tone": CTCSS_HZ[r[R_TONE]], "ctcss": CTCSS_HZ[r[R_CTCSS]], "dcs": DCS_CODES[r[R_DCS]],
            "name": txt(st[name_offset(n):name_offset(n) + NAME_LEN])}


GENERIC_COLS = ["Name", "RX MHz", "TX MHz", "Mode", "Colour Code", "Slot", "Talkgroup", "Call Type", "Group",
                "Group Name", "Tone TX", "Tone RX", "Channel"]


def result_csv(placed: list, group_names: dict | None = None) -> str:
    """The plan in the Frank template format (output c); it reads back in with parse_generic."""
    group_names = group_names or {}
    s = io.StringIO()
    w = csv.writer(s, lineterminator="\r\n")
    w.writerow(GENERIC_COLS)
    mhz = lambda hz: "" if hz is None else f"{hz / 1e6:.6f}".rstrip("0").rstrip(".")
    for n, c in placed:
        dmr = c.mode == "DMR"
        w.writerow([radio_name(c), mhz(c.rx_hz), mhz(c.tx_hz), c.mode, c.cc if dmr else "", c.slot or "" if dmr else "",
                    c.tg if dmr else "", c.call.capitalize() if dmr else "", c.group or 0,
                    group_names.get(c.group or 0, c.zone), c.tone_tx or "", c.tone_rx or "", n])
    return s.getvalue()


TEMPLATE = (",".join(GENERIC_COLS[:-1]) + "\r\n"
            "N0PFXX Local TG,438.5,431.1,DMR,1,2,91,Group,1,Local,,\r\n"
            "N0PFXX Parrot,438.5,431.1,DMR,1,2,9990,Private,1,Local,,\r\n"
            "Simplex FM,145.55,145.55,FM,,,,,2,Analogue,,\r\n")


# ---- the page's entry point (radio-worker.js "chan") -----------------------------------------------------
# Owner decision 2026-12-24: imported channels go to a fixed Frank block 500-999. Channels 0-499 are never written.
FRANK_FIRST = 500
FRANK_LAST = 999
FRANK_SIZE = FRANK_LAST - FRANK_FIRST + 1          # 500 channels

def first_free_run(used: dict, count: int, start: int = 0) -> int:
    """The first channel number from `start` with `count` free numbers in a row; `start` if there is none."""
    n = start
    while n + count <= CHANNEL_COUNT:
        clash = [k for k in range(n, n + count) if k in used]
        if not clash:
            return n
        n = clash[-1] + 1
    return start


def _mhz(hz):
    return None if hz is None else round(hz / 1e6, 6)


def web(req_json: str, base=None, out_path: str | None = None) -> str:
    """One stateless call per change in step 7. `req`: files {name: text}, order [import index...], off [index...]
    (rows the user unticked), on [index...] (analogue rows the user ticked), merge {zone: group}, start (None =
    FRANK_FIRST; must lie in the Frank block), overwrite (replace occupied numbers in the block; default True),
    analogue (tick every FM row). `base`: the .d74 the channels go into (bytes) or None. With `out_path`, the
    finished .d74 is written there when nothing blocks it.
    names {group: name} (the user's edits of the group names; default the zone name).
    Owner decisions 2026-12-24: group names are written to the radio for the groups the placed channels use (only
    those slots; 16 chars, radio charset, a warning per change); FM rows are imported but unticked; a channel in
    several zones goes to its first zone; channels go to 500-999 only."""
    import json
    req = json.loads(req_json)
    chans, report = import_files(req.get("files") or {})
    order = [i for i in (req.get("order") or []) if 0 <= i < len(chans)]
    order += [i for i in range(len(chans)) if i not in order]
    on = set(req.get("on") or [])
    off = set(req.get("off") or []) - on
    if not req.get("analogue"):
        off |= {i for i, c in enumerate(chans) if c.mode != "DMR" and i not in on}
    group_error, groups = None, []
    try:
        groups = assign_groups(chans, {k: int(v) for k, v in (req.get("merge") or {}).items()})
    except ValueError as e:
        group_error = str(e)
    if base is not None and type(base).__name__ == "JsNull":
        base = None
    if out_path is not None and type(out_path).__name__ == "JsNull":
        out_path = None
    if base is not None:
        base = bytes(base.to_py() if hasattr(base, "to_py") else base)      # a Uint8Array JsProxy under Pyodide
    used = used_channels(base) if base else {}
    picked = [chans[i] for i in order if i not in off and not chans[i].errors]
    start = req.get("start")
    start = FRANK_FIRST if start in (None, "") else int(start)
    overwrite = req.get("overwrite", True)
    placed, plan_error = [], None
    if not FRANK_FIRST <= start <= FRANK_LAST:
        plan_error = f"the first channel must be {FRANK_FIRST}-{FRANK_LAST} (the Frank block); {start} is outside it"
    elif len(picked) > FRANK_LAST - start + 1:
        plan_error = (f"{len(picked)} channels ticked, but channels {start}-{FRANK_LAST} hold "
                      f"{FRANK_LAST - start + 1}: untick some")
    else:
        try:
            placed = plan(picked, start, used, bool(overwrite), FRANK_LAST)
        except ValueError as e:
            plan_error = str(e)
    number = {id(c): n for n, c in placed}
    edits = {int(k): str(v) for k, v in (req.get("names") or {}).items()}
    used_groups = sorted({c.group or 0 for _, c in placed})
    gnames, gname_rows = {}, []
    for g in used_groups:
        src = edits.get(g, dict(groups).get(g, ""))
        txt, warn = group_name_fit(src)
        old = read_group_name(base, g) if base else None
        if txt:
            gnames[g] = src
        else:
            warn = warn + ["no name: the radio's own name is kept"]
        gname_rows.append({"group": g, "name": txt, "source": src, "old": old, "warnings": warn, "write": bool(txt)})
    rows = []
    for i in order:
        c = chans[i]
        n = number.get(id(c))
        try:
            rt = " / ".join(route(c)[:2]) if c.mode == "DMR" and not c.errors else ""
        except (ValueError, AssertionError):
            rt = ""
        rows.append({"i": i, "on": i not in off and not c.errors, "number": n, "name": radio_name(c),
                     "source_name": c.name, "rx": _mhz(c.rx_hz), "tx": _mhz(c.tx_hz), "mode": c.mode, "route": rt,
                     "zone": c.zone, "group": c.group, "source": c.source, "warnings": c.warnings,
                     "errors": c.errors, "replaces": used.get(n) if n is not None else None})
    zones = sorted({c.zone for c in chans if c.zone})
    in_block = {n: used[n] for n in used if FRANK_FIRST <= n <= FRANK_LAST}
    taken = {n for n, _ in placed}
    res = {"ok": bool(placed) and not group_error and not plan_error, "files": report, "rows": rows,
           "groups": groups, "zones": {z: next(c.group for c in chans if c.zone == z) for z in zones},
           "start": start, "count": len(placed), "group_error": group_error, "plan_error": plan_error,
           "block": [FRANK_FIRST, FRANK_LAST], "block_used": len(in_block),
           "block_replaced": len([n for n in in_block if n in taken]),
           "block_kept": len([n for n in in_block if n not in taken]),
           "group_names": gname_rows,
           "csv": result_csv(placed, {**dict(groups), **{r["group"]: r["name"] for r in gname_rows if r["write"]}})
           if placed else "", "written": False}
    if out_path and base and res["ok"]:
        out = apply_d74(base, placed, gnames)
        for n, c in placed:
            got = read_channel(out, n)
            if not got["used"] or got["rx_hz"] != c.rx_hz or got["name"] != radio_name(c):
                raise RuntimeError(f"read-back of channel {n} does not match the plan")
        st_in, st_out = base[HEADER_LEN:], out[HEADER_LEN:]
        for n in range(CHANNEL_COUNT):
            if FRANK_FIRST <= n <= FRANK_LAST:
                continue
            for o, ln in ((record_offset(n), RECORD_LEN), (flag_offset(n), FLAG_LEN), (name_offset(n), NAME_LEN)):
                if st_in[o:o + ln] != st_out[o:o + ln]:
                    raise RuntimeError(f"channel {n} outside the Frank block changed")
        for g in range(WEATHER_SLOT + 2):          # 30 = Weather, 31 = the 0xFF row after it
            o = GROUP_NAME_OFFSET + GROUP_NAME_LEN * g
            if g not in gnames and st_in[o:o + GROUP_NAME_LEN] != st_out[o:o + GROUP_NAME_LEN]:
                raise RuntimeError(f"group name slot {g} changed but the import does not name it")
        for g, src in gnames.items():
            if read_group_name(out, g) != group_name_fit(src)[0]:
                raise RuntimeError(f"read-back of group {g}'s name does not match the plan")
        masked = bytearray(out)               # the whole file: only the planned channels and named groups may move
        for n, _ in placed:
            for o, ln in ((record_offset(n), RECORD_LEN), (flag_offset(n), FLAG_LEN), (name_offset(n), NAME_LEN)):
                masked[HEADER_LEN + o:HEADER_LEN + o + ln] = base[HEADER_LEN + o:HEADER_LEN + o + ln]
        for g in gnames:
            o = HEADER_LEN + group_name_offset(g)
            masked[o:o + GROUP_NAME_LEN] = base[o:o + GROUP_NAME_LEN]
        if bytes(masked) != bytes(base):
            raise RuntimeError("bytes outside the planned channels and group names changed")
        with open(out_path, "wb") as f:
            f.write(out)
        res["written"] = True
    return json.dumps(res)
