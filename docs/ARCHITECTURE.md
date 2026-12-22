# What runs where: the DSP does the radio, the ARM does the radio's furniture

Written 2026-12-15, because the repository had no single statement of this and `docs/BUDGET.md` — which is about
the *budget for new features* — reads from a distance as though the interesting work is ARM-side. It is not.
**FrankenVerter is DSP code.** Every one of the five modes is implemented in C running on the TH-D74's C674x,
and the ARM patch exists to put menus, badges and a transmit gate around it.

## The split, in numbers

| | Source | Compiled | What it is |
|---|---|---|---|
| **DSP** (C674x, 288 MHz) | **9,053 lines** — `franken/` 6,100, `src/` 2,094, `dsp/hook/fv_hook.c` 859 | **`.text` 0x3AA80 = 240,768 B** (CW build 0x3ADC0 = 241,088) | **the radio**: demodulation, synchronisation, FEC, the vocoders, modulation |
| **ARM** (ARM926EJ-S) | **3,064 lines** — `arm/patch/` | code **0x9E38 = 40,504 B** as of 2026-12-16 (was 0x5C74 = 23,668 before the contact log, the CW decoder, the screen line and the microSD writer) | menus, the mode badge, the transmit gate, CAT, settings |
| **host** | Franken-Suite, `tools/`, `host/`, `web/` | — | codeplugs, updaters, seeders, the browser patcher |

**The DSP module is ten times the size of the ARM patch and carries five times the source.** That ratio is the
architecture: the ARM patch cannot decode anything and never sees a sample.

## Why the DSP, and not a vocoder chip

The TH-D74 has **no vocoder chip**. Its C674x does GMSK and AMBE itself from the McASP sample streams, which is
the whole reason Frank Mode is possible at all — there is a general-purpose DSP in the signal path with spare
cycles, so new modes are a software question rather than a hardware one. With DV receive running the DSP is about
**14 % busy at 288 MHz**, so roughly 80 % is free.

## What the DSP actually does

It is handed float32 blocks and hands them back — `fv_rx_f32` and `fv_tx_f32`, 24 samples (0.5 ms) at a time from
the Swi at `0x11814E20`:

| Stream | McASP | Rate | Our use |
|---|---|---|---|
| FM discriminator, band A / B | AXR0 slot 0 / 1 | 48 kHz | **receive input** |
| Microphone during transmit | AXR0 slot 0 | 48 kHz | **transmit input** |
| Speaker | AXR1 slot 0 | 48 kHz | **decoded voice out** |
| TX modulation (two-point modulator) | AXR1 slot 1 | 48 kHz | **4FSK / GMSK out** |

Everything between those two columns is ours, per mode:

* **DMR** — 4FSK demod, sync and polarity, BPTC/Golay/Hamming FEC, embedded LC, two timeslots, AMBE+2 72-bit.
* **P25 Phase 1** — C4FM, NID/NAC, Reed-Solomon and the Golay/Hamming layers, **IMBE 144-bit**.
* **NXDN** — 4FSK at 4800, LICH, SACCH/FACCH1 with its convolutional code and scrambler, AMBE+2 49-bit.
* **YSF** — FICH with its own Golay, V/D mode 2 voice interleave and FEC, AMBE+2 49-bit.
* **M17** — 4FSK, LSF with convolutional coding and puncturing, the QPP interleaver, **Codec 2 3200**.
* **POCSAG** — 2-FSK, BCH(31,21). Written and verified off-air, **compiled out of the image for room**.
* Plus the shared front end: filters, slicer, clock recovery, rate changes 48↔24 and 48↔8 kHz, and the
  **clean-room vocoders** (`src/fv_voc_own.c`), which is why the radio image links no third-party code.

## What the ARM patch does

Nothing that touches a sample. `arm/patch/` is: the Frank menu items (650–655), the mode badge on the display,
the four-way transmit safety gate, the `FK` CAT commands, the settings block reader/writer, and the mode-select
key handling. It is glue and furniture — important furniture, since a user cannot reach any of the above without
it, but it is not the radio.

This is also why the feature budget splits the way `docs/BUDGET.md` describes: caller ID, country flags, a boot
logo and a trim menu are **ARM-side**, where 1,099,396 bytes are free, while anything touching a signal is
**DSP-side**, where the usable contiguous hole is **1,176 bytes**. Those two facts are about *where new features
land*. They say nothing about where the existing work lives, and this file exists so nobody reads them that way.

## The consequence worth remembering

Every hard problem this project has had has been a DSP problem: the DMR polarity inference (m46–m51), the NXDN
SACCH-NS and RDCH faults, the transmit frequency trim as a DC term in `fv_tx_f32`, the r24 hard-bit lag, the
vocoder rewrite. The ARM side has produced menus and badges and one genuinely useful discovery — that the stock
firmware's own settings write at `0xC00108DA` could be reused, so Frank never programs flash itself.
