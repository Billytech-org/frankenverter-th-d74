# Caller ID layer 3: the safety case for putting it on the screen

Written 2026-12-14, **before any drawing code**, because `docs/PLAN.md` Q16 says a wider badge needs "a new
insertion site in a function only partly read, a new safety case, and a new way for a stock screen to be left
wrong", and the rule in this repo is that the safety case comes first.

**Conclusion, up front: do not hook `0xC00788D2`. Q16's premise is wrong — that address is not a tag dispatcher
and hooking it would not make our module draw last.** The verification is section 2. There *is* a sound route to
a caller-ID strip, it needs no new insertion site at all, and it is section 5. It also needs one reverse-
engineering answer that nobody has, and until that answer exists the honest state of layer 3 is **designed, not
built**.

Layers 1 and 2 are finished and tested and do not depend on any of this.

---

## 1. What the patch owns today

The display facts, from the author's reverse-engineering notes (R8, not published) and re-checked against
`TH-D74/firmware/segments_v111/seg0_FIRMWARE_00200000.bin`:

| | |
|---|---|
| Framebuffer | `0xC22C7818`, 240 x 180, RGB565, stride 480, 86,400 B. `kw_fb_px(y,x) = 0xC00788C2` |
| Background layer | 8-bit palette indices at `0xC0D00000`, two pages 0xA8C0 apart |
| Element state array | `0xC235A324 + band*0x6E + elem*2`; bit 0 band-hidden, bits 1–2 state |
| Element rect tables | `tab + variant*0x370 + band*0x1B8 + elem*8`, `tab` ∈ {`0xC01316C8`, `0xC0131DA8`, `0xC0132488`} |
| Element draw | `0xC00764C4(band, elem, show, rect)` → `0xC0078498(p, mode)` → `0xC0075990(band, rect)` |
| Our only draw hook | **H1 at `0xC0076566`**, inside `0xC00764C4`, which calls `0xC0078498(p, 1)` |
| LCD push | `kw_disp_commit = 0xC0037D4C` |

The patch draws in exactly one rectangle: **24 x 12 at (52, 20)**, band A's mode-tag element (7–16), and it is
full — `arm/patch/fv_badge.c` puts `DMR`/`P25`/`NXD`/`YSF`/`M17`/`DST`/`FRK` in it. There is no room in it for a
flag, a country code or a call sign.

The rule the repo already paid for, in `docs/LESSONS.md`: **a hook owns a rectangle only if it is the last writer
to it.** Empty in a screenshot is not unowned. And because `kw_disp_commit` pushes the whole picture rather than
one rectangle, *reachability* and *ownership* are different questions: our code can write any pixel it likes and
see it appear, and still have it erased a moment later by code that owns it.

## 2. Q16's premise, checked against the firmware — and wrong

`docs/PLAN.md` Q16, `docs/LESSONS.md`, `tools/fvbadge.py` and TH-D74 chapter 36 all carry one paragraph, written
from one gdb session on 2026-12-11:

> after H1's draw the firmware's tag dispatcher (`0xC00788D2`, a 15-case jump on the state byte at
> `0xC235E2FD`) blits the whole tag row again, past x = 76 … Full names would therefore need a **new hook on the
> dispatcher** so the module draws last.

Disassembled on 2026-12-14 (with the author's disassembler, `tdis.py C00788C2 C0078930`, not published):

```
c00788d2 push {r7, lr}
c00788d4 ldr  r1, [pc, #0xb0]   ; = 0xc235e2fd
c00788d6 ldrb r1, [r1]
c00788d8 bl   #0xc00788e4
c00788dc pop  {r1, pc}
```

**`0xC00788D2` is a four-instruction wrapper around the palette resolver.** It loads the byte at `0xC235E2FD` —
the display *theme* — as the second argument and tail-calls `0xC00788E4`, whose 15-case jump
(`cmp r0,#0xe; bhi; adr r2,#4; ldrb r2,[r2,r0]; add pc,r2`) switches on **r0, the palette number**, not on the
theme byte, and resolves it into one of the nine palette pairs at `0xC235C730`. It returns a palette pointer.
**It writes no pixel, it knows nothing about the tag, and it cannot blit anything.**

`0xC00785B6` is not a function either. It is `adds r5, r5, #2` — the store-pointer advance inside the
erase-to-background loop of `0xC0078498` entered with `mode == 0` (the branch at `0xC00784A8` → `0xC007858C`):

```
c007858c ldrh r1,[r7]        ; p[0] = x
c007858e ldrh r0,[r7,#2]     ; p[1] = y
c0078590 bl   0xc00788c2     ; framebuffer destination row
c0078596 ldrb r2,[0xc235e2fc]; display mode -> which background page
c007859e bl   0xc0079210     ; background source
c00785ee movs r0,#8
c00785f0 bl   0xc00788d2     ; palette 8 (the background), once per ROW
c00785ae ldrb r2,[r6]        ; background index
c00785b2 ldrh r2,[r0,r2]     ; -> RGB565
c00785b4 strh r2,[r5]        ; write the framebuffer
c00785b6 adds r5,r5,#2       ; <- the recorded "blit"
                             ; inner bound p[2] = w, outer p[3] = h, row += 480
```

So the thing that painted black over the badge's extension was **the ordinary erase pass that every element draw
begins with**, bounded to that element's own rectangle, and `0xC00788D2` appeared in the watchpoint's backtrace
only because the erase asks it for the background palette once per row.

Three consequences, all of which change the decision:

1. **A hook on `0xC00788D2` would not make us draw last.** The palette is resolved *before* the pixels are
   written. Returning from it later, or returning something different, changes colours, not ordering.
2. **It is on the hottest path in the display layer.** Once per row of every erase and every palette fill, for
   all nine palettes, everywhere on the radio. Of the ~55 element draws, the menu, the picker, the status bar and
   the frequency digits, all of them go through it. An insertion site cannot be worse chosen.
3. The paragraph's own arithmetic never held: the loop writes from `p[0]` to `p[0]+p[2]`, so a call recorded as
   `x = 52` with a 24-wide rect **cannot reach x = 76**. Somebody read a register at a PC where it did not mean
   what they thought.

`docs/LESSONS.md` now carries this; the four copies of the paragraph are corrected.

## 3. What actually owns x 76–101, also checked

R8 section 5 says "elements 42/43 have zero-size rects, so nothing is drawn at x 76 in DV", and the 12-px strip
at x 76–87 "every screenshot in the journey showed empty". Read out of seg0 with the table formula above:

| table (layouts) | elem 17 | elem 42 | elem 43 |
|---|---|---|---|
| `0xC01316C8` (0–3, analog) | **(76, 20, 26, 12)** | (0,0,0,0) | (0,0,0,0) |
| `0xC0131DA8` (4/5, digital) | (0,0,0,0) | **(76, 20, 26, 12)** | **(76, 20, 26, 12)** |
| `0xC0132488` (6/7, digital) | (0,0,0,0) | **(76, 20, 26, 12)** | **(76, 20, 26, 12)** |

R8's claim is true of the *analog* table only. In the DV layouts the same 26 x 12 rectangle belongs to elements
42 and 43, and R8's own dynamic proof 3 recorded exactly those being forced off in DV ("only elems 43, 29
force-off") — and a force-off runs the erase. That is what blacked out the strip, and it is why eight seconds of
an untouched marker proved nothing: the erase runs on a state change, not on a timer.

**So the strip is owned, by a known element, with a rect in a table this repo already knows how to relocate.**
That is a far better position than "a function only partly read".

## 4. The safety case, question by question

### What would be hooked, and what the stock firmware does there

**Nothing new.** The proposal in section 5 reuses **H1 at `0xC0076566`**, which the patch has hooked since part B
and which has been through the gate suite, the pixel comparisons and a flashed radio. H1 sits inside
`0xC00764C4(band, elem, show, rect)` at its call of `0xC0078498(p, 1)` — the draw pass. `fv_badge_h1_c` already
filters on `band`, on `mode == 1` and on `p[6]` (the image id), hands everything else to `orig_badge_h1`, and
returns 1 when it has drawn the rectangle itself. Extending it means one more image id in that filter and one
more drawing function. The stock behaviour for every other element is byte-identical, which is the property the
existing filter already provides and `b_badge.py` already asserts.

### What happens if our draw runs at the wrong time

The failure modes are the ones the badge already has, and they are already instrumented:

* **Drawn when the element is not on screen.** `0xC0072CA0` records a state and draws nothing when the band is
  hidden or the display mode (`0xC235E2FC`) is not 0 or 6, so H1 is simply not reached. Nothing is painted over
  a menu or a pop-up.
* **Not redrawn when only Frank's state changed.** This is the real one, and it has bitten: on 2026-12-11 a YSF
  lock cleared by a channel step left `badge[0] = 7` and `badge_drawn = 4` on the panel indefinitely, because H4
  advanced its cache while the tag was hidden. `fv_badge_h4` now decides only while `fv_badge_elem_shown()` says
  the tag is up, and posts whenever the screen disagrees with the decision rather than only when the decision
  changes. A caller-ID strip must use the same discipline and the same `badge_drawn`-style shadow, and its
  shadow must include the resolved call sign, not just the mode.
* **Drawn from the wrong task.** H1 runs in the display task, H3 in the UI task, H4 in task 0xF. The caller's
  identity would be produced by whichever context learns it. A pointer to a `struct fv_cid_ent` handed between
  them is a tear waiting to happen; the strip must read a copy made under `fv_irq_off()` (`arm/patch/fv_cache.c`
  already provides it), as `fv_pub_read` does for the DSP's published block.
* **Drawn during a transmission.** Band A's tag is hidden then, so H1 is not reached; but H4 must not advance its
  cache, for the reason above.

### What happens if the database is missing, or corrupt

This is where layer 1's design pays. There are five states and each has a defined screen:

| state | what the strip shows |
|---|---|
| no card, or no `FRANKEN.CID` | the **country** from the ID alone (layer 2), always available |
| header CRC fails, or geometry inconsistent | the country. `fv_cid_open` returns `E_CRC`/`E_GEOM` and the reader is marked dead for the session; no read is ever issued |
| a block read fails mid-lookup | the country. `fv_cid_find` returns `E_IO`, `out` is left cleared, and the next call retries |
| the id is simply not in the database | the country and the number. `FV_CID_MISS`, which is an answer, not a fault |
| the body is corrupt but the header is sound | **a wrong call sign.** Accepted; see below |

Two properties make this safe rather than merely handled. First, **the country never depends on the card**, so
the degraded screen is still informative. Second, **every read is bounded by the header's own counts and by the
file's real length**, both checked at open against a length the caller supplies, so no corruption of the file can
make the reader address memory or blocks outside it. `tests/cid_test.c` constructs each broken header
deliberately — bad magic, flipped bits with the CRC left alone, an index count that disagrees with the record
count, unaligned offsets, an index over the header, a geometry that reaches past the end, an all-zero block, an
all-0xFF block — and a truncated file, and an I/O failure at open and mid-lookup.

**The residual hole, stated plainly:** a file whose 48-byte header is internally consistent and correctly
CRC'd, and whose record array is corrupt, returns the wrong name. `crc_data` is in the header and is *not*
checked at open, because checking it means reading eight megabytes on every mount. This is accepted on the same
grounds as the `gate_calls` hole documented in `arm/patch/fv_cat.c`: the consequence is bounded (a wrong string
in a 26-px box), the detection exists off-radio (`tools/fvcid.py verify`), and the cost of closing it is out of
proportion to the harm. If it is ever worth closing on the radio, the way is a deliberate "verify card" menu
item, not a check on the mount path.

### How a stock screen could be left wrong

Three ways, and only the third is new:

1. **A stale strip.** The H4 cache bug above, in a new place. Mitigated the same way, and it must be a row of
   the gate suite before anything is flashed.
2. **A torn identity.** A call sign half-updated between tasks. Mitigated by copying under interrupts-off.
3. **A stock indicator hidden. ANSWERED 2026-12-15 (chapter m52) - elements 42 and 43 are the DV digital
   squelch indicator**, the digital line's counterpart of the analog tone/CTCSS/DCS slot, in the same box.

   | Element | Image id | Draws | Menu 620 Digital Squelch |
   |---|---|---|---|
   | 43 | `0x13` | `DCS` | Code Squelch |
   | 42 | `0x91` | `CCS` | Callsign Squelch |
   | - | - | blank (43 forced off) | **Off - the shipped default** |

   All three states are captured in `TH-D74/docs/journey/img/m52_strip_three_states.png`
   (`PTT H DV` / `PTT H DV DCS` / `PTT H DV CCS`), and corroborated independently by two screenshots that were
   already in the repo unnoticed from the channel-record session, `chrec_dsq_n1_p42.png` and
   `chrec_dsq_n2_p07.png`, on a memory channel in a different layout.

   The code path is one function, `0xC005428E`, the only place in seg0 that posts elements 0x2A/0x2B: it reads
   `[0xC235D3C8 + band*20 + 0xC]`, posts element 0x2B state 1 for 7, element 0x2A state 1 for 8, and otherwise
   forces 0x2B off - which is the erase R8 saw. That byte comes from channel record `+0x0E & 3` (chrec's
   measured *0 Off, 1 Code Squelch, 2 Callsign Squelch*) mapped to 6/7/8.

   **Two corrections to this document fall out of it, and both would have broken an implementation written from
   the old text:**

   * **Element 42's image id is `0x91`, not `0x94`.** `0x94` is element **44**, the `DATA` indicator at x 150 -
     an H1 filter written from the old line would have replaced the wrong icon. And `0x13` is shared with
     analog element 19, so filtering on the image id alone would also kill the **FM** DCS indicator:
     **filter on the element id.**
   * **The rect entry's `w` and `h` are bytes, not halfwords** - `u16 x, u16 y, u8 w, u8 h, u16 pad`. Unpacking
     four halfwords yields `w = 3098` for every 26 x 12 element, which looks like plausible garbage rather than
     an obvious error.

**Verdict on `(76, 20, 26, 12)`: conditionally safe - free only while Digital Squelch is Off.** This is not a
cosmetic clash. Digital squelch is a **mute**, and that box is the only on-screen sign that the radio is refusing
to unmute non-matching traffic. Drawing a caller-ID flag there for a station the radio is simultaneously muting
would contradict an indicator, not merely hide one.

So do not ask the operator for blanket permission - **yield in code**. `fv_badge_h1_c` draws the strip only when
`[0xC235D3C8 + band*20 + 0xC]` is neither 7 nor 8, and otherwise hands the draw to `orig_badge_h1`: one load, one
compare, no stock indicator ever hidden, and the strip present in the default configuration.
`fv_badge_h4`'s shadow gains that byte as an input.

**Still unmeasured, and cheap to settle on the next patched build:** whether Frank's own modes take this same
draw path. They are the DV class so they should, but that is inference. Band B's copy of the strip is also
unexamined, and what "CCS" abbreviates is unknown - no three-letter form appears as a string in seg0.

## 5. The design, for when that answer exists

**The strip:** element 42 or 43's rectangle, **26 x 12 at (76, 20)**, drawn through the existing H1 hook by
extending `fv_badge_h1_c`'s image-id filter, and posted by extending `fv_badge_h4` with the resolved identity in
its shadow. No new insertion site, no new function, no new task.

26 x 12 holds either:

* a **16 x 11 country glyph** with five pixels to spare, which is why `tools/fvflag.py` draws them at 16 x 11; or
* a **two-letter country code** in the badge typeface (2 x 6 px + a gap = 13 px) for the 190-odd countries whose
  flag does not survive the size, with room for a separator.

**The call sign and the name do not go here.** They go where the firmware already draws them, and that is the
other half of the design and the better half:

> Frank fabricates the whole D-STAR header it presents to the stock receiver (`src/fv_dstar.h`, `fv__present`):
> MY = the caller's numeric ID, suffix = the mode, UR = the talkgroup, RPT2 = CC/NAC/RAN/CAN. The ARM then draws
> MY on the call screen **with no patch at all**. Put the resolved call sign in MY instead of the digits and the
> radio shows `N0CALL` where it shows `3112345` today, with **zero new drawing, zero new insertion site, and no
> new way to leave a stock screen wrong** — the field is already entirely ours to fill.

That is the single highest-value, lowest-risk piece of this whole feature, and it is blocked on one thing only:
the resolved string has to reach the code that fills the header, which runs on the DSP, from the lookup, which
must run on the ARM because the DSP is 98.1 % full. `fv_rt` (32 bytes at `0xC016E020`) is the existing ARM→DSP
channel and it is full; widening it means `src/fv_pick.h`, which other work is in. **Design it as a second
shared block, not as a change to `fv_rt`.**

**Prerequisites, in order:**

1. Identify elements 42 and 43 (emulator; one session).
2. Decide with the owner whether a caller-ID strip may cover them.
3. A read-a-block primitive — `docs/CALLERID.md` section 3 route 2 or 3.
4. An ARM→DSP identity block, for the MY substitution.

**Nothing to be done blind:** a new hook on `0xC00788D2`; drawing anywhere outside an element's own rectangle;
widening `fv_rt`; driving the MMC/SD controller alongside the stock driver.

## 6. The judgement asked for

**Is the display hook safe to attempt?**

*As `docs/PLAN.md` Q16 frames it — a new hook on the tag dispatcher at `0xC00788D2` — no, and not because it is
risky but because it is wrong.* That address resolves palettes; it is called once per row by every erase on the
radio; and hooking it would not give us the draw ordering it was supposed to. Q16 should be closed, not scheduled.

*As section 5 frames it — the existing H1 hook, an element whose rectangle is in a table we already relocate, and
a field in a header we already fabricate — yes, it is safe to attempt, after one bench session.* It needs no new
insertion site at all, which was the thing that made Q16 frightening. What it does need is the answer to what
elements 42 and 43 say, because drawing over an unidentified indicator is the one failure in this document that
cannot be mitigated by code.

So: **layers 1 and 2 ship now. Layer 3 is designed and specified here, and is not built, because it is one
measurement and one shared block away from being ordinary work instead of a gamble.** A bricked radio is not an
acceptable price for a flag, and neither is a stock indicator silently covered up.

---

## 7. Built: step (c), 2026-12-18

**The caller's country is drawn in the box, as §5 designed it, under the owner's conditions.** `[built]`: in the
CWRX image and gated in the emulator on both backgrounds; not flashed.

* **Code:** `arm/patch/fv_flag.c`. The table is `arm/patch/fv_flag_data.h`, GENERATED by
  `python3 tools/fvflag.py arm/patch/fv_flag_data.h`. `tests/test_fvflag.py` fails if the committed copy is stale,
  or if any table word trips armbuild's local-RAM lint. That lint refused the first build: `fv_cc_glyph` used to
  hold -1 for "letters", and two adjacent 0xFF bytes form `0xFFFF00FF`. It is now glyph+1, with 0 meaning letters.
* **No new insertion site.** H1's trampoline also passes `r6`, the element draw's rect-table row (callee-saved
  across the erase). `fv_flag_elem_of` turns that row into the element id, so the filter is **element 42/43**,
  not image 0x13/0x91. H4's 100 ms tick calls `fv_flag_tick(shown, recent)`. `shown` is the badge's own
  `fv_badge_elem_shown()` gate, and `recent` is the badge's `d.recent`.
* **What shows:** the country of the call in `fvp_pub.recent_mode` when that is DMR or P25 and `fv_stat.last_mode`
  agrees. It is a 16 x 11 flag at (81, 20), or the ISO alpha-2 code at (82, 22) in ink picked from the background
  the erase left. NXDN, YSF, M17, D-STAR, ids outside the scheme and unallocated MCCs draw nothing. (Since
  2026-12-22 NXDN draws the country RadioID's NXDN registry gives: §9.)
* **When it clears:** with the badge's recency window, ten radio seconds after the last frame, or at once on a
  channel step. The tick force-offs element 43, which is the stock erase.
* **Menu 620:** while the squelch byte is 7 or 8, H1 hands the draw to stock and the tick posts nothing. If 620 is
  switched on while the flag is up, the tick takes the box back and re-posts 43 (or 42) itself. Stock's own post
  of 43 state 1 would be a no-op over our state 1, so without that the flag would stay over a mute indicator.
* **Cost:** ARM code 0xA7BC → 0xB9A8 bytes (+4,588). The DSP module is byte-identical (seg2 `cmp` equal to HOLD65's).

**Gates:** `tests/flag_test.c` (1,073 checks; compiled from `fv_flag.c` itself; mutants killed: squelch gate,
transition, ink, shown gate, yield, retry budget, element arithmetic) and `tests/emu/b_cid3c.py`. Crops are
`docs/journey/img/cid3c_*_x4.png`.

**Measured in the emulator, not inferred:**

* While the call screen is up, element 43 reads state 0, just as the tag does. The stock call screen takes 43 down
  too, so the box holds the call screen's pixels (286 of 312 changed) and no flag draw happens while it is up.
* After the call screen, 43 still reads 0, so the tick (which sees the element off) re-posts it and the flag
  returns with the new caller.
* On White, a flag's white parts merge into the background (the US white stripes, the white of a Nordic cross).
  On Black, black bands do the same (Germany's top band). The flags are left unframed, because a 1-px frame
  would need 13 rows and the box has 12. The two-letter codes are inked for contrast and never merge.

Band B (76, 78) is left stock: H1 filters on band 0.

## 8. Built: step (d), 2026-12-19

**The caller's call sign is in MY, as §5 designed it: zero new drawing, zero new insertion site.** `[built]`: in the
CWRX image and gated in the emulator on both backgrounds; not flashed.

* **ARM:** `arm/patch/fv_csign.c`. The table (every id of the US MCCs 310-317, 76,836 call signs from RadioID.net's
  list, 385,464 bytes) is generated by `tools/fvcs.py` into armbuild's gen directory; source, format, coverage and
  the licence note are in `docs/CALLERID.md` §6.1. `fv_cs_tick` runs on H4's 5 ms call: a new DMR/P25 caller in
  `fv_stat` is looked up and the answer published.
* **The second shared block** (`src/fv_csb.h`, `0xC016E180`, its own 128-byte line in the patch header area;
  `patch.ld` asserts the address). `fv_rt` is untouched. It holds one answer, `{id, call sign or none}`, with an
  odd/even `seq` and a check word over every field; the DSP believes it only for the caller it is presenting.
* **DSP:** `fv__start` / `fv__csign` in `dsp/hook/fv_hook.c`. For DMR and P25 the header waits for the ARM's answer
  for that id, at most `FV_CS_WAIT` (0.2 s), with the voice held in the speaker FIFO, then MY = the call sign
  (space-padded to 8, `src/fv_dstar.h`), or the number when the table has none, when the answer did not come, or
  when there is no block (an older ARM patch). NXDN (until §9), YSF, M17 and D-STAR never look. While it waits, `fv_stat`'s
  `pres_state` reads **5** (D's own states are 0-4), so `FK C` and the gates can see the wait. The message line keeps the full
  number. Cost: FVDDR **2,417 -> 1,865** bytes free in the CW receiver build, **3,197 -> 2,645** in the plain one.
* **Not changed:** the flag (step c), the badge, the picker, transmit, the TX-release path, `fv_rt`, `fv_stat`
  (still 96 words; MY is read back from the existing `hdr`), `fv_pub`. `fv_astat` gains its 32nd and last word,
  `cs_pub` (answers in the low half, call signs found in the high half).

**Measured in the emulator** (`tests/emu/b_cid3d.py`, CW receiver image with the fixture table, DSP at 0.163 x real
time; all 55 checks pass):

* The stock call screen reads **`N0CALL  /DMR`** for 3112345, on Black (white text on the dark green call screen) and
  on White (black on light green): MY is 8 wide, so a 6-character call sign leaves two spaces before the suffix.
  3112346 (not in the table) reads `3112346 /DMR`, as before. P25 3112345 reads `N0CALL`. NXDN 12345 and YSF
  `N0CALL` are unchanged, and neither publishes an answer.
* Normal calls never showed the wait (`pres_state` 5 not seen at a 0.5 s poll): the ARM had answered before the
  header was due. Presentation came 4.8-7.2 s wall (0.8-1.2 s DSP) after the call file started.
* **Torn answer left torn** (check word off by one bit): the wait was seen, the header came 1.37 s wall
  (~0.22 s DSP, `FV_CS_WAIT`) later, MY = the number, `JUNK1` never appeared. After the block was repaired, the next
  call from the same id read `N0CALP`.
* **Late answer** (torn, then repaired the moment the wait was seen): repaired 0.08 s wall after the wait began, the
  header followed 0.14 s later with `N0CALP`.
* The country flag still drew the US flag after the call on both backgrounds; `cs_pub` ended at 7 answers, 5 found.

**Gates:** `tests/cs_test.c` (the radio's C over every id of the range, torn mixtures, the tick, MY in a real
header; run against the fixture table and, when the download is present, the real one), `tests/test_fvcs.py`, and
`tests/emu/b_cid3d.py`. Crops are `docs/journey/img/cid3d_*_x4.png`.

## 9. Built: NXDN call signs and countries, 2026-12-22

**An NXDN caller's call sign is in MY and its country is in the flag box, both from a second table: RadioID's NXDN
registry.** `[built]`: in the CWRX image and gated in the emulator on both backgrounds; not flashed. Format, size,
source and the room arithmetic are in `docs/CALLERID.md` §6.2.

* **ARM:** `fv_csign.c` gains `fv_nx_lookup` and `fv_nx_country` over `fv_nx_*` (shared page search and decode with
  the DMR table), and `fv_cs_tick` answers for NXDN too. `fv_flag.c`'s `fv_flag_country(FVP_NXDN, id)` returns
  `fv_nx_country(id)` (an out-of-range number is refused), and `fv_flag_decide` accepts NXDN.
* **The block's id is a key** (`fvs_csb_key`, `src/fv_csb.h`): NXDN answers carry bit 24 (`FVS_CSB_NXDN`), so an
  NXDN unit and a P25 unit with the same number never take each other's answer. No layout change.
* **DSP:** `fv__start` waits for NXDN as for DMR/P25, under the key. Cost 32 bytes of FVDDR in both builds.

**Measured in the emulator** (`tests/emu/b_cid3n.py`, CW receiver image with `tests/data/nxdn_fixture.csv`, DSP at
0.173 x real time; 51 checks, all pass): the stock call screen reads **`N0NXA   /NXDN`** for NXDN 12346, `N0NXB` for
12347 and `N0NXC` for 12348, and `12345` for an id not in the table, on Black and White (12346, 12347). After the
call the box showed the US flag (12346), the German flag (12347) and the letters `GB` (12348); nothing for 12345.
P25 12346 kept its number and was answered under the bare id, none found: the NXDN registry did not leak into P25.
The wait (`pres_state` 5) was never seen at a 0.5 s poll: the ARM had answered before the header was due.
`cs_pub` ended at 7 answers, 5 found. Crops are `docs/journey/img/cid3n_*_x4*.png`. `b_cid3d.py`'s NXDN row now
expects one answer under the NXDN key, none found, for 12345.

