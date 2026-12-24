# Channels import: a DMR codeplug into the TH-D74's memory (wizard step 7)

Owner request, 2026-12-23: "If a person wanted to import their DMR channels, make an importer on our website and
then allow the user to write the DMRs to the Kenwood memory. Allow them to import multiple memories and order and
group them. All on the site, and add that as part of the setup process."

Status (2026-12-24): S1 design, S2 `web/py/fvchan.py` + host tests, S3 the step-7 page
(.d74 and CSV outputs, browser-tested), S4 the channel write guard (JS + Python mirror, tested), the owner's
2026-12-24 decisions (below) as defaults, and the emulator gate `tests/emu/b_chanimport.py` (Menu 800 backup ->
fvchan -> Menu 810 -> PTT decoded). Group names are written into the `.d74`, but **Menu 810 does not load them**
(measured, gate G, section 3a): the user sets them in Menu 201, or uses step 7's **Write over USB** (section 5d),
which writes channels and group names with `tools/fvstore.py` (section 5c) from the page.

**Owner decisions, 2026-12-24** (these replace the matching text further down):

* ~~Group names are kept in the result CSV only~~ superseded the same day: the owner asked for the group names to be
  **written to the radio**, full format (section 3a; fvchan writes them into the `.d74`; Menu 810 then does not
  load them, measured, so on the `.d74` route the user sets them in Menu 201 until the USB write).
* FM / analogue rows are imported but **unticked** by default; the user can tick each one ("tick all analogue").
* A channel in several zones goes to its **first** zone only (warning in the Notes column).
* Channels go to a fixed **Frank block, 500-999** (start 500). More than 500 ticked rows, or a start outside
  500-999, is refused with a one-line reason. Channels 0-499 are never written (fvchan.web checks the finished
  file and refuses if any channel outside the block moved). An existing channel in 500-999 that a row lands on is
  replaced (default; untick "replace" to step over occupied numbers); the other channels in 500-999 are kept. The
  page says this above the start number.

## 1. What the user does

New wizard step **7 "Channels"**, between step 6 "Your settings into the radio" and the hotspot sheet (which becomes
step 8; INSTALL_GUIDE and the nav renumber with it). The step is optional: "Skip" goes straight to step 8.

1. **Drop files.** One or more CSV files from the CPS the user already has. Several at once is the normal case
   (Anytone: `Channel.CSV` + `TalkGroups.CSV` + `Zone.CSV`). Files of different formats may be mixed; each file's
   format is detected from its header row and shown next to its name. Nothing is uploaded: the files are read with
   `FileReader` and parsed in the page's own Pyodide worker, the same as steps 2-6.
2. **The table.** One row per imported channel: checkbox (include), number (TH-D74 channel, computed), name (as it
   will be on the radio, 16 chars), RX MHz, TX shift/offset, mode (DMR / FM / NFM), route (`DMR2C1` / `TG91`), group,
   source (file + row), **warnings** column. Rows with an error are unticked and cannot be ticked. Order: drag the
   row, or the up/down buttons (keyboard and touch both work with the buttons; drag is a convenience). "Sort by
   group", "Sort by name", "Sort by frequency" buttons. A filter "digital only / analogue too" (analogue off by
   default, the request is about DMR).
3. **Groups.** A side table of the 30 TH-D74 memory groups (0-29). Zones from the files are mapped to groups in the
   order they first appear; the user can rename the group label, merge zones into one group (picker per zone), or
   send a zone to "no group" (group 0). More than 30 zones: the page refuses to go on until the user has merged
   down to 30, and says so in one line.
4. **Where.** Starting channel number (default: the first free run in the backup large enough for the whole
   import), and what to do with occupied channels: "skip occupied numbers" (default) or "overwrite". The table
   shows which existing channel each row would replace.
5. **Outputs.**
   * (a) **`.d74` for Menu 810**: a copy of the user's latest file (the step-6 file if step 6 made one, else the
     step-2 backup) with the channels written in, read back by the same decoder before it is offered, plus the same
     "load with Menu 810" instructions as step 5.
   * (b) **Write over USB** (Chrome/Edge): a confirm plan like step 6, listing every channel number and the exact
     `ME` line, one checkbox "I have a Menu 800 backup", then write one channel, read it back with `ME nnn`, compare,
     next. Stops at the first mismatch or refusal. **Off until S4 and the ME-write measurement (open question 1).**
   * (c) **CSV of the result** in our generic template format, so the user can fix it in a spreadsheet and drop it
     back in.

## 2. Input formats (header rows; detection is by exact column names, case and quotes ignored)

All four are read by `csv` with the BOM stripped and the delimiter sniffed (`,` or `;` or tab). Field meanings are
from the public CPS manuals and the files themselves; no CPS or CHIRP code was read or copied.

| Format | File | Columns used |
|---|---|---|
| Anytone (AT-D878UV / D868 / D578 CPS) | `Channel.CSV` | `No.`, `Channel Name`, `Receive Frequency`, `Transmit Frequency`, `Channel Type` (`A-Analog`, `D-Digital`, `A+D TX A`, `D+A TX D`), `Band Width` (`12.5K`/`25K`), `CTCSS/DCS Decode`, `CTCSS/DCS Encode`, `Contact`, `Contact Call Type`, `Contact TG/DMR ID`, `Color Code`, `Slot` |
| | `TalkGroups.CSV` | `No.`, `Radio ID`, `Name`, `Call Type` - resolves `Contact` when the channel row has no number |
| | `Zone.CSV` | `Zone Name`, `Zone Channel Member` (names separated by `\|`) |
| OpenGD77 / DM-1801 CPS | `Channels.csv` | `Channel Number`, `Channel Name`, `Channel Type` (`Analogue`/`Digital`), `Rx Frequency`, `Tx Frequency`, `Bandwidth (kHz)`, `Colour Code`, `Timeslot`, `Contact`, `RX Tone`, `TX Tone`, `Rx Only` |
| | `Contacts.csv` | `Contact Name`, `ID`, `ID Type` (`Group`/`Private`/`AllCall`) |
| | `Zones.csv` | `Zone Name`, `Channel1` .. `Channel80` |
| CHIRP | any `.csv` | `Location`, `Name`, `Frequency`, `Duplex` (`` `+` `-` `split` `off``), `Offset`, `Tone` (`` Tone TSQL DTCS Cross``), `rToneFreq`, `cToneFreq`, `DtcsCode`, `DtcsPolarity`, `Mode`, `Comment`. CHIRP has no DMR columns: its rows import as analogue (FM/NFM) only. DV rows are skipped with a warning (the TH-D74's own D-STAR list is the place for them). |
| Our generic template | `frank_channels.csv` | `Name`, `RX MHz`, `TX MHz`, `Mode` (`DMR`/`FM`/`NFM`), `Colour Code`, `Slot`, `Talkgroup`, `Call Type` (`Group`/`Private`), `Group` (0-29 or blank), `Group Name`, `Tone TX`, `Tone RX`. Published on the page as a download with three example rows. Output (c) is this format. |

Tones in every format are normalised to `None`, a CTCSS frequency (`88.5`), or a DCS code with polarity (`D023N`,
`D023I`). Frequencies accept MHz with any number of decimals, or Hz when the value is above 1e6 with no point.

## 3. Mapping to a TH-D74 memory channel

Codec facts (franken-suite `core/d74.py`, chapter 44; `docs/journey/raw/chrec_channel_record.txt`): record =
store `0x4000 + (n//6)*0x100 + (n%6)*40`, flag = `0x2000 + 4n` (byte 0 band index, 0xFF empty; byte 2 group 0-29),
name = `0x10000 + 16n`; `.d74` offset = store + 0x100. 1000 channels (0-999).

| Source | TH-D74 | Rule |
|---|---|---|
| RX freq | record +0 | Hz. Must be in band A's ranges for a DMR row (136-174, 216-260, 410-470 MHz). Analogue rows may be anywhere the codec takes. |
| TX - RX | record +4 offset, +10 bits 1-0 shift | 0 = simplex; positive = `+`, negative = `-`, magnitude in Hz. **Refused**: TX in a different band from RX (cross-band; the record has no split frequency, +10 bit 2 is undecoded), or a magnitude over 100 MHz. RX-only rows (OpenGD77 `Rx Only`, Anytone TX freq blank) import as simplex with a warning "TX is not inhibited on the TH-D74". |
| step | record +8 high nibble | The first of 12.5, 6.25, 5, 25, 10 kHz that divides the frequency; none: 5 kHz and a warning. |
| DMR row | mode DV (+9 = 0x18, the radio's own DV byte) | **DV, not DR**: `ME` cannot write DR and the measured channel route works on DV (memch M3). franken-suite's `_mode_nibble` writes DR when RPT2 is set; fvchan deliberately does not. |
| colour code + slot | RPT1 = `DMR<slot>C<cc>` | cc 0-15, slot 1/2 (Anytone `Slot`, OpenGD77 `Timeslot`). Slot missing: `DMRC<cc>` (the menu slot) and a warning. Matches `tools/franklist.py` MODES. |
| contact / TG | UR | Group 1-999999: `TG<n>`; group 7-8 digits: the bare number; private up to 7 digits: `P<n>`. All Call (16777215), private 8 digits, and contact names that resolve to nothing are errors. |
| (always) | RPT2 = `FRANK  G` (two spaces) | The Frank mark; the channel's route wins over the menus at key-up (ROUTES.md). |
| analogue row | mode FM (25K) or NFM (12.5K; +9 = 0x68) | Tone: TX tone only -> Tone (+10 bit 7, +11 index); RX = TX tone -> CTCSS (+10 bit 6, +12 index); DCS both ways same code -> DCS (+10 bit 5, +13 index). Anything else (different TX/RX tones, mixed tone/DCS, inverted DCS): Tone on the TX side and a warning. A tone not in the radio's 50-tone table is an error. |
| name | 0x10000 + 16n | Printable ASCII, cut to 16 with a warning; empty: the RX frequency. |
| zone | flag byte 2 | Zone -> group by first appearance; the user's group table wins. A channel in several zones: first zone, warning (TH-D74 has one group per channel). |
| (new channel) | flag bytes 0, 1, 3 | band index from the frequency (BAND_EDGES), lockout 0, byte 3 = 0xFF (radio-stored value). |

### 3a. Memory group names (measured 2026-12-24, emulator; owner asked to write them)

* **Where the user sets them:** Menu **201 "Group Name"** (Menu 200 is the Memory Channel List). The list shows
  `0:GRP-0` .. `29:GRP-29` (shot `docs/journey/img/gn_menu201_stock.png`); ENT opens the stock text editor, counter
  **`n/16`** (`docs/journey/img/gn_editor_16.png`).
* **Store:** `0x14800 + 16*g`, g = 0-29, **16 bytes**, ASCII, **NUL-padded** (`GRP-0` then eleven 0x00). Slot 30
  (`0x149E0`) holds `Weather` (the WX group's name, not a memory group: never write it); 0x149F0 is 0xFF.
  `.d74` offset = store + 0x100 = **`0x14900 + 16*g`**. No checksum (the .d74 has none, ch.28).
* **How measured:** baseline store read (RAM copy 0xC0C00000), Menu 201 -> group 2 -> Clear -> typed on keys 2 2 2
  ... -> ENT; re-read: only slot 2 moved, `GRP-2` -> `abc 2` (the name editor's keys give lower case first,
  and the key that gave `-` in the call-sign rows gave a space here). Probe scripts: build/gn_probe1/ (not committed).
* **Writer (fvchan, 2026-12-24):** `apply_d74(d74, placed, group_names)` / `web(req.names)` write a name **only for
  the groups the placed channels use** (zone name, or the user's edit in the step-7 "Name on the radio" table);
  `group_name_fit` maps each character outside `GROUP_NAME_CHARS` (accents stripped, dashes/quotes to ASCII, else
  `_`) and cuts to 16, one warning per change in the group's Notes cell. A used group with no name is **not
  written** (the radio's own name stays). Slot 30 (Weather) and groups no placed row uses are never written; the
  finished-file check masks the planned channels and the named group slots and refuses the file if any other byte
  of the whole .d74 moved. The result CSV's Group Name column carries the name as written.
* **Gate G, run `build/ci_gn_run1.log` (2026-12-24):** (a) **confirmed** by a Menu 800 file diff: a name poked
  into store slot 23 is in the saved .d74 at `0x14900 + 16*23`, and all 32 slots of the file equal the store.
  **But Menu 810 does NOT load the group names:** after Menu 810 + power cycle the channels (C4, 500-504) are in
  the store, yet every name slot still holds its pre-load value (slots 0/2 named by fvchan and the measurement
  slots 24-29 all read `GRP-g`; slot 23 kept the probe that was already in RAM). Menu 201 shows `0:GRP-0 ..`
  (shot `ci_gn_g00.png`). So the .d74 route cannot set group names; (b) all-NUL display and (c) charset could not be
  read on that route. Next: find which ranges Menu 810 restores (diff a loaded .d74 against the store after the
  load), check whether Menu 810 has a sub-option that includes names, else measure (b)/(c) by poking the store and
  write names over USB / leave it to Menu 201. Until then `GROUP_NAME_CHARS` is printable ASCII (unmeasured).
* **Not yet measured (before 2026-12-24 gate G):** the full editor charset (upper case / symbols per key), whether an all-NUL slot shows as
  blank or as the default `GRP-g`, a Menu 800 file diff (the store offset + 0x100 rule is from chapter 28/44),
  the flash address. Group membership (flag byte 2) was measured earlier (chapter 44: a .d74 edited there loaded
  with the right group in the emulator) and is unchanged.

**Not carried, listed in the warnings column and in a summary line:** RX group lists, TX admit / busy lock, encryption
(AES / ARC4 / basic), per-channel power (power is per band on the TH-D74, not in the record), per-channel radio ID
(the TH-D74 uses the one DMR ID from step 1), scan lists, talkaround, APRS settings, TOT/VOX, DTMF / 2-tone / 5-tone,
A+D mixed modes (imported as their TX mode), "TS override" on contacts.

## 4. Write paths

* **`.d74` (Menu 810)** - proven path: a .d74 edited at exactly these offsets loaded in the emulator with the right
  frequency, mode, tone and group (chapter 44). fvchan writes record (built on `BLANK_RECORD`), flag and name per
  channel and touches nothing else; the test diffs the whole file against the input and checks only those bytes
  moved. The step-7 file replaces the user's step-6 file (it is a superset), and the page says so.
* **USB (`ME`)** - one `ME nnn,...` per planned channel, then `ME nnn` read-back and a field-by-field compare.
  Never DR (refused by the radio, and by the guard). Not built until open question 1 is answered.

## 5. Safety (S4)

The page stays read-only by default (readonly.js). A channel write session gets a guard built from the confirmed plan:

* `writeguard.js` gains `channelGuard(plan)`: a line passes if it is an allowed read (readonly.js), `ME nnn` (read)
  for a planned number, or `ME nnn,<fields>` where nnn is in the plan **and** the line is byte-identical to the
  planned line for that number. Mode field 7 (DR) refused outright. FK P, every other set command, transmit, and
  `ME` with no fields (erases a channel) stay refused.
* `tools/fvwrite.py` mirrors it (`CHANNEL_WRITE`, `channel_guard`); `tests/test_fvwrite.py` checks the two agree,
  as it does for REGIONS today.
* The channel session and the FK P session are separate sessions with separate confirms; one never widens the other.

## 6. Tests

* `web/tests/test_fvchan.py` (host, pytest): every format parsed from sample files written for the test (made-up
  values: N0PFXX, ids 3199999, 3199998); mapping rules one by one (route strings, offset sign, cross-band refused,
  all-call refused, tones to indices, names cut); groups (zones -> groups, more than 30 refused, multi-zone
  warning); `.d74` apply: only record/flag/name bytes of the planned channels move, the codec reads back what was
  planned; result CSV round-trips.
* S3: `web/tests/test_wizard_browser.py` cases for the step (drop, reorder, group, download).
* S4: guard tests in `tests/test_fvwrite.py` plus the JS guard in the browser test.
* Later (emulator, not in this stage): load the step-7 `.d74` with Menu 810 and check three channels on screen; write
  two channels over `ME` and read back.

## 5a. The `ME` command, measured (2026-12-24, emulator, firmware V1.11)

Method: emulator on `build/emu/flash.bcat.bin`, CAT socket; one `ME nnn,...` per field with only that field changed
from a stock blank, then `ME nnn` read back and the 40-byte store record (0xC0C00000 + 0x4000 + (n/6)*0x100 +
(n%6)*40) and flag entry (0x2000 + 4n) diffed (`build/meprobe/sweep.py`, not committed). Every row read back equal.

* **A bare `ME nnn` reads and does NOT erase** (measured 2026-12-24, `build/emu/clone2/probe.py`): channel 003 written with `ME 003,0146520000,...`, then `ME 003` sent three times; every read returned the same line, and a dump of the whole 0x50000 store before and after the reads differed in 0 bytes (record 3 at 0x4000+3*40 kept 146.520 MHz). The record note that it erased a channel is not reproduced on V1.11, so a read-only `ME` backup is safe on that count.
* `ME nnn` (3 digits exactly) reads: `N` = empty channel, else `ME nnn,` + 22 fields. `ME 0`, `ME 0000`, `ME` = `?`.
* Write: the same 22 fields; 21 (lockout left out) also accepted; 20 = `?`. A good write echoes the line.

| # | field | record | values seen |
|---|---|---|---|
| 0 | RX frequency, 10 digits Hz | +0 u32 | |
| 1 | offset, 10 digits Hz | +4 u32 | |
| 2 | step index | +8 bits 7-4 | 0-B (5 k ... 100 k) |
| 3 | ? (stock 0) | +8 bits 3-0 | 0-3 accepted |
| 4 | mode | +9 bits 7-4 | 0 FM, 1 DV (+9 = 0x19), 6 NFM (0x69); **7 (DR) answered `N`, nothing stored** |
| 5 | ? (stock 0) | +9 bit 2 | |
| 6 | ? (stock 1) | +9 bits 1-0 | 0-3 |
| 7 | Tone on | +10 bit 7 | |
| 8 | CTCSS on | +10 bit 6 | |
| 9 | DCS on | +10 bit 5 | |
| 10 | cross tone on | +10 bit 4 | |
| 11 | reverse | +10 bit 3 | |
| 12 | ? | +10 bit 2 | |
| 13 | shift | +10 bits 1-0 | 0 simplex, 1 +, 2 - |
| 14 | tone index (2 digits) | +11 | CTCSS table index |
| 15 | CTCSS index (2 digits) | +12 | |
| 16 | DCS index (3 digits) | +13 | 050 -> 0x32 |
| 17 | cross type | +14 bits 5-4 | 0-3 |
| 18 | UR call (<= 8) | +15..+22 | an empty field reads back `CQCQCQ` |
| 19 | digital squelch type | +14 bits 1-0 | 0-2 |
| 20 | digital squelch code (2 digits, decimal) | +39 | 99 -> 0x63 |
| 21 | lockout | flag entry byte 1 | |

Fields 3, 5, 6 and 12 are stored but their meaning was not checked on the screen (fine step / narrow / split are
the candidates). +14 bits 3-2 (0x0C on a stock blank) are not reached by ME.

**What ME cannot set:** RPT1 (+23) and RPT2 (+31), the channel name (0x10000 + 16n), the group, the TX frequency of
a split channel, DR mode. No name command was found (`MN`, `MNA`, `MG`, `GN` answer `?`; `DC 1` = MY call; a full
command sweep for a name/route command was not done). So over stock CAT a Frank channel (RPT1 = route, RPT2 =
`FRANK  G`) **cannot be completed**: ME writes frequency, shift, DV mode and UR (the destination) only. The ways to
the rest: the `.d74` + Menu 810 route (built), or Frank's own `FK P` settings-store write into the record bytes
+23/+31 and the name slot (not built; the store is what is saved, whether a recall reads it without a power cycle is
unmeasured). There is also no measured CAT erase, so `restore` cannot return a channel that was empty to empty.

## 5b. Clone mode (programming-software read/write), measured so far (2026-12-24, V1.11 disassembly)

Status: **entry command and the receive framer read out of our own disassembly of Kenwood's V1.11 ARM program
(seg0, base 0xC0000000, `tools/thumbdis.py`); the replies, address encoding and exit are NOT yet measured** (the
emulator run was refused: the host already had two TH-D74 QEMUs from other worktrees). Nothing here is from any
third-party program.

* **Enter.** Stock CAT row `0M` (table 0xC002A82C, row {handler 0xC002B5DD, "0M"}). The handler accepts only an
  11-byte line whose byte 2 is a space and bytes 3-9 equal `PROGRAM` (literal 0xC002B628): `0M PROGRAM` + CR. Any
  other `0M` line is ignored with **no reply** (this is why ch.12 saw `0M` "no reply"). If the radio's state
  (0xC00279F0 -> 0xC00614F0) is not already 4 it calls 0xC001FC00 (stops both bands: 0xC001FDDC(0), (1)), stores
  4 in the CAT mode byte 0xC235E2F1 (0xC002BF18), and posts system message 0x01000302 with value 4 (0xC0064642 ->
  0xC00434EA), which for 4 also calls 0xC0045102(0). The mode byte is cleared to 0 by 0xC002BEE4. Whether `0M
  PROGRAM` itself gets a reply line is not known yet (the handler's status byte is 0 = no text reply).
* **Framer** (0xC00C273A, two channels r4 = 0/1, buffers 0xC23536D0 + 0x105*ch, state 0xC235DCF8): in the idle
  state a single byte 0x06 (ACK), 0x15 (NAK), `E` or `F` is posted on its own (0xC008F2CC(0x110, buf, 1, ch));
  `R`, `W` or `Z` opens a frame. Frames complete at: `R` = 5 bytes; `W` = 5 bytes + N data bytes, N = byte 4,
  **0 means 256**; `Z` = 6 bytes. Buffer max 0x105 = 5 + 256, so **blocks are up to 256 bytes** and the header is
  `R`/`W` + 3 bytes + a length byte. The order of the 3 address bytes, what the radio answers to `R` (expected: a
  `W` frame carrying the data) and to `W` (expected: ACK 0x06), what `E`/`F`/`Z` do, and the exit (expected `E`,
  then a restart) are **the open measurements**.
* **Image.** The owner's MCP-D74 file is 500,736 B = 0x100 header + 0x7A300 body (= 0x7A3 blocks of 256). Header:
  `MCP-D74` 0xFF `V1.03` (program version) at 0, `TH-D74` at 0x10, 0x00 at 0x20, destination+type `K4` at 0x80,
  0xFF elsewhere. The SD `.d74` (Menu 800) is 0x100 + 0x50000; the clone body is longer (0x7A300), so the clone
  range runs past the 0x50000 settings store; which address range the extra 0x2A300 maps to is open.
* **Correction to the brief's channel formula:** a channel record is at store 0x4000 + (n/6)*0x100 + (n%6)*40
  (six 40-byte records per 256-byte block, measured in 5a), not 0x4000 + 40*n.

* **Emulator run 1 (2026-12-24, `build/emu/clone2/probe.py`, stock `flash.k.cat.bin`, CAT socket, not committed):**
  `0M PROGRAM`+CR got **no reply**, and the screen stayed on the normal two-band display (no PROGRAM screen, 4 s
  and 24 s later). Afterwards the port was silent: eight `R` frames (address bytes 00 00 00, 00 00 40, 00 40 00,
  40 00 00, 00 07 A2, 00 07 A3, 00 00 05 with length 00, and 00 00 00 with length 10), each followed by 0x06, got
  0 bytes back, and so did `E` and a following `ID`. So the command does switch the USB port out of text CAT (that
  `ID` stayed unanswered), but in the emulator nothing answers the frames. Still open: whether the frame consumer
  (message 0x00B00102 from the framer to id 0x110, task-11 router 0xC008F388 picks the framer when the per-port
  mode byte 0xC235E2C6[port] = 4) needs another step first, whether the real radio changes the line rate, and
  whether only a power cycle leaves the mode (in the emulator the port stayed silent for 24 s after `E`).
  **Do not build `fvclone` upload, and do not send `0M PROGRAM` to the real radio, until a read is answered in
  the emulator.**

## 5c. The store write over USB: tools/fvstore.py (the measured basis of step 7's "Write over USB", 5d)

Clone mode (5b) is abandoned. A development tool, `tools/fvstore.py` (not in this repository yet; it will reach
the page as *Write over USB*), reads the settings store with Frank's `FK G`
and writes it one byte at a time with `FK P` (a compare-and-swap through Kenwood's journaled store write,
`arm/patch/fv_cat.c`). That reaches every field ME cannot: RPT1, RPT2, the name, the group flags and the group
names. The plan is whitelisted (record, flag and name of the allowed channels, group-name slots 0-29, never slot
30), written name -> record -> flags with flag byte 0 last, resumable from a journal, and revertible. Its host
tests and emulator gate pass (run 5: store == plan, DMR key-up after a power cycle decoded, revert exact, 0 stray
bytes).

* **Measured:** a channel written into the store is recalled only **after a power cycle** (the in-use list is built
  at boot; 0 of 4 recalled without one).
* **On a real radio, 2026-12-24:** a full load of memory channels plus a Frank block over `FK P`: **17,528 writes,
  0 lost, read-back match**; the channels showed after a power cycle. This is the measured basis for the page's
  *Write over USB* for channels (and for group names, which Menu 810 does not load), section 5d.

## 5d. Step 7's Write over USB (2026-12-24)

* `web/py/fvusbch.py` in the page's worker: `plan` (read-only gate) dumps `channel_dump_ranges(500, 999, groups)`
  twice per window, builds the new store with the same `fvchan.web` request the page sends (unread bytes 0xFF, a
  synthetic .d74 header), and returns `fvstore.make_plan` for channels 500-999 + the group slots that differ (0-29;
  30 is refused by `group_name_offset`). `write` runs `fvstore.apply` (StorePort guard, pre-read, resume, CAS,
  resend, journal, read-back) with `progress` and `stop` hooks (new in `run_writes`); `revert=True` is Undo.
* The page's last gate, `web/writeguard.js` `storeGuard(writes, revert)`: reads, plus exactly the planned
  `FK P<off><old><new>` lines (Undo: `<new><old>`); any offset outside the whitelist throws before the port opens.
  `tests/test_fvusbch.py` checks the JS whitelist equals `fvstore.allowed_offsets(500-999, 0-29)` byte for byte.
* Journal file: `{plan, runs: [{run, at, lines: "off old new status time"}]}`; `tools/fvstore.py revert PORT
  plan.json` undoes it from a shell.
* Tests: `tests/test_fvusbch.py` (host + node), `web/tests/test_usbch_browser.py` (mock SerialPort: write, lost
  replies, Stop/carry on, Undo, refusals, another writer), `tests/emu/b_usbch.py` (emulator: plan, write, power
  cycle, recall, DMR key-up, Undo).

## 7. Open questions for the owner

1. **(Answered 2026-12-24, section 5a.)** The `ME` write field order was not recorded. The repo has the read reply and "the writer wants one more
   single-char field than FO", but not which position is which. It needs one emulator session against the
   firmware's ME parser (dispatcher 0xC002ABBE) before the USB path can be built. Until then only the `.d74` route.
2. **(Answered 2026-12-24, section 3a.)** Group names: store 0x14800 + 16g, written into the `.d74`; Menu 810 does
   not load them; the USB write (`FK P`, section 5c) does.
3. **Analogue channels**: import them at all (default off), and should FM rows also go to band A only?
4. **One channel per zone membership** (Anytone channels often sit in several zones): first zone only (the
   current rule), or duplicate the channel into each zone's group?
5. **Default start number**: decided 2026-12-24, the fixed block 500-999 (questions 2-4 decided too, see the top).
