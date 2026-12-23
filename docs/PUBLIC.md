# Going public: what ships, what does not, and why

Decided 2026-12-14; **AMBE+2 decision changed 2026-12-21** (see the next section). Supersedes the first pass at this question, which was framed on the wrong axis — see
"A correction" below.

## What the public download does and does not do (2026-12-23)

For users. The table lives in `docs/PUBLIC_VS_PERSONAL.md`; this is a copy. The rest of this file is the design
record behind it.

| Feature | Public download | Why, and how to get it |
|---|---|---|
| Receive and transmit DMR, P25, NXDN, YSF, M17 | **Yes**, all five | |
| AMBE+2 voice (DMR, YSF, NXDN) | **Yes**, included | We wrote the coder from the patent's published text. US 8,359,197 runs until 2028-05-20 and no patent licence comes with the coder, so using it is your decision. |
| P25 and M17 voice | **Yes** | |
| Call signs on the call screen, DMR and P25 | **No**: you see the id number | RadioID's terms forbid re-publishing their data, so the download carries none of it. Download your own `user.csv` from RadioID and build from source. |
| Call signs, NXDN | **No**: you see the id number | The same RadioID terms. Build from source with your own `nxdn.csv`. |
| Call signs, YSF and M17 | **Yes** | The caller's radio sends its call sign in the signal. |
| Country flag, DMR and P25 | **Yes** | The id's first three digits are the country code. No data needed. |
| Country flag, YSF and M17 (Wires-X rooms too) | **Yes** | Frank reads the call-sign prefix against the ITU's public table of call-sign series. |
| Country flag, NXDN | **Only with your own RadioID NXDN list** | An NXDN id carries no country. Your list supplies it. If the list gives a call sign without a country, Frank uses the call sign's prefix. |
| Favourites and talkgroups | **Yes** | |
| Wires-X | **Yes** | |
| Boot picture | **Kenwood's stock picture** | The page patches the firmware and leaves the picture alone. For your own picture, build from source with `tools/mkupdaters.sh --splash`. |
| TH-D74 emulator | **Not in this download** | The emulator is a separate project with its own download, not yet published. You bring your own Kenwood updater for it too. |
| Writing settings to the radio over USB (wizard step 6) | **Chrome or Edge only** | The page talks to the radio through WebSerial, and Firefox and Safari lack it. In those browsers the page makes a settings file you load with Menu 810. |
| Kenwood code, uploads, a server | **Never** | You supply Kenwood's updater and the page patches it in your browser tab. It uploads nothing, and no server sits behind it. |
| Licence | **Personal use** | You may build, install and run it on radios you own, and send changes back. You may not share builds, or use it commercially without written permission. You operate under your own licence, call sign and ids. `LICENSE` has the full text. |

## The shape of it

**Publish everything, the AMBE+2 coder included, with the patent named.** This repo's licence stays
`LicenseRef-BICAT-Proprietary`.

**2026-12-21, owner decision: ship our clean-room AMBE+2 coder with US 8,359,197 named.** The 2026-12-14 plan kept the
three headers private until 2028-05-20. Two findings changed the options: (1) the "bring your own coder" route does
not work on the radio - mbelib-neo measures ~249 KB on the DSP against a ~40 KB budget, so the only AMBE+2 coder
that fits is ours; (2) open projects in the same position name the patent and publish (mbelib-neo, OpenD74 on this
same radio, DSD-neo, blip25-mbe), and no DVSI enforcement against open-source vocoder software was found. The owner
chose that position. The risk it accepts: a patent covers the method however it is coded, and the US recognises
inducement; no patent licence is granted or held. An attorney's opinion was recommended and remains the way to
settle it.

| Component | Public | Reason |
|---|---|---|
| `src/`, `franken/` `arm/`, `dsp/`, `tools/`, `tests/`, `docs/` | **yes** | ours, no third-party code, no patent |
| `franken/vox_imbe*.h` → **P25** | **yes** | cites US 5,517,511 (1996, long expired); `vox_imbe_enc.h` also cites US 5,715,365 (issued 1998-02-03 on a 1994 filing: expired by 2015, owner's check 2026-12-22) |
| `src/fv_c2.h` Codec 2 3200 → **M17** | **yes** | our own coder |
| `franken/vox_ambe2.h`, `vox_ambe2_enc.h`, `vox_ambe2_tab.h` → **DMR, YSF-DN, NXDN voice** | **yes, with a patent notice** (from 2026-12-21) | ours; implements US 8,359,197 (in force until 2028-05-20); no patent licence; `FV_NO_AMBE2=1` opts out |
| `third_party/mmdvm-rx`, `third_party/mmdvm-nxdn`, `src/fv_voc_neo.c`, `src/fv_perm.h`, `tools/mkperm.c`, and `host/fv_host.c` / `fv_dvnet.c` / `fv_ysfnet.c` when linked with `fv_voc_neo.c` | **yes**, under GPL-2.0-or-later (`LICENSES/GPL-2.0-or-later.txt`) | host-side only; never linked into a radio image |
| `third_party/mbelib-neo` | **a submodule**: a URL and a commit pin (`361e0c1c`), no bytes vendored | upstream's own terms, which are more guarded than one licence: contributions GPL-2.0-or-later, an OP25-derived patch GPL-3.0-or-later, TETRA codebook data under an ETSI reference whose redistribution status upstream calls unresolved. This repository redistributes none of it. |

That row names the directory rather than one component on purpose. It said `third_party/mbelib-neo` until
2026-12-15, by which time `third_party/mmdvm-rx/mmdvmrx.py` (YSF) and `third_party/mmdvm-nxdn/mmdvmnxdn.py`
(NXDN) had joined it - both transcriptions of G4KLX's MMDVM receive paths, kept GPL-2.0-or-later because they
are derived work and are not ours to relicense. They exist because `docs/HEADERS.md` section 8 is the record
of four green tests that watched a defect ship: our receiver shares every convention with our transmitter, so
a loopback decode proves only that we agree with ourselves. These are second implementations, by somebody
else, of the receiver our transmissions actually have to satisfy. **Nothing in `franken/`, `src/`, `dsp/` or
`arm/` includes or links any of them** - checked 2026-12-15 - and any future one belongs under the same roof
on the same terms.

A public build therefore transmits and receives voice in all five modes. Built with `FV_NO_AMBE2=1`, it keeps
**P25 and M17** complete and the full **signalling** layer for DMR, YSF and NXDN - headers, sync, FEC, framing, every
field in `docs/HEADERS.md` - with no AMBE+2 voice coder behind it.

## The patent, stated accurately

**US 8,359,197, "Half-rate vocoder".** Application filed 2003-04-01 (priority US10/402,938). Status: **Active**.
**Adjusted expiration: 2028-05-20** — a substantial patent term adjustment carried it well past the usual twenty
years. Verified against the published record on 2026-12-14, not estimated.

The thing to be clear about, because it is the usual mistake:

> **A clean-room rewrite defeats copyright. It does not defeat a patent.** Patents cover the *method*. Writing our
> own AMBE+2 encoder from the patent's own specification — which is exactly what `franken/vox_ambe2_enc.h` did,
> citing US 8,359,197 eq. [1], [3]-[6] and Tables 2-4 and 6-7 — removes every licensing question and none of the
> patent question.

That is why each `vox_ambe2*.h` header carries a PATENT NOTICE (number, expiry, no licence, user's responsibility)
and `vox_imbe.h` does not. Until 2026-12-21 they were marked PRIVATE instead.

## Why not "bring your own coder" (measured 2026-12-21)

The plan before 2026-12-21 was for a user to point `struct dv_vocoder` at **mbelib-neo** (`src/fv_voc_neo.c`). That
holds for the host tools, not for the radio. Built with the module's own `cl6x` options and linked against only what
`fv_voc_neo.c` calls for AMBE+2, mbelib-neo comes to **~249 KB** of code and tables, without its pffft FFT and needing
a heap the module does not have. A radio coder gets what ours leaves (38,760 B) plus the DSP window's spare room:
about 40-42 KB. OpenD74 fits AMBE+2 differently (it transcodes the radio's own D-STAR AMBE output and uses DSP
memory beyond our window), at about 142 KB. `src/fv_voc_neo.c` stays as the host-side back end and test oracle.

**Measured 2026-12-21: mbelib-neo does not fit on the radio's DSP.** The paragraph above holds for the host tools
(`fv_dvnet`, `fv_ysfnet`, `fv_host`), not for a radio image. Built with the module's own `cl6x` options and linked
against only what `fv_voc_neo.c` calls for AMBE+2 (decode 72/49 + the 2450 encoder), mbelib-neo comes to **~249 KB**
of code and tables (0x52E7C linked, less 64 KB heap, 8 KB stack and ~16 KB TI runtime), and that is *without* its
pffft FFT (stubbed to get a link) and *with* a `calloc` heap the module does not have. The space a user's coder can
have is what our own AMBE+2 leaves when removed: **38,760 B** (`fv_voc_own.obj` 166,176 B vs 127,416 B with
`FV_NO_AMBE2`) **plus FVDDR's free 1,081 B (CW build) / 3,861 B (plain)**, about **40-42 KB**. mbelib-neo is ~6x that.
So "bring your own coder" on the radio needs a coder of roughly our own's size; mbelib-neo is not one. Owner to
decide the public route (see `docs/TODO.md`).

## A correction

The first pass asked whether to split the repo so the vocoder became a separate runtime-loaded GPL module, on the
grounds that a binary combining mbelib-neo with the proprietary engine is a GPL work as a whole.

**That problem does not exist here, and the owner caught it.** `dsp/hook/build.sh` compiles `src/fv_voc_own.c`, and
`fv_hook.c` calls `fv_init(&E, &CFG, fv_voc_own())`. The header of `fv_voc_own.c` says it plainly: *"AMBE+2 and IMBE
by the clean-room coders, Codec 2 3200 by our own coder. No third-party code."* **Nothing we flash links
mbelib-neo** — it appears only in host tools (`fv_dvnet`, `fv_ysfnet`, `fv_host`) and as a test oracle. The
engineering that removed the GPL entanglement was done months ago; the question treated it as still open.

The residual constraint was never the licence. It is the patent, it is narrower than the first pass implied
(AMBE+2 only, not the vocoder as a whole), and it is dated.

## Checklist before the first public push

This tree is the **fresh-history publication tree** the 2026-12-15 pre-publication audit asked for: copied out of
the committed development branch, never a rewrite of it. The three AMBE+2 headers were left out of its first
commits and added, with their patent notice, on 2026-12-21. Item-by-item status, what was excluded and why, the scan results and the decisions still open are in
**`PUBLICATION_CHECKLIST.md`** at the repository root. In short:

- [x] Fresh history (no owner identity, no stray files). `franken/vox_ambe2*.h` were added 2026-12-21 with the patent named.
- [x] No Kenwood firmware, no `.d74`, no `build/` artefact and no patched image in any commit; `.gitignore` refuses
      `*.d74`, `*.exe`, `*.bin`, `*.out`, `*.iq`, `*.raw` as well as `build/`.
- [x] Real call signs and DMR / NXDN IDs scrubbed; published material uses `N0CALL` / `3112345` (NXDN `1234`), and
      other stations heard on the air appear as `N0OP*` / `N0OTHR`.
- [x] **Secret scanning, stated accurately.** The development machine ran `gitleaks protect --staged` as a
      container-wide pre-commit hook. That hook is not part of any repository, sees staged diffs only (never
      history), is bypassed by `--no-verify`, and does not know that a call sign or an IP address is sensitive.
      What actually backs the claim for this tree is a full `gitleaks detect` over its whole history plus a
      targeted grep for identities and private addresses, both recorded in `PUBLICATION_CHECKLIST.md`.
- [x] `docs/PRIOR_ART_OPEND74.md` and `docs/CLEANROOM.md` ship with the repo.
- [x] **A build without `vox_ambe2*.h` compiles** - `FV_NO_AMBE2=1` (Makefile and `dsp/hook/build.sh`), or the
      headers deleted. `tests/test_noambe2.py` copies the tree, deletes them, and asserts the guard cannot go vacuous.
- [x] The README states the patent position in the user's terms, once, without advising them.
- [x] **`LICENSE`**: the FrankenVerter Personal-Use Licence 1.0, approved by the copyright holder 2026-12-22
      (`docs/LICENSE_DECISIONS.md`).
