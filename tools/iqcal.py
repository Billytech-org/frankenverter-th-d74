#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""Capture the modem, Frank and the stock FM carrier in ONE rtl_sdr run, so all three share one tuner error.

    iqcal.py <name> [gain]

iqcap.py's docstring already said the SDR's absolute tuner error is unknown and only DIFFERENCES mean anything -
and then every carrier comparison was made across separate iqcap runs. That is invalid: each run restarts rtl_sdr,
which re-tunes the R820T's fractional-N PLL, so each capture carries its own error, and the dongle also drifts with
temperature. Carriers compared 27 minutes apart measured the dongle, not the radio.

This puts all three transmitters inside a single capture:
    burst 1  the modem (YSF seeded over the network)   - the frequency reference, a disciplined TCXO
    burst 2  Frank, in whatever mode is locked/recent  - MD 0,1 (DV)
    burst 3  the radio's own stock unmodulated carrier - MD 0,0 (FM), Frank does not engage
One LO for all three, so burst2-burst3 is Frank's shift relative to the stock radio and burst3-burst1 is the
radio's error relative to the modem. Those two differences are the only numbers this tool claims.
"""
import os, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fkcat

NAME = sys.argv[1]
GAIN = sys.argv[2] if len(sys.argv) > 2 else "20.7"
FS, FREQ = 250000, 446550000
CAP = 54.0
SCHED = {"modem": 5.0, "frank": 21.0, "fm": 37.0}   # seconds into the capture
KEY = 8.0

import fvbench  # noqa: E402  hosts, keys and ports come from the environment (tools/fvbench.py)
H = fvbench.hotspot_ssh(20)
P = fvbench.CAT_PORT
REMOTE = f"/home/pi-star/{NAME}.iq"

def hot(c, t=300):
    return subprocess.run(H + [c], capture_output=True, text=True, timeout=t)

def log(s):
    print(s, flush=True)

n = int(FS * CAP)
log(f"capture {CAP:.0f}s @ {FS} S/s {FREQ/1e6:.4f} MHz gain {GAIN} -> {REMOTE} ({n*2/1e6:.0f} MB)")
log(f"schedule (s into capture): {SCHED}, key {KEY:.0f}s each")
cap = subprocess.Popen(H + [f"rtl_sdr -f {FREQ} -s {FS} -g {GAIN} -n {n} {REMOTE} 2>&1"],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
t0 = time.time()
def at(k):
    w = SCHED[k] - (time.time() - t0)
    if w > 0: time.sleep(w)
    log(f"  t={time.time()-t0:5.1f}s  {k}")

r = fkcat.Radio(P, timeout=2.0)
def key(secs):
    log("    arm:" + str(r.ask("FK A", tries=2)))
    ks = time.time()
    log("    key:" + str(r.ask("FK T", want="FK T", tries=2)))
    while time.time() - ks < secs:
        time.sleep(0.3); r.ask("FK K", tries=1)
    r.ask("FK R", tries=2)
    log(f"    released after {time.time()-ks:.1f}s")

try:
    f = {nm: i for nm, i, _, _ in fkcat.LAYOUT}
    w = r.words(0, fkcat.NWORDS)
    log(f"  lock_mode={w[f['lock_mode']]} ch_recent={w[f['ch_recent']]}")

    at("modem")
    hot(f"cd /home/pi-star && timeout 20 python3 ysf_send.py probe8s.ysf N0CALL ALL 1 0 >/dev/null 2>&1 &", t=30)
    time.sleep(10.0)

    at("frank")
    log("    MD 0,1: " + str(r.ask("MD 0,1", tries=2)))
    time.sleep(1.0)
    key(KEY)
    a = r.words(0, fkcat.NWORDS)
    txm = a[f["tx_mode"]]
    log("    tx_mode=%s tx_voices=%d mod_starve=%d"
        % (fkcat.MODES[txm] if txm < 7 else "?", a[f["tx_voices"]], a[f["mod_starve"]]))

    at("fm")
    log("    MD 0,0: " + str(r.ask("MD 0,0", tries=2)))
    time.sleep(1.0)
    key(KEY)
    a = r.words(0, fkcat.NWORDS)
    txm = a[f["tx_mode"]]
    log("    tx_mode=%s (expect none/unchanged: Frank must NOT engage in FM)"
        % (fkcat.MODES[txm] if txm < 7 else "?"))
    log("    MD 0,1 restore: " + str(r.ask("MD 0,1", tries=2)))
finally:
    r.close()

out = cap.communicate(timeout=300)[0]
log("  rtl_sdr: " + (out or "").strip().replace("\n", " | ")[:200])
local = f"/tmp/claude-1027/s/778441678493/scratchpad/{NAME}.iq"
subprocess.run(fvbench.hotspot_scp(REMOTE, local), check=True, capture_output=True, timeout=900)
hot(f"rm -f {REMOTE}")
log(f"local: {local} {os.path.getsize(local)} bytes")
