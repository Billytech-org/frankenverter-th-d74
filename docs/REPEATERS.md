<!-- SPDX-License-Identifier: LicenseRef-BICAT-Proprietary   (c) 2026 Billy G. Alexander -->

# Frank Mode on real repeaters: what limits it

**TH-D74 · FrankenVerter · written 2026-12-23 (branch `repeaters`), from the code, the docs and the hotspot
measurements. Nothing in this file has been keyed through a real repeater.**

Every on-air result so far came through one simplex MMDVM hotspot (WPSD, `Duplex=0`). A hotspot can be
bent to meet the radio (`RXOffset`), listens on one slot, and has no other users. A repeater does none of that.

Verdicts:

| Verdict | Meaning |
|---|---|
| **proven** | measured on the air (against the hotspot) |
| **from code** | read from the source or a host run of it; not seen on the air |
| **host-tested only** | covered by a host test; never on the air |
| **unknown** | nobody has measured it; says what would |
| **background** | a public standard or general repeater fact, not checked here |

Example ids in this file are placeholders: call sign `N0PFXX`, DMR id `3199999`, talkgroup `3199999`.

---

## 1. Summary

| # | Limit | Verdict | Effect on a repeater |
|---|---|---|---|
| 1 | Transmit frequency error (−1,355 Hz at 446.55 MHz against the hotspot) | **proven** (hotspot) | DMR, P25, NXDN likely not decoded at all; YSF unknown. **The biggest limit.** |
| 2 | One talkgroup per channel (UR) | **from code** | as owner said; plus the `TG` prefix only holds 6 digits |
| 3 | Heard 7-digit talkgroup is cut to 6 digits in the call's UR | **from code** (host run) | replying from RX History goes to the wrong talkgroup |
| 4 | One DMR id (650); P25 has its own (660, falls back to 650); NXDN separate (670) | **from code** | owner's point 2 needs a small correction (P25) |
| 5 | Carrier held through the other DMR slot | **from code** + design | blocks the other slot while PTT is held |
| 6 | DMR slot timing from the downlink | **host-tested only** | first burst may land in the wrong place; `dmr_tx_adj` unmeasured |
| 7 | No repeater wake-up handling (idle / hibernating repeater) | **from code** | first key-up on an idle repeater has no slot timing at all |
| 8 | Receive follows one slot, no colour-code / slot filter | **from code** | on a busy repeater you hear whichever slot locked first |
| 9 | No talk permit, no busy check, no hearing while transmitting | **from code** | Frank keys over a busy slot without warning |
| 10 | Duty cycle 100 % carrier on DMR | **proven** (modulation duty) | twice the heat and battery of a real DMR radio |
| 11 | P25 phase 1 only | **from code** | no phase 2 (TDMA) repeaters |
| 12 | NXDN48 only (4800 bit/s, 6.25 kHz) | **from code** | no NXDN96 repeaters |
| 13 | YSF transmits V/D mode 2 (DN) only; receive plays V/D 1 and 2, not VW | **from code** | DN repeaters fine in principle; VW traffic is silent |
| 14 | Start gap (~360–400 ms) and end hold (~312 ms carrier, P25 up to 0.65 s) | **proven** (hotspot) | adds to every over; P25 loses up to 0.16 s at the end |
| 15 | Repeater split | **from code** (stock path) | stock Shift/Offset; no Frank-specific change found |
| 16 | M17 repeaters | **unknown** | transmit proven to the hotspot; receive never seen |
| 17 | Wires-X on a real Yaesu node | **unknown** | v1 was built for the hotspot's YSFGateway only |

---

## 2. The owner's three points

### 2.1 One talkgroup per channel — confirmed, with one correction

The destination rides in the channel's **UR** field, 8 characters (`src/fv_route.h:1-14`, parser
`fv_route_ur`, `src/fv_route.h:91-100`). So one channel = one talkgroup. Two talkgroups on one repeater = two
channels, as in most DMR codeplugs. **Verdict: from code.**

What fits in UR (parser, `src/fv_route.h:97-99`; checked with a host run of the same header):

| UR written | Read as | Fits? |
|---|---|---|
| `TG91` .. `TG999999` | group, up to 6 digits | yes |
| `TG3199999` | — | **no**: 9 characters |
| `3199999` (plain number) | group | yes: a plain number is a group, up to 8 digits |
| `P3199999` | private call, 7 digits | yes |
| `P` + 8 digits | — | no: 9 characters; there is no 8-digit private call |

So **7-digit talkgroups work only as a plain number** (`3199999`), not with the `TG` prefix.

Other ways to change talkgroup without a second channel: Menu 651 (DMR), 662 (P25), 672 (NXDN), and the
destination list (F + [\*MHz], `docs/DESTINATIONS.md`). A channel with UR `CQCQCQ` replies to the last group heard
(`src/fv_engine.h:352-386`). On images up to `PFX_SPLASH` a front-panel pick writes UR = `CQCQCQ`, so a
Memory-In channel has no talkgroup and Menu 651 decides. Fixed on branch `memch` **[built]**, not yet on the radio:
the pick writes the talkgroup (bare number for 7 digits, `P` + up to 7 digits private) into UR.

### 2.2 Heard 7-digit talkgroups are truncated (new finding)

When Frank presents a received DMR / P25 / NXDN call, it writes the destination into the call's UR with
`fv_route_fmt_ur` (`dsp/hook/fv_hook.c:555`, `src/fv_route.h:150-156`). It writes `TG` + digits into 8
characters, so the **most significant 6 digits** survive:

| Heard talkgroup | UR shown / stored | Read back as |
|---|---|---|
| 91 | `TG91` | 91 |
| 3100012 | `TG310001` | **310001** |
| 3199999 | `TG319999` | **319999** |

A channel built from RX History, or a reply using that UR, goes to the wrong talkgroup. `tests/route_test.c`
only checks `TG91` and `P3112345`, so the tests do not see it. Fix: write a plain number when `TG` + digits would
pass 8 characters. **Verdict: from code (host run of the header, 2026-12-23).** Not fixed on this branch.

### 2.3 One DMR id for the radio — confirmed for DMR; P25 is separate

| Menu | Id | Range | If blank |
|---|---|---|---|
| 650 | DMR id | 1–16777215 | DMR will not key |
| 660 | P25 id | 1–16777215 | uses 650 |
| 670 | NXDN id | 1–65535 | NXDN will not key (`FRANK: set NXDN ID (670)`) |

Source: `docs/MENU.md:94-105`, `src/fv_engine.h` NXDN block after line 386. **Verdict: from code.**
So the radio holds up to three ids, but **only one DMR id**. A second DMR id (some networks give one per
hotspot or per radio) needs a settings change.

Doc conflict: `docs/MENU.md:114` says NXDN "takes its low 16 bits" of the DMR id. The code refuses that on
purpose (masking a DMR id lands on someone else's NXDN id) and requires 670. MENU.md is wrong and should be fixed.

### 2.4 Carrier held through the other slot — confirmed

`docs/ROUTES.md` "DMR timeslot (D4)", paragraph "What the radio cannot do". The DSP only drives the modulation;
the ARM keys the carrier for the whole PTT. Between our 27.5 ms bursts the radio sends unmodulated carrier
(measured: DMR modulation duty 48.3 %, 62 gaps of 31.1 ms, `docs/LESSONS.md:1614`). The repeater's receiver
hears that carrier under the other slot's users. **Verdict: from code + design; not measured on a repeater.**

| Situation | Effect |
|---|---|
| Simplex, single-slot hotspot | none |
| Idle repeater (other slot quiet) | none |
| Busy repeater, other slot in use | that slot's uplink is jammed while PTT is held |

Not fixable in Frank: keying per slot needs the ARM to switch the PA every 30 ms with a ~1 ms ramp (ROUTES.md).

---

## 3. Frequency error — the biggest limit

The radio transmits low. Against the hotspot's receiver, the BER minimum sits at `RXOffset=-1050` commanded
≈ −1,355 Hz ≈ −3.03 ppm at 446.55 MHz (`docs/TRIM.md` §1 m42/m44). A repeater has no `RXOffset` for one user.

**What the hotspot measured at other offsets** (the same radio, so these show the margin):

| Hotspot RXOffset | Residual error (≈) | DMR | P25 | NXDN | YSF | Source |
|---|---|---|---|---|---|---|
| −1050 | ~0 | 0.1–0.2 % BER | 1.4–1.8 % | 6/6 declared | 0.3–0.5 % | ONAIR_20261217b.md:160-163 |
| −875 | ~−225 Hz | — | — | 5/6 declared | 0.07 % | ONAIR_20261217b.md:163, TRIM.md m42 |
| −700 | ~−450 Hz | **13.2 % BER, calls split** | 4.2 %, decodes 1.1 s | 1/6 declared | 0.4–0.5 % | FREQ_OFFSET.md §1, ONAIR_20261217b.md:161-163 |
| −525 | ~−680 Hz | — | — | — | 2.65 %, 2/3 decoded | TRIM.md m42 |
| 0 | ~−1,355 Hz | — | — | no sync | **not decoded at all** | ONAIR_20261214.md §3 (2026-12-14, before later fixes) |

**Expected on a repeater:** if the repeater is on frequency and the hotspot's own reference was right, the
repeater sees the "RXOffset 0" row: **nothing decoded in any mode**. **Verdict: proven against the hotspot;
unknown against a real repeater.**

**What is unknown — the absolute error.** All figures are relative to the hotspot, whose own oscillator was never
calibrated. The owner's FT2D was best at −700 on the same hotspot (`docs/FREQ_OFFSET.md` §5). If the FT2D is
right, the hotspot listens ~900 Hz high and the TH-D74 is only ~450 Hz (~1 ppm) low in absolute terms. So the
absolute error is **between about 1 and 3 ppm**. Even at 1 ppm the repeater sees the "−700" row: DMR at ~13 % BER
and split calls, NXDN mostly not declared. Either way DMR, P25 and NXDN are in trouble. Commercial repeater
receivers may tolerate more than an MMDVM_HS modem; that is **unknown** (background only).

**What does not help:** Menu 655 `TX Freq Trim` has no effect on the air (`docs/ONAIR_20261218.md` §9: +450 Hz
asked, −74 Hz measured, zero within the method). **Verdict: proven.**

**The fix:** the service-mode TCXO adjustment (`docs/FREQ_OFFSET.md` §8). It needs the radio opened and a counter good to ~0.2 ppm. Owner's job. Afterwards set
the hotspot back to `RXOffset=0` and sweep again; it should land near 0 (or near the FT2D's −700). The receive
side matters much less: the radio decoded every mode at ≥ 98 % across hotspot `TXOffset` −4,900 to +350
(`docs/FREQ_OFFSET.md` §4). **Until the TCXO is adjusted, do not expect DMR / P25 / NXDN on a repeater.**

---

## 4. DMR timing, wake-up and the shared channel

### 4.1 Slot timing from the downlink — host-tested only

`fv__dmr_align` (`src/fv_engine.h:502-522`) pads carrier ahead of the LC header so the first burst starts 30 ms
after a downlink burst of its own slot (60 ms after the other slot), less the engine's filter delay. The downlink
time and slot come from the last base-station burst whose CACH gave a slot (`src/fv_engine.h:237-240`).

| Condition | Result |
|---|---|
| Downlink heard in the last 10 s (480,000 ticks), slot known | aligned |
| No downlink, or older than 10 s, or after a channel change | **not aligned**: bursts start whenever the hold ends |
| `dmr_noalign` = 1 | never aligned |

`tests/e5_test.c` case 7 (line 189): 1440 samples (30 ms) same slot, ~2880 other slot, no alignment after a
mobile call. In QEMU a TS2 downlink led to a TS2 key-up with 866 samples of pad (ROUTES.md D4).
`cfg.dmr_tx_adj` (settings `+6`, 48 kHz samples) is meant for the radio's own receive + transmit delay. It is 0
and **unmeasured**; only a real repeater (or a duplex hotspot) can give it. **Verdict: host-tested only.**

Note: MANUAL §13 item 4 calls `dmr_tx_adj` "moot" because of the frequency error. That is only true until the
TCXO is adjusted; the timing question stays open after it.

The slot is learned only after three equal CACH readings (`franken/dv_rx.h:357-366`), so a short downlink, or the
first bursts of a call, may give no slot. Background (TS 102 361-1 4.4.1): the MS bases its inbound timing on the
outbound; a repeater that also checks the inbound slot will ignore or mis-slot a mistimed burst.

### 4.2 Idle or hibernating repeater — no wake-up handling

There is no BS-activation, wake-up CSBK or "wait for the downlink then re-time" in the code (searched
`src/`, `franken/`, `dsp/hook/`, `arm/patch/` for wake / activation / CSBK transmit: only CSBK receive parsing,
`franken/dv_rx.h:420`). The radio is half duplex: it cannot hear the downlink while it transmits, and alignment
is done once, at key-up. **Verdict: from code.**

| Repeater state at PTT | What Frank does |
|---|---|
| Idle with downlink in hang time (< 10 s since it was heard) | aligned to the last downlink |
| Idle, transmitting nothing (hibernating) | no alignment; first burst at an arbitrary phase |

Background (not checked here): a hibernating DMR repeater starts its downlink when it hears inbound sync, and
many accept the call from there; some expect the MS to re-time after the repeater wakes, which Frank cannot do in
the same over. Practical work-around to test: **key once briefly to wake the repeater, release, wait for its
downlink, then key the real call** within 10 s, so the second over is aligned. Our own prior-art notes
(`docs/PRIOR_ART_OPEND74.md` §3) record the symptom of a wrong slot time as "Downlink Activate but no voice header".

### 4.3 Receiving a repeater's downlink

| Question | Answer | Source |
|---|---|---|
| Both slots carry traffic: which does Frank decode? | the one it locked onto first; the flywheel follows one burst every 60 ms | `franken/dv_rx.h:343-347` |
| Can it be told to follow one slot? | no: no receive slot setting (653 is transmit) | `src/fv_engine.h:57`, `dv_rx.h` |
| Colour-code filter? | no: the colour code is learned from the first data burst or clean EMB, not compared with 652 | `franken/dv_rx.h:456`, `:466-474` |
| Shows the slot? | yes, after three CACH readings; the call screen can still show `DMRC1` (slot not yet known) | ROUTES.md D4 |
| Dual receive (band A + B)? | no, and will not be | `docs/DUALRX.md` |

**Verdict: from code.** On a repeater with both slots busy you hear one of them, not necessarily the one your
channel transmits on. A reply without a route takes the slot and talkgroup of the last call heard
(`src/fv_engine.h:352-386`), which may be the other slot's call. **Use channels with a route (`DMR2C1` etc.) on
repeaters**, so slot and colour code come from the channel.

### 4.4 No talk permit, no busy check

Frank has no channel-busy check ("polite" access) and cannot hear a talk-permit tone or a repeater ACK while it
transmits (half duplex). Searched the code: no busy / polite logic for DMR. **Verdict: from code.** Listen before
you key. Private calls (`P3199999`) are sent as a unit-to-unit voice LC with no call setup or ACK; whether a given
network or repeater requires a CSBK pre-call is **unknown**.

### 4.5 Duty cycle and timers

| | Real DMR radio | Frank DMR | Frank YSF / P25 / NXDN / M17 |
|---|---|---|---|
| Carrier | ~50 % (one slot) | **100 %** | 100 % (FDMA, same as any radio) |
| Modulation duty measured | — | 48.3 % | 99.7 % (YSF, P25) |

Source: `docs/LESSONS.md:1614`; carrier held: ROUTES.md D4. **Verdict: proven (modulation duty); heat and battery
not measured.** On DMR the radio draws transmit current for the whole over, twice a DMR handheld's. A battery
stop during testing was seen once (STATUS.md "the ~17:32 stop was the battery"). Keep overs short at high power.
Repeater time-out timers count the over, not the duty cycle, so they behave as for any radio (background); the
radio's own stock TX time-out timer is unchanged.

---

## 5. Per mode

| Mode | What Frank does | Repeaters it can work with | What is unknown | Source |
|---|---|---|---|---|
| DMR | Tier II voice, slot 1 / 2, CC 0-15, group and private | DMR Tier II repeaters, MMDVM repeaters | slot timing, wake-up, real-repeater BER | §4, `franken/dv_dmr.h` |
| P25 | **Phase 1 FDMA C4FM only** (HDU, LDU1/2, TDU) | phase 1 repeaters with a matching NAC (661) | phase 2 TDMA: not supported | `franken/dv_p25.h:1` |
| NXDN | **NXDN48 only** (4800 bit/s, 2400 symbols/s, 6.25 kHz) | NXDN48 repeaters (the usual amateur setup, background) | NXDN96 (9600, 12.5 kHz): not supported | `franken/dv_nxdn.h:1`, `franken/dv_tx.h:301` |
| YSF | transmits **V/D mode 2 (DN)** only; receive plays V/D 1 and V/D 2 voice, not VW (voice full rate) | DR-1X / DR-2X in digital or AMS (background: AMS repeats the incoming digital mode) | VW traffic (from some radios or nodes) is received but silent; DG-ID behaviour on a DR-2X | `franken/dv_ysf.h:25`, `franken/dv_rx.h:668-671`, `docs/YSF_ROUTING.md:237` |
| M17 | transmit proven to the hotspot; CAN 0-15 | M17 repeaters (MMDVM-based) | receive never seen (hotspot modem cannot key M17) | MANUAL §13 item 5 |
| Wires-X | v1: Status / Disconnect / Connect, built and tested for the hotspot's YSFGateway | — | a real Yaesu Wires-X node or another club's repeater: not designed for, untested | `docs/WIRESX.md` §1.1 |

### 5.1 Start and end of every over

| Item | Value | Effect on a repeater | Source |
|---|---|---|---|
| Start gap | carrier up at ~100 ms, unmodulated until ~360–400 ms; frames held 350 ms | ~0.4 s carrier with no sync at the start of every over | `src/fv_engine.h:555-565` |
| Carrier tail | ~312 ms unmodulated carrier after release | repeater hears carrier after our terminator; on DMR it also sits on the other slot | `docs/ONAIR_20261214.md:220` |
| P25 end | ends on the last whole LDU; up to 0.16 s of speech dropped; held up to 0.65 s | pause a beat before release | MANUAL §13 item 2 |
| Rare short key-up | ~1 in 18 key-ups sends one frame and stops; cause unknown | a failed over looks like a repeater fault | MANUAL §13 item 12 |

### 5.2 Repeater split

The split is the stock radio's Shift / Offset (or a DR channel's repeater list entry). Frank reads its route from
the same channel (`src/fv_route.h:1-14`) and does not touch the frequency. The DMR timing reference is taken on
the output (receive) frequency and applied on the input; the clock runs through the RX-to-TX switch (McASP block
count), so the split itself does not move it. The synthesiser's switch time is part of what `dmr_tx_adj` would
absorb, and it is unmeasured. **Verdict: from code; no Frank-specific split issue found.**

---

## 6. What a user should do

**Expect to work first:** YSF on a Fusion repeater in DN or AMS (most tolerant of frequency error), and anything
on an idle repeater after the TCXO is adjusted. **Do not expect** DMR, P25 or NXDN on a repeater while the radio is
2–3 ppm low.

**Before any repeater test:**

1. Find your radio's error with a hotspot sweep (`docs/FREQ_OFFSET.md` §3). If it is more than ~1 ppm (~450 Hz on
   70 cm), adjust the TCXO first (§8 of that file, which follows Kenwood's service manual §4.4). Menu 655 does
   not help. Each radio has its own error: never copy another radio's hotspot offset.
2. Program one channel per talkgroup with a route: RPT1 `DMR2C1` (slot + colour code of the repeater), RPT2
   `FRANK  G`, UR the talkgroup. Use a plain number for a 7-digit talkgroup (`3199999`, not `TG3199999`).
   Field-by-field from a DMR codeplug: `docs/DMR_CHANNELS_QUICKREF.md`.
3. Set 650 (and 670 for NXDN). Check your ids with `tools/idcheck.py`.
4. Listen first. Frank does not check for a busy channel and blocks the other slot while you talk.

### 6.1 Owner's on-air test plan (after the TCXO adjustment)

| Step | Test | Pass | Notes |
|---|---|---|---|
| 0 | Hotspot sweep at `RXOffset=0`, DMR, 3 key-ups per point | minimum within ±175 of 0 (or of the FT2D's −700) | proves the TCXO is right before a repeater is involved |
| 1 | Local DMR repeater, **idle slot**, parrot TG 9990 (BrandMeister), repeater already transmitting (key a stock radio or wait for its ID) | parrot echoes; BER on the BrandMeister dashboard (LastHeard, the repeater's page) < 1 % | first aligned key-up (downlink < 10 s old) |
| 2 | Same, repeater hibernating (no downlink for > 10 s) | note: echo or not, BER | the unaligned case (§4.2) |
| 3 | Wake-then-key: short key, release, wait for downlink, key within 10 s | echo, BER as step 1 | the work-around |
| 4 | Both slots: TS1 and TS2 channels | each heard on its own slot on the dashboard | route slot wins |
| 5 | `dmr_tx_adj` sweep (frankcfg `+6`), only if steps 1–3 show BER > 1 % or split calls | lowest BER | first measured value of the field |
| 6 | Receive: a call on each slot from a stock radio | caller id and slot shown; note which slot Frank follows when both are busy | §4.3 |
| 7 | YSF on a DR-2X (DN, then AMS), DG-ID 0 | the repeater repeats; a stock Fusion radio hears it | Wires-X commands **not** on a real node until designed for |
| 8 | P25 phase 1 / NXDN48 repeater, if one is in range | header + clean end in the repeater's log | match NAC / RAN |
| 9 | A long over (60 s) on DMR at high power | radio temperature and battery noted | §4.5 |

Record each step in `docs/ONAIR_<date>.md` and update this file's verdicts from it.

---

## 7. To fix in code (not done on this branch)

* `fv_route_fmt_ur`: write a plain number when `TG` + digits would pass 8 characters; add a 7-digit case to
  `tests/route_test.c` (§2.2).
* `docs/MENU.md:114`: NXDN does not take the DMR id's low 16 bits; 670 is required (§2.3).
