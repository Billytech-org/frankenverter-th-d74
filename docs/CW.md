# CW on the TH-D74: decode on band B, and encode on band A

Started 2026-12-15, to the owner's brief: *"lets move on the cw decoder mode for band B"*, then *"for the cw
lets shoot for both encode and decode"*. This file is the measurement record and the design. `docs/cw/` holds
the earlier transmit-side study (the keying document, `gen_cw_doc.py`); everything below is new and measured
in the emulator today.

## 1. What the stock radio already does — measured, not read

`tests/emu/b_cw.py` on Kenwood's own V1.11 image. Screenshots `docs/journey/img/ch37_cw_*__r2.png`.

### 1.1 The CW menu is two items, not five

Menu group 1 page **17** is `<CW>` and it holds exactly:

| No. | Item | Value seen | Editor |
|---|---|---|---|
| **170** | Pitch Frequency | **800 Hz** default, steps of **100 Hz** (four DOWN presses took it to 400) | number |
| **171** | Reverse | `Normal` / `Reverse` | list |

Page 16 above it is `<DTMF>` (Encode Speed, Pause Time, TX Hold). Entering 172, 173, 174 or 175 opens the
page-17 list itself — there is no third item.

**This corrects `docs/cw/README.md`**, which recorded "Menus 172/173/174 exist and are reachable" and expected
`Break-In`, `Delay Time` and `CW on FM` to be among them. Those three strings are in V1.11's menu string table
at 0x201054–0x2010F4 with Japanese labels like every shipped item, but **they are not menu items on this
firmware.** A string in the table is not a feature; it is a string in the table. The radio has no break-in, no
delay time and no CW-on-FM setting — which means those are ours to add if we want them, not ours to drive.

### 1.2 Band B's mode cycle

Measured by pressing [A/B] then [MODE] eight times (`ch37_cw_bandb_mode*__r2.png`):

```
FM -> DV -> AM -> LSB -> USB -> CW -> (FM)
```

Six stops. CW is five presses from FM. The S-meter appears in LSB, USB and CW and not in FM, DV or AM — the
SSB-class modes have no squelch, which matters in §3.

### 1.3 The radio can hear CW on band B. It cannot send it.

Band B does not transmit. Any CW the radio puts on the air goes out of band A, through the transmitter Frank
already drives (§5).

## 2. Where the CW audio is — and the one experiment that answered it

The governing question was *which processor the audio is on*, because `docs/BUDGET.md` makes that the
difference between 1,176 free bytes and 1.09 free megabytes.

### 2.1 The FM detector stream is not it

`tests/emu/b_cwaudio.py` plays a linear chirp (100 Hz → 4 kHz, 12 s) into **AXR0 slot 1**, which is band B's
FM detector output, and records every McASP0 transmit word. Capture channel 0 is AXR1 slot 0, the speaker.

| Band B mode | speaker RMS | |
|---|---|---|
| **FM** | **7.80e8** | the chirp arrives, loudly |
| **CW** | **1.29e5** | −76 dB: leakage, not a signal path |

So in CW the detector stream does not reach the speaker. That is the expected answer — an FM discriminator
output cannot yield SSB — and it rules out the cheapest possible tap.

### 2.2 The pitch setting goes nowhere visible

`tests/emu/b_cwpitch.py` changes Menu 170 from 800 Hz to 400 Hz with band B in CW and watches everything the
emulator can see:

* **ARM → DSP mailbox:** nothing. The only messages around the edit are the key beep (`type 3 cmd 0x00`,
  `type 1 cmd 0x10`/`0x90`), identical for a press that changes nothing.
* **The shared window `0x80000000+0x1000`:** six bytes changed, all of them counters (`+0x0002`, `+0x0082`,
  `+0x0148`, `+0x0480`, `+0x0482`); neither 800 (0x0320) nor 400 (0x0190) appears as a 16-bit word anywhere in
  it, before or after.
* **I2C, SPI, sub-MPU** (`--debug dsp,time,speaker,spi,i2c,submpu`): 13,170 log lines in the four seconds
  around the store, and every one of them is the standing SPI0 CS0 poll, the periodic I2C reads of device 0x09
  and the IC730, or the sub-MPU's `M80` / `U0807?` heartbeat. Nothing new.

The most likely reading, and it is a hypothesis and labelled as one: **the pitch is a receive tuning offset**,
applied when the synthesiser is next programmed rather than when the menu is stored — which is how a radio with
an SSB demodulator and no separate BFO usually makes CW. `Reverse` would then be the opposite sideband. Testing
it means retuning band B in CW at two pitches and comparing the PLL words on SPI, and that is **not done**.

### 2.3 The tap we do have, and why it is enough

Two facts settle it without finding the demodulator at all:

1. The service manual's AF VOLUME block is **inside the main MPU/DSP** (journey chapter 19, which is how the
   volume knob was mapped to ADC CH3 and shared RAM `0x80000478`). Audio the user hears at the volume they set
   has been through the DSP.
2. Frank's converter hook already runs on **every 24-sample block** — `fv_hook_conv(tbl, half)` in
   `dsp/hook/fv_hook.c`, entries 6–9 of the audio table being this block's 24 McASP words per channel, entry 7
   the transmit modulation. **Entry 6 is AXR1 slot 0, the speaker.**

So the CW decoder's input is `tbl[6]`, 24 samples every 0.5 ms, in code that already exists and already runs.
It costs no new plumbing, no new EDMA, no new interrupt and no new buffer.

**Caveat, measured:** the speaker word is **post-volume**. The FM control injected an RMS of 4.56e8 and the
speaker carried 7.80e8 at volume 192/200. A decoder on this tap therefore tracks the volume knob, which an
adaptive threshold handles but a fixed one would not — and at volume 0 there is nothing to decode. That is a
real limitation of the cheap tap and it is written down rather than discovered later.

**What is NOT established:** that the stock DSP actually produces CW audio on this stream. The emulator's only
input is a band's FM detector output, so the FM control is the only positive result we have. The first thing
the first build must do is prove it on the real radio — §6 step 1, and §6.1 is the build that does it.

## 3. The design, and what measuring it changed

```
   DSP   608 bytes of code, 132 of state        ARM   932 bytes of code, 129 rodata, 120 bss
   ----------------------------------------     --------------------------------------------
   speaker block, 24 samples, every 0.5 ms      read the ring (integer only)
   -> three Goertzels at the pitch       one    -> slice, hysteresis, debounce  -> edges
   -> Hann combine, one power per 4 ms   u16    -> element timing, adaptive WPM
   -> ring of 32 window levels           per    -> Morse tree -> characters -> the screen
                                         4 ms
```

The split is the project's own rule applied honestly — only what must see samples goes on the DSP — and
**three separate measurements moved the line while this was being built.** They are recorded because each
one is the kind of thing that is cheap to find now and expensive to find after a flash.

### 3.1 The decision stage went to the ARM, because it did not fit

The first design put the threshold, the hysteresis and the edge timing on the DSP, and published finished
`(mark, milliseconds)` events. Compiled with the shipped flags (TI CGT 8.5.0, `-mv6740 --abi=eabi --c99
--mem_model:data=far -O2 --fp_mode=relaxed`):

| | bytes |
|---|---|
| turning a pitch into Goertzel coefficients (`cos`, `sin`) | **864** |
| set + block + decide + ring + read | **1,120** |
| `struct cw_tone` | 116 |

against **1,272 contiguous bytes free in FVDDR** (`dsp/hook/build.sh`'s map today — `docs/BUDGET.md`'s 1,176
is an older build and should be re-read from the map, not quoted). 1,236 of 1,272 is not a fit, it is a
cliff, and that is before one line of glue in `fv_hook.c`.

So two things moved off the DSP:

* **The coefficients**, to a build-time table (`tools/cwcoef.py`, 20 pitches × 9 IEEE words = 720 bytes)
  carried in the ARM patch. The ARM copies nine words; it never computes a cosine, which matters because the
  ARM patch links no floating-point helpers either.
* **The decision**, to `src/fv_cwrx.h`.

What is left on the DSP is **608 bytes of code and 132 of state — 740 of 1,272**, leaving 532 for the hook.
(That 608 is the detector *with* its coefficient-loading function. §5.4 re-measures the steady-state loop on
its own, 480 bytes, and adds the transmit keyer; the two tables count different things on purpose.)

### 3.2 What the ring carries, and why the ARM needs no floats

One number per 4 ms window: **the top 16 bits of the IEEE 754 word for that window's power.** For a
non-negative float those bits are monotone in the value, so the ARM can compare and order them with no float
support at all — and the exponent field lands in bits 7–14, so **a ratio becomes an addition**: one octave of
power is 128 counts, and the nine-times "key down" threshold is +406. The mantissa's top seven bits sit below
the exponent, so the scale is smooth rather than a staircase. Every threshold in the decoder is a difference
against a tracked floor, never an absolute level — which is what makes the post-volume tap usable.

### 3.3 Three bins, not one — a 1500 Hz tone was keying an 800 Hz detector

A plain Goertzel is a rectangular window, and its first sidelobe is only 13 dB down. At 44 dB
signal-to-noise that is still 31 dB above the floor, and `tests/cwtone_test.c` duly keyed. A Hann window is a
three-point convolution in the frequency domain — `Y = X[k]/2 − (X[k−1] + X[k+1])/4` — so three Goertzels at
adjacent bins and one combination at the end of the window. Measured response, centre 800 Hz:

| offset | response |
|---|---|
| 100 Hz | −1.4 dB |
| 500 Hz | −29 dB |
| 700 Hz | −40 dB |
| 1200 Hz | −68 dB |

Two extra multiplies a sample and twenty-four bytes. **Not** a window table, which would be 192 floats and
would not fit.

### 3.4 Two windows, not one — noise was producing dits

The power of filtered noise in one window is exponentially distributed, and a floor tracked in the log domain
converges on the *geometric* mean, 2.5 dB below the arithmetic one. A single window of pure noise therefore
crosses a nine-times threshold often enough to matter: the test produced a false mark 31 windows into a
lead-in of nothing but noise. Requiring **two consecutive windows** squares that probability and costs one
window of delay at each edge — which cancels out of every duration, because both edges move the same way.
It also *improved* sensitivity, because the threshold no longer has to be set high enough to outrun a single
unlucky window: the decode sweep went from failing at −0.5 dB to clean at −4.6 dB.

### 3.5 The slice sits halfway between floor and peak, not at a fixed margin

With a fixed margin above the noise floor every mark read **long**. A key-down envelope takes a few
milliseconds to rise, and a threshold 10 dB above the noise is crossed while the envelope is still 50 dB
below full on a strong signal — early at the start and late at the end. Measured: **+12 ms on a 100 ms
mark**, with the gaps correspondingly short, which distorts the dit-to-dah ratio and lowers the speed
ceiling. Slicing at the geometric midpoint between the tracked floor and a tracked peak is crossed at the
same point going up as coming down, so the bias cancels. After the change the marks average 100 ms.

### 3.6 Measured sensitivity

`build/cwtone_test --sweep` sends `CQ DE N0CALL` at 18 WPM, 800 Hz, into 600 units of broadband noise:

| wideband SNR | decoded |
|---|---|
| +23 dB … −4.6 dB | `CQ DE N0CALL` |
| −7.7 dB | `C DE N0CALL` |
| −10.6 dB | nothing usable |

Wideband is the honest way to quote it — the filter is 250 Hz of a 24 kHz band, so the in-filter ratio is
about 20 dB better. The number to remember is that it decodes a signal the operator can barely hear.

### 3.7 The floor that cannot move, and the watchdog that breaks it

§3.5's slice is `(floor + peak) / 2`, and the floor is only updated **while the tone is absent** — deliberately,
so that a long dah cannot lift the floor over its own signal and cut itself short. That rule has a failure mode
which no test caught and the radio showed on its first morning:

> if the detector ever reads a mark that does not end, the floor stops being updated, the slice stays below the
> level that produced the mark, and the mark goes on reading as a mark **for ever**. The decoder is not slow or
> deaf at that point; it is latched, and nothing that arrives afterwards can unlatch it.

Measured on the owner's radio, 2026-12-16, with `fkcat.py 127.0.0.1:4213 cw 1.0` over the bench bridge:

```
  time   det  key   wpm  margin(dB)   windows  lost  stuck   decoded
    0.3   yes    DOWN     5    +411.9     420189     0      -   'I T'
    1.6   yes    DOWN     5    +417.6     420507     0      -
   ...
   20.7   yes    DOWN     5    +418.0     425281     0      -
```

Twenty-one seconds of unbroken key-down. The three things that make this a diagnosis rather than a guess are in
that table: `windows` advances at its normal rate, so the DSP is running and the ring is being read; `lost` stays
**0**, so nothing is being dropped between the two processors; and the decoded line is frozen at `I T`, which is
what a decoder emits once and then cannot add to. A dead detector, a starved ring and a latched slicer look
identical on the screen — a blank or stale strip — and only these counters tell them apart. That is why they are
in the answer at all.

The fix is a watchdog in `src/fv_cwrx.h`, which is the only place that knows how long the current mark has run:

```c
#define FV_CWRX_STUCK_MS 2000
if (r->on && r->run > FV_CWRX_STUCK) {   /* before the slice is computed from a floor that cannot move */
    r->primed = 0; r->on = 0; r->agree = 0; r->run = 0; r->stuck++;
    return;                              /* the bogus mark is discarded without a morse event */
}
```

Two seconds, because the longest legitimate element is a dah at the slowest speed the decoder supports — 5 WPM
gives a 720 ms dah, and 2 s is comfortably past any real element while still being a blink to an operator. It
re-**primes** rather than merely releasing: `primed = 0` makes the next quiet window re-establish the floor from
scratch, which is the whole point, since a release alone would re-latch on the next window against the same
stale floor. The bogus mark is thrown away rather than delivered, because a 20-second dah is not a character.

`tests/cwpub_test.c` proves it end to end — 300 ms of quiet, then 20,000 ms of unbroken carrier, then a normal
`CQ DE N0CALL K` — and asserts all three things that matter: the slicer is not on, `stuck` has counted, and the
message **after** the carrier still decodes. Mutation-verified: with the watchdog removed the test reports three
failures and the follow-on message decodes as `"HS"`.

**Leaving CW and coming back does not cure it, it feeds it.** Measured on the same radio later the same
morning: band B was taken out of CW (into WFM, to prove the receiver was not deaf) and put back, and the line
went from `I T` to `I T N T T T`. The detector restarted, read one more mark that never ended, emitted a
character for it, and latched again. Every trip through the mode cycle adds one piece of rubbish to the line
and leaves the decoder exactly as stuck as before - and the mode cycle is the first thing any operator would
try. The watchdog discards the bogus mark **without** a morse event, so a latch leaves nothing behind at all.

The count is published, so the same cable that found the fault can confirm it: `FK C` grew a `<stuck 4>` field
(`docs/TELEMETRY.md`), and `fkcat.py ... cw` shows it as a column.

### 3.7a What `stuck` means when it reads `-`

The radio above printed `-` rather than a number, because the image in it predates the field. `FK C`'s fixed part
grew from 20 characters to 24 on 2026-12-16, and `tools/fkcat.py` reads either: if the four characters at offset
20 are not four hex digits it treats the answer as the older layout and reports `stuck` as **None**, printed `-`
— unknown, which is the truth, rather than 0, which would be a claim. The limit of that test is written into
`cw_fields`' docstring and into `tests/test_fkcat_cw.py` as a test of its own: an old radio whose decoded line
*begins* with four hex characters (`DEAD AIR`) **will** be misread, and `DE` is the most likely opening a CW
decoder ever sees. The trade was taken knowingly — the common case reads correctly on both formats instead of
raising — and a caller who must be certain reads the raw answer with `fkcat.py PORT cat "FK C"`.

## 4. Decode: what it has to get right

| Problem | Decision |
|---|---|
| The tone frequency | Follows Menu 170's pitch by default, with a decoder override, because the operator tunes for *their* pitch |
| Volume dependence | Adaptive threshold tracking a one-pole noise floor; never an absolute level |
| Speed | Estimated continuously from mark durations, 5–40 WPM, not a setting |
| Imperfect sending | Classify against the running dit estimate with generous bands; a decoder that only reads machine CW is a demo |
| Where it shows | A text line on the band B area; the full design is §6 |
| What it does not do | No AFC, no multi-tone, no attempt at QRM separation. Those are later or never |

## 5. Encode: hold PTT, key the modulation

`docs/cw/` already settled the hard part by measurement on the air (2026-12-13): **per-element PTT is
impossible on this radio.** The carrier is at half amplitude 40 ms after PTT and full at 100 ms, and deviation
stays at an unmodulated 20-25 Hz until 400 ms; a 20 WPM dit is 60 ms. Every published build that works does the
same thing - hold PTT and key the modulation - and reaches 10-35 WPM.

Frank is unusually well placed to do that, because it already owns the modulation:

* `fv_hook_conv` writes entry 7, the two-point modulator's input, for every Frank transmission;
* Menu 655's transmit frequency trim already proves that **a DC term in that stream shifts the carrier**
  (`docs/TRIM.md`), measured and shipped.

So CW transmit is that same DC term, switched on a keying schedule. Both forms are built:

* **`CW_KEY_SHIFT`, "CW on FM" (A1A-ish)** - the modulator sits at `+level` for a mark and at nominal for a
  space, so the carrier moves. A receiver in CW or SSB hears real CW. `level` is the trim machinery with a
  different number in it.
* **`CW_KEY_TONE`, MCW (F2A)** - an audio tone into the modulator instead, so an FM receiver hears tones.
  Legal in more places, and worse to copy on a CW receiver.

### 5.1 The two halves, and which side each lives on

| | file | what it does |
|---|---|---|
| ARM | `src/fv_cwtx.h` | text -> element schedule (`fv_morse_encode`) -> `(mark, blocks)` pairs, and the refill |
| DSP | `franken/cw_key.h` | `cw_key_block` - one block of modulation for the element currently running |

`fv_cwtx_dit_blocks(wpm)` is `2000 * 60 / (50 * wpm)` = **2400/WPM blocks** at the hook's 2000 blocks a second,
so 20 WPM is 120 blocks of 0.5 ms = 60 ms, which is the PARIS dit. `fv_cwtx_blocks()` answers how long a
message will take before a single sample is sent: "PARIS" at 20 WPM is 43 dits = 5,160 blocks = 2,580 ms,
checked in the test, because the word is 50 dits only if the word gap that follows it is counted.

The buffer is **64 characters** and an over-long message is **refused outright, not truncated** -
`fv_cwtx_set` returns -1 and leaves nothing loaded. Half a call sign is worse than none.

### 5.2 Why the tone is a resonator re-seeded at every mark

`cw_key_block` runs one multiply a sample: `s0 = k*s1 - s2`, with `k = 2*cos(w)`. The usual objection is that
such a resonator drifts in amplitude over a long transmission. It cannot here, because **every mark re-seeds
it** with `s2 = 0` and `s1 = A*sin(w)`, which are exactly `A*sin(0)` and `A*sin(w)`, so the sequence restarts
on the analytic solution each time the key goes down. Measured over a two-second key-down: 3,198 zero
crossings (800 Hz is 3,200), amplitude 8,000.0 at the start and 7,999.2 after two seconds. The ARM supplies
both `2*cos(w)` and `A*sin(w)` out of `tools/cwcoef.py`'s table - the DSP still computes no trigonometry.

### 5.3 The round trip, and the two things it found

`tests/cwtx_test.c` keys a message with `cw_key`, synthesises the audio a receiver would hear from it, and
reads it back through `cw_tone` + `fv_cwrx` + `fv_morse` - the transmit path checked against our own decoder
rather than against our own expectations. 26 checks, including "CQ DE N0CALL K" at 20 and 13 WPM, "RST 599 73"
at 25 WPM, the same in 600-count noise, and the SHIFT path. It found two real defects:

1. **A leading space on every decoded line.** The quiet the receiver sits in before a transmission is longer
   than a word gap, so the decoder had a space pending when the first character arrived. Fixed in
   `fv__morse_flush`: a pending space is dropped when the line is still empty.
2. **The last character needs the receiver to keep listening.** When the keyer stops, the falling edge of the
   final mark has not been seen yet - there are no more samples to see it in. On the air that is automatic;
   in the test it was not, so `transmit()` now runs 600 ms of quiet after the message. The ARM's own
   `fv_cwrx_idle` timer is what closes the character in the radio.

The SHIFT path also needed an honest receiver model. **Our own detector is not what rejects the shifted
carrier**: measured against the 4 ms window's three-bin Hann kernel, a tone 600 Hz below an 800 Hz pitch is
only **-31.5 dB** down (-3.7 dB at 100 Hz off, -9.1 dB at 300, -18.2 dB at 400, -31.5 dB at 600). With a space
carrier as strong as the mark carrier, 31.5 dB is not enough - the decoder latches on at the first space and
reads nothing at all, which is exactly what the test did before the model was fixed. The discrimination comes
from **the receiving radio's CW filter**, and the test now says so with a number: `SHIFT_REJECT = 0.01`, a
500 Hz filter's stopband 600 Hz out.

### 5.4 The budget, re-measured with the keyer in it

TI CGT 8.5.0, `-mv6740 --abi=eabi --c99 --mem_model:data=far -O2 --fp_mode=relaxed`, measured from the object
file, not estimated:

| | as shipped | `--opt_for_speed=0` |
|---|---|---|
| `cw_tone_block` | 480 | **416** |
| `cw_key_block` | 512 | **352** |
| both in one translation unit | 992 | **768** |
| `struct cw_tone` 132 + `struct cw_key` 76 | 208 | 208 |
| **total of FVDDR's 1,272** | 1,200 | **976** |

Two decisions came out of that table:

* **`cw_key_push`, `cw_key_room` and `cw_key_busy` are ARM code, not DSP code.** The ring is in shared DDR, so
  the ARM writes elements into it and bumps the write counter itself - the same arrangement, in the other
  direction, as the ARM reading `cw_tone`'s level ring. The DSP half of transmit is `cw_key_block` and nothing
  else. (Cache coherency across that ring is glue-level work and is still open; see §6.)
* **CW gets its own translation unit, built `--opt_for_speed=0`.** Speed is free here: a block is 24 samples
  every 0.5 ms, about 144,000 DSP cycles of budget for a few hundred operations. Bytes are not free. Changing
  the flag for the whole hook would move every other size in `docs/BUDGET.md`, so it is set per file.

That leaves **296 bytes** of FVDDR for the hook's own CW glue, which is the number to watch.

**Open and the owner's to decide:** what gets sent. A stored message (a new text menu item), the keypad live,
or a beacon. And whether MCW or the carrier shift is the default.

## 6. The plan, in the order it will be done

1. **Prove the tap on the real radio** — **built, waiting on the owner to flash it.** Not through `fv_stat`,
   which is full at 96 words and cannot take another (`dsp/hook/fv_hook.c`), but through `fv_dbg`, the 4,000-
   sample buffer the `FK D` CAT command already reads. See §6.1.
2. **The Morse core on the host** — table, encoder, decoder, speed estimator, with tests against generated
   element streams and against deliberately bad sending. Pure C, no radio.
3. **The DSP tone detector**, host-tested against synthetic audio at the real block size, then measured for
   bytes against `docs/BUDGET.md` before it goes anywhere near the module.
4. **The ARM decoder and its display**, in the emulator.
5. ~~**Encode**, reusing the trim's DC term.~~ **Done as code and tested host-side (§5)**; what remains is
   the hook glue - who owns entry 7 while CW is keying, and the cache handling for the element ring.
6. **Menus**, and the manual and quick reference updated in the same commit (`CLAUDE.md`).

### 5.5 Transmit: where the hooks are, and the answer is that they already exist

The open item was always "the hook glue - who owns entry 7 while CW is keying, and the cache handling for the
element ring". Looked at properly, the first half needs **no new hook at all**.

`fv_hook_conv` already has an entry-7 override, and it is the one Frank's digital modulation uses:

```c
if (TX.override) {
    float mod[24];
    if (TX.started) fv_tx_f32(&E, 0, mod, 24);
    else for (int i = 0; i < 24; i++) mod[i] = 0.f;
    ... scale into e7[i] ...
}
```

and the keyer's output has **exactly the same shape** as the vocoder's:

```c
void cw_key_block(struct cw_key *k, float *out, int n);     /* franken/cw_key.h */
void fv_tx_f32(struct fv_engine *e, int ch, float *out, int n);
```

So CW transmit is one branch inside a stub that is already installed, already owns entry 7 for the duration of
a key-up, and already scales and clamps the result. No new stub, no new patch site, no new address. The same
`TX.override` that makes a Frank key-up Frank's also makes it CW's.

**PTT is the existing gate too.** Per-element keying is impossible on this radio (§5: carrier at 100 ms,
deviation unmodulated until 400 ms, a 20 WPM dit 60 ms), so transmit holds PTT for the whole message and keys
the modulation - which is what the override above does by construction. The software-PTT gate, its ceiling and
its dead-man timer (`arm/patch/fv_cat.c`) are the same ones `FK A` / `FK T` use. Nothing new is keyed and
nothing unrestricted is added.

**What IS still to build is the element channel**, and it is small. `cw_key`'s ring is sixteen `uint16_t`:
bit 15 the mark, bits 0-14 the length in converter blocks. The ARM fills it from `fv_cwtx` and the DSP drains
it, so it needs the same treatment `fvc_pub` got in the other direction:

| | |
|---|---|
| ARM -> DSP | one 128-byte line the ARM owns: magic, a write index, and the sixteen ring entries - 40 bytes used. The ARM `fv_dclean`s it after writing, as `fv_rt` already requires |
| DSP -> ARM | the read index, published in `struct fvc_pub`, which the module already writes back every 8 windows |
| the rule | the ARM computes room as `RING - (wr - rd)` and pushes only into it. Both indices are free-running and unsigned, so the subtraction is correct across the wrap |

That split is deliberate: **each line has exactly one writer.** A single shared line holding both indices
would ping-pong between the two caches and is the shape of bug that made `fv_stat` read minutes-old values
before its write-back existed (§6.2).

### 5.5a What CW transmit actually costs, and why it does not fit yet

§5.5 says the element channel "is small". It is - the shared line is **40 bytes**, exactly as designed. The
*code around it* is not, and the number was measured on 2026-12-16 rather than estimated:

| build | `FVDDR used` | delta |
|---|---|---|
| CW receive, as shipped | `0x7A20F` | - (209 bytes free) |
| plus the keyer, the ring and the drain loop | `0x7A6DF` | **+1,232** |
| ... with `CW_KEY_TONE` compiled out | `0x7A6DF` | **+1,232 — no change** |
| ... and with `#pragma UNROLL(1)` on the fill loops | `0x7A6BF` | **+1,200 — 32 bytes** |

So CW transmit needs about **1,200 bytes** and the CW-receive build has **209**. It is short by roughly a
kilobyte, and the two obvious economies do not touch it: the tone resonator is free, and the C674x compiler's
unrolling accounts for 32 bytes. Where the rest goes is not yet established.

**Three measurement rules came out of this, and they cost a build cycle each:**

1. **A failed link's map is not a measurement.** When `.const` cannot be placed the linker stops, and `used`
   then omits that section *and* whatever would have followed it. To size a change that does not fit, enlarge
   `FVDDR` and move `FVSTAT`/`FVPUB` out of its way so the link *succeeds*, read `used`, and throw the image
   away. `dsp/hook/build.sh`'s own guard refuses to package it - it checks `fv_stat` is at `0xC209FD80` - which
   is what makes that safe to do.
2. **Free space and the usable hole are different numbers**, and `docs/BUDGET.md` already said so. The first
   attempt put ~150 bytes of new state in `.far` and the link failed on `.const`, a **16 KB** section, because
   the scattered additions left no hole big enough for it. `.const` had actually got 149 bytes *smaller*.
3. **A fixed-address region works and is the right shape anyway.** `FVCWTX` carved from `FVDDR`'s tail at
   `0xC209FD00` - one 128-byte L2 line, 40 used - placed first time. The ARM has to write that line at a
   constant address, exactly as `fv_stat` does, so it wanted its own region regardless of the budget.

**What it means.** "Both encode and decode" does not fit in one module today. The options, for the owner:

* **A separate CW-transmit build**, the way `--cwtap` and `--cwrx` are separate because only one fits at a
  time. The radio would decode CW *or* send it, per flash. Cheapest, and no new unknowns.
* **Recover ~1 KB in the module.** Not investigated. The vocoder's `.const` tables are 8 KB of the 16 KB
  `.const` and are not all reachable in every build, which is the first place to look.
* **Find where the 1,200 bytes go.** Only the aggregate is measured; no one has read the generated code.

Nothing here is a reason to change the design in §5.5 - the channel, the single-writer rule and the PTT gate
all stand. It is a reason not to start building until the space question has an answer.

### 5.6 Where Menu 170 lives: store byte `0x01024`

**MEASURED 2026-12-15** by `tests/emu/b_cwpitch_store.py`: band B into CW, snapshot the 327,680-byte settings
store, four `DOWN` presses in Menu 170, snapshot again. **Exactly one byte changed** —

    store offset 0x01024:   04 -> 00

so the pitch is kept as a small **index**, not as hertz. With §1's table — 800 Hz default, 100 Hz steps, and
four `DOWN` presses observed to reach 400 — that makes **index 0 = 400 Hz, pitch = 400 + 100 × index**, and 4
the default.

`b_cwpitch.py` had already established that changing the pitch sends the DSP **nothing**: no mailbox message,
no word in the shared window. It read that as the trail going cold. For the decoder it never mattered. The
Goertzel coefficients are a table on the **ARM** side (`src/fv_cwcoef.h`, generated by `tools/cwcoef.py`), so
the ARM only has to *read* the setting — it does not need Kenwood's code to tell the DSP anything. Reframing
the question that way is what turned a disassembly into a twenty-minute differential.

The coefficient table runs 300–1250 Hz in 50 Hz steps, so every pitch the radio offers lands on an exact entry:
400 Hz is table index 2, the 800 Hz default is index 10.

### 6.0 What runs where, and the deadline the ARM has to meet

The detector is on the DSP and the decoder is on the ARM. That was always the plan (step 3 and step 4 above,
and `cw_tone.h`'s ring is documented as "windows held for the ARM"), but it is worth saying why it is not
negotiable: building the slicer and the Morse decoder into the module as well **overflowed `.const` by 3,235
bytes** on 2026-12-15. The DSP has 1,272 bytes free in all of FVDDR; the ARM has kilobytes. The module turns
audio into 4 ms window powers and publishes them; everything else happens on the ARM.

The handoff is `struct fvc_pub` (`src/fv_pick.h`) at `0xC209FF20`, in the same 128-byte line as `fvp_pub`, so
one write-back carries both. Each ring entry is the top 16 bits of an IEEE 754 float holding that window's
power, which is already a logarithmic level with 128 counts to a factor of two — exactly what
`fv_cwrx_level` expects, with no conversion at either end.

The window powers are **copied** into that block rather than left in the module's ring and pointed at. The
module's ring is ordinary cached DSP memory, and an ARM reading it directly would get whatever happened to
have been written back — the same fault that made `fv_stat` read minutes-old values (§6.2).

**And it only works with band B in CW or SSB.** The converter this all hangs off runs at the full 2,000
blocks a second only when band B demodulates in the DSP. In FM it runs **about 84** - measured in the
emulator, and the reason the settings clock moved to TSCL (`docs/LESSONS.md`). That is ~2,000 samples a
second against the 48,000 a Goertzel needs, delivered in bursts, so an FM CW decode is not a tuning problem,
there is simply nothing continuous on this path to measure. Saying FM audio "never reaches the DSP" is too
strong and was corrected on 2026-12-15; whether it reaches it by some other route is an open question, since
the band receive chain runs only in DV.

**The ARM must poll at 50 ms, and it has about 96 ms before it starts losing audio.** This is measured, not
estimated. The reader's worst-case staleness is its own poll interval plus the module's publish interval,
against a ring of 32 windows (128 ms). `tests/cwpub_test.c` models both sides literally and sweeps the poll
rate:

| poll interval | windows lost | decoded |
|---|---|---|
| 20 ms | 0 | `CQ DE N0CALL K` |
| 50 ms | 0 | `CQ DE N0CALL K` |
| 100 ms | 952 | `5II` |
| 200 ms | 2000 | *(nothing)* |

The failure is not graceful: at 100 ms the decode is confident and wrong, because lost windows shorten a space
and join two characters. That is why the module publishes every **8** windows (32 ms) rather than every 16 —
publishing every 16 left the ARM only 64 ms of budget, and the 100 ms column read `5S 5I` instead. A reader
that falls behind the ring must report the loss rather than decode across it; `fv_cwrx_idle` takes the lost
window count so the decoder's clock stays honest.

### 6.1 The measurement build, and how to run it

```sh
FVCW=1 dsp/hook/build.sh          # -DFV_CWTAP=1: fv_dbg holds the SPEAKER stream, not transmit voice
```

It links into **`build/hook-cwtap/`**, not `build/hook`. If the two shared a directory, the next `make` that
found `flash.dsp.bin` newer than its sources would package a measurement module into an image called release,
and nothing downstream would notice - the two differ by one `#if` and a few hundred bytes of `.text`.

In that build `fv_hook_conv` copies entry 6 — AXR1 slot 0, the speaker — into `fv_dbg`, decimated 6:1 to 8 kHz,
**0.5 seconds, once per power cycle, and only before anything has been transmitted.** It arms itself on
loudness that PERSISTS: nothing is written until the signal has been over 3,000 of 32,768 for about 8 ms
(a counter rising three per loud block and decaying one per quiet one), so the radio can be switched on and
tuned to a signal and the capture starts itself. Loudness alone was not enough - the first build armed at
2,000 on the claim that "noise is far below" it, and this radio's receiver hiss peaks at 2,119 at listening
volume. A dit at 20 WPM is 60 ms; a noise transient is a handful of samples.

The updater itself is built by the one entry point, which verifies it the same way it verifies a release:

```sh
tools/mkupdaters.sh --cwtap     # -> build/radio/TH-D74_V111_FRANK_B_CWTAP.exe, FIRMWARE-OK DSP-OK
```

Built 2026-12-15 14:32, `sha256 6e3a0812…18cddd`, 19,713,024 bytes, and **staged on the bench laptop's Desktop**
beside the release and beside Kenwood's own V1.11 updater, which is the way back to stock. It is deliberately a
different file name from the release: the two differ by one `#if`, and the one that can be flashed by mistake is
the one that would quietly report nonsense about transmit.

At the radio:

1. Flash the measurement updater. **The owner runs it; nothing here ever starts one.**
2. Power on. Band B, Menu 170 at the pitch you will listen for, volume well up — the tap is post-volume (§2.3),
   so at volume 0 there is nothing to capture.
3. Step band B to **CW** and tune it to a CW signal, or key a second radio nearby.
4. Then, on the computer, either the one capture:

   ```sh
   python3 tools/fkcat.py COM13 tap cw.wav 800
   ```

   or the whole post-flash battery, of which the capture is one stage:

   ```sh
   tools/postflash.py --all --cwtap          # port, bridge, FK, fv_stat, stock CAT, gate, capture, rx, tx
   ```

It reads all 250 chunks, writes an 8 kHz WAV, and prints the RMS, the strongest frequency between 200 and
2,000 Hz, and a keying trace at the pitch — one character per 10 ms, so a 20 WPM dit is six of them. This is
what a successful capture would look like; it is an illustration, not a result, because the measurement has
not been taken:

```
# dbg_n 4000 of cap 4000
# 4000 samples, 0.500 s, RMS 9,412 of 32768, strongest 800 Hz -> cw.wav
# keying at 800 Hz, one character per 10 ms (#  = over half peak, . = over a tenth):
  ######     ##################     ######
```

**Which image is in the radio is now a question with an answer.** A measurement module publishes `FKT3` as
`fv_stat`'s magic where a release module publishes `FKH3`, so `FK` says which one is flashed. The ARM patch
accepts either - it is the same binary in both images - and `postflash.py --cwtap` stops at the handshake
against a release image rather than spending the one-per-power-cycle buffer proving nothing. This exists
because on 2026-12-15 the release updater was flashed by mistake and an hour of measurement ran against an
image with no tap in it; `FK` answered identically for both, so the check that was run could not have caught it
(`docs/ONAIR_20261215_postflash.md`).

**And a fingerprint that needed no new code at all.** `fv_stat`'s `dbg_addr` (word 91) is the module's own
pointer to `fv_dbg`, published so the ARM never has to know where the linker put it. Every build places it
somewhere slightly different, so it identifies the image exactly, not just its kind:

| build | `dbg_addr` |
|---|---|
| release (`FKH3`) | `0xc2091e98` |
| the 11:57 tap, before the magic and the meters | `0xc2091f38` |
| the 14:32 tap | `0xc2092138` |

On 2026-12-15 this is what established which image was actually flashed, after `FKH3` had made it look like the
release. Read it before trusting any build-identity claim: the magic says which *kind* of module is loaded, and
`dbg_addr` says which *one*.

**A capture that never arms is still a measurement.** The tap build keeps two level meters in the last two
samples of `fv_dbg` - `FK D F9` reads them, and `postflash.py` prints them once a minute during the wait:

| sample | meaning |
|---|---|
| `fv_dbg[3998]` | \|entry 6\| with a ~128 ms decay: a live VU reading at any moment |
| `fv_dbg[3999]` | \|entry 6\| loudest since power-on: a latch, so a brief event is still visible later |

They stop before the capture can reach them, so a full capture's last two samples are its own. A wait that
reports level 0 and peak 0 means the stream is silent - nothing reaching entry 6 at all - which is a different
fault from audio that is merely quieter than the arming threshold, and the two are indistinguishable in
`dbg_n`.

**The meters only read 0 because something clears them.** `fv_dbg` lives in `.far`, which the linker map marks
`UNINITIALIZED`; the module is linked `--ram_model` with a zero-length `.cinit` and carries no startup code, so
nothing zeroes it at DSP load. Read on the radio on 2026-12-15 with `dbg_n` at 0, the buffer held a clean 400 Hz
tone at ±12,183 left there by whatever used that RAM before. The meters and the arming counter are therefore
cleared explicitly, once per DSP load, by `cwtap_fresh` - a word with a non-zero initializer, which is what puts
it in `.fardata` and so into the image where its loaded value is known (`dsp/hook/fv_hook.c`, `docs/LESSONS.md`).
Without that, the peak latch starts at the residue and can only rise, and "peak 0" is unreachable.

**Take this capture first, from a fresh power cycle.** `fv_dbg` is shared: the speaker tap writes it, but so
do `fv__tx_voc` (the transmit microphone) and `fv__voc_dec` — *every frame Frank's own vocoder decodes* — and
neither is compiled out in a tap build. They arm at a sample of 100 where the speaker tap arms at 3,000, so one
DV call received since power-on fills the buffer with decoded voice and the readout above would print a
confident pitch for audio that is not CW at all.

`tools/postflash.py` guards this, but the test is not "has voice happened" — it is *could what is in the buffer
have come from voice*, which is three cases, not one:

| `dbg_n` | voice counters | what the stage does |
|---|---|---|
| non-zero | any non-zero | **refuses** — the samples may be decoded or mic audio. Power-cycle and start here. |
| 0 | any, including non-zero | **proceeds**, with a note — the buffer is empty, so what arms it next is ours. |
| armed during the wait | rose while it filled | **refuses** — the buffer is a mixture, which is worse than either. |

The middle row is the one that matters in practice: the real radio read `vframes 6` with `dbg_n 0` on
2026-12-15 — six frames of near-silence that passed no arming threshold — and the first version of this check
refused a buffer that was already empty. The third needs a second read *after* the capture arms, since
`fv__voc_dec` arms at 100 and would win the race against a 2,000-threshold tap. The stage also parks band A out
of DV into FM for the duration, so the vocoder cannot run at all, and puts the mode back on every exit.

A wrong measurement here is worse than none, because every design decision in §3–§5 rests on it.

**What each outcome means.** `dbg_n 0` — the capture never armed: no sample passed the threshold, so the
speaker stream is silent in CW and the tap is **wrong**; the decoder would have to find the audio somewhere
else, and the feature's cost changes. A tone at the pitch with marks and spaces — the tap is **right** and
everything in §3–§5 applies as written. A tone at some *other* frequency — the stream carries CW audio but
`cw_tone` must be told the real pitch rather than Menu 170's, which is a one-line change to where the ARM reads
the pitch from and would also settle §2.2's hypothesis.

`tests/test_cwtap.py` checks everything between the CAT reply and that printout — chunk order, sign extension,
the WAV's format, the frequency search, and that an unarmed capture says so rather than printing a confident
wrong number.

**The capture path itself is proven, in the emulator, in FM** (`tests/emu/b_cwtap.py`). An 800 Hz tone keyed
300 ms on, 300 ms off into band A's detector, with the `FVCW=1` module in the flash:

```
PASS the capture armed (dbg_n 4000; 0 = nothing passed the threshold)
PASS the capture filled and stopped (dbg_n 4000 of 4000)
PASS the capture is audio, not silence (RMS 14045)
PASS the tone came back at 800 Hz, played 800
trace [##############################                   ]
```

Thirty cells of mark and nineteen of space: half a second taken from the start of a 300 ms mark, with the
edge in it. So arming, decimation, the stop at the end of the buffer, the 8 kHz rate and the readout are all
proven; what is **not** proven, and cannot be here, is the one thing the measurement is for — the only input
the emulator can play into is a band's FM detector output, and that is not where CW audio comes from. If the
radio captures nothing, the capture is not what failed.

## 6.2 The decoded line on the glass: how long it stays, what scrolls off, and what cannot be scrolled back

The owner's four questions of 2026-12-16 — *switch to band B and capture the decode on screen; how long does it
stay; does it go to the card; does it scroll off and can we scroll up and down* — each have an answer below, and
each answer is a measurement rather than a reading of the source. `tests/emu/b_cwstay.py` takes the capture;
the microSD half already had a gate of its own in `tests/emu/b_sdlog.py --only cw`.

**Frank does not switch the band for you.** `fv_cwl_pick_band` takes *the first band already in CW with its
indicator line up*, A before B, and nothing in Frank moves a band, a mode or a VFO. You put band B in CW and the
line follows. Band B is needed for a second reason anyway, below the display: the converter the detector hangs
off runs at the full 2,000 blocks a second only when band B demodulates in the DSP (CW or SSB). In FM it runs
about 84, so there is no audio to decode — see §6.0.

**How long it stays: until something replaces it.** There is no timer anywhere in the path. `fv_cwline_tick`
draws whatever `fv_cw_line()` holds, every 100 ms, and nothing clears the line when the band goes quiet. The
line goes away on exactly three events: the band leaves CW (the strip is erased and handed back), a TNC claims
the strip (§2), or the next decode overwrites it. So the last thing you copied sits on the glass indefinitely.

**It scrolls off, and some of it is already out of reach.** Two different limits, and they are often confused:

| | Size | What happens past it |
|---|---|---|
| the decoder's line (`FV_MORSE_LINE`, `src/fv_morse.h`) | **48 characters** | `fv__morse_put` shifts the whole line left by one and appends. The oldest character is **gone from the radio** |
| the screen strip (`FV_CWL_CHARS`, `arm/patch/fv_cwline.c`) | **11 characters** | `fv_cwl_window` takes `line[n-11..]`. The older 37 are still in RAM and are **not on the screen** |

**There is no scrollback, and no key does anything.** The strip is a fixed 70 × 12 rectangle borrowed from the
stock TNC indicator and it always shows the newest end; Up, Down, Left and Right are the band's own tuning keys
and none of them is bound to it (checked, not assumed — `b_cwstay.py` C6 presses all four and compares the
glass). The other 37 characters are readable over the cable with **`FK C`**, which returns the whole
48-character line. Scrollback on the radio would be new work, and an 11-character strip is the wrong surface
for it — it would need a list screen of its own.

**It does go to the microSD card**, through the radio's own Menu 180 QSO log writer, with a signal report taken
from band B's S meter. Two filters stand between the screen and the card, and both were put there by
measurement:

* **Settle** — the line must sit unchanged for `FV_CW_SETTLE` = 30 looks = **three seconds**. A word gap at
  12 WPM is about 350 ms, so a gap mid-over does not split a record. Without the settle the same text was
  logged again every pair of ticks: 22 copies of one line in six seconds.
* **Worth logging** — at least four letters with at least two of them outside `E T I A N M`
  (`fv_qso_cw_worth_logging`). An idle CW band decodes its own noise, and before this filter 31 records of
  `E E E E E E` reached a card in one minute.

The screen is deliberately **not** filtered: an advisory line and an authoritative record have different costs
for the same false positive. `FK Q` reports whether a line written now would actually reach the card — a
mounted card and Menu 180 On — so "why is nothing in my log" is one question with one answer over the cable.

## 7. Status

| Part | State |
|---|---|
| §1 what the radio does | **measured** (`tests/emu/b_cw.py`) |
| §2 where the audio is | **measured** (`b_cwaudio.py`), except §2.2's cause, which is a hypothesis |
| §3 the split, and its three corrections | **measured** — every number above came from a compiler or a test |
| `src/fv_morse.h` the Morse layer | **built, 513 checks** (`tests/cw_test.c`) |
| `franken/cw_tone.h` the DSP detector | **built, 229 checks** end to end (`tests/cwtone_test.c`) |
| power floor 1.0 (`CW_TONE_FLOOR1`, 2026-12-25) | **built**, `tests/cwfloor_test.c`: a -1 DC in key-up gaps no longer reads as key-down (MANUAL §11.4) |
| `src/fv_cwrx.h` the ARM decision stage | **built**, same test |
| `tools/cwcoef.py` the coefficient table | **built, 2 checks** (`tests/test_cwcoef.py`) |
| `franken/cw_key.h` the DSP keyer | **built, 26 checks** round trip (`tests/cwtx_test.c`) |
| `src/fv_cwtx.h` the ARM transmit feeder | **built**, same test |
| the measurement build for the tap (§6.1) | **built and proven in the emulator**, 12 checks (`b_cwtap.py`) + 5 (`test_cwtap.py`) |
| the tap on the real radio (§6 step 1) | **DONE, 2026-12-15.** 800 Hz with a keying envelope on the speaker stream. Everything below rests on it and it held |
| `arm/patch/fv_cw.c` the reader and its glue | **built, 547 checks** (`tests/cwarm_test.c`) |
| the **Menu 170 pitch handoff** | **built**, same test — and see the warning below |
| `arm/patch/fv_cwline.c` **the line on the screen** | **built, 412 checks** (`tests/cwline_test.c`), 8 mutants killed, and **gated: `tests/emu/b_cwline.py` 18/18**. `docs/CWDISPLAY.md` |
| `tools/fvfont.py` the 5 x 7 font | **built**, 320 bytes, generated from reviewable art |
| `src/fv_cwrx.h`'s **stuck-mark watchdog** | **built, 26 checks** (`tests/cwpub_test.c`), mutation-verified, and **written against a fault the radio showed** — §3.7 |
| the CW *transmit* element ring | **blocked on space, measured 2026-12-16 — §5.5a. It costs ~1,200 bytes and the CW build has 209** |
| the decoder and the line **on the radio** | **DONE, 2026-12-16.** `TH-D74_V111_FRANK_B_CWLINE2.exe` flashed by the owner; `FK C` and `FK L` answer, and band B's strip carries the decoded text. See §7a |
| a decoded line **in the log, on the microSD card** | **DONE, 2026-12-16.** A settled line becomes a contact record in the radio's own QSO log (`docs/LOGGING.md` §0). Only with **band B in CW**, and only when the line says something: an idle CW band decodes its own noise into E's, and 31 of them reached a card before the filter did (`src/fv_qso.h`). The record carries a **signal report**: band B's S meter as a peak over the last few seconds, because the line is logged three seconds after the sending stops |

The tap answered the question the whole feature rested on: the stock DSP **does** put CW audio on the stream
Frank's hook already sees. The receiver, the Menu 170 handoff and the on-screen line were built on top of it and
all three now run on the owner's radio. The decoder is read over the cable with `fkcat.py COM13 cw`; the screen
strip is `docs/CWDISPLAY.md`.

### 7a. The first morning on the radio, 2026-12-16

What the radio proved, read over CAT from this workstation through the bench bridge (`§8`):

| Checked | Result |
|---|---|
| the image in the radio is the image this tree builds | **yes** — `FK` answers 96 words where the source says 96 |
| the DSP module is running, not merely present | **yes** — `blocks_a` advancing, `inited` 1, `arm_present` 1, `ext_ok` 1 |
| the settings block survived the flash | **yes** — `set_state` 1, `set_id` 3112345, flags `0xFF` |
| the stock CAT protocol is unbroken | **yes** — `ID TH-D74`, `FV 1.11`, `MD 0,1`, `BC 1`, `TY K,4` |
| the PTT gate arms and disarms | **yes**, without keying — `FK A` / `FK Z`, watchdog `FK W000000` |
| the CW decoder is published and read | **yes** — `FK C` answers, `windows` advancing, `lost` 0 |
| **the decoded line reaches the screen** | **yes** — `FK L25FI T`: band B's strip is drawn and holds text |
| the decode itself | **latched** — §3.7, and the reason this morning produced a fix rather than a tick |

The bench battery is `tools/postflash.py --stages hello stat stock gate`, which is those first five rows as one
command and a table. It emits no RF.

**What could not be checked, and why it is not a Frank fault.** Every RF receive and transmit row needs the
hotspot, and the hotspot's modem transmits nothing in any mode — P25 and YSF both overflow on its side. That is
`docs/STATE.md`'s open item; the radio's own transmitter was measured on the air on 2026-12-14 and nothing in
this build touches it.

**A warning that belongs here rather than in a commit message.** The Menu 170 handoff shipped on 2026-12-15 in
code that **had never executed anywhere**: `cw_pitch_now` dereferences a radio address, the host seam did not
cover it, and the test that would have caught that had stopped linking in the same commit. It was found on
2026-12-16 by running `make test`. It works — 547 checks now say so, including all 256 values of the menu byte
— but it was one flash away from being found by the owner instead. `docs/LESSONS.md`, "a test that does not
build is not a test that fails".
