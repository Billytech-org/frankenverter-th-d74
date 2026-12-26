---
title: "Frank Mode for the TH-D74: install guide"
subtitle: "The web install wizard, step by step · rev 2026-12-24"
---

# Install guide: Frank Mode on a TH-D74

This guide takes you from a stock TH-D74 to a radio that transmits DMR, P25, NXDN, YSF and M17 with your own call
sign and ids. You do it with the **install wizard**, a web page with nine steps. The page does the patching and
the checking. You press the radio's keys and run the updater.

Read the whole guide once before you start. Allow an hour.

**Pictures.** The page pictures come from the wizard itself, in Chromium, with test values. The radio pictures come
from the TH-D74 emulator running the Frank firmware, with test values: call sign `N0CALL`, DMR id `3112345`, NXDN id
`1234`. Put your own values in, never these. Every radio screen is shown twice, once with **Menu 906 Background
Color** on **Black** (the factory setting) and once on **White**. Use the column that matches your radio.
To see which one your radio uses, press **[MENU] 9 0 6** (MENU to leave).

![Menu 906 Background Color.](journey/img/install_white_906_list.png)

The full manual is `docs/MANUAL.md`. The one-page sheet is `docs/QUICKREF.md`.

## What you need

* **A TH-D74 on firmware V1.11.** The patch fits V1.11 and nothing else. If your radio is older, update it with
  Kenwood's own V1.11 updater first. Your Menu 800 backup (step 2) shows the version on the page.
* **Kenwood's V1.11 updater**, `TH-D74_V111_e.exe`, downloaded from Kenwood by you. Keep an unchanged copy. It is
  how you go back to stock.
* **A microSD card** in the radio, with room for a few files (one backup is 320 KB).
* **A Windows PC and the radio's USB cable.** Kenwood's updater, and the patched one, run only on Windows.
* **Chrome or Edge** (version 137 or later) on a computer, to talk to the radio over USB. Firefox and Safari can
  do everything except the USB steps. See *Firefox or Safari* near the end.
* **A hotspot** (Pi-Star or WPSD) for the digital modes, and access to its settings pages.
* **Your ids.** A DMR id from RadioID.net. An NXDN id if you want NXDN: it is a separate number, issued
  separately. It is never your DMR id cut short.
* **An amateur licence** that covers what you will transmit.

**Open the wizard** in Chrome or Edge at **https://billytech.org/ham/kenwood/th-d74/frank/**. If you run it from
this repository instead: `python web/serve.py`, then open `http://127.0.0.1:8787/`.

**Your install is your responsibility.** You install Frank Mode at your own risk. You alone answer for your radio,
its firmware, the install, getting it back if it goes wrong, and everything you transmit. Nobody owes you support.
The wizard asks you to agree to this, and to the FrankenVerter Personal-Use Licence, in its fourth waiver.

![The step list at the top of the page.](journey/img/install_page_0_steps.png)

## What this download does and does not do

The wizard installs the public build. Read this table before you start, so you know what your radio will show.
Master copy: `docs/PUBLIC_VS_PERSONAL.md`.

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
| Boot picture | **Kenwood's stock picture** | The page patches the firmware and leaves the picture alone. For your own picture, build from source with `tools/mkupdaters.sh --splash`. |
| TH-D74 emulator | **Not in this download** | The emulator is a separate project with its own download, not yet published. You bring your own Kenwood updater for it too. |
| Writing settings to the radio over USB (wizard step 6) | **Chrome or Edge only** | The page talks to the radio through WebSerial, and Firefox and Safari lack it. In those browsers the page makes a settings file you load with Menu 810. |
| Kenwood code, uploads, a server | **Never** | You supply Kenwood's updater and the page patches it in your browser tab. It uploads nothing, and no server sits behind it. |
| Licence | **Personal use** | You may build, install and run it on radios you own, and send changes back. You may not share builds, or use it commercially without written permission. You operate under your own licence, call sign and ids. `LICENSE` has the full text. |

## Two ways back, before you start

Know these before you change anything.

1. **Your backup.** Step 2 saves every setting and memory to the microSD card. Menu 810 loads it back at any
   time. If a later step goes wrong, Menu 810 with that file puts your settings and memories back.
2. **Kenwood's stock updater.** If the radio misbehaves after the update: switch it off, then hold **[PTT]** and
   **[1]** while you switch it on. That is firmware programming mode. Connect USB and run Kenwood's unchanged
   `TH-D74_V111_e.exe`. The update never touches the part of the radio that provides this mode. After the stock
   update, do a Full Reset (step 4) and load your backup (step 5).

## Keys used in this guide

`[MENU] 8 0 0` means: press MENU, then the keys 8, 0, 0 in turn. `[A/B]` is the A/B key, pressed briefly. A screen
shows **OK** at bottom right on its dialogs: that OK is a short press of [A/B]. `DOWN` is the down arrow.
`F + [*MHz]` means press F, let go, then press the *MHz key.

---

## Step 1: Your details

![Step 1, filled in. Each field is checked as you type.](journey/img/install_page_1_details.png)

Type your details:

* **Call sign.** It goes into Menu 610 My Callsign. Frank rides the radio's D-STAR transmitter, and that
  transmitter will not key without a call sign. No call sign, no transmission, in every mode.
* **Memo** (optional) and **Menu 610 entry**. Leave the entry on *automatic*: the page uses the entry that already
  holds your call sign, or the one in use.
* **DMR id** (Menu 650). The page also uses it for P25 unless you give a P25 id.
* **P25 id** (Menu 660, optional). Leave it empty to use the DMR id.
* **NXDN id** (Menu 670). The page refuses your DMR id cut to 16 bits. With no NXDN id it warns you and leaves
  NXDN as it was: NXDN will not transmit until you set one.
* **DMR timeslot** (Menu 653). A simplex hotspot uses 2.
* **DMR colour code** (Menu 652). Your hotspot must use the same one. 1 is usual.
* **Favourites** (optional, up to 8). They appear at the top of the radio's destination list with a star. DMR
  talkgroup, YSF DG-ID, P25 or NXDN reflector, WIRES-X room or M17 destination, and a label of up to 10 characters.
  With no rows, the favourites already in your radio stay as they are.

**Check the ids against RadioID** (optional, recommended). Pick your copy of RadioID's `user.csv` (or a hotspot's
`DMRIds.dat`) and, for NXDN, `NXDN.csv`. The page reads them in the tab. An id that belongs to someone else stops
you at step 6.

![An id that RadioID lists under another call sign. The page blocks the write until you fix it.](journey/img/install_page_1b_idcheck_bad.png)

**Fill from my radio** reads the values a Frank radio already holds, over USB. It only reads.

**What can go wrong**

| You see | Do this |
|---|---|
| A red line under a field | Read it and fix the value. The ranges: DMR id 1 to 16777215, NXDN id 1 to 65535, colour code 0 to 15. |
| *DMR id … belongs to N0CALX, not N0CALL* | You typed someone else's id, or the wrong call sign. Check on RadioID.net. |
| *RadioID's DMR ids have 7 digits; check it* | Check you did not drop or add a digit. |

---

## Step 2: Back up

This saves the radio's whole settings store (memories, menus, Menu 610, and Frank's settings if it has any) to
the microSD card as one `.d74` file. You need it after the Full Reset in step 4. **The page keeps the Patch button
off until it has checked a backup.**

1. microSD card in the radio, radio on the main screen.
2. Press **[MENU] 8 0 0**. After `8 0` the radio shows the SD Card *Export* page with *Config Data* highlighted. The
   last `0` starts the save at once.
3. Wait for *Saving the Data is completed*, then press **[A/B]** (OK). The radio goes back to the main screen.
4. Take the card out (or connect it to the computer) and copy the new file:
   `KENWOOD/TH-D74/SETTINGS/DATA/mmddyyyy_hhmmss.d74`. The name is the date and time of the save, month first.
   Keep a copy somewhere safe.
5. Pick that file on the page.

| | Black | White |
|---|---|---|
| Main screen, before | ![](journey/img/install_black_main_before.png) | ![](journey/img/install_white_main_before.png) |
| After **[MENU] 8 0** | ![](journey/img/install_black_800_page.png) | ![](journey/img/install_white_800_page.png) |
| After the last **0**: *Saving the Data* | ![](journey/img/install_black_800_saving.png) | ![](journey/img/install_white_800_saving.png) |
| Done: press **[A/B]** (OK) | ![](journey/img/install_black_800_done.png) | ![](journey/img/install_white_800_done.png) |

![Step 2 with a good backup picked. The page shows the firmware version, the Menu 610 entries, Frank's blocks, the
ids and the favourites it found in the file.](journey/img/install_page_2_backup.png)

The file never leaves the tab. The page checks its size (exactly 327,936 bytes), the `TH-D74` header, the firmware
version, and that the settings are not blank. **Fill step 1 from this backup** copies values into empty fields only.

**What can go wrong**

| You see | Do this |
|---|---|
| *Not a usable backup*: the size is wrong | You picked another file, or the copy was cut short. Copy it off the card again. |
| *does not start with TH-D74* | Not a TH-D74 Menu 800 file. Save one with [MENU] 8 0 0 and pick that. |
| *settings are blank* | The save did not finish. Save again with [MENU] 8 0 0. |
| A note that the file is from another firmware version | Update the radio to V1.11 with Kenwood's updater, then save again. |
| No file on the card | Check the card is in and formatted by the radio, and that you waited for *completed*. |

![A file the page refused. Patch stays off.](journey/img/install_page_2b_backup_refused.png)

---

## Step 3: Patch and install

The page patches **your copy** of Kenwood's updater in the tab. Nothing is uploaded.

1. **3a What you need**: `TH-D74_V111_e.exe`, taken out of Kenwood's download. Not the `.zip`, not an installer,
   not a file this page made earlier.
2. **3b Four things to accept.** Read each box and tick it: your licence, the risk to the radio and the warranty,
   the copyright and patent position (the payload contains an AMBE+2 voice coder; read that box), and that your
   install is your responsibility: your own risk, no support owed, and the FrankenVerter Personal-Use Licence read
   and accepted (the box links to it). The build record names each waiver with the time you ticked it.
3. **3c Your firmware.** Pick `TH-D74_V111_e.exe`. *Receive only* is there if you want Frank to decode but
   transmit stock D-STAR. *Include Sky Command* adds the menus for working an HF station from the TH-D74. It is
   experimental and needs a Kenwood Transporter at the station: leave it empty unless you have read the Sky Command supplement.
4. **3d Patch.** The button lists what it is waiting for. Press **Patch my updater** when the list is empty.
   Download the patched updater and the build record. Keep both.
5. **3e Install it.** On Windows, run the patched `.exe` and follow its own instructions, the same as Kenwood's.
   The page never flashes the radio.

![The four waivers.](journey/img/install_page_3_waivers.png)

![The Patch button waits for the backup, the four waivers and your firmware file.](journey/img/install_page_3_gate.png)

**Do not transmit after the update until step 6 is done.** The Full Reset in step 4 blanks your call sign.

**What can go wrong**

| You see | Do this |
|---|---|
| *Refused* with a version message | The file is not Kenwood's V1.11 updater. Download it again from Kenwood. |
| Patch stays grey | Read the *Waiting for* line: a backup, a waiver or the firmware file is missing. |
| The updater stops part way, or the radio will not start after it | Switch off. Hold **[PTT] + [1]** and switch on (programming mode). Run the patched updater again, or Kenwood's stock one to go back. Then steps 4 and 5. |

---

## Step 4: Full reset

Reset the radio once after the update. Your backup puts everything back in step 5.

1. Radio on the main screen. Press **[MENU] 9 9 9**. The *Reset* list opens with the cursor on *VFO Reset*.
2. Press **DOWN twice**: VFO Reset, Partial Reset, **Full Reset**. One press stops on Partial Reset. That is not
   the one.
3. Press **ENT**. The radio asks *Are you sure?*
4. Press **[A/B]** briefly (OK). ENT does nothing on this screen. The radio resets and restarts.

| | Black | White |
|---|---|---|
| **[MENU] 9 9 9**: cursor on VFO Reset | ![](journey/img/install_black_999_vfo.png) | ![](journey/img/install_white_999_vfo.png) |
| First **DOWN**: Partial Reset (not this one) | ![](journey/img/install_black_999_partial.png) | ![](journey/img/install_white_999_partial.png) |
| Second **DOWN**: Full Reset | ![](journey/img/install_black_999_full.png) | ![](journey/img/install_white_999_full.png) |
| **ENT**: *Are you sure?* Press **[A/B]** (OK) | ![](journey/img/install_black_999_sure.png) | ![](journey/img/install_white_999_sure.png) |
| After the restart | ![](journey/img/install_black_main_after_reset.png) | ![](journey/img/install_white_main_after_reset.png) |
| Menu 610 after the reset: all six entries blank | ![](journey/img/install_black_610_after_reset.png) | ![](journey/img/install_white_610_after_reset.png) |

**The screen goes black after the reset**, even on a White radio: a Full Reset sets Menu 906 back to Black. Step 5
brings White back.

**What a Full Reset clears:** your settings and memories, and all six Menu 610 call signs. **What it keeps:** Frank's
own settings (the Frank menus 650 to 691, the DMR id and the favourites). So the Frank menus can look right while the
radio has no call sign and will not transmit. Step 6 fixes that.

![Step 4 on the page.](journey/img/install_page_4_reset.png)

**What can go wrong**

| You see | Do this |
|---|---|
| The radio reset VFO or Partial and kept your memories | You stopped on the wrong line. Do it again with two DOWNs. |
| Nothing happens at *Are you sure?* | Press [A/B] briefly, not ENT and not a long press. |

---

## Step 5: Restore your backup

1. The card from step 2 in the radio. Press **[MENU] 8 1 0**. *Configuration Data* lists the files in
   `SETTINGS/DATA`.
2. Move to your backup with UP / DOWN and press **ENT**. *Loading the Data* takes up to a minute or two.
3. At *Loading the data is completed. It will restart now*, press **[A/B]** (OK). The radio restarts with your
   memories and settings. Menu 610 holds your call sign again, and a White radio is White again.

| | Black | White |
|---|---|---|
| **[MENU] 8 1 0**: your backup in the list, then **ENT** | ![](journey/img/install_black_810_list.png) | ![](journey/img/install_white_810_list.png) |
| Done: press **[A/B]** (OK) | ![](journey/img/install_black_810_done.png) | ![](journey/img/install_white_810_done.png) |
| After the restart | ![](journey/img/install_black_main_after_restore.png) | ![](journey/img/install_white_main_after_restore.png) |
| Menu 610: your call sign is back | ![](journey/img/install_black_610_after_restore.png) | ![](journey/img/install_white_610_after_restore.png) |

The *completed* screen is still black on a White radio. White comes back with the restart.

![Step 5 on the page.](journey/img/install_page_5_restore.png)

If you will use the settings file in step 6 (Firefox, Safari), you can skip this step: you load that file instead,
and it is your backup plus your new settings.

**What can go wrong**

| You see | Do this |
|---|---|
| The list is empty | The file is not in `KENWOOD/TH-D74/SETTINGS/DATA/` on the card in the radio. Copy it there. |
| Frank's settings look wrong after the restore | A backup made before Frank was installed has no Frank settings, so the load can blank them. Step 6 writes them. |

---

## Step 6: Your settings into the radio

This puts your call sign into Menu 610, your ids, timeslot and colour code into the Frank menus, turns Frank
receive and transmit on, and writes your favourites. Do it **after** step 5: a restore can overwrite Frank's
settings with the ones in the backup.

### Over USB (Chrome or Edge)

Before you start: the step 2 backup is on the card, the radio is on its **main screen**, and nothing else has the
radio's USB port open (close MCP-D74, CAT programs, the CAT bridge).

1. Connect the radio by USB and switch it on.
2. Press **Write over USB**. The first time, the browser asks which port: pick the TH-D74. The first read takes a
   few seconds while the page loads its tools.
3. The page **reads** the radio and shows *What will change in your radio*: each setting, now, and after. Nothing
   has been written yet.
4. Check the list. Tick *I have a Menu 800 backup from step 2 …* and press **Write these N change(s) to the radio**.
   Cancel writes nothing.
5. Do not press keys or transmit until the page says **Written**. It writes one byte at a time and reads each one
   back. Expect a minute or two.

![The plan, before anything is written. Every change is listed, old and new.](journey/img/install_page_6_usb_plan.png)

![Written. The page lists each block's state.](journey/img/install_page_6_usb_done.png)

The radio uses the new values at once, with no restart. The menus afterwards: open each with [MENU] and the three
digits. MENU closes a list. In a number field MENU does nothing: press ENT, which closes it and keeps the value.

| | Black | White |
|---|---|---|
| Menu 610 My Callsign | ![](journey/img/install_black_610_after_write.png) | ![](journey/img/install_white_610_after_write.png) |
| Menu 650 DMR ID | ![](journey/img/install_black_650_after_write.png) | ![](journey/img/install_white_650_after_write.png) |
| Menu 653 DMR Time Slot | ![](journey/img/install_black_653_after_write.png) | ![](journey/img/install_white_653_after_write.png) |
| Menu 654 Frank TX: On | ![](journey/img/install_black_654_after_write.png) | ![](journey/img/install_white_654_after_write.png) |
| Menu 660 P25 ID: blank means it uses the DMR id | ![](journey/img/install_black_660_after_write.png) | ![](journey/img/install_white_660_after_write.png) |
| Menu 670 NXDN ID | ![](journey/img/install_black_670_after_write.png) | ![](journey/img/install_white_670_after_write.png) |

Your favourites are at the top of the destination list. Put band A in DV (press MODE until band A shows `CQCQCQ`
and the `FRK` badge), then press **F + [*MHz]**. The *FRANK MODE* list opens with the six modes at the top. Press DOWN past `M17` and
your favourites follow, each marked `*`. A DMR favourite reads `*BM <talkgroup> <label>`. ENT on a row switches band A to
that mode and destination.

| | Black | White |
|---|---|---|
| Band A in DV | ![](journey/img/install_black_main_dv.png) | ![](journey/img/install_white_main_dv.png) |
| **F + [*MHz]**: the six modes | ![](journey/img/install_black_dest_open.png) | ![](journey/img/install_white_dest_open.png) |
| Six **DOWN**s from *Auto (D-STAR)*: the first favourite | ![](journey/img/install_black_dest_fav.png) | ![](journey/img/install_white_dest_fav.png) |

**What can go wrong**

| You see | Do this |
|---|---|
| *The port is busy* | Close MCP-D74 or anything else using the radio's port, and try again. |
| *no answer from the radio* | The radio is off, or you picked the wrong port. The port stays listed while the radio is off. |
| *Frank not installed* | The radio runs stock firmware. Go back to step 3. |
| *Nothing to write; nothing was written* | The radio already holds every value. Go to step 7, or step 9 if you have no channels to import. |
| **The write stopped** | Something changed a byte while the page was writing (a menu opened on the radio, another program), or the radio did not store it. The page stops at that byte, reads the radio again, and shows the state of each block. A half-written Frank block reads as *transmit off*, never as a mix of old and new. Press **Write over USB** again: it writes only what still differs. Or load your step 2 backup with Menu 810 to put everything back. |

![A stopped write. The page shows what state each block is in and how to finish.](journey/img/install_page_6_usb_refused.png)

The page can send only read commands and writes to the bytes in the plan you confirmed. It refuses a transmit, key
or menu command, or a write anywhere else, before anything reaches the cable.

### With a settings file (any browser)

See *Firefox or Safari* below. It works in Chrome and Edge too.

---

## Step 7: Channels (optional)

This brings the DMR channels you already have into the radio's memory. You give the page the CSV files your
DMR radio's programming software (CPS) exports. The page turns each DMR channel into a TH-D74 memory channel with
its Frank route, and writes them into a copy of your backup. You load that copy with Menu 810, as in step 5.

Nothing to import? Skip to step 8.

**What you need**

* The CSV files from your CPS, all of them at once:
  * Anytone (AT-D878UV, D868, D578): `Channel.CSV`, `TalkGroups.CSV`, `Zone.CSV`.
  * OpenGD77 or the DM-1801 CPS: `Channels.csv`, `Contacts.csv`, `Zones.csv`.
  * CHIRP: its `.csv` export. CHIRP has no DMR fields, so its rows come in as FM channels only.
  * Anything else: fill in **our template** (the link on the page) in a spreadsheet and save it as CSV.
* Your step 2 backup, picked in step 2. The page writes the channels into a copy of it.

The files are read in your browser tab. Nothing is uploaded.

![Step 7 before any file is picked.](journey/img/install_page_7_channels_empty.png)

**What each control does**

| Control | What it does |
|---|---|
| **CSV files** | Pick one or more files. Each file's type shows under the button, for example *Channel.CSV: Anytone channels*. |
| **tick all analogue (FM) channels** | FM rows are imported but unticked. This ticks all of them. You can also tick them one by one. |
| **First channel number** | Where the first channel goes. 500 if you leave it blank. Only 500 to 999 is accepted. |
| **replace channels already in 500-999** | On (the default): a row that lands on a used channel replaces it. Off: the page steps over used channels. |
| **Sort by group / name / frequency** | Puts the rows in that order. The channel numbers follow the order. |
| **Groups** table | One line per zone from your files, with its TH-D74 memory group (0-29). Give two zones the same number to merge them. |
| **Use** tick box | Leave a row out by unticking it. A row with a ✖ in Notes cannot be imported and cannot be ticked. |
| **↑ ↓** | Move a row up or down. The channel numbers follow. |
| **Make the .d74 with these channels** | Writes the ticked rows into a copy of your backup and reads them back. It waits until step 2 has a checked backup. |
| **Download the result as CSV** | The list as it stands, in our template's format. Fix it in a spreadsheet and pick it again. |

![Three Anytone files picked. Each file's type is listed; the table shows every row with its channel number, route
and notes.](journey/img/install_page_7_channels_files.png)

**The Frank block: channels 500-999.** Imported channels go only into memory channels 500 to 999, from the first
channel number on. Channels 0 to 499 are never touched: the page checks the finished file and refuses it if any of
them changed. A channel already in 500-999 that a row lands on is replaced, unless you untick *replace*. The other
channels in 500-999 stay as they are. 500 channels at most.

**What each row becomes.** A DMR channel becomes a DV memory channel. RPT1 holds the slot and colour code
(`DMR1C1` is timeslot 1, colour code 1). UR holds the talkgroup (`TG91`) or the private id (`P9990`). RPT2 is
`FRANK  G`, which tells Frank to use this channel's route. The Route column shows UR and RPT1, for example
`TG91 / DMR1C1`. The TH-D74 has one memory group per channel, so a channel in several zones goes to its first zone.
The Notes column says so.

**Group names.** The *Name on the radio* table gives each group your channels use a name (the zone name, or what
you type; 16 characters at most). The page writes these names into the `.d74` and into the result CSV. **The
radio's Menu 810 does not load them**: after the load the channels are there, but Menu 201 still shows the old
names (`GRP-0`, `GRP-1`, ...). Set the names by hand in **[MENU] 2 0 1** (Group Name), or use *Write over USB*
(below), which writes them.

![The channel list. The FM rows are unticked and have no channel number. Row 1 is in two zones and its note says
which one was used. The two rows with ✖ cannot be imported.](journey/img/install_page_7_channels_list.png)

Some codeplug settings have no place in a TH-D74 memory channel. The Notes column lists them for each row: RX group
lists, per-channel power, per-channel radio id, scan lists, encryption and others. The TH-D74 uses one DMR id, the
one from step 1, and one power setting per band.

**Load the file into the radio**

1. Press **Make the .d74 with these channels**. The page writes the channels, reads them back, and shows
   **Download** with the file name, for example `12242026_101500.d74`.
2. Copy the file to `KENWOOD/TH-D74/SETTINGS/DATA/` on the card.
3. In the radio: **[MENU] 8 1 0**, pick the new file, **ENT**, then **[A/B]** at *It will restart now*. Same screens
   as step 5.
4. When the radio has restarted, **switch it off and on once**. Then check a channel: put band A in memory mode
   and turn to channel 500.

The page starts from your step 6 settings file if you made one, else from your step 2 backup, and adds the
channels. Load it in place of the step 6 file. Keep your step 2 backup unchanged: Menu 810 with that file puts the
radio back the way it was.

![The download panel after Make.](journey/img/install_page_7_channels_done.png)

**Or: Write over USB** (Chrome or Edge on a desktop computer, the radio on USB as in step 6). This puts the channels
and the group names straight into the radio, with no card and no Menu 810. It writes only channels 500-999 and the
names of the groups your channels use. Proven on a real radio on 2026-12-24 (a channel written to 600 over USB,
every byte read back, the channel there after the power cycle).

1. Press **Read the radio and plan the write**. The browser asks for the port the first time: pick the TH-D74. The
   page reads channels 500-999 and the 30 group names, each part twice, and writes nothing. That takes about a
   minute (the first time also loads the page's Python, about 13 MB).
2. The page says how many channels and group names differ from the radio, how many bytes that is and about how
   long it takes (about 0.07 s a byte; a full block of 500 channels is roughly 20 minutes).

   ![The plan: 3 channels and 1 group name, 142 bytes.](journey/img/install_page_7_usb_plan.png)

3. Tick *I have saved a Menu 800 backup* and press **Write over USB**. A progress bar shows the bytes. **Stop**
   ends the write before the next byte; press **Write over USB** again later and it carries on where it stopped.
   A channel is marked in use only by its last byte, so a stopped write never leaves a half channel in your list.
4. At the end the page reads back every byte it wrote and compares it. Then **switch the radio off and on once**:
   the radio builds its channel list when it starts, so the new channels show only after the restart.
5. While the page is open, **Undo** puts back every byte the write changed (then power-cycle again).
   **Download the journal** saves the plan with the old value of every byte and each run's log; keep it with your
   backup.

![After the write: power-cycle, Undo, the journal.](journey/img/install_page_7_usb_done.png)

Only the record, flag and name of channels 500-999 and the name slots of the groups your channels use can be
written; channels 0-499, the Weather group and every other setting are refused twice (in the page's Python and
again in the page's own last gate before the USB port). Every byte is written only if the radio still holds the
value that was read; if anything else changed it, the write stops before sending anything.

**What can go wrong**

| You see | Do this |
|---|---|
| A file is not listed with a type | Its header row is not one the page knows. Export again from the CPS, or copy the rows into our template. |
| ✖ *TX is on another band (cross-band)* | A TH-D74 memory channel has no split frequency. Leave the row out. |
| ✖ *All Call cannot be a channel route* | Pick a talkgroup for that channel in your CPS, or leave it out. |
| The page refuses the start number | Use a number from 500 to 999. |
| More than 500 rows ticked | Untick rows until 500 or fewer are left. |
| More than 30 zones | Give some zones the same group number until 30 or fewer groups are left. |
| *Make* stays grey | Step 2 needs a checked backup first. |
| Channel 500 is blank or old after Menu 810 | Switch the radio off and on once. Then check that you picked the new file, not the backup. |
| Menu 201 still shows `GRP-0`, `GRP-1` ... after Menu 810 | Expected: Menu 810 does not load group names. Type them in Menu 201. |
| A channel transmits on the wrong talkgroup | Check its RPT2 is `FRANK  G` (two spaces). Without it the menus' route is used. |

---

## Step 8: Hotspot sheet

The page builds a sheet of the hotspot settings that go with your ids. Press **Print this sheet**, or keep the tab
open while you set the hotspot up.

![The hotspot sheet for the test values.](journey/img/install_page_8_sheet.png)

What each row is for:

| Row | What it means |
|---|---|
| **General: Node Callsign, CCS7/DMR ID** | Your call sign and DMR id. The hotspot sends these to the networks. They must be yours. |
| **DMR Color Code** | Must match Menu 652 on the radio, or the hotspot ignores the radio. |
| **DMR timeslot** | The radio's Menu 653. A simplex hotspot uses timeslot 2. |
| **Talkgroups in your favourites** | BrandMeister links a talkgroup when you key up on it. Nothing to set on the hotspot. |
| **YSF DG-IDs in your favourites** | Each DG-ID needs a room in the hotspot's DGIdGateway settings (`/etc/dgidgateway`). |
| **P25 NAC, P25 Startup Host** | The NAC must match Menu 661 (default 293). The startup host is your first P25 favourite. |
| **NXDN ID, NXDN RAN, NXDN Startup Host** | The NXDN id and RAN (Menu 671) must match the radio. The startup host is your first NXDN favourite. |
| **RX Offset / TX Offset** | Start both at 0. |

**About the offsets.** Every radio's reference oscillator (the TCXO) is a little off, and DMR, P25 and NXDN suffer
from it more than FM, D-STAR or YSF do. Start with `RXOffset=0` and `TXOffset=0`. Key up in DMR and watch the hotspot
dashboard's BER. If it is high, change `RXOffset` by about 150 and key up again, in both directions, until it drops.
Your radio needs its own number: do not copy anyone else's. The full method, with an example sweep, is in
`docs/FREQ_OFFSET.md` §3. Menu 655 TX Freq Trim has no effect on the air: leave it blank.

**What can go wrong**

| You see | Do this |
|---|---|
| The hotspot shows nothing when you key up | Check the colour code (DMR), NAC (P25) or RAN (NXDN) against the radio, then the offsets. |
| Your call sign shows, the reflector stays silent (YSF) | The DG-ID (Menu 680) does not lead to that reflector on the hotspot. See `docs/YSF_ROUTING.md`. |
| BER high on DMR, P25, NXDN; YSF fine | Sweep `RXOffset` (`docs/FREQ_OFFSET.md` §3). |
| DMR calls split in two or three, or "transmission lost" | The same: the frequency offset. |

---

## Step 9: Check

Press **Connect and read** in step 9. The page reads the radio and shows every value. With step 1 filled in, it adds
a table of each value from step 1 against the radio: **PASS** or **FAIL**.

![Step 9 after a good write: every row PASS.](journey/img/install_page_9_check_pass.png)

A **FAIL** row names the value that differs. Go back to step 6 and write again, or fix that one item in its menu.

Then try one key-up per mode against your hotspot.

---

## Going on a repeater

A hotspot can be moved to meet your radio. A repeater cannot. Before you try DMR, P25 or NXDN on a repeater:

1. **Measure your radio's error first** with the hotspot sweep (`docs/FREQ_OFFSET.md` §3). If it is more than about
   1 ppm (about 450 Hz on 70 cm), expect high BER or no decode on the repeater. The fix is the radio's TCXO service
   adjustment (`docs/FREQ_OFFSET.md` §8), not a setting.
2. **Program one memory channel per talkgroup**: frequency, Shift and Offset, RPT1 = slot and colour code (`DMR1C3`),
   UR = the talkgroup, RPT2 = `FRANK  G`. Step 7 builds these channels from your DMR codeplug's CSV files.
   `docs/DMR_CHANNELS_QUICKREF.md` maps the fields by hand.
3. **Listen first.** Frank does not check for a busy channel, and while you transmit on DMR it holds the carrier
   through the other timeslot.
4. Frank Mode has not been keyed through a real repeater yet. The known limits are in `docs/REPEATERS.md`.

---

## Firefox or Safari: the settings-file route

Firefox and Safari have no WebSerial, so the page cannot talk to the radio. Steps 1 to 5, 7 and 8 work the same. Step 6
changes:

1. In step 6, press **Make my settings file**. The page copies your step 2 backup, writes your details into the copy,
   reads it back to check every value, and offers it for download. The name follows the radio's own pattern,
   `mmddyyyy_hhmmss.d74`.
2. Copy the file to `KENWOOD/TH-D74/SETTINGS/DATA/` on the card.
3. In the radio: **[MENU] 8 1 0**, pick the new file, **ENT**, then **[A/B]** at *It will restart now*. Same screens
   as step 5.
4. Your step 2 backup is unchanged. Keep it.

![The settings file, with the values read back from it and the list of changed bytes.](journey/img/install_page_6_file.png)

Only the fields you entered change: the Menu 610 entry and its selection, the DMR id, timeslot, Frank receive and
transmit, the P25 and NXDN ids, the colour code, the favourites (only if you listed some), and their check bytes.

Step 9 needs USB. Without it, open Menus 610, 650, 653, 654, 660 and 670 on the radio and compare them with step 1.

---

## If it will not transmit

Check these four, in order:

1. **Menu 610 My Callsign is set.** A blank entry means no key-up, in every mode, with no error. A Full Reset blanks it.
2. **Menu 654 Frank TX is On.**
3. **The mode badge on the main screen is filled, not outlined.** Outlined means the mode is missing a number.
4. **The mode has its numbers.** DMR: 650 and 651. NXDN: 670 and 672. P25: 662. YSF and M17 need only 610.

## Going back to stock

1. Save a backup with **[MENU] 8 0 0** if you want your current settings.
2. Run Kenwood's unchanged `TH-D74_V111_e.exe` on Windows, the same way you ran the patched one. If the radio will not
   start, switch it on with **[PTT] + [1]** held first (programming mode).
3. Full Reset (step 4) and load your backup (step 5).

## Not yet seen on a real radio

These come from the emulator and have not been photographed on a radio yet:

* After *Are you sure?* + [A/B] the radio restarts by itself. The emulator needs a machine reset here; the screen does
  not change on its own.
* After Menu 810 *It will restart now* + [A/B] the radio restarts by itself. Same as above.
* A Full Reset returning Menu 906 to Black, and Menu 810 bringing White back.
* Menu 810 loading a settings file the page made (the file route).
* The save time (about 10 seconds) and the load time (up to two minutes).
