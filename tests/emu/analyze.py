#!/usr/bin/env python3
"""Summarise an emulator run (TH-D74 QEMU), or decode one capture (written for the T1 gate, 2026-12-10).
    analyze.py RUNDIR          run.log (hmp_run.py) or qemu.log (hmp_session.py) and every *.raw capture in RUNDIR
    analyze.py CAPTURE.raw     only the decodes of that capture
Prints: resets, fv_stat dumps (module counters), DSP/ARM message timeline for transmit (type 2) and band reports,
speaker gate and sub-MPU lines, and decodes of every capture: D-STAR (TH-D74 emu/dstar_rx.py), YSF (ysf_demod.py +
build/emu/ysf_frames, `make emu-dsp`), DMR / any Frank mode (build/fv_host rx on the negated modulation).
Captures are the DSP device's audio-out files: s32le, 4 channels at 48 kHz, channel 1 = the modulation.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander"""
import os, re, struct, subprocess, sys
from pathlib import Path
import numpy as np

T = Path(__file__).resolve().parent
FV = T.parents[1]
TH = Path(os.environ.get("TH", os.environ.get("TH_D74", "../TH-D74")))
FV_HOST = FV / "build" / "fv_host"
YSF_FRAMES = FV / "build" / "emu" / "ysf_frames"
MODES = ["none", "DMR", "P25", "NXDN", "YSF", "M17", "DSTAR"]
R = Path(sys.argv[1])
ONE = R.is_file()
log = [] if ONE else next(((R / n).read_text(errors="replace").splitlines() for n in ("run.log", "qemu.log")
                           if (R / n).exists()), [])

print(f"== {R.name}")
if (not ONE) and (R / "cmdline.txt").exists():
    print("cmdline:", (R / "cmdline.txt").read_text().strip())
resets = [l for l in log if "software reset" in l or "RANDRAM" in l or "reset released" in l]
for l in resets: print("  ", l)
print("firmware software resets:", sum("software reset" in l for l in log))

# fv_stat dumps
words, dumps = [], []
for l in log:
    m = re.match(r"^(c209[0-9a-f]{4}): ((?:0x[0-9a-f]{8} ?)+)$", l.strip())
    if m:
        words += [int(w, 16) for w in m.group(2).split()]
        if len(words) >= 70:
            dumps.append(words[:70]); words = []
def s(w, i, n): return b"".join(struct.pack("<I", x) for x in w[i:i + n]).split(b"\0")[0].decode("latin1")
print(f"fv_stat dumps: {len(dumps)}")
for k, w in enumerate(dumps):
    print(f"  [{k}] magic {w[0]:08x} inited {w[4]} blocks {w[1]} vframes {w[7]} last_mode {MODES[w[8]] if w[8] < 7 else w[8]} "
          f"heard {s(w,15,3)!r}->{s(w,18,3)!r} src {w[12]} dst {w[13]} pres_calls {w[22]} | tx_cmds {w[39]} tx_last {w[40]:#x} "
          f"tx_mode {MODES[w[41]] if w[41] < 7 else w[41]} held22 {w[42]} rel22 {w[43]} conv_ours {w[46]} tx_voices {w[47]} "
          f"| t4_01 {w[50]} lock {MODES[w[53]] if w[53] < 7 else w[53]} t4_after_tx {w[62]} tx_dst {w[54]} tx_slot {w[55]} "
          f"| set_state {w[64]} set_reads {w[67]} in24_lost {w[9]} vq_lost {w[10]}")

# message timeline (TX related and band A reports), HMP commands interleaved
print("timeline (HMP steps with wall clock; guest-time DSP lines for type 2, type 4 0x00/0x01, A0..A4, gpio, submpu E/G):")
keep = re.compile(r"ARM->DSP type 2 |ARM->DSP type 4 cmd 0x0[01] |DSP->ARM type 4 cmd 0xa[0-4] |speaker|submpu.*(\bE\b|\bG\b|\"0|TX|RX)|software reset|qom-set /machine/gpio|qom-set /machine/ic730|audio-in|system_reset|screendump")
last = None
for l in log:
    if keep.search(l):
        l2 = re.sub(r"\[DSP cycle \d+\] ", "", l)
        if "type 4 cmd 0xa0" in l2 or "type 4 cmd 0xa3" in l2 or "type 4 cmd 0xa4" in l2:
            key = l2.split(" ", 1)[1]
            if key == last: continue
            last = key
        print("  ", l2[:160])

def dec_dstar(raw):
    r = subprocess.run([sys.executable, str(TH / "emu" / "dstar_rx.py"), str(raw)], capture_output=True, text=True)
    return (r.stdout + r.stderr).strip()
def dec_ysf(raw):
    bits = raw.with_suffix(".ysfbits")
    a = subprocess.run([sys.executable, str(T / "ysf_demod.py"), str(raw), str(bits)], capture_output=True, text=True).stdout
    b = subprocess.run([str(YSF_FRAMES), str(bits), "-q"], capture_output=True, text=True).stdout if bits.exists() and bits.stat().st_size else ""
    return (a + b).strip()
def dec_fv(raw):
    x = np.fromfile(raw, "<i4"); x = x[:len(x) // 4 * 4].reshape(-1, 4)[:, 1].astype(float) / 2 ** 31
    if not np.any(np.abs(x) > 1e-4): return "no modulation"
    p = raw.with_suffix(".mod16.pcm"); (np.clip(-x * 32767, -32768, 32767)).astype("<i2").tofile(p)   # negated (ch. 27)
    r = subprocess.run([str(FV_HOST), "-v", "own", "rx", str(p), str(raw.with_suffix(".spk.pcm"))],
                       capture_output=True, text=True)
    return (r.stdout + r.stderr).strip()

for raw in ([R] if ONE else sorted(R.glob("*.raw"))):
    x = np.fromfile(raw, "<i4"); x = x[:len(x) // 4 * 4].reshape(-1, 4).astype(float) / 2 ** 31
    if not len(x): print(f"-- {raw.name}: empty"); continue
    mod = x[:, 1]; spk = x[:, 0]
    act = np.flatnonzero(np.abs(mod) > 1e-4)
    print(f"-- {raw.name}: {len(x)/48000:.2f} s captured; speaker peak {np.abs(spk).max():.4f} FS; modulation peak {np.abs(mod).max():.4f} FS"
          + (f", active {act[0]/48000:.2f}-{act[-1]/48000:.2f} s" if len(act) else ", none"))
    if not len(act): continue
    d = dec_dstar(raw)
    print("   dstar_rx:", "\n     ".join(d.splitlines()[:14]))
    print("   fv_host (negated):", "\n     ".join(dec_fv(raw).splitlines()[-6:]))
    y = dec_ysf(raw)
    if "frames 0" not in y and "frames" in y:
        print("   ysf:", "\n     ".join(y.splitlines()))
