# Extra DSP memory: are OpenD74's three "free" regions free in our V1.11 image?

2026-12-21. Emulator and static analysis only: no updater was started and the radio was not touched. Facts about
OpenD74 come from its public repository (docs/AMBE_PRIOR_ART.md, "OpenD74 in detail"). None of its code was used.

| | Region | Size | OpenD74's claim |
|---|---|---|---|
| **R1** | L2 SRAM `0x11834000-0x1183FFFF` | 48 KiB | all 256 KiB of L2 is SRAM; the highest stock L2 reference is `0x11833953` |
| **R2** | DDR `0xC20A0000-0xC20C7FFF` | 160 KiB | 0 ARM and 0 DSP references; contents survived hours of use (OpenD74 uses `0xC20B0000-0xC20BFFFF` for bss and stacks, and keeps `0xC20A0000-0xC20AFFFF` as a canary) |
| **R3** | shared RAM `0x80001138-0x80001EFF` | 3.5 KiB | free |

## Verdict

| | Verdict | Why |
|---|---|---|
| **R1** | **Usable for code, constants and data** | It is inside the L2 piece the ARM copies from flash at every power-on and reset, and the stock bytes there are all zero. No stock reference reaches it, statically or at run time. |
| **R2** | **Usable only for zero-initialised data (bss, stacks)**, and the module must zero it itself | Nothing references it, and nothing loads or clears it. After a random-RAM power-on it still held the power-on noise byte for byte. Code or constants placed here would be garbage. |
| **R3** | **Usable for code, constants and data**, with less margin than R1 | It is loaded from flash and zero in the image, and it had no access in any run. But it is ARM-visible shared RAM, right above band B's block, which ends at `0x80001137`. |

Our module uses none of the three today. `build/hook/fv_hook.map` (2026-12-20): FVDDR `0xC2025AA0` +0x7A2E0 has
0xF15 bytes unused, FVSTAT `0xC209FD80`, FVPUB `0xC209FF00`, and 0x20-byte stubs at `0x118077E0`, `0x11815120`,
`0x1181FB60`, `0x1181FC60` and `0x8000BE80`, plus 4-byte table words at `0x8000D0FC`/`D108`/`D180`/`D27C`.

## 1. Static, DSP side

All of it comes from `firmware/segments_v111/seg2_DATA_00E0_00e00000.bin` and `emu/build/dsp/dsp.dis` (dis6x on
`tools/dsp_elf.py`'s ELF).

**Stock bytes.** The loader's pieces: seg2 0x00000-0x3FFFF goes to L2, 0x40000-0x5FFFF to shared RAM, and
0x60000-0xFFFFF to DDR `0xC2000000-0xC209FFFF`.
* R1 (seg2 offset 0x34000-0x3FFFF): **0 non-zero bytes**. The last non-zero L2 byte is **`0x11833953`**, which matches
  OpenD74. Above it is one zero run, `0x11833954-0x1183FFFF` (0xC6AC bytes). The structure that ends there is a
  float constant table, `0x118338C0-0x11833953`. Its last word, `0x40135D8D`, is ln 10 = 2.3026f, and the code loads
  it through the MVK pair `0x11833930`.
* R3 (seg2 offset 0x41138-0x41EFF): **0 non-zero bytes**. Shared RAM holds non-zero data only at
  `0x80002000-0x80006D1D`, `0x8000A620-0x8000C1AD`, `0x8000CA68-0x8000D3F7` and the version string at `0x8001FFF0`.
* R2 is **outside** the image. The DDR piece ends at `0xC209FFFF`.

**Address forming.** There are 2329 MVK(L)/MVKH pairs (same register, at most 0x40 apart), with 1403 distinct
targets:
* None is in R1, R2 or R3.
* The highest L2 target is `0x11833930`.
* The highest pair targets from code ranges above `0x11833000` are the boot stack (`0x11833334`), DP (`0x11833808`)
  and the float table (`0x118338C0`, `0x118338F8`, `0x11833930`).
* The six MVKH 0x1183 with no partner pair all have low halves below 0x4000 (for example `0x11831860` at
  `0x11809AC8`).
* The DDR targets above the image, `0xC2AEAC50` (`0x1180F27C`, …) and `0xC2C80000` (`0x11819A14`), are float
  constants (-87.34f, -100.0f) fed to MPYSP and CMPGTSP. They are not addresses.

**DP-relative (B14) data.** The entry code sets B14 = `0x11833808` and B15 = `0x11833334`. A 15-bit scaled offset
from B14 can reach all of R1, so this needed its own scan.
* Of 700 B14-relative loads, stores and ADDAs in the listing, 371 resolve into R1. Every one of them sits at a PC
  inside data that dis6x decoded as instructions:
  * the 16-bit tables at `0x8000CBF8-0x8000CF14`;
  * the `.word`/NOP island at `0x1181C488-0x1181C4E4`;
  * the zero/constant area `0x1182F000+`;
  * DDR `0xC2020000+`.
* Restricted to the code ranges (L2 < `0x1181FEB6`, shared `0x80002000-0x80006D1D` and `0x8000A620-0x8000C1AD`, DDR
  < `0xC2020000`), 195 B14 references remain. The highest real target is **`0x118338B0`**. The only four above
  `0x11833953` are in that `0x1181C4xx` data island.

**Aligned data words.** All three segment pieces were scanned for 32-bit words pointing into R1, R2 or R3. There
were 26 hits: 18 of `0xC20Cxxxx` and 8 of `0x800011xx`-`0x80001Exx`. Every one decodes as an instruction in the
listing (`[A0] LDHU *+A3[0]`, `[A1] B.S1 …`, and so on), so none is a pointer. No base+size pair in the data covers R1.

**C start-up.** The COFF copy table at `0xC2023940` (83 records, ending at `0xC2024660`) writes L2
`0x11827358-0x118338BC` and shared RAM `0x800095E8-0x80009610`. Nothing goes to R1, R2 or R3.

**L2 configuration.** `0x11811CF2` stores the word at `0x118321D4` into L2CFG (`0x01840000`). The image holds 0 there
and no copy-table record covers it, so L2CFG.MODE = 0: no L2 cache, and all 256 KiB is SRAM. This agrees with
chapter 15 and chapter 31. The other two code sites using `0x0184xxxx` are the MAR loop at `0x11819FA0`
(`0x01848000+`) and the idle loop's `0x01845040` (L1D write-back). Neither changes cache sizes. The emulator
cannot read L2CFG itself (it is DSP-internal), so the evidence is static.

## 2. Static, ARM side (seg0, base `0xC0000000`)

* **DDR map.**
  * The MMU table is built by `0xC00E7DC0` at `0xC3E00000`. It maps `0xC0000000-0xC3BFFFFF` as 1 MiB
    write-through sections. R2 sits in an ordinary section: the MMU neither reserves nor guards it.
  * Copies: FIRMWARE goes to `0xC0000000` (≥ 0x280000), IMAGE to `0xC0400000`, the DSP to `0xC2000000` (0xA0000)
    and FONT to `0xC2700000`.
  * Fixed-buffer table `0xC001C3A8` (used by `0xC001C374`): `0xC0C00000-0xC0C50000`, `0xC3900000-0xC3C00000`,
    `0xC1F00000-0xC2000000`, `0xC1B00000-0xC1E00000`. None overlaps R2.
  * The APRS rings are at `0xC3D40000` (chapter 38).
* **Literals.**
  * No word in seg0 has a value in `0xC20A0000-0xC21FFFFF`, apart from one Thumb instruction pair
    (`0xC2098E52` at `0xC00FDD74`, below R2 anyway).
  * Among values loaded by a pc-relative `ldr`, the **lowest `0xC2xxxxxx` is `0xC2200000`**. It is the base of the
    ARM's RW/ZI data, used as `0xC2200000 + offset` (e.g. `0xC010B9CE`). Everything below it in `0xC2000000+` is a
    Thumb `bl` or `mov`/`stmia` pair, not a pointer.
  * So there is a 1.375 MiB gap, `0xC20A0000-0xC21FFFFF`, between the DSP window and the ARM's data, and R2 lies
    inside it.
* **Shared RAM.**
  * The ARM literals in band B's block go up to `0x80001134` (a 4-byte field, ending at `0x80001137`). Band A's go
    up to `0x80000D34`. The next ARM literal above `0x80001137` is `0x80007F8A`.
  * The DSP's MVK pairs near R3 also stop at `0x80001134`. The next one is `0x80002000`.
  * So R3 starts on the first byte after the last field of band B's block.

## 3. Dynamic, emulator

**Harness.** A one-off script built on `tests/emu/bemu.Radio`, with the C674x simulator on. It is not in the repo;
the method is given here so it can be rebuilt. One QEMU ran at a time, gdb was on port 1275, and only PIDs this run
started were stopped.
* **DSP accesses**: `qom-set /machine/dsp watch ADDR+LEN`, armed about 0.1 s after the power key (it retries until
  the DSP runs). One region per run. A watch line counts as a hit only if its `(pc, block) pairs` count is not zero
  (the A-T11 lesson).
* **ARM accesses**: a gdb batch session on `-S` with hardware access watchpoints,
  `awatch *(unsigned char (*)[LEN])ADDR`. gdb reports each as "Hardware access (read/write) watchpoint". The watch
  covers R2 from reset. R1 and R3 are watched from the moment the DSP loader returns (hbreak at `0xC00A69A4`),
  because the loader's memcpy writes both by design.
  * Raw `maint packet Z4,…` does **not** work: gdb resumes silently on a watchpoint it does not own, and the ARM
    crawled through the loader.
* **Canaries**: 45 s after the power key, R1, R2 and R3 were filled with the address-keyed word
  `addr ^ 0x5A5AA5A5`, written with `qom-set /machine/dsp poke` and read back with `pmemsave`. After the scenarios
  each region was saved again and compared byte by byte.
* **Scenarios, in order**:
  1. FM receive, 8 s of speech with the squelch open.
  2. FM transmit, 6 s with the mic.
  3. Menus 180 and 906.
  4. APRS: `N0CALL` poked into the settings mirror `0xC0C01200`, `F`+`LIST` on (screen: `APRS 12`), a generated
     AX.25 packet received (DSP→ARM type 3 0x91 logged), `BCN`, then APRS off.
  5. MODE to DV: a 20 s D-STAR call received and an 8 s D-STAR transmission.
  6. With `--frank`, on the module image: Frank settings poked, MODE to DMR (badge `DMR`), `DMR_air.pcm` received for
     20 s, an 8 s DMR transmission (TX meter and caller flag on screen), then MODE to YSF, `YSF_air.pcm` for 15 s and
     a 6 s YSF transmission.
* **Positive controls**, so that a zero means something:
  * ARM: run `armctl`, with R3 watched from reset, caught the loader's memcpy `stm` at `pc=0xC001ACF6
    lr=0xC0010611`. That is the same site chapter 38 found.
  * DSP L2: the watch on DP `0x11833808`+0x200 reported 8 pairs a second.
  * DSP shared RAM: the watch on the band blocks `0x80000C00`+0x538 reported 4 pairs a second.
  * DSP DDR: run `ctl_ddr`, watching `0xC2000000`+0xA0000 during a stock D-STAR call, reported 116, 595 and 552
    pairs a second (e.g. `store +1a360 at pc c2014c24`). The short end-of-run DDR control, `0xC2020000`+0x5A90 at
    idle, saw nothing, because that area is not touched at idle. It proves nothing either way.

**Images**:
* stock: `TH-D74/emu/build/flash.k.bin`, and `flash.k.call.bin`, which has a callsign so that D-STAR TX is
  accepted. `flash.k.bin` refuses with "My Callsign is Not registered", so its runs had no DV TX.
* module: `build/emu/flash.b.bin` (2026-12-20 17:07).

| Run | Image | DSP watch | Watch reports (≈ DSP s) | Non-zero | ARM hits (R1+R2+R3) | Canary changes R1/R2/R3 |
|---|---|---|---|---|---|---|
| stock_R1 | k | R1 | 175 | **0** | **0** | 0 / 0 / 0 |
| stock_R1c | k | R1 | 176 | **0** | **0** | 0 / 0 / 0 |
| stock_R1d | k.call | R1 | 178 | **0** | **0** | 0 / 0 / 0 |
| stock_R2 | k.call | R2 | 173 | **0** | **0** | 0 / 0 / 0 |
| stock_R3 | k.call | R3 | 174 | **0** | **0** | 0 / 0 / 0 |
| b_R1 | b + Frank DMR/YSF | R1 | 165 | **0** | **0** | 0 / 0 / 0 |
| b_R2 | b + Frank DMR/YSF | R2 | 171 | **0** | **0** | 0 / 0 / 0 |
| b_R3 | b + Frank DMR/YSF | R3 | 165 | **0** | **0** | 0 / 0 / 0 |
| b_R2rand | b + Frank, `THD74_RANDRAM=0x5EED00D5` | R2 | 166 | **0** | **0** | 0 / 0 / 0 |

Every run ended with the DSP alive (`Ds1.07.00R00` at `0x8001FFF0`) and the canaries intact.

**Power-on contents (the random-RAM angle).** In `b_R2rand` (seed `0x5EED00D5`, mailbox byte 0x4B, normal boot), the
three regions were saved after the 45 s boot and before the canaries:
* **R2 was byte-for-byte identical to the power-on noise** that `emu/randram_bytes.py 0x5EED00D5 0xC20A0000 0x28000`
  predicts: 163840 of 163840 bytes. Nothing, ARM or DSP, stock or module, wrote or cleared R2 during boot.
* **R1 and R3 were all zero**: the loader had copied the image's zeros over the noise.

This is the evidence behind both verdicts. R1 and R3 are defined at boot. R2 is not, and nothing else will define it.

## 4. What this does not cover

* **The GPS track log** was not exercised. The emulator has no GPS fix (chapter 38, section 10: the GPS speaks a
  non-NMEA protocol on UART2), so no track log, D-PRS auto TX or position beacon is possible here. The APRS beacon
  press ran without a position.
* **Not covered elsewhere**: Bluetooth, the voice recorder, Menu 800/810 card save and load, SWRST, warm reset,
  M17, P25 and NXDN (only DMR and YSF of the Frank modes ran), band B DV, and hours of use (each run is about 3 min
  of DSP time).
* **DSP accesses before the watch was armed** were not watched. That covers the DSP's first ~3-4 s (start-up and
  cinit). Statically, cinit does not write any of the regions. Dynamically, a non-zero write would have shown in the
  pre-canary snapshots (R1 and R3 zero, R2 equal to the noise). Reads in that window are not covered.
* **The ARM watch** covers ARM CPU accesses only. EDMA transfers programmed by the ARM would not trigger it, but the
  canary would catch an EDMA write.
* **Simulator limits**: no cache model and no boot program. The boot program could use DDR before the application
  starts. For R2 that does not matter, because the module must zero it at init anyway.

## 5. What an on-radio canary check still needs to confirm

1. **R2.** At `fv_init`, zero the bss/stack area. Fill a reserved canary block, for example OpenD74's choice of
   `0xC20A0000-0xC20AFFFF`, with an address-keyed pattern. Count mismatches about once a second and publish the
   count in `fv_stat` so `FK` can read it.
   * Run hours of normal use: FM, APRS with GPS on (the one path the emulator cannot run), the GPS log, Bluetooth,
     card save and load, the recorder.
   * Require 0 mismatches across power cycles and a software reset.
2. **R1.** Before putting code there, ship a build that places a known constant block in R1. Check it with a
   checksum in `fv_stat` (it must equal the flash bytes after every power-on), plus a zero-canary over the rest of
   R1 read once a second.
   * Also read L2CFG (`0x01840000`) from the module once and publish it. It must be 0 on the real chip, since the
     emulator cannot show this.
3. **R3.** The same as R1. Watch band B traffic in particular (DV on band B, APRS on band B), because R3 begins on
   the byte after band B's block.
4. **The build tools must learn the new windows before anything is placed there.**
   * `fvseg.py` already refuses non-zero stock bytes, and R1 and R3 pass that test.
   * `fvupdater.py`'s `MODULE_WINDOW` covers only the DDR window, so R1 (seg2 0x34000-0x3FFFF) and R3 (seg2
     0x41138-0x41EFF) would have to be added.
   * R2 must never get load bytes: it is not in seg2 at all. Any `.text`, `.const` or `.cinit` placed there would
     be lost.
5. **Near data stays forbidden.** B14 belongs to the Kenwood program. R1 is within B14's reach, but the module must
   still address R1 with absolute MVKL/MVKH, as it does DDR now.
