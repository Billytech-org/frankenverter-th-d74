/* fv_cwline.c - the decoded CW line, on the screen, in the built-in TNC's indicator strip.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 *
 * WHERE THIS DRAWS, AND WHY IT IS ALLOWED TO. The whole safety case is
 * the emulator project's m54 notes (not published) and docs/CWDISPLAY.md; the four facts this file
 * depends on, each measured, not assumed:
 *
 *   1. The 70 x 12 rectangle at x 166 on a band's indicator line - the largest in the analog layout - belongs to
 *      elements 49..54, the TNC indicator ("APRS 12", "NAVITRA 96", "KISS 12", ...). Their image ids 0x1F..0x24
 *      are unique to them in the whole 55-entry table, so filtering H1 on p[6] is unambiguous here.
 *   2. A band in CW uses the ANALOG rect table. The table is chosen from the byte at 0xC235E1C0 + band, which
 *      read 2 with band B in CW; it is NOT the mode class, which is 6 for CW, and confusing the two puts CW in
 *      a table where this rectangle does not exist at all.
 *   3. The TNC state byte is 0xC235DB44. 4..7 means the stock strip is up; the shipped default is 0x5F, an off
 *      sentinel that is ABOVE the range, so the yield test must be `4 <= c && c <= 7` and not `c >= 4`. With
 *      `c >= 4` the line would never appear and nothing about the radio would say why.
 *   4. With the TNC off, stock code posts element 49 state 3 once and then never posts again - so H1 is never
 *      reached and we cannot draw by waiting to be called. We post the element ourselves and intercept our own
 *      draw. That is exactly what fv_badge.c already does for the mode tag, so the mechanism is proven.
 *
 * THE RULE, AND WHY IT IS STRICTER THAN IT HAS TO BE. We yield the rectangle whenever the TNC is running, on
 * EITHER band, although 0xC0054364 posts the strip only on the TNC's own data band (measured: APRS on with band
 * B in CW put "APRS 12" on band A's line and left band B's strip empty). The permissive rule needs the data
 * band, and the data band comes from 0xC000E142, which is a call into the settings layer rather than a load.
 * Calling firmware settings code from the display task has not been audited, and 0xC235DB44 needs no audit. The
 * cost is that APRS-on-A plus CW-on-B shows no decoded line; the benefit is that nothing here can block.
 *
 * THE REDRAW DISCIPLINE IS THE BADGE'S, FOR THE BADGE'S REASON. fv_badge.c records what it cost to learn that a
 * cache advanced while the element was hidden loses the redraw for good (2026-12-11: a stale YSF badge that sat
 * on the panel until the radio was power-cycled). So: decide only while this band's indicator line is up, keep
 * a shadow of the TEXT ACTUALLY DRAWN rather than of the decision, and post whenever the screen disagrees with
 * the decision - not only when the decision changes.
 */
/* THE HOST SEAM, as arm/patch/fv_cw.c has one and for the same reason: a model of the drawing rules agreeing
 * with another model of them proves nothing, so tests/cwline_test.c compiles THIS FILE and supplies the three
 * things it cannot have on a host - the TNC state byte, the element state array and a framebuffer. The real
 * build is unchanged: the #else arm is the measured addresses. */
#ifdef FV_CWLINE_HOST_TEST
#include <stdint.h>
#else
#include "fv_kw.h"
#endif
#include "fv_cwfont_data.h"

/* ---- the measured addresses and geometry (m54) ------------------------------------------------------------ */
#ifdef FV_CWLINE_HOST_TEST
extern uint8_t  fv_cwl_t_tnc;
extern uint16_t fv_cwl_t_est[2][64];
#define KW_TNC_STATE     fv_cwl_t_tnc
#define KW_ELEM_ST(b, e) fv_cwl_t_est[(b)][(e)]
#else
#define KW_TNC_STATE   (*(volatile uint8_t *)0xC235DB44u)   /* 4..7 = a TNC is running and owns the strip      */
#define KW_ELEM_ST(b, e) (*(volatile uint16_t *)(0xC235A324u + 0x6Eu * (unsigned)(b) + 2u * (unsigned)(e)))
#endif
#define KW_CLASS_CW    6                                    /* measured: KW_CLASS(1) == 6 with the CW tag up   */
#define KW_ELEM_TAG0   7                                    /* class N posts mode-tag element 7 + N            */

#define FV_CWL_ELEM    49                                   /* "APRS 12" - the one we post; the six share a rect */
#define FV_CWL_IMG_LO  0x1F
#define FV_CWL_IMG_HI  0x24
/* WIDE/HIGH, not W/H: FV_<name>_W is reserved in this tree for fv_stat word indices and
 * tests/test_statlayout.py reads every `#define FV_..._W <number>` under arm/patch as one. */
#define FV_CWL_WIDE    70
#define FV_CWL_HIGH    12
#define FV_CWL_CELL    (FV_CWFONT_COLS + 1)                                  /* 6 px: five of glyph, one of gap  */
#define FV_CWL_CHARS   (FV_CWL_WIDE / FV_CWL_CELL)                           /* 11                               */
#define FV_CWL_PAD_X   ((FV_CWL_WIDE - FV_CWL_CHARS * FV_CWL_CELL) / 2)      /* 2: centre the 66 px of text      */
#define FV_CWL_PAD_Y   ((FV_CWL_HIGH - FV_CWFONT_ROWS) / 2)                     /* 2: centre the 7 px of glyph      */
#define FV_CWL_INK_D   0xFFFFu                              /* on a dark background: white, as the digits are */
#define FV_CWL_INK_L   0x0000u                              /* on a light one: black, ditto                   */

#define FV_CWL_TICKS   20                                   /* H4 runs at 5 ms; decide at 100 ms              */

int  orig_badge_h1(uint16_t *p, int mode);
volatile uint16_t *kw_fb_px(int y, int x);
void kw_elem_post(int band, int elem, int state);
void kw_disp_commit(void);

/* What the screen should say, and what it does say. Written by the tick (task 0xF) and read by H1 (the display
 * task), so both sides go through fv_irq_off: 12 bytes is three unaligned word copies and a tear here is a
 * wrong character, which is exactly the fault docs/CALLERID_DISPLAY.md section 4 lists as "a torn identity". */
static char     fv_cwl_want[FV_CWL_CHARS + 1];   /* the decision: what to draw, "" = nothing                  */
static char     fv_cwl_drawn[FV_CWL_CHARS + 1];  /* what H1 last actually put on the glass                    */
static uint8_t  fv_cwl_band;                     /* the band the decision is for                              */
static uint8_t  fv_cwl_up;                       /* we have posted state 1 and owe an erase                   */
static uint8_t  fv_cwl_tick_n;

/* THE GLASS, read back. fv_cwl_drawn says only that H1 ran: H1 writes it itself, immediately after its own
 * store loop. The rectangle it draws into belongs to the TNC indicator, and any other owner that repaints it
 * leaves our record reading "drawn" with nothing on the screen - and because the tick below posts only when
 * want and drawn DISAGREE, that state is permanent. Measured on 2026-12-16 on a flashed radio (FK L
 * reported shown 'N0CALL E E E' for 65 consecutive reads over 40 s with a blank strip) and reproduced in the
 * emulator by repainting the rectangle from underneath (tests/emu/b_cwlost.py).
 *
 * So H1 remembers two pixels it actually set - the first and the last ink of the draw - and the tick reads
 * them back out of the framebuffer. A pixel that is no longer fv_cwl_ink is the screen saying it lost the
 * line, which is a fact about the glass rather than about our own bookkeeping. */
static uint16_t fv_cwl_ink = FV_CWL_INK_D;       /* the colour of the last draw, for the read-back below      */
static int16_t  fv_cwl_px_x[2], fv_cwl_px_y[2];  /* two pixels H1 inked: the proof-of-glass sample            */
static uint8_t  fv_cwl_px_n;                     /* 0 = nothing sampled yet, so nothing to check              */
static uint8_t  fv_cwl_tries;                    /* re-posts since the text last changed: never fight for ever */

#define FV_CWL_TRIES   3                         /* give the rectangle up after this many losses in a row      */

/* ---- the strip itself ------------------------------------------------------------------------------------- */

/* Only the ink pixels are written. By the time H1 runs, 0xC00764C4 has already called 0xC0078498(p, 0) - the
 * erase that repaints the whole rectangle from the background layer - so everything we do not touch is clean
 * background, and a short string cannot leave the tail of a longer one behind it. */
/* The ink for THIS background. Menu 906 Background Color is Black or White, and 0xFFFF glyphs on the White
 * setting are drawn, recorded in fv_cwl_drawn, reported by FK L - and invisible. The owner found it on his
 * flashed radio on 2026-12-16 ("my screen was white not black set in display menu"); the emulator reproduces
 * it exactly, all 840 pixels of the strip reading 0xFFFF with nothing differing from the background.
 *
 * There is nothing to guess: 0xC00764C4 runs the erase - 0xC0078498(p, 0), which repaints the whole rectangle
 * from the background layer - immediately before H1, so by the time we draw, the rectangle holds this theme's
 * background and we can simply read it. Row 0 of the box is never touched by a glyph (FV_CWL_PAD_Y is 2), so
 * its left corner is the background whatever the text says. RGB565: the three fields summed at their own
 * widths run 0..125, and the midpoint decides. */
static uint16_t fv_cwl_pick_ink(unsigned bg)
{
    unsigned lum = (bg >> 11) + ((bg >> 5) & 0x3Fu) + (bg & 0x1Fu);
    return lum > 62u ? FV_CWL_INK_L : FV_CWL_INK_D;
}

static void fv_cwl_draw(int x0, int y0, const char *s)
{
    uint16_t ink = fv_cwl_pick_ink(*kw_fb_px(y0, x0));
    int n = 0;

    fv_cwl_ink = ink;
    for (int i = 0; i < FV_CWL_CHARS && s[i]; i++) {
        unsigned c = (unsigned char)s[i];
        if (c < FV_CWFONT_FIRST || c > FV_CWFONT_LAST) c = '*';
        const unsigned char *g = fv_cwfont[c - FV_CWFONT_FIRST];
        int gx = x0 + FV_CWL_PAD_X + i * FV_CWL_CELL;
        for (int y = 0; y < FV_CWFONT_ROWS; y++) {
            int py = y0 + FV_CWL_PAD_Y + y;
            volatile uint16_t *row = kw_fb_px(py, gx);
            for (int x = 0; x < FV_CWFONT_COLS; x++)
                if (g[x] >> y & 1) {
                    row[x] = ink;
                    if (!n) { fv_cwl_px_x[0] = (int16_t)(gx + x); fv_cwl_px_y[0] = (int16_t)py; n = 1; }
                    fv_cwl_px_x[1] = (int16_t)(gx + x); fv_cwl_px_y[1] = (int16_t)py;   /* last ink wins        */
                }
        }
    }
    fv_cwl_px_n = (uint8_t)n;
}

/* Are the pixels H1 set still there? Coordinates rather than saved pointers, so a framebuffer the firmware
 * moved underneath us is re-resolved through kw_fb_px rather than read at a stale address. */
static int fv_cwl_on_glass(void)
{
    if (!fv_cwl_px_n) return 1;                                /* nothing sampled: invent no disagreement      */
    for (int i = 0; i < 2; i++)
        if (*kw_fb_px(fv_cwl_px_y[i], fv_cwl_px_x[i]) != fv_cwl_ink) return 0;
    return 1;
}

/* H1's extension. Returns 1 when it has drawn the rectangle itself, 0 to let the stock draw run.
 * fv_badge_h1_c calls this for image ids 0x1F..0x24 and nothing else. */
int fv_cwline_h1(uint16_t *p, int mode, int band)
{
    char s[FV_CWL_CHARS + 1];
    unsigned st;
    int i;

    if (mode != 1) return 0;                                   /* the erase pass is the firmware's, always     */
    st = fv_irq_off();
    for (i = 0; i <= FV_CWL_CHARS; i++) s[i] = fv_cwl_want[i];
    i = (band == fv_cwl_band && fv_cwl_want[0] != 0);
    fv_irq_restore(st);
    if (!i) return 0;                                          /* not our band, or nothing to say              */

    fv_cwl_draw(p[0], p[1], s);
    st = fv_irq_off();
    for (i = 0; i <= FV_CWL_CHARS; i++) fv_cwl_drawn[i] = s[i];
    fv_irq_restore(st);
    fv_astat.cwl_draws++;
    return 1;
}

/* ---- the decision ----------------------------------------------------------------------------------------- */

/* Is band b's indicator line on screen? The mode tag for its own class is the element that says so: it is the
 * one element every band always has, and the badge's fv_badge_elem_shown asks the same question of band A. */
static int fv_cwl_line_up(int b, int cls)
{
    unsigned s = KW_ELEM_ST(b, KW_ELEM_TAG0 + cls);
    return !(s & 1) && ((s >> 1) & 3) == 1;
}

/* The band whose strip should carry the line: the first band in CW with its indicator line up, A before B.
 * There is one decoder and it hears whatever the speaker does, so when both bands are in CW the line goes on
 * band A and says so by being there - it is not labelled, because 70 px will not carry a label and a wrong
 * label is worse than none. */
static int fv_cwl_pick_band(void)
{
    for (int b = 0; b < 2; b++)
        if (fv_band_class(b) == KW_CLASS_CW && fv_cwl_line_up(b, KW_CLASS_CW)) return b;
    return -1;
}

/* The window: the last FV_CWL_CHARS characters of the decoded line, which is where the new text is. */
static void fv_cwl_window(char *out)
{
    const char *line = fv_cw_line();
    int n = 0, i;
    out[0] = 0;
    if (!line) return;
    while (line[n]) n++;
    i = n > FV_CWL_CHARS ? n - FV_CWL_CHARS : 0;
    for (n = 0; line[i] && n < FV_CWL_CHARS; i++, n++) out[n] = line[i];
    out[n] = 0;
}

/* Called from fv_badge_h4 every 5 ms; decides at 100 ms. */
void fv_cwline_tick(void)
{
    char want[FV_CWL_CHARS + 1];
    unsigned st, tnc;
    int band, same, i, old;

    if (++fv_cwl_tick_n < FV_CWL_TICKS) return;
    fv_cwl_tick_n = 0;

    tnc = KW_TNC_STATE;
    band = fv_cwl_pick_band();
    want[0] = 0;
#ifdef FV_SKYCMD
    /* S4 (design notes): while the Commander runs, band A's strip carries its line ("14.195.00 U") and
     * not the CW decode, with the same redraw discipline. NO yield to the running TNC here: the Commander sends
     * through that TNC (APRS on, b_skycmd run 18 read tnc 4 and an empty strip), so the strip's owner IS the
     * Commander, and a stock post of the TNC element is drawn by H1 with this text. */
    {
        int fv_sky_line(char *out);
        char sl[FV_CWL_CHARS + 1];
        if (fv_sky_line(sl) > 0) {
            band = fv_cwl_line_up(0, fv_band_class(0)) ? 0 : -1;
            if (band >= 0) for (i = 0; i <= FV_CWL_CHARS; i++) want[i] = sl[i];
            goto decided;
        }
    }
#endif
    if (band >= 0 && fv_cw_present()) {
        if (tnc >= 4 && tnc <= 7) {                            /* the operator is running a TNC: the strip is  */
            band = -1;                                         /* theirs, and it says WHICH one. Yield.        */
            fv_astat.cwl_yields++;                             /* counted HERE, inside the "we had something   */
        } else {                                               /* to show" arm: a counter that climbs at 10 Hz */
            fv_cwl_window(want);                               /* for as long as APRS is on is noise, not a    */
        }                                                      /* diagnostic.                                  */
    }

#ifdef FV_SKYCMD
decided:
#endif
    /* Nothing to show and nothing of ours on screen: the common case, and it posts nothing at all. */
    if (want[0] == 0 && !fv_cwl_up) return;

    if (want[0] == 0) {                                        /* take our pixels back, the way stock does     */
        st = fv_irq_off();
        fv_cwl_want[0] = 0;
        fv_cwl_drawn[0] = 0;
        fv_cwl_px_n = 0;                                       /* the sample belongs to a draw that is going  */
        fv_cwl_tries = 0;
        fv_irq_restore(st);
        kw_elem_post(fv_cwl_band, FV_CWL_ELEM, 3);             /* state 3 = force off: the erase, no draw      */
        kw_disp_commit();
        fv_cwl_up = 0;
        fv_astat.cwl_posts++;
        return;
    }

    /* Post when the GLASS disagrees with the decision, not when the decision changes - a decision taken while
     * the line was hidden would otherwise be lost for good. fv_cwl_drawn is written by H1, so it is the glass. */
    /* Ask the screen before asking our own record. A rectangle we no longer hold reads back as background,
     * and clearing drawn[0] turns that into the disagreement the post below already knows how to answer.
     * FV_CWL_TRIES bounds it: if another owner is repainting the strip faster than we can draw it, three
     * losses in a row is enough to know we have lost the argument, and a 10 Hz post-and-redraw war over one
     * rectangle would cost an LCD push every tick and flicker the whole band line to no purpose. New text
     * re-arms the budget, so a live decode recovers on its very next character. */
    if (fv_cwl_up && !fv_cwl_on_glass()) {
        st = fv_irq_off();
        for (i = 0; i <= FV_CWL_CHARS; i++)
            if (fv_cwl_want[i] != want[i]) break;
        if (i <= FV_CWL_CHARS) fv_cwl_tries = 0;               /* the text moved on: try again for the new one */
        if (fv_cwl_tries < FV_CWL_TRIES) {
            fv_cwl_drawn[0] = 0;
            fv_cwl_tries++;
            fv_astat.cwl_relost++;
        }
        fv_irq_restore(st);
    } else if (fv_cwl_up) {
        fv_cwl_tries = 0;                                      /* it is on the glass: the budget is restored  */
    }

    old = fv_cwl_up ? (int)fv_cwl_band : -1;
    st = fv_irq_off();
    same = (old == band);
    for (i = 0; same && i <= FV_CWL_CHARS; i++)
        if (fv_cwl_want[i] != want[i] || fv_cwl_drawn[i] != want[i]) same = 0;
    if (!same) {
        for (i = 0; i <= FV_CWL_CHARS; i++) fv_cwl_want[i] = want[i];
        fv_cwl_band = (uint8_t)band;
    }
    fv_irq_restore(st);
    if (same) return;

    if (old >= 0 && old != band)                               /* the CW band moved: clean the old strip first */
        kw_elem_post(old, FV_CWL_ELEM, 3);
    else if (old == band) {
        /* SAME element, SAME state, NEW TEXT - and this is the case the first version of this file got wrong.
         * The firmware's display task draws an element when its STATE CHANGES and at no other time: posting
         * state 1 for an element it already believes is shown sets the same value in the state array and the
         * task finds nothing to do. The text on the glass would then be frozen at the FIRST eleven characters
         * ever drawn, for ever, while this tick posted at 10 Hz into the void. Measured on 2026-12-16, in the
         * emulator, with the counters: cwl_posts 1 -> 44 while cwl_draws stayed at 1 and the strip still read
         * 'E E E E E E' (docs/journey/raw/m54_tnc_strip_cw_line.txt section 8).
         *
         * So drive the transition the radio has already been seen to draw on: force-off, commit, then draw.
         * 3 -> 1 is exactly the round trip the APRS yield makes, which is proven on the glass. The cost is one
         * extra LCD push and at most one frame with the strip blank, at the rate a human sends Morse, and the
         * benefit is a line that actually moves. Posting 3 and 1 before a single commit was NOT used: that
         * leaves the state array back at 1 with no change for the task to find, which is the bug again. */
        kw_elem_post(band, FV_CWL_ELEM, 3);
        kw_disp_commit();
    }
    kw_elem_post(band, FV_CWL_ELEM, 1);                        /* now a real transition: erase + draw via H1   */
    kw_disp_commit();
    fv_cwl_up = 1;
    fv_astat.cwl_posts++;
}

/* For the CAT reader and the tests: what the strip is showing, "" when it is showing nothing. */
const char *fv_cwline_shown(void) { return fv_cwl_drawn; }
int fv_cwline_band(void) { return fv_cwl_up ? (int)fv_cwl_band : -1; }
int fv_cwline_chars(void) { return FV_CWL_CHARS; }
