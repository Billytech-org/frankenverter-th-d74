#!/usr/bin/env python3
"""Task 11: every gate of part B, on the final images, in one command.

Most gates are a task's own script run again against the final build - those rows are started as
subprocesses, one at a time, so each stops its own QEMU before the next starts. The rest are rows no
script covers (the APRS beacon against a Frank lock, the card round trip, Menu 999, the pop-up's own
timer, the DSP watch); they run here, each in its own session.

    tests/emu/b_gates.py                     every gate, in order
    tests/emu/b_gates.py --only 3c,B7        only those gates
    tests/emu/b_gates.py --list              what would run
    tests/emu/b_gates.py --skip-long         leave out the four slowest script rows
    tests/emu/b_gates.py --tag t12           name this run's screenshots _t12 instead of _t11

Every row writes build/emu/gates/<gate>.log and a line into build/emu/gates/summary.json as it ends,
so a run that is interrupted still says what passed.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from bemu import Radio, FV, TH, SET_V1, SET_EXT, mic48          # noqa: E402
import b_gate                                                     # noqa: E402
import b_menu                                                     # noqa: E402
import frankcfg                                                   # noqa: E402

PY = sys.executable
OUT = os.path.join(FV, "build", "emu", "gates")
IMAGES = {name: os.path.join(FV, "build", "emu", f"flash.{name}.bin") for name in ("b", "brx", "armonly", "dsp")}
STOCK = os.path.join(TH, "emu", "build", "flash.k.bin")
ST = os.path.join(FV, "build", "st")
YSF, DSTAR = os.path.join(ST, "YSF_air.pcm"), os.path.join(ST, "dstar_n0test.pcm")
rows = []                                                         # (gate, ok, note)


def log(*a):
    print(*a, flush=True)


def record(gate, ok, note=""):
    rows.append({"gate": gate, "ok": bool(ok), "note": note})
    log(f"{'PASS' if ok else 'FAIL'} gate {gate}: {note}")
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "summary.json"), "w") as f:
        json.dump(rows, f, indent=1)


def check(gate, cond, note):
    record(gate, cond, note)
    return bool(cond)


# ------------------------------------------------------------------------------------------- script rows
def run_script(gate, argv, note):
    """One task script against the final build; it passes when the script exits 0."""
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, gate.replace("/", "_") + ".log")
    t0 = time.time()
    log(f"--- gate {gate}: {' '.join(argv)}")
    with open(path, "w") as f:
        rc = subprocess.run([PY] + argv, cwd=FV, stdout=f, stderr=subprocess.STDOUT).returncode
    text = open(path, errors="replace").read()
    npass, nfail = text.count("\nPASS "), text.count("\nFAIL ")
    why = ""
    if "exists; not overwriting" in text:                      # a picture of an earlier run is still on disk:
        why = " NAME CLASH, not a result: "                    # the suite died at its first screenshot, so it
        why += text.rsplit("bemu: ", 1)[-1].strip().split("\n")[0]   # reached no check at all
    record(gate, rc == 0, f"{note} [{npass} PASS, {nfail} FAIL, {time.time() - t0:.0f} s, {path}]{why}")


SCRIPTS = [
    ("1a", ["tests/emu/b_skeleton.py", "--tag", "t11"], "boot, ARM header, epoch, channel hook"),
    ("1b", ["tests/emu/b_skeleton.py", "--randram", "0xC0FFEE14", "--tag", "t11"], "boot with random RAM"),
    ("1c", ["tests/emu/b_skeleton.py", "--randram", "0x5EED0038", "--tag", "t11"], "boot with random RAM (2)"),
    ("2", ["tests/emu/b_skeleton.py", "--warm", "--tag", "t11"], "warm reset mid-session"),
    ("A-T10", ["tests/emu/b_skeleton.py", "--swrst", "--tag", "t11"], "audit T10: SWRST starts a new epoch"),
    ("3-6", ["tests/emu/b_dsp.py", "--suffix", "_t11"], "FM, stock D-STAR, auto-match, release (rows a-s)"),
    ("B1", ["tests/emu/b_gate.py", "--suffix", "_t11"], "headers and gates (H0-H13, G0-G15, audit T8 / T12)"),
    ("A-T3", ["tests/emu/b_picker.py", "--suffix", "_t11"], "picker rows P1-P17 (stock picker pixel-identical)"),
    ("A-T4", ["tests/emu/b_menu.py", "--suffix", "_t11"], "menu rows M1-M22 (stock items pixel-identical, B13 / B14)"),
    ("BT", ["tests/emu/b_table.py", "--suffix", "_t11"], "the behaviour table (T1-T13)"),
    ("BG1", ["tests/emu/b_badge.py", "--suffix", "_t11"], "badge rows K1-K18"),
    ("BG2", ["tests/emu/b_badge.py", "--randram", "0xC0FFEE27", "--suffix", "_t11"], "badge after a random-RAM boot"),
    ("BG3a", ["tests/emu/b_badge.py", "--image", "brx", "--suffix", "_t11"], "badge on the RX-only image (outlines)"),
    ("BG3b", ["tests/emu/b_badge.py", "--image", "armonly", "--suffix", "_t11"], "badge with the stock DSP"),
    ("A-T1", ["tests/emu/b_cpsr.py", "--flash", IMAGES["b"], "--tag", "t11", "--prefix", "ch36_t11_cpsr"],
     "audit T1: every hook site runs in System or Supervisor; stack margins"),
    ("A-T15a", ["tests/emu/b_picker.py", "--randram", "0xC0FFEE25", "--suffix", "_t11"], "audit T15: picker, random RAM"),
    ("A-T15b", ["tests/emu/b_menu.py", "--randram", "0x5EED0045", "--suffix", "_t11"], "audit T15: menu, random RAM"),
    # Added 2026-12-16. TX-IDLE is the regression guard for the fault that cost the whole on-air transmit
    # battery that day: the radio transmitted once and then decoded nothing in any mode, because tx_state
    # stuck at FV_TX_VOICE and dsp/hook/fv_hook.c:535 feeds the receivers only while it is IDLE. The gate
    # keys over CAT, releases, and then checks the radio can still HEAR - which is the half that was missed.
    ("TX-IDLE", ["tests/emu/b_txstuck.py", "--mode", "p25", "--suffix", "_t11"],
     "the transmitter returns to idle after a CAT release, and the radio still hears afterwards"),
    ("AUD", ["tests/emu/b_audio.py", "--suffix", "_t11"],
     "audio in and audio out per mode: speaker and modulation recorded, breaks measured against the host vocoder"),
    # Added 2026-12-17. The owner's radio runs Menu 906 = White, where Frank's hardcoded white ink was
    # invisible; CW-STAY measures the drawn line on the PANEL under both background colours, which is the
    # only way that class of fault shows up at all.
    ("CW-STAY", ["tests/emu/b_cwstay.py", "--suffix", "_t11"],
     "the decoded CW line: how long it holds, what scrolls off, and that it is visible on both backgrounds"),
    ("DEST", ["tests/emu/b_dest.py", "--suffix", "_t11"],
     "the destination list: every row draws, scrolls, writes its mode's destination and reopens on it"),
    # Added 2026-12-17 to the owner's question "can you not give yourself keypresses to test like the user
    # would". He is right that navigation is the better test, and until FK Y it existed only in the emulator.
    ("CAT-UI", ["tests/emu/b_catui.py", "--suffix", "_t11"],
     "the panel read over CAT, and keys injected over CAT doing what the key matrix does"),
    # Added 2026-12-17, after the owner found on the air that the MODE key would not leave DMR. b_mode.py
    # already measured the whole cycle and would have failed on press 3 of its first lap - it was simply
    # never in this list, so the destination rows broke it and nothing said so. A gate that is not in the
    # gate list is a gate that passed once.
    ("MODE", ["tests/emu/b_mode.py", "--suffix", "_t11"],
     "band A's MODE cycle: FM -> DR -> DV at Auto -> the five Frank modes -> FM, twice, and band B's own"),
    # Added 2026-12-19 with the favourites and the grouped DMR rows. --skip-card until the emulator's Menu 800
    # save stops ending in a firmware SWRST (it does on the unchanged image too: docs/LESSONS.md, same date).
    ("DESTFAV", ["tests/emu/b_destfav.py", "--suffix", "_t11", "--skip-card"],
     "favourites in the store (unused-range proof, USB write, Black/White, picks, garbage, power cycle, reset) "
     "and the grouped DMR rows"),
]
LONG = {"3-6", "B1", "A-T4", "A-T15b", "AUD", "CW-STAY", "MODE", "DESTFAV"}


# ------------------------------------------------------------------------------------------- local rows
def radio(name, image="b", **kw):
    return Radio(os.path.join(FV, "build", "emu", "g11_" + name), IMAGES[image], **kw)


def settings_poke(r, dmr_id=3112345, tg=91):
    """Frank settings without typing them: v1 and the extension, sealed (frankcfg)."""
    v1 = frankcfg.build(True, True, 2, 0, dmr_id)
    e = frankcfg.ext_defaults()
    e = frankcfg.seal_ext(bytearray(e))
    r.poke(SET_V1, bytes(v1))
    r.poke(SET_EXT, bytes(e))
    return bytes(v1), bytes(e)


def mod_rms(raw, channel=1):
    """RMS of one channel of a capture (s32le, four channels at 48 kHz)."""
    import numpy as np
    x = np.fromfile(raw, dtype="<i4")
    x = x[: len(x) // 4 * 4].reshape(-1, 4)[:, channel].astype(float)
    return float(np.sqrt((x * x).mean())) if len(x) else 0.0


def gate_3c():
    """Band B FM transmits normally while band A holds a Frank lock (T1 S1, the b-arm fix)."""
    r = radio("3c")
    r.start()
    try:
        r.power_on()
        settings_poke(r)
        r.keys("MODE")                                            # band A: FM -> DV
        time.sleep(6)
        b_gate.hear(r, YSF, wait=25)                              # a YSF call: the lock is set
        p = r.pub()
        check("3c", p["lock_mode"] == 4, f"band A locked to YSF after the call: {p}")
        r.keys("AB")                                              # control band -> B
        time.sleep(3)
        r.shot("ch36_t11_3c_band_b")
        raw = r.transmit("ch36_t11_3c_fm_tx", seconds=8, mic=mic48(), tail=4)
        rms = mod_rms(raw)
        quiet = radio_quiet_level()
        check("3c", rms > 4 * quiet, f"band B FM modulation carries the microphone: rms {rms:.0f} (quiet {quiet:.0f})")
        check("3c", r.pub()["lock_mode"] == 4, "the band A lock survives band B's transmission")
    finally:
        r.stop()


_quiet = [None]


def radio_quiet_level():
    """A capture with no microphone, for comparison (measured once per run)."""
    if _quiet[0] is None:
        r = radio("quiet")
        r.start()
        try:
            r.power_on()
            raw = r.transmit("ch36_t11_quiet_fm_tx", seconds=6, tail=3)
            _quiet[0] = mod_rms(raw)
        finally:
            r.stop()
    return _quiet[0]


def gate_b7():
    """B7: Menu 800 writes the settings to the card and Menu 810 reads them back, Frank's own bytes included."""
    r = radio("b7")
    r.start()
    try:
        r.power_on()
        v1, e = settings_poke(r, dmr_id=3112345, tg=91)
        b_menu.menu(r, "8", "0", "0", shot="ch36_t11_b7_m800")    # save to the card
        r.keys("ENT")
        time.sleep(4)
        r.shot("ch36_t11_b7_m800_confirm")
        r.keys("ENT")
        time.sleep(25)                                            # the write takes about 12 radio seconds
        r.shot("ch36_t11_b7_m800_done")
        # "Saving the Data is completed" is an information dialog with an OK label at the bottom right, and
        # neither MENU nor ENT clears it: leave_menu() only presses MENU, so on 2026-12-11 the radio sat on
        # that dialog for the rest of the row - the 810 screenshots are three photographs of it - and every
        # key meant for Menu 810 went nowhere. A key sweep on 2026-12-11 (short press of all 17 keys, then
        # long) measured the answer at the third try: **OK is a short [A/B]**, and the radio goes straight to
        # the main screen. That is the same shape as the text editor's Back and Clear labels, which are
        # presses of ordinary keys rather than softkeys of their own (docs/LESSONS.md, the Menu 500 entry).
        r.keys("AB")
        time.sleep(3)
        r.shot("ch36_t11_b7_m800_dismissed")
        check("B7", b_menu.screen(r) == 0,
              f"the save dialog is dismissed and the menu is closed: screen {b_menu.screen(r):#x}")
        card = os.path.join(r.d, "card.img")
        names = subprocess.run(["7z", "l", card], capture_output=True, text=True).stdout
        d74 = re.findall(r"(\S+\.d74)", names)
        check("B7", bool(d74), f"the radio wrote a configuration file to the card: {d74}")
        if d74:
            subprocess.run(["7z", "e", "-y", "-o" + os.path.join(r.d, "card"), card, d74[-1]],
                           capture_output=True, text=True)
            path = os.path.join(r.d, "card", os.path.basename(d74[-1]))
            blob = open(path, "rb").read()
            off = 0x100 + 0xFF0                                   # header + the v1 record's store offset
            check("B7", blob[off:off + 16] == v1, f"the file carries Frank's settings: {blob[off:off + 16].hex()}")
        # wipe *both* blocks, so neither check can pass because its bytes were never touched
        r.poke(SET_V1, b"\xff" * 16)
        r.poke(SET_EXT, b"\xee" * 80)
        # "the screen is not the main screen" was a check that could not fail while the radio was parked on a
        # dialog, which is how the old row reported a restore that never ran. Menu 810 is a different item of
        # the same group, so the live menu index has to have moved as well.
        idx800 = int.from_bytes(r.xp(b_menu.MENU_IDX, 2), "little")
        b_menu.menu(r, "8", "1", "0", shot="ch36_t11_b7_m810")
        idx810 = int.from_bytes(r.xp(b_menu.MENU_IDX, 2), "little")
        # Menu 810 does not stop on a menu page: it opens the card's file list, screen 0x4D (measured
        # 2026-12-11; a dialog reads 0x7, which is why "not the main screen" could not fail).
        check("B7", b_menu.screen(r) == 0x4D and idx810 != idx800,
              f"Menu 810 opened the card's file list, off the item Menu 800 left behind: screen "
              f"{b_menu.screen(r):#x}, menu index {idx800} -> {idx810}")
        r.keys("ENT")
        time.sleep(4)
        r.shot("ch36_t11_b7_m810_pick")
        r.keys("ENT")
        time.sleep(30)
        r.shot("ch36_t11_b7_m810_done")
        r.keys("AB")                                              # the load ends on the same kind of dialog
        time.sleep(3)
        r.shot("ch36_t11_b7_m810_dismissed")
        v1b, eb = r.settings()
        check("B7", bytes(v1b) == v1, f"Menu 810 restored Frank's settings: {bytes(v1b).hex()}")
        check("B7", bytes(eb)[:24] == e[:24], f"Menu 810 restored the Frank extension: {bytes(eb)[:24].hex()}")
    finally:
        r.stop()


def gate_at7():
    """Audit T7: a Full Reset from Menu 999 with Frank values in the store."""
    r = radio("at7")
    r.start()
    try:
        r.power_on()
        settings_poke(r)
        time.sleep(2)
        b_menu.menu(r, "9", "9", "9", shot="ch36_t11_at7_m999")
        r.keys("DOWN")                                            # Full Reset is the second entry
        time.sleep(1.5)
        r.shot("ch36_t11_at7_full_select")
        r.keys("ENT")
        time.sleep(3)
        r.shot("ch36_t11_at7_confirm")
        r.keys("ENT")
        time.sleep(40)
        r.shot("ch36_t11_at7_after")
        flash = os.path.join(r.d, "flash.bin")
        r.cmd("pmemsave 0xC0C00000 0x50000 store.bin")          # relative: QEMU runs in the run dir
        store = open(os.path.join(r.d, "store.bin"), "rb").read()
        blk = store[0xFA0:0x1000]
        state = "erased" if blk == b"\xff" * len(blk) else "kept"
        log(f"INFO A-T7 full reset: 0xFA0-0xFFF {state} ({blk[:16].hex()})")
        check("A-T7", r.pub()["ok"], f"the radio boots after a full reset; 0xFA0-0xFFF {state}")
        b_menu.menu(r, "6", "5", "0", shot="ch36_t11_at7_650_after")
        check("A-T7", b_menu.screen(r) != 0, "Menu 650 still opens after the reset")
        record("A-T7", True, f"full reset: 0xFA0-0xFFF {state} (flash {flash})")
    finally:
        r.stop()


def screen_fp(r, n=[0]):
    """A fingerprint of the picture below the status bar, straight out of the framebuffer.

    A screenshot cannot be used to watch something short-lived: `shot` refuses to overwrite, so a poll would
    need a new file name every frame, and `shot` is slow enough to miss the thing it is looking for anyway.
    This reads rows 15-179 of the RGB565 buffer (0xC22C7818, stride 480) with pmemsave, so the clock in the
    status bar does not count as a change."""
    n[0] += 1
    name = f"fb{n[0]}.bin"
    r.cmd(f"pmemsave 0x{0xC22C7818 + 15 * 480:X} 0x{(180 - 15) * 480:X} {name}")
    return hashlib.sha256(open(os.path.join(r.d, name), "rb").read()).hexdigest()[:16]


def gate_at9():
    """Audit T9: the Frank pop-up clears itself, and the picker's warning is what raises it.

    The pop-up is a status line the radio puts up and takes down again by its own timer - about 0x14 ticks -
    and on 2026-12-11 a screenshot taken a second after the key had already missed it, so the row compared two
    identical main screens and reported that the pop-up had never cleared. It is watched now rather than
    sampled: the framebuffer below the status bar is fingerprinted every 0.3 s from the moment of the key, and
    the row says when the picture changed and when it came back."""
    r = radio("at9")
    r.start()
    try:
        r.power_on()
        r.poke(SET_V1, b"\xff" * 16)                              # no DMR ID: picking DMR must warn
        r.keys("MODE")
        time.sleep(6)
        a0 = r.astat()
        r.keys("F", "MHZ", gap=1.5)                               # the Frank list
        time.sleep(3)
        r.shot("ch36_t11_at9_list")
        r.keys("DOWN", "ENT", gap=1.5)                            # DMR
        frames, t0 = [], time.time()
        while time.time() - t0 < 30:
            frames.append((round(time.time() - t0, 1), screen_fp(r)))
            time.sleep(0.3)
        r.shot("ch36_t11_at9_cleared")
        a1 = r.astat()
        check("A-T9", a1["pp_calls"] > a0["pp_calls"],
              f"the pop-up was raised: pp_calls {a0['pp_calls']} -> {a1['pp_calls']}")
        last = frames[-1][1]                                       # the settled main screen
        shown = [t for t, f in frames if f != last]
        log(f"INFO A-T9 {len(frames)} frames in 30 s wall; {len(shown)} differ from the settled screen"
            f"{'' if not shown else f', {shown[0]} s to {shown[-1]} s after the key'}; text {r.fv_shown()!r}")
        check("A-T9", bool(shown), "the pop-up reached the screen at all")
        check("A-T9", frames[-1][1] == last and (not shown or shown[-1] < 25),
              "the pop-up takes itself off the screen without a key press")
    finally:
        r.stop()


def gate_at11():
    """Audit T11 / D1: the stock DSP never touches Frank's own DDR window, and the epoch line is ARM-only."""
    out = {}
    for image in ("armonly", "b"):
        r = radio("at11_" + image, image=image)
        r.start()
        try:
            r.power_on()
            r.cmd("qom-set /machine/dsp watch C2025A90+7A570")
            r.keys("MODE")
            time.sleep(6)
            b_gate.hear(r, DSTAR, wait=20)                        # receive
            r.transmit(f"ch36_t11_at11_{image}_tx", seconds=8, mic=mic48(), tail=4)   # transmit
            time.sleep(3)
            epoch = r.xp(0xC209FF80, 4)
            qemu = open(os.path.join(r.d, "qemu.log"), errors="replace").read()
            # The watch reports once a second whether it saw anything, so most of its lines say
            #     [dsp] watch c2025a90+7a570: 0 (pc, block) pairs this second
            # and counting every line that mentions the watch counted eighteen of those as eighteen accesses
            # (2026-12-11). A line that names a count is a hit only when that count is not zero; a watch line
            # in any other shape is kept, because it is something this parser has not seen.
            hits = []
            for ln in qemu.splitlines():
                if "watch" not in ln or "dsp" not in ln.lower():
                    continue
                m = re.search(r":\s*(\d+)\s*\(pc, block\) pairs", ln)
                if m and int(m[1]) == 0:
                    continue
                hits.append(ln)
            out[image] = (len(hits), bytes(epoch))
            check("A-T11", not hits or image == "b",
                  f"{image}: {len(hits)} DSP accesses in Frank's window" + (f" ({hits[:3]})" if hits else ""))
            if image == "b":
                check("A-T11", bytes(epoch) == b"FVB1", f"the ARM epoch line reads FVB1: {bytes(epoch)!r}")
        finally:
            r.stop()
    log(f"INFO A-T11 {out}")


def gate_at16():
    """Audit T16: an APRS beacon on band B does not clear band A's Frank lock (chapter 38, the tx_other fix).

    **This row does not raise a beacon yet, and says so.** It pressed `[6]` alone, which is not the beacon key -
    `F` + `[6BCN]` is (chapter 34's F-key table) - and even that is refused while APRS is off, which it is in a
    freshly built image: APRS needs the call sign in Menu 500, a data band in Menu 506, Manual in Menu 510, a
    position in Menu 401, and `F` + `[5LIST]` to switch it on (chapter 38, section 4). Until that setup is
    scripted the capture is silent, and a row whose beacon never left the radio cannot say anything about what
    a beacon does to the lock. The lock checks below are real; the beacon check reports the gap rather than
    passing on an empty recording."""
    r = radio("at16")
    r.start()
    try:
        r.power_on()
        settings_poke(r)
        r.keys("MODE")                                            # band A DV
        time.sleep(6)
        b_gate.hear(r, YSF, wait=25)
        s0 = r.fv_stat()
        p0 = r.pub()
        check("A-T16", p0["lock_mode"] == 4, f"band A is locked to YSF: {p0}")
        raw = os.path.join(r.d, "aprs.raw")
        r.audio_out(raw)
        r.keys("F", "6", gap=1.5)                                 # F + [6BCN]: send one position beacon
        time.sleep(20)
        r.shot("ch36_t11_at16_beacon")
        p1, s1 = r.pub(), r.fv_stat()
        check("A-T16", p1["lock_mode"] == 4, f"the key press left the lock alone: {p1}")
        aprs = subprocess.run([PY, os.path.join(TH, "emu", "aprs_rx.py"), raw],
                              capture_output=True, text=True).stdout
        sent = ">" in aprs
        quiet = "peak 0.0000" in aprs
        from bemu import FV_STAT_KEYS as K
        log(f"INFO A-T16 aprs_rx: {aprs.splitlines()[:2]}; t4_after_other "
            f"{s0[K['t4_after_other']]} -> {s1[K['t4_after_other']]}")
        if quiet and not sent:
            check("A-T16", False, "NOT EXERCISED: no beacon left the radio (the recording is silent). "
                                  "F + [6BCN] is refused while APRS is off; the Menu 500 / 506 / 510 / 401 "
                                  "set-up of chapter 38 section 4 has still to be scripted here")
        else:
            check("A-T16", sent, f"the beacon decodes off the modulation: {aprs.splitlines()[:2]}")
            check("A-T16", s1[K["t4_after_other"]] >= 1 and s1[K["lock_mode"]] == s0[K["lock_mode"]],
                  f"the module counted the beacon as another band's transmission: "
                  f"t4_after_other {s0[K['t4_after_other']]} -> {s1[K['t4_after_other']]}")
        out, h, hr, d, rl = b_gate.ptt(r, "ch36_t11_at16_after", seconds=8, mic=mic48())
        check("A-T16", "YSF" in out or (h and h["rpt2"].strip() == "FRANK  G"),
              "the next transmission on band A is still YSF")
    finally:
        r.stop()


LOCAL = [("3c", gate_3c), ("B7", gate_b7), ("A-T7", gate_at7), ("A-T9", gate_at9),
         ("A-T11", gate_at11), ("A-T16", gate_at16)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="comma-separated gate names")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--skip-long", action="store_true")
    ap.add_argument("--tag", default="t11",
                    help="what this run's screenshots are named (default t11). The suites refuse to overwrite a "
                         "picture, so a second run with the same tag dies on its first screenshot with no checks "
                         "at all (0 PASS, 0 FAIL): give a new tag, or move the last run's pictures aside.")
    a = ap.parse_args()
    want = set(a.only.split(",")) if a.only else None
    if not a.list:
        # Fail now, not five rows in. bemu.shot refuses to overwrite a picture a chapter may cite, so a re-run
        # with a tag already on disk dies at its first screenshot with no checks run at all (0 PASS, 0 FAIL).
        # The tag is not always a suffix - transmit() appends _tx to it - so this looks for it anywhere.
        import glob as _glob
        from bemu import IMG
        # A montage built for the chapter (ch36_sheet_*) is not a test output and no suite will try to write
        # it, so it must not make a run look like a re-run.
        clash = sorted(f for f in _glob.glob(os.path.join(IMG, f"*{a.tag}*.png"))
                       if not os.path.basename(f).startswith("ch36_sheet_"))
        if clash:
            log(f"b_gates: {len(clash)} pictures already carry the tag {a.tag!r}, the first being "
                f"{os.path.basename(clash[0])}.")
            if want is None:                                   # a full run writes all of them: this is a clash
                log("         Give --tag a new name, or move those aside; the suites refuse to overwrite a "
                    "picture and would die on the first one.")
                return 2
            log("         --only was given, so this is taken as a resumed run: the rows asked for must not be "
                "among the ones that wrote them.")
    plan = [(g, "script", [x.replace("t11", a.tag) for x in argv], note) for g, argv, note in SCRIPTS] \
        + [(g, "local", fn, "") for g, fn in LOCAL]
    plan = [p for p in plan if (want is None or p[0] in want) and not (a.skip_long and p[0] in LONG)]
    if a.list:
        for g, kind, _, note in plan:
            log(f"{g:8s} {kind:7s} {note}")
        return 0
    os.makedirs(OUT, exist_ok=True)
    for gate, kind, what, note in plan:
        t0 = time.time()
        try:
            if kind == "script":
                run_script(gate, what, note)
            else:
                log(f"--- gate {gate} (in this process)")
                what()
        except SystemExit as e:
            record(gate, False, f"stopped: {e}")
        except Exception as e:                                     # a broken row must not end the run
            record(gate, False, f"{type(e).__name__}: {e}")
        log(f"--- gate {gate} done in {time.time() - t0:.0f} s")
    bad = [r for r in rows if not r["ok"]]
    log("b_gates: " + ("ALL PASS" if not bad else f"{len(bad)} FAILED: " + ", ".join(r["gate"] for r in bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
