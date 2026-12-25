# FrankenVerter Frank Mode for the TH-D74: release notes, 2026-12-25

## CW decoder: quiet gaps no longer read as key-down

* With the squelch open on a very quiet channel, the audio between dots and dashes is near digital silence: some
  4 ms windows come out exactly 0, others a steady -1 left over by rounding. That -1 has a small tone power
  (about 0.37), so the background level swung between "nothing" and "a weak tone", the key-down threshold landed
  too low, and the line showed `E E E E` or `MM M T` in place of the call.
* The DSP tone detector now treats any window power below 1.0 as exactly 1.0 (`CW_TONE_FLOOR1` in
  `franken/cw_tone.h`, set by `dsp/hook/fv_hook.c` for the release CW-receiver module). Real band noise is far
  above 1.0, so a normal signal decodes exactly as before.
* Found on the TH-D75 emulator. Proven without the emulator by the new host test `tests/cwfloor_test.c` (in
  `make test`, built twice): `CQ DE N0TEST` with the floor, `MM M T` without it.
* Docs: `docs/MANUAL.md` §11.4 (status `[source]`), `docs/QUICKREF.md` CW section, `docs/CW.md` status table.
* Affects builds up to and including `TH-D74_V111_FRANK_B_MEMCH_SPLASH.exe`; the web patcher's payload from this
  release carries the fix.

## DSP module carries no build paths

* `dsp/hook/build.sh` compiles with `--symdebug:none` and links from `/`, so `fv_hook.out` no longer records the
  directory it was built in or the compiler's path; it fails the build if one is left (`docs/LESSONS.md`,
  2026-12-24). The loader takes only the loadable sections; they are unchanged by this.

## Web patcher

* Payload rebuilt from this tree. `patch.bin` / `patch.json` are byte-identical to the previous payload's; in
  `fv_hook.out` only the CW receiver changed: `.text` is 32 bytes longer and the sections above it moved up by
  0x20. A control build without the floor matches the previous module in all 21 loadable sections.

## Other

* `tests/emu/bemu.py`: `BEMU_EXTRA` passes extra QEMU arguments to every emulator run (e.g. `-icount` on a loaded
  host).
* `docs/CLEANROOM.md`: owner decision 2026-12-25 on reading three IC-705 open-firmware projects; the ban on
  third-party TH-D74 / TH-D75 firmware projects is unchanged.
