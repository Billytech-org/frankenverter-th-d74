#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""The TH-D74's RECEIVE error, by sweeping the hotspot's TXOffset and counting what the radio decodes.

    rxsweep.py [mode] [repeats] [offset,offset,...]        mode = ysf | dmr | p25 | nxdn

bersweep.py measured the radio's TRANSMIT error with the modem's demodulator and found the optimum at
RXOffset -1050 (~-775 Hz), i.e. the radio transmits low. This asks the mirror question with the radio's own
demodulator: move the MODEM's transmit frequency and count how much of each 8 s YSF seed the radio decodes.

The metric is graded, not a yes/no. One 8 s seed is 80 air frames carrying ~400 voice frames, and a perfect
decode shows as fv_stat.vframes +390..400 (confirmed: +390, with voc_pcm +62400 = 390 x 160 samples, pres_calls
+1). Off frequency, fewer frames survive, so the count IS the quality.

If the receive optimum lands near TXOffset -1050 as well, the radio's receive and transmit are off by the same
amount in the same direction, which means ONE reference oscillator is low and the fix is a radio adjustment
(service-manual adjustment mode, item 001 "Frequency B/S Off" / the Balance Tcxo items; see chapter 37). If the
receive optimum sits near 0 instead, only the transmit side is off and the cause is elsewhere.

Per mode (added 2026-12-14): the seed is sent by the mode's own seeder and the hotspot is armed for that mode
first, which answers the owner's "did we confirm if transmitting different dsp modes created different off by
amounts" from the receive side. Every mode's seed is the same 8 s of the same speech and every mode carries one
20 ms vocoder frame at a time, so ~400 voice frames per seed is a perfect decode in all of them and the counts
compare directly:  YSF 80 frames x 5, DMR 133 bursts x 3, P25 44 LDUs x 9, NXDN 100 frames x 4.

RXOffset is irrelevant here and is left at the owner's baseline: this test never keys the radio.
"""
import os, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fkcat

MODE = sys.argv[1].lower() if len(sys.argv) > 1 else "ysf"
REPEATS = int(sys.argv[2]) if len(sys.argv) > 2 else 3
OFFSETS = [int(x) for x in sys.argv[3].split(",")] if len(sys.argv) > 3 else \
          [-1750, -1400, -1050, -700, -350, 0, 350]
BASELINE = -700

# the MMDVMHost section to arm, and the command that sends one 8 s seed of that mode
ARM = {"ysf": "System Fusion", "dmr": "DMR", "p25": "P25", "nxdn": "NXDN"}
SEED = {"ysf":  "timeout 25 python3 ysf_send.py probe8s.ysf N0CALL ALL 1 0",
        "dmr":  "timeout 25 python3 dv_send.py dmr  probe_dmr.frames  3112345 9 8 1",
        "p25":  "timeout 25 python3 dv_send.py p25  probe_p25.frames  3112345 9 8 1",
        "nxdn": "timeout 25 python3 dv_send.py nxdn probe_nxdn.frames 3112345 9 8 1"}
if MODE not in ARM:
    sys.exit("mode must be one of: " + ", ".join(ARM))

import fvbench  # noqa: E402  hosts, keys and ports come from the environment (tools/fvbench.py)
H = fvbench.hotspot_ssh(20)
P = fvbench.CAT_PORT

def hot(c, t=300):
    return subprocess.run(H + [c], capture_output=True, text=True, timeout=t)

def log(s):
    print(s, flush=True)

def set_txoffset(off):
    r = hot(f"sudo rpi-rw >/dev/null 2>&1; sudo sed -i 's/^TXOffset=.*/TXOffset={off}/' /etc/mmdvmhost; "
            f"sudo systemctl restart mmdvmhost; "
            f"for i in $(seq 1 30); do pgrep -x MMDVMHost >/dev/null && break; sleep 1; done; sleep 3; "
            f"grep '^TXOffset=' /etc/mmdvmhost", t=180)
    return r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "DOWN"

def seed():
    hot(f"cd /home/pi-star && {SEED[MODE]} >/dev/null 2>&1; sleep 1", t=60)

def arm():
    """Arm the hotspot for this mode - RF section AND network section - before anything else runs."""
    r = hot(f"sudo rpi-rw >/dev/null 2>&1; sudo python3 /home/pi-star/armmode.py '{ARM[MODE]}'", t=120)
    return r.stdout.strip()

def relink(old=None):
    """A fresh CAT link. The bridge on the bench laptop drops a connection now and then and every later read
    raises BrokenPipeError, which used to abort a whole sweep several points in (2026-12-14, 20 minutes lost).
    Reconnecting costs a second, so a point is retried rather than the run thrown away."""
    if old is not None:
        try: old.close()
        except Exception: pass
    r = fkcat.Radio(P, timeout=2.0)
    r.ask("MD 0,1", tries=3)                     # DV, or the radio's Frank receive path is dead
    time.sleep(1.0)
    return r

f = {nm: i for nm, i, _, _ in fkcat.LAYOUT}
FIELDS = ('vframes', 'pres_calls', 'voc_pcm', 'ch_recent', 'lock_mode')
table = {}
log(f"mode={MODE} ({ARM[MODE]}) repeats={REPEATS} TXOffsets={OFFSETS}   "
    f"(RXOffset untouched; the radio is never keyed)")
log(arm())
r = relink()
try:
    for off in OFFSETS:
        got = set_txoffset(off)
        r = relink(r)                            # fresh link per offset: a held one goes half-open
        rows = []
        for k in range(REPEATS):
            for attempt in (1, 2, 3):
                try:
                    w0 = r.words(0, fkcat.NWORDS)
                    seed()
                    w1 = r.words(0, fkcat.NWORDS)
                    break
                except (BrokenPipeError, OSError) as e:
                    log(f"  TXOffset {off:+6d} try {k+1}/{REPEATS}: link dropped ({type(e).__name__}), "
                        f"reconnecting ({attempt}/3)")
                    r = relink(r)
            else:
                log(f"  TXOffset {off:+6d} try {k+1}/{REPEATS}: SKIPPED, link would not come back")
                continue
            d = {n: w1[f[n]] - w0[f[n]] for n in FIELDS}
            rows.append(d['vframes'])
            log(f"  TXOffset {off:+6d} try {k+1}/{REPEATS}: vframes+{d['vframes']:4d} "
                f"pres_calls+{d['pres_calls']} voc_pcm+{d['voc_pcm']} "
                f"lock={w1[f['lock_mode']]} recent={w1[f['ch_recent']]}")
        table[off] = rows
        log(f"  TXOffset {off:+6d} ({got}) -> vframes {min(rows)}-{max(rows)}, mean {sum(rows)/len(rows):.0f}"
            f"  ({100.0*sum(rows)/len(rows)/400.0:.0f}% of the ~400 in an 8 s seed)")
finally:
    try: r.close()
    except Exception: pass

log(f"\n===== the radio's RECEIVE of {MODE.upper()}, by the frames it decoded =====")
log("  TXOffset   vframes per 8 s seed (~400 = perfect)      mean    % of 400")
for off in OFFSETS:
    rows = table.get(off, [])
    if not rows: continue
    m = sum(rows)/len(rows)
    log(f"  {off:+6d}     " + " ".join(f"{v:4d}" for v in rows)
        + f"{'':>{max(0, 30-5*len(rows))}}  {m:6.0f}    {100.0*m/400.0:3.0f}%")
log(f"\nrestoring TXOffset={BASELINE} (the owner's working baseline)")
log("  " + set_txoffset(BASELINE))
