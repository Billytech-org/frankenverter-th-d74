# CW on the TH-D74

`gen_cw_doc.py` writes `cw_options.html`; render with

    chromium --headless --no-pdf-header-footer --print-to-pdf=../../build/CW_on_the_TH-D74.pdf cw_options.html

The PDF is a build product and is not committed.

## What the document concludes

- **Per-element PTT keying is impossible on this radio.** Measured on the air 2026-12-13
  (`src/fv_engine.h:468`): the carrier is at half amplitude 40 ms after PTT and full at 100 ms,
  and deviation stays at an unmodulated 20-25 Hz until 400 ms. A 20 WPM dit is 60 ms.
- **Hold PTT, key the modulation.** That is what every published build does (K1EL K45 manual,
  K3NG wiki, VK3YE MorseBox 2000, ON7DQ OST 2018/2020) and it reaches 10-35 WPM.
- **Frank can do it in firmware** with no external hardware: C1 keyed audio tone (MCW, F2A) or
  C2 two-level deviation shift ("CW on FM", copyable on a CW/SSB receiver).
- ~~**Menus 172/173/174 exist and are reachable**~~ — **WRONG, corrected 2026-12-15 by measurement**
  (`tests/emu/b_cw.py`, screenshots `ch37_cw_fm_*__r2.png`). Menu page 17 `<CW>` holds **two** items:
  **170 Pitch Frequency** (800 Hz default, 100 Hz steps) and **171 Reverse** (Normal / Reverse). Entering
  172, 173, 174 or 175 opens the page-17 list itself. `Break-In`, `Delay Time` and `CW on FM` are strings
  in V1.11's table at 0x201054-0x2010F4 with Japanese labels, and they are **not menu items on this
  firmware**. A string in the table is not a feature. See `docs/CW.md` §1.1.

## Superseded

The decode side, the audio-path measurements and the encode design now live in **`docs/CW.md`**. This
directory keeps the original transmit-keying study and `gen_cw_doc.py`, whose measured conclusion - that
per-element PTT is impossible on this radio and the modulation has to be keyed instead - still stands and is
the basis of `docs/CW.md` section 5.
