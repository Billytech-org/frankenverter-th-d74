"""Arm MMDVMHost for exactly one RF mode, on the hotspot, and drop the mode-hang timers with it.

    sudo python3 armmode.py NXDN
    sudo python3 armmode.py 'System Fusion'

Testing one mode at a time is the only way to read the MMDVM log without guessing, and getting this wrong is
expensive in a way that does not announce itself: an offset sweep run on 2026-12-14 was launched while the
hotspot was still armed for System Fusion from a control test, so every point would have reported "nothing" for a
reason with no connection to offsets. Any script that drives a keyed test should call this itself and then check.

It arms the mode's NETWORK section with it. Arming the RF side alone was not enough and the omission was quiet:
with [DMR] Enable=1 but [DMR Network] Enable=0, MMDVMHost will happily receive DMR off the air and will not
transmit a single network seed, so a receive sweep reports "nothing decoded" at every offset for a reason that has
no connection to frequency. Found 2026-12-14 while building the per-mode seeders.

Section-scoped on purpose: `Enable=` appears in a dozen sections of /etc/mmdvmhost and a bare sed hits all of
them. ModeHang goes to 2 s because the shipped 20 s - and the 300 s RFModeHang/NetModeHang found on this hotspot -
leave the receiver deaf to RF long after it finishes transmitting a seed, which made every seed-then-key test
deaf by construction.

Run it on the hotspot (it edits /etc/mmdvmhost in place); restart mmdvmhost afterwards.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import sys, re
want = sys.argv[1]                       # e.g. "NXDN"
MODES = {"D-Star", "DMR", "System Fusion", "P25", "NXDN", "M17"}
NETS = {m + " Network" for m in MODES}
path = "/etc/mmdvmhost"
lines = open(path).read().split("\n")

# A MODE WITH NO SECTION CANNOT BE ARMED, AND SAYS NOTHING ABOUT IT. This script only ever rewrote sections
# that already existed, so `armmode.py M17` was a no-op on a hotspot whose /etc/mmdvmhost had no [M17] at all -
# and MMDVMHost then logs "M17: disabled" from its own defaults, which reads exactly like a mode that was
# considered and switched off. Found 2026-12-16, after the modem firmware was updated to one that supports M17
# and the mode still would not key.
#
# The ports are the M17 gateway's, read from /etc/m17gateway: its RptPort is where it sends to MMDVMHost, so
# that is MMDVMHost's LocalPort, and its LocalPort is where it listens, so that is MMDVMHost's GatewayPort.
# SelfOnly=0 deliberately: SelfOnly=1 is a silent reject, and it has already cost this project an evening.
DEFAULTS = {
    "M17": ["Enable=0", "CAN=0", "SelfOnly=0", "TXHang=5", "ModeHang=2"],
    "M17 Network": ["Enable=0", "LocalAddress=127.0.0.1", "LocalPort=17011",
                    "GatewayAddress=127.0.0.1", "GatewayPort=17010", "ModeHang=3", "Debug=0"],
}
have = {m.group(1) for m in (re.match(r"^\[(.+)\]\s*$", ln) for ln in lines) if m}
for name, body in DEFAULTS.items():
    if name not in have:
        print(f"  [{name}] was missing and has been created")
        lines += ["", f"[{name}]"] + body
sec = None
out = []
for ln in lines:
    m = re.match(r"^\[(.+)\]\s*$", ln)
    if m:
        sec = m.group(1)
    elif sec in MODES:
        if re.match(r"^Enable=", ln):
            ln = "Enable=%d" % (1 if sec == want else 0)
        elif re.match(r"^ModeHang=", ln):
            ln = "ModeHang=2"
    elif sec in NETS:
        if re.match(r"^Enable=", ln):
            ln = "Enable=%d" % (1 if sec == want + " Network" else 0)
    out.append(ln)
open(path, "w").write("\n".join(out))
for ln in out:
    m = re.match(r"^\[(.+)\]\s*$", ln)
    if m: sec = m.group(1)
    elif sec in MODES and re.match(r"^Enable=", ln):
        print(f"  [{sec}] {ln}")
