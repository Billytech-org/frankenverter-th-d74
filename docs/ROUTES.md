# Routes: telling Frank Mode where to transmit (proposal, 2026-12-08)

Status: **decided and implemented 2026-12-08** (Phase E5; owner's answers in the table below; the route-string table is accepted). The facts it rests on were measured in the
emulator and are in TH-D74 chapter 28. Owner decisions already given are marked *decided*.

## What the stock radio offers (measured)

* **DV channel** (memory mode 1): of the channel's three call fields only **UR** (8 characters) reaches the DSP's
  transmit header. RPT1 and RPT2 always go out as `DIRECT`.
* **DR channel / Repeater List entry** (memory mode 7): **UR, RPT1 and RPT2** all reach the DSP (24 characters),
  and the header flag byte is 0x40. UR comes from the Callsign List ("Callsign Select").
* Characters: `0-9 A-Z /` and space.
* **Lists on the card.** Repeater List (export 802 / import 812) and Callsign List (803 / 813) are UTF-16LE TSV.
  The Repeater List has Region / Country / Group columns, which the radio's DR menu uses to navigate.
* **Channel change.** Every VFO step, MODE, MR and memory step sends the DSP type 4 (band A) / type 5 (band B)
  command 0x01. The module can see a channel change without any ARM change.
* **Logs.** QSO Log (Menu 180) writes Caller, Called, RPT1, RPT2 and Message from the received header to
  `QSO_LOG/*.tsv`, with Frequency and Mode from the ARM. RX History (Menu 600) keeps the same fields.
* **Recording.** Menu 301 Recording On/Off, 302 Recording Band; files in `REC/`.

## Proposed route string (one format for RX and TX)

RPT1, 8 characters, left-aligned, the 8th character left blank (it is the module letter in D-STAR):

| Mode | RPT1 | Meaning |
|---|---|---|
| DMR | `DMR2C1` | timeslot 2, colour code 1 (`DMR1C12` = TS1, CC12) |
| P25 | `P25293` | NAC 0x293 (3 hex digits) |
| NXDN | `NXD1` | RAN 1 |
| YSF | `YSF0` | DG-ID 0 (`YSF10` = DG-ID 10) |
| M17 | `M17C0` | CAN 0 |

* **UR** = destination: `TG3100` (group call); `P3112345` (private call, `P` + up to 7 digits, because `PC` + 7
  digits does not fit in 8); `ALL` for YSF/M17 broadcast; an M17 callsign up to 8 characters; `CQCQCQ` = reply to
  what was heard.
* **RPT2** = `FRANK  G` on every Frank entry. It marks the entry as Frank, so ordinary D-STAR DR entries are never
  read as routes.
* **RX side:** the header Frank Mode builds for a heard call uses the same format: RPT1 = the route string of what
  was heard, UR = its talkgroup / destination, MY = caller, suffix = mode, RPT2 = `FRANK  G`. The QSO log and RX
  History then hold a route that can be copied straight into a channel. A DMR call heard through a repeater carries
  its slot (`DMR2C1`); a mobile or hotspot call has none (`DMRC1`), and a channel built from it uses the default
  slot.

### Standard Frank channel list (b)

Two TSV files that go in `SETTINGS/RPT_LIST` and `SETTINGS/CALLSIGN_LIST` and load with Menu 812 / 813, made by
`tools/franklist.py` from a plain CSV (format in its docstring):

* **Repeater List:** World Region = `Frank`, Country = mode (`DMR`, `P25`, `NXDN`, `YSF`, `M17`), Group = network
  or site (`Brandmeister`, `Hotspot`, ...), Callsign = route string, Gateway = `FRANK  G`, Name / Sub Name = what
  the owner wants to read, Frequency / Shift / Offset as usual. On the radio: DR → Frank → DMR → Hotspot → entry.
* **Value formats** follow Kenwood's own list (`KWD_yyyymmdd_E.tsv` from kenwood.com, 2617 rows): Mode `Digital`,
  frequency in MHz without trailing zeros (`438.8`), Shift `Off` / `+` / `-`, tones `Off`, Position `Invalid` with
  zero coordinates, `On` / `Off` per model, UTF-16LE with BOM, tabs, CRLF. Wn / Cn / Gn must stay small: with
  Gn 901 and Cn 201 the radio said "This file is invalid"; with 1-5 it loaded. Kenwood's list uses Wn 1-6,
  Cn 1-93, Gn 1-255, so treat them as one byte each.
* **An import replaces the whole list.** `--base KWD_....tsv` (or a Menu 802 export) appends the Frank rows to it:
  Frank takes the next Wn and Cn and the free Gn numbers (Kenwood leaves 29 of 1-255 unused). Loading asks for the
  model column to use (TH-D74A / TH-D74E / TH-D74); franklist sets all three to On.
* **Callsign List:** one row per talkgroup / destination: Name `BM USA`, Callsign `TG3100`, Memo. Loads with Menu 813 on the emulated radio.

A DV memory channel can still carry only UR (`TG3100`): mode and channel parameters then come from what was
heard (auto-match), or from the lock.

## Owner decisions (2026-12-08)

| Item | Decision |
|---|---|
| Route-string convention (table above) | accepted |
| D1 later call on an auto-locked channel | (c): mode and channel parameters stay locked, talkgroup / destination follows the last call |
| D2 receive on a fixed-route channel | decode every mode, transmit only on the route |
| D3 PTT with nothing heard and no route | stock D-STAR |
| D4 DMR timeslot | the route's slot (programming-file convention); otherwise a default chosen in a **Frank settings menu on the radio**; for repeaters the slot is programmed to match the repeater's slot |
| D5 IDs longer than 8 characters | truncate in MY, full ID in Message |

D4's default comes from the Frank settings block in the radio's settings store (docs/RADIO.md): set from a `.d74`
file with `tools/frankcfg.py --slot 1|2` and Menu 810; with no block it is TS2. An on-radio menu for the block needs
an ARM change (route d-light below).

The slot a DMR call was heard on comes from the repeater's CACH (base-station sync only). The plan uses the route's
slot, else the slot heard, else the default. On air the slot needs one more step: keying up in the repeater's slot
timing (below).

## Lock

*Decided:* once a mode is locked it stays until the channel changes. A memory channel that carries a route is
always locked to it. Leaving DV/Frank and coming back clears the lock and starts the mode scan again.

Implementation: the module clears the lock on band command 0x01 (channel change, MODE out and back in). The ARM
also sends that command about 50 ms after every return to receive (together with band B's): the module ignores a
0x01 within 0.2 s of the return to receive. A DR entry with `RPT2 = FRANK  G` is a fixed route and is never
replaced by what is heard. The lock takes the channel parameters (colour code, NAC, RAN, DG-ID, CAN) of the first
call while it lasts; later calls in the same mode only move the destination.

* **D1, what a later call on the same channel does to an auto lock.** (a) First call wins until the channel
  changes. (b) Last call wins. (c) The *mode and channel parameters* stay locked, but the talkgroup / destination
  follows the last call in that mode. Recommendation: (c).
* **D2, receive on a fixed-route channel.** (a) Decode only the route's mode. (b) Decode every mode, transmit
  only on the route. Recommendation: (b); it costs nothing extra (the receivers already run in parallel).
* **D3, PTT on DV/Frank with nothing heard and no route.** (a) Stock D-STAR. (b) Refuse (no TX). (c) A default
  route set once. Recommendation: (a).

## DMR timeslot (D4)

A DMR channel carries two alternating 30 ms timeslots. On a repeater they are two independent conversations, and
networks route talkgroups per slot. Transmitting on the wrong slot means not being heard. The colour code has to
match the repeater's too.

**Slot timing (done, host-tested).** TS 102 361-1 4.2: "The centre of the inbound and outbound bursts shall be time
aligned" and "the channel 1 and 2 bursts in the inbound channel are offset 30 ms in time from the channel 1 and 2
bursts in the outbound channel"; 4.4.1: the MS "shall synchronize to an outbound channel and base its inbound timing
entirely on the outbound timing". The receiver keeps the start time and slot of the last downlink burst (against a
clock that runs through the RX-to-TX switch: the McASP block count in the hook). At key-up the module puts carrier
ahead of the LC header so that the first burst starts 30 ms after a downlink burst of its own slot (60 ms after one
of the other slot), modulo the 60 ms frame, less the engine's own filter delays (86 samples at 48 kHz). Only with a
downlink heard in the last 10 s; a channel change forgets it. `cfg.dmr_tx_adj` is for the radio's receive + transmit
delay, which only a bench measurement against a real repeater can give. `tests/e5_test.c` case 7 measures the result
with a receiver: 1440 samples (30 ms) for the same slot, 2878 for the other. Live in QEMU (TH-D74 chapter 29), a TS2
downlink locked DMR and the key-up went out on TS2 with 866 samples of carrier ahead of the first burst. The call
screen, built at the call's first ID, still showed `DMRC1`: the slot needs three CACH readings and comes a few
bursts later, so RX History can lack it (a channel built from it then uses the default slot).

**What the radio cannot do: key the carrier per slot.** The DSP only drives the modulation (McASP AXR1 slot 1); the
transmitter's carrier is keyed by the ARM for the whole PTT. A DMR mobile sends 27.5 ms bursts and is off the air in
the other slot; the TH-D74 holds an unmodulated carrier there. Through a repeater this blocks the other timeslot's
uplink for as long as PTT is held (the repeater hears our carrier under the other slot's users). Simplex, single-slot
hotspots and an otherwise idle repeater are fine. Keying per slot would need the ARM to switch the transmitter every
30 ms with a ramp of about a millisecond, which its PTT path was not built for; not planned.

Choices: (a) the route's slot always; (b) the slot of the last call heard; (c) a default when there is neither.
Recommendation: route first, then last heard, then a default, with the default **TS2** (the usual hotspot
convention). Note that commercial DMR direct mode commonly uses TS1, so the default is the owner's call.

## Logs and recording

*Decided:* use the radio's own recording switch (Menu 301) to record all audio, and put QSO logs on the card.

* QSO log: Menu 180 On. The logged Caller / Called / RPT1 / RPT2 / Message come from the header Frank Mode builds,
  so the route format above is what the log shows.
* **D5, IDs longer than 8 characters.** DMR IDs (7 digits) and P25 unit IDs (up to 8) fit MY; YSF callsigns (up to
  10) and M17 callsigns (up to 9) do not. Options: (a) truncate MY and put the full one in Message; (b) put the
  full one only in Message. Recommendation: (a).
* Card checks: the stock firmware already has "microSD not recognized", "Insufficient memory in the microSD card"
  and "Over maximum files in the QSO folder". Checked in the emulator (TH-D74 chapter 29): with a full card the
  radio shows "Insufficient memory in the microSD card" during the transmission and keeps no WAV; with no card it
  shows nothing. A no-card warning is left for the on-radio Frank settings menu (an ARM change).

## Route d: an ARM firmware change (assessment)

* **Full native mode** ("FRK" next to FM/DV/DR): the label table has a spare 10th entry, but the memory mode field
  (3 bits) is full, so a fourth bit has to be found and proven; MODE-key cycling, the DSP band setup, and every
  `mode == DV` check in the ARM (call screen, TX header, DSQ, RX History, QSO log) would need patching. Large, weeks;
  each patched site is a risk on the radio.
* **Light:** keep DV/DR and change only what is shown (for example the DR group name), or add one menu toggle.
  Medium.
* **Delivery:** the updater cipher can be inverted, and the data segments' header check is now known (16-bit word
  sum). The FIRMWARE segment's check and the check bytes at 0x200062 are not, so any ARM patch is blocked on that.
  The DSP program is a data segment (DATA 00E0), so delivering the module alone needs no ARM change, *if* the ARM's
  loader copies enough of that segment for the module (to check). The boot program is never rewritten, so the
  stock updater can always restore a radio.
* **Recommendation:** do b now: route strings, lock, logs. That needs no ARM change and works with the stock
  menus, MCP-D74, CHIRP and the card lists. Revisit d-light after the module runs on a real radio.

## What the radio itself writes now (part B, 2026-12-10)

The route proposal above is what the *host* side uses. On the radio, the mode list on `F` + `[*MHz]` writes the
same thing into the channel's own D-STAR route fields, so no new storage was needed:

* `UR` = the mode's menu destination since memch (2026-12-23): `TG3100` / bare `3112345` (7-digit group) /
  `P3112345` (private) from 651 / 662 / 672, the 691 call sign for M17, `CQCQCQ` for YSF or a blank talkgroup
  (it was always `CQCQCQ` before, so Memory In lost the talkgroup and 651 decided at key-up);
* **the rule:** a memory channel is a codeplug entry: its stored UR / RPT1 win at key-up and a Frank menu edit
  never rewrites it. On the VFO, saving a route menu (651-653, 661, 662, 671, 672, 680, 690, 691) re-runs the
  pick (fv_pick_follow, arm/patch/fv_picker.c) so the VFO's fields follow the menu;
* **fixed vs heard at key-up (fvp_choose, src/fv_pick.h; measured 2026-12-23):** UR plays no part. A memory
  channel's route (ARM runtime byte without FVP_RT_VFO) always wins over a call heard (b_memch M6, pick_test M6
  rows). On the VFO a heard call wins only while the route is NOT `FVP_RT_PICKED`; a pick (list ENT / MODE key)
  sets that bit and a channel change clears it (452ba68, 2026-12-17, after NXDN went to 65000 on the air). So
  b_table T5 (pick, then hear YSF, PTT) has expected the pre-12-17 rule since that commit (b-mode has the same
  code: A/B 71/5 on both, 2026-12-23); the memch UR change did not cause it. **Owner decided 2026-12-23 (A): keep
  452ba68.** b_table T5 now expects the fresh pick to win, and T5b shows a heard call winning after a channel step.
* `RPT1` = the mode and its parameters (`DMR2C1` and so on: the same short form the header hooks read);
* `RPT2` = `FRANK  G`, the mark that says "this channel is Frank's".

A plain **DV** channel carrying that mark now behaves like a DR one at key-up: the header hooks read the route,
not the screen, so the mode goes out as the mark says. `AUTO` clears the mark and the channel is an ordinary DV
channel again.

Because the mark lives in the channel's own route fields, it keeps the channel's own lifetime. On the VFO the
pick is written into the VFO record, so it survives a frequency step, a trip through MR and back, and a power
cycle (`b_table.py` rows T6, T7 and T13). A memory channel keeps it once **Memory In** has stored it (T9, T12).
What a channel change *does* drop is the heard-mode lock - the "answer what you just heard" state, which is not
part of the route (T3).

The list itself is a VFO list: it is put on the screen through the stock STEP function, which the firmware does
not offer on a memory channel or on CALL, so a memory channel's mode is chosen on the VFO and stored over it
with Memory In (`docs/OWNER_TEST_B.md` item 14).
