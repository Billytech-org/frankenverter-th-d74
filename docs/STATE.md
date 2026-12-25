# State — updated 2026-12-18 (DMR, P25 and NXDN were ONE fault: the receive offset. All five modes transmit clean)

**Update this file when work lands.** It is the first thing to read, and it exists because a session
was spent rediscovering facts already recorded elsewhere in this repo. One screen, present tense,
no history — history lives in `docs/PLAN.md` and `TH-D74/docs/journey/raw/`.

## The other documents, and when to read which

Added 2026-12-14, when this repo acquired a public future and a sibling. Read the one that matches your task
rather than all of them.

| Document | Read it when |
|---|---|
| `docs/BUDGET.md` | **Before adding anything to the DSP.** FVDDR has **1,437 bytes** free in the plain build and **209** in the CW build (measured 2026-12-16; the 1,181 this line used to quote was a map on disk, not a rebuild); the ARM patch region has 1.07 MB. Which processor a feature lands on decides whether it fits, and that is not obvious from the feature description. |
| `docs/PRIOR_ART_OPEND74.md` | Working on the trim, the D-STAR transmit tail, or DMR slot timing. Another project solved these first. |
| `docs/CLEANROOM.md` | **Before reading anything from OpenD74.** Their prose yes, their source never. The record of what was read lives there. |
| `docs/COMPARISON.md` | Deciding what to showcase, or what to fix. Where we are ahead, and the table of where we are behind. |
| `docs/PUBLIC.md` | Anything to do with going public. What ships, what does not, the patent date, and the pre-publication checklist. |
| `docs/WEBPATCH.md` | The browser patcher. The no-upload decision and the three waivers. |
| `docs/TRIM.md` | The transmit frequency trim, and §7 is the on-air measurement that has not been run. |
| `docs/POCSAG.md` | POCSAG, and §10 for the `FV_POCSAG` guard. |
| `docs/ARCHITECTURE.md` | **First, if you think this is an ARM patch.** It is not: all five modes are DSP code, 240,768 bytes of `.text` against the ARM patch's 40,504 (2026-12-16; it was 23,668 before the contact log, the CW decoder and the screen line, and all three of those are ARM work). What runs on which processor, and why. |
| `docs/YSF_BRANDMEISTER.md` | Reaching BrandMeister over YSF instead of DMR — our best transmit mode instead of our worst — and the four things on the hotspot that are not ready. |
| `docs/BOOTLOGO.md` | The boot splash, the IMAGE DATA bank's format, and §6's list of every place the KENWOOD wordmark is **not**, so nobody repeats that search. |
| `docs/DUALRX.md` | **Before proposing anything that grows the DSP.** The dual-receive costing, and the four `BUDGET.md` corrections it produced — including that the usable contiguous hole is **1,176** bytes, not the 1,181 FVDDR reports. |
| `docs/PREPUB_AUDIT.md` | **Before anything to do with going public.** 31 checks, 13 must-fix, and the finding that publication cannot come from this repository at all. |
| `docs/LICENSE_DECISIONS.md` | The licence has a name asserted by 100+ files and no text. Six decisions only the owner can make. |
| `docs/ONAIR_20261215_m17.md` | M17 on the hotspot — what was changed, and how to restore it. |
| `docs/ONAIR_20261216.md` | **The post-flash sweep, and the hotspot that logs a transmission it does not make.** Read it before blaming Frank for an air test that decodes nothing: the radio's receiver was proved good on FM broadcast in the same session. |
| `docs/HEADERS.md` | **Before trusting any test.** Every signalling field, and §8 on four green tests that watched a defect ship. |
| `docs/gallery/MANIFEST.md` | Screenshots staged for the public page, and the list of shots we do not have. |
| `docs/CW.md` | **CW: the whole record.** Measured, built, and what the one unmade measurement decides |
| `docs/cw/` | The earlier CW notes. Superseded where they disagree - menus 172/173/174 do not exist |
| `docs/MANUAL.md` + `docs/QUICKREF.md` | **The user-facing description of the radio.** Update both whenever a user-visible behaviour changes — see `CLAUDE.md`. Render with `tools/mkmanual.sh`. |
| `docs/YSF_ROUTING.md` | Reflectors, DG-ID and BrandMeister, field by field, on both machines. Menu 680 is the only destination control Frank has, and only DGIdGateway reads it. |
| `docs/DESTINATIONS.md` | **The destination list on the radio.** F + [*MHz] now offers 27 rows: six modes then 21 reflectors, rooms and talkgroups, generated from the hotspot by `tools/frankdest.py`. Read it before hand-editing `arm/patch/fv_dest_data.h`, which is generated. |

**Sibling project (separate, not in this repository):** Franken-Suite, the cross-platform desktop app (Python + PySide6,
private, no remote yet). 288 tests. Its `core/` imports no Qt and it launches `qemu-system-arm` as a **subprocess**,
never linked, because QEMU is GPL-2.0. The 40-byte memory channel record is **fully decoded** and its codec
is in `franken_suite/core/d74.py` (418 tests), so the channel editor is no longer blocked - the field reference is
`TH-D74/docs/journey/raw/chrec_channel_record.txt`.

## Where Frank Mode stands

* All five modes (DMR, P25, NXDN, YSF, M17) work on the bench, receive and transmit.
* **On the air, TRANSMIT is proven in all five modes against the owner's WPSD hotspot (the hotspot)** — M17
  included: `M17, received RF end of transmission from N0CALL to M17-M17, 5.9 s, BER 0.2 %` (2026-12-17, row 26
  of the destination battery), the second-cleanest figure of any mode. **Only M17 RECEIVE is unproven**, and that
  is the hotspot's modem, not the radio — open item 5. As of 2026-12-17 the four swept modes are *clean*, not
  merely heard. The hotspot's own log, six key-ups per mode at `RXOffset=-1050`:

  | mode | declared | BER | ends with a terminator |
  |---|---|---|---|
  | YSF | 6/6 | 0.3–0.5 % | yes, parrot echo at 0.0 % |
  | DMR | 6/6 | **0.1–0.2 %** | yes, plus the network echo |
  | NXDN | 6/6 | 7.0 % first call, then typical | yes |
  | P25 | 5/6 header, 6/6 voice for the full key-up | 1.4–1.8 % | **no** — the one real remainder, ~12 ms |

  **Rows 1, 2 and 3a of `docs/ONAIR_20261217b.md` turned out to be a single fault**: the radio transmits about
  3 ppm low, which at 446.55 MHz is 1.3 kHz — larger than NXDN's whole ±1.05 kHz deviation — and the hotspot's
  `RXOffset` was removing only 700 Hz of it. Three modes were debugged separately for a day against one number.
  M17 was not in that sweep because the sweep was driven by the hotspot's *receive* offset and M17 was already
  passing; what M17 still lacks is the reverse path — the hotspot's modem firmware predates M17 by nine months,
  so **the hotspot** never keys it. See open item 5 and `docs/ONAIR_20261215_m17.md`.
  Frank rides the stock D-STAR transmitter, so **Menu 610 `My Callsign` must be set for every
  mode** — a Full Reset blanks it and the radio then silently refuses to key, while the Frank
  settings block survives the reset and makes it look configured.
* Mode select is B → A → C. Menu 654 `Frank TX` gates transmit.

## The DMR fault, and what was done about it (m46–m51)

On-air DMR decoded a wildly variable share of each call (0/54/69/140/215/242/264/273/326 frames
across identical seeds) and fragmented single transmissions into 2–5 calls. **Cause: runtime
polarity inference.** DMR's two sync words are each other's complement, so polarity is only
committed on a FEC-bearing burst — and there are none between header and terminator. Any window
that opens mid-call therefore decodes *nothing, ever*. Reproduced on the bench: trimmed past the
header train → 0 voice frames at every start point; pinned → 96/93/90/87/81/72/66.

Shipped: **R1** polarity as configuration (`pol_fixed`), **R2** unconditional level update, **R4**
popcount sync gate. **R3** (continuous DSD-style level tracking) was measured and rejected. Prior
art checked: the MD-380 has no software demod at all (the HR_C5000 does it in silicon), and both
MMDVM and DSD *configure* polarity rather than infer it.

**The transmit half was never this, and was closed on 2026-12-17 by the receive offset.** The polarity work is
what makes *our* receiver hear DMR (`dmr_pol -1`, pinned, 399/399 frames off the air); what stopped the *hotspot*
hearing *us* was the 1.3 kHz carrier error above. At `RXOffset=-1050` six consecutive key-ups to Parrot 9990 each
logged `received RF voice header`, `received RF end of voice transmission` and the Parrot echo, 6.1 s,
**BER 0.1–0.2 %**, RSSI −47 dBm — the best of any mode, from the mode that had been the worst at 13.2 %.

Also eliminated by measurement, so do not re-run these: per-mode deviation (`DMRTXLevel` flat),
`TXOffset` as a DMR knob (it is **global**; −4900 is DMR's optimum but would move the hotspot
6.3 kHz low for the FT2D), and a DC mechanism at the discriminator (the DC sweep is perfectly flat).

## Configuration

* Settings block v1 at store `0x00FF0`: `+4` DMR timeslot, **`+5` receive polarity** (1 normal,
  2 inverted, anything else infer), `+6` `dmr_tx_adj` (still **0 and unmeasured**), `+8` own DMR id,
  **`+12` transmit frequency trim** (int16 Hz, + = higher, 0xFFFF = none; Frank key-ups only).
  Written with `tools/frankcfg.py --slot/--rx-invert/--adj/--id/--tx-trim`, and the trim also
  **on the radio with Menu 655** (new 2026-12-15, in source, not yet built or pressed). Version stays **1**: a 2
  makes older modules turn transmit off. Byte `+14` is the last free one.
* **The ARM writes this block itself, through the stock API.** `fv_settings_save` (`arm/patch/fv_state.c`) calls
  `kw_set_write` = `0xC00108DA`, the firmware's own settings-store write, which copies into the RAM copy at
  `0xC0C00FA0` under a lock and posts message `0x00400061` for the stock journal to flush to NOR. Menu items
  650-654 have used it since they shipped and it is verified on the radio (`set_id 3112345` read back after a
  reboot). **Frank has no flash-write routine of its own and does not need one.** What there is no path for, in
  either direction, is **CAT**: `FK S` reads the DSP's `fv_stat` and nothing writes the settings block over USB.
* Hotspot (the hotspot, WPSD): **`RXOffset=-1050`** (owner's decision 2026-12-17, permanent — it was −700 and
  that cost three modes), `TXOffset=-700`, `DMRTXLevel=50`, and `[NXDN] Id=1234` + `WPSD_Manual=1`, without
  which MMDVMHost compares a Null Unit ID against every NXDN call and rejects them all in silence. Leave them.
  −1050 commanded is about −1355 Hz = −3.03 ppm, which is outside the TH-D74's own ±2.5 ppm specification: the
  hotspot is being bent to meet a radio that is genuinely off, and the real repair is a service-mode
  `Balance Tcxo` (service manual §4.4, item 001). That remains the owner's call.
* Owner's real identity stays out of published chapters; tests and chapters use `N0CALL`/`3112345`.
* **The DSP module carries no build path** (2026-12-24): `dsp/hook/build.sh` compiles `--symdebug:none`, links from `/`
  and fails on any build-directory / compiler-directory / `/home/` string left in `fv_hook.out`; loadable sections unchanged. A release no longer
  needs the `/tmp` + `/opt/ti` workaround (`docs/LESSONS.md` 2026-12-24).

## Flashed and verified (2026-12-14 evening)

`TH-D74_V111_FRANK_B.exe` sha256 `c7f1ba67…` is **on the radio**. Verified by measurement, not assumption:
`FK` answers magic `FKH3`, **96 words**, module present 1; `arm_present 1`, `set_state 1`, `ext_ok 1`,
`set_id 3112345`. Full numbers in `docs/ONAIR_20261214_postflash.md`.

* **Receive, all four testable modes, every frame:** YSF 595/595, DMR 399/399, P25 396/396, NXDN 400/400,
  no `in24_lost`, no `vq_lost`, no `mod_starve`. M17 is **not testable** against this hotspot — its
  MMDVMHost has no `[M17]` section.
* **Transmit, all four:** YSF 2.7 s BER 0.4 %; DMR 3.3 s BER 3.9 % with the header received; P25 header +
  voice; NXDN late entry. `FK W000000` every time — the start watchdog never fired, so Menu 610 is set.
* **`dmr_pol = -1`: this radio's discriminator is INVERTED.** That is the value to pin. Read 0 before the
  first DMR call, which also verified the settings path end to end.

## The transmit frequency trim (new, 2026-12-14) — in source, not yet built

`docs/TRIM.md`. Settings bytes `+12..+13` carry a signed Hz trim that `fv_tx_f32` applies as a **DC term in the
modulation**, so it shifts Frank key-ups only — FM and stock D-STAR never enter that function. Derived from our
own `m42`/`m43`/`m44`/`m45`: the radio transmits −1354 Hz (−3.03 ppm, out of spec), the hotspot's global
`RXOffset=-700` already removes 903 Hz of it, and **+450 Hz** is the residual. Set with
`tools/frankcfg.py --tx-trim 450`; read back in `set_adj`'s high half (`fkcat.py stat set_adj`), which is packed
because `.fvstat` is full at 96 words.

* Host suite green, `dsp/hook/build.sh` links (`.fvstat` still 0x180). **No updater built — that is the owner's
  build**, and the sources are now newer than `build/radio/`.
* **Menu 655 `TX Freq Trim` sets it on the radio** (2026-12-15, in source, not yet built). A typed signed field in
  hertz on page 65 after 654; blank = no trim, which is a different state from a typed `0`. It removes the microSD
  round trip that §7's three-point sweep needed, and nothing of it has been pressed on hardware or in the emulator
  yet - run `tests/emu/b_menu.py` before trusting the keypad half (`docs/TRIM.md` §7).
* **Not on the air.** `docs/TRIM.md` §7 is the measurement that confirms the direction, and it has to be run
  before the value is trusted: three YSF key-ups at trim 0 / +450 / −450 should read ≈0.47 % / ≈0.00 % / ≈2.5 %
  BER at the owner's `RXOffset=-700`. If the last two swap, the sign is inverted.

## Staged, waiting on the owner (Desktop tidied 2026-12-16)

**All flashes go to the bench laptop's Desktop** (owner's rule, 2026-12-15) and the superseded ones are deleted,
not archived. What is there now, hash-verified from the laptop side after copying:

| file | sha256 | what it is |
|---|---|---|
| ~~`TH-D74_V111_FRANK_B.exe`~~ | `3a308692…` | the plain release, with no CW. **No longer on the Desktop** — verified absent 2026-12-16 while staging CWLINE3; it had been deleted when CWLINE2 went up. It was already behind the tree (a rebuild from HEAD is `cb365700…`, the CW keyer having moved into the DSP module at `aa5ce30`), so nothing is lost: `tools/mkupdaters.sh` rebuilds it. |
| `TH-D74_V111_FRANK_B_P25DMR.exe` | `00656075…` | **THE ONE TO FLASH, staged 2026-12-18 ~10:10 (m66 + m67), hash verified on the laptop (`00656075`).** NXPRE plus the P25 terminator fix (`43511af`: P25 ends on its last whole LDU) and DMR mid-call receive (`a766259`: colour code learned from a clean EMB). Built with `tools/mkupdaters.sh --cwrx`: FIRMWARE-OK, DSP-OK, canary. Gated: `make test` 416 + txframes 435 + txrel 41 + air_rx green; emulator TX-IDLE 7/7, AUD 49/50 (P25 `mod_starve 12`, pre-existing, identical). Not yet on the air. A P25-only image `…_P25LDU.exe` (`0ca26e5f…`) was staged at ~08:55 and deleted unflashed at ~10:10 when this one replaced it. |
| ~~`TH-D74_V111_FRANK_B_NXPRE.exe`~~ | `dd167cff…` | **Deleted from the Desktop 2026-12-18 ~08:55, never flashed** — superseded by the row above. Was: staged 2026-12-18, hash verified on the laptop (`DD167CFF`).** Everything `…_URFIX.exe` had — `dv__call_ok`, the destination list, the MODE-key fix, the settings store over USB, the microSD contact log, CW receive and the screen line, `fv_tx_abort` — plus the **NXDN preamble** (`dv_tx_nxdn_pre`, 320 ms of `+3 +3 −3 −3` per TS 1-A §4.4.3, ahead of the VCALL frames). Built from `a05f699` with `tools/mkupdaters.sh --cwrx`: FIRMWARE-OK, DSP-OK, tail canary present, 19,713,024 bytes. **Gated:** `make test` **416 green**; `tests/emu/b_gates.py --only TX-IDLE,AUD` = TX-IDLE **7/7** and AUD **49 PASS, 1 FAIL**, where the one failure is P25's **pre-existing** `mod_starve 12` — the identical count, mode and modulation peak recorded against the previous build in `docs/VERIFY_20261216.md`, so the preamble changed nothing about it. All five modes receive, transmit and decode back with **0 frames lost**; NXDN with the preamble reads 344 frames back, no breaks, modulator never starved. **It is OPTIONAL:** at `RXOffset=-1050` the NXDN header already lands 4 in 6 without it, and nothing in this image is needed for anything already proven on the air. |
| ~~`TH-D74_V111_FRANK_B_URFIX.exe`~~ | `db13d45f…` | **Deleted from the Desktop 2026-12-18, never flashed** — superseded by the row above, which contains it. The delete succeeded, which is itself the proof no flash was in progress. |
| ~~`TH-D74_V111_FRANK_B_SETCAT.exe`~~ | `93f53bb7…` | **No longer on the Desktop** — verified absent 2026-12-18; superseded by `…_URFIX.exe`, which contains it. Was: SDLOG plus **the settings store over USB** (`docs/USBMENU.md`): `FK G` reads 32 bytes of the 327,680-byte store, `FK P` compare-and-swaps one byte, and `tools/fvmenu.py` is get / set / dump / diff on top. Nothing removed. Built 2026-12-16 15:3x, 19,713,024 bytes, FIRMWARE-OK DSP-OK, tail canary present, the three untouched segments byte-identical to Kenwood's. Gated: `make test` **416 green**, `tests/emu/b_setcat.py` **27 green** on an emulated radio. Hash verified on the laptop after upload. |
| ~~`TH-D74_V111_FRANK_B_SDLOG.exe`~~ | `d7c64adb…` | **No longer on the Desktop** — verified absent 2026-12-18. Was flashed 2026-12-16 afternoon, and kept on the Desktop as the way back to a build proven on this hardware. Post-flash: `tools/postflash.py --all` 6 of 6 bench stages green, `FK Q` answering with the microSD half (37 characters, so the card code is provably in the image), `FK C` reporting `stuck 3` so the CW watchdog is alive. The air half is blocked on the hotspot, not on this image (`docs/ONAIR_20261216.md` §7–§9). CWLINE3 plus the **contact log written to the microSD card** by the radio's own Menu 180 QSO-log writer (`docs/LOGGING.md`): Frank's own receptions get a record of their own, and the firmware's own TX line is **corrected in place** — Mode reads `DMR`/`P25`/`NXD`/`YSF`/`M17` instead of `DV`, Caller/Called carry the DMR-style identities rather than the D-STAR route, RPT1/RPT2 are blanked. Frank's own lines also fill the **S Meter** column from Kenwood's own meter (`0xC0062D90`); **RF Power stays empty by design** — those records are receptions. Built 2026-12-16, 19,713,024 bytes, FIRMWARE-OK DSP-OK, tail canary present, the three untouched segments byte-identical to Kenwood's. Gated: `make test` green incl. `sdline`/`sdpost`, `b_sdlog` on this image. Hash verified on the laptop after upload. |
| ~~`TH-D74_V111_FRANK_B_CWLINE3.exe`~~ | `8e06e58c…` | CWLINE2 plus the **stuck-mark watchdog** (`docs/CW.md` §3.7) and the `stuck` field on `FK C`, which is the fix for the latch the radio showed on its first morning. **Deleted from the Desktop 2026-12-16, never flashed** — superseded by the row above, which contains it. The delete succeeded, which is itself the proof no flash was in progress. |
| ~~`TH-D74_V111_FRANK_B_CWLINE2.exe`~~ | `519defac…` | flashed 2026-12-16 morning. **Deleted from the Desktop the same afternoon**, once SDLOG had been flashed and put through the bench battery: the reason to keep it — the only build ever proven on this radio — had passed to SDLOG. |
| ~~`TH-D74_V111_FRANK_B_CWLINE.exe`~~ | `b93c659e…` | **everything since the tap build, in one image**: the `fv_stat` cache write-back (which is what makes any receive measurement trustworthy again), the CW detector + ARM decoder read with `FK C`, the **Menu 170 pitch handoff** (which until 2026-12-16 had never executed anywhere — see `docs/CW.md` §7), **the decoded CW line on the screen** and `FK L`, the contact log with band A's frequency in every record, **Menu 656 `QSO Log`**, and the `.far` load guard. Built 07:47 2026-12-16, FIRMWARE-OK DSP-OK, hash verified on the laptop after upload. **DO NOT FLASH — SUPERSEDED, see the row below.** It contains the deduplicated-post bug: its CW line appears, shows the first eleven characters it ever decodes, and then never changes again, which on the radio is indistinguishable from a dead decoder. The bug was found by the emulator gate at 08:1x the same morning, after this image had already been built and uploaded. **Deleted from the Desktop 08:4x, never flashed** - the delete succeeded, which is itself the proof no flash was in progress. |

> **Why the name changed.** The 06:38 build of the same day was called `..._FRANK_B_CWRX.exe` and sat unflashed
> on the Desktop. Uploading this one over that name is precisely what corrupted a flash on 2026-12-15, when an
> `scp` landed on the file the owner was in the middle of running. **Stage every new image under a name of its
> own, verify its hash on the laptop, and only then delete the one it replaces** — a delete that fails because
> the file is locked is itself the warning that a flash is in progress. `..._CWRX.exe` (`9e5aaa73…`) was
> removed after `..._CWLINE.exe` was verified byte for byte, and it was never flashed.
| `TH-D74_V111_STOCK_e.exe` | `e49daee8…` | Kenwood's own V1.11 updater, untouched: the way back to stock, kept there so a rollback never needs a download. **It has now gone missing TWICE** — found absent 2026-12-16 while staging CWLINE2, and absent again on 2026-12-18 while tidying for the wrap-up. Re-uploaded both times from `TH-D74/firmware/updater_v111/TH-D74_V111_e.exe` and hash-verified on the laptop (`E49DAEE8`). Twice is a pattern, not an accident: **check for it every single time the Desktop is touched.** A rollback is only a safety net while it is actually there, and the one occasion it will be wanted is the one occasion nobody will have time to fetch it. |
| `TH-D74 FLASHES - read me.txt` | — | which of the three is which, in the owner's own words rather than a hash. Rewritten 2026-12-16 late afternoon (6,269 bytes) for the store build: the two new commands, the compare-and-swap, the dump-change-diff recipe for finding an unmapped item, the two limits (saved is not in force; one writer at a time), and a checklist whose first write is one the radio makes itself. |

Deleted 2026-12-15: `…_SUPERSEDED_20261214_0325/_1819/_1939.exe`, 59 MB.
**The owner flashes; Claude never starts an updater.**

**After any flash: `tools/postflash.py --all` (add `--cwtap` for the measurement image).** The whole battery of
`docs/ONAIR_20261214_postflash.md` as one command — port settled without ever being opened, a fresh bridge, the
`FK` word count against this source tree, fv_stat with the DSP block counters actually advancing, stock CAT,
the gate arming and disarming without keying, the CW capture, then seeded receive and keyed transmit per mode
against the hotspot, and the hotspot back to baseline. Writes `build/postflash-*/report.json`. 20 host checks in
`tests/test_postflash.py`, including that it **refuses to touch the port while an updater is running** —
which is not hypothetical: its first real run found the owner's updater open and the refusal had to be built
(`docs/LESSONS.md`).

Built from `d598c2f` with `tools/mkupdaters.sh`: FIRMWARE-OK, DSP-OK, tail canary present, host suite 194 OK.
What it carries over the flashed `c7f1ba67…`:

* `FV_RX_INVERT_DEFAULT = -1` — receive polarity starts inverted, the value this radio measured, instead of being
  inferred. A default, not an override: settings byte `+5 = 1` still forces normal. Removes the microSD round trip
  that pinning the polarity used to need.
* **The transmit frequency trim** (`docs/TRIM.md`), settings `+12..+13`. **Inert until set**: an unwritten field
  reads `0xFFFF` = no trim, so flashing changes no behaviour. **In this staged build** setting it still needs the
  microSD round trip — Menu 800, `tools/frankcfg.py SAVED.d74 --tx-trim 450 -o OUT.d74`, Menu 810 — because
  `frankcfg.py` works on `.d74` files and there is no CAT path to the settings block. **Menu 655 removes that round
  trip and is NOT in this build**: it is in source and needs the next `tools/mkupdaters.sh`.
* **The r24 lag fix** (`DV_R24_LAG`): a pre-existing defect where the NXDN hunt gate compared against hard bits
  from one ring ago — i.e. against noise. Found while building POCSAG, unrelated to it, and in every build.
* POCSAG **compiled out** (`FV_POCSAG` defaults 0 under the TI compiler). Room, not doubt — see `docs/BUDGET.md`.

## NXDN — NXDN-1 fixed (2026-12-15); first call declared on the air 2026-12-17

`docs/HEADERS.md` §5, which is now the full field table with a TS 1-A clause against every row. The specification
**is** publicly reachable (NXDN TS 1-A Ver. 1.3, fetched from the web on 2026-12-15), so the layout is
quoted, not inferred, and the numbering that sat here as "recalled, not verified" since 12-13 is table 5.2-1
verbatim.

* **The announce (VCALL) and release (TX_REL) frames now carry LICH USC = 0, SACCH-NS**, which is what 4.3.2.2 and
  figure 4.3-8 require of the single frame at the beginning and end of a transmission. They used to claim USC = 2,
  superframe.
* **Their SACCH now carries a single 18-bit IDLE message with Structure = 0 0 (6.3.3, table 6.3-2)** instead of one
  quarter of the 72-bit VCALL under a counting-down structure field.
* **Every NXDN frame now says RF channel type RDCH, not RTCH.** RDCH is the conventional system's channel (4.2.1,
  4.3.1.3); RTCH is a trunked system's. This was not part of the original finding and the fix needs it: MMDVMHost's
  LICH parity check is a hard-coded switch that rejects RTCH + SACCH-NS even though it satisfies 4.5.3's even
  parity.
* A separate defect fell out: **`dv_rx.h` had the half-steal flags inverted** (option 1 is "the first half's VCHs
  are FACCH1", option 2 the second), so a half-stolen frame from a real radio would have had its FACCH1 read out
  of the voice half. Fixed; nothing we transmit uses those values, and nothing we have received did either.
* **Cost on the DSP: +96 bytes of `.text`, nothing else.** Measured against a fresh link of HEAD's `franken/`
  rather than against the committed map, which is not HEAD and would have made it look like a saving. `FVDDR`
  free goes 1,373 → 1,277 on that baseline, or 1,181 → 1,085 if the next build starts from the committed state.
  `docs/BUDGET.md` has the table and the method.
* **Evidence: the specification, plus a second implementation of the receiver — not a measurement.**
  `third_party/mmdvm-nxdn/mmdvmnxdn.py` is a GPL transcription of MMDVMHost's NXDN receive path and
  `tests/test_nxdn_ts1a.py` decodes `build/nxdn_dump`'s air bits with it; nothing of ours reads them. There is no
  off-air NXDN fixture in this repo and none was obtainable. `docs/HEADERS.md` §5.3 says what that does and does
  not buy, and §5.4 corrects the on-air account: `NXDNRX: found sync in Data` is the *modem's* state name, not a
  verdict on a frame, and the 67 silent frames of 12-14 are **still unexplained**. First thing to check next
  session: `[NXDN] SelfOnly` in the hotspot's `MMDVM.ini`, because a refused source id puts MMDVMHost in
  `REJECTED` with no log line at all — which is exactly what was observed, and Frank was transmitting id NNNN.

**That lead was right, and it was the fault — but not for the reason written above (2026-12-17).** Frank was
not transmitting NNNN; it sends `fvp_cfg.own[FVP_NXDN]`, the dedicated uint16 at extension byte
`FVP_E_NXDN_ID`, which is 1234. The gate was failing on the **hotspot's** side of the comparison.
MMDVMHost keeps a separate ID per mode and `Conf.cpp:536` seeds only DMR and P25 from `[General] Id`;
`m_nxdnId` defaults to `0` and is written only by an `[NXDN] Id` key that ships in no sample ini. `0x0000` is
the NXDN spec's **Null Unit ID**, so `SelfOnly=1` rejected every call ever received, silently, at all three
`isAllowed()` sites. The banner had been saying `NXDN RF Parameters / Id: 0` the whole time.

* **Fixed on the hotspot, not in our firmware.** `[NXDN]` now carries `WPSD_Manual=1` and `Id=1234`; the banner
  reads `Id: 1234`. `WPSD_Manual=1` is needed because the dashboard rewrites the file from a defaults block
  that sets `SelfOnly=1` and does not default `Id`. **Re-read the banner after any dashboard config save.**
* **First NXDN call ever declared:** `NXDN, received RF late entry from N0CALL to TG 10200`, 2.7 s, BER 7.0%,
  RSSI −47 dBm (2026-12-18 01:03:40 UTC).
* **That declaration also clears four suspects at once** — LICH direction bit, RAN, message type and the
  SACCH superframe mask all demonstrably pass. The planned `RemoteGateway=1` experiment is retired unrun.
* **Our framing is now checked against TS 1-B figure 4.1-7** (the normative key-up sequence) row for row, and
  matches. `docs/HEADERS.md` §5.6 has the table and the source references.
* **Still open, and it is not the headers (§5.7):** the call was declared once in six key-ups. `tx_voices`
  proves the radio transmitted in full every time (73–84 voice frames per 6–7 s key-up). The five failures
  all show two or three frames at −47 dBm, a gap of a second or more, then frames at −112 to −126 dBm — a
  70 dB collapse mid-transmission. Same radio-side variance as the DMR fault (m48). Framing, host config and
  `SelfOnly` are each excluded by measurement.
* **Second fault FOUND and fixed the same evening: it was the receive frequency offset.** NXDN is the
  narrowest mode we transmit (outer deviation ±1.05 kHz) and this radio sits ~3 ppm low — **1.3 kHz at
  446.55 MHz, larger than NXDN's whole deviation**. `RXOffset` had been left at −700 rather than the −1050 the
  2026-12-14 BER sweep measured, as a courtesy to the owner's FT2D. Six key-ups at each of three offsets:

  | `RXOffset` | declared | on **header** | `end of transmission` |
  |---:|---:|---:|---:|
  | −700 | **1/6** | 0/6 | 0/6 |
  | −875 | 5/6 | 1/6 | 5/6 |
  | **−1050** | **6/6** | **4/6** | **6/6** |

  **Owner's decision 2026-12-17: −1050 permanently.** `TXOffset` stays −700. `transmission lost` disappeared
  entirely. `docs/HEADERS.md` §5.7.
* **RETRACTED: there is no 70 dB mid-transmission collapse and the transmitter never drops.** That came from
  reading the hotspot's per-frame `raw RSSI` values. An I/Q capture of an 8.8 s key-up shows **one unbroken
  7.34 s carrier varying 6.3 dB**, deviation ±1155 Hz against 1050 configured, and `mod_starve 0`. A per-frame
  RSSI from MMDVM_HS means "the modem handed up a frame"; its value is meaningful only when that frame decoded.
* **P25 retested at −1050 (2026-12-17): half fixed, and not the half predicted.** 6 key-ups. Before, at −700,
  P25 decoded for **1.1 s** at BER 4.2 % and "RSSI collapsed from −47 to −122 dBm"; now `received RF header`
  reads 5/6, BER is **1.4–1.8 %**, and the voice transmission decodes for the **full 5.9–6.7 s** of the key-up.
  The RSSI-collapse half was the same modem-lock-loss mechanism as NXDN and is gone. **`transmission lost`
  still fires 6/6 and `end of transmission` 0/6**, so what is left is purely the terminator: ch.42 measured
  P25's last sample at **+512 ms** against the ARM's **500 ms** carrier hold — the one mode still over, because
  P25 pads to a whole LDU pair. About 12 ms, in our code, unrelated to frequency. That is the next cheap fix.
* **The real repair is in the radio, not the hotspot.** −1050 commanded is ≈−1355 Hz = −3.03 ppm, outside the
  TH-D74's own ±2.5 ppm spec, and a shared offset taxes every other radio on the channel. Service-mode
  reference adjustment (ch.37 / service manual §4.4, item 001, Balance Tcxo) would return `RXOffset` to −700
  for everybody. Not attempted; the owner's call.
* **Preamble added — in source, measured, NOT yet built into a flash or on the air.** TS 1-B figure 4.1-7
  step 3 normatively requires a preamble we did not send, and the header still reads only 4/6.
  `dv_tx_nxdn_pre` emits TS 1-A §4.4.3's repeating `+3 +3 -3 -3`, unscrambled and with no FSW; `FV_PRE_NXDN`
  puts four of them (320 ms) ahead of the four VCALL frames, which are unchanged. NXDN setup now reads
  8 frames / 640 ms.
  * **Real-time cost measured against its own counterfactual**, because this is the exact change that blew the
    budget on 2026-12-13: `b_txstuck.py --mode nxdn` on both images gives `work_calls` **1674 → 1671** and
    `mod_starve` 0 → 0, with 352 frames decoded from a call played after the release. A 3-call difference in
    1,671, in the direction of *less* work — noise, not a cost.
  * **Space cost: 480 bytes of FVDDR** (plain free 4,189 → 3,709; CW build 2,897 free).
  * `txframes_test` checks the symbol pattern, the absent FSW and that it is unscrambled, and the checks were
    **seen to fail** — 43 failures with the scrambler wrongly applied. `docs/HEADERS.md` §5.8.
* **Tooling fault found and fixed:** `tools/destrun.py` resolved the hotspot log by computed date. MMDVMHost
  names it by UTC, the Pi runs CST, so after 18:00 local it read a dead file and reported silence — including
  for the successful key-up. Now resolves by mtime, as `nightrun.py` has since 2026-12-14.

## Every menu item over USB (new, 2026-12-16) — built, gated, not flashed

The owner's requirement: *"You need to be able to access and toggle every menu number item via USB."* Until today
there was no CAT path to the radio's settings in either direction (`docs/MENU.md` §3). There is now.

Every setting the radio keeps is a field in one **327,680-byte settings store**, RAM copy at `0xC0C00000`,
journalled to flash through Kenwood's own `kw_set_write` — which is how Frank's own block at `0x0FA0` has always
been written. So the path is two commands, not a protocol:

* **`FK G<ooooo>`** → 32 bytes of the store.
* **`FK P<ooooo><cc><nn>`** → write one byte, **but only if it is `cc` now**. A blind poke at a wrong offset
  rewrites a setting nobody was looking at; a compare-and-swap turns every host-side offset bug into a refusal.

`tools/fvmenu.py` is `get` / `set` / `dump` / `diff` on top of them, and `diff` is the part that matters most:
dump, change one item on the radio, dump again, and the offsets that moved are that item. That is
`tests/emu/b_cwpitch_store.py`'s differential — the one that found Menu 170 at `0x01024` — moved onto the bench
with no emulator in the loop.

| | |
|---|---|
| ARM patch | +340 bytes (`0x9E38` → `0x9F8C`), `arm/patch/fv_cat.c` |
| Host tests | 18 new, `tests/test_fvmenu.py`; `make test` **416 green** |
| Emulator | `tests/emu/b_setcat.py`, **27 checks green** — the read against QEMU's own memory, both bounds, and the compare-and-swap proved from both sides |
| On the radio | **YES, verified 2026-12-18.** `FK G00FF0` returns the Frank settings block off the flashed radio — `46 56 01` (`FV`, version 1), timeslot 2, own id (4 bytes, little-endian) = the operator's DMR id, trim `FF FF` = unset and therefore inert — and `FK G01024` returns `02` for Menu 170, which is 400 + 100 × 2 = **600 Hz**, the documented formula answering off real hardware. The write half was exercised on the radio the same week (`71e69d7`, a lost acknowledgement is not a failed write) |
| The map | three entries so far (`docs/USBMENU.md` §5). Menu 170 is `0x01024`, index, Hz = 400 + 100 × index |
| Group names | **Measured 2026-12-24** (emulator, Menu 201 editor): store `0x14800 + 16·g`, g = 0-29, 16 bytes, NUL-padded, stock `GRP-g`; slot 30 = `Weather`. `.d74` offset = store + 0x100 = `0x14900` (confirmed by Menu 800 diff). **Menu 810 does not load them** (gate G, ci_gn_run1). `docs/CHANNELS_IMPORT.md` §3a |
| CAT `ME` (channels) | **Measured 2026-12-24** (emulator, V1.11, `build/meprobe/sweep.py`): `ME nnn` -> `N` (empty) or 22 fields; write = same 22 (21 ok, lockout optional), echoes the line. Field -> record (0x4000+(n/6)*0x100+(n%6)*40): 0 freq +0, 1 offset +4, 2 step +8 hi, 3 +8 lo, 4 mode +9 hi (7=DR -> `N`), 5 +9 b2, 6 +9 b1-0, 7-12 +10 b7..b2 (tone, ctcss, dcs, cross, reverse, ?), 13 shift +10 b1-0, 14 tone idx +11, 15 ctcss idx +12, 16 dcs idx +13, 17 cross type +14 b5-4, 18 UR +15, 19 DSQ type +14 b1-0, 20 DSQ code +39, 21 lockout = flag byte 1. **Not in ME:** RPT1 +23, RPT2 +31, name (0x10000), group; no name command found (MN/MNA/MG/GN `?`). Tool `tools/fvme.py`. `docs/CHANNELS_IMPORT.md` §5a |
| Clone mode (`0M PROGRAM`) | **Partly measured 2026-12-24** (V1.11 disassembly only): enter = exactly `0M PROGRAM`+CR (handler 0xC002B5DD, else silent), sets CAT mode byte 0xC235E2F1=4, stops both bands, sys msg 0x01000302=4. Framer 0xC00C273A: single bytes 06/15/`E`/`F`; frames `R`+4 (5 B), `W`+4+N (N=byte4, 0=256), `Z`+5 (6 B); block <= 256. Emulator run 1: `0M PROGRAM` gets no reply, screen unchanged, text CAT then silent (ID unanswered), 8 `R` probes + `E` got 0 bytes; replies/address order/exit still NOT measured. Bare `ME nnn` READS, does not erase (store diff 0 bytes). Clone file = 0x100 hdr (`MCP-D74`,`V1.03`,`TH-D74`,`K4`@0x80) + 0x7A300. `docs/CHANNELS_IMPORT.md` §5b |

**What it does not yet solve, and the honest caveat:** the store is what is *saved*, not necessarily what is in
*force*. A field the firmware reads once at boot will show the new value on the menu screen while the radio goes
on behaving the old way until a restart. Which fields those are is per item. The better answer for the items it
fits is to call the item's own descriptor setter (`+0x10`, what the editor itself calls, so the side effects are
Kenwood's) — designed, not built. `docs/USBMENU.md` §6.

## Open, in priority order

**Added 2026-12-16, ahead of everything below: the radio goes deaf after one key-up, and it needs a power
cycle.** The first CAT key-up of a session transmits correctly — the hotspot logged `YSF, received RF header
from N0CALL to DG-ID 0` — and every seed after it decodes **0 frames in every mode**, where the receive
battery minutes earlier had read YSF 390/400, P25 396/400, M17 380/400, NXDN 376, DMR 303 off the air.
`fv_stat.tx_state` reads **3 = FV_TX_VOICE** and does not clear on `FK R`, `FK Z`, or a complete fresh
arm/key/release cycle, 40 minutes later included. It is a live field (published by `fv__tx_idle()` on every
hook call), unlike `ch_recent`.

Why it presents as a receive fault: `dsp/hook/fv_hook.c:535` feeds the five receivers **only while the
transmitter is idle** —

```c
if (set_rx && E.tx_state == FV_TX_IDLE) fv_rx_f32(&E, buf, 32768.f, 0, 24);
```

so one stuck transmit state makes the radio deaf in all five modes at once, with nothing in the receive
counters to say why. Where it is stuck: `fv__tx_next` leaves `FV_TX_VOICE` only on `drained && ready == 0`,
and `drained` requires `e->tx_stop`, set only by `fv_tx_stop(&E)` under `TX.req_stop && TX.started`
(`dsp/hook/fv_hook.c:828`). A release that never reaches the DSP as a stop request leaves it there for ever.
`gate_frank` stayed at 2 across the later key-ups, so those never reached the Frank gate either.

**This blocks the on-air transmit half of every mode and should be fixed before the finish build.**

**The bench DOES reproduce it, in P25.** `tests/emu/b_txstuck.py --mode p25` (2026-12-16):

```
keyed  + 1.6 s  tx_state 1 (PREROLL)
keyed  + 3.1 s  tx_state 3 (VOICE)
FK R -> FK R
after  + 0.2 s  tx_state 3 (VOICE)
FAIL the transmitter came back to idle after the release (tx_state 3 = VOICE)
    a call played after the release decoded 0 frames
FAIL the radio can still hear after transmitting (0 frames)
```

Forty seconds of watching and a 45 s call afterwards: the state never leaves VOICE and the radio never hears
again. This is the radio's fault, on the bench, in one mode, repeatable - which is what was missing.

**The engine is not what is wrong.** `tests/txrel_test.c` (new) runs the release in the radio's own
configuration - `work_inline = 0`, `mic_ext = 1`, `tx_ahead = 200 ms`, speech written in 20 ms frames through
`fv_mic_write8k`, `fv_work` and `fv_tx_f32` per 24-sample converter block - and drops the PTT in the middle of
the speech. All five modes come back:

| | DMR | P25 | NXDN | YSF | M17 |
|---|---|---|---|---|---|
| idle after the release | 0.292 s | 0.412 s | 0.354 s | 0.352 s | 0.152 s |

and all five still come back when the converter is taken away 0.5 s after the release, as `fv_t2_01` does
(`fvt_rx_back` clears `TX.override`, after which `fv_tx_f32` is never called again and nothing drains the
modulation ring) - because every mode reaches IDLE before that 0.5 s is up. So neither the state machine nor
the override hand-back explains it on its own; what the host cannot model is whether the release reaches the
DSP at all. `b_txstuck.py` now prints `tx_cmds`, `tx_last`, `held22`, `rel22` and `held_blk` after the
release, which separates "the DSP never heard the release" from "it heard it and is holding it".

**The earlier YSF bench run passed**, and that was misleading rather than useful. `tests/emu/b_txstuck.py` was written for
exactly this sequence — Frank settings in place, band A stepped into YSF, speech on the microphone, armed and
keyed over CAT with `FK K` as the dead-man, then released with `FK R`, which is what `postflash.py` does to
the radio — and the emulator passes every row:

```
keyed  + 1.6 s  tx_state 2 (HEADER)
keyed  + 3.2 s  tx_state 3 (VOICE)
FK R -> FK R
after  + 0.2 s  tx_state 0 (IDLE)
a call played after the release decoded 280 frames
```

YSF released cleanly there — but for a reason that is itself a defect: `tx_state` returned to IDLE at +5.6 s
**while still keyed**, so YSF's transmission had already ended on its own before the release ever arrived.
There was nothing left to get stuck. Running the same test in P25, which does not self-terminate, is what
exposed the fault, and the lesson is that a pass obtained because the thing under test never happened is
worth less than no test at all.

**Found, and the whole chain is measured.** The P25 re-run with the message counters (2026-12-16) reads:

```
after the release: tx_cmds 4  tx_last 0x101  held22 1  rel22 1  held_blk 1001
                   gate_frank 1  gate_revert 0  tx_mode 2  tx_voices 4  conv_ours 2290
```

Read in order, that is the fault end to end:

1. `held22 1` — the PTT release (0x22) reached the DSP and Frank held it back, as designed.
2. `held_blk 1001` — the work runner was skipped for 1001 blocks, which is `FV_HOLD_MAX` (1000) and one
   more. The hold ran to its **timeout**, so the transmission had not finished when it expired. P25's tail
   is the longest of any mode: `tx_nv` is 9, so the running queue trim holds `2 * nv + 2` = 20 frames =
   400 ms of speech all through the transmission, and the end pads to a whole LDU pair on top.
3. `rel22 1`, `tx_last 0x101` — the release was let go and the ARM answered with 0x01 [01], back to receive.
   `fv_t2_01` calls `fvt_rx_back` → `fvt_give_back`, which clears `TX.override`.
4. `conv_ours 2290`, then nothing. With the override gone, `if (TX.override)` is false and `fv_tx_f32` is
   never called again, so **nothing drains the modulation ring**.
5. In task mode the only thing that steps the state machine is `fv__mod_fill`, and it steps it only while
   `FV_RN(&e->mod24) < tx_ahead`. A ring left full is a transmitter stopped dead, in whatever state it
   stood in — here `FV_TX_VOICE`.
6. `fv_hook.c:535` feeds the receivers only when `tx_state == FV_TX_IDLE`. Deaf in all five modes, until
   the radio is power-cycled.

**Fixed:** `fv_tx_abort()` (src/fv_engine.h), called from `fv__tx_idle` when the override has gone while a
transmission is still up — it flushes the modulation ring, the microphone and the frame queue and returns the
state machine to IDLE, because nothing still queued can reach the air once the converter belongs to the stock
firmware again. `tests/txrel_test.c` section 3 reproduces the fault in milliseconds (P25, 8 s key-down, 6720
samples in an undrained ring) and section 4 shows every mode coming back with the abort in place. Section 3's
check is deliberately inverted — it asserts the fault is still there without the abort — so the fix cannot
quietly stop being load-bearing.

**What the abort does not fix** is the reason P25 got there: its tail is over the 0.5 s hold, so the abort
now ends P25 at 0.500 s and P25 never reaches `FV_TX_TERM`. P25 transmissions end without a terminator. That
is item 3 of `docs/VERIFY_20261216.md`, and as of 2026-12-17 **it has had its on-air measurement**: at
`RXOffset=-1050` P25 decodes the whole key-up at 1.4–1.8 % BER and still reads `transmission lost` 6 of 6,
`end of transmission` 0 of 6. So this is now the **only on-air fault left that is ours**, and it is 12 ms wide.

**2026-12-18 evening: on the air 8/10 with P25DMR; the hold raised to 0.65 s for the rest.** The two misses ended
at the 0.5 s hold (`held_blk` 942/1001/978 per key-up; the final LDU part-cut). `FV_HOLD_MAX` 1000 → 1300 (0.65 s,
inside the ARM's ~0.7 s; overrunning it fails safe through `fv_tx_abort`). Emulator with Kenwood's ARM: P25 released at
`held_blk 1086` (would have been cut at 1000), ARM answered 0x101, radio heard 351 frames after. AUD 48/50 once (P25
`mod_starve 12` as always, YSF +8 once) then YSF alone twice at 0 — a flake. Image `…_HOLD65.exe` `6c376385…`.

**FIXED IN SOURCE 2026-12-18 (m66) — built, gated on the host, NOT yet on the air.** It was never 12 ms. The
+512 ms was ONE release point; swept over 40 release points in the radio's own configuration (`work_inline 0`,
`tx_ahead` 200 ms — `tests/txrel_test.c` section 5, new), P25's TDU was out between **+532 and +882 ms**, and it
measured the wrong thing too: `txframes_test` and `txrel_test` sections 1–4 timed the TDU going INTO the ring,
up to 380 ms before it goes out. Two changes, measured one at a time:
1. `fv__tx_group` = `tx_nv` for every mode. The LDU **pair** was "so the link control is whole", but
   `dv_tx_p25_ldu` puts the whole LC in every LDU1 and MMDVM_HS (P25RX.cpp, read 2026-12-18) recognises a TDU
   after either LDU. Worst +882 → +702 ms. Not enough on its own.
2. **Candidate 1 below, for P25 only:** at the stop, a partial last LDU is dropped instead of padded
   (`fv__tx_next` VOICE). Worst **+542 ms**, against NXDN's **+664** and YSF's **+642**, both of which log
   `end of transmission` every time on the air — so the bound in section 5 is calibrated on the air, not derived.
   Cost: up to 8 vocoder frames (160 ms) of the last word; MANUAL §13 item 2 and QUICKREF tell the operator to
   pause before releasing. DMR, NXDN, YSF and M17 are byte-identical in behaviour.
Rejected on the way: trimming the queue to single frames instead of whole air frames (no change at all). DSP
cost 544 bytes (FVDDR unused 0x8E9 → 0x6C9 in the `--cwrx` module). **Why the timing theory had looked
shaky:** at HEAD 18/40 release points already finished inside NXDN's proven window, so 0/6 on the air was a 3 %
chance — but `held_blk 1001` (VERIFY_20261216) shows the hold running out in P25, and the hotspot log
(`MMDVM-2026-12-17.log` 17:34:42, 17:38:49) shows the carrier gone in the frame after the last good LDU2 with
9.3 % errors (part signal) against 11.4 % for the two pure-noise frames after it: the cut landed in the padding
LDU1, before the TDU was reached. **On-air test after the flash:** 6 P25 key-ups to the parrot at
`RXOffset=-1050`; pass = `received RF end of voice transmission` on all 6.

**Where the 12 ms comes from, traced 2026-12-18 — and why a third quick fix was not attempted.** The padding is
produced at the *encode* stage, not the framer: `drained` (`src/fv_engine.h:652`) requires
`e->tx_enc % fv__tx_group(e) == 0`, and `fv__tx_group` is `2 * tx_nv` = **18 frames** for P25 against `tx_nv`
for every other mode. At the stop there were 7 frames queued, so the encoder went on making silence until it had
18, and two whole LDUs went out after the release — about 220 ms of that is padding and only 140 ms is real
speech. That is why both earlier attempts changed the measurement by exactly nothing: letting the last group be
a single LDU and halving the queue trim both act *downstream* of the gate that is making the padding.

Two candidate fixes, neither attempted, each needing its own measurement:

1. **Drop the partial group instead of padding it** — on `tx_stop`, let `drained` go true at `tx_enc % tx_nv == 0`
   and discard what cannot fill a whole LDU pair. Costs up to 140 ms of the operator's last speech, which is the
   same trade the start-up cover already makes deliberately (`src/fv_engine.h:666`), and removes ~360 ms of tail.
   Needs: `tests/txframes_test.c` section 6 re-measured in all five modes, and a check that MMDVMHost accepts a
   terminator after an odd number of LDUs rather than logging a lost superframe.
2. **Give the hook more hold** — `FV_HOLD_MAX` 1000 → 1200 blocks (0.5 s → 0.6 s), which covers P25's measured
   +512 ms. One constant, in `dsp/hook/fv_hook.c:784`. The risk is the margin: the ARM switches to receive by
   itself after **about** 0.7 s (`docs/LESSONS.md`), and "about" is a measured approximation, so this leaves
   ~100 ms against a figure that is not exact. Cheaper to try, harder to trust.

**Deliberately not done on 2026-12-18**, with the owner asking for the project to be wrapped: either change
rewrites the transmit tail of all five modes, two previous attempts at this exact fault were measured and
reverted, and the staged image was already built and gated. A third attempt belongs at the start of a session,
not at the end of one.

**VERIFIED ON THE RADIO, 2026-12-18 — this item is closed.** After six DMR key-ups, six P25 and six NXDN in one
evening, with no power cycle between them, the flashed radio reads `tx_state 0` (IDLE) and `blocks_a` still
advances: `0x02214FCE` → `0x022169AC` across three seconds, so the receivers are being fed. `gate_revert 0`,
`gate_frank 25`, `tx_voices 102`, and every one of those eighteen key-ups was heard by the hotspot. The abort
holds on hardware and the radio does not go deaf any more. What it still does not fix is P25 ending without a
terminator, which is why that remains its own item.

**Added 2026-12-15, ahead of this list rather than renumbered into it:** re-run the NXDN key-up with the hotspot
armed for NXDN once the next build is flashed, after reading `[NXDN] SelfOnly` and setting a real NXDN id
(item 4). And capture the hotspot *transmitting* NXDN with the RTL-SDR — that is the one measurement that would
hold our NXDN frames against somebody else's radio, and it is now possible (`docs/ONAIR_20261214.md` §9.1).

1. **Flash the staged image and re-run the m46 DMR seeds.** This is about DMR **receive** and is untouched by
   2026-12-17: the transmit half is closed (BER 0.1 %), the receive half is what these seeds measure. The polarity
   is pinned in the build, so no microSD step. (This item named `293bcd1b…` until 2026-12-15, `3a308692…` until
   2026-12-16 and `d7c64adb…` until 2026-12-17; the staged one now is `TH-D74_V111_FRANK_B_URFIX.exe`,
   `db13d45f…`, which contains everything they did.) Comparing those seeds against m46's
   0/54/69/140/215/242/264/273/326 is the measurement the whole of m50 was for.
2. **Mid-call entry is degraded, not dead — re-measured 2026-12-16 and the earlier entry overstated it.**
   Sweeping the join point across the real off-air fixture (`tests/data/air_dmr_mmdvm.pcm`, 8.1 s from the
   hotspot's own modem) separates the two cases cleanly:

   | join at | polarity pinned (`FV_RX_INVERT=-1`, what the radio runs) | polarity inferred |
   |---|---|---|
   | 0–1 s | 336 voice frames | 336 voice frames |
   | 2 s | 90 | **0** |
   | 3 s | 81 | **0** |
   | 4 s | 72 | **0** |
   | 5–7 s | 66 / 57 / 48 | **0** |

   So *with inference* mid-call entry fails completely from 2 s onward, and the mechanism is exactly the one
   `franken/dv_rx.h:453` states: on a voice burst, `if ((m->pol == 0 || m->dmr_try) && !m->locked) return -1`
   — polarity unknown, wait for a **data** burst, and data bursts only occur at the head of a transmission.
   R1 (`pol_fixed`, `FV_RX_INVERT_DEFAULT = -1`) is therefore doing its job, and the radio has it pinned
   (`dmr_pol` reads −1).

   **FIXED IN SOURCE 2026-12-18 (m67), not yet on the air.** The cause was not timing or levels: under
   `DV_DEBUG` every B-F burst after a 4 s join decodes its EMB clean (`e=0 cc=1`) and is then rejected by
   `cc != m->dmr_cc` with `dmr_cc` 0 - the colour code was only ever learned from a DATA burst, and a call joined
   mid-way has none. So only burst A (1 in 6) survived. `dmr_cc_ok` (dv_rx.h) is cleared when lock is taken on a
   voice burst A and set from the first EMB that needs no correction. Join 2/4/6 s: 300/192/102 voice frames,
   0 lost (were 90/72/57); from the start unchanged at 120 bursts, 336 frames. `tests/air_rx.sh` midcall now wants
   90 % of the voice left after one superframe (it asked for 60, which the bug passed). Original analysis below.

   What remained was loss, not deafness: joining at 4 s the call opens but reads `frames 24 lost 56`, against
   `frames 120 lost 0` for the same call from the start. Seventy per cent of the bursts are missed. **That is
   the bench target, and it is a quality problem rather than an acquisition one.** The on-air repro is still
   wanted and is now blocked only by the stuck-transmit fault below.

   One trap this sweep walked into first: the air files made by `build/fv_host tx` carry the **opposite**
   polarity convention to off-air audio (`tests/emu/analyze.py` negates the modulation before decoding for the
   same reason), so on *generated* files `+1` looks better than `−1` and every conclusion about polarity is
   inverted. Polarity questions must be asked of the off-air fixtures only.
3. **`dmr_tx_adj` (settings `+6`) is 0 and unmeasured** — **and its on-air reason has gone away.** This item
   existed because DMR transmitted at 3.9 % BER against YSF's 0.4 %; at `RXOffset=-1050` DMR transmits at
   **0.1–0.2 %**, better than YSF, so the gap this was going to explain does not exist. The *hypothesis* was right
   in kind — a fixed residual frequency error — but the error was removed at the hotspot instead of at the radio.
   **Demoted to housekeeping**, and the honest fix for the underlying 3 ppm is the TCXO, not a per-mode trim.
   The old reasoning is kept below because the trim itself is still unmeasured and §7 is still the way to measure
   it. **Try the transmit frequency trim first** (`docs/TRIM.md`): §9.2 of
   `docs/ONAIR_20261214.md` makes DMR the least frequency-tolerant mode by a wide margin, so a fixed
   residual error explains that gap without a second cause, and the trim is the cheaper test.
   **No longer blocked on the card:** Menu 655 sets the trim from the keypad, live within a second, so §7's
   three-point sweep is three visits to a menu. It needs the next build and one emulator run of
   `tests/emu/b_menu.py` first.
4. **NXDN went out as ID NNNN = `N0OTHR`, another licensee — and the cause recorded here was wrong.**
   Re-checked 2026-12-15: the firmware never falls back to the DMR id. `fvp_parse` reads NXDN's own id as a
   uint16 from extension byte `FVP_E_NXDN_ID`, `fvp_own_id` returns 0 when it is unset (`pick_test`: *"NXDN
   never falls back (spec change 14)"*), and `fvp_cfg_missing` then refuses the key-up outright with
   *"FRANK: set NXDN ID (670)"*. Both writers - `tools/frankcfg.py --nxdn-id` and the `NXDN ID` item in
   `arm/patch/fv_menu.c` - take the value explicitly and neither derives it from the DMR id. So NNNN was
   **entered**, not computed, and the fix is configuration: **put an NXDN id the owner actually holds into
   menu 670.** What *was* wrong was the host path - `fv_engine.h` masked any id to 16 bits, and
   `txframes_test` asserted `src == 32153` (= 3112345 & 0xFFFF) as correct, so the suite stayed green while
   transmitting a fabricated identity. Fixed in `bff0bd7`: an out-of-range identity becomes 0, which is not a
   valid NXDN unit id and so claims nobody, and section 7 of `txframes_test` guards it.
5. **M17 TRANSMITS on the air — only RECEIVE is blocked, and the blocker is the MODEM.** *(Heading corrected
   2026-12-18: this item used to begin "M17 has never been on the air", which was true when it was written and
   has been wrong since 2026-12-17, when row 26 of the destination battery read `M17, received RF end of
   transmission from N0CALL to M17-M17, 5.9 s, BER 0.2%` — our M17 key-up, demodulated by the hotspot, at the
   second-best bit error rate of any mode. `docs/ONAIR_20261216.md` §9 had already logged the modem's own
   `network end of transmission, 6.0 s` for M17 at +39.8 dB. The stale wording was repeated in a summary to the
   owner on 2026-12-18 and he caught it.)* **What remains blocked is the hotspot transmitting M17 so the radio
   can hear it**, which is the receive half and is what everything below is about. The seeder is built and proven:
   `build/fv_dvnet m17 WAV SRC DST OUT.frames` (callsigns, Codec 2 3200) + `tools/dv_send.py m17`, and
   MMDVMHost accepts every datagram - `M17, received network voice transmission from N0CALL to ALL`, then
   `end of transmission ... 4.0 seconds` to the second. But the modem never transmits a frame: every frame is
   answered `M17, overflow in the M17 RF queue` and the queue never drains (42 s after the last call a single
   frame still overflowed). The modem is `the hotspot-v1.5.2 20201108`, **MMDVM protocol version 1** - nine
   months older than M17's 2021-08-26 merge into MMDVM_HS. **Next action is the owner's: update the modem
   firmware.** Nothing host-side is outstanding. The datagram layout, the probe-by-probe log evidence, and the
   two things still inferred rather than measured (the payload's offset, and what the trailing CRC covers) are
   in `docs/ONAIR_20261215_m17.md`; `tools/m17sniff.py` settles both the first time real M17 RF reaches the
   hotspot. The hotspot is still armed M17-only with `Debug=1`, backup `mmdvmhost.bak.20261215_034730`.
6. Why on-air DMR peaked at `TXOffset −4900` when the knob is global — an IF-filter explanation is the
   open hypothesis. Not actionable, not a setting.
7. Optional housekeeping: ~2 GB of `.iq` captures from 12-12/12-13 still in `/home/pi-star`. **Left alone
   2026-12-15** — 26 GB free, so no pressure, and they are measurement data.
8. **Dual receive is settled and the answer is no for Frank** — `docs/DUALRX.md`. A second `struct dv_rx` is
   41,584 bytes against a 1,272-byte contiguous hole, and before that, the stock firmware permits DV on exactly
   one band at a time, so `fv_stat.blocks_b` is structurally zero whenever Frank receives. **Tier 0 was probed
   on 2026-12-15** (`tests/emu/b_dualrx.py`, `docs/DUALRX.md` §6) and the probe's own estimate was the thing it
   corrected: the rule is enforced by *omitting* DV from the other band's [MODE] cycle - watched in both
   directions, and the DSP reports a DV entry per band as `type 4`/`type 5 cmd 0xa7` payload 3000 - so **the
   condition the question is about cannot be produced from the stock user interface at all.** What the one-band
   rule protects is still unknown, and finding out needs a **patched build** that ignores `kw_mode_ok` for one
   press, not an emulator session.

## POCSAG (new, 2026-12-14) - host only

A sixth receiver, `franken/dv_pocsag.h` + slot 5 of `dv_rx.h`: POCSAG pager receive, 2-FSK NRZ **1200 bit/s only**,
BCH(31,21) with 2-bit correction, numeric and alphanumeric messages, per-RIC assembly. **It is OFF by default**
(`dv_rx_init` leaves `enabled = 31`); `build/fv_host pocsag FILE` is the only thing that turns it on. No filter was
added - it samples the existing 2400 Bd ring at 20 samples a symbol - and the estimate is ~0.9 k cycles per 0.5 ms
block per band, **not measured on the C674x**. Nothing is wired into the radio: no menu, no telemetry, no display,
no `fv_stat` word.

Verified against a **real off-air transmission** (public-domain Wikimedia Commons recording, `tests/air_rx.sh`):
all 17 codewords of its batch decode with zero corrections, RIC 273040, `+++TIME=0008300324+++TIME=0008300324`.
**No POCSAG signal has ever been through the TH-D74**, on the bench or on the air. Full account, including what is
and is not verified, in `docs/POCSAG.md`.

**POCSAG is not in the shipped image.** `FV_POCSAG` defaults to 0 under `__TI_COMPILER_VERSION__` and 1 on the
host, so the DSP module builds without it; the reason is room, not doubt. FVDDR (0x7A2E0 = 500,448 B) is at
99.74 % with POCSAG guarded out - `used 0x79DE3, unused 0x4FD` = 1,277 bytes - and with it compiled in the link
fails outright (`.const` needs 0x3E73 into a 0x23D4 hole). Forcing `-DFV_POCSAG=1` reproduces that on demand.
`docs/POCSAG.md` §10 has the table of what the guard removes and the before/after figures; `docs/LESSONS.md`
has the headroom lesson. When FVDDR has room, flipping that default is the entire change.

Two things fell out of it and are worth knowing: R4's `reg24` hard-bit register was reading an `r24` slot the
filter writes twenty samples later, so the **NXDN hunt gate was comparing against noise** (fixed; DMR unaffected,
`air_rx.sh` identical), and **ITU-R M.584-2 table 2 misprints the idle codeword** by one bit. `docs/LESSONS.md`.

## Contacts reach the microSD card (2026-12-16)

**DONE.** Every contact Frank records is written to the radio's own QSO log,
`KENWOOD/TH-D74/QSO_LOG/MMDDYYYY_HHMMSS.tsv`, the file Menu 180 keeps - in the radio's own 24-column
fixed-width layout, with the real mode in the Mode column. `arm/patch/fv_sd.c` posts the firmware's own
`0x01200601` message to task 18, using Kenwood's **no-wait** allocator and sender (`0xC001C648`,
`0xC001C4F2`) because Frank's tick runs in task 15 and a blocked task 15 stalls SD housekeeping. The line
itself is `src/fv_qso.h`, its layout read out of `0xC00453EA` and then confirmed byte for byte against
`tests/data/qso_stock_line.tsv`, 416 bytes the emulated radio wrote. Proof: `tests/sdline_test.c`,
`tests/sdpost_test.c`, and `tests/emu/b_sdlog.py` (four sessions, 34 rows), which boots, hears a call or keys
up in Frank DMR, stops, and reads the file back out of the card image. Menu 180 Off or no card = nothing written, counted, and `FK Q` says which.

A CW record needs **band B in CW**: the detector is a tone detector on the speaker, and the first run put 183
noise records ("E E E E...") on the card around one real call.

**And the radio's own TX line is corrected, same day.** Frank still writes no TX record of its own - the stock
logger already writes one per key-up, because Frank rides the D-STAR transmitter, and a second would
double-log. What that line said was wrong in four columns and all four are fixed in place, between the
firmware's line builder and its writer: Mode (`DV` -> the mode that went out), Caller and Called (the D-STAR
route -> Frank's identities, left alone for YSF and M17 whose identity IS the call sign), and RPT1/RPT2
(cleared - RPT2 held the Frank mark). The hook is the one `BL` in the whole image that reaches `0xC00455D0`,
so it can touch nothing but a QSO line; `arm/patch/fv_gate.c` `fv_txid_set` records the truth for it at the
key-up, and one key-up corrects exactly one line. A received record also carries the **S meter**, read through
Kenwood's own `0xC0062D90` (what CAT `SM` uses). **RF Power stays empty on our own lines on purpose:** it
describes a transmission and those records are receptions. `FK Q` gained `stock` and `fixed`.

NOT YET ON THE AIR. All of this is gated in the emulator, whose S-meter reads full scale whatever it hears, so
the S-meter NUMBER is the one thing only the radio can confirm. The mechanism is Kenwood's own function and
Kenwood's own formula, and the formula is what proves the 0..5 range - a level of 6 would print punctuation
into Kenwood's own log.

See `docs/LOGGING.md` §0. The rest of this section is the earlier reverse engineering, which found the harder
route and is kept because it is still the right answer for anything other than a QSO line.

## The card, and the CW transmit hooks (2026-12-15 evening)

**Task 18's message protocol is decoded** (`docs/LOGGING.md` §1b). The saver walks 85 sixteen-byte region
descriptors at `0xC0139A2C` and posts to task `0x12` a uniform message — sender `0x10`, a `0x0120xx01`
command, a payload length at `+0xA` — allocated by `0xC001C612` and sent by `0xC001C4E4`. Three commands are a
complete settings export and between them a general "write memory to the card": `0x01200901` begins and takes
a u16 selecting a *kind* of file, `0x01200A01` appends a block, `0x01200B01` ends. **A logger therefore needs
no FAT and no block driver.** The open question is narrow — whether a file can be *named*; `0xC003BBF4`
(`0x01200701`, four arguments, two pointers) is the candidate. Nothing about safety is established yet: what
task 18 does with no card, a full card or a write-protected one, and whether these calls block, are all
unknown, and the protocol being decoded is not permission to use it.

**CW transmit is blocked on DSP space, measured 2026-12-16** (`docs/CW.md` §5.5a). The keyer, the ring and the
drain loop add **~1,200 bytes** to the module; the CW-receive build has **209** free. Compiling out the tone
resonator saves nothing and stopping the compiler unrolling saves 32 bytes, so the economies are not there.
The shared ARM -> DSP line itself is fine - 40 bytes, placed first time in its own fixed region at
`0xC209FD00`. **"Both encode and decode" does not fit in one module today**, and the choice - a separate
CW-transmit build the way `--cwtap` and `--cwrx` are separate, or recovering a kilobyte - is the owner's.
Nothing in the design below changed; it is the space that is missing, not the plan.

**CW transmit needs no new hook** (`docs/CW.md` §5.5). `fv_hook_conv`'s existing entry-7 override — the one
Frank's digital modulation uses — already owns entry 7 for a key-up and already scales and clamps, and
`cw_key_block(k, out, n)` has the same shape as `fv_tx_f32(e, ch, out, n)`. So transmit is one branch in a
stub that is already installed. PTT is the existing gate. What remains is the element channel: one ARM-owned
128-byte line (magic, write index, `cw_key`'s sixteen `uint16` entries) with the read index published in
`fvc_pub` — one writer per line, deliberately.

**Franken-Suite connects to a real radio.** The USB identifiers are measured (`VID_2166 PID_600B`), Bluetooth
discovery is implemented and verified against the bench laptop (COM10 = the paired TH-D74, the IC-705 beside
it correctly not flagged), and the connection dialog and port-owning worker thread are built. Opening a
Bluetooth port still needs the radio's own Bluetooth switched on; the dialog says so rather than reporting a
port fault.

**Band A's live receive frequency is `0xC235C1A0`, u32 LE hertz** — measured 2026-12-15 and now recorded in
every contact. Band A was tuned 144.000 → 144.020 and eleven addresses followed; band B was then tuned
440.000 → 440.050 and all eleven kept band A's value, which is what makes them band A's rather than "the
selected band". `0xC235C1A0` is the one of the eleven with independent corroboration: it is one of the four
RAM copies of a channel record that TH-D74 chapter 28 named, and that record's `+0` is separately a measured
frequency. Band B's copy is at `+0x28`; the parallel set also shows the familiar `0x1B8` per-band stride
(`0xC2354D2C` → `0xC2354EE4`). A range check keeps a moved address out of the log rather than putting a wrong
band in it. **Caveat: measured on the VFO; a memory channel is very likely the same and nobody has checked.**

**Still unmeasured:** the stock Menu 170 CW pitch offset. The CW pitch belongs to Menu 170 and **must not**
become a second Frank setting: one physical quantity, one place to set it.

## Caller ID (new, 2026-12-14) - layers 1 and 2 done, host only; layer 3 designed and NOT built

`docs/CALLERID.md` (the format, the arithmetic, the flag decision) and `docs/CALLERID_DISPLAY.md` (the safety
case). Nothing is in the radio image and nothing is on the DSP.

* **Layer 1, the database and lookup: done and tested.** `src/fv_cid.h` is the on-card format `FRANKEN.CID` and
  its lookup, header-only and freestanding (host, `arm-none-eabi-gcc -mthumb`, `cl6x`); `tools/fvcid.py` converts
  a published CSV and reads one back. A sorted array of 32-byte records, 16 to a 512-byte block so none straddles
  one, behind an index of each block's first id: **one block read a lookup** with the index resident, against 14
  for a plain on-card binary search and ~7,800 for a scan. 250,000 records = 8,063,488 B on the card and
  62,500 B of resident index at stride 1, or 3,907 at stride 16 for 5 reads. `tests/cid_test.c` is 2,607 checks -
  every record, both neighbours of every record, both sides of every block boundary, every stride, every broken
  header, a truncated file, an I/O failure - and `tests/test_fvcid.py` holds the C reader and the Python one
  against each other on the same bytes.
* **Layer 2, the country: done and tested.** The country is arithmetic on the id (DMR-MARC's `XXXYZZZ`, `XXX` =
  the ITU MCC), so it needs **no card and no lookup** and works for every id ever heard. `tools/fvflag.py` holds
  the 237-code allocation table, fetched from the web from DMR-MARC, W9CR, N6JET and the ITU MCC list -
  **the USA is 310-317, Germany 262/263/264, the UK 234/235**. **33 flag glyphs ship at 16 x 11, covering 63.1 %
  of the world's registered DMR IDs; ~190 countries get a two-letter code** because their flags collapse (IT/MX,
  CA/PE, RO/MD/AD/TD and the rest are refused as whole families).
* **Byte cost on the ARM, measured:** lookup 1,408 + country/glyph data 3,307 + block buffer 512 + index 3,907
  (stride 16) = **9,134 bytes, 0.83 %** of the 1,099,396 free. Nothing like tight.
* **Blocked:** the stock firmware's **filesystem layer has never been reverse-engineered** - the MMC/SD
  controller is modelled and the Menu 810 dispatch is located, but the trail stops at a message to task 18 and no
  address is known for open or read. `src/fv_cid.h` therefore takes an injected block reader. `docs/BUDGET.md`'s
  "yes, trivially" has been corrected.
* **`docs/PLAN.md` Q16 is closed and its premise was wrong.** `0xC00788D2` is **not** a tag dispatcher; it is a
  four-instruction wrapper around the palette resolver, called once per row by every erase on the radio, and
  hooking it would not change draw ordering. What owns x 76-101 in DV is **element 42 or 43**, rect
  `(76, 20, 26, 12)` in the digital-line tables `0xC0131DA8` / `0xC0132488`. So a caller-ID strip needs **no new
  insertion site** - the existing H1 hook extended to that element's image id - but it does need somebody to
  identify what elements 42 and 43 indicate, because drawing there covers an unknown stock marker. **That bench
  session is the prerequisite for layer 3.**
* The highest-value, lowest-risk piece is not a new strip at all: **put the resolved call sign in the MY field of
  the D-STAR header Frank already fabricates**, and the stock firmware draws `N0CALL` where it draws `3112345`
  today, with no new drawing whatever. It needs an ARM->DSP identity block (a new one; **not** a wider `fv_rt`).

## CW (2026-12-16: flashed. The decoder and the screen line run on the radio, and the radio found the latch)

> **The line was invisible on the radio until 2026-12-16 evening, and the cause was its colour.** `FV_CWL_INK`
> was `0xFFFF`. **Menu 906 Background Color** is Black or White; the owner's radio was on White, so the glyphs
> were drawn, recorded in `fv_cwl_drawn`, reported by `FK L` — and could not be seen. No gate caught it because
> every gate ran on the default black screen. Fixed by reading the background out of the rectangle the
> firmware's erase has just repainted and picking white on dark / black on light (`fv_cwl_pick_ink`);
> `fv_badge_draw`'s hardcoded `0x0000` for the hollow of an outlined badge had the same assumption and reads
> the corner now too. Gated by `b_cwstay.py` **C8**, which changes Menu 906 for real and measures the strip in
> the **screendump** rather than the framebuffer: 576 white ink pixels on Black, 576 black ones on White.
> `docs/LESSONS.md` has the full account. Also in the same change: the tick now samples two pixels H1 actually
> inked and reads them back, so a rectangle lost to another owner is noticed instead of assumed — `fv_cwl_drawn`
> alone is one variable confirming itself (`cwl_relost` counts it; it stayed 0 across a 28 s live run).

**Menus 172/173/174 do not exist.** V1.11's string table holds `Break-In`, `Delay Time`, `CW on FM` and the
rest, but menu page 17 `<CW>` shows exactly two items - **170 Pitch Frequency** and **171 Reverse** - and
`tests/emu/b_cw.py` photographed every one of them. The strings are in the image; the menu is not.

**The tap was flashed and it answered, 2026-12-15.** The stock DSP **does** put CW audio on the stream Frank's
hook already sees: 800 Hz with a keying envelope, off the real radio's speaker tap. Everything below rests on
that one measurement and it held.

What is built: the Morse layer (`src/fv_morse.h`), the DSP tone detector (`franken/cw_tone.h`), the ARM
decision stage (`src/fv_cwrx.h`), the DSP keyer (`franken/cw_key.h`), the ARM transmit feeder
(`src/fv_cwtx.h`), the coefficient table (`tools/cwcoef.py`), the reader and Menu 170 handoff
(`arm/patch/fv_cw.c`), **the decoded line on the screen** (`arm/patch/fv_cwline.c`, `docs/CWDISPLAY.md`) and
its 5 x 7 font (`tools/fvfont.py`). Roughly 1,700 host checks across `tests/cw_test.c`, `cwtone_test.c`,
`cwtx_test.c`, `cwpub_test.c`, `cwarm_test.c` and `cwline_test.c`.

**It is on the radio, 2026-12-16.** The owner flashed `..._CWLINE2.exe`, and the bench battery
(`tools/postflash.py --stages hello stat stock gate`) came back four green rows: the image is this tree's
(96 words where the source says 96), the DSP module is running, the settings block and the stock CAT protocol
survived, and the PTT gate arms and disarms. `FK C` answers and `FK L` reports band B's strip drawn with text
in it — the decoder and the screen line are no longer things that have only run in an emulator.

**And the radio immediately found a fault no test had.** With the squelch open the slicer **latched**: `key
DOWN` on every poll for 21 s, `windows` advancing, `lost` 0, and the line frozen at `I T`. The floor is only
tracked while the tone is absent, so a mark that never ends holds the slice below its own level for ever. Fixed
by a 2 s stuck-mark watchdog in `src/fv_cwrx.h` that re-primes rather than merely releases, counted in a new
`stuck` field on `FK C`, and proved by `tests/cwpub_test.c` (20 s of unbroken carrier, then a message that must
still decode). `docs/CW.md` §3.7. **That fix is in `..._CWLINE3.exe` and has not been flashed.**

**What could not be checked: every RF row**, and it is now narrowed to one box. The hotspot's MMDVMHost accepts
and *drains* a DMR or NXDN seed cleanly — 8 s, 0 % packet loss, no queue overflow — and the radio hears nothing
at all: S 0 on 446.550 through a deliberate 12 s transmission, while the same receiver reads **S 5 on two FM
broadcast stations** minutes later. The radio is not deaf; the hotspot is not radiating. The transmit test is
blocked behind the same fault, because the route is left on Auto and so the radio must hear a mode before it can
answer in it. Physical things to check on the hat, in order: antenna actually attached, hat seated, TX LED lit
during a seed. Full record and the numbers: `docs/ONAIR_20261216.md`.

**The screen line, in one paragraph.** It draws into the built-in TNC's indicator strip, 70 x 12 at x 166 on
the band's own line, eleven characters, and it yields the whole rectangle whenever the TNC state byte
`0xC235DB44` is 4..7. The shipped default of that byte is `0x5F`, **above** the range, so the obvious `>= 4`
test is a silent feature-killer; `tests/cwline_test.c` walks all 256 values. The measurement is
`TH-D74/docs/journey/raw/m54_tnc_strip_cw_line.txt`, the safety case `docs/CWDISPLAY.md`, and the
emulator row `tests/emu/b_cwline.py` - 18 checks, which draw the line, compare every lit pixel against the font
the build was generated from, hand the strip to a real `APRS 12` indicator and take it back. That row is also
what caught the one bug the 410 host checks could not see: a text change with the strip already up posts the
state it is already in, which the display task deduplicates away, so the line froze at the first eleven
characters it ever drew. The fix drives 3 -> 1 instead, and both suites now test for it. (A frozen line has
**two** causes and they look identical: that one, and the slicer latch above. `FK C`'s counters are what tell
them apart - a latch keeps `windows` advancing.) The capture path is proven
end to end in the emulator in FM (`tests/emu/b_cwtap.py`: armed, filled, 800 Hz back, the keying edge in it),
so if the radio captures nothing, the capture is not what failed. Everything above rests on that
answer and the emulator cannot give it (its only input is a band's FM detector output). Procedure and
outcomes: `docs/CW.md` §6.1.

Per-element PTT keying is ruled out by our own measurement (`src/fv_engine.h:468`: carrier full at
100 ms, a 20 WPM dit is 60 ms), so transmit holds PTT and keys the modulation - as MCW on FM, or as the
Menu 655 DC term with a different number in it. Both are written and both decode back through our own
receiver in `tests/cwtx_test.c`.
