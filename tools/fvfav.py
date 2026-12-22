#!/usr/bin/env python3
"""fvfav.py - the destination picker's FAVOURITES, over USB (or in a Menu 800 file).

    fvfav.py COM13 list                                   what the radio holds, slot by slot
    fvfav.py COM13 add DMR 3101 --label Alabama           append (up to 8); --at N to insert at slot N
    fvfav.py COM13 add YSF 3 --label "Home room"          YSF: the DG-ID
    fvfav.py COM13 add M17 M17-ALL                        M17: the destination name (8 characters at most)
    fvfav.py COM13 remove 2                               slot 2 (1-based, as `list` prints it)
    fvfav.py COM13 clear                                  no favourites
    fvfav.py saved.d74 add P25 10200 --label NA           the same, in a Menu 800 file (load it with Menu 810)

COM13 may also be host:port of a tools/catbridge.py or of the emulator's CAT socket (tests/emu/b_destfav.py).

The favourites appear on the radio at the top of F + [*MHz]'s destinations, under the six mode rows, each with a
star ("*DMR Alabama"); one press sets the mode and the destination exactly as a built-in row does. The list
re-reads them EVERY time it opens, so a change made here is in force at the next F + [*MHz] - no restart. They
are kept in the settings store at 0x0F00 (src/fv_fav.h has the format; docs/DESTINATIONS.md section 7 the why),
written through FK P, which journals each byte to flash the way a menu change does: they survive a power cycle
and travel in a Menu 800 file.

HOW A WRITE IS MADE SAFE. FK P writes one byte at a time, so the 160-byte block is transiently half old and half
new. The block's magic is therefore cleared FIRST and written LAST: an interrupted write leaves a block the radio
reads as no favourites at all, never as a mixture, and running the same command again finishes it. The block
also carries a sum-to-zero check, and the radio skips any entry whose fields do not make sense. Every write ends
with a full read-back that must decode to exactly what was asked for.

Do not run it while a menu editor or the list itself is open on the radio (docs/USBMENU.md section 6: the store
write runs in the CAT task). A change made while the list is open is simply picked up the next time it opens.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# src/fv_fav.h - tests/test_fvfav.py holds these against the header, and against the C decoder itself
OFF, LEN, VERSION, N, HDR, ENT, DST, LABEL = 0x0F00, 160, 1, 8, 4, 19, 8, 10
CHECK = LEN - 1
MAGIC = b"FA"
MODES = {"DMR": 1, "P25": 2, "NXDN": 3, "YSF": 4, "M17": 5,       # FVP_DMR..FVP_M17 (src/fv_pick.h)
         "WX": 6}                                                  # FVF_WX: a WIRES-X room (src/fv_fav.h)
NAMES = {v: k for k, v in MODES.items()}
MAXV = {"DMR": 0xFFFFFF, "P25": 0xFFFF, "NXDN": 0xFFFF, "YSF": 99, "WX": 99999}
M17_OK = re.compile(r"^[A-Z0-9/.\- ]{1,8}$")
D74_HDR = 0x100                                                    # a .d74 file is 0x100 bytes of header + store


class Fav:
    def __init__(self, mode, value, label=""):
        self.mode = mode.upper()
        if self.mode not in MODES:
            raise ValueError("mode must be one of %s" % ", ".join(MODES))
        if self.mode == "M17":
            v = str(value).upper()
            if not M17_OK.match(v) or not v.strip():
                raise ValueError("an M17 destination is 1-8 characters of A-Z 0-9 - / . (got %r)" % value)
            self.value = v.ljust(8)
        else:
            try:
                v = int(value)
            except ValueError:
                raise ValueError("%s takes a number (got %r)" % (self.mode, value))
            lo = 0 if self.mode == "YSF" else 1
            if not lo <= v <= MAXV[self.mode]:
                raise ValueError("%s %d is out of range %d..%d" % (self.mode, v, lo, MAXV[self.mode]))
            self.value = v
        if len(label) > LABEL or any(not 0x20 <= ord(c) <= 0x7E for c in label):
            raise ValueError("a label is at most %d printable ASCII characters (got %r)" % (LABEL, label))
        self.label = label

    def key(self):
        return (self.mode, self.value, self.label)

    def __eq__(self, o):
        return isinstance(o, Fav) and self.key() == o.key()

    def __repr__(self):
        return "Fav(%s)" % self.text()

    def dest(self):
        return self.value.strip() if self.mode == "M17" else str(self.value)

    def row(self):
        """The text the radio draws for it (arm/patch/fv_picker.c fv_fav_text), 19 characters at most."""
        if self.mode == "WX":                                      # a WIRES-X Connect row: "*WX>21080 America"
            return ("*WX>%05d " % self.value + self.label)[:19].rstrip()
        # DMR rows name the network and the talkgroup, "*BM 3101 Alabama" (fv_picker.c fv_dest_text, 2026-12-20)
        tag = "YSF%d" % self.value if self.mode == "YSF" else "BM %d" % self.value if self.mode == "DMR" else self.mode
        name = self.label or ("" if self.mode in ("YSF", "DMR") else self.dest())
        return ("*" + tag + (" " + name if name else ""))[:19]

    def text(self):
        return "%-4s %-8s %-10s  -> %s" % (self.mode, self.dest(), self.label or "-", self.row())


def block_ok(b):
    return len(b) >= LEN and b[0:2] == MAGIC and b[2] == VERSION and sum(b[:LEN]) & 0xFF == 0


def entry(b, i):
    """Slot i of a valid block, or None - the same rules as src/fv_fav.h fvf_entry."""
    e = b[HDR + i * ENT:HDR + (i + 1) * ENT]
    m, d, lab = e[0], e[1:1 + DST], e[1 + DST:]
    if m not in NAMES:
        return None
    mode = NAMES[m]
    if mode == "M17":
        if any(not (0x41 <= c <= 0x5A or 0x30 <= c <= 0x39 or c in b"-/. ") for c in d) or not d.strip(b" "):
            return None
        value = d.decode("ascii")
    else:
        if any(d[4:]):
            return None
        value = int.from_bytes(d[:4], "little")
        if mode == "YSF":
            if value > 99:
                return None
        elif not 1 <= value <= MAXV[mode]:
            return None
    end, text = False, ""
    for c in lab:
        if c == 0:
            end = True
        elif end or not 0x20 <= c <= 0x7E:
            return None
        else:
            text += chr(c)
    f = Fav.__new__(Fav)
    f.mode, f.value, f.label = mode, value, text
    return f


def decode(b):
    """[Fav] as the radio would show them: none at all if the block is bad, bad slots skipped."""
    if not block_ok(b):
        return []
    return [f for f in (entry(b, i) for i in range(N)) if f is not None]


def encode(favs):
    if len(favs) > N:
        raise ValueError("at most %d favourites" % N)
    b = bytearray(LEN)
    b[0:2], b[2] = MAGIC, VERSION
    for i, f in enumerate(favs):
        e = HDR + i * ENT
        b[e] = MODES[f.mode]
        if f.mode == "M17":
            b[e + 1:e + 1 + DST] = f.value.encode("ascii")
        else:
            b[e + 1:e + 5] = f.value.to_bytes(4, "little")
        b[e + 1 + DST:e + 1 + DST + len(f.label)] = f.label.encode("ascii")
    b[CHECK] = (0x100 - sum(b) & 0xFF) & 0xFF
    return bytes(b)


def plan(cur, want):
    """The FK P writes that turn `cur` into `want`, in a safe order: [(offset in block, value)].

    Magic byte 0 is cleared first (only if the block is valid now - otherwise it already reads as nothing) and
    written last, so every intermediate state of the store reads as "no favourites"."""
    if cur[:LEN] == want:
        return []
    out = []
    if block_ok(cur):
        out.append((0, 0x00))
    out += [(i, want[i]) for i in range(1, LEN) if cur[i] != want[i]]
    out.append((0, want[0]))
    return out


class RadioStore:
    """The block through FK G / FK P (tools/fvmenu.py's Store, which does the compare-and-swap)."""

    def __init__(self, port):
        import fkcat
        import fvmenu
        r = fkcat.Radio(port)
        r.drain()
        self.st = fvmenu.Store(r)

    def read(self):
        return self.st.read(OFF, LEN)

    def write(self, steps):
        for i, v in steps:
            s = self.st.write(OFF + i, v)
            if s not in ("0", "=", "R"):
                raise RuntimeError("FK P%05X <- %02X: %s - stopped; the block reads as no favourites until "
                                   "this command is run again" % (OFF + i, v, {"C": "the byte changed under us",
                                                                               "E": "the store did not take it"}
                                                                  .get(s, "status " + s)))

    def close(self):
        pass


class FileStore:
    """The same block in a .d74 file (Menu 800 / 810), store offset + the 0x100-byte header."""

    def __init__(self, path):
        self.path = path
        self.data = bytearray(open(path, "rb").read())
        if len(self.data) != 0x50000 + D74_HDR:
            raise SystemExit("fvfav: %s is %d bytes, not a TH-D74 .d74 file (%d)"
                             % (path, len(self.data), 0x50000 + D74_HDR))

    def read(self):
        return bytes(self.data[D74_HDR + OFF:D74_HDR + OFF + LEN])

    def write(self, steps):
        for i, v in steps:
            self.data[D74_HDR + OFF + i] = v

    def close(self):
        open(self.path, "wb").write(self.data)


def show(favs, b):
    state = "valid" if block_ok(b) else ("empty (never written)" if b == b"\xff" * LEN else "NOT VALID - the radio "
                                                                                             "shows no favourites")
    print("# favourites block at store 0x%05X: %s, %d favourite(s)" % (OFF, state, len(favs)))
    for i, f in enumerate(favs):
        print("  %d  %s" % (i + 1, f.text()))


def apply(store, favs):
    cur = store.read()
    if not favs and not block_ok(cur):
        print("# nothing to write: the block already reads as no favourites")
        return 0
    want = encode(favs)
    steps = plan(cur, want)
    if not steps:
        print("# nothing to write: the radio already holds exactly this")
        return 0
    print("# writing %d byte(s)" % len(steps))
    store.write(steps)
    store.close()
    back = store.read()
    if back != want or decode(back) != favs:
        print("FAILED: the read-back does not match what was written:\n  want %s\n  got  %s" % (want.hex(),
                                                                                                back.hex()))
        return 1
    print("# read back and verified")
    show(decode(back), back)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("port", help="COM13, host:port, or a Menu 800 file ending in .d74")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    p = sub.add_parser("add")
    p.add_argument("mode", choices=sorted(MODES) + sorted(m.lower() for m in MODES))
    p.add_argument("dest", help="talkgroup, DG-ID, or M17 destination")
    p.add_argument("--label", default="", help="up to %d characters; default: the row shows the number" % LABEL)
    p.add_argument("--at", type=int, help="insert at this slot (1-based) instead of appending")
    p = sub.add_parser("remove")
    p.add_argument("slot", type=int)
    sub.add_parser("clear")
    a = ap.parse_args(argv)
    d74 = a.port.lower().endswith(".d74")
    store = FileStore(a.port) if d74 else RadioStore(a.port)
    cur = store.read()
    favs = decode(cur)
    if a.cmd == "list":
        show(favs, cur)
        return 0
    if a.cmd == "add":
        try:
            f = Fav(a.mode, a.dest, a.label)
        except ValueError as e:
            ap.error(str(e))
        if len(favs) >= N:
            ap.error("all %d slots are in use - remove one first" % N)
        if f in favs:
            print("# already slot %d: %s" % (favs.index(f) + 1, f.text()))
            return 0
        at = len(favs) if a.at is None else max(0, min(len(favs), a.at - 1))
        favs.insert(at, f)
    elif a.cmd == "remove":
        if not 1 <= a.slot <= len(favs):
            ap.error("there is no slot %d (%d favourite(s))" % (a.slot, len(favs)))
        print("# removing %s" % favs.pop(a.slot - 1).text())
    elif a.cmd == "clear":
        favs = []
    return apply(store, favs)


if __name__ == "__main__":
    sys.exit(main() or 0)
