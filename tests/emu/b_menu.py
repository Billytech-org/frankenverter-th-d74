#!/usr/bin/env python3
"""b_menu.py - part B Task 8: the Frank menu (group 6 Digital, pages 65-69, items 650-691, and 655).

The item table, the group-6 page table and the number / text / list editor maps and descriptors are relocated
copies with Frank's entries appended (audit B7/B9/B10); the names come from the name hook; items 201-214 are
mapped to group 6 (B13) and a saved menu index is always a stock item (B14).

    python3 tests/emu/b_menu.py [--randram SEED] [--suffix S]

Sessions, one QEMU at a time: `ref` (stock emu/build/flash.k.call.bin, reference screens for M22), `menu`
(build/emu/flash.b.bin, rows M1-M20 and M23), `cycle` (M12: a second start from the menu run's own flash), `stock`
(M21: Kenwood's image with the patched run's settings sectors). Screenshots ch36_t8_* (never overwritten).
SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
from bemu import Radio, FV, TH  # noqa: E402
import b_gate  # noqa: E402
import frankcfg  # noqa: E402
from b_gate import check, log  # noqa: E402
from b_picker import same_below_status, screen  # noqa: E402

MENU_GROUP = 0xC235E332            # the current group index (0xC01301FA stores it; audit B13)
MENU_IDX = 0xC235ABAC              # the live menu item index (u16; 0xC001CC9C returns a pointer to it)
STORE_RAM = 0xC0C00000             # the settings store in RAM; 0x38C is the saved menu index (B14)
fails = b_gate.fails


# ------------------------------------------------------------------------------------------------ helpers
def ext_le(e, off, n):
    return int.from_bytes(bytes(e[off:off + n]), "little")


def menu(r, *digits, shot=None, gap=1.2):
    """MENU, then the item number: R6 proved `MENU 6 1 0` opens Menu 610 directly."""
    r.keys("MENU")
    time.sleep(2.0)
    for d in digits:
        r.keys(d)
        time.sleep(gap)
    time.sleep(1.5)
    if shot:
        r.settle()                                             # converge, do not race: see Radio.settle
        return r.shot(shot)
    return None


def leave_menu(r):
    """Back to the main screen. MENU steps out of lists and pages but **not** out of a text editor (screen 8):
    ENT does, storing what the field holds. MENU on a page list opens that page's first item, so a loop that
    only pressed MENU could walk into an editor and then type the next row's digits into it - which is what
    happened on 2026-12-10, and why this checks the screen it is on."""
    for _ in range(6):
        s = screen(r)
        if s == 0:
            return
        if s == 8:
            r.keys("ENT")
            time.sleep(2.0)
            continue
        r.keys("MENU")
        time.sleep(1.5)


TAP_GAP = 0.8           # wall seconds between keys inside the editor (the editor has no timer of its own)

# The key rows of each charset: index 0-9 are the digit keys, the eleventh row is the extra key.
# fv_menu.c installs the first three; the fourth is Kenwood's own call-sign charset at 0xC011F1D8.
ROWS_DIGITS = ["0", "1", "2", "3", "4", "5", "6", "7", "8", "9", ""]
ROWS_HEX = ["0", "1", "2ABC", "3DEF", "4", "5", "6", "7", "8", "9", ""]
ROWS_TG = ["0", "1", "2", "3", "4", "5", "6", "7P", "8", "9", ""]
ROWS_CALL = ["0", "1", "ABC2", "DEF3", "GHI4", "JKL5", "MNO6", "PQRS7", "TUV8", "WXYZ9", "-"]
# item 655 TX Freq Trim: digits with the minus sign on key 0's second press and on the extra key [*MHz].
# cell_key picks the first row that holds the character, so these rows reach '-' through key 0.
ROWS_SIGNED = ["0-", "1", "2", "3", "4", "5", "6", "7", "8", "9", "-"]
FV_TRIM_FIELD = 5                  # FV_TRIM_FIELD in arm/patch/fv_trim.h: "-1500" is the longest value


def cell_key(ch, rows):
    """The key that types `ch` and how many presses it takes (a key repeats through its own row)."""
    for k, row in enumerate(rows):
        i = row.find(ch)
        if i >= 0:
            return (str(k) if k < 10 else "MHZ", i + 1)
    raise SystemExit(f"b_menu: {ch!r} is not on this charset")


def type_value(r, text, maxlen=None, rows=ROWS_DIGITS, shot=None):
    """Enter a value in the stock text editor, by its own rules (probed on the running radio, 2026-12-10):

    * **Clear** is a long press of `[A/B]`: it empties the field and leaves the cursor on the first cell (the
      counter under the field reads `0/8`). The labels `Back` and `Clear` on the screen are long presses of the
      keys beside them, not keys of their own;
    * a key inserts its character at the cursor and pushes the rest of the field right, losing whatever falls
      off the end. The cursor does **not** move on by itself, and waiting does not move it either: there is no
      multi-tap timer (a 36 wall-second pause, five radio seconds, changed nothing);
    * `LEFT` and `RIGHT` move the cursor; pressing the same key again steps through that key's row, so `F` on
      the hex charset is four presses of `3` and `P` on the talkgroup charset is two presses of `7`;
    * `ENT` stores the field; blanks close up, and a value out of range is refused in silence.

    So: clear, then insert the characters left to right. `maxlen` is only a guard against a test asking for
    more characters than the field holds.
    """
    if maxlen is not None and len(text) > maxlen:
        raise SystemExit(f"b_menu: {text!r} is longer than the field ({maxlen})")
    r.hold("AB")                                               # Clear: empty field, cursor on the first cell
    time.sleep(1.0)
    for i, ch in enumerate(text):
        key, n = cell_key(ch, rows)
        for _ in range(n):
            r.keys(key)
            time.sleep(TAP_GAP)
        if i < len(text) - 1:
            r.keys("RIGHT")
            time.sleep(TAP_GAP)
    if shot:
        r.shot(shot)

def settings(r):
    v1, e = r.settings()
    return bytes(v1), bytes(e)


def item_row(r, digits, shot):
    """Open an item and return its screen; the caller checks the value through the settings, not the pixels."""
    menu(r, *digits, shot=shot)
    return screen(r)


def enter_settings(r, tag=""):
    """Every ID, talkgroup and code a pick can need, entered through the Frank menu with the keys (Task 10 uses
    this so its rows start from a radio whose settings were typed in, not poked)."""
    for item, text, maxlen, rows, name in (("650", "3112345", 8, ROWS_DIGITS, "DMR ID"),
                                           ("651", "91", 9, ROWS_TG, "DMR talkgroup"),
                                           ("661", "F7E", 3, ROWS_HEX, "P25 NAC"),
                                           ("662", "10200", 5, ROWS_DIGITS, "P25 talkgroup"),
                                           ("670", "1234", 5, ROWS_DIGITS, "NXDN ID"),
                                           ("672", "5", 5, ROWS_DIGITS, "NXDN talkgroup")):
        menu(r, *item)
        type_value(r, text, maxlen, rows)
        r.keys("ENT")
        time.sleep(2.5)
        leave_menu(r)
    for item, ups, name in (("652", 2, "DMR colour code"), ("671", 6, "NXDN RAN"), ("680", 12, "YSF DG-ID"),
                            ("690", 3, "M17 CAN")):
        menu(r, *item)
        for _ in range(ups):
            r.keys("UP")
            time.sleep(0.5)
        r.keys("ENT")
        time.sleep(2.5)
        leave_menu(r)
    v1, e = settings(r)
    log(f"INFO settings entered through the menu: v1 {frankcfg.parse(v1)} ext {frankcfg.parse_ext(e)}")
    if tag:
        r.shot(f"ch36_t10_settings_entered{tag}")
    return v1, e


# ------------------------------------------------------------------------------------------------ the rows
def rows_pages(r, tag):
    """M1 / M2: the group-6 page list and each Frank page."""
    menu(r, "6", shot=f"ch36_t8_menu600{tag}")
    check(screen(r) != 0, f"M1 Menu 600 opened: screen {screen(r):#x}")
    r.keys("LEFT")                                            # the page list of the current group (R2)
    time.sleep(2.0)
    r.shot(f"ch36_t8_pages{tag}")
    check(r.xp(MENU_GROUP, 1)[0] == 5, f"M1 group byte = 5 on the page list: {r.xp(MENU_GROUP, 1)[0]}")
    leave_menu(r)
    for n, page in enumerate(("65", "66", "67", "68", "69")):
        menu(r, "6", page[1], "0", shot=f"ch36_t8_page{page}{tag}")
        check(screen(r) != 0, f"M2 page {page} opened: screen {screen(r):#x}")
        leave_menu(r)


def rows_edits(r, tag):
    """M3-M10: enter every value, then read the settings back."""
    v0, e0 = settings(r)
    a0 = r.astat()["menu_saves"]

    menu(r, "6", "5", "0", shot=f"ch36_t8_650_open{tag}")      # M3: DMR ID 3112345
    type_value(r, "3112345", 8, shot=f"ch36_t8_650_edit{tag}")
    r.keys("ENT")
    time.sleep(2.5)
    r.shot(f"ch36_t8_650_done{tag}")
    leave_menu(r)
    v1, e1 = settings(r)
    check(ext_le(v1, 8, 4) & 0xFFFFFF == 3112345, f"M3 DMR ID 3112345: v1+8 = {ext_le(v1, 8, 4) & 0xFFFFFF}")
    check(r.astat()["menu_saves"] > a0, f"M3 the edit saved: menu_saves {a0} -> {r.astat()['menu_saves']}")

    menu(r, "6", "5", "1", shot=f"ch36_t8_651_open{tag}")      # M4: DMR talkgroup 91
    type_value(r, "91", 9, ROWS_TG, shot=f"ch36_t8_651_edit{tag}")
    r.keys("ENT")
    time.sleep(2.5)
    leave_menu(r)
    _, e = settings(r)
    log(f"INFO M4 extension now {frankcfg.parse_ext(bytes(e))}")
    check(ext_le(e, 4, 4) & 0xFFFFFF == 91, f"M4 DMR TG 91: ext+4 = {ext_le(e, 4, 4):#x}")

    menu(r, "6", "5", "2", shot=f"ch36_t8_652_number_editor{tag}")   # M5: colour code 3
    for _ in range(2):
        r.keys("UP")
        time.sleep(0.8)
    r.keys("ENT")
    time.sleep(2.5)
    r.shot(f"ch36_t8_652_done{tag}")
    leave_menu(r)
    _, e = settings(r)
    check(e[2] == 3, f"M5 colour code 3: ext+2 = {e[2]}")

    menu(r, "6", "5", "3", shot=f"ch36_t8_653_open{tag}")      # M6: time slot 1
    r.keys("DOWN")
    time.sleep(0.8)
    r.keys("ENT")
    time.sleep(2.5)
    leave_menu(r)
    v1, _ = settings(r)
    check(v1[4] in (1, 2), f"M6 time slot set: v1+4 = {v1[4]}")

    menu(r, "6", "6", "1", shot=f"ch36_t8_661_open{tag}")      # M7: NAC F7E (hex rows)
    type_value(r, "F7E", 3, ROWS_HEX, shot=f"ch36_t8_661_hex{tag}")
    r.keys("ENT")
    time.sleep(2.5)
    leave_menu(r)
    _, e = settings(r)
    check(ext_le(e, 12, 2) == 0xF7E, f"M7 NAC 0xF7E: ext+12 = {ext_le(e, 12, 2):#x}")

    for item, text, off, n, want, row in ((("6", "6", "2"), "10200", 14, 2, 10200, "M8 P25 TG"),
                                          (("6", "7", "0"), "1234", 16, 2, 1234, "M8 NXDN ID"),
                                          (("6", "7", "2"), "5", 19, 2, 5, "M8 NXDN TG")):
        menu(r, *item, shot=f"ch36_t8_{''.join(item)}_open{tag}")
        type_value(r, text, 5)
        r.keys("ENT")
        time.sleep(2.5)
        leave_menu(r)
        _, e = settings(r)
        check(ext_le(e, off, n) == want, f"{row} {want}: ext+{off} = {ext_le(e, off, n)}")

    for item, ups, off, want, row in ((("6", "7", "1"), 6, 18, 7, "M9 RAN"),
                                      (("6", "8", "0"), 12, 21, 12, "M9 DG-ID"),
                                      (("6", "9", "0"), 3, 22, 3, "M9 CAN")):
        menu(r, *item, shot=f"ch36_t8_{''.join(item)}_open{tag}")
        for _ in range(ups):
            r.keys("UP")
            time.sleep(0.5)
        r.keys("ENT")
        time.sleep(2.5)
        leave_menu(r)
        _, e = settings(r)
        check(e[off] == want, f"{row} {want}: ext+{off} = {e[off]}")

    menu(r, "6", "9", "1", shot=f"ch36_t8_691_open{tag}")      # M10: M17 destination N0CALL
    type_value(r, "N0CALL", 8, ROWS_CALL, shot=f"ch36_t8_691_call{tag}")
    r.keys("ENT")
    time.sleep(2.5)
    leave_menu(r)
    _, e = settings(r)
    log(f"INFO M10 M17 destination now {bytes(e[23:31])!r}")
    check(bytes(e[23:31]) == b"N0CALL  ", f"M10 M17 destination is N0CALL: {bytes(e[23:31])!r}")
    return v0, e0


def rows_refuse(r, tag):
    """M11: a value above the field's range is refused and changes nothing."""
    _, _ = settings(r)
    v0, e0 = settings(r)
    menu(r, "6", "5", "0", shot=f"ch36_t8_650_toobig_open{tag}")
    type_value(r, "99999999", 8, shot=f"ch36_t8_650_toobig{tag}")
    r.keys("ENT")
    time.sleep(2.5)
    r.shot(f"ch36_t8_650_toobig_after{tag}")
    leave_menu(r)
    v1, e1 = settings(r)
    check(v1 == v0 and e1 == e0, "M11 a value above 24 bits changes nothing")


def rows_tx_list(r, tag):
    """M17: item 654 Frank TX, the stock list editor with Frank's descriptor (list id 130)."""
    menu(r, "6", "5", "4", shot=f"ch36_t8_654_open{tag}")
    check(screen(r) != 0, f"M17 654 opened: screen {screen(r):#x}")
    v0, _ = settings(r)
    r.keys("DOWN")
    time.sleep(0.8)
    r.keys("ENT")
    time.sleep(2.5)
    r.shot(f"ch36_t8_654_off{tag}")
    leave_menu(r)
    v1, _ = settings(r)
    check((v1[3] >> 1 & 1) != (v0[3] >> 1 & 1), f"M17 Frank TX changed: v1+3 {v0[3]:#04x} -> {v1[3]:#04x}")
    time.sleep(4.0)
    log(f"INFO M17 pub after the change: {r.pub()}")
    menu(r, "6", "5", "4")                                    # put it back
    r.keys("UP")
    time.sleep(0.8)
    r.keys("ENT")
    time.sleep(2.5)
    r.shot(f"ch36_t8_654_on{tag}")
    leave_menu(r)
    v2, _ = settings(r)
    check((v2[3] >> 1 & 1) == (v0[3] >> 1 & 1), f"M17 Frank TX back: v1+3 {v2[3]:#04x}")


def rows_trim(r, tag):
    """M23: item 655 TX Freq Trim (docs/TRIM.md). The three states that matter - a positive value, a negative one
    typed with the minus sign, and a cleared field meaning "no trim" - read back out of v1 bytes +12..+13, and the
    block left sealed each time. This is the row that says whether the keypad half of the trim works; everything
    else about the field is held on the host by tests/trim_test.c and tests/test_trimmenu.py."""
    def trim(v1):
        return int.from_bytes(bytes(v1[12:14]), "little", signed=True)

    menu(r, "6", "5", "5", shot=f"ch36_t8_655_open{tag}")
    check(screen(r) == 8, f"M23 655 opened the text editor: screen {screen(r):#x}")
    v0, _ = settings(r)
    check(trim(v0) == -1, f"M23 the trim starts unset (0xFFFF): {trim(v0)}")

    type_value(r, "450", FV_TRIM_FIELD, ROWS_SIGNED, shot=f"ch36_t8_655_450{tag}")
    r.keys("ENT")
    time.sleep(2.5)
    leave_menu(r)
    v1, _ = settings(r)
    check(trim(v1) == 450, f"M23 +450 Hz stored: v1+12..13 = {trim(v1)}")
    check(sum(v1) & 0xFF == 0 and v1[2] == 1 and v1[14] == 0xFF,
          f"M23 the block is sealed, version 1, +14 reserved: check {sum(v1) & 0xFF}, ver {v1[2]}, +14 {v1[14]:#04x}")
    check(v1[:12] == v0[:12], "M23 nothing before +12 changed")
    time.sleep(4.0)
    log(f"INFO M23 pub after +450: {r.pub()}")

    menu(r, "6", "5", "5", shot=f"ch36_t8_655_reopen{tag}")   # the field shows what was stored
    type_value(r, "-450", FV_TRIM_FIELD, ROWS_SIGNED, shot=f"ch36_t8_655_minus450{tag}")
    r.keys("ENT")
    time.sleep(2.5)
    leave_menu(r)
    v2, _ = settings(r)
    check(trim(v2) == -450, f"M23 -450 Hz stored, so the minus sign reaches the field: {trim(v2)}")
    check(sum(v2) & 0xFF == 0, "M23 still sealed after a negative value")

    menu(r, "6", "5", "5", shot=f"ch36_t8_655_clear_open{tag}")
    r.hold("AB")                                              # Clear: an empty field is "no trim", not zero
    time.sleep(1.0)
    r.shot(f"ch36_t8_655_cleared{tag}")
    r.keys("ENT")
    time.sleep(2.5)
    leave_menu(r)
    v3, _ = settings(r)
    check(trim(v3) == -1, f"M23 a cleared field removes the trim (0xFFFF): {trim(v3)}")
    check(sum(v3) & 0xFF == 0, "M23 still sealed after a clear")

    menu(r, "6", "5", "5")                                    # out of range: beeps, changes nothing
    type_value(r, "9999", FV_TRIM_FIELD, ROWS_SIGNED, shot=f"ch36_t8_655_toobig{tag}")
    r.keys("ENT")
    time.sleep(2.5)
    leave_menu(r)
    v4, _ = settings(r)
    check(v4 == v3, f"M23 a value above 1500 changes nothing: {trim(v4)}")


def rows_private(r, tag):
    """M18: 651 with a leading P (private id, bit 31)."""
    menu(r, "6", "5", "1", shot=f"ch36_t8_651_private_open{tag}")
    type_value(r, "P1234567", 9, ROWS_TG, shot=f"ch36_t8_651_private{tag}")
    r.keys("ENT")
    time.sleep(2.5)
    leave_menu(r)
    _, e = settings(r)
    v = ext_le(e, 4, 4)
    check(v >> 31 == 1 and v & 0xFFFFFF == 1234567, f"M18 private id P1234567: ext+4 = {v:#x}")
    menu(r, "6", "5", "1")                                    # back to the talkgroup
    type_value(r, "91", 9, ROWS_TG)
    r.keys("ENT")
    time.sleep(2.5)
    leave_menu(r)


def rows_b13(r, tag):
    """M19: the group byte and the live index on a Frank item, its page and the page list."""
    menu(r, "6", "5", "0", shot=f"ch36_t8_b13_item{tag}")
    g = r.xp(MENU_GROUP, 1)[0]
    idx = int.from_bytes(r.xp(MENU_IDX, 2), "little")
    check(g == 5, f"M19 group byte 5 on item 650: {g}")
    check(idx == 201, f"M19 live index 201 on item 650: {idx}")
    r.keys("MENU")
    time.sleep(2.0)
    r.shot(f"ch36_t8_b13_page{tag}")
    check(r.xp(MENU_GROUP, 1)[0] == 5, f"M19 group byte 5 on the page: {r.xp(MENU_GROUP, 1)[0]}")
    r.keys("LEFT")
    time.sleep(2.0)
    r.shot(f"ch36_t8_b13_pagelist{tag}")
    check(r.xp(MENU_GROUP, 1)[0] == 5, f"M19 group byte 5 on the page list: {r.xp(MENU_GROUP, 1)[0]}")
    leave_menu(r)


def rows_b14(r, tag):
    """M20: the radio saves its menu position when it is switched off, and the saved position must be an item the
    stock firmware knows. Done last, because it powers the radio down."""
    menu(r, "6", "5", "0", shot=f"ch36_t8_b14_on_650{tag}")
    a0 = r.astat()["idx_sanitized"]
    before = int.from_bytes(r.xp(STORE_RAM + 0x38C, 2), "little")
    r.power_key()                                              # a clean power-off: the stock save path runs
    time.sleep(12.0)
    saved = int.from_bytes(r.xp(STORE_RAM + 0x38C, 2), "little")
    a1 = r.astat()["idx_sanitized"]
    log(f"INFO M20 saved index {before:#06x} -> {saved:#06x}, idx_sanitized {a0} -> {a1}")
    check(saved < 201, f"M20 the saved menu index is a stock item: {saved:#06x}")
    r.power_on()
    r.shot(f"ch36_t8_b14_after_power_on{tag}")
    log("INFO M20 the power key does not switch this emulator off (LESSONS B5), so the block save it would "
        "trigger is not exercised here; row M21 is what proves the stored index is safe for stock firmware.")
    leave_menu(r)
    check(screen(r) == 0 and saved < 201,
          f"M20 the radio still answers its keys after the power press and the saved index is a stock item: "
          f"screen {screen(r):#x}, index {saved:#06x}")


# Item 120 (SSB High Cut) is a VALUE screen, and a value screen does not always paint its value on entry: the
# display task draws an element when its state CHANGES (docs/CWDISPLAY.md section 2.1), so "2.4 kHz" or a bare
# "kHz" both happen depending on what the radio drew before. Measured 2026-12-16 across every run this repo has
# kept: BOTH images have produced BOTH screens -
#     stock  (ref)  blank on 2026-12-15, "2.4 kHz" on 12-10, 12-11 and 12-16
#     patched       blank on 2026-12-16, "2.4 kHz" on 12-10, 12-11 and 12-15
# so a mismatch on this one item says nothing about the patch, and failing on it is a false alarm with a
# scary name ("a stock menu is not pixel-identical"). It stays photographed and compared, and a mismatch is
# reported - as a warning, with the reason, so nobody re-derives this - but it does not fail the gate. The
# other four are a list, two toggles and Reset; none of them has ever differed.
FLAKY_PAINT = {"120"}


def rows_stock(r, tag, ref):
    """M14 / M15 / M22: stock items are untouched, pixel for pixel below the status bar."""
    out = {}
    for item, name in ((("6", "1", "0"), "610"), (("1", "2", "0"), "120"), (("5", "0", "0"), "500"),
                         (("1", "1", "0"), "110"), (("9", "9", "9"), "999")):
        out[name] = menu(r, *item, shot=f"ch36_t8_stock_{name}{tag}")
        leave_menu(r)                                          # never confirm (999 is Reset)
    if ref:
        compare_stock(ref, out)
    return out


def compare_stock(ref, got):
    for name, shot in got.items():
        same = same_below_status(ref[name], shot)
        if same or name not in FLAKY_PAINT:
            check(same, f"M22 stock item {name}: pixel-identical to the stock image")
        else:
            log(f"WARN M22 stock item {name}: differs from the stock image, and this item's value is known not "
                f"to paint on every entry - see FLAKY_PAINT. Look at the two shots before believing it means "
                f"anything: a blank value on either side is the known behaviour, anything else is not.")


# ------------------------------------------------------------------------------------------------ sessions
def ref_session(tag, randram):
    r = Radio(os.path.join(FV, "build", "emu", "b8ref" + tag),
              os.path.join(TH, "emu", "build", "flash.k.call.bin"), randram=randram, sim=False)
    r.start()
    try:
        r.power_on()
        r.shot(f"ch36_t8_ref_boot{tag}")
        return rows_stock(r, f"_ref{tag}", None)
    finally:
        r.stop()


def menu_session(tag, randram, ref):
    d = os.path.join(FV, "build", "emu", "b8" + tag)
    r = Radio(d, os.path.join(FV, "build", "emu", "flash.b.bin"), randram=randram)
    r.start()
    try:
        r.power_on()
        r.shot(f"ch36_t8_boot{tag}")
        rows_pages(r, tag)
        rows_edits(r, tag)
        rows_refuse(r, tag)
        rows_tx_list(r, tag)
        rows_trim(r, tag)
        rows_private(r, tag)
        rows_b13(r, tag)
        got = rows_stock(r, tag, None)
        compare_stock(ref, got)
        v1, e = settings(r)
        log(f"INFO settings after the menu session: v1 {v1.hex()} ext {e.hex()}")
        rows_b14(r, tag)                                       # last: it powers the radio down
        return d, v1, e
    finally:
        r.stop()


def cycle_session(d, tag, want):
    """M12: a second start from the menu run's own flash - every value is still there."""
    flash = os.path.join(d, "flash.bin")
    r = Radio(os.path.join(FV, "build", "emu", "b8cycle" + tag), flash)
    r.start()
    try:
        r.power_on()
        r.shot(f"ch36_t8_after_power_cycle{tag}")
        v1, e = settings(r)
        check((v1, e) == want, "M12 every value survives a power cycle")
        menu(r, "6", "5", "0", shot=f"ch36_t8_after_cycle_650{tag}")
        check(screen(r) != 0, "M12 item 650 opens after the power cycle")
        leave_menu(r)
        g = r.xp(MENU_GROUP, 1)[0]
        check(g == 5, f"M19 group byte 5 after the power cycle: {g}")
    finally:
        r.stop()


def stock_with_settings(run_flash, out):
    """Kenwood's V1.11 image with the settings sectors of a patched run (what a reflash to stock keeps)."""
    stock = bytearray(open(os.path.join(TH, "emu", "build", "flash.k.bin"), "rb").read())
    run = open(run_flash, "rb").read()
    stock[0xA0000:0x160000] = run[0xA0000:0x160000]
    open(out, "wb").write(stock)


def rollback_session(d, tag):
    """M21 (audit T6): Kenwood's image with this run's settings boots and the menu works."""
    img = os.path.join(FV, "build", "emu", "flash.rollback" + tag + ".bin")
    stock_with_settings(os.path.join(d, "flash.bin"), img)
    rd = os.path.join(FV, "build", "emu", "b8stock" + tag)
    r = Radio(rd, img)
    r.start()
    try:
        r.power_on()
        r.shot(f"ch36_t8_rollback_boot{tag}")
        menu(r, shot=f"ch36_t8_rollback_menu{tag}")
        check(screen(r) != 0, f"M21 the stock image opens its menu: screen {screen(r):#x}")
        leave_menu(r)
        log = open(os.path.join(rd, "qemu.log")).read()
        check("software reset" not in log, "M21 the stock image boots without a software reset")
    finally:
        r.stop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--randram")
    ap.add_argument("--suffix", default="")
    a = ap.parse_args()
    tag = (f"_rand{a.randram}" if a.randram else "") + (f"_{a.suffix}" if a.suffix else "")
    ref = ref_session(tag, a.randram)
    d, v1, e = menu_session(tag, a.randram, ref)
    cycle_session(d, tag, (v1, e))
    rollback_session(d, tag)
    print(f"b_menu: {'ALL PASS' if not fails else str(len(fails)) + ' FAILED'}")
    for f in fails:
        print("  FAILED " + f)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
