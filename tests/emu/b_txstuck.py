#!/usr/bin/env python3
"""b_txstuck.py - does the transmit state machine come back to idle after a CAT key-up?

    python3 tests/emu/b_txstuck.py [--mode ysf] [--suffix S] [--flash IMG]

Written for the fault found on the owner's radio on 2026-12-16: the first CAT key-up of a session
transmitted YSF correctly and the hotspot logged its RF header, and from then on the radio decoded 0 frames
in every mode. `fv_stat.tx_state` read 3 (FV_TX_VOICE) and never cleared - not on `FK R`, not on `FK Z`, not
on a fresh arm/key/release cycle, not 40 minutes later.

It matters because of one line, dsp/hook/fv_hook.c:535:

    if (set_rx && E.tx_state == FV_TX_IDLE) fv_rx_f32(&E, buf, 32768.f, 0, 24);

The five receivers are fed only while the transmitter is idle, so a transmit state machine stuck anywhere
but IDLE makes the radio deaf in every mode at once, and no receive counter says why.

What this separates: the emulator's GPIO PTT in YSF released cleanly in tests/emu/b_audio.py, and
tests/emu/b_cat.py arms, keys and releases over CAT repeatedly without sticking - but neither does a CAT
release in the middle of a real Frank VOICE transmission, which is what the radio was doing. If tx_state
comes back to 0 here, the hang needs something this harness does not have and the search moves to the
radio; if it stays at 3, the bug is reachable from the bench and fixable without the radio at all.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import socket
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from bemu import Radio, TH, FV, CLASS, SET_EXT, SET_V1  # noqa: E402
import fkcat  # noqa: E402
import frankcfg  # noqa: E402
from b_cat import Cat  # noqa: E402

WORD = {n: i for n, i, _, _ in fkcat.LAYOUT}
PRESSES = {"auto": 1, "dmr": 2, "p25": 3, "nxdn": 4, "ysf": 5, "m17": 6}
CAT_PORT = 5581                      # not 1234 (the IC-705), not 1275 (gdb), not 5578/5579 (b_cat, b_setcat)
STATES = {0: "IDLE", 1: "PREROLL", 2: "HEADER", 3: "VOICE", 4: "TERM", 5: "TAIL"}

AP = argparse.ArgumentParser()
# P25, not YSF, and the default matters. In YSF this test passed while the fault was live, because YSF's
# transmission self-terminates before the release arrives and there is nothing left to get stuck. P25 keeps
# the longest tail of any mode and is the one that reproduces it. See docs/LESSONS.md.
AP.add_argument("--mode", default="p25", choices=list(PRESSES))
AP.add_argument("--flash", default=os.path.join(FV, "build", "emu", "flash.bcat.bin"))
AP.add_argument("--mic", default=os.path.join(FV, "build", "air", "mic_long.wav"))
# 4 s, not 12. The radio's own hard ceiling on one key-up is FV_PTT_CEIL = 10 seconds (arm/patch/fv_cat.c)
# and FK K pushes out the dead-man but deliberately NOT the ceiling. The emulator's 5 ms badge tick runs
# faster than real time, so 10 radio-seconds arrived 5.7 s into a 12 s key-down: the ceiling released the
# transmitter by itself and the FK R at the end of this test was sent to an already-idle radio. The
# scenario was still exercised - a ceiling release goes through exactly the same path - but a test should
# not depend on a watchdog firing to do the thing it is testing.
AP.add_argument("--keyed", type=float, default=3.0, help="wall seconds to hold the key")
AP.add_argument("--after", type=float, default=40.0, help="wall seconds to watch after the release")
AP.add_argument("--suffix", default="")
A = AP.parse_args()
RUN = os.path.join(TH, "emu", "run", "txstuck" + (A.suffix or ""))
fails = []


def check(c, what):
    print(("PASS " if c else "FAIL ") + what, flush=True)
    if not c:
        fails.append(what)


def main():
    for f in (A.flash, A.mic):
        if not os.path.exists(f):
            sys.exit("no %s" % f)
    r = Radio(RUN, A.flash, sim=True, card=False, debug="dsp,time,speaker", cat=CAT_PORT)
    r.start()
    try:
        r.power_on()
        r.poke(SET_V1, bytes(frankcfg.build(True, True, 2, 0, 3112345)))
        e = frankcfg.parse_ext(frankcfg.ext_defaults())
        e.update(dmr_tg=(91, True), p25_id=3112345, p25_tg=10200, nxdn_id=32153, nxdn_tg=65000)
        r.poke(SET_EXT, frankcfg.build_ext(e))
        time.sleep(3)
        for _ in range(8):
            if r.xp(CLASS + 2, 1)[0] in (0, 1):
                break
            r.keys("MODE", gap=0.6)
        for _ in range(PRESSES[A.mode]):
            r.keys("MODE", gap=0.8)
        r.settle()

        def st():
            return r.fv_stat()[WORD["tx_state"]]

        c = Cat(CAT_PORT)
        check(st() == 0, "before: tx_state %s" % STATES.get(st(), st()))
        cap = os.path.join(RUN, "keyed.raw")
        r.audio_out(cap)
        r.audio_in(A.mic)                       # speech on the microphone, so this is a real voice transmission
        check(c.ask("FK A").startswith("FK A"), "FK A arms")
        check(c.ask("FK T", want="FK T").startswith("FK T"), "FK T keys")
        t0 = time.time()
        seen, starve = set(), 0
        while time.time() - t0 < A.keyed:
            # 0.5 s, not 1.0: each pass also costs a CAT round trip and an fv_stat read, so a 1 s sleep made
            # the loop overrun its own window by nearly two seconds - and the window has to end inside the
            # radio's 10 s key-up ceiling (see --keyed), which in this emulator arrives at about 5.7 s wall.
            time.sleep(0.5)
            c.ask("FK K", want="FK K")          # the dead-man, exactly as postflash.py does it
            w = r.fv_stat()
            s = w[WORD["tx_state"]]
            # mod_starve counts 24 kHz symbol periods the modulator had to invent because the ring was empty,
            # so the second column says WHEN the holes land, not just how many there were in the end.
            if s not in seen or w[WORD["mod_starve"]] != starve:
                print("    keyed  +%4.1f s  tx_state %d (%-7s)  mod_starve %d (+%d)"
                      % (time.time() - t0, s, STATES.get(s, "?"), w[WORD["mod_starve"]],
                         w[WORD["mod_starve"]] - starve), flush=True)
                starve = w[WORD["mod_starve"]]
                seen.add(s)
        check(3 in seen or 2 in seen, "the transmission reached HEADER/VOICE (states seen: %s)"
              % sorted(STATES.get(x, x) for x in seen))
        # The precondition, and it is the whole test. Run in YSF this script passed because YSF's transmission
        # had already ended on its own at +5.6 s while still keyed, so the release was sent to an already-idle
        # transmitter and "it came back to idle" meant nothing. A release can only be tested against a live
        # transmission. See docs/LESSONS.md, "A test that passes because the thing under test never happened".
        pre = st()
        check(pre != 0, "the transmission was still live when the release was sent (tx_state %d = %s) - a "
                        "release sent to an idle transmitter tests nothing"
              % (pre, STATES.get(pre, "?")))
        print("    FK R ->", c.ask("FK R"), flush=True)
        t1, last = time.time(), None
        while time.time() - t1 < A.after:
            s = st()
            if s != last:
                print("    after  +%4.1f s  tx_state %d (%s)" % (time.time() - t1, s, STATES.get(s, "?")), flush=True)
                last = s
            if s == 0:
                break
            time.sleep(1.0)
        final = st()
        # Which of the ARM's messages the DSP actually saw. tx_last is the last transmit message it handled
        # (0x2200 = PTT released, 0x0101 = back to receive), held22 counts releases Frank held back and rel22
        # the ones it let go. If tx_last is still 0x2200 with held22 1 and rel22 0, the release reached the DSP
        # and is being held; if tx_cmds did not move at all, the release never reached the DSP and nothing
        # downstream of it can be at fault.
        w = r.fv_stat()
        fields = ("tx_cmds", "tx_last", "held22", "rel22", "held_blk", "gate_frank", "gate_revert",
                  "tx_mode", "tx_voices", "mod_starve", "conv_ours", "work_calls")
        print("    after the release: " + "  ".join(
            "%s %s" % (f, hex(w[WORD[f]]) if f == "tx_last" else w[WORD[f]]) for f in fields), flush=True)
        check(final == 0, "the transmitter came back to idle after the release (tx_state %d = %s)"
              % (final, STATES.get(final, "?")))
        # and the proof that it matters: with tx_state non-zero the receivers are not fed at all
        before = r.fv_stat()[WORD["vframes"]]
        r.squelch(True)
        r.audio_in(os.path.join(FV, "build", "air", "%s_long.pcm" % A.mode))
        time.sleep(45)
        after = r.fv_stat()[WORD["vframes"]]
        print("    a call played after the release decoded %d frames" % (after - before), flush=True)
        check(after > before, "the radio can still hear after transmitting (%d frames)" % (after - before))
    finally:
        r.stop()
    print("\n%d failed" % len(fails))
    for f in fails:
        print("  FAIL " + f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
