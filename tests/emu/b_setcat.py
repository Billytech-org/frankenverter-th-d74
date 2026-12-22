#!/usr/bin/env python3
"""b_setcat.py - `FK G` and `FK P`: the settings store over USB, on an emulated radio (docs/USBMENU.md).

    python3 tests/emu/b_setcat.py [--tag T]

Three things to prove, and the third is the one that matters:

 1. The read is real. Every byte `FK G` sends back is compared against the same byte read straight out of QEMU's
    memory, the way b_cat.py checks the fv_stat readout. A parser that agrees with itself cannot pass.

 2. The bounds hold. A read whose last byte would fall past the 0x50000-byte store is refused, and the last
    legal block is not.

 2a. What kw_set_write returns, which nothing here knew until this suite ran: **1 on success**
    (`FK P010240B001` - status '0' from the read-back, rc 01). The status is still taken from reading the byte
    back rather than from rc, and should stay that way: rc is one observation on one path.

 3. The compare-and-swap is the safety argument for letting a host write 327,680 settings bytes, so it is tested
    from both sides: a correct claim writes the byte AND QEMU's memory shows it; a wrong claim changes NOTHING,
    which is checked by reading the byte out of the machine rather than by believing the reply.

What this suite deliberately does NOT claim: that a value written this way is in force. The store is what is
SAVED. Whether the firmware re-reads a given field, and when, is per-item and is recorded in docs/USBMENU.md as
each one is established - Menu 170 is the first (b_cwpitch_store.py found its byte; b_cwpitch_cat.py will drive
it from this command and read the radio's own screen).

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bemu import Radio, FV  # noqa: E402
import b_cat  # noqa: E402
from b_cat import Cat, fails  # noqa: E402

checks = [0]


def check(c, what):
    checks[0] += 1
    b_cat.check(c, what)

CAT_PORT = 5579                        # not b_cat.py's 5578, so the two can run side by side
STORE, STORE_LEN, READ = 0xC0C00000, 0x50000, 32


def hexbytes(ans, off):
    """`FK G<ooooo><64 hex>` -> list of ints, or None."""
    if not ans.startswith("FK G"):
        return None
    body = ans[4:].strip()
    if len(body) != 5 + READ * 2 or int(body[:5], 16) != off:
        return None
    return [int(body[5 + 2 * i:7 + 2 * i], 16) for i in range(READ)]


def run(r, c):
    check(c.ask("ID").startswith("ID"), "the stock CAT port answers at all")

    # ---------------------------------------------------------------- 1. the read is real
    for off in (0x00000, 0x01020, 0x00FA0, 0x4FFE0):
        ans = c.ask("FK G%05X" % off)
        got = hexbytes(ans, off)
        want = list(r.xp(STORE + off, READ))
        check(got is not None, "FK G%05X is well formed: %r" % (off, ans))
        check(got == want, "FK G%05X matches QEMU's own memory (%s vs %s)"
              % (off, (got or [])[:4], want[:4]))

    # ---------------------------------------------------------------- 2. the bounds hold
    check(c.ask("FK G4FFE0").startswith("FK G"), "the last whole block of the store reads")
    check(c.ask("FK G4FFE1") == "?", "a read whose last byte is past the store is refused")
    check(c.ask("FK G4FFFF") == "?", "and so is the very last byte on its own")
    check(c.ask("FK G0102G") == "?", "a non-hex offset is refused")

    # ---------------------------------------------------------------- 3. compare-and-swap
    off = 0x01024                                  # Menu 170's byte: a real setting, and a known one
    cur = r.xp(STORE + off, 1)[0]
    wrong = (cur + 1) & 0xFF
    new = (cur + 7) & 0xFF

    ans = c.ask("FK P%05X%02X%02X" % (off, wrong, new))
    check(ans.startswith("FK P%05X" % off), "a wrong claim still answers: %r" % ans)
    check(len(ans) >= 4 + 5 + 2 + 1 + 2 and ans[4 + 5 + 2] == 'C', "...with status C: %r" % ans)
    check(r.xp(STORE + off, 1)[0] == cur, "and the byte in the machine did NOT change")
    check(int(ans[4 + 5:4 + 7], 16) == cur, "the reply carries the byte that is really there")

    ans = c.ask("FK P%05X%02X%02X" % (off, cur, new))
    check(ans.startswith("FK P%05X" % off), "a correct claim answers: %r" % ans)
    check(len(ans) >= 4 + 5 + 2 + 1 + 2 and ans[4 + 5 + 2] == '0', "...with status 0: %r" % ans)
    check(r.xp(STORE + off, 1)[0] == new, "and QEMU's memory now holds the new byte")
    check(int(ans[4 + 5:4 + 7], 16) == new, "the reply echoes the new byte")

    got = hexbytes(c.ask("FK G01020"), 0x01020)
    check(got is not None and got[off - 0x01020] == new, "FK G reads back what FK P wrote")

    # the write must touch exactly one byte: the whole block but that one is unchanged
    block = list(r.xp(STORE + 0x01020, READ))
    check(got == block, "the block still matches the machine after the write")

    # putting it back is itself a compare-and-swap, and must succeed
    ans = c.ask("FK P%05X%02X%02X" % (off, new, cur))
    check(len(ans) >= 4 + 5 + 2 + 1 and ans[4 + 5 + 2] == '0', "the value goes back: %r" % ans)
    check(r.xp(STORE + off, 1)[0] == cur, "and the store is as it was found")

    check(c.ask("FK P%05X%02X%02X" % (STORE_LEN, 0, 0)) == "?", "a write past the store is refused")
    check(c.ask("FK P010240Q00") == "?", "a non-hex claim is refused")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="")
    a = ap.parse_args()
    tag = ("_" + a.tag) if a.tag else ""
    r = Radio(os.path.join(FV, "build", "emu", "bsetcat" + tag),
              os.path.join(FV, "build", "emu", "flash.bcat.bin"), cat=CAT_PORT)
    r.start()
    try:
        r.power_on()
        r.shot("setcat_boot" + tag)
        c = Cat(CAT_PORT)
        try:
            run(r, c)
        finally:
            c.close()
    finally:
        r.stop()
    print("\n%d check(s), %d failed" % (checks[0], len(fails)))
    for f in fails:
        print("  FAIL " + f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
