# The Frank Mode menu, the MODE key and the mode list

Everything a Frank transmission needs that the radio cannot know by itself, and where the user puts it. Written
for the radio in the hand, not for the source: menu numbers, field by field, with the frame field each one ends
up in. The numbers are the radio's own (`group . page . item`), reached with **[MENU]** and the keypad, as with
every other Kenwood setting.

Three places set a Frank mode or its parameters, and they are three views of the same two things - the band's
route and the settings block:

| What | Where | What it changes |
|---|---|---|
| The mode band A transmits | **[MODE]** steps it, **F + [\*MHz]** picks it from a list | band A's working record (the route) |
| A mode's own parameters | **Menu 650-691** | the settings block (persistent) |
| Whether Frank transmits at all | **Menu 654** `Frank TX` | the settings block |

Nothing here changes what the radio receives: the receiver follows every mode at once and shows what it hears.
These settings are about **transmitting**.

## 1. The MODE key on band A

Kenwood's own cycle for band A is two entries wide. The user manual puts it like this:

> Band A: FM/NFM -> DR (DV) -> (Returns to FM/NFM)
> Switching between the DV and DR modes is not possible with the [MODE] button.
> The DV and DR mode cannot be selected for both band A and B at the same time.

"DR (DV)" is one slot, and which of the two it holds is the **DV/DR Select** setting in the Digital Function
Menu (**F + [MODE]**, then `DV/DR Select`, then **[A/B]**). With it set to DR - how a radio that has ever used
the repeater list is usually left - the MODE key could never reach DV at all, which is the "FM to DR back to
FM" complaint exactly, and six of the radio's seven digital modes had no key.

MODE now walks the whole list, in the order the mode list uses:

```
  FM  ->  DR  ->  DV: Auto (D-STAR)  ->  DMR  ->  P25  ->  NXDN  ->  YSF  ->  M17  ->  FM  ->  ...
                  \________________________ class DV ________________________/
```

* The **DR** step is there only when DV/DR Select says DR. The press that leaves it uses the firmware's own
  DV/DR switch - the one the Digital Function Menu uses - and the press that leaves M17 writes DV/DR Select back
  to DR, so the setting is left as it was found and the next lap offers DR again in the same place. With DV/DR
  Select set to DV there is no DR step and the cycle is one press shorter.
* Nothing here changes what DR itself does: the repeater list, the selected repeater and `F` + `[MODE]` ->
  `DV/DR Select` all work as they always did.

* The badge in band A's mode tag names what the next key-up will be: `DMR`, `P25`, `NXD`, `YSF`, `M17` for a
  Frank transmission, `DST` when the radio would answer a D-STAR call it has just heard, and `FRK` for "Frank
  Mode is on and listening, and this key-up would go out as stock D-STAR" - which is what Auto means before
  anything has been heard. An **outlined** badge instead of a filled one means that mode would not transmit as
  things stand: either Frank TX is off (654) or the mode is missing a number (section 3).
* **Auto (D-STAR)** is the DV class with no Frank route: the radio answers the last Frank call it heard in that
  call's mode, and transmits stock D-STAR when it has heard nothing. That is why the list spells out D-STAR -
  "Auto" alone said nothing about what the key-up would do.
* The five Frank steps stay in the DV class. They are not radio modes; they are a route written into the working
  record, exactly what the mode list writes. So the frequency, the step, the squelch and the stock D-STAR
  receiver are untouched by stepping through them.
* Leaving M17 returns the route to Auto and then hands the step to the radio, so DV is always entered as Auto.
* A mode that lacks a required number (see section 3) shows the same pop-up the list shows - `FRANK: set DMR ID
  (650)` and so on - and the transmission stays stock D-STAR until it is set.
* Band B, and band A in FM, NFM, AM, SSB, CW or WFM, step exactly as they always did.
* If band B is in DV or DR, band A cannot have either (Kenwood's rule above), and the stock firmware refuses the
  press without a word. The radio now says `FRANK: DV is on band B` or `FRANK: DR is on band B` in the status
  bar; one MODE press on band B frees it.

**F + [\*MHz]** still opens the mode list (`FRANK MODE`), which is the way to jump straight to a mode instead of
stepping to it. Its rows are `Auto (D-STAR)`, `DMR`, `P25`, `NXDN`, `YSF`, `M17`. (FINE, the stock function of
that combination, applies only to AM, SSB, CW and WFM, where it still works.)

## 2. The menu: group 6 `Digital`, pages 65-69

One page per mode, in the same order as the MODE cycle and the mode list. Pages appear after the stock Digital
items, and the group is the one the stock D-STAR settings live in, because that is where a user looks for them.

| Page | Name | Items |
|---|---|---|
| 65 | Frank DMR | 650 DMR ID, 651 DMR Talkgroup, 652 DMR Color Code, 653 DMR Time Slot, 654 Frank TX, 655 TX Freq Trim |
| 66 | Frank P25 | 660 P25 ID, 661 P25 NAC, 662 P25 Talkgroup |
| 67 | Frank NXDN | 670 NXDN ID, 671 NXDN RAN, 672 NXDN Talkgroup |
| 68 | Frank YSF | 680 YSF DG-ID |
| 69 | Frank M17 | 690 M17 CAN, 691 M17 Destination |

**654 `Frank TX` and 655 `TX Freq Trim` sit on the DMR page but belong to all five modes**: 654 is the master
switch, `Off` or `On`, and 655 is the transmit frequency trim (`docs/TRIM.md`), which shifts every Frank key-up in
every mode. Kenwood's numbering gives group 6 ten pages and the stock Digital settings use the first five, so five
pages are left for five modes and the two whole-radio settings have to share one. They are on the first Frank page,
which is the first place a user arrives, and 655 follows 654 because it is the second item that is not about DMR.
Group 6's stock page 66 holds ten items, so a six-item page 65 is unremarkable.

### Every field

| No. | Name | Editor | Range / format | Default | Goes into |
|---|---|---|---|---|---|
| 650 | DMR ID | text, 8 digits | 1-16777215 | blank | DMR: the voice LC's **source address**, every burst's embedded LC |
| 651 | DMR Talkgroup | text, `P` + 8 digits | 1-16777215; a leading `P` makes it a private call | blank | DMR: the voice LC's **destination address** and the group / unit flag (FLCO) |
| 652 | DMR Color Code | number, 2 digits | 0-15 | 1 | DMR: the **colour code** in every burst's slot type and the sync's CACH |
| 653 | DMR Time Slot | number | 1-2 | 2 | DMR: which **timeslot** the bursts are placed in through a repeater |
| 654 | Frank TX | list | `Off` / `On` | `On` | nothing on the air: `Off` makes every key-up stock D-STAR |
| 655 | TX Freq Trim | text, 5 characters | `-1500`..`1500` Hz, 1 Hz steps; **blank = no trim** | blank | every mode: a DC term in the modulation that shifts the carrier of a Frank key-up (`docs/TRIM.md`) |
| 660 | P25 ID | text, 8 digits | 1-16777215; blank = the DMR ID | blank | P25: **LDU1's link control** source address |
| 661 | P25 NAC | text, 3 hex | 000-FFF | 293 | P25: the **NAC** in every frame's NID (HDU, LDU1, LDU2, TDU) |
| 662 | P25 Talkgroup | text, 5 digits | 1-65535 | blank | P25: the **HDU's TGID** and LDU1's link control destination |
| 670 | NXDN ID | text, 5 digits | 1-65535 | blank | NXDN: the **VCALL's source unit** (and the voice SACCH superframe's) |
| 671 | NXDN RAN | number, 2 digits | 0-63 | 1 | NXDN: the **RAN** in every SACCH |
| 672 | NXDN Talkgroup | text, 5 digits | 1-65535 | blank | NXDN: the **VCALL's destination** |
| 680 | YSF DG-ID | number, 2 digits | 0-99 | 0 | YSF: the **DG-ID** in every frame's FICH |
| 690 | M17 CAN | number, 2 digits | 0-15 | 0 | M17: the **CAN** in the LSF's meta field |
| 691 | M17 Destination | text, 8 characters | call sign charset; `ALL` is the broadcast address | `ALL` | M17: the LSF's **destination address** |

Two fields every mode uses are **not** here, because the radio already has them:

* **Menu 610 `My Callsign`** is the source call sign of a YSF or M17 transmission (YSF CSD1 / CSD2 and the V/D2
  data channel; M17's LSF source address). It is the same call sign D-STAR uses.
* **The DMR ID (650)** stands in for the P25 and NXDN id when 660 or 670 is blank, so one number is enough to
  start. NXDN takes its low 16 bits.

### What a mode needs before it will transmit

`Frank TX` on, and:

| Mode | Required | Optional (has a default) |
|---|---|---|
| DMR | 650 DMR ID, 651 Talkgroup | 652 Colour Code, 653 Time Slot |
| P25 | 660 P25 ID or 650 DMR ID, 662 Talkgroup | 661 NAC |
| NXDN | 670 NXDN ID or 650 DMR ID, 672 Talkgroup | 671 RAN |
| YSF | Menu 610 My Callsign | 680 DG-ID |
| M17 | Menu 610 My Callsign | 690 CAN, 691 Destination |

Anything missing and the key-up is **stock D-STAR**, with a pop-up naming the menu number to set. The radio never
transmits a half-filled identity.

### Menu 610 is required for *every* mode, not just YSF and M17

The table above lists 610 only against YSF and M17, because those two carry a call sign in the air frames
themselves. That is the narrow reading, and on a real radio it is wrong. **Every Frank mode needs Menu 610
`My Callsign` set, including DMR, P25 and NXDN, which never put a call sign on the air.**

The reason is the base mode. Frank does not key the transmitter itself: it presents the transmission to the stock
firmware as **D-STAR**, and lets Kenwood's own DV transmit path key up, hold the carrier and release it (this is
the whole design - see `docs/RADIO.md`). So *every precondition the stock DV transmitter has, Frank inherits*, and
the stock DV transmitter refuses to key at all with no own call sign:

```
+--------------------+
|  My Callsign is    |     <- firmware message records 0xC000C860 / 0xC000C888
|  Not registered.   |        (20 bytes English + 20 bytes Japanese, 40-byte stride)
+--------------------+
```

It clears itself after a few seconds, which is exactly long enough to miss if you are looking at the hotspot
instead of the radio.

**A Full Reset (Menu 999) clears 610.** The Frank settings block at flash 0x00FF0 survives a Full Reset - a
`set_id` written before the reset is still there afterwards - so after a reset the radio looks correctly
configured for Frank while being unable to transmit at all. That asymmetry is what cost 2026-12-14 an hour: the
Frank side checked out at every turn, because the missing field was not on the Frank side.

**CAT cannot set it, and cannot be trusted to read it.** `CS` answered `N0CALL` for a whole night while Menu 610
was blank, so a CAT read is not a check. The only check is the radio's own screen: **Menu 610**.

FM is unaffected - FM needs no call sign - so "FM keys fine, DV does not" is the signature of this fault and not
of anything in Frank.

## 3. Where the numbers are kept

The settings live in the radio's own settings store, in the 96 bytes at offset 0x0FA0 (the version-1 block at
0x0FF0 and an 80-byte extension at 0x0FA0, checksummed). They survive a power cycle and a firmware update of the
Frank image. A `Full Reset` clears them, as it clears every setting.

**Corrected 2026-12-15.** This section used to say that `tools/frankcfg.py` "reads and writes the same bytes over
the USB CAT port, so a radio can be set up from a laptop instead of the keypad". It does not and never did.
`frankcfg.py` imports no serial port; it edits a `.d74` **file**, and the file reaches the radio through Menu 800
and Menu 810 with a restart in between. **There is no CAT path to the settings block in either direction** - the
only CAT reads of Frank's state are `FK S`, which reads the DSP module's `fv_stat` telemetry, and `fv_cat.c`
exposes no settings write at all. `docs/STATE.md` and `docs/TRIM.md` section 5 were right and this file was wrong.
The one way to change a setting on the radio itself is this menu, which is exactly why item 655 exists.

The mode chosen with MODE or the list is **not** kept there: it is the band's route, in the working record. On the
VFO it is also written to the VFO record, so it survives a power cycle; recalled from a memory channel it lasts
until the channel changes, and `Auto` puts the channel's own D-STAR route back.

## Appendix: what the display-mode byte says while you walk this menu

`0xC235E2FC` holds the display mode, and every emulator gate that drives these menus reads it to check that the
screen it is on is the screen it thinks it is on. **It is a position, not a kind of screen**, and the values are
worth writing down because the obvious reading of them is wrong. Measured on V1.11, 2026-12-16, stepping into
Menu 670 one key at a time:

| Value | Where you are |
|---|---|
| 0 | the main screen |
| 5 | the menu root, after [MENU] |
| 1 | a page list — **and also Frank's own numeric editor** |
| 4 | an item list |
| 8 | Kenwood's text editor |

The trap is the second row. `MENU` steps out of a list but does nothing at all in an editor, and three gates
shared a "walk back to the main screen" helper that pressed `ENT` only on mode **8**. On Menu 670 — one of ours,
reporting mode 1 — it pressed `MENU` ten times and never left.

**So do not classify the screen.** Press `MENU`; if the screen did not move, press `ENT`. That is true of every
editor whatever number it reports, and it cannot loop: `ENT` either opens something, and `MENU` gets another go,
or it stores and steps out. `tests/emu/b_shots.py` does it that way.

Pictures of four of these menus, taken from the build they document, are in `docs/MANUAL.md` §3 and §11.1.
