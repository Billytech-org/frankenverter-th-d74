# Where Frank is ahead, and where OpenD74 is

A deliberate, evidence-backed comparison against `github.com/cspencer49519/OpenD74`, made 2026-12-14 from their
documentation only (see `docs/CLEANROOM.md`). Every claim about our side cites a file in this repo. Claims about
theirs are quoted or paraphrased from their README, PLAN or research notes.

The purpose is not scorekeeping. It is to find the things worth keeping when this repo goes public, and to be
honest about the places we are behind so they get fixed instead of hidden.

> **Re-checked 2026-12-16, twice.** Their side has not moved: no push since **2026-12-14 06:58Z** (V0.05b, the
> MMDVM hotspot mode), 32 stars / 9 forks today against 21 / 8 then, and the known-issues list is word for word
> the one quoted below. Confirmed again at 14:2x by a different route — the commit list itself, 16 commits with
> **Dec 14, 2026 still the newest day** — so the table below stands as scored. Everything new here is on our
> side. Section 7 is a whole capability that their README and their research notes do not mention once.
>
> One thing the second check sharpened rather than changed: their hotspot row is not a plan. The V0.05b message
> describes it **tested against a Pi-Star duplex hotspot at 0.1 % BER**, with the host-keyed call decoded, the
> echo returned intact and a slow-data message making the round trip. When this file says they lead on
> terminal and hotspot modes, that is what leading means there. Both reads are logged in `docs/CLEANROOM.md`.

---

## 1. We have a full-system emulator. They say one does not exist.

Their `research/ROADMAP.md`: *"A full-system emulator for OMAP-L138 doesn't exist, so most testing stays on
hardware."*

It does exist — we built it. `TH-D74/qemu-machine/src/` is **8,258 lines** of QEMU machine model:
`thd74.c` (953), `thd74_dsp.c` (1,522), `thd74_submpu.c` (276), `thd74_ic730.c` (375), plus OMAP-L138 USB, timer
and UART. On top of it sits a **C674x instruction-set simulator** (`emu/c6x/`) with its own disassembler, and —
the part that matters — `oracle.py` / `probe32.py` / `check_dis.py`, which verify that disassembler against an
oracle rather than trusting it.

The consequence is structural, not incremental. `tests/emu/` holds **13 emulated-air suites** (`b_dsp.py`,
`b_cat.py`, `b_gate.py`, `b_gates.py`, `b_menu.py`, `b_mode.py`, `b_picker.py`, `b_badge.py`, `b_stack.py`,
`b_table.py`, `b_cpsr.py`, `b_skeleton.py`, `ysf_demod.py`) that boot a patched image on emulated hardware and
read fields back out of it. `b_dsp.py` alone runs twelve labelled cases including `--randram SEED` to catch
dependence on uninitialised memory, and `b_cpsr.py` exists because a hook that corrupts processor state passes
every functional test.

**They test a 4-figure radio they can brick. We test in CI, and go to the radio with a prediction.**

## 2. The verification methodology — the biggest single gap

`docs/HEADERS.md` §1 states the rule this project learned the hard way:

> Our receiver shares every convention with our transmitter, so a loopback test confirms only that we are
> self-consistent. Both faults that reached the air — the transmit polarity and the YSF FICH — passed every
> loopback. What works is comparing against **a transmitter the target receiver demonstrably decodes**, in one
> capture, at one gain, in the same minute.

It is backed by an artifact, not an aspiration: `tests/data/air_ysf_ft2d.pcm`, an off-air capture of the owner's
FT2D, from which `tests/emu/ysf_frames.c` reads a real call sign out of Yaesu's frames. That is what proved our
FICH / Golay / interleave / CRC chain matches a transmitter the hotspot accepts.

Their README states the exact failure this prevents:

> **P25 transmit is checked against our own decoder only.** […] Through the hotspot's TG 10 parrot it sounds
> good, but the parrot plays it back through the same open-source decoder.

That is the loopback trap, named by them, in their own known-issues list. We have the method and the capture
rig (`tools/devscan.py`, `tools/c4fm_sync.py`, `tools/modlevel.py`, `tools/symlevels.py`) to close it.

`docs/HEADERS.md` §8 — "The four tests that watched YSF fail" — is the other half, and may be the single most
useful page in this repo for anyone else doing firmware work: a published account of four green tests that all
confirmed a defect, and why. *"A check on bytes nobody changed is not a check."*

## 3. Frequency metrology

Theirs is empirical and effective: sweep the trim, read BER off the hotspot dashboard, keep the best. Their
auto-learn measures a DMR downlink against the radio's own receiver. They note a HackRF put the radio at +506 Hz
while auto-learn settled at +337, and attribute the 170 Hz gap to the hotspot's own oscillator — reasonable, and
unverified.

Ours separates the quantities. `m42`/`m44`/`m45` derived **−3.03 ppm on transmit from the BER minimum**, and
recorded *why* that method was chosen: a receive sweep cannot resolve 3 ppm from 7, and a BER minimum can.
`docs/ONAIR_20261214.md` §9.2 then swept the other direction across four modes, three repeats each, and
established that **modes differ in how much frequency error they tolerate, not in where their optimum sits** —
with the per-mode windows intersected to −4900…+350. Nothing in their documentation is comparable.

And we retract. The −546 Hz SDR carrier figure was withdrawn the same day as indistinguishable from zero at that
bench, with the sign unsupported (`docs/ONAIR_20261214.md` §8). The toolchain behind it stayed: `iqmeas.py`,
`iqcal.py`, `iqcarrier.py`, `iqdrift.py`, `rxsweep.py`, `bersweep.py`.

## 4. Transmit safety

Remote PTT is the one genuinely dangerous thing in either project. `arm/patch/fv_cat.c` gates it in four
independent ways, all counted down **in the radio** at 200 Hz inside task 0xF's ADC scan, never on the host:

* arming (`FK A`) that expires by itself after 60 s, with `FK T` refused unarmed;
* a hard key-up ceiling of 10 s *"whatever the host does next"*;
* a 2 s dead-man on host silence;
* a start watchdog that reports key-ups which never began.

The file documents its own residual hole (a `FK W` inside the two seconds could satisfy the watchdog for a
refused key-up) and why that was accepted. It also records a bug found only because the emulator suite ran with
`--randram`: passing 0 to an unconditional write would have written to the ARM exception vectors.

The build chain is the same posture. `tools/mkupdaters.sh` **refuses to run while a TH-D74 emulator is running**,
`cmp`s both FIRMWARE and DSP segments against independently built references, and checks a tail canary in the
image. Green tests do not release an image here; a byte-for-byte segment comparison does.

## 5. The DMR polarity analysis

Their documentation does not mention a receive-polarity problem. Ours spans `m46`–`m51` and ends with a
structural statement: DMR's two sync words are each other's complement, so polarity commits only on a
FEC-bearing burst, and **there are none between header and terminator** — therefore any window opening mid-call
decodes nothing, ever. Reproduced by trimming a fixture past the header train: 0 frames at every start point;
pinned: 96/93/90/87/81/72/66.

`m49` established the prior art (the MD-380 has no software demod — the HR_C5000 does it in silicon; MMDVM and
DSD both *configure* polarity rather than infer it). `m50` built R1–R4, shipped R1/R2/R4, and **rejected R3 by its
own measurement**. `m51` withdrew `m49`'s DC mechanism. The conclusion is stated at its true scope: polarity
explains the fixture, and the radio has a second cause still open.

## 6. Lessons discipline

`docs/LESSONS.md` is **1,975 lines**, maintained as issues occur rather than written up at the end. Retractions
are recorded as retractions with the measurement that killed them. For a project about to go public, this is the
part that makes the rest trustworthy.

## 7. CW — a capability they do not have at all

Searched 2026-12-16: their README (582 lines) contains no occurrence of *CW*, *Morse* or *keyer*, and neither
does their feature table or roadmap. This is the one place where the comparison is not "ahead/behind" but
"present/absent".

Frank, as of this morning, decodes CW **on the radio**:

* a Goertzel tone detector in the DSP module, with the pitch taken from the radio's own **Menu 170 CW Pitch**
  (store byte `0x01024`, measured, `docs/CW.md` §2);
* an adaptive slicer and a Morse decoder on the ARM, polled every 5 ms (`arm/patch/fv_cwrx.c`);
* the decoded text **on the main screen**, as a line the display task repaints only when it changes
  (`docs/CWDISPLAY.md`);
* `FK C` and `FK L` over CAT for the decoder state and the line, so it can be read without looking at the radio.

It is proven on the owner's radio, not only in the emulator: `docs/CW.md` §7a is the morning of 2026-12-16,
seven rows, `FK L25FI T` read back off a key.

It also carries its own failure mode in the open, which is the part worth keeping. The slicer's noise floor
only moves while the tone is absent — the rule that stops a long dah from lifting the floor over its own signal
— so an open squelch can latch the detector marked-forever. That is a 21-second measurement, a named defect, a
`FV_CWRX_STUCK_MS 2000` watchdog that re-primes rather than releases, and a `stuck` counter published over the
cable so the latch is diagnosable from the host (`docs/CW.md` §3.7, `docs/MANUAL.md` §11.3).

**CW transmit is not built.** It is measured rather than guessed: ~1,200 bytes against the 209 free in the CW
image (`m54`), so it is a build decision about where the room comes from, not an unknown.

---

## Where they are ahead

Stated plainly, because these are the gaps worth closing.

| Area | Them | Us |
|---|---|---|
| **NXDN transmit** | works | **fixed in source 2026-12-15, not yet re-run on the air.** NXDN-1 was the LICH claiming a SACCH superframe; the spec turned out to be publicly reachable (TS 1-A v1.3), every field now cites a clause of it, the channel type is RDCH rather than RTCH, and an independent transcription of MMDVMHost's receive path decodes our frames (`docs/HEADERS.md` SS5, +96 bytes of DSP `.text`). The on-air re-run is blocked by the hotspot's own transmit fault, not by the code |
| **POCSAG** | receive, into the stock APRS message list | **implemented and verified against a real off-air transmission** (`docs/POCSAG.md`) - but **compiled out of the radio image** (`FV_POCSAG` defaults 0 under the TI compiler) because FVDDR is at 99.76 %, and no POCSAG signal has ever been through the radio. Room, not doubt |
| **Dual D-STAR receive** | both bands at once, as the TH-D75 | none. The DSP already runs the front end for two bands, so `docs/BUDGET.md` rates it likely on the ARM |
| **MMDVM terminal / hotspot modes** | both | none |
| **Caller ID** | on-screen, with names from an SD database | **layers 1 and 2 done and tested** - the `FRANKEN.CID` format with a one-block-per-lookup index (2,607 checks), and the country derived arithmetically from the DMR ID with 33 flag glyphs covering 63.1 % of registered IDs. **Layer 3 unblocked 2026-12-15**: elements 42/43 are the DV digital squelch indicator, so the strip yields to them in code. Names still blocked on the stock FAT layer, never reverse-engineered - **but the country flag is arithmetic and needs no card at all** |
| **Boot logo** | replaceable 240x180 | **done 2026-12-15** - the splash is picture 592 of a PNG bank the firmware describes itself; ours is 999 bytes in a slot built for 31,744 and costs nothing on either processor (`docs/BOOTLOGO.md`, gallery card 15) |
| **P25 NAC** | auto-learned from the last heard call | fixed default 0x293 |
| **TX frequency trim** | menu 996, with auto-learn | **done 2026-12-14/15** - settings `+12..+13` applied as a DC term in `fv_tx_f32`, so Frank key-ups shift and FM and stock D-STAR never do, plus **Menu 655 `TX Freq Trim`** to set it without the microSD round trip. No auto-learn. **Still not measured on the air** - the 2026-12-16 attempt never got that far, because the hotspot accepts and drains frames while nothing reaches the air (`docs/ONAIR_20261216.md`) |
| **Re-key inside one PTT press** | works; TX-off cut 1.72 s -> 23 ms | not attempted |
| **DSP profiling** | per-component cycle counts, records `0xA5000028-2A` | `fv_stat`, 96 words, at its hard ceiling |
| **Networks** | BrandMeister on DMR | hotspot only — but the row assumed DMR is the way there. **`YSF2DMR` is already installed and configured on the hotspot**, and Frank's YSF transmit (0.4 % BER) is our best mode where DMR (3.9 %) is our worst, so BrandMeister is reachable over YSF without fixing DMR first. The payloads are the same AMBE+2 49-bit parameters, so the bridge repacks rather than transcodes. Untested; the config carries a placeholder DMR id. `docs/YSF_BRANDMEISTER.md`. M17 added to the hotspot 2026-12-15 but its modem predates the mode (`docs/ONAIR_20261215_m17.md`) |
| **Contact logs** | last-heard and received pages, as CSV on the microSD | **a record per call, in every mode, and on the card since 2026-12-16** - into the radio's OWN QSO log (`KENWOOD/TH-D74/QSO_LOG/*.tsv`, the file Menu 180 keeps), in its own 24-column layout, with the real mode where the stock line says `DV`. Frank posts the firmware's own `0x01200601` message to the file task, so there is no FAT and no block driver of ours; `arm/patch/fv_sd.c`. The **TX line the firmware writes for a Frank key-up is corrected in place** - mode, Caller, Called, RPT1/RPT2 - and a received record carries the **S meter**, read through the radio's own `0xC0062D90`. Also read over CAT with `FK Q` and written out as ADIF. **Row closed** |
| **Host support** | macOS + Linux flasher | Windows updater, owner-run - **plus Franken-Suite**, a cross-platform Python/PySide6 application with a full channel editor, 720 tests (a separate project), and a browser patcher under active work |

Two of those — the trim and the EOT drain — were things we could act on from their prose alone, and both were
already motivated by our own measurements. **The trim is now done** (settings field, DC term, and Menu 655); the
EOT drain is not. The feature gaps are build work. NXDN-1 is still the one real defect on our side.

**Scoreboard as of 2026-12-16.** Of the thirteen rows above, **three have closed outright** - the TX trim
(built, with Menu 655, though its on-air confirmation is still owed), the boot logo, and the contact log on the
microSD card. **Three have moved from "none" to real but incomplete**: NXDN transmit (fixed in source, not
re-run on the air), POCSAG (host-proven but compiled out of the image for FVDDR room), caller ID (layers 1-2
done, layer 3 unblocked). **One is cross-platform now** (host support, via Franken-Suite). **Six are untouched**: dual D-STAR
receive, MMDVM terminal and hotspot modes, P25 NAC auto-learn, the re-key inside one PTT press, DSP profiling,
and BrandMeister - though that last one is reachable over YSF without fixing DMR first, and the bridge is
already installed on the hotspot. Read this table as a to-do list rather than a score: it exists because
`docs/PRIOR_ART_OPEND74.md` records that another project got to several of these first, and the honest position
is that they still lead on terminal/hotspot modes, dual receive, NAC auto-learn, the re-key, DSP profiling and
BrandMeister.

## What to keep when this goes public

The emulator, the verification methodology, the retractions, and the safety gate. Those are the things that are
genuinely hard to copy, and the things another person doing firmware work would actually want.

Two more, added 2026-12-16: **the CW receiver** (section 7), which nobody else on this radio has; and **the
documentation** - `docs/MANUAL.md` is a printable manual with figures shot from the build it documents, and
`docs/QUICKREF.md` is a single printable page for beside the radio. Their project documents itself in one long
README, which is a perfectly good README; a manual is a different artifact and we have one.
