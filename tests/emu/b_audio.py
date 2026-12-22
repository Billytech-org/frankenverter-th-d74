#!/usr/bin/env python3
"""b_audio.py - audio in and audio out, recorded and checked for breaks, in every Frank mode.

    python3 tests/emu/b_audio.py [--modes dmr p25 nxdn ysf m17] [--flash IMG] [--suffix S] [--seconds N]

What this answers, which no counter can: when a call is received, does SOUND come out of the speaker for
the whole call, and when the radio transmits, is the MODULATION continuous for the whole key-up. The
emulator is the only place both directions can be recorded in full - the radio's own capture (`FK D`,
fv_dbg) holds 0.5 s, and the speaker side is only reachable in the separate CW-tap build.

Per mode, in one boot:
  * band A is stepped into the mode with the [MODE] key, exactly as a user would (fv_picker.c), and the
    screen is photographed so the manual shows the mode it was tested in;
  * RX: the mode's own modulation, made by build/fv_host tx from a speech file, is played into band A's
    detector with the squelch open, and all four McASP words are recorded. Channel 0 is the speaker;
  * TX: PTT with the same speech on the microphone, recording channel 1, the modulation;
  * both captures are then measured for breaks, and the transmit modulation is decoded back by an
    independent program (build/fv_host rx) to prove it is the mode it claims to be.

A "break" is a stretch of silence INSIDE otherwise active audio - what a listener hears as a dropout.
Leading and trailing silence is not a break: a call starts and ends. The threshold is relative to the
capture's own active level, because absolute levels differ per mode and per build.

Captures are s32le, 4 channels, 48 kHz (qemu-machine/src/thd74_dsp.c): channel 0 speaker, channel 1
transmit modulation, and audio-in slot 0 is band A's detector.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import subprocess
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bemu import Radio, TH, FV, CLASS, WORK, SET_EXT, SET_V1  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
import fkcat  # noqa: E402
import frankcfg  # noqa: E402

# fv_stat's word index by name, from the one list that owns it (tools/fkcat.py LAYOUT). astat() is the ARM
# side's own counters and holds none of these - reading vframes out of it returns a different counter's value
# and the test passes on a number that means nothing.
WORD = {n: i for n, i, _, _ in fkcat.LAYOUT}

# The [MODE] presses from FM to each Frank mode on band A: FM -> DV(Auto) -> DMR -> P25 -> NXDN -> YSF -> M17
# (tests/emu/b_mode.py row M1, which is the gate that owns this cycle).
PRESSES = {"auto": 1, "dmr": 2, "p25": 3, "nxdn": 4, "ysf": 5, "m17": 6}
RATE = 48000
MARK = "FRANK  G"

AP = argparse.ArgumentParser()
AP.add_argument("--modes", nargs="*", default=["dmr", "p25", "nxdn", "ysf", "m17"])
AP.add_argument("--flash", default=os.path.join(FV, "build", "emu", "flash.cwrx.bin"))
AP.add_argument("--air", default=os.path.join(FV, "build", "air"))
AP.add_argument("--seconds", type=float, default=240.0,
                help="wall-clock ceiling for one received call; the emulator runs the DSP about twelve times "
                     "slower than real time, so 8 s of air needs ~100 s here. The call actually ends when the "
                     "frame count stops moving, not when this runs out.")
AP.add_argument("--tx-seconds", type=float, default=40.0)
AP.add_argument("--suffix", default="")
AP.add_argument("--shots", action="store_true", help="write the journey screenshots (off by default)")
A = AP.parse_args()
RUN = os.path.join(TH, "emu", "run", "audio" + (A.suffix or ""))
# Radio.transmit() takes a `<tag>_tx` screenshot unconditionally - not under --shots - and bemu.shot refuses to
# overwrite, so without this line a second run of this gate dies half way through DMR on an image file the first
# run committed. That is what happened on 2026-12-18 when the NXDN preamble build was being gated: the row
# reported FAILED, and the failure was the file name, not the radio. BEMU_SHOT_SUFFIX exists for exactly this
# (bemu.py:243) and b_sdlog.py already sets it; this gate was missed.
if A.suffix:
    os.environ["BEMU_SHOT_SUFFIX"] = A.suffix
fails, rows = [], []


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what, flush=True)
    if not cond:
        fails.append(what)


def chans(path):
    """The four McASP words of a capture, as floats in full scale."""
    x = np.fromfile(path, "<i4")
    x = x[:len(x) // 4 * 4].reshape(-1, 4).astype(float) / 2 ** 31
    return x


def breaks(sig, block_ms=20.0, floor_frac=0.08, min_gap_ms=60.0):
    """Active span and the gaps inside it.

    Returns (active_s, gaps, longest_gap_s, blocks, active_blocks). A block counts as active when its RMS is
    above floor_frac of the capture's MEDIAN active level - relative, because what matters is a dropout
    against this call's own loudness, not against an absolute number that differs per mode and build.
    """
    n = int(RATE * block_ms / 1000.0)
    if len(sig) < n:
        return (0.0, 0, 0.0, 0, 0)
    b = sig[:len(sig) // n * n].reshape(-1, n)
    rms = np.sqrt((b ** 2).mean(axis=1))
    if not np.any(rms > 0):
        return (0.0, 0, 0.0, len(rms), 0)
    lvl = np.median(rms[rms > rms.max() * 0.02]) if np.any(rms > rms.max() * 0.02) else rms.max()
    act = rms > lvl * floor_frac
    idx = np.flatnonzero(act)
    if not len(idx):
        return (0.0, 0, 0.0, len(rms), 0)
    first, last = idx[0], idx[-1]
    inside = act[first:last + 1]
    gaps, longest, run = 0, 0, 0
    min_blocks = max(1, int(min_gap_ms / block_ms))
    for v in inside:
        if not v:
            run += 1
        else:
            if run >= min_blocks:
                gaps += 1
                longest = max(longest, run)
            run = 0
    if run >= min_blocks:
        gaps += 1
        longest = max(longest, run)
    return ((last - first + 1) * block_ms / 1000.0, gaps, longest * block_ms / 1000.0,
            len(rms), int(act.sum()))


def reference(air):
    """The same air signal decoded by the host vocoder: the speaker audio the radio OUGHT to produce.

    Without this, "breaks" is measured against silence, and the speech in the fixture has pauses between words -
    so a perfect call reports dropouts. The reference has the same pauses, so comparing the two counts measures
    the radio and not the talker. build/fv_host writes s16le mono 48 kHz.
    """
    out = air + ".ref.pcm"
    r = subprocess.run([os.path.join(FV, "build", "fv_host"), "-v", "own", "rx", air, out],
                       capture_output=True, text=True)
    if not os.path.exists(out) or not os.path.getsize(out):
        return None, (r.stdout + r.stderr).strip().splitlines()[-1:] or ["(no reference)"]
    x = np.fromfile(out, "<i2").astype(float) / 32768.0
    return x, []


def decode(path, negate=True):
    """Decode a capture's modulation with build/fv_host rx - a different program from the one that made it."""
    x = chans(path)[:, 1]
    if not np.any(np.abs(x) > 1e-4):
        return "no modulation", 0, 0
    p = path + ".mod16.pcm"
    sign = -1.0 if negate else 1.0
    np.clip(sign * x * 32767, -32768, 32767).astype("<i2").tofile(p)
    r = subprocess.run([os.path.join(FV, "build", "fv_host"), "-v", "own", "rx", p, path + ".spk.pcm"],
                       capture_output=True, text=True)
    out = (r.stdout + r.stderr).strip()
    import re
    # "N voice frames; last mode X" is the total the decoder actually produced; the per-call "frames N lost M"
    # line counts one call's air frames and is the one to read for losses. Both matter, so both are returned.
    voice = re.findall(r"(\d+) voice frames", out)
    per = re.findall(r"frames (\d+) lost (\d+)", out)
    nf = int(voice[-1]) if voice else (int(per[-1][0]) if per else 0)
    lost = sum(int(b) for _, b in per)
    return out.splitlines()[-1] if out else "(nothing)", nf, lost


def mode_of(r):
    w = r.work(0)
    if w["rpt2"] != MARK:
        return "?"
    for name, pre in (("dmr", "DMR"), ("p25", "P25"), ("nxdn", "NXD"), ("ysf", "YSF"), ("m17", "M17")):
        if w["rpt1"].startswith(pre):
            return name
    return "auto"


def main():
    if not os.path.exists(A.flash):
        sys.exit("no %s - run tools/mkupdaters.sh --cwrx first" % A.flash)
    for m in A.modes:
        for f in ("%s_long.pcm" % m,):
            if not os.path.exists(os.path.join(A.air, f)):
                sys.exit("no %s - make it with build/fv_host tx %s MIC OUT" % (os.path.join(A.air, f), m))
    r = Radio(RUN, A.flash, sim=True, card=False, debug="dsp,time,speaker")
    r.start()
    try:
        r.power_on()
        # Give Frank its settings before asking it to transmit. DMR, P25 and NXDN each need an own id and a
        # numeric destination (fvp_cfg_missing); without them the PTT gate refuses, which on the first run of
        # this test looked exactly like a dead transmitter - no modulation, mic_n +0 - in three modes running,
        # while YSF and M17 (call signs, no id needed) transmitted perfectly. The refusal was correct; the test
        # was not configured. ch_need below reports WHY, so a refusal can never be mistaken for a failure again.
        r.poke(SET_V1, bytes(frankcfg.build(True, True, 2, 0, 3112345)))
        f = frankcfg.parse_ext(frankcfg.ext_defaults())
        f.update(dmr_tg=(91, True), p25_id=3112345, p25_tg=10200, nxdn_id=32153, nxdn_tg=65000,
                 m17_dest="ALL")
        r.poke(SET_EXT, frankcfg.build_ext(f))
        time.sleep(3)

        # The DSP's own stack depth, measured rather than estimated. This test is the deepest exercise the
        # radio gets - every mode, received off the air AND transmitted through the vocoder, in one boot - so
        # it is the right place to read it, and reading it here costs two memory reads. docs/BUDGET.md's first
        # headroom recovery is to right-size fv_wstack (16,384 bytes, 76% of the stack allocation) and says in
        # terms that it must not be cut on an estimate; `ofd6x --call_graph` gives 9,688 bytes closed-world but
        # cannot see through eighteen indirect calls or into stock firmware (docs/LESSONS.md, 2026-12-14).
        w0 = r.dsp_wmark()
        print("    DSP stacks found at %08X (from the paint, not the map)" % w0["fv_stack"]["base"], flush=True)
        for k, v in sorted(w0.items()):
            print("    %s idle: %08X..%08X, %d of %d used, %d never touched"
                  % (k, v["base"], v["top"], v["used"], v["size"], v["margin"]), flush=True)
        for m in A.modes:
            print("\n=== %s" % m.upper(), flush=True)
            # Back to FM, then up to this mode: the cycle is a ring, so a known start is the only safe one.
            for _ in range(8):
                if r.xp(CLASS + 2, 1)[0] in (0, 1):            # FM or NFM
                    break
                r.keys("MODE", gap=0.6)
            for _ in range(PRESSES[m]):
                r.keys("MODE", gap=0.8)
            r.settle()
            got = mode_of(r)
            check(got == m, "%s: the radio is in %s" % (m, got))
            if A.shots:
                r.shot("audio_%s_mode" % m)

            # ---- receive: play the mode's own air signal in, record the speaker
            rx = os.path.join(RUN, "%s_rx.raw" % m)
            r.audio_out(rx)
            before = r.fv_stat()
            air = os.path.join(A.air, "%s_long.pcm" % m)
            r.squelch(True)
            r.audio_in(air)
            # Wait for the call to END rather than for a guessed number of seconds. The emulated DSP consumes
            # audio about twelve times slower than real time (measured 2026-12-16: 45 frames in 11 s), so a
            # fixed sleep either cuts the call off mid-way - which then reads as a break - or wastes minutes.
            last, still, t0 = -1, 0, time.time()
            while time.time() - t0 < A.seconds:
                time.sleep(4.0)
                nowf = r.fv_stat()[WORD["vframes"]]
                still = still + 1 if nowf == last else 0
                last = nowf
                if still >= 3 and nowf > before[WORD["vframes"]]:
                    break
            print("    RX took %.0f s of wall clock for %d frames" % (time.time() - t0, last - before[WORD["vframes"]]),
                  flush=True)
            if A.shots:
                r.shot("audio_%s_rx" % m)
            after = r.fv_stat()
            r.squelch(False)
            time.sleep(1.0)
            x = chans(rx)
            spk = x[:, 0]
            act, gaps, longest, nb, nact = breaks(spk)
            peak = float(np.abs(spk).max()) if len(spk) else 0.0
            ref, refwhy = reference(air)
            if ref is None:
                rgaps, rlong = None, None
                print("    RX reference: none (%s)" % "; ".join(refwhy), flush=True)
            else:
                _, rgaps, rlong, _, _ = breaks(ref)
                print("    RX reference (same audio through the host vocoder): breaks %d longest %.2f s"
                      % (rgaps, rlong), flush=True)
            print("    RX speaker: %.2f s captured, peak %.4f FS, active %.2f s (%d/%d blocks), "
                  "breaks %d longest %.2f s" % (len(x) / RATE, peak, act, nact, nb, gaps, longest), flush=True)
            dr = {k: after[WORD[k]] - before[WORD[k]] for k in ("vframes", "in24_lost", "vq_lost")}
            # tx_state is printed with the receive counters because the receivers are fed ONLY while the
            # transmitter is idle (dsp/hook/fv_hook.c:535). On 2026-12-16 an NXDN receive that followed a P25
            # transmission in the same boot read 0 frames for 242 seconds, and without this field a zero here
            # is indistinguishable from a receiver that simply heard nothing.
            print("    RX counters: vframes +%d  in24_lost +%d  vq_lost +%d  mod_starve %d  tx_state %d%s"
                  % (dr["vframes"], dr["in24_lost"], dr["vq_lost"], after[WORD["mod_starve"]],
                     after[WORD["tx_state"]],
                     "  ** NOT IDLE: the receivers are not being fed" if after[WORD["tx_state"]] else ""),
                  flush=True)
            check(peak > 1e-3, "%s: sound came out of the speaker" % m)
            # The talker's own pauses are in both, so the radio is judged against the reference, not silence.
            check(gaps <= (rgaps if rgaps is not None else 0),
                  "%s: no break the host vocoder does not also have (radio %d, reference %s)"
                  % (m, gaps, rgaps if rgaps is not None else "n/a"))
            check(dr["in24_lost"] == 0 and dr["vq_lost"] == 0,
                  "%s: nothing lost on the way in (%d/%d)" % (m, dr["in24_lost"], dr["vq_lost"]))

            # ---- transmit: key up with the same speech on the microphone, record the modulation
            tb = r.fv_stat()
            tx = r.transmit("audio_%s" % m, seconds=A.tx_seconds,
                            mic=os.path.join(A.air, "mic_long.wav"))
            ta = r.fv_stat()
            y = chans(tx)
            mod = y[:, 1]
            mact, mgaps, mlong, mnb, mnact = breaks(mod)
            mpeak = float(np.abs(mod).max()) if len(mod) else 0.0
            line, nf, lost = decode(tx)
            print("    TX modulation: %.2f s captured, peak %.4f FS, active %.2f s (%d/%d blocks), "
                  "breaks %d longest %.2f s" % (len(y) / RATE, mpeak, mact, mnact, mnb, mgaps, mlong), flush=True)
            print("    TX decode: %s" % line, flush=True)
            print("    TX counters: mod_starve %d (was %d)  mic_n +%d"
                  % (ta[WORD["mod_starve"]], tb[WORD["mod_starve"]],
                     ta[WORD["mic_n"]] - tb[WORD["mic_n"]]), flush=True)
            need = ta[WORD["ch_need"]]
            if mpeak <= 1e-3:
                print("    TX gate: ch_how %d  ch_need %d  gate_why %d  gate_mode %d - a non-zero ch_need is the "
                      "gate refusing for want of configuration, not a transmitter fault"
                      % (ta[WORD["ch_how"]], need, ta[WORD["gate_why"]], ta[WORD["gate_mode"]]), flush=True)
            check(mpeak > 1e-3, "%s: the transmitter modulated (ch_need %d)" % (m, need))
            check(mgaps == 0, "%s: no break in the transmitted modulation (%d)" % (m, mgaps))
            check(ta[WORD["mod_starve"]] == tb[WORD["mod_starve"]],
                  "%s: the modulator was never starved" % m)
            check(nf > 0 and lost == 0, "%s: the modulation decodes back (%d frames, %d lost)" % (m, nf, lost))
            w = r.dsp_wmark()
            print("    DSP stacks: " + "  ".join(
                "%s %d/%d (%d free)" % (k, v["used"], v["size"], v["margin"]) for k, v in sorted(w.items())),
                flush=True)
            for k, v in w.items():
                check(v["margin"] > 0, "%s: %s did not reach its base (%d bytes still untouched)"
                      % (m, k, v["margin"]))
            rows.append({"mode": m, "rx_peak": peak, "rx_active": act, "rx_breaks": gaps,
                         "tx_peak": mpeak, "tx_active": mact, "tx_breaks": mgaps,
                         "tx_frames": nf, "tx_lost": lost, "decode": line,
                         "rx_ref_breaks": rgaps,
                         "wstack": w["fv_wstack"]["used"], "wfree": w["fv_wstack"]["margin"],
                         "wsize": w["fv_wstack"]["size"],
                         "hstack": w["fv_stack"]["used"], "hfree": w["fv_stack"]["margin"],
                         "hsize": w["fv_stack"]["size"]})
    finally:
        r.stop()

    print("\n== summary")
    print("%-5s | %-26s | %-26s | decode" % ("mode", "RX speaker", "TX modulation"))
    for x in rows:
        print("%-5s | %6.3f FS %5.2f s %d brk | %6.3f FS %5.2f s %d brk | %s"
              % (x["mode"], x["rx_peak"], x["rx_active"], x["rx_breaks"],
                 x["tx_peak"], x["tx_active"], x["tx_breaks"], x["decode"]))

    # The stack figures are cumulative - the marks are never repainted - so the last row's number is the
    # deepest this whole run ever went, and the per-mode column shows which mode took it there.
    if rows:
        print("\n== DSP stack high-water (cumulative, deepest reading last)")
        print("%-5s | %-28s | %s" % ("after", "fv_wstack (idle work)", "fv_stack (Swi hook)"))
        for x in rows:
            print("%-5s | %6d of %5d, %5d free | %5d of %4d, %4d free"
                  % (x["mode"], x["wstack"], x["wsize"], x["wfree"], x["hstack"], x["hsize"], x["hfree"]))
        d = rows[-1]
        print("deepest: fv_wstack %d bytes used, %d never touched; fv_stack %d used, %d never touched."
              % (d["wstack"], d["wfree"], d["hstack"], d["hfree"]))
        print("Both paints stop below the frame fv_idle was standing in, so `used` has that floor built in; "
              "fv_cstack is unpainted and unmeasured. See Radio.dsp_wmark for both limits.")
    print("\n%d checks, %d failed" % (len(rows) * 9, len(fails)))
    for f in fails:
        print("  FAIL " + f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
