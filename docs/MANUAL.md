---
title: "FrankenVerter for the Kenwood TH-D74 — Operating Manual"
subtitle: "Frank Mode: DMR, P25, NXDN, System Fusion and M17 on a D-STAR radio"
date: "Revision 2026-12-20"
---

# About this manual

This is the whole of FrankenVerter as it stands on 2026-12-20, written for somebody holding the radio. **The radio
runs the `WX` image** (`TH-D74_V111_FRANK_B_WX.exe`, flashed 2026-12-20): everything in this manual is in it.
It is a companion to Kenwood's own manual, not a replacement: every stock function works exactly as it
always did, and nothing here changes a setting you already use.

`docs/QUICKREF.md` is the one-page version of this document, meant to be printed and kept with the radio.
Both render to PDF with `tools/mkmanual.sh`.

**Every screenshot here is a real read of the radio's framebuffer**, taken from the build being described by
`tests/emu/b_shots.py` and `tests/emu/b_cwline.py`, which also check that the screen they photographed is the
screen the caption claims. None is a mockup or a redraw. Where a shot shows the emulator doing something a real
radio may not, the caption says so rather than leaving you to find out.

**Status markings.** Not everything described here has been through the same amount of proving, and saying so
is more useful than a uniform voice.

| Mark | Meaning |
|---|---|
| **[air]** | Done on the owner's radio, on the air, against a real hotspot |
| **[radio]** | Flashed and exercised on the real radio, but not over the air |
| **[flashed]** | In the image on the radio (2026-12-20) and tested in the emulator; not yet exercised on the real radio |
| **[built]** | In a build and tested in the emulator; not yet flashed |
| **[source]** | Written and compiled, not yet exercised anywhere |
| **[host]** | A tool that runs on a computer; not part of the radio image |

> ## Before anything else: three facts
>
> 1. **Menu 610 `My Callsign` must be set, for every mode, including DMR.** Frank transmits through the
>    radio's own D-STAR transmitter, and that transmitter refuses to key with a blank call sign — *silently*.
>    A Full Reset blanks 610 but leaves the Frank settings untouched, so the radio looks configured and does
>    nothing. This cost a whole session to find. **[air]**
> 2. **Transmitting under an identity that is not yours is the one unrecoverable mistake here.** A DMR ID, an
>    NXDN unit id and a call sign all name a specific licensee. Set your own, check them, and read §10.
> 3. **Frank is DSP code, not an ARM patch.** All five modes run on the C674x DSP; the ARM side is menus, the
>    destination list, Wires-X framing, the caller-id tables and glue (about 446 KB, most of it the call-sign
>    table). That matters because the DSP has **about 1 KB free** (1,081 bytes in the image you flash) and the ARM
>    still has about 670 KB, so "can we add X" has a different answer depending on which processor X lands on.
>    See `docs/ARCHITECTURE.md`.

<div class="pagebreak"></div>

# 1. What Frank Mode is

The TH-D74 is a dual-band handheld whose digital mode is D-STAR. Inside it are two processors: an ARM926EJ-S
running the user interface and the radio's logic, and a TMS320C674x DSP doing every sample of modulation and
demodulation. The DSP is where a mode actually lives, and it has spare time — about 80 % of it idle at 288 MHz.

FrankenVerter adds five more digital voice modes to that DSP:

| Mode | Modulation | Vocoder | Status |
|---|---|---|---|
| **DMR** | 4FSK, 4800 sym/s, two timeslots | AMBE+2, 72-bit | **[air]**, 3.9 % BER — the weakest mode, see §11 |
| **P25** Phase 1 | C4FM, 4800 sym/s | IMBE 144-bit | **[air]** |
| **NXDN** | 4FSK, 2400 sym/s (NXDN-1) | AMBE+2, 49-bit | **[air]** |
| **System Fusion (YSF)** | C4FM, 4800 sym/s, V/D mode 2 | AMBE+2, 49-bit | **[air]**, 0.4 % BER — the strongest mode |
| **M17** | 4FSK, 4800 sym/s | Codec 2, 3200 bit/s | **[source]** on the air — our seeder works, the owner's hotspot modem is too old to key M17 |

Each one is presented to the stock firmware as if it were D-STAR. The firmware's call screen, the squelch, the
frequency, the step, the memories, APRS and the GPS all carry on believing it is D-STAR, which is precisely why
so little else had to change.

## 1.1 What it does not do

* **Band B is not involved in the digital modes.** Frank's digital receive and transmit are band A only, because
  the stock firmware permits DV on exactly one band at a time and band A is where DV lives. Dual receive of two
  digital modes is not possible and will not become possible — the costing is in `docs/DUALRX.md`. **CW is the
  exception**: it is band B's own mode and the decoder reads it there (§11).
* **There is no repeater/network stack.** Frank puts frames on the air and takes them off; a hotspot or repeater
  does the rest. Routing is configured on the hotspot, not in the radio (§6).
* **It is not a scanner of digital modes.** The receiver follows all the modes at once and shows what it hears,
  but it does not search. It **does** keep a contact log (§12) — 128 contacts in memory, read out over the
  cable **and written to the radio's own QSO log on the microSD card**; it does not record audio.

## 1.2 The public download: what it does and does not do

The wizard's download and a build from the public source, without your own RadioID files. The owner's own radio
runs a personal build that adds the rows marked **No**; that build may not be shared. Master copy:
`docs/PUBLIC_VS_PERSONAL.md`.

| Feature | Public download | Why, and how to get it |
|---|---|---|
| Receive and transmit DMR, P25, NXDN, YSF, M17 | **Yes**, all five | |
| AMBE+2 voice (DMR, YSF, NXDN) | **Yes**, included | We wrote the coder from the patent's published text. US 8,359,197 runs until 2028-05-20 and no patent licence comes with the coder, so using it is your decision. |
| P25 and M17 voice | **Yes** | |
| Call signs on the call screen, DMR and P25 | **No**: you see the id number | RadioID's terms forbid re-publishing their data, so the download carries none of it. Download your own `user.csv` from RadioID and build from source. |
| Call signs, NXDN | **No**: you see the id number | The same RadioID terms. Build from source with your own `nxdn.csv`. |
| Call signs, YSF and M17 | **Yes** | The caller's radio sends its call sign in the signal. |
| Country flag, DMR and P25 | **Yes** | The id's first three digits are the country code. No data needed. |
| Country flag, YSF and M17 (Wires-X rooms too) | **Yes** | Frank reads the call-sign prefix against the ITU's public table of call-sign series. |
| Country flag, NXDN | **Only with your own RadioID NXDN list** | An NXDN id carries no country. Your list supplies it. If the list gives a call sign without a country, Frank uses the call sign's prefix. |
| Favourites and talkgroups | **Yes** | |
| Wires-X | **Yes** | |
| Sky Command (work an HF station) | **Only if you tick it** | Experimental: seen working in the emulator, not on a real radio yet. Menus 657-659; see the Sky Command supplement (`docs/SKYCOMMAND_MANUAL.md`). |
| Boot picture | **Kenwood's stock picture** | The page patches the firmware and leaves the picture alone. For your own picture, build from source with `tools/mkupdaters.sh --splash`. |
| TH-D74 emulator | **Not in this download** | The emulator is a separate project with its own download, not yet published. You bring your own Kenwood updater for it too. |
| Writing settings to the radio over USB (wizard step 6) | **Chrome or Edge only** | The page talks to the radio through WebSerial, and Firefox and Safari lack it. In those browsers the page makes a settings file you load with Menu 810. |
| Kenwood code, uploads, a server | **Never** | You supply Kenwood's updater and the page patches it in your browser tab. It uploads nothing, and no server sits behind it. |
| Licence | **Personal use** | You may build, install and run it on radios you own, and send changes back. You may not share builds, or use it commercially without written permission. You operate under your own licence, call sign and ids. `LICENSE` has the full text. |

<div class="pagebreak"></div>

# 2. Choosing a mode

![The main screen at rest: band A on 144.000 and band B on 440.000, both in FM. Band A's own line carries the
`PTT` tag, the power level `H` and the mode `FM` — the row Frank's mode badge replaces, and whose right-hand
end the decoded CW line of §11.2 borrows from the TNC.](img/m55_main_fm.png)

## 2.1 The MODE key **[radio]**

Kenwood's band A cycle is `FM/NFM → DR (DV) → FM/NFM`, with one slot shared between DV and DR and no way to
switch between them from the key. If the radio has ever been left in DR — which is how a radio that uses the
repeater list is usually left — the MODE key could never reach DV at all.

MODE now walks the whole list:

```
FM → DR → DV: Auto (D-STAR) → DMR → P25 → NXDN → YSF → M17 → FM → …
          \_________________ class DV _________________/
```

* The **DR** step appears only when `DV/DR Select` is set to DR (**F + [MODE]** → `DV/DR Select`). Leaving M17
  writes the setting back, so the next lap offers DR in the same place and nothing about DR changes.
* **Auto (D-STAR)** is the DV class with no Frank route: the radio answers the last Frank call it heard in that
  call's own mode, and transmits plain D-STAR when it has heard nothing.
* The five Frank steps are not radio modes — they are a *route* written into band A's working record. Frequency,
  step, squelch and the D-STAR receiver are untouched by stepping through them.
* **Band B, and band A in FM, NFM, AM, SSB, CW or WFM, step exactly as they always did.**
* If band B holds DV or DR, band A cannot, and the stock firmware refuses the press without a word. The radio
  now says `FRANK: DV is on band B` (or `DR is on band B`) in the status bar. One MODE press on band B frees it.

## 2.2 The mode list: **F + [\*MHz]** **[radio]**

Opens `FRANK MODE`, whose first six rows are `Auto (D-STAR)`, `DMR`, `P25`, `NXDN`, `YSF`, `M17` — the way
to jump straight to a mode. The list continues below them, into the destinations (§2.3). (FINE, that combination's stock function, applies only to AM, SSB, CW and WFM, where it
still works.)

## 2.3 The destination list: the rows below the modes **[radio]**

Scroll past `M17` and the same list keeps going: first **your favourites** (rows starting `*`, §2.3a), then every
reflector, room and talkgroup the hotspot can reach. Six rows are visible; the bar down the right edge shows
there are more. **[flashed]** from the 2026-12-19 build: 111 built-in rows (117 to 125 in all), DMR in five groups,
and a `[Wires-X]` group (§2.3b).

| | |
|---|---|
| `*BM 31015 Central AL` … | **your favourites**, up to eight (§2.3a) **[flashed]** (the `BM` form **[built]**, next image) |
| `[YSF by DG-ID]` `YSF0 Wires-X room` `YSF1 Alabama Link` `YSF2 US-AMERICA` `YSF3 US-North Ameri` `YSF9 Parrot (local)` | the hotspot's five **YSF** DG-IDs: **YSF reflectors** through DGIdGateway, not BrandMeister. **`YSF0` is the Wires-X room** (since 2026-12-20): it goes to whatever a Wires-X CONNECT linked, and nowhere until one has. **For the XX-Alabama Link reflector use `YSF1`** **[built]** (the flashed `WX` image still shows `YSF0 XX-Alabama Link` and `YSF1 XX-Alabama Link`, no heading) |
| `[Wires-X]` `Status: …` `WX Disconnect` `WX>00001 Parrot` `WX>02034 XX-Alabama` `WX>00112 US-AMERICA` `WX>10200 US-North A` | **WIRES-X commands**, sent by your next PTT press (§2.3b) **[flashed]**; the status row reads `Status: …` **[built]** (flashed: `WX ?`) |
| `[BM World]` `[BM USA]` `[BM Alabama]` `[BM Regions]` `[BM States]` → `BM 3101 Alabama`, `BM 91 World-Wide` … | **86 BrandMeister DMR talkgroups** in five groups, each under its heading row, each row `BM <talkgroup> <name>` **[built]** (flashed: `[DMR …]` headings and `DMR Alabama` rows) — World (9, 91, 93, 913, Parrot 9990), USA (3100, TAC 310–319, 9911, 31000, POTA 3181, 3199), Alabama (3101 and every 3101x), the US regions (3169, 3172–3177), every US state (3101–3156) |
| `P25 P25 Parrot` … `P25 Worldwide` | three |
| `NXDN North America`, `NXDN Worldwide` | two |
| `M17 Broadcast`, `M17 M17-ALL`, `M17 M17-M17` | three |

A **heading row** (`[BM States]`) is a label, not a destination: ENT on it does nothing and the list stays open.

**Which network a row reaches** is in its first word: `BM` = a BrandMeister DMR talkgroup (the number after it is
the talkgroup, Menu 651); `YSF<n>` = a YSF reflector or room through the hotspot's DG-ID n (Menu 680); `WX` = a
Wires-X command; `P25`, `NXDN`, `M17` = those reflectors. `BM 3101 Alabama` and `YSF1 Alabama Link` are two
different networks: whether that YSF reflector is bridged to a BrandMeister talkgroup is up to whoever runs it.
**[built]**

Choosing one row does the work of two steps: it switches band A to that mode **and** writes that mode's
destination — talkgroup into Menu 651 / 662 / 672, DG-ID into 680, callsign into 691. Nothing else moves:
your ID, colour code, time slot, NAC, RAN and CAN are left exactly as they were.

**A pick is written into the channel, so Memory In keeps it. [built]** (memch, 2026-12-23) Every pick from
`FRANK MODE` (a mode row or a destination row) writes the whole route into band A's call fields: **RPT1** = mode
and channel (`DMR1C3`, `P25F7E`, `NXD7`, `YSF12`, `M17C3`), **RPT2** = `FRANK  G`, and **UR** = the destination —
`TG3100` (a 7-digit talkgroup is written as the bare number, `3199999`), `P3199999` for a private call, the 691
call sign for M17 (`ALL`), `CQCQCQ` for YSF and when the mode's talkgroup is blank. **Memory In** (F, [MR] — the 2 key)
stores all three, and a stored channel is a codeplug entry: **its own UR and RPT1 go on the air**, whatever Menus
651–691 say later. Menu 651 / 662 / 672 / 691 is used only when the channel's UR is `CQCQCQ`.

On the **VFO** the menus still steer: saving any route item (651 652 653 661 662 671 672 680 690 691) while
band A's VFO carries a Frank pick re-runs the pick, so RPT1 and UR follow the menu at once. On a **memory
channel** a menu edit changes nothing in the channel — a channel is a channel; to change it, pick again and
Memory In over it (or edit it in Franken-Suite / CHIRP).

**A call heard in another mode.** On the VFO, a pick you have **just made** outranks a call you hear: PTT goes out
on your pick until you change channel or frequency. After that, a call heard in another mode is answered in its own
mode for about 10 s, then the pick is back. **A stored memory channel always transmits as programmed**, whatever
was heard. The first pick after plain D-STAR no longer writes the
default colour code / NAC / RAN in place of yours (it did: an unsealed settings copy, fixed the same day).

**On the image on the radio now (`PFX_SPLASH` and earlier)** a pick writes RPT1 and RPT2 but leaves UR at `CQCQCQ`, so a
front-panel channel keeps its codes but not its talkgroup (Menu 651 / 662 / 672 decides at key-up), and the first
pick after plain D-STAR stores the default codes: pick twice before Memory In. Channels written by CHIRP or loaded
from a franklist Repeater List carry their own UR and work on every image.


The cursor does not open at the top. It opens on **the destination already in use** — on your favourite's row
if it is one of your favourites — so in DMR on 310 the list opens on `BM 310 Tac-310`: one list that behaves like
a per-mode one. Failing that it opens on the current mode's first favourite, then its first built-in
destination, and failing that on the mode row.

The rows are not a list anyone typed. `tools/frankdest.py` reads the hotspot's own config — the DG-ID map
from `/etc/dgidgateway`, the talkgroup names from `TGList_BM.txt` — and checks every room name and every
id against the matching host file before it reaches the radio. The list is therefore exactly as current as
the image: change the hotspot and the radio is stale until a new image is built.

**For YSF voice, only the five DG-IDs exist.** A YSF voice over goes where `DGIdGateway` sends that DG-ID; the
`[Wires-X]` rows (§2.3b) are the one way the radio asks the network for a room; the hotspot was set up for them on
2026-12-20 (`docs/WIRESX.md` §3.2 option A, `docs/YSF_ROUTING.md`). Full detail, including the Menu 812/813 card import, is in
**`docs/DESTINATIONS.md`**.

### 2.3a Favourites: your own rows at the top **[flashed]**

Up to **eight** of your own talkgroups and rooms, straight under the six mode rows and marked with a star:
`*BM 31015 Central AL` (a DMR favourite names BrandMeister and its talkgroup, **[built]**; the flashed image shows
`*DMR Central AL`), `*YSF2 US Amer`, `*P25 10300` (no label: the number). One press does exactly what a
built-in row does — sets the mode and writes its destination — and they need not be on the hotspot's lists.

They are set from a computer over USB, with the radio on the main screen:

```
python3 tools/fvfav.py COM3 add DMR 31015 --label "Central AL"   # label: 10 characters at most
python3 tools/fvfav.py COM3 add YSF 2 --label "US Amer"           # YSF: the DG-ID
python3 tools/fvfav.py COM3 add M17 M17-M17                       # M17: the destination name
python3 tools/fvfav.py COM3 list
python3 tools/fvfav.py COM3 remove 2
python3 tools/fvfav.py COM3 clear
```

**A change is in force at the next F + [\*MHz]** — the list reads them every time it opens; no restart. They
are saved when the tool says *read back and verified*, and survive a power cycle and a Full Reset. They sit in
the range a Menu 800 file carries (`fvfav.py saved.d74 add …` edits such a file for Menu 810; that round trip
has not been re-tested for the favourites). If a write is interrupted the radio shows **no**
favourites rather than a broken one; run the same command again. They live in the settings store at
`0x0F00` (`docs/DESTINATIONS.md` §7 has the format and why that place is safe).

### 2.3b Wires-X: status, connect, disconnect **[flashed]**

**The hotspot is set up** (2026-12-20, `docs/WIRESX.md` §3.2 option A, stage 3a): DGIdGateway hands DG-ID 0 to
YSFGateway, which answers these commands. YSFGateway starts **unlinked**, so DG-ID 0 reaches no reflector until a
CONNECT; DG-IDs 1, 2, 3 and 9 are unchanged. **On the air 2026-12-20 [air]:** every command reached the hotspot and
YSFGateway acted on it (linked Parrot, linked XX-Alabama Link, disconnected), and answered each about a second
later — but the flashed image showed `WX no answer` every time, because the radio was still transmitting when
the answer came (the PTT was still held). **Fixed [built], next image:** the radio now goes back to receive by
itself the moment the command is out (below).

Under the YSF rooms, a `[Wires-X]` group:

| Row | One press |
|---|---|
| `Status: unknown` → `Status: PARROT`, `Status: not linked`, `Status: fail 02034` … | the **status row**: what the last answer said (a linked room by its name; the pop-up has the number too). Choosing it arms a **status request** **[built]** (flashed: `WX ?`, `WX 00001 PARROT` …) |
| `WX Disconnect` | arms **DISCONNECT** |
| `WX>00001 Parrot`, `WX>02034 XX-Alabama`, `WX>00112 US-AMERICA`, `WX>10200 US-North A` | arms **CONNECT** to that room (00001 is YSFGateway's own parrot) |
| `*WX>21080 America` | a favourite room: `fvfav.py COM3 add WX 21080 --label America` (§2.3a) |

**Choosing a row transmits nothing.** It sets band A to YSF on **DG-ID 0** (Menu 680 becomes 0), arms the command
and says `WX armed: press PTT`. **Then press PTT and let go** — half a second is plenty. That press sends the command
— seven short data frames, 0.7 s — instead of your voice, and the radio sends nothing else. Frank finishes the
burst after you let go; a press shorter than about **0.45 s** cuts its end off (the radio's carrier is held for only
0.65 s after the release). **[built] The radio goes back to receive by itself about 1.1 s after the key-up, the
moment the burst is out, even if you are still holding PTT** — as a Yaesu radio's D-X key does — because the answer
comes about a second later and a radio still transmitting cannot hear it (the flashed image keeps transmitting an
empty carrier for as long as PTT is held: that is why it showed `WX no answer` on 2026-12-20). Holding PTT on after
that does not key again; let go and press again for the next over. One command per press: the press after it is
ordinary YSF voice on DG-ID 0, which after a CONNECT reaches the new room.

**The answer** comes about a second later. It appears as a pop-up (`WX 00001 PARROT`, `WX 02034 XX-ALABAMA`) and
stays in the status row the next time the list opens (`Status: PARROT`, `Status: XX-ALABAMA`). Other states that row
shows **[built]**: `Status: press PTT` (armed), `Status: waiting` (sent), `Status: no answer` (nothing within 8 s; pop-up
`WX no answer`), `Status: not sent` (an armed command is dropped after 30 s; pop-up `WX not sent (30 s)`),
`Status: cancelled` (band A left YSF before the press — MODE, another row), `Status: busy`, `Status: offline`, and
`Status: echo …` (your own command heard back, the parrot test of `docs/WIRESX.md` stage 2). The flashed `WX` image
shows the same states as `WX …` (`WX sent, waiting`, `WX no answer` …).

**Refusals**, with the list closed and nothing armed:

* `WX wait 4m (DG-ID)` — for **4 minutes after the end of a YSF over on any DG-ID other than 0**. The hotspot's
  DGIdGateway keeps the last DG-ID in use for 240 s (its RFHangTime), so a command sent sooner would go to *that*
  DG-ID's reflector. The status row counts it down (`Status: wait 3m`; flashed: `WX wait 3m`).
* `WX busy: wait` — a command was sent less than 5 s ago and is not answered yet. There is no automatic retry.

The command carries your **Menu 610 My Callsign** and a neutral model byte (`0x20`: Frank does not claim to be a
Yaesu radio). A restart disarms everything. Room lists, search and typed room numbers are later stages
(`docs/WIRESX.md` §1.2).

### 2.3c Memory channels and codeplugs

A Frank channel is an ordinary memory channel whose D-STAR route fields hold the route: **RPT1** = mode and codes
(`DMR2C1`, `DMR1C12`, `P25293`, `NXD1`, `YSF0`, `M17C0`), **UR** = destination (`TG3100`; a 7-digit group as the bare
number, `3199999`; a private call `P` + up to 7 digits, `P3199999`), **RPT2** = `FRANK  G` (two spaces). At key-up the
channel's route wins over Menus 651–691, which only fill blanks (measured in the emulator). Your ids (610, 650, 660,
670) are global: there is one DMR id for the radio, not one per channel.

| Way | How | Notes |
|---|---|---|
| Front panel | VFO, frequency, Shift / Offset, **F + [\*MHz]** pick, **F + [MR]** Memory In, **ENT** | the talkgroup is kept from the next image **[built]** |
| CHIRP | edit RPT1, RPT2, UR on a DV channel | read the radio fresh before every write |
| `tools/franklist.py` | CSV → Repeater List (Menu 812) and Callsign List (Menu 813); on the radio DR → Frank → mode → group | an import replaces the whole list; `--base` appends |
| Codeplug importer, wizard step 7 **[host]** | pick your CPS's CSV files (Anytone, OpenGD77, CHIRP, our template); order, group, then load the `.d74` it makes with Menu 810 and power-cycle | channels 500-999 only; a whole codeplug at once; see below |
| MCP-D74 | not checked whether it keeps the Frank block | back up with Menu 800 first |

**The codeplug importer** (wizard step 7, `docs/INSTALL_GUIDE.md` *Step 7: Channels*). Pick every CSV file your CPS
exports at once (Anytone `Channel.CSV` + `TalkGroups.CSV` + `Zone.CSV`; OpenGD77 `Channels.csv` + `Contacts.csv` +
`Zones.csv`; CHIRP; or the page's own template). The files are read in the tab; nothing is uploaded. Each DMR row
becomes a DV channel with RPT1 = `DMR<slot>C<cc>`, UR = the talkgroup (`TG91`, a bare 7-digit group, or `P` + a
private id) and RPT2 = `FRANK  G`. FM rows come in unticked; tick the ones you want. Zones map to the 30 memory
groups (0-29), first zone only for a channel in several. Group names (the zone name or your edit, 16 characters)
are written into the `.d74` and the result CSV, but **Menu 810 does not load them** (measured in the emulator):
set them in **Menu 201** (Group Name), or use **Write over USB**, which writes them. The channels go only into **500-999** (start 500, 500 at most); channels 0-499 are never changed, and
a used channel in 500-999 that a row lands on is replaced unless you untick *replace*. Rows the TH-D74 cannot hold
(cross-band TX, All Call) are refused with a note. The output is a copy of your step-6 file (or step-2 backup)
with the channels in it: copy it to `SETTINGS/DATA`, load it with Menu 810, then switch the radio off and on once.
A CSV of the result comes with it. Or **Write over USB** **[radio]** (Chrome/Edge on a desktop computer): writes only
channels 500-999 and the names of the groups your channels use. It reads 500-999 and the group names (twice), shows the byte count and time, then writes with `FK P` compare-and-swap (lost replies settled by a
read, Stop and carry on, read-back of every touched window), asks for a power cycle, and offers Undo and a journal
file; it writes the group names too (`tools/fvstore.py` under the page's Python, `docs/CHANNELS_IMPORT.md` 5c). **Proven on a real radio 2026-12-24:** 45 bytes written to
channel 600 over USB, none lost, every byte read back, and the channel shows after the power cycle. Tested on
the host and in headless Chromium; in the emulator a Menu 800 backup through the importer and Menu 810 gave
channels 500-504 with their routes, 0-499 unchanged, and DMR key-ups that decoded to the planned talkgroup,
colour code and slot.

Converting a DMR codeplug by hand, field by field, with worked hotspot and repeater examples: **`docs/DMR_CHANNELS_QUICKREF.md`**.
One talkgroup per channel; RX group lists, admit criteria and TX contact lists have no equivalent. Repeater limits
(TCXO first) are in §9 and `docs/REPEATERS.md`.

## 2.4 The mode badge **[radio]**

Band A's mode tag names what the **next key-up** will be:

| Badge | Meaning |
|---|---|
| `DMR` `P25` `NXD` `YSF` `M17` | That Frank mode will transmit |
| `DST` | The radio would answer a D-STAR call it has just heard |
| `FRK` | Frank is on and listening; this key-up would go out as stock D-STAR (Auto, nothing heard yet) |
| *outlined* instead of filled | That mode **would not transmit** — either Menu 654 `Frank TX` is `Off`, or the mode is missing a required number (§3.2) |

An outlined badge is the single most useful indicator on the screen: it is the difference between "configured"
and "will actually key".

## 2.5 The caller's country, beside the badge **[flashed]**

Right of the badge, in the 26 × 12 box that the stock radio uses for the Digital Squelch marker (`DCS` / `CCS`),
Frank shows **where the last caller is from**. A 16 × 11 flag is drawn for the 33 countries whose flag survives
that size (US, DE, ES, PL, FR, JP, SE, CH, …). Every other country gets its two-letter code, e.g. `GB`, `IT`, `CA`.
Where the country comes from depends on the mode:

| Mode | Country from |
|---|---|
| DMR, P25 | the id: its first three digits are the country code. No card, no database. **[flashed]** |
| YSF (Wires-X rooms too), M17 | the **prefix of the call sign** the signal carries, by the ITU's allocation of call-sign series: `DL0CALL` is Germany, `G0CALL` is `GB`, `N0DEF` is the US. **[built]** |
| NXDN | the country in the NXDN list built into your image (§5) **[built]**; if the list gives a call sign but no country, that call sign's prefix. Without a list (the public download) NXDN shows no flag |

Portable call signs are read the way hams write them: `DL/N0CALL` (an American operating in Germany) shows Germany,
`N0CALL/P` and `N0CALL/QRP` show the US, and `N0CALL/MM` or `/AM` (maritime or aeronautical mobile) shows nothing.
A few prefixes show nothing on purpose: United Nations, ICAO and WMO stations (not countries), Vatican City and
Palestine (not in the country list), and the B blocks Taiwan's stations use (the ITU allocates all of B to China, so
either flag would be wrong for some of them). The full list is `docs/CALLERID.md` §6.3.

| You see | Meaning |
|---|---|
| a flag or two letters | the last caller, heard within the last ~10 s (the same window that outlines the badge) |
| nothing | no recent call; a D-STAR call; an unknown DMR id; an NXDN id not in the NXDN list; a call sign whose prefix names no country |
| `DCS` / `CCS` | **Menu 620 Digital Squelch is on.** The stock marker always wins; no flag is drawn while it is set |

* It clears by itself ten seconds after the call ends, or at once when you change channel.
* It never covers the received-call screen. Once that screen closes, the flag appears.
* The two letters are black on the White background and white on Black (Menu 906). Flags keep their own
  colours, so on White a flag's white stripes merge into the screen, and on Black its black bands do.
* Band A only.

<div class="pagebreak"></div>

# 3. The menus

Group 6 `Digital`, pages 65–69 — one page per mode, after the stock Digital items, in the group where a user
looks for digital settings. Reached with **[MENU]** and the three digits, like every other Kenwood setting.

| Page | Name | Items |
|---|---|---|
| 65 | Frank DMR | 650 DMR ID, 651 DMR Talkgroup, 652 DMR Color Code, 653 DMR Time Slot, **654 Frank TX**, **655 TX Freq Trim** |
| 66 | Frank P25 | 660 P25 ID, 661 P25 NAC, 662 P25 Talkgroup |
| 67 | Frank NXDN | 670 NXDN ID, 671 NXDN RAN, 672 NXDN Talkgroup |
| 68 | Frank YSF | 680 YSF DG-ID |
| 69 | Frank M17 | 690 M17 CAN, 691 M17 Destination |

**654 and 655 sit on the DMR page but belong to all five modes.** Kenwood's numbering gives group 6 ten pages
and the stock settings use five, so five pages are left for five modes and the two whole-radio settings have to
share one. They are on the first Frank page, which is the first place a user arrives.

**A memory channel overrides the route menus.** A stored Frank channel's own RPT1 and UR (§2.3c) win at key-up; 651–653,
661–662, 671–672, 680 and 690–691 only fill what the channel leaves blank. The ids (610, 650, 660, 670) and 654 / 655
are global.

## 3.1 Every field

| No. | Name | Editor | Range | Default | What it becomes on the air | Status |
|---|---|---|---|---|---|---|
| 650 | DMR ID | text, 8 digits | 1–16777215 | blank | the voice LC's **source address**, in every burst's embedded LC | **[air]** |
| 651 | DMR Talkgroup | text, `P` + 8 digits | 1–16777215; leading `P` = private call | blank | the voice LC's **destination address** and the group/unit flag (FLCO) | **[air]** |
| 652 | DMR Color Code | number, 2 digits | 0–15 | 1 | the **colour code** in every burst's slot type and the sync's CACH | **[air]** |
| 653 | DMR Time Slot | number | 1–2 | 2 | which **timeslot** the bursts go in through a repeater | **[air]** |
| 654 | Frank TX | list | `Off` / `On` | `On` | nothing — `Off` makes every key-up stock D-STAR | **[air]** |
| 655 | TX Freq Trim | text, 5 chars | −1500…1500 Hz, 1 Hz steps; **blank = none** | blank | a DC term in the modulation meant to shift a Frank carrier, every mode. **Has no effect on the air on this radio** (measured 2026-12-18: −74 Hz for +450 set; `docs/ONAIR_20261218.md` §9) — leave blank | **[air: no effect]** |
| 656 | QSO Log | list | `Off` / `On` | `On` | whether contacts are recorded at all — `Off` stops new records being written; it does not erase the ones already held, and `FK Q` still reads those out | **[cable]** |
| 660 | P25 ID | text, 8 digits | 1–16777215; blank = the DMR ID | blank | LDU1's link control **source address** | **[air]** |
| 661 | P25 NAC | text, 3 hex | 000–FFF | 293 | the **NAC** in every frame's NID (HDU, LDU1, LDU2, TDU) | **[air]** |
| 662 | P25 Talkgroup | text, 5 digits | 1–65535 | blank | the HDU's **TGID** and LDU1's link control destination | **[air]** |
| 670 | NXDN ID | text, 5 digits | 1–65535 | blank | the VCALL's **source unit** (and the voice SACCH superframe's) | **[air]** |
| 671 | NXDN RAN | number, 2 digits | 0–63 | 1 | the **RAN** in every SACCH | **[air]** |
| 672 | NXDN Talkgroup | text, 5 digits | 1–65535 | blank | the VCALL's **destination** | **[air]** |
| 680 | YSF DG-ID | number, 2 digits | 0–99 | 0 | the **DG-ID** in every frame's FICH | **[air]** |
| 690 | M17 CAN | number, 2 digits | 0–15 | 0 | the **CAN** in the LSF's meta field | **[air]** |
| 691 | M17 Destination | text, 8 chars | call-sign charset; `ALL` = broadcast | `ALL` | the LSF's **destination address** | **[air]** |

![Menu 670, NXDN ID — one of the five Frank pages, reached with **[MENU] 6 7 0** like any Kenwood setting. The
field is blank here, which is its default and the reason NXDN refuses to key until you fill it in: unlike P25 it
does **not** fall back to the DMR ID. `5/5` is the digit cursor.](img/m55_menu670_nxdn.png)

![Menu 656, QSO Log — `On` by default, which is why the contact log starts filling the moment the radio
hears somebody.](img/m55_menu656_qsolog.png)

Two fields every mode uses are **not** in this list, because the radio already has them:

* **Menu 610 `My Callsign`** — the source call sign of a YSF or M17 transmission (YSF CSD1/CSD2 and the V/D2
  data channel; M17's LSF source address). The same call sign D-STAR uses, and required for *all* modes.

  ![Menu 610, My Callsign. Six slots; slot 1 is the one that is used. **Blank here means every mode silently
  refuses to key** — and a Full Reset blanks it while leaving the Frank settings block
  intact.](img/m55_menu610_dv.png)
* **The DMR ID (650)** stands in for the P25 id when 660 is blank, so one number starts you off. **NXDN does
  not fall back** — see §10.

## 3.2 What a mode needs before it will transmit

`Frank TX` = `On`, Menu 610 set, and:

| Mode | Also needs |
|---|---|
| DMR | 650 DMR ID, 651 Talkgroup |
| P25 | 662 Talkgroup (660 optional — falls back to 650) |
| NXDN | **670 NXDN ID** (no fallback), 672 Talkgroup |
| YSF | nothing more — the call sign is the identity |
| M17 | nothing more — 691 defaults to `ALL` |

A mode missing a number shows a pop-up — `FRANK: set DMR ID (650)`, `FRANK: set NXDN ID (670)` — its badge is
outlined, and **the key-up goes out as stock D-STAR instead of being refused**, so the transmitter is never left
stranded.

<div class="pagebreak"></div>

# 4. Transmit frequency trim (Menu 655) **[air: no effect]**

Every radio's TCXO has its own error. The author's radio is about **3 ppm low on both transmit and receive**
(measured 2026-12-14, both directions independently); yours will differ. 3 ppm at 446 MHz is ~1.3 kHz, and the modes are not equally tolerant of it: DMR is the least
tolerant by a wide margin, which is a candidate explanation for DMR's 3.9 % BER against YSF's 0.4 % without
needing a second cause.

655 shifts the carrier of **Frank key-ups only** — stock D-STAR, FM and everything else are untouched — by
adding a DC term to the two-point modulator. Range −1500…1500 Hz in 1 Hz steps; **blank means no trim at all**,
which is not the same as `0`.

The trim takes effect within a second of leaving the menu, which makes a three-point sweep three visits to a
menu rather than three microSD round trips. `docs/TRIM.md` §7 is that sweep. It was run on 2026-12-18 and the trim
**does not move the carrier on the air**: leave 655 blank. On a hotspot, sweep its `RXOffset` instead; on a repeater
the only fix is the TCXO service adjustment. Both are in **`docs/FREQ_OFFSET.md`**.

<div class="pagebreak"></div>

# 5. What Frank receives

The receiver runs **all** the modes at once on band A and displays what it hears. There is no "receive mode" to
set; Menus 650–691 are about transmitting.

* **Caller ID: the call sign on the call screen.** **[flashed]** (personal use only: RadioID's terms forbid
  re-publishing their data, so an image with this table is for your own radio) When a DMR or P25 call comes in, the stock
  received-call screen shows the caller's **call sign** where it used to show the 7-digit id — `N0CALL  /DMR`
  instead of `3112345 /DMR` — and so does everything else the radio fills from that field. The message line
  under it still carries the full number (`DMR 3112345>TG91`), so the id is never lost.
  * **Which ids:** every id issued in the United States block, **3100000–3179999** (MCCs 310–317, about
    77,000 call signs), from RadioID.net's published list as it stood when the image was built. The list is
    inside the firmware image; **no card is needed**, and it does not change until a new image is built.
  * **Not in the list** (a newer registration, a non-US id, a call sign longer than six characters): the
    number, exactly as before.
  * **NXDN** **[built]**: NXDN unit ids are a separate numbering (NXDN 12345 is not DMR 12345), so the image
    carries a second list, RadioID's NXDN registry (`nxdn.csv`, about 20,800 ids **worldwide**, 0–65535). An
    NXDN caller in it shows `N0NXA   /NXDN` instead of `12346 /NXDN`, and the country beside the badge comes
    from the same list (§2.5). Not in it, or a call sign longer than six characters (16 of the list's entries,
    e.g. Australian `VK2Fxxx`): the number, as before. Like the DMR list, it is your own RadioID download, built
    in when the image is made (`tools/mkupdaters.sh` stops without it; `docs/CALLERID.md` §6.2).
  * **YSF, M17, D-STAR:** unchanged. YSF and M17 send call signs.
  * The call screen can come up up to 0.2 s later than before while the radio looks the id up; in practice the
    answer is there in a few milliseconds and nothing is heard missing (the voice waits in its buffer).
  * The country is beside the badge (§2.5). The operator's **name**, and ids outside the US block, need the
    card database (`FRANKEN.CID`), which is not read yet — see `docs/CALLERID.md` and `docs/CALLERID_DISPLAY.md`.
* **The DV digital squelch indicator** (screen elements 42 and 43) shows DCS and CCS state. **[radio]** With
  Menu 620 Off, the same box carries the caller's country (§2.5).
* **Receive polarity** is a setting, not something inferred. Settings byte `+5`: 1 normal, 2 inverted, anything
  else infer. It defaults to **inverted** for this radio. This is not cosmetic — DMR's two sync words are each
  other's complement, so a receiver that infers polarity can only commit on a FEC-bearing burst, and there are
  none between a call's header and its terminator. Any receive window opening mid-call therefore decoded
  *nothing, ever*. Pinning polarity is the fix. **[air]**
* **POCSAG** paging is written and tested as receiver slot 5, but is **[host]** only: the radio image is built
  with `FV_POCSAG=0` because it does not fit in the DSP's remaining bytes. `docs/POCSAG.md` §10.

<div class="pagebreak"></div>

# 6. Hotspots, reflectors and networks

Frank puts frames on the air; where they go after that is the hotspot's business, and almost all of it is
configured there rather than on the radio. **`docs/YSF_ROUTING.md` is the field-by-field reference** for the YSF
side, including every setting in `mmdvmhost`, `ysfgateway`, `dgidgateway` and `ysf2dmr`, and the three ways to
reach a destination.

The short version:

| You want | Set on the radio | Set on the hotspot |
|---|---|---|
| Echo test | 680 = **9**, mode YSF (`YSF9 Parrot`) | `dgidgateway` `[DGId=9] Type=Parrot` (in place) |
| A YSF or FCS reflector, changed from the radio | 680 = 0 + a `[Wires-X]` CONNECT (§2.3b) | `dgidgateway` `[DGId=0] Type=Gateway` → `ysfgateway` (in place since 2026-12-20) |
| **A reflector picked from the radio** | **680 = the DG-ID** | `dgidgateway`, one `[DGId=n]` block per destination |
| BrandMeister (DMR) over YSF | mode YSF | `ysf2dmr`, real `Id`, real `Password`, `StartupDstId` = the talkgroup |

**Hotspot offsets.** Start the hotspot at `RXOffset=0` and `TXOffset=0`, then sweep `RXOffset` in DMR while watching the
dashboard BER (`docs/FREQ_OFFSET.md` §3). Each radio's TCXO error is its own: never copy another radio's number. A
shared hotspot's `RXOffset` applies to every radio it hears (§5 of that file).

Two things are worth knowing before you plan around this:

* **Frank's voice is voice; WiresX is a separate press.** A real Fusion radio changes reflector by sending a WiresX
  data frame. Frank's YSF voice is FICH + CSD + V/D2 voice and nothing else; the `[Wires-X]` rows of the list
  (§2.3b) send the data frames as a press of their own. **[flashed]** The hotspot has YSFGateway behind DG-ID 0
  since 2026-12-20 (`docs/WIRESX.md` §3.2, option A); DG-IDs 1, 2, 3 and 9 keep their fixed rooms.
* **BrandMeister over YSF is a repack, not a transcode.** Frank's YSF carries AMBE+2 49-bit voice parameters and
  DMR carries the same parameters re-FEC'd to 72 bits, so YSF2DMR never decodes speech. The practical
  consequence is that a BrandMeister call can be made over YSF without touching DMR at all.
  `docs/YSF_BRANDMEISTER.md`. (This used to read "the mode this radio transmits best (YSF, 0.4 %) instead of
  the one it transmits worst (DMR, 3.9 %)". **As of 2026-12-17 that is no longer true**: with the hotspot's
  `RXOffset` tuned to the author's radio DMR transmits at **0.1–0.2 %**, the cleanest of the five. The repack is still
  a repack and the route still works; it is simply no longer a way of avoiding DMR.)

<div class="pagebreak"></div>

# 7. Configuration storage

Frank's settings live in the radio's own settings store, written through the firmware's own API — Frank has no
flash-write routine of its own and does not need one.

* **Settings block v1** at store offset `0x00FF0`, 16 bytes: `+3` the flag bits, `+4` DMR timeslot, `+5`
  receive polarity, `+6` `dmr_tx_adj` (still 0 and unmeasured), `+8` own DMR id, `+12` transmit frequency trim
  (int16 Hz, `0xFFFF` = none), `+15` checksum. **`+2` is the version byte and must stay 1** — a 2 makes older
  modules turn transmit off. `+14` is the last free byte.
* **The flag bits at `+3`**: bit 0 receive, bit 1 transmit (Menu 654), **bit 2 QSO logging (Menu 656)**. An
  unwritten byte is `0xFF`, so every one of them reads as on by default — which is why a radio that has never
  seen a Frank block still receives, transmits and logs.
* **Extension block** at `0x00FA0`, 80 bytes, holds the per-mode numbers (NXDN id, talkgroups, NAC, RAN,
  DG-ID, CAN, M17 destination).
* **Both survive a Full Reset.** Menu 610 does not. That asymmetry is the trap in §0.

Written three ways: the menus (§3), `tools/frankcfg.py` over the microSD card **[host]**, and a `FRANKEN.CFG`
file on the card read at boot.

<div class="pagebreak"></div>

# 8. The computer-side tools **[host]**

None of these is needed to use the radio. They exist because the radio cannot measure itself.

| Tool | What it does |
|---|---|
| `tools/fvupdater.py` | Builds a Kenwood-format firmware updater from a patched image. **The owner runs the updater; it is never started from a script.** |
| `tools/armpatch.py`, `armbuild.py`, `armhook.py` | Build and place the ARM patch |
| `tools/mkupdaters.sh` | Builds *and verifies* the updaters — the one entry point |
| `tools/frankcfg.py` | Writes the settings block to a microSD card |
| `tools/fkcat.py`, `catbridge.py` | The `FK` CAT commands over USB, and the bridge to a remote serial port. `fkcat.py COM3 cw` is a live view of the CW decoder **[radio]** |
| `tools/fvlog.py` | Reads the contact log off the radio and writes **ADIF**, which every logging program imports — `fvlog.py COM3 --adif out.adi` **[radio]** |
| `tools/postflash.py` | **The whole post-flash battery in one command** — waits for the port to come back without ever opening it, puts a fresh bridge up, checks the image landed (`FK` word count against this source tree), fv_stat sanity including the DSP block counters actually advancing, that stock CAT still answers, that the PTT gate arms and disarms *without keying*, the CW speaker capture, then seeded receive and keyed transmit for every mode against the hotspot. Writes `report.json`. **[air]** |
| `tools/nightrun.py` | One mode at a time, unattended, over and over: key up, read the hotspot's log, then wait for the parrot to come back |
| `tools/fvlogo.py` | Replaces the boot splash (picture 592 of a self-describing PNG bank) — `docs/BOOTLOGO.md` **[flashed]**; `mkupdaters.sh --splash PNG` puts it in an updater (§8.2) **[built]** |
| `tools/fvcid.py` | Builds `FRANKEN.CID`, the caller-id database, for the card |
| `tools/iqmeas.py`, `iqcal.py`, `bersweep.py`, `rxsweep.py`, `symlevels.py` | Measurement against an RTL-SDR |
| `host/fv_dvnet.c`, `host/fv_ysfnet.c`, `tools/dv_send.py`, `ysf_send.py` | Per-mode network seeders — generate real frames and send them to a hotspot, which is how each mode was proved on receive |
| **Franken-Suite** (a separate project) | The cross-platform desktop app: channel editor over the fully decoded 40-byte memory record, mode editor, emulator launcher |
| **The web page** (`web/`) | The install wizard: your details, the backup, the patcher (the same tools in the browser, no upload — `docs/WEBPATCH.md`), full reset, restore, a settings file, a channels import (step 7), a hotspot sheet; step 9, *Your radio now*, reads the radio over USB (below) |
| `tools/fvread.py` | Reads the radio's model, Frank, Menu 610 and the ids, read only — `fvread.py COM3` |
| `tools/fvd74.py` | Checks a Menu 800 backup and writes a call sign, ids, timeslot, colour code and favourites into a copy of it for Menu 810 — `fvd74.py backup.d74 -o new.d74 --call N0CALL --dmr-id 3112345 --nxdn-id 1234` |

## 8.1 The `FK` CAT commands **[air]**

Over the radio's USB serial port, `FK` plus a letter:

| Sub | Meaning |
|---|---|
| `A` | Arm — expires on its own |
| `T` | Key up — only when armed, and only for a bounded ceiling |
| `K` | Keep-alive, pushing the dead-man timer out |
| `W` | Exercise the start watchdog, so a host can see it work |
| `R` | Release |
| `Z` | Disarm |
| `S` | Status |
| `D` | Debug counters |
| `C` | **CW receive** — detector present, key up or down, WPM, signal margin, the window count and the decoded line **[radio]** |
| `L` | **The CW line on the screen** — which band has it, what it shows, and the TNC state byte, so a blank strip can say *why* it is blank **[radio]** |
| `Q` | **The contact log** — `FK Q` how many records are held, `FK Q<nn>` one record, oldest first **[radio]** |
| `G` | **Read the settings store** — `FK G<ooooo>` gives 32 bytes of it, which is where every menu item the radio has is kept **[radio]** |
| `P` | **Write one byte of it** — `FK P<ooooo><cc><nn>`, a compare-and-swap: the write is refused unless the byte is `cc` now **[radio]** |

**Software PTT is deliberately gated**: arm, then key, with a ceiling and a dead-man timer, and it disarms
itself. There is no unrestricted remote PTT and there will not be one.

**Fixed 2026-12-26 [built]:** in earlier images the radio kept each answered `FK` line in its own queue and could run
an old one again later: `FK A` then `FK T` keyed up twice, still inside the arm window. An answered `FK` line is now
done.

### Setting the radio up from a computer **[radio]**

`G` and `P` are the menus over USB. Every setting the radio keeps — Kenwood's and Frank's — is a field in one
327,680-byte settings store, written through the firmware's own journal, so a value put there from a host
survives a power cycle exactly as one typed on the keypad does:

```
tools/fvmenu.py COM3 get 1024          # read it
tools/fvmenu.py COM3 set 1024 00       # change it
tools/fvmenu.py COM3 dump before.bin   # all of it, for a backup or a diff
tools/fvfav.py COM3 add DMR 3101       # a favourite in the destination list (§2.3a)
```

**Every write is a compare-and-swap.** The tool reads the byte, tells the radio what it read, and the radio
refuses the write if the byte is not that — so a wrong offset is a refusal, not a setting you were not looking
at quietly changing.

Two limits worth knowing, both in `docs/USBMENU.md`: a setting the firmware reads once at boot may not take
effect until the radio is restarted, even though the menu screen shows the new value; and the write runs in the
CAT task, so **do not drive it while a menu editor is open on the radio**. Which menu number lives at which
offset is a map that is being built item by item — `fvmenu.py diff` of two dumps taken either side of one menu
change is how an unmapped item is found.

### The install wizard on the web page **[radio]**

The page walks a first install in nine steps. It is hosted at **https://billytech.org/ham/kenwood/th-d74/frank/**
(or run `web/serve.py` from this repository). Everything typed and every file picked stays in the tab's memory;
nothing is uploaded or stored. **You install at your own risk and take full responsibility** for your radio, its
firmware, the install, its recovery and what you transmit; nobody owes you support. Waiver 4 on the page says so
and asks you to accept the FrankenVerter Personal-Use Licence (`LICENSE`) before the Patch button works. **`docs/INSTALL_GUIDE.md` is the user's guide to it**: every step in order, with the
page and every radio screen it touches on both Menu 906 backgrounds, what can go wrong at each step and how to recover.

1. **Your details.** Call sign (Menu 610; memo optional), DMR id (also P25 unless a P25 id is given), an optional
   P25 id, the NXDN id (a separate 16-bit range: the page refuses your DMR id cut to 16 bits, and with no NXDN id
   it warns rather than inventing one), timeslot, colour code, up to eight favourites with fvfav's limits. Each is
   checked as you type. Pick your RadioID `user.csv` (or a hotspot's `DMRIds.dat`) and `NXDN.csv` and each id must
   belong to your call sign; one that belongs to someone else stops step 6. **Fill from my radio** reads them over
   USB (Chrome / Edge, read only, the same read as step 9).
2. **Back up.** `[MENU] 8 0 0` (after `8 0` the SD Card *Export* page shows *Config Data*; the last `0` starts it) saves straight away (*Saving the Data*, about 10 s), `[A/B]` (OK) at *completed*;
   copy `KENWOOD/TH-D74/SETTINGS/DATA/mmddyyyy_hhmmss.d74` off the card and pick it. The page checks it (size,
   `TH-D74` header, firmware version, the settings not blank) and shows its Menu 610 entries, Frank blocks, ids
   and favourites. **The Patch button stays off until a backup has passed this check**, as it does until the
   four waivers are ticked.
3. **Patch and install**: the patcher, unchanged.
4. **Full reset**: `[MENU] 9 9 9`, `DOWN` twice (VFO, Partial, **Full**), `ENT`, then a short `[A/B]` (OK) at
   *Are you sure?*. It clears all six Menu 610 call signs; Frank's block `0x0F00`–`0x0FFF` survives (found in the emulator).
5. **Restore**: `[MENU] 8 1 0`, pick the file, `ENT`, `[A/B]` (OK) at *It will restart now*. A Full Reset sets
   Menu 906 back to Black; the restore brings White back (emulator).
6. **Your settings into the radio.** **Over USB** (Chrome / Edge) **[host]**: *Write over USB* first **reads** the
   radio and shows every setting that would change, old → new (Menu 610 entry and its selection, DMR id, timeslot,
   Frank receive / transmit, P25 / NXDN id, colour code, favourites); nothing is written until you tick *I have a
   Menu 800 backup…* and press *Write these N change(s) to the radio*. If the radio already holds everything, it says so and writes
   nothing. The write is one byte at a time with Frank's `FK P` compare-and-swap, in the order that never leaves
   a half-written block readable as valid (Frank blocks: version byte off first, data, check, version last;
   favourites: marker cleared first, written last; Menu 610: the entry first, the selection last); a byte that
   already holds its value is skipped. Before the first byte it reads the whole range again and stops if anything
   moved since the plan (the radio's own menu, another program). Each byte is read back; **at the first refusal or
   mismatch it stops**, reads the radio again and shows what state each block is in, and how to recover: press
   *Write over USB* again (it writes only what is still different), or Menu 810 with the step-2 backup to put
   everything back. Keep the radio on its main screen and do not transmit while it writes. The page may only send
   reads and `FK P` to the bytes of the plan you confirmed; a transmit, key or menu command, or a write anywhere
   else, is refused twice before the cable (in the Python and in the page). From a command line:
   `tools/fvwrite.py COM3 --call … --dmr-id … [--nxdn-id …] [--fav DMR:3101:LABEL] [--dry-run | --check]`.
   **The settings file works in every browser:** the page writes your details into a copy of the backup, reads the copy back and shows every
   value, and offers it as `mmddyyyy_hhmmss.d74`. Copy it to `SETTINGS/DATA` and load it with Menu 810. Only
   the fields entered change: Menu 610's entry and selection, the Frank block's DMR id, timeslot and receive /
   transmit bits, the extension's P25 / NXDN id and colour code, the favourites (none listed: left as they are),
   and their check bytes.
7. **Channels** (optional) **[host]**: the codeplug importer (§2.3c). CSV files from Anytone, OpenGD77, CHIRP or the
   template; a table to tick, order and group the rows; the channels go into 500-999 of a copy of the step-6 file
   (or step-2 backup), read back before it is offered; load it with Menu 810, then power-cycle. Also a CSV of the
   result. Group names go into the file, but Menu 810 does not load them: set them in Menu 201. Or *Write over USB*
   **[radio]** (Chrome / Edge; proven on a real radio 2026-12-24): only 500-999 + the used group names; read them,
   plan (count, time), confirm, write with `FK P` (Stop / carry on), read back every byte, switch the radio off and on; Undo and a journal file while the page is open. Group names included.
8. **Hotspot sheet**, printable: call sign, DMR id, colour code, NXDN id and RAN, P25 NAC, P25 / NXDN startup
   reflectors and DG-IDs from the favourites, with the `MMDVMHost.ini` keys, and the warning that RX / TX offsets
   belong to the radio: start at 0 and adjust.
9. **Check**: *Your radio now*, below. With step 1 filled in, it also shows a table of every value from step 1
   against what the radio holds, **PASS** or **FAIL**.

Tested in headless Chromium with synthetic backups and a mock radio, on the host (`tests/test_fvd74.py`,
`tests/test_fvwrite.py`), the USB write in the emulator (`tests/emu/b_webwrite.py`), and **on the owner's radio
(2026-12-22): a dry run, then a 160-byte write, the check step 12/12 PASS**. The radio screens of steps 2, 4, 5 and 6 are from
the emulator (`tests/emu/b_install.py`). Still to try on the radio: whether Menu 810 accepts a file the page made.

### Reading the radio from the web page **[radio]**

Step 9 of the web page, **Your radio now**, shows what the radio holds without changing any of it. Plug the
radio in by USB, switch it on, leave it on the main screen, close MCP-D74 or anything else holding the port, and
click **Connect and read** in Chrome or Edge (Firefox and Safari have no WebSerial; the page says so and the
patcher still works). The browser's list shows Kenwood devices only, and once you have picked the radio the page
uses it again without asking. The first read loads Python into the page, a few seconds; then it shows:

| Row | Where it comes from |
|---|---|
| Model | stock `ID` |
| Frank | `FK`: installed or not, status words, DSP module running |
| Menu 610 My Callsign | the entry in use (1-6), its call sign and memo; a blank call is flagged, because the radio will not transmit without it |
| DMR id, P25 id, NXDN id | Menus 650 / 660 / 670; a P25 or NXDN id of 0 shows what the radio uses instead (the DMR id, or its low 16 bits) |
| DMR timeslot, Frank receive / transmit | Menus 653 / 654 |
| Frank settings block | valid, never saved, or failing its check (the radio then receives but does not transmit) |
| Favourites | the `*` rows of F + [\*MHz], as the radio draws them |
| Commands sent | every command the page sent, so you can see it only read |

**The panel writes nothing, and the page enforces that** (step 6's write is the only session with a write gate). Only read commands (`ID`, `TY`, `FV`, `MD 0/1`, `FK`,
`FK G`, `FK S`) are allowed; anything else, a store write, a key press, a transmit command, is refused twice
before it reaches the cable, once in the Python that speaks the protocol and once in the page's last step before
the port. What it can say when it cannot read: *no WebSerial*, *no port chosen*, *the port is busy*, *no answer
from the radio* (off, or the wrong port: the port stays listed while the radio is off), *Frank not installed*
(stock firmware), *connection lost*. The same read runs from a command line as `tools/fvread.py COM3`.
Tested against a mock radio in the browser, against the emulator, and on the owner's radio (2026-12-22, every row
correct).

## 8.2 Your own power-on splash **[built]**

The picture the radio shows for about a second at power-on — Kenwood's handheld beside the Earth, with the
opening message drawn over it — can be replaced. It is picture 592 of the radio's picture bank (the IMAGE DATA
segment); nothing else changes: no code, no DSP byte, no setting, and the radio's opening message (`HELLO !!`
unless you changed it) is still drawn over the new picture. The KENWOOD wordmark that flashes up before it on a cold
boot is a different mechanism and stays. Details: `docs/BOOTLOGO.md`.

1. **Make the picture: 240 x 180 pixels, 256 colours (8-bit palette PNG), at most 31,744 bytes.** Avoid pure
   magenta (`#FF00FF`): the radio draws it as transparent. From any 240 x 180 picture:

   ```sh
   python3 -c "from PIL import Image as I; I.open('art.png').convert('RGB').quantize(256, \
     method=I.Quantize.MEDIANCUT, dither=I.Dither.FLOYDSTEINBERG).save('build/logo/splash.png', optimize=True)"
   ```

   A photograph-like picture comes to about 23 KB.
2. **Build the updater with it:** `tools/mkupdaters.sh --cwrx --splash build/logo/splash.png` (any build
   accepts `--splash`). A picture of the wrong size or shape stops the build before anything else runs. Check
   for **`IMAGE-OK`** beside `FIRMWARE-OK` and `DSP-OK`: the updater's own picture bank, decoded back out of
   it, is exactly the one with your picture. The updater keeps its usual name — copy it to a name of its own
   before you stage it.
3. **Flash it like any other Frank updater.** The splash travels in the same file as everything else.

**To go back to Kenwood's splash, flash any updater built without `--splash`** (or Kenwood's stock updater):
each of them carries the stock picture bank and puts it back. There is nothing else to undo.

`tools/fvupdater.py --img SEG1.bin` is what carries the bank; it refuses a bank that `fvlogo.py verify` would
fail, one of the wrong size, and one that differs from Kenwood's anywhere outside picture 592's slot.

<div class="pagebreak"></div>

# 9. Safety, legality and limits

* **You are the licensee.** Every number in §3 names somebody. Put in your own.
* **AMBE+2 is patented** (US 8,359,197, adjusted expiry **2028-05-20**). The vocoder work in this project is
  clean-room against published specifications, which defeats copyright, not patents. The coder is included, with
  the patent named and no patent licence; whether you may build or use it is your responsibility. `FV_NO_AMBE2=1`
  builds without it (P25 and M17 keep voice).
* **A patched radio is still your radio's problem.** The updater writes Kenwood firmware; a failed write is a
  bricked radio. The pre-flight checks and the RX-only updater exist for that reason.
* **Nothing in this project transmits without a human pressing something** — PTT, or an explicitly armed CAT
  sequence with a timer.
* Frank does not change power, deviation beyond the trim, frequency, or the bands the radio will transmit on.
* **Repeaters are untested.** Every on-air result so far came through one simplex hotspot. The biggest limit is the
  radio's own frequency error: a repeater cannot be offset to meet you, so a radio more than about 1 ppm off
  (about 450 Hz on 70 cm) needs its TCXO adjusted before DMR, P25 or NXDN will work there (`docs/FREQ_OFFSET.md` §6,
  §8). Also: one talkgroup and one DMR id per channel; on DMR the carrier is held through the other timeslot, which
  blocks that slot's users; no busy check and no repeater wake-up handling; DMR slot timing is host-tested only;
  receive follows the first slot it locks; P25 phase 1, NXDN48 and YSF V/D mode 2 only. `docs/REPEATERS.md`.

<div class="pagebreak"></div>

# 10. Mistakes we actually made, so you do not repeat them

These are in the manual rather than hidden in a log because each one looked like a hardware fault at the time.

1. **A blank Menu 610 refuses to key, silently.** Hours lost. If a key-up does nothing, check 610 *first*.
2. **NXDN went out as ID NNNN, which is issued to another licensee.** It was *entered*, not computed. The
   firmware never falls back to the DMR id for NXDN — and the test suite had been asserting a fabricated
   masked id as correct, so the suite stayed green while transmitting the wrong identity. An out-of-range
   NXDN identity is now forced to 0, which claims nobody.
3. **`SelfOnly=1` on a hotspot rejects your radio silently**, and it looks exactly like a demodulation
   failure.
4. **A hotspot placeholder id (`1234567`) or password (`passw0rd`) is not a working configuration.** It
   misattributes your traffic or fails the login.
5. **Mid-call receive entry decoded nothing at all**, for a reason that was not obvious: inferred polarity can
   only be committed on a FEC-bearing burst, and there are none mid-call. Polarity is configuration now.
6. **"Green CI" is not "it works".** Four green tests watched a real defect ship — `docs/HEADERS.md` §8.

<div class="pagebreak"></div>

# 11. CW on band B — decode and MCW transmit **[radio: receive; flashed: MCW transmit]**

**The receive half is built, flashed and running on the owner's radio** (2026-12-16). The decoder answers over
the cable, and the decoded line is drawn on band B's indicator line. The first morning on the radio also found
one real fault, which is fixed and described in §11.3 — read it before you trust a frozen line.

**What the stock radio does.** Band B hears CW — it is one of band B's modes, five [MODE] presses from FM —
and menu page 17 `<CW>` holds exactly two items, not the five the older notes claimed: **170 Pitch Frequency**
(800 Hz default, 100 Hz steps) and **171 Reverse** (Normal / Reverse). Entering 172, 173 or 174 just opens the
page again. The radio **cannot transmit CW at all**: there is no key jack, no keyer, and no CW setting on the
transmit side.

**The measurement, 2026-12-15.** The one question was whether the stock DSP puts CW audio on the stream
Frank's hook already sees. It does. A speaker capture off the radio came back **800 Hz, peak 16,266 of 32,768,
with a clear keying envelope** — gaps in the right places, not a steady tone.

It also answered a question nobody had asked. The converter that carries that audio **runs at full rate only
when band B is demodulating in the DSP**, which it does in CW and SSB. In FM it runs **about 84 blocks a
second against 2,000** — measured in the emulator, and the reason the "once a second" settings clock had to be
moved to the CPU's time-stamp counter (`docs/LESSONS.md`). 84 blocks is roughly 2,000 samples a second where
the detector needs 48,000, and in bursts.

So **band B must be in CW (or SSB)**. That is not a preference and not a design choice: in FM there is no
continuous audio on this path to measure. Whether FM receive audio reaches the DSP by some *other* route is an
open question nobody has answered — the band receive chain runs only in DV, so if there is one, it has not
been found.

**What Frank adds.**

| | What it does | Where it runs |
|---|---|---|
| **Decode** | Reads CW off band B and prints it as text, 48 characters | DSP detects the tone; **ARM** slices and decodes |
| **MCW transmit** | Sends a stored message as an audio tone on the FM transmitter (F2A) | ARM schedules; DSP generates **[source]** |
| **Carrier-shift transmit** | Sends it by moving the carrier instead, so a CW or SSB receiver hears real CW | the same two halves **[source]** |

**The split is forced, and it is worth knowing why.** The tone detector is on the DSP and the decoder is on the
ARM. Building the decoder into the DSP module as well overflowed its memory by 3,235 bytes — the DSP has 1,272
bytes free in total, the ARM has about a megabyte. So the DSP turns audio into a stream of 4 ms loudness
readings and the ARM does everything else.

**Speed.** The decoder tracks the sender's speed rather than being told it — two estimates, dit and dah, with
the boundary halfway between them, so it recovers inside one character even when it was switched on
mid-transmission at the wrong speed. It holds through ±28 % element jitter, which is hand sending. The
transmit side runs 5–40 WPM.

**The limit worth knowing before trusting it.** The tone filter is 4 ms long, which makes it about 250 Hz
wide. A signal **600 Hz away is only 31.5 dB down** in it. On receive that is the radio's own CW filter's job,
and the radio does it. It means the decoder is only as selective as the filter in front of it: in a wide FM
passband it will take dits from anything tone-like nearby.

**The pitch follows Menu 170.** The ARM reads the radio's own CW pitch and hands the DSP the filter
coefficients for it, so tuning Menu 170 retunes the decoder. Until a filter has been handed over the detector
does not run at all — no pitch, no filter, nothing to detect with — which is why `windows` is the first thing
to check (§11.1).

**Per-element keying is impossible on this radio, and that is measured.** The carrier is at half amplitude
40 ms after PTT and full at 100 ms, and deviation stays unmodulated until 400 ms. A 20 WPM dit is 60 ms. So
CW transmit holds PTT for the whole message and keys the modulation, which is what every working
implementation on any radio of this kind does.

## 11.1 Using the decoder **[radio]**

`tools/mkupdaters.sh --cwrx` builds `TH-D74_V111_FRANK_B_CWRX.exe`. It is a normal release in every other
way — every digital mode works exactly as before. (Each image staged for flashing is copied to a name of its
own first, so that uploading a new one can never land on the file an updater is reading: the build in the
owner's radio is `..._CWLINE2.exe` and the one waiting is `..._CWLINE3.exe`. `docs/STATE.md` has the hashes.)

1. **Band B to CW first, then the frequency.** Changing band B's mode can reset its frequency, so set the mode
   and then tune it.
2. **Volume well up.** The detector listens *after* the volume control, so at volume 0 there is nothing to
   hear.
3. **Menu 170** sets the pitch the decoder listens for — 400 Hz to 1500 Hz in 100 Hz steps. The radio's
   default is 800 Hz and the detector follows the menu within about a tenth of a second of a change.

   ![Menu 170, Pitch Frequency. Under the emulator the value is blank until the first `UP` or `DOWN` press,
   after which it shows and stays — **stock V1.11 does exactly the same**, so this is not something Frank
   changed.](img/m55_menu170_pitch.png)
4. **Watch the screen.** The decoded text appears on the band's own indicator line, at the right-hand end —
   eleven characters, scrolling, white. See 11.2.
5. On the computer, for the diagnostics the screen cannot show: `python3 tools/fkcat.py COM3 cw`

Read the output in this order, because the first two decide whether the rest means anything:

| | What it tells you |
|---|---|
| **`windows` must advance** | the detector is running at all. If it does not, nothing else matters. |
| **`lost` must stay 0** | the computer is keeping up. Anything else and the decode cannot be trusted — lost audio shortens a gap and joins two letters, so the result comes back confident and wrong. |
| **`stuck` must stay 0** | the slicer has not latched. `-` instead of a number means the radio is older than the counter (§11.3). |
| **`margin`** | how far above the noise the signal is, in dB. It should rise when somebody keys and **fall between overs** — a large margin that never moves, with `key` reading `DOWN`, is the latch of §11.3 and not a strong signal. |
| **the text** | last, and only once the four above look right. |

## 11.2 The decoded line on the screen **[radio]**

The text appears **at the right-hand end of the band's own indicator line** — the same row as `PTT`, the power
level and the `CW` tag — in a strip 70 pixels wide: **eleven characters**, white, scrolling, showing the newest
text. That is enough for a callsign or an RST, which is what a hardware CW reader gives you.

It appears only when **the band is in CW** and only while that band's indicator line is actually on screen; it
disappears when you leave CW, and the strip is handed straight back.

![Band B in CW on 440.000, with `Q DE N0TEST` decoded at the right-hand end of its indicator
line.](img/m54_emu_cw_line.png)

![The same radio with APRS 1200 switched on. The TNC's own indicator has the band A strip, and Frank has given
band B's strip back rather than draw over it.](img/m54_emu_cw_yield.png)

**It is the TNC's strip, and the TNC gets it back.** That rectangle is where the radio shows `APRS 12`,
`NAVITRA 96`, `KISS 12` and the rest when the built-in TNC is running. **Switch APRS or KISS on (`F` + `[5
LIST]`) and the decoded line vanishes for as long as it is on** — Frank yields the space rather than hide
which TNC you are running and how fast. That is deliberate: hiding it would contradict something you
deliberately switched on. Switch the TNC off and the line comes back on its own.

One consequence worth knowing: because Frank yields on **both** bands rather than just the TNC's data band,
APRS on band A will also suppress a CW line on band B. The cable (`fkcat.py COM3 cw`) is unaffected and shows
the decode either way.

**It draws on the radio.** 412 host checks cover the drawing rules and 18 more run it in the emulator — the line
draws, every lit pixel matches the font, a real `APRS 12` indicator takes the strip and gives it back, and
leaving CW restores the screen it started with — and on 2026-12-16 the radio itself answered `FK L25FI T`, which
is band B's strip drawn and holding text. The cable and the screen now agree.

**What the line does on noise, answered.** The question §11.2 used to leave open was what an open squelch does to
it. The answer is not a row of dits: the radio's detector **latched**, read key-down continuously, and froze the
line at the first thing it decoded. That is a real fault with a real fix, and it is §11.3.

If the line is not there and you expected it, ask the radio rather than guessing — `python3 tools/fkcat.py
COM3 cwline` answers with one of three things: which band is showing what, "a TNC is running and Frank
yields the strip to it", or "no band in CW with text decoded". A blank strip looks identical in all three
cases from the front of the radio.

## 11.3 When the line freezes: the latch, and the watchdog **[radio]**

**The symptom.** The decoded line shows a character or two and then never changes again, and `fkcat.py COM3 cw`
reads `key DOWN` on every single poll, with a large `margin` that does not move. It looks exactly like a dead
decoder from the front of the radio.

**What is happening.** The decoder slices at the midpoint between a tracked noise floor and a tracked peak, and
it only updates the floor **while the tone is absent** — on purpose, so that a long dah cannot lift the floor
over its own signal and cut itself short. If the detector ever reads a mark that does not end, the floor stops
being updated, the slice stays below the level that produced the mark, and the mark reads as a mark for ever.
Nothing arriving afterwards can unlatch it. This is what an open squelch did on the owner's radio on the first
morning: twenty-one seconds of unbroken key-down, with `windows` advancing normally and `lost` at 0.

**The fix, in the firmware.** A watchdog breaks any mark that has run longer than **2 s** — past the longest
legitimate element, which is a 720 ms dah at the decoder's slowest speed — throws that bogus mark away without
emitting a character, and **re-primes** the floor so the next quiet window measures it again from scratch.
Merely releasing the key would re-latch on the very next window against the same stale floor.

**How to tell whether your radio has it.** `fkcat.py COM3 cw` shows a `stuck` column:

| `stuck` reads | Meaning |
|---|---|
| `0` | the watchdog is there and has never had to fire |
| a number | it has fired that many times — the decoder recovered itself, the audio is the problem |
| `-` | **the image in the radio predates the watchdog.** It will stay latched until a power cycle |

`TH-D74_V111_FRANK_B_CWLINE2.exe` and everything before it read `-`. `..._CWLINE3.exe` and later count.

**Switching out of CW and back does not cure it.** Measured: the line went from `I T` to `I T N T T T` after
one trip through the mode cycle — the detector restarts, reads one more endless mark, prints a character for it
and latches again. That is the first thing most people would try and it makes the screen worse, not better.

**What does work, whichever build you have:** close the squelch, or turn the volume down. The latch is the
firmware's fault for not recovering; the unending tone that triggers it is an open squelch's.

## 11.4 Quiet gaps read as key-down: the power floor **[source]**

**Fixed 2026-12-25, in builds after `TH-D74_V111_FRANK_B_MEMCH_SPLASH.exe`.** The decoder sets its key-down
threshold halfway between the background level (tracked while no tone is present) and the tone's peak. With
the squelch open on a very quiet channel, the audio between dots and dashes is near digital silence: some 4 ms
windows come out exactly 0 and others a steady -1 left over by rounding. That -1 has a small but real tone power
(about 0.37), so the background swung between "nothing" and "a weak tone", the threshold landed too low, and
every -1 gap was read as key-down. The line showed `E E E E` or `MM M T` in place of the call.

The DSP now treats any window power below 1.0 as exactly 1.0. Below that it is rounding, not signal. Silence
and the rounding offset report the same level, the threshold settles in the right place, and the call decodes.
Real band noise is far above 1.0, so a normal signal decodes exactly as before. Found on the TH-D75 emulator;
proven without the emulator by `tests/cwfloor_test.c` (in `make test`): `CQ DE N0TEST` with the floor, `MM M T`
without it.

<div class="pagebreak"></div>

# 12. The contact log **[radio]**

Every contact Frank hears — DMR, P25, NXDN, YSF, M17, D-STAR **and** CW — is recorded on the radio the moment
it happens, and `tools/fvlog.py` turns the lot into **ADIF**, which every logging program imports.

| | |
|---|---|
| **How many** | 128 contacts, a ring: the oldest is overwritten |
| **What is kept** | the time, the mode, the caller's id and call sign, the talkgroup, and how many voice frames arrived and how many were lost |
| **CW** | a record of its own holding the decoded line, written when the line stops growing — so one message is one record, not one per letter |
| **Turning it off** | **Menu 656 `QSO Log`**, `Off` / `On`, default `On` |
| **Getting it out** | the microSD card (§12.1), or `python3 tools/fvlog.py COM3 --adif mylog.adi` |

**`Off` stops new records being written. It does not erase the ones already there**, and they can still be read
out — which is what the switch honestly means.

**Two things the radio cannot fill in, and does not pretend to.**

* ~~**The frequency.**~~ **Measured 2026-12-15 and now recorded.** Band A's live receive frequency is a u32 of
  hertz at `0xC235C1A0`, found by tuning band A and watching which addresses followed, then tuning band B and
  keeping only those that did *not*. It is also one of the four RAM copies of a channel record that TH-D74
  chapter 28 named, whose `+0` is independently a measured frequency — two investigations agreeing. A range
  check means a future firmware that moves it leaves the field empty rather than wrong. `fvlog.py --freq`
  still overrides, for records written before this was known.
* **The date, when the clock is not set.** The radio parks an unpowered clock at 2020-01-01 and knows the time
  is unset. Those records get **no date at all** in the ADIF rather than a 2020 one. A log that admits it has no
  date can be fixed by hand; one that quietly says 2020 cannot be spotted.

## 12.1 It goes to the microSD card **[radio]**

Put a card in, switch the radio's own **Menu 180 `QSO Log`** to `On`, and every contact Frank records is also
written to the file the radio has always kept:

    KENWOOD/TH-D74/QSO_LOG/MMDDYYYY_HHMMSS.tsv

one file per session, tab separated, which opens in any spreadsheet. Your Frank calls appear in it beside the
radio's own D-STAR lines, in the same 24 columns, with the real mode in the **Mode** column:

| TX/RX | Date | Frequency | Mode | Caller | Called | Message |
|---|---|---|---|---|---|---|
| TX | 2026/12/16 17:57 | 446.550.000 | DMR | 3112345 | TG91 | |
| RX | 2026/12/16 18:04 | 446.550.000 | DMR | 3112345 | TG91 | N0TEST |
| RX | 2026/12/16 09:12 | 14.060.000 | CW | | | CQ DE N0TEST |

**Two switches, and they do different things.** Menu **656** (Frank's) decides whether a contact is recorded
at all. Menu **180** (the radio's) decides whether there is a file on the card. Frank obeys 180 rather than
overriding it, so it never creates a file you did not ask for — with 180 `Off`, or with no card in the slot,
the contacts are still in the radio and `FK Q` still reads them out.

**It fails quiet, every way it can fail.** No card, a card the radio has not mounted, Menu 180 `Off`, or the
radio too busy to take another message: the record stays in the ring and a counter goes up. Nothing appears on
the screen and nothing about logging can make the radio slower to answer a key.

**`FK Q` says which it is.** The reply carries a ready flag and three counters, so you can ask the radio why
your log is empty instead of guessing:

    python3 tools/fvlog.py COM3
    # radio holds 7 record(s); 7 written since power-on; 0 scrolled out of the ring
    # microSD: ready - a card is mounted and Menu 180 QSO Log is On; 7 line(s) written to the radio's own QSO log

**CW is logged only with band B in CW.** The CW decoder is a tone detector listening to the speaker: in any
other mode an open squelch decodes noise, as a string of `E`s. On the screen you can ignore that; in a log it
would be a contact every tenth of a second. So a CW record needs band B actually in CW — which is where a CW
contact happens anyway.

**Your transmissions are in there too, and they say the right mode.** Frank writes no TX line of its own —
the radio already writes one for every key-up, because Frank transmits through the D-STAR transmitter, and a
second would log every transmission twice. What that line used to say was `DV`, with your D-STAR call sign in
**Caller**, `CQCQCQ` in **Called** and `FRANK  G` in **RPT2**. Since 2026-12-16 all four are corrected as the
line goes to the card: the Mode column says the mode that actually went out, Caller and Called carry your
Frank identities (for YSF and M17 the call sign was already right, so it is left alone), and the repeater
columns are cleared, because none of these modes has one. The date, the frequency, the **RF Power** and the
**S Meter** on that line are the radio's own and were already right.

**The S Meter on the lines Frank writes itself.** A received contact carries the radio's own S-meter reading,
taken through the same function the `SM` CAT command uses, so the number means what the radio's meter means:
`0 1 3 5 7 9` for its five segments. A CW line is logged three seconds after the sending stops, so for CW it
is the **peak over the last few seconds** rather than the silence afterwards. **RF Power is left empty** on
those lines on purpose: it describes a transmission, and these are receptions — a number there would be your
own power setting pretending to say something about the other station.

`docs/LOGGING.md` has the whole picture, including how a line reaches the card.

<div class="pagebreak"></div>

# 13. What is not finished

Honest list, in the order it matters. Revised 2026-12-20 with the `WX` image on the radio.

1. **The new features have not been exercised on the real radio yet.** The country flag (§2.5), call signs on the
   call screen (§5), favourites (§2.3a) and Wires-X (§2.3b) are in the image you flashed and pass every emulator
   check in Black and White, but none has been looked at on the radio. The checks still to do with you at the radio:
   a DMR call from the hotspot (call sign + flag), one favourite added over USB, and the Wires-X Parrot test
   (`WX ?`, then `WX>00001 Parrot`).
2. ~~**P25 ends without a terminator**~~ — **fixed and proven on the air.** P25 now ends on its last whole voice
   unit (up to 0.16 s of the very end is not sent: **pause a beat before you release the PTT on P25**) and the
   radio holds the transmitter up to 0.65 s after the release while Frank sends the end. With the hotspot armed
   for P25: **10 of 10** key-ups `received RF end of voice transmission` (was 0 of 6).
3. ~~**DMR mid-call receive missed ~70 % of bursts**~~ — **fixed and proven on the air** (2026-12-18): a call joined
   part-way decodes at 45–46 voice frames a second, the same as one heard from its start.
4. **The author's radio transmits about 3 ppm low.** Its hotspot is offset to meet it. Frank's digital
   trim (Menu 655, §4) was measured on 2026-12-18 to have **no effect on the air**, so the only repair is the
   service-mode TCXO adjustment (`docs/FREQ_OFFSET.md` §8) — it needs the radio opened and a 0.2 ppm counter.
   Until a radio is within about 1 ppm, DMR, P25 and NXDN on a repeater are not expected to work (§9). `dmr_tx_adj` (settings `+6`) is moot for the same reason.
5. **M17 transmits on the air; M17 RECEIVE does not.** The hotspot's modem firmware (2020) predates M17 and
   never keys an M17 transmission. A modem firmware update is the whole of the fix, on the hotspot.
6. **Wires-X v1 is the minimum.** Status, Disconnect, Connect to four listed rooms and to favourite rooms. Deferred:
   a WX badge, ESC to disarm, the answer on the call screen, and v2 (room list, search, typed room number).
   `docs/WIRESX.md`.
7. **DMR/P25 call signs cover the US block only** (3100000–3179999, ~77,000 ids). Other countries and the newer
   32xxxxx US block still show the number; names need the card database, which is not read yet
   (`docs/CALLERID.md`). NXDN call signs cover RadioID's whole NXDN list (worldwide, built 2026-12-22, not yet
   seen on the radio).
8. **The DSP is nearly full: about 1 KB free** in the image you flash (1,081 bytes). Anything new on the DSP —
   POCSAG, CW transmit's element ring — needs space recovered first. ARM-side features are not affected.
9. **POCSAG does not fit in the DSP** and is host-only (`docs/POCSAG.md`).
10. **BrandMeister over YSF has never been keyed.** Analysis only.
11. **D-STAR reflector linking has not been tested with Frank flashed.** It is stock firmware and Frank does not
    touch it, so it should work; that is reasoning, not a measurement.
12. **A rare key-up is cut short by the radio itself** (about one in eighteen: the radio sends one voice frame
    and stops). Six key-ups watched with an SDR on 2026-12-20 all transmitted on frequency and decoded at 0.0 %
    BER; the cause of the rare one is not known.
13. **Memory channels from the front panel keep their talkgroup only from the next image [built].** On the image on
    the radio a Memory-In channel keeps its codes, not its talkgroup (§2.3). CHIRP and franklist channels already work.
    A heard 7-digit talkgroup is shortened to 6 digits in the call's UR, so a channel built from RX History goes to
    the wrong talkgroup (`docs/REPEATERS.md` §2.2).
14. **Nothing has been keyed through a real repeater.** Frequency error (TCXO) first, then slot timing, wake-up and the
    shared slot: §9 and `docs/REPEATERS.md`.
15. **Dual receive is settled as no** for Frank (`docs/DUALRX.md`).
16. ~~**CW receive and the contact log**~~ — done and on the radio since 2026-12-16 (§11, §12); the contact log's
    on-air S-meter check is still owed.
17. **Sky Command** **[built]**: an option when you patch (*Include Sky Command*, off by default). It makes the TH-D74 a
    Sky Command II Commander for an HF station. Seen working in the emulator, not yet on a real radio or on the air.
    `docs/SKYCOMMAND_MANUAL.md`.

<div class="pagebreak"></div>

# Appendix A — Document index

| Document | Read it when |
|---|---|
| `docs/QUICKREF.md` | At the radio. One page, printable |
| `docs/PROGRAMMING_QUICKREF.md` | Setting the radio and the hotspot up; memory channels and codeplugs. Printable |
| `docs/DMR_CHANNELS_QUICKREF.md` | **Turning a DMR codeplug into memory channels.** One page, printable |
| `docs/FREQ_OFFSET.md` | **High BER on DMR, P25, NXDN.** The frequency offset, the hotspot sweep, the TCXO adjustment |
| `docs/REPEATERS.md` | **Before using a real repeater.** What limits Frank Mode there |
| `docs/ROUTES.md` | The route fields (RPT1, UR, RPT2) and the card lists, in detail |
| `docs/INSTALL_GUIDE.md` | **Installing Frank Mode.** The web wizard's nine steps with every page and radio screen, Black and White, and the way back |
| `docs/SKYCOMMAND_MANUAL.md` | **Sky Command supplement**, for updaters patched with that option: working an HF station from the TH-D74 through a Kenwood Transporter (TS-2000 K, TM-D710, TH-D72). One sheet: `docs/SKYCOMMAND_QUICKREF.md` |
| `docs/STATUS.md` | **First.** One screen, present tense, what is true today (`docs/STATE.md` is the long reference) |
| `docs/ARCHITECTURE.md` | Before assuming this is an ARM patch. It is not |
| `docs/BUDGET.md` | **Before adding anything to the DSP.** About 1 KB free — re-read the map, never quote it |
| `docs/MENU.md` | The menu reference the manual's §3 condenses |
| `docs/DESTINATIONS.md` | **Picking a reflector, room or talkgroup on the radio.** Every row in the list, favourites, and where it comes from |
| `docs/WIRESX.md` | **Wires-X**: the design, the protocol, the hotspot layout (option A) and the test plan |
| `docs/YSF_ROUTING.md` | Reflectors, DG-ID and BrandMeister, field by field |
| `docs/YSF_BRANDMEISTER.md` | *Why* BrandMeister over YSF |
| `docs/TRIM.md` | The transmit frequency trim — measured on the air: no effect (§7) |
| `docs/ONAIR_20261218.md`, `ONAIR_20261220.md` | The latest on-air results: P25 10/10, DMR mid-call, trim, the SDR check |
| `docs/CALLERID.md`, `CALLERID_DISPLAY.md`, `CALLERID_ELEMENTS.md` | The caller-id database, the flag box and its drawing |
| `docs/HEADERS.md` | **Before trusting any test.** §8: four green tests that watched a defect ship |
| `docs/DUALRX.md` | Before proposing anything that grows the DSP |
| `docs/CLEANROOM.md` | **Before reading anything from OpenD74.** Prose yes, source never |
| `docs/PUBLIC.md`, `PREPUB_AUDIT.md`, `LICENSE_DECISIONS.md` | Anything to do with going public |
| `docs/LESSONS.md` | After losing time to something |
| `docs/CW.md` | **CW: the whole record.** What was measured, what was built, what is assumed |
| `docs/cw/` | The earlier CW notes. Superseded by `docs/CW.md` where they disagree |
| `docs/LOGGING.md` | **The contact log and the card.** What is recorded, what a card writer must promise, and why the card is not available yet |
| `docs/TELEMETRY.md` | Every `FK` command, field by field |

# Appendix B — Numbers worth having

| | |
|---|---|
| Processors | ARM926EJ-S (UI, logic) + TMS320C674x DSP @ 288 MHz (all modulation) |
| DSP code | 240,768 bytes `.text`, from 9,053 lines of source |
| ARM patch | about 446 KB of a 1,122,048-byte region — **~40 % used**, most of it the 77,000-entry call-sign table |
| DSP free | **1,081 bytes** in the image you flash (CW receiver build); 3,861 in the plain build |
| DSP load | ~14 % busy; ~80 % free |
| Audio block | 24 samples, 0.5 ms, at 48 kHz |
| Radio frequency error | the author's radio: ~3 ppm low, transmit and receive (each radio differs) |
| Measured BER (hotspot offset tuned to the author's radio) | DMR 0.1–0.4 %, YSF 0.0–0.5 %, M17 0.2 %, P25 0.4–0.9 %, NXDN 1.0–1.7 % |
| PTT release hold | up to 0.65 s while Frank sends the end of the call |
| CW detector window | 4 ms, about 250 Hz wide; 32 windows published at a time |
| CW decoder poll | every 5 ms, against a 128 ms budget — the measured cliff is just under 100 ms |
| Contact log | 128 records, a ring |
| Stock firmware | V1.11 |
