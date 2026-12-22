#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-BICAT-Proprietary
"""b_cpsr.py - audit B17 / T1 / T2: CPU mode, stack pointer and task at every part-B hook site, plus the stack
margins of the tasks that run them. One-shot gdb breakpoints on port 1275 (never 1234), the radio driven through
bemu. Run it on the stock image before Task 5 (the sites are stock instructions) and on the final image in Task 11.

    python3 tests/emu/b_cpsr.py --flash FLASH --tag TAG [--randram SEED] [--sites a,b,...] [--prefix ch36_t5_cpsr]
Writes build/emu/cpsr_TAG.json; exit 0 when every site was reached in a privileged mode with >= 256 B of stack left.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bemu import Radio, FV, STACKS  # noqa: E402

TID = 0xC235A248                      # u16 current task id (R8: 0xC235A23C + 0xC)
SCREEN = 0xC235DB20                   # the screen id (b_picker)
F_BLOCK = 0xC235E154                  # +4 -> the F state block; byte 0 is the F list cursor (R1 2.2)
# (name, address, how the script reaches it). Word hooks are measured at the function the word points to.
SITES = [
    ("chan", 0xC002F5E8, "VFO step"),
    ("tx_gate", 0xC002897C, "PTT in DV"),
    ("route_rec", 0xC001707E, "PTT in DV"),      # Task 6 (R6b): replaces txb_rpt1/2 (0xC00EF358/388, RX only)
    ("popup3", 0xC002F2B0, "PTT with TX Inhibit on"),
    ("fine_key", 0xC0068DBA, "F, MHZ in DV"),
    ("pick_build", 0xC006C198, "F list, SHIFT, ENT in DV (stock kind-0 picker)"),
    ("pick_title", 0xC006C490, "the kind-0 picker"),
    ("pick_row", 0xC006C510, "the kind-0 picker"),
    ("pick_cur", 0xC006C0A6, "the kind-0 picker"),
    ("kinds_ent", 0xC006C2BC, "ENT in the stock picker"),
    ("name_copy", 0xC0000264, "MENU"),
    ("grp_enter", 0xC01301FA, "MENU, group digit"),
    ("num_fmt", 0xC0069A30, "Menu 615 (number editor)"),
    ("txt_charset", 0xC0060208, "Menu 500 (text editor)"),
    ("list_open", 0xC003DEB0, "Menu 110 (list editor)"),
    ("list_commit", 0xC003E514, "Menu 110, ENT"),
    ("menu_idx_save", 0xC0041CD0, "the reset dispatcher, not leaving the menu - see UNREACHED"),
    ("menu_blk_save1", 0xC001CC0C, "power-off / settings save"),
    ("menu_blk_save2", 0xC001D0AA, "power-off / settings save"),
    ("badge_h1", 0xC0076566, "MODE to DV"),
    ("badge_h3", 0xC00541CA, "MODE to DV"),
    ("badge_h4", 0xC00C43B0, "always (task 0xF, 5 ms)"),
]
# Three of the sites above cannot be driven from the keypad, and each for a reason that was measured, not
# assumed (see docs/LESSONS.md, "B7-B9" and the audit entries). They are reported as NOTE with the reason, so
# the row neither fails for them nor pretends to have checked them: nothing is known about the processor mode
# at a site no breakpoint ever fired on.
UNREACHED = {
    "menu_blk_save1": "the stock settings-block save runs at power-off, and this emulator's power key writes "
                      "nothing (OWNER_TEST_B.md item 15)",
    "menu_blk_save2": "same path as menu_blk_save1",
    "menu_idx_save":  "0xC0041CD0 is not 'leaving the menu': its only caller is the reset dispatcher "
                      "0xC0041C74, which passes 0xFFFF ('no index'), and Menu 999's Are you sure? cannot be "
                      "confirmed in the emulator. The hook guards nothing a Frank index can reach - it is a "
                      "candidate for removal (owner question)",
}
LATE = set(UNREACHED)


def gdb_script(sites, path):
    g = ["set pagination off", "set confirm off", "set arm force-mode thumb", "target remote 127.0.0.1:1275"]
    for name, addr, _ in sites:
        g += [f"tbreak *0x{addr:08X}", "commands", "silent",
              f'printf "HIT {name} pc=%#x mode=%#x sp=%#x tid=%#x\\n", $pc, $cpsr & 0x1f, $sp, '
              f"*(unsigned short *)0x{TID:08X}", "continue", "end"]
    g.append("continue")
    with open(path, "w") as f:
        f.write("\n".join(g) + "\n")


def screen(r):
    return r.xp(SCREEN, 1)[0]


def to_main(r, tries=4):
    """Leave whatever is open and come back to the main screen (b_picker's helper, kept local so this script
    stands alone). LEFT backs out of a picker to the F list and cancels the F list itself."""
    for _ in range(tries):
        if screen(r) == 0:
            return True
        r.keys("LEFT")
        time.sleep(1.5)
    return screen(r) == 0


def f_list(r, cursor):
    """Open the F list and put its cursor on `cursor` (7 SHIFT), reading where it already is rather than
    counting presses: the list remembers its cursor, and on 2026-12-11 seven blind DOWNs landed on item 6
    (Object Beacon) and took the rest of the run into the station list. The caller presses ENT."""
    to_main(r)
    r.keys("F")
    time.sleep(1.5)
    if screen(r) != 0xC:
        return False
    blk = r.u32s(F_BLOCK + 4, 1)[0]
    cur = r.xp(blk, 1)[0]
    for _ in range((cursor - cur) % 12):
        r.keys("DOWN")
        time.sleep(0.5)
    time.sleep(0.8)
    return r.xp(blk, 1)[0] == cursor


def drive(r, tag, prefix="ch36_t5_cpsr"):
    """Reach every site once, with a screenshot of every screen. Key paths checked by hand on the stock image
    (2026-12-10): F + [7REV] toggles SHIFT directly, so the kind-0 picker opens from the F list (cursor on 7 SHIFT,
    ENT); a rejected F + [*MHz] leaves the F list open (F cancels it); MENU leaves a number or list editor, ENT
    leaves the text editor (it stores the unchanged text); MENU from an item list goes to the main screen.

    On the **patched** image F + [*MHz] is not rejected - it opens the Frank list, which is the whole feature -
    so every step that assumed the rejection has to read the radio back instead of counting presses. The first
    gate run of this script on the final image (2026-12-11) walked off at exactly that point and missed five
    sites; the screenshots showed it pressing ENT on Object Beacon."""
    def shot(what):
        r.shot(f"{prefix}_{tag}_{what}")
    shot("01_main")
    r.keys("UP", "DOWN")                                   # chan
    shot("02_vfo_step")
    r.keys("MODE")                                         # FM -> DV: badge_h1, badge_h3
    time.sleep(6)
    shot("03_dv")
    r.ptt(True); time.sleep(3); shot("04_dv_ptt"); r.ptt(False); time.sleep(8)   # tx_gate, route_rec
    shot("05_dv_after_ptt")
    r.keys("F", "MHZ"); time.sleep(2.5)                    # fine_key (stock: error beep, the F list stays open;
    shot("06_f_mhz")                                       # patched: the Frank list opens. The hook ran either way)
    to_main(r)                                             # LEFT closes the Frank list, or cancels the F list
    shot("07_back_to_main")
    ok = f_list(r, 7)                                      # F list, cursor on SHIFT, read back from RAM
    shot("08_flist_shift")
    if not ok:
        print("WARN the F list did not open on item 7 (SHIFT); the kind-0 picker sites will not be reached",
              flush=True)
    r.keys("ENT"); time.sleep(2)                           # pick_build, pick_title, pick_row, pick_cur (kind 0)
    shot("09_shift_picker")
    r.keys("ENT"); time.sleep(2)                           # kinds_ent (stores the same value, Off)
    shot("10_picker_ent")
    to_main(r)                                             # SHIFT's ENT opens the offset editor: back out of it
    r.keys("MENU"); time.sleep(1)
    shot("11_menu_grid")
    r.keys("1"); time.sleep(1)                             # name_copy, grp_enter
    shot("12_menu_group1_pages")
    r.keys("AB"); time.sleep(1)
    shot("13_menu_page10_items")
    r.keys("MENU"); time.sleep(1)                          # from a group's list straight to the main screen (R2)
    shot("14_menu_back_main")
    to_main(r)
    r.keys("MENU", "6", "1", "5"); time.sleep(2)           # num_fmt (EMR Volume Level, number editor)
    shot("15_menu615_number_editor")
    r.keys("MENU"); time.sleep(1)
    shot("16_menu615_back_items")
    r.keys("MENU"); time.sleep(1)
    shot("17_main")
    to_main(r)
    r.keys("MENU", "5", "0", "0"); time.sleep(2)           # txt_charset (APRS My Callsign, text editor)
    shot("18_menu500_text_editor")
    r.keys("ENT"); time.sleep(2)                           # leaves the editor, the text unchanged
    shot("19_menu500_back_items")
    r.keys("MENU"); time.sleep(1)
    shot("20_main")
    to_main(r)
    r.keys("MENU", "1", "1", "0"); time.sleep(2)           # list_open (TX Inhibit, list editor)
    shot("21_menu110_list_editor")
    r.keys("DOWN", "ENT"); time.sleep(2)                   # list_commit (TX Inhibit On)
    shot("22_menu110_on")
    r.keys("MENU"); time.sleep(1)
    shot("23_main")
    time.sleep(6)                                          # DV PTT presses at least 6 s apart
    r.ptt(True); time.sleep(3); shot("24_ptt_tx_inhibit"); r.ptt(False); time.sleep(4)   # popup3 ("TX Inhibit!")
    shot("25_after_tx_inhibit")
    to_main(r)
    r.keys("MENU", "1", "1", "0"); time.sleep(2)
    shot("26_menu110_list_editor")
    r.keys("UP", "ENT"); time.sleep(2)                     # TX Inhibit Off
    shot("27_menu110_off")
    r.keys("MENU"); time.sleep(3)                          # the plan expected menu_idx_save here: it is not
                                                           # on this path at all (see UNREACHED)
    shot("28_main_end")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--flash", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--randram")
    ap.add_argument("--sites", help="comma-separated subset of the site names")
    ap.add_argument("--prefix", default="ch36_t5_cpsr", help="screenshot name prefix (never overwritten)")
    a = ap.parse_args()
    sites = [s for s in SITES if not a.sites or s[0] in a.sites.split(",")]
    d = os.path.join(FV, "build", "emu", "cpsr_" + a.tag)
    os.makedirs(d, exist_ok=True)
    script, log = os.path.join(d, "cpsr.gdb"), os.path.join(d, "gdb.log")
    gdb_script(sites, script)
    r = Radio(d, a.flash, randram=a.randram, gdb=1275)
    r.start()
    g = None
    try:
        r.power_on()
        with open(log, "w") as lf:
            g = subprocess.Popen(["gdb-multiarch", "-q", "-batch", "-x", script], stdout=lf, stderr=subprocess.STDOUT)
        time.sleep(5)
        drive(r, a.tag, a.prefix)
        margins = {t: r.stack_margin(t) for t in STACKS}
        r.power_key()                                          # power-off press: the block saves
        time.sleep(10)
        r.shot(f"{a.prefix}_{a.tag}_29_power_off")
    finally:
        r.stop()                                               # QEMU first: gdb then sees the link close and exits.
        if g:                                                  # Never quit or SIGTERM gdb while attached: its kill
            try:                                               # packet would end QEMU mid-test.
                g.wait(timeout=30)
            except subprocess.TimeoutExpired:
                g.kill()
    hits = {}
    for m in re.finditer(r"HIT (\w+) pc=(\w+) mode=(\w+) sp=(\w+) tid=(\w+)", open(log).read()):
        hits[m.group(1)] = {k: int(v, 16) for k, v in zip(("pc", "mode", "sp", "tid"), m.groups()[1:])}
    bad = 0
    for name, addr, how in sites:
        h = hits.get(name)
        if not h:
            why = UNREACHED.get(name)
            print(f"{'NOTE' if why else 'FAIL'} {name:15s} 0x{addr:08X} NOT REACHED ({how})"
                  + (f" - {why}" if why else ""))
            bad += why is None
            continue
        ok = h["mode"] in (0x1F, 0x13)
        bad += not ok
        top = STACKS.get(h["tid"], (0, 0))[1]
        print(f"{'PASS' if ok else 'FAIL'} {name:15s} 0x{addr:08X} mode {h['mode']:#04x} task {h['tid']:#x} "
              f"sp {h['sp']:#010x} depth {top - h['sp'] if top else '?'}")
    for t, m in margins.items():
        ok = m >= 256
        bad += not ok
        print(f"{'PASS' if ok else 'FAIL'} stack of task {t:#x}: {m} bytes never touched (>= 256)")
    with open(os.path.join(FV, "build", "emu", f"cpsr_{a.tag}.json"), "w") as f:
        json.dump({"hits": hits, "margins": margins}, f, indent=1)
    print("b_cpsr: " + ("ALL PASS" if not bad else f"{bad} FAILED"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
