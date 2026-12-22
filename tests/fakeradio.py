"""A fake TH-D74 at the BYTE level, answering the read commands the way the owner's radio did on 2026-12-21.

Used by tests/test_fvread.py (native, through fkcat.Radio's own framing) and web/tests/test_radio_browser.py (the
same answers, handed to a mock navigator.serial). The shape of every reply is the real probe transcript from
docs/WIZARD.md ("Confirmed on the owner's radio"), with the owner's call sign and DMR id replaced by the synthetic
N0CALL / 3112345 - never the real ones in a committed fixture.

    ID        -> ID TH-D74
    FK        -> FK 33484B46601
    FK G00FF0 -> FK G00FF0 465601FF02FF0000 997D2F00 FFFFFF<check> + 16 bytes of whatever follows 0x1000
    FK G002A0 -> FK G002A0 FF*16, 00 (entry 0 in use), "N0CALL" NUL padded to 8, memo 4 NULs, zeros
    FK G002C0 -> zeros

Fixtures: "probe" (exactly that; favourites and extension never written), "full" (every panel row has a value),
"stock" (a stock radio: FK answers ?), "silent" (nothing answers), "bad_v1" (the v1 check fails).

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import frankcfg  # noqa: E402
import fvfav  # noqa: E402

SET_LEN = 0x50000
CALL, DMR_ID = "N0CALL", 3112345            # synthetic, docs/CLAUDE.md rule
FK_HELLO = "FK 33484B46601"


def v1_block(flags=0xFF, slot=2, rid=DMR_ID):
    """The probe's v1 block (46 56 01 FF 02 FF 00 00 <id> FF FF FF <check>) with a synthetic id."""
    b = bytearray(b"FV\x01" + bytes([flags, slot, 0xFF, 0, 0]) + rid.to_bytes(4, "little") + b"\xff\xff\xff\x00")
    b[15] = (-sum(b)) & 0xFF
    return bytes(b)


def store(kind="probe"):
    s = bytearray(SET_LEN)
    s[0x2A0:0x2B0] = b"\xff" * 16
    s[0x2B0] = 0
    s[0x2B1:0x2B9] = CALL.encode().ljust(8, b"\0")
    s[0xF00:0xFF0] = b"\xff" * 0xF0                       # favourites and extension never written
    s[0xFF0:0x1000] = v1_block()
    s[0x1000:0x1010] = bytes.fromhex("0000000AFF0101000102020000002050")   # the transcript's next 16 bytes
    if kind == "full":
        s[0x2B1:0x2BD] = b"N0CALX\0\0" + b"\0" * 4       # entry 1
        s[0x2BD:0x2C9] = b"N0CALL\0\0" + b"D74\0"         # entry 2, selected
        s[0x2B0] = 1
        s[0xFF0:0x1000] = v1_block(flags=0xFD, slot=1)    # Menu 654 Frank TX off
        e = frankcfg.parse_ext(frankcfg.ext_defaults())
        e.update(nxdn_id=12345, p25_id=0)
        s[0xFA0:0xFF0] = frankcfg.build_ext(e)
        s[0xF00:0xFA0] = fvfav.encode([fvfav.Fav("DMR", 3100, "USA"), fvfav.Fav("YSF", 21),
                                       fvfav.Fav("M17", "M17-USA", "")])
    elif kind == "bad_v1":
        s[0xFFF] ^= 0x01
    return s


D74_HEADER = (b"TH-D74\xff\xffV1.11\xff\xff\xff" + b"TH-D74".ljust(16, b"\xff") + b"\x00").ljust(0x80, b"\xff") + \
    b"K2".ljust(0x80, b"\xff")                         # the shape of a Menu 800 header (TH-D74 journey ch.13)


def d74(kind="prefrank", seed=74):
    """A SYNTHETIC Menu 800 file (.d74): the 0x100-byte header and a 0x50000-byte store, never a real backup.

    The store is store("probe"/"full") with every byte outside the fields the wizard reads (Menu 610's area and
    0x0F00-0x0FFF) replaced by seeded noise, so a test that diffs an edited copy sees any stray write.
      prefrank  a backup made before Frank was installed: 0x0F00-0x0FFF all 0xFF; Menu 610 entry 1 N0CALX /OLD
      probe     the probe radio: v1 block (N0CALL, 3112345, slot 2), no extension, no favourites
      full      every field set ("full" above: entry 2 N0CALL /D74, NXDN 12345, three favourites, TX off)
      bad_ext   full, with the extension's check broken
      foreign   prefrank, with something that is not Frank's at the v1 block
    """
    import random
    s = store("full" if kind in ("full", "bad_ext") else "probe")
    rnd = random.Random(seed)
    keep = set(range(0x2B0, 0x2B0 + 73)) | set(range(0xF00, 0x1000))
    for i in range(SET_LEN):
        if i not in keep:
            s[i] = rnd.randrange(256)
    if kind in ("prefrank", "foreign"):
        s[0xF00:0x1000] = b"\xff" * 0x100
        s[0x2B0] = 0
        s[0x2B1:0x2BD] = b"N0CALX\0\0OLD\0"
    if kind == "foreign":
        s[0xFF2] = 0x42
    if kind == "bad_ext":
        s[0xFA0 + 30] ^= 0x01
    return D74_HEADER + bytes(s)


class FakePort:
    """pyserial's surface (write, flush, read_until, reset_input_buffer, drain, close, dtr), answering from a
    store. Every line written is recorded in `lines`, so a test can prove what went to the radio."""

    def __init__(self, kind="probe"):
        self.kind = kind
        self.store = store(kind) if kind not in ("stock", "silent") else store("probe")
        self.out = b""
        self.lines = []
        self.dtr = True
        self.timeout = 1.0
        self.puts = 0                                     # FK P commands received
        self.drop = 0                                     # lose the reply of every n-th FK P (0 = never)
        self.fail_offsets = set()                         # FK P here answers E and writes nothing
        self.tamper = []                                  # (after k-th FK P, offset, value): another writer

    def answer(self, cmd):
        if self.kind == "silent":
            return None
        if cmd == "ID":
            return "ID TH-D74"
        if self.kind == "stock" and cmd.startswith("FK"):
            return "?"
        if cmd == "FK":
            return FK_HELLO
        m = re.fullmatch(r"FK G([0-9A-F]{5})", cmd)
        if m:
            off = int(m.group(1), 16)
            if off + 32 > SET_LEN:
                return "?"
            return "FK G%05X%s" % (off, self.store[off:off + 32].hex().upper())
        m = re.fullmatch(r"FK P([0-9A-F]{5})([0-9A-F]{2})([0-9A-F]{2})", cmd)
        if m:                                             # arm/patch/fv_cat.c: compare-and-swap, status from read-back
            off, cc, nn = (int(g, 16) for g in m.groups())
            if off >= SET_LEN:
                return "?"
            self.puts += 1
            if self.store[off] != cc:
                st = "C"                                  # not what the caller claimed: nothing touched
            elif off in self.fail_offsets:
                st = "E"                                  # the store did not take it
            else:
                self.store[off] = nn
                st = "0"
            for k, o, val in self.tamper:                 # a second writer, after the k-th FK P
                if self.puts == k:
                    self.store[o] = val
            if self.drop and self.puts % self.drop == 0:
                return None                               # the reply is lost; the write stands
            return "FK P%05X%02X%s01" % (off, self.store[off], st)
        return "?"

    def write(self, b):
        text = b.decode("latin-1")
        for line in text.split("\r")[:-1]:
            self.lines.append(line)
            a = self.answer(line)
            if a is not None:
                self.out += (a + "\r").encode("latin-1")

    def flush(self):
        pass

    def read_until(self, end=b"\r"):
        i = self.out.find(end)
        if i < 0:
            got, self.out = self.out, b""                 # a timeout: whatever is there
            return got
        got, self.out = self.out[:i + len(end)], self.out[i + len(end):]
        return got

    def reset_input_buffer(self):
        self.out = b""

    def drain(self, quiet=0.25):
        self.out = b""

    def close(self):
        pass


def transcript(kind="probe", cmds=None):
    """{command: reply} for the browser mock, for every command the read path sends."""
    p = FakePort(kind)
    return {c: p.answer(c) for c in cmds}
