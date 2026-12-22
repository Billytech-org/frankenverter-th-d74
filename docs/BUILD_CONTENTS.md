# What is in the build, and what is not

**Asked by the owner, 2026-12-16:** *"What is in this build? And what is not in this build? I want to move
everything to a finish build. If utilities need to come out, that's acceptable."*

The build this describes is **`TH-D74_V111_FRANK_B_SETCAT.exe`** (`93f53bb7…`), which is `tools/mkupdaters.sh
--cwrx` at commit `c12cf16`. Where a figure appears it was read from this build's own map or `armbuild`'s output,
not from memory.

## 1. The constraint that decides everything

| | Region | Total | Used | Free |
|---|---|---|---|---|
| **DSP** (C674x), this build | `FVDDR` | 500,448 | 500,271 | **177 bytes** |

That free figure was **209 bytes** until 2026-12-16; `fv_tx_abort` took 32 of them, and getting it down to 32
took five attempts against the TI linker. The first three were refused outright — `.const` 0x3e5e against
0x3ed8 available, then `.switch` 0xd4 against 0x78, then 0x98, then `.fardata` 0x2c against 0x18. Each refusal
named a different section because the allocator places them in order and the overflow lands on whichever is
last, which is worth knowing: the section in the error message is not the section that grew. What finally fit
was five unconditional stores with no branch, no counter and no separate test at the call site — the whole
account is in `fv_tx_abort`'s own comment in `src/fv_engine.h`.
| **ARM** patch | `0xC016E000`–`0xC027FF00` | 1,122,048 | 40,504 | **1,081,544 bytes** |

**The DSP is full and the ARM is empty.** Anything that needs a sample has 209 bytes; anything that can be
phrased as "decide on the ARM" has a megabyte. Every "not in this build" below is one of those two sentences.

## 2. In the build

### On the DSP (the module, `dsp/hook/fv_hook.c` + `franken/`)

* **Five Frank receivers running at once** — DMR, P25, NXDN, YSF, M17. `fv_stat.last_mode` says which spoke, so
  receive needs nothing configured.
* **Frank transmit in all five modes**, presented to the stock D-STAR transmitter.
* **Our own AMBE+2 vocoder** (`src/fv_voc_own.c`, ~69 KB of the region with its tables). The radio's own vocoder
  does D-STAR's AMBE; the Frank modes need AMBE+2, which is why this is ours and why it is the biggest thing here.
* **The CW tone detector** — Goertzel, 4 ms windows published in `struct fvc_pub`. This is what `--cwrx` means.
* **The NXDN-1 fix** (RDCH, the LICH/SACCH correction of 2026-12-15) — in the shared headers, so it is in.
* **`fv_stat`**, 96 words of telemetry, and **`fv_dbg`**, 8,000 bytes holding 0.5 s of transmit voice.

### On the ARM (the patch, 89 hooks over 79 sites)

* **The PTT gate** — arm, key, keep-alive, release, disarm, with a 10 s ceiling, a 2 s dead-man and a start
  watchdog, all counted down by the radio's own 5 ms tick.
* **Mode selection** — the `[MODE]` key cycle on band A, the mode list on `F` + `[*MHz]`, and the mode badges.
* **The Frank menu** — group 6, pages 65–69, items 650–691, plus 654 `Frank TX`, 655 `TX Freq Trim` and
  656 `QSO Log`.
* **The settings block** — 96 bytes at store `0x0FA0`/`0x0FF0`, read and written through Kenwood's own store API.
* **The transmit frequency trim** — a DC term in the modulation, Frank key-ups only.
* **The boot logo.**
* **CW receive** — the slicer, the Morse decoder, the on-screen line with its 5×7 font, the Menu 170 pitch
  handoff, and the stuck-mark watchdog.
* **The contact log** — 128 records in a ring, and the **microSD QSO writer**: Frank's own records *and* the
  correction of the firmware's own TX line (mode, Caller, Called, RPT1/RPT2), with the S meter read through
  `0xC0062D90`.
* **The CAT suite** — `FK` + `A T K R Z W S D C L Q`, and since this build **`G` and `P`**, the settings store.
* The route fields, the APRS yield, the DSQ handling and the speaker gate.

## 3. Not in the build

### Not in because the DSP is full

| | Why, and what it would cost |
|---|---|
| **CW transmit** | ~1,200 bytes needed, **209 free**. And it is not merely disabled: the design is written (`docs/CW.md` §5.5) and the code is not. |
| **POCSAG receive** | **Written and host-proven** (`franken/dv_pocsag.h`, slot 5 of `dv_rx`), compiled out with `FV_POCSAG=0` for room. Roughly 2.5–3 KB. This is the cheapest thing on this list to turn on. |
| **The speaker tap** | A *different build* (`--cwtap`): `fv_dbg` holds the speaker stream instead of transmit voice. The CW receiver and the speaker tap do not fit together, which is why the tap updater has its own file name and is a measurement rather than a release. |
| **Dual D-STAR receive** | A second `struct dv_rx` is **41,584 bytes** against a 1,176-byte contiguous hole — and before that, the stock firmware permits DV on exactly one band at a time (`docs/DUALRX.md`). Settled: no. |

### Not in because it was never built for the radio

| | Where it actually is |
|---|---|
| **Caller ID on the screen** | **Host only.** `src/fv_cid.h` is referenced by the tests and the cross-check probe and by *nothing in `arm/patch/`* — there is no `fv_cid.c` in the patch. The `FRANKEN.CID` format, the one-block index and the arithmetic country flags are real and proven on the host; none of it runs on the radio. Layer 3 is designed, not built. |
| **MMDVM terminal and hotspot modes** | Not started. OpenD74 has both. |
| **P25 NAC auto-learn, re-key inside one PTT press, DSP profiling, BrandMeister** | Untouched. |
| **TX trim auto-learn** | Not built; the trim is set by hand (Menu 655) or from a `.d74`. |

### Not in by choice

* **The receive-only updater** — `--rx`, not built by default since 2026-12-13 ("we no longer need the RX, only
  the full software"). `fvseg.py --rx-only` and `fvupdater.py --rx-only` still work.
* **`FV_NO_AMBE2`** — opt-out: builds without the AMBE+2 coder (US 8,359,197). The default build, public or not, has it.

## 4. What could come out, and what that buys

The owner's offer — *"if utilities need to come out, that's acceptable"* — has one very large answer and several
small ones:

| Out | Frees | Buys |
|---|---|---|
| **`fv_dbg`, the `FK D` audio capture** | **8,000 bytes** of DSP | POCSAG **and** CW transmit **and** room left over. It is 0.5 s of audio read over CAT: a bench instrument, not a feature. |
| The CW tone detector (`--cwrx` → plain) | 1,172 bytes | POCSAG, at the price of CW receive |
| `fv_stat` words | 4 bytes each, 96 of them | nothing worth having; the ceiling is physical |

**`fv_dbg` is the lever.** Everything else on the DSP is either a receiver, the vocoder, or counters.

The thing to weigh against it: `fv_dbg` is the **only** way to hear what the radio itself hears or sends. The
emulator captures both directions in full (`audio-out` gives channel 0 = speaker and channel 1 = transmit
modulation, 48 kHz, no length limit; `audio-in` plays a file into the receiver), so audio verification does not
need it — but audio verification *on the radio* does.

## 4a. The owner's decision, 2026-12-16

Asked which of these to take, the owner chose: **keep `fv_dbg` in this flash and drop it in the next one.**
The order matters, and it is the order he proposed himself — the audio verification he asked for in the same
message is the thing `fv_dbg` exists to serve, and spending it before that work is done would remove the only
instrument on the radio that can hear what the radio hears.

So the finish build **is** the staged `TH-D74_V111_FRANK_B_SETCAT.exe` (`93f53bb7…`): nothing added, nothing
removed, `fv_dbg` still in. POCSAG and CW transmit wait for the flash after it.

One thing changed after that decision, and it has now been fixed rather than weighed: the radio went deaf
after a single key-up (`tx_state` stuck at `FV_TX_VOICE`). It was a correctness fault in the build, not a
budget question — a transmission abandoned when the ARM took the converter back froze the state machine, and
the receivers are fed only while that state is IDLE. The fix is `fv_tx_abort()` in `src/fv_engine.h` with one
call site in `fv__tx_idle`; the whole chain is in `docs/STATE.md` and the root cause in `docs/LESSONS.md`.

**So the finish build is no longer `93f53bb7…`.** It is the same configuration — `tools/mkupdaters.sh --cwrx`,
nothing added, nothing removed, `fv_dbg` still in — rebuilt over the fix:

| | |
|---|---|
| **The finish build** | `TH-D74_V111_FRANK_B_CWINK.exe` |
| sha256 | `4f6a941aa48ceae6a519194150dbcd1d49091b55f0b4d1fe7820b7a69f1d3bcc` |
| staged | the bench laptop Desktop, 2026-12-16 evening, hash re-read **on the laptop** and matching |
| it replaces | `TH-D74_V111_FRANK_B_TXIDLE.exe` (`1d0cda30…`), deleted from the Desktop only after that check |
| also on the Desktop | **nothing else.** The owner asked for one image in front of him and one only, 2026-12-16 |

`TXIDLE` was flashed and the stuck-transmit fix in it held; what it did not fix is that the owner could not
see the CW line, because **Menu 906 Background Color** was set to White and the strip painted white ink.
`CWINK` is `TXIDLE` plus that: `fv_cwl_pick_ink` reads the background the firmware's erase left in the
rectangle, `fv_badge_draw` does the same for the hollow of an outlined badge, and the CW tick now reads two
of its own pixels back rather than trusting `fv_cwl_drawn`. Same configuration as before — `--cwrx`, nothing
added, nothing removed, `fv_dbg` still in.

| Removed this round | sha256 | Held at |
|---|---|---|
| `TH-D74_V111_FRANK_B_TXIDLE.exe` — the stuck-transmit build, superseded by `CWINK` | `1d0cda30…` | `build/radio/` in this tree |

The two that went were both recovery paths, and both were hash-checked against a copy held here *before*
being deleted rather than after, so either is one `scp` away:

| Removed from the Desktop | sha256 | Held at |
|---|---|---|
| `TH-D74_V111_FRANK_B_SDLOG.exe` — the build in the radio now, the way back to a known-good Frank image | `d7c64adb…` | `build/radio/` in this tree |
| `TH-D74_V111_STOCK_e.exe` — stock Kenwood V1.11, the way back to factory | `e49daee8…` | `TH-D74/firmware/updater_v111/TH-D74_V111_e.exe` |

Named for what it fixes rather than for what it adds, because for once nothing was added.

It costs almost nothing in space: `fv_tx_abort` is a short inline on a path already present, and its two
counters live in the engine rather than in `fv_stat`, which is full at exactly 96 words and cannot grow.

## 5. State of this document

Written 2026-12-16 against `c12cf16`. Every "in" row is a file in this repo; every "not in" row names the reason
and, where it is a size, the measurement. Re-read §1 from a fresh map before quoting it: `docs/BUDGET.md` records
three separate occasions on which the committed map was not HEAD.
