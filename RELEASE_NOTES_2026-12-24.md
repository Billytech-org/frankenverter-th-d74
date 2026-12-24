# FrankenVerter Frank Mode for the TH-D74: release notes, 2026-12-24

## Memory channels keep their talkgroup

* A destination picked from the front panel (F + [*MHz] list) is now written into UR, so **Memory In** stores the
  talkgroup (or reflector, room, NAC, RAN) with the channel and the channel brings it back. UR forms: `TG3100`, a
  bare 7-digit group number, `P` + digits for a private call (`docs/ROUTES.md`, `docs/QUICKREF.md`).
* Fixed: the first pick after power-on could leave the route extension unsealed and use the wrong colour code.
* The VFO now follows a Frank menu edit (651/652/653 ...) straight away (`fv_pick_follow`).
* Rule kept (owner decision): a fresh pick on the VFO wins over a heard call until you step channels; a memory
  channel always transmits as stored.
* Tests: `tests/emu/b_memch.py` (emulator), `b_table` T5/T5b, new `tests/pick_test.c` rows, `b_dest` D2.

## Manuals

* `docs/MANUAL.md` 2.3c: memory channels as a codeplug. `docs/QUICKREF.md`, `docs/INSTALL_GUIDE.md` ("Going on a
  repeater") updated.
* New: `docs/FREQ_OFFSET.md` (finding and fixing your radio's frequency offset), `docs/PROGRAMMING_QUICKREF.md`,
  `docs/DMR_CHANNELS_QUICKREF.md`, `docs/REPEATERS.md` (what limits Frank Mode on real repeaters; nothing in it has
  been keyed through a repeater yet).
* `tools/mkmanual.sh` renders all of them except `REPEATERS.md` to `build/doc/*.pdf`.

## Web patcher

* Payload rebuilt from this tree (empty call-sign tables, release DSP module with the CW receiver).
* The Copy diagnostics box no longer uses an inline style, which the page's Content Security Policy blocked.

Not in this release: the codeplug importer (work in progress).
