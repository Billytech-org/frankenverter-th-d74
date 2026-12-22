# POCSAG receive in Frank Mode

A pager receiver, written from ITU-R M.584-2 annex 1. It is the sixth receiver in `franken/dv_rx.h`, the only
2-level one, and the only one with no transmitter — Frank Mode does not and will not key a paging channel.

**Nothing here has been tested against a real pager transmission on the radio.** It has been tested against a
real pager transmission *recorded by somebody else* (section 6), which is a different and weaker thing: it says
the decoder reads what a paging transmitter sends, and says nothing about the TH-D74's own receive path at
1200 bit/s, its IF filter at ±4.5 kHz deviation, or its discriminator level at that deviation. No POCSAG signal
has gone through the radio.

## 1 What we decode

| | |
|---|---|
| Modulation | 2-FSK, NRZ, **1200 bit/s only** |
| Deviation | whatever the receive chain delivers — the gain is fitted per batch, nothing is assumed |
| Polarity | **inferred, every batch, for free.** The sync codeword is not its own complement, so the least-squares fit's sign *is* the discriminator's. Unlike DMR (`pol_fixed`, m49/m50) POCSAG needs no configuration |
| Framing | preamble ignored, batches found on the 32-bit sync codeword, re-acquired on every batch |
| Codewords | BCH(31,21) + even parity, **2-bit correction** (see section 3) |
| Addresses | 18 bits on the air + the 3-bit frame slot = the 21-bit RIC, plus the 2 function bits |
| Messages | numeric (4-bit BCD, table 3) and alphanumeric (7-bit IA5), assembled across codewords and across batches |
| Pages | delivered through `dv_sink.page` as `struct dv_page` when the message terminates |

## 2 What we do not decode

* **512 bit/s and 2400 bit/s.** 512 is not cheap and will not be: 24000 / 512 = 46.875 samples a symbol, and the
  whole front end — the sync correlator's strided loads, the hunt's phase registers, the flywheel — is built on
  an integer `sps`. 512 needs either a resampler or a fractional-stride correlator. **2400 bit/s is nearly free**
  (`sps = 10`, the same ring, the same registers NXDN already uses) and is the one to add first if anyone wants
  more than 1200; it was left out only because the brief asked for 1200 first.
* **Transmit.** None. POCSAG is not in `dv_tx.h`.
* **FLEX**, which M.584-2 annex 2 also describes and which reuses the same BCH(31,21) with the bit order
  reversed.
* **Tone-only semantics.** An address codeword with no message is reported as a page with no text; which of the
  four function codes means "beep twice" is a network convention we do not try to guess.
* **Anything to do with the radio's user interface.** No menu, no display, no `fv_stat` word, no CAT field. The
  decoder reports pages to a sink and that is all; `.fvstat` is full at 96 words and nothing here touches it.

## 3 Every field, and where its value came from

All clause numbers are ITU-R M.584-2 (1997) annex 1, "Radio-paging code No. 1".

| Field | Value | Clause | How it was checked |
|---|---|---|---|
| preamble | reversals `1010...`, ≥ 576 bits | 1.1 | not used for acquisition; `test_preamble_alone_decodes_nothing` proves it cannot false-lock |
| batch | 1 sync codeword + 8 frames × 2 = 17 × 32 bits | 1.2 | the off-air fixture is exactly this |
| sync codeword | `0x7CD215D8` | 1.3.1 table 1 | transcribed bit by bit in `pocsag_test.c`; also a **valid BCH codeword with even parity**, which table 1 does not say and which is an independent confirmation of the polynomial |
| idle codeword | `0x7A89C197` | 1.3.4 table 2 | **the published table is misprinted** — see section 5 |
| codeword bit order | MSB first | 1.3 | the off-air batch only decodes this way round |
| address codeword | flag 0, 18 address bits, 2 function bits | 1.3.2 | off-air: address `0x008552`, function 3 |
| RIC | `address18 << 3 \| frame` | 1.2 | `test_ric_frame_slots`: eight RICs that differ only in the frame slot come back as eight pagers |
| message codeword | flag 1, 20 payload bits, concatenated | 1.3.3 | off-air: 13 of them, one message |
| BCH generator | `g(x) = x^10+x^9+x^8+x^6+x^5+x^3+1` = `0x769` | 1.4 | re-encoding two printed codewords and fourteen off-air ones reproduces all sixteen exactly |
| parity bit | even parity over all 32 bits | 1.4 | same |
| numeric characters | `0123456789*U -][` | 2.1 table 3 | see section 4 |
| numeric packing | 4 bits, **bit No. 1 first**, 5 a codeword, space-padded | 2.1 | `test_numeric_batch` round-trips the whole table |
| alphanumeric | 7-bit IA5, **bit No. 1 first**, 20-bit blocks, characters may straddle | 2.2 | the off-air message reads as plain text only this way |
| end of message | next address or idle codeword, or two indecipherable codewords | 2.5.1 | `pocsag_test.c` check 11 |
| late entry | re-acquire on a later batch | 2.3 | `test_late_entry` |
| FSK sense | high frequency = 0, low = 1 | **not in M.584** — Wikipedia "POCSAG", CCIR RPC No. 1 | matches the off-air fixture at a non-inverting demodulator. **The decoder does not depend on it**: the fit decides |
| deviation ±4.5 kHz / ±2.5 kHz | wideband / narrowband | **not in M.584** — same source | not used; nothing in the decoder is calibrated in kHz |

### Error correction: 2 bits, and why that is exactly right

`pocsag_cw_fix` corrects **two bit errors**, which is the whole correcting power of the code and the same
"2 bit error corrector" M.584-2's own annex 2 (1.4.1) specifies for the identical codeword in FLEX. Decoding is
by syndrome: the 31 single-error syndromes are built once from the polynomial, a match against one of them is a
single error, and a match against a pair (465 XOR-and-compare steps, paid only by a word that is damaged) is a
double error. The 32nd parity bit is applied last: after a successful BCH correction, odd weight means one more
error and the parity bit is the only place left for it.

Three measured facts about this code, enumerated over all 2²¹ codewords by `pocsag_test.c` check 4:

* BCH(31,21) has minimum distance **5**, not 6. (Wikipedia says "6-bit Hamming distance" of the 31-bit code; it
  is wrong about which code has that distance.)
* The 32-bit extended code has minimum distance **6**, and *every* codeword has even weight.
* Therefore a **3-bit error can never be miscorrected** — it always leaves odd weight and is always rejected.
  Measured: 0 of 200 000 random 3-bit patterns accepted. This matters more than the correction does: a pager
  decoder that invents addresses is worse than one that drops codewords.

### One guard that is not in the specification

A codeword of 32 identical bits is rejected before anything looks at it. Both are *valid* words of this code —
the all-zero one trivially, and the all-ones one because `g(1) = 1`, so `g(x)` divides `(x³¹+1)/(x+1)`, which is
the all-ones polynomial, and 31 ones plus the parity bit is `0xFFFFFFFF`. A receiver sitting on a dead carrier
therefore slices an unbroken run of perfectly valid "message codewords of twenty 1 bits" and appends them to
whatever page is open, for as long as the silence lasts. `test_truncated_batch` caught it doing exactly that,
twelve codewords past the end of the transmission. The cost of the guard is one lost codeword in the vanishing
case where a real page's twenty payload bits are all ones or all zeros.

## 4 The numeric character set, including the two cells nobody quotes

Table 3 gives the 4-bit combinations as `bit 4 bit 3 bit 2 bit 1` and the characters as `0`–`9`, `Spare`,
`U (urgency indicator)`, `Space`, `Hyphen`, and then two cells that every HTML and Markdown rendering of the
Recommendation drops, because in the Word original they are not text at all but equation fields:

```
1 1 1 0   eq \x\to\bo\ri(ooo)      a box with top, bottom and RIGHT borders  -> ']'
1 1 1 1   eq \x\to\bo\le(ooo)      a box with top, bottom and LEFT borders   -> '['
```

which matches the prose in 2.1 ("spaces, hyphens, opening and closing brackets, an urgency symbol U and one
other symbol"). So the table is `0123456789?U -][`, and `pocsag_numtab` is `"0123456789*U -]["`.

**`*` is our choice, not the standard's.** Index 10 is the "Spare" combination and the Recommendation prints no
glyph for it; `*` is what the common decoders show. If a real network ever uses it, nothing breaks, but the
character on the screen is a convention.

## 5 The idle codeword in table 2 is misprinted

Table 2 of the published Recommendation gives bit 10 of the idle codeword as **1**, making the word
`0x7AC9C197`. That word:

* has BCH syndrome `0x1EE`, so it is not a codeword of the polynomial clause 1.4 of the same document specifies;
* has **odd** weight, so it also fails the even-parity rule of the same clause;
* is one bit away from `0x7A89C197`, which is a valid codeword with even parity, is the constant every
  implementation uses, and is what the real transmission in `tests/data/pocsag_1200_commons.pcm` sends — twice,
  as the fill at the end of its batch.

Three independent witnesses against one printed table, so we take the codeword. This was found by transcribing
the table bit by bit into a test and watching it fail, which is why `pocsag_test.c` check 2b keeps both values:
it exists so that nobody "corrects" `dv_pocsag.h` back to the Recommendation. Both the Firecrawl Markdown
conversion and a direct read of the `.doc`'s bytes agree on what the table says, so this is the document's error
and not a conversion artefact.

## 6 What has been held against reality, and what has not

Following `docs/HEADERS.md` section 1, which exists because four green loopback tests watched a YSF defect ship.

| Check | What it can prove | Where |
|---|---|---|
| **A real off-air POCSAG transmission** — `tests/data/pocsag_1200_commons.pcm`, 2.49 s, public domain, from Wikimedia Commons, resampled to 48 kHz. All 17 codewords of its batch decode with **zero** BCH corrections, giving RIC 273040, function 3, 13 message codewords and `+++TIME=0008300324+++TIME=0008300324` | That the bit order, the sync codeword, the idle codeword, the generator polynomial, the parity bit, the flag bit, the function bits, the frame/RIC split and the 7-bit LSB-first packing are all right, as judged by a transmitter that has never heard of this repository | `tests/air_rx.sh` |
| **A second, independent implementation of the transmitter**, written in Python from the Recommendation's prose, with its own polynomial division from the exponents as printed | That two separate readings of the standard agree. It cannot catch a misreading they share | `tests/test_pocsag.py` |
| **The standard's own printed codewords**, transcribed bit by bit and re-encoded | The polynomial, the parity rule and the bit order, against the document rather than against ourselves | `tests/pocsag_test.c` checks 1, 2b |
| **Exhaustive enumeration** of all 2²¹ codewords | The code's distance, and that 3-bit errors are never miscorrected | `tests/pocsag_test.c` checks 4, 7 |
| Injected bit errors, inverted polarity, damaged sync codewords, late entry, truncated batch, noise | That the receiver behaves as designed under each | `tests/test_pocsag.py` |

**Not done, and honestly not even started:**

* **No POCSAG signal has been through the TH-D74.** Not on the bench, not on the air. The radio's FM receive
  path has never been pointed at a pager channel with this code running.
* **No real transmitter at 512 or 2400 bit/s**, because we do not decode those.
* **No real numeric-format page.** The off-air fixture is alphanumeric. The numeric path is checked only against
  our own two implementations of table 3 — which is precisely the arrangement that let `BN = 2` ship.
* **No real page whose message spans more than one batch**, or that arrives with a damaged sync codeword, or
  that uses function bits 01/10. All of those are synthetic here.
* **No cycle count on the C674x.** See section 7.
* **Nothing is wired into the radio**: no menu, no telemetry, no display of a page. A page decoded on the radio
  today would go nowhere.

## 7 Cost

POCSAG adds **no filter**. A 1200 bit/s NRZ signal fits inside the 2400 Bd root-raised-cosine the front end
already runs for NXDN, so the receiver samples that same ring (`dv_fsk.h` `r24`) at 20 samples a symbol. The
new per-sample work is one 64-bit shift-register push and one XOR-and-popcount gate; the 32-symbol correlation
runs only where the gate lets it, and the codeword decode runs once every 640 samples.

| Measurement | Value |
|---|---|
| Gate pass rate, on the off-air fixture | **0.61 %** of sample positions (359 of 59 014). The preamble's reversals sit 12 bits from the sync word at either phase, so 1.55 s of them cost no correlations at all |
| Host, five receivers → six | 379.1 → 407.1 ns per 24 kHz sample, **+7.4 %** of the whole receive chain |
| Host, front end alone → front end + POCSAG | 161.9 → 183.5 ns, so POCSAG alone is **21.6 ns** a sample against the five 4FSK receivers' 217 ns |
| Hand count on the C674x | ~75 cycles a sample: ~8 for the register push, ~40 for the gate, ~25 of loop and flywheel bookkeeping, ~1.5 amortised correlation, ~0.6 amortised codeword decode |
| **Estimate**, per 0.5 ms block per band | **≈ 0.9 k cycles**, a few per cent on top of the ~56 k the two-band 4800 sym/s front end already costs |
| `sizeof(struct dv_rx)` | 41 992 → **44 464 bytes**, +2 472 (one more `dv_mrx`, a 32-sample capture buffer, 20 × 64 bits of register, the message assembler, and `dv_sync` growing from 44 to 52 bytes so its pattern can hold 32 symbols). `FVDDR` is 500 448 bytes, so this is 0.5 % of the region - but the region only had 1 309 bytes *free*, which is why §10 exists |

**The estimate is an estimate.** `CLAUDE.md` rule 4 is explicit that a host number is not a DSP number — R4
measured 1.28× on the host and −2.71 % on the C674x — so a real figure would have to come from the C674x
cycle-accurate simulator, which nothing here has run for POCSAG, and which cannot be run on the shipped image
anyway because §10's guard compiles the receiver out of it. What *was* checked is that the whole of `dv_rx.h`
with POCSAG forced in still compiles clean under TI cgt 8.5 at `-O3 --opt_for_speed=5 -mv6740
--mem_model:data=far`; it is the *link*, not the compile, that the image has no room for.

The memory cost is paid whether or not the receiver is switched on, because it is in a static structure. The
*cycle* cost is not: `dv_rx_init` leaves `enabled = DV_RX_VOICE` (31), POCSAG off, and even the register push
is inside `if (r->enabled & DV_RX_POCSAG)`. Turning it on is `r->enabled |= DV_RX_POCSAG` — `host/fv_host.c`'s
`pocsag` subcommand is the only caller that does. The bit is a named constant rather than `1 << (DV_NRX - 1)`
on purpose: with the receiver guarded out that expression is **M17's** bit, so the slot-relative spelling would
turn on a voice decoder when something asked for a pager. §10.

## 8 Clean room

`github.com/cspencer49519/OpenD74` has a POCSAG receiver. **No file of it was opened at any point in this
work** — not their POCSAG code, not anything else; nothing was added to the table in `docs/CLEANROOM.md`
because nothing was read. The sources used were ITU-R M.584-2 itself (the Recommendation's own `.doc` from
`itu.int`, fetched from the web), the Wikipedia article for the modulation parameters the
Recommendation omits, and one prose reference page for cross-checking the two fixed codewords. The off-air
fixture is a public-domain recording, not anybody's code.

## 9 Trying it

```sh
make build/fv_host
build/fv_host pocsag tests/data/pocsag_1200_commons.pcm
# page RIC 273040 func 3 alpha chars 37 cw 13: "+++TIME=0008300324+++TIME=0008300324"
# pocsag: codewords 17 bad 6 lost 1 stray 0
```

`codewords` counts codewords accepted, `bad` those the flywheel expected and could not decode — never zero at
the end of a file, because the flywheel runs on into the silence until `maxmiss` drops the batch — `lost`
dropped batches, and `stray` message codewords that arrived with no address codeword in front of them.

## 10 The `FV_POCSAG` switch

POCSAG is **compiled out of the radio image** and compiled **into** the host and the tests. The switch is
`FV_POCSAG`, defined in `franken/dv_fsk.h` because that is the lowest header in the chain and it governs the
length of `struct dv_sync`'s pattern array:

```c
#ifndef FV_POCSAG
#  ifdef __TI_COMPILER_VERSION__
#    define FV_POCSAG 0      /* DSP build: off                   */
#  else
#    define FV_POCSAG 1      /* host build and tests: on         */
#  endif
#endif
```

The default follows the compiler, so nothing has to be passed on either side. `-DFV_POCSAG=1` or `=0` on the
command line overrides it; `tests/test_pocsag.py`'s `Guard` tests build the host both ways and check the
default is what the compiler implies.

What the guard removes, and what it leaves:

| Removed when `FV_POCSAG` is 0 | Kept in both |
| --- | --- |
| `#include "dv_pocsag.h"` and everything in it | `DV_MODE_POCSAG` in `dv_tx.h` (an enumerator, no code) |
| slot 5: `DV_NRX` is 5, `DV_RX_POCSAG` is 0 | `DV_RX_VOICE 31` — the five voice modes |
| `cap_pocsag[32]`, `reg_ps[20]`, `ph_ps`, `struct pocsag_msg ps`, `ps_stray`, `ps_pos` | — |
| `DV_FT_POCSAG_*`, `DV_F_PAGE`, `dv_frame.pfunc/pfix`, `struct dv_page`, `sink.page` | — |
| `dv__pocsag_end`, `dv__pocsag_frame`, the `DV_MODE_POCSAG` arms of the init and length helpers | — |
| `dv_sync_init_bin` / `dv_sync_errs_bin` and `DV_SYNC_SYM 32` (2-level sync; nothing else uses it) | `DV__ERRS` / `DV__PS_SYM`, which collapse to the 4-FSK path |
| the `sps == 20` branch of `dv__gate` | the `sps >= 10` tests in `dv__ring` and `dv__nav` |
| `host/fv_host.c`'s `pocsag` subcommand (it prints a refusal and exits 2) | — |
| **2,472 bytes of `struct dv_rx`** | **`DV_R24_LAG`** — see below |

`DV_R24_LAG` is deliberately outside the guard. It is not part of POCSAG: it fixes a pre-existing defect in
R4's hard-bit hunt gate, where `reg24` was filled from an `r24` ring slot the 2400 Bd filter does not write
until twenty samples later, so the NXDN gate was comparing sync patterns against uninitialised noise. Guarding
it out with POCSAG would put that defect back.

Measured, with `bash dsp/hook/build.sh`:

| build | `.text` | FVDDR used | FVDDR free | links |
| --- | --- | --- | --- | --- |
| before POCSAG (76fc873) | 0x3AA00 | 0x79DC3 | 0x51D = 1,309 B | yes |
| HEAD, `FV_POCSAG` 0 (shipped) | 0x3AA20 | 0x79DE3 | 0x4FD = 1,277 B | yes |
| HEAD, forced `-DFV_POCSAG=1` | 0x3BF60 | — | — | **no** |

The forced-on build fails exactly as the coordinator reported: `placement with alignment fails for section
".const" size 0x3e73`, against a 0x23D4 maximum hole. The 32-byte `.text` difference from the pre-POCSAG
baseline is `DV_R24_LAG` plus the `nosync` hoist and the `DV__ERRS` macro, all of which stay. `.far` is
0x35FCC in both linking builds, i.e. the whole 2,472-byte structure growth comes back. On the host,
`sizeof(struct dv_rx)` is 44,464 with POCSAG and 41,992 without — byte-identical to the pre-POCSAG figure.

So the receiver costs the shipped image **nothing**, and the only thing standing between it and the radio is
1,277 bytes of FVDDR. When that region gets room, flipping the DSP default to 1 is the whole change.
