# Logging: contacts to the microSD card, and what is in them

> Written 2026-12-15, answering the owner directly: *"I assume all the modes and cw write logs to the sdcard if
> present and fail quietly if no sdcard is present or its full?"*
>
> The answer that day was **no**, with a long explanation about there being no card write path. The owner asked
> twice more. On 2026-12-16 — *"We do not need to write adif we need to write logs to the sdcard ... Contact
> log etc to sdcrd"* — the answer became **yes**, and the explanation turned out to have been looking in the
> wrong place. §0 is the short version; the old reasoning is kept from §2 down, because the part of it that is
> still true is the part that says why not to do it the other way.

## 0. What happens now

**Every contact Frank records is written to the radio's own QSO log on the microSD card.** The file is the one
the radio has always written with **Menu 180 QSO Log** On:

    KENWOOD/TH-D74/QSO_LOG/MMDDYYYY_HHMMSS.tsv

a 194-byte column header and one 222-byte fixed-width tab-separated record per contact. A Frank call lands in
it beside a stock D-STAR one, with the real mode in the Mode column:

| TX/RX | Date | Frequency | Mode | Caller | Called | Message |
|---|---|---|---|---|---|---|
| TX | 2026/12/16 17:57 | 446.550.000 | DMR | 3112345 | TG91 | | ← the radio's own line for a key-up, corrected |
| RX | 2026/12/16 18:04 | 446.550.000 | DMR | 3112345 | TG91 | N0TEST | ← ours, for a call it heard |
| RX | 2026/12/16 09:12 | 14.060.000 | CW | | | CQ DE N0TEST | ← ours, for a decoded CW line |

**Why this and not a file of our own.** Everything that makes writing to a card hard — FAT, the controller, the
file name, a card that is absent, full or pulled mid-write — is already solved inside that path, and it is
Kenwood's code doing it, on the owner's card, with the radio's own error messages. What the radio does **not**
do is log a call heard in Frank Mode: to the rest of the firmware that is a D-STAR call with no header, and
TH-D74 journey chapter 29 §6 found it logs no received call at all. So Frank writes its own lines into the
radio's own file rather than building a second one beside it.

**The two switches, and they are not the same switch.**

| | what it decides | where |
|---|---|---|
| **Menu 656 QSO Log** (Frank's) | whether a contact is recorded at all — it gates the ring, and therefore the card too | Frank's menu, group 6 |
| **Menu 180 QSO Log** (the radio's) | whether the radio is keeping a file on the card. Frank obeys it rather than overriding it | the radio's own menu |

With 180 Off nothing here creates a file the owner did not ask for, and `FK Q` still reads the ring over the
cable. With no card in the slot, or a card the radio has not mounted, nothing is written and the record stays
in the ring. **`FK Q` says which of those it is** — the reply carries a ready flag and three counters, so "why
is nothing in my log" is one question with one answer over the cable (`docs/TELEMETRY.md`).

**Frank writes no TX line of its own, and that is right.** The stock logger already writes one for every
Frank key-up, because Frank rides the D-STAR transmitter, and a second line would double-log every
transmission. What that line said was wrong in four places, and since 2026-12-16 all four are corrected in
place, on the way to the card:

| column | the firmware wrote | corrected to | why |
|---|---|---|---|
| **Mode** | `DV` | `DMR` / `P25` / `NXD` / `YSF` / `M17` | it is the D-STAR transmitter, but it is not a D-STAR contact |
| **Caller** | `MY`, the D-STAR call sign | our numeric id, for DMR, P25 and NXDN | left alone for YSF and M17, whose identity really IS the call sign |
| **Called** | `UR`, usually `CQCQCQ` | the talkgroup or id we called; the M17 destination | left alone for YSF: `CQCQCQ` is what an all-call is |
| **RPT1 / RPT2** | the D-STAR route | cleared | none of Frank's modes has a repeater field, and RPT2 held `FRANK  G` — a marker, not a repeater |

Everything else on that line is Kenwood's and was already right: the date, the frequency, the **RF Power** and
the **S Meter**. The correction is a hook on the one `BL` in the whole image that reaches the QSO writer, so
it can touch nothing but a QSO line — `arm/patch/fv_sd.c` `fv_sd_stock`, with the truth for it recorded at the
key-up itself by `arm/patch/fv_gate.c` `fv_txid_set`. **One key-up corrects one line:** the stash is spent
where it is used, and every PTT clears it first, so a stock transmission can never inherit a Frank mode.

**The S Meter on our own lines.** A record Frank writes itself carries the radio's own S-meter reading, read
through the radio's own `0xC0062D90` — the function the CAT `SM` command uses, so Frank's column and the
radio's mean the same thing. Levels 0 to 5 print `0 1 3 5 7 9`, which is Kenwood's own formula
(`level * 2 + 0x2F`) and is what proves the scale only goes to 5: a level of 6 would print punctuation into
Kenwood's own log. A presented call is logged while it is still running, so its meter is read live; a CW line
is logged three seconds after it stopped changing, so band B's meter is tracked as a **peak over a sliding
three-to-six-second window** instead, which is the sending rather than the silence after it.

**RF Power stays empty on our lines, deliberately.** It describes a transmission, and every line Frank writes
itself is a reception; a number there would be the operator's own power setting dressed up as a fact about
the contact. The TX lines — the radio's own, corrected — carry it, which is where it means something.

### 0.1 How a line gets there

The firmware's own QSO writer is `0xC00455D0`, and all it does is:

    strlen(line) != 0, else refuse
    *(u8 *)0xC235E005 == 2, else refuse                   the card is mounted and ready
    if *(u8 *)0xC235E219 == 1: write the 194-byte header at 0xC0045628 with flag 1, then clear the byte
    write the 222-byte record with flag 0

and a "write" is one message to **task 18**, built by `0xC003BADA`:

| offset | | |
|---|---|---|
| u16 +0x00 | the task the reply goes to | 16, and we say 16 too |
| u16 +0x02 | the destination | 18, the file task |
| u32 +0x04 | the command | `0x01200601`, append to the QSO log |
| u16 +0x0A | payload length | 12 |
| +0x0C, +0x10, +0x14 | the bytes, how many, and the flag | 1 starts the file, 0 appends |

Task 18's handler (`0xC0080108`) takes `0x01200601` to `0xC00804B8` and replies `0x01200603` to the task named
at +0x00. Naming 16 puts the reply where every stock QSO line's reply already goes, in a task that has a
handler for it; naming ourselves would post a message task 15 has never heard of.

**The one word that stops us simply calling `0xC00455D0`.** `0xC003BADA` allocates its message with
`0xC001C612`, whose timeout is **−1**: with an empty message pool that call blocks forever. Frank's log tick
runs inside task 15's ADC scan, and TH-D74 journey chapter 29 established that SD housekeeping (task 13)
stalls when task 15 stops answering — so blocking there is the one failure this code must not be able to
cause. Kenwood ships no-wait twins of both calls, **`0xC001C648`** (allocate, timeout 0) and **`0xC001C4F2`**
(send, timeout 0), and uses them itself from task 26 for exactly this reason. `arm/patch/fv_sd.c` uses those,
and a line it cannot post is a line it drops and counts.

**The buffers rotate.** The message carries a *pointer*: task 18 reads those 222 bytes after we have returned.
The stock logger passes one global buffer and accepts the race; we keep four and rotate, so a second contact
inside the write latency cannot rewrite the first one's bytes underneath the file task.

### 0.2 Only in CW, for CW

A CW record is written only while **band B is in CW**. The detector is a tone detector on the speaker, so with
the squelch open in any other mode it decodes noise, and noise decodes as a string of `E`s. On screen that is
a line the operator can ignore; in a log it is a contact record every tenth of a second. The first emulator run
of the card writer put **183 of them** on the card around one real call. `arm/patch/fv_log.c` now checks band
B's mode nibble (the high nibble of the working record's byte 9, the same byte `0xC0011F18` reads; CW is 5),
and `tests/emu/b_sdlog.py` checks both halves: a CW line in CW gets exactly one record, and a YSF call in DV
gets none at all.

This is the same fact as §5 of `docs/CW.md` from the other side — the converter the detector hangs off only
runs at full rate when band B demodulates in the DSP.

### 0.3 What proves it

| | |
|---|---|
| `tests/data/qso_stock_line.tsv` | 416 bytes the emulated radio wrote on 2026-12-16 with Menu 180 On: the header and one stock DV record. The ground truth for the layout |
| `tests/sdline_test.c` | the line, against that file: all 24 columns, 23 tabs, the CRLF, and what each Frank mode puts where |
| `tests/sdpost_test.c` | the message, compiled from `arm/patch/fv_sd.c` itself: the refusals, the header-once rule, the message's own bytes, the rotating buffers |
| `tests/emu/b_sdlog.py` | the whole chain: boot, Menu 180 On, hear a call, stop, open the card's FAT partition and read the file back. Session `tx` does the same for a real Frank DMR key-up and reads the corrected TX line off the card |

### 0.4 The contract from §3, line by line

| the rule | how it is met |
|---|---|
| fail quiet, always | three refusals, each counted: no card, Menu 180 Off, no message block. Nothing on screen, nothing returned to the caller but a −1 |
| never block the DSP | nothing here is on the DSP at all; the ARM side posts one message and returns |
| drop, never back-pressure | the no-wait allocator and the no-wait send. A dropped line is `fv_sd_nocard` or `fv_sd_nomsg`, readable over the cable |
| one line per event | one per presented call, one per finished CW line — never per frame |
| bounded | the radio's own rule: one file per power-on, and its own "Over maximum files in the QSO folder" |

## 1. The other half: telemetry over USB

Everything Frank knows about itself is published in two buffers in DSP memory and read over the radio's own CAT
port with the `FK` commands (`docs/TELEMETRY.md`):

| | what | how it is read |
|---|---|---|
| `fv_stat` | 96 words: counters, state, mode, identity, the settings block, the gate, the DSP block counters | `FK S<nn>`, 16 words a reply |
| `fv_dbg` | 4,000 int16 — 0.5 s of voice, or of the speaker in a CW tap build | `FK D<nn>`, 16 samples a reply |

`tools/fkcat.py` reads both, `tools/postflash.py` turns the whole of it into a pass/fail report, and
`tools/nightrun.py` walks it unattended. That is the entire record Frank keeps, and it lives only as long as
the power does: **`fv_stat` is RAM, zeroed at every boot.**

## 1a. What exists now: a contact record per call, in every mode

`arm/patch/fv_log.c` keeps a ring of **128 contact records** in the ARM patch, written at the moment each
contact happens. `tools/fvlog.py` reads them and writes **ADIF**, which is the format every logging program
imports.

| | |
|---|---|
| **the edge** | `fv_stat.pres_calls`, the DSP's own count of calls presented to the ARM. Every Frank mode presents as D-STAR, so one counter is the event for DMR, P25, NXDN, YSF, M17 and D-STAR at once. |
| **the content** | `last_mode`, `src`, `dst`, `group`, `src_call`, and the frame and loss counts — all already published in `fv_stat`, which is why this needed no new DSP code at all |
| **CW** | a record of its own (mode 7) holding the decoded line, written when the line stops growing. Logging on every character would make one contact per letter. |
| **the clock** | the OMAP-L138 RTC at `0x01C23000`, BCD. Read twice around the seconds register, so a rollover mid-read cannot stitch two seconds together. |
| **reading it** | `FK Q` gives held / ever / dropped; `FK Q<nn>` gives one record, oldest first (`docs/TELEMETRY.md`) |

**Turning it on and off: Menu 656 `QSO Log`.** `Off` / `On`, default `On`, on the same page as 654 and 655
because it is a whole-radio setting like them. It is **v1 flag bit 2** in the settings block, beside 654's bit
1, so it rides the store the radio already saves, the DSP already reads and `fv_stat.set_flags` already
publishes — the switch and the code that obeys it are the same bit, not two copies of one.

`On` is the default and costs nothing to make so: `frankcfg` writes the flags byte as `0xFF`, so every block
ever written reads bit 2 as set, and a radio with no Frank block at all logs too. Logging is a no-op without a
card, so defaulting it off would quietly lose contacts nobody knew were not being kept.

`Off` stops records being **written**. It does not erase what is already in the ring, and `FK Q` still reads
that out — which is the honest meaning of the switch. The edge detectors keep running while it is off, so
turning it back on does not suddenly log a contact that happened while it was off.

**Two fields the radio does not fill, and does not pretend to.**

*The frequency.* The 40-byte channel record holds the receive frequency at `+0` as a u32 of hertz
(`TH-D74 docs/journey/raw/chrec_channel_record.txt`, MEASURED), and chapter 28 names RAM copies of a recalled
channel's record — but **no address has been verified to hold the live VFO frequency.** Reading a guessed one
would put a plausible wrong band in the owner's log, which is worse than an empty field, so `freq_hz` is 0 and
`fvlog.py --freq` fills it. Verifying that address in the emulator is the next piece of work.

*The clock when it is not set.* The firmware parks an unpowered RTC at 2020-01-01 and treats the time as
unset. A record taken then carries `FV_QSO_NOTIME` and the ADIF gets **no `QSO_DATE` at all** rather than a
2020 date. A log that admits it has no date can be fixed by hand; one that quietly says 2020 cannot be spotted.

This is **route 3 of §4**, which was always the one to build first: it needs no new reverse engineering, costs
the DSP nothing, and answers "what did the radio work" for anyone with a cable. What it does not do is survive
a power cycle, which is what the card is for.

## 1b. Task 18's message protocol, decoded 2026-12-15

The trail that "stops at task 18" goes further than the earlier note said. The **protocol** is now decoded;
what is still unknown is only which command names a file.

**The saver** (`0xC00B6254`) walks a table of **85 regions of 16 bytes** at `0xC0139A2C`, taking the source
address from `+4` and a 16-bit length from `+8` (`+0xD == 1` selects the real address; otherwise it passes 0),
and hands each to `0xC003BC9C`. The index lives at `0xC234A300+0x34` and the walk ends at 85.

**Every call into the file task has the same shape.** `0xC003BC9C` is the clearest example:

```
msg = alloc(0x18)                   via 0xC001C612(size, &msg)
u16 msg[0x00] = 0x10                the sender, task 16
u16 msg[0x02] = 0x12                the destination, TASK 18
u32 msg[0x04] = 0x01200A01          the command
u16 msg[0x0A] = 0x0C                payload length
    msg[0x0C] = src address, length, flag byte
send(0x12, msg)                     via 0xC001C4E4(task, msg)
```

**Three commands make up a settings export**, and together they are a general "write memory to the card":

| Command | Wrapper | Payload | What it is |
|---|---|---|---|
| `0x01200901` | `0xC003BCF0` | one u16 | **begin** — the argument selects a *kind* of file, not a name |
| `0x01200A01` | `0xC003BC9C` | addr, len, flag | **write a block** — appends it to the file being written |
| `0x01200B01` | `0xC003BD38` | none | **end** |

There are about **twenty-two** such wrappers between `0xC003BB00` and `0xC003C040`, one per command, and the
replies (`…02` / `…03` forms of the same numbers) are handled around `0xC0080xxx` and `0xC012xxxx`.
`0xC003BBF4` sends `0x01200701` with a **sixteen-byte payload of four arguments including two pointers**,
which is the best candidate for a call that names a file; it has not been decoded.

**What this changes.** A logger no longer needs a FAT implementation or a block driver: it needs to post three
messages that the stock firmware already posts, in the order it already posts them, and the filesystem task
does the writing and the serialising. The remaining question is narrow — *can we choose the file, or only the
kinds the radio already exports?* - and `0x01200701` is where to look next.

**What has NOT been established, and must be before anything writes:** what task 18 does when the card is
absent, full or write-protected; whether these calls block the caller; and whether posting them from Frank's
context is safe at all, given that chapter 29 found SD housekeeping (task 13) depends on task 15 being
responsive. The protocol being known is not permission to use it.

## 2. Why the card is not available

From `docs/CALLERID.md` §3, which searched the whole journey archive on 2026-12-14 for a usable primitive:

* The **controller** is fully modelled — MMC/SD1 at `0x01E1B000`, interrupt 72, SPRUH77C ch. 27
  (`journey/13-the-microsd-card.md`). That is hardware, and it is not the problem.
* The **import/export dispatch** is located: the region table at `0xC0139A2C`, the loader `0xC00B60EE`, the
  saver `0xC00B6254`. Each region is handed to **task 18** as message `0x01200801` and **the trail stops
  there.** Task 18's file code has never been disassembled.
* **No address is known for mount, open-by-path, read, or a raw block read** — and therefore none for a write.
* Card access is **not an independent subsystem a patch can join**. Chapter 29 found that SD housekeeping
  (task 13) depends on task 15 being responsive: a stalled task 15 drains memory pool 13 and blocks task 13 in
  the kernel allocator. Writing from a hook means arbitrating with a driver whose locking is not mapped, on the
  owner's own card.

`src/fv_cid.h` is written against an **injected** block reader — the caller supplies
`int (*read_block)(void *ctx, uint32_t lba, void *dst)` — precisely so the lookup could be finished and tested
without any of this. Whichever route eventually lands has only to supply that one function.

So the honest statement of the gap is: **Frank cannot read a byte off the card, let alone append to a file on
it.** Everything the radio itself writes to the card — settings exports, voice memos, GPS logs — is the stock
firmware doing it through code we have not mapped.

## 3. The contract, for when it is built

Written down now because it is the part of the owner's question that is a *specification*, and it should not
have to be reconstructed later. A logger must:

1. **Fail quiet, always.** No card, card write-protected, card full, card yanked mid-write, filesystem not
   FAT32, task 15 unresponsive — every one of these is a no-op, not a stall and not a message on the screen.
   Nothing about logging may ever make the radio worse at being a radio.
2. **Never block the DSP.** The hook runs every 24 samples (0.5 ms). It may append to a ring in RAM and
   nothing else; the writer is ARM-side, in a low-priority context, and may skip as often as it likes.
3. **Drop, never back-pressure.** A full ring overwrites its oldest entry and bumps a dropped counter in
   `fv_stat`, so the loss is visible in telemetry rather than inferred.
4. **One line per event, not per frame.** A call start, a call end with its frame and loss counts, a mode
   change, a decoded CW line. At 20 ms a frame, per-frame logging is 50 writes a second and is the thing that
   would make rule 2 impossible.
5. **Bounded.** One file per day, capped, oldest deleted — a radio left on for a week must not fill a card.

## 4. The routes, worst first

Unchanged from `docs/CALLERID.md` §3, which priced them for *reading*; writing is strictly harder because
nothing may ever corrupt the owner's card.

1. **Drive the controller and implement FAT32 ourselves.** The hardware is documented and modelled. It means
   arbitrating with the stock driver for a shared controller whose locking is not mapped. **For writing this is
   not a candidate** — a half-written FAT on the owner's card is a worse outcome than no logging.
2. **Find task 18's file path.** The honest route, and the only one that gives a write the stock firmware
   already serialises correctly. One RE pass on the import handler.
3. **Do not use the card at all.** Keep the ring in RAM — there is a megabyte spare in the ARM patch region
   (`docs/BUDGET.md`) — and publish it over CAT the way `fv_dbg` already is. **This needs no new RE**, costs
   nothing on the DSP side, and gives the same answer to "what did the radio do during that call" for anyone
   with a cable. It does not survive a power cycle, which is exactly what rules 1–5 above are for and what the
   card would add.

Route 3 is what to build first, and route 2 is the prerequisite for anything that outlives the battery.

SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
