#!/usr/bin/env python3
"""skyrelay.py - a Sky Command II TRANSPORTER on a PC, for a TH-D74/D75 that has no COM jack (design notes).

    radio (stock KISS TNC, USB or Bluetooth)  <-- KISS -->  this script  <-- CAT 9600 8N1 -->  HF rig

It does what the TH-D72's Transporter does in its firmware (our notes on its firmware):

  * accepts only UI frames to SC2 whose SOURCE is the Commander call; everything else is ignored;
  * MO1; / MO0; switch the HF-audio relay and are answered locally (never sent to the rig);
  * a PS command flushes the rig's buffers first;
  * all other text goes to the rig byte for byte (up to the CR, 50 bytes at most);
  * the rig's answers go back as UI frames from the Transporter call to SC2;
  * CW ID: KS020; + "KY DE <call without SSID>" (24-character field) to the rig while the HF-audio relay is on:
    at once, then every 600 s, then 9 s quiet (D72 E16).

Voice PTT (the Commander's CTCSS tone keys the rig) is NOT done here: the D74 tells the PC nothing about a decoded
tone over KISS. The design (design notes) uses the rig's VOX or a squelch/tone line; --ptt-cat polls nothing.

  skyrelay.py --kiss /dev/ttyACM0 --rig /dev/ttyUSB0 --cmdr N0CALL --trp N0CALL-1     the real thing
  skyrelay.py --sim --cmdr N0CALL --trp N0CALL-1                                      stdin/stdout frames (hex)

The --sim rig (class Ts480) and class Transporter are also what tests/test_skycmd.py runs the C Commander against.
Test calls only in tests (N0CALL / N0CALL-1). SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import sys
import time

DEST = "SC2"
INFO_MAX = 50
CWID_S = 600.0
CWID_HOLD_S = 9.0


# ------------------------------------------------------------------------------------------------------ AX.25 / KISS
def addr(call, last, cbit=False):
    base, _, ssid = call.upper().partition("-")
    if not (1 <= len(base) <= 6) or not base.isalnum():
        raise ValueError(f"bad call {call!r}")
    s = int(ssid or 0)
    if not 0 <= s <= 15:
        raise ValueError(f"bad SSID {call!r}")
    return bytes(ord(c) << 1 for c in base.ljust(6)) + bytes([0x60 | (0x80 if cbit else 0) | (s << 1) | (1 if last else 0)])


def ui_build(src, dst, info):
    if isinstance(info, str):
        info = info.encode("ascii")
    if len(info) > INFO_MAX:
        raise ValueError("info over 50 bytes")
    return addr(dst, False, cbit=True) + addr(src, True) + b"\x03\xf0" + info   # AX.25 v2 command (C bit on dest)


def call_of(a):
    base = "".join(chr(b >> 1) for b in a[:6]).rstrip()
    s = (a[6] >> 1) & 15
    return f"{base}-{s}" if s else base


def ui_parse(f):
    """-> (src, dst, info) or None. Digipeaters are skipped."""
    if len(f) < 16:
        return None
    dst, src = call_of(f[0:7]), call_of(f[7:14])
    p, end = 14, f[13] & 1
    while not end:
        if p + 7 > len(f):
            return None
        end = f[p + 6] & 1
        p += 7
    if p + 2 > len(f) or (f[p] & 0xEF) != 0x03 or f[p + 1] != 0xF0:
        return None
    return src, dst, bytes(f[p + 2:])


def same_call(a, b):
    def norm(c):
        base, _, s = c.upper().partition("-")
        return base, int(s or 0)
    return norm(a) == norm(b)


FEND, FESC, TFEND, TFESC = 0xC0, 0xDB, 0xDC, 0xDD


def kiss_wrap(frame, port=0):
    body = bytearray([port << 4])
    for b in frame:
        body += bytes([FESC, TFEND]) if b == FEND else bytes([FESC, TFESC]) if b == FESC else bytes([b])
    return bytes([FEND]) + bytes(body) + bytes([FEND])


class KissReader:
    """Feed bytes, get data frames (command 0 only)."""

    def __init__(self):
        self.buf, self.esc, self.inframe = bytearray(), False, False

    def feed(self, data):
        out = []
        for b in data:
            if b == FEND:
                if self.inframe and len(self.buf) > 1 and (self.buf[0] & 0x0F) == 0:
                    out.append(bytes(self.buf[1:]))
                self.buf, self.esc, self.inframe = bytearray(), False, True
            elif not self.inframe:
                continue
            elif self.esc:
                self.buf.append(FEND if b == TFEND else FESC if b == TFESC else b)
                self.esc = False
            elif b == FESC:
                self.esc = True
            else:
                self.buf.append(b)
        return out


# ------------------------------------------------------------------------------------------------------ the HF rig
MODES = {1: "LSB", 2: "USB", 3: "CW", 4: "FM", 5: "AM", 6: "FSK", 7: "CW-R", 9: "FSK-R"}


class Ts480:
    """A small TS-480 behind the CAT port: the commands Sky Command uses. Setters answer nothing (AI0), as a real rig;
    unknown commands answer '?;'. IF is the 38-character TS-480 layout (PC command reference, IF)."""

    def __init__(self, hz=14195000, mode=2):
        self.vfo_hz = [hz, 7074000]
        self.mode, self.fr, self.ft = mode, 0, 0
        self.rit = self.xit = 0
        self.off = 0
        self.power = 1
        self.ai = 1
        self.tx = 0
        self.log = []               # every command the rig received, in order
        self.keyed = []             # KY texts (the CW ID)

    def if_answer(self):
        hz = self.vfo_hz[1 if self.fr == 1 else 0]
        split = 1 if self.ft != self.fr else 0
        s = "IF%011d%s%s%04d%d%d0%02d%d%d%d%d%d%d%02d %s" % (
            hz, " " * 5, "-" if self.off < 0 else "+", abs(self.off), self.rit, self.xit, 0, self.tx, self.mode,
            self.fr, 0, split, 0, 0, ";")
        assert len(s) == 38
        return s

    def command(self, c):
        """One command without its ';' -> the answer text ('' for none)."""
        self.log.append(c)
        if not self.power and c[:2] != "PS":
            return ""               # an off rig answers only PS (a real one answers nothing at all)
        k, a = c[:2], c[2:]
        if k == "PS":
            if a == "":
                return f"PS{self.power};"
            self.power = 1 if a == "1" else 0
            return ""
        if k == "AI":
            self.ai = int(a or 0)
            return "" if a else f"AI{self.ai};"
        if k == "ID":
            return "ID020;"
        if k == "IF":
            return self.if_answer()
        if k in ("FA", "FB"):
            i = 0 if k == "FA" else 1
            if a:
                self.vfo_hz[i] = int(a)
                return ""
            return f"{k}{self.vfo_hz[i]:011d};"
        if k == "FR":
            if a:
                self.fr = self.ft = int(a)
                return ""
            return f"FR{self.fr};"
        if k == "FT":
            if a:
                self.ft = int(a)
                return ""
            return f"FT{self.ft};"
        if k == "MD":
            if a:
                self.mode = int(a)
                return ""
            return f"MD{self.mode};"
        if k in ("RT", "XT"):
            if a:
                setattr(self, "rit" if k == "RT" else "xit", int(a))
                return ""
            return f"{k}{self.rit if k == 'RT' else self.xit};"
        if k == "RC":
            self.off = 0
            return ""
        if k in ("RU", "RD"):
            step = int(a or "10")
            self.off = max(-9990, min(9990, self.off + (step if k == "RU" else -step)))
            return ""
        if k == "KS":
            return ""
        if k == "KY":
            self.keyed.append(a)
            return ""
        if k in ("TX", "RX"):
            self.tx = 1 if k == "TX" else 0
            return ""
        return "?;"

    def text(self, t):
        """A whole CAT text ('AI0;ID;IF;FT;') -> the concatenated answers."""
        return "".join(self.command(c) for c in t.split(";") if c)


# ------------------------------------------------------------------------------------------------------ Transporter
class Transporter:
    """The D72 Transporter's relay (0xD2B00) and CW ID (0xD26C4), without the radio."""

    def __init__(self, cmdr, trp, rig_text, send_frame, now=time.monotonic, d72form=False):
        self.cmdr, self.trp = cmdr, trp
        self.d72form = d72form              # True: one frame per rig answer WITHOUT its ';', as a real TH-D72 sends
                                            # (its line dispatcher 0xD30DE, read in the TH-D72's firmware)
        self.rig_text = rig_text            # str -> str: the rig's answers to a CAT text
        self.send_frame = send_frame        # bytes -> None: a UI frame to transmit
        self.now = now
        self.relay = 0
        self.next_id = now()                # the D72 arms the ID timer at 0: it IDs at once
        self.hold_until = 0.0
        self.ignored = 0
        self.ids = 0

    def reply(self, text):
        if self.d72form and not text.startswith("MO"):   # MO0;/MO1; is the Transporter's own packet, ';' kept
            for a in text.split(";"):
                if a.strip("\r\n"):
                    self.send_frame(ui_build(self.trp, DEST, a.strip("\r\n")[:INFO_MAX]))
            return
        for i in range(0, len(text), INFO_MAX):   # one answer per frame would be the D72's; 50 bytes is the limit
            self.send_frame(ui_build(self.trp, DEST, text[i:i + INFO_MAX]))

    def frame(self, f):
        p = ui_parse(f)
        if not p or not same_call(p[1], DEST) or not same_call(p[0], self.cmdr):
            self.ignored += 1
            return
        text = p[2].split(b"\r")[0][:INFO_MAX].decode("ascii", "replace")
        if text.startswith("MO0") or text.startswith("MO1"):
            self.relay = 1 if text[2] == "1" else 0
            self.reply(f"MO{self.relay};")
            return
        ans = self.rig_text(text)
        if ans:
            self.reply(ans)

    def cwid_call(self):
        return self.trp.split("-")[0]       # the D72 cuts the SSID (0xD1B70)

    def tick(self):
        """CW ID. D72 E16 (SKYCOMMAND_RE.md): only while the HF-audio relay transmits (state F3), because the rig's
        side-tone must go out on the return band; the first time the relay is on (timer 51 starts at 0), then every
        10 min. KY's text field is 24 characters, space padded."""
        t = self.now()
        if self.relay and t >= self.next_id:
            self.rig_text("KS020;")
            self.rig_text("KY " + f"DE {self.cwid_call()}".ljust(24) + ";")
            self.next_id = t + CWID_S
            self.hold_until = t + CWID_HOLD_S
            self.ids += 1


# ------------------------------------------------------------------------------------------------------ main
def run_sim(args):
    """Frames as hex lines on stdin -> answer frames as hex lines on stdout (a stand-in for tests and the emulator)."""
    rig = Ts480()
    out = sys.stdout
    trp = Transporter(args.cmdr, args.trp, rig.text, lambda f: print(f.hex(), file=out, flush=True))
    for line in sys.stdin:
        line = line.strip()
        if line:
            trp.frame(bytes.fromhex(line))
        trp.tick()


def run_serial(args):
    import serial                            # pyserial
    kiss = serial.Serial(args.kiss, args.kiss_baud, timeout=0.05)
    rig = serial.Serial(args.rig, 9600, bytesize=8, parity="N", stopbits=1, timeout=0.05, rtscts=args.rtscts)

    def rig_text(t):
        if t.startswith("PS"):
            rig.reset_input_buffer()          # the D72 flushes both rings for PS (0x9DEB6)
        rig.write(t.encode("ascii"))
        rig.flush()
        deadline, ans = time.monotonic() + args.rig_wait, b""
        while time.monotonic() < deadline:
            ans += rig.read(256)
        return ans.decode("ascii", "replace")

    trp = Transporter(args.cmdr, args.trp, rig_text, lambda f: kiss.write(kiss_wrap(f)))
    rd = KissReader()
    print(f"skyrelay: Transporter {args.trp} for Commander {args.cmdr}; KISS {args.kiss}, rig {args.rig}", flush=True)
    while True:
        for f in rd.feed(kiss.read(512)):
            trp.frame(f)
        trp.tick()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cmdr", required=True, help="Commander call (D72 menu 500)")
    ap.add_argument("--trp", required=True, help="Transporter call (D72 menu 501), must differ")
    ap.add_argument("--sim", action="store_true", help="simulated TS-480, hex frames on stdin/stdout")
    ap.add_argument("--kiss", help="the radio's KISS serial port (USB COM or Bluetooth SPP)")
    ap.add_argument("--kiss-baud", type=int, default=9600)
    ap.add_argument("--rig", help="the HF rig's CAT port")
    ap.add_argument("--rtscts", action="store_true", help="RTS/CTS on the rig port (TS-480 uses it)")
    ap.add_argument("--rig-wait", type=float, default=0.15, help="seconds to collect the rig's answers")
    a = ap.parse_args()
    if same_call(a.cmdr, a.trp) or a.cmdr.upper().startswith("NOCALL") or a.trp.upper().startswith("NOCALL"):
        ap.error("the two calls must be set and differ (the D72 refuses NOCALL and equal calls)")
    if a.sim:
        run_sim(a)
    elif a.kiss and a.rig:
        run_serial(a)
    else:
        ap.error("--sim, or --kiss and --rig")


if __name__ == "__main__":
    main()
