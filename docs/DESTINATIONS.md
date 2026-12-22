<!-- SPDX-License-Identifier: LicenseRef-BICAT-Proprietary   (c) 2026 Billy G. Alexander -->

# Destinations — picking a reflector, room or talkgroup on the radio

**TH-D74 · FrankenVerter · from image `…_DEST`, 2026-12-17**

Until this image, choosing *where* a Frank call went meant typing a number into a menu: Menu 651 for a DMR
talkgroup, 662 for P25, 672 for NXDN, 680 for a YSF DG-ID, 691 for an M17 destination. Five menus, five
number formats, and nothing on the radio to tell you which numbers your hotspot would actually accept.

**F + [\*MHz]** now opens one list that answers both questions at once. Below the six mode rows sit **your own
favourites** (marked `*`, §7), then every destination the hotspot can really reach, and one press sets the mode
*and* that mode's destination.

---

## 1. Using it

| Step | Key |
|---|---|
| Open the list | **F + [\*MHz]** (band A must be in a DV class — press **[MODE]** until `DV` or a Frank badge shows) |
| Move | **[▲] / [▼]**, or the tuning dial |
| Choose | **[A/B]** / `OK` |
| Leave without changing anything | **[ESC]** / `Back` |

Six rows are visible at a time and **the list scrolls** — the bar down the right edge shows where you are.
From the 2026-12-19 build (not yet flashed) the list is **six modes, up to eight favourites, then 104 built-in rows**:
5 YSF rooms, 86 DMR talkgroups in five groups under heading rows (§2), 3 P25, 2 NXDN and 3 M17 — 110 rows with
no favourites, 118 with eight. (The image on the radio before it, `…_CALLSIGN`, had 27: six modes and 21
destinations.)

**Heading rows** such as `[DMR States]` only label the rows under them. They are not a destination: **ENT on
a heading does nothing** — nothing is written, and the list stays open where it was.

![The list, open on the mode rows](img/m59_dest_open.png)

![Scrolled into the YSF rooms — note the scrollbar](img/m59_dest_scrolled.png)

### Where it opens

Not at the top. The cursor lands on **the destination already in use**, so the list reads as a
per-mode list even though it is one list: in DMR on talkgroup 310 it opens on `DMR Tac-310`, in YSF on DG-ID
3 it opens on `YSF3 US-North America`. **A favourite wins**: if the destination in use is one of your
favourites, the list opens on the favourite's row. If the current destination is in neither, it opens on that
mode's first favourite, else its first built-in destination; if Frank has no route at all, on the mode row
itself. (A talkgroup in two groups — 3101 is under both `Alabama` and `States` — opens on the first.)

### What one press does

Choosing `DMR Tac-311-Usa` does three things in one go:

1. writes **311** into Menu 651 (`DMR Talkgroup`),
2. switches band A to **DMR** — the same switch **[MODE]** or the mode rows make,
3. writes the route into band A's working record, so the badge and the next key-up follow immediately.

The mode's other settings — ID, colour code, time slot, NAC, RAN, CAN — are **not** touched. A destination
row sets the destination and the mode, nothing else.

---

## 2. What is in the list

Every row below comes from the hotspot, not from a list someone typed. See §4.

### YSF — rooms, by DG-ID

Row text is `YSF` + the DG-ID + the room, because two DG-IDs may point at the same room. The number is what
Menu 680 ends up holding.

| Row | DG-ID | Room |
|---|---|---|
| `YSF0 XX-Alabama Link` | 0 | XX-Alabama Link *(the hotspot's default)* |
| `YSF1 XX-Alabama Link` | 1 | XX-Alabama Link |
| `YSF2 US-AMERICA` | 2 | US-AMERICA |
| `YSF3 US-North America` | 3 | US-North America |
| `YSF9 Parrot` | 9 | Parrot — **say something, hear it back** |

> **Only these five exist.** Frank transmits YSF voice and never WiresX, so the radio cannot ask the network
> for a room; the hotspot's `DGIdGateway` does the linking, and it only knows the DG-IDs in its own config.
> A DG-ID that is not in this list links nothing at all. `docs/YSF_ROUTING.md` is the full story.

### DMR — BrandMeister talkgroups, in five groups

86 talkgroups (owner's choice 2026-12-19: "more built-in DMR talkgroups, grouped so the list stays usable"),
each group under its own heading row. Every number is in the hotspot's `TGList_BM.txt` except 9990, the
parrot, which BrandMeister does not list. The row text is `DMR ` + the name from `TGList_BM.txt`; 19
characters is all a row has, so a long name is cut (`DMR Us-Hurricane-Ne`).

| Heading | Talkgroups | |
|---|---|---|
| `[DMR World]` | Local 9 · World-Wide 91 · North-America 93 · English 913 · **Parrot 9990** | 9 does not leave the hotspot; **test on 9990 first** |
| `[DMR USA]` | Usa-Bridge 3100 · Tac-310 … Tac-319 (ten) · Emcom-Us 9911 · Usa-Emcomm 31000 · Pota 3181 · Us-Hurricane-Net 3199 | 15 |
| `[DMR Alabama]` | Alabama 3101 · Gulf-Coast-Dmr 31011 · Alert-K4Nws 31013 · Hsv 31014 · Central-Alabama 31015 · Nw-Alabama 31016 · Alabama-East 31017 · Alabama-Tac 31019 | every 3101x talkgroup BrandMeister lists |
| `[DMR Regions]` | Southeast 3174 · Midwest 3169 · Northeast 3172 · Mid-Atlantic 3173 · Southern-Plains 3175 · Southwest 3176 · Mountain 3177 | |
| `[DMR States]` | every US state talkgroup BrandMeister lists, 3101 Alabama … 3156 Wyoming, DC 3111 included | 51 |

The old eight-row list (9, 91, 93, 310, 311, 3100, 3101, 9990) is all still there, in the first three groups.

**How big, and why it stops there.** The picker addresses a row with one byte, and `FK N` (picking over USB)
answers `FB`–`FF` for its refusals, so the list may never reach row 240; `frankdest.py` refuses a table that
would, counting all eight favourite slots. 118 rows at most is half of that. The table is 104 × 28 bytes of
ARM rodata, against a megabyte free. What limits the list is the thumb on the DOWN key: one press per row, so
the end of `[DMR States]` is about 90 presses from the top — which is why the cursor opens on the destination
in use and not at the top, and why favourites exist.

### P25

| Row | TG |
|---|---|
| `P25 P25 Parrot` | 10100 |
| `P25 North America` | 10200 |
| `P25 Worldwide` | 10300 |

### NXDN

| Row | TG |
|---|---|
| `NXDN North America` | 10200 |
| `NXDN Worldwide` | 65000 |

### M17

| Row | Menu 691 becomes |
|---|---|
| `M17 Broadcast` | `ALL` |
| `M17 M17-ALL` | `M17-ALL` |
| `M17 M17-M17` | `M17-M17` |

---

## 3. What it does not do

* **It does not check the hotspot is reachable.** The list is what the hotspot was configured for when the
  image was built, not what it is doing now. If the hotspot is off, the radio will still happily key up.
* **It does not set your ID.** Menu 650 (DMR ID), 660 (P25), 670 (NXDN) and the stock **Menu 610 My Callsign**
  are still yours to fill in, and Frank refuses to transmit without them — an *outlined* badge says so.
* **It does not survive a regeneration unchanged.** Change the hotspot's rooms or talkgroups and the list in
  the radio is stale until a new image is built. That is the cost of putting it in firmware instead of
  asking the network.
* **It is not WiresX.** No room search, no DX list, no connect/disconnect dialogue. See §5.

---

## 4. Where the list comes from

`tools/frankdest.py` reads the live hotspot over SSH and writes `arm/patch/fv_dest_data.h`:

| Read | For |
|---|---|
| `/etc/dgidgateway` | the DG-ID → room map — **the only YSF destinations that exist** |
| `/etc/mmdvmhost` | which modes the hotspot will demodulate at all |
| `/usr/local/etc/TGList_BM.txt` | BrandMeister talkgroup names |
| `/usr/local/etc/YSFHosts.txt` | every DG-ID's room name is checked against this |
| `/usr/local/etc/{P25,NXDN,M17}Hosts.txt` | every P25/NXDN/M17 id is checked against these |

A destination whose name or id is not in the matching host file does not reach the radio — it is reported as
a warning and dropped. The run that built this image raised one warning worth knowing:

```
[DMR] Enable=0 in mmdvmhost - the hotspot will not demodulate it
```

— the DMR rows are in the list, but that hotspot will not hear DMR until MMDVMHost's `[DMR] Enable` is `1`.

```
python3 tools/frankdest.py --fetch -o build/dest        # from the live hotspot
python3 tools/frankdest.py --from build/dest/hotspot    # again, from the kept dump
```

Talkgroups come from `DEFAULT_GROUPS` in the tool: a group member is a number, or a `(first, last)` range
meaning "every talkgroup `TGList_BM.txt` has in it", which is how *every state* stays right when BrandMeister
adds or retires one. In the grouped list a number that is not in `TGList_BM.txt` is **dropped** with a
warning; `--tgs 9,91,…` still gives one flat list with no headings and keeps what you typed (with a warning),
and `--flat` gives the old eight. The run also prints the picker's row count against its limit.

It also writes `build/dest/card/frank_rpt.tsv` and `frank_callsign.tsv` for **Menu 812 / 813** (microSD
import), which puts the same destinations in the stock **DR** and **Callsign List** screens.

> ⚠ **An import REPLACES the whole list.** Export what is on the radio with **Menu 802** before importing,
> or regenerate with `--base` so your existing entries are carried through.

---

## 5. WiresX, and why this is not it

> **2026-12-19: WIRES-X v1 is built** as a separate `[Wires-X]` group of the list (status, disconnect, connect to a
> listed or favourite room, sent by a PTT press) - `docs/WIRESX.md` "Built". It needs the hotspot's option A first.
> What follows is the reasoning of 2026-12-17 about the voice path, which is unchanged.

Real Fusion radios ask the network: `DX`, room search, `CONNECT 21080`. That rides in YSF **Data FR** frames,
which Frank does not send — it sends voice. The physical layer for it is already in the tree
(`franken/dv_ysf.h` encodes the 20-byte data channel WiresX uses), and the message layer is documented from
prose, so it is buildable. It is not built, and if it were it would mean moving the hotspot from
`DGIdGateway` back to `YSFGateway`, and it would help YSF only — DMR, P25, NXDN and M17 have no equivalent.

**Design (2026-12-19): `docs/WIRESX.md`**. It keeps DGIdGateway and puts YSFGateway behind DG-ID 0 instead of
replacing it, so the DG-ID rows above keep working. Host prototype only; nothing built for the radio yet.

---

## 6. If a row does nothing

| Symptom | Look at |
|---|---|
| Badge goes *outlined* after choosing | the mode is missing a required number — Menu 650 / 660 / **670 (no fallback)**, or Menu 610 |
| Radio keys, hotspot shows nothing | the mode is `Enable=0` in `/etc/mmdvmhost`, or the hotspot is on a different frequency |
| YSF keys but links nowhere | `DGIdGateway` not running, or `GatewayPort` in `[System Fusion Network]` not `4200` — `docs/YSF_ROUTING.md` §3 |
| Row text looks truncated | 19 characters is all a row has; the full name is in `build/dest/channels.csv` |
| ENT does nothing and the list stays open | the cursor is on a heading row (`[DMR States]`); move to a talkgroup |
| A favourite you added is not in the list | `tools/fvfav.py COM13 list` — "NOT VALID" means a write was interrupted: run the command again (§7.4) |
| List will not open | band A is not in a DV class, or DV is on band B — one **[MODE]** press on band B frees it |

---

## 7. Favourites — your own rows at the top **[built]**

Owner's choice 2026-12-19: his own talkgroups and rooms, above the built-in rows, set over USB.

![Five favourites under the mode rows, Menu 906 White (the owner's setting)](journey/img/destfav_white_favs_x2.png)

![The same on Black](journey/img/destfav_black_favs_x2.png)

![A group heading, on White and on Black](journey/img/destfav_white_heading_x2.png)

### 7.1 What they are

Up to **eight** rows straight under the six mode rows, each starting with `*`:

| Row | Is |
|---|---|
| `*DMR Central AL` | DMR talkgroup 31015, labelled `Central AL` |
| `*P25 10300` | P25 talkgroup 10300, no label: the row shows the number |
| `*YSF2 US Amer` | YSF DG-ID 2 |
| `*NXDN NXDN WW` | NXDN talkgroup 65000 |
| `*M17 M17-M17` | M17 destination `M17-M17` |

**One press does exactly what a built-in row does.** It writes that mode's destination (Menu 651 / 662 / 672
/ 680 / 691) and switches band A to the mode, because it runs the same code (`fv__dest_apply`) with the
favourite's mode and number instead of a table row's. Nothing else changes. A favourite is not checked against
the hotspot: it is yours, and may be a private or unlisted talkgroup.

### 7.2 Adding and removing them

Over USB, with the radio on the main screen (no menu open, and not the list):

```
python3 tools/fvfav.py COM13 add DMR 31015 --label "Central AL"
python3 tools/fvfav.py COM13 add YSF 2 --label "US Amer"
python3 tools/fvfav.py COM13 add M17 M17-M17
python3 tools/fvfav.py COM13 list
python3 tools/fvfav.py COM13 remove 2              # slot 2, as `list` numbers them
python3 tools/fvfav.py COM13 add P25 10200 --at 1  # insert at the top instead of appending
python3 tools/fvfav.py COM13 clear
```

A label is at most **10** printable characters; without one the row shows the number. DMR takes 1–16777215, P25
and NXDN 1–65535, YSF a DG-ID 0–99, and M17 1–8 characters of `A-Z 0-9 - / .` (lower case is converted to upper
case). The tool refuses anything else before it sends a byte. The same commands also edit a Menu 800 file
instead of a radio (`tools/fvfav.py saved.d74 add …`); load the file with Menu 810.

### 7.3 When a change is in force

**At the next F + [\*MHz].** The list re-reads the favourites every time it opens, and `FK N` re-reads them
before it picks, so no restart or menu visit is needed. A change made while the list is open shows the next
time it opens: the open list works from its own copy, so no row changes under the cursor.

They are **saved** as soon as the tool says "read back and verified". `FK P` writes through the firmware's own
store journal, so the bytes reach flash, not just RAM (`b_destfav.py` F1 reads them back out of the emulated
flash), and they **survive a power cycle** (P2). A **Full Reset (Menu 999) keeps them** (P3, in the emulator),
as it keeps Frank's v1 block. To remove them, use `fvfav.py … clear`.

### 7.4 Where they are kept, and why that place is safe

**Settings store offset `0x0F00`, 160 bytes** (RAM `0xC0C00F00`), directly below Frank's extension block
(`0x0FA0`) in the same 256-byte journal chunk, `0x00F`. The format is in `src/fv_fav.h`.

*Why not inside Frank's own extension block?* It has no room, and there is no safe way to make room. All 80
bytes of the extension are assigned, and the DSP module checks its version byte (`fvp_ext_ok`). A version bump
would make every DSP module read "no extension", and this change does not touch the DSP. So the favourites have
their own block, with its own magic, version and check byte.

*Why `0x0F00` is proven unused by the stock firmware:*

1. **Static** (TH-D74 chapter 37, C1): a scan of every constant-offset read, write and fill the firmware makes
   in the store found nothing in `0xF00`–`0x1000`. The gap `0x768`–`0x1000` has no fill, and the next user is
   `0x1000` (Beat Shift).
2. **The owner's own radio:** all **seven** Menu 800 files it wrote between 2018 and 2020
   (`emu/build/sdcard_real/…/SETTINGS/DATA/*.d74`) have `0xFF` throughout `0x768`–`0xFFF`.
3. **Dynamic, in the emulator** (`tests/emu/b_destfav.py`): the range is `0xFF` in RAM and in the flash
   journal after boot (S1). After changes to Menus 170 and 101, a Menu 906 background flip each way, two MODE
   presses and a VFO step, a whole-store diff shows the firmware moved **seven runs**: `0x00409`, `0x00415`,
   `0x01024` (Menu 170), and Frank's own extension save at `0x0FA0`–`0x0FFF`. **None of them is in
   `0x0F00`–`0x0F9F`**, in RAM or in flash (S2). A Full Reset wrote nothing into the range (P3).
4. **Menu 800 / 810:** table entry 11 (`0x800`–`0x1000`, load and save) covers it, so it travels with a settings
   file like Frank's own blocks do. **This was not re-run for the favourites.** On 2026-12-19 every Menu 800
   save in the emulator ended in a firmware software reset, on the unchanged image too and with the DSP
   simulator on or off, so `b_destfav.py` P1 is skipped (`--skip-card`) until that is fixed. Frank's v1 block
   in the same entry was seen to round-trip on 2026-12-11 (`b_gates.py` B7).

**What a bad block does.** The list shows **no favourites**, never junk, unless the block carries the magic
`FA`, version 1 and a sum-to-zero check byte. Each entry is also checked on its own (mode, number range, M17
characters, printable label), and a bad slot is skipped. The tool writes in an order that keeps this true
partway through a write: it clears the magic first and writes it last. A write that stops (cable out, radio
off) leaves a block that reads as no favourites until the same command is run again, which finishes it.
Emulator X1: one flipped byte, all `0xFF`, version 2 → none; a valid block with three junk slots → the two good
ones. `tests/fav_test.c` checks every one-byte corruption and 200,000 random blocks. `tests/test_fvfav.py` runs
the tool's blocks, and a few hundred junk ones, through both the Python and the C decoder and requires them to
agree.

| Offset | Bytes | |
|---|---|---|
| `+0` | `F` `A` | magic: cleared first, written last |
| `+2` | `01` | version |
| `+3` | `00` | reserved |
| `+4` + 19 × *n* | 8 entries | `+0` mode (1 DMR, 2 P25, 3 NXDN, 4 YSF, 5 M17; anything else = empty) · `+1..+8` destination (u32 LE + four zero bytes, or 8 M17 characters) · `+9..+18` label, NUL padded |
| `+156` | 3 | reserved (0) |
| `+159` | 1 | check: the 160 bytes sum to 0 |

---

*Companion documents: `docs/MANUAL.md` §2.4 · `docs/QUICKREF.md` · `docs/YSF_ROUTING.md` · `docs/ROUTES.md`*
