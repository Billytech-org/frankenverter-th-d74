# Every signalling field Frank Mode transmits

Frank Mode presents five air interfaces to a radio that believes it is transmitting D-STAR. The voice payload is
the easy half: it either decodes or it does not, and a vocoder fault is audible. The signalling half - sync words,
headers, call setup, the fields that say *who is calling, on what, and which frame this is* - fails differently.
A receiver that dislikes one field does not complain. **MMDVMHost's `CYSFControl::writeModem` returns `false`
without logging on a FICH it cannot decode, on a header payload whose CRC fails, and on a late entry whose call
sign never arrived.** Three ways to be thrown away in silence, on one mode, in one function.

That silence cost two days. This file is the answer to "which fields do we send, where did each value come from,
and how do we know it is right" - written after a hard-coded YSF FICH constant sent `BN = 2` in every frame of
every transmission for weeks while four tests watched.

## 1. How a header gets verified here

Reading the spec is not verification; neither is a loopback. Our receiver `franken/dv_rx.h` shares every
convention with our transmitter, so a loopback test confirms only that we are self-consistent. Both faults that
reached the air - the transmit polarity and the YSF FICH - passed every loopback.

What works is comparing against **a transmitter the target receiver demonstrably decodes**, in one capture, at
one gain, in the same minute:

1. Record the band with an RTL-SDR while a known-good radio and Frank both transmit, and while the hotspot logs
   what it decodes. The hotspot's log identifies which burst is whose - the gap from an RF transmission to its
   parrot echo pins the pairs (2.21 s in the log; 2.30 s and 2.18 s in the 2026-12-12 capture).
2. Demodulate both, decode both with **our** decoder, and compare field by field.
3. A field where we differ from a transmitter the receiver accepts is a defect, whatever the spec says. A field
   where our decoder reads the other radio correctly is a convention we share with it, and is evidence our
   encoder is right too.

Step 2 is the one that pays: `tests/emu/ysf_frames` reading `N0CALL` out of an FT2D's frames proved our whole
FICH / Golay / interleave / CRC chain matches Yaesu's, which is what let the comparison in section 2 be trusted.

`tools/devscan.py` finds the bursts, `tools/c4fm_sync.py` settles polarity and frame cadence, `tools/modlevel.py`
measures the four levels, `tests/emu/ysf_demod.py` + `tests/emu/ysf_frames` decode YSF frames and print every
FICH byte.

## 2. YSF (V/D mode 2) - one defect, found and fixed

Frame, 960 bits in 100 ms: `sync 40 | FICH 200 | 5 x 144`. `franken/dv_ysf.h`, transmitter `dv_tx_ysf_hdr` and
`dv_tx_ysf_voice` in `franken/dv_tx.h:169`.

Measured from the 2026-12-12 capture (`docs/ONAIR_20261212.md`), every FICH byte of three transmitters:

| transmitter | header | voice | terminator | BN | BT | header FN/FT |
|---|---|---|---|---|---|---|
| MMDVMHost (its own parrot) | `20 07 16 00` | `60 xx 16 00` | - | 0 | 0 | 0 / 7 |
| Yaesu FT2D | - | `60 xx 02 00` | `A0 06 02 00` | 0 | 0 | 0 / 6 |
| **Frank, before** | `22 62 02 00` | `62 xx 02 00` | `A2 62 02 00` | **2** | **1** | **4 / 2** |
| **Frank, after** | `20 07 02 00` | `60 xx 02 00` | `A0 07 02 00` | 0 | 0 | 0 / 7 |

Two defects in one hard-coded initialiser:

* **`BN = 2` in every frame.** Block number 2 of a total of 0. Both real transmitters send 0.
* **Header and terminator said `FN 4 / FT 2`** - frame 4 of 2 - where both real transmitters carry `FN 0` and the
  same `FT` as their own voice frames. `0x62` in byte 1 of the header is the comm frame's *byte 0* shifted one
  place: a copy-paste, not a measurement.

Byte 2 legitimately differs: MMDVMHost sets `MR = 2` and `VoIP = 1` because it is a repeater. The FT2D sends
`0x02`, and so do we.

Fields we send, all confirmed against the FT2D: `FI` HEADER / COMM / TERM, `CS` 2, `CM` 0 (group - MMDVMHost maps
`YSF_CM_GROUP1/2` to destination `ALL`), `DT` 2 (V/D mode 2), `DG-ID` from the settings block (default 0, which is
what the hotspot logged for the FT2D), `SQL` 0, `FN` 0..7 with `FT` 7. CSD1 = destination + source call sign,
CSD2 = spaces. Comm frames carry the destination at FN 0 and the source at FN 1; FN 2-7 are spaces, which the
FT2D also sends (MMDVMHost fills FN 2-3 with its own call sign, and both real transmitters put binary data in
FN 6-7; neither is required).

Guarded by `tests/txframes_test.c` (every field of the header, the terminator and all eight voice frames against
the measured bytes) and `tests/emu/b_dsp.py tx_fich()` (the same bytes, read back out of the image the build
produced, off the emulated air).

## 3. DMR - checked, no defect found

Burst, 264 bits in 27.5 ms: `info 98 | slot type 10 | sync or EMB+LC 48 | slot type 10 | info 98`.
`franken/dv_dmr.h`, transmitter `dv_tx_dmr_lc` / `dv_tx_dmr_voice` (`franken/dv_tx.h:52`).

| field | value | why |
|---|---|---|
| sync | `MS_VOICE 0x7F7D5DD57DFD`, `MS_DATA 0xD5D7F77FD757` | **MS sourced**, correct for a subscriber; a hotspot in simplex (DMO) looks for exactly these. BS and TS1/TS2 sync words exist in the header and are not used by the transmitter. |
| data type | 1 voice LC header, 2 terminator with LC | ETSI TS 102 361-1 9.3.18 |
| colour code | settings, default **1** | the hotspot's `ColorCode=1` |
| LC: PF | 0 | not protected |
| LC: FLCO | 0 group, 3 unit-to-unit | set from the route (`dv_tx_dmr_private`) |
| LC: FID | 0 | standard / ETSI feature set |
| LC: service options | 0 | no emergency, no privacy |
| LC: destination, source | 24-bit, from the settings block | |
| embedded LC, LCSS over bursts A-F | `0, 1, 3, 3, 2, 0` | single / first / continuation / continuation / last / none - burst A carries the sync instead, F carries a null EMB |
| CACH | not sent | correct: CACH belongs to a repeater's outbound path, not to an inbound burst |

`dmr_build_voice` puts the sync in burst A only and the EMB + embedded LC fragment in B-E, which is right.

**Open:** in simplex, which timeslot the hotspot ascribes to the transmission. Our v1 settings carry a timeslot
(default 2) and nothing has measured what MMDVM's DMO receiver does with it.

## 4. P25 Phase 1 - checked, one cosmetic question

`franken/dv_p25.h`, transmitter `dv_tx_p25_hdu` / `dv_tx_p25_ldu` / `dv_tx_p25_tdu` (`franken/dv_tx.h:70`).

| field | value | why |
|---|---|---|
| frame sync | `0x5575F5FF77FF` (48 bits) | TIA-102.BAAA-A table 8-1 |
| NID: NAC | settings, default **0x293** | the hotspot's `NAC=293` |
| NID: DUID | HDU 0, LDU1 5, LDU2 10, TDU 3 | TIA-102.BAAA-A 8.5 |
| HDU info (15 bytes) | MI 0-8 zero, MFID 9 zero, **ALGID 10 = 0x80 clear**, KID 11-12 zero, TGID 13-14 | |
| LDU1 link control | LCF **0** (group voice channel user), MFID 0, service options 0, 16-bit TGID, 24-bit source | LCF 3 would be unit-to-unit |
| LDU2 encryption sync | MI 0, **ALGID 0x80 (clear)**, KID 0 | matches the HDU |
| low-speed data | zero | |
| status symbols | a `00` dibit after every 70 data bits | position is from the spec; **the value is a convention** |

**Open, cosmetic:** the status symbol value. A subscriber on an inbound channel conventionally sends `01`
("unknown"); we send `00`. Receivers strip status symbols by position - MMDVMHost's `CP25Utils` and the modem
firmware both do - so this cannot stop a decode, and nothing has measured it.

## 5. NXDN - NXDN-1 found and fixed 2026-12-15; the no-call-declared fault was `[NXDN] Id`, 2026-12-17

Read 5.6 first. Sections 5.3 to 5.5 are the record of how the second fault was chased and what was
wrongly blamed on the way; 5.7 is what is still open after it.

Frame, 384 bits in 80 ms: `FSW 20 | LICH 16 | SACCH 60 | two halves of 144`. `franken/dv_nxdn.h`, transmitter
`dv_tx_nxdn_voice` / `dv_tx_nxdn_msg` (`franken/dv_tx.h`). 4800 bit/s, 2400 symbols/s - the narrow variant, and
the only one we implement: our Voice Call Option sends Transmission Mode `000` = 4800 bps / EHR (TS 1-A 6.5.13),
and nothing in this repo has ever built a 9600 bit/s NXDN frame.

**The specification is public.** NXDN TS 1-A Ver. 1.3 (November 2011), *NXDN Technical Specifications, Part 1:
Air Interface, Sub-part A: Common Air Interface*, JVC KENWOOD / Icom, is reachable as a PDF and was fetched
from the web on 2026-12-15 from `qsl.net/kb9mwr/projects/dv/nxdn/NXDN-TS-1-A_v0103.pdf` (also
mirrored in several public repositories). Every clause cited below is from it. **Nothing here is recalled.**

### 5.1 What we transmit, field by field

| field | our value | clause |
|---|---|---|
| FSW | `0xCDF59` (20 bits) | 4.4.4 **table 4.4-2** - "HEX CDF59", symbols `-3 +1 -3 +3 -3 -3 +3 +3 -1 +3`, so the dibit map is `01`→+3 `00`→+1 `10`→-1 `11`→-3 |
| LICH RF channel type | **2 = RDCH** | 4.2.1, 4.3.1.3: RDCH is the *RF Direct Channel* "used in a **conventional** system". RTCH and RCCH belong to a trunked one |
| LICH functional channel (USC) | **2 SACCH superframe** on voice, **0 SACCH-NS** on the announce and the release | 5.2 table 5.2-1 |
| LICH option (steal) | 3 no steal on voice, 0 both halves FACCH1 on the announce and the release | table 5.2-1 steal flag |
| LICH direction | 0 inbound | table 5.2-1 |
| LICH parity | 1 bit **even parity over the 4 most significant bits** | **4.5.3 (2)** |
| SACCH SR structure | 3 2 1 0 over the superframe (1/4 head → 4/4), **0 single** on a non-superframe frame | 6.3.1 **table 6.3-2** |
| SACCH RAN | settings, default **1** | 6.3.2 table 6.3-3; the hotspot's `RAN=1` |
| SACCH message, superframe | the 72-bit VCALL, 18 bits a frame | 6.3.3 |
| SACCH message, non-superframe | **IDLE (`01 0000`), one octet, the rest null** | 6.3.3, table 6.4-12, figure 6.4-41, 9.1 |
| layer 3 VCALL | MT `00 0001`, call type 1 conference (= group), 16-bit source and destination | table 6.4-1, figure 6.4-1, table 6.5-8 |
| layer 3 TX_REL | MT `00 1000`, on FACCH1 | table 6.4-1 (`FA1`/`FA2` - **never** `SA`), figure 6.4-6 |
| Voice Call Option | 0 = half duplex, 4800 bps / EHR | 6.5.13 table 6.5-9 |

**Open, cosmetic:** our TX_REL carries Call Type `001` Conference, the same value as the VCALL it releases.
Table 6.5-8 defines `010` **Unspecified Call** with the note "This value is used only in a TX_REL message", which
reads as the value reserved *for* TX_REL rather than one TX_REL must use; MMDVMHost does not look at it (its
`getIsGroup` reads only bit 7 of the octet, which is 0 either way) and when it fabricates a trailer from a VCALL
it keeps the VCALL's call type. Not measured, not changed, recorded so nobody has to re-derive it.

The LICH octet is therefore `0x81` on the announce and release frames and `0xAC` on voice frames - table 5.2-2's
inbound rows "Voice Call Transmission: non-superframe SACCH, two FACCH1s" and "superframe SACCH, VCH Only", with
RDCH substituted for the table's RTCH because this is a conventional channel.

### 5.2 NXDN-1: the SACCH-NS layout, and what we had wrong

TS 1-A **4.3.2.2 and figure 4.3-8 "SACCH Channel Mapping"** settle the shape of a transmission:

> A superframe structure in a 4-frame unit is adopted during transmission, and **non-superframe structure in a
> single frame unit is adopted at the beginning and end of transmission.**

The figure draws it: `SA (Single)` at "Beginning of Transmit", then `SA-1/4 SA-2/4 SA-3/4 SA-4/4` repeating, then
`SA (Single)` at "End of Transmit". The single frames are **USC 0 0 = SACCH (Non-Superframe Structure)**.

And **6.3.3 "Combining SR and Message"** settles what that single SACCH carries:

> For the SACCH with superframe structure, the 72-bit message is divided into four 18-bit data, and the SR is
> added to the head of each 18 bits. **For the SACCH without superframe structure, the bit length of the message
> is substantively 18 bits but not 72 bits** and the SR is added to the head of 18-bit message.

So the SACCH information field is 26 bits in both cases - `SR` (2-bit Structure + 6-bit RAN, figure 6.3-1) then
the message - but the *message* is a different field: one quarter of a 72-bit layer-3 message in a superframe, a
whole standalone 18-bit message outside one. With Structure `0 0`, which table 6.3-2 reads as "4/4 SACCH (last)
**or single SACCH**". Of 6.4.1's call-control messages only **IDLE** (6.4.1.33; table 6.4-12 lists it inbound on
RTCH/RDCH as `01 0000`) fits 18 bits at all: it is one octet (figure 6.4-41). The remaining ten bits are spare,
and 9.1 says a spare field transmits the null pattern.
The call setup itself rides the two FACCH1s, which is what the steal flag `0 0` is for - and
TX_REL is an `FA1`/`FA2` message in table 6.4-1, never carried in a SACCH at any time.

Three things were wrong, all in `dv_tx_nxdn_msg`:

1. **The announce and release frames claimed USC = SACCH superframe** (`2`), inside a frame that is not part of
   a superframe.
2. **Their SACCH carried one quarter of the 72-bit VCALL under a counting-down Structure field** - `1/4`, then
   `2/4` on the terminator - which is a superframe fragment with nothing to belong to. It should be Structure
   `0 0` and a single IDLE.
3. **The RF channel type was RTCH** on every NXDN frame we have ever transmitted: a trunked system's traffic
   channel, on a conventional channel. It is now RDCH.

(3) was not in the original finding and it matters more than it looks, for a reason that is not in the
specification: MMDVMHost's `CNXDNLICH::getParity` is not a parity calculation but a hard-coded switch that
returns true only for the LICH high nibbles `0x80` and `0xB0`. That agrees with 4.5.3's even parity for every
nibble of even weight and for those two, and **disagrees for `0x40` = RTCH + SACCH-NS**. Fixing (1) and (2)
without (3) would have produced a correctly-coded frame whose LICH MMDVMHost rejects, and the fix would have
failed on the air for a third reason. With RDCH all four USC values agree with both.

The numbering `SACCH_NS = 0`, `UDCH = 1`, `SACCH_SS = 2`, `SACCH_SS/Idle = 3`, carried here as "recalled, not
verified" since 2026-12-13, **is table 5.2-1 verbatim.** MMDVMHost's `NXDNDefines.h` agrees with it.

### 5.3 What the evidence for the fix is, and what it is not

Read section 8 first. The fix is guarded by `tests/test_nxdn_ts1a.py` and `tests/txframes_test.c`, and the
decode in the former is done by **`third_party/mmdvm-nxdn/mmdvmnxdn.py`** - a transcription of MMDVMHost's own
NXDN receive path (`NXDNLICH`, `NXDNSACCH`, `NXDNFACCH1`, `NXDNLayer3`, `NXDNCRC`, `NXDNConvolution`, the
`SCRAMBLER` table and the `processVoice` dispatch), GPL-2.0-or-later, in `third_party/` for the same reason
`mmdvm-rx` is. `build/nxdn_dump` writes the air bits; that reads them back. Nothing of ours decodes them.

Checked along the way, and all of it bit-exact with MMDVM: the 384-bit scrambler sequence (our PN9 `x^9 + x^4 +
1` preset `0x0E4` reproduces all 48 bytes of MMDVM's `SCRAMBLER` table exactly), the SACCH puncture list
`{5,11,…,71}` and 5 x 12 interleave, the FACCH1 puncture list `{1,5,…,189}` and 9 x 16 interleave, CRC-6
(`0x27`, preset all ones) and CRC-12 (`0x80F`, preset all ones), the K = 5 convolutional polynomials
`G1 = 1 + D^3 + D^4` and `G2 = 1 + D + D^2 + D^4` with G1 first, the LICH dibit form, and the layer-3 octet
layout. None of that was the defect; all of it is now known rather than assumed.

**What this is not: an off-air NXDN fixture.** There is no capture of somebody else's NXDN radio in this repo
and none was obtainable on 2026-12-15 - `tests/data/` has `air_ysf_ft2d.pcm`, `air_ysf_mmdvm.pcm`,
`air_dmr_mmdvm.pcm` and the Commons POCSAG recording, and no NXDN. A transcription of the target receiver is a
*second implementation*, not a *measurement*: it rules out the whole class of faults where our encoder and our
decoder agree with each other and with nothing else, and it cannot rule out a fault we share with MMDVM, or
anything the hotspot's own build does differently. **The measurement that would settle it is an RTL-SDR capture
of the hotspot transmitting NXDN** (it can, since 2026-12-14 - `docs/ONAIR_20261214.md` section 9.1), demodulated
and decoded field by field exactly as section 1 describes for YSF. That capture has not been taken.

### 5.4 A correction to the on-air account, and what is still unexplained

`docs/ONAIR_20261214.md` section 4 reads the hotspot's `NXDNRX: found sync in Data, pos 0` as MMDVMHost
"classifying every frame as `Data`" because the LICH said so. **That reading is wrong.** `Data` there is the name
of a state in the *modem* firmware (`NXDNRXS_DATA` in MMDVM_HS's `NXDNRX.cpp`), not a verdict about a frame: the
modem never looks at the LICH at all. It means "sync re-found while already locked", and it is printed for every
frame of a transmission the host goes on to decode perfectly. The log proves the modem locked and forwarded 67
frames; it says nothing about why the host did not open a call.

Worse for the old story, running the pre-fix frames through the MMDVMHost transcription shows that **current
MMDVMHost master would have opened a call on them** - as a `received RF late entry`, off the FACCH1 in that
superframe-SACCH frame - and would then have let the call time out, because the old terminator is not a frame on
which TX_REL is honoured. With the fix it logs `received RF header` on the first frame and `end of transmission`
on the last. That is a real improvement and it is what the specification asks for, but it is **not** an
explanation of 67 silent frames, so the fix may not be sufficient on the air.

The leading remaining hypothesis is **`SelfOnly`**. In `CNXDNControl::processVoice`, a source id that
`isAllowed()` refuses puts the state machine in `REJECTED` and returns - with no log line of any kind, for the
rest of the transmission, exactly as observed.

**Both halves of that hypothesis were checked on 2026-12-17, and the id was worse than this paragraph said.**

* `[NXDN] SelfOnly=1` on the hotspot, with `RAN=1` and `[General] Id=3112345`. Confirmed by reading
  `/etc/mmdvmhost`. So an id that is not the hotspot's own is refused silently, which is the symptom.
* The radio was **not** sending NNNN. It was sending **XXXXX**, read live out of the settings store over CAT
  (`FK G`, ext offset 16, little-endian). XXXXX is not a truncation of anything - it appears nowhere in this
  repository and was entered by hand - and `/usr/local/etc/NXDN.csv` gives it as **another licensed amateur's**
  registration. Frank has therefore been transmitting NXDN under another amateur's registered ID, which is the
  `NNNN` incident over again (`docs/LICENSE_DECISIONS.md`) and is a fault whether or not it explains the log.
* The operator's own NXDN ID is **1234** (N0CALL, same file; both written here as the project's test values). `docs/RADIO.md` had recorded that an NXDN ID "has
  not been requested"; it had been. The radio's settings store was corrected to 1234 the same day, by three
  compare-and-swap writes over `FK P` (bytes 16, 17 and the block's checksum), and the block reads back sealed
  and valid with every other field unchanged. `tools/idcheck.py PORT --call N0CALL` now verifies all three IDs
  against the registries and exits non-zero if any is not the owner's; against the live radio it reports
  DMR 3112345, P25 3112345 and NXDN 1234 all as N0CALL.

### 5.5 `SelfOnly` is NOT the cause, and the experiment that says so (2026-12-17, later the same evening)

Both halves were then tested on the air with the channel deliberately cleared - `nxdngateway` stopped, so the
simplex hotspot was not transmitting and could actually hear RF. Two key-ups, band A on 446.550, NXDN picked
over `FK N03`, signal at the hotspot **-47 dBm**, gate clean throughout (`gate_why 0`, `route_mode 3`,
`tx_dst 10200`, `ch_need 0`).

**What MMDVMHost's own startup banner says, which settles the ID question without reading a line of its
source.** It prints each mode's RF parameters:

```
DMR  RF Parameters    Id: 3112345    Self Only: yes
P25  RF Parameters    Id: 3112345
NXDN RF Parameters    Id: 0          Self Only: yes
```

**NXDN's ID is 0.** There is no `Id=` key in the `[NXDN]` section and it does not inherit `[General] Id`, so
with `SelfOnly=1` it compares every RF source against zero and no transmitter on earth can match. That is not a
problem with our ID, it is a configuration in which NXDN RF is impossible for anybody - and
`docs/ONAIR_20261211.md` section 2 **already said so** on 2026-12-11 ("NXDN compares an `Id` of 0 against
everything"), with `SelfOnly=0` as the workaround for that test session. Section 5.4 above lost that and
re-hypothesised the comparison; the 2026-12-11 note was right.

**But switching it off does not fix it, and that is the result that matters.** `[NXDN] SelfOnly` was set to 0
(line 130 only, the other five `SelfOnly` keys untouched, config backed up to
`/home/pi-star/frank-backups/mmdvmhost.before_nxdn_selfonly_20261217_170041`), MMDVMHost restarted, and the
banner confirmed `NXDN RF Parameters / Self Only: no` at 23:01:05. A 6.1 s key-up at 23:01:20 was tracked as
NXDN at -47 dBm for 2.16 s - 28 consecutive frames, 80 ms apart, no gaps - and the host logged **nothing else
whatever**: no `received RF header`, no late entry, no `Mode set to NXDN`, no rejection, at any level. Every
non-RSSI line in the minute either side of it is a startup line.

So `SelfOnly` is eliminated. It was real, it would have blocked everything on its own, and fixing it changes
nothing - which is the useful shape of result, because it means the remaining fault is in what we transmit or
in some other host-side requirement, and no amount of hotspot configuration will reach it.

Everything was restored afterwards: `SelfOnly=1` on line 130, `nxdngateway` restarted, both services active and
all six `SelfOnly` keys back to their original values.

**What the ID correction is and is not.** Setting 1234 was necessary - the radio was transmitting under N0OTHR's
licence - but it is **not** a fix for this fault and must not be recorded as one. It is a licensing correction
that happened to be found while looking for this.

**Where that leaves it.** The open question is no longer "which ID passes" but "what does MMDVMHost require
before it will open an NXDN RF call, that our header does not provide". Section 5.1 is the field-by-field
account of what we send and is the thing to check against the specification - the RF channel type, the SACCH
non-superframe layout, and which of FACCH1 or SACCH is expected to carry the VCALL at the start of a
transmission. Web research on exactly that was commissioned on 2026-12-17; see
`research_notes/MMDVMHost NXDN SelfOnly and IDs/`.

One loose end worth a second look: in the first key-up the modem tracked our signal strongly for only about
0.9 s of 5.5 s before the reported RSSI collapsed to the noise floor, and in the second for 2.16 s of 6.1 s.
An earlier session saw 84 frames tracked, which is a whole transmission. That variance is not explained, and
`mod_starve` on the radio stands at 156 - a counter `src/fv_engine.h` says must stay 0.

**A confound to bracket every future NXDN RF test against.** The hotspot's NXDN side is linked to TG 65000,
which on 2026-12-17 was carrying a continuous multi-operator roundtable - N0OPA, N0OPB, N0OPC, N0OPD. The
hotspot is simplex on 446.550, so while it relays that traffic it is transmitting and cannot hear RF at all,
and a key-up into it is both useless as a test and discourteous. A 6 s key-up attempted at 22:31 UTC released
itself after 0.9 s with the gate perfectly happy (`gate_why 0`, `route_mode 3`, `tx_dst 10200`, `ch_need 0`)
and `ptt_key` already zero - the stock D-STAR transmitter will not key over a signal it is receiving. **Read
the tail of the MMDVM log and confirm the last line is an `end of transmission` before keying**, and do not
read an early release as a transmitter fault until that has been checked. CAT round trips over the `pipe:`
transport measured 0.31 s, so the dead-man was never the explanation.

Second hypothesis, still open: WPSD's MMDVMHost is not master, and its SACCH-superframe late entry may
differ.

### 5.6 Found: `[NXDN] Id` was never set, and the call is now declared (2026-12-17, 01:03 UTC)

The fault was host-side configuration, and it was never ours. Four web researchers reached the same answer
independently from primary source, and the air confirmed it within three key-ups.

**The mechanism.** MMDVMHost keeps a separate ID per mode. `Conf.cpp:536` reads the `[General] Id` key as
`m_id = m_p25Id = m_dmrId = (unsigned int)::atoi(value);` - and `m_nxdnId` **is not in that assignment**, and
`git log -S "m_nxdnId = "` shows it never has been. It is initialised to `0U` (`Conf.cpp:228`) and written
only from an `[NXDN] Id` key (`Conf.cpp:908-909`), which **has never appeared in any shipped sample ini**.
`MMDVM-Host.cpp:811` passes `m_conf.getNXDNId()` into `CNXDNControl`, and `NXDNControl.cpp:1457-1461` is

    isAllowed() = (srcId == m_id) || srcId in m_whiteList

With `SelfOnly=1` and no `[NXDN] Id`, `m_id == 0`. That is not merely a number nothing matches: TS 1-A
table 6.5-2 defines `0x0000` as the **Null Unit ID**, the one value no station may transmit as a source. So
the comparison is unsatisfiable by construction. All three rejection sites (`:238-243`, `:408-413`,
`:628-631`) set state and return with **no log call at any level**, and `RPT_RF_STATE::REJECTED` falls
through the reset switch on a bare `break` (`:1249-1259`). The rejection still `return true`s, so
`MMDVM-Host.cpp:1024-1031` sets `MODE_NXDN` anyway and the `LogDebug("NXDN, raw RSSI: ...")` at `:153-154`
sits **above** the gate. Every symptom in 5.5 is reproduced exactly by that code path: mode set, RSSI per
frame, and nothing else, forever.

**Confirmed on the hotspot, not merely inferred.** The startup banner prints the value
(`MMDVM-Host.cpp:819-820`), and before the fix it read:

    DMR  RF Parameters    Id: 3112345    Self Only: yes
    P25  RF Parameters    Id: 3112345
    NXDN RF Parameters    Id: 0          Self Only: yes

`grep -n "^Id=" /etc/mmdvmhost` returned exactly two lines, in `[General]` and `[DMR]`. P25 shows the right
number because `Conf.cpp:536` seeds it; NXDN shows `0` because that line omits it.

**The fix, and the proof.** Added to `[NXDN]`:

    WPSD_Manual=1
    Id=1234

The banner now reads `Id: 1234` (01:09:26 UTC, verified after a further restart). On the second key-up the
hotspot declared the call:

    M: 2026-12-18 01:03:40.420 NXDN, received RF late entry from N0CALL to TG 10200
    D: 2026-12-18 01:03:40.521 Mode set to NXDN
       ... NXDN, AMBE FEC 1/188 (0.5%) ... 36/188 (19.1%)
    M: 2026-12-18 01:03:43.615 NXDN, transmission lost from N0CALL to TG 10200,
                               2.7 seconds, BER: 7.0%, RSSI: -127/-47/-55 dBm

`WPSD_Manual=1` is there because WPSD's dashboard rewrites `/etc/mmdvmhost` from its own defaults block on
any config save, and that block sets `SelfOnly=1` while deliberately not defaulting `Id` - the exact state
that produces this fault. **If the dashboard is ever used to save configuration, re-read the banner.**

**What that one declaration also proves, at no extra cost.** Four of the five silent per-frame filters that
fit the 5.5 signature are now eliminated by the fact that a call was declared at all:

| Filter | Where | Verdict |
|---|---|---|
| `SelfOnly` vs `[NXDN] Id` | `NXDNControl.cpp:1457` | **was the fault**; fixed |
| LICH direction bit | `:175-183`, outbound dropped silently | we send `NXDN_DIR_INBOUND 0` - **correct** |
| RAN mismatch | `:203`, `ran != m_ran && ran != 0` | ours 1, hotspot 1 - **correct** |
| Message type | RF voice accepts only `VCALL 0x01` / `TX_REL 0x08` | we send `VCALL` - **correct** |
| SACCH superframe mask | `:331-437`, needs `m_rfMask == 0x0F` | **reached it** - late entry fired |

So the `RemoteGateway=1` experiment that 5.5 pointed at is retired unrun: a declared call is a stronger
result than the one-bit test was going to be.

**Our framing was right all along, and is now checked against TS 1-B.** The normative key-up sequence is
TS 1-B section 4.1.3, figure 4.1-7 "Voice Call Transmission on an RDCH": PTT, preamble, one non-superframe
frame with `IDLE` in SACCH and `VCALL` in **both** FACCH1 halves, then superframe frames carrying
`VCALL (1/4)...(4/4)` in SACCH, then a non-superframe frame with `IDLE` and `TX_REL` twice. `dv_tx_nxdn_msg`
and `fv__tx_hdr` match it row for row, including the detail that only `IDLE` fits an 18-bit non-superframe
SACCH, which is why `VCALL` must ride FACCH1 at key-up (section 5.2 got this right).

**A trap we avoided by accident, and should not rely on avoiding twice.** TS 1-A section 6.4.1.1 **prose**
places `Call Type` at "Octet 6; Bits 7-5". Its own figure 6.4-1 places it at **Octet 2**, bits 7-5, which is
also what `TX_REL`, `DISC_REQ` and `DCALL` require. The spec contradicts itself, and a checker written from
the prose would be wrong. `nxdn_l3_put` implements the figure.

### 5.7 It was the frequency: RXOffset, and a retraction (2026-12-17, late)

**Retracted from the first version of this section: there is no 70 dB collapse, and the transmitter never
drops.** That reading was taken from the hotspot's per-frame `raw RSSI` lines, which fall from -47 dBm to
-112...-126 dBm partway through a failing key-up. It was wrong, and an I/Q capture says so outright.

`tools/iqcap.py` captured 16 s off the air with the hotspot's own RTL-SDR around an 8.8 s NXDN key-up
(`m65_nxdn_envelope`). The radio reported `tx_voices 98 mod_starve 0` - 98 frames is 7.84 s at 80 ms, and not
one invented sample. The capture agrees:

| measure | result |
|---|---|
| carrier | **one unbroken run of 7.34 s**, still up when the capture window closed |
| envelope | peak 28.7 dB, min 22.4 dB - **6.3 dB** end to end |
| outer deviation | **+-1155 Hz** against 1050 configured, and ch.43's +-1000 measured off the air |
| DC | constant -28421 Hz, which is the SDR's own tuner error, not the radio's |

So the RF output is clean for the whole transmission, and those -120 dBm lines are the modem reporting a
noise-floor RSSI for frames it delivers after losing lock on a signal that never went anywhere. **A per-frame
RSSI figure from MMDVM_HS is not a measurement of the transmitter.** Read it as "the modem handed up a frame",
and read its *value* only when the frame decoded.

**The fault was the receive frequency offset, and the fix is one hotspot setting.** NXDN is by far the
narrowest mode we transmit: outer deviation +-1.05 kHz, where YSF and M17 are several times wider. This radio
sits about 3 ppm low, which is **1.3 kHz at 446.55 MHz** - larger than NXDN's whole deviation. `RXOffset` was
deliberately left at -700 rather than the -1050 the BER sweep measured on 2026-12-14, as a courtesy to the
owner's FT2D (`memory: hotspot-hotspot-state`). Six key-ups at each of three offsets, same protocol, logs
bracketed by byte offset against the live file:

| `RXOffset` | declared | entered on **header** | `end of transmission` | `transmission lost` |
|---:|---:|---:|---:|---|
| -700 | **1 / 6** | 0 / 6 | 0 / 6 | yes |
| -875 | 5 / 6 | 1 / 6 | 5 / 6 | no |
| **-1050** | **6 / 6** | **4 / 6** | **6 / 6** | **no** |

Monotonic, and it reproduces the 2026-12-14 BER optimum on a completely independent measure. At -1050 the
header is read outright most of the time, the terminator reaches the receiver every time, and one run was
parroted back by the reflector. **Owner's decision 2026-12-17: -1050 permanently.**

Three things this also settles:

* **`transmission lost` was a frequency symptom, not a framing one.** It disappears entirely at -1050. The
  same line is row 2 of `ONAIR_20261217b.md` for **P25**, which is also narrow - worth re-running there before
  any more work on the P25 tail.
* **The headers were fine.** They were being transmitted correctly and arriving at a demodulator that could not
  hold lock on them. Section 5.6's audit against TS 1-B stands, and nothing in the framing needed changing.
* **The real fix is in the radio, not the hotspot.** -1050 commanded is about -1355 Hz, or -3.03 ppm, which is
  **outside the TH-D74's own +-2.5 ppm specification**. Carrying it in a shared hotspot offset taxes every
  other radio on the channel. The proper repair is the service-mode reference adjustment (ch.37 / service
  manual 4.4, item 001 "Frequency B/S Off", Balance Tcxo), which would let `RXOffset` go back to -700 for
  everybody. Not attempted, and it is a hardware adjustment the owner decides on.

**Still open after this, and much smaller:**

* **The header is read 4 times in 6, not 6.** Two of the six still entered by late entry. We send **no
  preamble**, where TS 1-B figure 4.1-7 step 3 is normative: "After starting the transmission, a specified
  Preamble is sent." `dv_tx_nxdn_pre` and `FV_PRE_NXDN` now exist for exactly this - see below.
* **One key-up in eighteen produced `tx_voices 1`.** The radio keyed and emitted a single voice frame
  (`-875` run 4). That is a radio-side anomaly, not an offset effect, and it is unexplained.
* **`Modem RX Serial buffer overflow`** still fires. It names `m_rxSerialData` (`Modem.cpp:247`), the
  `MMDVM_SERIAL_DATA (0x80)` passthrough, not the voice buffer, so it remains a symptom rather than a cause.

### 5.8 The preamble TS 1-B asks for, and what it costs

`dv_tx_nxdn_pre` (`franken/dv_tx.h`) emits the repeating `+3 +3 -3 -3` of TS 1-A 4.4.3. The spec permits a
longer preamble explicitly - "The length of Preamble is defined as 24 bits, but a longer Preamble is also
acceptable. A symbol pattern in this case shall repeatedly employ the pattern of '+3 +3 -3 -3'" - and states
its purpose as "an initial synchronization capture in receivers", which is precisely what the two late-entry
runs are short of. It carries no FSW (the preamble precedes the first frame's sync word, figure 4.4-5) and is
therefore **not scrambled**: `nxdn_scramble` runs from bit 20, and a dotting pattern has no such boundary.

`FV_PRE_NXDN` puts four of them (320 ms) ahead of the four VCALL frames, which are unchanged. The count is not
paid for by shortening the VCALL run because a preamble frame costs **no FEC at all** - no CRC, no
convolutional encoder, no interleave, no scrambler - which is why four more of them is a different proposition
from four more VCALL frames, the change that put the DSP past its real-time budget on 2026-12-13.

`tests/txframes_test.c` checks the symbol pattern, the absence of an FSW and that it is unscrambled, and the
checks were **seen to fail**: applying `nxdn_scramble` to the frame produces 43 failures. NXDN setup now reads
`8 frame(s)` covering `640 ms of start-up`, and the host suite is 416 tests / 345 frame checks, all passing.

**Cost measured, not assumed, and that measurement is the reason it ships.** The comment at
`fv_engine.h:565-567` exists because covering the start-up gap with repeated *setup* frames across five modes
sent `b_dsp` work_calls from 30,893 to 518,495 on 2026-12-13 and starved the receive path so badly the radio
stopped registering any heard call. So this was measured against its own counterfactual rather than argued
from the "preamble frames are cheap" claim: `FV_PRE_NXDN` set to 0 reproduces the old four-VCALL sequence
exactly, with one token changed, and `tests/emu/b_txstuck.py --mode nxdn` was run on both images.

| | no preamble | with preamble |
|---|---:|---:|
| `work_calls` | 1674 | **1671** |
| `mod_starve` | 0 | **0** |
| `conv_ours` | 2331 | 2306 |
| frames decoded from a call played after the release | 346 | **352** |
| FVDDR free, plain module | 4,189 | **3,709** |
| FVDDR free, CW module | — | 2,897 |

**A 3-call difference in 1,671, in the direction of less work** - run-to-run noise, not a cost. The receive path
is unharmed (the radio decoded 352 frames of a call played after the release, which is the thing that broke in
2026-12-13). The whole price is **480 bytes of FVDDR**, 11 % of the headroom freed earlier the same day.

Note which claim the measurement was aimed at. "A preamble frame does no FEC so it must be cheap" is a
*reason to expect* a result, and the 2026-12-13 incident is proof that reasoning of that shape had already been
wrong once here. The number is what licenses the change.

## 6. M17 - checked, no defect found

`franken/dv_m17.h`, transmitter `dv_tx_m17_*` (`franken/dv_tx.h:196`).

| field | value | why |
|---|---|---|
| sync words | LSF `0x55F7`, stream `0xFF5D`, EOT `0x555D` | M17 spec 1.3 |
| preamble | one frame of alternating +3 / -3 (`0x7777` dibits) | spec 2.3.1; covers the transmitter's ramp-up |
| LSF layout | `DST 6, SRC 6, TYPE 2, META 14, CRC 2` bytes, big-endian | spec 2.2 |
| TYPE | `0x0005 \| CAN << 7` | bit 0 = 1 stream, bits 1-2 = 2 voice 3200, bits 3-6 = 0 no encryption, bits 7-10 = CAN |
| CAN | settings, default 0 | |
| LICH in stream frames | 5 bytes of the LSF per frame, counter in the top 3 bits of byte 6 | spec 2.3.3, six chunks |
| frame number | 15 bits, **bit 15 set on the last frame** | spec 2.3.3 end-of-stream |
| terminator | final stream frame with the EOS bit, then a whole frame of EOT sync | |

Call signs are base-40 encoded by `m17_call_encode`; the destination defaults to `ALL`, which is the broadcast
address (fixed 2026-12-12, commit `8b8736e` - it used to default to blank).

## 7. What is verified, and what is not

| mode | sync | header fields | on the air |
|---|---|---|---|
| YSF | **proven** - correlates against an FT2D in one capture | **proven** - every byte against two transmitters the hotspot decodes | transmitted, measured, **not yet decoded by the hotspot** |
| DMR | spec value, matches ETSI | read and checked field by field; nothing nonsensical | never measured |
| P25 | spec value | read and checked; status symbol value is a convention we may have wrong | never measured |
| NXDN | spec value, quoted from TS 1-A 4.4.4 | **NXDN-1 fixed 12-15** - every field now cites a clause of TS 1-A v1.3, and an independent transcription of MMDVMHost's receive path decodes the frames | **67 frames synced and no call, 12-14; not re-run since the fix** |
| M17 | spec values | read and checked | never measured |

The honest summary: one mode has been held against reality, and it was wrong. Of the other four, NXDN has now
been held against the published specification clause by clause and against a second implementation of the
receiver it has to satisfy - which is more than reading and less than measuring. The remaining three have been
read carefully against their specifications and against each other, and nothing of the `BN = 2` kind survives -
but reading is not measuring, and the next on-air session should key each mode in turn with the hotspot armed for
it.

## 8. The four tests that watched YSF fail

Worth keeping, because the failure was not a missing test:

1. `tests/txframes_test.c` checked `FI`, `DT`, `CS` and the FICH CRC. The CRC is computed over whatever bytes we
   choose, so it passes on nonsense. **A check on bytes nobody changed is not a check.**
2. `tests/emu/b_dsp.py` asserted the decode was clean - `FICH CRC errors 0`, `DCH CRC errors 0`,
   `FN sequence breaks 0` - all of which our own decoder reported happily about our own wrong fields.
3. The loopback decoded every frame, because both ends agreed.
4. `tests/emu/ysf_demod.py` found the sync word every 100 ms, which was true and irrelevant.

What found it was one capture with somebody else's radio in it.

### A fifth, and it was NXDN's

`tests/txframes_test.c` asserted `l.rfct == 1 && l.option == 0 && l.dir == 0` on the NXDN announce frame and was
green every day NXDN could not open a call. The line is a catalogue of the pattern above:

* `rfct == 1` pinned the **wrong** value - RTCH, a trunked system's traffic channel, on a conventional channel -
  because the assertion was written from the code rather than from the table, so it froze the defect instead of
  catching it. A test that copies the implementation is a diff, not a check.
* `l.fct`, the field NXDN-1 was actually about, was **not checked at all**. The comment beside the line said
  "RTCH, FACCH1 both halves, inbound": three of the four fields, with the one that decides what the frame *is*
  silently absent.
* Everything it did check - the FSW, the FACCH1 CRC-12, the source and destination - was true, and none of it
  could have been false, because our own encoder chose all of it and our own decoder read it back.

It now asserts the whole LICH octet against TS 1-A table 5.2-2, and the frames are decoded by somebody else's
receiver in `tests/test_nxdn_ts1a.py`. Both of those were checked by running them against the pre-fix encoder:
four assertions fail there and pass here. **A test that has never been seen to fail on the bug it is for is a
test you have not finished writing.**
