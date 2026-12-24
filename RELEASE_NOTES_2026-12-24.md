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

## Update: wizard step 7, Channels (codeplug importer)

* New install-wizard step 7 **Channels** (the hotspot sheet is now step 8, *Your radio now* step 9): pick the CSV
  files your DMR radio's programming software exports (Anytone `Channel` / `TalkGroups` / `Zone`, OpenGD77
  `Channels` / `Contacts` / `Zones`, CHIRP, or the page's template). Tick, order and group the rows; each DMR row
  becomes a DV memory channel with RPT1 `DMR<slot>C<cc>`, UR the talkgroup and RPT2 `FRANK  G`. FM rows come in
  unticked.
* The channels go only into the **Frank block, 500-999**; channels 0-499 are never changed (the page checks the
  finished file). The result is a `.d74` (a copy of your step-6 file or step-2 backup) for **Menu 810**, then one
  power cycle; plus a CSV of the result. Everything runs in the browser tab; nothing is uploaded.
* Group names are written into the `.d74`, but the radio's Menu 810 does **not** load them (measured): set them in
  Menu 201, or use *Write over USB* (next section), which writes them.
* Code: `web/py/fvchan.py`, `web/wizard.js`, `web/writeguard.js` (channel write guard, mirrored in
  `tools/fvwrite.py`). Tests: `web/tests/test_fvchan.py`, `web/tests/test_channels_browser.py`, sample CSVs in
  `web/tests/channels/`, emulator gate `tests/emu/b_chanimport.py`. Design: `docs/CHANNELS_IMPORT.md`; user guide:
  `docs/INSTALL_GUIDE.md` step 7, `docs/MANUAL.md` 2.3c.

## Update: wizard step 7, Write over USB for channels

* Step 7 now has **Write over USB** (Chrome or Edge on a desktop computer, the radio on USB): the page reads
  channels 500-999 and the group names, shows how many channels, group names and bytes would change and about how
  long it takes, and writes nothing until you tick *I have saved a Menu 800 backup*. No card and no Menu 810.
* It writes **only channels 500-999 and the names of the groups your channels use**; channels 0-499, the Weather
  group and every other setting are refused twice (the page's Python and its last gate before the USB port). Each
  byte is a compare-and-swap (`FK P`), **every byte written is read back**, Stop / carry on, Undo while the page is
  open, and a journal file to download.
* Afterwards **switch the radio off and on once**: the radio builds its channel list when it starts.
* **Proven on a real radio on 2026-12-24:** a channel written to 600 over USB, 45 bytes, none lost, read back
  byte for byte, and the channel shows after the power cycle.
* Code: `web/py/fvusbch.py` over `tools/fvstore.py` (now published), `web/radio.js` / `radio-worker.js`,
  `web/writeguard.js` `storeGuard`. Tests: `tests/test_fvusbch.py`, `tests/test_fvstore.py`,
  `web/tests/test_usbch_browser.py`, emulator gates `tests/emu/b_usbch.py` and `b_fvstore.py`. Docs:
  `docs/INSTALL_GUIDE.md` step 7, `docs/MANUAL.md`, `docs/QUICKREF.md`, `docs/CHANNELS_IMPORT.md` 5c-5d.
