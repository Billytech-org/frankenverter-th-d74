# Caller ID: the identity database, the lookup, and the country glyph

Written 2026-12-14. The owner's most-wanted feature: when Frank Mode hears a call, show **who it is** — the
call sign and name behind the numeric ID — and **where they are** — the country — instead of seven digits.

This file covers **layer 1** (the on-card database and the lookup) and **layer 2** (the country). Layer 3,
putting it on the screen, has its own file: `docs/CALLERID_DISPLAY.md`, which is a safety case rather than a
design, and which concludes that the display hook should **not** be attempted from what has been read so far.
Read that before writing any drawing code.

The three layers are deliberately separable. Layer 1 is useful on its own (the host tools and the emulator can
resolve IDs today). Layer 2 is useful on its own and needs **no database at all** — the country is arithmetic
on the ID. Layer 3 needs both plus something this repo does not have yet.

---

## 0. Which processor this lands on

`docs/BUDGET.md`: the **ARM** patch region `0xC016E000`–`0xC027FF00` is 1,122,048 bytes with 22,652 used —
**1,099,396 free, 2.0 %**. The DSP's `FVDDR` is 98.1 % full and `.fvstat` is at its 96-word ceiling.

**Nothing in this feature goes on the DSP.** Not the table, not the glyphs, not the lookup. The DSP already
publishes the caller's numeric ID; everything downstream of that number is ARM-side or host-side work.

---

## 1. What the source data is

DMR IDs are issued by **RadioID.net**, which publishes the whole user database. Facts, from published prose
(fetched 2026-12-14 from the web — see §5 for the citations):

* A DMR ID is a **24-bit number**, 1–16,777,215, normally written in decimal.
* The allocation scheme is **DMR-MARC's**: a subscriber ID is seven digits `XXXYZZZ`, where `XXX` is the
  country's ITU **Mobile Country Code** (MCC, ITU-T E.212), `Y` a state/province digit and `ZZZ` the
  sequentially assigned subscriber number. A repeater ID is six digits `XXXYWW`.
* **307,840** operator IDs were registered as of August 2026.

So the database is a few hundred thousand records and growing, and the country is a pure function of the ID.
Those two facts drive the whole design: the identity needs a searchable file, the country does not.

**The database itself is never committed.** It is other people's names and call signs, and it is 10 MB of CSV.
`tools/fvcid.py` converts it; `tests/data/cid_fixture.csv` is a 24-row synthetic fixture with made-up call
signs (`N0CALL`, `N0AAA`, …) and that is the only identity data in this repo.

---

## 2. The on-card format, and why it is this one

### 2.1 The shape of the problem

A lookup happens when a call starts. It must finish in well under the time a human notices, from a FAT32
microSD card read through a controller the stock firmware also uses, with a few kilobytes of RAM to spare.
The cost that matters is therefore **the number of 512-byte block reads per lookup**, not bytes of file.

### 2.2 The format: `FRANKEN.CID`

A fixed-size, **sorted, binary-searchable** record array, preceded by a block index of the first ID in each
block. All little-endian, which is what both processors are.

```
offset              contents
0                   struct fv_cid_hdr, 48 bytes used, block padded to 512
512                 the block index: uint32 first-ID per data block, block padded
data_off            the records: count x 32 bytes, sorted ascending by id, no duplicates
```

**Header (48 bytes used of a 512-byte block):**

| off | size | field | |
|---|---|---|---|
| 0 | 8 | `magic` | `"FVCIDB\0\0"` |
| 8 | 2 | `version` | 1 |
| 10 | 2 | `rec_size` | 32 — present so a reader can refuse a format it does not know |
| 12 | 4 | `count` | records |
| 16 | 4 | `index_off` | 512 |
| 20 | 4 | `index_count` | `ceil(count / 16)` |
| 24 | 4 | `data_off` | first record, block-aligned |
| 28 | 4 | `data_bytes` | `count * 32` |
| 32 | 4 | `source_epoch` | when the source CSV was published — "how old is my database" |
| 36 | 4 | `crc_data` | CRC-32 of the record array |
| 40 | 4 | `crc_index` | CRC-32 of the index array |
| 44 | 4 | `crc_hdr` | CRC-32 of bytes 0..43 — so a torn header is caught before anything is believed |

**Record, 32 bytes:**

| off | size | field |
|---|---|---|
| 0 | 4 | `id` — the DMR ID |
| 4 | 10 | `call` — call sign, upper-case ASCII, NUL-padded |
| 14 | 16 | `name` — display name, NUL-padded |
| 30 | 1 | `cc` — country index into our own table (0 = unknown) |
| 31 | 1 | `flags` — bit 0 repeater, bit 1 name truncated, bit 2 call truncated |

**32 bytes is not a round number chosen for looks.** It is chosen so that `512 / 32 = 16` exactly: **no record
ever straddles a block boundary**, so resolving an ID that the index has localised costs exactly one read, and
the in-block search never needs a second block to finish. Any size that does not divide 512 costs a second read
on some fraction of lookups and makes the reader carry a two-block window. 16 is also small enough that the
in-block search is four comparisons.

The field widths come from the data: the longest issued amateur call sign with a portable suffix fits 10; 16 is
enough for a first name and a surname initial, which is what reads on a 240-px screen. `cc` is one byte because
there are 237 allocated MCCs. The converter truncates longer fields and **says so in `flags`**, rather than
silently shortening a name.

### 2.3 The size arithmetic, for 250,000 records

```
records      250,000 x 32            =  8,000,000 B   = 7.629 MiB
data blocks  ceil(250,000 / 16)      =     15,625 blocks
index        15,625 x 4              =     62,500 B   = 61.04 KiB
             padded to whole blocks  =     62,976 B   (123 blocks)
header                               =        512 B   (1 block)
                                       -----------
total        512 + 62,976 + 8,000,000 =  8,063,488 B   = 7.690 MiB  (15,748 blocks)
```

At the measured August 2026 population of **307,840** records the same arithmetic gives 19,240 data blocks,
76,960 B of index padded to 77,312, and **9,928,704 B = 9.47 MiB**. Any microSD card the radio accepts holds
it a thousand times over; the file size was never the constraint.

### 2.4 Reads per lookup

With the index **resident in RAM** (62,500 B for 250k records):

1. binary search the resident index for the last entry `<= id` — no reads;
2. read that one data block — **1 read**;
3. binary search its 16 records — 4 comparisons, no reads.

**Worst case: one 512-byte read per lookup.** That is the design target and it is met exactly.

The resident index is a *choice about RAM*, not about the file. The reader takes a **stride**: with stride `S`
it keeps every `S`th index entry, costing `62,500 / S` bytes and bounding the answer to `S` blocks, which a
binary search over those blocks resolves in `ceil(log2 S) + 1` reads. The file is identical either way.

| stride | resident index, 250k | reads per lookup |
|---|---|---|
| 1 | 62,500 B | **1** |
| 4 | 15,625 B | 3 |
| 16 | 3,907 B | 5 |
| 64 | 977 B | 7 |
| none (search the index on the card) | 0 | ≤ 15 |

### 2.5 Why not the obvious alternatives

| Alternative | Reads / lookup, 250k | Why it loses |
|---|---|---|
| **The published CSV, scanned linearly** | 7,800 average, 15,600 worst | ~4 MB read per average lookup. At any plausible card throughput this is seconds, during which the call is over. This is the thing the brief says is not viable, and the arithmetic says why. |
| **CSV, binary search on byte offsets** | ~18 | Variable-length records mean every probe lands mid-record and must resync to the next newline, so a probe can read two blocks; and every candidate must be text-parsed. More reads *and* more code than the fixed array, for no gain. |
| **Sorted fixed array, no index** | 14 | `ceil(log2(15,625))` block probes. Correct and simple — this is the fallback when there is no RAM at all — but 14 dependent reads when 62 KB of a 1,099 KB budget buys 1. |
| **Hash table on the card** | 1 best, 2+ on collision | O(1) in theory, but a bucket that overflows its block needs a chain, so the worst case is unbounded and data-dependent; it cannot answer "the nearest ID" (useful when a database is stale); and it needs the same resident directory to find the bucket. No better than the index, strictly worse behaved. |
| **Direct array indexed by the ID** | 1 | 16,777,215 x 32 = 537 MB. The ID space is 95 % empty (W9CR: the DMR-MARC scheme throws away ~90 % of it), so this trades 66x the card space for nothing. |
| **Radix trie by decimal digit** | 3–4 dependent | Fewer *bytes* read than a 14-probe search, but more reads than the indexed array, and a tree on a block device is the most complex thing on this list to write, verify and repair. |
| **Several files, one per country** | 1 after a directory walk | Needs a directory walk per lookup from a filesystem layer we do not have (§3), and the 237 files are a worse packaging problem than one. |

The index is the whole trick, and it is cheap because of an asymmetry the brief points at: the card is big and
slow, the ARM has a megabyte of RAM going spare. Spend 6 % of the RAM to turn 14 reads into 1.

### 2.6 What the header protects against

`crc_hdr` is checked before any other field is believed, so a torn or truncated header cannot send the reader
to a wild offset. Every offset and count is then range-checked against the real file length. `crc_data` and
`crc_index` are **not** verified at open — that would read the whole 8 MB — they exist so a host tool, or a
deliberate "verify card" menu action, can confirm the file end to end. A reader that only checks the header can
still be fed a file whose *body* is corrupt; the consequence is a wrong name, never a wild read, because every
read is bounded by the header's counts and the file's length. That residual hole is deliberate and is the same
shape as the one `arm/patch/fv_cat.c` documents for `gate_calls`.

---

## 3. The part that does not exist yet: reading the card

**The stock firmware's filesystem layer has not been reverse-engineered.** Searched 2026-12-14 across
`TH-D74/docs/journey/` and the emulator sources:

* The **controller** is fully modelled — MMC/SD1 at `0x01E1B000`, interrupt 72, SPRUH77C ch. 27
  (`journey/13-the-microsd-card.md`). That is hardware, not firmware.
* The **import/export dispatch** is located: the region table at `0xC0139A2C`, the loader `0xC00B60EE` and the
  saver `0xC00B6254` (`journey/34-keys-menus-and-the-ptt-path.md`). The loader hands each region to **task 18**
  as message `0x01200801` and the trail stops there.
* **No address is known for mount, open-by-path, read, or a raw block read.** Task 18's file code has never
  been disassembled. `journey/13` §"Open" lists `RPT_LIST` / `CALLSIGN_LIST` as not tried.
* Chapter 29 records that SD housekeeping (task 13) depends on task 15 being responsive: a stalled task 15
  drains memory pool 13 and blocks task 13 in the kernel allocator. Card access is **not** an
  independent subsystem that a patch can simply join.

So `docs/BUDGET.md`'s line "Caller ID on screen — ARM, display + SD lookup — **yes, trivially**" is right about
the *budget* and wrong about the *work*: there is a megabyte spare and no way yet to fill it from a card.
`docs/BUDGET.md` has been corrected.

`src/fv_cid.h` is therefore written against an **injected block reader** — the caller supplies
`int (*read_block)(void *ctx, uint32_t lba, void *dst)` — so the lookup is complete, testable and finished
today, and whichever of the three routes below eventually lands only has to supply that one function.

The routes, worst first:

1. **Drive the controller ourselves and parse FAT32.** Possible — the hardware is documented and modelled —
   but it means arbitrating with the stock driver for a shared controller whose locking is not mapped, on the
   owner's own card. Not a blind change.
2. **Find task 18's read path.** The honest route. One RE pass on the import handler gives a
   read-a-file-by-path primitive that the stock firmware already serialises correctly.
3. **Carry a bounded subset in the image.** No card at all: the host tool emits the N most likely records and
   they ride in the patch image. At 32 bytes a record, a 512 KB allocation holds 16,384 — the owner's own
   country's active population, or everyone he has ever heard. **This is the one that can ship without any new
   RE**, and it is what the staging plan in §6 does first.

---

## 4. The country, which needs no database

`fv_cid_country()` is arithmetic on the ID:

```
1,000,000 <= id <= 9,999,999   ->  mcc = id / 10000     (subscriber, XXXYZZZ)
  100,000 <= id <=   999,999   ->  mcc = id /  1000     (repeater,   XXXYWW)
otherwise                      ->  unknown              (Capacity Plus low IDs; ids above the scheme)
```

then a binary search of a sorted 237-entry MCC table. **No file, no card, no lookup.** The flag and the
two-letter code are therefore available for *every* ID the radio ever hears, including every ID that is not in
the database and every ID when the card is missing entirely. That independence is why layer 2 ships separately
and why it is the better half of the feature to build first.

The table is generated by `tools/fvflag.py` from the sources in §5 and is checked against them by
`tests/test_fvflag.py`. Notable entries, all from published sources and not from memory:

* **USA: 310–317.** DMR-MARC's FAQ says "the USA has 3 prefixes ranging from 310-316"; W9CR records 313, 314,
  315 and 317 as codes **DMR invented** because a country only gets ten state digits in this scheme. 316 is a
  real ITU code. The US territories have their own MCCs: Puerto Rico 330, U.S. Virgin Islands 332, Guam 535,
  American Samoa 544.
* **Germany: 262 (ITU) + 263 and 264, both invented by DMR** for the same reason.
* **United Kingdom: 234 and 235**, both real ITU codes.
* **Ascension/St Helena 658** is in the invented set per W9CR but is a real ITU code; it is listed either way.
* **413 and 414**: the DMR source lists Sri Lanka as "413, 414" while the ITU table has 414 as Myanmar. The
  table keeps the ITU assignment (413 LK, 414 MM) and `tools/fvflag.py` carries the conflict as a comment.

## 4b. The glyph: 16 x 11, and the flags we refuse to draw

### Why 16 x 11

The display is 240 x 180. The band's icon row is **12 px tall** — the mode-tag element is 24 x 12 at (52, 20),
and the only neighbouring rectangle anything owns is 26 x 12 at (76, 20) (`docs/CALLERID_DISPLAY.md` §3). So a
glyph on that row can be at most 12 px tall; 11 leaves a pixel of air. 16 px wide gives 16:11, within 3 % of the
3:2 most national flags use, and fits the 26-px rectangle with five pixels to spare for a separator.

16 px is also exactly **four bytes at 2 bits a pixel**. That matters for a reason specific to this patch: every
row is then 4-aligned and made only of its own pixels, so no aligned word can be formed out of two adjacent rows
— which is the trap `tools/fvbadge.py` had to buy off with a padding byte after `tools/armbuild.py` refused an
image whose three-byte rows produced `0xFFFF00F0`, a word that looks like a pointer into ARM local RAM.
`tests/test_fvflag.py` checks every word of every glyph, shifted forms included.

Four colours per glyph. That is enough for every primitive below, including the three-colour fimbriated Nordic
crosses and the United States' red, white and navy.

### What is drawn, and what is refused

A glyph is generated only from primitives that *read* at this size: horizontal and vertical bands, the Nordic
cross, a centred free-standing cross, a centred disc, and stripes with a canton. **Anything whose identity rests
on a charge — a saltire, a crescent, a star, a coat of arms, a triangle, a Union canton — is not drawn at all.**
That is not a shortlist of exceptions; it is the whole rule, and it disposes of the United Kingdom, China,
Turkey, Brazil, Australia, New Zealand, Korea, the Philippines, Chile, Greece, Czechia, South Africa, Israel,
Cyprus and Pakistan in one line.

Then two rules decide the rest, and both are measurements rather than opinions:

* **F1 — no impostors.** Render every candidate, reduce it to coarse colour families (at sixteen pixels navy,
  royal and light blue are one blue; crimson and scarlet are one red), and call two glyphs the same when they
  differ in **under 15 % of their pixels** — transitively, so a chain of near-identical glyphs is one family.
  *Also* call them the same when they share a primitive and a colour order whatever the band widths, because no
  pixel threshold separates Austria from Latvia honestly. A colliding family ships **nothing**, unless one
  member has **at least 100x** another's registered population, at which point the minority country is not going
  to be heard.
* **F2 — no sub-2-pixel bands.** Every band at least 2 px, so nothing aliases. At 11 rows that caps a horizontal
  layout at five bands.

### The result

**33 glyphs ship, covering 194,345 of 307,840 registered DMR IDs — 63.1 %.** Everything else gets its ISO 3166-1
alpha-2 code in the badge's own 6 x 8 typeface, two letters in 13 px.

| ships | | |
|---|---|---|
| US DE ES PL FR JP SE CH BE PT FI NO IN UA HU BG RS DK IE CR BD LT EE IS TH AM FO CI IR NG CM PW GN | | |

The families that collapse, each refused **whole** rather than letting the biggest member keep a glyph that is
somebody else's flag:

| family | why | ratio |
|---|---|---|
| **IT MX** | green-white-red vertical; only the eagle differs | 12.9x |
| **CA PE** | red-white-red vertical; only the maple leaf | 40.3x |
| **NL LU HR** | red-white-blue horizontal; two of them differ only in the shade of blue | 4.8x |
| **RU SK SI** | white-blue-red horizontal; the others' arms are off-centre | 3.1x |
| **RO MD AD TD** | blue-yellow-red vertical — the example the brief named | 21.2x |
| **CO EC VE** | yellow-blue-red; only the band widths and the arms differ | 1.2x |
| **AT LV** | red-white-red horizontal, differing only in proportion (rule F1b) | 22.0x |
| **ID MC SG** | red over white | 24.1x |
| **EG IQ SY YE** | red-white-black horizontal | 3.5x |
| **ML SN**, **GH BO** | green-gold-red / red-gold-green | 1.0x, 3.0x |

And the two the 100:1 rule lets through: **US keeps its flag** against Liberia (65,912x) and Malaysia (112x), and
**IN keeps its** against Niger (1,293x). Both of those are reductions as well as wins — the thirteen US stripes
are drawn as five, because thirteen over eleven rows is under a pixel a stripe and rule F2 refuses it. The
reduction is recorded in `tools/fvflag.py`'s `REDUCED` table rather than left as a surprise.

**A 2-letter code beats an unreadable flag, and this is where we say so.** Nearly 190 of the 224 countries in
the allocation table get letters, including the second and third largest DMR populations in the world. That is
not a failure of the glyph set; it is the glyph set refusing to lie. `python3 tools/fvflag.py --report` prints
the whole decision with a reason against every country, and `tests/test_fvflag.py` re-runs the same measurement,
so a later tweak to a colour cannot quietly admit a flag that reads as somebody else's.

## 5. Where the allocation table came from

Fetched 2026-12-14 from the published pages below. **No part of this table was written from memory.**

| Source | URL | What was taken |
|---|---|---|
| DMR-MARC, "Subscriber and Repeater Numbering Scheme" | `http://dmr-marc.net/FAQ/GSM-ID.html` | the `XXXYZZZ` / `XXXYWW` scheme; `XXX` = country; "the USA has 3 prefixes ranging from 310-316"; MCC named as the source of `XXX` |
| W9CR wiki, "DMR IDs" | `https://wiki.w9cr.net/index.php/DMR_IDs` | the ID is 24-bit; MCC is the prefix; the **eight codes DMR invented** — 263, 264 (DE), 313, 314, 315, 317 (US), 535 (US/Guam), 658 (Ascension); 170 of 226 MCCs in use |
| "The Digital Voice Amateur's Guide to Country Codes (MCC) & Call Sign Prefixes", N6JET | `https://www.n6jet.com/international-call-letter-prefixes.html` | the country ↔ MCC cross-reference for 238 countries and territories, with **registered DMR ID counts extracted from radioid.net in August 2026** — the population figures this document quotes and the glyph ranking uses |
| "Mobile Country Codes (MCC) Table: List by Country" | `https://mcc-mnc-lookup.com/mcc/` | ITU-sourced MCC → country, and the **ISO 3166-1 alpha-2** code for each (in the per-country links) |

The call-sign prefix table for YSF and M17 (2026-12-23) has its own sources, the ITU's Appendix 42 table first:
§6.3.

Totals from the N6JET counts: **307,840** registered IDs; the United States holds 131,825 of them (42.8 %),
and the top 30 countries hold 92.2 %.

---

## 6. Byte cost on the ARM, and the staging plan

Measured with `arm-none-eabi-gcc -mthumb -mcpu=arm926ej-s -Os`, the patch's own compiler and flags; see
`tests/test_fvcid.py::test_arm_size` which pins these.

| Part | Bytes | Of the 1,099,396 free |
|---|---|---|
| **Layer 1 code** — `fv_cid.h` entire: header validation, the index search, the block search, the in-block search, CRC-32, the packers | **1,408** | 0.13 % |
| **Layer 2 data** — 33 flag glyphs, 2 bpp | 1,452 | 0.13 % |
| &nbsp;&nbsp;their palettes, 4 x RGB565 each | 264 | 0.02 % |
| &nbsp;&nbsp;the MCC table, 237 x (`uint16` + `uint8`) | 711 | 0.06 % |
| &nbsp;&nbsp;the country table, 224 x (alpha-2 + glyph index) | 672 | 0.06 % |
| &nbsp;&nbsp;A–Z in the badge typeface, 6 x 8 at 1 bpp | 208 | 0.02 % |
| **Layer 2 data, total** | **3,307** | **0.30 %** |
| one 512-byte block buffer | 512 | 0.05 % |
| the resident block index, stride 16, 250k records | 3,907 | 0.36 % |
| the resident block index, stride 1, 250k records | 62,500 | 5.7 % |
| **Everything, with a stride-16 index** | **9,134** | **0.83 %** |
| **Everything, with a stride-1 index** | **67,727** | **6.2 %** |

The 1,408 bytes are measured, not estimated: `tests/test_fvcid.py::ArmCost` compiles a probe that calls every
public function of `src/fv_cid.h` with `arm-none-eabi-gcc -mthumb -mcpu=arm926ej-s -Os -mno-unaligned-access`,
the patch's own compiler and flags, and sums `.text` + `.rodata`. The same test asserts the probe needs no symbol
the patch cannot provide (only `__aeabi_*` division helpers and the Thumb-1 switch helper), and `make cross-check`
compiles the same header with `cl6x` as well. The layer-2 figures come from `tools/fvflag.py --report`.

**None of the card reader is in the patch image today**, because there is nothing to read the card with (§3). These
are what it will cost when there is. Route 3's bounded table **is** in the image since step (d): §6.1.

A caution the patch's own linker script forces: `arm/patch/patch.ld` puts `.bss` **inside** `.data`, because the
boot program copies flash to DDR and `tools/armbuild.py` refuses a NOBITS section. **Every byte of buffer is a
byte of firmware image.** A stride-1 resident index is not 62,500 bytes of free RAM, it is 62,500 bytes added to
the updater's FIRMWARE segment. Stride 16 — 3,907 bytes for 5 reads — is the better trade for a first build,
and nothing in the file has to change to move between them.

Staging, so each step ships:

1. **Layer 2 alone.** The country code and glyph for every ID, no card, no database. Needs only a surface to
   draw on, which is `docs/CALLERID_DISPLAY.md`'s problem.
2. **Layer 1 on the host.** Done — `tools/fvcid.py` and `src/fv_cid.h`, both tested. The emulator and the
   desktop tools can resolve IDs now.
3. **Layer 1 in the image, bounded.** Route 3 of §3: a few thousand records compiled in. No new RE. **Built
   2026-12-19 as caller ID layer 3 step (d), call signs only: §6.1.**
4. **Layer 1 from the card.** Route 2 of §3: one RE pass on task 18, then `read_block` is twenty lines.

---

## 6.1 Built: the call sign table in the image (layer 3 step d, 2026-12-19) `[built]`

Route 3 of §3, for the one field the stock call screen already draws: MY. Call signs only - no names, no countries
(those are arithmetic, §4), no card.

**Coverage: every id in the US MCCs 310-317** - `3100000 <= id < 3180000`, the DMR-MARC block §4 attributes to the
United States. From the download below: **76,836 call signs** (310: 9,486 · 311: 9,539 · 312: 9,531 · 313: 9,537 ·
314: 9,543 · 315: 9,627 · 316: 9,753 · 317: 9,820). Three records in the range are left out because their call
sign is not 3-6 of A-Z/0-9 (`KI5IIIC`, `KD5OP0G`, `KM60OPC`, all typing errors); no duplicate ids. Out of scope, and
shown as numbers: RadioID's other US registrations (about 30,600 in 3200000-3299999 and 6,789 in 11xxxxx at this
download - not in the US MCC block, so not what the brief asked for; adding 3200000-3299999 would cost about +155 KB),
and every non-US id.

**Byte cost: 385,464 bytes of table** (directory 1,284 + low bytes 76,836 + call signs 307,344) and **412 bytes of
code** (`fv_cs_lookup` 204, `fv_cs_publish` 160, `fv_cs_tick` 48), plus the 128-byte line of the block at
`0xC016E180`. ARM code + data `0xB9A8` -> `0x69D80` (47,528 -> 433,536 bytes, 38.6 % of the 1,122,048-byte region).
The FIRMWARE segment does not change size: the region is in the image either way, as 0xFF.

**Format** (`tools/fvcs.py`, which documents it fully): ids in pages of 250 under a `uint32` directory; per record one
low byte and four bytes of call sign, base-37 written in base 255. **No byte of the table is 0xFF**, so no aligned
word of it can look like a pointer into ARM local RAM at any alignment - armbuild's lint needs sixteen 1-bits in a
row, which needs a whole 0xFF byte. A lookup is one division, a scan of one page (60 records on average) and six
divisions by 37. `tests/test_fvcs.py` checks the round trip, the lint and every record of the real table;
`tests/cs_test.c` runs the radio's own C over every id of the range, both neighbours of every record and the edges.

**The handoff** (`src/fv_csb.h`): a second ARM -> DSP block, not a change to `fv_rt`. The ARM's 5 ms tick sees a
new DMR/P25 caller in `fv_stat`, looks it up and publishes an *answer* `{id, call sign or none}` with an odd/even
`seq` and a check word; the DSP takes it only for the caller it is presenting, whole, and otherwise keeps the
number. **The race:** the header is made once per call, so the DSP waits for the answer for that id, at most
`FV_CS_WAIT` = 0.2 s, the call's voice held in the speaker FIFO meanwhile (the same mechanism that waits up to 0.5 s
for NXDN's ids). No ARM block (an older ARM patch): no wait. DSP cost: **552 bytes of FVDDR in the CW receiver
build** (2,417 -> 1,865 free) and 552 in the plain one (3,197 -> 2,645) - see `docs/LESSONS.md` 2026-12-19 for why it
is out of line.

**Where the table comes from: YOUR OWN RadioID download (decided 2026-12-20).** RadioID.net's terms do not allow
its list to be re-published, so **this project ships no RadioID data of any kind** - no export, no generated table,
no derived file. Each user downloads RadioID.net's user database (`user.csv`) themselves, under their own account
and RadioID's own terms, and saves it as `build/cid/raw/user.csv` (gitignored) or points `FV_CS_CSV` at it.
`tools/mkupdaters.sh` then generates the table locally, into the image that user flashes on their own radio, and
prints the source and its hash (`armbuild: call sign table ...`).

* **No download, no build:** `tools/mkupdaters.sh` stops with a message saying where the file goes.
* **`tools/mkupdaters.sh --no-callsigns`** builds anyway with an EMPTY table (`FV_CS_CSV=none`): caller ID still
  shows the country and the caller's id number, just never a call sign.
* Every other build - the host tests, the emulator gates - uses the synthetic `tests/data/cs_fixture.csv`
  (N0... call signs only). `make test` additionally checks the real table when the user's own download is present.

> **Why.** RadioID's dump page (read 2026-12-19, `https://radioid.net/database/dumps`) says: *"These dump files are
> covered by the same policy as the API and any screen-scraped reuse of RadioID data. Do not mirror, re-publish,
> scrape for reuse, use in competing projects, or use in commercial products or services that make money directly
> or indirectly from this data without written permission."* Its Terms (`/terms_and_conditions_policy`) put data
> exports under the API and Data Use Policy. **An image carrying a table is therefore for its builder's own radio
> only: never share one.** The code and the generator carry no data and are unaffected.
---

## 6.2 Built: NXDN call signs and countries (2026-12-22) `[built]`

**Why a second table.** A report from the air, 2026-12-22: an NXDN call on TG65000 showed `XXXXX /NXDN` on the radio while
the hotspot showed the caller's call sign and a US flag. NXDN unit ids are 16-bit and are **a separate registry**:
RadioID publishes them as `https://radioid.net/static/nxdn.csv` (same columns as `user.csv`: `RADIO_ID, CALLSIGN,
FIRST_NAME, LAST_NAME, CITY, STATE, COUNTRY`). An NXDN id and the same number as a DMR/P25 id are different people, and an NXDN id
carries no MCC, so neither §4's arithmetic nor §6.1's table can answer for it.

**The download measured** (the owner's own download of 2026-12-22, into the gitignored `build/cid/raw/nxdn.csv`;
never committed or distributed): **20,849 records**, ids 2..65535, no duplicates, 127 country names
(United States 9,005, United Kingdom 1,394, Italy 928, ...). 16 call signs are 7 characters (`VK2Fxxx`-style
Australian foundation calls, ...) and do not fit six base-37 characters in four bytes: those ids keep
their number, as in §6.1. 14 records name a place with no MCC in `tools/fvflag.py` (Reunion 12, Bonaire 1,
Martinique 1): call sign yes, flag no.

**Room.** The ARM code space runs from `0xC016E000` to the tail canary at `0xC027FF00`: **1,122,048 bytes**. With a
full DMR table the WX2 build used `0x6D0AC` = 446,636 of them, leaving **675,412**. A direct-indexed NXDN table
(65,536 x 4 bytes of call sign + 1 of country = 327,680 bytes) would fit, but the paged one costs 38 % of that:

**Format** (`tools/fvcs.py`, the docstring is the reference): §6.1's pages of 250 ids, over 0..65535 (263 pages; the
last also spans 65536..65749, which is never looked up), and **one more byte a record, the country**:
`fv_nx_dir[264]` (uint32), `fv_nx_lo[N]`, `fv_nx_call[N][4]` (base-37 in base 255), `fv_nx_cc[N]` = 1 + the index
into `fv_flag_data.h`'s `fv_cc_iso`, 0 = none. Still **no 0xFF byte** anywhere (low bytes <= 249, call bytes <= 254,
country <= 225), so armbuild's local-RAM lint cannot fire on it at any alignment. **Size with the download: 126,054
bytes** (directory 1,056 + 20,833 x 6). Code: about 200 bytes (`fv_nx_lookup`, `fv_nx_country`, the shared page
search and decode). An image with both full tables then leaves about 549 KB of the code space free.

**The flag.** The country is taken from RadioID's own `COUNTRY` column rather than derived from the call-sign prefix:
it is exact, costs one byte a record, and needs no ITU prefix table. `tools/fvflag.py` `RADIOID_COUNTRY` maps every
name in the list to its ISO 3166-1 alpha-2 code, and `country_number()` turns that into the same numbering
`fv_flag_data.h` uses, so `arm/patch/fv_flag.c` draws an NXDN caller's country with the code it already has:
`fv_flag_country(FVP_NXDN, id)` = `fv_nx_country(id)` (in `fv_csign.c`). An NXDN id not in the table draws nothing.

**How the NXDN id reaches the lookup.** Exactly the DMR path. The DSP decodes the unit id from the SACCH
(`franken/dv_nxdn.h`) into `E.heard[DV_MODE_NXDN].src`, and its idle work copies the last call's `src` and
`last_mode` into `fv_stat`. The ARM's 5 ms tick (`fv_cs_tick`) now answers for `last_mode` NXDN as well as DMR/P25.
The one new rule is the **key**: the answer block's `id` is `fvs_csb_key(nxdn, id)` (`src/fv_csb.h`) - the bare id
for DMR/P25, the unit id with bit 24 (`FVS_CSB_NXDN`) set for NXDN - so an NXDN answer is never taken for a P25 call
from the same number. The DSP's `fv__start` waits for the answer for that key (the same 0.2 s `FV_CS_WAIT`, voice
held in the speaker FIFO) and puts the call sign in MY; the stock screen draws `N0NXA   /NXDN`. DSP cost: **32 bytes
of FVDDR** in both builds (CW receiver 1,081 -> 1,049 free, plain 3,861 -> 3,829).

**Where the data comes from.** As §6.1: the user's own download. `tools/mkupdaters.sh` sets `FV_NXDN_CSV` to
`build/cid/raw/nxdn.csv` (your own download) and stops if it is missing (`--no-callsigns` builds both tables empty instead); every
other build uses the synthetic `tests/data/nxdn_fixture.csv` (N0... calls only); `make web-payload` builds with
`FV_NXDN_CSV=none` and `tools/webrecord.py` refuses a payload whose NXDN directory is not empty. The licence note of
§6.1 applies unchanged: RadioID's dump terms cover `nxdn.csv` too, so an image with it is for its builder's own radio only: never share one.

**Gates:** `tests/test_fvcs.py` (`NxdnFixture`, and `NxdnReal` over every record of the download), `tests/cs_test.c`
(every id 0..65835 against `--dump-nx`, the country of each, the key separation both ways, the tick),
`tests/flag_test.c` (NXDN countries, an out-of-range country number refused) and `tests/emu/b_cid3n.py`.

---

## 6.3 Built: the country from the call-sign prefix, for YSF and M17 (2026-12-23) `[built]`

**Why.** YSF and M17 calls (and Wires-X room traffic, which is YSF) carry the caller's call sign in the signal, so
the call screen already shows `N0DEF   /YSF`, but they carry no id number, so §4's arithmetic has nothing to work on
and the flag box stayed blank. A call sign says where it was issued by its prefix, and the prefixes are allocated by
the ITU. That needs no RadioID data, so it works in the public build too.

**The source.** The ITU's own *Table of International Call Sign Series (Appendix 42 to the Radio Regulations)*,
`https://www.itu.int/gladapp/Allocation/CallSigns`, the table framed by
`https://www.itu.int/en/ITU-R/terrestrial/fmd/Pages/call_sign_series.aspx`. Fetched 2026-12-23 (as markdown; sha256 of the markdown `11f5c64d0587022854eae68cf556a5b81cb178906345b427981ee51157b8f7e7`): **310 rows, 205
administrations**. A program turned the rows into `tools/fvpfx.py` `ITU_SERIES`; nobody typed them in. One secondary source,
for one decision only: Wikipedia, *ITU prefix* (`https://en.wikipedia.org/wiki/ITU_prefix`, same date),
for the B-series blocks Taiwan's stations use. No part of the table was written from memory.

| Source | URL | What was taken |
|---|---|---|
| ITU-R, Table of International Call Sign Series (RR Appendix 42) | `https://www.itu.int/gladapp/Allocation/CallSigns` | every series and the administration it is allocated to |
| Wikipedia, "ITU prefix" | `https://en.wikipedia.org/wiki/ITU_prefix` | that BM-BQ and BU-BX are used by Taiwan (its two tables disagree on BP, BU, BW) |
| ISO 3166-1 alpha-2 | (the codes `tools/fvflag.py` already uses, §5) | the administration name -> code mapping in `ITU_ISO` |

**Same countries, same glyphs.** `ITU_ISO` maps each ITU name to its ISO 3166-1 alpha-2 code, and the code to
`fv_flag_data.h`'s country number. So a German YSF caller gets the same German flag a DMR id from MCC 262 gets, and a
British one the same `GB` letters. No glyph and no country is added.

**How a received call sign is read** (`tools/fvpfx.py` is the reference, `arm/patch/fv_pfx.h` the C on the radio,
`tests/test_fvpfx.py` checks one against the other over 5,379 call signs):

* The field is cut at the first character that is not A-Z, 0-9 or `/`. That drops YSF's space padding, a Wires-X
  node's `-ND`, M17's ` M` module letter. Lower case is read as upper.
* `/` splits it. `/P` `/M` `/A` `/QRP` are dropped. `/MM` and `/AM` (maritime and aeronautical mobile) mean the
  station is in no country: **no flag**.
* One part left: that is the call. Two parts: a lone digit after the call (`N0CALL/4`) is a call area and the call
  stands. Otherwise the **shorter part is the prefix**, and on a tie the leading one wins: `DL/N0CALL` -> DE,
  `N0CALL/VE3` -> CA, `EA8/DL0CALL` -> ES.
* The part must hold a letter. An all-digit field is a DMR id relayed into YSF, not a call sign: no flag.
* **Longest prefix wins.** The ITU splits two series on the third letter (3DA-3DM Eswatini, 3DN-3DZ Fiji; SSA-SSM
  Egypt, SSN-SSZ Sudan), and those match on three characters. Every other series matches on two. A letter the ITU
  allocates **whole** to one administration (2, F, G, I, K, M, N, R, W) also matches on one, which is what `K0CALL`,
  `N0DEF`, `G0CALL` and `G/N0CALL` need: the ITU table names KAA-KZZ, never `K1`. A split series with a digit third
  (`3D2...`) is ambiguous by the table, and gets no flag.

**What gets no flag, on purpose** (`UNMAPPED`; `tests/test_fvpfx.py` fails on any series that maps to nothing
without a reason):

| Series | Why |
|---|---|
| 4U (United Nations), 4Y (ICAO), C7 (WMO) | international organisations, not countries |
| HV (Vatican City), E4 (State of Palestine) | no MCC in `tools/fvflag.py`'s country list, and this change adds no country |
| BM-BQ, BU-BX | Appendix 42 allocates all of B to China; Taiwan's stations use these blocks. Either flag would be wrong for some of those stations |
| Q, 0, 1, YZ, 4N, ... | not allocated |

A territory gets the flag of the administration the ITU allocated its series to (`KP4` Puerto Rico -> US, `VP9`
Bermuda -> GB). Where the ITU names the territory itself, it keeps its own code: VR Hong Kong, XX Macao, P4 Aruba,
E5 Cook Islands, E6 Niue. PJ appears three times in the ITU table (Bonaire/Sint Eustatius/Saba, Curacao, Sint
Maarten) and resolves to the kingdom, NL.

**Which calls use it** (`arm/patch/fv_flag.c` `fv_flag_country_of`):

| Mode | Country from |
|---|---|
| DMR, P25 | the id's MCC (§4), as before |
| YSF (Wires-X included), M17 | the prefix of the call sign the signal carries (`fv_stat.src_call`, 12 bytes) |
| NXDN | RadioID's country byte when your NXDN list has one (§6.2); else the prefix of the call sign that list gives; with no list (the public build) no call sign, no flag |
| D-STAR | stock, nothing |

**Cost.** Table **1,316 bytes** (`fv_pfx2[36][36]` + four 5-byte split rows), lookup **396 bytes** of Thumb code
(`tests/test_fvpfx.py::C::test_arm_cost`, the patch's compiler and flags). The ARM code grew **0xF970 -> 0x1007C,
+1,804 bytes** in the emulator build (fixture tables), which includes the new YSF/M17/NXDN branches in `fv_flag.c`.
Nothing on the DSP: it already publishes `src_call` in `fv_stat`. No byte of the table is 0xFF, so armbuild's
local-RAM lint cannot fire on it. Regenerate with `python3 tools/fvpfx.py arm/patch/fv_pfx_data.h`;
`python3 tools/fvpfx.py --report` lists every series and what it resolves to.

**Gates:** `tests/test_fvpfx.py` (the table, the rules, C against Python, the ARM cost), `tests/flag_test.c` (YSF/M17
and the NXDN fallback through `fv_flag.c` itself, the tick, both backgrounds) and `tests/emu/b_cid3p.py` (YSF and M17
calls from synthetic N0/DL/G/VK calls on the emulator, Menu 906 Black and White).
