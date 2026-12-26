# FrankenVerter for the Kenwood TH-D74

**Frank Mode** for the Kenwood TH-D74 handheld. Inside the radio's DV mode, a patched radio receives **DMR, P25,
NXDN, YSF and M17**, finds the mode by itself and plays the voice; on PTT it transmits back in the mode of the call
it heard last. D-STAR stays with the radio's own firmware. Around that core: caller ID (country flag and call
sign), a destination picker with favourites, a QSO log on the microSD card, a CW decoder line, and host tools to
build, verify and configure it.

It works by patching the radio's own firmware: a module in the unused tail of the C674x DSP's memory, and a small
ARM patch for the menus and the display. **This repository does not contain Kenwood's firmware**, and it never
produces an image you can download: you build one, from a stock updater you already have, for your own radio.

**Source:** https://github.com/Billytech-org/frankenverter-th-d74

## Install

Most users never build anything. **The install wizard** at **https://billytech.org/ham/kenwood/th-d74/frank/**
(Chrome or Edge on a computer) walks a first install in eight steps: your call sign and ids, a Menu 800 backup of
your radio, four waivers, a full reset, the restore, the patch, a hotspot sheet, and a read-only check of the radio
over USB. The patching runs **in your browser**: you pick Kenwood's V1.11 updater that you already have, the page
patches it on your machine, and nothing is uploaded. Step by step, with every screen: `docs/INSTALL_GUIDE.md`.
How the page works: `docs/WIZARD.md`, `docs/WEBPATCH.md`. To run the same page from this repository:
`python web/serve.py`, then open `http://127.0.0.1:8787/` (the payload is built by `make web-payload`).

**Your install is your responsibility.** You install at your own risk; you alone answer for your radio, the
firmware you put on it, its recovery and everything you transmit. The author owes no support. The wizard asks you
to accept this (waiver 4) and the licence before it patches anything.

> **Status: experimental, single-developer firmware modification.** All five modes have been transmitted and
> received on the air against an MMDVM hotspot, on one radio. It has not been tested on any other unit. Read
> *Safety and legal* before you build anything. Nothing here is affiliated with, endorsed or supported by
> Kenwood (JVCKENWOOD Corporation); "Kenwood" and "TH-D74" are their trademarks.

**What this tree does.** Voice for all five modes: **P25** (IMBE), **M17** (Codec 2) and **DMR, YSF and NXDN**
(AMBE+2), each with its full signalling layer. **The AMBE+2 coder implements a patent that is in force until
2028-05-20 - read *Patents* before you build it.** `FV_NO_AMBE2=1` builds without it.

Real call signs and IDs have been removed from the engineering notes in `docs/`: the operator appears as
`N0CALL` / DMR `3112345` / NXDN `1234`, other stations heard on the air as `N0OP*` / `N0OTHR`, and ids that would
identify somebody as `NNNN` / `XXXXX`. Some notes refer to on-air logs and working files that are not published.


## What the public download does and does not do

"The public download" is the wizard's payload, or a build from this tree without your own RadioID files.
`docs/PUBLIC_VS_PERSONAL.md` holds the master copy of this table.

| Feature | Public download | Why, and how to get it |
|---|---|---|
| Receive and transmit DMR, P25, NXDN, YSF, M17 | **Yes**, all five | |
| AMBE+2 voice (DMR, YSF, NXDN) | **Yes**, included | We wrote the coder from the patent's published text. US 8,359,197 runs until 2028-05-20 and no patent licence comes with the coder, so using it is your decision. |
| P25 and M17 voice | **Yes** | |
| Call signs on the call screen, DMR and P25 | **No**: you see the id number | RadioID's terms forbid re-publishing their data, so the download carries none of it. Download your own `user.csv` from RadioID and build from source. |
| Call signs, NXDN | **No**: you see the id number | The same RadioID terms. Build from source with your own `nxdn.csv`. |
| Call signs, YSF and M17 | **Yes** | The caller's radio sends its call sign in the signal. |
| Country flag, DMR and P25 | **Yes** | The id's first three digits are the country code. No data needed. |
| Country flag, YSF and M17 (Wires-X rooms too) | **Yes** | Frank reads the call-sign prefix against the ITU's public table of call-sign series. |
| Country flag, NXDN | **Only with your own RadioID NXDN list** | An NXDN id carries no country. Your list supplies it. If the list gives a call sign without a country, Frank uses the call sign's prefix. |
| Favourites and talkgroups | **Yes** | |
| Wires-X | **Yes** | |
| Sky Command (work an HF station) | **Only if you tick it** | Experimental: seen working in the emulator, not on a real radio yet. Menus 657-659; see `docs/SKYCOMMAND_MANUAL.md`. |
| Boot picture | **Kenwood's stock picture** | The page patches the firmware and leaves the picture alone. For your own picture, build from source with `tools/mkupdaters.sh --splash`. |
| TH-D74 emulator | **Not in this download** | The emulator is a separate project with its own download, not yet published. You bring your own Kenwood updater for it too. |
| Writing settings to the radio over USB (wizard step 6) | **Chrome or Edge only** | The page talks to the radio through WebSerial, and Firefox and Safari lack it. In those browsers the page makes a settings file you load with Menu 810. |
| Kenwood code, uploads, a server | **Never** | You supply Kenwood's updater and the page patches it in your browser tab. It uploads nothing, and no server sits behind it. |
| Licence | **Personal use** | You may build, install and run it on radios you own, and send changes back. You may not share builds, or use it commercially without written permission. You operate under your own licence, call sign and ids. `LICENSE` has the full text. |

## How it fits the radio

The TH-D74 has no vocoder chip. Its C674x DSP does GMSK and AMBE itself, using the McASP sample streams. The
author's TH-D74 emulator work (a separate project, not published here) mapped those streams:

| Stream | McASP | Rate | FrankenVerter use |
|---|---|---|---|
| FM detector, band A / B (discriminator) | AXR0 slot 0 / 1 | 48 kHz | receive input |
| Microphone during TX | AXR0 slot 0 | 48 kHz | transmit input |
| Speaker | AXR1 slot 0 | 48 kHz | decoded voice out |
| TX modulation (two-point modulator) | AXR1 slot 1 | 48 kHz | 4FSK out |

The DSP serves these streams in 24-sample (0.5 ms) EDMA blocks, from the Swi at 0x11814E20. With DV RX running, the
DSP is about 14 % busy at 288 MHz, so roughly 80 % is free.

```
 discriminator 48k ─► ½ ─► dv_rx: DMR │ P25 │ NXDN │ YSF │ M17 │ D-STAR detect ─► voice frames ─► vocoder ─► 8k ─► ×6 ─► speaker 48k
                                    └── mode, CC / NAC / RAN / CAN, IDs of the last call ──┐
 mic 48k ─► ⅙ ─► 8k ─► vocoder ─► dv_tx frames in FV_AUTO = the mode heard ◄──────────────┘ ─► 4FSK 24k ─► ×2 ─► modulation 48k
```

## Two halves: sample code and `fv_work`

On the radio, the engine is split the way Kenwood's own DV code is split. The McASP Swi runs once per 0.5 ms; the
vocoder runs in a mailbox task.

* **Sample code: `fv_rx()` / `fv_tx()`, in the Swi.** Only rate changes and FIFOs. `fv_rx` decimates 48 → 24 kHz
  into `in24` and plays the speaker FIFO. `fv_tx` decimates the microphone to 8 kHz and plays the modulation FIFO.
* **`fv_work()`, in a task.** Everything else: the five receivers over `in24`, voice decoding into the speaker
  FIFO, microphone encoding, framing, and 4FSK modulation about 250 ms ahead.

The FIFOs give the task 250–340 ms of slack, so only its average load has to fit. With `work_inline = 1` (the
default, used on the host) `fv_rx` / `fv_tx` call `fv_work` themselves. `FV_TASK=1 fv_host selftest` runs the task
arrangement instead, calling `fv_work` once per 20 ms.

`fv_rx_f32` / `fv_tx_f32` take the Kenwood DSP's float32 blocks:
* RX input: s16 / 32768, so use `in_scale = 32768`.
* TX output: scaled to each mode's nominal deviation through `cfg.tx_fs_per_khz` (default 0.0436, from the stock
  D-STAR level), with `cfg.tx_invert` for polarity. Both must be confirmed on the bench.

## C674x cost

`dsp/build.sh` builds the engine with TI CGT 8.5 (clean-room vocoders, `-O3`). It runs the result on the TH-D74
emulator's C674x simulator (`c6xrun`), with 3 s of each mode, and prints the load as a share of 288 MHz. The
simulator has no cache stalls, so these are lower bounds.

Measured 2026-12-14 on `dca020d` (R1 + R2 + R4). Re-measure with `dsp/build.sh 3` after any
engine change and update this table — it had gone several phases stale before.

| | sample code (0.5 ms Swi) | total |
|---|---|---|
| listening | 3.5 % (worst block 5.7 %) | 21.9 % |
| receiving DMR / P25 / NXDN / YSF | 4.8–5.0 % (worst block 5.7 %) | 26.0 / 21.6 / 24.2 / 29.6 % |
| receiving M17 | 5.0 % | 33.7 % |
| transmitting DMR / P25 / NXDN / YSF / M17 | 6.0 % (worst block 6.0 %) | 18.2 / 17.6 / 18.2 / 18.2 / 20.6 % |

Listening fell 26.5 % → 21.9 % with R4's sync gate: on noise the deferred task's whole cost is
decodes queued by false sync hits, and that fell 21 %. The transmit totals are higher than the
13–14 % once recorded here because the transmit path has grown since; the per-sample worst case is
6.0 % of its 0.5 ms budget.

Size: code 212 KB, constants 16 KB, data 236 KB (engine state 137 KB), excluding the benchmark data. On the
radio it goes into the unused tail of the DSP's DDR window, 0xC2025A90–0xC20A0000 (489 KiB; emulator chapter
24).

What got it there (see `franken/PROVENANCE.md`):
* No library float divides in hot loops (`dv_div`, `vm_div`, `md_div`).
* FFT twiddle tables.
* `rx.exclusive`: one receiver per call.
* `work_dec_max = 2`: decodes spread over `fv_work` calls.

`dsp/prof.py` folds the `c6xrun -p` profile. `dsp/divsites.py` lists the run-time library calls by source line.

## Layout

| Path | What |
|---|---|
| `src/fv_engine.h` | The engine: one struct, header-only, no libc and no malloc (about 70 KB of state). `fv_rx()` / `fv_tx()` work on 48 kHz blocks of any length. |
| `src/fv_dsp.h`, `src/fv_taps.h` | Rate changes 48↔24 kHz and 48↔8 kHz (`tools/mktaps.py`) |
| `src/fv_voc.h` | Vocoder interface (`struct dv_vocoder`) and frame formats |
| `src/fv_voc_neo.c` | AMBE+2 and IMBE through **mbelib-neo**, Codec 2 3200 through our own coder. GPL-2.0-or-later. |
| `src/fv_voc_own.c` | The **clean-room coders**: IMBE (`franken/vox_imbe*.h`), AMBE+2 (`franken/vox_ambe2*.h`, see *Patents*; `FV_NO_AMBE2=1` leaves it out) and Codec 2 3200 through our own coder |
| `src/fv_dstar.h` | D-STAR transmitter that presents a Frank Mode call to the radio's own firmware as a D-STAR call (header, slow-data message, end pattern; 48 kHz discriminator samples) |
| `src/fv_perm.h` | On-air ↔ mbelib frame bit maps, derived by `tools/mkperm.c` (one-to-one for all 72 / 144 bits) |
| `franken/` | FRANKEN protocol stack and coders, from the author's earlier IC-705 project (see `franken/PROVENANCE.md`) |
| `third_party/` | mbelib-neo (submodule) and two MMDVM receive-path transcriptions, all GPL; see `third_party/README.md` |
| `host/fv_host.c` | Host CLI: `rx`, `tx`, `selftest` |
| `tests/selftest.sh` | All-mode loopback test, both vocoder back ends |
| `tests/dstar_check.sh`, `tests/dstar_bits.c` | `fv_dstar.h` against the emulator's independent D-STAR generator (`emu/dstar_gen.py`, run as a separate program): bits and waveform |
| `dsp/fv_bench.c`, `dsp/divsites.py` | C674x benchmark (c6xrun) and the list of run-time library calls by source line |
| `dsp/hook/` | Frank Mode as a module for the Kenwood DSP image (V1.11): patch stubs, entry code, `fv_hook.c`, linker command file, `build.sh` (see `docs/PLAN.md`, phase E) |
| `docs/LESSONS.md` | Lessons learned, newest first |
| `docs/PLAN.md` | Phases from here to the radio |

## Build and test (host)

Needs a C compiler, `make`, `cmake`, Python 3 with `numpy`, and `arm-none-eabi-gcc` (for `make test`'s
cross-check of the code shared with the ARM patch).

```sh
git submodule update --init      # third_party/mbelib-neo
make                             # builds mbelib-neo (cmake) and build/fv_host, fv_dvnet, fv_ysfnet
make test                        # every C test, the loopback selftest, the off-air checks, the Python suite
```

What to expect from `make test` in this tree:

* Checks that need data this project does not distribute **skip with a message** instead of failing: the
  off-air YSF/DMR recordings (`tests/air_rx.sh`, see `tests/data/PROVENANCE.md`), your own RadioID download
  (`cs-real`, `tests/test_fvcs.py`), the stock firmware flash image (`tests/test_arm*.py`), and the TI compiler
  (the `cl6x` half of `cross-check`).
* `tests/selftest.sh` runs every mode through both vocoder back ends and passes on both. Built with
  `FV_NO_AMBE2=1` the `own` back end has no DMR / YSF / NXDN voice: framing, signalling and the auto-reply still pass, but
  B's speaker output for those three modes is silence (`speaker RMS 0`). P25 and M17 carry voice on both.
* The emulator gates in `tests/emu/` need the author's TH-D74 QEMU emulator, which is not published; they are not
  part of `make test`.

## Building a radio image: what you must supply

`tools/mkupdaters.sh` builds a patched copy of Kenwood's own V1.11 updater and verifies every segment of it. None of
its inputs are distributed here:

| Input | Where it goes |
|---|---|
| Kenwood's V1.11 firmware updater (`TH-D74_V111_e.exe`), from Kenwood | `FV_UPDATER`, or `$TH_D74/firmware/updater_v111/` |
| The stock V1.11 firmware as a flash image (`flash.k.bin`, and the copy the DSP segment is taken from) | `FV_STOCK_FLASH`, `FV_CALL_FLASH`, or `$TH_D74/emu/build/` |
| An updater segment extractor (`extract_updater.py`) | `FV_EXTRACT`, or `$TH_D74/tools/` |
| TI C6000 Code Generation Tools 8.5 (free download from TI) | `CGT`, default `/opt/ti/ti-cgt-c6000_8.5.0.LTS` |
| Your own RadioID.net `user.csv` (optional, see below) | `build/cid/raw/user.csv` or `FV_CS_CSV` |

`TH_D74` defaults to `../TH-D74`. The script refuses to run when an input is missing and says which one. The
result lands in `build/radio/` and **contains Kenwood's firmware: never share it.**

### Caller ID call signs: bring your own RadioID data

Caller ID can show a DMR / P25 caller's call sign from a table built into the image. That table comes from
RadioID.net's user database, **whose terms do not allow it to be re-published - so this project ships no RadioID
data at all**: no export, no generated table, nothing derived from one.

1. Download `user.csv` from RadioID.net yourself, under their terms.
2. Save it as `build/cid/raw/user.csv` (gitignored), or set `FV_CS_CSV=/path/to/user.csv`.
3. Run `tools/mkupdaters.sh`. It generates the table locally, prints its source and sha256, and builds.

Without the file, `tools/mkupdaters.sh` **stops** and says where to put it. To build without call signs, run
`tools/mkupdaters.sh --no-callsigns`: the table is then empty, and caller ID shows the country and the caller's
id number instead of a call sign. An image built with your table is for **your own radio only** - do not share it.
The host tests never need the real file; they use the synthetic `tests/data/cs_fixture.csv` (`N0...` call signs).

### Bench tools

The on-air tools (`tools/postflash.py`, `nightrun.py`, `iqcap.py`, `bersweep.py`, `rxsweep.py`, `txscale.py`,
`destrun.py`, `frankdest.py`, `waitradio.py`) talk to the radio over CAT and to an MMDVM hotspot over ssh. Every host,
key and port comes from the environment - `FV_HOTSPOT`, `FV_HOTSPOT_KEY`, `FV_CAT_PORT`, `FV_BENCH_HOST`,
`FV_BENCH_COM`, `FV_SSH_CONFIG` - documented in `tools/fvbench.py`.

## Safety and legal

* **This modifies your transceiver's firmware.** A bad update can leave the radio unusable, and modifying it may
  affect its warranty and service. Keep Kenwood's stock updater to hand as the way back, and use it.
* **It transmits.** You are responsible for operating under your own licence, with your own call sign and your own
  registered DMR / P25 / NXDN IDs, on frequencies and in modes your licence permits. NXDN unit IDs are 16 bits and
  come from a separate range: a DMR ID truncated to fit is somebody else's ID (`tools/idcheck.py` checks the IDs
  on a radio against the registries on your hotspot).
* **No warranty, no support.** See `LICENSE`. The install is your own responsibility (see *Install*).
* **Not affiliated with JVCKENWOOD.** Kenwood and TH-D74 are trademarks of JVCKENWOOD Corporation, which has not
  endorsed, reviewed or supported this project.

## Patents

AMBE+2, the voice coder used by DMR, YSF (DN) and NXDN, is covered by **US 8,359,197**, adjusted expiry
**2028-05-20** (assignee Digital Voice Systems, Inc.). Writing a coder from scratch avoids copyright; it does not
avoid a patent. This tree **includes** a clean-room AMBE+2 coder (`franken/vox_ambe2.h`, `vox_ambe2_enc.h`,
`vox_ambe2_tab.h`), written from that patent's published text, and **no patent licence comes with it** - none is
granted and the project holds none to grant. Whether you may build or use it before 2028-05-20 is your decision and
your responsibility, in your jurisdiction. If you would rather not, build with `FV_NO_AMBE2=1` (or delete the three
headers): P25 and M17 keep their voice and DMR / YSF / NXDN keep their signalling layer, without voice. This is the
same position other open projects take (mbelib-neo, OpenD74, DSD-neo). The IMBE coder's
header also cites US 5,715,365: issued 1998-02-03 on a 1994 filing, it expired by 2015 under either term. Details: `docs/PUBLIC.md`.

## Licensing

* **This project's own code** carries `SPDX-License-Identifier: LicenseRef-BICAT-Proprietary`: the
  **FrankenVerter Personal-Use Licence 1.0** in `LICENSE`. In short: you may read, build, install and run it on
  transceivers you own, modify it for that, and send changes back; you may not redistribute builds or modified
  versions, or use it commercially without the copyright holder's written permission; you must operate under your
  own licence, call sign and registered ids. No patent licence is granted. `LICENSE` is the operative text.
* **The web page** (`web/`) also runs Pyodide (MPL-2.0) and CPython's standard library (PSF): `web/THIRD_PARTY.txt`.
* **GPL-2.0-or-later:** `third_party/mmdvm-rx`, `third_party/mmdvm-nxdn`, `src/fv_voc_neo.c`, `src/fv_perm.h`,
  `tools/mkperm.c`, `tests/test_nxdn_ts1a.py`, and the host tools in `host/` when linked with `fv_voc_neo.c`. Text:
  `LICENSES/GPL-2.0-or-later.txt`. None of it is linked into a radio image, which uses `src/fv_voc_own.c` only.
* **`third_party/mbelib-neo`** is a submodule under its upstream's own terms; see `third_party/README.md`.
* Clean-room record and prior art: `docs/CLEANROOM.md`, `docs/PRIOR_ART_OPEND74.md`.

## Selftest detail

`fv_host selftest SPEECH8K.wav [OUTDIR] [NOISE]` runs three stations for each mode:

1. Station A transmits the speech.
2. Station B receives it. Its voice frames are compared bit for bit with what A encoded.
3. B answers in `FV_AUTO` and station C receives the answer. The test checks that the answer used A's mode, colour
   code / NAC / RAN / CAN and talkgroup.

With OUTDIR set, it writes each mode's modulation (`*_air.pcm`) and B's speaker output (`*_spk.pcm`) as 48 kHz s16.

Results on 2026-12-08 (`speech_joe_radio.wav`, 11.9 s):

| Mode | A→B voice frames, identical / sent | B's reply (auto) | C heard |
|---|---|---|---|
| DMR | 597 / 597 | DMR, CC 1, TG 91 | DMR, CC 1, src B, TG 91 |
| P25 | 612 / 612 | P25, NAC 293, TG 91 | P25, NAC 293, src B, TG 91 |
| NXDN | 592 / 596 (no header: the first frame is used for sync) | NXDN, RAN 1, TG 91 | NXDN, RAN 1 |
| YSF | 595 / 595 | YSF V/D 2, N0BBB → ALL | YSF, N0BBB → ALL |
| M17 | 596 / 596 | M17, N0BBB → ALL (broadcast) | M17, N0BBB → ALL |

Both back ends (`-v neo`, `-v own`) pass (with `FV_NO_AMBE2=1`, `-v own` is silent for DMR, NXDN
and YSF). With noise of RMS 400 on the discriminator, every mode still passes. At
