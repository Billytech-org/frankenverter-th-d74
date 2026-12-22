#!/usr/bin/env python3
"""b_dsp.py - part B Task 3: the DSP module's new transmit choice, without the ARM patch (RAM pokes stand in).
Cases: (s) settings read in FM; (h) plain DV UR TG3100, Auto reply keeps it; (a) no ids; (b) DMR 3125001 -> TG91;
(p) P25 own id -> TG10200; (c) VFO YSF reply; (d) memory: route; (e) after 10 s: route; (i) D-STAR heard on the VFO:
stock; (j) garbage runtime byte: route; (f) bad extension; (k) bad v1 poked just before PTT: stock; (g) rx-only.

    python3 tests/emu/b_dsp.py [--randram SEED] [--only main|rx] [--suffix S]
Uses build/emu/flash.dsp.bin and build/emu/flash.dsprx.bin (make emu-dsp). Screenshots ch36_t3_* in the TH-D74
journey images (never overwritten). --only runs one of the two emulator sessions (one QEMU start each).
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import re
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..",
                               "third_party", "mmdvm-rx"))    # GPL-2.0-or-later, see its README
from bemu import Radio, FV, TH, WORK, ARM_HDR, ARM_RT, SET_EXT, SET_V1, FV_STAT_KEYS, decode, mic48, map_addr  # noqa: E402
import c4fm_sync  # noqa: E402
import frankcfg  # noqa: E402
import mmdvmrx  # noqa: E402
import modlevel  # noqa: E402
import numpy as np  # noqa: E402

YSF = os.path.join(FV, "build", "st", "YSF_air.pcm")      # fv_host selftest calls (make emu-dsp), N0CALL / 3112345
DMR = os.path.join(FV, "build", "st", "DMR_air.pcm")      # DMR 3112345 -> TG91
GAP_MS = 400.0


def hold_ms():
    """FV_TX_HOLD_MS, read from the engine so the gate and the engine cannot drift apart."""
    src = open(os.path.join(FV, "src", "fv_engine.h")).read()
    m = re.search(r"^#define\s+FV_TX_HOLD_MS\s+(\d+)", src, re.M)
    if not m:
        raise SystemExit("b_dsp: FV_TX_HOLD_MS not found in src/fv_engine.h")
    return float(m.group(1))        # src/fv_engine.h FV_TX_GAP_MS: the radio's dead carrier, measured 2026-12-13
fails = []


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what, flush=True)
    if not cond:
        fails.append(what)


def log(*a):
    print(*a, flush=True)


def dsp_t(r):
    """The simulator's DSP time (s): the last "DSP t=N s" line of RUN/qemu.log (one per DSP second, every mode)."""
    t = 0.0
    with open(os.path.join(r.d, "qemu.log"), errors="replace") as f:
        for l in f:
            m = re.search(r"\] DSP t=([0-9.]+) s", l)
            if m:
                t = float(m.group(1))
    return t


def blocks(r):
    return r.u32s(map_addr("fv_stat") + 4 * FV_STAT_KEYS["blocks0"], 1)[0]


def fv_stat_word(r, i):
    """One fv_stat word by index (the order struct fv_stat declares; tools/fkcat.py names them all)."""
    return r.u32s(map_addr("fv_stat") + 4 * i, 1)[0]


def timing(r, what):
    st = r.fv_stat(96)
    log(f"INFO timing {what}: enc_delay {st[73]} blocks ({st[73] / 2:.1f} ms DSP) in24_lost {st[9]} vq_lost {st[10]} "
        f"held_blk {st[49]} gate_revert {st[78]}")


def settle(rate):
    """Wall seconds for the module's once-a-second settings / ARM word read (DSP time) to have run: 1.5 DSP s."""
    return 1.5 / max(rate, 0.05) + 1.0


def active_s(out):
    """Seconds of modulation in analyze.py's capture line ("active A-B s")."""
    m = re.search(r"active ([0-9.]+)-([0-9.]+) s", out)
    return float(m.group(2)) - float(m.group(1)) if m else 0.0


def call_rec(out, mode):
    """analyze.py / fv_host's call record for mode: (frames, lost, src, dst) of the longest call, or None."""
    best = None
    for m in re.finditer(r"call \[" + mode + r"\]: frames (\d+) lost (\d+) src (\d+) dst (\d+)", out):
        v = tuple(int(x) for x in m.groups())
        if best is None or v[0] > best[0]:
            best = v
    return best


def dmr_clean(out, what, src, dst):
    """DMR decoded from src to dst: the call record's bursts (one per 60 ms of modulation), none lost."""
    ids = [l.strip() for l in out.splitlines() if "[DMR]" in l and " id:" in l]
    log(f"INFO {what} " + (ids[0] if ids else "no DMR id decoded"))
    check(any(f"src {src} dst {dst} (group)" in l for l in ids), f"{what} DMR {src} -> TG{dst} decoded")
    rec, want = call_rec(out, "DMR"), int(active_s(out) / 0.06 * 0.9)
    log(f"INFO {what} DMR call record {rec}, at least {want} bursts expected")
    check(rec is not None and rec[0] >= want and rec[1] == 0, f"{what} DMR bursts {rec}: >= {want}, 0 lost")


# The pulse-shape factor of the transmit filter: the symbol level a capture actually shows, divided by the level
# the engine asks for (fv_dev_khz[mode] * FV_TX_FS_PER_KHZ). It is one factor, not three: 1.084 / 1.088 / 1.092
# for DMR / P25 / YSF on the same build. It read 0.819 for YSF until 2026-12-12, and that was not a property of
# the YSF filter at all - tools/modlevel.py had M17 and YSF swapped, so the expectation was built from M17's row
# of fv_dev_khz (2.4 kHz against YSF's 1.8), and 0.819 is exactly 1.092 x 1.8 / 2.4. What this guards is the
# scale: the 2026-12-11 deviation fix was defeated by a positional initialiser and three clean builds did not
# notice, only a measurement of the image's own output did (docs/LESSONS.md).
TX_SHAPE = {"YSF": 1.092, "P25": 1.088, "DMR": 1.084}


def tx_scale(raw, mode, what):
    """The capture's outer symbol level against the level the engine asks for, and its four levels against C4FM.

    The ratio is checked here too. The level on its own passes a transmission that sends only +-3 - right
    deviation, right power, no decodable symbols - and that is the one failure mode an off-air measurement spent
    a whole afternoon chasing (docs/LESSONS.md, 2026-12-12).
    """
    fs, dev = modlevel.engine_scale()
    outer, rat = modlevel.outer_fs(raw), modlevel.ratio(raw)
    want = dev[modlevel.MODES.index(mode)] * fs * TX_SHAPE[mode]
    log(f"INFO {what} {mode} outer symbol {outer:.5f} FS, expected {want:.5f} "
        f"({dev[modlevel.MODES.index(mode)]} kHz x {fs} x shape {TX_SHAPE[mode]}): {outer / want:.3f}x")
    check(outer is not None and abs(outer / want - 1) < 0.08,
          f"{what} {mode} transmits at the deviation the engine asks for ({outer:.5f} vs {want:.5f} FS)")
    log(f"INFO {what} {mode} outer / inner {rat:.3f} (C4FM wants 3.000)")
    check(rat is not None and abs(rat / 3.0 - 1) < 0.08,
          f"{what} {mode} puts its four C4FM levels where they belong (outer / inner {rat:.3f} vs 3.000)")


def tx_pol(raw, what):
    """The transmit polarity of a YSF capture, measured by correlating the frame sync word (tools/c4fm_sync.py).

    It must read MINUS here. Mind the two sign conventions, which are opposite and both correct: dv_rx's `pol`
    is +1 for a stream where the +3 symbol arrives as a NEGATIVE sample ("normal"), while c4fm_sync's is the
    sign a reader must apply to recover dv_tx's levels, so it calls that same stream -1. dv_mod emits +3 as a
    negative sample, and the radio's modulator inverts once more between this buffer and the air, so a capture
    that reads minus in the McASP stream is upright on the air. Measured off the air on
    2026-12-12: an FT2D the hotspot decodes needed +, Frank needed - (docs/ONAIR_20261212.md), which is why no
    standard receiver could sync on any mode. Our receiver auto-detects polarity (dv_rx.h pol), so a loopback
    test can never catch this: the only guard is a measurement that does not get a vote.
    """
    r = c4fm_sync.scan(raw)
    if r is None:
        check(False, f"{what} YSF capture carries modulation to measure polarity on")
        return
    log(f"INFO {what} YSF sync correlation: polarity {'+' if r['pol'] > 0 else '-'}, "
        f"{r['hit']} of {r['frames']} frames > 0.8, median {r['median']:+.3f}")
    check(r["pol"] < 0 and r["hit"] >= 0.6 * r["frames"],
          f"{what} YSF transmits sync-word polarity - ({r['pol']:+d}, {r['hit']}/{r['frames']} frames)")


def tx_mmdvm(raw, what, lo=0.9):
    """Would the hotspot's modem actually acquire on this? Replays the capture through MMDVM's own YSF receiver.

    Every other transmit check here is ours marking our own homework: dv_rx auto-detects polarity, re-hunts the
    sync word every frame and slices in floating point, so it decodes signals a modem refuses - on 2026-12-13 an
    off-air burst read zero FICH, DCH and sequence errors in our decoder while the hotspot would not touch it.
    third_party/mmdvm-rx is MMDVM's acquisition instead, which allows only two bit errors in the sync word's forty
    (MAX_SYNC_BIT_START_ERRS) and derives its slicing threshold from the sync word alone. The wrong polarity
    yields no frames at all, so this guards that too, independently of tx_pol's correlation.
    """
    rx = mmdvmrx.replay(raw, False)
    x = np.fromfile(raw, "<i4")
    x = x[:len(x) // 4 * 4].reshape(-1, 4)[:, 1]
    idx = np.flatnonzero(np.abs(x.astype(float) / 2 ** 31) > 1e-4)
    want = int((int(idx[-1]) - int(idx[0])) / 48000.0 * 10) if idx.size else 0
    log(f"INFO {what} MMDVM's own receiver: {len(rx.frames)} frame(s) of about {want} delivered, "
        f"{len(rx.lost)} lock loss(es)")
    check(want > 0 and len(rx.frames) >= lo * want and not rx.lost,
          f"{what} the hotspot's modem acquires and holds lock ({len(rx.frames)}/{want} frames, "
          f"{len(rx.lost)} lock losses)")


def tx_header_survives(raw, what, gap_ms=None):
    """Does a header still reach a receiver that only starts listening AFTER the radio's dead carrier?

    Measured on the radio on 2026-12-13: the carrier is up and full 100 ms after PTT but the deviation stays at
    20-25 Hz until 400 ms, so every frame emitted in that window is never transmitted. The old setup sequence was
    200 ms of YSF headers - both copies inside the gap - and MMDVMHost consequently logged not one RF header from
    this radio while reading the owner's FT2D at 0.2 % BER. Nothing in the test suite could see it, because every
    transmit check looked only at the modulation that WAS there.

    So this cuts the start-up gap off the capture, exactly as the radio does, and requires a header frame in what
    is left. Counting the frames the engine emits would not do: the point is what survives.

    What gets cut is GAP_MS *minus the engine's own hold*. The engine now keeps the frame stream back for
    FV_TX_HOLD_MS after key-up (src/fv_engine.h), so the capture's first modulated sample already sits that far
    past PTT and only the remainder of the gap eats modulation. Cutting GAP_MS from the first modulated sample
    instead would cut the hold twice over and measure a radio that does not exist. The hold itself is not
    measured here - it cannot be, since silence before PTT and silence during the hold are the same zeros in this
    file - it is measured in tests/txframes_test.c, which drives fv_tx and finds the first non-zero sample.
    """
    hold = hold_ms()
    if gap_ms is None:
        gap_ms = GAP_MS - hold
    x = np.fromfile(raw, "<i4")
    x = x[:len(x) // 4 * 4].reshape(-1, 4)
    idx = np.flatnonzero(np.abs(x[:, 1].astype(float) / 2 ** 31) > 1e-4)
    if not idx.size:
        check(False, f"{what} capture carries modulation to cut the start-up gap from")
        return
    cut = int(idx[0]) + int(max(gap_ms, 0.0) / 1000.0 * 48000)
    if cut >= int(idx[-1]):
        check(False, f"{what} transmission outlasts the {gap_ms:.0f} ms start-up gap at all")
        return
    trimmed = raw[:-4] + f".gap{int(gap_ms)}.raw"
    x[cut:].tofile(trimmed)
    bits = trimmed[:-4] + ".bits"
    demod = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ysf_demod.py")
    subprocess.run([sys.executable, demod, trimmed, bits], capture_output=True, text=True)
    if not (os.path.exists(bits) and os.path.getsize(bits)):
        check(False, f"{what} the post-gap remainder demodulates to frames")
        return
    out = subprocess.run([os.path.join(FV, "build", "emu", "ysf_frames"), bits],
                         capture_output=True, text=True, errors="replace").stdout
    hdrs = [l for l in out.splitlines() if re.search(r"FICH ok\s+20 ", l)]
    total = len(re.findall(r"FICH ok", out))
    log(f"INFO {what} after cutting {gap_ms:.0f} ms of modulation (the {GAP_MS:.0f} ms dead carrier less the "
        f"engine's {hold:.0f} ms hold): {total} frame(s) decode, {len(hdrs)} of them headers")
    check(len(hdrs) >= 1,
          f"{what} a header still reaches a receiver that starts listening after the {GAP_MS:.0f} ms "
          f"start-up gap ({len(hdrs)} header(s) in {total} frame(s))")


def tx_duty(raw, what, lo=0.95):
    """The duty cycle INSIDE a transmission's span, and the longest silence within it.

    span_rec() measures only the first active sample to the last and calls everything between them a
    transmission, so a transmitter that emits 100 ms of modulation and then goes quiet for 600 ms reports its
    full length and passes. That is not hypothetical: on 2026-12-13 the hotspot logged about one frame at a time
    from the radio with gaps of 0.6 to 1.2 s, while every check here still passed. MMDVM hands up four frames per
    acquisition whatever the input does (YSFRX.cpp, MAX_SYNC_FRAMES), so isolated frames mean the carrier itself
    stopped - a fault no level, polarity or FICH measurement can see.
    """
    x = np.fromfile(raw, "<i4")
    x = x[:len(x) // 4 * 4].reshape(-1, 4)[:, 1].astype(float) / 2 ** 31
    idx = np.flatnonzero(np.abs(x) > 1e-4)
    if not idx.size:
        check(False, f"{what} capture carries modulation to measure a duty cycle on")
        return
    a, b = int(idx[0]), int(idx[-1]) + 1
    seg = np.abs(x[a:b]) > 1e-4
    d = np.diff(seg.astype(np.int8))
    offs, ons = np.flatnonzero(d == -1) + 1, np.flatnonzero(d == 1) + 1
    gaps = [(ons[ons > o][0] - o) / 48000.0 * 1000 for o in offs if (ons > o).any()]
    big = [g for g in gaps if g > 5.0]
    log(f"INFO {what} modulation span {(b - a) / 48000.0 * 1000:.0f} ms, duty {seg.mean() * 100:.2f} %, "
        f"{len(big)} silence(s) over 5 ms"
        + (f", longest {max(big):.0f} ms" if big else ""))
    check(seg.mean() >= lo and not big,
          f"{what} transmits without gaps inside the span (duty {seg.mean() * 100:.2f} % >= {lo * 100:.0f} %, "
          f"{len(big)} silence(s) over 5 ms)")


def tx_fich(raw, what):
    """Every FICH byte of the YSF transmission the built image actually emitted.

    The fields alone were checked for weeks (FI, DT, CS, and the CRC) while byte 0 carried BN = 2 and the header
    and terminator said frame 4 of 2, block 2 of total 0. MMDVMHost's YSFControl returns false without logging
    when a frame fails its checks, so the hotspot gave no sign: it decoded an FT2D beside us at 0.3 % BER and
    logged nothing at all for ours. The reference bytes are MEASURED, from the 2026-12-12 capture that holds both
    (docs/ONAIR_20261212.md): an MMDVMHost header reads 20 07 16 00 and an FT2D terminator A0 06 02 00, both with
    BN = BT = 0 and FN = 0. Byte 2 differs legitimately - MMDVMHost sets MR and VoIP as a repeater - so it is
    checked against the FT2D's 0x02, which is what we send.
    """
    bits = os.path.splitext(raw)[0] + ".fichbits"
    demod = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ysf_demod.py")
    subprocess.run([sys.executable, demod, raw, bits], capture_output=True, text=True)
    if not (os.path.exists(bits) and os.path.getsize(bits)):
        check(False, f"{what} YSF capture demodulates to frames for the FICH check")
        return
    out = subprocess.run([os.path.join(FV, "build", "emu", "ysf_frames"), bits],
                         capture_output=True, text=True, errors="replace").stdout
    want0 = {"HEADER": 0x20, "COMM": 0x60, "TERM": 0xA0}
    bad, seen = [], 0
    for line in out.splitlines():
        m = re.match(r"\s*(\d+) FICH (ok|BAD)\s+([0-9A-F]{2}) ([0-9A-F]{2}) ([0-9A-F]{2}) ([0-9A-F]{2}) FI (\S+)", line)
        if not m or m.group(2) != "ok":
            continue
        n = int(m.group(1))
        b0, b1, b2 = (int(m.group(i), 16) for i in (3, 4, 5))
        fi = m.group(7)
        seen += 1
        if fi not in want0 or b0 != want0[fi] or b2 != 0x02:
            bad.append(f"frame {n} {fi}: {b0:02X} {b1:02X} {b2:02X}")
        elif fi == "COMM":
            if (b1 & 7) != 7:
                bad.append(f"frame {n} COMM: FT {b1 & 7}, want 7")
        elif b1 != 0x07:                       # header and terminator: FN 0, FT as the voice frames carry
            bad.append(f"frame {n} {fi}: byte 1 {b1:02X}, want 07")
    log(f"INFO {what} YSF FICH bytes: {seen} frame(s) read, {len(bad)} off the measured reference"
        + ("" if not bad else " - " + "; ".join(bad[:4])))
    check(seen >= 8 and not bad, f"{what} every FICH byte matches the bytes measured off the air (BN = BT = 0)")


def span_rec(raw, mode):
    """The modulation span of a capture decoded by fv_host rx, followed by 1 s of low noise (what a receiver hears
    after a transmission), not the capture's exact digital zeros: P25 is sent without HDU / TDU (franken/dv_tx.h), so
    its calls end by lost lock, and a locked flywheel decodes all-zero samples as valid all-zero frames (NAC 0 HDU).
    Returns (active seconds, (frames, lost, src, dst, t0, t1) of the longest call or None)."""
    x = np.fromfile(raw, "<i4")
    x = x[:len(x) // 4 * 4].reshape(-1, 4)[:, 1].astype(float) / 2 ** 31
    act = np.flatnonzero(np.abs(x) > 1e-4)
    if not len(act):
        return 0.0, None
    a, b = int(act[0]), int(act[-1]) + 1
    noise = np.random.default_rng(1).normal(0, 30, 48000)
    y = np.concatenate([np.zeros(4800), np.clip(-x[a:b] * 32767, -32768, 32767), noise]).astype("<i2")
    pcm = raw[:-4] + f".{mode.lower()}span.pcm"
    y.tofile(pcm)
    out = subprocess.run([os.path.join(FV, "build", "fv_host"), "-v", "own", "rx", pcm, os.devnull],
                         capture_output=True, text=True).stdout
    best = None
    for m in re.finditer(r"call \[" + mode + r"\]: frames (\d+) lost (\d+) src (\d+) dst (\d+).*? at ([0-9.]+)-([0-9.]+) s",
                         out):
        v = tuple(int(g) for g in m.groups()[:4]) + (float(m.group(5)) - 0.1, float(m.group(6)) - 0.1)
        if best is None or v[0] > best[0]:
            best = v
    return (b - a) / 48000.0, best


def v1_bytes(rid, tx=True):
    return frankcfg.build(True, tx, 2, 0, rid)


def ext_bytes(**kw):
    return frankcfg.build_ext(dict(frankcfg.parse_ext(frankcfg.ext_defaults()), **kw))


def main_session(tag, randram, mic):
    r = Radio(os.path.join(FV, "build", "emu", "b3" + tag), os.path.join(FV, "build", "emu", "flash.dsp.bin"),
              randram=randram)
    dstar = os.path.join(FV, "build", "st", "dstar_n0test.pcm")
    subprocess.run([sys.executable, os.path.join(TH, "emu", "dstar_gen.py"), dstar, "--my", "N0TEST  ", "--repeat", "1"],
                   check=True, stdout=subprocess.DEVNULL)
    r.start()
    try:
        r.power_on()
        r.shot(f"ch36_t3_boot{tag}")
        p = r.pub()
        check(p["ok"] and p["tx"] == 1 and p["arm_present"] == 0 and p["set_state"] == 0 and p["seq"] % 2 == 0,
              f"pub after boot: {p}")
        # (s) the once-a-second read runs with band A in FM (the CPU's time-stamp counter, not band A's receiver):
        # over about 20 s the idle reads keep pace with the DSP seconds in qemu.log. The DSP rate in FM comes from
        # the same log; the wait after the poke is 1.5 DSP s from it.
        sr = map_addr("fv_stat") + 4 * FV_STAT_KEYS["set_reads"]
        n0, d0, t0 = r.u32s(sr, 1)[0], dsp_t(r), time.time()
        time.sleep(20)
        n1, d1 = r.u32s(sr, 1)[0], dsp_t(r)
        frate = (d1 - d0) / (time.time() - t0)
        log(f"INFO (s) FM: {d1 - d0:.0f} DSP s in {time.time() - t0:.1f} s (rate {frate:.3f}), idle settings reads "
            f"{n0} -> {n1}")
        check(d1 - d0 >= 3 and abs((n1 - n0) - (d1 - d0)) <= 2, f"(s) about one idle read per DSP second in FM: "
              f"{n1 - n0} reads in {d1 - d0:.0f} DSP s")
        n0 = n1
        r.poke(SET_V1, v1_bytes(3125001))
        r.poke(SET_EXT, ext_bytes(dmr_tg=(92, True)))
        time.sleep(settle(frate))
        n1 = r.u32s(map_addr("fv_stat") + 4 * FV_STAT_KEYS["set_reads"], 1)[0]
        log(f"INFO (s) waited {settle(frate):.1f} s; idle settings reads {n0} -> {n1}")
        p = r.pub()
        r.shot(f"ch36_t3_fm_settings{tag}")
        check(p["set_state"] == 1 and p["ext_ok"] == 1 and p["seq"] % 2 == 0, f"(s) settings read in FM: {p}")
        r.keys("MODE")                                   # band A FM -> DV
        time.sleep(8)
        r.shot(f"ch36_t3_dv{tag}")
        # DSP time against wall time: band A's receive blocks (2000 per DSP second) over 10 s
        b0, t0 = blocks(r), time.time()
        time.sleep(10)
        rate = (blocks(r) - b0) / 2000.0 / (time.time() - t0)
        log(f"INFO DSP time / wall time = {rate:.3f} (band A blocks)")
        # (h) plain DV, UR TG3100, Auto: a DMR call heard (TG91), PTT -> DMR reply to TG3100 (UR kept), own id 3125001
        r.poke(WORK + 15, b"TG3100  ")                   # UR only: a plain DV channel's destination
        w = r.work(0)
        r.keys("F", "F", gap=1.5)                        # redraw
        log(f"INFO (h) working record: {w}")
        r.call(DMR, seconds=os.path.getsize(DMR) / 2 / 48000.0 / max(rate, 0.1) + 2)
        r.shot(f"ch36_t3_ur_tg3100_heard{tag}")
        r.squelch(False)
        raw = r.transmit(f"ch36_t3_ur_tg3100_reply{tag}", seconds=8, mic=mic)
        r.shot(f"ch36_t3_ur_tg3100_reply_after{tag}")
        p = r.pub()
        check(p["key_mode"] == 1 and p["key_how"] == 2 and p["key_need"] == 0 and p["key_frank"] == 1, f"(h) {p}")
        dmr_clean(decode(raw), "(h)", 3125001, 3100)
        r.poke(WORK + 15, b"CQCQCQ  ")
        r.poke(SET_V1, b"\xff" * 16)                     # no settings for (a)
        r.poke(SET_EXT, b"\xff" * 80)
        time.sleep(settle(rate))
        r.keys("1")                                      # [VFO]: DV -> DR (chapter 34 5.3: fn 0x62)
        time.sleep(6)
        r.shot(f"ch36_t3_dr{tag}")
        check(r.band(0)["class"] == 2, f"band A in DR: {r.band(0)}")
        r.set_route(0, "CQCQCQ", "DMR2C1", "FRANK  G")
        r.keys("F", "F", gap=1.5)                        # redraw (chapter 34 5.4 c)
        time.sleep(2)
        r.shot(f"ch36_t3_dr_frank_route{tag}")
        log(f"INFO working record: {r.work(0)}")
        # (a) DMR route, no ids -> stock D-STAR, need DMR ID
        raw = r.transmit(f"ch36_t3_dmr_no_id{tag}", mic=mic)
        r.shot(f"ch36_t3_dmr_no_id_after{tag}")
        p = r.pub()
        check(p["key_mode"] == 1 and p["key_how"] == 1 and p["key_need"] == 1 and p["key_frank"] == 0, f"(a) {p}")
        out = decode(raw)
        hdr = [l for l in out.splitlines() if "header:" in l]
        log("INFO (a) " + (hdr[0].strip() if hdr else "no D-STAR header decoded"))
        check(any("RPT1 'DMR2C1" in l and "RPT2 'FRANK  G'" in l and "CRC ok" in l for l in hdr),
              "(a) stock D-STAR header carries the route")
        # (b) ids poked -> DMR 3125001 to the menu's TG 91
        r.poke(SET_V1, v1_bytes(3125001))
        r.poke(SET_EXT, ext_bytes(dmr_tg=(91, True), p25_id=1234567, p25_tg=10200))
        time.sleep(settle(rate))
        p = r.pub()
        check(p["set_state"] == 1 and p["ext_ok"] == 1, f"(b) settings read: {p}")
        raw = r.transmit(f"ch36_t3_dmr_tx{tag}", mic=mic)
        r.shot(f"ch36_t3_dmr_tx_after{tag}")
        p = r.pub()
        check(p["key_mode"] == 1 and p["key_need"] == 0 and p["key_frank"] == 1 and p["ext_ok"] == 1, f"(b) {p}")
        dmr_clean(decode(raw), "(b)", 3125001, 91)
        tx_scale(raw, "DMR", "(b)")
        timing(r, "(b)")
        # (p) P25 route, own P25 id 1234567, menu TG 10200
        r.set_route(0, "CQCQCQ", "P25293", "FRANK  G")
        r.keys("F", "F", gap=1.5)
        time.sleep(2)
        r.shot(f"ch36_t3_p25_route{tag}")
        raw = r.transmit(f"ch36_t3_p25_tx{tag}", mic=mic)
        r.shot(f"ch36_t3_p25_tx_after{tag}")
        p = r.pub()
        check(p["key_mode"] == 2 and p["key_how"] == 1 and p["key_need"] == 0 and p["key_frank"] == 1, f"(p) {p}")
        out = decode(raw)
        ids = [l.strip() for l in out.splitlines() if "[P25]" in l and " id:" in l]
        log("INFO (p) " + (ids[0] if ids else "no P25 id decoded"))
        check(any("src 1234567 dst 10200 (group)" in l for l in ids), "(p) P25 1234567 -> TG10200 decoded")
        # One P25 frame (LDU1 / LDU2) per 180 ms of modulation, none lost, and the call ends with the modulation.
        # The record counts the setup and release frames as well as the voice ones, so the upper bound carries a
        # margin for them. It was +2 and became +4 on 2026-12-13, when fv__tx_trim made the TWO TDU release frames
        # (FV_TRM_REP) actually reach the air: until then the ARM dropped the carrier before the terminator
        # started (docs/LESSONS.md), so the row only ever saw the HDU pair. Measured here: 24 frames carrying 180
        # voice frames = 20 LDUs = 3.6 s of voice inside a 3.85 s span, with four frames that carry no voice.
        dur, rec = span_rec(raw, "P25")
        lo, hi = int(dur / 0.18 * 0.9), int(dur / 0.18) + 4
        log(f"INFO (p) P25 call record over the {dur:.2f} s modulation span (frames, lost, src, dst, t0, t1): {rec}; "
            f"{lo}..{hi} frames expected; whole capture: {call_rec(out, 'P25')}")
        check(rec is not None and lo <= rec[0] <= hi and rec[1] == 0 and rec[2:4] == (1234567, 10200)
              and rec[5] <= dur + 0.3, f"(p) P25 frames {rec}: {lo}..{hi}, 0 lost, ends with the modulation")
        tx_scale(raw, "P25", "(p)")
        tx_duty(raw, "(p)")
        timing(r, "(p)")
        r.set_route(0, "CQCQCQ", "DMR2C1", "FRANK  G")
        r.keys("F", "F", gap=1.5)
        # (c) fake ARM header, on VFO, YSF heard -> reply YSF within 10 s (DSP time)
        r.poke(ARM_HDR, b"FVA1")
        r.poke(ARM_RT, b"\x01\x00")
        time.sleep(settle(rate))
        p = r.pub()
        check(p["arm_present"] == 1 and p["arm_rt"] == 1, f"(c) ARM header seen: {p}")
        play = os.path.getsize(YSF) / 2 / 48000.0 / max(rate, 0.1) + 2   # the whole call, then 2 s
        r.call(YSF, seconds=play / 2)
        r.shot(f"ch36_t3_ysf_heard{tag}")
        time.sleep(play / 2)
        r.shot(f"ch36_t3_ysf_heard_end{tag}")
        r.squelch(False)
        p = r.pub()
        check(p["recent_mode"] == 4, f"(c) YSF heard recently: {p}")
        raw = r.transmit(f"ch36_t3_vfo_reply_ysf{tag}", seconds=8, mic=mic)
        r.shot(f"ch36_t3_vfo_reply_ysf_after{tag}")
        p = r.pub()
        check(p["arm_present"] == 1 and p["key_how"] == 2 and p["key_mode"] == 4 and p["key_frank"] == 1, f"(c) {p}")
        out = decode(raw)
        ysf = [l.strip() for l in out.splitlines() if l.strip().startswith("frames ")]
        log("INFO (c) " + (ysf[0] if ysf else "no YSF frames decoded"))
        check(bool(ysf) and "FICH CRC errors 0;" in ysf[0] and "DCH CRC errors 0;" in ysf[0]
              and "FN sequence breaks 0;" in ysf[0], "(c) YSF reply decoded, FICH and DCH clean")
        tx_scale(raw, "YSF", "(c)")
        tx_duty(raw, "(c)")
        tx_mmdvm(raw, "(c)")
        tx_header_survives(raw, "(c)")
        tx_pol(raw, "(c)")
        tx_fich(raw, "(c)")
        timing(r, "(c)")
        # (d) the same with rt = 0 (memory): the route wins
        r.call(YSF, seconds=play)
        r.squelch(False)
        r.poke(ARM_RT, b"\x00\x00")
        time.sleep(settle(rate))
        p = r.pub()
        check(p["recent_mode"] == 4 and p["arm_rt"] == 0, f"(d) YSF heard, rt 0: {p}")
        raw = r.transmit(f"ch36_t3_mem_route_dmr{tag}", seconds=8, mic=mic)
        r.shot(f"ch36_t3_mem_route_dmr_after{tag}")
        p = r.pub()
        check(p["key_how"] == 1 and p["key_mode"] == 1 and p["key_frank"] == 1, f"(d) {p}")
        dmr_clean(decode(raw), "(d)", 3125001, 91)
        timing(r, "(d)")
        # (e) on VFO, over 10 s (DSP time) after the call: the route again
        r.poke(ARM_RT, b"\x01\x00")
        wait = max(30.0, 14.0 / max(rate, 0.1))
        log(f"INFO (e) waiting {wait:.0f} s")
        time.sleep(wait)
        p = r.pub()
        check(p["recent_mode"] == 0, f"(e) nothing heard recently: {p}")
        raw = r.transmit(f"ch36_t3_vfo_after_10s{tag}", seconds=8, mic=mic)
        r.shot(f"ch36_t3_vfo_after_10s_after{tag}")
        p = r.pub()
        check(p["recent_mode"] == 0 and p["key_how"] == 1 and p["key_mode"] == 1 and p["key_frank"] == 1, f"(e) {p}")
        dmr_clean(decode(raw), "(e)", 3125001, 91)
        timing(r, "(e)")
        # (i) on VFO, a D-STAR call heard (N0TEST), PTT within 10 s -> stock D-STAR
        r.call(dstar, seconds=os.path.getsize(dstar) / 2 / 48000.0 / max(rate, 0.1) + 2)
        r.shot(f"ch36_t3_dstar_heard{tag}")
        r.squelch(False)
        p = r.pub()
        check(p["recent_mode"] == 6, f"(i) D-STAR heard recently: {p}")
        raw = r.transmit(f"ch36_t3_vfo_dstar_stock{tag}", seconds=8, mic=mic)
        r.shot(f"ch36_t3_vfo_dstar_stock_after{tag}")
        p = r.pub()
        check(p["key_mode"] == 0 and p["key_how"] == 0 and p["key_frank"] == 0, f"(i) {p}")
        out = decode(raw)
        check(any("header:" in l and "RPT1 'DMR2C1" in l and "CRC ok" in l for l in out.splitlines()),
              "(i) stock D-STAR went out")
        # (j) a garbage runtime byte (0xFE) under a valid "FVA1" header: only bit 0 counts (memory: the route)
        r.poke(ARM_RT, b"\xfe\xff")
        time.sleep(settle(rate))
        p = r.pub()
        check(p["arm_present"] == 1 and p["arm_rt"] == 0xFE, f"(j) rt 0xFE seen: {p}")
        raw = r.transmit(f"ch36_t3_rt_garbage{tag}", seconds=8, mic=mic)
        r.shot(f"ch36_t3_rt_garbage_after{tag}")
        p = r.pub()
        check(p["key_how"] == 1 and p["key_mode"] == 1 and p["key_frank"] == 1, f"(j) the route, no other mode: {p}")
        # memory, not the VFO: (i)'s D-STAR call may still be "recent" (10 s DSP time is over a minute here), and on
        # the VFO that rightly means stock. On memory the route always counts, so (f) and (k) test the settings only.
        r.poke(ARM_RT, b"\x00\x00")
        # (f) a bad extension -> no TG from the menu: DMR needs a TG (UR CQCQCQ)
        r.poke(SET_EXT + 5, b"\x55")
        time.sleep(settle(rate))
        p = r.pub()
        check(p["ext_ok"] == 0, f"(f) bad extension seen: {p}")
        raw = r.transmit(f"ch36_t3_bad_ext{tag}", seconds=6, mic=mic)
        r.shot(f"ch36_t3_bad_ext_after{tag}")
        p = r.pub()
        check(p["ext_ok"] == 0 and p["key_need"] == 2 and p["key_frank"] == 0, f"(f) {p}")
        out = decode(raw)
        check(any("header:" in l and "RPT1 'DMR2C1" in l for l in out.splitlines()), "(f) stock D-STAR went out")
        # (k) a bad v1 block poked just before PTT: key-up reads it fresh -> transmit off, stock D-STAR
        r.poke(SET_EXT, ext_bytes(dmr_tg=(91, True)))
        time.sleep(settle(rate))
        p = r.pub()
        check(p["tx"] == 1 and p["ext_ok"] == 1 and p["set_state"] == 1, f"(k) good settings first: {p}")
        bad = bytearray(v1_bytes(3125001))
        bad[9] ^= 1
        sr = map_addr("fv_stat") + 4 * FV_STAT_KEYS["set_reads"]
        kc = map_addr("fv_kcfg")                         # the key-up's own parse (struct fvp_cfg: state, rx, tx, ...)
        for attempt in range(1, 4):
            t = "" if attempt == 1 else f"_try{attempt}"
            k0, n0 = r.pub()["keyups"], r.u32s(sr, 1)[0]
            r.poke(SET_V1, bytes(bad))
            raw = os.path.join(r.d, f"ch36_t3_bad_v1_fresh{tag}{t}.raw")
            r.audio_out(raw)
            r.audio_in(mic)
            r.ptt(True)
            t0 = time.time()                             # the 0x04 command has reached the DSP: keyups moved
            while r.pub()["keyups"] == k0 and time.time() - t0 < 20:
                time.sleep(0.2)
            n1 = r.u32s(sr, 1)[0]
            ks, krx, ktx = struct.unpack("<3i", r.xp(kc, 12))
            log(f"INFO (k) attempt {attempt}: keyups {k0} -> {r.pub()['keyups']}, idle settings reads {n0} -> {n1}, "
                f"key-up parse state {ks} rx {krx} tx {ktx}")
            time.sleep(3)
            r.shot(f"ch36_t3_bad_v1_fresh{tag}{t}_tx")
            time.sleep(3)
            r.ptt(False)
            time.sleep(8)
            r.shot(f"ch36_t3_bad_v1_fresh_after{tag}{t}")
            if n1 == n0:
                break
            log(f"INFO (k) an idle read fell between the poke and the key-up: again with the good block first")
            r.poke(SET_V1, v1_bytes(3125001))
            time.sleep(settle(rate))
        check(n1 == n0, f"(k) no idle settings read across the key-up: {n0} -> {n1}")
        check(ks == 2 and ktx == 0, f"(k) the key-up's own read: state {ks} (2 = bad check), tx {ktx}")
        p = r.pub()
        check(p["key_frank"] == 0 and p["key_mode"] == 0, f"(k) bad v1 at key-up: transmit off: {p}")
        check(p["tx"] == 0 and p["set_state"] == 2, f"(k) idle read shows it too: {p}")
        out = decode(raw)
        check(any("header:" in l and "RPT1 'DMR2C1" in l for l in out.splitlines()), "(k) stock D-STAR went out")
        check(p["seq"] % 2 == 0, f"fv_pub seq even after the run: {p['seq']}")
        st = r.fv_stat(96)
        log(f"INFO fv_stat blocks {st[1]} set_reads {st[67]} gate_frank/stock/revert {st[76:79]} "
            f"ch_how/need/recent/rt {st[82:86]} ext_ok {st[86]} arm_present {st[87]} pub_seq {st[88]} "
            f"t4_01 {st[50]} t4_after_tx/other {st[62]}/{st[89]}")
        log(f"INFO timing: in24_lost {st[9]} vq_lost {st[10]} held_blk {st[49]} work_calls {st[6]} idle_calls {st[5]}")
    finally:
        r.stop()


def rx_session(tag):
    # (g) the receive-only image: tx = 0 in pub
    rx = Radio(os.path.join(FV, "build", "emu", "b3rx" + tag), os.path.join(FV, "build", "emu", "flash.dsprx.bin"))
    rx.start()
    try:
        rx.power_on()
        rx.shot(f"ch36_t3_rxonly_boot{tag}")
        p = rx.pub()
        check(p["ok"] and p["tx"] == 0, f"(g) rx-only image: {p}")
    finally:
        rx.stop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--randram")
    ap.add_argument("--only", choices=("main", "rx"))
    ap.add_argument("--suffix", default="", help="added to every screenshot name (screenshots are never overwritten)")
    a = ap.parse_args()
    tag = (f"_rand{a.randram}" if a.randram else "") + a.suffix
    if a.only != "rx":
        main_session(tag, a.randram, mic48())
    if a.only != "main":
        rx_session(tag)
    print("b_dsp: " + ("ALL PASS" if not fails else f"{len(fails)} FAILED"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
