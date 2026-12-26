#!/usr/bin/env python3
"""b_cat.py - the `FK` CAT command and the software-PTT gate, on an emulated radio (docs/TELEMETRY.md).

    python3 tests/emu/b_cat.py [--tag T] [--slow]

Two things to prove, and the second matters more than the first:

 1. The readout is real. Every number `FK` sends back over the wire is compared against the same word read
    straight out of QEMU's memory, so a parser that agrees with itself cannot pass. This is the instrument the
    receive fault is now blocked on, and an instrument that lies is worse than none.

 2. The gate holds. Software PTT is Kenwood's (`TX` is row 15 of this table), but the ceiling and the dead-man
    are ours and they must live in the radio. So: an unarmed `FK T` is refused; arming expires; a key-up ends at
    the ceiling with the host saying nothing; and a key-up ends on the dead-man when the host goes quiet - each
    one measured by watching the radio go back to receive on its own, with this test deliberately not talking.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import socket
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bemu import Radio, FV, map_addr, arm_sym  # noqa: E402

CAT_PORT = 5578                        # not 1234 (the IC-705 owns it) and not 1275 (bemu's gdb)
FV_STAT_MAGIC = 0x33484B46             # "FKH3"
FV_STAT_WORDS = 96
PTT_HZ, PTT_CEIL, PTT_DEAD, PTT_ARM = 200, 10, 2, 60
PTT_START = 2                  # arm/patch/fv_cat.c FV_PTT_START: seconds to confirm a key-up started

fails = []


def check(c, what):
    print(("PASS " if c else "FAIL ") + what, flush=True)
    if not c:
        fails.append(what)


class Cat:
    def __init__(self, port, deadline=90):
        t = time.time() + deadline
        while True:
            try:
                self.s = socket.create_connection(("127.0.0.1", port), timeout=2)
                break
            except OSError:
                if time.time() > t:
                    raise SystemExit(f"b_cat: nothing listening on 127.0.0.1:{port}")
                time.sleep(0.3)
        self.s.settimeout(0.2)

    def drain(self, quiet=0.25):
        """Read until the radio has been silent for `quiet`. Without this one command's second line answers the
        next command, and every row after that reads the wrong reply - which is exactly how the first run of this
        suite 'failed' the whole gate while the gate was working."""
        self.s.settimeout(quiet)
        got = b""
        while True:
            try:
                d = self.s.recv(4096)
            except socket.timeout:
                break
            if not d:
                break
            got += d
        self.s.settimeout(0.2)
        return got

    def ask(self, cmd, want=None, secs=3.0):
        """Send cmd, return the reply line that starts with want (default: the command's own name). The stock TX /
        RX handlers answer for themselves, so FK T brings back two lines; the leftovers are drained, not left to
        be read as the next command's answer."""
        want = want or cmd.split()[0]
        self.drain()
        self.s.sendall(cmd.encode() + b"\r")
        t = time.time()
        buf = b""
        out = None
        while time.time() - t < secs:
            try:
                d = self.s.recv(256)
            except socket.timeout:
                if out is not None:
                    break
                continue
            if not d:
                break
            buf += d
            for line in buf.split(b"\r")[:-1]:
                r = line.decode("latin1").strip()
                if out is None and (r == "?" or r.startswith(want)):
                    out = r
            if out is not None and buf.endswith(b"\r"):
                break
        self.drain(0.15)
        return out if out is not None else buf.decode("latin1").strip()

    def close(self):
        self.s.close()


def stat_words(r, first, n):
    return r.u32s(map_addr("fv_stat") + 4 * first, n)


def readout_rows(r, c):
    """1. what FK says against what the memory holds."""
    hello = c.ask("FK")
    check(hello.startswith("FK "), f"FK answers: {hello!r}")
    body = hello[3:].strip()
    check(len(body) >= 11, f"FK reply is magic(8) + words(2) + present(1): {body!r}")
    if len(body) >= 11:
        magic, words, present = int(body[0:8], 16), int(body[8:10], 16), body[10]
        check(magic == FV_STAT_MAGIC, f"FK magic 0x{magic:08X} = 'FKH3'")
        check(words == FV_STAT_WORDS, f"FK word count {words} = {FV_STAT_WORDS}")
        check(present == "1", f"FK says the module is present: {present}")
        check(magic == stat_words(r, 0, 1)[0], "FK magic equals the word in memory")

    # every window of fv_stat, against memory. A readout that agrees only with itself proves nothing.
    mem = stat_words(r, 0, FV_STAT_WORDS)
    bad = []
    for first in range(0, FV_STAT_WORDS, 8):
        rep = c.ask("FK S%02X" % first)
        if not rep.startswith("FK S"):
            bad.append((first, rep))
            continue
        hexs = rep[4:].strip()[2:]
        got = [int(hexs[i:i + 8], 16) for i in range(0, len(hexs) - 7, 8)]
        for k, v in enumerate(got):
            w = first + k
            if w < FV_STAT_WORDS and v != mem[w]:
                # counters move between the two reads; only the ones that cannot are compared strictly
                if w in (0, 90, 91, 92) or v == 0:
                    bad.append((w, f"FK {v:#010x} != memory {mem[w]:#010x}"))
    check(not bad, f"every fv_stat window matches memory: {bad[:4]}")

    dbg_addr, dbg_cap = mem[91], mem[92]
    check(0xC2025AA0 <= dbg_addr < 0xC209FD80, f"dbg_addr 0x{dbg_addr:08X} inside the module's DDR")
    check(0 < dbg_cap <= 0x4000, f"dbg_cap {dbg_cap}")
    d = c.ask("FK D00")
    check(d.startswith("FK D00") and len(d) >= 6 + 64, f"FK D00 brings 16 samples: {d[:28]!r}...")
    if dbg_addr:
        want = r.u32s(dbg_addr, 8)                               # 8 words = 16 int16 samples
        got = d[6:].strip()
        pairs = [int(got[i:i + 4], 16) for i in range(0, 64, 4)]
        mem16 = []
        for w in want:
            mem16 += [w & 0xFFFF, (w >> 16) & 0xFFFF]
        check(pairs == mem16, f"FK D00 equals fv_dbg in memory: {pairs[:4]} vs {mem16[:4]}")

    check(c.ask("FK X") == "?", "an unknown FK op answers ?")   # FK Q is the contact log since m56
    check(c.ask("FK SZZ") == "?", "a bad hex index answers ?")


def to_dv(r, what, tries=6):
    """Band A to plain DV. MODE toggles FM and DV, and is also the way out of DR (b_badge.py has the measurement)."""
    for i in range(tries + 1):
        b = r.band(0)
        if b["class"] == 3 and b["mode"] == 0:
            return True
        if i == tries:
            break
        r.keys("MODE")
        time.sleep(4)
    check(False, f"{what}: band A is not plain DV: {r.band(0)}")
    return False


def gate_in_dv(r, c):
    """4. the same gate, keyed in DV.

    Everything above keys the radio in FM, which is how this suite was written and how it passed - and FM is not
    how the radio is used. A DV key-up is a different machine: the DV header, the DSP handshake, and Frank's own
    PTT-release hold, which defers the DSP's release while 0x22 is held so the ARM keeps the carrier up long
    enough for the terminator. The ARM-side timer release has to land in the middle of all that.

    On the owner's radio on 2026-12-14 a DV key-up through this gate hung the firmware twice - alive, enumerated,
    answering nothing - while every FM row here passed. So this row exists to find out whether QEMU reproduces it
    at all; if it does not, that is a statement about the emulator, not a pass for the gate."""
    to_dv(r, "gate in DV")
    check(c.ask("FK A").startswith("FK A"), "DV: FK A arms")
    check(c.ask("FK T", want="FK T").startswith("FK T"), "DV: keyed")
    t0 = time.time()
    while keyed(r)["key"] and time.time() - t0 < 30:
        time.sleep(0.5)
    g = keyed(r)
    check(g["key"] == 0, f"DV: the dead-man unkeyed after {time.time() - t0:.1f} s: {g}")
    check(c.ask("ID").startswith("ID"), "DV: the radio still answers CAT after the release")
    check(c.ask("FK").startswith("FK "), "DV: FK still answers after the release")


def keyed(r):
    """What the radio itself believes about the gate, read straight out of fv_once - not from a CAT reply (the
    thing under test) and not from fv_stat.tx_cmds, which only counts type-2 commands and so stays 0 when the
    radio keys up in FM."""
    return r.ptt_gate()


# There is deliberately NO guard here for the null-context bug of 2026-12-14, and that is a finding rather than
# an omission. Two were tried and both were worthless:
#
#   * compare the bytes at address 0 - impossible, `xp 0` answers `Cannot access memory`. That is PHYSICAL
#     address 0; the guest's store goes to VIRTUAL 0, which the MMU maps somewhere real. Different question.
#   * count QEMU's guest-error complaints with -d guest_errors - the flag reaches QEMU, and with the bug put
#     back deliberately the suite still passed all 42 rows and QEMU logged nothing at all. The store simply
#     succeeds in here.
#
# So this suite cannot see that class of fault, and a row that passes a known-bad build is worse than no row:
# it is false assurance. What IS kept below is the pair of "does the radio still answer" checks, which would
# catch a hang if QEMU ever produced one, and gate_in_dv, because keying in DV was never covered at all.


def start_watchdog_rows(r, c):
    """5. the start watchdog: a key-up the stock transmit path never ran.

    Frank rides the stock D-STAR transmitter, so a blank Menu 610 `My Callsign` - which a Full Reset leaves behind
    while the Frank settings block survives it - makes that transmitter refuse to key at all. The gate has already
    accepted `FK T` by then and counts its ceiling down against a transmission that does not exist.

    The blank-610 case itself is NOT what is tested here: this emulator has its own settings and reproducing the
    owner's radio would be a second experiment. What is tested is the mechanism that covers it, by injecting the
    fault directly - after a real key-up, fv_once.ptt_gate0 is overwritten with a value gate_calls can never
    match, which is exactly the state the gate is in when tx_check never runs."""
    check(keyed(r)["key"] == 0, f"watchdog: nothing keyed to start with: {keyed(r)}")
    w = c.ask("FK W", want="FK W")
    check(w.startswith("FK W"), f"FK W answers ({w!r})")
    check(int(w[4:8], 16) == 0 and keyed(r)["start"] == 0, f"idle: the watchdog is not running ({w!r})")

    # (a) a key-up that DOES start must settle the watchdog and keep transmitting.
    check(c.ask("FK A").startswith("FK A"), "watchdog: FK A arms")
    check(c.ask("FK T", want="FK T").startswith("FK T"), "watchdog: keyed")
    t0 = time.time()
    while keyed(r)["start"] and time.time() - t0 < 5:
        c.ask("FK K", want="FK K")
        time.sleep(0.2)
    g = keyed(r)
    check(g["start"] == 0, f"a real key-up settled the watchdog after {time.time() - t0:.1f} s: {g}")
    check(g["key"] > 0, f"and it is still transmitting - the watchdog did not release it: {g}")
    check(int(c.ask("FK W", want="FK W")[8:10], 16) == 0, "no key-up has been counted as never started")
    c.ask("FK Z")
    time.sleep(0.5)
    check(keyed(r)["key"] == 0, "watchdog: FK Z released")

    # (b) the injected fault: gate_calls can never reach ptt_gate0, so the key-up looks like one that never ran.
    n0 = int(c.ask("FK W", want="FK W")[8:10], 16)
    check(c.ask("FK A").startswith("FK A"), "watchdog: FK A arms again")
    check(c.ask("FK T", want="FK T").startswith("FK T"), "watchdog: keyed again")
    # The tick settles the watchdog when gate_calls has MOVED away from ptt_gate0, so the fault is injected by
    # setting ptt_gate0 to what gate_calls reads right now: nothing will key again, so it can never move, which is
    # the state the gate is left in when the stock transmit path refuses the key-up. (A value gate_calls can never
    # match - 0xDEADBEEF was the first try - does the exact opposite: it reads as "already started".)
    r.poke(arm_sym("fv_once") + 28, struct.pack("<I", r.astat()["gate_calls"]))     # fv_once.ptt_gate0
    r.poke(arm_sym("fv_once") + 24, struct.pack("<H", PTT_START * PTT_HZ))          # fv_once.ptt_start
    t0 = time.time()
    while keyed(r)["key"] and time.time() - t0 < 8:
        c.ask("FK K", want="FK K")                      # a host that is very much still there: the dead-man
        time.sleep(0.2)                                 # must NOT be what releases this one
    dt = time.time() - t0
    g = keyed(r)
    check(g["key"] == 0, f"the watchdog released a key-up that never started, after {dt:.1f} s: {g}")
    check(dt < PTT_CEIL - 2, f"and released it well before the {PTT_CEIL} s ceiling ({dt:.1f} s)")
    check(g["arm"] == 0, f"and dropped the arming with it, so the next FK T must be deliberate: {g}")
    check(int(c.ask("FK W", want="FK W")[8:10], 16) == n0 + 1, "and counted it where FK W can read it")
    check(c.ask("FK T") == "?", "after a watchdog release, FK T is refused until FK A")
    check(c.ask("ID").startswith("ID"), "the radio still answers CAT after a watchdog release")


def gate_rows(r, c, slow):
    """2. the ceiling and the dead-man, measured by not talking to the radio."""
    check(keyed(r)["key"] == 0, f"nothing keyed to start with: {keyed(r)}")
    check(c.ask("FK T") == "?", "unarmed: FK T is refused")
    check(keyed(r)["key"] == 0, "a refused FK T did not key anything")
    check(c.ask("FK A").startswith("FK A"), "FK A arms")
    g = keyed(r)
    check(0 < g["arm"] <= PTT_ARM * PTT_HZ, f"arming is counting down in the radio: {g}")

    rep = c.ask("FK T", want="FK T")
    check(rep.startswith("FK T"), f"armed: FK T accepted ({rep!r})")
    g = keyed(r)
    check(0 < g["key"] <= PTT_CEIL * PTT_HZ, f"the radio keyed, ceiling running: {g}")
    check(0 < g["dead"] <= PTT_DEAD * PTT_HZ, f"the dead-man is running too: {g}")

    k = c.ask("FK K")
    check(k.startswith("FK K"), f"FK K answers with the ceiling left: {k!r}")
    left = int(k[4:].strip(), 16) if k.startswith("FK K") and len(k) > 4 else -1
    check(0 < left <= PTT_CEIL * PTT_HZ, f"ceiling counting down: {left} ticks of {PTT_CEIL * PTT_HZ}")

    # ---- the dead-man: say nothing and the radio must drop the carrier by itself. Measured on the tick the
    #      radio counts, because that is the clock the limit actually runs on; QEMU is not real time.
    t0 = time.time()
    while keyed(r)["key"] and time.time() - t0 < 30:
        time.sleep(0.5)
    g = keyed(r)
    check(g["key"] == 0, f"dead-man unkeyed with the host silent after {time.time() - t0:.1f} s: {g}")
    check(g["arm"] == 0, f"a run-off disarms as well: {g}")
    check(c.ask("FK T") == "?", "and so FK T is refused again")

    # ---- the ceiling: keep the dead-man fed and the key-up must still end at FV_PTT_CEIL
    if slow:
        check(c.ask("FK A").startswith("FK A"), "re-arm for the ceiling row")
        check(c.ask("FK T", want="FK T").startswith("FK T"), "keyed for the ceiling row")
        t0, ticks0 = time.time(), keyed(r)["key"]
        while time.time() - t0 < 60:
            time.sleep(0.5)
            c.ask("FK K")                                        # fed every half second: the dead-man never fires
            if keyed(r)["key"] == 0:
                break
        held = time.time() - t0
        check(keyed(r)["key"] == 0, "the ceiling unkeyed a key-up the host kept feeding")
        # The ceiling is FV_PTT_CEIL * 200 ticks of fv_badge_h4. How long that is in SECONDS depends on H4's
        # rate, which this measures rather than assumes - QEMU does not run in real time, so the wall clock here
        # says nothing about the radio. The number that matters is that it ended, and ended on its own.
        print("INFO  ceiling %d ticks ran out after %.1f s of emulated run (H4 ~%.1f ms/tick here)"
              % (ticks0, held, 1000.0 * held / max(ticks0, 1)), flush=True)
        check(c.ask("FK T") == "?", "the ceiling run-off disarmed too")

    check(c.ask("FK Z").startswith("FK Z"), "FK Z disarms")
    check(c.ask("FK T") == "?", "after FK Z: FK T refused")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="")
    ap.add_argument("--slow", action="store_true", help="also measure the 10 s ceiling (adds ~15 s)")
    a = ap.parse_args()
    tag = ("_" + a.tag) if a.tag else ""
    r = Radio(os.path.join(FV, "build", "emu", "bcat" + tag),
              os.path.join(FV, "build", "emu", "flash.bcat.bin"), cat=CAT_PORT)
    r.start()
    try:
        r.power_on()
        r.shot(f"ch42_cat_boot{tag}")
        c = Cat(CAT_PORT)
        try:
            check(c.ask("ID").startswith("ID"), f"the stock CAT port answers at all: {c.ask('ID')!r}")
            readout_rows(r, c)
            gate_rows(r, c, a.slow)
            gate_in_dv(r, c)
            start_watchdog_rows(r, c)
        finally:
            c.close()
        r.shot(f"ch42_cat_after{tag}")
        log = open(os.path.join(r.d, "qemu.log"), errors="replace").read()
        check(log.count("firmware requested a software reset") == 0, "no firmware software resets")
    finally:
        r.stop()
    print("b_cat: " + ("ALL PASS" if not fails else f"{len(fails)} FAILED"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
