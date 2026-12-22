#!/usr/bin/env python3
"""waitradio.py - wait for the TH-D74 to appear on the bench laptop, WITHOUT ever opening its port.

    waitradio.py --host BENCHPC --every 60 --settle 120

The updater talks to the radio over the same COM port this is watching for, so opening that port to test it
would be the one thing that can make a flash fail. This never opens it. It only lists the ports Windows knows
about, which is a read of the device tree, and separately asks whether an updater process is running.

The port appears during a flash as well as after one, so the port appearing is not the signal. The signal is:

    the port is present, AND no updater process is running, AND both have been true for --settle seconds

Even then this only reports. It starts nothing: the walk is begun by hand, because an updater that cannot open
its port is a failed flash, and a failed flash is not something to risk on a guess about timing.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import subprocess
import sys
import time

PS = r"""
$ports = @(Get-CimInstance Win32_PnPEntity | Where-Object { $_.Name -like '*(COM*' } | ForEach-Object { $_.Name })
foreach ($p in $ports) { Write-Output ("PORT " + $p) }
$up = @(Get-Process | Where-Object { $_.ProcessName -match 'TH-D74|MCP-D74|Firmware|Updater' } | ForEach-Object { $_.ProcessName })
foreach ($u in $up) { Write-Output ("PROC " + $u) }
Write-Output "END"
"""


def look(host, script):
    """One read of the laptop: which COM ports exist, and is anything that flashes radios running."""
    r = subprocess.run(["ssh"] + (["-F", os.path.expanduser(os.environ["FV_SSH_CONFIG"])] if os.environ.get("FV_SSH_CONFIG") else []) + ["-o", "ConnectTimeout=20", host,
                        f"powershell -NoProfile -ExecutionPolicy Bypass -File {script}"],
                       capture_output=True, text=True, timeout=180)
    out = r.stdout.replace("\r", "")
    if "END" not in out:
        return None, None, out.strip()[:200]
    ports = [l[5:] for l in out.splitlines() if l.startswith("PORT ")]
    procs = [l[5:] for l in out.splitlines() if l.startswith("PROC ")]
    return ports, procs, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=os.environ.get("FV_BENCH_HOST", "bench"))
    ap.add_argument("--script", default="comports.ps1", help="the listing script already staged on the laptop")
    ap.add_argument("--port", default=os.environ.get("FV_BENCH_COM", "COM3"), help="the port the radio enumerates as")
    ap.add_argument("--every", type=int, default=60)
    ap.add_argument("--settle", type=int, default=120, help="seconds the port must be there with no updater up")
    ap.add_argument("--hours", type=float, default=10.0)
    a = ap.parse_args()

    # Bluetooth serial ports are always there and are not the radio; say so once, so a reader of the log is not
    # left wondering why four COM ports count as "no radio".
    deadline = time.time() + a.hours * 3600
    since = None
    while time.time() < deadline:
        ports, procs, err = look(a.host, a.script)
        now = time.strftime("%H:%M:%S")
        if err is not None:
            print(f"{now} laptop unreachable or script missing: {err}", flush=True)
            since = None
        else:
            mine = [p for p in ports if f"({a.port})" in p]
            bt = sum(1 for p in ports if "Bluetooth" in p)
            if mine and not procs:
                since = since or time.time()
                held = int(time.time() - since)
                print(f"{now} {a.port} present ({mine[0]}), no updater running, {held}s/{a.settle}s", flush=True)
                if held >= a.settle:
                    print(f"{now} RADIO READY: {mine[0]}", flush=True)
                    return 0
            elif mine and procs:
                print(f"{now} {a.port} present but an updater is running {procs} - not touching it", flush=True)
                since = None
            else:
                print(f"{now} no {a.port} ({len(ports)} ports, {bt} of them Bluetooth)", flush=True)
                since = None
        time.sleep(a.every)
    print("gave up waiting", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
