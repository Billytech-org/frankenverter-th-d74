# OpenD74 — prior art, found 2026-12-14

**https://github.com/cspencer49519/OpenD74** — public, **GPL-2.0-or-later**, created 2026-12-12, 21 stars /
8 forks, last push 2026-12-14 06:58Z. **Re-checked 2026-12-16: 32 stars / 9 forks, and the same last push** —
nothing new since V0.05b (MMDVM hotspot mode), and the known-issues list below is still word for word theirs. "Open-source digital voice modes for the Kenwood TH-D74": DMR, YSF, NXDN,
M17, P25 and POCSAG on the radio's own C674x DSP, firmware V1.11, ARM + DSP patches, no external hardware.
Tested on one TH-D74A against an MMDVM duplex hotspot.

Two things were confirmed on the 2026-12-16 re-check, from their README only:

* **They have no CW.** *CW*, *Morse* and *keyer* do not appear anywhere in their 582-line README, their feature
  table or their roadmap. Our CW receiver has no counterpart in their project — see `docs/COMPARISON.md` §7.
* **Their trim account is unchanged**, including the +500 Hz figure for their own radio and the Auto learner. We
  built ours from our own measurements (`docs/TRIM.md`); theirs remains the cross-check, not the source.

## Licence — read this before using anything here

The repo is **GPL-2.0-or-later**. This repo is proprietary (`LicenseRef-BICAT-Proprietary`). **Do not copy, paste
or adapt their source into Frank.** Measurements, register addresses, protocol facts and techniques described in
their `research/*.md` and `README.md` are fair to learn from and to re-derive independently; their code is not.
Where we act on something they found, say so in the commit message and implement it from the described behaviour,
not from their file.

## They reached the same architecture independently

Frank rides the stock DV/D-STAR transmitter and hooks the DSP TX dispatcher. So does OpenD74 — the same
dispatcher at `0x1180bbe0`, the same "replace `out[]` in DV TX with our 4FSK baseband" hook, the same reasoning
about two-point modulation keeping the modulator DC-flat. That is useful validation: two projects that never
talked arrived at the same insertion point.

They also hit our wall: **DSP memory nearly full** (their figures: L2 ~0.9 KB, DDR ~2.4 KB free). Ours is the
96-word `.fvstat` ceiling.

## What they have solved that we have open

### 1. Digital TX frequency trim, with auto-learn — bears on our DMR BER

`dmr/arm/trim.c`, menu 996. Their radio's reference is about **470 Hz low (≈ −1.1 ppm, within spec)**. D-STAR and
FM don't care; MMDVM hotspots decode 4FSK badly that far off — "the hotspot hears the DMR wake-up, then sees about
15% BER or nothing." Menu 996 shifts the TX frequency of **digital key-ups only**, on every channel, −1000 to
+1000 Hz in 50 Hz steps; FM and D-STAR are never shifted.

Their numbers: a fixed sweep into the P25 parrot gave 1.4% BER at +50 Hz, **0.1–0.2% at +250…+350 Hz**, 2.5% at
+650 Hz and nothing at +950 Hz. Auto-learn — measure any DMR downlink the radio hears against its own receiver,
store the difference, shift key-ups by it — learned +337…+442 Hz over several days and held 0.1–1.0% BER. A
HackRF measured the radio alone at about +506 Hz; the difference is the hotspot's own oscillator error, "and that
difference is what matters."

**Why this matters to us — and it is stronger than it first looked.** Our own `m42`/`m44`/`m45` derived the
radio's transmit error as **−3.03 ppm (−1354 Hz at 446.550)** from the *BER minimum* against the hotspot's
`RXOffset`, and noted that a receive sweep cannot resolve 3 ppm from 7 while a BER minimum can. That is **outside
the TH-D74's own ±2.5 ppm specification**. The hotspot carries `RXOffset=-700`, about half of what the radio needs;
`m46` found Frank wanted −1050 while the FT2D wanted −700, midpoint −875. So there is a **residual of a few
hundred hertz on transmit** — the same magnitude OpenD74's trim corrects, on a radio that was 470 Hz low.

> **Corrected 2026-12-14 by `docs/TRIM.md`.** This paragraph originally put the residual at "roughly 500–650 Hz",
> which was an estimate by eye. The arithmetic is 350 commanded × 1.29 = **451 Hz**, and `m42`'s 175-commanded
> step puts ±113 Hz of honest uncertainty on it, so the range is **340–565 Hz**. The trim is built, and **+450 Hz**
> is the value derived for this radio. `docs/TRIM.md` §2 carries the derivation; use that figure, not this one.

**m45 already named this fix and we never built it:** *"once the radio's own 3 ppm is adjusted out, −700 serves
both again and none of this matters."* `m48` had ruled out the hotspot-side lever because `RXOffset` is global and
shared with the owner's FT2D. A trim inside our own firmware is exactly the lever that is not global.

**It also explains the mode difference, which I previously thought it could not.** `docs/ONAIR_20261214.md` §9.2
swept `TXOffset` from −7500 to +2450 across four modes, three repeats each, and established that **modes differ in
how much frequency error they tolerate, not in where their optimum sits.** In that table DMR is the least tolerant
by a wide margin — it never exceeds 78 % at any offset, where YSF holds 98 % across most of the range. A fixed
residual error therefore hits DMR hardest and YSF barely at all, which is precisely the 3.9 % against 0.4 % BER we
see. No separate cause is needed.

Note the direction convention, which is easy to invert: the hotspot's `TXOffset` is *its* transmit, so it exercises
our **receive** path; its `RXOffset` is *its* receive, so it exercises our **transmit** path. The −3.03 ppm figure
came from the `RXOffset` BER minimum and is therefore a transmit figure.

One figure of ours was **retracted** and must not be recycled: the SDR carrier measurement of −546 Hz (−1.22 ppm)
in `docs/ONAIR_20261214.md` §8 was withdrawn the same day as indistinguishable from zero at that bench, with the
sign unsupported. The −3.03 ppm BER figure is the one that stands.

### 2. The D-STAR EOT delay, explained and fixed — bears on our 400 ms

`research/tx_rekey.md` + `research/dstar_eot.md` + `dmr/arm/walk.c`. They wanted to re-key within one PTT press
("walk the repeater") and found press-to-call was 2.1 s, of which **TX stayed on for 1.72 s after their release**.

Cause: the stock D-STAR generator sends EOT only when CE=1 **and** its slow-data payload is through — the TX
message superframe and then the GPS/D-PRS string, about 110 bytes at 5 bytes per 40 ms. Fix: clear CF
(`0x118280CF`) and D0 (`0x118280D0`) every block after handing the end flag back, while the generator state
(`0x1182777C`) is 1..6, in digital modes only. Result: TX off in **23 ms**, call live 0.84 s after the press,
DMR parrot 0.4% BER, and stock D-STAR and FM key-ups unaffected.

Their dead ends are worth as much as the fix — all four rebooted, hung or silenced the radio:
dropping TX from the DSP task (`0xf20721`), the radio-level drop + re-press (`0xe00601`/`0xe00501`), the beep
message `0xd10001`, and trusting the UI PTT flag `0xc235df32` or GP0[15] (both follow TX state, not the button;
the real button is **GP0[7]**, IN_DATA `0x01E26020` bit 7, 0 = pressed).

**Why this matters to us:** our own measurement is carrier full at 100 ms but deviation unmodulated until 400 ms,
and we currently absorb that with `FV_TX_HOLD_MS`. Their work says the tail is slow-data drain, which is a
mechanism we can test rather than a delay we must pad around.

### 3. DMR slot timing in simplex is blind

Without hearing the hotspot between wake-up and call, the radio places bursts a fixed time after the wake-up:
**108 symbols for TS2, 234 for TS1**, calibrated against an MMDVM_HS Dual Hat v1.6.5 / MMDVMHost 20240210 on a
Pi Zero W. Symptom of a wrong value: the hotspot logs "Downlink Activate" but no voice header. In duplex the call
is timed from the downlink instead. They also note simplex hotspots accept MS-sourced sync with no slot timing at
all and put everything on **TS2**.

### 4. One finding that does NOT apply to us

"Duplex hotspots hear much worse while they transmit — a path fine for D-STAR and for the DMR wake-up can still
lose DMR, YSF and NXDN voice." Checked on 2026-12-14: the hotspot is **`Duplex=0`**, RX and TX both 446.550 MHz,
`TXInvert=1`. So this is not a candidate for our mid-call failure. Ruled out, not deferred.

## Features they have and we do not

POCSAG receive (as APRS-style messages), dual D-STAR receive on both bands at once, MMDVM **terminal** mode
(radio as a modem for BlueDV/DroidStar, transmitter off) and MMDVM **hotspot** mode (transmitter on, band A as the
RF side), caller ID on the main screen with DMR names from an SD database, P25 NAC auto-learn (menu 998, default
0x293 = MMDVMHost's), UR-field transmit targets (`TG91`, `YSF`, `NX10`, `M17ECHO`, `P2510`), a replaceable
power-on logo, SD-card CSV logs, and a macOS/Linux flasher with radio-side checksum verification.

They keep CAT `FV` reporting V1.11 so Kenwood's software still works, and put their own version on menu 991.

## Suggested use

1. **Test the TX trim hypothesis** against our DMR BER — our own measurement, our own code. **Built,
   2026-12-14: `docs/TRIM.md`.** Settings block bytes +12..+13, `tools/frankcfg.py --tx-trim`, applied in
   `fv_tx_f32` as a modulation DC term. Derived from `m42`/`m43`/`m44`/`m45`, not from their numbers. **Menu 655
   `TX Freq Trim`** followed on 2026-12-15, so it can be set without the microSD round trip. **Still not on the
   air as of 2026-12-16** — the 2026-12-16 attempt was stopped by the hotspot transmitting nothing while its log
   claimed otherwise (`docs/ONAIR_20261216.md`). `docs/TRIM.md` §7 is the confirmation it still needs, direction
   included.
2. **Test the slow-data drain mechanism** against our 400 ms, likewise.
3. Treat `research/modes_protocols.md`, `research/hotspot_*.md` and `research/p25.md` as a cross-check on
   facts we already hold, not as a source to import.
4. Leave their code alone.
