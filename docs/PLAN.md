# Plan: Frank Mode on the TH-D74

The goal comes from the owner's decisions of 2026-12-08:

* all five modes (DMR, P25, NXDN, YSF, M17), receive and transmit;
* inside DV mode;
* mbelib-neo, AMBE+2 and our own Codec 2;
* automatic mode match on receive, then transmit in that mode;
* this private repo;
* eventually on the real radio.

## Phase H: the engine on the host (done, 2026-12-08)

`src/fv_engine.h`, with both vocoder back ends and `fv_host selftest`. All modes pass the A → B → auto-reply → C
loop (see README).

## Phase C: the engine on the C674x (done for the clean-room back end, 2026-12-08)

Result (README, "C674x cost", re-measured 2026-12-14 on dca020d): 22–34 % of the DSP while receiving, 18–21 %
while transmitting, 21.9 % while listening. The sample code takes 5 % on receive, 6 % on transmit. Still open:
* the mbelib-neo back end on the C674x (item 4);
* `vmbe_synth` (12 % of the profile: one cosine per harmonic per sample) is the next target if more headroom is
  needed.


1. Cross-compile `fv_engine.h` with the clean-room back end, using TI CGT 8.5.0.LTS (`-mv6740`, already used for the
   emulator's DSP work). Measure code and data size.
2. Run it on the emulator's C674x simulator as a bare program: feed recorded `*_air.pcm` blocks and count cycles
   per 20 ms. **Budget:** 288 MHz × 80 % free ≈ 4.6 M cycles per 20 ms. The IC-705 Cortex-A9 numbers (about
   1-3 M cycles per AMBE+2 frame decode) suggest the vocoder dominates.
3. If it doesn't fit:
   * convert the hot filters (the dv_fsk RRC pair at 24 kHz, the 144-tap ×6 filters) to the C674x's packed
     fixed-point or float SIMD intrinsics;
   * run the five receivers in turn, all of them until one locks and then only that one;
   * reuse the DSP's own resampling.
4. mbelib-neo on the C674x for the neo back end: it needs pffft or a plain-C FFT, and no thread-local storage.

## Phase E: hook points in the Kenwood DSP program (emulator chapters 24+)

Found on 2026-12-08 (emulator RE_LOG, call replay with dsprun):

* **Mode switch.** MODE → DV sends ARM→DSP type 4 (band A) cmd 0x00 and then cmd 0x01.
  * Cmd 0 (DSP 0x800050E0) copies the band-A mode word (shared 0x80000C00: 0 FM, 2 DV) to 0x11820B48. Band B's
    copy is 0x11820C80. The getter is 0x1181B700.
  * The band configurator 0x11811720 checks the range (band A ≤ 2, band B ≤ 8) and stores the mode in band object
    byte 5.
* **RX hook.** In the band chain 0x1180B9E0, each 0.5 ms block is 24 float32 samples, copied from `*obj[2]` to a
  stack buffer (sign flipped when `obj[6] != 1`) and DC-filtered in place (0x11817E60, one pole 0.0025 / 0.9975).
  * At 0x1180BB1C: `if obj[5] == 2` → 0x118077E0 (GMSK) with A8 = that buffer.
  * Frank Mode replaces this call. The engine needs a float entry point (24 samples per call) and a scale factor
    to int16, measured during a call.
* **TX output.** The DSP's audio-out tables (0x118273F0 entries 6–9) are float32 buffers with ±1.0 = full scale.
  0x11815120 converts them to McASP words (gain 2^31). The writer is 0x118047C0 via 0x1181A9C0.

**Integration design: present every call as a D-STAR call, so the ARM firmware stays unchanged.** The ARM opens
the speaker, shows the caller and logs the call only on the DSP's D-STAR reports (emulator chapters 14, 20 and 21).
At the start of a call, Frank Mode on the DSP does what the D-STAR receiver does:

1. **Header.** Write band block +0x10 (41 B: flags, RPT2, RPT1, UR, MY, suffix) and report A4[00]. Fill the fields:
   * MY = the caller (`3112345` or the call sign);
   * suffix = the mode (`DMR `, `P25 `, `NXDN`, `YSF `, `M17 `);
   * UR = the talkgroup / destination;
   * RPT1/RPT2 = CC / NAC / RAN / CAN.
   Chapter 14 already put FRANKEN calls on the stock call screen this way.
2. **Reports.** A0[01] busy (the speaker gate follows it), and A1/A2 at the end of the call.
3. **Speaker.** Write decoded voice into the vocoder output ring 0x80007228 (9 × 324 B, 160 samples at 8 kHz), as
   the AMBE decoder does. The radio's volume polynomial, mute and speaker gate then apply unchanged. The D-STAR mute
   band+0x151A is cleared at the first data sync, which never comes in Frank Mode, so Frank Mode must clear it
   itself.
4. **Code squelch** (DSQ, A3[05]) is not reported. Frank Mode calls play as if DSQ were off.

What the radio's DSP must hand us, and where:

* **RX samples.** The band chain 0x1181B5C0 → 0x1180B9E0 (state A 0x11821170, B 0x11823C38) → 0x118077E0 → GMSK bits
  0x11805240. Hook the 48 kHz discriminator before the GMSK path, per band.
* **Speaker.** The vocoder output ring 0x80007228 (9 × 324 B, 160 samples at 8 kHz) feeds the band routine via
  0x8000A620, 4 samples per 0.5 ms. Either write our 8 kHz PCM into that ring, which keeps the radio's volume
  polynomial and mute gate, or mix into AXR1 slot 0 at 48 kHz.
* **TX.** Mic = AXR0 slot 0 while transmitting. Modulation = AXR1 slot 1, through the table[7] path (0x11829110).
  **Deviation scale:** measure the GMSK deviation of the stock D-STAR TX path in the emulator and set the 4FSK outer
  level so that ±3 gives the mode's nominal deviation (DMR / P25 / NXDN / YSF ±1.8 kHz for the outer symbols at
  4800 Bd, NXDN ±1.05 kHz at 2400 Bd, M17 ±2.4 kHz).
* **Mode switch.** Find the ARM → DSP command that puts a band into DV (band block +0 = 2), and the DSP state machine
  at 0x1180B9E0. Frank Mode = DV with the GMSK receiver and the AMBE coder bypassed. Ideally the ARM UI needs no
  change at first: the radio thinks it is in DV.
* **Display.** The ARM shows the D-STAR header from band block +0x10 (41 B) on type-4 report A4[00]. Fill MY / UR /
  RPT from the FRANKEN IDs (as `emu/frank` did in chapter 14). The UI then shows "DMR 3112345 → TG 91" with no ARM
  change.
* **Code space.** Find free L2 / shared RAM / DDR, place our sections there, and patch one call in the Swi chain
  (0x11814E20) to our block entry. Link with TI CGT against fixed addresses taken from the Kenwood image.

### Status: the module in the emulated DSP (2026-12-08)

`dsp/hook/` builds Frank Mode as a module linked at 0xC2026000 in the DSP's free DDR. The emulator's `dsprun`
loads it over the Kenwood image at run time (`-X`); none of it is in the emulator repo.

* **E1, pass-through.** The GMSK call at 0x118077E0 goes through `fv_entry` and back to the stock code
  (`fv_orig_gmsk`). The recorded D-STAR call replays byte-identical: the same audio out and the same 74 DSP
  messages, 77 cycles more per block.
* **E2, receive in the background.** The hook feeds band A's blocks to `fv_rx_f32`. `fv_work` runs from the
  SYS/BIOS idle function table (0x11832294, entry 0x8000BE80) on a 16 KiB stack of its own. Each mode's air signal,
  replayed through the recorded session:

  | Mode | Voice frames (host) | Heard | Speaker vs host | Work stack | DSP load in the call |
  |---|---|---|---|---|---|
  | DMR | 351 (351) | 3112345 → 91 | r 1.00000, 56 dB | 2.8 KB | 36–47 % |
  | P25 | 351 (351) | 3112345 → 91 | r 1.00000, 104 dB | 4.6 KB | 31–45 % |
  | NXDN | 348 (348) | 32153 → 91 | r 1.00000, 71 dB | 8.2 KB | 37–46 % |
  | YSF | 350 (350) | N0CALL → ALL | r 1.00000, 71 dB | 6.0 KB | 41–53 % |
  | M17 | 352 (352) | N0CALL → ALL | r 0.99991, 38 dB | 6.5 KB | 42–51 % |

  The speaker comparison takes 1.5 s from the start of the speech (every 6th 48 kHz sample). The differences
  come from the RCPSP divides. The load includes the stock program, whose GMSK path still runs. Two traps,
  both in `docs/LESSONS.md`:
  * a saved state that resumes inside the patched idle packet;
  * SYS/BIOS `Task_checkStacks`, which kills the Idle task when it runs on our stack. `fv_idle_prep` widens the
    Idle task's stack range.
* **E3, the call on the screen and the voice on the speaker.** Done (TH-D74 chapter 26). While a call is heard,
  `fv__present` gives the stock GMSK receiver a D-STAR transmission (`src/fv_dstar.h`) instead of the air signal:
  MY = caller, suffix = mode, UR = talkgroup / destination, RPT2 = CC / NAC / RAN / CAN / `FRANK`, a slow-data
  message, AMBE silence in the voice frames. It starts once an id is known (or after 0.5 s of voice) and ends 0.4 s
  after the last voice frame. The voice goes in through the vocoder task's codec trampoline (0x1181FB60 →
  `fv_voc_entry`): command 1 gets 160 samples from the speaker FIFO (`fv_spk_read8k`) and state byte 2. Live
  QEMU (`-global thd74-dsp.overlay=build/hook/fv_hook.out`), stock ARM firmware:

  | Mode | Screen (RPT2 · MY /sfx · UR) | Speaker vs host | Lag | Load max |
  |---|---|---|---|---|
  | DMR | CC1 · 3112345 /DMR · TG91 | r 0.983–0.998 | 26 ms | 45 % |
  | P25 | NAC293 · 3112345 /P25 · TG91 | r 0.984–0.997 | 38 ms | 42 % |
  | NXDN | RAN1 · 32153 /NXDN · TG91 | r 0.975–0.997 | 432 ms | 44 % |
  | YSF | FRANK · N0CALL /YSF · ALL | r 0.981–0.997 | 40 ms | 51 % |
  | M17 | CAN0 · N0CALL /M17 · ALL | r 0.994–0.997 | 51 ms | 51 % |

  Every call ends with AA[02], A1 and the speaker off. Traps (`docs/LESSONS.md`): the hook's inverted polarity,
  message blocks filed per superframe, P25 flywheel frames keeping a call alive, NXDN ids after the first voice.
* **E4, transmit in the mode heard.** Done (TH-D74 chapter 27). The type-2 handler table words for 0x01 / 0x04 /
  0x22 (0x8000D0FC / D108 / D180) point at wrappers that call the stock handlers. On 0x04 the module picks the last
  mode it heard (DMR..M17; otherwise the stock D-STAR transmitter runs; `fv_tx_force` for tests). The vocoder's
  encode command (2, 160 samples at 8 kHz) feeds `fv_mic_write8k`. The converter 0x11815120 (`fv_conv_entry`, own
  2 KB stack) puts `fv_tx_f32` × 2^31 in entry 7 (AXR1 slot 1), no inversion, then does the stock copy. PTT release
  is held in the work runner: the trampoline 0x1181FC60 calls `fv_runwork`, which skips the queued 0x22 work until
  the terminator is out and the modulation FIFO is empty (at most 0.5 s; the ARM gives up after about 0.7 s).
  100 ms of modulation queued ahead on the DSP (`tx_ahead`). Live QEMU, stock ARM firmware:

  | Heard → sent | Host decode of the DSP's modulation | Voice frames | A2 after 0x22 |
  |---|---|---|---|
  | DMR | 3112345 → TG91 CC1, LC header and terminator | 216 | 0.27 s |
  | P25 | 3112345 → TG91 NAC 293 | 198 | 0.24 s |
  | NXDN | 32153 → 91 RAN 1 | 148 | 0.19 s |
  | YSF | N0CALL → ALL | 175 | 0.42 s |
  | M17 | N0CALL → ALL | 178 | 0.19 s |

  Exact check of the DSP encoders (a test program, gcc vs cl6x -O3 on c6xrun, 3 s of speech per mode): the
  host-decoded speech is identical to the host build's in all five modes (before the simulator fix: r ≈ 0).

  Traps (`docs/LESSONS.md`): handlers only queue their work; the dispatcher recopies the message after the
  handler; the 0.7 s A2 timeout; P25's link control zeroed by the simulator's missing SPLOOP reload (fixed in the
  TH-D74 repo).

## Phase E5: routes, lock and logs (docs/ROUTES.md) - done 2026-12-08

* `src/fv_route.h`: route strings (RPT1), destinations (UR: `TG<n>`, `P<n>`, a number, `ALL`, a callsign,
  `CQCQCQ` = reply), the `FRANK  G` mark (RPT2), and the same strings written for a heard call.
* Engine: the lock (`lock_mode`, the first call's channel parameters, closed 0.5 s after that call's voice ends or
  at key-up), `fv_tx_choose` (route, else lock, else 0 = stock D-STAR), `fv_tx_plan` (route over lock over heard
  over configuration; UR destination; DMR slot route > heard > `cfg.slot`, default TS2), DMR private calls (FLCO
  3), YSF DG-ID in the FICH.
* Receiver: a repeater downlink's CACH TC bit gives the DMR slot (three equal readings; mobile sync = no slot).
* Hook: the route read from the TX header at key-up (0x04); the type-4 table entry 0x01 (0x8000D27C) clears the
  lock on a channel change, except the one the ARM sends 50 ms after every return to receive; the presented
  header is RPT1 = route string, RPT2 = `FRANK  G`, UR = `TG<n>` / `P<n>`, MY cut to 8, the full ids in Message.
* Tests: `tests/route_test.c`, `tests/e5_test.c` (in `make test`); live QEMU (TH-D74 chapter 29).
* DMR TX aligned to a repeater's inbound slot timing (`fv__dmr_align`, e5_test case 7); `cfg.dmr_tx_adj` waits for a
  bench measurement. The carrier stays up in the other slot (ROUTES.md).
* QSO log / recording with a Frank call (TH-D74 chapter 29): both run. The QSO log had only the radio's own TX
  line (its D-STAR fields) and no line for the Frank call heard - a stock D-STAR call got none either in the
  emulator. **Fixed 2026-12-16**: Frank writes its own record into that same file through the firmware's own
  message to the file task (`arm/patch/fv_sd.c`, `docs/LOGGING.md` §0), so a heard call in any mode, and a
  decoded CW line, land in `KENWOOD/TH-D74/QSO_LOG/*.tsv` with the real mode in the Mode column. The TX line is
  still the radio's own - Frank adds none, because a second would double-log - but it is now **corrected
  on its way to the card**: Mode, Caller, Called and RPT1/RPT2 (`fv_sd_stock`, hooked on the one `BL`
  that reaches `0xC00455D0`). Received records also carry the **S meter**.
  With no card the firmware records nothing and shows nothing, and
  neither does Frank; with a full card it shows "Insufficient memory in the microSD card" during the
  transmission and keeps no WAV.
* Settings (Phase R): the Frank settings block in the settings store, set from a `.d74` file (`tools/frankcfg.py`,
  Menu 810): receive / transmit, default slot, `dmr_tx_adj`, own id. Not done: the on-radio menu for it and a
  no-card warning, which need the ARM change.

## Phase R: the radio (docs/RADIO.md)

* Done in the emulator (TH-D74 chapter 30): the module travels inside segment 2 (`tools/fvseg.py`) and the ARM's
  own DSP loader puts it in place: a DMR call decoded to the speaker and an auto-match DMR reply, with no overlay.
  `--rx-only` image: Frank receive, stock D-STAR transmit.
* Done: every check value of Kenwood's updater is known; `tools/fvupdater.py` makes an updater carrying the new
  segment 2 (byte-identical to Kenwood's with the stock segment).
* Done: the Frank settings block in the settings store (`tools/frankcfg.py`, Menu 810): receive / transmit on-off,
  default DMR slot, `dmr_tx_adj`, own id.
* Done: brick-risk review (RADIO.md, TH-D74 chapter 31). Updates never write the boot program, and recovery
  (programming mode) lives there. `fvupdater.py` verifies before writing and refuses any change outside the DSP
  window and the check values. The RX-only updater is built, and its exact segment 2 passed in the emulator.
* Done (2026-12-09): on the owner's radio. Stock V1.11 rehearsal, then the RX-only Frank image; first on-air
  Frank decode (YSF, from FV-encoded frames sent through an MMDVM hotspot: `host/fv_ysfnet.c`, `tools/ysf_send.py`;
  RADIO.md "First on-air result"). Next on the radio: DMR / P25 / NXDN once the owner has a DMR ID, the audio
  score, an hour's soak.
* Done (2026-12-10): R7, ARM patch delivery and code space (RADIO.md "ARM patches (R7)"). Code space DDR
  0xC016E000-0xC027FFFF, never written by the stock firmware (emulator probe with a positive control); patch
  manifests (`tools/armpatch.py`); `fvupdater.py --fw --manifest` with exact-output and recomputed-check guards; the
  "FRANK TST" string proof booted in the emulator and matched by the updater's FIRMWARE.
* Done (2026-12-11): part B, the on-radio mode select (RADIO.md "Choosing the mode on the radio", TH-D74
  chapter 36). The Frank list on `F` + `[*MHz]` (the stock value picker with a sixth kind), menu items 650-691 in
  group 6 (eight stock tables relocated, 58 references at 37 sites redirected, plus two raw words proved to be
  font bitmap data; with the picker's kind table and the CAT command table, ten relocations and 67 references at 44 sites;
  `tests/refcover.py` keeps them covered), the PTT gate's pop-up text, the mode badge in band A's tag, and the
  tail canary at 0xC027FF00. Suites `b_picker.py`, `b_menu.py`, `b_badge.py`, `b_table.py` and the gate runner
  `b_gates.py`. **The full gate run has not completed end to end yet**: on 2026-12-11 it reached the five boot
  rows, the header / PTT gate row and the picker row (and found two defects in the tests themselves) before it
  was killed and the images were rebuilt under it. `build/emu/GATE_RUN_UNFINISHED.txt` lists what ran and what
  did not; the run needs the checkout to itself for about four hours. The two updaters in `build/radio` were
  built and verified at 01:03 against that same 22:23 image, so they are **not** the current build either:
  their FIRMWARE segment differs from `build/emu/flash.b.bin` in 17,709 bytes after the rebuild. Rebuild and
  re-verify them (FIRMWARE / DSP / DSP-RX compares, the tail canary, the three untouched segments against
  Kenwood's) before anything is flashed.
* Follow-ups from part B, in the order they are worth doing:
  - **Q9: FRNK filled does not say that a key-up sends stock D-STAR.** With Frank on, transmit on, the route on
    Auto and nothing heard recently, `fvp_choose` answers `FVP_STOCK`: the badge reads **FRNK filled** and the PTT
    sends **stock D-STAR**. That is the designed meaning of FRNK filled - "Frank is on, the mode is still to be
    decided" - and it is what nine rows of `b_badge` (K1, K5, K7, K9-K13) assert. It is also the one badge state
    where what is on the screen and what goes on the air are different modes. Making it read DSTR instead was
    tried on 2026-12-13 and reverted: the fall-through it lives in is reached (transmit on) exactly when the
    answer was `FVP_STOCK`, so the condition swallowed the whole state. If it wants marking, the candidates are
    FRNK **outlined** in that state (the outline already means "Frank would not transmit now") or a sixth label;
    either changes a badge the owner reads every day, so it is his call, not a quiet edit. **For the owner.**
  - **Q8: open the setup page from the pick message.** A pick that lacks information names the menu item in the
    pop-up (`FRANK: set DMR ID (650)`) but cannot open it: the menu engine has no proven "open page N" entry.
    Finding one would turn the message into a shortcut. Answered on paper (2026-12-11, not yet proven in the
    emulator). The top menu's key table is at **0xC015ADB0**, indexed by key number; the nine digit keys have
    nine near-identical handlers (`6` is 0xC01305BC), and each one does exactly this:
    `*(uint8_t *)0xC235E332 = <group index>`; `*(uint16_t *)0xC235ABAC = <the group's first item>` (from
    0xC012F07C + 12 * index); `0xC012E2C4(0x5F)` (the level byte at 0xC235DE47 that `open_item()` checks); and
    `0xC0031514(2)` - screen 2 is the menu's page screen. Then the menu sound 0xC003AA30(2) and the redraw
    0xC00534B8(0x28). So the shortcut is two writes plus two stock calls with item **201** (Frank's first item)
    instead of the group's first, and the item's own editor is one more step: `open_item()` at 0xC012E798, which
    reads 0xC235ABAC and dispatches on the item table's +2 kind through the 0x2A-entry jump table at 0xC012E824.
    Posting key functions cannot do it: the MENU key only posts fn 0x61 into the chain
    (`0xC0068B4C` -> `0xC0030A40(0x61, 1)`), and direct entry's digits never reach the chain at all. What is
    left to decide is whether a pop-up should move the operator at all - it takes them somewhere they did not
    ask to go - and that is the owner's.
  - **Q15: a pick on a memory channel.** The list is put on the screen through the stock STEP function, which is
    a VFO function, so nothing opens on a memory channel or on CALL. Picks are made on the VFO and stored with
    Memory In. `docs/OWNER_TEST_B.md` item 14 asks the owner whether that is enough; if it is not, the list needs
    another way onto the screen there.
  - **Q14: the badge when MY is missing.** The badge says nothing about an unset MY call sign today. Whether it
    should (an outline, or a different word) is the owner's call.
  - **Q16: a badge wider than the stock element** (2026-12-11; **premise corrected and the question closed,
    2026-12-14**). The badge carries PTT-sized letters, three of them, so `NXDN`, `DSTR` and `FRNK` are drawn
    `NXD`, `DST` and `FRK`. Four letters at that size need about 35 px and the mode-tag element is 24.
    This entry used to say the strip to the right could not be painted because "the firmware's tag dispatcher
    (`0xC00788D2`, a 15-case jump on the state byte at `0xC235E2FD`) blits the whole tag row again", and that
    full names would therefore need **a new hook on the dispatcher** - a new insertion site in a function only
    partly read. **`0xC00788D2` is not a tag dispatcher.** It is a four-instruction wrapper around the palette
    resolver: `0xC235E2FD` is the display theme, passed as the second argument, and the 15-case jump inside
    `0xC00788E4` switches on the palette number. It writes no pixel, it is called once per row by every erase on
    the radio, and hooking it would not change draw ordering at all. What blacked out the strip was the ordinary
    erase pass of an element draw, and what owns x 76-101 in DV is **element 42 or 43**, rect `(76, 20, 26, 12)`
    in the digital-line tables `0xC0131DA8` / `0xC0132488`. So a wider badge - or a caller-ID strip - needs **no
    new insertion site**: it needs the existing H1 hook extended to that element's image id, and an answer to
    what elements 42 and 43 indicate, which nobody has yet. Full working: `docs/CALLERID_DISPLAY.md` sections 2
    and 3; the correction and its lesson are in `docs/LESSONS.md`. **Still the owner's call** whether a
    four-letter badge is worth covering an unidentified stock indicator.
  - **Q17: why the transmit-power letter differs between runs of the same image** (2026-12-11, open). The main
    screen's second row reads `PTT H FM` in most emulator runs of `build/emu/flash.b.bin` and `PTT L FM` in
    two - the hook-site audit, which runs with a debugger attached, and the stock reference session of row
    P16, which runs with the DSP simulator off. The images are byte-identical below 0x200000, so no stored
    value differs; something the radio reads at start-up does. The battery-voltage reading is the obvious
    suspect, since the radio limits power on a low supply. It is not deterministic: audit T15a's random-RAM
    pair booted `H` against `L` at 07:50 on 2026-12-11 and alike at 08:34, same seed, same image, nothing
    changed in between but the hour - which rules the stored settings out for good and points at timing.
    Nothing in part B depends on the answer - P16 checks that the two sessions booted alike before comparing
    their pixels, and reports a difference made only of that letter as this question rather than a failure -
    but an emulator whose boot state depends on how fast it boots will mislead some later test, so it is
    worth settling.
  - **R9: the number editor should advance the cursor on a typed digit** (2026-12-11, owner request, from the
    bench while entering Menu 650/660/672). Two observations, one of them already answered:
    * *The cursor starts at the far right.* That is Kenwood's editor: it loads the value and leaves the cursor
      on the last cell of the padded field. The way in is `Clear`, a **long press of `[A/B]`**, which empties
      the field and puts the cursor on cell 0 (chapter 29). No change needed, but the owner had to be told,
      which means the steps file should say it.
    * *A typed digit should move to the next cell.* Worth doing. The rule is per **key**, not per field:
      advance when the key's row in the charset holds exactly one character. `fv_rows_digits` is one character
      on every key, so 650 / 660 / 662 / 670 / 672 advance on every digit; `fv_rows_tg` has `7P`, so only key
      7 stays put; `fv_rows_hex` has `2ABC` and `3DEF`, so only 2 and 3 stay put. No per-field special case
      and no multi-tap timer - the radio has none and never has.
    The work: the editor is the firmware's own and is shared with every stock item, so the hook must check the
    live descriptor against `fv_txtdesc_extra` before advancing, or the radio's own fields change behaviour -
    which is the one thing this patch must never do. Needs an RE pass on the editor's key-handling site (the
    charset hook at 0xC0060208 is nearby but is not it), then A-T4 and A-T15b re-run for the pixel comparisons.
    Deliberately **not** in the image flashed on 2026-12-11: no rebuild under an on-air session.
  - **Q18: audit T16 does not raise a beacon yet** (2026-12-11, work item rather than a question). The row
    that protects chapter 38's `tx_other` fix - an APRS beacon must not clear band A's Frank lock - pressed
    `[6]` alone, which is not the beacon key, and `F` + `[6BCN]` is refused anyway while APRS is off. Its
    recording has always been silent, so the row has never exercised the path it names; it now says so
    instead of passing. Scripting it means the Menu 500 call sign, Menu 506 data band B, Menu 510 Manual,
    Menu 401 My Position 5 `Use`, and `F` + `[5LIST]` to switch APRS on - every screen of which chapter 38
    section 4 photographs. Until then the claim rests on the real radio.
  - the on-radio settings menu beyond Frank's own items, if the owner wants more than 650-691.
* First real radio: rehearse recovery with Kenwood's stock updater, then the RX-only image. Needs the owner's
  go-ahead (RADIO.md). Then TX into a dummy load at low
  power, checking deviation on a service monitor. Kenwood's stock updater restores the radio.

## Phase T: the transmitter on the air (opened 2026-12-11, blocking)

The full part-B image transmits a full-power carrier that no receiver decodes, in every Frank mode. The evidence,
the eliminations and the captures are in `docs/ONAIR_20261211.md` section 5; the test-design lesson is in
`docs/LESSONS.md`. YSF, P25 and NXDN fail identically, so the fault is in the path they share, not in a framer.

* **T1: measure one key-up. Done 2026-12-11** (`docs/ONAIR_20261211.md` section 6; `tools/iqmeas.py`,
  `tools/symlevels.py`). An RTL-SDR on the hotspot Pi captured a Frank YSF key-up and a stock D-STAR key-up in
  one file. Results: the C4FM eye is textbook (four levels, ratio 3.16 against an ideal 3.00) but **2.485x too
  wide** - outer symbol +-5.965 kHz against YSF's +-2.400 - and the modulation ring **underruns about 8.5 times
  a second** (94 gaps in 11.1 s, 3.19 % of airtime, one of 262 ms). The framing is correct: the independent
  `tests/emu/ysf_demod.py` found real YSF frames at the 100 ms cadence with 0-3 sync errors, 12 of 110, in the
  gaps between underruns. Polarity is settled too - the demodulator reports `-` relative to the capture and
  decodes.
* **T2: make the silent failure loud. Done 2026-12-11.** `fv_tx` counts every sample it has to invent because
  `mod24` was empty, in `e->mod_starve`, and only in the states that carry data (`FV_TX_HEADER` to `FV_TX_TERM`):
  `FV_TX_PREROLL` and `FV_TX_TAIL` are silent on purpose, and counting them made all five selftest modes fail on
  the first run. Two more counters came with it: `rx_work` (samples the five receivers ran over, which must be 0
  while transmitting) and `rx_drop`. `mod_starve` is published in `fv_stat`, **appended at the end of the
  structure** so that no word index `docs/RADIO.md` names by position moves. The on-radio readout (badge digit,
  menu item or CAT reply) is **not built**: the SDR capture of T1 is the external readout for now, and the host
  test below is the gate that has to hold. That is a deliberate gap - on the radio a hole is still silent.
* **T3: the DSP branch's failure mode, in a test. Done 2026-12-11.** `host/fv_host.c` grew two knobs:
  `FV_TASK_LATE=n` calls `fv_work` only every n-th 0.5 ms block (so n = 15 is a 300 ms gap, past the new 200 ms
  cushion) and `FV_TASK_RXFEED=1` feeds the receive FIFO while transmitting, which is what the radio does. The
  selftest now fails on `mod_starve != 0` or `rx_work != 0`. It has teeth: on time, all five modes pass; at
  `FV_TASK_LATE=15` three of five report `STARVED: modulation ring empty for ...` and `SELFTEST FAILED`; with
  `FV_TASK_RXFEED=1` all five pass and the test prints `during TX: 285453 receive samples arrived, 285453 dropped
  unprocessed, 0 given to the receivers`. **Not done:** an emulator TX capture at 1.0x sim speed.
* **T4: the deviation scale. Done 2026-12-11.** `FV_TX_FS_PER_KHZ` is now **0.01754** (was 0.0436), with the
  measurement and its date in the comment, and `fv_tx_f32` uses `cfg.tx_fs_per_khz` only if it is set. It took
  two builds: the DSP module's own `CFG` set that field positionally to the old 0.0436f, which no grep for the
  field's name finds and no host test exercises (they all leave it 0), so the first set of updaters verified
  clean and would have transmitted exactly as wide as before. `tools/modlevel.py` measures the symbol levels of
  an emulator transmit capture and caught it; `tests/test_txscale.py` now fails on any positional initialiser
  that sets the field. Measured in the emulator, against the stock D-STAR burst as a control: the YSF outer symbol went from
  0.08559 FS to 0.03449 (2.48x), P25 0.08557 to 0.03428 (2.50x), DMR 0.09158 to 0.03706 (2.47x), and
  Kenwood's own D-STAR stayed at 0.05223 to five decimals. `tests/emu/b_dsp.py` now checks all three against
  the level the engine asks for, and does so live: DMR 1.000x, P25 1.004x, YSF 0.997x. Predicted on air: a YSF outer symbol of +-2.400 kHz (5.965 / 2.48).
* **The underrun fix itself.** Two changes, both in the shared engine so the host test covers them:
  * `fv_work` now has a transmit-priority path. While `tx_state != FV_TX_IDLE` it fills the modulation ring
    *first*, throws away the queued receive samples instead of running five receivers over them (the radio
    cannot hear anything while it transmits), encodes the microphone frames, then tops the ring up again. The
    old order ran the receivers and the speaker decoder over a 341 ms FIFO before touching the ring.
  * `FV_TX_AHEAD` in `dsp/hook/fv_hook.c` went from 2400 (100 ms) to 4800 (200 ms), so a late idle task has
    twice the slack before the air hears it.
  The fill loop is now one out-of-line helper, `fv__mod_fill`. That is not a style choice: with it inlined at
  three call sites the DSP module overflowed its DDR window, and factoring it out freed about 15 KB.
* **The module window moved down.** Even so the module did not fit, so `FVDDR` now starts at **0xC2025AA0**
  instead of 0xC2026000 (+0x560 bytes; `tools/fvupdater.py`'s `MODULE_WINDOW` and `docs/RADIO.md` follow). The
  stock image's last non-zero byte in the window is 0xC2025A8F and audit A-T11 watched the whole tail above it
  with no DSP access; `fvseg.py` refuses to overwrite a non-zero stock byte, so a wrong start address fails the
  build. The module now ends at 0xC209FC78, 0x288 bytes below `fv_pub`.
* **Owner's decision, 2026-12-11: T2 and T4 ship in one image**, verified together in the emulator and flashed
  once rather than twice; the owner then asked for that image the same evening ("make the fixes and put the
  firmware update on my desktop"), so it was built and staged on the bench laptop.
* **T6, open: where Frank's extra 2.6x of transmit gain comes from.** The same capture measured both paths.
  Kenwood's stock D-STAR puts 0.0523 FS on the air as about 1.2 kHz (0.044 FS per kHz); Frank puts 0.1012 FS
  on the air as 5.965 kHz (0.017). `FV_TX_FS_PER_KHZ` now absorbs the difference, which is enough to transmit
  correctly but is not an explanation. Candidates: a deviation or TX-gain setting the stock converter applies
  and the Frank stub does not; a different entry of the audio-out table (0x118273F0 entries 6-9); a divide on
  the stock side. **Why it matters:** if that gain is a setting, this constant is calibrated to one radio with
  one set of settings, and another radio - or this one after a Full Reset - could transmit at a different
  deviation. Measure it before anyone else flashes Frank Mode.
* **T7: the transmit polarity. Done 2026-12-12** (`docs/ONAIR_20261212.md`). Frank transmitted C4FM **inverted
  on every mode** - the sync word is clean and upside down, so no standard receiver could sync while the carrier
  and the spectrum looked right. Measured in one capture holding both an FT2D that the hotspot decodes and Frank
  1.5 s later: the reference reads polarity +, 113 of 159 frames; Frank reads -, 27 of 33; each forced to the
  other polarity gives **0** frames. `fv_tx_f32` now emits the `+3` symbol as a negative sample, `cfg.tx_invert`
  flips it back for a radio that does not invert. Our own receiver auto-detects polarity (`src/dv_rx.h:76`), so
  **no loopback test could ever have caught this**; `tests/emu/b_dsp.py` `tx_pol()` now measures the built
  image's McASP output with `tools/c4fm_sync.py` instead.
* **T8: the deviation, and the swapped mode index under it. Done 2026-12-12** (`docs/ONAIR_20261212.md`
  section 5). The first attempt raised `fv_dev_khz[YSF]` from 1.8 to 3.0 kHz and **changed nothing the radio
  did**: `franken/dv_tx.h` has `YSF = 4, M17 = 5`, `tools/modlevel.py` held that order in a hand-written tuple
  with the two transposed, so the edit landed in M17's row - and the measurement built to catch exactly this
  kind of mistake agreed the fix had landed, because its expectation came from the same wrong tuple. With the
  indices right the three checked modes read one pulse-shape factor (1.084 / 1.088 / 1.092 for DMR / P25 / YSF)
  instead of three, and 0.819 turns out to be 1.092 x 1.8 / 2.4 exactly.
  **The consequence is wider than YSF:** `FV_TX_FS_PER_KHZ` had been fitted on 2026-12-11 to a YSF burst while
  YSF's deviation was being read from M17's row, so it absorbed the 2.4/1.8 error and every mode has
  transmitted about **32 % wide** since (DMR near 2.57 kHz instead of 1.944). Two captures two days apart agree
  on the air calibration to 0.7 % (0.01435 and 0.01445 FS per kHz), so the constant is now **0.013234** =
  0.01440 / 1.088, and `fv_dev_khz` means kHz on the air. YSF's row is **3.0**, measured: the FT2D the hotspot
  decodes puts +-2.992 kHz outer on the air against Frank's +-2.385. Guards: `tools/modlevel.py` reads the order
  out of the enum, and `tests/test_txscale.py` fails if a row loses its index label, if the order is written
  down twice, if `fv_a3` drifts from `dv_mod`'s `a3[]`, or if YSF goes back to 1.8 - each checked by
  reintroducing the bug. **Predicted, not measured: DMR 1.94, P25 1.80, NXDN 1.05, M17 2.41 kHz.** Four modes
  ride on one calibration derived from the fifth; the next capture should check them.
* **T10, open: measure DMR, P25, NXDN and M17 on the air.** All four ride on one calibration constant derived
  from YSF, so all four are predictions: 1.94, 1.80, 1.05 and 2.41 kHz outer. `tools/devscan.py` scanned every
  burst in the three remaining 12-12 captures and could not settle them - level alone does not identify a mode,
  and a TDMA burst seen by a four-level clusterer reads low with a ratio over 4.4. **The next on-air test keys
  each mode in turn, announced, in one capture**, with YSF as the reference whose air deviation is known. The
  same capture also carries a 3 % error bar to narrow: four YSF bursts read 2.320-2.331 kHz where
  `tools/symlevels.py` read 2.385 on the burst the calibration came from.
* **T11, done: the YSF FICH.** Measured off the air against two transmitters the hotspot decodes (its own parrot
  and the owner's FT2D), every FICH byte: ours carried **BN = 2** in every frame where both send 0, and the
  header and terminator claimed **FN 4 of FT 2, block 2 of total 0**. A hard-coded initialiser in
  `franken/dv_tx.h`, never decoded by any test - `txframes_test.c` checked FI, DT, CS and the FICH CRC, which is
  computed over bytes of our own choosing and therefore passes on nonsense. Fixed to `20 / 60 / A0` with byte 1
  `0x07`, verified off the emulated air by `b_dsp.py tx_fich()`. Full audit of all five modes: `docs/HEADERS.md`.
* **T12, open: NXDN announces its call on the wrong channel.** `dv_tx_nxdn_msg` carries VCALL and TX_REL in a
  FACCH1 while its LICH says USC = 2 (SACCH superframe). A standard NXDN transmitter announces a call with
  USC = **SACCH-NS (0)** and the layer-3 message in the non-superframe SACCH, and MMDVM's LICH constants are
  built around that split. A receiver keying its header handling off `USC == SACCH_NS` never sees ours as a
  header; MMDVMHost would probably still open the call by late entry from the superframe, about 320 ms in, and
  end it on a timeout instead of on TX_REL. Same shape as the polarity fault: the transmitter was built to
  satisfy our own receiver, which reads VCALL out of FACCH1. Needs a SACCH-NS frame builder, and confirmation
  either from `NXDNControl.cpp` (the fetch timed out twice) or from an on-air test with NXDN armed.
* **T13, open: the P25 status symbol value.** We send a `00` dibit every 70 data bits; a subscriber on an inbound
  channel conventionally sends `01`. Receivers strip status symbols by position, so this cannot stop a decode -
  but nothing has measured it.
* **T9, open: transmit start-up latency.** One Frank key-up of 0.95 s carried exactly one zero-deviation gap,
  **360.9 ms beginning 10 ms into the burst**: carrier up, modulation not yet started. Two other key-ups in the
  same capture show nothing like it (0.19 % and 0.70 % of their length in gaps, none over 1.04 ms). This is what
  was recorded on 2026-12-11 as a mid-stream underrun; it is not one. Not yet reproduced on demand.
* **T5: do not transmit in a Frank mode on the air** until the polarity image is flashed (T7 superseded the
  2026-12-11 wording: the deviation was right and the signal was still undecodable). Stock D-STAR and FM are
  unaffected. After the flash: one YSF key-up should decode on the hotspot, and `tools/c4fm_sync.py` on a fresh
  capture should read polarity **+** on the air with most frames above 0.8 - then P25, NXDN and DMR.

## Risks and open questions

* **CPU.** Five receivers plus a vocoder at 288 MHz. Phase C answers this.
* **Discriminator bandwidth.** The FM IF filter of a D-STAR radio is narrow (about 6.25 kHz channel). C4FM at
  ±1.8 kHz fits, but M17 at ±2.4 kHz may be cut. Check this with real off-air recordings later.
* **TX modulation response.** The two-point modulator (VCO + TCXO) gives a flat response down to DC. If its low end
  is high-passed, 4FSK with long runs needs pre-emphasis. Measure this in the emulator's TX capture, and later on the
  bench.
* **Licensing.** See README: use the neo back end privately. Any image that leaves the house should use the
  clean-room back end, and its AMBE+2 half only after the patent is clear.
