"""Capture a Frank key-up off the air with the RTL-SDR on the hotspot, and bring the IQ back.

    iqcap.py <name> [secs_capture] [secs_key] [gain]

rtl_sdr runs on the hotspot (the SDR is plugged into the hotspot's Pi), the radio is keyed over CAT from here, so
the key-up has to land inside the capture window: the capture is started first, given a moment to settle, then the
gate is armed and keyed.

The SDR's own tuner error is unknown and could be hundreds of Hz at 446 MHz, so an ABSOLUTE carrier frequency from
this means little. Capture the hotspot's own transmission the same way and the DIFFERENCE between the two carrier
centres is the radio's error relative to the modem - which is the number RXOffset is compensating.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import os, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fkcat

NAME = sys.argv[1]
CAP = float(sys.argv[2]) if len(sys.argv) > 2 else 14.0
KEY = float(sys.argv[3]) if len(sys.argv) > 3 else 6.0
GAIN = sys.argv[4] if len(sys.argv) > 4 else "20.7"
FS, FREQ = 250000, 446550000

# The radio's CAT port: FV_CAT_PORT, anything fkcat.Radio accepts - a local serial device, HOST:PORT of a running
# tools/catbridge.py, or "pipe:COMMAND" (e.g. ssh to the bench PC running tools/catpipe.py). See tools/fvbench.py.
import fvbench  # noqa: E402
P = fvbench.CAT_PORT
H = fvbench.hotspot_ssh(20)
REMOTE = f"/home/pi-star/{NAME}.iq"            # NOT /tmp: that is a 64 MB tmpfs on this box

def hot(c, t=300):
    return subprocess.run(H + [c], capture_output=True, text=True, timeout=t)

n = int(FS * CAP)
print(f"capture {CAP:.0f} s @ {FS} S/s, {FREQ/1e6:.4f} MHz, gain {GAIN} -> {REMOTE} ({n*2/1e6:.1f} MB)")
cap = subprocess.Popen(H + [f"rtl_sdr -f {FREQ} -s {FS} -g {GAIN} -n {n} {REMOTE} 2>&1"],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
time.sleep(4.0)                                 # let the tuner settle and the capture actually start

r = fkcat.Radio(P, timeout=1.5)
try:
    # Warm the transport before reading anything. Over the ssh pipe the first exchange also pays for the ssh
    # connect and starting python on the laptop, which is seconds, not the 0.31 s a warm round trip costs - and
    # r.words() is twelve FK S commands, so without this the FIRST of them times out and the whole capture is
    # wasted with the radio never keyed. (That is exactly what happened on 2026-12-17: a full 16 s capture of an
    # idle channel, and an rtl_sdr left running on the hotspot holding the SDR.)
    for i in range(6):
        if r.ask("FK", tries=1).startswith("FK"):
            break
        time.sleep(1.0)
    else:
        raise SystemExit("iqcap: the radio is not answering FK - is an image with the CAT block flashed, and is "
                         "anything else holding the COM port?")
    w = r.words(0, fkcat.NWORDS)
    f = {nm: i for nm, i, _, _ in fkcat.LAYOUT}
    print("  lock_mode=%s  ch_recent=%s" % (w[f["lock_mode"]], w[f["ch_recent"]]), flush=True)
    print("  arm:", r.ask("FK A", tries=2), flush=True)
    t0 = time.time()
    print("  key:", r.ask("FK T", want="FK T", tries=2), flush=True)
    while time.time() - t0 < KEY:
        time.sleep(0.3)
        r.ask("FK K", tries=1)
    r.ask("FK R", tries=2)
    print("  released after %.1f s" % (time.time() - t0), flush=True)
    time.sleep(2)
    a = r.words(0, fkcat.NWORDS)
    txm = a[f["tx_mode"]]
    print("  tx_mode=%s tx_voices=%d mod_starve=%d"
          % (fkcat.MODES[txm] if txm < 7 else "?", a[f["tx_voices"]], a[f["mod_starve"]]), flush=True)
finally:
    r.close()

out = cap.communicate(timeout=300)[0]
print(" ", (out or "").strip().replace("\n", " | ")[:200])
local = f"/tmp/claude-1027/s/778441678493/scratchpad/{NAME}.iq"
subprocess.run(fvbench.hotspot_scp(REMOTE, local), check=True, capture_output=True, timeout=600)
hot(f"rm -f {REMOTE}")
print("local:", local, os.path.getsize(local), "bytes")
