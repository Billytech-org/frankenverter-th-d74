#!/usr/bin/env python3
"""b_dualrx.py - Tier 0: what does the one-band DV rule protect?

`docs/DUALRX.md` settles that Frank cannot receive two modes at once (a second `struct dv_rx` is 41,584 bytes
against a 1,272-byte hole) and leaves one question open: **stock D-STAR on both bands**, which is ARM-only and
costs no DSP bytes. Kenwood's own manual states the rule - *"The DV and DR mode cannot be selected for both
band A and B at the same time"* - and says nothing about why. Before a line of code is written to lift it, this
session asks the emulator three things, on the STOCK image, with no Frank module anywhere near it:

  1. What does the radio actually do when band B is asked for DV while band A has it? Refuse, or move it?
  2. Does the DSP see it - what crosses the mailbox when DV changes bands, and does any of it carry a band?
  3. With a real D-STAR call playing into band A, does anything about that traffic look per-band?

It answers by photograph and by log line, and it writes down what it could not see. It is a probe, not a test:
it has no pass criteria beyond "the radio did something and we recorded it".

    python3 tests/emu/b_dualrx.py [--suffix S] [--seconds 20]

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bemu import Radio, FV, TH  # noqa: E402

AP = argparse.ArgumentParser()
AP.add_argument("--suffix", default="")
AP.add_argument("--seconds", type=float, default=20.0)
AP.add_argument("--flash", default=os.path.join(TH, "emu", "build", "flash.k.call.bin"))
AP.add_argument("--call", default=os.path.join(TH, "emu", "build", "dv_voice.pcm"))
A = AP.parse_args()
SUF = ("__" + A.suffix) if A.suffix else ""
RUN = os.path.join(FV, "build", "emu", "dualrx" + (A.suffix or ""))


def mail(log, since=0):
    """Every ARM->DSP mailbox line in the qemu log from byte `since`, with the new offset."""
    with open(log, "rb") as fh:
        fh.seek(since)
        text = fh.read().decode("utf-8", "replace")
        return [l for l in text.splitlines() if "ARM->DSP" in l or "DSP->ARM" in l], fh.tell()


def main():
    os.makedirs(RUN, exist_ok=True)
    r = Radio(RUN, A.flash, sim=True, card=False, debug="dsp,time,speaker")
    r.start()
    log = os.path.join(RUN, "qemu.log")
    try:
        r.power_on()
        r.volume(0xC0)
        time.sleep(2)
        # The IC730 tap goes in FIRST, before any mode is chosen. Run 2 of this probe set it just before the
        # call instead, and band A dropped out of DV the moment it was set - the log shows the type 4 0x00/0x01
        # channel change that did it - so the call was played into a band in FM for the second time running.
        r.cmd("qom-set /machine/ic730 tap 0x33")
        time.sleep(2)
        r.settle()
        r.shot("ch44_dualrx_boot" + SUF)

        # 1. Band A to DV/DR. The stock cycle is two wide: FM/NFM -> DR (DV) -> back.
        _, off = mail(log)
        r.keys("MODE")
        time.sleep(2)
        r.settle()
        r.shot("ch44_dualrx_A_dv" + SUF)
        lines, off = mail(log, off)
        print("  band A one MODE press: %d mailbox lines" % len(lines))
        for l in lines[:12]:
            print("    " + l.strip()[:150])

        # 2. Now ask band B for DV, with band A holding it.
        r.keys("AB")
        time.sleep(1.5)
        r.settle()
        r.shot("ch44_dualrx_B_before" + SUF)
        _, off = mail(log, off)
        for i in range(2):                       # band B: FM -> DV is one press
            r.keys("MODE")
            time.sleep(2)
            r.settle()
            r.shot("ch44_dualrx_B_press%d" % (i + 1) + SUF)
            lines, off = mail(log, off)
            print("  band B MODE press %d: %d mailbox lines" % (i + 1, len(lines)))
            for l in lines[:12]:
                print("    " + l.strip()[:150])

        # 3. Back to band A: did it keep DV, or was it taken away?
        r.keys("AB")
        time.sleep(1.5)
        r.settle()
        r.shot("ch44_dualrx_A_after" + SUF)

        # 4. A real D-STAR call into band A's detector, so the vocoder path is busy while we look. The setup is
        # milestone 26's (emu/m26.sh): the IC730 tap and band A's squelch, without which the call is played
        # into a receiver that is not listening - which is exactly what the first run of this probe did, and
        # why its "the vocoder ring did not change" meant nothing at all.
        if os.path.exists(A.call):
            r.squelch(True, band=0)
            time.sleep(1)
            r.audio_in(A.call)
            time.sleep(4.0)                       # the call is about 8 s of guest audio; look while it runs
            lines, off = mail(log, off)
            print("  during the call: %d mailbox lines" % len(lines))
            seen = {}
            for l in lines:
                m = re.search(r"type (\d+) cmd (0x[0-9a-fA-F]+)", l)
                if m:
                    seen[m.group(0)] = seen.get(m.group(0), 0) + 1
            for k in sorted(seen, key=lambda k: -seen[k])[:12]:
                print("    %-24s x%d" % (k, seen[k]))
            # The one singular resource DUALRX.md names: the vocoder output voice ring. If its contents move
            # while band A decodes, it is in use; whether a second band could have its own is a question this
            # cannot answer, but a ring that is plainly singular and plainly busy is worth recording.
            a = r.xp(0x80007228, 64)
            time.sleep(1.0)
            b = r.xp(0x80007228, 64)
            r.shot("ch44_dualrx_call_mid" + SUF)
            print("  vocoder ring 0x80007228 first 64 bytes %s during the call"
                  % ("CHANGED" if a != b else "did not change"))
            print("    %s" % a.hex())
            print("    %s" % b.hex())
            time.sleep(A.seconds)
            r.settle()
            r.shot("ch44_dualrx_call" + SUF)
            lines, off = mail(log, off)
            print("  rest of the call: %d mailbox lines" % len(lines))
            print("  NOTE: check ch44_dualrx_call_mid - band A must still read DV. If it reads FM the call was\n"
                  "        played into a receiver in the wrong mode and the ring result means nothing.")
            seen = {}
            for l in lines:
                m = re.search(r"(ARM->DSP|DSP->ARM) type (\d+) cmd (0x[0-9a-fA-F]+)", l)
                if m:
                    seen[m.group(0)] = seen.get(m.group(0), 0) + 1
            for k in sorted(seen, key=lambda k: -seen[k])[:14]:
                print("    %-34s x%d" % (k, seen[k]))
        else:
            print("  no call file at %s - step 4 skipped" % A.call)
    finally:
        r.stop()
    print("b_dualrx: shots in %s" % os.path.join(TH, "docs", "journey", "img"))


if __name__ == "__main__":
    main()
