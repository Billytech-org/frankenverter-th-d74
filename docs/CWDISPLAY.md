# The decoded CW line on the screen: where it goes, and why it is allowed to go there

Written 2026-12-16, after the code, which is the wrong order and is said so plainly: `docs/CALLERID_DISPLAY.md`
was written *before* any drawing code because `docs/PLAN.md` Q16 demanded a safety case first, and this feature
earned the same demand. What makes it acceptable here is that it needed **no new insertion site, no new hook
and no new argument** — it reuses H1, which `docs/CALLERID_DISPLAY.md` section 4 already cleared and a flashed
radio has already run — so the question this file answers is only *which rectangle*, and that question was
answered by measurement before a line of `arm/patch/fv_cwline.c` existed. The measurement is
`TH-D74/docs/journey/raw/m54_tnc_strip_cw_line.txt`.

**Status: built, host-tested and gated in the emulator; never run on a radio.** 412 host checks in
`tests/cwline_test.c` with eight deliberate mutants killed, and 18 checks in `tests/emu/b_cwline.py`, which
passes end to end: the strip draws on the CW band only, its pixels are exactly the font's rendering of the text
H1 says it drew, nothing lands outside the rectangle, the strip is handed to the stock `APRS 12` indicator when
a TNC starts and taken back when it stops, and leaving CW restores the pixels the screen started with.

The emulator earned its keep on the first complete run: it found a bug that all 410 host checks of the time
missed, in which a text change with the strip already up was deduplicated away by the display task and the line
froze at the first eleven characters it ever drew (section 2.1, and
`TH-D74/docs/journey/raw/m54_tnc_strip_cw_line.txt` section 8). That is fixed and both suites now
test for it.

---

## 1. The rectangle

| | |
|---|---|
| Where | **70 x 12 at x 166** on a band's indicator line — band A `y 20`, band B `y 78` (variant 1) or `y 119` (variant 0) |
| Whose it is | **elements 49–54, the built-in TNC indicator**: `APRS 12/96`, `NAVITRA 12/96`, `KISS 12/96` |
| Image ids | `0x1F`–`0x24`, **unique to those six elements** in the whole 55-entry table |
| In which layouts | the **analog** table `0xC01316C8` only — and a band in CW uses that table (measured) |
| How big is that | **eleven characters** at 5 x 7 with one pixel of gap. The largest rect in the analog layout |
| Posted by | `0xC0054364(band)`, and by nothing else in seg0 |
| Free when | the TNC state byte **`0xC235DB44`** is outside `4..7` |

It is the largest rectangle available, it is on the band's own line so the line is implicitly labelled by
*where* it is, and it is analog-only — which is exactly where CW lives.

## 2. The yield rule, and the one-character bug it is written around

```c
tnc = *(volatile uint8_t *)0xC235DB44u;
if (tnc >= 4 && tnc <= 7) { /* the operator is running a TNC: yield */ }
```

**The shipped default of that byte is `0x5F`, which is ABOVE the range.** A test written `tnc >= 4` — the
obvious way to write "is the TNC on?" — reads the default as *TNC running*, yields the strip forever, and the
CW line never appears on any radio in any configuration, with nothing on screen to say why. `tests/cwline_test.c`
check 1 walks all 256 values of the byte for that reason, and the mutant that makes exactly this change dies on
267 of the 408 checks.

Yielding is not theatre. That strip is the only on-screen statement of **which** TNC is running and at what
speed. Hiding it would contradict a thing the operator deliberately switched on — the same argument
`docs/CALLERID_DISPLAY.md` makes about digital squelch, and the same answer: **yield in code, do not ask for
blanket permission.**

### 2.1 Changing the text is not the same as showing it

`kw_elem_post(band, elem, state)` writes a **state**, and the display task draws an element when that state
**changes** and at no other time. The strip's text changes constantly while its state stays at 1, so the obvious
`kw_elem_post(band, 49, 1)` on every text change is a no-op: the task stores the value it already had and draws
nothing. Measured in the emulator - `cwl_posts` climbing 1 -> 44 at 10 Hz with `cwl_draws` stuck at 1 and the
glass still showing the first line.

So a text change drives **3 -> 1**: force-off, commit, draw, commit. That is the same round trip the APRS yield
makes, which is proven on the glass in the same gate run. Posting 3 and 1 before a single commit does not work
and is not used - it leaves the state array back at 1 with no change for the task to find.

The cost is one extra LCD push and at most one frame with the strip blank, at the rate a human sends Morse.

### Where the rule is stricter than it needs to be

`0xC0054364` posts the strip **only on the TNC's own data band** — measured: with APRS on and band B in CW,
`APRS 12` appeared on band A's line and band B's strip stayed empty. So the correct rule is "yield on the data
band", and ours yields on both.

This is deliberate. The data band comes from `0xC000E142`, which is **not a load** — it is `bl 0xC0010824` with
setting id `0x120B`, a call into the settings layer — and calling firmware settings code from the display task
has not been audited for reentrancy or blocking. `0xC235DB44` is a plain byte and needs no audit. The cost is
one configuration (APRS on A, CW on B) that shows no decoded line; the benefit is that nothing in the display
path can block. If the permissive version is ever wanted, the work is to find where the data band is **cached
in RAM**, not to call the getter from H1.

## 3. How a draw happens at all

With the TNC off, stock code posts element 49 state 3 **once** and then never posts again. H1 is therefore never
reached, and waiting to be called would wait forever. So:

1. `fv_cwline_tick` (from `fv_badge_h4`, every 5 ms, deciding at 100 ms) calls `kw_elem_post(band, 49, 1)`.
2. The firmware's `0xC00764C4` builds the draw descriptor, calls `0xC0078498(p, 0)` — **the erase**, which
   repaints the whole rectangle from the background layer — then `0xC0078498(p, 1)`, which is H1.
3. `fv_badge_h1_c` sees `p[6]` in `0x1F..0x24`, hands to `fv_cwline_h1`, which draws the text and returns 1.

This is the mode badge's mechanism exactly, which is why it needed no new safety case. Two consequences worth
stating because the code depends on both:

* **Only ink pixels are written.** The erase has already run, so everything untouched is clean background and a
  short string cannot leave the tail of a longer one behind it.
* **The background is read, not guessed.** An earlier draft of this section ended "there is no background colour
  to guess", and that sentence was the bug. **Menu 906 Background Color** is Black or White; the strip painted
  `0xFFFF` either way, so on White the glyphs were drawn, recorded in `fv_cwl_drawn`, reported by `FK L` — and
  invisible. The owner found it on a flashed radio on 2026-12-16. Because the erase runs immediately before H1,
  the rectangle already holds this theme's background when we get it, and row 0 of the box is never touched by a
  glyph: `fv_cwl_pick_ink` reads the corner and picks white on dark, black on light. `fv_badge_draw` had the same
  assumption in the `0x0000` it used for the hollow of an outlined badge, and reads the corner now too.
* **The erase pass is never ours.** `fv_cwline_h1` returns 0 for `mode != 1`. Intercepting mode 0 would mean the
  rectangle is never cleaned, which is a mutant in the test suite.

## 4. The redraw discipline, inherited whole from the badge

`arm/patch/fv_badge.c` records what it cost to learn this on 2026-12-11: a YSF lock cleared by a channel step
left a stale badge on the panel until the radio was power-cycled, because H4 advanced its cache while the tag
was hidden and the next tick then found nothing to do. The CW line obeys the same three rules:

1. **Decide only while the band's indicator line is up** — `fv_cwl_line_up` asks the mode-tag element for that
   band's own class, which is the one element a band always has.
2. **The shadow is the GLASS, not the decision.** `fv_cwl_drawn` is written by H1 — by the draw actually
   landing — and the tick posts whenever `drawn` disagrees with `want`, not when `want` changes.
3. **Hand the rectangle back.** When the line stops, one `kw_elem_post(band, 49, 3)` — the same force-off stock
   itself uses — and never again until something is drawn.

Rule 2 is the one that is easy to get wrong and hard to see. The display handler **records** a posted state and
draws nothing when the screen is covered by a menu, a pop-up or a transmission; our own gate cannot see that,
because the element state still reads *on*. Compare the shadow against the decision and the post is lost: the
tick after the menu closes finds `want` already equal, posts nothing, and the strip keeps the old text.

**The first version of `tests/cwline_test.c` could not catch this**, because its `kw_elem_post` stub always
drew. The mutant passed all 404 checks. The stub now models "a post while covered records but does not draw",
and check 9b is written against it. That is in this file because a test that cannot fail is worse than no test:
it is a claim of coverage.

## 5. What is on screen

Eleven characters, centred in the 70 x 12 box, in whichever of white or black contrasts with the background
Menu 906 is set to — the **last** eleven of the decoder's 48-character line,
because the new text is at the end. A scrolling window is what a hardware CW reader gives you; eleven characters
holds a callsign or an RST.

The font is ours, not the radio's: `tools/fvfont.py`, 5 x 7, ASCII `0x20..0x5F` — exactly the set
`fv_morse_tree` can emit — generated from reviewable ASCII art into `arm/patch/fv_cwfont_data.h`, 320 bytes.
`seg4 FONT_DATA` holds Kenwood's font and it would look more native, but its format is undecoded and baking its
glyphs into our source is what `docs/LICENSING.md` forbids. 320 bytes against 1,099,396 free is not a trade
worth thinking about. The generator's `--show` renders every glyph back from the bytes it produced, which is
the check that the art became the table.

## 6. What this costs, and what is still open

ARM patch code: `0x8F48` bytes total after the feature. **Zero DSP bytes** — FVDDR is effectively full at 209
free and nothing here goes near it. The line is drawn by the ARM from text the ARM already had.

Open, and none of it blocking:

* ~~**Never run on a radio.**~~ **It runs on one.** 2026-12-16: `TH-D74_V111_FRANK_B_CWLINE2.exe` flashed, and
  the radio answered `FK L25FI T` — band B's strip drawn, holding text. The drawing side of this document has
  been on real glass; nothing below it has changed as a result.
* ~~**Does it decode noise?**~~ **Answered, and the answer was not dits.** The emulator fills the strip with
  `E E E E E` because its Goertzel runs on near-silence (`b_cwaudio.py` measured band B's detector stream four
  orders of magnitude below FM's for the same injected chirp), and that turns out to be an emulator artefact,
  not a preview. The radio with the squelch open **latched**: `key DOWN` on every poll for 21 s, `windows`
  advancing, `lost` 0, and the line frozen at the first two characters it decoded. So the fix was not the
  signal gate this entry had been holding a place for — it was the stuck-mark watchdog in `src/fv_cwrx.h`
  (`docs/CW.md` §3.7). The threshold nobody had a number for was never needed; the number that mattered was
  how long a mark is allowed to run, and the slowest legitimate dah gives it.

  Worth keeping as a lesson about this document's own method: the emulator was right that the strip would show
  *something* on an open squelch, and wrong about what, and the difference between those two was a whole class
  of fix. A behaviour the emulator cannot carry audio for is not a behaviour the emulator can predict.
* **The permissive per-band yield** (section 2), which needs the data band found in RAM.
* **A second line.** Elements 36/37/38 — `STA`, `BCON`, `OBJ` — own another 86 x 12 immediately below, and the
  16 px at `x 150..166` on the first row belong to nobody at all. Together that is two lines of fourteen
  characters instead of one of eleven. It was not taken because the unowned 16 px have no hook that is called
  when they need repainting (reachability is not ownership — `docs/LESSONS.md`) and because the second row is
  three more elements with three more posting routines to read. The room is there; the price is known.
* **Band labelling.** With both bands in CW the line goes on band A and says so only by being there. 70 px will
  not carry a label and a wrong label is worse than none.
