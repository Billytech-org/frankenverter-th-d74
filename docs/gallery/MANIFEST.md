# Gallery — staged for the public page

Curated from the 3,379 screenshots in `TH-D74/docs/journey/img`, which exist because the owner's
standing rule is to document every step with screenshots of every screen touched.

`raw/` holds the originals at native size. `web/` holds them scaled for a page with **nearest-neighbour**
interpolation — a 240×180 LCD panel scaled smoothly turns to mush, so every scale is an integer multiple and
every pixel stays square. 240×180 → ×4, 480×360 → ×2, both landing on 960×720.

Every one of these is a real screenshot read out of the radio's framebuffer, on emulated or real hardware. None is
a mockup. Where a shot was taken with RAM poked to stand in for a condition that is hard to reach, the manifest
says so — the same honesty rule `docs/HEADERS.md` applies to measurements.

| # | File | Shows | Caption candidate |
|---|---|---|---|
| 01 | `01_five_modes_badges.png` | Contact sheet of the R8 mode badges across modes | **Five modes, one badge line.** The radio tells you which air interface it is actually using. |
| 02 | `02_dmr_call_received.png` | DMR call pop-up on the main screen | **DMR, decoded on the radio's own DSP.** No external hardware, no dongle. |
| 03 | `03_ysf_call_received.png` | YSF call received | **System Fusion.** The first mode Frank put on the air, and the one measured against a real FT2D. |
| 04 | `04_dmr_transmit.png` | Transmitting DMR | **It transmits too.** Riding the stock D-STAR transmitter, gated by Menu 654. |
| 05 | `05_route_from_ur_field.png` | A Frank route entered in the UR call field | **Routes you type.** The UR field picks mode and target. |
| 06 | `06_mode_badge_on_display.png` | Mode badge with band B in control | **Band B works too.** |
| 07 | `07_frank_on_band_b.png` | Frank active in DV on band B | **Either band.** |
| 08 | `08_dstar_unchanged.png` | A stock D-STAR call pop-up | **Stock D-STAR is untouched.** Every Kenwood feature still works. |
| 09 | `09_menu_610_mycall.png` | Menu 610 My Callsign | **Menu 610 must be set** — Frank rides the D-STAR transmitter, so a blank callsign silently refuses to key. |
| 10 | `10_survives_full_reset.png` | Main screen after a Full Reset | **The Frank block survives a Full Reset** — which is a trap, not a feature: the reset blanks Menu 610 while leaving Frank configured. |

## The manual's own screenshots (2026-12-16)

These are not gallery candidates - they are figures inside `docs/MANUAL.md` and are copied into `docs/img/`
so the manual renders standalone. They are listed here so the two sets never drift apart, and because they
were taken the way this file asks: by a program, from the build being documented, with a check that the
screen photographed is the screen the caption claims (`tests/emu/b_shots.py`, `tests/emu/b_cwline.py`).

| File | Shows | Taken by |
|---|---|---|
| `m55_main_fm.png` | Main screen at rest, both bands FM | `b_shots.py` |
| `m55_menu170_pitch.png` | Menu 170 Pitch Frequency | `b_shots.py` |
| `m55_menu610_dv.png` | Menu 610 My Callsign, slot 1 `N0CALL` | `b_shots.py` |
| `m55_menu656_qsolog.png` | Menu 656 QSO Log, `On` | `b_shots.py` |
| `m55_menu670_nxdn.png` | Menu 670 NXDN ID, blank | `b_shots.py` |
| `m54_emu_cw_line.png` | `Q DE N0TEST` decoded on band B's indicator line | `b_cwline.py` |
| `m54_emu_cw_yield.png` | The same, with APRS 1200 on and the strip given back | `b_cwline.py` |

**One caveat is carried in a caption rather than hidden:** Menu 170 draws `Hz` with no number until the first
`UP` or `DOWN` press. **Stock V1.11 does the identical thing in the same emulator** (`m55_menu170_stock.png`,
kept in `TH-D74/docs/journey/img` as the control), so the picture is honest about the emulator and
is not evidence of a patch regression.

## Still to capture

These are the feature cards the page wants and the library does not have yet. Most need a session on the radio or
the emulator, not a new build.

- [ ] P25 and NXDN call pop-ups (we have the on-air logs but not the screens)
- [ ] M17 anything — never been on the air. The hotspot can now host it (`docs/ONAIR_20261215_m17.md`); the
      seeder is what is missing
- [ ] The caller-ID line with a country flag — still not built, but **no longer blocked**: elements 42/43 are
      the DV digital squelch indicator (chapter m52), so the strip yields to them. The country is arithmetic on
      the DMR ID and needs no SD card, so this card can be shot before the FAT layer is ever cracked
- [x] **The boot logo** — `15_boot_logo.png`, running in the emulator with the stock `HELLO !!` over it
- [x] **A trim menu item** — Menu 655 `TX Freq Trim` is built; the emulator keypad run is what produces the shot
- [ ] POCSAG page in the APRS message list — the receiver exists and is verified off-air, but it is compiled
      out of the radio image for FVDDR room, so there is nothing on a screen to photograph
- [x] **Franken-Suite's own window** — `11_suite_channel_editor.png`, `12_suite_mode_panes.png`,
      `13_suite_record_tab.png`
- [ ] The web patcher's three-waiver screen — under active work

## Added 2026-12-15

| File | Native size | Caption candidate |
|---|---|---|
| `11_suite_channel_editor.png` | 1480 x 906 | **Your codeplug, on a desktop.** Every memory channel, filtered live, with the mode's own editor underneath — and a Frank Mode panel that says in plain words what the radio will do. |
| `12_suite_mode_panes.png` | native | **One pane per mode.** A DMR channel shows talkgroup, colour code and timeslot; an FM one shows tone and shift. Nothing a mode hides is lost — the app tells you what it is still carrying. |
| `13_suite_record_tab.png` | native | **It shows you the bytes.** The channel's forty bytes, what a save would write, which offsets move, and what is still not decoded. |
| `15_boot_logo.png` | 720 x 540 (3x of 240 x 180) | **It greets you by name.** The power-on splash is picture 592 of a PNG bank the firmware describes itself — ours is 999 bytes in a slot built for 31,744, and costs nothing on either processor. |
| `14_dv_squelch_indicator.png` | 520 x 177 | **Why the caller-ID strip yields.** `DV`, `DV DCS`, `DV CCS` — the box a flag would occupy is the only sign the radio is muting traffic that does not match. |

These four are **native resolution, not integer-scaled** — three are desktop application windows and the fourth is
a crop of the radio's indicator line, so the nearest-neighbour rule that governs `web/` does not apply to them.
All use `N0CALL` and `3112345`; the identity check was run on the pixels, not on a filename.

## Presentation note

The model worth copying is Ferrite's (`ferritefw.dev`): one capability per card, a short bold claim, one sentence
under it, and a loop or still that shows the thing actually happening. No feature matrices on the landing page and
no adjectives doing work the screenshot should do. Their closing line — *"Take your firmware out of the iron
age."* — earns its place because the six cards above it already proved the claim.

Ours has a different and better card available, which Ferrite cannot show: **the radio running in an emulator on a
PC.** Nobody else in this niche has that.
