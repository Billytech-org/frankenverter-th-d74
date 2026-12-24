---
title: "Frank Mode for the TH-D74: the frequency offset"
subtitle: "Why digital modes need it, how to find your radio's number, and what fixes it · rev 2026-12-23"
---

# The frequency offset: what it is and how to work with it

**In one paragraph.** Every radio's frequency comes from a small crystal oscillator, the TCXO, and no two are exactly
right. FM and D-STAR do not notice an error of a kilohertz or so. DMR, P25 and NXDN do: their symbols are narrow, and
when the receiver is listening a kilohertz away from the transmitter the bit error rate climbs until calls drop or are
never declared. The author's TH-D74 transmits about **1,355 Hz low at 446.55 MHz (−3.03 ppm)**, which is outside
Kenwood's own ±2.5 ppm specification. On a hotspot you can shift the hotspot to meet the radio. On a repeater you
cannot, and the only fix is to adjust the radio's TCXO. Frank's Menu 655 trim was built to do this inside the radio,
and it was measured to have **no effect on the air**. Leave it blank.

## 1. What it looks like

| You see | Likely cause |
|---|---|
| YSF and M17 work, DMR / P25 / NXDN are patchy or silent at the hotspot | frequency offset (DMR is the least tolerant) |
| The hotspot dashboard shows the call but the BER is several percent | frequency offset |
| DMR calls are split into two or three pieces, or end in "transmission lost" | frequency offset |
| The hotspot shows nothing at all | first check colour code (DMR), NAC (P25) or RAN (NXDN), then the offset |
| You hear the hotspot badly, but it hears you fine | the other direction: the hotspot's `TXOffset` (section 4) |

The author's radio and hotspot, six key-ups per mode, before and after the hotspot was moved to meet the radio:

| Mode | Hotspot `RXOffset=-700` | Hotspot `RXOffset=-1050` |
|---|---|---|
| DMR | 13.2 % BER, calls split | **0.1–0.2 %**, 6/6 clean ends |
| YSF | 0.4 % | 0.3–0.5 % |
| P25 | header not always declared | 1.4–1.8 % |
| NXDN | not declared | 6/6 declared |

YSF barely changed, so a healthy YSF does not prove the offset is right. Tune with DMR.

## 2. The numbers in hertz and ppm

The error is a fraction of the carrier (parts per million), so in hertz it grows with frequency:

| Error | at 146 MHz | at 440 MHz | at 446.55 MHz |
|---|---|---|---|
| 1 ppm | 146 Hz | 440 Hz | 447 Hz |
| 2.5 ppm (Kenwood's limit) | 365 Hz | 1,100 Hz | 1,116 Hz |
| 3.03 ppm (the author's radio) | 442 Hz | 1,333 Hz | 1,355 Hz |

So an offset found on 70 cm is wrong on 2 m. If you move your hotspot to another band, find the number again.

## 3. Finding your radio's number with a hotspot (no instruments)

The hotspot's own demodulator is the best instrument most of us own. An RTL-SDR dongle is not good enough: the
author's drifted 800 Hz in 90 seconds.

1. On the hotspot (Pi-Star or WPSD: Configuration → Expert → MMDVMHost, section `[Modem]`), set `RXOffset=0` and
   `TXOffset=0` and apply. MMDVMHost restarts.
2. On the radio, pick DMR and key up to a parrot (BrandMeister TG 9990) or any talkgroup for about 5 seconds.
   Do it three times.
3. Read the BER for each key-up on the dashboard's "Local RF activity" list. Write down the mean.
4. Change `RXOffset` by about 150 to 200, apply, and repeat steps 2 and 3. Go in both directions.
5. The BER makes a V: high on both sides, low in the middle. Use the middle of the low part.

```
RXOffset   −1750  −1400  −1225  −1050   −875   −700   −525
decoded     0/3    2/3    2/3    3/3    3/3    3/3    2/3
mean BER     -    0.25%  0.10%  0.00%  0.07%  0.47%  2.65%
```

That is the author's sweep (YSF, which tolerates more than DMR, so the shoulders are gentle). The minimum is
**−1050**. In DMR the V is steeper and the minimum is easier to see.

**Two things that catch people.**

* **The numbers are commands, not hertz.** On the author's MMDVM_HS modem, a commanded −1050 moved the receiver
  about −1,355 Hz (a scale of 1.29, measured with two modem bursts in one SDR recording). Other modems may scale
  differently. It does not matter for the sweep: you only need the commanded value at the bottom of the V.
* **`RXOffset` tunes the radio's transmit.** The hotspot's `RXOffset` is where *it* listens, so it is the setting
  that matches *your transmitter*. Its `TXOffset` is where it transmits, so it matches *your receiver*. It is easy to
  turn the wrong knob.

## 4. The receive side

The TCXO also sets the receiver, so a radio that transmits low listens low too. In practice it matters much less:
the author's radio decoded every mode at 98 % or better across hotspot `TXOffset` settings from −4,900 to +350.
Leave `TXOffset` at 0. Change it only if you can hear the hotspot's FM ID but the radio decodes its digital
transmissions poorly, and then sweep it the same way while watching the radio's screen.

## 5. When the hotspot is shared

`RXOffset` applies to **every** radio the hotspot hears. The author's Yaesu FT2D was best at −700 and Frank's TH-D74 at
−1050. Moving the hotspot to −1050 for the Kenwood put the Yaesu 450 Hz off its own best point. YSF is tolerant, so the
Yaesu still worked. If two radios on one hotspot both use DMR, pick the middle of the overlap between their two V's.
If there is none, the radio that is out of specification needs its TCXO adjusted.

## 6. Repeaters

A repeater cannot be bent to meet you. If your radio is more than about 1 ppm off on 70 cm, expect the same symptoms
on a DMR, P25 or NXDN repeater as on an untuned hotspot, worst on DMR. The repeater owner is right to tell you to fix
the radio, not the repeater. Three things to do:

1. Find your error first with a hotspot (section 3). At 440 MHz, divide the hertz by 440 to get ppm. With an
   MMDVM_HS modem, the commanded value × 1.29 is roughly the hertz.
2. If it is inside about ±1 ppm (about ±450 Hz on 70 cm), the offset is not your problem. Look at the colour code,
   timeslot and talkgroup instead.
3. If it is larger, the fix is the TCXO adjustment (section 8).

Two more points about repeaters: Frank Mode on repeaters is less tested than on hotspots, and the TH-D74 holds its
carrier through the other DMR timeslot while you transmit. Both are in the manual's "What is not finished".

## 7. Menu 655 TX Freq Trim: leave it blank

Menu 655 (**[MENU] 6 5 5**) takes a signed number of hertz, −1500 to +1500, and was meant to shift the carrier of
Frank key-ups only (FM and stock D-STAR are never touched). It adds a constant offset to the modulation samples.

On the author's radio it **does not reach the air**. Measured on 2026-12-18:

* **BER:** 0, +450 and −450 Hz gave the same YSF BER (0.2–0.7 %). A real 450 Hz step would have made a V.
* **Frequency:** one RTL-SDR recording with four key-ups at 0, +450, 0, +450, fitted for the dongle's drift, measured
  **−74 Hz for +450 requested**, which is zero within the method.
* **The setting does arrive in the radio:** the DSP reads 450 back, so it is not a menu fault. The likeliest reason is
  that the radio's phase-locked loop pulls a steady offset back to the channel frequency.

Keep 655 **blank**. A long press of **[A/B]** clears it. Blank means "no trim". It may be removed in a later build.

## 8. The real fix: adjusting the TCXO (service mode)

The TH-D74 has a factory adjustment for its reference frequency. It is in Kenwood's TH-D74 service manual, section
4.4 (adjustment mode), items **001 "Frequency B/S Off"** and **002 "Frequency B/S On"**. After it, a radio within
specification needs little or no hotspot offset and works on repeaters. This section is an outline. Use the service
manual for the full procedure and its figures.

> **Read this first.** Opening the radio voids any warranty and breaks the case seals. The boards are joined by
> fragile flat cables. Adjustment values live in the radio's internal flash, **not in a Menu 800 backup**, so the
> values you write down are your only way back. If you are not comfortable with service work, ask a radio shop or
> an experienced friend. Billytech accepts no responsibility for damage done this way.

**What you need**

* A **frequency counter good to about 0.2 ppm** (90 Hz at 440 MHz), such as a GPS-disciplined counter, or an SDR
  locked to a GPS or 10 MHz reference. Kenwood's target is **439.900 MHz ±50 Hz**. A plain RTL-SDR will not do.
* **7.4 V at 3 A**, ideally through Kenwood's battery jig, with the voltage measured at the jig terminals.
* A **50 Ω dummy load**, with the counter fed from a sampler or attenuator after it, never directly from the
  antenna jack.
* Pen and paper.

**Outline**

1. Power off, battery off. Open the case to reach the component side of the TX-RX board. The adjustment mode is
   entered by shorting two test pads (SET and GND) next to the round microphone. The service manual shows where.
2. Connect the 7.4 V supply and the dummy load. Turn the radio **on**, then briefly short SET to GND. The screen shows
   `COMMON 000 / >Battery`. The backlight stays off, which is normal.
3. **Item 000 Battery:** look, do not change.
4. Go to **item 001**. **Write down the Stored value.** Transmit at low power in short bursts and turn the encoder
   until the counter reads 439.900 MHz ±50 Hz. A radio like the author's starts about 1.3 kHz low. Press **[A/B]**
   to store. Write down the new value.
5. Do the same for **item 002**.
6. **Touch nothing else.** In particular, the items named "TX Balance TCXO" are *modulation* balance, not frequency,
   despite the name. Do not press [MODE] (automatic filter calibration). Leave the power and deviation items alone.
7. Power off, remove the short, reassemble.

**Afterwards**

* Set your hotspot's `RXOffset` back to 0 and do the sweep in section 3 again. It should now land near 0 (or near
  whatever your hotspot's own error is).
* Make one call in each mode you use to a parrot and check the BER.
* Leave Menu 655 blank.

The author's radio has **not** been adjusted yet. Its hotspot runs `RXOffset=-1050` in the meantime. This guide will be
updated with the before and after numbers when it is.

## 9. Quick reference

| Situation | Do this |
|---|---|
| New hotspot, new radio | `RXOffset=0`, `TXOffset=0`, then sweep `RXOffset` in DMR (section 3) |
| DMR bad, YSF fine | sweep `RXOffset` |
| Two radios share the hotspot | pick the overlap of both sweeps (section 5) |
| Repeater, DMR/P25/NXDN bad | measure the error with a hotspot. More than ~1 ppm: adjust the TCXO (section 8) |
| Changed band (2 m ↔ 70 cm) | sweep again: the offset in hertz scales with the frequency |
| Menu 655 | blank. It does not move the carrier |
