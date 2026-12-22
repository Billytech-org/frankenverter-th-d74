#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""List the C674x run-time library calls (float/int division, remainder, conversions) in a TI CGT build, by C source
line. Compiles each file with the benchmark's options plus a C-source interlist (-ss) into a scratch directory, then
reports each call with the source line just above it.
    dsp/divsites.py [OUTDIR] [FILES...]      default: build/dsp/asm, dsp/fv_bench.c src/fv_voc_own.c
"""
import os, re, subprocess, sys, collections
CGT = os.environ.get("CGT", "/opt/ti/ti-cgt-c6000_8.5.0.LTS")
out = sys.argv[1] if len(sys.argv) > 1 else "build/dsp/asm"
files = sys.argv[2:] or ["dsp/fv_bench.c", "src/fv_voc_own.c"]
os.makedirs(out, exist_ok=True)
OPT = ("-mv6740 --abi=eabi --c99 --mem_model:data=far --preinclude=dsp/ti_compat.h -O3 --opt_for_speed=5 "
       "--fp_mode=relaxed -q --diag_suppress=179,552,1311,238,191 -k -ss").split()
LIB = re.compile(r"CALLP?\s+\.\S+\s+(__c6xabi_\w+|_?_?(?:divf|divd|remi|divi|divu|remu|sqrtf?|logf?|expf?|powf?)\b)")
SRC = re.compile(r"^;\s*(\d+)\s*\|\s?(.*)$")
FILE = re.compile(r'^\s*\.dwpsn\s+file\s+"([^"]+)"')
hits = collections.Counter()
for f in files:
    subprocess.run([f"{CGT}/bin/cl6x", *OPT, f"--include_path={CGT}/include", f"-fr={out}", f"-fs={out}", "-c", f],
                   check=True)
    last, fn = "?", os.path.basename(f)
    for line in open(os.path.join(out, os.path.splitext(os.path.basename(f))[0] + ".asm"), errors="replace"):
        m = FILE.match(line)
        if m: fn = os.path.basename(m.group(1))
        m = SRC.match(line)
        if m: last = f"{fn}:{m.group(1)}  {m.group(2).strip()[:90]}"
        m = LIB.search(line)
        if m: hits[(m.group(1), last)] += 1
for (fn, src), n in sorted(hits.items(), key=lambda kv: (kv[0][0], kv[0][1])):
    print(f"{fn:18s} x{n}  {src}")
