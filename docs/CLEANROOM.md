# Clean-room protocol for OpenD74-adjacent work

Adopted 2026-12-14, when `github.com/cspencer49519/OpenD74` (GPL-2.0-or-later) was found to be solving the same
problem as this repo. This repo is proprietary and is being prepared to go public. That combination makes the
boundary worth writing down properly rather than relying on good intentions.

## The rule

**Nobody working on this repo reads OpenD74's source code.** Not `trim.c`, not `walk.c`, not `hook.c`, not their
mode files. Not to "see how they did it", not to check an address, not out of curiosity.

What may be read: their `README.md`, `PLAN.md`, `research/*.md`, their issue tracker, and anything else that
*describes behaviour, measurements, register addresses or protocol facts in prose*. Those are specifications and
findings, not expression.

## Why this exact line

Facts are not copyrightable: that a register lives at `0x118280CF`, that a radio measured 470 Hz low, that a
hotspot wants 108 symbols of delay — none of that can be owned, and their research notes state such things
plainly. Expression is: the function that acts on them. Reading prose and implementing from it keeps the two
apart. Reading their code and then writing our own version of the same function does not, however sincerely we
intend to write it fresh.

There is a second, more practical reason. We are going public. Anyone will be able to diff the two repos. The only
answer that holds up is a contemporaneous record showing what was read and when — which is what this file and the
commit messages are for.

## The record so far

| Date | Who | Read | Not read |
|---|---|---|---|
| 2026-12-14 | Claude (this session) | `README.md`, `PLAN.md`, `research/ROADMAP.md`, `research/tx_rekey.md` (headings + first ~4.5 KB), repo metadata and file listing | **No `.c` or `.h` file from OpenD74, at any point** |
| 2026-12-16 (morning) | Claude | `README.md` again (582 lines, searched for *CW* / *Morse* / *keyer* — no occurrence), the known-issues list, and repo metadata: last push `2026-12-14 06:58Z`, 32 stars / 9 forks. This is the read behind the freshness note at the top of `docs/COMPARISON.md` | same — no source file of theirs |
| 2026-12-16 14:2x | Claude | the **commit list** at `/commits/main/` — 16 commits, subject lines for all of them, and the body of the newest (`00a5a42`, V0.05b MMDVM hotspot mode) — plus the repo landing page's file listing and sidebar counts (32 stars / 9 forks, unchanged). Fetched through the Firecrawl route. Commit messages are prose descriptions of behaviour and are inside the line this file draws | same — **no `.c` or `.h` opened, no file viewer, no raw.githubusercontent URL** |

| 2026-12-21 | Claude (a research subagent briefed by the main session) | **BREACH OF THE RULE ABOVE.** The main session asked a subagent to study how OpenD74 fits AMBE+2 on the DSP and told it "facts only, do not copy code" - which is not this file's line. The subagent cloned the repo (HEAD `749cd9d`) and **read source**: `dmr/dsp/link.ld`, `dmr/dsp/hook.c` (around 2503-2510), `dmr/dsp/Makefile`, `dmr/vocoder/voc.c`, `dmr/vocoder/xcode/ambe_xcode.c` (header + 82-160), `xcode/xc_dsp.c`, `xcode/xc_sys/stdlib.h`, `dmr/codec2/c2_alloc.c`, `mini_libc.c`, `dmr/vocoder/neo/SOURCE`, and **compiled** their vocoder sources with our `cl6x` to measure size. Also read prose (`README.md`, `PLAN.md`, `research/d75_dsp.md`, `research/term_modes_rx.md`, `research/modes_protocols.md`). The main session read only the subagent's summary (formerly in `docs/AMBE_PRIOR_ART.md`, "OpenD74 in detail"; not in the public tree). | **Consequences, decided in the same session:** (1) the clone and the build scratch were deleted; (2) **no FrankenVerter code may implement a D-STAR-to-AMBE+2 transcoder or any other mechanism described in that summary** unless the owner decides otherwise in the open; (3) the memory regions used in `docs/DSPMEM.md` are facts also stated in their prose (`PLAN.md`, `research/*.md`) and were verified independently on our image by static analysis and emulator runs - they stand; (4) our AMBE+2 coder (`franken/vox_ambe2*.h`) predates this read and is unaffected. |

Nothing has been read since, and nothing should be without adding a row here. **The rows above are the whole
record**: any read not in this table did not happen, and any read that happens later goes in before the session
that made it ends.

## What we took, and from where

Three facts, all from their prose, all independently motivated by our own measurements:

1. **A digital-only TX frequency trim is worth having.** Their README describes the symptom and the fix. Our own
   `m42`/`m44`/`m45` had already measured −3.03 ppm on transmit and `m45` had already named the fix; we simply had
   not built it. See `docs/TRIM.md`, which derives the whole design from our measurements, not theirs.
2. **The D-STAR generator will not send EOT until its slow-data payload drains**, and the registers involved. This
   is a fact about Kenwood's firmware. We will confirm it against our own emulator before acting on it.
3. **Duplex hotspots hear worse while transmitting** — checked and found not to apply to us (`Duplex=0`).

We did **not** take: their trim algorithm, their walk implementation, their menu code, their mode
implementations, their flasher, or any constant that we have not re-derived or re-measured ourselves.

## Attribution

Taking a fact from a GPL project's documentation creates no licence obligation, but it does create an
intellectual debt. Pay it in public: `docs/PRIOR_ART_OPEND74.md` credits them by name and URL for what they found
first, and the commits that act on their findings say so. When this repo goes public that file goes with it.

## Where their code may legitimately be read

If we ever want to *use* their code rather than their findings, the route is a separate GPL module with its own
tree and its own licence header — the same structure already used for `third_party/mbelib-neo` and
`third_party/mmdvm-rx`. That is a deliberate decision with a licence consequence, taken in the open, not a thing
that happens by reading.

Note that no such module is needed for the vocoder: nothing we flash links third-party code at all. See
`docs/PUBLIC.md`.

## Owner decision 2026-12-25: IC-705 open-firmware projects may be read

The owner allowed reading three IC-705 open-firmware projects: **va3bpf Open705
(MIT)**, **bwattendorf ShackBox (MIT, a fork of Open705)** and **sq6emm open705 (GPL-3.0)**. MIT code may be adapted
with attribution (THIRD_PARTY / NOTICE in the same commit, source named). GPL-3.0 code is read-only for ideas: no code
from it may be copied or translated into FrankenVerter. The ban on **OpenD74** and any other third-party TH-D74 / TH-D75
firmware project stands unchanged.
