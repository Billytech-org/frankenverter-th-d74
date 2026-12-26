# FrankenVerter Frank Mode for the TH-D74: release notes, 2026-12-26

## Fixed: a USB command could run twice

* The radio copies every CAT line it runs into a 24-slot queue and expects each handler to say whether it is done. Every answered
  `FK` command said "not done", so the line stayed queued and a later, unrelated command ran it again. `FK A` then `FK T` keyed up
  twice, still inside the arm window. An answered `FK` line now says "done"; `FK T`, `R` and `Z` keep Kenwood's own status,
  because Kenwood's transmit and receive handlers finish those (`arm/patch/fv_cat.c`, `FK_SYNC`).
* `tests/emu/b_catq.py`: the previous build re-ran 13 of 25 lines, this one 0. `tests/test_catstatus.py` fails on the old source.
* On a real radio (2026-12-26): five modes received without a lost frame and transmitted to a hotspot at 0.0-0.7 % BER, one start
  and one end of transmission for each key-up.
* **If you control the radio from a computer, please update.**

## New option: Sky Command (experimental)

* The install wizard has a box, **Include Sky Command**, off by default. It builds the standard firmware plus Menus 657-659, which
  make the TH-D74 a Kenwood Sky Command II *Commander*: it works an HF station through a Kenwood Transporter (TS-2000 K type,
  TM-D710, TH-D72 or similar).
* **Emulator only. It has not been on a real radio or on the air.** It is off until Menu 657 is set and sends nothing before [0].
* Without the box you get the standard build, byte for byte the same as a tree without Sky Command.
* Source: `arm/skycmd/`, `src/fv_sky.h`, `src/fv_skycfg.h`, built with `FV_SKYCMD=1` (`tools/mkupdaters.sh --sky`). Host tests:
  `tests/sky_test.c`, `tests/test_skycmd.py`. `tools/skyrelay.py` is the simulated Transporter and rig they run against.
* Documents: `docs/SKYCOMMAND_MANUAL.md` (supplement) and `docs/SKYCOMMAND_QUICKREF.md` (one sheet).

## Web patcher

* The payload has a second ARM patch, `payload/sky/`. The DSP module is shared. Every check runs on the variant you pick, and
  `BUILD.json` hashes all five files. *Receive only* and *Include Sky Command* exclude each other.

## Other

* P25: a transmit counter no longer counts the silent block before the first header as a gap. Nothing changes on the air.
* `tests/emu/b_cat.py`: two out-of-date expectations.
