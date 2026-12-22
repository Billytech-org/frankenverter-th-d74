#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""Frank Mode settings in a TH-D74 configuration file (.d74), the programming-file side of the settings.

A .d74 file (Menu 800 save, Menu 810 load, MCP-D74) is the radio's 320 KiB settings store behind a 0x100-byte header
(TH-D74 emulator chapters 11, 13). Frank Mode keeps two blocks in a 0xFF tail after the first settings structure
(chapter 30; part B R3 proved 0x00FA0-0x00FFF free and covered by Menu 800 / 810):

Version 1 block, store 0x00FF0 (file 0x010F0), 16 bytes; every DSP module reads it:
    +0  'F' 'V'          +2  version 1 (stays 1: a 2 makes older modules turn transmit off)
    +3  flags            bit 0: Frank Mode receives; bit 1: Frank Mode transmits; other bits 1
    +4  DMR timeslot     1 or 2 (the slot a picked DMR route uses, and the reply slot when none is known)
    +5  rx_invert        RECEIVE polarity: 1 normal, 2 inverted, 0xFF (or anything else) = infer at runtime.
                        Was the v1 block's one spare byte, so this needs no version bump - and a bump was not
                        available anyway, because a version of 2 makes older modules turn transmit off. A module
                        that does not know the byte reads the rest of the block exactly as before. The value for
                        a given radio is read off fv_stat's dmr_pol after one successful DMR call: it is a
                        property of that radio's discriminator, not something a capture can tell you.
    +6  dmr_tx_adj       int16 LE, 48 kHz samples added to the DMR repeater slot timing (bench value)
    +8  radio id         uint32 LE, own DMR id (P25 too unless the extension gives one); 0 = not set
    +12 tx_trim          int16 LE, DIGITAL TRANSMIT FREQUENCY TRIM in Hz; positive = transmit higher.
                        Shifts Frank Mode (DMR / P25 / NXDN / YSF / M17) key-ups only - FM and stock D-STAR are
                        never shifted. Range +-1500 Hz, 1 Hz steps; 0xFFFF means none, which is what every block
                        written before 2026-12-14 holds and what this tool writes for a trim of 0. Derivation,
                        and the measurements it comes from: docs/TRIM.md. This radio needs about +450.
    +14 reserved (0xFF)
    +15 check            the 16 bytes sum to 0 mod 256

Extension, store 0x00FA0 (file 0x010A0), 80 bytes; the part-B ARM patch (Frank menu, picker) and module read it:
    +0  version 1        +1 entered bits (informational: 1 DMR TG, 2 P25 TG, 4 NXDN ID, 8 NXDN TG, 16 P25 ID)
    +2  DMR colour code  +3 reserved (0xFF)        +4 DMR TG uint32 (bits 0-23; bit 31 = private ID), 0 = none
    +8  P25 own id uint32 (0 = the DMR id)         +12 P25 NAC uint16          +14 P25 TG uint16, 0 = none
    +16 NXDN own id uint16, 0 = none               +18 NXDN RAN                +19 NXDN TG uint16, 0 = none
    +21 YSF DG-ID        +22 M17 CAN               +23 M17 destination, 8 characters, space padded
    +31 saved D-STAR route band A (UR, RPT1, RPT2; first byte 0xFF = none)     +55 the same for band B
    +79 check            the 80 bytes sum to 0 mod 256

No v1 block: receive and transmit on. A v1 block with a bad check: receive on, transmit off. No (or a bad)
extension: nothing entered (DMR / P25 / NXDN need the Frank menu before they transmit).

    frankcfg.py FILE.d74                                             show both blocks
    frankcfg.py FILE.d74 -o OUT.d74 [v1 options] [extension options]
      v1:        --rx on|off --tx on|off --slot 1|2 --adj N --id N --rx-invert auto|normal|inverted
                 --tx-trim HZ
      extension: --dmr-tg TG|P<id>|none --cc N --p25-id N --nac HEX --p25-tg N --nxdn-id N --ran N --nxdn-tg N
                 --dgid N --can N --m17-dest CALL
    frankcfg.py FILE.d74 -o OUT.d74 --clear | --clear-ext            remove a block (0xFF)
    --reset-ext   with extension options: replace an extension whose check is bad by the defaults plus the options
                  (without it a bad extension is refused, so no entered value is lost silently)
Options that change anything need -o. Errors exit with status 2.

Start from a file the radio saved (Menu 800): the header carries the radio's identity, and the loader refuses a
file from another model. Load OUT.d74 with Menu 810 (the radio restarts).
"""
import argparse
import os
import re
import struct
import sys
import tempfile

HDR = 0x100
OFF = 0x00FF0
EXT_OFF = 0x00FA0
EXT_LEN = 80
SIZE = 0x50000
TRIM_MAX = 1500          # FVP_TRIM_MAX in src/fv_pick.h
TRIM_UNSET = -1          # 0xFFFF: FVP_TRIM_UNSET
M17_CHARS = re.compile(r"[A-Z0-9 /\-.]{1,8}\Z")


def parse(blk):
    if blk[:2] != b"FV":
        return None
    return {"version": blk[2], "flags": blk[3], "rx": bool(blk[3] & 1), "tx": bool(blk[3] & 2), "slot": blk[4],
            "rx_invert": 1 if blk[5] == 1 else -1 if blk[5] == 2 else 0,
            "adj": struct.unpack_from("<h", blk, 6)[0], "id": struct.unpack_from("<I", blk, 8)[0],
            "tx_trim": trim_decode(struct.unpack_from("<h", blk, 12)[0]),
            "check_ok": sum(blk) & 0xFF == 0}


def trim_decode(v):
    """Bytes +12..+13 as the radio applies them: 0xFFFF (-1) = never written = no trim, and the rest is clamped
    to +-TRIM_MAX. Mirrors fvp_trim_decode in src/fv_pick.h, and tests/pick_test.c checks the two agree."""
    if v == TRIM_UNSET:
        return 0
    return max(-TRIM_MAX, min(TRIM_MAX, v))


def build(rx, tx, slot, adj, rid, rx_invert=0, tx_trim=0):
    b = bytearray(b"\xff" * 16)
    b[0:2] = b"FV"
    b[2] = 1
    b[3] = (1 if rx else 0) | (2 if tx else 0) | 0xFC
    b[4] = slot
    b[5] = 1 if rx_invert > 0 else 2 if rx_invert < 0 else 0xFF   # 0xFF = infer, as an older block reads 
    struct.pack_into("<h", b, 6, adj)
    struct.pack_into("<I", b, 8, rid)
    # 0 is written as 0xFFFF, the "never written" encoding, so a block with no trim is byte-for-byte what this
    # tool wrote before the field existed and an older module reads it identically. Byte +14 stays 0xFF.
    struct.pack_into("<h", b, 12, TRIM_UNSET if tx_trim == 0 else tx_trim)
    b[15] = 0
    b[15] = (-sum(b)) & 0xFF
    return bytes(b)


def entered(e):
    b = 0
    if struct.unpack_from("<I", e, 4)[0] & 0xFFFFFF:
        b |= 1
    if struct.unpack_from("<H", e, 14)[0]:
        b |= 2
    if struct.unpack_from("<H", e, 16)[0]:
        b |= 4
    if struct.unpack_from("<H", e, 19)[0]:
        b |= 8
    if struct.unpack_from("<I", e, 8)[0]:
        b |= 16
    return b


def seal_ext(e):
    e = bytearray(e)
    e[1] = entered(e)
    e[79] = 0
    e[79] = (-sum(e)) & 0xFF
    return bytes(e)


def ext_ok(e):
    return len(e) == EXT_LEN and e[0] == 1 and sum(e) & 0xFF == 0


def ext_defaults():
    e = bytearray(EXT_LEN)
    e[0] = 1
    e[2] = 1
    e[3] = 0xFF
    struct.pack_into("<H", e, 12, 0x293)
    e[18] = 1
    e[23:31] = b"ALL     "
    e[31:79] = b"\xff" * 48
    return seal_ext(e)


def _route(e, o):
    if e[o] == 0xFF:
        return None
    t = lambda a: e[a:a + 8].decode("latin-1")
    return {"ur": t(o), "rpt1": t(o + 8), "rpt2": t(o + 16)}


def parse_ext(e):
    if e[0] != 1:
        return None
    tg = struct.unpack_from("<I", e, 4)[0]
    return {"check_ok": ext_ok(e), "entered": e[1], "cc": e[2], "dmr_tg": (tg & 0xFFFFFF, not tg >> 31),
            "p25_id": struct.unpack_from("<I", e, 8)[0], "nac": struct.unpack_from("<H", e, 12)[0],
            "p25_tg": struct.unpack_from("<H", e, 14)[0], "nxdn_id": struct.unpack_from("<H", e, 16)[0],
            "ran": e[18], "nxdn_tg": struct.unpack_from("<H", e, 19)[0], "dgid": e[21], "can": e[22],
            "m17_dest": e[23:31].decode("latin-1").rstrip(" "), "route_a": _route(e, 31),
            "route_b": _route(e, 55), "raw_routes": bytes(e[31:79])}


def build_ext(f):
    e = bytearray(EXT_LEN)
    e[0] = 1
    e[2] = f["cc"]
    e[3] = 0xFF
    tg, group = f["dmr_tg"]
    struct.pack_into("<I", e, 4, tg | (0 if group or not tg else 0x80000000))
    struct.pack_into("<I", e, 8, f["p25_id"])
    struct.pack_into("<H", e, 12, f["nac"])
    struct.pack_into("<H", e, 14, f["p25_tg"])
    struct.pack_into("<H", e, 16, f["nxdn_id"])
    e[18] = f["ran"]
    struct.pack_into("<H", e, 19, f["nxdn_tg"])
    e[21] = f["dgid"]
    e[22] = f["can"]
    e[23:31] = f["m17_dest"].encode("latin-1").ljust(8)[:8]
    e[31:79] = f.get("raw_routes", b"\xff" * 48)
    return seal_ext(e)


def onoff(v):
    if v not in ("on", "off"):
        raise argparse.ArgumentTypeError("on or off")
    return v == "on"


def ranged(lo, hi, base=10):
    def conv(v):
        try:
            n = int(v, base)
        except ValueError:
            raise argparse.ArgumentTypeError(f"not a number: {v}")
        if not lo <= n <= hi:
            raise argparse.ArgumentTypeError(f"{v}: must be {lo}..{hi}")
        return n
    return conv


def tg_arg(v):
    """DMR destination: 91 / TG91 = talkgroup, P3112345 = private id, none = no destination. (id, group)"""
    if v == "none":
        return (0, True)
    m = re.fullmatch(r"(TG|P)?([0-9]{1,8})", v)
    if not m or not 1 <= int(m.group(2)) <= 0xFFFFFF:
        raise argparse.ArgumentTypeError(f"{v}: a talkgroup 1-16777215, TG<n>, P<id> or none")
    return (int(m.group(2)), m.group(1) != "P")


def m17_arg(v):
    v = v.upper()
    if not M17_CHARS.match(v):
        raise argparse.ArgumentTypeError(f"{v}: 1-8 characters A-Z 0-9 space / - .")
    return v


EXT_OPTS = {"dmr_tg": tg_arg, "cc": ranged(0, 15), "p25_id": ranged(0, 0xFFFFFF), "nac": ranged(0, 0xFFF, 16),
            "p25_tg": ranged(0, 0xFFFF), "nxdn_id": ranged(0, 0xFFFF), "ran": ranged(0, 63),
            "nxdn_tg": ranged(0, 0xFFFF), "dgid": ranged(0, 99), "can": ranged(0, 15), "m17_dest": m17_arg}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("file")
    ap.add_argument("-o", "--out")
    ap.add_argument("--rx", type=onoff)
    ap.add_argument("--tx", type=onoff)
    ap.add_argument("--slot", type=int, choices=(1, 2))
    ap.add_argument("--adj", type=ranged(-32768, 32767))
    ap.add_argument("--id", type=ranged(0, 0xFFFFFF))
    ap.add_argument("--tx-trim", dest="tx_trim", type=ranged(-TRIM_MAX, TRIM_MAX), metavar="HZ",
                    help="digital transmit frequency trim in Hz, positive = transmit higher (%d..%d). Shifts "
                         "Frank Mode key-ups only; FM and stock D-STAR are never shifted. 0 removes the trim. "
                         "This radio's measured need is about +450 Hz - see docs/TRIM.md for where that comes "
                         "from and how to confirm the direction on the air." % (-TRIM_MAX, TRIM_MAX))
    ap.add_argument("--rx-invert", dest="rx_invert", choices=("auto", "normal", "inverted"),
                    help="receive polarity: auto infers it at runtime (the default and what every block written "
                         "before 2026-12-14 means), normal or inverted pin it. Read the value this radio needs "
                         "off fv_stat's dmr_pol after one successful DMR call.")
    ap.add_argument("--clear", action="store_true")
    ap.add_argument("--clear-ext", action="store_true")
    ap.add_argument("--reset-ext", action="store_true")
    for k, conv in EXT_OPTS.items():
        ap.add_argument("--" + k.replace("_", "-"), dest=k, type=conv)
    a = ap.parse_args()

    v1_args = (a.rx, a.tx, a.slot, a.adj, a.id, a.rx_invert, a.tx_trim)
    ext_args = {k: getattr(a, k) for k in EXT_OPTS if getattr(a, k) is not None}
    changes = a.clear or a.clear_ext or any(x is not None for x in v1_args) or bool(ext_args)
    if changes and not a.out:
        ap.error("options that change the file need -o OUT.d74")
    if a.clear and any(x is not None for x in v1_args):
        ap.error("--clear cannot be combined with --rx/--tx/--slot/--adj/--id/--rx-invert/--tx-trim")
    if a.reset_ext and not ext_args:
        ap.error("--reset-ext needs at least one extension option")

    with open(a.file, "rb") as f:
        d = bytearray(f.read())
    if len(d) != HDR + SIZE or d[:6] != b"TH-D74":
        raise SystemExit(f"frankcfg: {a.file} is not a TH-D74 .d74 file ({len(d)} bytes)")
    old = bytes(d[HDR + OFF:HDR + OFF + 16])
    old_ext = bytes(d[HDR + EXT_OFF:HDR + EXT_OFF + EXT_LEN])
    cur = parse(old)
    cur_ext = parse_ext(old_ext)
    print(f"{a.file}: " + describe_v1(old, cur))
    print(f"{a.file}: " + describe_ext(old_ext, cur_ext))
    if not a.out:
        return
    if a.clear:
        new = b"\xff" * 16
    elif any(x is not None for x in v1_args):
        c = cur if cur and cur["check_ok"] else {"rx": True, "tx": True, "slot": 2, "adj": 0, "id": 0,
                                                 "rx_invert": 0, "tx_trim": 0}
        inv = c.get("rx_invert", 0) if a.rx_invert is None else \
            {"auto": 0, "normal": 1, "inverted": -1}[a.rx_invert]
        # like rx_invert: carried through an edit of any other field, so --slot never silently drops the trim
        trim = c.get("tx_trim", 0) if a.tx_trim is None else a.tx_trim
        new = build(c["rx"] if a.rx is None else a.rx, c["tx"] if a.tx is None else a.tx,
                    c["slot"] if a.slot is None else a.slot, c["adj"] if a.adj is None else a.adj,
                    c["id"] if a.id is None else a.id, inv, trim)
    else:
        new = old
    if new != old and old != b"\xff" * 16 and not old.startswith(b"FV"):
        raise SystemExit("frankcfg: the bytes at the Frank block are in use in this file; not writing")
    ext_foreign = old_ext != b"\xff" * EXT_LEN and old_ext[0] != 1
    if a.clear_ext:
        if ext_foreign:
            raise SystemExit("frankcfg: the bytes at the extension are in use in this file; not writing")
        new_ext = b"\xff" * EXT_LEN
    elif ext_args:
        if ext_foreign:
            raise SystemExit("frankcfg: the bytes at the extension are in use in this file; not writing")
        if cur_ext and not cur_ext["check_ok"] and not a.reset_ext:
            raise SystemExit("frankcfg: the extension in this file has a bad check (the radio ignores it); "
                             "not writing. Give --reset-ext to replace it by the defaults plus your options")
        base = cur_ext if cur_ext and cur_ext["check_ok"] else parse_ext(ext_defaults())
        new_ext = build_ext(dict(base, **ext_args))
    else:
        new_ext = old_ext
    d[HDR + OFF:HDR + OFF + 16] = new
    d[HDR + EXT_OFF:HDR + EXT_OFF + EXT_LEN] = new_ext
    write_atomic(a.out, d)
    print(f"{a.out}: " + ("block removed" if a.clear else describe_v1(new, parse(new))))
    print(f"{a.out}: " + ("extension removed" if a.clear_ext else describe_ext(new_ext, parse_ext(new_ext))))


def write_atomic(path, data):
    fd, tmp = tempfile.mkstemp(prefix=".frankcfg-", dir=os.path.dirname(os.path.abspath(path)))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def describe_v1(blk, v):
    if v is None:
        if blk == b"\xff" * 16:
            return "no Frank block (receive and transmit on)"
        return "bytes at the Frank block are not a Frank block (ignored by the radio)"
    if not v["check_ok"]:
        return "Frank block present but check bad (receive on, transmit off)"
    return str(v)


def describe_ext(blk, e):
    if e is None:
        if blk == b"\xff" * EXT_LEN:
            return "no extension (nothing entered)"
        return "no extension (the bytes there are not ours; nothing entered)"
    if not e["check_ok"]:
        return "extension present but check bad (ignored by the radio)"
    return f"extension {e}"


def run():
    try:
        return main()
    except OSError as err:
        print(f"frankcfg: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(run())
