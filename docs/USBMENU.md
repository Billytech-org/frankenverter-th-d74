# Every menu item over USB

**Asked for by the owner, 2026-12-16:** *"You need to be able to access and toggle every menu number item via
USB. This will allow you to set all the configurations over USB."*

Until today there was no CAT path to the radio's settings in either direction. `docs/MENU.md` §3 says so in as many
words, and it is why Menu 655 had to exist at all: a value that can only be typed on the keypad is a value that
cannot be swept, scripted, backed up or restored. This document is the path, what is known about what lives in it,
and the method for finding the rest.

## 1. What a menu item actually is

Every setting the radio keeps — Kenwood's and Frank's alike — is a field in one **settings store**: 327,680 bytes
(`0x50000`), whose RAM copy sits at `0xC0C00000` and which the firmware journals to flash. Two things already
proved that, before any of this was built:

* `tests/emu/b_cwpitch_store.py` snapshotted the whole store, pressed `DOWN` four times in **Menu 170**, snapshotted
  again, and found **exactly one byte changed** — `0x01024`, `04 → 00`. A menu item is a byte (or a few).
* Frank's own settings are a 96-byte block at `0x0FA0`, written through Kenwood's own store API
  (`kw_set_write`, `0xC00108DA`) by `fv_settings_save`. That API journals the change the way the menu does, so a
  value written through it survives a power cycle exactly as one typed on the keypad does.

So "access and toggle every menu item" needs three things: a way to **read** store bytes, a way to **write**
them, and a **map** from menu number to offset and encoding. The first two are built. The third is a body of
work, and the method for it is in §4.

## 2. The two commands

| Command | Reply | What |
|---|---|---|
| `FK G<ooooo>` | `FK G<ooooo><32 bytes of hex>` | 32 bytes of the store at offset `ooooo` |
| `FK P<ooooo><cc><nn>` | `FK P<ooooo><cur><st><rc>` | write `nn` at `ooooo`, **but only if the byte is `cc` now** |

Both are fixed width, like every other `FK` command, so the parser cannot be the bug. The offset is five hex
digits and is bounded: a read whose last byte would fall past `0x50000` is refused with `?`, as is a write past
the end and any non-hex field.

**The write is a compare-and-swap, and that is the whole safety argument.** A blind poke at a wrong offset
silently rewrites a setting nobody was looking at, and there are 327,680 of them. Requiring the caller to state
the byte it believes is there turns every host-side offset error into a refusal. The reply's `st` says what
happened:

| `st` | Meaning |
|---|---|
| `0` | written, and read back as `nn` |
| `C` | the byte was not `cc`; **nothing was touched**, and `cur` is what is really there |
| `E` | the write was attempted and the byte did not change |

`cur` is always the byte as it stands *after* the attempt, and the status comes from **reading the byte back**,
not from what the store API returned — that API's return convention had never been established here, so `rc`
is carried in the reply for the bench and is not interpreted. (`tests/emu/b_setcat.py` has since seen it:
`kw_set_write` returns **1** on a write that took. That is one observation on one path, which is exactly why the
status keeps coming from the read-back.) (`arm/patch/fv_cat.c`, and the reasoning is in its
comment.)

## 3. The tool

```
tools/fvmenu.py COM13 get 1024            32 bytes at 0x01024, hex and ASCII
tools/fvmenu.py COM13 get 1024 --len 2    just the two
tools/fvmenu.py COM13 set 1024 00         compare-and-swap one byte
tools/fvmenu.py COM13 set 0FF0 06 00 02   three bytes, each its own compare-and-swap
tools/fvmenu.py COM13 dump before.bin     the whole store
tools/fvmenu.py diff before.bin after.bin which bytes moved, and to what
```

`set` never sends a value blind: it reads the byte, sends what it read alongside what it wants, and stops at the
first refusal. Writing a value that is already there sends nothing at all and says so.

## 4. How to find an item nobody has mapped yet

This is the part that makes the whole thing tractable, and it is the emulator differential moved onto the bench:

```
tools/fvmenu.py COM13 dump before.bin
   ... change exactly ONE menu item on the radio, and nothing else ...
tools/fvmenu.py COM13 dump after.bin
tools/fvmenu.py diff before.bin after.bin
```

The offsets that moved are that item. Change it twice more to different values and the *encoding* falls out —
Menu 170 was `04 → 00` for four steps down from 800 Hz, which is how `index 0 = 400 Hz, pitch = 400 + 100 × index`
was derived rather than guessed.

Two cautions, both from the emulator work:

* **Change one item.** The store also holds things that move on their own — the saved menu index, the working
  record, timers. Expect a handful of unrelated runs in any diff and keep the one that repeats when you change
  that item again.
* **A whole-store dump takes a few minutes** at 32 bytes a read. When the neighbourhood is known, dump a range
  (`--from` / `--to`): Frank's block and Kenwood's own settings are in the first `0x1100` bytes, which is seconds.

## 5. What is mapped so far

| Menu | Name | Offset | Encoding | Established by |
|---|---|---|---|---|
| 610 | My Callsign | `0x002B0` selection (0-5), `0x002B1` + 12·k six entries: call 8 + memo 4 | ASCII, NUL padded; in force at the next key-up, no restart | `tests/emu/b_storemap.py`, 2026-12-21 (`docs/WIZARD.md`, store map) |
| 170 | CW Pitch Frequency | `0x01024` | index; Hz = 400 + 100 × index, default 4 (800 Hz) | `tests/emu/b_cwpitch_store.py`, 2026-12-15 |
| — | Frank settings, extension | `0x0FA0`, 80 bytes | `fvp_parse` / `tools/frankcfg.py`, sealed | Phase R |
| — | Frank settings, v1 block | `0x0FF0`, 16 bytes | `+3` flags, `+4` slot, `+5` colour code, … (`docs/MANUAL.md`) | Phase R |
| — | Frank destination **favourites** | `0x0F00`, 160 bytes | `src/fv_fav.h`: magic `FA`, version 1, 8 × 19-byte entries, sum-to-zero check; **in force at the next F + [\*MHz]** (re-read at every open). Write it with `tools/fvfav.py`, not `set` — it orders the bytes so a half-finished write reads as no favourites | `tests/emu/b_destfav.py`, 2026-12-19 (`docs/DESTINATIONS.md` §7) |

Everything else is unmapped, and §4 is how it gets mapped. The table grows as items are established; an item
is only listed here once its offset AND its encoding have been seen to move on a real change, never from
inference.

## 6. The part this does not solve

**The store is what is SAVED. It is not necessarily what is in force.** A field the firmware reads once at boot
into a working copy will show the new value on the menu screen and in the store while the radio goes on behaving
the old way until it is restarted. Which fields those are is per item, has to be established per item, and will be
recorded in §5 as it is.

Two mitigations exist and neither is written yet: call the item's own **setter** — every menu item has a
descriptor with `+0xC get()` and `+0x10 set(value)` (`arm/patch/fv_menu.c`, `$SP/re/MENU_EDITORS.md`), which is
what the editor itself calls, so the side effects are Kenwood's own — or simply require a restart for the fields
that need one. The setter route is the better answer for the items it fits; it does not fit the ones whose setter
only ever receives a byte (the number editor truncates, which is why Menu 655 is a typed field).

**One more constraint, deliberately not enforced in the radio:** the store write runs in the **CAT task**, not the
menu's UI task. Two writers and one journal is not a combination anybody has characterised here. Do not drive
`set` while a menu editor is open on the radio. Nothing stops you; this sentence is the only guard.

## 7. State

| | |
|---|---|
| `FK G` / `FK P` | **built** — `arm/patch/fv_cat.c`, +340 bytes of ARM patch |
| `tools/fvmenu.py` | **built** — get, set, dump, diff |
| Host tests | **18 checks**, `tests/test_fvmenu.py`, including the drift guards that hold the tool's widths against the C |
| Emulator gate | `tests/emu/b_setcat.py` — the read against QEMU's own memory, the bounds, and the compare-and-swap from both sides |
| On the radio | **not yet** — it needs a flash, and the build in the radio right now (`..._SDLOG.exe`) does not have it |
| The item map | §5, three entries, and §4 is the method for the rest |
