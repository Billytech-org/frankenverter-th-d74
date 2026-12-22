# The digital transmit frequency trim

**What it is.** One signed number, in hertz, kept in the Frank settings block, that shifts the transmit carrier of
**Frank Mode key-ups only** — DMR, P25, NXDN, YSF and M17. FM and stock D-STAR are never shifted. Positive means
transmit higher.

**Why it exists.** This radio transmits about 3 ppm low — outside the TH-D74's own ±2.5 ppm specification — and the
one hotspot-side lever that could compensate for it is global and shared with another radio. A per-radio trim in
our own firmware is the lever that is not global. `m45` named this fix on 2026-12-14 and it was never built; this
is it.

Prior art, credited: OpenD74 shipped the same idea first (`docs/PRIOR_ART_OPEND74.md` §1, menu 996, ±1000 Hz in
50 Hz steps, digital key-ups only). Everything below is derived from our own measurements, and the clean-room
boundary of `docs/CLEANROOM.md` holds: their prose was read, their code was not.

---

## 1. Where the number comes from

Four of our own measurements, in order.

### `m42` — the BER minimum, which is the transmit error

`TH-D74/docs/journey/raw/m42_ber_vs_rxoffset.txt`. An SDR at this bench cannot locate a carrier centre to better
than ±500 Hz (`m41` retracted every absolute centre it produced). The instrument that *can* answer is the
hotspot's own demodulator: the `RXOffset` that minimises BER **is** the radio's transmit error. The refined sweep
— YSF, three key-ups per point, one MMDVMHost restart per point — reads:

| `RXOffset` (commanded Hz) | −1750 | −1400 | −1225 | **−1050** | −875 | −700 | −525 |
|---|---|---|---|---|---|---|---|
| decoded | 0/3 | 2/3 | 2/3 | **3/3** | 3/3 | 3/3 | 2/3 |
| mean BER | — | 0.25 % | 0.10 % | **0.00 %** | 0.07 % | 0.47 % | 2.65 % |

A clean V, monotonic on both shoulders, minimum at **−1050 commanded**.

### `m44` — the scale, which turns commanded offsets into hertz

`m44_offset_scale.txt`. Two modem bursts inside **one** `rtl_sdr` run, at `TXOffset` 0 and −4900: a 4900 Hz step
is ten times the method's error bar, so the difference survives it. The modem moved −6230 to −6550 Hz, a scale of
**1.29** (1.27–1.34), not the 0.737 that every earlier Hz figure used. The modem moves *more* than commanded.

    −1050 commanded × 1.29 = −1354 Hz at 446.550 MHz = −3.03 ppm

**Caveat carried forward from `m44` itself:** the scale was measured on `TXOffset`. `RXOffset` is assumed to scale
the same way — same MMDVMHost mechanism, same ADF7021 synthesiser — but that assumption is not measured, because
an SDR can see where the modem transmits and cannot see where it listens. If the two scales differ, the figure
below moves with it; the *commanded* minimum at −1050 does not.

### `m45` — both sides are low, and the direction convention

`m45_rx_vs_tx.txt`. The receive window's centre sits at −2275 to −2834 commanded, so the radio listens low too —
the signature of a reference error rather than a one-sided fault, since a TCXO reading low drags the transmit
carrier and the receive LO down together. The receive sweep **corroborates the sign and cannot resolve the size**
(a 1 kHz question cannot be answered from inside a 6.8 kHz flat top); the BER minimum can, and says 3 ppm.

> [!IMPORTANT]
> **The direction convention, which is easy to invert.** The hotspot's `TXOffset` is *its* transmit, so it
> exercises our **receive**. Its `RXOffset` is *its* receive, so it exercises our **transmit**. The −3.03 ppm
> figure came from the `RXOffset` BER minimum and is therefore a **transmit** figure. This trim is a transmit
> trim, and it is derived from a transmit measurement.

`m45`'s own conclusion is the specification for this feature: *"once the radio's own 3 ppm is adjusted out, −700
serves both again and none of this matters."*

### `m48` — why it cannot be fixed at the hotspot

`RXOffset` is **global**. Every radio the hotspot hears is heard through it. `m46` found Frank wanted −1050 while
the owner's FT2D wanted −700, and moving the hotspot to −1050 moves the FT2D 452 Hz off its own optimum. `m48`
ruled the hotspot out as the place to fix this. A trim inside our firmware is per radio by construction.

### Retracted — do not recycle

The SDR carrier measurement of **−546 Hz (−1.22 ppm)** in `docs/ONAIR_20261214.md` §8 was withdrawn the same day
as indistinguishable from zero at that bench, with its sign unsupported. It is not evidence for anything, and in
particular it is not a second opinion on the figure above. The −3.03 ppm BER figure is the one that stands.

---

## 2. The value, derived

The radio transmits 1354 Hz below where the hotspot listens at `RXOffset` 0. The hotspot carries `RXOffset=-700`,
which is 903 Hz of that already taken out and which is **staying** (it is the FT2D's optimum). What is left is
what the trim has to supply:

    radio's transmit error            −1354 Hz   (−1050 commanded × 1.29)
    already removed by RXOffset=-700  − 903 Hz   (− 700 commanded × 1.29)
    ---------------------------------------------
    residual the radio must make up   + 451 Hz   ( 350 commanded × 1.29)

> **The trim this radio needs is about `+450` Hz** (+1.01 ppm of correction at 446.550 MHz).

**Its uncertainty is the sweep's step, not the arithmetic.** `m42` stepped 175 commanded = 226 Hz actual, so the
minimum is located to roughly ±113 Hz: the honest range is **+340 to +565 Hz**. The scale's own spread (1.27–1.34)
only moves the figure between 444 and 469 Hz, which is well inside that band, so the scale is not the limit here —
the step size is. A finer sweep around −1050, three key-ups per point, would narrow it; nothing else will.

**A correction to `docs/PRIOR_ART_OPEND74.md` §1,** which estimated this residual as "roughly 500–650 Hz". The
arithmetic above gives 451 Hz, and the resolution band 340–565. §1's range is the same quantity estimated by eye
and reads high; this file's figure is the one to use. §1 has been annotated rather than rewritten.

**What the trim is relative to.** It aligns the radio with **where this hotspot is actually listening**, not with
the nominal channel centre. Those are two different targets and only one of them is useful:

| target | trim | what happens |
|---|---|---|
| the hotspot at `RXOffset=-700` | **+450** | the radio lands in the BER minimum; the FT2D keeps its own optimum |
| the nominal channel centre | +1354 | the radio is *correct*, and the hotspot is then listening 903 Hz below it — **worse than today** |

So the trim is a hotspot-relative correction for as long as the hotspot carries an offset. If the owner ever zeroes
`RXOffset`, or has the radio's TCXO adjusted in the service menu (`m44`/`m45`: section 4.4 adjustment mode, SET land
to GND at power-on, item 001 and the Balance Tcxo items — factory values, nothing has been changed), **the trim must
be re-derived or set back to 0.** It is not a constant of the radio; it is a constant of this radio plus this
hotspot, and `docs/PRIOR_ART_OPEND74.md` §1 records OpenD74 reaching the same conclusion from the other direction —
their HackRF read the radio alone at +506 Hz while the auto-learned trim settled at +337…+442, "and that difference
is what matters."

---

## 3. The mechanism

The trim is a **DC term added to the modulation samples**, applied in `fv_tx_f32` (`src/fv_engine.h`) — the one
function that turns the engine's symbol stream into the float modulation the converter hands to the McASP.

```c
float dc = -(float)e->cfg.tx_trim_hz * 0.001f * fs * sgn;   /* fs = full scale per kHz, sgn = polarity */
...
mod[i] = (float)b[i] * g + dc;
```

**Why a DC offset moves the carrier at all, measured rather than assumed.** The TH-D74 modulates two points (VCO
and reference), which is flat to DC, and `m43` (`m43_per_mode_dc.txt`) shows that it really is: comparing the
unmodulated carrier against the modulated mean **inside one burst**, where the tuner error is common-mode and
cancels exactly, it read YSF's symbol-stream DC imbalance on the air as **−267 Hz** and NXDN's as **−12 Hz**, with
an unmodulated FM control at +36 Hz (the method's own floor). A baseband DC term therefore arrives on the air as a
frequency offset. This feature asks for one deliberately.

**The sign.** `fv_tx_f32`'s polarity convention — measured against an FT2D in one capture on 2026-12-12 — is that
the `+3` symbol leaves the function **negative** and lands **positive** on the air, i.e. `air = -sgn * mod / fs`.
Inverting that for a wanted shift gives the line above. So with `tx_invert = 0` (this radio) a **positive** trim
**lowers** every sample. `tests/txframes_test.c` pins that in both polarities and both directions; see §7 for the
on-air confirmation, which is not optional.

**Where it is not.** `fv_tx_f32` is called from exactly one place, `fv_hook_conv` in `dsp/hook/fv_hook.c`, and only
while `TX.override && TX.started` — which is a Frank Mode transmission and nothing else. An FM key-up and a stock
D-STAR key-up never enter that function, so they cannot be shifted by it. Nothing in the receive path reads the
field.

**Not a deviation change.** The term is *added* to the symbol levels, not multiplied into them, so every mode's
deviation is exactly what `fv_dev_khz` asks for; the whole eye moves together. Against the channel, 450 Hz on top
of DMR's ±1944 Hz puts peak deviation at 2394 Hz, still far inside the channel. Against full scale it is 0.006 FS
where YSF's outer symbol is 0.040 FS and the converter clips at 1.0 — three orders of magnitude of headroom, so
clipping is not a consideration at any value this field can hold.

---

## 4. Range, step and units

| | |
|---|---|
| **units** | hertz, signed |
| **storage** | settings block v1, bytes **+12..+13**, int16 little-endian (`FVP_V1_TRIM`) |
| **range** | **±1500 Hz**, enforced by `tools/frankcfg.py` **and by Menu 655**, and clamped again by the parser (`FVP_TRIM_MAX`) |
| **step** | **1 Hz** |
| **default** | **0** — no trim, in every build and in every block written before 2026-12-14 |

**Why ±1500.** Three times the measured need, which leaves room for a radio that is worse than this one and for
the hotspot being moved, while staying far short of anything that would look like a tuning control. The parser
*clamps* an out-of-range value rather than dropping it, so a value typed one digit too wide still transmits in
roughly the right direction instead of silently reverting to none.

**Clamped on read, refused on input.** The clamp above is the *read* side - `fvp_trim_decode`, the module's defence
against a block written by something that did not check. Both writers **refuse** an out-of-range value instead:
`frankcfg.py`'s argument parser rejects it with status 2, and Menu 655 beeps 0xA and changes nothing, which is what
every other Frank text item does. So the clamp only ever fires on a block neither of them wrote.

**Why 1 Hz and not 50, and why the menu has no step at all.** The field is an int16 and finer steps cost nothing.
Menu 655 is a *typed* field rather than a stepped number for two reasons, one forced and one chosen. The forced one:
the stock number editor's commit path truncates the value to a byte before it reaches the setter
(`$SP/re/MENU_EDITORS.md` section 2, measured on the radio - every stock descriptor whose maximum exceeds 255 has
no setter at all and takes a path nobody has read), so ±1500 cannot travel through a number descriptor without an
offset-and-scale encoding and a value formatter we would have to reverse-engineer. The chosen one: typing `450` is
three keys and ENT, where a 50 Hz step is nine presses of UP - and the thing this feature exists for is a
three-point sweep. Resolution is nowhere near the limit:
1 Hz is 1.32×10⁻⁵ of full scale, which is about 28 400 counts of the converter's 32-bit word. What limits the
useful precision is the measurement (±113 Hz), not the mechanism.

**Why hertz and not ppm.** The correction is injected at the modulator as a fixed frequency offset, so hertz is
what the mechanism natively speaks. The *cause* is a ppm error, which scales with the carrier — so a value derived
on 446.550 MHz is a 70 cm value. The same −3.03 ppm on 2 m would want about −440 Hz instead of −1354, and the
residual against a 2 m hotspot would have to be re-derived from its own sweep. All of Frank's on-air work is on
446.550 MHz; if that ever stops being true, this field needs a per-band companion or a ppm form, and that is a
decision, not a patch.

### Encoding, and its one quirk

`0xFFFF` means **never written** — which is what bytes +12..+14 hold in every block written before this field
existed, and what `tools/frankcfg.py` writes for a trim of 0. So an older block reads as *no trim*, not as −1 Hz,
and a block with no trim is byte-for-byte what the tool wrote before the field existed. The quirk that follows:
**−1 Hz is the unset encoding and reads back as 0.** It is tested rather than hidden
(`tests/test_frankcfg.py::test_trim_round_trip_through_a_block`).

Byte +14 stays reserved (`0xFF`). The block's version stays **1**: a 2 makes every older module turn transmit off
(`fvp_v1_state`), so no version bump was available — the same reasoning that put `rx_invert` in byte +5. A module
that does not know bytes +12..+13 reads the rest of the block exactly as before.

---

## 5. Setting it

### On the radio: Menu 655 `TX Freq Trim` (new, 2026-12-15)

**MENU, 6, 5, 5.** A five-character signed field in hertz: type `450`, or `-450` with the minus sign, and press ENT.
A long press of `[A/B]` (`Clear`) empties the field, and an empty field is **no trim** - the unset state, which is
not the same thing as a typed `0`. The field refuses anything outside +-1500 and beeps instead of storing it.

The minus sign is on **key 0 pressed twice**, and also on the extra key **[\*MHz]** - the same place Kenwood's own
call-sign charset keeps its `-`. Two ways because neither has yet been pressed on a radio; see section 7's note.

This is the whole point of the item: the module re-reads the settings block about once a second and again at every
key-up, so the new value is live within a second, with **no card, no restart and no laptop**. A three-point sweep
(0, +450, -450) is three visits to this menu instead of three rounds of Menu 800 -> `frankcfg.py` -> Menu 810 ->
reboot, which is why section 7 had not been run.

What it writes: v1 bytes +12..+13 as an int16 LE, byte +14 untouched at 0xFF, the version at +2 left at 1, and the
checksum at +15 recomputed, all through `fv_settings_save` in `arm/patch/fv_state.c` - the **stock** settings-store
API (`0xC00108DA`), the same one items 650-654 have used since they shipped. That call copies into the RAM copy at
`0xC0C00FA0` under the firmware's lock and posts message `0x00400061` for the stock journal to flush to NOR, so the
ARM never programs flash itself. **There is no Frank flash-write routine and this item did not add one.**

**Byte cost on the ARM, measured** (`arm-none-eabi-nm -S` on `build/arm/patch/patch.elf`): `fv_txt_load_trim` 180 +
`fv_txt_save_trim` 120 + the key table 212 + its charset 24 + one text descriptor 20 + one item entry 16 + one map
entry 4 + one 20-byte name = **596 bytes of the 1,099,396 free**. `arm/patch/fv_trim.h` is header-only and inlines
into the two functions. Nothing lands on the DSP: FVDDR is untouched, which is why the header is on the ARM side at
all (its own comment says why).

### From a laptop: a `.d74` file

```sh
# start from a file the radio itself saved with Menu 800 - the header carries its identity
tools/frankcfg.py radio.d74 -o trimmed.d74 --tx-trim 450
tools/frankcfg.py trimmed.d74                      # read it back: 'tx_trim': 450
```

Load `trimmed.d74` with **Menu 810** (the radio restarts). `--tx-trim 0` removes the trim. This path still works and
is still the way to set up a radio from a laptop, but Menu 655 is the quicker one for changing the value.

Note the one difference between the two writers, which `tests/test_trimmenu.py` pins: `frankcfg.py` writes `0xFFFF`
for a trim of 0, so a no-trim block stays byte-for-byte what it wrote before the field existed. Menu 655 can also
write a literal `0x0000`, "the user set it to zero", which `frankcfg.py` has no way to express. Both apply no trim;
the difference is only that the menu shows `0` for one and a blank field for the other. An unrelated `frankcfg.py`
edit of a block with an explicit zero rewrites it as `0xFFFF`, because the tool reads both as 0. The value is carried
through an edit of any other field, exactly as `rx_invert` is, so `--slot 1` on a trimmed file does not silently
drop the trim — the test for that is
`tests/test_frankcfg.py::test_tx_trim_survives_an_unrelated_v1_edit`, written because that trap has been fallen
into once already.

The module re-reads the block about once a second and again at every key-up, so a reload takes effect without a
power cycle, and a transmission uses the value its own key-up read.

### Reading it back off the radio

`.fvstat` is **full at 96 words** and cannot grow (`FVSTAT` in `dsp/hook/lnk_hook.cmd` is 0x180 bytes; a 97th word
fails the TI link). So there is no `set_trim` word. Instead **`set_adj` carries both int16 settings fields packed**
— low half `dmr_tx_adj` (block +6..+7), high half `tx_trim_hz` (block +12..+13):

```
$ tools/fkcat.py COM13 stat set_adj
set_adj          0/450      0x01C20000  (dmr_tx_adj 0 samples, tx_trim +450 Hz)
```

With no trim set the word reads exactly as it always did, because `dmr_tx_adj` is an int16 and the high half is
then zero. This is the same trick `dmr_pol` plays for `rx_invert`: one read, before any transmission, verifies that
a new settings byte survived the whole path from the `.d74` file through Menu 810 into flash, RAM and the module.

---

## 6. What it does and does not touch

**Does:** the transmit carrier of a Frank Mode key-up, in every Frank mode, on every channel, for the whole
transmission including the carrier-only lead-in before the first symbol.

**Does not:**

* **FM.** Never reaches `fv_tx_f32`.
* **Stock D-STAR.** A key-up the gate never takes never reaches `fv_tx_f32`. **The honest exception:** a key-up
  Frank takes *on trial* and then hands back (`FVG_EV_REVERT` — no encode command within `FVG_ENC_WAIT`) does
  carry Frank's modulation, trim included, for the length of that trial, because `fvt_take` sets `override` and
  the idle work starts the transmitter before the gate confirms. That window already replaces the modulation
  wholesale, which is a far larger departure from stock than a 450 Hz carrier shift, so the trim adds nothing to
  it — but "a reverted key-up is untouched" would be false, and §7 must not be measured on one.
* **Receive.** No receive path reads the field. The radio still *listens* 3 ppm low, which is why the hotspot's
  `TXOffset=-700` stays where it is — `m45`/`m46` showed the receive window is 6.8 kHz wide at 98 % and every mode
  is at 98 % or better from −4900 to +350, so −700 sits inside it with margin for all four modes at once.
* **The hotspot's offsets.** Both stay at the owner's baseline (`RXOffset=-700`, `TXOffset=-700`). That is the
  point: the trim is the lever `RXOffset` could not be, because `RXOffset` is global and the FT2D is behind it.
* **Deviation, and the per-mode symbol levels.** See §3.
* **`dmr_tx_adj`.** A different field, different units (48 kHz samples), different problem (repeater slot timing).
  They now share a telemetry word and nothing else.

### The per-mode component underneath it

`m43` measured the modes' own modulation DC: YSF **−267 Hz**, NXDN **−12 Hz**, a ~255 Hz spread. `m42`'s BER
minimum was measured **in YSF**, so the +450 Hz above has YSF's own −267 Hz folded into it, and the same trim
over-corrects NXDN by roughly that 255 Hz. A single value cannot be perfect for every mode.

It does not have to be. `docs/ONAIR_20261214.md` §9.2 established that **the modes differ in how much frequency
error they tolerate, not in where their optimum sits**, and every mode's window is at least 1 kHz wide on the
hotspot side. A per-mode trim is a possible refinement; it is **not built**, and it should not be built before the
single trim has been measured on the air.

That same table says which mode should gain most: **DMR is the least tolerant by a wide margin** — it never
exceeds 78 % at any offset where YSF holds 98 % across most of the range. The post-flash numbers to beat are
`docs/ONAIR_20261214_postflash.md`: YSF 0.4 % BER against DMR's 3.9 %. If the residual error is what separates
them, the trim should close that gap, and if it does not, the gap has another cause.

---

## 6a. The keypad path is proven (2026-12-15)

Menu 655 `TX Freq Trim` was committed with three things marked **inference, not measurement**: that the minus
sign would reach the field, that a cleared field would read back as "no trim", and that the editor's Clear
behaved as documented. `tests/emu/b_menu.py` row M23 has now been run against a real patched image under QEMU
and all three are measured. Eleven checks, no failures:

```
PASS M23 655 opened the text editor: screen 0x8
PASS M23 the trim starts unset (0xFFFF): -1
PASS M23 +450 Hz stored: v1+12..13 = 450
PASS M23 the block is sealed, version 1, +14 reserved: check 0, ver 1, +14 0xff
PASS M23 nothing before +12 changed
PASS M23 -450 Hz stored, so the minus sign reaches the field: -450
PASS M23 still sealed after a negative value
PASS M23 a cleared field removes the trim (0xFFFF): -1
PASS M23 still sealed after a clear
PASS M23 a value above 1500 changes nothing: -1
```

Two of those are worth more than they look. **"nothing before +12 changed"** says the editor did not disturb the
DMR id, the slot, the polarity or the adjustment while writing two bytes near the end of the same 16-byte block -
which is the failure a settings editor is most likely to have and least likely to notice. And **"still sealed"**
after every operation says `fvp_v1_seal` recomputed the checksum each time, so no path leaves a block the DSP
module would reject.

What is still unmeasured is the trim's *effect*. Section 7 is that measurement and it has not been run.

## 7. Confirming it on the air — not optional

Host tests pin the arithmetic and the sign *convention*. They cannot tell a correct convention from an inverted
one, and an inverted trim makes the error exactly twice as large while looking like a working feature. One
measurement settles it. With the hotspot at its baseline `RXOffset=-700`, YSF, three key-ups per point:

| trim | expected |
|---|---|
| 0 | ≈ 0.47 % BER — the `−700` row of §1's table |
| **+450** | **≈ 0.00–0.10 %** — the bottom of the V |
| −450 | ≈ 2.5 % and some key-ups not decoding at all — the `−525` shoulder |

Set each point with **Menu 655** (section 5): three button presses per point, live within a second, no restart. Read
it back with `tools/fkcat.py COM13 stat set_adj` before each run if you want the path verified end to end.

**Unverified on a radio, and it matters for this measurement:** item 655 has been built and its tables have been
read back out of `patch.bin`, but **no key of it has been pressed on hardware or in the emulator**. Two things in
particular are inference. The minus sign is placed where Kenwood's call-sign charset keeps its own `-` (the eleventh
row, the extra key) and also as a second press of key 0 (the way item 651 reaches `P`); only the second of those
patterns has ever run on this radio, and the belt-and-braces is there because of it. And an **empty** field reaching
the save function as "no trim" rests on the editor's documented behaviour (`$SP/re/MENU_EDITORS.md`, and b_menu.py's
read-out of Clear) rather than on a run. If the field will not clear, `tools/frankcfg.py --tx-trim 0` still removes
the trim. Run `tests/emu/b_menu.py` before trusting the keypad half.

If +450 is *worse* and −450 better, the sign is inverted: negate the value, record the correction here and in
`docs/LESSONS.md`, and fix the sign in `fv_tx_f32` rather than living with a negated field.

Then re-run the per-mode set, DMR especially, and compare against the post-flash figures.

---

**Result, 2026-12-18 (`docs/ONAIR_20261218.md` §8): no effect.** Trim 0 / +450 / −450 read 0.2–0.4 / 0.4–0.5 /
0.2–0.7 % — no V, while `set_adj` confirms the engine holds the value. **And §7a's measurement, done as A-B-A-B in one
capture, puts the trim's effect at −74 Hz for +450 requested: none** (`docs/ONAIR_20261218.md` §9). The DC term does
not reach the RF on this radio. The feature is inert here; the TCXO balance is the repair.

## 7a. A second way to measure it, which needs no hotspot transmitter (2026-12-16)

Section 7 reads the trim through BER, which needs the hotspot to transmit so the radio can be put into a mode
first, and the hotspot's transmitter has been dead since 2026-12-16 (`docs/ONAIR_20261216.md` §8). The hotspot's
**RTL-SDR** can measure the same thing from the other end, and better, because it measures the frequency itself
rather than the consequence of it:

```
rtl_sdr -f 446550000 -s 240000 -g 20 -n 3360000 cap.iq      # 14 s, 6.7 MB
```

key up for ~6 s inside that window, then take the power-weighted centroid of the occupied band. The radio's own
key-up measured +36.7 dB over the noise this way on 2026-12-16, so the signal is in no danger of being missed.

**Use the differences, never the absolute number.** The dongle on this hotspot reads the radio's carrier
**−28.44 kHz** from where it believes 446.550 000 is — about −64 ppm, which is the dongle's own reference and not
the radio's. An absolute reading would need the dongle calibrated against a known source first. But the *three
points of section 7 are differences*, and a constant dongle error cancels out of them exactly:

| trim | centroid, relative to the trim-0 capture | what it means |
|---|---|---|
| 0 | 0 Hz by construction | the baseline |
| +450 | **+450 Hz ± a few tens** | the sign convention is right |
| −450 | **−450 Hz** | likewise, from the other side |
| +450 | **−450 Hz** | the convention is INVERTED — the thing section 7 exists to catch |

Three captures and three Menu 655 presses, with no hotspot in the path at all. The one thing it still needs is a
Frank key-up rather than a stock one — the trim moves Frank's key-ups only (§6) — so the mode has to be chosen on
the radio by hand while `ch_recent` is `none`.

## 8. The honest caveat

**One radio, one hotspot, one band, measured in one mode.**

* The −3.03 ppm figure is this radio's, and it contains the hotspot's own oscillator error too — the trim
  corrects the pair, not the radio alone.
* It was measured in YSF, so it carries YSF's modulation DC (§6).
* The `RXOffset` scale is inherited from a `TXOffset` measurement (§1, `m44`'s caveat).
* The step size puts ±113 Hz of honest uncertainty on the value (§2).
* Nothing here has been on the air yet. **+450 Hz is a derived value awaiting its first confirmation**, and until
  §7 has been run, the only thing this document establishes is the mechanism and the direction of the problem.

For a second radio, a second hotspot or another band, re-run `m42`'s sweep and redo §2. Do not copy the number.
