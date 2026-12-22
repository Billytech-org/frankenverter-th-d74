# Dual receive: the bytes say no, and something else says no first

Written 2026-12-15. `docs/COMPARISON.md` lists dual D-STAR receive as a gap where OpenD74 leads — "both bands at
once, as the TH-D75" — and `docs/BUDGET.md` rated it **likely** on the ARM. This file is the costing, and it
changes that rating in two directions at once.

## 1. The blocker that comes before the arithmetic

**The stock firmware permits DV on exactly one band at a time.** This is measured, not assumed — journey ch35:289:
*"With band A in DV, band B skipped DV (step 8): only one band can be in DV at a time [P]"*. Our own ARM patch
already detects and narrates it: `arm/patch/fv_picker.c:271-277`, `fv_mode_b_holds()` → `"FRANK: DV is on band B"`,
hung on the key press because the stock validator at `0xC0011950` rejects it before its handler runs.

`fv_hook_rx` replaces `0x118077E0`, which the band receive chain calls **only for a band whose mode byte is 2
(DV)**. So:

> **`fv_stat.blocks_b` is structurally zero whenever Frank is receiving.** With band A in DV, band B cannot be in
> DV, so our hook is never called for band B. With band B in DV, band A cannot be, so Frank gets nothing. The two
> are mutually exclusive by construction.

Band B's samples *do* already reach our hook and are counted (`dsp/hook/fv_hook.c:418-435`, `fv_stat.blocks[1]`)
and then discarded — the plumbing is free. It is the DV mode rule, not the plumbing, that makes the counter zero.

**Any dual receive, even detect-only, requires lifting that rule first — and that is ARM work costing no FVDDR
at all.**

## 2. The arithmetic, re-measured

`build/hook/fv_hook.map`, build of 2026-12-14 22:04: `FVDDR c2025aa0 0007a2e0 00079e43 0000049d` — 500,448
total, 499,267 used, 1,181 free. The **contiguous** hole is smaller: `.fardata` ends at `0xC209F8E8` and the
region must end at `0xC209FD80`, so the usable gap is `0x498` = **1,176 bytes**.

Struct sizes on the C674x at the shipped flags (`-mv6740 --abi=eabi --c99 --mem_model:data=far`, `FV_POCSAG=0`),
from a size probe compiled against a `git archive HEAD` extraction rather than the live tree:

| | bytes | against a 1,176-byte hole |
|---|---|---|
| `struct dv_rx` | **41,584** | 35x over — deficit 40,408 |
| `struct dv_front` (front end alone) | **16,988** | 14x over |
| `struct dv_mrx` (**one** mode, no front end, no capture) | **1,672** | **already does not fit** |
| `struct fv_engine` | 140,456 | — |

The probe is trustworthy because 140,456 = `0x224A8`, byte-exact with the map's `fv_hook.obj (.far:E)`.

Best-case headroom recovery from `docs/BUDGET.md`'s ranked list was put at ~8-10 KB, and that was the
`fv_wstack` trim which BUDGET rightly forbade guessing at. It has since been **measured and taken** (2026-12-17):
the deepest use over all five modes, received and transmitted, is 10,060 bytes, and the stack went 16,384 ->
13,312 for **3,072 bytes** - a third of the optimistic estimate, and the honest number. So this file's
conclusion hardens rather than softens: the stack was never going to fund a second receiver.

What might is BUDGET item 3, now re-costed there: `struct fv_engine`'s receive half (81,920 B) and transmit half
(56,234 B) never coexist, so a union would recover about **56 KB**. That is the only item left on the list whose
size is in the right order of magnitude - and a second *receiver* is precisely the feature that would stop the
two halves being exclusive, so it cannot spend that saving and be funded by it at the same time.

`struct dv_rx` is **not** multi-band: one `dv_front`, one `dv_mrx[5]`, one set of R4 hard-bit registers, one set
of capture buffers, one D-STAR detector, one `bits[1728]`/`soft[1728]` scratch, and no band index anywhere.
`fv_rx_f32` takes the engine, not a band; the band is selected upstream by object identity in `fv_hook_rx`.

## 3. Why "share one receiver between the bands" does not work either

Considered and rejected on three independent grounds, the first of which is fatal on its own:

1. **It is circular.** The thing that tells you band A has a call *is* the `dv_rx`. Point it at band B and you are
   blind on band A — the exact event dual receive exists to prevent.
2. **The per-stream state is a flywheel.** `locked`, `t_expect`, `t_pred`, `drift` and the 2048-sample `r48`/`r24`
   rings are aligned to one absolute sample clock. Interleaving two bands destroys both, and duty-cycled
   alternation would fragment every call the way m46's mid-call entry failure already fragments DMR.
3. Moot anyway, under the mutual-exclusion rule in section 1.

## 4. What to actually do, in tiers

**Tier 0 — stock D-STAR on both bands. ARM only, 0 DSP bytes. This is the real `COMPARISON.md` row.** The thing
OpenD74 does is *stock D-STAR* on two bands, not Frank modes on two bands. Lifting the one-band rule so the
stock DV receiver runs on band B while band A is in DV costs a few hundred bytes of a 1,099,396-byte patch
region. That is the honest reading of BUDGET's "ARM — mode gating per band".

**It is not a config flip, and it must be probed before a line is written:**

* Force band B to DV with band A in DV and confirm `fv_stat.blocks_b` starts counting at ~2000/s.
* Confirm the stock GMSK/D-STAR state really is **per band** and not just the band chain's wrapper. ch15's "one
  instance per band" is inferred from per-band chain state, not from disassembling `0x11805240` / `0x11807AE0`
  for globals.
* **Find out what the rule exists to protect.** Downstream there is one AMBE decode command queue, **one**
  vocoder output voice ring (`0x80007228`, 9 x 324 B, read via `0x8000A620`), and one D-STAR call screen on the
  ARM. If the rule is there because something singular sits behind it, forcing both bands into DV breaks both.
  **This is the risk, and it is a research question worth one emulator session.**

**Tier 1 — Frank detect-and-announce on band B. Does not fit, and would be dead code until Tier 0 lands.** Floor
estimate ~640 bytes of `.far` (band-B filter history 516, slicer 8, hard-bit registers and phases 68, per-mode
last-hit ~40) plus 400-1,200 bytes of new `.text` — so 1,050-1,850 against 1,176. At best it consumes the entire
remaining region, and it would spend exactly the headroom the NXDN-1 SACCH-NS fix needs. The one free part:
**announcing to the ARM costs nothing** — `FVPUB` is 128 bytes with `struct fvp_pub` at 32, so 96 are unused and
the struct already carries `rsv1`/`rsv2`. (A new `fv_stat` word remains impossible: `.fvstat` is 96 words with
`fv_pub` pinned directly above.)

**Tier 2 — full Frank dual decode. 41,584 bytes. No.**

## 5. Corrections this exercise produced

* `docs/BUDGET.md`'s `.far` note said `struct dv_rx` is 44,464. That is the **host** figure with POCSAG compiled
  **in** — the one configuration the radio image never has. The shipped DSP figure is 41,584.
* `docs/BUDGET.md`'s "the DSP already runs the front end for two bands" is true of **Kenwood's** front end and
  false of **Frank's**. That conflation is what produced the "likely" rating this file withdraws.
* Free space (1,181) and usable contiguous hole (1,176) are different numbers; quote the second when asking
  whether something fits.
* BUDGET's `fv_wstack` item implied no measurement exists. A partial one did — `docs/PLAN.md` §E2's per-mode
  `fv_work` high-water table, receive paths only — and a full one was taken on 2026-12-17 over all five modes
  in both directions. The partial table was low by about a third; the static call-graph figure was low too, by
  372 bytes. Both were cited as cautions and both turned out to understate, which is the argument for measuring
  rather than for picking the most pessimistic estimate available.

## 6. The probe, run 2026-12-15 (`tests/emu/b_dualrx.py`)

Section 4 priced the Tier 0 question at "one emulator session". It took three, and the session's real output is
a correction to that estimate. What it measured:

**The rule is enforced by omission, and it was watched working in both directions.** The same script, one
variable apart:

| Band A | Band B's [MODE] cycle | |
|---|---|---|
| **DV** | FM -> **AM** -> LSB | DV is simply not in the list — no message, no beep, no refusal |
| **FM** | FM -> **DV** | the same press, on the same band, one lap later |

That band B skips DV was already measured (ch35:289); what is new is the other half - with band A *not* in DV,
band B's first press takes it - observed in the same script, so the two screenshots differ in one thing. The
mechanism was already known from the patch side: `kw_mode_ok` (`0xC0011950`) checks "band B not in DV or DR,
and the frequency range allows DV", and `arm/patch/fv_picker.c:314` already calls it before offering a mode.

**`type <band> cmd 0xa7` with payload `b8 0b` (3000) accompanies a band entering DV.** Measured three times,
on whichever band took DV: `type 4 cmd 0xa7` when band A did (runs 1 and 2), `type 5 cmd 0xa7` when band B did
(run 3), and absent from every mode change that was not into DV (FM->AM, AM->LSB). `docs/ROUTES.md` already
records type 4 / type 5 as band A / band B; this adds that the DSP reports a DV entry per band, and that the
`type 0 cmd 0x92` status reply's first byte is the band index (`00 03` band A, `01 03` band B).

**The IC730 tap is not neutral to the mode.** With `qom-set /machine/ic730 tap 0x33` issued at power-on, band
A's [MODE] press did not reach DV at all; without it, the same press reached DV twice out of twice. Set just
before the call instead (run 2), it *took DV away from band A* mid-session - the log carries the `type 4 0x00`
/ `0x01` channel change that did it. One variable, three runs, consistent; the cause is not established, and
`kw_mode_ok`'s frequency-range check is the obvious suspect.

**What the probe did NOT answer, and cannot.** Whether the singular resources downstream - the AMBE decode
command queue, the vocoder output voice ring at `0x80007228`, the one D-STAR call screen - are what the rule
protects. Three runs played a real D-STAR call and the ring never moved, and that result means nothing in all
three: the call goes into AXR0 slot 0, band A's detector, and in every run band A was in FM by the time it
played. A band in FM is not a receiver that was listening.

**So Tier 0's probe is not one emulator session. It is a patched build**, and that is the correction this
section exists for. The condition the question is about - both bands in DV at once - **cannot be produced from
the stock user interface at all**, because the mode is not offered. Reaching it means bypassing `kw_mode_ok`
for one press, which is a code change (small: our patch already calls that validator and could ignore its
answer under a build flag), and only then can anything downstream be watched. Nothing about that is risky in
the emulator; it is simply not free, and section 4's estimate said it was.

### 6.1 What that patched build would be, concretely

Measured the same day, so the next person does not have to find it again. The validator `0xC0011950` is called
from exactly **two** sites in V1.11's firmware segment (scanned for Thumb BLs with `tools/armhook.py`'s own
decoder, so the answer is in the same terms the hook manifest uses):

| Site | The two halfwords after the BL | Reading |
|---|---|---|
| `0xC001102C` | `0028 10d1` = `CMP r0,#0` / `BNE` | preceded by `LDRB r0,[r4,#1]`, `MOVS r1,#7` — a literal mode |
| `0xC008D8D8` | `0028 1dd1` = `CMP r0,#0` / `BNE` | preceded by register moves — band and mode both variable |

Both test the result the same way: **0 means allowed.** So the experiment is **two `bl` hooks** in
`arm/patch/hooks.json` pointing at a function that returns 0, behind a build flag that is off by default — our
own `kw_mode_ok` call in `fv_picker.c` is a direct call from patch space and is not affected by hooking these
two sites, so the patch keeps its own honest answer while the stock UI stops refusing.

**That image is for the emulator and nothing else.** It deliberately defeats a rule the radio's own firmware
enforces, and what it is for is finding out what breaks.

Screenshots `ch44_dualrx_*`; the probe prints every mailbox line it bases a claim on.
