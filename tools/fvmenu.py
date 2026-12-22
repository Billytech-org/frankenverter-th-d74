#!/usr/bin/env python3
"""fvmenu.py - read, write and FIND the radio's menu settings over USB.

    fvmenu.py COM13 get 1024              32 bytes of the settings store at 0x01024
    fvmenu.py COM13 get 1024 --len 2      just the two bytes
    fvmenu.py COM13 set 1024 00           compare-and-swap: set the byte to 0x00
    fvmenu.py COM13 set 0FF0 06 00 02     three bytes, each a compare-and-swap
    fvmenu.py COM13 dump before.bin       the whole 0x50000-byte store (takes a few minutes)
    fvmenu.py COM13 dump a.bin --from 1000 --to 1100
    fvmenu.py diff before.bin after.bin   which bytes moved, and to what
    fvmenu.py COM13 fields                the wizard's settings, by name (docs/WIZARD.md, store map)
    fvmenu.py COM13 mycall N0CALL [--memo D74] [--entry 1]
                                          Menu 610 My Callsign: write the entry, then select it

WHY THIS EXISTS. Every menu item the radio has is a field in its settings store, and until now there was no CAT
path to that store in either direction (docs/MENU.md section 3 says so in as many words). `FK G` and `FK P` are
that path, so a host can read a setting, change it, and - the part that matters most - *find* one it does not
know the address of:

    fvmenu.py COM13 dump before.bin         # with the radio sitting in the menu
    ... change exactly one item on the radio ...
    fvmenu.py COM13 dump after.bin
    fvmenu.py diff before.bin after.bin     # the offsets that moved are that item

which is the same differential `tests/emu/b_cwpitch_store.py` ran in the emulator to find Menu 170 at 0x01024,
except that it now runs against the radio on the bench with no emulator in the loop.

TWO THINGS TO KNOW BEFORE WRITING (docs/USBMENU.md has the long form):

  * the store write runs in the CAT task, not the menu's UI task. **Do not drive `set` while a menu editor is open
    on the radio.** Nothing in the radio stops you; the journal is simply not written for two writers.
  * a setting the firmware reads once at boot may not take effect until the radio is restarted, even though the
    store - and the menu screen - show the new value immediately. `docs/USBMENU.md` records which ones those are
    as they are found. The store is the truth about what is SAVED, not about what is in force.

Every write is a compare-and-swap: this tool reads the byte, sends what it read alongside what it wants, and the
radio refuses the write if the byte is not what was claimed. A wrong offset is then a refusal rather than a
setting nobody was looking at quietly changing.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

SET_LEN = 0x50000
READ = 32                                   # bytes per FK G, fixed by the radio


def parse_get(ans, off):
    """`FK G<ooooo><64 hex>` -> bytes. Returns None if it is not that."""
    if not ans or not ans.startswith("FK G"):
        return None
    body = ans[4:].strip()
    if len(body) < 5 + READ * 2:
        return None
    if int(body[:5], 16) != off:
        return None
    try:
        return bytes.fromhex(body[5:5 + READ * 2])
    except ValueError:
        return None


def parse_put(ans, off):
    """`FK P<ooooo><cur><st><rc>` -> (cur, status, rc)."""
    if not ans or not ans.startswith("FK P"):
        return None
    body = ans[4:].strip()
    if len(body) < 5 + 2 + 1 + 2 or int(body[:5], 16) != off:
        return None
    return int(body[5:7], 16), body[7], int(body[8:10], 16)


class Store:
    """The settings store as the radio presents it, 32 bytes at a time."""

    def __init__(self, radio):
        self.r = radio

    def read(self, off, n):
        out = bytearray()
        base = off & ~(READ - 1)
        while base < off + n:
            top = min(base, SET_LEN - READ)
            ans = self.r.ask("FK G%05X" % top)
            got = parse_get(ans, top)
            if got is None:
                raise RuntimeError("FK G%05X answered %r - is a store build flashed?" % (top, ans))
            if top != base:                              # clamped at the end of the store
                got = got[base - top:]
            out += got
            base += READ
        start = off - (off & ~(READ - 1))
        return bytes(out[start:start + n])

    def write(self, off, value):
        """One byte, compare-and-swap. Returns the status character.

        'R' means the write LANDED but no reply was accepted. (2026-12-21: the likely explanation of the
        2026-12-17 note that follows is the reply filter fixed below - the emulator answers every FK P at once,
        and ask() was throwing the answer away. Unconfirmed on the radio. The read-back stays either way.)
        Measured 2026-12-17, FK P answers nothing even at a six-second read timeout while an FK G on the very
        next address answers in 0.26 s, and the byte is changed when read back. Raising there - which this used
        to do - reported a successful write as a failure, and the caller then abandoned the rest of a multi-byte
        change half way through, which for a checksummed block leaves it invalid. So: read back, and only raise
        if the byte really did not change. The compare-and-swap is what makes this safe to the retry inside
        Radio.ask as well; a second FK P with the original `cc` finds the byte already changed and returns 'C'
        without touching it."""
        cur = self.read(off, 1)[0]
        if cur == value:
            return '='                                   # already there; nothing sent
        # want= the address only. The reply carries the byte as it now IS where the request carried the claim
        # (`FK P00F96FF00` -> `FK P00F9600001`), so the default filter - "the reply starts with the whole
        # command" - discarded every successful write's reply, and ask() then resent the command twice (each
        # answered 'C', the byte having changed) and returned "". Found in the emulator 2026-12-21 (W1): every
        # byte cost three round trips and a 1 s timeout each, ~4 s a byte, and the "no reply" seen on the radio
        # on 2026-12-17 (below) is this filter, not the radio.
        ans = self.r.ask("FK P%05X%02X%02X" % (off, cur, value), want="FK P%05X" % off)
        got = parse_put(ans, off)
        if got is None:
            back = self.read(off, 1)[0]
            if back == value:
                return 'R'
            raise RuntimeError("FK P%05X answered %r and the byte is still %02X, not %02X"
                               % (off, ans, back, value))
        return got[1]


# ------------------------------------------------------------------------------------------- the store map
# docs/WIZARD.md "Store map for the wizard (W1)": every offset below was seen to move in the emulator when the item
# was changed through the radio's own menu (tests/emu/b_storemap.py, tests/emu/b_menu.py), not inferred.
#
# Menu 610 My Callsign: a selection byte, then six entries of 12 bytes (call sign 8, memo 4 - the "/xxxx" after the
# slash), NUL padded. The selected entry is what the D-STAR header's MY field carries, and Frank's YSF / M17 source.
MYCALL_SEL = 0x002B0                 # 0-5: the entry in use
MYCALL_OFF = 0x002B1                 # entry k at MYCALL_OFF + 12 * k
MYCALL_N, MYCALL_LEN, MYCALL_CALL, MYCALL_MEMO = 6, 12, 8, 4
CALL_OK = re.compile(r"[A-Z0-9/\- ]{1,8}\Z")      # the call-sign editor's keys: A-Z, 0-9, '-', '/', Space
MEMO_OK = re.compile(r"[ -~]{0,4}\Z")              # the memo editor also has lower case (ASCII)

FRANK_FAV, FRANK_EXT, FRANK_V1 = 0x00F00, 0x00FA0, 0x00FF0

# name: (store offset, bytes, kind, menu). kind: u = unsigned LE, s = signed LE, c = characters, x = raw.
FIELDS = {
    "mycall_sel":  (MYCALL_SEL, 1, "u", "610 (entry in use, 0-5)"),
    "v1_flags":    (FRANK_V1 + 3, 1, "x", "654 Frank TX = bit 1 (bit 0 receive, bit 2 log)"),
    "slot":        (FRANK_V1 + 4, 1, "u", "653 DMR Time Slot"),
    "rx_invert":   (FRANK_V1 + 5, 1, "x", "- (receive polarity, no menu)"),
    "dmr_id":      (FRANK_V1 + 8, 4, "u", "650 DMR ID"),
    "tx_trim":     (FRANK_V1 + 12, 2, "s", "655 TX Freq Trim (-1 = none)"),
    "v1_check":    (FRANK_V1 + 15, 1, "x", "- (v1 sum-to-zero)"),
    "ext_entered": (FRANK_EXT + 1, 1, "x", "- (derived)"),
    "cc":          (FRANK_EXT + 2, 1, "u", "652 DMR Color Code"),
    "dmr_tg":      (FRANK_EXT + 4, 4, "x", "651 DMR Talkgroup (bit 31 = private)"),
    "p25_id":      (FRANK_EXT + 8, 4, "u", "660 P25 ID"),
    "nac":         (FRANK_EXT + 12, 2, "x", "661 P25 NAC"),
    "p25_tg":      (FRANK_EXT + 14, 2, "u", "662 P25 Talkgroup"),
    "nxdn_id":     (FRANK_EXT + 16, 2, "u", "670 NXDN ID"),
    "ran":         (FRANK_EXT + 18, 1, "u", "671 NXDN RAN"),
    "nxdn_tg":     (FRANK_EXT + 19, 2, "u", "672 NXDN Talkgroup"),
    "dgid":        (FRANK_EXT + 21, 1, "u", "680 YSF DG-ID"),
    "can":         (FRANK_EXT + 22, 1, "u", "690 M17 CAN"),
    "m17_dest":    (FRANK_EXT + 23, 8, "c", "691 M17 Destination"),
    "ext_check":   (FRANK_EXT + 79, 1, "x", "- (extension sum-to-zero)"),
}


def field(store_bytes, name, base=0):
    """Decode a named field out of a chunk of the store that starts at store offset `base`."""
    off, n, kind, _ = FIELDS[name]
    b = store_bytes[off - base:off - base + n]
    if kind == "c":
        return b.decode("latin-1")
    if kind in ("u", "s"):
        return int.from_bytes(b, "little", signed=kind == "s")
    return b.hex().upper()


def mycall_entry(call, memo=""):
    """The 12 bytes of one Menu 610 entry, as the radio's own editor stores them (NUL padded, not spaces)."""
    call, memo = call.upper().rstrip(" "), memo.rstrip(" ")
    if not CALL_OK.match(call):
        raise ValueError("a call sign is 1-8 characters of A-Z 0-9 / - (got %r)" % call)
    if not MEMO_OK.match(memo):
        raise ValueError("the memo is at most 4 printable ASCII characters (got %r)" % memo)
    return call.encode("ascii").ljust(MYCALL_CALL, b"\0") + memo.encode("ascii").ljust(MYCALL_MEMO, b"\0")


def mycall_decode(area):
    """The 73 bytes at MYCALL_SEL -> (selected index, [(call, memo)] * 6)."""
    ents = []
    for k in range(MYCALL_N):
        e = area[1 + MYCALL_LEN * k:1 + MYCALL_LEN * (k + 1)]
        ents.append((e[:MYCALL_CALL].split(b"\0")[0].decode("latin-1"),
                     e[MYCALL_CALL:].split(b"\0")[0].decode("latin-1")))
    return area[0], ents


def plan_mycall(area, call, memo="", entry=0):
    """(offset, byte) steps that put `call` / `memo` in entry `entry` (0-5) and select it. The selection goes LAST,
    so an interrupted write never selects a half-written entry; if the entry is already selected the radio uses the
    new call from the next key-up (measured in the emulator: no restart needed)."""
    if not 0 <= entry < MYCALL_N:
        raise ValueError("entry is 1-6")
    want = mycall_entry(call, memo)
    base = 1 + MYCALL_LEN * entry
    steps = [(MYCALL_OFF + MYCALL_LEN * entry + i, v) for i, v in enumerate(want) if area[base + i] != v]
    if area[0] != entry:
        steps.append((MYCALL_SEL, entry))
    return steps


def plan_sealed(cur, want, base, version, check, magic=()):
    """(offset, byte) steps that turn a checksummed Frank block `cur` into `want` one byte at a time, ordered so that
    NO intermediate state reads as a valid block:

      1. the version byte goes to 0xFF first - the v1 block then reads as "bad" (receive on, TRANSMIT OFF) and the
         extension as absent (nothing entered, so DMR / P25 / NXDN do not transmit);
      2. the data bytes;  3. the check byte;  4. the version byte;
      5. when the block is being created from blank (its magic, the v1 block's 'FV', is not there yet), the magic
         last of all, index 0 the very last, so the block reads as absent until it is whole.

    Without step 1 a sum that happens to come out right half way through (1 in 256 a byte) would make the DSP, which
    re-reads the block about once a second, run on a mixture of old and new values."""
    if len(cur) != len(want):
        raise ValueError("blocks differ in length")
    if bytes(cur) == bytes(want):
        return []
    late = set([version, check]) | set(magic)
    creating = any(cur[i] != want[i] for i in magic)
    steps = []
    if not creating and cur[version] != 0xFF:
        steps.append((base + version, 0xFF))
    steps += [(base + i, want[i]) for i in range(len(want)) if i not in late and cur[i] != want[i]]
    if cur[check] != want[check]:
        steps.append((base + check, want[check]))
    steps.append((base + version, want[version]))
    steps += [(base + i, want[i]) for i in sorted(magic, reverse=True) if cur[i] != want[i]]
    return steps


def plan_v1(cur, want):
    """Frank's 16-byte v1 block at 0x00FF0 (tools/frankcfg.py build): magic 'FV' +0, version +2, check +15."""
    return plan_sealed(cur, want, FRANK_V1, version=2, check=15, magic=(0, 1))


def plan_ext(cur, want):
    """Frank's 80-byte extension at 0x00FA0 (tools/frankcfg.py build_ext): version +0, check +79."""
    return plan_sealed(cur, want, FRANK_EXT, version=0, check=79)


def apply(st, steps, out=None):
    """Write the steps in order, each a compare-and-swap; stop at the first refusal. Returns 0 or 1."""
    for off, v in steps:
        s = st.write(off, v)
        if out:
            out("%05X <- %02X  %s" % (off, v, s))
        if s not in ("0", "=", "R"):
            return 1
    return 0


def cmd_fields(st, a):
    area = st.read(MYCALL_SEL, 1 + MYCALL_N * MYCALL_LEN)
    sel, ents = mycall_decode(area)
    for k, (c, m) in enumerate(ents):
        print("610 My Callsign %d%s  %-8s /%s" % (k + 1, " *" if k == sel else "  ", c, m))
    blk = st.read(FRANK_EXT, 0x60)
    for name, (off, n, kind, menu) in FIELDS.items():
        if off >= FRANK_EXT:
            print("%-12s %05X  %-20s %s" % (name, off, field(blk, name, FRANK_EXT), menu))
    import frankcfg
    print("# v1 block %s, extension %s" % (
        "valid" if (frankcfg.parse(blk[0x50:]) or {}).get("check_ok") else "NOT valid",
        "valid" if frankcfg.ext_ok(blk[:0x50]) else "NOT valid"))
    return 0


def cmd_mycall(st, a):
    area = st.read(MYCALL_SEL, 1 + MYCALL_N * MYCALL_LEN)
    steps = plan_mycall(area, a.call, a.memo, a.entry - 1)
    if not steps:
        print("# nothing to write: entry %d already holds it and is selected" % a.entry)
        return 0
    rc = apply(st, steps, print)
    sel, ents = mycall_decode(st.read(MYCALL_SEL, 1 + MYCALL_N * MYCALL_LEN))
    print("# read back: entry %d of 6 in use, %s /%s" % (sel + 1, *ents[sel]))
    return rc


def cmd_get(st, a):
    data = st.read(a.offset, a.len)
    for i in range(0, len(data), 16):
        row = data[i:i + 16]
        print("%05X  %-47s  %s" % (a.offset + i, " ".join("%02X" % b for b in row),
                                   "".join(chr(b) if 32 <= b < 127 else "." for b in row)))


def cmd_set(st, a):
    off = a.offset
    for tok in a.bytes:
        v = int(tok, 16)
        s = st.write(off, v)
        print("%05X <- %02X  %s" % (off, v, {"0": "written", "=": "already that value",
                                             "R": "written, but the radio sent no reply (read back to confirm)",
                                             "C": "REFUSED: the byte changed under us",
                                             "E": "FAILED: the store did not take it"}.get(s, "status " + s)))
        if s not in ("0", "=", "R"):
            return 1
        off += 1
    return 0


def cmd_dump(st, a):
    lo, hi = a.start & ~(READ - 1), min(a.end, SET_LEN)
    out = bytearray()
    t0 = time.time()
    off = lo
    while off < hi:
        out += st.read(off, min(READ, hi - off))
        off += READ
        if (off - lo) % (READ * 64) == 0:
            done = (off - lo) / float(hi - lo)
            sys.stderr.write("\r  %05X  %4.1f%%  %.0fs" % (off, 100 * done,
                                                           (time.time() - t0) / max(done, 1e-9) * (1 - done)))
            sys.stderr.flush()
    sys.stderr.write("\r" + " " * 40 + "\r")
    open(a.file, "wb").write(bytes(out))
    print("# wrote %s: %d bytes of the store, 0x%05X..0x%05X, in %.0f s"
          % (a.file, len(out), lo, hi, time.time() - t0))


def cmd_diff(a):
    x, y = open(a.a, "rb").read(), open(a.b, "rb").read()
    if len(x) != len(y):
        print("# the two dumps are different lengths (%d, %d) - comparing the overlap" % (len(x), len(y)))
    n = min(len(x), len(y))
    runs, i = [], 0
    while i < n:
        if x[i] != y[i]:
            j = i
            while j < n and x[j] != y[j]:
                j += 1
            runs.append((i, x[i:j], y[i:j]))
            i = j
        else:
            i += 1
    if not runs:
        print("# nothing moved")
        return 1
    base = a.base
    for off, was, now in runs:
        print("%05X  %s -> %s" % (base + off, was.hex(" ").upper(), now.hex(" ").upper()))
    print("# %d run(s), %d byte(s)" % (len(runs), sum(len(w) for _, w, _ in runs)))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def radio_arg(q):
        q.add_argument("port", help="COM13, or host:port of a tools/catbridge.py")

    g = sub.add_parser("get"); radio_arg(g)
    g.add_argument("offset", type=lambda s: int(s, 16))
    g.add_argument("--len", type=int, default=READ)

    w = sub.add_parser("set"); radio_arg(w)
    w.add_argument("offset", type=lambda s: int(s, 16))
    w.add_argument("bytes", nargs="+")

    d = sub.add_parser("dump"); radio_arg(d)
    d.add_argument("file")
    d.add_argument("--from", dest="start", type=lambda s: int(s, 16), default=0)
    d.add_argument("--to", dest="end", type=lambda s: int(s, 16), default=SET_LEN)

    q = sub.add_parser("fields"); radio_arg(q)

    m = sub.add_parser("mycall"); radio_arg(m)
    m.add_argument("call")
    m.add_argument("--memo", default="")
    m.add_argument("--entry", type=int, default=1, choices=range(1, MYCALL_N + 1))

    f = sub.add_parser("diff")
    f.add_argument("a"); f.add_argument("b")
    f.add_argument("--base", type=lambda s: int(s, 16), default=0,
                   help="the store offset the dumps start at, if they are not whole-store")

    a = ap.parse_args()
    if a.cmd == "diff":
        return cmd_diff(a)
    import fkcat
    r = fkcat.Radio(a.port)
    r.drain()
    st = Store(r)
    if a.cmd == "get":
        return cmd_get(st, a)
    if a.cmd == "set":
        return cmd_set(st, a)
    if a.cmd == "fields":
        return cmd_fields(st, a)
    if a.cmd == "mycall":
        return cmd_mycall(st, a)
    return cmd_dump(st, a)


if __name__ == "__main__":
    sys.exit(main() or 0)
