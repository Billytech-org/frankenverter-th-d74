# Where the next feature goes: the DSP is full, the ARM is not

Written 2026-12-14, after the trim and POCSAG landed in parallel and together broke the DSP link. The point of
this file is that the question *"can we add X"* has a different answer depending on which processor X lands on,
and the answer is not obvious from the feature description.

## The two regions, measured

| | Region | Total | Used | Free | Full |
|---|---|---|---|---|---|
| **DSP** (C674x), plain build | `FVDDR` `0xC2025AA0`–`0xC209FD80` | 500,448 | 499,011 | **1,437** | **99.71 %** |
| **DSP** (C674x), **CW build** | the same region | 500,448 | 500,239 | **209** | **99.96 %** |
| **ARM** (ARM926EJ-S) | patch `0xC016E000`–`0xC027FF00` | 1,122,048 | 40,504 | **1,081,544** | **3.6 %** |

All three rows re-measured 2026-12-16 from a fresh link, not from a map on disk - `build/hook/fv_hook.map`
`unused 0x59D`, `build/hook-cw/fv_hook.map` `unused 0xD1`, `armbuild` `code 0x9E38`. The 1,181 this table used
to show was the committed map's figure and the tree had moved under it; see the note at the end of this file
on why a map on disk is not a measurement.

> **2026-12-19, caller ID step (d): the owner's image is 433,536 bytes of ARM (`0x69D80`, 38.6 %), up from 47,528
> (`0xB9A8`, after step c).** 385,464 of it is the US call sign table (`docs/CALLERID.md` §6.1), 412 the code; the
> emulator and test builds carry the 1,344-byte fixture table instead (`0xC108`). DSP `FVDDR` free after step (d):
> **2,645** plain, **1,865** CW receiver build (was 3,197 / 2,417). The table at the top predates both.

> **2026-12-19, WIRES-X v1 (`docs/WIRESX.md` "Built"): DSP `FVDDR` free 1,865 -> 1,081 (CW receiver build) and
> 2,645 -> 3,861 (plain)** - the plain build shrank because of the inlining pins that keep the CW build in bounds
> (`docs/LESSONS.md`). ARM: owner's image 0x6AD38 -> 0x6CE4C (+8,468), and `.fvhdr` grows to 0x880 (the TX block at
> 0xC016E200, the RX ring at 0xC016E600).

> **2026-12-16: the ARM is 40,504 bytes (`0x9E38`), up from 22,652** - 39,152 earlier the same day, before the stock TX line's correction and the S meter (`fv_sd_stock` and `fv_txid_set`, +1,352); 36,860 before the microSD QSO writer (`arm/patch/fv_sd.c`, +2,292); and 36,680 before the stuck-mark watchdog and the `stuck` field on `FK C`. The CW receiver, the contact log, the
> Menu 170 handoff, the on-screen CW line and its 5 x 7 font have all landed since that figure was written.
> At 3.3 % the conclusion this file exists to state is unchanged and is getting stronger, not weaker: **the
> DSP is full and the ARM is empty.** The screen line cost **zero DSP bytes** - it draws text the ARM already
> had. Any feature that can be phrased as "decide on the ARM, and let the DSP keep doing what it does" has a
> megabyte to live in; any feature that needs a sample has 209 bytes.

**Two corrections, 2026-12-15, both found while costing dual receive:**

* **`struct dv_rx` is 41,584 bytes on the DSP, not 44,464.** 44,464 is the *host* `sizeof` with POCSAG compiled
  **in** - the one configuration the radio image never has (`docs/POCSAG.md:255` gives the host pair
  44,464 / 41,992). Measured with a size probe at the shipped flags (`-mv6740 --abi=eabi --c99
  --mem_model:data=far`, `FV_POCSAG=0`), validated because the same probe gives `struct fv_engine` = 140,456 =
  `0x224A8`, byte-exact with this map's `fv_hook.obj (.far:E)`.
* **The free space and the usable hole are different numbers.** FVDDR reports 1,181 unused, but `.fardata` ends
  at `0xC209F8E8` and the region must end at `0xC209FD80`, so the one **contiguous** gap is `0x498` = **1,176
  bytes**; the other 5 are inter-section alignment slivers. Quote 1,176 when asking whether something fits -
  and remember POCSAG showed `.const` placement can fail while the region still reports room.

DSP free space re-read from `build/hook/fv_hook.map` on 2026-12-15 (build of 2026-12-14 22:04): `FVDDR`
reports `used 00079e43, unused 0000049d` — **1,181 bytes**, not the 9,176 first written here. The earlier
figure was taken before the last link. Always re-read the map; do not quote this table from memory.

**And then rebuild, because that map is not HEAD.** A fresh link of HEAD's sources on 2026-12-15 reports
`used 00079d83, unused 0000055d` = **1,373 bytes** — 192 more than the committed map. With the NXDN-1 fix in,
1,277. See "The NXDN-1 fix cost 96 bytes" below; the figure to use depends on which of those three states the
next build starts from, and only a build answers it.

> **2026-12-15, after the CW receiver and the Menu 170 handoff: `FVDDR` reports `unused 0xD1` — 209 bytes.**
> The detector took 852 of the 1,272 and the filter handoff a further 320, leaving 105. **104 of those 320 were
> recovered** by giving `cw_tone_set` a single call site: it is an inline that zeroes a 32-entry ring, and at
> `--opt_for_speed=5` a second caller means a second fully unrolled copy. The other ~216 bytes are the filter
> function, the coefficient copy and the struct, and have not been attributed.
>
> **Two things were tried that did not work, recorded so nobody pays for them twice.** `--opt_for_speed=0` plus
> `FUNC_CANNOT_INLINE` on the CW idle work — the trick that rescued `fv__tx_hdr` — made the module *bigger*:
> 105 free became 21 and `.far` would not place at all. It removes no duplication and adds a call frame. The
> trick suits a function with several large callees, not a small one with a single call site.
>
> **Treat FVDDR as full.** 209 bytes is not room for a feature. And measure the map either side of any change:
> the three numbers in this entry came from three builds, and the two guesses made between them were both
> wrong — what actually explained the cost was counting how many times an inline was expanded, which took one
> grep.

> **2026-12-16, CW transmit: +1,200 bytes against 209 free — it does not fit, and the economies do not help.**
> Measured over five link cycles (`docs/CW.md` §5.5a). The shared ARM -> DSP element line is 40 bytes and
> placed first time in its own fixed region; the cost is the keyer code around it. Compiling out `CW_KEY_TONE`
> saved **nothing** and `#pragma UNROLL(1)` on the three fill loops saved **32 bytes**, so neither the float
> resonator nor the compiler's unrolling is where it goes. Where it does go is not established.
>
> **And a measurement rule that cost two of those five cycles: a failed link's map is not a measurement.**
> When `.const` cannot be placed the linker stops, so `used` omits that section and whatever would have
> followed it, and any delta computed from it is fiction. Size a change that does not fit by making the link
> *succeed* - enlarge `FVDDR`, move `FVSTAT` and `FVPUB` out of its way, read `used`, discard the image.
> `dsp/hook/build.sh` refuses to package the result because it checks `fv_stat` is still at `0xC209FD80`,
> which is exactly what makes the trick safe.
>
> **Fragmentation, again.** The first attempt let the linker place ~150 bytes of new state wherever it liked
> and the link failed on `.const` - a 16 KB section that had itself got 149 bytes *smaller*. The free space
> and the usable hole are different numbers; this is the second time that has bitten.

**The contiguous hole in that state is 1,272, and that is the number CW was sized against.** `.fardata` ends at
`0xC209F888` and `FVDDR` must end at `0xC209FD80`, so the one usable gap is `0x4F8` = **1,272 bytes**; the
1,277 above is the region's total unused, 5 bytes of which are an alignment sliver nothing can be placed in.
CW's two sample loops and their state are **976 of those 1,272** (`docs/CW.md` §5.4), which is the first time
anything has been sized against this hole and found to fit.

DSP breakdown, from `build/hook/fv_hook.map`:

| Section | Bytes | Note |
|---|---|---|
| `.text` | 245,600 | code |
| `.far` | 223,588 | uninitialised buffers; `struct dv_rx` is **41,584** on the DSP (see below) |
| `.fvstack` | 18,432 | three stacks: `fv_cstack` 2,048 + `fv_stack` 3,072 + `fv_wstack` 13,312 (16,384 until it was measured, 2026-12-17: item 1 below) |
| `.const` | 16,003 | tables |
| `.switch` + `.fardata` | 260 | |

Two further hard limits, both already at the wall and neither in the table above:
* **`.fvstat` is 0x180 bytes = 96 words and cannot grow** — `fv_pub` is pinned at `0xC209FF00` in its own 128-byte
  L2 line. A 97th word fails the TI link. `tests/test_statlayout.py` enforces it.
* `FVDDR` must end at `0xC209FD80` because `.fvstat` starts there at a fixed address the ARM's `FK` command reads.

## What this means for the feature list

Sort every proposed feature by *which processor does the work*, before estimating anything else.

| Feature | Lands on | Fits today? |
|---|---|---|
| Caller ID on screen | **ARM** — display + SD lookup | the budget, yes; **the work, no** — see below |
| Caller-ID country **flags** | **ARM**, 3,307 B of table and glyphs | **yes** — measured, 0.30 % |
| Boot logo | **IMAGE_DATA segment**, separate from both | **done** — picture 592 of a self-describing PNG bank, 999 B written into its existing 31,744 B slot, zero DSP and zero ARM bytes. `docs/BOOTLOGO.md` |
| Trim menu item | **ARM** | **yes** |
| Dual D-STAR receive | **ARM** — mode gating per band | **see `docs/DUALRX.md`.** *Stock D-STAR* on two bands: plausible, ARM-only, 0 DSP bytes. *Frank* modes on two bands: **no** — a second receiver is 41,584 bytes against a 1,176-byte hole. The claim below that "the DSP already runs the front end for two bands" was true of **Kenwood's** front end and false of **Frank's**, which is one `struct dv_front` inside one `struct dv_rx` inside one `struct fv_engine`; that conflation is what produced the "likely". |
| Channel management | **host** (Franken-Suite) | **yes**, costs the radio nothing |
| Web patcher | **host/browser** | **yes** |
| **POCSAG receive** | **DSP** — +5,472 `.text`, +2,472 struct | **no — this is what broke the link** |
| **NXDN-1 fix** (SACCH-NS) | **DSP**, **+96 bytes of `.text`, measured 2026-12-15** | **yes — done.** See below |
| Per-mode TX trim | **DSP**, small | only after headroom is recovered |

**So of everything on the current wish list, only POCSAG and the NXDN-1 fix are actually constrained.** The
features that sound heaviest — caller ID with flags, a boot logo, dual receive, the whole desktop suite — are
ARM-side or host-side, where there is a megabyte spare.

**Read that as a statement about where NEW features land, not about where this project's work lives.** It is not:
FrankenVerter is DSP code. All five modes — demodulation, FEC, the vocoders, modulation — run on the C674x, and
the DSP module's `.text` is **240,768 bytes against the ARM patch's 23,668**, better than ten to one, from five
times the source. The ARM patch never sees a sample. `docs/ARCHITECTURE.md` states the split properly; this table
is a budget, and a budget for furniture is a misleading place to learn what a building is. That is worth knowing before anyone optimises a DSP loop
to make room for a flag bitmap.

### The NXDN-1 fix cost 96 bytes, measured against a baseline built the same way (2026-12-15)

`docs/HEADERS.md` §5. The change is `franken/dv_nxdn.h`, `franken/dv_tx.h` and two lines of `franken/dv_rx.h`.
Measured the way rule 4 of `CLAUDE.md` says a DSP number has to be — **against the previous source built the same
way**, not against a map on disk, because the map on disk was not built from the same sources:

| build | `FVDDR used` | free | `.text` |
|---|---|---|---|
| `build/hook/fv_hook.map` as committed (2026-12-14 22:04) | `0x79E43` | 1,181 | — |
| HEAD's `franken/`, rebuilt 2026-12-15 | `0x79D83` | **1,373** | `0x3A9C0` |
| with the NXDN-1 fix | `0x79DE3` | **1,277** | `0x3AA20` |

**+0x60 = 96 bytes, all of it `.text`;** `.const`, `.far`, `.switch`, `.fardata`, `.fvstack` and `.fvstat` are
byte-for-byte unchanged. Against the committed map's baseline instead, the same 96 bytes would leave **1,085**.

Two things worth keeping from taking that measurement:

* **The committed map was 192 bytes heavier than a rebuild of HEAD**, so quoting it as the baseline for a delta
  would have reported the fix as a 96-byte *saving*. A map on disk is a measurement of whatever was in the tree
  when somebody last linked, which is not necessarily what is committed now. Build both ends.
* Both builds were made **into scratch output directories, with `build/hook/` left exactly as found**, because the
  coordinator owns that directory and two agents growing the DSP in parallel is what broke the link in the first
  place. `sed -e 's|^cd "$(dirname.*|:|' -e 's|^B=build/hook;|B=build/scratch;|' dsp/hook/build.sh` run from the
  repo root does it, and the script's own assertions still fire.

### Correction, 2026-12-14: a budget is not a schedule

This file used to say caller ID fits "**yes**, trivially". The budget part was right and is now measured
(`docs/CALLERID.md` §6): the lookup is **1,408 bytes** of ARM code, the whole country and glyph set is **3,307**,
a block buffer is 512, and a resident block index for 250,000 records is 3,907 at stride 16 or 62,500 at stride 1
— **0.83 % of the patch region at stride 16, 6.2 % at stride 1**. Nothing about it is tight.

What is not trivial is that **the stock firmware's filesystem layer has never been reverse-engineered**. The
MMC/SD controller is fully modelled, the Menu 800–813 import/export *dispatch* is located (`0xC0139A2C`,
`0xC00B60EE`, `0xC00B6254`), and the trail then stops at a message posted to task 18, whose file code nobody has
disassembled. There is no known address for mount, open-by-path, read, or a raw block read. So there is a
megabyte spare and, today, no way to fill it from a card. `docs/CALLERID.md` §3 has the three routes out, one of
which needs no new RE at all.

**The lesson for this table: "which processor" answers *can it fit*, not *can it be done*.** A feature can be
free in bytes and blocked on a function nobody has found. Both columns matter and this file only had one.

## Recovering DSP headroom, in order of soundness

1. ~~**Right-size `fv_wstack` (16,384 bytes, 76 % of the stack allocation).**~~ **DONE 2026-12-17: 16,384 ->
   13,312, which freed 3,072 bytes.** It was measured, not guessed, by the method this entry used to prescribe.

   **How.** `fv_idle` already fills the unused part of both its stacks with `FV_PAINT` at init, so nothing had
   to be added to the DSP. `tests/emu/b_audio.py` now reads the high-water back after every mode
   (`Radio.dsp_wmark`), and that test is the deepest exercise the radio gets: all five Frank modes, each one
   received from its own real modulation *and* transmitted through the vocoder, in a single boot, with the
   marks never repainted so the figures accumulate.

   | after | `fv_wstack` used of 16,384 | `fv_stack` used of 3,072 |
   | --- | --- | --- |
   | DMR | 9,788 | 1,368 |
   | P25 | 9,788 | 1,368 |
   | NXDN | 9,788 | 1,368 |
   | YSF | 9,788 | 1,368 |
   | M17 | **10,060** | 1,368 |

   **Verified after the cut, on the 13,312-byte stack and the image that now carries `dv__call_ok`:** the same
   five-mode run reports the same deepest figure, 10,060, with 3,252 bytes untouched - DMR/P25/NXDN/YSF at 9,972
   and M17 again 88 past them. All five modes still receive, transmit and decode back with no breaks; the one
   failing check is P25's pre-existing `mod_starve 12` (`docs/VERIFY_20261216.md`). The depth did not move when
   the stack shrank, which is what a measurement that found the real high-water should do.

   **Why 13,312 and not less.** 10,060 is the deepest use ever recorded; 13,312 leaves 3,252 bytes, 32 %, above
   it. Nothing else runs on this stack - `fv_idle_entry` switches SP to `fv_wstack_top` and `fv_idle` calls
   `fv_work` and the codecs - so the exercise above covers *every* path on it. Two things that might look like
   gaps are not: the CW tone detector runs in `fv_hook_conv`, which `fv_entry.asm` puts on `fv_cstack`, and
   stock firmware (`fv_orig_gmsk`) runs on `fv_stack`. POCSAG is compiled out (item 2).

   **What the static analysis was worth.** `ofd6x --call_graph` gave 9,688 bytes for the deepest chain
   closed-world (`docs/LESSONS.md`, 2026-12-14). **The radio went 372 bytes past it** - and past it on DMR,
   before the M17 decode chain the analyser had named as the deepest ran at all. It was never a bound, for the
   reasons that entry gives: eighteen `makes_indirect_call` edges, five undefined symbols, and the
   `fv_work -> fv__mod_fill -> fv_work` cycle cut at zero iterations. Anyone tempted to cut further on a tool
   figure should read that number again.

   **`fv_stack` (3,072 B) was NOT cut, and must not be.** It measures 1,368 used with 1,704 untouched, which
   looks like the same opportunity. It is not: `fv_orig_gmsk` - Kenwood's own receiver - runs on it, and stock
   firmware has no DWARF, no frame size and no callees. There is no way to measure what it needs, only what it
   happened to use. `fv_cstack` (2,048 B) is unmeasured for a different reason: it carries the converter Swi,
   which runs on every EDMA audio buffer, so there is no idle moment in which a test could paint it.

   **The partial measurement this entry used to cite** - `docs/PLAN.md` SSE2's per-mode `fv_work` high-water of
   DMR 2.8 / P25 4.6 / NXDN 8.2 / YSF 6.0 / M17 6.5 KB - was receive-only and is superseded. Note that it was
   also *low* by a third against the whole-path figure, which is the same lesson again.

   **Re-measure before changing this again**, and re-measure after anything that deepens a decode path. A DSP
   stack overflow in an interrupt context is catastrophic and may not show up in any test. The size now lives in
   exactly one place, `FV_WSTACK_SIZE` in `dsp/hook/fv_entry.asm`: `fv_hook.c` takes the end from the
   assembler's `fv_wstack_top` symbol, and `Radio.dsp_stack_sizes` parses the `.set` out of the source, so a
   change cannot leave either the firmware or the test reporting the old geometry. It used to be written twice -
   `extern uint32_t fv_wstack[4096]`, indexed by `fv_idle_prep` to set the Idle task's `stackSize` - and
   re-sizing the asm alone would have handed SYS/BIOS a bound that did not match where SP actually goes.

2. ~~**Compile POCSAG out of the radio image.**~~ **ALREADY DONE, and this entry was stale.** `franken/dv_fsk.h`
   defaults `FV_POCSAG` to 0 under `__TI_COMPILER_VERSION__`, so the DSP module has been built without POCSAG
   since that default landed. Every free-space figure in this file is *already* net of it. Checked 2026-12-17
   while looking for 212 bytes; finding a spent recovery listed as "the immediate fix" cost half an hour.
3. **Share receive buffers with transmit-only state. Now the largest remaining item by far.** `.far:E` - the one
   `struct fv_engine` - is **140,456 bytes**, 63 % of `.far` and 28 % of everything in FVDDR. Measured on the
   host (`sizeof`), its two halves are:

   | receive-only | bytes | | transmit-only | bytes |
   | --- | --- | --- | --- | --- |
   | `dv_rx rx` | 44,464 | | `fv_ring24k mod24` | 32,776 |
   | `fv_ring8k in24` | 16,392 | | `fv_ring8k mic` | 16,392 |
   | `fv_ring8k spk` | 16,392 | | `fv_vframe tq[32]` | 4,672 |
   | `fv_vframe vq[32]` | 4,672 | | `dv_tx` + `dv_mod` + `dv_txframe` | 2,394 |
   | **total** | **81,920** | | **total** | **56,234** |

   `fv_hook_rx` already treats the two as mutually exclusive - it does not even queue receive samples while
   `E.tx_state != FV_TX_IDLE`, "the samples are worthless (the radio is not listening)" - so a union would in
   principle recover the smaller of the two, about **56 KB**, or eighteen times what right-sizing the stack
   gave. The identity state (`heard`, `lock`, `route`) is outside both halves and would be untouched.

   **Not attempted, and not to be attempted casually.** The question that decides it is whether `spk` may still
   hold undrained received audio at key-up, and what the radio should do with it; `spk_ext` is 1 on the DSP, so
   the FIFO is handed to Kenwood's own 8 kHz voice path rather than drained by `fv_rx`. That wants its own
   design note, not an opportunistic `union`.
4. **`.const` table review.** 16,003 bytes of tables; some are per-mode and only one mode is ever active.

### 2026-12-17: free space is not the number that decides it — the HOLE is

A 64-byte receive-side fix (`dv__call_ok`, `franken/dv_rx.h`) linked into the plain build with 1,117 bytes left
and **would not link into the CW build, which had 113 free**. 64 < 113, and it still failed:

    placement with alignment fails for section ".switch" size 0xd4
    FVDDR  size: 0x7a2e0   unused: 0x5   max hole: 0x4

`.switch` is 212 bytes and in the baseline link it sits in a hole that *any* growth destroys. Four
formulations were measured — readable, unsigned-range, branchless, and `#pragma UNROLL(1)` — and every one
reported the identical `unused: 0x5`. A probe function whose body was `return s[0] != 0;` linked at exactly
the baseline figure, so the CALL costs nothing; the body is what cannot be placed.

**So do not reason from `unused`.** A feature that is smaller than the free space can still fail to link, and
the error names a section that has nothing to do with the change. Read `max hole` as well, and when a link
fails on a section you did not touch, that is what happened.

## The lesson this file exists for

Two agents each added a feature that linked fine on its own. Neither could see the other's growth, and the region
had 9.5 KB of hole. **Before adding anything to the DSP, read the `used`/`unused` line of
`build/hook/fv_hook.map` and state the cost in the commit message.** The map already tells the truth; nobody was
reading it.
