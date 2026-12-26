#!/usr/bin/env python3
"""webrecord.py - write the web patcher payload's provenance record (build/web/BUILD.json). `make web-payload`.

    python3 tools/webrecord.py OUT.json

What the record states, each read from the build rather than assumed:
  commit / tree_clean   git HEAD and whether the working tree had uncommitted changes to tracked files
  dsp_variant           'cwrx' when build/hook-cw/fv_hook.out carries the CW receiver (fvc_pub in its map)
  ambe2                 whether the DSP module contains the AMBE+2 coder (vambe_* symbols in its map)
  callsigns             'none' when the linked ARM patch holds no call sign (fv_cs_dir and fv_nx_dir all zero:
                        FV_CS_CSV=none FV_NXDN_CSV=none)
  sky_callsigns         the same check on the Sky Command variant (build/arm/patch-sky)
  sha256                of every payload file, so web/tools/sync-payload.sh --check can prove the copy

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""
import hashlib
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.environ.get("FV_WEB_HOOK", "build/hook-cw")
FILES = {"fv_hook.out": HOOK + "/fv_hook.out", "patch.json": "build/arm/patch/patch.json",
         "patch.bin": "build/arm/patch/patch.bin",
         # the same ARM patch with Sky Command (FV_SKYCMD=1), the page's opt-in variant; the DSP module is shared
         "sky/patch.json": "build/arm/patch-sky/patch.json", "sky/patch.bin": "build/arm/patch-sky/patch.bin"}


def git(*a):
    try:
        return subprocess.run(["git", "-C", ROOT, *a], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    hmap = open(os.path.join(ROOT, HOOK, "fv_hook.map")).read()
    pj = json.load(open(os.path.join(ROOT, "build/arm/patch/patch.json")))
    # the call-sign table, read from the linked image: fv_cs_call holds 4 bytes a call sign (tools/fvcs.py FORMAT)
    def table(d):
        return (open(os.path.join(ROOT, d, "patch.map")).read(), open(os.path.join(ROOT, d, "patch.bin"), "rb").read(), d)
    std, skyv = table("build/arm/patch"), table("build/arm/patch-sky")
    # fv_cs_dir[p] is the first record index of page p and its last entry is the record count (tools/fvcs.py
    # FORMAT); an empty table is all zeros. Read it out of patch.bin, which loads at 0xC016E000.
    # The NXDN table (fv_nx_dir, tools/fvcs.py) has the same shape: both must be empty for "none".

    def records(sym, t):
        amap, pbin, d = t
        m = re.search(r"\.rodata\.%s\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)" % sym, amap)
        if not m:
            sys.exit(f"webrecord: no .rodata.{sym} in {d}/patch.map - cannot tell what the table holds")
        a, n = int(m.group(1), 16) - 0xC016E000, int(m.group(2), 16)
        return int.from_bytes(pbin[a:a + n][-4:], "little")

    def signs(t):
        n_cs, n_nx = records("fv_cs_dir", t), records("fv_nx_dir", t)
        return "none" if n_cs == 0 and n_nx == 0 else "%d call signs, %d NXDN call signs" % (n_cs, n_nx)
    if b"SKY " in std[1] and b"Push [0] to start" in std[1]:
        sys.exit("webrecord: build/arm/patch carries Sky Command - the standard variant must be built without FV_SKYCMD")
    if b"Push [0] to start" not in skyv[1]:
        sys.exit("webrecord: build/arm/patch-sky does not carry Sky Command - build it with FV_SKYCMD=1")
    rec = {
        "commit": git("rev-parse", "HEAD"),
        "tree_clean": git("status", "--porcelain", "--untracked-files=no") == "",
        "dsp_variant": "cwrx" if " fvc_pub" in hmap else "plain",
        "ambe2": "vambe_" in hmap,
        "callsigns": signs(std),
        "sky_callsigns": signs(skyv),
        "firmware": pj.get("firmware", ""),
        "sha256": {f: hashlib.sha256(open(os.path.join(ROOT, p), "rb").read()).hexdigest() for f, p in FILES.items()},
    }
    with open(sys.argv[1], "w") as f:
        json.dump(rec, f, indent=1)
    print(json.dumps({k: v for k, v in rec.items() if k != "sha256"}))


if __name__ == "__main__":
    main()
