---
title: "Frank Mode — Programming Quick Reference"
subtitle: "TH-D74 · setting the radio and the hotspot up · rev 2026-12-24"
---

# Programming quick reference · Frank Mode on a TH-D74

For a radio that already runs the Frank Mode updater. Install steps: `docs/INSTALL_GUIDE.md`. Every setting
explained: `docs/MANUAL.md` §3. **Print this page and keep it with the radio.**

## What you need first

| Item | Where it comes from | Goes into |
|---|---|---|
| Your call sign | your licence | Menu **610** (stock `My Callsign`) |
| DMR id, 7 digits | RadioID registration (serves DMR **and** P25) | Menu **650** (and the hotspot) |
| NXDN id, up to 5 digits | a **separate** RadioID NXDN registration: not your DMR id | Menu **670** |
| A hotspot or repeater | MMDVM-based (WPSD, Pi-Star) for DMR, P25, NXDN, YSF; M17 needs modem firmware with M17 | its own settings |

Never borrow an id or a call sign, not even for a test. The networks show it to everyone.

## Keys

`[MENU] 6 5 0` = press MENU, then 6, 5, 0: opens that item directly. **`[A/B]` = Edit** (and the **OK** on
dialogs). Type with the keypad (letters multi-tap, as on a phone), then **`[ENT]`** to store it. **`[MENU]`** leaves.

## The order that works

1. **`[MENU] 6 1 0` My Callsign, slot 1.** Blank = **no mode transmits, and nothing says why.** A Full Reset blanks it.
2. **`[MENU] 6 5 4` Frank TX = `On`** (the default). `Off` makes every key-up stock D-STAR.
3. **The numbers for the modes you use** (table below). A mode without them keys up as plain D-STAR.
4. **[MODE]** to that mode and look at the badge on band A: **filled = will transmit, outlined = a number is missing.**
5. **Match the hotspot** (second table), then key up on a **parrot** (echo) first.
6. **Store it** in a memory channel, or build a whole codeplug: overleaf.

## Per mode: what to set on the radio

| Mode | Must set | Usually leave | Notes |
|---|---|---|---|
| **DMR** | **650** DMR ID · **651** Talkgroup (`P` first = private call) | 652 Color Code `1` · 653 Time Slot `2` | Simplex hotspot = slot 2 |
| **P25** | **662** Talkgroup | 660 P25 ID blank (= 650) · 661 NAC `293` | 660 blank borrows the DMR id |
| **NXDN** | **670** NXDN ID · **672** Talkgroup | 671 RAN `1` | **670 never falls back** to the DMR id |
| **YSF** | nothing more | 680 DG-ID `0` | the call sign (610) is your identity; the DG-ID picks the room |
| **M17** | nothing more | 690 CAN `0` · 691 Destination `ALL` | `ALL` = broadcast |

Menu pages 65–69 (`[MENU] 6 5 0` … `6 9 1`) are Frank's: one page per mode. **654** (Frank TX), **655** (TX
Freq Trim, leave blank) and **656** (QSO Log) sit on the DMR page but apply to all five modes.

## Per mode: what must match on the hotspot

| Radio | Hotspot setting (WPSD / Pi-Star) | If they differ |
|---|---|---|
| 610 call sign, 650 DMR id | General: Node Callsign, CCS7/DMR ID | networks reject or mislabel you |
| 652 Color Code · 653 Slot | DMR Color Code · slot 2 on a simplex hotspot | the hotspot hears nothing |
| 661 NAC | P25 NAC | the hotspot hears nothing |
| 670 NXDN ID · 671 RAN | NXDN ID · NXDN RAN | the hotspot hears nothing |
| 680 DG-ID | a DGIdGateway room for each DG-ID you use (`/etc/dgidgateway`) | call sign shows, room stays silent |
| — | **RXOffset / TXOffset: start at 0** | high BER on DMR, P25, NXDN while YSF is fine |

**Tuning the offset:** key up in DMR, move `RXOffset` ~100 at a time until the dashboard BER is under 1 %. Each radio
has its own TCXO error: don't copy a number. **A repeater cannot be offset:** over ~1 ppm off needs the TCXO adjustment
(`docs/FREQ_OFFSET.md` §8). **BrandMeister:** your own `Id` and `Password`; check last-heard shows **your** call sign.

## Picking a mode and a destination

| Do | Keys |
|---|---|
| Step through the modes | **[MODE]**: `FM → DR → Auto (D-STAR) → DMR → P25 → NXDN → YSF → M17 → FM` |
| Jump to a mode or a destination | **F**, then **[\*MHz]** → `FRANK MODE`: six modes, then your favourites, then the built-in list |
| A destination row | sets the mode **and** its talkgroup / DG-ID / destination in one press; ids and codes are left alone |
| `DV is on band B` | one **[MODE]** press on band B frees band A (one DV band per radio, a stock rule) |

Digital modes run on **band A** only. First test: `BM 9990` Parrot (DMR), your hotspot's P25
parrot talkgroup (often `10`), a YSF parrot room via its DG-ID.

## Three ways to program it

| Way | Use it for | How |
|---|---|---|
| **Front panel** | one or two values | `[MENU]` + the three digits, `[A/B]`, type, `[ENT]` |
| **Install page over USB** (Chrome or Edge) | everything at once: ids, codes, favourites | billytech.org install page, step 6 **Write over USB**, radio on its main screen; step 9 **Connect and read** checks every value |
| **Settings file** (any browser) | no WebSerial; a DMR codeplug (step 7, channels 500-999) | the page makes a `.d74`; copy it to `SETTINGS/DATA/` on the microSD card, then `[MENU] 8 1 0` |

## After a Full Reset (`[MENU] 9 9 9`)

The Frank settings (650–691) **survive**. Menu **610 is blank** and Menu **906** (display) goes back to Black.
Load your backup (`[MENU] 8 1 0`) or set 610 again, or nothing will transmit.

## If it will not transmit: check in this order

1. **610 set?** 2. **654 = `On`?** 3. **Badge filled, not outlined?** 4. **The mode's numbers:** DMR 650 + 651 ·
P25 662 · NXDN 670 + 672 · YSF and M17 only 610.

| You see | Likely cause |
|---|---|
| Key-up does nothing, no message | 610 blank |
| `FRANK: set DMR ID (650)` (or 670 …), goes out as D-STAR | that mode's number is missing |
| Hotspot shows nothing | Color Code / NAC / RAN differs, or the offset is far off |
| Your call sign shows, the YSF room is silent | DG-ID 680 has no room on the hotspot |
| The id number shows instead of a call sign (DMR, P25, NXDN) | normal for the public build: it carries no RadioID data |
| M17 never reaches the network | hotspot modem firmware too old for M17 |

## Before you change anything big

**Back up:** `[MENU] 8 0 0` saves every setting to the microSD card (`SETTINGS/DATA/*.d74`). **Way back:**
`[MENU] 8 1 0` loads it. To go back to stock, run Kenwood's own unchanged updater (power on holding **PTT + 1**
if the radio will not start), then Full Reset and load the backup.


<div class="pagebreak"></div>

## Memory channels: a channel remembers its own route

A Frank channel is an ordinary memory channel. Its D-STAR route fields hold the Frank route:
**RPT1** = mode and codes, **UR** = talkgroup, **RPT2** = `FRANK  G` (the mark). At key-up **the channel's route wins**
over the menus; the menus only fill in what the channel leaves blank. Your ids (610, 650, 660, 670) are global, never per channel.
A DMR codeplug, field by field, with worked examples: `docs/DMR_CHANNELS_QUICKREF.md`.

| Mode | RPT1 (codes) | UR (destination) |
|---|---|---|
| DMR | `DMR2C1` = slot 2, colour code 1 (`DMR1C12` = slot 1, CC 12) | `TG3100` group · `3199999` 7-digit group (bare number) · `P3199999` private |
| P25 | `P25293` = NAC 293 (hex) | `TG10200` |
| NXDN | `NXD1` = RAN 1 | `TG65000` |
| YSF | `YSF0` = DG-ID 0 | `CQCQCQ` |
| M17 | `M17C0` = CAN 0 | `ALL` or a call sign |

### On the radio, one channel at a time

1. `[VFO]`, type the frequency. For a repeater set Shift and Offset as for any channel; a hotspot is simplex.
2. Set the codes and talkgroup in the menus (650–691), **then** pick: **F**, **[\*MHz]**, a mode row or a destination row.
   The pick copies the menus' codes and talkgroup into the VFO's route. Change a menu afterwards and the VFO follows.
3. **Memory In:** **F**, **[MR]**, choose the channel number, **[ENT]**. The channel now keeps frequency, shift, mode, codes
   and talkgroup. Editing the menus later **does not** change a stored channel. To change one: copy it to the VFO, pick
   again, Memory In over it.
4. **A call heard in another mode:** on the VFO a pick you have just made wins at PTT until you change channel or
   frequency; after that the heard call is answered in its own mode for about 10 s. A stored channel always
   transmits as programmed.

**[built]** in the next image. **Note, images up to `PFX_SPLASH`** (on the radio now)**:** the channel stores the codes but not the talkgroup (Menu 651/662/672 decide at
key-up), and the **first** pick after plain D-STAR stores the default codes (CC 1, NAC 293, RAN 1): **pick twice** before
Memory In. Builds from `MEMCH` (2026-12-24) on, including the web download, fix both. CHIRP and franklist channels
carry the talkgroup on every image. The FRANK MODE list opens on the VFO only, not on a memory channel or CALL.

### From a computer

* **CHIRP:** read the radio, edit a DV channel: frequency, shift, offset, **RPT1** = the route, **RPT2** = `FRANK  G`
  (exactly, two spaces), **UR** = the talkgroup; write it back. Measured in the emulator: DMR, P25 and NXDN channels go
  out with the channel's codes and talkgroup whatever the menus say. Read the radio fresh before every write.
* **Repeater List from a CSV** (`tools/franklist.py`): one row per channel, loaded with **Menu 812** (list) and **813**
  (talkgroups); on the radio under **DR → Frank → mode → group**. An import replaces the whole list (`--base` adds to
  an existing one).
  ```
  Group,Name,Sub Name,Route,Frequency,Shift,Offset,Destination
  Hotspot,BM Parrot,,DMR2C1,438.8,,0,TG9990
  Repeater,Local DMR,,DMR1C3,443.5,+,5,TG3100
  ```
* **Codeplug importer**, install page step 7: pick your CPS's CSV files (Anytone, OpenGD77, CHIRP), tick, order and
  group the rows, make the `.d74`, load it with **Menu 810**, then switch off and on. Channels 500-999 only; 0-499 untouched.
  Group names are in the file, but Menu 810 does not load them: type them in **Menu 201**.
* **MCP-D74:** not yet checked whether it keeps the Frank settings; back up with Menu 800 before you use it.

Example call signs in Frank's documents (`N0PFXX`, `DL1PFXX`) are made-up formats that cannot be issued.
