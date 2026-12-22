#!/usr/bin/env python3
"""nightrun.py - walk the TH-D74 through every Frank mode, unattended, and record what each one did.

    nightrun.py --port COM13 --out docs/journey/nightrun            all five modes, one pass
    nightrun.py --port COM13 --modes ysf --passes 20                one mode, over and over

Per mode, one pass is a closed loop that needs no second transmitter:

    1. arm the hotspot for that mode alone (frankmode.sh, which also starts its parrot where one exists)
    2. clear the hotspot's log mark, read fv_stat
    3. key the radio through the gate (FK A / FK T / FK K / FK R) for --secs seconds
    4. read the hotspot's log: did it decode, at what BER, and did it log the END of the transmission - the
       terminator that until 2026-12-13 never reached the air at all (docs/LESSONS.md)
    5. wait for the parrot to send it back, polling fv_stat: did the RADIO decode its own mode returning

So one key-up measures the transmit path (step 4) and the receive path (step 5) in the same mode, and the receive
half needs nothing configured: Frank runs all five receivers at once and fv_stat.last_mode says which one spoke.
On transmit the route is left on Auto, which picks the mode heard most recently - the parrot's echo of the pass
before - so the modes chain into each other without touching the radio's front panel.

The radio's own 5 ms tick ends any key-up at the ceiling or after 2 s of our silence, so killing this script
cannot leave the transmitter up. It still sends FK R in a finally.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fkcat  # noqa: E402

import fvbench  # noqa: E402  hosts, keys and ports come from the environment (tools/fvbench.py)
HOT = fvbench.hotspot_ssh(10)
MODES = ("dmr", "p25", "nxdn", "ysf", "m17")
# WPSD ships a parrot for three of the five (frankmode.sh: YSF 42012, P25 42011, NXDN 42021). DMR's usual one is
# BrandMeister TG 9990, which needs the network, and there is no M17 parrot here at all - frankmode.sh arms both
# of those "decode only". So for DMR and M17 one key-up measures the transmit path and the receive path is simply
# not testable this way; the run says so rather than reporting a receive failure that nothing was ever sent for.
PARROT = {"ysf", "p25", "nxdn"}
# MMDVMHost names its log by UTC date, not the Pi's local date: at 21:58 local on 2026-12-13 the live file was
# MMDVM-2026-12-14.log. Resolving it with `date +%F` read a file that does not exist and reported "did not decode"
# for every pass - silently, because an empty log looks exactly like a radio that said nothing. So: always the
# newest file, and the offset is tracked with the name it belongs to, which is also what carries the run over a
# UTC midnight in the middle of the night.
LOG = "$(ls -t /var/log/pi-star/MMDVM-*.log 2>/dev/null | head -1)"


def hot(cmd, secs=60):
    r = subprocess.run(HOT + [cmd], capture_output=True, text=True, timeout=secs)
    return r.stdout


def log_lines(mark):
    """MMDVMHost log lines written since mark, as (name, offset). Returns (lines, new mark). If the UTC date has
    rolled over since the mark was taken the file is a different one, so it is read from its start."""
    name, since = mark
    out = hot(f'f={LOG}; echo "$f"; wc -c < "$f"; tail -c +{since + 1} "$f" 2>/dev/null | tail -400')
    parts = out.split("\n", 2)
    if len(parts) < 2:
        return [], mark
    now = parts[0].strip()
    if now != name:                                           # a UTC midnight, mid-run: start from this one's top
        return log_lines((now, 0))
    try:
        end = int(parts[1].strip())
    except ValueError:
        return [], mark
    return (parts[2].splitlines() if len(parts) > 2 else []), (now, end)


def log_end():
    """The mark to read from next: (log file name, its current size)."""
    out = hot(f'f={LOG}; echo "$f"; wc -c < "$f"')
    parts = out.strip().split("\n")
    if len(parts) < 2:
        return ("", 0)
    try:
        return (parts[0].strip(), int(parts[1].strip()))
    except ValueError:
        return (parts[0].strip(), 0)


def one_pass(r, mode, secs, dwell):
    """Arm, key, read the hotspot, then watch the radio for the parrot coming back."""
    res = {"mode": mode, "t": time.strftime("%H:%M:%S")}
    arm = hot(f"sudo /home/pi-star/frankmode.sh {mode}", secs=180)
    res["armed"] = "armed:" in arm
    time.sleep(3)

    before = r.words(0, fkcat.NWORDS)
    mark = log_end()

    # ---- transmit
    r.ask("FK A")
    r.ask("FK T", want="FK T")
    t0 = time.time()
    try:
        while time.time() - t0 < secs:
            time.sleep(0.4)
            r.ask("FK K")
    finally:
        r.ask("FK R")
    res["keyed_s"] = round(time.time() - t0, 1)

    time.sleep(2)
    lines, mark = log_lines(mark)
    res["tx_log"] = [l for l in lines if re.search(r"RF (header|voice|data|end)|BER|late entry", l)][-8:]
    res["tx_decoded"] = any("RF header" in l or "RF late entry" in l or "RF voice" in l for l in lines)
    res["tx_end_of_tx"] = any("end of transmission" in l for l in lines)
    res["tx_lost"] = any("lost lock" in l or "sync timed out" in l for l in lines)
    m = re.findall(r"BER:\s*([0-9.]+)%", "\n".join(lines))
    res["tx_ber"] = float(m[-1]) if m else None

    # ---- receive: the parrot sends it back (only where there is one)
    f = {n: i for n, i, _, _ in fkcat.LAYOUT}
    v0 = before[f["vframes"]]
    got = None
    t0 = time.time()
    while mode in PARROT and time.time() - t0 < dwell:
        time.sleep(1.0)
        w = r.words(0, fkcat.NWORDS)
        if w[f["vframes"]] > v0:
            got = w
            break
    after = got or r.words(0, fkcat.NWORDS)
    for k in ("vframes", "last_mode", "in24_lost", "vq_lost", "mod_starve", "tx_voices", "held22", "rel22",
              "gate_frank", "gate_stock", "gate_revert", "tx_mode", "ch_how", "ch_recent", "enc_delay"):
        res[k] = after[f[k]] - before[f[k]] if k in ("vframes", "in24_lost", "vq_lost", "tx_voices") else after[f[k]]
    res["rx_testable"] = mode in PARROT
    res["rx_decoded"] = bool(got)
    res["rx_mode"] = fkcat.MODES[after[f["last_mode"]]] if after[f["last_mode"]] < len(fkcat.MODES) else "?"
    res["src_call"] = fkcat.text(after[f["src_call"]:f["src_call"] + 3])
    lines, _ = log_lines(mark)
    res["rx_log"] = [l for l in lines if "Parrot" in l or "network" in l.lower()][-4:]
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", required=True)
    ap.add_argument("--modes", nargs="*", default=list(MODES))
    ap.add_argument("--passes", type=int, default=1)
    ap.add_argument("--secs", type=float, default=4.0, help="key-up length; the radio's ceiling is 10 s")
    ap.add_argument("--dwell", type=float, default=25.0, help="how long to wait for the parrot")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    if a.secs > 9:
        sys.exit("the radio's ceiling is 10 s; ask for less")

    r = fkcat.Radio(a.port)
    hello = r.ask("FK")
    if not hello.startswith("FK "):
        sys.exit(f"FK answered {hello!r} - is the Frank Mode patch flashed?")
    print("# radio:", hello, flush=True)

    # Every pass arms the hotspot for ONE mode (frankmode.sh) and nothing used to put it back: on 2026-12-18 an NXDN
    # run left P25 disabled and six P25 key-ups afterwards went to a hotspot that could not hear them
    # (docs/ONAIR_20261218.md section 7). So the config this run found is copied aside first and put back in the
    # finally, the way postflash.py's restore stage does it - never `frankmode.sh restore`, whose snapshot is stale.
    snap = "/etc/mmdvmhost.nightrun.%s" % time.strftime("%Y%m%d_%H%M%S")
    if "SNAPPED" not in hot("sudo rpi-rw >/dev/null 2>&1; sudo cp /etc/mmdvmhost %s && echo SNAPPED" % snap):
        sys.exit("could not save the hotspot config to %s - not arming anything without a way back" % snap)
    print("# hotspot config saved to", snap, flush=True)

    rows = []
    out = a.out or os.path.join("build", "nightrun-%s.jsonl" % time.strftime("%Y%m%d-%H%M"))
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    try:
        for p in range(a.passes):
            for m in a.modes:
                row = one_pass(r, m, a.secs, a.dwell)
                row["pass"] = p
                rows.append(row)
                with open(out, "a") as fh:
                    fh.write(json.dumps(row) + "\n")
                rx = ("yes" if row["rx_decoded"] else "NO") if row["rx_testable"] else "n/a (no parrot)"
                print("%-5s pass %-3d tx:%-5s end:%-5s ber:%-6s | rx:%-14s mode:%-5s frames:%-4s starve:%s"
                      % (m, p, row["tx_decoded"], row["tx_end_of_tx"], row["tx_ber"],
                         rx, row["rx_mode"], row["vframes"], row["mod_starve"]), flush=True)
    finally:
        r.ask("FK Z")
        r.close()
        back = hot("sudo rpi-rw >/dev/null 2>&1; "
                   "for u in ysfparrot p25parrot nxdnparrot m17parrot dstarparrot; do "
                   "sudo systemctl stop $u.timer 2>/dev/null; sudo systemctl stop $u.service 2>/dev/null; done; "
                   "sudo cp %s /etc/mmdvmhost && sudo systemctl restart mmdvmhost; "
                   "for i in $(seq 1 30); do pgrep -x MMDVMHost >/dev/null && break; sleep 1; done; sleep 2; "
                   "cmp -s %s /etc/mmdvmhost && echo RESTORED; systemctl is-active mmdvmhost" % (snap, snap), secs=180)
        print("# hotspot %s from %s (%s)" % ("restored" if "RESTORED" in back else "NOT RESTORED - check it",
                                             snap, back.split()[-1] if back.split() else "?"), flush=True)
        print("# wrote", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
