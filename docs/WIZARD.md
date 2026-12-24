# Install wizard on the web page — design (2026-12-21)

Owner's request, 2026-12-21: the web page lets the user enter their call sign and the ids for every mode, makes
them back up their memories and settings, has them install the patched firmware, prompts a full reset, then sets
up their old memories again plus the new call sign and ids, **plus** (owner's answers to the cut-off message)
favourites / talkgroups, matching hotspot settings, and Menu 610 + the Frank menus.

Status: **W1, W2, W3 and W4 done** (W2: the page reads the radio over WebSerial, read only; W3: the wizard's pages,
the backup gate and the `.d74` settings file; W4: step 6 writes over USB, step 8 (now 9) checks; see *W2*, *W3*, *W4* at the
end). W4 is proven on the host, in the browser and in the emulator; **not yet on the radio** (bench commands in *W4*). One milestone (one session) per step
in *Build order*.

## Decisions

| Question | Answer | By |
|---|---|---|
| How do the call sign and ids get in | **Over USB from the page**: WebSerial to the radio's CAT port, Frank's own `FK P` compare-and-swap writes (proven on the owner's radio 2026-12-18, `docs/USBMENU.md`) | owner, 2026-12-21 |
| What else after the restore | favourites / talkgroups; hotspot settings; Menu 610 + Frank menus | owner, 2026-12-21 |
| How to back up and restore | **The radio's own backup: Menu 800 / Menu 810** (the radio saves its whole settings store to the microSD card as a `.d74` file and loads it back; no PC software, every OS). Kenwood's MCP-D74 is not part of the flow. | owner, 2026-12-21 |
| AMBE+2 in the page's payload | included | owner, 2026-12-21 |

## The flow the user sees

1. **Your details.** Call sign (Menu 610 My Callsign: YSF and M17 put it on the air, and the stock D-STAR
   transmitter Frank rides refuses to key without it), DMR id (also used for P25 unless a P25 id is given), NXDN
   id, optional favourites (DMR talkgroups, YSF rooms, P25 / NXDN reflectors). Checked in the page: call-sign shape,
   id ranges, and the DMR id against the user's own RadioID file if they give one (`tools/idcheck.py`'s rule;
   two wrong-id incidents on the owner's radio are why).
2. **Back up.** Menu 800 → microSD. The user copies the `.d74` off the card and picks it on the page; the page
   validates it (header, size, the stock-region checks `tools/frankcfg.py` already makes) and keeps it in memory
   only. **The Patch button stays disabled until a valid backup has been picked**: the backup is a gate, like
   the three waivers.
3. **Patch and install.** As now: three waivers, the user's own Kenwood updater, download, run it (Windows).
4. **Full reset.** The page shows the exact key sequence and what it clears (it clears Menu 610; the Frank
   settings block survives, `memory: frank-dstar-base-mode`).
5. **Restore.** Menu 810 with the backup from step 2 puts the user's memories and settings back.
6. **Write the new settings over USB.** The page connects (WebSerial, Chrome or Edge), checks `FK` answers (Frank
   present, version), then writes with `FK P`, reading each byte back: Menu 610 call sign, DMR id, NXDN id,
   timeslot, Frank receive / transmit on, the Frank menus, favourites. It does this **after** Menu 810 on purpose:
   a backup made before Frank was installed has no Frank block (`docs/LESSONS.md`: "FAIL B7: Menu 810 restored
   Frank's settings: ffff…"), so the restore cannot be trusted to carry it.
   **Browsers without WebSerial** (Firefox, Safari): the page instead edits the user's own `.d74` from step 2
   with the same values (`frankcfg.py` / `fvfav.py` under Pyodide, as the patch tools already run) and hands it
   back for Menu 810. Same result, one more card trip.
7. **Channels** (optional, 2026-12-24). The codeplug importer: CPS CSV files (Anytone, OpenGD77, CHIRP, the
   template) → a table to tick, order and group → channels 500-999 written into a copy of the step-6 file (or
   step-2 backup) for Menu 810, plus a result CSV. Design and decisions: `docs/CHANNELS_IMPORT.md`; user guide:
   `docs/INSTALL_GUIDE.md` *Step 7*. Group names are written into the `.d74`, but Menu 810 does not load them
   (measured, gate G): the user sets them in Menu 201, or **Write over USB** (W5): read
   500-999 + group names, plan, confirm, `FK P` write with Stop / carry on, read-back, power-cycle, Undo + journal
   (`web/py/fvusbch.py` over `tools/fvstore.py`; gate `writeguard.js` `storeGuard`; `docs/CHANNELS_IMPORT.md` 5d).
8. **Hotspot sheet.** A printable page of the settings a Pi-Star / WPSD hotspot needs for these ids: DMR id, NXDN
   id, call sign, colour code, YSF / P25 / NXDN startup reflectors from the favourites, and a plain warning that
   RX/TX offsets are radio-specific (the owner's radio needs `RXOffset=-1050` because its TCXO is 3 ppm low,
   `docs/TRIM.md`); start at 0 and adjust.
9. **Check.** The page reads everything back over USB and shows a pass / fail table.

## What has to be found or built

* **Store offsets** for Menu 610 My Callsign and each Frank menu `FK P` will write: **found in the emulator
  2026-12-21**, see *Store map for the wizard (W1)* below. Still to do: confirm Menu 610 with `FK G002A0` on the
  owner's radio (one read, no write).
* **WebSerial ↔ TH-D74**: never tried. The radio enumerates as a USB serial port on the bench laptop (COM13), but
  whether Chrome's WebSerial opens it (CDC-ACM vs a vendor driver) must be tested on the bench before anything else.
* **`fkcat.py`'s protocol in the browser**: the `FK` command layer exists in Python; run it under Pyodide over a
  WebSerial transport rather than rewrite it, the same rule as the patch tools. **Done in W2** (`tools/fvread.py`, `web/py/fvradio.py`).
* **Menu 810 restore on a Frank radio**: `OWNER_TEST_B.md` item 12 asked whether it restores everything; the
  answer is not recorded. Needs one on-radio test.
* **Full reset key sequence** for the page, photographed (`feedback: document with screens`).

## Risks

* WebSerial writes go to a live radio. `FK P` is compare-and-swap one byte at a time and refuses a wrong current
  value, so a wrong offset fails rather than writes; the page must still stop at the first refusal.
* Two writers: the radio's own menu editor open while the page writes (`docs/USBMENU.md`). The page tells the
  user to leave the radio on the main screen, and re-reads before each write.
* Publishing: everything the user types stays in the page; nothing is uploaded (the page's no-upload test,
  `web/tests/test_browser.py` [6], must keep passing).

## Build order (one milestone each)

1. **W1 bench probe:** Chrome WebSerial opens the radio and gets an `FK` answer on the owner's radio; find the
   Menu 610 offset (emulator, then `FK G` on the radio). Owner at the radio, about 15 minutes.
2. **W2 USB layer in the page:** `fkcat` over WebSerial under Pyodide; read-only first (show the current ids).
   **Done 2026-12-22**, see *W2* below.
3. **W3 the wizard pages:** steps 1-5 and 7, the backup gate, the `.d74` edit fallback; browser tests.
   **Done 2026-12-22**, see *W3* below.
4. **W4 writes:** step 6 and 8 over USB, emulator-gated, then on the owner's radio. **Done 2026-12-22 (emulator)**,
   see *W4* below; the radio run is the bench script there.
5. **W5 manual and quick reference**, screenshots of every page and radio screen touched. **Done 2026-12-22**, see
   *W5* below.

## Store map for the wizard (W1)

Found 2026-12-21 in the emulator (V1.11 + the b-mode patch, `build/emu/flash.bcat.bin`), each by changing the item
through the radio's own menu and diffing the whole 327,680-byte store, never from the source alone. Offsets are
**store** offsets: `FK G` / `FK P` take them as they are, and in a Menu 800 `.d74` file the same byte is at
**offset + 0x100**. Multi-byte numbers are little-endian. The named fields are in `tools/fvmenu.py` (`FIELDS`,
`fvmenu.py PORT fields` prints them all), and the host tests hold them against `src/fv_pick.h` and `frankcfg.py`.

### Menu 610 My Callsign

| Offset | Length | Encoding | Menu | Verified how |
|---|---|---|---|---|
| `0x002B0` | 1 | index of the entry in use, **0-based** (0-5); `ENT` on the list sets it | 610 (selection) | emulator: `ENT` on entry 2 moved only this byte, 00 → 01 (`b_storemap.py` S1) |
| `0x002B1` + 12·k | 8 | entry k+1's call sign, ASCII, **NUL padded** (not spaces) | 610 call sign | emulator: `N0QZ` typed in entry 2 moved only `0x002BD` (S1); `N0CALL` sits at `0x002B1` |
| `0x002B9` + 12·k | 4 | entry k+1's memo (the `/xxxx` after the slash), ASCII, NUL padded; the memo editor has lower case | 610 memo | emulator: memo typed in entry 2 moved only `0x002C5` (S1) |
| `.d74` `0x003B0`.. | 73 | the same, behind the 0x100-byte header | 610 | emulator Menu 800, two saves diffed: only `0x003B0`, `0x003C9`, `0x003D1` moved after editing entry 3 and selecting it |

* **What goes on the air** is the selected entry: the D-STAR header's MY field after a key-up read `N0QZ` with entry 2
  selected (S2). The header pads with spaces; the store pads with NUL, and the wizard writes NUL like the editor.
* **In force at once.** Entry 1 rewritten and selected over USB with `FK P` (no restart, no menu) and the very next
  key-up carried the new call (S3). So 610 is not one of the boot-time fields `docs/USBMENU.md` §6 warns about.
* Call-sign keys in the editor: A-Z, 0-9, `-`, `/`, Space; 8 characters. `fvmenu.mycall_entry` refuses anything else.
* `fvmenu.py PORT mycall N0CALL [--memo D74] [--entry 1]` writes the entry, then the selection (see order below).

### Frank's settings (Menus 650-691) and favourites

All in the `0x0F00-0x0FFF` tail that Menu 800/810 carries. Every row was moved through the Frank menu in the emulator
on 2026-12-21 with a whole-store diff (exactly the bytes listed, plus the block's own check byte, and the extension's
`entered` byte where noted), and is checked again on every run of `tests/emu/b_menu.py` rows M3-M17.

| Offset | Length | Encoding | Menu |
|---|---|---|---|
| `0x00F00` | 160 | favourites: magic `FA`, version 1, 8 × 19-byte entries, check at `0x00F9F` (`src/fv_fav.h`) | F + [\*MHz] favourites |
| `0x00FA0` | 1 | extension version, 1 (0xFF = no extension: nothing entered) | - |
| `0x00FA1` | 1 | `entered` bits, derived (1 DMR TG, 2 P25 TG, 4 NXDN ID, 8 NXDN TG, 16 P25 ID); moved by 651, 660, 662, 670, 672 | - |
| `0x00FA2` | 1 | DMR colour code 0-15 | 652 |
| `0x00FA4` | 4 | DMR talkgroup, bits 0-23; bit 31 set = private (`P1234567` → `87 D6 12 80`) | 651 |
| `0x00FA8` | 4 | P25 own id, 0 = use the DMR id | 660 |
| `0x00FAC` | 2 | P25 NAC (`F7E` → `7E 0F`) | 661 |
| `0x00FAE` | 2 | P25 talkgroup | 662 |
| `0x00FB0` | 2 | **NXDN own id** (`FVP_E_NXDN_ID`), 0 = use the DMR id's low 16 bits; 1234 → `D2 04` | 670 |
| `0x00FB2` | 1 | NXDN RAN 0-63 | 671 |
| `0x00FB3` | 2 | NXDN talkgroup (unaligned) | 672 |
| `0x00FB5` | 1 | YSF DG-ID 0-99 | 680 |
| `0x00FB6` | 1 | M17 CAN 0-15 | 690 |
| `0x00FB7` | 8 | M17 destination, ASCII, **space** padded (`ALL     `) | 691 |
| `0x00FBF` | 48 | saved D-STAR routes, bands A and B (not the wizard's) | - |
| `0x00FEF` | 1 | extension check: the 80 bytes sum to 0 mod 256 | - |
| `0x00FF0` | 3 | `F` `V` 1 (magic, version) | - |
| `0x00FF3` | 1 | flags: bit 0 receive, **bit 1 Frank TX**, bit 2 log, other bits 1 (`FF` = all on; 654 Off → `FD`) | 654 |
| `0x00FF4` | 1 | DMR timeslot 1 or 2 | 653 |
| `0x00FF5` | 1 | receive polarity (1 normal, 2 inverted, `FF` infer); no menu | - |
| `0x00FF6` | 2 | DMR slot-timing adjustment, int16 (bench value) | - |
| `0x00FF8` | 4 | **own DMR id**, 0 = not set (3112345 → `99 7D 2F 00`) | 650 |
| `0x00FFC` | 2 | TX frequency trim, int16 Hz; `FF FF` = none (-450 → `3E FE`) | 655 |
| `0x00FFE` | 1 | reserved, `FF` | - |
| `0x00FFF` | 1 | v1 check: the 16 bytes sum to 0 mod 256 | - |

* **Absent blocks.** A radio that has never had a Frank menu saved holds `FF` here. The first save of any Frank item
  creates both blocks at once (seen in the emulator: Menu 650 wrote all of `0x0FA0-0x0FFF`, extension with its
  defaults). The wizard has to be able to create them too: build them with `frankcfg.build` / `build_ext` and write
  them in the order below.
* **In force without a restart.** The DSP re-reads `0x0FA0-0x0FFF` about once a second and again at every key-up
  (`fv_hook.c` `fv__settings`), and the ARM at every menu / picker open. Measured: the DMR id changed over USB showed
  up in `fv_stat.set_id` a few seconds later; the favourites are re-read at every F + [\*MHz] (`b_destfav.py`).

### The order a write must take

`FK P` writes one byte at a time, so a block is half old and half new while it is written, and the DSP may read it in
between (it did, in the emulator: a read caught the DMR id changed and the check not yet, `set_state` 2, transmit
off). Every multi-byte write is therefore ordered so that **no intermediate state reads as valid**:

1. **Frank v1 block and extension** (`fvmenu.plan_v1`, `plan_ext`): the version byte (`0x00FF2`, `0x00FA0`) to `FF`
   first, so the v1 block reads as *bad* (receive on, transmit off) and the extension as *absent* (nothing entered,
   so DMR / P25 / NXDN do not transmit); then the data bytes; then the check byte; then the version byte last. When a
   v1 block is created from blank, its magic `V` then `F` go after the version, so it reads as absent until whole.
   Without the first step a sum that came out right half way (1 in 256 a byte) would put a mixture in force.
   `tests/test_fvmenu.py` walks every intermediate state of many such writes and checks none is valid.
2. **Favourites** (`tools/fvfav.py`, unchanged): magic cleared first, written last; check inside.
3. **Menu 610** (`fvmenu.plan_mycall`): the entry's bytes first, the selection byte last, so a half-written entry is
   never the one in use. Writing into the entry that is already selected is the one case with a window (a key-up
   during the write would send a half-written call); the page asks the user not to transmit, as it does for the rest.
4. Read every byte back (the `FK P` reply carries it, and the wizard re-reads the whole range at the end, step 8).

**One fix found doing this:** `fvmenu.Store.write` asked with the default reply filter (the reply must start with the
whole command), but `FK P`'s reply carries the byte as it now is in place of the claimed one, so every successful
write's reply was thrown away and `ask()` resent the command twice before giving up: about 4 s a byte instead of
0.5 s, and the "FK P answers nothing" seen on the radio on 2026-12-17 is very likely this. Fixed (`want="FK P<off>"`);
adding one favourite went from over four minutes (killed unfinished) to 9 s in the emulator. Not yet confirmed on the radio.

### Full Reset (Menu 999)

Confirmed in the emulator (`b_storemap.py` S5): **Full Reset clears all six Menu 610 entries** (calls and memos to
NUL) **and leaves `0x0F00-0x0FFF` byte for byte** (favourites, extension, v1 block). It also left Menu 170 and most
of the store as it was in this image, whose values are mostly the defaults anyway, so this is not a map of what a
reset clears. Two emulator facts the page's instructions and future gates need:

* The cursor opens on **VFO Reset**: Full Reset is two `DOWN`s. (`b_gates.py` A-T7 presses one, so it has been
  selecting **Partial** Reset.)
* "Are you sure?" is confirmed by a short **[A/B]** (its `OK` label), not `ENT`. The emulator's screen then does not
  change and the radio does not restart by itself, which is why `docs/LESSONS.md` recorded that nothing confirmed
  it; but store byte 0 goes `04` → `FF` and the DSP is put in reset, and the reset completes at the next boot. On the
  radio the restart is automatic.

### Menu 800 in the emulator

Works when the emulator has **no USB CAT connected** (`Radio(cat=None)`): two saves, `.d74` of 0x50100 bytes, header
`TH-D74`, `V1.11`. With the CAT socket on, the save ends in a firmware SWRST (`docs/TODO.md`, `b_wiresx.py`). So a
gate that needs both runs them in two boots.

### Still open

* `FK G002A0` on the owner's radio, to confirm 610 sits at the same offset outside the emulator (read only).
* Whether the `FK P` reply fix removes the 2026-12-17 "no reply" on the radio (any `fvmenu.py set` will tell).
* Which other bytes a Full Reset clears on a radio with non-default settings (not needed by the wizard: it restores
  with Menu 810 and then writes only the fields above).

### Confirmed on the owner's radio (2026-12-21, WX image, read-only WebSerial probe from Chrome on the bench laptop)

`web/probe/webserial_probe.html`, Chrome 159 on Windows, port USB `2166:600B`, 9600 baud. `ID` -> `ID TH-D74`;
`FK` answered (module present). `FK G00FF0` -> `46 56 01 FF 02 FF 00 00 <id, 3 bytes LE> 00 FF FF FF 5A …`: version 1,
timeslot 2, DMR id (the owner's id, correct), trim unset. `FK G002A0` -> `FF`×16, then at **0x2B0 `00`**
(entry 0 in use) and from **0x2B1 the owner's call sign, ASCII, NUL-padded to 8, memo 4 bytes empty**; `FK G002C0`
all zero (entries 1-5 empty). **The emulator store map for Menu 610 holds on the real radio.** WebSerial works with
the Kenwood CDC driver as installed; no extra driver.

## W2: the page reads the radio over WebSerial (2026-12-22, read only)

**What.** A new section 6 on `web/index.html`, *Your radio now*: **Connect and read** opens the radio's port with
WebSerial (9600 baud, DTR asserted, CR-terminated) and shows model (`ID`), Frank present (`FK`: tag, status words,
module running), the Menu 610 entry in use with its call sign and memo (a blank call is flagged), DMR id, P25 id,
NXDN id (with what the radio uses when 0), DMR timeslot, Frank receive / transmit, the state of the Frank blocks,
the favourites as the radio draws them, and the list of commands it sent. The patcher flow is unchanged.

**How.** The protocol is not rewritten in JavaScript. `tools/fvread.py` (new) is the read path: `ID`, `FK`, then
`FK G` reads of `0x2A0..0x2FF` and `0xF00..0xFFF` through `fvmenu.Store`, decoded with `fvmenu.FIELDS` /
`mycall_decode`, `frankcfg.parse` / `ext_ok` and `fvfav.decode`. It runs verbatim under Pyodide in a second worker
(`web/radio-worker.js`, so the patcher's worker is untouched), with `fkcat.py`, `fvmenu.py`, `frankcfg.py`,
`fvfav.py` copied verbatim into `web/payload/tools/` by `sync-payload.sh` (`test_fvweb.py` holds them byte-equal).
The only refactor: `fkcat.Radio` accepts a **transport object** as well as a port name, and imports pyserial only
when it opens a COM port; every string-port path is unchanged. In the browser the transport is
`web/py/fvradio.py` `JSPort`, whose blocking calls become messages to `web/radio.js`, which owns the SerialPort;
`pyodide.ffi.run_sync` (JavaScript Promise Integration, Chrome/Edge 137+) suspends Python while the page waits on
the port, so no busy loop and no SharedArrayBuffer (the page stays without cross-origin isolation).

**Read-only, enforced twice.** `fvread.READ_ONLY` = `ID`, `TY`, `FV`, `FV n`, `MD 0|1`, `FK`, `FK G<5 hex>`,
`FK S<2 hex>`, each matched against the whole line. `fvread.guard()` wraps the transport and raises `WriteRefused`
before a byte goes out for anything else; `web/readonly.js` repeats the list as the last step before
`port.writable` in the page. `FK P`, `FK A/T/K/R/Z`, `FK N`, `FK Y/U`, `MD 0,1` and every other set command are
refused at both. `tests/test_fvread.py` holds the two lists equal and greps the page's radio code for any write
command.

**Errors the page names:** no WebSerial (Firefox / Safari: use Chrome or Edge), not a secure page, no port chosen,
the port is busy (close MCP-D74 / a CAT bridge), no answer (radio off; the port stays listed while it is off),
not a TH-D74, **Frank not installed** (stock firmware: `FK` answers `?`), Frank too old for `FK G`, connection lost,
timed out.

**Tested.**

* `tests/test_fvread.py`, 14 host tests: a byte-level fake radio (`tests/fakeradio.py`) answering from the
  2026-12-21 probe transcript with the synthetic `N0CALL` / `3112345`, through `fkcat.Radio`'s own framing; the
  probe radio, a radio with every row filled, a failing v1 check, stock firmware, a silent radio; 30 write / key /
  transmit commands refused by the allow-list and by the guard before reaching the port; the store unchanged.
* `web/tests/test_radio_browser.py`, headless Chromium, real Pyodide and real worker, `navigator.serial` replaced by
  a mock (add_init_script) answering from the same fake, replies split over two packets: **53/53** (every panel
  value for two radios, stock, silent, busy, cancelled, link lost, recovery, readonly.js refusing all 30 writes in
  the browser, 9600 baud + DTR + closed afterwards, all requests GET to the origin, no console errors, a browser
  with no WebSerial).
* `web/tests/test_browser.py` (the patcher) still passes all its checks, `test_fvweb.py` 24/24.
* **Emulator** `tests/emu/b_webread.py` (flash `build/emu/flash.bcat.bin`, CAT socket 5587): `fvread` over the
  emulated USB CAT, every value checked against QEMU's own copy of the store, on the blank store and again after
  the gate seeds it (213 bytes by its own FK P): **16/16**, 13 reads, all allowed, nothing the read covers moved.
* **Not yet on the radio.** Owner, at the bench laptop: serve `web/` (`python web/serve.py`, then
  `http://127.0.0.1:8787/`) in Chrome, section 6, Connect, pick the radio's port. Expected: TH-D74, Frank installed,
  96 words, entry 1 with the owner's call, his DMR id, slot 2, receive / transmit on; P25 / NXDN / favourites as he
  has set them.

### W2 on the real radio (2026-12-22, unattended)

`tools/bench/radio_panel_check.ps1` on the bench laptop: grants `http://127.0.0.1:8787` the TH-D74 (USB `2166:600B`)
by the per-user `SerialAllowUsbDevicesForUrls` Chrome policy, serves `Desktop\FrankWeb`, starts a separate headless
Chrome with a temporary profile, clicks Connect over the DevTools protocol (`tools/bench/cdp_radio_check.py`, stdlib
only), screenshots, then removes the policy, the profile, Chrome and the server (all verified gone). The page now
uses an already-granted Kenwood port before asking (`web/radio.js` `pickPort`, chooser filtered to vendor `0x2166`;
`test_radio_browser.py` 55/55 incl. the granted case). **Result on WX2: every row correct** - model TH-D74, Frank
installed (96 words, DSP running), Menu 610 entry 1 = the owner's call sign, DMR id and P25 id = the owner's DMR id,
NXDN id = the owner's separate NXDN id, slot 2, rx on, tx on, both Frank blocks valid, no favourites saved. Only
reads were sent (`ID`, `FK`, `FK G…` ×11). Screenshot kept locally, not committed (it shows the owner's ids).

## W3: the wizard pages (2026-12-22, no radio writes)

**What.** `web/index.html` is now the install wizard: a step list, then **1 Your details**, **2 Back up**, **3 Patch
and install** (the patcher's five sections, renumbered 3a-3e and otherwise unchanged), **4 Full reset**, **5 Restore**,
**6 Your settings into the radio** (the file route; *Write over USB* is shown disabled until W4), **7 Hotspot
sheet**, and **8 Check**, the W2 panel. The page's guarantees hold: the strict CSP (no eval; the tests poll), no
request beyond the origin, no upload, nothing stored (cookies, local / session storage and IndexedDB are checked
empty), everything in memory. The USB allow-list is untouched: the only radio access is W2's read path.

* **Step 1** (`web/wizard.js`): call sign (Menu 610's key set and length, plus a call-sign shape: a prefix with a
  digit, ending in a letter), memo, entry (automatic = the entry already holding the call, else the one in use),
  DMR id 1-16777215 (a warning unless 7 digits), optional P25 id, NXDN id 1-65535 **refused if it equals the DMR
  id's low 16 bits** and never derived (no NXDN id is allowed, with a warning, and the file keeps what it had),
  timeslot, colour code, up to 8 favourites with `fvfav.Fav`'s limits (DMR 1-16777215, P25 / NXDN 1-65535, YSF
  DG-ID 0-99, WIRES-X 0-99999, M17, label 10). The optional RadioID check is `idcheck.py`'s rule on files the user
  picks (`user.csv` / `DMRIds.dat` / `NXDN.csv`): an id that belongs to another call sign blocks step 6, one that is
  missing is a warning. **Fill from my radio** is `radio.js readRadio()`, the W2 read (the panel's Connect uses the
  same function now), and takes the NXDN id only when the radio has one of its own.
* **Step 2**: Menu 800 instructions (`[MENU] 8 0 0` starts saving at once, per the emulator chapters; `[A/B]` at
  *completed*; `SETTINGS/DATA/mmddyyyy_hhmmss.d74`, month first, as the emulator's saves are named). The picked file
  goes to Pyodide (`radio-worker.js` → `fvradio.d74_inspect` → **`tools/fvd74.py inspect`**, new, copied verbatim
  into the payload like the other tools): exactly 327,936 bytes, `TH-D74` at 0 and 0x10, a version at 8, a store
  that is not blank; reported: version, identity bytes, the six Menu 610 entries, the v1 block / extension /
  favourites states and values, notes (another firmware version, a block that fails its check, bytes at Frank's
  offsets that are not Frank's). **The fourth gate:** `wizard.js` raises `fv-backup` with the result and `app.js`
  adds "a checked backup of your radio (step 2)" to the Patch gate; a bad file, removing the file, or replacing a
  good one with a bad one closes it again.
* **Steps 4 and 5**: the key sequences from W1 (Full Reset: `[MENU] 9 9 9`, two `DOWN`, `ENT`, short `[A/B]`) and
  the emulator's Menu 810 screens; what a full reset clears (all six 610 entries) and keeps (0x0F00-0x0FFF).
* **Step 6, the file route**: `fvd74.edit` writes into a copy of the backup, in the USB write order of *The order
  a write must take* (`fvd74.plan` is the (store offset, byte) list W4 can send with `FK P`): v1 block
  (`plan_v1`: DMR id, slot, receive + transmit bits; a valid block keeps polarity, slot timing and trim; a blank
  one is built by `frankcfg.build`), extension (`plan_ext`: P25 id, 0 = the DMR id; NXDN id only when given; colour
  code; `seal_ext` re-derives `entered` and the check), favourites (`fvfav.plan`, only when rows are given; none
  leaves them), Menu 610 (`plan_mycall`, selection last). It then decodes the copy and refuses to hand it back unless
  every value reads back. Download named like the radio's own saves; the page shows the read-back values and every
  changed offset.
* **Step 7**: the sheet (General callsign / id, DMR colour code and the simplex-hotspot timeslot note, DG-IDs, the
  first P25 / NXDN / WIRES-X favourite as startup host, NXDN id and RAN, P25 NAC from the backup or Frank's default,
  the `MMDVMHost.ini` keys) and the offsets warning; **Print this sheet** prints step 7 alone.

**Tested.**

* `tests/test_fvd74.py`, 19 host tests on synthetic files (`tests/fakeradio.py d74()`: a header of the Menu 800 shape
  and a store of seeded noise outside the fields, N0CALL / 3112345 / NXDN 1234): the edited file decodes back with
  the radio-side decoders to exactly the entered values for a pre-Frank backup, a Frank backup, one with a bad
  extension; **the byte diff is a subset of the written fields plus the check / derived bytes**, the header never
  changes (prefrank 203 bytes, full 27); a valid block keeps every value not entered; TX trim and polarity survive;
  the NXDN id is never derived; entry choice; idempotent; foreign bytes refused; the step order and no mixed
  intermediate state; the CLI.
* `web/tests/test_wizard_browser.py`, headless Chromium, real Pyodide, mock `navigator.serial`: **99/99**: every
  step-1 refusal, the RadioID check, fill from the mock radio (reads only), **the backup gate** (no backup, wrong
  size, wrong header, a text file, good then bad, removed: Patch off; checked: on; with a backup but a waiver or the
  firmware missing: off), the settings file downloaded and verified on the host (values and diff) from two backups,
  the sheet, no request off the origin, nothing stored, no console errors, and a browser without WebSerial making
  the file.
* `web/tests/test_browser.py` now picks a synthetic backup before its gate walk (and first proves three waivers and
  a file are not enough without one): all checks pass, the synthetic patch byte-identical to the native chain.
  `test_radio_browser.py` 55/55. `test_fvweb.py` holds `fvd74.py` byte-equal in the payload.
* `make test`: **505 OK** (23 skipped), was 486.
* Screens, light and dark, synthetic values: `docs/journey/img/wizard_*.png`.

**Needs the radio (W4 or the owner):** whether **Menu 810 loads a file the page made** (it carries the radio's own
header and differs from its backup only in the fields above, and the emulator chapters show 810 does not check the
version or a file checksum; not tried on the radio), and whether 810 puts Menu 610 back (0x2B0 is in a region the
emulator's region table loads). The Menu 800 key sequence is the emulator's; a photo on the radio is still owed
(`feedback: document with screens`).


## W4: step 6 writes over USB, step 8 checks (2026-12-22, emulator; not yet on the radio)

**What.** Step 6's *Write over USB* (Chrome / Edge) and step 8's pass / fail table.

* **The write path** is `tools/fvwrite.py` (new), run verbatim under Pyodide like the other tools
  (`web/py/fvradio.py` `write_plan` / `write`, `web/radio-worker.js` `plan` / `write`). **`plan()`** reads 0x2B0
  (73 bytes, Menu 610) and 0xF00-0xFFF with `FK G` under fvread's READ-ONLY guard and calls **`fvd74.plan`, W3's
  step list, unchanged**, on those bytes: the USB route and the file route cannot disagree about a byte or its
  order (Frank blocks: version FF first, data, check, version last; favourites: magic cleared first, written last;
  610: entry bytes first, selection last). It returns the steps, the snapshot it planned from, and every field old
  → new (`fvd74.decode` before / after). **`execute()`** re-derives the plan from its own snapshot and refuses an
  edited one; puts the write guard on; **re-reads the whole range and stops before the first byte if anything
  moved** (two writers); then sends each step as `FK P<off><cc><nn>` with `cc` = the snapshot with the earlier
  steps applied (never a fresh read, so another writer's byte is a refusal, not an overwrite), skips a byte already
  at its value, takes the read-back from the reply (a lost reply is settled by `FK G` of that byte), and stops at
  the first `C` (refused), `E` (store did not take it) or mismatch. A stop re-reads the range and returns the state
  of each block in words ("Frank settings block: incomplete, so the radio reads it as receive on, transmit OFF")
  and the recovery: write again (only what still differs is written), or Menu 810 with the Menu 800 backup. At the
  end the whole range is re-read and compared byte for byte. `check()` is step 8: fvread's read against step 1.
* **Guards.** Read-only stays the default: `fvread.READ_ONLY` / `web/readonly.js` are unchanged, and every session
  except the write uses them (read, Fill from my radio, the plan, step 8). The write session's guard is
  `fvwrite.WritePort` / **`web/writeguard.js`**: an allowed read, or `FK P` to **an offset in this plan**, which
  must lie in `REGIONS` (0x2B0+73, 0xF00+256) or the guard refuses to be built. FK A/T/K/R/Z, FK N, FK Y/U, MD /
  FV / any set command, and FK P anywhere else are refused before a byte is sent. `web/radio.js` is now one
  `session(msg, gate)` function (open port, gate, one worker call, close); `writePlan` builds its gate from the
  plan's steps **before** the port is opened.
* **The page.** *Write over USB* needs only a valid step 1 and WebSerial. It reads, then shows *What will change in
  your radio* (every field old → new, the notes, the byte count); nothing is written until the box *I have a Menu
  800 backup …* is ticked and *Write these N change(s)* pressed. A plan with no changes says so and writes nothing.
  A plan is dropped when step 1 changes, on Cancel, and after any write attempt (one plan, one write). Progress
  `writing i of n`; then *Written* (the message, each block's state, the bytes) or the stop (message, state,
  recovery). Step 8 shows PASS / FAIL per value from step 1.
* **Command line:** `tools/fvwrite.py PORT --call … --dmr-id … [--nxdn-id] [--p25-id] [--slot] [--cc] [--memo]
  [--entry] [--fav MODE:VALUE[:LABEL]]… [--no-favs]` plans, shows, asks `yes`, writes, checks; `--dry-run`,
  `--check`, `--yes`, `--json`.

**Tested.**

* `tests/test_fvwrite.py`, **20 host tests**, byte-level fake radio (`tests/fakeradio.py`, FK P with `C` / `E`,
  lost replies, a second writer): the plan is `fvd74.plan`'s list byte for byte on three stores; planning sends reads
  only; the W1 order; only planned bytes change and step 8 passes; a second run plans and writes nothing; every
  reply lost, and every third; a second writer mid-write (REFUSED at that byte, its byte kept, nothing sent after,
  state + Menu 800/810 recovery); a store failure; a stop half way through a v1 rewrite reads *bad*, transmit off,
  never a mixture; a change between plan and write (nothing sent); an unplanned change found at the end; an edited
  plan refused; the guard refusing the 30 W2 write / key / transmit commands plus unplanned FK P in Python **and in
  `web/writeguard.js` under node**; the two files carry the same regions and pattern; step 8 rows fail on wrong
  values; the CLI dry run sends no FK P.
* `web/tests/test_write_browser.py`, headless Chromium, real Pyodide, mock `navigator.serial` holding a store with
  the same FK P semantics: **41/41** - plan shown old → new with reads only, confirm off until ticked,
  Cancel writes nothing; the write sends exactly the native tool's FK P lines and ends byte-identical to it; step 8
  all PASS (12 rows); nothing to write the second time; FAIL rows when the radio differs; lost replies; a second
  writer (REFUSED, stops, recovery shown); changed between plan and write (nothing written); writeguard.js refusing
  in the browser; a plan outside the store map refused before the port opens; no request off the origin.
  `test_radio_browser.py` 55/55, `test_wizard_browser.py` 100/100 (now: Write over USB on with step 1 complete, off
  without WebSerial), `test_browser.py` all checks pass.
* **Emulator** `tests/emu/b_webwrite.py` (flash `build/emu/flash.bcat.bin`, CAT socket 5588): setup entry 1 =
  N0CALX (key-up MY `N0CALX`), Frank blocks and favourites blank; `fvwrite` plans with reads only (13 commands, 10
  changes, 203 steps) and writes N0CALL / DMR 3112345 / NXDN 1234 / one favourite through the real FK P in 62 s;
  every command a read or FK P to a planned offset (203 FK P); **whole-store diff (0x50000 bytes): 203 moved, all
  203 planned, 0 unplanned**; fvread reads every value, step 8 11/11 PASS; **the DSP took the block (set_state 1,
  `fv_stat.set_id` 3112345) and the next D-STAR key-up's MY field was `N0CALL`**, no restart; a second plan is
  empty: **16/16**.
* `make test`: **525 OK** (23 skipped), was 505.
* Screens (synthetic values): `docs/journey/img/wizard_light_6_usb_plan.png`, `wizard_light_8_check_pass.png`.

**On the radio (the main session runs this, not the agent).** On the bench laptop, with the radio on its main screen,
nothing else on COM13, `Desktop\FrankWeb` refreshed from this commit (`web/` + `web/payload/` with `fvwrite.py`):

```
powershell -ExecutionPolicy Bypass -File tools\bench\radio_write_check.ps1 -Call <CALL> -DmrId <DMRID> -NxdnId <NXDNID> -Fav "DMR:3101:Alabama" -DryRun
powershell -ExecutionPolicy Bypass -File tools\bench\radio_write_check.ps1 -Call <CALL> -DmrId <DMRID> -NxdnId <NXDNID> -Fav "DMR:3101:Alabama"
```

Other arguments: `-P25Id`, `-Slot 1|2` (default 2), `-Cc` (default 1), `-Memo`, `-Entry 1-6`, more `-Fav`, `-Headed`,
`-Out` (screenshots, default `%TEMP%\frankcheck\write`). Values are arguments only; nothing stores them. It grants the
port by the `SerialAllowUsbDevicesForUrls` policy, serves the page on 127.0.0.1:8787, runs a separate headless Chrome
(temporary profile, DevTools port 9334), drives step 1, step 6 and step 8 (`tools/bench/cdp_radio_write.py`), prints
one JSON object (`state`, `step1`, `plan` with every change old → new, `write` with the message, block states and
every byte written, `check` with the step-8 rows), then removes the policy, the profile, Chrome and the server and
says so. `-DryRun` shows the plan, presses Cancel, runs step 8, and never ticks the confirm box. Exit 0 = every
step-8 row PASS. The same script driven against a local Chromium and the mock radio (dry run: 0 FK P; real: 208
FK P, 12/12 PASS) before commit.

### W4 on the real radio (2026-12-22, unattended, owner approved the write)

`tools/bench/radio_write_check.ps1` on the bench laptop (owner's values passed as arguments at run time). **Dry run 1**
showed the guard working: without `-P25Id` the plan would have cleared the radio's explicit P25 id (same number,
"uses the DMR id"), so the run kept it explicit. **Dry run 2: 1 setting changes - Favourites none -> `*BM 3101
Alabama`, 160 single-byte writes; nothing else.** **Real run: 160 bytes written and read back, whole range re-read
matches, step 8 12/12 PASS** (610 entry 1 = owner's call sign, DMR / P25 / NXDN ids, slot 2, rx / tx on, extension
valid, CC 1, favourite TG 3101 stored as `0x0C1D`). postflash health stages afterwards all ok (module present, DSP
running with the owner's DMR id, stock CAT normal, gate armable), bridge stopped, COM13 free. All Chrome / policy /
profile / server cleanup verified by the script. **Every byte of the write path is now proven on hardware.**


## W5: the user guide (2026-12-22)

`docs/INSTALL_GUIDE.md`: the whole journey in order (what you need, the two ways back, steps 1-8 with what can go wrong
and the recovery at each, the hotspot sheet row by row, the Firefox / Safari file route, going back to stock). Rendered
with the manual by `tools/mkmanual.sh` (16 pages). `docs/MANUAL.md` links it from the wizard section; `docs/QUICKREF.md`
has an eight-row wizard checklist and stays two sides.

* **Page screens** (`docs/journey/img/install_page_*.png`, 15): retaken from the current page by
  `web/tests/test_wizard_browser.py --shots` (100/100) and `test_write_browser.py --shots` (41/41), headless Chromium,
  mock serial, synthetic values. The W3 `wizard_*_6_file` shot predated W4's step 6.
* **Radio screens** (`install_black_*` 23, `install_white_*` 24 with Menu 906 itself): `tests/emu/b_install.py --bg black|white` on
  `flash.b.bin` (USB off; on `bcat` Menu 800 is cut short by a SWRST, `docs/LESSONS.md`), both runs 0 failed. Every key
  sequence in the guide is one the script pressed: `[MENU] 8 0 0` saves at once and a short `[A/B]` closes
  *completed*; `[MENU] 9 9 9`, `DOWN` twice, `ENT`, short `[A/B]` (store byte 0 `04` -> `FF`); `[MENU] 8 1 0`, `ENT`
  on the file, `[A/B]` (Menu 610 back); a number field is left with `ENT` (MENU does nothing there); `F + [*MHz]`,
  six `DOWN` from *Auto (D-STAR)* to the first favourite.
* **Found:** a Full Reset sets Menu 906 back to Black and Menu 810 restores White. In the emulator the Full Reset
  needs two machine resets and Menu 810's *It will restart now* one; the radio restarts by itself.
* **Still owed on the radio:** photos of the automatic restarts after Full Reset and after Menu 810, the 906 Black /
  White behaviour, and Menu 810 loading a file the page made.
