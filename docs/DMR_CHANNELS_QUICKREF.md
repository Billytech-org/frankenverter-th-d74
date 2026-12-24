---
title: "Frank Mode — DMR Channel Programming Quick Reference"
subtitle: "TH-D74 · turning a DMR codeplug into memory channels · rev 2026-12-24"
---

# DMR channel programming quick reference · Frank Mode on a TH-D74

For a radio that already runs the Frank Mode updater and has its ids set (Menu 610 call sign, 650 DMR id: see
`docs/PROGRAMMING_QUICKREF.md`). The same channel format works for P25, NXDN, YSF and M17. **Print it and keep it
with the radio.** Status marks: **[built]** = in the next image, not yet on the radio.

## How a Frank channel works

A Frank channel is an **ordinary memory channel**. Its D-STAR route fields carry the DMR settings:

| TH-D74 field | Holds | Example |
|---|---|---|
| **RPT1** | mode, slot and colour code | `DMR2C1` = slot 2, CC 1 · `DMR1C12` = slot 1, CC 12 |
| **UR** | the talkgroup or private call | `TG3100` · `3199999` (7-digit group) · `P3199999` (private) |
| **RPT2** | the Frank mark, exactly | `FRANK  G` (**two** spaces) |

At key-up **the channel's route wins** over Menus 651–691. The menus only fill in what the channel leaves blank.
Your ids (610, 650, 660, 670) are global: one set for the whole radio, never per channel.

## DMR codeplug field → TH-D74 field

| DMR codeplug (CPS) field | On the TH-D74 | Notes |
|---|---|---|
| RX frequency | channel frequency | band A only for digital modes |
| TX frequency | **Shift** (+ / −) and **Offset** | hotspot (simplex): Shift off, offset 0 |
| Colour code | RPT1 `C` + 0–15 | must match the repeater or hotspot |
| Time slot | RPT1 digit after `DMR` (1 or 2) | simplex hotspot: slot 2 |
| Talkgroup, up to 6 digits | UR `TG` + number: `TG91`, `TG3100` | `TG` + 7 digits does not fit in 8 characters |
| Talkgroup, 7 digits | UR **bare number**: `3199999` | a bare number is always a group call |
| Private call (contact) | UR `P` + up to 7 digits: `P3199999` | no 8-digit private call |
| Contact name / channel name | channel name, up to 16 characters | |
| Zone | memory group 0–29 | |
| Radio id | Menu 650 (global) | one DMR id per radio |
| RX group list, admit criteria, TX contact list, talk permit | **not supported** | one talkgroup per channel; Frank keys without a busy check |

Two talkgroups on one repeater = two channels.

## Worked examples (made-up values)

| Channel | Frequency | Shift / Offset | RPT1 | UR | RPT2 | Name |
|---|---|---|---|---|---|---|
| Hotspot parrot | your hotspot's | off / 0 | `DMR2C1` | `TG9990` | `FRANK  G` | `BM Parrot` |
| Hotspot, 7-digit TG | your hotspot's | off / 0 | `DMR2C1` | `3199999` | `FRANK  G` | `Test TG` |
| Repeater, TS1 CC3 | 443.5000 | + / 5.000 MHz | `DMR1C3` | `TG3100` | `FRANK  G` | `Rptr USA` |
| Repeater, private call | 443.5000 | + / 5.000 MHz | `DMR1C3` | `P3199999` | `FRANK  G` | `N0PFXX` |

## Four ways to build the channels

| Way | How |
|---|---|
| **Front panel** | `[VFO]`, type the frequency, set Shift and Offset. Set Menu 651–653 (talkgroup, CC, slot), then **F**, **[\*MHz]**, pick `DMR` or a destination row. **Memory In:** **F**, **[MR]**, choose the channel, **[ENT]**. |
| **CHIRP** | **Read the radio fresh** before every write. On a DV channel set frequency, Shift, Offset, **RPT1**, **RPT2** = `FRANK  G`, **UR**, name. Write it back. |
| **`tools/franklist.py`** | a CSV, one row per channel → Repeater List + Callsign List on the microSD card; load with **Menu 812** and **813**. On the radio: **DR → Frank → DMR → group**. An import **replaces the whole list**; `--base` adds to an existing one. |
| **Codeplug importer** | **the way for a whole codeplug.** Install page step 7: pick your CPS's CSV files (Anytone `Channel` + `TalkGroups` + `Zone`, OpenGD77, CHIRP). Tick, order, group; make the `.d74`; **Menu 810**, then off and on. Channels 500-999 only. Group names: **Menu 201** (810 does not load them). Guide: `docs/INSTALL_GUIDE.md` step 7. |

**Front panel, by image.** **[built]** A pick writes the talkgroup into UR too, so Memory In keeps frequency,
shift, mode, codes **and** talkgroup. On images up to `PFX_SPLASH`, Memory In stores the codes but **not** the
talkgroup (Menu 651 decides at key-up), and the first pick after plain D-STAR stores default codes: pick twice.
CHIRP and franklist channels carry the talkgroup on every image.
**Editing a menu later** updates the VFO's route but **never** a stored channel. To change one: recall it to the
VFO, pick again, Memory In over it. **MCP-D74:** not checked whether it keeps the Frank settings. Back up with
**Menu 800** first.

## Hotspot or repeater: read this before you key up

1. **Frequency error (TCXO) comes first.** Every TH-D74 is a little off frequency, and each radio has its own
   error. DMR, P25 and NXDN suffer first: high BER, split calls, calls never heard. A **hotspot** can be moved to
   meet the radio: sweep its `RXOffset` from 0 (`docs/FREQ_OFFSET.md` §3). **Never copy another radio's number.**
   A **repeater** cannot be moved. If your radio is more than about 1 ppm off (about 450 Hz on 70 cm), the fix is
   the radio's TCXO service adjustment (`docs/FREQ_OFFSET.md` §8). **Menu 655 TX Freq Trim has no effect on the
   air: leave it blank.**
2. **One talkgroup per channel and one DMR id** (Menu 650) for the radio.
3. **The carrier stays up through the other slot** while you hold PTT. On a busy repeater that blocks the other
   slot's users. Listen first.
4. **No wake-up handling.** On an idle (hibernating) repeater the first key-up has no slot timing. Slot timing is
   host-tested only, never measured on a real repeater.
5. **Receive follows the first slot it locks.** There is no slot or colour-code filter.
6. **Variants:** P25 phase 1 only, NXDN48 only, YSF V/D mode 2 only.
7. A heard 7-digit talkgroup is shortened to 6 digits in the call's UR, so a channel built from RX History goes to
   the wrong talkgroup. Type the bare 7-digit number instead.

Full list: `docs/REPEATERS.md`. Nothing in it has been keyed through a real repeater yet.

## If it will not transmit

| Check | Fix |
|---|---|
| Menu 610 blank (a Full Reset blanks it) | set your call sign; with it blank no mode transmits |
| Menu 654 Frank TX = `Off` | set `On` |
| Menu 650 DMR id blank | `FRANK: set DMR ID (650)`, goes out as D-STAR |
| RPT2 not exactly `FRANK  G` | two spaces; otherwise the channel is plain D-STAR |
| UR `TG3199999` (9 characters) | use the bare number `3199999` |
| Channel on band B | digital modes run on band A only |
| Hotspot shows nothing | colour code or slot differs, or the frequency offset is far off |
| Hotspot shows the call, BER several % | frequency offset: sweep `RXOffset` (hotspot) or adjust the TCXO (repeater) |

Example ids and call signs here (`N0PFXX`, `3199999`) are made-up forms that cannot be issued. Use your own.
