# Reading the radio: a `FK` CAT command

Owner decision, 2026-12-13: telemetry goes out over the USB CAT port, and the build may
include software PTT **only** behind an arming command, a hard per-key-up ceiling and a
dead-man timer.

## Why

`fv_stat` counts about sixty things - hook calls per band, `in24_lost`, `vq_lost`, the
signal peak, `band_a_mode`, `gate_*`, `mod_starve` - and `fv_dbg` holds 0.5 s of the audio
the module actually hears. None of it can be read out of a real radio. docs/LESSONS.md said
so on 2026-12-11 and the point was ignored twice before the night of 2026-12-13 ran out of
bench hypotheses for the receive fault:

* `dv_rx` decodes real off-air YSF from both an FT2D and the hotspot's own modem, 69/69
  frames, at any gain over 540:1, either polarity, with a DC bias worth 6 kHz of tuning
  error, through any receive filter 5 kHz or wider (tests/air_rx.sh).
* The radio hears the signal: with a known 8 s YSF call on the air from the hotspot, CAT
  polling showed `BY 0,1` and `SM 0,5` within 200 ms of key-up, held for the whole
  transmission, band A in `MD 0,1` (DV). It decoded nothing.

So the fault is between the FM detector and the decoder, and only the module can say where.

## The CAT port works

The blocker was never the radio. **DTR must be asserted** or the TH-D74's CDC endpoint never
drains: the port opens, writes buffer, and the third one fails with "the semaphore timeout
period has expired". `scratchpad/d74cat.py` sets `dtr = True` and the radio answers at once
(`ID TH-D74`, `FV 1.11`). Baud is ignored; commands and replies end with CR. See
TH-D74 log/LESSONS_LEARNED.md 2026-12-13.

The service table is not a way in: chapter 12 swept all 19 service-only commands and every
one answers `?`, and how that table is selected was never found. So the command goes in the
standard table.

## Where the command goes

The standard table is **53 rows of 8 bytes at 0xC002A82C**: `[handler|1][name 2 + pad 2]`.
It is reached by `adr`, not by a literal, which is why `tools/valrefs.py` never saw it. Two
walks read it, both in the dispatcher at 0xC002A798 and the one ending at 0xC002A794:

| site | stock bytes | new bytes | what |
|---|---|---|---|
| 0xC002A71A | `352d` | `362d` | `cmp r5, #0x35` -> `#0x36` (walk 1 bound, 53 -> 54) |
| 0xC002A720 | `42a0` | `4248` | `adr r0, #0x108` -> `ldr r0, [pc, #0x108]` |
| 0xC002A7D6 | `352c` | `362c` | `cmp r4, #0x35` -> `#0x36` (walk 2 bound) |
| 0xC002A7DC | `13a0` | `1348` | `adr r0, #0x4c` -> `ldr r0, [pc, #0x4c]` |
| 0xC002A82C | `0G` handler ptr | pointer to the copy | the shared literal slot |

Both `adr`s resolve to 0xC002A82C, so one literal serves both. ADR T1 and LDR-literal T1
share the Rd and imm8 fields, so only the opcode byte changes - exactly the `kinds_adr_*`
technique already in hooks.json (`a7a1` -> `a749`). Overwriting the stock table's first word
is safe once both walks read the copy, as `kinds_ptr` does for the picker's table.

So: a `copy` hook for the 424-byte table into patch space, 8 more bytes for an `FK` row,
four 2-byte `bytes` hooks, and one `word` hook. No new code space for the dispatcher at all.

## The handler interface

From the `ID` handler at 0xC002B078 and the `FV` handler at 0xC002B0B8:

* called as `handler(r0 = the command text, r1 = length, r2 = context)`; the dispatcher does
  `ldr r3, [r7]; blx r3` at 0xC002A802.
* **reply: 0xC002C134(r0 = the 2-char command name, r1 = payload, r2 = payload length)**.
* **`?`: 0xC002BF68()** - but 72 callers share it, so hook the dispatcher, never this.
* `ID` checks `r1 == 3` ("ID" + CR) before answering, and calls the `?` sender otherwise.

## Command set (draft)

    FK                 -> FK <abi>,<fv_stat magic>,<word count>     presence and version
    FK S,<n>[,<k>]     -> FK S,<n>,<hex words>                       k fv_stat words from n
    FK D,<n>           -> FK D,<n>,<hex>                             a chunk of fv_dbg
    FK C               -> FK C<present><on><wpm 2><margin 4><windows 8><lost 4><stuck 4><line>  CW receive
    FK Q               -> FK Q<held 4><ever 8><dropped 4><card 1><lines 4><nocard 4><nomsg 4>
                             <stock 4><fixed 4>
                                                                     the contact log, and the microSD half
    FK Q<nn>           -> FK Q<nn><record>                           one contact record, oldest first
    (THERE IS STILL NO COUNTER RESET. This table used to list an `FK C` that cleared the counters; no such
     command was ever implemented, and as of 2026-12-15 `FK C` means CW receive instead. Take deltas - the
     counters reset only when the module is re-inited, i.e. on a power cycle. arm/patch/fv_cat.c implements
     A, T, K, W, R, Z, C, S and D, and the radio answers '?' to anything else.)

**`FK C`** reports what the CW decoder has, and is only meaningful in a CW receiver build
(`tools/mkupdaters.sh --cwrx`). The fixed fields are 24 characters and the decoded line is last, so a host can
take the rest at fixed offsets; the line is space padded and its spaces are real - the decoder's word gaps are
the point of it. `present` is 0 when the DSP module publishes no CW block at all, which is a different state
from a decoder that has heard nothing, and the two were worth separating: on 2026-12-15 a whole afternoon went
into readings that could not tell "nothing is there" from "nothing is running". `margin` is signed, in counts of
128 per factor of two in power, so dividing by 42 gives decibels. `windows` is the reader's own cursor - if it
does not advance, the detector is not running - and `lost` counts windows the ARM was too late to read, which
should stay 0 and means a decode cannot be trusted if it does not. `stuck` counts the times the slicer latched
on a mark that never ended and the watchdog broke it (`docs/CW.md` §3.7) - the three together are what tell a
latched decoder from a starved one from a stopped one, which on the screen all look the same.
`tools/fkcat.py COM13 cw [period]` prints the lot once a second.

`stuck` was added on 2026-12-16 and moved the line four characters to the right. `tools/fkcat.py` reads both
layouts: four hex digits at offset 20 are the count, anything else means an older radio and `stuck` is reported
as unknown (`-`), not 0. That test cannot distinguish an old radio whose line begins `DEAD` - see `docs/CW.md`
§3.7a for the trade and `tests/test_fkcat_cw.py` for it written down as a test.

**`FK Q`** is the contact log (`docs/LOGGING.md`, `arm/patch/fv_log.c`). `FK Q` alone answers how many
records are held, how many have been written since power-on, and how many scrolled out of the 128-record ring -
so a host can tell "nothing happened" from "it all went past while you were not reading".

Since 2026-12-16 it also answers for the **microSD card** (`arm/patch/fv_sd.c`), in four fields **appended at
the end** so a host written for the older reply still reads the first three: `card` is `1` when a line written
now would reach the card - a card mounted AND the radio's own Menu 180 QSO Log On - and `lines`, `nocard` and
`nomsg` are records written to it, records dropped for want of a card, and records dropped for want of a
message block. That turns "why is my log empty" into one question with one answer over the cable.
`tools/fvlog.py` prints all of it in a line of plain English, and reports the card half as unknown rather than
absent when the radio is an older build (`tests/test_fvlog.py`).

Two more were appended the same day, by the same rule: **`stock`** is how many QSO lines the firmware's own
logger wrote (every one of them passes through our hook at `0xC00452E4`) and **`fixed`** is how many of those
were TX lines corrected to the Frank mode. They separate two faults that look identical from the card: a
key-up that produced no corrected line, and a key-up that produced no line at all.

`FK Q<nn>` returns
record `nn`, **oldest first**, as 47 fixed characters - 49 with an S-meter reading - and then the text:

    <yy><mo><dd><hh><mi><ss>  12  decimal, from the radio's RTC
    <mode>                     1  0-6 as FVP_*, 7 = a decoded CW line
    <flags>                    2  hex: 01 talkgroup, 02 the clock was not set, 04 the text was cut,
                                  08 the radio transmitted it, 10 an S-meter reading follows
    <src> <dst> <freq>      8 ea  hex; freq is hertz - band A's for a call, band B's for CW, 0 if unknown
    <frames> <lost>         4 ea  hex
    <smeter>                   2  hex, ONLY when flags has 10: the level, 0..5
    <text>                 0..36  the source call sign, or the decoded CW line

**The S-meter field is optional and in front of the text**, which is only safe because it is self-describing:
flag `10` says whether it is there. An older radio never sets the flag, so an older record parses with the
text at 47; a newer one with a reading parses with it at 49. Nothing has to know which build it is talking
to - which is the same property the appended summary fields have, reached a different way because a
variable-length field cannot be appended after.

`tools/fvlog.py COM13 --adif out.adi` reads the lot and writes ADIF. The text is last and the fields before it
are fixed width for the same reason as `FK C`: the text can contain anything, including spaces and the letter
the op character would be.

**What `FK D` returns depends on the build.** In a release module `fv_dbg` holds 0.5 s of the voice handed to
the transmit ring, at 8 kHz, from the first sample above 100/32768. In a module built `-DFV_CWTAP=1`
(`FVCW=1 dsp/hook/build.sh`, `tools/mkupdaters.sh --cwtap`) it holds 0.5 s of the **speaker stream** instead,
armed at 2000/32768 and taken once per power cycle before anything has been transmitted - the measurement
`docs/CW.md` §6.1 exists for. `tools/fkcat.py COM13 tap <file.wav> <pitch>` reads the whole buffer and says
what is in it. Nothing else about the two builds differs, which is exactly why the measurement updater has its
own file name.

`fv_stat` lives in the DSP module region (DDR 0xC2026000-0xC209FFE0), which the ARM can read
directly; the exact address comes from the module's map file. docs/RADIO.md already names
`fv_stat` words by position, and `mod_starve` was deliberately appended last so no index
moves - keep that rule. Appended since: `dbg_addr`, `dbg_cap`, and for m50 the DMR receiver's
polarity state - `dmr_pol` (signed: +1 normal, -1 inverted, 0 not yet determined), `dmr_locked`
and `dmr_try`. **96 words, and 96 is the ceiling.** The count appears in four places - the struct
in `dsp/hook/fv_hook.c`, `FIELDS` in `tools/fkcat.py`, `FV_STAT_WORDS` in `arm/patch/fv_cat.c`
and the word count asserted by `dsp/hook/build.sh` - and `tests/test_statlayout.py` asserts all
four agree. A short count is worse than a crash, because the ARM answers `FK R` for fewer words
than the module publishes and every field past the gap is read at the wrong offset.

The ceiling is physical, not stylistic. `FVSTAT` in `dsp/hook/lnk_hook.cmd` is `0x180` bytes = 96
words, and it cannot grow: `fv_pub` is pinned at 0xC209FF00 immediately above it, in its own L2
line. A 97th word fails the TI link - *placement with alignment fails for section `.fvstat` size
0x184* - and nothing else catches it, because the only check is the module build, which needs the
CGT. (This is how the m50 step-2 `set_rxinv` word was caught: every host test was green and the
module would not link.) `test_statlayout.py` now reads the region length out of the linker command
file and fails here instead. Past 96 words, `fv_stat` has to move down and `FV_STAT_ADDR` -
together with the module-DDR upper bounds in `arm/patch/fv_cat.c` and `tests/emu/b_cat.py` that
use the same address - has to move with it.

`set_adj` carries **two** int16 settings fields packed into its one word, for the same reason: the low half is
`dmr_tx_adj` (block +6..+7) and the high half is the transmit frequency trim (block +12..+13, `docs/TRIM.md`).
With no trim set the word reads exactly as it did before the pack, because `dmr_tx_adj` is an int16 and the high
half is then zero. `tools/fkcat.py` splits it — field kind `:h` — and shows
`set_adj 0/450 0x01C20000  (dmr_tx_adj 0 samples, tx_trim +450 Hz)`. Packing is what "repurpose instead of
appending" looks like at 96 words; the alternative was no readback at all for a settings byte whose whole path
from `.d74` file to module needs verifying after a flash.

There is deliberately **no** `set_rxinv` word: `dmr_pol` already reads the settings block's byte
+5 back, because `dv__mrx_setup` copies `rx_invert` into `pol` at init. Read before the first DMR
call it *is* the pinned value (0 = infer, ±1 = pinned), which is what verifies the settings byte
end to end after a flash; read after a call in infer mode it is the inferred value instead.

`dmr_pol` exists to answer two questions from one successful DMR call: whether the radio is
latching polarity wrongly (m48's carried-state hypothesis), and which value `fv_config.rx_invert`
should take for this radio - which the bench fixture cannot say, because its polarity is a
property of the capture path rather than of the TH-D74.

## Software PTT - gated

**Kenwood already ships software PTT.** Dumping the 53 stock command names out of the relocated table gives
`... RX SQ SR SH TX UP ...`: `TX` is row 15 and `RX` is row 11, both answering on the same port as `ID`. So the
keying was never ours to add - only ours to gate - and `FK T` goes through the stock handler at 0xC002AE68
unchanged, with `FK R` and the dead-man going back through 0xC002AD4C.

    FK A        -> FK A        arm for 60 s. Expires by itself. An unarmed FK T is refused with `?`.
    FK T        -> FK T        key up, for at most 10 s, whatever the host does next
    FK R        -> FK R        back to receive now
    FK K        -> FK K<ddd>   kick the dead-man; the reply is the ticks of ceiling left, so the host sees it run
    FK Z        -> FK Z        disarm and unkey

All three limits count down in `fv_ptt_tick`, called from `fv_badge_h4` - task 0xF's ADC scan, **every 5 ms** -
not from the CAT task. So they hold whether or not the host is still there, whether or not CAT still answers, and
whether or not the command task ever runs again; `tests/emu/b_cat.py` measures the ceiling and the dead-man by
deliberately saying nothing and watching the radio drop the carrier by itself. A host-side limit is not a limit.
A run-off also clears the arming, so a host that died mid-transmission has to arm again before it can key.

The state lives in `fv_once`, which `fv_boot_check` clears at the first hook call of every start: a radio that
restarts is never left armed or keyed.

**What is not gated:** the stock `TX` row, which is left exactly as Kenwood ships it. It was open before this
patch and it is open after; gating the dispatcher's own walk is a bigger change than belongs in the build before
an unattended run, and the relocated copy is emitted as fixed firmware bytes, so a row inside it cannot be
repointed from `hooks.json` as things stand. Set the radio's own time-out timer as the backstop for that one.
