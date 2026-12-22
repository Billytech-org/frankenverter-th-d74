#!/usr/bin/env python3
"""refcover.py - audit B7 / B9 / B10: every static reference addrrefs.py finds to a relocated table must be a hook
site: a `lit` load's pool word a `word` hook, an `adr` / `add-pc` a `bytes` hook, a raw `word` outside the table a
`word` hook. Derived `track` lines and hits inside the table or merely near it are ignored. --data ADDR names a raw
word that Step 1 proved is data (no load reaches it, e.g. font bitmaps); it is listed, not required.

    python3 $TH/tools/addrrefs.py LO HI | python3 tests/refcover.py arm/patch/hooks.json LO HI [--data ADDR ...]
Prints "N references, M sites, all hooked (K data words)" and exits 0, or lists each reference without a hook and
exits 1.
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import json
import re
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("hooks")
    ap.add_argument("lo", type=lambda s: int(s, 0))
    ap.add_argument("hi", type=lambda s: int(s, 0))
    ap.add_argument("--data", action="append", default=[], type=lambda s: int(s, 0))
    a = ap.parse_args()
    hooks = json.load(open(a.hooks))["hooks"]
    word_sites = {int(h["site"], 16) for h in hooks if h["type"] == "word"}
    byte_sites = {int(h["site"], 16) for h in hooks if h["type"] == "bytes"}
    refs, sites, data, missing = 0, set(), 0, []
    for line in sys.stdin:
        m = re.match(r"(0x[0-9A-Fa-f]+):\s+(\S+)\s+(.*?)\s*$", line)
        if not m or not m.group(3).endswith(" in"):
            continue                                   # "near" hits and derived lines
        at, kind, rest = int(m.group(1), 16), m.group(2), m.group(3)
        if kind == "track" or a.lo <= at < a.hi:
            continue
        if kind == "word" and at in a.data:
            data += 1
            print("DATA " + line.rstrip())
            continue
        refs += 1
        pool = re.search(r"word@(0x[0-9A-Fa-f]+)", rest)
        if kind in ("lit", "armlit") and pool:
            need = int(pool.group(1), 16)
            ok = need in word_sites
        elif kind in ("adr", "add-pc"):
            need, ok = at, at in byte_sites
        elif kind == "word":
            need, ok = at, at in word_sites
        else:
            need, ok = at, False                       # branch or unknown form: always report
        sites.add(need)
        if not ok:
            missing.append(line.rstrip())
    for x in missing:
        print("NOT HOOKED " + x)
    print(f"{refs} references, {len(sites)} sites, " + ("all hooked" if not missing else f"{len(missing)} not hooked")
          + f" ({data} data words)")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
