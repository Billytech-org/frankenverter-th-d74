# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
import sys, re
# M17 joined this list on 2026-12-16, the day the hotspot could first key it: the modem went from
# the hotspot's v1.5.2 (2020-11-08, predating M17 in MMDVM_HS) to MMDVM_HS_Hat-v1.6.3, and [M17] / [M17 Network]
# were created in /etc/mmdvmhost, which had never had them at all (tools/armmode.py, docs/LESSONS.md).
# Leaving M17 out of the "turn everything back on" tool would quietly undo that after every single-mode test.
want = {"[DMR]", "[P25]", "[NXDN]", "[System Fusion]", "[M17]",
        "[DMR Network]", "[P25 Network]", "[NXDN Network]", "[System Fusion Network]", "[M17 Network]"}
val = sys.argv[1]               # "1" to enable, "0" to disable
path = "/etc/mmdvmhost"
out, sec, changed = [], None, []
for line in open(path):
    t = line.strip()
    if t.startswith("[") and t.endswith("]"):
        sec = t
    elif sec in want and re.match(r"^Enable=", t):
        if t != "Enable=" + val:
            changed.append("%s %s -> Enable=%s" % (sec, t, val))
        line = "Enable=%s\n" % val
    out.append(line)
open(path, "w").writelines(out)
print("\n".join(changed) if changed else "no change needed")
