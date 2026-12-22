#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""Does a commanded TXOffset actually reach the air, and at what scale? Two modem bursts in ONE rtl_sdr run.

The radio decoded the hotspot perfectly at TXOffset -4900 but not at +2450 (tools/rxsweep.py). Before reading
anything into that asymmetry, the offset has to be shown to reach the air: MMDVMHost reports the commanded
frequency (446550000 + offset) but that is the host's arithmetic, not the modem's output.

m41 forbids absolute carrier centres from this SDR but permits DIFFERENCES inside one capture, where the tuner
error is common-mode. A -4900 Hz step is ten times the method's +-500 Hz error bar, so the difference between two
modem bursts in one run measures it robustly - and incidentally re-measures the "0.737 Hz actual per Hz
commanded" scale, which was derived from a 516 Hz difference comparable to that same error bar and is therefore
not trustworthy.

    txscale.py <nameA> <offA> <offB>
"""
import os, subprocess, sys, time

NAME = sys.argv[1] if len(sys.argv) > 1 else "txscale"
OFF_A = int(sys.argv[2]) if len(sys.argv) > 2 else 0
OFF_B = int(sys.argv[3]) if len(sys.argv) > 3 else -4900
FS, FREQ, GAIN, CAP = 250000, 446550000, "20.7", 76.0

import fvbench  # noqa: E402  hosts, keys and ports come from the environment (tools/fvbench.py)
H = fvbench.hotspot_ssh(20)
REMOTE = f"/home/pi-star/{NAME}.iq"

def hot(c, t=300):
    return subprocess.run(H + [c], capture_output=True, text=True, timeout=t)

def set_tx(off):
    return hot(f"sudo rpi-rw >/dev/null 2>&1; sudo sed -i 's/^TXOffset=.*/TXOffset={off}/' /etc/mmdvmhost; "
               f"sudo systemctl restart mmdvmhost; "
               f"for i in $(seq 1 30); do pgrep -x MMDVMHost >/dev/null && break; sleep 1; done; sleep 3; "
               f"grep '^TXOffset=' /etc/mmdvmhost", t=180).stdout.strip().splitlines()[-1]

def seed():
    hot("cd /home/pi-star && timeout 25 python3 ysf_send.py probe8s.ysf N0CALL ALL 1 0 >/dev/null 2>&1; sleep 1",
        t=60)

print(f"A={OFF_A} B={OFF_B}  expect B-A = {OFF_B-OFF_A} Hz if the scale is 1.0", flush=True)
print("  set A: " + set_tx(OFF_A), flush=True)
n = int(FS*CAP)
cap = subprocess.Popen(H + [f"rtl_sdr -f {FREQ} -s {FS} -g {GAIN} -n {n} {REMOTE} 2>&1"],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
t0 = time.time()
time.sleep(6.0)
print(f"  t={time.time()-t0:5.1f}s burst A", flush=True); seed()
print("  set B: " + set_tx(OFF_B), flush=True)
while time.time() - t0 < 46.0: time.sleep(0.5)
print(f"  t={time.time()-t0:5.1f}s burst B", flush=True); seed()
cap.communicate(timeout=300)
local = f"/tmp/claude-1027/s/778441678493/scratchpad/{NAME}.iq"
subprocess.run(fvbench.hotspot_scp(REMOTE, local), check=True, capture_output=True, timeout=900)
hot(f"rm -f {REMOTE}")
print("  restore: " + set_tx(-700), flush=True)
print("local:", local, os.path.getsize(local), flush=True)
