---
title: "Sky Command on the TH-D74 — Quick Reference"
subtitle: "Frank Mode with the Sky Command option · firmware V1.11 · rev 2026-12-26"
---

# Sky Command quick reference · TH-D74 as the Commander

**EXPERIMENTAL: works in the emulator, not on a real radio or on the air yet.** Only in updaters patched with *Include Sky
Command*. Off until Menu 657; sends nothing until **[0]**. Full story: the Sky Command supplement.
**●** seen working in the emulator.

## Before you start (by hand, every time)

1. **Band A = link**, FM simplex. **Band B = return**, FM simplex. Same pair on the Transporter. **Squelch closed** on both.
2. **[F] [LIST]** until band A shows **`APRS 12`** (not KISS). Beacons **Manual**. Menu 506 = band A. Menu 110 = `Off`.
3. US: the link may **not** use 144.0–144.5, 145.8–146.0, 219–220, 222.00–222.15, 431–433, 435–438 MHz.

## Menus

| | TH-D74 | TS-2000 K | TM-D710/G | TH-D72 | TH-D7A G2, D700A |
|---|---|---|---|---|---|
| Commander call | **500** | 62A | 700 | 500 | 4-1 |
| Transporter call (your call + SSID, not the same) | **658** ([0][0] = `-`) | 62B | 701 | 501 | 4-2 |
| Tone that keys the rig (88.5) | **659** ([0][0] = `.`) | 62C | 702 | 502 | 4-3 |
| Mode, **set last** | **657** `Commander` | 62E `T-PORTER` | 703 | 503 | 4-4 |

**TS-2000:** 62D 1200 bps, 46 `SUB`, main = return (2 m), sub = link (70 cm), no cables. **TH-D72:** band A = link, B = return.
**Rig on a cable:** COM 9600, 1 stop bit; crossed data cable; CW side-tone audible; audio pads 470 Ω / 3.9 Ω; TS-2000 = `CLIENT`.

## Start and stop

657 = `Commander` → `SKY Push [0] to start` → **[0]** → `SKY 14.195.00 USB` → **[2]** = HF audio → **PTT** to talk.
**Stop:** 657 = `Off`, **turn the Transporter off**, put your APRS settings back.

## Keys (main screen only)

| Key | Does | | Key | Does | |
|---|---|---|---|---|---|
| **[0]** | start / read the rig | ● | **[A/B]** | VFO A ↔ B | ● |
| **[1]** | rig power off / on | ● | **[#PF2]** | VFO ↔ memory | ● |
| **[2]** | HF audio on / off | ● | **▲ ▼** | RIT/XIT ±10 Hz; memory ±1 | ● |
| **[3]** | USB → CW → FM → AM → LSB | ● | **knob** | tune 10 Hz (FM/AM 1 kHz) | ● |
| **[4] [5]** | RIT / XIT | ● | **◀ ▶** | one click | ● |
| **[6]** | clear offset | ● | **[\*MHz]** | fast tuning | ● |
| **[7]** | split | ● | **[ENT] 0 7 0 7 4 [ENT]** | 7.074 MHz | ● |
| **[8]** | memory → VFO | ● | **PTT** | talk (keys the rig) | ● |

One command at a time, about a second each. **[F] [MENU] [MONI]** work as normal.

## If it doesn't work

| You see | Check |
|---|---|
| Beep, 657 stays `Off` | 500 and 658 filled in and different |
| `SKY NO APRS` | [F] [LIST] until `APRS 12` |
| `SKY TX inhibit [0]` | Menu 110 = `Off`, then [0] |
| `no answer [0]` | frequency, calls swapped, Transporter mode and squelch |
| `HF off`, [1] does nothing | COM cable, 9600; TS-2000 = `CLIENT` |
| No HF audio | [2]; band B frequency and squelch; rig AF gain |
| PTT doesn't key the rig | tone: 659 = the Transporter's |
| Rig keys on every key press | the Transporter's tone squelch is off |

## Safety

First try: **low power, dummy load.** A control operator stays at the TH-D74. Set the rig's transmit time-out (3 minutes at most).
**There is no password:** anyone sending with your call can control the rig. Identify on HF as always.
