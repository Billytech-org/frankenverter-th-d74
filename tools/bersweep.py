#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""BER against RXOffset, measured by the receiver that actually has to hear the radio.

    bersweep.py [repeats] [offset,offset,...]

The RTL-SDR cannot measure a carrier centre at this bench (raw/m41): the hotspot's own modem, which cannot move,
reads +-500 Hz at 1 sigma. So stop asking the SDR where the radio is and ask the hotspot. The RXOffset that
minimises BER IS the frequency error, with no SDR in the path.

REPEATS, not a single key-up per point. The first version of this sweep took one key-up per offset and found
-1050 decoding at 0.0% in one pass and not at all in the other (raw/m42). A decode at a given offset is a coin
flip, so one key-up measures the scatter and not the curve - the same flaw as the original chapter 43 sweep,
whose "sync / no sync" column a single constant could then fit neatly.

Per offset: set RXOffset and restart MMDVMHost ONCE, then repeat [seed, key, read log]. The seed makes the
hotspot transmit 8 s of YSF, which is also what re-establishes Frank's mode - and the mode LAPSES, so the seed
has to immediately precede every key-up. The log is bracketed by BYTE OFFSET: it is UTC while `date` is local.
The radio must be in DV; in FM, Frank's receive path is dead and every key-up gives nothing.
"""
import os, re, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fkcat

REPEATS = int(sys.argv[1]) if len(sys.argv) > 1 else 3
OFFSETS = [int(x) for x in sys.argv[2].split(",")] if len(sys.argv) > 2 else \
          [-1750, -1400, -1225, -1050, -875, -700, -525]
WANT_MODE, KEY = 4, 8.0
LOG = "/var/log/pi-star/MMDVM-2026-12-14.log"
BASELINE = -700

import fvbench  # noqa: E402  hosts, keys and ports come from the environment (tools/fvbench.py)
H = fvbench.hotspot_ssh(20)
P = fvbench.CAT_PORT

def hot(c, t=300):
    return subprocess.run(H + [c], capture_output=True, text=True, timeout=t)

def log(s):
    print(s, flush=True)

def set_offset(off):
    """Set RXOffset and wait for MMDVMHost in ONE round trip - the hotspot is a Pi 3B on Wi-Fi, and polling it
    from here took up to 40 round trips, which looked like a hang."""
    r = hot(f"sudo rpi-rw >/dev/null 2>&1; sudo sed -i 's/^RXOffset=.*/RXOffset={off}/' /etc/mmdvmhost; "
            f"sudo systemctl restart mmdvmhost; "
            f"for i in $(seq 1 30); do pgrep -x MMDVMHost >/dev/null && break; sleep 1; done; sleep 3; "
            f"grep '^RXOffset=' /etc/mmdvmhost", t=180)
    return r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "DOWN"

def seed():
    hot("cd /home/pi-star && timeout 25 python3 ysf_send.py probe8s.ysf N0CALL ALL 1 0 >/dev/null 2>&1; sleep 1",
        t=60)

def one_key(r, f):
    """Seed, key once, and report what the hotspot heard. Returns (ber or None, header, end)."""
    seed()
    w = r.words(0, fkcat.NWORDS)
    ok = (w[f['ch_recent']] == WANT_MODE or w[f['lock_mode']] == WANT_MODE)
    mark = hot(f"wc -c < {LOG}", t=40).stdout.strip()
    r.ask("FK A", tries=2); r.ask("FK T", want="FK T", tries=2)
    ks = time.time()
    while time.time() - ks < KEY:
        time.sleep(0.3); r.ask("FK K", tries=1)
    r.ask("FK R", tries=2)
    time.sleep(2.5)
    out = hot(f"tail -c +{mark} {LOG} | grep -E 'received RF'", t=60).stdout
    ber = re.findall(r"BER:\s*([0-9.]+)%", out)
    return (float(ber[0]) if ber else None,
            len(re.findall(r"received RF header", out)),
            len(re.findall(r"received RF end of transmission", out)), ok)

f = {nm: i for nm, i, _, _ in fkcat.LAYOUT}
table = {}
log(f"repeats={REPEATS} offsets={OFFSETS}")
r = fkcat.Radio(P, timeout=2.0)
try:
    for off in OFFSETS:
        got = set_offset(off)
        # fresh CAT per offset: a link held across the whole sweep goes half-open and every read costs 2 s
        try: r.close()
        except Exception: pass
        r = fkcat.Radio(P, timeout=2.0)
        r.ask("MD 0,1", tries=3)      # DV, or Frank's receive path is dead and it never learns its mode
        time.sleep(1.0)
        rows = []
        for k in range(REPEATS):
            ber, hdr, end, ok = one_key(r, f)
            rows.append(ber if end else None)
            log(f"  {off:+6d} try {k+1}/{REPEATS}: header={hdr} end={end} mode_ok={ok} BER="
                + (f"{ber:.1f}%" if ber is not None else "none"))
        table[off] = rows
        good = [b for b in rows if b is not None]
        log(f"  {off:+6d} ({got}) -> decoded {len(good)}/{REPEATS}"
            + (f", BER {min(good):.1f}-{max(good):.1f}%, mean {sum(good)/len(good):.2f}%" if good else ""))
finally:
    try: r.close()
    except Exception: pass

log("\n===== BER by RXOffset =====")
log("  offset  decoded   BERs")
for off in OFFSETS:
    rows = table.get(off, [])
    good = [b for b in rows if b is not None]
    log(f"  {off:+6d}   {len(good)}/{len(rows)}     "
        + " ".join(f"{b:.1f}" if b is not None else "  -" for b in rows)
        + (f"   mean {sum(good)/len(good):.2f}%" if good else ""))
log(f"\nrestoring RXOffset={BASELINE} (the owner's working baseline)")
log("  " + set_offset(BASELINE))
