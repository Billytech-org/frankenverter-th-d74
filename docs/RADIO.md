# Putting Frank Mode on a radio

Phase R. Everything here was built and checked in the TH-D74 emulator (chapter 30). **On 2026-12-09 the owner's
TH-D74 got stock V1.11, then the receive-only Frank image, and decoded its first Frank call over the air** (YSF,
"It worked perfectly"; below, and TH-D74 chapter 32).

## What goes on the radio

**Corrected 2026-12-16: two segments change, not one.** This section opened with "Only the DSP program changes"
and that was true of Phase R as first written. It stopped being true at R7, when the ARM patch landed: the
release updater carries a patched **FIRMWARE** segment as well — 36,559 bytes changed, at `0xC016E000` in the
ARM's own address space — and `tools/mkupdaters.sh` verifies both halves (`FIRMWARE-OK`, `DSP-OK`) on every
build. Three segments do stay byte-identical to Kenwood's: IMAGE DATA, the voice bank and the font bank, and
the updater's own extraction is compared against the stock one to prove it. (Exception, 2026-12-22: an updater
built with `mkupdaters.sh --splash` also changes IMAGE DATA, inside picture 592's slot only, verified as
`IMAGE-OK` - `docs/BOOTLOGO.md` section 7.) The sentences below about the DSP
side are unchanged and still correct.

The module, its stubs and its table words all land in the three pieces of flash segment 2 (DATA 00E0, flash
0xE00000) that the ARM's DSP loader copies at every power-on:

| Segment 2 | DSP address | What Frank Mode puts there |
|---|---|---|
| 0x00000-0x3FFFF | 0x11800000 L2 | stubs over the GMSK receiver, vocoder trampoline, converter, work runner |
| 0x40000-0x5FFFF | 0x80000000 shared RAM | the idle stub; four command-table words (type 2: 0x01, 0x04, 0x22; type 4: 0x01) |
| 0x60000-0xFFFFF | 0xC2000000 DDR | the module, 0xC2025AA0-0xC209FC78, in a tail that is zeros in the stock image |

The images, voice and fonts stay stock; **the ARM program (FIRMWARE) does not** — see the correction above.
The boot program is never written by an update,
so Kenwood's own updater can always put the stock firmware back (power on with PTT + 1 held: firmware programming
mode).

## Tools

* `tools/fvseg.py SEG2.bin build/hook/fv_hook.out OUT.bin` (or `--flash` on a 32 MiB flash image) writes the
  module's allocated sections into segment 2 and refuses to overwrite anything but the stub addresses and zeros.
  `--rx-only` leaves the five transmit patch points stock: Frank Mode decodes and shows calls, the radio transmits
  stock D-STAR.
* `tools/fvupdater.py STOCK.exe SEG2.bin OUT.exe` makes a copy of Kenwood's updater that carries the new segment 2,
  with the DSP segment's checks, the final check bytes and their record recomputed (formulas below), re-encrypted
  with the same key stream, so every line keeps its length. Before it writes anything, it checks:
  * the stock file follows the check formulas;
  * the segment list is unchanged and nothing is below flash 0x200000;
  * the DSP image differs from stock only at the stubs and in the module window;
  * only the DSP and check-byte records changed, and the exe changed nowhere else;
  * the copy decodes back to exactly the intended segments.

  `--rx-only` also refuses an image whose transmit stubs are not stock. Given the stock segment 2 it reproduces
  Kenwood's updater byte for byte.
* `tools/armfw.py FLASH.bin [MIN_RUN]`: the ARM program (FIRMWARE) library and a CLI that prints CA / CB and the
  free runs. `tools/armpatch.py FLASH.bin MANIFEST.json OUT.bin` applies an ARM patch manifest to a flash image
  (and rewrites FC from the new CB). `tools/fvupdater.py --fw FW.bin --manifest MANIFEST.json STOCK.exe SEG2.bin|stock
  OUT.exe` carries a new FIRMWARE as well (section "ARM patches (R7)").
* `tools/frankcfg.py FILE.d74 -o OUT.d74 [--rx on|off] [--tx on|off] [--slot 1|2] [--adj N] [--id N]`: the Frank
  settings block in a configuration file (next section).

Outputs contain Kenwood's firmware: they stay in `build/` (ignored) and are never committed or shared.

## The updater's checks (TH-D74 emulator chapter 30)

* Header records (`$` lines) use the data lines' cipher with one running key for the whole stream (c = d = 39).
* Per segment: CA = 16-bit little-endian word sum of the segment padded with 0xFF to CL; CB = CA, except FIRMWARE,
  where CB includes the 32-byte banner later written at 0x200040. The segment header carries CB, CA.
* Final check bytes at 0x200062: FC = CB(FIRMWARE) + CA(IMAGE DATA) + CA(DSP), little-endian. V1.11: 0x6BF3 +
  0x0FC4 + 0x405E = 0xBC15; V1.10: 0x66AB + 0x0FC4 + 0x405E = 0xB6CD. Both match Kenwood's.
* So a changed DSP segment needs a new DSP CA / CB and a new FC; fvupdater does both.

## Settings: the programming-file side

16 bytes at settings store offset 0x00FF0 (.d74 file offset 0x010F0), the end of a 0xFF tail after the first settings
structure. In the emulator, bytes there go from a .d74 file through Menu 810 into flash and RAM and come back out
with Menu 800 (chapter 30; 0x4CEF0, tried first, is in a chunk Menu 810 does not load). The module reads them from
the ARM's RAM copy (0xC0C00FF0) at start, at every key-up and about once a second (part B: together with the
extension at 0xC0C00FA0, checked and parsed once per read; a key-up takes the transmit flag and the mode from its own
read):

| Byte | Field |
|---|---|
| 0-1 | `FV` |
| 2 | version 1 |
| 3 | flags: bit 0 Frank Mode receives, bit 1 Frank Mode transmits |
| 4 | default DMR timeslot (1 / 2) when neither the route nor the call heard gives one (owner decision D4) |
| 5 | receive polarity: 1 normal, 2 inverted, anything else (0xFF, an older block) = the build's `FV_RX_INVERT_DEFAULT`. This radio's discriminator is **inverted** (`dmr_pol = -1`, 2026-12-14) |
| 6-7 | `dmr_tx_adj`, int16, 48 kHz samples (repeater slot timing, bench value) |
| 8-11 | own DMR id, also P25's when the extension gives none (part B: 0 = not set, and Frank Mode then does not transmit DMR / P25; before part B, 0 = the built-in default) |
| 12-13 | **transmit frequency trim**, int16, Hz, + = transmit higher; 0xFFFF (an older block) = none. Frank Mode key-ups only — never FM, never stock D-STAR. Range ±1500, clamped. `docs/TRIM.md` |
| 14 | reserved (0xFF) |
| 15 | check: the 16 bytes sum to 0 |

No block: receive and transmit on, built-in defaults. Bad check: receive on, **transmit off**. Load a file with
Menu 810 (start from a file the radio itself saved with Menu 800: the header carries its identity). The on-radio
settings menu is the next step: an ARM patch that edits the same 16 bytes, now deliverable because the FIRMWARE
segment's checks are known.

## What could brick the radio (risk review, 2026-12-09)

"Bricked" here means a radio that the stock updater can no longer fix. The review asks three questions: can an
update reach the boot program, can Frank Mode lock the radio up, and does a restart recover it.

### The boot program and the recovery path

* **An update never writes below flash 0x200000.** Every segment of Kenwood's updater starts at or above it
  (FIRMWARE 0x200000, IMAGE 0x600000, DSP 0xE00000, voice 0x1000000, font 0x1500000, check bytes 0x200062, banner
  0x200040). The boot program and the settings store (sectors 5-10, 0xA0000-0x15FFFF) are below it. A Frank
  updater has the same segment list. `fvupdater.py` refuses any segment below 0x200000 or any change in a
  segment's address, sizes or id, so it cannot write anywhere Kenwood's own updater does not.
* **Firmware programming mode is in the boot program, not in the parts an update replaces.** Its magic strings
  (`Thd74tw`, `FPROMOD`) and its "Completed!!" message appear in none of the five updated segments. It is entered
  at power-on with PTT + 1, before the radio program runs. A broken ARM program, DSP program or Frank module
  therefore does not stop it. Kenwood's help file (TH-D74_e.chm, "Finishing") gives the procedure for a failed
  update: check the cable and COM port and update again.
* **What the emulator did not check:** the boot program itself. The flash image here has its area erased, and the
  emulator starts the radio program directly. Two points rest on inference, not on a test:
  * that the boot program provides programming mode. The evidence is the strings and the help file;
  * how it treats the check bytes at 0x200062. `fvupdater` computes them with the formula that reproduces
    Kenwood's values for V1.10 and V1.11. If the boot program rejected them, the expected outcome is an error, with
    programming mode still available, so the stock updater would fix it.
* **Power or cable loss during the update** carries the same risk as any official update: the stock updater is
  run again. Use a full battery and a direct USB 2.0 port with no hub (Kenwood's requirements), and do not use the
  PC during the write.

### Can it lock up in Frank Mode?

What the module can and cannot touch:
* It runs only on the DSP. It writes its own memory (0xC2025AA0-0xC209FF80; the stock segment's 32 bytes of 0xFF
  at 0xC209FFE0-0xC20A0000 stay untouched) and the stock data paths the stock code already uses (the type-2/4
  command tables, audio FIFOs, the DSP→ARM mailboxes). Its own memory includes `fv_pub` at 0xC209FF00-0xC209FF7F
  (part B), the state the ARM patch reads. Phase T moved the module's start from 0xC2026000 down to 0xC2025AA0 to
  fit: the stock image's last non-zero byte in this segment is 0xC2025A8F (a table of DDR pointers ends there) and
  the whole tail above it is zeros that audit A-T11 watched with no DSP access at all, over the range
  0xC2025A90+0x7A570. `fvseg.py` refuses to write over a non-zero stock byte, so a wrong start address fails the
  build instead of reaching the radio. The only hardware registers it touches are the L2 cache invalidate pair
  (0x01844018 / 0x0184401C), used before reading ARM memory, and the L2 write-back pair (0x01844000 / 0x01844004),
  used after writing `fv_pub`.
* It never writes flash, the settings store or ARM memory. It reads ARM memory in two places, both small and fixed:
  * the settings, 0xC0C00FA0-0xC0C00FFF (the version 1 block at 0xC0C00FF0 and its extension at 0xC0C00FA0);
  * the ARM patch's header and runtime word, 0xC016E000-0xC016E03F (the header "FVA1" at 0xC016E000, the
    runtime word at 0xC016E020), about once a second and at every key-up. It uses the runtime word only when the
    header holds the magic "FVA1". Without the ARM patch those bytes are the stock program's unused tail (TH-D74 chapter 33), the magic is absent,
    so the word is ignored and the behaviour is plain: no VFO rule; the route, a call heard in the last 10 s and the
    lock decide the mode, with the same required information.

  No stock DSP code reads ARM memory, so these reads are the only accesses of their kind. If the DDR controller's
  memory protection blocked them on real hardware, the module would see no settings block (defaults) and no ARM
  patch. The ARM program contains no references to the MPU registers.
* Its code patches are all made in flash, at build time. Nothing is patched at run time.
* The ARM never uses the module area. ARM writes to 0xC2026000-0xC209B600 were watched through a whole recorded
  session and there were none (chapter 25). The aligned constants in the ARM program that fall in that range are
  Thumb instruction pairs (`mov r2, sp; stmia`), not pointers.

If the module does fail on real hardware (crash, endless loop, too slow with caches the simulator does not model):
* The DSP stops answering the ARM. The ARM program has a software watchdog. Chapter 29 measured it with a DSP that
  stopped answering one request: a task blocks, and about a minute later the radio resets itself (PLLC0 SWRST) and
  restarts. So a DSP failure ends in a restart, not a permanently frozen screen.
* After a restart the DSP is loaded fresh from flash and all module state is gone. A failure caused by a signal
  (one bad DMR frame, say) goes away until that signal is received again.
* The receive hook is in the D-STAR (DV) receive path. In FM, AM and the other analog modes it is not called. Only
  the idle hook and the settings read run, and both are short.
* A failure at start-up would repeat at every power-on: a restart loop, or a radio that starts without working
  audio. The module's start-up code (`fv_init`, settings read) is the same code that has started cleanly in every
  emulator run since chapter 25. Real hardware is the remaining unknown (cache timing, the MPU, any simulator
  instruction bug).

### Will a restart recover it?

* **A restart (power off and on, or the battery pulled) clears every bit of Frank Mode state.** The module keeps
  nothing in flash.
* **If the problem comes back after a restart, it is in the image.** Recover with the stock updater: power on
  holding PTT + 1, connect USB, run Kenwood's `TH-D74_V111_e.exe`. That rewrites the DSP segment with stock bytes
  and the check bytes with 0xBC15.
* **Short of reflashing,** Frank Mode can be switched off in a running radio. Leave DV mode, or load a .d74 with
  `frankcfg.py --rx off --tx off` through Menu 810. The hooks then pass everything to the stock code.

### Memory that is only zero in the emulator (the IC-705 lesson)

A B-ICAT build blacked out a real IC-705 because its uninitialised data was zero only in QEMU. Here:
* Every module byte, including `.far` and the stacks (written as zeros by fvseg), is inside the three segment-2
  pieces. The ARM's DSP loader copies those in full from flash at every power-on and software reset (0xC00A68A8:
  0x40000 to L2, 0x20000 to shared RAM, 0xA0000 to DDR).
* The TH-D74 emulator's random-RAM power-on (`THD74_RANDRAM=SEED`, chapter 31) passed with stock V1.11 and with the
  RX-only image (audio r = 1.0000 against the zero-RAM run). A second seed passed with a warm reset mid-session and
  a second call afterwards (r ≥ 0.9999, module state reloaded).
* The settings read accepts only a block with `FV`, version 1 and a zero-sum check, so garbage in ARM RAM before
  the ARM loads its settings counts as "no block".
* TI errata SPRZ301M: the stock DSP sets L2CFG = 0, so the L1D-corruption advisories (2.3.17, 1.1.2) do not apply.
  The module programs no DMA, priorities or cache sizes. The real CPU load (DDR code behind L1P only) is the open
  question; too high means late decoding, not a crash.

### Programming software (MCP-D74, CHIRP)

* **CHIRP** (`chirp/drivers/thd74.py`, read 2026-12-09) clones the radio in 256-byte blocks ("0M PROGRAM"). On
  upload it writes back the image it downloaded and changes only the channels you edit. It models nothing below
  0x2000, so the Frank settings block (0x00FF0) passes through untouched. It has no Repeater List or Callsign
  List.
* **Route fields.** CHIRP keeps a channel's UR / RPT1 / RPT2 as 8 characters, padded with NULs. The route parser
  ignores trailing NULs and spaces. RPT2 must be exactly `FRANK  G`, with two spaces, so type it exactly or
  generate the list with `franklist.py`. Every route string uses only D-STAR callsign characters (A-Z, 0-9, space).
* **MCP-D74** was not available to test. Frank routes are ordinary callsign text in the Repeater List and in
  memory channels, so it should display and keep them. Unknown: whether it keeps the 16 bytes at 0x00FF0 when it
  writes a whole configuration. If it does not, the radio falls back to "no block" defaults. A safe test needs no
  radio: open a `frankcfg.py`-edited .d74 in MCP-D74, save it, and run `frankcfg.py` on the result to see whether
  the block survived.
* As with any clone tool, download fresh before uploading. An upload writes back the whole downloaded image, so
  it undoes a Repeater List loaded from microSD in between.

### Not a brick, but worth knowing

* Kenwood's help asks for a **Full Reset** after every update (power on holding F, "Full Reset"). It erases memory
  channels and settings, including the Frank block. Save the configuration first (Menu 800 to microSD, or MCP-D74)
  and load it back afterwards with Menu 810.
* The updater compares the firmware version with the radio's and reports a mismatch. The Frank copy keeps V1.11
  (DD4CR: the answer is ignored).
* Kenwood's Readme.txt is a copyright notice that forbids modifying or reverse-engineering the software, and a
  modified firmware may affect warranty or service. That is the owner's call.
* Windows may warn that the updater is from an unknown publisher. Kenwood's updater is unsigned too, so the
  warning looks the same for both.
* Transmit risks (wrong deviation, wrong slot timing on a repeater) concern RF and legality, not bricking. The
  RX-only build cannot transmit Frank Mode at all: its transmit stubs are stock, and `fvupdater.py --rx-only`
  refuses an image where they are not.

### The RX-only updater as built (2026-12-09)

`build/radio/TH-D74_V111_FRANK_RX.exe` (local only, never shared):
* DSP sum 0x044D and FC 0x8004 (0x6BF3 + 0x0FC4 + 0x044D);
* the other four segments are byte-identical to Kenwood's, confirmed by TH-D74's `extract_updater.py`;
* the new check-byte line follows Kenwood's record checksum rule.

Its exact segment 2 ran in the emulator (TH-D74 chapter 31) with no settings block. It showed a DMR call and played
it (audio identical to the earlier validated run), sent stock D-STAR on PTT, and did not reset.

### The transmit updater (2026-12-10)

`build/radio/seg2.fv.bin` and `build/radio/TH-D74_V111_FRANK.exe` are stale, from a1ec161, do not use.

`build/radio/TH-D74_V111_FRANK_TX.exe` (local only, never shared) carries `build/radio/seg2.tx.bin`: Frank Mode
receive and transmit with two transmit fixes from the emulator gate (TH-D74 T1, 2026-12-10):
* **The transmit gate** (`src/fv_txgate.h`). The ARM sends the same key-up (type 2 0x04) for FM and for band B, and
  with a Frank Mode lock on band A a band B FM transmission went out as an unmodulated carrier. Frank Mode now takes
  a key-up only when band A is in DV (shared 0x80000C00 = 2) and the transmission is DV (shared 0x80000624 = 2). It
  keeps it only if the vocoder's first encode command follows within 400 ms (emulator: 235 ms after the 0x04);
  otherwise the stock modulation takes over again and the PTT release goes through. FM key-ups on either band stay
  stock from the start, and a refused key-up also clears anything an earlier transmission left set.
* **0x80000624, the transmit mode.** On every key-up the ARM's 0xC0060C7A (called from 0xC00C4C92 and 0xC00C5666)
  writes the transmitting band's mode byte (0 FM, 2 DV) to shared 0x80000624 through 0xC00A7874, and then sends
  type 0 0x12 [01] (transmit on, 0xC00A709C), which reaches the DSP before both type-2 key-up commands. Emulator
  shared-RAM dumps during transmit: 02 for band A in DV, 00 for FM on band A or band B. Shared RAM is uncached on the
  DSP side, so the hook reads it directly; only the settings block in DDR (0xC0C00FF0) needs an L2 invalidate.
* **The own call sign for YSF and M17** is the transmit header's MY (bytes 27-34 at 0x80000644, Menu 610 My
  Callsign): control characters become spaces, then trailing spaces are trimmed; the built-in default only when MY
  is blank.

DSP sum 0x930A, FC 0x0EC1; SHA-256 of `TH-D74_V111_FRANK_TX.exe`:
`45e4403ce12b52eabf63d8b9722460ff86a9e96ec9dc55c232d69138205f7d48` (emulator re-gate in TH-D74 T1,
section 11).

## First time on a real radio (steps 1-3 done 2026-12-09, step 4 under way)

1. Save the radio's configuration (Menu 800 to microSD, and MCP-D74 if available) and keep Kenwood's updater.
2. **Rehearse recovery first.** With Kenwood's own V1.11 updater, do one full update and Full Reset, then reload the
   configuration. If the radio is on an older version, this is simply the official update. Every Frank image
   carries the complete V1.11 firmware, and V1.10 and V1.11 have the same DSP program (CA 0x405E). Check the
   version first: a Menu 800 save (.d74) starts with `TH-D74` and the firmware version. This proves the cable, COM port, laptop and procedure before
   anything modified is sent. If it fails, the radio is in the same state as after any failed official update.
3. Flash the **RX-only** updater (`fvseg.py --rx-only`, then `fvupdater.py --rx-only`) the same way. Full Reset,
   reload the configuration.
4. Check: the radio starts, and stock FM and D-STAR receive and transmit as before (D-STAR transmit is stock in this
   image). Then a DMR / P25 / NXDN / YSF / M17 signal from a hotspot or another radio should show as a call and be
   heard. Leave it on a busy DV channel for an hour and watch for restarts.
5. Only then the full image: transmit into a dummy load at low power, check deviation on a service monitor
   (`tx_fs_per_khz`, polarity), then set `dmr_tx_adj` against a repeater.
6. Any problem: power off, power on with PTT + 1, run Kenwood's stock updater.

## First on-air result (2026-12-09)

Steps 1-3 above were done by the owner: stock V1.11 with Kenwood's updater, then `TH-D74_V111_FRANK_RX.exe` (the
emulator-tested segment 2). Over CAT the radio answers `ID TH-D74`, `FV 1.11`.

**Test source: a loopback through an MMDVM hotspot.** A BridgeCom the hotspot (Raspberry Pi 3B, WPSD, modem
`sbhsdualbandgpio`, 446.550 MHz simplex) transmits whatever its MMDVMHost gets on the YSF network port. In place of
YSFGateway, `tools/ysf_send.py` feeds MMDVMHost YSFD packets (155 bytes: `YSFD`, gateway / source / destination
callsigns, `counter << 1 | end`, then one 120-byte air frame) from 127.0.0.1:4200 to 127.0.0.1:3200, one per 100 ms.
The frames come from `build/fv_ysfnet` (`host/fv_ysfnet.c`): speech through the FrankenVerter AMBE+2 encoder,
framed by FRANKEN's own YSF V/D mode 2 transmitter (`dv_tx_ysf_hdr` / `dv_tx_ysf_voice`), written as raw frames,
plus the same AMBE+2 frames decoded to a reference PCM. Only our own call (the owner's callsign) goes out; no
third-party traffic is replayed.

    build/fv_ysfnet tests/data/speech_joe_radio.wav CALL ALL joe.ysf joe_ref.pcm
    # on the hotspot, YSFGateway stopped (and its timer):
    sudo systemctl stop ysfgateway.timer ysfgateway.service
    sudo systemd-run --unit=fv-ysf --collect python3 ysf_send.py joe.ysf CALL ALL 6 6
    sudo systemctl start ysfgateway.service ysfgateway.timer

Results:
* **MMDVMHost accepted FRANKEN's YSF framing.** Seven calls of 121 frames logged "received network data from CALL
  ... 12.1 seconds, 0% packet loss, BER: 0.0%". This is the first check of the YSF transmitter (FICH, DCH, voice
  interleave and whitening) by an independent implementation; until now only our own receiver had decoded it.
* **The radio decoded it.** The owner watched and listened: the calls showed on the TH-D74 and the voice was
  clean ("It worked perfectly"). Over CAT the radio reported busy (`BY 0,1`) at S5 during every call and idle in
  every gap, in DV mode (`MD 0,1`) on 446.550 MHz.
* Not yet measured: the decoded audio against `joe_ref.pcm`. The radio's USB audio (endpoint "ADC1.0") enumerates
  on Windows, but PortAudio (MME and WASAPI) opens it and gets no samples; it needs a look at the radio's USB audio
  menu setting.

Still to do for step 4: this WPSD build has no M17; the one-hour soak on a busy DV channel; the audio score.

**The operator's DMR ID arrived (2026-12-10), registered at RadioID.net.** (Real ids are never written in this
repository; `3112345` / `N0CALL` below are the project's test values.)
It is the owner's own radio ID, so it is what goes into Frank's settings on the radio (menu item 650 DMR ID when
Task 8 lands, `frankcfg.py --id YOURID FILE.d74` until then) and what the DMR, P25 and NXDN hotspot runs transmit. The
emulator keeps using the made-up 3112345 in every test and every published chapter, so no real ID is bound into an
image or a transcript; the real one is set on the owner's radio only. The same number serves as the P25
unit ID (RadioID issues one number for DMR / P25 / TETRA).

**It does NOT serve as the NXDN unit ID, and this paragraph used to say the NXDN ID "has not been requested".
It had been.** NXDN's unit ID field is 16 bits, so a 23-bit DMR id cannot go in it at all, and RadioID issues
NXDN IDs from a separate range: the owner's is **1234**, which is what `/usr/local/etc/NXDN.csv` on the hotspot
gives for N0CALL (read 2026-12-17). Any other 16-bit number put in that field is somebody else's - see
`docs/HEADERS.md` section 5.4 for what was actually on the air, and `docs/LICENSE_DECISIONS.md` for why this is
the one class of configuration error that is not merely a bug. The emulator and every published chapter keep
using the made-up ids; 1234 goes on the owner's radio only.

## ARM patches (R7, 2026-12-10)

The ARM program is the updater's FIRMWARE segment (ET 6): flash 0x200000-0x47FFFF, run from DDR 0xC0000000 (the boot
program copies flash 0x200000-0x6FFFFF there). The updater's copy has the banner (0x40, 32 bytes) and FC (0x62, 2
bytes) as 0xFF; each is written by its own record. The version field sits at 0xA0 (VS / VL). CA = word sum of the
segment, CB = the same with the banner in place (V1.11: 0x244B, 0x6BF3).

**Code space: DDR 0xC016E000-0xC027FFFF (0x112000 bytes).** In V1.11 the program ends at 0xC016DE24, and everything
after it is 0xFF. The TH-D74 repo's `emu/fw_tail_probe.py` booted the stock image through DV mode, a D-STAR call,
the menu, the F key and a transmission, and dumped DDR 0xC016DE00-0xC03FFFFF three times: no byte was ever written.
A positive control with the tail pattern-filled in flash found the pattern intact in every dump, with identical
screens and no reset. Everything up to 0xC027FFFF travels with an update. 0xC0280000-0xC03FFFFF is loaded too, but no
update writes it, so it is not used.

Limits of that result:

* The probe covered boot, DV mode, one D-STAR call, the menu, the F key and one transmission. It did not cover APRS,
  GPS, Bluetooth, SD logging, the FM broadcast receiver or long uptime, so later phases rerun `fw_tail_probe.py` with
  their code in place.
* The positive control is not part of the script. It was run by giving `--flash` a copy of `flash.k.call.bin` with
  flash 0x36E000-0x5FFFFF filled with each word's own offset (u32 LE). It is also what rules out the firmware writing
  0xFF into the tail, which a comparison against an 0xFF flash cannot see.
* That the boot program copies 0x500000 bytes is inferred, from the header's load record and the emulator's model.
  The emulator skips the boot program.

**Manifest** (`patches/*.json`):

```json
{"firmware": "V1.11.000", "fw_ca": "0x244B", "fw_cb": "0x6BF3",
 "code_space": [["0xC016E000", "0x112000"]],
 "sites": [{"addr": "0xC0149754", "stock": "4d656d6f727920496e", "new": "4652414e4b20545354"}],
 "blobs": [{"addr": "0xC016E000", "file": "../build/arm/code.bin"}]}
```

* fw_ca / fw_cb bind it to one firmware.
* Sites change bytes in place, and their stock bytes must match. Sites may be adjacent but not overlapping.
* Blobs go only into the code space, onto 0xFF bytes.
* No window may touch the segment's first 0x100 bytes.

**Guards in `fvupdater.py --fw`.** Nothing is written unless all of these hold:

* the stock FIRMWARE follows the CA / CB rule;
* the manifest is for that firmware;
* the new FIRMWARE equals the manifest applied to the stock one exactly, with `armpatch.check_diff` as a second
  guard (length, header, windows, code-space changes only on stock 0xFF);
* the decoded copy's FIRMWARE equals the new FIRMWARE, and its FC, `#FC`, check-byte record and the DSP and
  check-byte sums, recomputed from the copy, all agree.

The output can never be an input (the stock exe, seg2, `--fw`, the manifest, a blob), and it is written through a
temporary file and a rename. A refused run leaves no output.

**Proof** (`patches/r7_string.json`): "Memory In" → "FRANK TST" in the F key's Function select list (CA 0x244B →
0xA10B, CB 0x6BF3 → 0xE8B3, FC 0xBC15 → 0x38D5).

* The patched flash image boots in the emulator, also with `THD74_RANDRAM=7`, and shows the new text.
* `fvupdater --fw` builds an updater whose FIRMWARE and FC bytes equal the booted image.

Both delivery paths agree: every byte the R7 test updater writes equals the patched flash image. A `--fw` updater
combined with the Frank DSP segment also builds (FC 0xFCC4). R7 ran only the random-RAM gate of section 5 of the
mode-select spec. The first ARM image offered for the radio must also pass a warm reset, FM / D-STAR receive and
transmit, and the Frank call tests. Screens: TH-D74 chapter 33. The test updater stays in `build/arm/` and is not for the radio. Still inferred: whether
the boot program checks FC (the emulator skips the boot program). The updater writes a consistent FC either way.


## Frank routes in DV: what carries the route (part B Task 6, 2026-12-10)

With part B, band A in **DV** (not only DR) sends a Frank route: when RPT2 is `FRANK  G` and Frank Mode will
transmit (Frank TX on, the module present, the required information set), the ARM patch makes the D-STAR header
carry RPT1 / RPT2 exactly as a DR transmission with the same fields would. It does this at one place, the stock TX
route builder (0xC0017070, hook at 0xC001707E, TH-D74 R6b), by marking only that function's own stack copy of the
working record as DR. Nothing in the radio's memory changes.

Every transmission that builds its route there behaves the same way:

* **PTT** in DV, also with **Break Call** (Menu 619) on: the header carries the route and the break flag.
* **The two data senders**: DV fast data (DATA mode with USB / Bluetooth data) and D-PRS GPS (GPS Data TX, Menu 632).
  With the mark set they also send the Frank route in their header, as a Frank DR memory always has. They send no
  voice, so the DSP module gives such a transmission back to the stock D-STAR transmitter (no encode command within
  400 ms); a repeater or gateway would see the Frank route string in RPT1 / RPT2. Neither sender could be produced in
  the emulator (no GPS fix, the USB COM port is silent there), so this is read from the code, not measured. The
  same goes for the patch's own cost on that path: it runs the Frank decision there, and the task, CPU mode and
  stack depth of the data senders were checked only on paper (about 180 bytes of stock frames above the hook for
  D-PRS, about 470 for DV fast data, against about 400 bytes the decision needs). The owner's bench list (Task 11,
  OWNER_TEST_B.md item 10) checks both senders on the radio before they are used with a Frank route.

These stay stock, with the header DIRECT / DIRECT as before:

* **Direct Reply** (PTT right after a call to your callsign): the route comes from the received header.
* **Auto Reply** (Digital Function Menu item 9): it builds its route elsewhere and never reaches the hook.
* **Band B**: Frank Mode transmits on band A only, and band B has no DV.
* **DR**: already sends RPT1 / RPT2 (stock, unchanged).
* Anything where Frank Mode would not transmit: Frank TX off, no module, or a D-STAR call heard in the last 10 s on
  the VFO.

Only a PTT you press is refused for missing information (`FRANK: set DMR ID (650)` etc.), and not when that PTT is a
Direct Reply: a reply takes the route of the call you received and always goes out stock D-STAR, so it is sent even
on a Frank memory with an ID missing. An Auto Reply or a data sender is never stopped by Frank either: it goes out,
and with information missing it goes out stock (DIRECT / DIRECT), because the route is only switched when Frank Mode
would really transmit. FM on band A, and any PTT with Frank TX off, are never refused.

## APRS, D-PRS and the Frank lock (2026-12-10)

From the stock APRS investigation (TH-D74 chapter 38; notes `$SP/re/APRS.md`). What the radio sends for an APRS
beacon or a message ack is not a voice transmission: it needs the data band in FM, it writes the transmitting
band's mode word 0x80000624 = 0, and it runs no vocoder command. Frank Mode therefore never takes one: the gate's
conditions (band A in DV, the transmission in DV) are both checked at the key-up, and the refusal path gives back
anything left from an earlier transmission.

One thing did need a fix. An APRS transmission ends with a type 4 0x01 (the ARM's set-up after a transmission) and
**no type 2 0x01 [01]**, which is the message the module used to recognise. The type 4 0x01 therefore looked like a
channel change and cleared the auto-match lock, so with automatic beaconing or messaging the lock was lost at every
beacon and the next PTT went out stock D-STAR. The module now arms `tx_other` at every key-up it refuses and spends
it on the first type 4 0x01 after it; a normal return to receive clears it and arms `rx_back` as before. The counter
`fv_stat.t4_after_other` (word 89) shows how often it was spent. The same change keeps band B's FM transmissions
and any stock voice PTT from dropping band A's lock.

Still open, and on the owner's list rather than the emulator's (the emulator cannot produce a GPS fix: the receiver
is on UART2 and speaks a DLE-framed binary protocol, so D-PRS Auto TX never keys up):

* **D-PRS on a Frank key-up.** With Menu 630 (GPS Info in Frame) on, a Frank transmission replaces the D-STAR slow
  data, so no position goes out on that transmission. Owner decision: accept it, or refuse Frank Mode while
  0x1A0A = 1.
* **D-PRS Auto TX** (Menu 632) with a lock set: if an automatic position transmission carries vocoder encodes like
  a PTT, Frank Mode would take it and send silence in the heard mode. To be checked on the radio, on a dummy load,
  first with no lock and then with one.

## Choosing the mode on the radio (part B, 2026-12-10)

Two ways in, and a badge that says which one won.

### The list on F + [*MHz]

Band A in DV or DR, `F`, then `[*MHz]`. The radio's own value picker opens with six rows:

| Row | What a transmission does afterwards |
|---|---|
| `AUTO` | the radio decides: the mode of the last call heard (about 10 s), else the channel's own route, else stock D-STAR |
| `DMR` `P25` `NXDN` `YSF` `M17` | that mode, with the ids from the menu below |

`ENT` writes the choice into the channel's D-STAR route fields (RPT2 reads `FRANK  G`) and closes the list;
`LEFT` or `F` leaves without writing anything. On a VFO the choice stays until the channel changes; on a memory
channel it is temporary until **Memory In** stores it.

The list opens **on the VFO only**. It is put on the screen by the radio's own `STEP Frequency` function, which
is a VFO function: on a memory channel and on CALL the firmware does nothing with it, so the list does not
appear. Make the pick on the VFO and store it with **Memory In** (`docs/OWNER_TEST_B.md` item 14). A choice the radio cannot carry out yet - DMR with no DMR
ID, for instance - is still **written**: the route goes in, the badge is drawn as an outline, and a pop-up says
what is missing and in which menu item (`FRANK: set DMR ID (650)`). What is refused is the transmission: a PTT
in that state is stopped by the gate, with the same message, and nothing is keyed.

The list's title is read from the last 256 bytes of the patch's code space (`docs/OWNER_TEST_B.md` item 3): it
reads `FRANK MODE` when the radio loaded all of it, and `TAIL NOT LOADED` when it did not.

### The menu: group 6, pages 65-69

`MENU` then the number, as for any stock item. Values are kept in the radio's own settings store, so they survive
a power cycle, Menu 800 / 810 and a reflash.

| Item | Name | Editor | Range |
|---|---|---|---|
| 650 | DMR ID | text | 1-16777215 |
| 651 | DMR Talkgroup | text | 1-16777215, a leading `P` makes it a private call |
| 652 | DMR Color Code | number | 0-15 |
| 653 | DMR Time Slot | number | 1-2 |
| 654 | Frank TX | list | Off / On - Off keeps every transmission stock D-STAR |
| 660 | P25 ID | text | 1-16777215 |
| 661 | P25 NAC | text | 3 hexadecimal digits |
| 662 | P25 Talkgroup | text | 1-65535 |
| 670 | NXDN ID | text | 1-65535 |
| 671 | NXDN RAN | number | 0-63 |
| 672 | NXDN Talkgroup | text | 1-65535 |
| 680 | YSF DG-ID | number | 0-99 |
| 690 | M17 CAN | number | 0-15 |
| 691 | M17 Destination | text | call sign, 8 characters |

The text editor is Kenwood's own, and it is worth knowing its habits before typing an eight-digit ID into it:

* **`Clear` is a long press of `[A/B]`** (the `Back` and `Clear` words on the bottom line are long presses, not
  keys of their own). After it the field is empty and the cursor is on the first cell.
* A key **inserts** its character where the cursor is and pushes the rest right; the cursor does not move on by
  itself. `LEFT` and `RIGHT` move it.
* Pressing the same key again steps through that key's characters: `F` is four presses of `3`, the `P` that
  makes a talkgroup a private call is two presses of `7`.
* `ENT` stores the value and closes the editor; `MENU` does not close it. A value out of range is refused in
  silence and the old one stays.

### The badge

Band A's mode tag (`DV` / `DR`) is replaced by a badge in Frank's own colours while a Frank mode is decided.
The letters are the size of the radio's own `PTT` box text - eight rows tall with 2-px strokes, on the same
rows as that box - so the badge reads at arm's length (owner, 2026-12-11). Three of them fill the pill, and
the pill cannot grow, so three modes are drawn short:

| Mode | DMR | P25 | NXDN | YSF | M17 | D-STAR | Frank (Auto) |
|---|---|---|---|---|---|---|---|
| Drawn | `DMR` | `P25` | `NXD` | `YSF` | `M17` | `DST` | `FRK` |

The pill is the stock mode-tag element exactly - 24 x 12 pixels at (52, 20) - and that is a measurement, not a
preference. A wider badge was built first and did not hold: after the element draw the module's H1 hook sits
in, the firmware's tag dispatcher (0xC00788D2) blits the whole tag row again, out past x = 76, and black came
back over everything beyond the element within the same repaint. A gdb watchpoint on the pixel at (76, 25)
caught that blit in the act on 2026-12-11. Widening the badge therefore means hooking the dispatcher, which is
a proposal in `docs/PLAN.md`, not a mask change.
**Filled** means that is what the next PTT would send;
**outline** means receive only - the RX-only image, Frank TX off, or a required id missing. While the stock
firmware blinks its FM-detect warning, the warning wins: the badge is painted only where the firmware would have
drawn `DV` or `DR`, and the blink draws `FM` / `NFM` instead. That path cannot be raised in the emulator, so it
is item 13 on the owner's test list.

The badge is kept current by a hook that runs every 100 ms, and the rule it follows is worth stating because
it was wrong once: it decides nothing while band A's tag is off the screen, and it asks for a redraw whenever
what is drawn disagrees with what is decided - not only when the decision changes. Deciding with the tag
hidden loses the redraw for good, which on 2026-12-11 left a blue `YSF` badge on a radio that had gone back to
Auto, for as long as it was left alone (`docs/LESSONS.md`).

### The screens, by name

Every screen named here was photographed in the emulator and is in the TH-D74 journey's image folder
(`docs/journey/img/`), so a question about what something looks like has an answer that is not a description:

| What | File |
|---|---|
| the mode list, one screen per row | `ch36_sheet_t7_list.png` |
| group 6's page list with Frank's pages | `ch36_t8_menu600.png` |
| the Frank DMR page and its editors | `ch36_sheet_t8_editors.png` |
| each page's first item | `ch36_sheet_t8_first_items.png` |
| the badge, filled and outline | `ch36_r8b_k1_frnk_t11.png`, `ch36_r8b_k4_nxdn_outline_t11.png` |
| every badge the radio can draw | `ch36_sheet_r8b_badges.png` |
| a refused key-up, and a transmitted one | `ch36_t6_h13_plain_ptt_refused_r5.png`, `ch36_t3_dmr_tx_t3c9021_tx.png` |
| the warning line appearing and clearing | `ch36_sheet_t6_popup4.png` |
| Menu 800 / 810 round trip | `ch36_sheet_t1_backup.png` |
| five boots of the final image, four screens each | `ch36_sheet_t11_gates_boots.png` |

### Going back to stock

Kenwood's `TH-D74_V111_e.exe` puts the radio back; Menu 810 then restores a Menu 800 backup. One habit before
reflashing: leave the menu on a **stock** item (open any item below 650, or Menu 100, and close it). The radio
saves the menu position it was last on, and a position that only exists in Frank's tables means nothing to the
stock firmware. The patch already saves a stock item for this reason (part B, B14); the habit is the belt to that
brace. A radio that does start oddly after a reflash is cleared by a Full Reset (Menu 999).
