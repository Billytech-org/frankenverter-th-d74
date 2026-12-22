# Caller ID layer 3, step (a): what DV elements 42 and 43 are

Written 2026-12-18 for the owner's decision in step (b) (`docs/TODO.md` "APPROVED", item 1). It settles which
stock elements use the rect a caller flag would cover, **26 x 12 at (76, 20)**, on band A's DV screen, and shows
them on both Menu 906 backgrounds.

Answer first: **elements 42 and 43 are the DV Digital Squelch indicator (Menu 620).** Element 43 draws `DCS`
when Menu 620 is set to Code Squelch. Element 42 draws `CCS` when it is set to Callsign Squelch. With Menu 620 =
Off (the shipped default) neither is on, and the rect is blank background. No other stock element owns any pixel
of it in DV. One stock *screen* does: the received-call screen draws over it while it is up (§4).

The identification is not new. TH-D74 chapter m52 (2026-12-15,
`TH-D74/docs/journey/raw/m52_dv_squelch_elements.txt`) made it on the stock image, and
`docs/CALLERID_DISPLAY.md` §4 already records it. This session re-measured it on the **patched Frank image** in
**both background colours**, and closed two of m52's open items: Frank's own modes, and band B.

## 1. What the elements are (static, read from V1.11 seg0)

| Element | Image id (`0xC0132D5C + elem*2`) | Draws | Shown when | Set by |
|---|---|---|---|---|
| 43 (0x2B) | `0x13` (also analog element 19's DCS image) | `DCS` | Menu 620 = Code Squelch | `0xC005428E`, state 1 |
| 42 (0x2A) | `0x91` | `CCS` | Menu 620 = Callsign Squelch | `0xC005428E`, state 1 |
| — | — | nothing (43 forced off, which runs the erase) | Menu 620 = Off | `0xC005428E`, 43 state 3 |

* `0xC005428E(band)` is the only function in seg0 that posts element 0x2A or 0x2B, and it has three call sites
  (m52 §3.1). It reads the squelch byte `[0xC235D3C8 + band*20 + 0xC]`. 7 turns on 43, 8 turns on 42, and any
  other value forces 43 off. `0xC002F8B8` fills that byte from channel record `+0x0E & 3`: Off → 6, Code → 7,
  Callsign → 8.
* The two elements share the rect byte for byte, so the display handler's exclusion rule (`0xC0072CA0` step 1)
  clears one whenever the other is posted. At most one is ever on.
* The rect entry format is `u16 x, u16 y, u8 w, u8 h, u16 pad`. Note that w and h are bytes.

## 2. What else is in or next to (76..101, 20..31) in DV

I computed every element's rect from all three tables, both variants and both bands
(`tab + variant*0x370 + band*0x1B8 + elem*8`) and checked each against the box:

| Table | Band A elements overlapping the box | Neighbours on the same row (not overlapping) |
|---|---|---|
| `0xC0131DA8` (digital 4/5), variants 0 and 1 | **42, 43 only** | 7–16 mode tag (52,20,24,12), ending at x 75; 29–32 (102,20,12,12), starting at x 102 |
| `0xC0132488` (digital 6/7), variants 0 and 1 | **42, 43 only** | same |
| `0xC01316C8` (analog) | 17–28: the tone/CTCSS/DCS/cross-tone slot | same; not used in DV |

* **Frank's badge** (H1, `arm/patch/fv_badge.c`) is the mode-tag cell (52,20,24,12). It ends at x 75 and touches
  the box without overlapping it. `fv_badge_h1_c` intercepts only image ids 0x1F–0x24 (the TNC strip) and the
  DV/DR tag images. 0x91 and 0x13 pass straight through to `orig_badge_h1`, so **Frank draws nothing in the box
  today.**
* **Frank's CW line** uses elements 49–54 at (166,20,70,12). That is analog only and does not overlap.
* **S-meter, frequency, call-sign row:** not on the indicator row. Every DV screenshot below shows the box
  holding only background or DCS/CCS.
* **The received-call screen**, a stock overlay and not an element, covers the box. See §4.

## 3. Emulator measurements (patched image, both backgrounds)

**Setup:** `tests/emu/b_cid3a.py` on `build/emu/flash.b.bin` (2026-12-18 15:17, newer than `arm/patch/fv_badge.c`).
Band A was in DV with Frank on (route Auto, FRNK badge). For each background (Menu 906 Black, then White) the
script set Menu 620 to Off, Code and Callsign. It then picked a Frank mode (DMR) with Code Squelch on, and
finally ran band B. **Every row passed** (the run printed `b_cid3a: ALL PASS`).

The script read three things for each row: the element states (`0xC235A324 + band*0x6E + elem*2`), the squelch
byte (`0xC235D3C8 + band*20 + 0xC`) and the rect's framebuffer pixels.

| Row | sq byte | elem42 | elem43 | Rect background | Ink | Non-background px | Box shows |
|---|---|---|---|---|---|---|---|
| Black, DV, Off | 0x06 | 0 | 0 | 0x0000 | — | 0 | blank |
| Black, DV, Code | 0x07 | 0 | **0x0002** | 0x0000 | 0xF79E | 140 | `DCS` |
| Black, DV, Callsign | 0x08 | **0x0002** | 0 | 0x0000 | 0xF79E | 136 | `CCS` |
| Black, **Frank DMR**, Code | 0x07 | 0 | **0x0002** | 0x0000 | 0xF79E | 140 | `DCS` (next to the DMR badge) |
| Black, Auto, Off | 0x06 | 0 | 0 | 0x0000 | — | 0 | blank |
| White, DV, Off | 0x06 | 0 | 0 | 0xFFFF | — | 0 | blank |
| White, DV, Code | 0x07 | 0 | **0x0002** | 0xFFFF | 0x2104 | 140 | `DCS` |
| White, DV, Callsign | 0x08 | **0x0002** | 0 | 0xFFFF | 0x2104 | 136 | `CCS` |
| White, **Frank DMR**, Code | 0x07 | 0 | **0x0002** | 0xFFFF | 0x2104 | 140 | `DCS` (next to the DMR badge) |
| White, Auto, Off | 0x06 | 0 | 0 | 0xFFFF | — | 0 | blank |
| White, **band B** DV, Code | 0x07 | 0 | **0x0002** (band 1) | 0xFFFF | 0x2104 | 140 at **(76,78)** | `DCS` |
| White, band B DV, Off | 0x06 | 0 | 0 | 0xFFFF | — | 0 | blank |

What the table shows:

* **State 0x0002** means bits 1–2 = 1, which is "on". The band-hidden bit (bit 0) was never set on the main
  screen. "Hidden" in practice therefore means state 0 (Off), and in that state the box holds pure background.
* **The ink follows the background.** The stock images are palette-drawn: near-white 0xF79E on Black and
  near-black 0x2104 on White. A flag drawn by Frank must make the same choice. Hard-coded white ink would vanish
  on the owner's White screen, which is the CW-line fault of 2026-12-16 (`docs/LESSONS.md`).
* **Frank's modes take the same path (now measured, m52 had only inferred it).** With DMR picked, band A is still
  class 3 (DV), and Code Squelch lights element 43 exactly as plain DV does.
* **Band B (now measured):** its copy is band 1's element 43, at **(76, 78)** in this layout (variant 1). Code
  Squelch changed 140 pixels there and none at (76,119). Only one band can hold DV at a time, and Frank's badge
  is band A only.

### Screenshots (full screen, 480x360 = 2x LCD), in `TH-D74/docs/journey/img/`

`cid3a_black_dv_off.png`, `cid3a_black_dv_code.png`, `cid3a_black_dv_callsign.png`, `cid3a_black_dmr_code.png`,
`cid3a_black_dmr_auto_off.png`, `cid3a_white_dv_off.png`, `cid3a_white_dv_code.png`,
`cid3a_white_dv_callsign.png`, `cid3a_white_dmr_code.png`, `cid3a_white_dmr_auto_off.png`,
`cid3a_white_bandB_code.png`, `cid3a_white_bandB_off.png`, `cid3a_white_callscreen.png`,
`cid3a_menu620_select_type_list.png` (Menu 620 opens straight into Off / Code Squelch / Callsign Squelch),
`cid3a_menu620_page.png` (the Digital Squelch page: Select Type, Digital Code).

### 4x crops of the (76,20,26,12) rect, in `docs/journey/img/` (this repo)

Each crop is named after its screenshot with `_x4` added. The band B crops are of (76,78).
`cid3a_black_dv_off_x4.png` (blank), `cid3a_black_dv_code_x4.png` (DCS), `cid3a_black_dv_callsign_x4.png` (CCS),
`cid3a_black_dmr_code_x4.png` (DCS), `cid3a_black_dmr_auto_off_x4.png` (blank), `cid3a_white_dv_off_x4.png`
(blank), `cid3a_white_dv_code_x4.png` (DCS), `cid3a_white_dv_callsign_x4.png` (CCS), `cid3a_white_dmr_code_x4.png`
(DCS), `cid3a_white_dmr_auto_off_x4.png` (blank), `cid3a_white_bandB_code_x4.png` (DCS),
`cid3a_white_bandB_off_x4.png` (blank), `cid3a_white_callscreen_x4.png` (call-screen text, see §4).

## 4. The received-call screen covers the box: the case that matters most

A caller flag is wanted **during and just after a call**, and that is exactly when the stock call screen is up.

* **Measured on White** (`cid3a_white_callscreen.png`, `b_cid3a.py --call`, stock D-STAR stimulus
  `build/st/dstar_n0test.pcm`): 7 s wall after the call started, 286 of the box's 312 pixels changed. The call
  screen has a light-green 0xC78C background with black text, and its first line (`DIRECT`, the RPT field) runs
  through the box.
* **Black**, from the existing `ch35_t1_dmr_call_popup.png`: green 0x5A924A with a white `FRANK  G` line across
  the same box. The DMR call screen has the same layout.
* While the call screen was up, `[0xC235E2FC]` (display mode) read **0x00** and `[0xC235DB20]` (screen) read
  0x00. R8 §2.2 step 4 suppresses element draws only when the display mode is not 0 or 6, so that byte would
  **not** stop an element post, or the H1 draw it causes, from painting over the call screen.
* What does keep it safe today: band A's tag element 10 read state **0** throughout the call screen (three
  reads). `fv_badge_h4` posts only while `fv_badge_elem_shown()` reports the tag up. A flag that goes through
  the same H4/H1 path with the same "tag shown" condition therefore would not post over the call screen.
  **This is inferred from code plus three reads; it has not been tested with a flag build.**

## 5. Recommendation for the owner's decision (step b)

**May the flag cover elements 42/43? Yes, on conditions, and the conditions belong in code rather than in the
operator's memory:**

1. **Draw only while Menu 620 Digital Squelch = Off** (squelch byte not 7 or 8). When DCS or CCS is on, hand the
   draw to stock. Digital squelch is a mute, and this box is the only on-screen sign of it; a flag over `DCS` would
   show a caller the radio is refusing to unmute. One load and one compare. This is the m52 / `CALLERID_DISPLAY.md`
   §4 design, now confirmed on the patched image and for Frank's modes.
2. **Filter on the element id (42/43), not the image id.** Image 0x13 is also the analog DCS element 19 in the
   same rect.
3. **Choose ink from the background the erase left** (as the CW line does). Never hard-code white. Black and
   White are both shown above.
4. **Never post while the call screen is up.** Use the same `fv_badge_elem_shown()` gate as the badge. Add a gate
   row (flag build, received call, White background) that checks the call screen's text is still intact. That row
   is the one thing in this note that cannot be checked before a flag build exists.
5. Band A only, like the badge. Band B's copy at (76,78) is left alone.

The owner's radio runs White with Digital Squelch almost certainly Off, so under these conditions the flag would
show on his screen nearly all of the time. That is the case `cid3a_white_dv_off.png` shows.

## 6. Not determined

* What "CCS" abbreviates. The pixels are certain; no three-letter string exists in seg0 (m52 §5).
* Whether the flag gate holds with a real flag build (§4, item 4). This is inference until a flag build runs the
  call-screen row.
* Layouts 6/7 (table `0xC0132488`) were checked statically only. Both runs used the default two-VFO layout.
* Band B with a Frank mode was not exercised. Only band A carries Frank's badge.

Nothing was built or flashed, and the radio, the hotspot and the updaters were not touched. One TH-D74 QEMU at a
time was started and stopped by `bemu` (pids 4844, 6125, 6851, 7228), and the IC-705 instances were never touched.


## Owner decision (2026-12-18)

**Yes — the flag may be drawn in the box only while Menu 620 (Digital Squelch) is Off.** With Code or Callsign squelch on,
the stock `DCS`/`CCS` marker is drawn and no flag appears. Never drawn while the stock received-call screen is up. Ink
chosen from the background (Menu 906 Black or White). Filter on element id (42/43), not image id.
