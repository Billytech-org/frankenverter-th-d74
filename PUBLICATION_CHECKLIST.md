# Publication checklist

Prepared 2026-12-20 against the pre-publication audit's must-fix list (M1-M13, run 2026-12-15, re-checked
2026-12-16; the audit document itself is not shipped, because it quotes the identities it asks to remove).

**This repository is local only. It has no remote. Nothing has been pushed from it.** Every owner decision is
now resolved (`docs/LICENSE_DECISIONS.md`, *Owner's decisions, 2026-12-22*); the public home is
https://github.com/Billytech-org/frankenverter-th-d74.

## Refresh 2026-12-26 (Sky Command option, `FK` status fix)

Same method as below: merged file by file three ways from the development tree (base: the source of the 2026-12-25 refresh); one
conflict (`tools/mkupdaters.sh`, both sides kept). Same exclusions as below.

* **Added:** the `FK` queue fix (`arm/patch/fv_cat.c`, `tests/test_catstatus.py`, `tests/emu/b_catq.py`); Sky Command
  (`arm/skycmd/`, `src/fv_sky.h`, `src/fv_skycfg.h`, `tests/sky_test.c`, `tests/test_skycmd.py`, `tools/skyrelay.py`), its supplement,
  quick reference and four emulator screenshots (opened by eye: `N0CALL` only, test frequencies); the web patcher's second variant.
* **Not here:** the Sky Command design record and its emulator gates (they need a development harness), every TH-D75 branch of the code.
* **Scrubbed in the new material:** development paths, work-log references, TH-D75 build branches. The scrubbed tree builds
  `patch.bin` byte-identical to the development tree's, in both variants.
* **Scans, tests, payload:** `RELEASE_NOTES_2026-12-26.md`.

## Refresh 2026-12-25 (source `b-mode` at `d8ca26e`)

Same method: `git show d8ca26e:<path>`, merged file by file three ways (base `273f4dc`, ours = this tree, theirs =
`d8ca26e`); 0 conflicts in 11 files, 1 new file. Same exclusions as below (`docs/STATUS.md` / `TODO.md` changed
upstream and stay out).

* **Added:** the CW receiver power floor (`franken/cw_tone.h` `CW_TONE_FLOOR1`, set in `dsp/hook/fv_hook.c`'s
  release CW-receiver module), `tests/cwfloor_test.c` (in `make test`, built with and without the floor), docs
  (MANUAL 11.4, QUICKREF CW section, CW.md status row); `dsp/hook/build.sh` without build paths (`--symdebug:none`,
  link from `/`, fails on a leftover path; `docs/LESSONS.md`, `docs/STATE.md`); `tests/emu/bemu.py` `BEMU_EXTRA`;
  `docs/CLEANROOM.md` owner decision 2026-12-25 (IC-705 projects).
* **Scrubbed in the new material:** a development-workspace path (`docs/CLEANROOM.md`), the path of the earlier
  public build and a branch reference (`docs/LESSONS.md`), the workspace path in `docs/STATE.md` and in
  `dsp/hook/build.sh`'s comment and leak check (the check now looks for the build directory, `$CGT` and `/home/`;
  seen to fire on the previous module, 149 hits, and to pass on the new one). SPDX tag added to
  `tests/cwfloor_test.c`.
* **Scans:** see `RELEASE_NOTES_2026-12-25.md` and the release handoff: `gitleaks detect --redact
  --log-opts=--all` and `--no-git`: no leaks; the private-item list over the tree and the new commits: 0 hits.
  Example identities in the new material: `N0TEST`, `N0CALL`.
* **`make test` in a fresh clone** (mbelib-neo at the pin): exit 0, Python suite 592 OK / 37 skipped, selftest
  ALL PASSED, `cwfloor_test` OK (and the no-floor build prints the fault). Browser tests on `web/serve.py`: usbch
  19/0, channels 19 ok, wizard 102/102, patcher 61 ok, write 41/41.
* **Payload:** built in a clone at a neutral path. `patch.bin` / `patch.json` byte-identical to the previous
  payload's. `fv_hook.out`: `.text` +32 bytes; `.far`, `.fvstack`, `.const`, `.switch`, `.fardata` moved up 0x20
  (same sizes; `.const` / `.switch` / `.fardata` contents and four stubs differ, as code addresses moved); `.fvstat`, `.fvpub`, the type-2 / type-4 words and `.fvrwstub` identical. A control build without
  the floor is identical to the previous module in all 21 loadable sections. No build path in the module.

## Refresh 2026-12-24, third (source `b-mode` at `96fe633`, plus the docs commit `273f4dc`)

Same method: `git show 96fe633:<path>`, merged file by file three ways (base `a5b533d`, ours = this tree, theirs =
`96fe633`); 2 conflicts (`docs/CHANNELS_IMPORT.md`, `docs/WIZARD.md`: the "coming" wording replaced by theirs).
Same exclusions as below.

* **Added:** wizard step 7 **Write over USB** for channels (`web/py/fvusbch.py`, `web/radio.js` /
  `radio-worker.js` plan and write, `web/writeguard.js` `storeGuard`), `tools/fvstore.py` (the page runs it; also in
  the payload) with `tests/test_fvstore.py`, `tests/test_fvusbch.py`, `web/tests/test_usbch_browser.py`, emulator
  gates `tests/emu/b_usbch.py` and `b_fvstore.py`, the two step-7 USB screenshots (opened by eye: synthetic plan,
  no identities), docs (INSTALL_GUIDE step 7, MANUAL, QUICKREF, CHANNELS_IMPORT 5c-5d, WIZARD). Status mark
  `[radio]`: proven on a real radio on 2026-12-24 (one channel to 600 over USB, 45 bytes, none lost, read back,
  shown after the power cycle).
* **Checked and shipped:** `tools/fvstore.py`, `web/py/fvusbch.py`: nothing owner-specific (no port name, id, host
  name or path; only the approved copyright line).
* **Not here:** `tools/fvme.py` and `tests/test_fvme.py` (a development tool the page does not use; its usage text
  names the development port), `HANDOFF.md`, `docs/handoff/`, `docs/STATUS.md` / `TODO.md`.
* **Scrubbed in the new material:** a branch reference (`CHANNELS_IMPORT.md` 5d, `WIZARD.md`), the path of the
  unpublished `ME` tool (`CHANNELS_IMPORT.md` 4); the example D-STAR repeater call sign in the fvstore tests is now
  the impossible `N0RPTX`.
* **Scans:** `gitleaks detect --redact --log-opts=--all` and `--no-git`: no leaks. The private-item list over the
  tree, the new commits and all history: 0 hits. Example identities in the new material: `N0CALL`, `N0RPTX`. No
  RadioID data tracked.
* **`make test` in a fresh clone** (mbelib-neo at the pin): exit 0, Python suite 592 OK / 37 skipped, selftest
  ALL PASSED. Browser tests on `web/serve.py`: see the release handoff.
* **Payload:** built in a clone at a neutral path (the DSP module's debug data records the build directory and
  the compiler path). Every loadable section of `fv_hook.out` is identical to the previous payload's;
  `patch.bin` / `patch.json` byte-identical.

## Refresh 2026-12-24, second (source `b-mode` at `a5b533d`)

Same method: `git show a5b533d:<path>`, merged file by file three ways (base `b6057ad`, ours = this tree, theirs =
`a5b533d`); 2 conflicts (`docs/MANUAL.md` the Franken-Suite row kept as "a separate project", `web/style.css` both
rules kept). Same exclusions as below.

* **Added:** the codeplug importer, wizard step 7 Channels (`web/py/fvchan.py`, `web/tests/test_fvchan.py`,
  `test_channels_browser.py`, `web/tests/channels/` synthetic samples, `tests/emu/b_chanimport.py`,
  `docs/CHANNELS_IMPORT.md`, the step-7 screenshots), the docs for it (INSTALL_GUIDE, MANUAL, QUICKREF, WIZARD,
  PROGRAMMING / DMR_CHANNELS quick references), `tools/fvwrite.py` channel guard, `tools/postflash.py` PTT band.
* **Not here:** `HANDOFF.md`, `docs/handoff/`, `docs/STATUS.md` / `TODO.md`; `tools/fvstore.py`, `tools/fvme.py`
  and their tests and emulator gates (development tools for the coming USB write, not on the page yet).
* **Scrubbed in the new material:** `docs/CHANNELS_IMPORT.md` / `docs/WIZARD.md`: branch and handoff references,
  and the paths of the unpublished tools.
* **Scans:** `gitleaks detect --redact --log-opts=--all` and `--no-git`: no leaks. The private-item list over the
  tree, `git log -p main` and the new commits: 0 hits. Example identities in the new material: `N0PFXX`, `N0CALL`,
  talkgroups / ids `3199997`-`3199999`. No RadioID data tracked.
* **`make test` in a fresh clone** (mbelib-neo at the pin): exit 0, Python suite 570 OK / 37 skipped, selftest
  ALL PASSED. Browser tests on `web/serve.py`: channels 19 ok, wizard 102/102, patcher 61 ok, USB write 41/41.

## Refresh 2026-12-24 (source `b-mode` at `b6057ad`)

Method as on 2026-12-23: `git show b6057ad:<path>` (never the working tree), merged file by file three ways (base
`db07a5f`, ours = this tree, theirs = `b6057ad`); 2 conflicts (`docs/MANUAL.md`, `docs/QUICKREF.md`, the TCXO
guide reference) resolved to `b6057ad`'s `docs/FREQ_OFFSET.md` pointer. Same exclusions as below.

* **Added:** memory channels keep their talkgroup (merge `cc0e141`: `arm/patch/fv_picker.c`, `fv_menu.c`,
  `src/fv_route.h`, `tests/emu/b_memch.py`, `b_table` T5/T5b, `b_dest`, `tests/pick_test.c`); the manuals (merge
  `b6057ad`): `docs/FREQ_OFFSET.md`, `REPEATERS.md`, `PROGRAMMING_QUICKREF.md`, `DMR_CHANNELS_QUICKREF.md`, MANUAL
  2.3c, QUICKREF, INSTALL_GUIDE, ROUTES; `tools/mkmanual.sh` renders the new quick references.
* **Not here:** `HANDOFF.md`, `docs/STATUS.md` / `TODO.md`, the regenerated `cid3p_*` crops (still development-only),
  the codeplug importer (branch `codeplug-import`, work in progress).
* **Scrubbed in the new material:** `docs/REPEATERS.md`: the hotspot's name and two development-workspace paths to
  the TCXO guide (now `docs/FREQ_OFFSET.md` §8).
* `web/diag.js`: the textarea's inline style moved to `web/style.css` (the page's CSP blocked it; the browser
  tests' "no console errors" check failed on it).
* Scans and `make test`: see `RELEASE_NOTES_2026-12-24.md` and the release handoff.

## Refresh 2026-12-23 (source `b-mode` at `c10d90a`, plus `db07a5f`)

Method as on 2026-12-22: `git archive c10d90a` (never the working tree), merged file by file three ways (base
`1f2545b`, ours = this tree, theirs = `c10d90a`), so every scrub made here survived; 4 conflicts resolved by hand
(`Makefile`, `docs/CALLERID.md`, `tools/mkupdaters.sh`, `tools/postflash.py`). Same exclusions as below.
`db07a5f` (branch `web-fvlogo-payload`, one commit on top of `c10d90a`) adds `tools/fvlogo.py` to the web
payload: `tools/fvupdater.py` imports it since the `--img` splash work, and without it the wizard failed to load.

* **Added:** the country flag from the call-sign prefix for YSF and M17 (`tools/fvpfx.py` from ITU RR Appendix 42,
  `arm/patch/fv_pfx.h`, `fv_pfx_data.h`, `tests/test_fvpfx.py`, `tests/emu/b_cid3p.py`); NXDN caller-ID support
  (`tools/fvcs.py` NXDN table, `tests/data/nxdn_fixture.csv` synthetic, `tests/emu/b_cid3n.py`; public builds and
  the web payload carry it EMPTY, the user supplies `nxdn.csv`); `docs/PUBLIC_VS_PERSONAL.md`, the "what the public
  download does and does not do, and why" table (also in `docs/PUBLIC.md`, MANUAL 1.2, INSTALL_GUIDE,
  `web/index.html#s-does`, README); `tools/mkupdaters.sh --splash` and `tests/test_fvupdater_img.py`;
  the `cid3p_*` emulator crops are NOT published (they showed example call signs that could belong to real stations; the regenerated set is kept in the development tree only).
* **Scrubbed in the new material:** a real NXDN id used as the example (`docs/MANUAL.md`, `src/fv_csb.h`,
  `tools/fvcs.py`, `docs/CALLERID.md`: now `12345` / `XXXXX`), another station's call sign (`docs/CALLERID.md`),
  the internal scraping tool's name (`docs/CALLERID.md`, `tools/fvpfx.py`), a workspace path
  (`tests/test_fvupdater_img.py`, `tools/mkupdaters.sh` splash step, now `TH_D74` / `FV_CALL_FLASH`); the
  owner-only wording in `tools/mkupdaters.sh` became "your own download", with `FV_NXDN_CSV` beside `FV_CS_CSV`.
* SPDX tags added to `tests/emu/b_cid3n.py`, `b_cid3p.py`, `tests/test_fvpfx.py`, `tests/test_fvupdater_img.py`;
  shebang files committed `100755`; `tests/data/PROVENANCE.md` lists `nxdn_fixture.csv`.
* **Not here:** RadioID `user.csv` / `nxdn.csv` (never), `docs/STATUS.md` / `TODO.md`, every path excluded below.
* **Scans of the refreshed repository:** `gitleaks detect --redact --log-opts=--all`: no leaks; `--no-git` over the
  tree: no leaks. Targeted grep (the private-item list, plus workspace / home paths, LAN and overlay-network
  addresses, the scraping tool's name, the scrubbed id and call sign) over the tree and `git log -p main`: 0 hits.
  `strings` over the 20 new PNGs: 0 hits.
* **`make test` in a fresh clone** (mbelib-neo at the pin, no TI compiler, emulator, stock firmware or RadioID
  file): **exit 0**; C tests pass; selftest ALL PASSED; `air_rx.sh` 3 SKIP; `cs-real` SKIPPED; Python suite
  **567 tests OK, 37 skipped**.

## Refresh 2026-12-22 (source `b-mode` at `1f2545b66c9402f9d5af3bc2caf7df09a77db497`)

Method: `git archive 1f2545b` (never the development working tree), merged file by file three ways
(base `feddaad`, ours = this tree, theirs = `1f2545b`), so every scrub already made here survived; 11 conflicts
resolved by hand. Same exclusions as below (the excluded paths' newer versions stay excluded).

* **Added:** install wizard W1-W5 (`web/wizard.js`, `radio.js`, `radio-worker.js`, `readonly.js`, `writeguard.js`,
  `web/py/fvradio.py`, `tools/fvread.py`, `fvd74.py`, `fvwrite.py`, their tests and `tests/fakeradio.py`),
  waiver 4 (your install is your responsibility) and `web/LICENSE.txt`, `web/THIRD_PARTY.txt`, the Wires-X answer fix,
  postflash fixes, `docs/INSTALL_GUIDE.md`, `docs/WIZARD.md`, `docs/DSPMEM.md`, `docs/AMBE_PRIOR_ART.md`,
  `tools/bench/*` (they take every call sign and id as arguments; paths are `$env:USERPROFILE` / `$env:TEMP`),
  117 emulator / wizard / site screenshots in `docs/journey/img/` (all OCR'd, a sample opened by eye: only
  `N0CALL`, `3112345`, `1234` and synthetic `N0GAB`/`N0USH`/`N0DEF`/`N0GHI`/`3131313`/`3150001`/`12345`).
* **`LICENSE`:** approved text, DRAFT line removed (byte-identical to `web/LICENSE.txt`).
* **Scrubbed in the new material:** the owner's DMR id as hex bytes and the NXDN id's byte encoding
  (`docs/WIZARD.md`), the owner's ids in `tests/test_fvmenu.py` (now `3112347` / `1234`), the owner's call sign
  in `docs/WIRESX.md`, another station's call sign and the hotspot's host name (`docs/LESSONS.md`), the private
  GitHub account name and a workspace path (`docs/LICENSE_DECISIONS.md`), a workspace path (`docs/MANUAL.md`,
  `docs/QUICKREF.md`), an internal tool name (`docs/AMBE_PRIOR_ART.md`), private-network wording (`tools/fkcat.py`,
  `tools/catpipe.py`).
* **Withheld:** `docs/AMBE_PRIOR_ART.md`'s section *OpenD74 in detail*: it summarises OpenD74 **source** read in
  the 2026-12-21 clean-room breach (`docs/CLEANROOM.md`); a note stands in its place. Owner may restore it.
* SPDX tag added to `tests/emu/b_sfx.py`; 15 new shebang files committed `100755`.
* `tests/wxeng_test.c` (7.) and `tests/wxarm_test.c` (N) now SKIP with a message when the excluded Wires-X reply
  capture is absent (they failed in a public clone otherwise).
* `tools/mkperm.c` now emits `src/fv_perm.h`'s SPDX line, so `make test` (which regenerates it now that the AMBE+2
  headers ship) leaves the committed file byte-identical instead of stripping its GPL tag.
* **Scans of the refreshed repository:** `gitleaks detect --redact --log-opts=--all`: no leaks; `--no-git` over the
  tree: no leaks. Targeted grep (the same private-item list as before, plus the new items above) over `git log -p
  --all` and the tree: 0 hits in the tree; in history only private-network wording (`tools/`) and the overlay-network
  product's name (this file's M8 row) in the earlier commits, no address. `strings` over every PNG/PDF/binary: 0 hits;
  all 117 new PNGs OCR'd: only test identities. Largest file 317 KB; nothing near 50 MB.
* **`make test` in a fresh clone** (mbelib-neo populated at the pin, no TI compiler, emulator, stock firmware or
  RadioID file): **exit 0**; C tests all pass; selftest ALL PASSED; `air_rx.sh` 3 SKIP; Python suite **525 tests
  OK, 29 skipped**.


## Source and method

* **Source:** first the **committed** tree of `b-mode` at `feddaad`, refreshed 2026-12-22 to `1f2545b` (above), not
  the working tree: that held uncommitted, unverified Wires-X work in progress, and none of it is here.
* **Branches (M13):** only `b-mode`'s content ships. `main` is an older subset of it. `b-arm` (Kenwood
  programming-mode protocol reconstruction `tools/fwprog.py`, `tools/rehearse_update.py`) and `b-mode-t4` were
  **not** copied. Confirmed by the owner 2026-12-22.
* **Fresh history:** one commit, author and committer `FrankenVerter contributors <noreply@invalid>`, no remote. The
  AMBE+2 headers, the owner's e-mail addresses and the stray binary `2` were never in this history.
* `third_party/mbelib-neo` is recorded as a submodule gitlink at the same pin (`361e0c1c`), no bytes vendored.

## Must-fix items

| # | Item | Status | What was done |
|---|---|---|---|
| M1 | AMBE+2 headers in pushed history | **superseded 2026-12-21** (owner: ship with the patent named; headers added with a PATENT NOTICE, `FV_NO_AMBE2=1` opt-out kept; see `docs/PUBLIC.md`). Originally done: | `franken/vox_ambe2.h`, `vox_ambe2_enc.h`, `vox_ambe2_tab.h` excluded; fresh history. The `Makefile` sets `FV_NO_AMBE2` when they are absent and drops the `src/fv_perm.h` regeneration rule (it needs them; the generated file is committed). `tests/test_noambe2.py` now asserts the headers are ABSENT and still proves the guard is not vacuous. The whole host build and `make test` run without them (below). |
| M2 | Owner's call sign / DMR ID / NXDN ID / location | **done** (one owner call, see open decisions) | Every hit reviewed. Owner: `N0CALL` / DMR `3112345` / NXDN `1234`. Other stations heard on the air: `N0OP*`, `N0OTHR`, `N0ABC`. Identifying ids: `NNNN` (the owner's DMR id truncated to 16 bits, from which the DMR id is recoverable) and `XXXXX` (another amateur's NXDN id). Removed: another amateur's name and town, the owner's RadioID town, the owner's id as hex bytes (`docs/STATE.md`). Code: `tests/txframes_test.c` keeps its truncation test with `9999999` as the DMR-sized vector; `src/fv_engine.h` keeps the reasoning without the number; `tests/test_fvcid.py` drops the two literal negative assertions (its `N0`-prefix check already covers the fixture); `tests/test_postflash.py` now asserts every id / call sign in a seed IS the test identity; `tests/callok_test.c` vectors use `N0CALL`-shaped call signs. |
| M3 | Commit author e-mail | **done** | Fresh history with a neutral author. |
| M4 | Stray binary `2` | **done** | Not in `feddaad`'s tree (deleted upstream by `76f6ec1`), so not here; never in this history. Still unidentified in the development repo. `.gitignore` keeps `/[0-9]`. |
| M5 | Off-air recordings and personal captures | **done** | Excluded: `tests/data/air_ysf_ft2d.pcm`, `air_ysf_mmdvm.pcm`, `air_dmr_mmdvm.pcm` (the owner's own transmissions), `tests/data/wx_*.bin` and `WIRESX_FIXTURES.md` (real call sign). `tests/air_rx.sh` skips each missing fixture with a message; the public-domain POCSAG check still runs. New `tests/data/PROVENANCE.md` covers every remaining fixture (W4); `speech_joe_radio.wav` is Piper-TTS synthetic speech (CC0-trained voice, text uses N0CALL). No hotspot backup was ever committed. All 12 `docs/ONAIR_*.md` logs excluded (other hams' call signs and ids, hotspot address). `docs/journey/img/` (50 emulator screenshots) and `docs/gallery/` were checked by eye (a sample of each family and every Franken-Suite screenshot, see *Scan results*): only `N0CALL`, `3112345`, `3112346`, public reflector names. |
| M6 | No LICENSE file | **done: approved 2026-12-22** (LICENSE_DECISIONS), DRAFT line removed. | `LICENSE` drafted 2026-12-21 from the owner's answers: build and use on own radio, contributions back, no redistribution of builds or modified versions, no commercial use without written permission, operator obligations as a licence condition, standard as-is / liability / trademark wording; patents: no licence granted + AMBE+2 notice (audit default; owner did not choose otherwise). User-supplied third-party data. Needs the owner's read (and ideally a lawyer's) before publishing. |
| M7 | README written for a private repo | **done** | Rewritten: what it is, status, what a public build can and cannot do, host build and test, what a user must supply, bring-your-own RadioID, bench tool configuration, safety/legal, patents (2028-05-20), licensing. No "Private / do not publish". The retracted GPL analysis and "projected 2028-05" are gone. |
| M8 | Private network details in `tools/` | **done** | New `tools/fvbench.py`: hotspot, ssh key, known_hosts, CAT port, bench PC, COM port and ssh config all come from `FV_HOTSPOT`, `FV_HOTSPOT_KEY`, `FV_HOTSPOT_KNOWN`, `FV_CAT_PORT`, `FV_BENCH_HOST`, `FV_BENCH_COM`, `FV_SSH_CONFIG` (placeholder defaults `pi-star@pi-star.local`, `127.0.0.1:5590`, `bench`, `COM3`). Applied to `postflash`, `nightrun`, `destrun`, `iqcap`, `iqcal`, `iqdrift`, `bersweep`, `rxsweep`, `txscale`; `frankdest` and `waitradio` take `--host`/`--key` with env defaults. `StrictHostKeyChecking=no` removed (host keys are now checked). Hard-coded development-workspace paths in `Makefile`, `dsp/*`, `tests/*`, `tools/mkupdaters.sh` became `TH_D74` / `FLASH` / `CGT` / `FV_*` variables with neutral defaults. Docs: hotspot name, overlay-network/LAN/Docker addresses, ssh key paths and private workspace paths replaced or removed. |
| M9 | Source files without SPDX tags | **done** | 56 files tagged: own code `LicenseRef-BICAT-Proprietary`; `src/fv_perm.h` `GPL-2.0-or-later` (generated by GPL `tools/mkperm.c`, used only by GPL `fv_voc_neo.c`); `tests/test_nxdn_ts1a.py` `GPL-2.0-or-later` (imports `third_party/mmdvm-nxdn`). Generators `tools/mktaps.py` and `tools/cwcoef.py` emit the tag, so their outputs stay byte-identical (`tools/cwcoef.py` re-checked). Not taggable in-file: `arm/patch/hooks.json`, `patches/r7_string.json` (JSON); they fall under the repository licence. |
| M10 | Overstated gitleaks claim | **done** | `docs/PUBLIC.md`'s checklist rewritten: the container hook is staged-diff only, not in the repo, bypassable, blind to call signs; the claim now rests on the full-history scan and targeted grep recorded below. |
| M11 | IMBE patent claim | **done; US 5,715,365 expired** (issued 1998-02-03, 1994 filing; LICENSE_DECISIONS 2026-12-22) | `docs/PUBLIC.md` names both US 5,517,511 and US 5,715,365 and marks 5,715,365 unverified; `LICENSE` placeholder and README say the same. |
| M12 | `third_party/mmdvm-rx` missing from the plan | **done** | New `third_party/README.md` lists all three components, their licences and their users; `docs/PUBLIC.md`'s table now lists `mmdvm-rx`, `mmdvm-nxdn`, `fv_perm.h`, `mkperm.c`, `host/fv_host.c` (W8) and describes mbelib-neo's guarded upstream terms as a submodule (W7). |
| M13 | Which branches ship | **done: `b-mode` confirmed** (LICENSE_DECISIONS 2026-12-22) | `b-mode` only; see *Source and method*. |

### New since the audit: RadioID data is supplied by each user (owner decision 2026-12-20)

**Done.** Checked: no RadioID export or generated call-sign table was ever committed (`arm/patch/fv_csign.c`
includes a header generated at build time into a temp dir; `tests/data/cs_fixture.csv` / `cid_fixture.csv` are
synthetic `N0...` data). Behaviour now:

* `tools/mkupdaters.sh` takes the user's own `build/cid/raw/user.csv` (or `FV_CS_CSV`). **Without it the build stops**
  with a message saying where the file goes; `--no-callsigns` builds anyway with an **empty** table
  (`FV_CS_CSV=none`, new in `tools/fvcs.py`, tested by `tests/test_fvcs.py`), and caller ID then shows the id number.
* README section *Caller ID call signs: bring your own RadioID data*; `docs/CALLERID.md` section 6.1 rewritten.
* `.gitignore` refuses `user.csv`, `*.cid`; `tests/test_fvcid.py` fails if either is ever tracked.
* Not changed: `tools/fvflag.py`'s `POP` table (per-country DMR registration counts, aggregate figures from
  n6jet.com that cite radioid.net) - see open decisions.

## Excluded, and why

| Path | Why |
|---|---|
| `tests/data/air_ysf_ft2d.pcm`, `air_ysf_mmdvm.pcm`, `air_dmr_mmdvm.pcm` | off-air recordings of the owner's own transmissions |
| `tests/data/wx_cmd_conn_02034_radio.bin`, `wx_reply_conn_alabama_ysfgw.bin`, `WIRESX_FIXTURES.md` | real call sign, private hotspot capture |
| `docs/ONAIR_*.md` (12 files) | on-air logs: other hams' call signs and ids, hotspot address |
| `docs/OWNER_TEST_B.md`, `docs/VERIFY_20261216.md` | owner bench procedures and verification logs with identity / infrastructure |
| `docs/STATUS.md`, `docs/TODO.md` | private session handoff and work queue (hotspot details, NXDN id) |
| `docs/PREPUB_AUDIT.md` | quotes every identity, e-mail and address it asks to remove |
| `docs/superpowers/` | internal AI-session plans and transcripts (W3), ~400 KB |
| `CLAUDE.md` | internal AI-agent working rules with private paths |
| working-tree-only files | uncommitted Wires-X work in progress, `build/`, hotspot backups, `docs/journey/` raw material |

Docs that remain still mention some of these by name (links that do not resolve); the README says so.

## Scan results (run 2026-12-20 on this repository)

* `gitleaks detect --redact --log-opts=--all` (gitleaks 8.30.1): **all commits scanned (2 at the time of writing), ~3.9 MB, no leaks found.**
  `gitleaks detect --no-git` over the working tree: **no leaks found.**
* Targeted `git grep` over **every blob in history** (and `strings` over every `.pcm`/`.wav`/`.png`) for: the
  owner's call sign, DMR id, NXDN id and its truncation, the other stations' call signs, names and towns found,
  the owner's e-mail domains and GitHub account, the overlay-network, LAN and container addresses found by the
  audit, the bench PC's and the hotspot's host names, the overlay-network client path, the
  AI-agent config directory, the development workspace path, the hex encoding of the DMR id: **0 hits.** (The
  pattern list itself is kept out of this repository, since it would republish what it searches for.)
* E-mail-shaped strings in the tree: only the placeholder default `pi-star@pi-star.local`.
* Commit metadata: `FrankenVerter contributors <noreply@invalid>` only.
* Firmware: no `.exe`, `.d74`, `.bin`, `.out`, `.elf`, `.hex`, `.img`, `.iq`, `.raw` file is tracked.
* Not machine-checkable and therefore NOT certified: identities audible or decodable inside media (only the
  public-domain POCSAG capture and synthetic TTS speech remain), and images not opened one by one. Opened here: `docs/gallery/raw/11-13` (Franken-Suite) and `15` (boot logo),
  9 of the 50 `docs/journey/img` files (both montages, wiresx, destfav, cid3d, m63) and `docs/img/m55_main_fm.png`;
  the audit had opened the 10 `docs/gallery/web` cards and two `docs/img` figures. The rest are tiny emulator
  crops of the same screens (most under 310 bytes) and were not opened.

## `make test` in this tree

Run in a fresh `git clone` of this repository, with `third_party/mbelib-neo` populated, no TI compiler, no
emulator, no stock firmware and no RadioID file - the position of a new public user:

* **Exit status 0.** Every C test passed (route, pick, txgate, pocsag 191, cid, cw*, flag, cs, fav, wiresx,
  wxeng, wxarm, trim, sdline, sdpost, txframes 435, txrel 41, e5); `tests/selftest.sh` ALL PASSED on both back
  ends (that run predates 2026-12-21, when the AMBE+2 coder was added: `-v own` was then silent for DMR/NXDN/YSF
  voice; re-run below).
* `tests/air_rx.sh`: 3 SKIP (fixtures not distributed), POCSAG ok, PASSED.
* `cs-real`: SKIPPED (no RadioID download). `cross-check`: ARM ok, `cl6x` skipped (not installed).
* Python suite: **449 tests, OK, 30 skipped** - 17 need the Kenwood V1.11 updater, 5 the stock flash image,
  2 the emulator flash, 2 a RadioID download, 2 `build/fv_dvnet` (not built by `make test`), 1 the AMBE+2
  premise check, 1 a kept hotspot dump, 1 the TH-D74 checkout.
* Fixed on the way: the development repository tracks every file as `100644` (it lives on a filesystem where git
  ignores the mode), so a normal clone could not run `tests/air_rx.sh`. Here the 109 files with a shebang are
  committed `100755`.

### Re-run 2026-12-21, after the AMBE+2 coder was added

Copy of this tree with `third_party/mbelib-neo` populated at the pin: `make test` **exit 0**, 448 tests OK (29
skipped), selftest PASSED on both back ends, and `-v own` now carries voice in all five modes (speaker RMS 1831-2313,
DMR / NXDN / YSF no longer silent). `tests/test_noambe2.py` 5/5 (headers present with PATENT NOTICE; deleting them
still builds; guard not vacuous). DSP module with TI `cl6x`: default build OK, FVDDR free 3,861 B, AMBE+2 symbols
present; `FV_NO_AMBE2=1` build OK, FVDDR free 42,621 B, no AMBE+2 symbols.

## Owner decisions: all resolved (`docs/LICENSE_DECISIONS.md`, 2026-12-22)

1. **Licence text:** approved as drafted (FrankenVerter Personal-Use Licence 1.0); DRAFT line removed.
2. **Copyright notices:** "Billy G. Alexander" kept (already public on the site).
3. **Publication identity:** neutral author `FrankenVerter contributors <noreply@invalid>` kept.
4. **Regional hint:** Alabama defaults kept (public BrandMeister talkgroups and YSF rooms).
5. **`tools/fvflag.py` `POP`:** kept (aggregate public statistics).
6. **US 5,715,365:** expired (issued 1998-02-03 on a 1994 filing).
7. **Branch:** `b-mode`; `b-arm`'s updater-protocol tools stay out.
8. **Stray `2`:** irrelevant here (never in this history).
9. **Host keys:** unchanged; add the hotspot to `known_hosts` before using the bench tools.
10. **Web patcher payload:** includes the AMBE+2 coder (2026-12-21), empty call-sign table.
* **Distribution:** the web patcher at https://billytech.org/ham/kenwood/th-d74/frank/ plus the source at
  https://github.com/Billytech-org/frankenverter-th-d74; waiver 4 (install at your own risk) on the page.
* **Patent (AMBE+2, US 8,359,197):** shipped with the patent named (2026-12-21). An attorney's opinion was
  recommended and has **not** been obtained; the owner accepted that.
