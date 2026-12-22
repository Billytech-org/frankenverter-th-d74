#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""Interleave the modem and the radio inside ONE rtl_sdr run, to separate a real frequency error from dongle drift.

    iqdrift.py <name> [gain]

Every carrier this dongle reports sits near -29 kHz, so its crystal is ~65 ppm off: a generic RTL2832U with no
TCXO. Such a dongle drifts most in the first minute after tuning, which is exactly where iqcal.py put its bursts -
so a modem burst at t=5 s and a radio burst at t=38 s can differ by kHz with neither transmitter having moved.

The cure is beam switching: alternate modem / radio / modem / radio inside one capture, after a long settle. If the
modem-to-radio difference is the same at the start and the end, it is a real frequency error. If it slides with
time, it is the dongle. The radio is keyed in FM (MD 0,0) because an unmodulated carrier is the most precise thing
to measure - and note that visiting FM CLEARS Frank's locked mode, so this tool deliberately keeps Frank out of it.
"""
import os, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fkcat

NAME = sys.argv[1]
GAIN = sys.argv[2] if len(sys.argv) > 2 else "20.7"
FS, FREQ = 250000, 446550000
SETTLE = 20.0          # let the tuner warm before the first burst
BURST  = 8.0
SPACING = 16.0
ROUNDS = 3
CAP = SETTLE + ROUNDS*2*SPACING + 8.0

import fvbench  # noqa: E402  hosts, keys and ports come from the environment (tools/fvbench.py)
H = fvbench.hotspot_ssh(20)
P = fvbench.CAT_PORT
REMOTE = f"/home/pi-star/{NAME}.iq"

def hot(c, t=300):
    return subprocess.run(H + [c], capture_output=True, text=True, timeout=t)

n = int(FS * CAP)
print(f"capture {CAP:.0f}s @ {FS} S/s {FREQ/1e6:.4f} MHz gain {GAIN} -> {REMOTE} ({n*2/1e6:.0f} MB)", flush=True)
print(f"settle {SETTLE:.0f}s then {ROUNDS} rounds of [modem, radio-FM] every {SPACING:.0f}s", flush=True)
cap = subprocess.Popen(H + [f"rtl_sdr -f {FREQ} -s {FS} -g {GAIN} -n {n} {REMOTE} 2>&1"],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
t0 = time.time()
def at(t, what):
    w = t - (time.time() - t0)
    if w > 0: time.sleep(w)
    print(f"  t={time.time()-t0:6.1f}s  {what}", flush=True)

r = fkcat.Radio(P, timeout=2.0)
try:
    print("  MD 0,0 (FM): " + str(r.ask("MD 0,0", tries=2)), flush=True)
    slot = SETTLE
    for k in range(ROUNDS):
        at(slot, f"round {k+1} MODEM")
        hot("cd /home/pi-star && nohup timeout 20 python3 ysf_send.py probe8s.ysf N0CALL ALL 1 0 "
            ">/dev/null 2>&1 & sleep 1", t=30)
        slot += SPACING
        at(slot, f"round {k+1} RADIO (FM carrier)")
        r.ask("FK A", tries=2); r.ask("FK T", want="FK T", tries=2)
        ks = time.time()
        while time.time() - ks < BURST:
            time.sleep(0.3); r.ask("FK K", tries=1)
        r.ask("FK R", tries=2)
        print(f"      released after {time.time()-ks:.1f}s", flush=True)
        slot += SPACING
finally:
    # back to DV. Leaving the radio in FM disables Frank's receive path, so it stops hearing the hotspot and its
    # mode can no longer be re-established - which looks exactly like "Frank will not engage".
    try: print("  MD 0,1 restore: " + str(r.ask("MD 0,1", tries=3)), flush=True)
    except Exception: pass
    r.close()

out = cap.communicate(timeout=400)[0]
print("  rtl_sdr: " + (out or "").strip().replace("\n", " | ")[-120:], flush=True)
local = f"/tmp/claude-1027/s/778441678493/scratchpad/{NAME}.iq"
subprocess.run(fvbench.hotspot_scp(REMOTE, local), check=True, capture_output=True, timeout=900)
hot(f"rm -f {REMOTE}")
print(f"local: {local} {os.path.getsize(local)} bytes", flush=True)
