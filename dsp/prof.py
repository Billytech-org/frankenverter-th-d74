#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""Fold a c6xrun -p profile ("pc b3 count", one sample per 997 cycles) into functions with nm6x; samples in a
run-time library leaf (__c6xabi_*, memcpy, ...) are also charged to their caller (B3) in a second list.
Usage: prof.py PROG.out PROF.txt [N]"""
import subprocess, sys, bisect, collections, os
cgt = os.environ.get("CGT", "/opt/ti/ti-cgt-c6000_8.5.0.LTS")
out = subprocess.run([cgt + "/bin/nm6x", "-n", sys.argv[1]], capture_output=True, text=True).stdout
syms = []
for l in out.splitlines():
    p = l.split()
    if len(p) == 3 and p[1] in "tT" and not p[2].startswith("$"):
        syms.append((int(p[0], 16), p[2]))
syms.sort(); addrs = [a for a, _ in syms]
def fn(a):
    i = bisect.bisect_right(addrs, a) - 1
    return syms[i][1] if i >= 0 else "?"
tot = collections.Counter(); via = collections.Counter(); n = 0
for l in open(sys.argv[2]):
    a, b, c = l.split(); a = int(a, 16); b = int(b, 16); c = int(c); n += c
    f = fn(a); tot[f] += c
    if f.startswith("__c6xabi") or f in ("memcpy", "memset", "sqrtf"): via[f + " <- " + fn(b)] += c
k = int(sys.argv[3]) if len(sys.argv) > 3 else 25
for f, c in tot.most_common(k): print(f"{100.0 * c / n:6.2f} %  {f}")
print("library leaves by caller:")
for f, c in via.most_common(12): print(f"{100.0 * c / n:6.2f} %  {f}")
