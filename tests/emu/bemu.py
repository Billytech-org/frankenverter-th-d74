#!/usr/bin/env python3
"""bemu.py - drive the TH-D74 emulator for the part-B tests (FrankenVerter repo; uses the TH-D74 repo's
emu/hmp_session.py, emu/sd_image.py, emu/dstar_rx.py).

    from bemu import Radio
    r = Radio("build/emu/b3", "build/emu/flash.dsp.bin")
    r.start(); r.power_on(); r.keys("MODE"); r.shot("ch36_t3_dv"); print(r.pub()); r.stop()

One QEMU per Radio; start() refuses when two TH-D74 QEMUs already run (shared host). Only our own QEMU is ever
stopped (hmp_session.py stop). gdb only through `Radio(gdb=1275)` (never 1234 or 1276). Every card is a blank one made by
sd_image.py. Screenshots go to the TH-D74 journey images and are never overwritten.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import os
import re
import struct
import subprocess
import tempfile
import sys
import time

TH = os.environ.get("TH", os.environ.get("TH_D74", "../TH-D74"))
FV = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
HMP = [sys.executable, os.path.join(TH, "emu", "hmp_session.py")]
IMG = os.environ.get("BEMU_IMG", os.path.join(TH, "docs", "journey", "img"))   # BEMU_IMG: a scratch run

PUB, ARM_HDR, ARM_RT, ASTAT = 0xC209FF00, 0xC016E000, 0xC016E020, 0xC016E040   # src/fv_pick.h FVP_PUB_ADDR etc.
SET_EXT, SET_V1 = 0xC0C00FA0, 0xC0C00FF0
WORK, BANDST, CLASS = 0xC235C1A0, 0xC235AB70, 0xC235D3C8
FB = 0xC22C7818                                                # RGB565 240x180, stride 480 (R8 section 1)
FILL = {"DMR": 0x8A7A, "P25": 0xE3C3, "NXDN": 0x2CE9, "YSF": 0x2BFA, "M17": 0xD251, "DSTR": 0xD585,
        "FRNK": 0xFCC5}                                        # tools/fvbadge.py BADGES (Task 9)
TXHDR = 0x80000644
ASTAT_NAMES = ("chan_calls", "chan_band", "gate_calls", "gate_refused", "gate_need", "txb_calls", "txb_forced",
               "picks", "pick_mode", "menu_saves", "popups", "boots", "pub_torn", "idx_sanitized", "badge_draws",
               "badge_posts", "pick_need", "pp_calls", "mode_dv", "ptt_norun",
               "cwl_draws", "cwl_posts", "cwl_yields", "cwl_relost", "dest_picks", "cat_picks", "cat_keys",
               "flag_draws", "flag_posts", "flag_yields", "flag_relost", "cs_pub")                              # arm/patch/fv_kw.h struct fv_astat
EPOCH = 0xC209FF80                                             # arm/patch/fv_kw.h FV_EPOCH_ADDR
# The pattern fv_idle writes over the unused part of its two stacks at init (FV_PAINT, dsp/hook/fv_hook.c:210),
# little-endian as it lands in memory. Read by Radio.dsp_wmark().
FV_PAINT = (0x5354464B).to_bytes(4, "little")

STACKS = {0x6: (0xC233E04C, 0xC233EE4C), 0x10: (0xC233C04C, 0xC233D04C), 0xF: (0xC23503BC, 0xC23507BC)}  # R8 s.10
MAILBOX = 0xFFFF1FFF                                           # boot-mode mailbox (RR); read only
FV_STAT_KEYS = {"blocks0": 1, "t4_01": 50, "lock_mode": 53, "t4_after_tx": 62, "set_state": 64, "set_reads": 67,
                "t4_after_other": 89}                             # word indices in struct fv_stat (fv_hook.c)


def qemu_count():
    """How many TH-D74 QEMUs run on this host (at most two, shared with the IC-705 sessions).

    Anchored at the start of the line: a shell whose own command line merely *mentions* the pattern - the
    overnight runner that waits with `pgrep -f "qemu-system-arm -M thd74"`, or the grep looking for it - was
    counted as a radio on 2026-12-11 and refused every new run."""
    out = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout
    return sum(1 for l in out.splitlines() if re.match(r"\S*qemu-system-arm\S*\s.*-M thd74", l))


def map_addr(sym, mapfile=os.path.join(FV, "build", "hook", "fv_hook.map")):
    for line in open(mapfile):
        p = line.split()
        if len(p) == 2 and p[1] == sym:
            return int(p[0], 16)
    raise SystemExit(f"bemu: {sym} not in {mapfile}")


def mic48(path=os.path.join(FV, "build", "st", "mic48.pcm")):
    """The microphone input T1 used: tests/data/speech_joe_radio.wav (8 kHz) interpolated to 48 kHz, peak 0.3 FS,
    played twice (23.8 s, s16le). Made on first use (2.2 MB: kept in build/, not committed)."""
    if not os.path.exists(path):
        import wave
        import numpy as np
        w = wave.open(os.path.join(FV, "tests", "data", "speech_joe_radio.wav"))
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(float)
        z = np.interp(np.arange(len(x) * 6) / 6, np.arange(len(x)), x)
        z = np.round(z * 9830 / np.abs(z).max()).astype("<i2")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        np.concatenate([z, z]).tofile(path)
    return path


class Radio:
    def __init__(self, d, flash, randram=None, sim=True, card=True, debug="dsp,time,speaker", gdb=None, reboot=False,
                 cat=None, extra=None):
        self.d, self.flash = os.path.abspath(d), os.path.abspath(flash)
        self.randram, self.sim, self.card, self.debug = randram, sim, card, debug
        self.cat = cat                                    # TCP port for the USB CDC (CAT); emu/cat_client.py talks it
        # Extra QEMU arguments, for device properties that are set at realize and cannot be qom-set later -
        # thd74-dsp.audio-in-slot is the one this was added for (slot 1 is band B's detector, slot 0 band A's).
        self.extra = list(extra or [])
        # BEMU_EXTRA: more QEMU arguments for every run, e.g. "-icount shift=2,sleep=on" on a loaded host (the TH-D75
        # run's A2: host stalls burst the sub-MPU's 1 ms timers and the firmware resets itself).
        self.extra += os.environ.get("BEMU_EXTRA", "").split()
        if gdb not in (None, 1275):
            raise SystemExit("bemu: gdb only on port 1275 (shared host)")
        self.gdb, self.reboot = gdb, reboot

    # ---------------------------------------------------------------- process
    def start(self, slot_wait=None):
        """slot_wait: seconds to wait for a free QEMU slot (default BEMU_SLOT_WAIT, 0 = refuse at once). A test that
        stops its own QEMU and starts another (b_skymenu's power cycle, Sky S5d: run 25 lost its slot to another lane
        between stop and start) passes a long wait so the second half is not thrown away."""
        if slot_wait is None:
            slot_wait = float(os.environ.get("BEMU_SLOT_WAIT", "0"))
        end = time.time() + slot_wait
        while qemu_count() >= 2 and time.time() < end:
            time.sleep(10)
        if qemu_count() >= 2:
            raise SystemExit("bemu: two TH-D74 QEMUs already run on this host; wait for one to finish")
        # A second run of the same test would reuse this directory: it would copy a fresh flash over the pflash
        # file a live QEMU has mapped and talk to the other run's monitor, and every row after that reads the
        # wrong radio (2026-12-10: two b_picker runs overlapped because the shell printed the wrapper's pid, not
        # the test's, so the first looked finished).
        pidf = os.path.join(self.d, "qemu.pid")
        if os.path.exists(pidf):
            try:
                os.kill(int(open(pidf).read()), 0)
                alive = True
            except (OSError, ValueError):
                alive = False
            if alive:
                raise SystemExit(f"bemu: a QEMU is already running in {self.d} (another run of this test?); "
                                 f"stop it with emu/hmp_session.py stop {self.d}")
        os.makedirs(self.d, exist_ok=True)
        # -d guest_errors so QEMU records accesses to memory that is not mapped. Without it a guest store to an
        # unmapped address - address 0, say - is absorbed silently and the firmware runs on, while the same store
        # on real hardware raises a data abort and the radio stops being a radio. That is how a write to the ARM
        # exception vectors passed every row of b_cat.py and then hung the owner's radio (docs/LESSONS.md,
        # 2026-12-14). It goes to stderr, which hmp_session.py already folds into DIR/qemu.log.
        extra = ["-d", "guest_errors"]
        extra += ["-global", "thd74-dsp.sim=on"] if self.sim else []
        if self.card:
            img = os.path.join(self.d, "card.img")              # absolute: QEMU runs in self.d
            if os.path.exists(img):
                os.remove(img)
            subprocess.run([sys.executable, os.path.join(TH, "emu", "sd_image.py"), img], check=True,
                           stdout=subprocess.DEVNULL)
            extra += ["-drive", f"if=sd,file={img},format=raw"]
        if self.cat:
            extra += ["-chardev", f"socket,id=cat,host=127.0.0.1,port={self.cat},server=on,wait=off",
                      "-global", "omapl138-usb.chardev=cat"]
        # Make QEMU complain about accesses the guest should never make. A store to an unmapped address - the one
        # that mattered here was a byte written to 0x00000000, the ARM exception vectors - is silently dropped by
        # QEMU's unassigned-memory write, so a radio that would take a data abort on real hardware runs straight
        # through it in here. With this, the attempt is at least in qemu.log where a test can see it.
        extra += ["-d", "guest_errors"]
        if self.reboot:
            extra += ["-action", "reboot=reset"]               # a firmware or HMP reset restarts instead of exiting
        env = ["--env", f"THD74_DEBUG={self.debug}"]
        if self.randram:
            env += ["--env", f"THD74_RANDRAM={self.randram}"]
        if self.gdb:
            env += ["--gdb", str(self.gdb)]
        subprocess.run(HMP + ["start", self.d, "--flash", self.flash] + env + ["--"] + extra + self.extra, check=True)

    def stop(self):
        subprocess.run(HMP + ["stop", self.d], check=False)

    def power_on(self, wait=45):
        self.cmd("qom-set /machine/gpio in0 0x0800a080")
        time.sleep(2)
        self.cmd("qom-set /machine/gpio in0 0x8800a080")
        time.sleep(wait)

    def power_key(self):
        """One power-key press (off when on)."""
        subprocess.run(HMP + ["power", self.d], check=True)

    def swrst(self, wait=45):
        """Machine reset that keeps RAM, like the radio's SWRST (needs Radio(reboot=True))."""
        if not self.reboot:
            raise SystemExit("bemu: swrst() needs Radio(reboot=True)")
        self.cmd("system_reset")
        time.sleep(3)
        self.power_on(wait)

    def warm_reset(self, wait=45):
        """Machine reset, then power on. Needs Radio(reboot=True): without it QEMU's -no-reboot ends the process
        (docs/LESSONS.md B1, B5)."""
        self.cmd("system_reset")
        time.sleep(3)
        self.power_on(wait)

    # ---------------------------------------------------------------- monitor
    def cmd(self, *c, tries=4):
        """One HMP command, retried on a transient monitor failure.

        hmp_session.py talks to QEMU over a unix socket and now and then comes back non-zero on a perfectly
        healthy radio - one bad read in several thousand. Without a retry that single failure raises out of
        whatever loop is polling, which on 2026-12-17 discarded a run that had already spent its time booting
        and stepping band A into DMR. A read is idempotent, so retrying costs nothing and the last failure is
        still raised if the monitor is genuinely gone."""
        for i in range(tries):
            try:
                return subprocess.run(HMP + ["cmd", self.d, *c], capture_output=True, text=True,
                                      check=True).stdout
            except subprocess.CalledProcessError:
                if i == tries - 1:
                    raise
                time.sleep(0.4 * (i + 1))

    def keys(self, *k, gap=1.0):
        subprocess.run(HMP + ["keys", self.d, *k, "--gap", str(gap)], check=True)

    KEYCODES = {"MENU": 0x32, "ENT": 0x14, "AB": 0x31, "UP": 0x43, "DOWN": 0x42, "LEFT": 0x41, "RIGHT": 0x40,
                "F": 0x30, "MODE": 0x33, "MONI": 0x04, "MHZ": 0x00, "MARK": 0x10, "HASH": 0x20,
                "1": 0x03, "2": 0x13, "3": 0x23, "4": 0x02, "5": 0x12, "6": 0x22, "7": 0x01, "8": 0x11,
                "9": 0x21, "0": 0x10}

    def hold(self, key, seconds=1.6, until_change=False, cap=8.0):
        """Press and hold one key (the radio's long press: Clear in the text editor is a long [A/B]).

        until_change (S5c): a long press is GUEST time, and under icount on a loaded host 1.6 wall seconds were
        too few for Clear (b_skymenu runs 14, 14b, 20a). With it the key is held for at least `seconds`, then on
        until the screen differs from the one before the press (the long press fired: the field cleared), at most
        `cap` wall seconds. Keys act on release for a short press, so a change while held IS the long press. A
        screen that already shows the result (an empty field) simply holds to the cap, which Clear tolerates."""
        code = self.KEYCODES[key.upper()]
        h0 = self._screen_hash() if until_change else None
        t0 = time.time()
        self.cmd(f"qom-set /machine/ic730 down {code:#04x}")
        time.sleep(seconds)
        if until_change:
            while time.time() - t0 < cap and self._screen_hash() == h0:
                time.sleep(0.2)
            print(f"bemu hold {key}: {time.time() - t0:.1f} s wall", flush=True)
        self.cmd(f"qom-set /machine/ic730 up {code:#04x}")
        time.sleep(0.5)

    def _screen_hash(self):
        import hashlib
        tmp = os.path.join(tempfile.gettempdir(), f"bemu_hold_{os.getpid()}.png")
        if os.path.exists(tmp):
            os.unlink(tmp)
        subprocess.run(HMP + ["shot", self.d, tmp], check=True, stdout=subprocess.DEVNULL)
        with open(tmp, "rb") as f:
            h = hashlib.sha1(f.read()).hexdigest()
        os.unlink(tmp)
        return h

    def settle(self, timeout=12.0, quiet=0.6):
        """Block until the screen stops changing, so a shot cannot catch a half-drawn one.

        Every wait in this harness used to be a fixed time.sleep(). That is a race against the emulated
        radio's wall-clock speed, and on 2026-12-15 it finally bit: with seven agents and another QEMU on
        the host, M22's REFERENCE capture of stock item 120 caught "SSB High Cut ... kHz" with the value
        not yet painted, while the patched capture was byte-identical to every run since 2026-12-10. The
        test reported a stock item had changed; nothing had. Converging on a stable screen is the fix,
        because it scales with however slowly the box happens to be running.
        """
        import hashlib
        tmp = os.path.join(tempfile.gettempdir(), f"bemu_settle_{os.getpid()}.png")
        last, deadline = None, time.time() + timeout
        while time.time() < deadline:
            # hmp_session.py's `shot` refuses to overwrite, so the file has to go before every capture. Without
            # this the second pass of the loop raises CalledProcessError and settle() never converged at all -
            # which is what b_cw.py found on its first run, the day after this helper was written.
            if os.path.exists(tmp):
                os.unlink(tmp)
            subprocess.run(HMP + ["shot", self.d, tmp], check=True, stdout=subprocess.DEVNULL)
            try:
                h = hashlib.sha256(open(tmp, "rb").read()).hexdigest()
            except OSError:
                h = None
            if h is not None and h == last:
                os.unlink(tmp)
                return True
            last = h
            time.sleep(quiet)
        if os.path.exists(tmp):
            os.unlink(tmp)
        return False                                           # caller shoots anyway; a flake beats a hang

    def shot(self, name):
        """Screenshot into the TH-D74 journey images (name without .png); refuses to overwrite.

        BEMU_SHOT_SUFFIX renames every shot this run takes. The refusal is right - a chapter's images must not
        be silently replaced by another gate - but it also means a committed gate cannot be RE-RUN as a
        regression check without either clobbering a published image or stopping half way through, which is
        what b_badge.py and b_skeleton.py both did on 2026-12-16 when the CW line work changed a hook they
        share. With the suffix set they run to a verdict and write throwaway names."""
        out = os.path.join(IMG, name + os.environ.get("BEMU_SHOT_SUFFIX", "") + ".png")
        if os.path.exists(out):
            raise SystemExit(f"bemu: {out} exists; not overwriting (pick another name)")
        subprocess.run(HMP + ["shot", self.d, out], check=True, stdout=subprocess.DEVNULL)
        self.shots.append(out)
        return out

    shots = []

    def xp(self, addr, n):
        vals = []
        while len(vals) < n:                                   # HMP xp prints at most a few hundred bytes reliably
            k = min(256, n - len(vals))
            text = self.cmd(f"xp /{k}xb 0x{addr + len(vals):08x}")
            got = []
            for line in text.splitlines():
                if ":" in line:
                    got += [int(x, 16) for x in re.findall(r"0x([0-9a-fA-F]{2})\b", line.split(":", 1)[1])]
            if not got:
                raise SystemExit(f"bemu: xp 0x{addr:08x} gave nothing: {text!r}")
            vals += got[:k]
        return bytes(vals[:n])

    def fb_rect(self, x, y, w, h):
        """RGB565 pixels of a framebuffer rectangle, rows of ints (HMP pmemsave; relative path, QEMU runs in DIR)."""
        name = "fb_rect.bin"
        path = os.path.join(self.d, name)
        if os.path.exists(path):
            os.remove(path)
        self.cmd(f'pmemsave 0x{FB + y * 480:08X} {h * 480} "{name}"')
        for _ in range(50):
            if os.path.exists(path) and os.path.getsize(path) == h * 480:
                break
            time.sleep(0.1)
        d = open(path, "rb").read()
        return [list(struct.unpack_from(f"<{w}H", d, r * 480 + x * 2)) for r in range(h)]

    def mem(self, addr, n, name="mem.bin"):
        """Bytes of physical memory, in ONE monitor command (HMP pmemsave), for reads too big for xp.

        xp prints a few hundred bytes a time, so a kilobyte costs four round trips and 37 KB costs a hundred
        and fifty. That is not merely slow: on 2026-12-17 a 37 KB xp scan added before the first received call
        left the radio's firmware requesting a software reset (PLLC0 RSCTRL.SWRST) partway into DMR receive,
        twice, where the same test without the scan passed. pmemsave writes the lot to a file from one command
        and the radio never notices. Use xp for a word or two and this for a region."""
        path = os.path.join(self.d, name)
        if os.path.exists(path):
            os.remove(path)
        self.cmd(f'pmemsave 0x{addr:08X} {n} "{name}"')
        for _ in range(50):
            if os.path.exists(path) and os.path.getsize(path) == n:
                break
            time.sleep(0.1)
        d = open(path, "rb").read()
        if len(d) != n:
            raise SystemExit(f"bemu: pmemsave 0x{addr:08X} {n} gave {len(d)} bytes")
        return d

    def u32s(self, addr, n):
        return struct.unpack(f"<{n}I", self.xp(addr, 4 * n))

    def poke(self, addr, data):
        self.cmd(f"qom-set /machine/dsp poke 0x{addr:08X},{bytes(data).hex()}")

    # ---------------------------------------------------------------- radio inputs
    def ptt(self, on):
        self.cmd("qom-set /machine/gpio in0 " + ("0x8800a000" if on else "0x8800a080"))

    def squelch(self, open_, band=0):
        """Open or close a band's squelch. ADC CH6 is band A's noise reading, CH7 band B's (thd74_dsp.c)."""
        self.cmd(f"qom-set /machine/adc ch{6 + band} " + ("0x20" if open_ else "0x80"))

    def volume(self, v):
        """Turn the volume knob. ADC CH3; the ARM copies the reading to shared RAM 0x80000478 byte 0 and caps
        it at 200, then posts type 1 command 0x08 (journey chapter 19)."""
        self.cmd(f"qom-set /machine/adc ch3 0x{v:02X}")

    def audio_in(self, path):
        self.cmd(f"qom-set /machine/dsp audio-in {path}")

    def audio_out(self, path):
        self.cmd(f"qom-set /machine/dsp audio-out {path}")

    def transmit(self, tag, seconds=20, mic=None, tail=8):
        """PTT for `seconds` with the capture in RUN/tag.raw (screenshot tag_tx halfway); returns the capture path."""
        raw = os.path.join(self.d, tag + ".raw")
        self.audio_out(raw)
        if mic:
            self.audio_in(mic)
        self.ptt(True)
        time.sleep(seconds / 2)
        self.shot(f"{tag}_tx")
        time.sleep(seconds / 2)
        self.ptt(False)
        time.sleep(tail)
        return raw

    def call(self, air, seconds=25):
        """Play a call file into the receiver with the squelch open."""
        self.squelch(True)
        self.audio_in(air)
        time.sleep(seconds)

    # ---------------------------------------------------------------- state
    def pub(self):
        b = self.xp(PUB, 32)
        magic, seq = struct.unpack_from("<II", b, 0)
        f = dict(zip(("tx", "lock_mode", "recent_mode", "set_state", "ext_ok", "arm_rt", "arm_present", "rsv0",
                      "key_mode", "key_how", "key_need", "key_frank"), b[8:20]))
        f.update(magic=magic, seq=seq, keyups=struct.unpack_from("<I", b, 20)[0], ok=magic == 0x31445646)
        return f

    def astat(self):
        return dict(zip(ASTAT_NAMES, self.u32s(ASTAT, len(ASTAT_NAMES))))

    def rt(self):
        return self.xp(ARM_RT, 2)

    def band(self, b=0):
        s = self.xp(BANDST + 0x10 * b, 5)
        return {"mem": s[0] | s[1] << 8, "call": s[2], "mode": s[3], "vfo": s[4],
                "class": self.xp(CLASS + 20 * b + 2, 1)[0]}

    def work(self, b=0):
        w = self.xp(WORK + 40 * b, 40)
        t = lambda o: w[o:o + 8].decode("ascii", "replace")
        return {"freq": struct.unpack_from("<I", w, 0)[0], "ur": t(15), "rpt1": t(23), "rpt2": t(31)}

    def set_route(self, b, ur, rpt1, rpt2):
        base = WORK + 40 * b
        for off, s in ((15, ur), (23, rpt1), (31, rpt2)):
            self.poke(base + off, s.encode("ascii").ljust(8)[:8])

    def settings(self):
        return self.xp(SET_V1, 16), self.xp(SET_EXT, 80)

    def header(self):
        h = self.xp(TXHDR, 35)
        t = lambda o: h[o:o + 8].decode("ascii", "replace")
        return {"rpt2": t(3), "rpt1": t(11), "ur": t(19), "my": t(27)}

    def cstr(self, addr, n=40):
        return self.xp(addr, n).split(b"\0")[0].decode("ascii", "replace")

    def stack_margin(self, task):
        """Bytes at the bottom of the task's stack that still hold the fill byte (the task id, R8): never touched."""
        lo, hi = STACKS[task]
        b = self.xp(lo, hi - lo)
        n = 0
        while n < len(b) and b[n] == task:
            n += 1
        return n

    def once(self):
        """struct fv_once (arm/patch/fv_kw.h): msg pointer, txb_frank, picking, badge[2], badge_drawn, badge_tick."""
        b = self.xp(arm_sym("fv_once"), 16)
        msg, txb, pick = struct.unpack_from("<III", b, 0)
        return {"msg": msg, "txb_frank": txb, "picking": pick, "badge": [b[12], b[13]], "badge_drawn": b[14],
                "badge_tick": b[15]}

    def ptt_gate(self):
        """The software-PTT gate's three counters (arm/patch/fv_cat.c), in H4 ticks: arming left, this key-up's
        ceiling left (0 = we are not keying), and the dead-man. Read from memory, so it says what the radio
        believes whatever CAT answers. NOT `ptt` - that is the key itself, at line 219, and naming this one `ptt`
        shadowed it and broke every transmit in b_dsp."""
        b = self.xp(arm_sym("fv_once") + 18, 8)
        arm, key, dead, start = struct.unpack("<HHHH", b)
        return {"arm": arm, "key": key, "dead": dead, "start": start}

    def fv_msg(self):
        """The text the PTT gate / picker has left *pending* for pop-up 3 ("" = stock, or already drawn).

        fv_popup3 clears it when it draws, so this reads "" once the pop-up is on the screen; what was drawn is
        fv_shown()."""
        p = self.once()["msg"]
        return self.cstr(p) if p else ""

    def fv_shown(self):
        """The last text Frank actually put in the status bar: fv_show_msg copies it into fv_pp_text, which is
        rewritten in full before every use and never cleared. Pair it with the popups counter, which says the
        text belongs to this refusal and not to an earlier one."""
        return self.cstr(arm_sym("fv_pp_text", local=True))

    def fv_shown_wait(self, want=None, limit=30):
        """fv_shown(), but waits for the draw.

        kw_popup only posts event 0xC: the handler that copies the text into the status bar runs whenever the
        display task next gets to it, which is a few of the *radio's* milliseconds later and however many wall
        seconds this host is worth. Reading once after a fixed sleep made rows H5, H13a and G1/G3/G5 fail on a
        busy host on 2026-12-11 with an empty string, while every counter said the refusal had happened."""
        t0 = time.time()
        msg = self.fv_shown()
        while time.time() - t0 < limit and (msg == "" if want is None else msg != want):
            time.sleep(0.5)
            msg = self.fv_shown()
        return msg

    def fv_stat(self, n=96):
        return self.u32s(map_addr("fv_stat"), n)

    def dsp_stack_sizes(self):
        """The three DSP stack sizes and fv_stack's painted word count, read from the SOURCE that sets them.

        dsp/hook/fv_entry.asm owns the sizes and dsp/hook/fv_hook.c owns how much of fv_stack gets painted. They
        are parsed rather than copied so that changing one - which is the whole point of measuring this - cannot
        leave a test quietly reporting the old geometry."""
        import re as _re
        a = open(os.path.join(FV, "dsp", "hook", "fv_entry.asm")).read()
        sz = {}
        for k in ("CSTACK", "STACK", "WSTACK"):
            m = _re.search(r"^FV_%s_SIZE\s+\.set\s+(\d+)" % k, a, _re.M)
            if not m:
                raise SystemExit("bemu: FV_%s_SIZE not in dsp/hook/fv_entry.asm" % k)
            sz[k.lower()] = int(m.group(1))
        c = open(os.path.join(FV, "dsp", "hook", "fv_hook.c")).read()
        m = _re.search(r"for \(int i = 0; i < (\d+); i\+\+\) fv_stack\[i\] = FV_PAINT;", c)
        if not m:
            raise SystemExit("bemu: the fv_stack paint loop is not where dsp_stack_sizes expects it")
        sz["stack_painted"] = int(m.group(1)) * 4
        return sz

    def dsp_stack_base(self):
        """fv_stack's base address in the IMAGE UNDER TEST, found from the pattern rather than from the map.

        build/hook/fv_hook.map is overwritten by every DSP build, so it describes the last thing compiled and
        not necessarily the flash being run: on 2026-12-17 the two were 0x3B0 apart and the map's addresses
        pointed 944 bytes below the real stacks. The paint is the ground truth. fv_idle fills fv_stack's lower
        `stack_painted` bytes and then all of fv_wstack below its own frame, which leaves one signature nothing
        else in this region produces - a painted run of exactly `stack_painted` bytes, a gap of exactly
        (FV_STACK_SIZE - stack_painted) where fv_idle's own frame stood, and painted memory after it. Finding
        that run gives fv_stack's base directly, and fv_wstack's is FV_STACK_SIZE above it.

        Call this while the radio is idle and before any call or key-up: once the stacks are in use the lower
        run is no longer bounded in the same way. Radio.dsp_wmark() caches the answer on its first call for
        exactly that reason."""
        sz = self.dsp_stack_sizes()
        want, gap = sz["stack_painted"], sz["stack"] - sz["stack_painted"]
        lo = map_addr("fv_cstack") - 0x2000                  # a window around where the map thinks it all is,
        #   - and note that map_addr defaults to build/hook/fv_hook.map, the PLAIN module. The CW builds link
        #     separately into build/hook-cw/, so for a CW image that default map is the wrong file entirely,
        #     not merely a stale one. Only the window's centre comes from it; the answer comes from the paint.
        n = sz["cstack"] + sz["stack"] + sz["wstack"] + 0x4000   # generously wider than any observed drift
        b = self.mem(lo, n, "fvstack_scan.bin")
        runs, cur = [], None
        for i in range(0, len(b) - 3, 4):
            if b[i:i + 4] == FV_PAINT:
                if cur is None:
                    cur = i
            elif cur is not None:
                runs.append((cur, i)); cur = None
        if cur is not None:
            runs.append((cur, len(b)))
        for j, (a_, b_) in enumerate(runs):
            if b_ - a_ == want and j + 1 < len(runs) and runs[j + 1][0] - b_ == gap:
                return lo + a_
        raise SystemExit(
            "bemu: no fv_stack signature in %08X+%X - looked for a %d-byte painted run followed by a %d-byte "
            "gap and more paint, found runs %s. Either fv_idle never painted, or the stacks have moved further "
            "than the search window." % (lo, n, want, gap,
                                         [(hex(lo + x), y - x) for x, y in runs] or "none"))

    def dsp_wmark(self):
        """How deep each of the DSP's own stacks has ever gone, read back from the pattern fv_idle paints.

        `fv_idle` fills the unused part of both stacks with FV_PAINT ("KFTS", 0x5354464B) once at init
        (dsp/hook/fv_hook.c), so nothing needs poking here - and that matters, because a poke can only be placed
        where the stack is not currently live, which on this chip is precisely the part a deep call is about to
        use. The stacks grow DOWN, so use eats the painted region from its top: the lowest address still holding
        the pattern is the high-water mark, and `used` is measured from the TOP of the stack, not from that mark.

        Returned per stack: base, top, size, mark (lowest address still painted), used (top - mark) and margin
        (mark - base, the bytes never touched). `margin` is the number that says whether the allocation can be
        cut; `used` is the number that says how much it would have to keep. Readings are cumulative - the marks
        are never repainted - so a later call can only ever report the same depth or more.

        Three honest limits, all reported rather than hidden:
          * `fv_stack` is painted for only its lower `stack_painted` bytes of FV_STACK_SIZE; the rest is the
            frame fv_idle was standing in when it painted. A margin equal to the painted extent therefore means
            "never went deeper than the unpainted top", not "never used".
          * `fv_wstack`'s paint likewise stops below fv_idle's own frame, so `used` for it has the same floor.
          * `fv_cstack` is not painted and is not listed. The converter Swi runs on it on every EDMA audio
            buffer, which is continuously, so there is no idle moment in which a poke could paint it safely.
            Measuring it needs a paint loop in the DSP, and the FVDDR budget has no room for one today
            (docs/BUDGET.md)."""
        if getattr(self, "_fvstack", None) is None:
            self._fvstack = self.dsp_stack_base()
        sz = self.dsp_stack_sizes()
        out, base = {}, self._fvstack
        for name, size in (("fv_stack", sz["stack"]), ("fv_wstack", sz["wstack"])):
            b = self.mem(base, size, "fvstack_%s.bin" % name)
            n = 0
            while n + 4 <= len(b) and b[n:n + 4] == FV_PAINT:
                n += 4
            if n == size:
                raise SystemExit(
                    "bemu: %s at %08X reads as %d bytes of untouched paint - fv_idle is STANDING on the top of "
                    "this stack when it paints, so zero use is impossible. The size parsed from source (%d) does "
                    "not match the image under test; rebuild the emulator flash (make build/emu/flash.*.bin) "
                    "after changing FV_*_SIZE." % (name, base, size, size))
            out[name] = {"base": base, "top": base + size, "size": size,
                         "mark": base + n, "used": size - n, "margin": n}
            base += size
        return out


def arm_sym(name, elf=os.path.join(FV, "build", "arm", "patch", "patch.elf"), local=False):
    """Address of an ARM patch symbol (Task 5 on); local=True also looks at file-scope statics.

    BIT 0 IS STRIPPED ONLY FROM FUNCTIONS. A Thumb function's symbol value carries bit 0 set, and clearing it
    is what makes the address usable; a DATA symbol's value is just its address, and an unconditional `& ~1`
    silently moves every odd-addressed variable down one byte. It read one byte into the wrong static on
    2026-12-16 - b_cwline.py asked for a char[12] at 0xC0174EB7 and got the uint8_t at 0xC0174EB6, so every
    string it read came back with a stray \x01 on the front and the pixel comparison that depended on it
    missed by a whole character cell. Nothing had caught it before because the statics other rows read
    happen to be aligned. read_symbols returns (value, type, ...), so the type is right there."""
    sys.path.insert(0, os.path.join(FV, "tools"))
    import armhook
    v = armhook.read_symbols(elf, with_local=local)[name]
    return (v[0] & ~1) if v[1] == "FUNC" else v[0]


def decode(raw):
    """Decode one modulation capture with tests/emu/analyze.py (D-STAR header, Frank modes); returns its text.

    stderr is appended when the analyser fails. It used to be discarded, so an analyser that died mid-run
    returned a short, clean-looking string and the caller reported "no frames decoded" - which is what a
    silent capture also looks like. A tool that crashed and a radio that said nothing must not read alike.
    """
    r = subprocess.run([sys.executable, os.path.join(FV, "tests", "emu", "analyze.py"), raw],
                       capture_output=True, text=True, errors="replace")
    if r.returncode != 0:
        return r.stdout + f"\nANALYZE FAILED (exit {r.returncode}):\n" + (r.stderr or "")[-2000:]
    return r.stdout


def shot_rgb(png, x, y, scale=2):
    """The RGB of LCD pixel (x, y) in a screenshot (480x360 = 2x the 240x180 LCD)."""
    from PIL import Image
    return Image.open(png).convert("RGB").getpixel((x * scale, y * scale))


def rgb565(c):
    return ((c >> 11) * 255 // 31, ((c >> 5) & 63) * 255 // 63, (c & 31) * 255 // 31)


def near(rgb, c, tol=12):
    return all(abs(a - b) <= tol for a, b in zip(rgb, rgb565(c)))
