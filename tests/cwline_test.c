/* cwline_test - the CW line on the screen, compiled from the file that runs on the radio.
 *
 * WHAT THIS IS FOR. The strip is drawn into a rectangle that BELONGS TO SOMETHING ELSE - the built-in TNC's
 * indicator, elements 49..54 (the emulator project's m54 notes, not published). Every bug this
 * test hunts is a bug that leaves the OPERATOR'S radio wrong, not ours:
 *
 *   - yielding on the wrong range, so either the TNC indicator is hidden or the CW line never appears. The
 *     shipped default of the TNC byte is 0x5F, which is ABOVE the 4..7 range, so `c >= 4` is a one-character
 *     bug that makes the whole feature silently dead and that no bench test with APRS switched ON would find.
 *     That is checked first and over the whole byte, all 256 values.
 *   - drawing on a band that is not in CW, or when the indicator line is not up.
 *   - leaving our pixels behind when the line stops - the strip must be handed back with a force-off.
 *   - posting at 10 Hz forever because the shadow is compared against the decision rather than the glass.
 *   - the badge's 2026-12-11 bug in a new place: advancing the shadow while the element is hidden, which
 *     loses the redraw for good.
 *
 * Build: make build/cwline_test && build/cwline_test
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 */
#include <stdio.h>
#include <string.h>
#include <stdint.h>

/* ---------------------------------------------------------------- the radio, as far as this file is concerned */
#define FV_CWLINE_HOST_TEST 1

uint8_t  fv_cwl_t_tnc;                 /* 0xC235DB44 */
uint16_t fv_cwl_t_est[2][64];          /* 0xC235A324 + band*0x6E */

#define FB_W 240
#define FB_H 180
static uint16_t fb[FB_H][FB_W];

struct fv_astat_stub { uint32_t cwl_draws, cwl_posts, cwl_yields, cwl_relost; };
struct fv_astat_stub fv_astat;
#define fv_astat fv_astat                 /* the real header's name; the stub has only the fields used here */

static int   t_class[2];
static char  t_line[128];
static int   t_present;
static int   t_commits;
struct post { int band, elem, state; };
static struct post t_posts[64];
static int   t_nposts;

unsigned fv_irq_off(void) { return 0; }
void fv_irq_restore(unsigned c) { (void)c; }
int  fv_band_class(int b) { return t_class[b]; }
const char *fv_cw_line(void) { return t_present ? t_line : 0; }
int  fv_cw_present(void) { return t_present; }
int  orig_badge_h1(uint16_t *p, int mode) { (void)p; (void)mode; return 0; }
volatile uint16_t *kw_fb_px(int y, int x) { return &fb[y][x]; }
void kw_disp_commit(void) { t_commits++; }

/* The firmware's post: 0xC00764C4 erases the rectangle and then draws it, so the test erases too - otherwise
 * "a short string leaves the tail of a long one" could never be caught here.
 *
 * AND IT DOES NOT ALWAYS DRAW. Display handler 0xC0072CA0 RECORDS the state and draws nothing when the band is
 * hidden or the display mode (0xC235E2FC) is not 0 or 6 - a menu, a pop-up, a transmission. t_covered models
 * that, and without it this file cannot see the one bug it was written for: a post that records a decision the
 * glass never receives. The first version of this test drew unconditionally, and a mutant that compared the
 * shadow against the DECISION instead of against the GLASS passed all 404 checks. */
static void draw_through_h1(int band, int elem, int state);
static int t_covered;
#define T_CWL_ELEM 49         /* fv_cwline.c is included BELOW this, so FV_CWL_ELEM is not visible yet; the
                               * static assertion after the include is what keeps the two honest */
static int t_state[2];        /* what the display task believes element 49's state is, for each band */

/* AND IT DEDUPLICATES. The task draws when an element's state CHANGES; a post of the state it already holds
 * sets the same value and leaves it nothing to do. Modelling the post as "always draws" is what let a real bug
 * through 410 checks: a TEXT change with the element already shown posts state 1 over state 1, so the glass
 * kept the first line it ever drew while fv_cwline_tick posted at 10 Hz. It was caught in the emulator instead
 * (cwl_posts 1 -> 44, cwl_draws stuck at 1), which is three runs and an hour later than here. The state is
 * recorded even while covered - that is the whole difference between "recorded" and "drawn". */
void kw_elem_post(int band, int elem, int state)
{
    int changed;
    if (t_nposts < 64) { t_posts[t_nposts].band = band; t_posts[t_nposts].elem = elem;
                         t_posts[t_nposts].state = state; t_nposts++; }
    if (elem != T_CWL_ELEM) return;                     /* only our own element is modelled here */
    changed = (state != t_state[band]);
    t_state[band] = state;
    if (!changed) return;
    if (!t_covered) draw_through_h1(band, elem, state);
}

#include "../arm/patch/fv_cwline.c"

typedef char t_elem_agrees[(T_CWL_ELEM == FV_CWL_ELEM) ? 1 : -1];

/* The rectangle, as the analog table gives it for each band (m54 section 1): variant 1. */
#define RX0 166
static int ry0(int band) { return band ? 78 : 20; }

static void draw_through_h1(int band, int elem, int state)
{
    uint16_t p[8];
    int y, x;
    if (elem != FV_CWL_ELEM) return;
    for (y = 0; y < FV_CWL_HIGH; y++)                       /* the erase pass, every time */
        for (x = 0; x < FV_CWL_WIDE; x++) fb[ry0(band) + y][RX0 + x] = 0;
    if (state != 1) return;
    p[0] = RX0; p[1] = (uint16_t)ry0(band); p[6] = 0x1F;
    fv_cwline_h1(p, 1, band);
}

/* ---------------------------------------------------------------- harness */
static int fails, checks;
#define OK(c, ...) do { checks++; if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); \
                                              printf(__VA_ARGS__); printf("\n"); } } while (0)

static void reset(void)
{
    memset(fb, 0, sizeof fb);
    memset(&fv_astat, 0, sizeof fv_astat);
    memset(fv_cwl_t_est, 0, sizeof fv_cwl_t_est);
    memset(fv_cwl_want, 0, sizeof fv_cwl_want);
    memset(fv_cwl_drawn, 0, sizeof fv_cwl_drawn);
    fv_cwl_band = 0; fv_cwl_up = 0; fv_cwl_tick_n = 0;
    t_nposts = 0; t_commits = 0; t_line[0] = 0; t_present = 1; t_covered = 0;
    t_state[0] = 0; t_state[1] = 0;                      /* the task starts believing the strip is not shown */
    t_class[0] = 0; t_class[1] = 0;                      /* both FM */
    fv_cwl_t_tnc = 0x5F;                                 /* the shipped default: TNC off */
}

static void line_up(int band) { fv_cwl_t_est[band][KW_ELEM_TAG0 + t_class[band]] = 2; }   /* shown, state 1 */
static void line_down(int band) { fv_cwl_t_est[band][KW_ELEM_TAG0 + t_class[band]] = 0; }

static void band_cw(int band) { t_class[band] = KW_CLASS_CW; line_up(band); }
static void say(const char *s) { strcpy(t_line, s); }
static void tick(void) { for (int i = 0; i < FV_CWL_TICKS; i++) fv_cwline_tick(); }

/* how many pixels of ink are in band b's strip */
static int ink(int band)
{
    int n = 0;
    for (int y = 0; y < FV_CWL_HIGH; y++)
        for (int x = 0; x < FV_CWL_WIDE; x++) if (fb[ry0(band) + y][RX0 + x]) n++;
    return n;
}

int main(void)
{
    /* 1. THE YIELD RANGE, over every value the byte can hold. 4..7 and nothing else. */
    for (unsigned c = 0; c < 256; c++) {
        reset();
        band_cw(1); say("CQ DE N0CALL");
        fv_cwl_t_tnc = (uint8_t)c;
        tick();
        if (c >= 4 && c <= 7) OK(!fv_cwl_up, "tnc=0x%02X: must yield the strip to a running TNC", c);
        else OK(fv_cwl_up, "tnc=0x%02X: TNC not running, the line must be drawn", c);
    }
    reset(); band_cw(1); say("CQ"); fv_cwl_t_tnc = 0x5F; tick();
    OK(fv_cwl_up, "0x5F is the SHIPPED DEFAULT and is above the range: a `>= 4` test kills the feature");

    /* 2. Only a band in CW, and only while its indicator line is up. */
    reset(); say("CQ"); tick();
    OK(!fv_cwl_up && t_nposts == 0, "both bands FM: nothing posted at all (%d posts)", t_nposts);

    reset(); t_class[1] = KW_CLASS_CW; line_down(1); say("CQ"); tick();
    OK(!fv_cwl_up && t_nposts == 0, "CW but the indicator line is hidden: decide nothing, post nothing");

    reset(); band_cw(0); say("CQ"); tick();
    OK(fv_cwl_up && fv_cwl_band == 0, "band A in CW: the line goes on band A");
    reset(); band_cw(1); say("CQ"); tick();
    OK(fv_cwl_up && fv_cwl_band == 1, "band B in CW: the line goes on band B");
    reset(); band_cw(0); band_cw(1); say("CQ"); tick();
    OK(fv_cwl_band == 0, "both bands in CW: one decoder, one line, band A");

    /* 3. Nothing decoded yet, and no module. */
    reset(); band_cw(1); say(""); tick();
    OK(!fv_cwl_up && t_nposts == 0, "no text: the strip is left exactly as stock left it");
    reset(); band_cw(1); say("CQ"); t_present = 0; tick();
    OK(!fv_cwl_up && t_nposts == 0, "no CW detector in the module: nothing on screen");

    /* 4. The window is the END of the line - the new text - and it is 11 characters. */
    reset(); band_cw(1); say("ABCDEFGHIJKLMNOPQRSTUVWXYZ"); tick();
    OK(strcmp(fv_cwl_drawn, "PQRSTUVWXYZ") == 0, "window must be the last 11: got %s", fv_cwl_drawn);
    OK(FV_CWL_CHARS == 11, "70 px at 6 px a character is 11, got %d", FV_CWL_CHARS);
    reset(); band_cw(1); say("CQ"); tick();
    OK(strcmp(fv_cwl_drawn, "CQ") == 0, "a short line is not padded: %s", fv_cwl_drawn);

    /* 5. The pixels. Ink appears, and a SHORTER line never leaves the tail of a longer one. */
    reset(); band_cw(1); say("WWWWWWWWWWW"); tick();
    int wide = ink(1);
    OK(wide > 100, "eleven W should be a lot of ink, got %d", wide);
    say("E"); tick();
    int narrow = ink(1);
    OK(narrow > 0 && narrow < wide / 4, "E after eleven W: %d px, was %d - the erase must have run",
       narrow, wide);
    OK(ink(0) == 0, "nothing was ever drawn on band A's strip");

    /* every ink pixel must be inside the rectangle: a glyph that runs over is a glyph in someone else's box */
    reset(); band_cw(1); say("WWWWWWWWWWWWWWWWWWWW"); tick();
    int out = 0;
    for (int y = 0; y < FB_H; y++)
        for (int x = 0; x < FB_W; x++)
            if (fb[y][x] && !(x >= RX0 && x < RX0 + FV_CWL_WIDE && y >= ry0(1) && y < ry0(1) + FV_CWL_HIGH)) out++;
    OK(out == 0, "%d ink pixels outside the 70x12 rectangle", out);

    /* 6. The strip is handed back when the line stops, and only once. */
    reset(); band_cw(1); say("CQ"); tick();
    t_nposts = 0;
    t_class[1] = 0; line_up(1);                          /* out of CW */
    tick();
    OK(!fv_cwl_up, "out of CW: the strip is given up");
    OK(t_nposts == 1 && t_posts[0].state == 3 && t_posts[0].band == 1,
       "exactly one force-off on band 1, got %d posts", t_nposts);
    OK(ink(1) == 0, "the strip is clean after the force-off");
    t_nposts = 0; tick(); tick(); tick();
    OK(t_nposts == 0, "and it is not force-offed again every tick (%d)", t_nposts);

    /* 7. No 10 Hz post loop while the text is unchanged. */
    reset(); band_cw(1); say("CQ"); tick();
    OK(t_nposts == 1, "the first tick posts once, got %d", t_nposts);
    t_nposts = 0;
    for (int i = 0; i < 50; i++) tick();                 /* five seconds */
    OK(t_nposts == 0, "unchanged text must not post again: %d posts in 5 s", t_nposts);

    /* 8. New text posts again - AS AN ERASE AND THEN A DRAW, and this is the regression test for the bug the
     *    emulator found on 2026-12-16. State 1 over state 1 is a no-op in the display task (see kw_elem_post),
     *    so a text change has to drive 3 -> 1, which is the transition the APRS yield makes and the only one
     *    the radio has actually been seen to draw on. Before the fix the glass kept "CQ" for ever. */
    say("CQ DE"); tick();
    OK(t_nposts == 2, "new text posts an erase and a draw, got %d", t_nposts);
    OK(t_posts[0].state == 3 && t_posts[1].state == 1, "and in that order, got %d then %d",
       t_posts[0].state, t_posts[1].state);
    OK(t_posts[0].band == 1 && t_posts[0].elem == FV_CWL_ELEM, "both on band 1's element 49");
    OK(strcmp(fv_cwl_drawn, "CQ DE") == 0, "and the glass follows: %s", fv_cwl_drawn);

    /* 9. THE BADGE'S BUG, IN A NEW PLACE. The decision must not advance while the element is hidden: if it
     *    does, the tick after the line comes back finds the shadow already equal and posts nothing, and the
     *    strip keeps whatever was last drawn - for good. */
    reset(); band_cw(1); say("CQ"); tick();
    OK(strcmp(fv_cwl_drawn, "CQ") == 0, "drawn");
    line_down(1);                                        /* the line goes away (a menu, a transmission) */
    say("CQ DE N0CALL");                                 /* and the decoder keeps running underneath it */
    for (int i = 0; i < 20; i++) tick();
    t_nposts = 0;
    line_up(1);                                          /* back to the main screen */
    tick();
    OK(t_nposts >= 1, "the redraw after the line comes back must happen, got %d posts", t_nposts);
    OK(strcmp(fv_cwl_drawn, "Q DE N0CALL") == 0, "and it must show the CURRENT text, got %s", fv_cwl_drawn);

    /* 9b. THE SAME BUG WITH THE ELEMENT STILL "UP". The check above covers the case our own gate can see - the
     *     indicator line gone. This one covers the case it CANNOT: a menu or a pop-up over the top, where the
     *     element state still reads on, the post is accepted and recorded, and the draw never reaches H1. If
     *     the shadow is compared against the decision rather than against the glass, `want` has already moved
     *     to the new text, the tick after the menu closes finds nothing to do, and the strip keeps the OLD
     *     text until something else happens to repost it. */
    reset(); band_cw(1); say("CQ"); tick();
    OK(strcmp(fv_cwl_drawn, "CQ") == 0, "drawn before the menu");
    t_covered = 1;                                       /* a menu opens; the element state is untouched */
    say("CQ DE N0CALL");
    tick();
    OK(strcmp(fv_cwl_drawn, "CQ") == 0, "the glass cannot have changed while the screen was covered");
    t_covered = 0;                                       /* the menu closes */
    t_nposts = 0;
    tick();
    OK(t_nposts >= 1, "a post the glass never received must be repeated, got %d", t_nposts);
    OK(strcmp(fv_cwl_drawn, "Q DE N0CALL") == 0, "and the strip must end up current, got '%s'", fv_cwl_drawn);

    /* 10. The CW band moving takes the old strip back before lighting the new one. */
    reset(); band_cw(1); say("CQ"); tick();
    t_nposts = 0;
    t_class[1] = 0; line_up(1); band_cw(0);
    tick();
    OK(t_nposts == 2, "a band change is force-off then draw, got %d posts", t_nposts);
    OK(t_posts[0].band == 1 && t_posts[0].state == 3, "first the old band's force-off");
    OK(t_posts[1].band == 0 && t_posts[1].state == 1, "then the new band's draw");
    OK(ink(1) == 0 && ink(0) > 0, "band B clean, band A lit");

    /* 11. The erase pass is never ours. H1 must return 0 for mode 0 or the rectangle is never cleaned. */
    {
        uint16_t p[8]; p[0] = RX0; p[1] = (uint16_t)ry0(1); p[6] = 0x1F;
        reset(); band_cw(1); say("CQ"); tick();
        OK(fv_cwline_h1(p, 0, 1) == 0, "mode 0 is the erase and belongs to the firmware");
        OK(fv_cwline_h1(p, 1, 0) == 0, "a draw for the other band is not ours");
    }

    /* 12. Every character fv_morse_tree can emit has a glyph, and no glyph is empty by accident. */
    {
        static const char *emits = " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789&+=/()?_\".@'-;!,:*";
        for (const char *c = emits; *c; c++) {
            OK((unsigned char)*c >= FV_CWFONT_FIRST && (unsigned char)*c <= FV_CWFONT_LAST,
               "'%c' is outside the font's range", *c);
            if (*c == ' ') continue;
            int on = 0;
            for (int x = 0; x < FV_CWFONT_COLS; x++) if (fv_cwfont[(unsigned char)*c - FV_CWFONT_FIRST][x]) on++;
            OK(on > 0, "'%c' has an empty glyph", *c);
        }
        for (int x = 0; x < FV_CWFONT_COLS; x++)
            OK(fv_cwfont[' ' - FV_CWFONT_FIRST][x] == 0, "space must be blank");
    }

    /* 13. A character with no glyph is drawn as '*', not as a read past the end of the table. */
    reset(); band_cw(1); say("ab"); tick();
    OK(ink(1) > 0, "lowercase (which Morse cannot send) still draws something rather than nothing");

    /* 14. The yield counter counts GIVING WAY, not "a TNC is on". A counter that climbs at 10 Hz for as long
     *     as APRS is running tells nobody anything. */
    reset(); band_cw(1); say("CQ"); fv_cwl_t_tnc = 4; tick(); tick();
    OK(fv_astat.cwl_yields == 2, "two ticks with CW text AND a TNC running = two yields, got %u",
       (unsigned)fv_astat.cwl_yields);
    reset(); fv_cwl_t_tnc = 4; for (int i = 0; i < 30; i++) tick();     /* TNC on, no band in CW */
    OK(fv_astat.cwl_yields == 0, "a TNC running with nothing to show is not a yield, got %u",
       (unsigned)fv_astat.cwl_yields);
    reset(); band_cw(1); say(""); fv_cwl_t_tnc = 4; for (int i = 0; i < 30; i++) tick();
    OK(fv_astat.cwl_yields == 30, "CW with no text yet still counts: the strip IS wanted, got %u",
       (unsigned)fv_astat.cwl_yields);

    printf("%s: %d checks, %d failures\n", fails ? "FAIL" : "ok", checks, fails);
    return fails ? 1 : 0;
}
