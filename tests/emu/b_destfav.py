#!/usr/bin/env python3
"""b_destfav.py - the destination picker's favourites and its grouped DMR rows (docs/DESTINATIONS.md section 7).

The owner's choice of 2026-12-19: (i) FAVOURITES, his own talkgroups and rooms above the built-in rows of
F + [*MHz], set over USB; (ii) MORE BUILT-IN DMR TALKGROUPS, grouped so the list stays usable.

    S1  the favourites' store range 0x0F00-0x0F9F is 0xFF on a booted radio, in RAM and in flash
    S2  ...and stays 0xFF through menu changes (170, 101, 906 both ways), MODE presses and a VFO step:
        a whole-store diff names every byte the stock firmware moved, and none is in the range
    E1  no favourites: the list is 6 modes + the table, exactly as before
    F1  tools/fvfav.py writes five favourites over the emulated USB (FK G / FK P), reads them back, and the
        bytes reach the flash journal (chunk 0x00F), not just RAM
    F2  the list re-reads them when it opens: 6 + 5 + table rows; screenshots on Black and White
    F3  a favourite row picked with the keys sets the mode AND the destination, exactly as a built-in row
    F4  reopening lands on the favourite in use; FK N picks favourites of the other modes the same way
    F5  the built-in rows below still work, shifted by the favourites
    G1  a group heading is not a destination: FK N refuses it (FB), and ENT on it changes nothing and leaves
        the list open
    G2  the grouped DMR rows scroll and select (a state talkgroup deep in the list)
    X1  a block with a bad check, all 0xFF, a wrong version, or valid-but-junk entries: no junk rows, ever
    P1  Menu 800 saves the block to the card and Menu 810 brings it back (--skip-card leaves the card out: on
        2026-12-19 every Menu 800 save in the emulator ended in a firmware SWRST, the unchanged image too)
    P2  a power cycle (a new QEMU on the same flash) keeps them, and the list shows them
    P3  a Full Reset (Menu 999): the range is either kept or erased, never anything else

usage: python3 tests/emu/b_destfav.py [--suffix S] [--skip-slow | --only-slow] [--skip-card]

Screenshots: TH-D74 journey images destfav_* (bemu, never overwritten), 2x copies of the picker shots in
docs/journey/img/destfav_*_x2.png.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary   (c) 2026 Billy G. Alexander
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from bemu import Radio, FV, TH, WORK, arm_sym  # noqa: E402
from b_cat import to_dv, Cat  # noqa: E402
import b_menu  # noqa: E402
from b_cid3a import set_bg  # noqa: E402
import b_dest  # noqa: E402
import fvfav  # noqa: E402

CAT_PORT = 5584                        # its own: not 1234 (IC-705), 5578/5579/5581/5582/5583 (other gates)
PICK, SCREEN = b_dest.PICK, b_dest.SCREEN
MODES = b_dest.MODES
STORE, STORE_LEN = 0xC0C00000, 0x50000
FAV = STORE + fvfav.OFF
E_DMR_TG, E_P25_TG, E_NXDN_TG, E_DGID, E_M17 = 4, 14, 19, 21, 23
CROPS = os.path.join(FV, "docs", "journey", "img")
FAVS = [("DMR", "31015", "Central AL"), ("P25", "10300", ""), ("YSF", "2", "US Amer"),
        ("NXDN", "65000", "NXDN WW"), ("M17", "M17-M17", "")]
fails = []
A = None


def check(c, what):
    print(("PASS " if c else "FAIL ") + what, flush=True)
    if not c:
        fails.append(what)
    return bool(c)


def say(s):
    print(s, flush=True)


def le(b, off, n):
    return sum(b[off + i] << (8 * i) for i in range(n))


def store(r, name):
    return r.mem(STORE, STORE_LEN, name)


def flash_store(r, name):
    """The store as the radio would load it at the next boot: decoded from the flash journal QEMU writes."""
    out = os.path.join(r.d, name)
    subprocess.run([sys.executable, os.path.join(TH, "emu", "settings_store.py"), "dump",
                    os.path.join(r.d, "flash.bin"), out], check=True, capture_output=True)
    return open(out, "rb").read()


def runs(a, b):
    out, i = [], 0
    while i < len(a):
        if a[i] != b[i]:
            j = i
            while j < len(a) and a[j] != b[j]:
                j += 1
            out.append((i, j))
            i = j
        else:
            i += 1
    return out


def nfav(r):
    return int.from_bytes(r.xp(arm_sym("fv_nfav"), 4), "little")


def last(r):
    return r.xp(arm_sym("fv_kinds_extra") + 2, 1)[0]


def fvfav_cli(*argv):
    """tools/fvfav.py itself, as the owner runs it, against the emulator's USB CAT socket."""
    p = subprocess.run([sys.executable, os.path.join(FV, "tools", "fvfav.py"), "127.0.0.1:%d" % CAT_PORT]
                       + list(argv), capture_output=True, text=True)
    say("  $ fvfav.py %s -> rc %d\n%s" % (" ".join(argv), p.returncode,
                                          "\n".join("    " + x for x in (p.stdout + p.stderr).splitlines())))
    return p.returncode, p.stdout


def fk_n(row):
    c = Cat(CAT_PORT)
    try:
        rep = c.ask("FK N%02X" % row)
    finally:
        c.s.close()
    return int(rep[6:8], 16), int(rep[8:10], 16), rep


def shot2x(r, name):
    """The full shot (bemu, TH-D74 journey images) and a 2x copy in this repo's docs/journey/img."""
    from PIL import Image
    png = r.shot(name + A.suffix)
    out = os.path.join(CROPS, name + A.suffix + "_x2.png")
    if os.path.exists(out):
        raise SystemExit(f"b_destfav: {out} exists; not overwriting")
    im = Image.open(png).convert("RGB")
    im.resize((im.width * 2, im.height * 2), Image.NEAREST).save(out)
    say(f"SHOT {png} | {out}")
    return png


def open_at(r, row):
    """Open the list and walk the cursor to `row`; returns the picker state."""
    st = b_dest.open_list(r)
    total = last(r) + 1
    for _ in range((row - st[1]) % total):
        r.keys("DOWN")
        time.sleep(0.15)
    time.sleep(0.6)
    r.settle()
    return r.xp(PICK, 3)


# ---------------------------------------------------------------------------------------------- the rows
def rows_store_unused(r):
    s0 = store(r, "s0.bin")
    f0 = flash_store(r, "f0.bin")
    check(s0[fvfav.OFF:fvfav.OFF + fvfav.LEN] == b"\xff" * fvfav.LEN,
          "S1 0x0F00-0x0F9F is 0xFF in RAM on a booted radio")
    check(f0[fvfav.OFF:fvfav.OFF + fvfav.LEN] == b"\xff" * fvfav.LEN,
          "S1 ...and in the store the flash journal holds")
    # menu changes, a background flip each way, MODE and a VFO step, then the whole store again
    b_menu.menu(r, "1", "7", "0")
    r.keys("DOWN")
    time.sleep(1.2)
    r.keys("ENT")
    time.sleep(2)
    b_menu.leave_menu(r)
    b_menu.menu(r, "1", "0", "1")
    r.keys("DOWN")
    time.sleep(1.2)
    r.keys("ENT")
    time.sleep(2)
    b_menu.leave_menu(r)
    set_bg(r, True)
    set_bg(r, False)
    for _ in range(2):
        r.keys("MODE")
        time.sleep(3)
    to_dv(r, "S2")
    r.keys("UP")
    time.sleep(2)
    r.keys("DOWN")
    time.sleep(3)
    s1 = store(r, "s1.bin")
    time.sleep(3)
    f1 = flash_store(r, "f1.bin")
    moved = runs(s0, s1)
    say("INFO S2 the stock firmware moved %d run(s) of the store: %s" % (
        len(moved), ", ".join("0x%05X+%d" % (a, b - a) for a, b in moved[:24])))
    inside = [x for x in moved if x[0] < fvfav.OFF + fvfav.LEN and x[1] > fvfav.OFF]
    check(moved and not inside, "S2 %d store run(s) changed and none of them touches 0x0F00-0x0F9F%s"
          % (len(moved), "" if not inside else ": %s" % inside))
    fmoved = runs(f0, f1)
    say("INFO S2 the flash journal's copy moved %d run(s): %s" % (
        len(fmoved), ", ".join("0x%05X+%d" % (a, b - a) for a, b in fmoved[:24])))
    check(f1[fvfav.OFF:fvfav.OFF + fvfav.LEN] == b"\xff" * fvfav.LEN,
          "S2 and the flash journal's copy of 0x0F00-0x0F9F is still 0xFF (Frank's own MODE save rewrites chunk "
          "0x00F for 0x0FA0-0x0FFF; the range below it must come through untouched)")


def rows_favourites(r, n_dest):
    # ---- E1. none yet
    b_dest.open_list(r)
    check(nfav(r) == 0 and last(r) == MODES + n_dest - 1,
          "E1 no favourites: %d, and the list is %d rows (6 modes + %d)" % (nfav(r), last(r) + 1, n_dest))
    b_dest.to_main(r)

    # ---- F1. written over USB with the owner's tool
    for m, d, l in FAVS:
        rc, out = fvfav_cli("add", m, d, *(["--label", l] if l else []))
        check(rc == 0 and "read back and verified" in out, "F1 fvfav.py add %s %s: written and verified" % (m, d))
    want = fvfav.encode([fvfav.Fav(m, d, l) for m, d, l in FAVS])
    ram = r.xp(FAV, fvfav.LEN)
    check(ram == want, "F1 the store holds exactly the block fvfav.py encoded")
    time.sleep(3)
    fl = flash_store(r, "f_fav.bin")
    check(fl[fvfav.OFF:fvfav.OFF + fvfav.LEN] == want,
          "F1 and so does the flash journal - FK P went through the store API, not into RAM only")
    rc, out = fvfav_cli("list")
    check(rc == 0 and "valid, 5 favourite(s)" in out, "F1 fvfav.py list reads five back")

    # ---- F2. the list re-reads them at open
    total = MODES + 5 + n_dest
    st = b_dest.open_list(r)
    check(nfav(r) == 5 and last(r) == total - 1,
          "F2 the list re-read them when it opened: %d favourites, %d rows" % (nfav(r), last(r) + 1))
    b_dest.to_main(r)
    st = open_at(r, MODES + 4)
    check(st[1] == MODES + 4, "F2 the cursor is on the last favourite (row %d, top row %d)" % (st[1], st[2]))
    shot2x(r, "destfav_black_favs")
    b_dest.to_main(r)

    # ---- F3. a favourite picked with the keys: DMR 31015, the first favourite
    before = r.astat()["dest_picks"]
    st = open_at(r, MODES + 0)
    r.keys("ENT")
    time.sleep(2.5)
    r.settle()
    v1, e = r.settings()
    ur, r1, r2 = b_dest.route(r)
    check(st[1] == MODES and le(e, E_DMR_TG, 4) & 0xFFFFFF == 31015,
          "F3 the favourite row wrote its talkgroup: Menu 651 reads %d" % (le(e, E_DMR_TG, 4) & 0xFFFFFF))
    check(r1.strip() == "DMR2C1", "F3 and switched band A to DMR: RPT1 %r" % r1)
    check(r.astat()["dest_picks"] == before + 1, "F3 counted as a destination pick, like a built-in row")
    check(r.xp(SCREEN, 1)[0] == 0, "F3 and the list closed, as a pick does")
    # ---- F4. reopen: the favourite in use, not the built-in row (31015 is also a built-in Alabama row)
    st = b_dest.open_list(r)
    check(st[1] == MODES, "F4 reopening lands on the favourite in use (row %d)" % st[1])
    b_dest.to_main(r)
    for i, (mode, field, n, want) in enumerate([("P25", E_P25_TG, 2, 10300), ("YSF", E_DGID, 1, 2),
                                                ("NXDN", E_NXDN_TG, 2, 65000)]):
        row = MODES + 1 + i
        got, cnt, rep = fk_n(row)
        v1, e = r.settings()
        _ur, r1, _r2 = b_dest.route(r)
        check(got == row and le(e, field, n) == want and cnt == total,
              "F4 FK N%02X picks the %s favourite: %d, route %r, %d rows reported" % (row, mode, le(e, field, n),
                                                                                     r1.strip(), cnt))
    got, cnt, rep = fk_n(MODES + 4)
    v1, e = r.settings()
    check(got == MODES + 4 and bytes(e[E_M17:E_M17 + 8]) == b"M17-M17 ",
          "F4 FK N picks the M17 favourite: destination %r" % bytes(e[E_M17:E_M17 + 8]))
    _ur, r1, _r2 = b_dest.route(r)
    check(r1.strip().startswith("M17"), "F4 and the route is M17: %r" % r1)

    # ---- F5. the built-in rows, shifted by five
    row = b_dest.row_of(1, 3147) + 5
    got, cnt, rep = fk_n(row)
    v1, e = r.settings()
    check(got == row and le(e, E_DMR_TG, 4) & 0xFFFFFF == 3147,
          "F5 a built-in row below the favourites still sets its talkgroup (Tennessee 3147, row %d)" % row)
    return total


def rows_groups(r, total):
    heads = [MODES + 5 + i for i, d in enumerate(b_dest.dest_rows()) if d[0] == 0]
    say("INFO the heading rows are %s" % heads)
    v1, e0 = r.settings()
    picks = r.astat()["dest_picks"]
    got, cnt, rep = fk_n(heads[-1])
    check(got == 0xFB, "G1 FK N refuses a heading row (FB): %r" % rep)
    st = open_at(r, heads[-1])
    shot2x(r, "destfav_black_heading")
    r.keys("ENT")
    time.sleep(2)
    v1, e1 = r.settings()
    check(st[1] == heads[-1] and r.xp(SCREEN, 1)[0] == 0x0D and e1 == e0 and r.astat()["dest_picks"] == picks,
          "G1 ENT on '[DMR States]' changes nothing and the list stays open (screen %#x)" % r.xp(SCREEN, 1)[0])
    # ---- G2. walk on into the states and pick one with the keys
    t0 = time.time()
    target = b_dest.row_of(1, 3156) + 5                            # Wyoming, the last state
    for _ in range(target - heads[-1]):
        r.keys("DOWN")
        time.sleep(0.15)
    time.sleep(0.6)
    st = r.xp(PICK, 3)
    say("INFO G2 %d DOWN presses in %.1f s; top row %d" % (target - heads[-1], time.time() - t0, st[2]))
    r.keys("ENT")
    time.sleep(2.5)
    v1, e = r.settings()
    check(st[1] == target and le(e, E_DMR_TG, 4) & 0xFFFFFF == 3156,
          "G2 the grouped rows scroll and select: row %d, Menu 651 reads %d" % (st[1], le(e, E_DMR_TG, 4) & 0xFFFFFF))
    b_dest.to_main(r)


def rows_white(r):
    set_bg(r, True)
    b_dest.to_main(r)
    open_at(r, MODES + 4)
    shot2x(r, "destfav_white_favs")
    b_dest.to_main(r)
    heads = [MODES + 5 + i for i, d in enumerate(b_dest.dest_rows()) if d[0] == 0]
    open_at(r, heads[0])
    shot2x(r, "destfav_white_heading")
    b_dest.to_main(r)
    set_bg(r, False)


def rows_garbage(r, n_dest):
    good = r.xp(FAV, fvfav.LEN)

    def rows_with(block, what, want_n):
        r.poke(FAV, block)
        b_dest.open_list(r)
        n = nfav(r)
        check(n == want_n and last(r) == MODES + want_n + n_dest - 1,
              "X1 %s: %d favourite(s) shown, %d rows" % (what, n, last(r) + 1))
        b_dest.to_main(r)

    bad = bytearray(good)
    bad[fvfav.HDR + 10] ^= 0x01                                    # one label bit, check not repaired
    rows_with(bytes(bad), "one byte changed, check not repaired", 0)
    rows_with(b"\xff" * fvfav.LEN, "all 0xFF (never written)", 0)
    v2 = bytearray(good)
    v2[2] = 2
    v2[fvfav.CHECK] = (v2[fvfav.CHECK] - 1) & 0xFF
    rows_with(bytes(v2), "a version-2 block", 0)
    junk = bytearray(good)
    junk[fvfav.HDR + 1 * fvfav.ENT] = 9                            # slot 2: no such mode
    junk[fvfav.HDR + 2 * fvfav.ENT + 1] = 200                      # slot 3: YSF DG-ID 200
    junk[fvfav.HDR + 4 * fvfav.ENT + 2] = ord("a")                 # slot 5: lower case in an M17 name
    junk[fvfav.CHECK] = 0
    junk[fvfav.CHECK] = (0x100 - sum(junk)) & 0xFF
    rows_with(bytes(junk), "valid block, three junk slots", 2)
    r.poke(FAV, good)


def rows_saveload(r, want):
    b_menu.menu(r, "8", "0", "0")
    r.keys("ENT")
    time.sleep(4)
    r.keys("ENT")
    time.sleep(25)
    r.keys("AB")
    time.sleep(3)
    card = os.path.join(r.d, "card.img")
    names = subprocess.run(["7z", "l", card], capture_output=True, text=True).stdout
    d74 = re.findall(r"(\S+\.d74)", names)
    blob = b""
    if d74:
        subprocess.run(["7z", "e", "-y", "-o" + os.path.join(r.d, "card"), card, d74[-1]], capture_output=True)
        blob = open(os.path.join(r.d, "card", os.path.basename(d74[-1])), "rb").read()
    check(blob[0x100 + fvfav.OFF:0x100 + fvfav.OFF + fvfav.LEN] == want,
          "P1 Menu 800 wrote the favourites into the .d74 file (%s)" % (d74[-1] if d74 else "no file"))
    r.poke(FAV, b"\xff" * fvfav.LEN)                               # RAM only: Menu 810 has to bring it back
    b_menu.menu(r, "8", "1", "0")
    r.keys("ENT")
    time.sleep(4)
    r.keys("ENT")
    time.sleep(30)
    r.keys("AB")
    time.sleep(3)
    check(r.xp(FAV, fvfav.LEN) == want, "P1 Menu 810 loaded them back from the card")
    b_menu.leave_menu(r)


def main():
    global A
    ap = argparse.ArgumentParser()
    ap.add_argument("--suffix", default="")
    ap.add_argument("--skip-slow", action="store_true", help="leave out P1-P3 (save/load, power cycle, reset)")
    ap.add_argument("--only-slow", action="store_true", help="only P1-P3")
    ap.add_argument("--skip-card", action="store_true",
                    help="leave out P1's Menu 800 / 810. On 2026-12-19 every Menu 800 save in this emulator ended in a "
                         "firmware SWRST - the unchanged HEAD image too, with the DSP simulator on or off - so P1 "
                         "cannot run until that is fixed (docs/LESSONS.md)")
    A = ap.parse_args()
    n_dest = b_dest.dest_n()
    say("INFO table: %d rows (%d headings); with 5 favourites the list is %d rows"
        % (n_dest, sum(1 for d in b_dest.dest_rows() if d[0] == 0), MODES + 5 + n_dest))
    want = fvfav.encode([fvfav.Fav(m, d, l) for m, d, l in FAVS])
    if not A.only_slow:
        d1 = os.path.join(FV, "build", "emu", "destfav" + A.suffix)
        r = Radio(d1, os.path.join(FV, "build", "emu", "flash.bcat.bin"), cat=CAT_PORT)
        r.start()
        try:
            r.power_on()
            time.sleep(8)
            check(to_dv(r, "DV"), "band A is in DV, where F + [*MHz] is Frank's")
            r.settle()
            rows_store_unused(r)
            total = rows_favourites(r, n_dest)
            rows_groups(r, total)
            rows_white(r)
            rows_garbage(r, n_dest)
        finally:
            r.stop()
    if not A.skip_slow:
        # ---- P1 in a session of its own: a card save late in a long emulated run tripped a firmware SWRST
        #      (2026-12-19, after ~27 min of QEMU), so it starts from a fresh boot and does nothing else.
        d1 = os.path.join(FV, "build", "emu", "destfav_p" + A.suffix)
        r = Radio(d1, os.path.join(FV, "build", "emu", "flash.bcat.bin"), cat=CAT_PORT)
        r.start()
        try:
            r.power_on()
            time.sleep(8)
            to_dv(r, "P1")
            for m, d, l in FAVS:
                fvfav_cli("add", m, d, *(["--label", l] if l else []))
            check(r.xp(FAV, fvfav.LEN) == want, "P1 five favourites written over USB")
            time.sleep(3)
            if not A.skip_card:
                rows_saveload(r, want)
        finally:
            r.stop()
        # ---- P2. a power cycle: a new QEMU on the flash the first one wrote
        keep = os.path.join(FV, "build", "emu", "destfav_cycle_src.bin")
        shutil.copy(os.path.join(d1, "flash.bin"), keep)
        r = Radio(os.path.join(FV, "build", "emu", "destfav2" + A.suffix), keep, cat=CAT_PORT)
        r.start()
        try:
            r.power_on()
            time.sleep(8)
            to_dv(r, "P2")
            check(r.xp(FAV, fvfav.LEN) == want, "P2 after a power cycle the store holds the favourites")
            b_dest.open_list(r)
            check(nfav(r) == 5, "P2 and the list shows them (%d)" % nfav(r))
            b_dest.to_main(r)
            # ---- P3. Full Reset
            b_menu.menu(r, "9", "9", "9")
            r.keys("DOWN")
            time.sleep(1.5)
            r.keys("ENT")
            time.sleep(3)
            r.keys("ENT")
            time.sleep(45)
            blk = r.xp(FAV, fvfav.LEN)
            state = "kept" if blk == want else "erased" if blk == b"\xff" * fvfav.LEN else "OTHER: " + blk.hex()
            check(state in ("kept", "erased"), "P3 Full Reset: the favourites block is %s" % state)
            s = store(r, "s_reset.bin")
            check(s[fvfav.OFF:fvfav.OFF + fvfav.LEN] in (want, b"\xff" * fvfav.LEN),
                  "P3 nothing else was written into 0x0F00-0x0F9F")
            say("INFO P3 after the reset 0x0FA0-0x0FFF reads %s" % s[0xFA0:0xFB0].hex())
        finally:
            r.stop()
    print("\n%d failed" % len(fails), flush=True)
    for f in fails:
        print("  " + f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
