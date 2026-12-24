#!/usr/bin/env python3
"""fkcat.py - talk to a real TH-D74 running the Frank Mode patch over CAT.

The radio's CDC endpoint does not drain unless DTR is asserted (TH-D74 log/LESSONS_LEARNED.md), so every port this
opens sets dtr = True. Baud is ignored; commands and replies end with CR.

    fkcat.py COM3 stat                 the whole of fv_stat, named
    fkcat.py COM3 stat mod_starve ...  only these fields
    fkcat.py COM3 watch 0.5 vframes in24_lost   poll named fields until interrupted
    fkcat.py COM3 dbg 0                16 samples of fv_dbg from chunk 0
    fkcat.py COM3 tap cw.wav 800       all of fv_dbg as a WAV, with a keying trace (a -DFV_CWTAP=1 module)
    fkcat.py COM3 cw                   watch the CW decoder (windows, lost, margin, text)
    fkcat.py COM3 cwline                what the CW line on the SCREEN is doing, and why if nothing
    fkcat.py COM3 cat MD 0             any stock command: "MD 0" -> MD 0,1
    fkcat.py COM3 tx 3.0               key up for 3 s through the gate, with keepalives

`tx` arms (FK A), keys (FK T), sends FK K every 0.5 s and releases (FK R). The radio refuses an unarmed FK T, and
its own 5 ms tick unkeys at the 10 s ceiling or after 2 s of silence from us whatever this script does - including
being killed mid-transmission. Do not use it while the owner is running an updater on the same port.

It also reads the start watchdog (FK W) before and after, because the most common way for a key-up to end early is
not a limit at all: Frank rides the stock D-STAR transmitter, and with Menu 610 My Callsign blank that transmitter
refuses to key while the gate counts down against a transmission that never began. When `tx` ends early it says
which of the two happened.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import select
import os
import signal
import subprocess
import sys
import tempfile
import time

# pyserial is imported where a COM port is opened (Radio below), not here: the web page runs this module under
# Pyodide, which has no pyserial, with its own transport object handed to Radio (docs/WIZARD.md, W2).

# fv_stat, word by word, in the order dsp/hook/fv_hook.c declares it. Character arrays take one entry per word and
# are shown as text. 96 words, which is the ceiling: see the .fvstat note in dsp/hook/fv_hook.c.
# tests/test_statlayout.py asserts that this list, struct fv_stat in dsp/hook/fv_hook.c, FV_STAT_WORDS in
# arm/patch/fv_cat.c and the word count dsp/hook/build.sh checks all agree.
FIELDS = (
    "magic blocks_a blocks_b other inited idle_calls work_calls vframes last_mode in24_lost vq_lost dbg_n "
    "src dst group src_call:3 dst_call:3 prep pres_calls pres_state pres_frames voc_cmds voc_ours voc_pcm "
    "hdr:11 tx_cmds tx_last tx_mode held22 rel22 mic_n conv_calls conv_ours tx_voices tx_state held_blk "
    "t4_01 route_mode route_fixed lock_mode tx_dst tx_slot route_hdr:6 t4_after_tx tx_pad:s "
    "set_state set_flags set_slot set_reads set_adj:h set_id "
    "gate_state gate_why gate_mode enc_delay band_a_mode tx_rec_mode gate_frank gate_stock gate_revert my_call:3 "
    "ch_how ch_need ch_recent ch_rt ext_ok arm_present pub_seq t4_after_other mod_starve dbg_addr dbg_cap "
    "dmr_pol:s dmr_locked dmr_try"
).split()

MODES = ("none", "DMR", "P25", "NXDN", "YSF", "M17", "DSTAR")


def layout():
    """[(name, first word, words, kind)] and the total word count.

    Kinds: "u" unsigned, "s" signed, "c" text (the tag is the word count), "h" TWO SIGNED HALVES in one word.
    "h" exists because .fvstat is full at 96 words: set_adj carries dmr_tx_adj in its low half and the transmit
    frequency trim in its high half rather than taking a 97th word, which would not link (see fv_hook.c).
    """
    out, w = [], 0
    for f in FIELDS:
        name, _, tag = f.partition(":")
        n, kind = 1, "u"
        if tag in ("s", "h"):
            kind = tag
        elif tag:
            n = int(tag)
            kind = "c"
        out.append((name, w, n, kind))
        w += n
    return out, w


LAYOUT, NWORDS = layout()


class _SockPort:
    """A socket that answers to the handful of pyserial calls below, so the same client can talk either to a local
    COM port or to tools/catbridge.py on the machine the radio is actually plugged into."""

    def __init__(self, host, port, timeout):
        import socket as _s
        self.s = _s.create_connection((host, port), timeout=5)
        self.timeout = timeout
        self.s.settimeout(timeout)
        self.dtr = True                                    # the bridge holds the real DTR

    def write(self, b): self.s.sendall(b)
    def flush(self): pass

    def read_until(self, end):
        buf = b""
        while not buf.endswith(end):
            try:
                d = self.s.recv(1)
            except OSError:
                break
            if not d:
                break
            buf += d
        return buf

    def reset_input_buffer(self):
        self.drain()

    def drain(self, quiet=0.25):
        self.s.settimeout(quiet)
        try:
            while self.s.recv(4096):
                pass
        except OSError:
            pass
        self.s.settimeout(self.timeout)

    def close(self): self.s.close()


class _PipePort:
    """A child process whose stdin/stdout are the radio, for reaching a bridge that no route here can address.

    The bench laptop is on an overlay network this container has no IP route into - ssh gets there through a userspace
    `ts nc` proxy - so a TCP connection to the bridge's port is refused while the bridge is perfectly healthy.
    That same proxy pipes any port, which is all this needs. Spawning it per run also means there is no forwarder
    to keep alive: an all-night walk that re-opens the radio cannot be stranded by a tunnel that timed out.
    """

    def __init__(self, cmd, timeout):
        # start_new_session: the child is `/bin/sh -c "ts nc ..."`, so terminate() kills the SHELL and leaves `ts`
        # holding the TCP connection. The bridge serves one client at a time, so a leaked `ts` locks the radio out
        # of every later run while netstat on the bench laptop still shows the port LISTENING and one ESTABLISHED
        # connection from here - which reads exactly like "the bridge died". Measured 2026-12-14: one leaked proxy
        # from a sweep that hit a broken pipe made the next connection attempt fail with "connection was refused".
        # Its own process group means close() can take the whole tree down.
        # stderr to a file, not DEVNULL: when the far end exits (catpipe.py could not open the port because a
        # catbridge.py still held it, 2026-12-18) the only symptom used to be a bare BrokenPipeError. write() now
        # raises it WITH the child's last words.
        self.err = tempfile.TemporaryFile()
        self.p = subprocess.Popen(cmd, shell=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=self.err, bufsize=0, start_new_session=True)
        self.timeout = timeout
        self.dtr = True                                    # the bridge holds the real DTR

    def write(self, b):
        try:
            self.p.stdin.write(b)
        except BrokenPipeError as e:
            raise BrokenPipeError(e.errno, "pipe command exited (rc %s): %s" % (self._rc(), self._last_words())) from e

    def flush(self):
        try:
            self.p.stdin.flush()
        except BrokenPipeError as e:
            raise BrokenPipeError(e.errno, "pipe command exited (rc %s): %s" % (self._rc(), self._last_words())) from e

    def _rc(self):
        try:
            return self.p.wait(timeout=2)
        except subprocess.TimeoutExpired:
            return None

    def _last_words(self):
        try:
            self.err.seek(0)
            tail = self.err.read()[-400:].decode("utf-8", "replace").strip()
        except (OSError, ValueError):
            tail = ""
        return tail or "(nothing on stderr)"

    def _readbyte(self, timeout):
        r, _, _ = select.select([self.p.stdout], [], [], timeout)
        return self.p.stdout.read(1) if r else b""

    def read_until(self, end):
        buf = b""
        while not buf.endswith(end):
            d = self._readbyte(self.timeout)
            if not d:
                break
            buf += d
        return buf

    def reset_input_buffer(self):
        self.drain()

    def drain(self, quiet=0.25):
        while self._readbyte(quiet):
            pass

    def close(self):
        try:
            self.p.stdin.close()
        except OSError:
            pass
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(os.getpgid(self.p.pid), sig)
            except (ProcessLookupError, PermissionError):
                break
            try:
                self.p.wait(timeout=5); break
            except Exception:
                continue


class Radio:
    """`port` is a COM port name, `host:port` of a tools/catbridge.py, `pipe:CMD`, or a TRANSPORT OBJECT: anything
    with pyserial's write / flush / read_until(b"\\r") / reset_input_buffer / close, a writable `dtr`, and either
    drain(quiet) or a settable `timeout` + read(n). The web page passes a WebSerial bridge here (web/py/fvradio.py)
    and the host tests a fake radio, so both run exactly the framing below."""

    def __init__(self, port, timeout=1.0):
        if not isinstance(port, str):
            self.s = port                                  # a transport the caller built (WebSerial, a fake)
        elif port.startswith("pipe:"):
            self.s = _PipePort(port[5:], timeout)
        elif ":" in port and not port.upper().startswith("COM"):
            host, _, tp = port.rpartition(":")
            self.s = _SockPort(host, int(tp), timeout)
        else:
            import serial
            self.s = serial.Serial(port, 9600, timeout=timeout)
            self.s.dtr = True                              # or the endpoint never drains
        self._timeout = timeout
        time.sleep(0.2)
        self.s.reset_input_buffer()

    def drain(self, quiet=0.25):
        """Read until the radio has been silent for `quiet`. Without this, one command's second line is read as
        the next command's reply and every row after it is wrong. `FK T` alone answers twice (the stock `TX`
        handler answers for itself), which is enough to shift everything that follows - and the shift is invisible
        because the wrong answer is a well-formed answer to a different question. The first run of this against
        the real radio read `FK K0000` as the reply to `FK A`."""
        d = getattr(self.s, "drain", None)
        if d:
            d(quiet)
            return
        self.s.timeout = quiet                             # pyserial: discarding the buffer does not wait
        while self.s.read(4096):
            pass
        self.s.timeout = self._timeout

    def ask(self, cmd, want=None, tries=3):
        """Send cmd and return its reply.

        want: only a line starting with this counts. It defaults to the WHOLE command, not its first token: every
        gate command begins `FK `, so a first-token filter cannot tell `FK A` from `FK K` and happily returns the
        wrong one. `FK T` must still pass want explicitly, because the stock `TX` handler answers for itself."""
        want = want or cmd
        for _ in range(tries):
            self.drain()
            self.s.write((cmd + "\r").encode())
            self.s.flush()
            for _ in range(4):                             # skip whatever the stock handler said for itself
                r = self.s.read_until(b"\r").decode("latin1").strip()
                if not r:
                    break
                if r == "?" or r.startswith(want):
                    return r
        return ""

    def ask_fast(self, cmd, tries=2):
        """ask() without the 0.25 s pre-drain, for bulk reads whose reply quotes the request back.

        Safe ONLY when the reply contains the request verbatim. FK V and FK G echo their offset, so a line
        left over from the previous command cannot be mistaken for this one's answer - it names a different
        offset and is skipped - and a desync corrects itself on the next read instead of silently returning
        the wrong pixels. Do not use it for FK A / FK T / FK K, where the replies do not identify themselves
        and the drain is the only thing keeping them apart.

        The drain costs a quarter of a second per call. Reading the whole 240x180 panel is 2,700 calls, so it
        is eleven minutes of waiting on a transfer that has nothing to wait for.
        """
        for _ in range(tries):
            self.s.write((cmd + "\r").encode())
            self.s.flush()
            for _ in range(8):
                r = self.s.read_until(b"\r").decode("latin1").strip()
                if not r:
                    break
                if r == "?" or r.startswith(cmd):
                    return r
        return ""

    def words(self, first, n):
        """n fv_stat words from first, as a list of ints."""
        out = []
        while len(out) < n:
            k = first + len(out)
            r = self.ask("FK S%02X" % k)
            if not r.startswith("FK S"):
                raise RuntimeError("FK S%02X answered %r" % (k, r))
            hexs = r[4:].lstrip()[2:]                      # drop the echoed index
            got = [int(hexs[i:i + 8], 16) for i in range(0, len(hexs) - 7, 8)]
            if not got:
                raise RuntimeError("FK S%02X gave no words: %r" % (k, r))
            out += got
        return out[:n]

    def close(self):
        try:
            self.s.dtr = False
        except OSError:
            pass
        self.s.close()


def signed(v):
    return v - 0x100000000 if v & 0x80000000 else v


def halves(v):
    """a word holding two signed 16-bit fields, low first"""
    return tuple(h - 0x10000 if h & 0x8000 else h for h in (v & 0xFFFF, (v >> 16) & 0xFFFF))


def text(ws):
    b = b"".join(w.to_bytes(4, "little") for w in ws)
    return b.split(b"\0")[0].decode("latin1", "replace").rstrip()


def show(ws, only=None):
    for name, first, n, kind in LAYOUT:
        if only and name not in only:
            continue
        v = ws[first:first + n]
        if kind == "c":
            print("%-16s %s" % (name, text(v)))
        elif kind == "s":
            print("%-16s %d" % (name, signed(v[0])))
        elif kind == "h":
            lo, hi = halves(v[0])
            print("%-16s %-10s 0x%08X  (low %d, high %d)" % (name, "%d/%d" % (lo, hi), v[0], lo, hi)
                  if name != "set_adj" else
                  "%-16s %-10s 0x%08X  (dmr_tx_adj %d samples, tx_trim %+d Hz)" % (name, "%d/%d" % (lo, hi),
                                                                                   v[0], lo, hi))
        else:
            x = v[0]
            extra = ""
            if name in ("last_mode", "tx_mode", "ch_recent", "gate_mode", "tx_rec_mode") and x < len(MODES):
                extra = "  (%s)" % MODES[x]
            if name == "magic":
                extra = "  (%r)" % x.to_bytes(4, "little").decode("latin1")
            print("%-16s %-10d 0x%08X%s" % (name, x, x, extra))


def tap(r, path, pitch, relink=None):
    """Read the whole of fv_dbg over CAT and say what is in it.

    In a `-DFV_CWTAP=1` module (docs/CW.md section 6 step 1) fv_dbg holds 0.5 s of the SPEAKER stream at 8 kHz
    instead of transmit voice, armed by the first loud sample. This answers the question the whole CW feature
    rests on - whether the stock DSP puts CW audio on the stream Frank's hook already sees - and the emulator
    cannot answer it, because the only input it can play into is a band's FM detector output.

    250 CAT round trips for 4,000 samples. Writes an 8 kHz mono WAV and prints RMS, the dominant frequency by a
    plain DFT, and a keying trace at `pitch` so a dit pattern is visible as text.
    """
    import math
    import struct as _s
    import wave
    at = {nm: f for nm, f, _, _ in LAYOUT}
    ws = r.words(0, NWORDS)
    cap, n = ws[at["dbg_cap"]], ws[at["dbg_n"]]
    print("# dbg_n %d of cap %d  (0 = the capture never armed: no sample passed the threshold)" % (n, cap))
    if not n:
        return 1
    xs = []
    for k in range((n + 15) // 16):
        # 250 round trips through an ssh tunnel to the bench laptop, and the first real attempt at this capture
        # died on chunk 9 of 250 with a BrokenPipeError when that tunnel dropped. The buffer itself is safe - it
        # fills once per power cycle and this one is at the ceiling - so a drop costs nothing but the reconnect.
        for attempt in range(4):
            try:
                a = r.ask("FK D%02X" % k, want="FK D")
                break
            except (OSError, RuntimeError):
                if attempt == 3 or relink is None:
                    raise
                print("# link dropped at chunk %d of %d - reconnecting" % (k, (n + 15) // 16), flush=True)
                r = relink()
        h = a[6:]                                   # "FK D" + 2 hex digits of the chunk number
        for i in range(16):
            v = int(h[4 * i:4 * i + 4], 16)
            xs.append(v - 65536 if v >= 32768 else v)
    xs = xs[:n]
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
        w.writeframes(b"".join(_s.pack("<h", v) for v in xs))
    rms = math.sqrt(sum(float(v) * v for v in xs) / len(xs))
    best, bf = 0.0, 0
    for f in range(200, 2001, 25):                  # 8 kHz sampling: everything a CW pitch can be
        re = sum(v * math.cos(2 * math.pi * f * i / 8000.0) for i, v in enumerate(xs))
        im = sum(v * math.sin(2 * math.pi * f * i / 8000.0) for i, v in enumerate(xs))
        p = re * re + im * im
        if p > best: best, bf = p, f
    print("# %d samples, %.3f s, RMS %.0f of 32768, strongest %d Hz -> %s" %
          (len(xs), len(xs) / 8000.0, rms, bf, path))
    # 10 ms cells at the operator's pitch, printed as a line: a dit at 20 WPM is six cells.
    cell, line = 80, []
    for i in range(0, len(xs) - cell, cell):
        re = sum(xs[i + j] * math.cos(2 * math.pi * pitch * j / 8000.0) for j in range(cell))
        im = sum(xs[i + j] * math.sin(2 * math.pi * pitch * j / 8000.0) for j in range(cell))
        line.append(math.sqrt(re * re + im * im))
    peak = (max(line) if line else 0.0) or 1.0
    print("# keying at %d Hz, one character per 10 ms (#  = over half peak, . = over a tenth):" % pitch)
    print("  " + "".join("#" if v > peak / 2 else ("." if v > peak / 10 else " ") for v in line))
    return 0


def cw_fields(ans):
    """Split an `FK C` answer. Layout (arm/patch/fv_cat.c): <present><on><wpm 2><margin 4><windows 8><lost 4>
    <stuck 4> then the decoded line, space padded, to the end. Returns None if the radio did not answer FK C.

    `stuck` counts times the slicer latched on a mark that never ended - see src/fv_cwrx.h. Added 2026-12-16.

    An older radio sends 20 fixed characters and no stuck count. The four characters at that offset are then
    the start of the decoded line, so this reader only takes them as a count when they ARE four hex digits,
    and reports `stuck` as None otherwise. That test is not sound - a line beginning DEAD or ABC1 is hex, and
    a line beginning DE is the single most likely thing a CW decoder ever sees - so a stuck count of 0xDE..
    on an old radio is a misread, not a fault. What it buys is that the common case (a line that is not hex,
    or no line at all) reads correctly on both formats instead of raising. Callers that must be certain
    should read the raw answer with `fkcat.py PORT cat "FK C"`."""
    if not ans.startswith("FK"):
        return None
    h = ans[2:].lstrip()                      # the radio answers "FK C..."; the space is the stock convention
    if not h.startswith("C"):                 # anchored, NOT ans.find("C") - the decoded line contains Cs
        return None
    h = h[1:]
    if len(h) < 20:
        return None
    def sgn16(v):
        return v - 65536 if v >= 32768 else v
    tail = h[20:24]
    new_format = len(tail) == 4 and all(c in "0123456789abcdefABCDEF" for c in tail)
    return {
        "present": h[0] == "1",
        "on": h[1] == "1",
        "wpm": int(h[2:4], 16),
        "margin": sgn16(int(h[4:8], 16)),
        "windows": int(h[8:16], 16),
        "lost": int(h[16:20], 16),
        "stuck": int(tail, 16) if new_format else None,
        "line": (h[24:] if new_format else h[20:]).rstrip(),
    }


def cwline_fields(ans):
    """Split an `FK L` answer - the CW line ON THE SCREEN. Layout (arm/patch/fv_cat.c): <up><tnc 2> then the
    shown text to the end. `up` is 0 for "not ours", else band + 1. Anchored on "L", not ans.find("L"),
    because the shown text can contain an L."""
    if not ans.startswith("FK"):
        return None
    h = ans[2:].lstrip()
    if not h.startswith("L"):
        return None
    h = h[1:]
    if len(h) < 3:
        return None
    up = int(h[0])
    tnc = int(h[1:3], 16)
    return {
        "up": up > 0,
        "band": "AB"[up - 1] if up else None,
        "tnc": tnc,
        "tnc_running": 4 <= tnc <= 7,
        "shown": h[3:],
    }


def cwline_why(f):
    """One line saying what the strip is doing, and when it is doing nothing, WHY. A blank strip looks the
    same whether there is no CW, no text or a TNC holding the rectangle, and after a flash that is exactly
    the question being asked."""
    if f["up"]:
        return "band %s shows %r" % (f["band"], f["shown"])
    if f["tnc_running"]:
        return ("nothing: a TNC is running (0x%02X) and Frank yields the strip to it - "
                "switch APRS/KISS off with F + [5 LIST]" % f["tnc"])
    return "nothing: no band in CW with text decoded (TNC byte 0x%02X, not running)" % f["tnc"]


def cw_watch(r, period=1.0):
    """Live view of the CW decoder. Prints a row when the decoded line changes, and a status row every poll so
    a silent decoder can still be told apart from a stopped one - the distinction that cost 2026-12-15."""
    print("  time   det  key   wpm  margin(dB)   windows  lost  stuck   decoded")
    t0 = time.time()
    last_line, last_w, stalled = None, None, 0
    while True:
        ans = r.ask("FK C", want="FK")
        f = cw_fields(ans)
        if f is None:
            print("  FK C answered %r - no CW build in this radio?" % ans, flush=True)
            return 1
        if not f["present"]:
            print("  %5.1f  no CW detector published by the DSP module" % (time.time() - t0), flush=True)
            time.sleep(period)
            continue
        moving = "" if f["windows"] != last_w else "  (windows NOT advancing)"
        stalled = stalled + 1 if f["windows"] == last_w else 0
        print("  %5.1f   %s    %s   %3d   %+7.1f   %8d  %4d  %5s   %s%s"
              % (time.time() - t0, "yes", "DOWN" if f["on"] else "up  ", f["wpm"],
                 f["margin"] / 42.0,                      # 128 counts per octave of power: /42 is decibels
                 f["windows"], f["lost"],
                 "-" if f["stuck"] is None else f["stuck"],   # "-": a radio older than the watchdog
                 repr(f["line"]) if f["line"] != last_line else "",
                 moving), flush=True)
        last_line, last_w = f["line"], f["windows"]
        time.sleep(period)


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    port, cmd, rest = sys.argv[1], sys.argv[2], sys.argv[3:]
    r = Radio(port)
    try:
        # Retry before blaming the radio. Over the ssh pipe the first exchange also pays for the ssh connect and
        # starting python on the laptop - seconds, not the 0.31 s a warm round trip costs - so a cold pipe loses
        # the first command or two. On 2026-12-17 that produced "is the Frank Mode patch flashed?" twice against
        # a radio that was flashed, awake and answering: the probe after it got ID, FV and TY back, and FK itself
        # answered on the next attempt. An empty reply is a transport result until it survives a retry.
        hello = ""
        for _ in range(5):
            hello = r.ask("FK", tries=2)
            if hello.startswith("FK "):
                break
            time.sleep(1.0)
        if not hello.startswith("FK "):
            # Separate "no radio" from "no Frank": a stock command needs no patch, so if ID answers and FK does
            # not, the image is the suspect; if neither answers, the radio is off or the port is held. Note the
            # USB bridge keeps the COM port enumerated when the radio is powered down, so the port existing proves
            # nothing (Auto Power Off looks exactly like a crash from here).
            ident = r.ask("ID", tries=2)
            if ident.startswith("ID "):
                print("FK answered %r but stock ID answered %r - the radio is awake, so this looks like an image "
                      "without the Frank Mode CAT row." % (hello, ident), file=sys.stderr)
            else:
                print("Neither FK nor ID answered (%r / %r) - the radio is powered off, or something else holds "
                      "the port. The COM port stays enumerated while the radio is off." % (hello, ident), file=sys.stderr)
            if cmd != "cat":
                return 1
        else:
            print("# %s  (magic, words, module present)" % hello)

        if cmd == "stat":
            show(r.words(0, NWORDS), set(rest) or None)
        elif cmd == "watch":
            period = float(rest[0]) if rest else 1.0
            names = rest[1:] or ["vframes", "in24_lost", "vq_lost", "mod_starve", "tx_state"]
            want = [(nm, f, n, k) for nm, f, n, k in LAYOUT if nm in names]
            lo = min(f for _, f, _, _ in want)
            hi = max(f + n for _, f, n, _ in want)
            print("time  " + "  ".join("%s" % nm for nm, _, _, _ in want))
            t0 = time.time()
            while True:
                ws = r.words(lo, hi - lo)
                vals = []
                for nm, f, n, k in want:
                    v = ws[f - lo:f - lo + n]
                    if k == "c":
                        vals.append(text(v))
                    elif k == "h":
                        vals.append("%d/%d" % halves(v[0]))
                    else:
                        vals.append(str(signed(v[0]) if k == "s" else v[0]))
                print("%5.1f  %s" % (time.time() - t0, "  ".join(vals)), flush=True)
                time.sleep(period)
        elif cmd == "dbg":
            print(r.ask("FK D%02X" % int(rest[0], 0)))
        elif cmd == "tap":
            return tap(r, rest[0] if rest else "cwtap.wav", float(rest[1]) if len(rest) > 1 else 800.0,
                       relink=lambda: Radio(port))
        elif cmd == "cw":
            return cw_watch(r, float(rest[0]) if rest else 1.0)
        elif cmd == "cwline":
            ans = r.ask("FK L", want="FK")
            f = cwline_fields(ans)
            if f is None:
                print("FK L answered %r - no CW line in this radio?" % ans)
                return 1
            print(cwline_why(f))
        elif cmd == "cat":
            print(r.ask(" ".join(rest)))
        elif cmd == "tx":
            secs = float(rest[0]) if rest else 1.0
            if secs > 9.0:
                print("the radio's ceiling is 10 s; ask for less", file=sys.stderr)
                return 1
            w0 = r.ask("FK W", want="FK W")
            print("arm:", r.ask("FK A"))
            print("key:", r.ask("FK T"))
            t0 = time.time()
            early = None
            try:
                while time.time() - t0 < secs:
                    time.sleep(0.4)
                    k = r.ask("FK K", want="FK K")
                    print("  keepalive:", k, flush=True)
                    # The radio let go while we were still asking it not to. Say so, and say which limit did it:
                    # a blank Menu 610 makes the stock D-STAR transmitter refuse the key-up the gate accepted,
                    # and the start watchdog is what releases it (docs/LESSONS.md).
                    if len(k) >= 8 and k[4:8] == "0000":
                        early = time.time() - t0
                        break
            finally:
                print("release:", r.ask("FK R"))
                print("disarm:", r.ask("FK Z"))
                w1 = r.ask("FK W", want="FK W")
                print("watchdog:", w1)
                if early is not None:
                    print(f"  ** the radio released itself after {early:.1f} s of {secs:.1f} s requested",
                          file=sys.stderr)
                    try:
                        if int(w1[8:10], 16) > int(w0[8:10], 16):
                            print("  ** the transmit path never ran: the key-up was refused before it started.\n"
                                  "     Check Menu 610 My Callsign on the radio - a Full Reset clears it, and the\n"
                                  "     stock D-STAR transmitter Frank rides refuses to key without it.",
                                  file=sys.stderr)
                        else:
                            print("  ** the transmit path did run, so this was the ceiling or the dead-man.",
                                  file=sys.stderr)
                    except ValueError:
                        pass
        else:
            print(__doc__)
            return 2
    finally:
        r.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
