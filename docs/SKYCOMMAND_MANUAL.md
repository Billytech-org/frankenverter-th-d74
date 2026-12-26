---
title: "Sky Command on the TH-D74"
subtitle: "Supplement to the Frank Mode operating manual: work your HF station from your handheld"
date: "Revision 2026-12-26 · Frank Mode with the Sky Command option · TH-D74, firmware V1.11"
---

# Read this first

This supplement is for a TH-D74 whose updater was patched with **Include Sky Command** ticked on the Frank Mode install page.
The standard build does not have these menus. Everything in the Frank Mode operating manual still applies.

> **Experimental.** Sky Command works in my TH-D74 emulator, where it runs a complete session against Kenwood's own TH-D72
> firmware acting as the Transporter. **It has not been on a real radio or on the air yet.** If you try it, start at low power
> into a dummy load, with somebody or something able to switch the HF rig off.

* It is **off** until you set Menu 657.
* It sends **nothing** until you press **[0]**. After a power cycle with Menu 657 on, it comes back waiting for [0] ●.
* To remove it, patch your updater again without the box and run that updater. Your settings stay.

In the text and tables, **●** means I have seen it work in the emulator, on the same firmware you get. **○** means it follows Kenwood's
manuals and I have not tried it.

# 1. What Sky Command is

Kenwood's **Sky Command System II** lets a VHF/UHF handheld work an HF rig from a distance. Three radios take part, or two if
the HF rig is a TS-2000 K type:

* the **Commander**: the handheld in your hand. Here, your TH-D74;
* the **Transporter**: a VHF/UHF radio next to the HF rig, wired to the rig's COM port and audio;
* the **HF rig**: a Kenwood rig that takes computer commands at 9600 bps.

Two frequencies carry everything:

| Frequency | Carries | Direction |
|---|---|---|
| the **link** (band A) | your key presses as short 1200 bps packets, the rig's answers, and your voice in FM with a tone | both ways |
| the **return** (band B) | the HF receiver's audio in FM, and the Transporter's CW ID | Transporter → you |

Frank Mode makes the TH-D74 a Commander for Kenwood's own Transporters. You change nothing on the Transporter or the HF rig
for it: set them up as Kenwood's manuals say. The TH-D74 can't be the Transporter itself, because it can't transmit on one band
while it receives on the other.

# 2. What you need

| Setup | Transporter | HF rig | Cables |
|---|---|---|---|
| **A** (simplest) | a TS-2000, TS-2000X or TS-B2000 of the **K type** (US): it has the Transporter built in | the same radio | none |
| **B** | TM-D710A/E, TM-D710GA/E, or a TM-V71A with an RC-D710 | TS-480, TS-570, TS-590, TS-870, TS-990, or a TS-2000 | three (section 5.4) |
| **C** | TH-D72A/E, TH-D7A G2.0 or TM-D700A | as B | three (section 5.4) |

Setup C with a TH-D72 is the one I tested, in the emulators ●. A and B follow Kenwood's manuals ○.

You also need two free simplex frequencies (section 3), a licence that covers what you do on HF, and a control operator at the
TH-D74 (section 9).

# 3. Choose the two frequencies

* The **link** goes on **band A**, the **return** on **band B**. Both FM, simplex, the same on both radios.
* A TS-2000 needs the link on 70 cm and the return on 2 m. With the others you may swap them.
* **Not on the factory frequency.** 144.000 MHz is in a segment where, in the US, the link may not transmit at all (section 9).
* Stay away from repeaters, calling frequencies, APRS (144.390 MHz in North America) and satellite segments.
* Check the pair for harmonics: listen on one frequency while you transmit on the other, both ways round.

# 4. Set up the TH-D74

## 4.1 Things to do by hand first

Kenwood's own Commanders do some of this for you. This version doesn't, so please don't skip it:

1. **Band A in FM**, on the link frequency, no shift. Not in DV or a Frank mode. **Band B in FM** on the return frequency.
2. **Set the squelch on both bands** so each closes on a quiet channel. If band A's squelch is open, the link looks busy and
   the TH-D74 waits for ever.
3. **APRS on**: press **[F]**, **[LIST]** until band A shows `APRS 12`, not `KISS 12`. The radio's packet modem only runs with
   APRS on.
4. **Turn automatic beacons off** (the APRS beacon method to `Manual`), or the radio will send APRS beacons on your link.
5. **Menu 506** (APRS data band) = **band A**. **Menu 110** (TX Inhibit) = `Off`.

## 4.2 The menus ●

| Menu | Item | Set to |
|---|---|---|
| 500 | My Callsign (Kenwood's APRS menu) | your call: this is the **Commander call** |
| **657** | **Sky Command** | `Off` / `Commander` |
| **658** | **Sky Transporter call** | the Transporter's call: your own call with an SSID, like `N0CALL-1`. It must differ from Menu 500 |
| **659** | **Sky Tone** | the tone that keys the HF rig. 88.5 Hz unless you change it on both radios |

* **658**: type with the keypad letters. **[0] twice types the `-`.** [ENT] stores it.
* **659**: type the digits, **[0] twice for the decimal point**: `88.5`. [ENT] stores it. A tone the radio doesn't have beeps.
* **657** takes effect as soon as the cursor is on an option. If it beeps and stays `Off`, Menu 500 or 658 is empty or
  `NOCALL`, or the two calls are the same.

![Menu 657 with the cursor on Commander. Emulator screen.](img/sky_s5b_657_commander.png)

**Your own tone setting is safe.** While the Commander runs, band A sends the Sky tone with your voice and no tone with the
command packets. That matters: the Transporter keys the HF rig when it hears the tone. `Off` gives you your setting back.

# 5. Set up the Transporter

It needs the **same two calls, the same tone and the same two frequencies**, 1200 bps, and squelch set on both bands.

| On the TH-D74 | Means | TS-2000 | TM-D710/G ¹ | TH-D72 | TH-D7A G2.0, TM-D700A |
|---|---|---|---|---|---|
| Menu 500 | Commander call | 62A | 700 | 500 | 4-1 |
| Menu 658 | Transporter call | 62B | 701 | 501 | 4-2 |
| Menu 659 | tone | 62C | 702 | 502 | 4-3 |
| – | mode | 62E `T-PORTER` | 703 `TRANSPORTER` | 503 `Transporter` | 4-4 `TRANSPORTER` |

¹ I expect a TM-V71A with an RC-D710 to use the same numbers. Check its manual.

## 5.1 TS-2000 K type

Menu 62D = 1200 bps, Menu 46 = `SUB`. The **main** transceiver goes on the return frequency (2 m), the **sub** receiver on the
link (70 cm), both FM, squelch set on both. Set 62E last. No cables.

## 5.2 TM-D710 family

The data band is the link, the other band the return. The COM cable goes to the PC port through a PG-5G. Set 703 last.

## 5.3 TH-D72

**Band A is the link and band B the return.** The COM jack takes Kenwood's E30-3400 cable. Set 503 last; the screen shows
`SKY TRP`.

## 5.4 The HF rig and the cables (setups B and C)

* COM port at **9600 bps, 1 stop bit** (TS-480: Menu 56).
* CW **side-tone audible**: the Transporter identifies through it.
* A TS-2000 behind another Transporter: Menu 62E = `CLIENT`.
* Give the Transporter its own power supply.

| Cable | From | To | Notes |
|---|---|---|---|
| Data | Transporter COM | rig COM | RS-232, **crossed** |
| HF receive audio | rig EXT SP | Transporter MIC or data input | pad: 470 Ω in series, 3.9 Ω across |
| HF transmit audio | Transporter SP | rig MIC | the same pad |

There is no PTT wire: the Transporter keys the rig by command. Check every pin in your own rig's manual before you solder.
Start with the rig's AF gain at 9 o'clock.

# 6. Your first session

Do this at low power into a dummy load.

1. Rig on, Transporter in Transporter mode.
2. TH-D74: section 4.1 done, then Menu 657 = `Commander`. The top line says `SKY Push [0] to start` ●.

   ![The Commander waiting for [0]. Emulator screen; it is still on 144.000, which you would not use.](img/sky_emu_prompt.png)

3. Press **[0]**. It checks the rig (`HF check...`), reads it (`sync...`), then shows it: `SKY 14.195.00 USB` ●.
4. Press **[2]** to hear the HF receiver on band B. You will hear the Transporter's CW ID too.
5. Tune with the **knob**, or type a frequency: **[ENT] 0 7 0 7 4 [ENT]** is 7.074 MHz ●. The first digit is tens of MHz.

   ![Typing 7.074 MHz. The dashes are digits still to come. Emulator screen.](img/sky_emu_entry.png)

6. Hold **PTT** on band A and talk. The Transporter hears the tone and keys the rig. Identify on HF as always.
7. When you're done: Menu 657 = `Off`, turn the Transporter off, and put your APRS settings back.

# 7. The keys

They follow the TH-D72. They work **on the main screen** while the Commander runs. **[F]**, **[MENU]** and **[MONI]** keep
their normal jobs, and so does every key inside a menu.

| Key | Does | |
|---|---|---|
| **[0]** | start, or read the rig again | ● |
| **[1]** | HF rig power off / on | ● |
| **[2]** | HF audio on the return frequency on / off | ● |
| **[3]** | mode: USB → CW → FM → AM → LSB | ● |
| **[4]** / **[5]** | RIT / XIT on or off | ● |
| **[6]** | clear the RIT/XIT offset | ● |
| **[7]** | split: transmit on VFO A → B → memory | ● |
| **[8]** | copy the memory channel to the VFO (memory mode) | ● |
| **[A/B]** | VFO A ↔ B | ● |
| **[#PF2]** | VFO ↔ memory | ● |
| **▲ ▼** | RIT/XIT offset ±10 Hz; in memory mode, channel up / down | ● |
| **knob** | tune: 10 Hz a click on SSB and CW, 1 kHz on FM and AM | ● |
| **◀ ▶** | the same, one click at a time | ● |
| **[ENT]** digits **[ENT]** | go to a frequency; in memory mode, two digits for a channel | ● |
| **[\*MHz]** | fast tuning on / off (100 times faster on SSB, 10 times on FM) | ● |
| **PTT** | talk, with the Sky tone | ● |

* **One command at a time.** Allow about a second for each: the packet goes out and the rig's answer comes back. Keys pressed
  while it waits are ignored, and quick turns of the knob become one frequency change.
* There is **no S-meter**, as on Kenwood's Commanders. Every reading would be another transmission.

# 8. What the screen tells you

The top line shows each message for a few seconds. The small box on band A, where `APRS 12` normally is, stays up.

![Band A showing the HF rig on 7.074 MHz, with frequency and mode in the box at the top right. Emulator screen.](img/sky_synced.png)

| Top line | Box | Means |
|---|---|---|
| `SKY Push [0] to start` | `SKY [0]` | ready; nothing sent yet |
| `SKY HF check...`, `SKY sync...` | `SKY HF?`, `SKY SYNC..` | asking the rig |
| `SKY 14.195.00 USB` | `14.195.00 U` | the rig. `B` = VFO B, `SP` = split, `R` / `X` = RIT / XIT |
| `SKY HF off: [1] on` | `SKY HF OFF` | the rig is off |
| `SKY no answer [0]` | `SKY NO ANS` | nothing came back; [0] tries again |

**The big digits** on band A show the HF frequency in MHz (`14.195`, `7.074`) once the rig has answered, and go back to band A's own
frequency when you leave. The mode and the last two digits are in the box.

## If it doesn't work

| You see | Check |
|---|---|
| A beep, and 657 stays `Off` | Menus 500 and 658: both filled in, different, not `NOCALL` |
| `SKY APRS off: F+LIST`, box `SKY NO APRS` | APRS is off: press [F], [LIST]. The same box appears for KISS and for APRS at 9600 bps; the top line says which |
| `SKY TX inhibit [0]` | Menu 110 is `On`: set it `Off`, then press [0] |
| `no answer [0]` | link frequency, calls swapped, 1200 bps, the Transporter's squelch and mode |
| `HF off` and [1] does nothing | the COM cable, 9600 bps; a TS-2000 must be in `CLIENT` |
| No HF audio | press [2]; band B's frequency and squelch; the rig's AF gain |
| Commands are slow | the link is busy, or noise opens band A's squelch |
| PTT doesn't key the rig | Menu 659 and the Transporter's tone must match |
| The rig keys on every key press | the Transporter is keying on any signal: turn its tone squelch on |

# 9. Rules and security

**This is not legal advice.** Kenwood says Sky Command may not be permitted in some countries. For the United States, as I read
FCC Part 97:

* The link is an **auxiliary station** (§97.201). It may not use 144.0–144.5, 145.8–146.0, 219–220, 222.00–222.15, 431–433 or
  435–438 MHz.
* A **control operator** must be at the Commander and able to stop the HF transmitter (§97.109, §97.213).
* If the link fails, the rig may not keep transmitting for more than **3 minutes** (§97.213). Set the rig's own transmit
  time-out timer.
* **Identify on HF** as always. The Transporter also sends its call in CW about every 10 minutes, without the SSID, so its call
  must be your own.
* You use **your** HF privileges. Neither radio knows your licence class.

**Sky Command has no password. That is Kenwood's design.** The Transporter obeys any packet that carries your Commander call, so
anyone who hears your link could tune, key or switch off your rig. Keep the frequencies to yourself, listen while you operate, and
**turn the Transporter off when you're done**.

# 10. What isn't there yet

* No real radio and no on-air test.
* The radio doesn't stop APRS beacons, leave KISS or switch band A to FM for you (section 4.1).
* No full Sky Command screen: only the top line, band A's box and the message texts.
* No Transporter mode.

If you try it, please tell me what worked and what didn't: billytech.org/report.

*Not affiliated with, endorsed by or supported by JVCKENWOOD. Kenwood and Sky Command are its trademarks.*
