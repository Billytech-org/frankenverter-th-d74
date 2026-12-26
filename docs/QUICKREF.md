---
title: "FrankenVerter — Quick Reference"
subtitle: "TH-D74 · Frank Mode · rev 2026-12-20 · image WX"
---

# FrankenVerter quick reference · TH-D74

**Full manual: `docs/MANUAL.md`** (it has the screenshots). **Print this side and keep it with the radio.**
**On the radio:** the `WX` image (2026-12-20). **[flashed]** = in that image, not yet tried on the radio.

## If it will not transmit, check these four, in order

1. **Menu 610 `My Callsign` is set.** Blank = silent refusal in **every** mode; a Full Reset blanks it and
   leaves everything else looking fine.
2. **Menu 654 `Frank TX` = `On`.**  3. **The badge is filled, not outlined** (outlined = will not key).
4. **The mode has its numbers** — DMR 650 + 651, NXDN 670 + 672, P25 662. YSF and M17 need only 610.

## Picking a mode

| Action | Keys |
|---|---|
| Step through modes | **[MODE]** — `FM → DR → Auto (D-STAR) → DMR → P25 → NXDN → YSF → M17 → FM` |
| Jump to a mode | **F + [\*MHz]** → `FRANK MODE`, first six rows |
| Jump to a **destination** | the same list, scrolled past `M17` — sets mode **and** destination in one press |
| Your **favourites** (`*` rows, under the modes) | `fvfav.py COM3 add DMR 3101 --label Alabama` · `list` · `remove N` — in force at the next open **[flashed]** |
| Free band A when it says *DV is on band B* | one **[MODE]** press on band B |

**Badges:** `DMR` `P25` `NXD` `YSF` `M17` = will key · `DST` = answers a heard D-STAR call · `FRK` = Frank on,
key-up goes out as D-STAR · *outlined* = **will not transmit**.
**Right of the badge:** the last caller's **country** (flag, or two letters such as `GB`) for ~10 s after the call:
DMR/P25 from the id **[flashed]**, YSF/M17 from the call-sign prefix (`DL/N0CALL` = DE, `/MM` = none) **[built]**.
It shows only while Menu 620 Digital Squelch is Off; `DCS`/`CCS` there means 620 is on.
**Call screen:** a DMR/P25 caller in the US id block (3100000–3179999) shows as a **call sign** (`N0CALL  /DMR`),
from a list built into the image; any other id shows its number. **[flashed]** NXDN callers in RadioID's NXDN list
(its own 16-bit numbering, worldwide) show their call sign too, with their country from that list. **[built]**
YSF/M17 show the call sign they carry. Personal use only (RadioID's terms): do not share an image with these lists in it.

## The destination list — **F + [\*MHz]**, below the six modes

Six rows visible, scrollbar on the right: 6 modes, up to 8 **favourites** (`*BM 3101 Alabama`), 112 built-in rows.
The cursor opens on **the destination already in use** (a favourite first). One press sets the mode *and* writes its
destination; IDs, colour code, slot, NAC, RAN, CAN untouched. `[…]` headings are labels: ENT does nothing.
**Memory In keeps the pick [built]:** UR = `TG3100` / `3199999` (7-digit group) / `P3199999` / M17 call (`CQCQCQ` for YSF
or a blank TG); a stored channel's own UR + RPT1 win at PTT, menus 651–691 do not change it. On the VFO a menu edit
re-runs the pick. A fresh pick beats a heard call until a channel step; a memory channel always transmits as stored.
Up to `PFX_SPLASH` a front-panel channel keeps the codes, not the TG. DMR codeplugs: wizard step 7, `docs/DMR_CHANNELS_QUICKREF.md`.
**The first word is the network [built]:** `BM` = BrandMeister DMR talkgroup · `YSF<n>` = YSF reflector via DG-ID n ·
`WX` = Wires-X command (flashed `WX` image: `DMR …` rows, `[DMR …]` headings, `YSF0 XX-Alabama Link`).

| Rows | Sets |
|---|---|
| `[YSF by DG-ID]` `YSF0 Wires-X room` (unlinked until a CONNECT) · `YSF1 Alabama Link` (**the XX-Alabama Link reflector**) · `YSF2 US-AMERICA` · `YSF3 US-North Ameri` · `YSF9 Parrot (local)` | Menu 680 |
| `[Wires-X]` **[flashed]** `Status: …` (**[built]**; flashed `WX ?`) · `WX Disconnect` · `WX>00001 Parrot` · `>02034` · `>00112` · `>10200` | arms a command: YSF, 680 = 0 |
| `BM <tg> <name>`, 86 BrandMeister TGs in five groups: `[BM World]` 9 · 91 · 93 · 913 · Parrot 9990 — `[BM USA]` 3100 · TAC 310–319 · 9911 · 31000 · POTA 3181 · 3199 — `[BM Alabama]` 3101 · 3101x — `[BM Regions]` 3169 · 3172–3177 — `[BM States]` 3101–3156 | Menu 651 |
| `P25` · P25 Parrot 10100 · North America 10200 · Worldwide 10300 | Menu 662 |
| `NXDN` · North America 10200 · Worldwide 65000 | Menu 672 |
| `M17` · Broadcast `ALL` · `M17-ALL` · `M17-M17` | Menu 691 |

Test on a **parrot** first: `YSF9`, `BM 9990 Parrot`, `P25 P25 Parrot` (10100).

**On P25, pause a beat before you let go of the PTT.** A P25 call ends on its last whole 180 ms voice unit, so
up to 0.16 s of the very end is not sent; the radio then holds the transmitter up to 0.65 s for the end of the
call. Result on the air: **10 of 10** clean ends (was 0 of 6).

**DMR heard mid-call:** tuning in after a DMR call has started picks up the rest of the call at the full rate
(proven on the air 2026-12-18; before, about five syllables in six were missing).

**Wires-X** **[flashed]** — the hotspot is set up (option A, 2026-12-20; YSFGateway starts unlinked); on the air the
hotspot acted on every command. Pick a `WX` row → `WX armed: press PTT` → **press PTT ~0.5 s** (not under 0.45 s) →
the command goes instead of voice → answer ~1 s later as a pop-up (`WX 02034 XX-ALABAMA`) and in the status row
(`Status: XX-ALABAMA`). **[built]** The radio returns to receive by itself ~1.1 s after the key-up, PTT held or not
(the flashed image stays keyed while PTT is held, and then misses the answer: `WX no answer`). Refused for
**4 min after a YSF over on DG-ID ≠ 0** (`WX wait 4m`) and for 5 s after an unanswered command. Favourite room:
`fvfav.py COM3 add WX 21080`.

The list is generated from the hotspot's own config by `tools/frankdest.py` — change the hotspot and the
radio is stale until a new image is built. **YSF voice has these five DG-IDs and no others** (0 = Wires-X). Full detail:
`docs/DESTINATIONS.md`.

## The menus — group 6 `Digital`, pages 65–69

| No. | Setting | Range | Default |
|---|---|---|---|
| **650** | DMR ID | 1–16777215 | blank |
| **651** | DMR Talkgroup | 1–16777215, `P`+digits = private | blank |
| 652 | DMR Color Code | 0–15 | 1 |
| 653 | DMR Time Slot | 1–2 | 2 |
| **654** | **Frank TX** (all modes) | Off / On | On |
| **655** | **TX Freq Trim** (all modes) — **no effect on the air on this radio; leave blank** | −1500…1500 Hz, blank = none | blank |
| **656** | **QSO Log** (all modes) | Off / On | **On** |
| 660 | P25 ID | 1–16777215, blank = 650 | blank |
| 661 | P25 NAC | 000–FFF hex | 293 |
| **662** | P25 Talkgroup | 1–65535 | blank |
| **670** | NXDN ID | 1–65535, **no fallback** | blank |
| 671 | NXDN RAN | 0–63 | 1 |
| **672** | NXDN Talkgroup | 1–65535 | blank |
| 680 | YSF DG-ID | 0–99 | 0 |
| 690 | M17 CAN | 0–15 | 0 |
| 691 | M17 Destination | 8 chars, `ALL` = broadcast | ALL |
| *610* | *My Callsign (stock)* | *call sign* | *— required* |

650 also serves as the P25 id when 660 is blank. **NXDN never falls back** — set 670 yourself.

## Hotspot: where a YSF call goes

**The DG-ID on the radio (Menu 680 / the `YSF` rows) decides it.** MMDVMHost hands YSF to `dgidgateway` (4200).
Layout since 2026-12-20 (`docs/YSF_ROUTING.md`, `docs/WIRESX.md` option A):

| DG-ID | Goes to | Changed by |
|---|---|---|
| **0** | `ysfgateway` (127.0.0.1:42025), **unlinked** until a Wires-X CONNECT | the `[Wires-X]` rows |
| 1 | XX-Alabama Link | fixed (`/etc/dgidgateway`) |
| 2 | US-AMERICA | fixed |
| 3 | US-North America | fixed |
| 9 | Parrot (`ysfparrot`, 42012) — echo test | fixed |

**Do not save the YSF section in the WPSD dashboard** — it rewrites `/etc/dgidgateway` / `/etc/ysfgateway` and can
undo this layout. Backups: `/home/pi-star/frank-backups/*.before_wiresx_20261220`.
**YSF voice never carries WiresX** — the radio changes reflector/talkgroup through Menu 680 with DGIdGateway, or
with a `[Wires-X]` row on DG-ID 0 (`docs/WIRESX.md`); the rest is set on the hotspot
(`docs/YSF_ROUTING.md`). **Before keying BrandMeister:** your
own `Id` and `Password`, not the defaults; the dashboard's last-heard must show **your** call.

## CAT, over USB

`FK` + `A` arm · `T` key · `K` keep-alive · `R` release · `Z` disarm · `S` status · `D` debug · `W` watchdog ·
**`C` CW receive** · **`L` the CW line on the screen** · **`Q` contact log** (`FK Q<nn>` one record) ·
**`G`/`P` the settings store**, 32 bytes read and one byte compare-and-swapped. Arm-then-key, with a ceiling
and a dead-man timer; no unrestricted remote PTT. `fkcat.py COM3 cw` the decoder · `fvlog.py COM3 --adif
x.adi` the log as ADIF · `fvmenu.py COM3 get|set|dump` the menus over USB (`docs/USBMENU.md`).

## Install wizard — **[radio]**, guide with every screen: `docs/INSTALL_GUIDE.md`

**billytech.org/ham/kenwood/th-d74/frank/** · your install, your risk: waiver 4, no support owed.

| Step | Do | Watch for |
|---|---|---|
| 1 Details | call sign, DMR id, NXDN id (its own number), slot 2, CC, favourites; RadioID files | a red line = fix it |
| 2 Back up | `[MENU] 8 0 0` (saves at once) → *completed* `[A/B]`; copy `SETTINGS/DATA/*.d74`, pick it | Patch stays off without it |
| 3 Patch | 4 waivers (4 = your install, your risk), your `TH-D74_V111_e.exe` → run the patched updater on Windows | **no TX until step 6** |
| 4 Full Reset | `[MENU] 9 9 9` ↓↓ (Full, not Partial) `ENT` → *Are you sure?* short `[A/B]` | 610 blank, 906 back to Black |
| 5 Restore | `[MENU] 8 1 0` pick file `ENT` → *restart now* `[A/B]` | 610 and White come back |
| 6 Settings | **Write over USB** (Chrome/Edge, main screen): plan old → new, tick, write; or settings file + `[MENU] 810` | stopped: write again, or 810 the backup |
| 7 Channels | optional: CPS CSV files (Anytone, OpenGD77, CHIRP) → tick, order, group → `.d74` → `[MENU] 810`; or **Write over USB** (Chrome/Edge: read, plan, tick, write, read back; proven on a radio 2026-12-24); power-cycle | 500-999 + used group names only; FM unticked; 810 skips group names (USB writes them); Stop: write again; Undo while open |
| 8 Hotspot | print the sheet; same CC / NAC / RAN; offsets start at 0, then sweep `RXOffset` | `docs/FREQ_OFFSET.md` |
| 9 Check | **Connect and read**: PASS / FAIL per value | |

**Way back:** `[MENU] 810` the step-2 backup; or power on holding **PTT + 1**, run Kenwood's stock updater, steps 4-5.

## Known behaviour, not faults

| Symptom | Cause |
|---|---|
| Key-up does nothing, no error | Menu 610 blank |
| Hotspot shows your call, reflector silent | DG-ID ≠ 0 on a plain reflector path |
| Hotspot hears nothing at all | `SelfOnly=1` — a silent reject |
| DMR / P25 / NXDN much worse than YSF, high BER | the radio's frequency error (TCXO). Hotspot: sweep `RXOffset` from 0 in DMR (`docs/FREQ_OFFSET.md` §3); every radio has its own number, never copy one. Repeater: cannot be offset; over ~1 ppm needs the TCXO adjustment |
| M17 never reaches the network | Hotspot modem firmware predates M17 |
| YSF on DG-ID 0 goes nowhere | Since 2026-12-20 DG-ID 0 is the Wires-X room, unlinked until a CONNECT. Use `YSF1` for Alabama Link |
| Wires-X: `WX no answer` though the hotspot acted | the flashed image: PTT still held when the answer came. Tap PTT and let go; fixed **[built]** |
| Menu 655 TX Freq Trim changes nothing | Measured: it has no effect on the air on this radio. Leave it blank. The real fix is the TCXO adjustment (`docs/FREQ_OFFSET.md` §8) |
| A key-up sends one frame and stops (rare, ~1 in 18) | Not off frequency (SDR-checked 2026-12-20). Cause unknown; key again |
| Band A refuses DV | Band B holds DV or DR. Stock rule, one mode per radio |

## CW on band B — **receive runs on the radio**

Stock: page 17 `<CW>` = **170** Pitch Frequency (800 Hz, 100 Hz steps) and **171** Reverse; band B hears CW
five [MODE] presses from FM, and the radio **cannot send** it.

**Decoder** (`mkupdaters.sh --cwrx`): band B **CW first, then the frequency** · **volume well up** · **Menu 170**
sets the decoder's pitch · `fkcat.py COM3 cw`. **Read the counters in this order** — a decode that lost audio
comes back confident and wrong: `windows` **advancing** (else the detector is not running) → `lost` **0** (else
nothing is trustworthy) → `stuck` **0** (`-` = radio older than the counter) → `margin` positive *and moving* →
the text, last.

**A frozen line with `key` stuck `DOWN` is the latch**, not a strong signal: the floor only tracks while the
tone is absent, so a mark that never ends holds the slice below its own level for ever. The watchdog clears it
after **2 s** and counts it in `stuck`; builds before 2026-12-16 stay latched until a power cycle. Squelch up,
or less volume, either way.

**Garbled on a dead-quiet channel** (`E E E E` for a clear call): the rounding fault, fixed 2026-12-25 by a
power floor of 1.0 in the detector (MANUAL §11.4). Builds up to `MEMCH_SPLASH` have it.

**FM cannot work** (~84 blocks/s of 2,000 on that path). **On screen:** 11 chars at the right of the band's
indicator line — the TNC's strip, so APRS/KISS on (`F`+`[5]`) takes it back until switched off. Transmit
**[source]**: 5–40 WPM, MCW on FM or carrier shift, per-element keying impossible (carrier 100 ms, dit 60 ms) —
**not built, it needs ~1,200 bytes and the CW build has 209 free.** The 4 ms filter is **31.5 dB down only
600 Hz off**. `docs/CW.md`.

## Contact log — **Menu 656** (record) + **Menu 180** (card)

Every contact in every mode, CW included: time, mode, caller id and call, talkgroup, frames, losses and the
**S meter**. **128 records, a ring**, and **written to the microSD card** as the radio's own
`KENWOOD/TH-D74/QSO_LOG/*.tsv` — the stock 24 columns, real mode in **Mode**. **656** = record at all, **180**
= keep the file; neither erases what is held, and `fvlog.py COM3` says what reached the card. **CW needs band
B in CW.** No TX line of ours: the radio writes one and Frank **corrects** it (mode, Caller, Called, RPT1/2).
**RF Power is empty on our lines on purpose** — it describes a transmission. `fvlog.py --adif mylog.adi`;
**no date** with the clock unset. `docs/LOGGING.md`.

## Boot splash — **[built]**

`mkupdaters.sh --cwrx --splash splash.png` (240 × 180, 256-colour PNG, ≤ 31,744 B, no `#FF00FF`) → **`IMAGE-OK`**.
**Way back:** flash any updater built without `--splash`: Kenwood's splash returns. `docs/BOOTLOGO.md` §7.

**Sky Command** (only in updaters patched with that option, experimental): Menus 657–659 → its own quick reference.

## Reference numbers

ARM patch **~446 KB of 1,122,048 (~40 %, mostly the call-sign table)** · DSP **1,081 B free** in FVDDR (image WX;
plain build 3,861), ~80 % idle · PTT release hold up to 0.65 s · audio 24 samples / 0.5 ms @ 48 kHz · ~3 ppm low TX and RX · V1.11 ·
settings `0x00FF0` v**1** (flags `+3`: 0 RX, 1 TX, 2 QSO log), extension `0x00FA0`, favourites `0x00F00` · log **128 records**.

**Digital modes are band A only**; band B and band A in FM/AM/SSB/CW are stock, except that the CW decoder
reads band B. Stock D-STAR including reflector linking is untouched; Menu 654 `Off` = every key-up stock.
