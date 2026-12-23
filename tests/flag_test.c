/* flag_test - the caller's country beside the badge, compiled from the file that runs on the radio
 * (arm/patch/fv_flag.c), against a model of the three things it cannot have on a host: the squelch byte, band
 * A's element state array and a framebuffer.
 *
 * WHAT IT HUNTS. The box belongs to the Digital Squelch indicator (Menu 620, docs/CALLERID_ELEMENTS.md), so the
 * bugs that matter leave the OPERATOR's radio wrong:
 *   - a flag over DCS or CCS: the squelch byte gate, all 256 values, and the yield when 620 is switched on with
 *     the flag up - the firmware's own post of 43 state 1 is a no-op then, so stock alone would never redraw;
 *   - a flag where none belongs: NXDN / YSF / M17 / D-STAR, an id outside the DMR-MARC scheme, an MCC nobody
 *     was allocated, a call that is not the one fv_stat describes;
 *   - ink that vanishes on one of the two Menu 906 backgrounds;
 *   - a post while the main screen is not up (the received-call screen), and a 10 Hz post war;
 *   - the element id taken from the wrong table row.
 *
 * Build: make build/flag_test && build/flag_test
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 */
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include "../src/fv_pick.h"

#define FV_FLAG_HOST_TEST 1
#define FV_LAST_MODE_W 8                 /* arm/patch/fv_kw.h; tests/test_statlayout.py checks those against fv_stat */
#define FV_SRC_W      12
#define FV_SRC_CALL_W 15                 /* three words of packed text (arm/patch/fv_cat.c fv_stat_text) */

uint8_t  fv_flag_t_sq = 6;               /* [0xC235D3C8 + 0xC]: 6 Off, 7 Code, 8 Callsign */
uint16_t fv_flag_t_est[64];              /* band A's element states, 0xC235A324 */

#define FB_W 240
#define FB_H 180
static uint16_t fb[FB_H][FB_W];

struct fv_astat_stub { uint32_t flag_draws, flag_posts, flag_yields, flag_relost; };
struct fv_astat_stub fv_astat;

static uint32_t t_stat[96];
static int t_commits, t_covered, t_stock_draws;
static uint16_t t_bg = 0x0000;           /* the background the erase restores: Black 0x0000, White 0xFFFF */
#define T_STOCK_INK 0xF79Eu              /* what the stock DCS / CCS image is drawn in (b_cid3a) */
struct post { int elem, state; };
static struct post t_posts[64];
static int t_nposts;

unsigned fv_irq_off(void) { return 0; }
void fv_irq_restore(unsigned c) { (void)c; }
volatile uint16_t *kw_fb_px(int y, int x) { return &fb[y][x]; }
void kw_disp_commit(void) { t_commits++; }
uint32_t fv_stat_word(unsigned i) { return t_stat[i]; }
int orig_badge_h1(uint16_t *p, int mode) { (void)p; (void)mode; return 0; }
static void draw_elem(int elem, int state);

/* The display task: a post records the state; a CHANGE erases the box and, for state 1, draws it - unless the
 * main screen is covered, when it records and draws nothing. 42 and 43 share the rect, so posting one on clears
 * the other (0xC0072CA0's exclusion rule). */
void kw_elem_post(int band, int elem, int state)
{
    int old;
    if (t_nposts < 64) { t_posts[t_nposts].elem = elem; t_posts[t_nposts].state = state; t_nposts++; }
    if (band != 0) return;
    old = (fv_flag_t_est[elem] >> 1) & 3;
    fv_flag_t_est[elem] = (uint16_t)(state << 1);
    if (state == 1 && (elem == 42 || elem == 43)) fv_flag_t_est[elem == 42 ? 43 : 42] = 0;
    if (old != state && !t_covered) draw_elem(elem, state);
}

#include "../arm/patch/fv_flag.c"

/* The NXDN registry's country (arm/patch/fv_csign.c, from tools/fvcs.py's table): a stand-in with three units -
 * 12346 US, 12347 DE, 12348 GB - and one whose number is out of range (999: what a corrupt table byte would be). */
static int t_cc(const char *iso)
{
    for (int i = 0; i < FV_CC_N; i++) if (fv_cc_iso[i][0] == iso[0] && fv_cc_iso[i][1] == iso[1]) return i + 1;
    return 0;
}
int fv_nx_country(uint32_t id)
{
    return id == 12346 ? t_cc("US") : id == 12347 ? t_cc("DE") : id == 12348 ? t_cc("GB") : id == 12349 ? 999 : 0;
}
/* ... and its call signs: 12350 is in the list with a call sign and NO country (Reunion's row in the real list),
 * so the flag falls back to the prefix; 12345 is not in it at all. */
int fv_nx_lookup(uint32_t id, char *out)
{
    const char *c = id == 12350 ? "F5ABC" : id == 12351 ? "3D2AG" : id >= 12346 && id <= 12348 ? "N0NXA" : 0;
    memset(out, 0, 8);
    if (!c) return 0;
    strcpy(out, c);
    return 1;
}
/* arm/patch/fv_cat.c's, over the stand-in fv_stat (t_stat is declared above) */
void fv_stat_text(unsigned w, unsigned n, char *out, unsigned cap)
{
    unsigned k = 0;
    for (unsigned i = 0; i < n && k + 4 < cap; i++)
        for (int b = 0; b < 4; b++) {
            char c = (char)(t_stat[w + i] >> (8 * b));
            out[k++] = (c >= ' ' && c < 0x7F) ? c : ' ';
        }
    while (k > 0 && out[k - 1] == ' ') k--;
    out[k < cap ? k : cap - 1] = 0;
}
/* the call-sign field the DSP copies into fv_stat.src_call: 12 bytes, space-padded as YSF pads it */
static void set_call(const char *c)
{
    char b[12];
    memset(b, ' ', sizeof b);
    memcpy(b, c, strlen(c) < 12 ? strlen(c) : 12);
    memcpy(&t_stat[FV_SRC_CALL_W], b, 12);
}

#define BX 76
#define BY 20
/* the rect-table row the element draw would hold in r6: digital table 4/5, variant 0, band A */
static uint32_t row_of(int elem) { return 0xC0131DA8u + 8u * (unsigned)elem; }

static void erase(void)
{
    for (int y = 0; y < FV_FLAG_BOX_HI; y++)
        for (int x = 0; x < FV_FLAG_BOX_WIDE; x++) fb[BY + y][BX + x] = t_bg;
}

/* fv_badge_h1_c's dispatch for images 0x13 / 0x91, with the stock image modelled as a block of T_STOCK_INK. */
static void draw_elem(int elem, int state)
{
    uint16_t p[8] = { BX, BY, FV_FLAG_BOX_WIDE, FV_FLAG_BOX_HI, 8, 0, elem == 43 ? 0x13 : 0x91, 0xFFFF };
    int e;
    if (elem != 42 && elem != 43) return;
    erase();
    if (state != 1) return;
    e = fv_flag_elem_of(row_of(elem));
    if ((e == 42 || e == 43) && fv_flag_h1(p, 1, 0, e)) return;
    t_stock_draws++;
    for (int x = 4; x < 22; x++) fb[BY + 5][BX + x] = T_STOCK_INK;
}

/* ---------------------------------------------------------------- harness */
static int fails, checks;
#define OK(c, ...) do { checks++; if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); \
                                              printf(__VA_ARGS__); printf("\n"); } } while (0)

static void reset(uint16_t bg)
{
    t_bg = bg;
    for (int y = 0; y < FB_H; y++) for (int x = 0; x < FB_W; x++) fb[y][x] = bg;
    memset(&fv_astat, 0, sizeof fv_astat);
    memset(fv_flag_t_est, 0, sizeof fv_flag_t_est);
    memset(t_stat, 0, sizeof t_stat);
    fv_flag_t_sq = 6;
    fv_flag_want = fv_flag_drawn = fv_flag_up = fv_flag_tries = fv_flag_pxn = 0;
    t_nposts = t_commits = t_covered = t_stock_draws = 0;
}

static void heard(int mode, uint32_t src) { t_stat[FV_LAST_MODE_W] = (uint32_t)mode; t_stat[FV_SRC_W] = src; }

static int cc_of(const char *iso)
{
    for (int i = 0; i < FV_CC_N; i++) if (fv_cc_iso[i][0] == iso[0] && fv_cc_iso[i][1] == iso[1]) return i + 1;
    return 0;
}

static int box_px_not(uint16_t v)
{
    int n = 0;
    for (int y = 0; y < FV_FLAG_BOX_HI; y++) for (int x = 0; x < FV_FLAG_BOX_WIDE; x++) n += fb[BY + y][BX + x] != v;
    return n;
}

/* outside the box nothing may change, ever (the rule docs/CALLERID_DISPLAY.md section 5 forbids breaking) */
static int outside_dirty(void)
{
    int n = 0;
    for (int y = 0; y < FB_H; y++)
        for (int x = 0; x < FB_W; x++) {
            int in = x >= BX && x < BX + FV_FLAG_BOX_WIDE && y >= BY && y < BY + FV_FLAG_BOX_HI;
            if (!in && fb[y][x] != t_bg) n++;
        }
    return n;
}

/* the flag for country c, compared pixel for pixel with what the generator's table says */
static int flag_matches(int c)
{
    int g = fv_cc_glyph[c - 1] - 1, bad = 0;
    if (g < 0) return 0;
    for (int y = 0; y < FV_FLAG_ROWS; y++)
        for (int x = 0; x < FV_FLAG_COLS; x++) {
            unsigned k = (fv_flag_px[g][y][x >> 2] >> (6 - 2 * (x & 3))) & 3u;
            bad += fb[BY + FV_FLAG_GY + y][BX + FV_FLAG_GX + x] != fv_flag_pal[g][k];
        }
    return bad == 0;
}

static void test_country(void)
{
    int us = cc_of("US"), de = cc_of("DE"), gb = cc_of("GB"), pr = cc_of("PR");
    OK(us && de && gb && pr, "US/DE/GB/PR in the country table");
    OK(fv_cc_glyph[us - 1] && fv_cc_glyph[de - 1], "US and DE ship a flag");
    OK(fv_cc_glyph[gb - 1] == 0, "GB is letters (a Union canton is refused)");
    OK(fv_flag_country(FVP_DMR, 3112345) == us, "DMR 3112345 -> US (%d)", fv_flag_country(FVP_DMR, 3112345));
    OK(fv_flag_country(FVP_P25, 3112345) == us, "P25 uses the same numbering -> US");
    OK(fv_flag_country(FVP_DMR, 3101234) == us && fv_flag_country(FVP_DMR, 3171234) == us, "310 and 317 -> US");
    OK(fv_flag_country(FVP_DMR, 2621234) == de && fv_flag_country(FVP_DMR, 2641234) == de, "262 / 264 -> DE");
    OK(fv_flag_country(FVP_DMR, 2341234) == gb && fv_flag_country(FVP_DMR, 2351234) == gb, "234 / 235 -> GB");
    OK(fv_flag_country(FVP_DMR, 3301234) == pr, "330 -> PR (its own code, US glyph by alias)");
    OK(fv_cc_glyph[pr - 1] == fv_cc_glyph[us - 1], "PR draws the US glyph");
    OK(fv_flag_country(FVP_DMR, 311234) == us, "a six-digit repeater id 311234 -> US");
    for (int m = FVP_NONE; m <= FVP_DSTAR; m++)
        if (m != FVP_DMR && m != FVP_P25)
            OK(fv_flag_country(m, 3112345) == 0, "mode %d has no country for 3112345 (NXDN: not in its registry)", m);
    OK(fv_flag_country(FVP_NXDN, 12346) == us && fv_flag_country(FVP_NXDN, 12347) == de
       && fv_flag_country(FVP_NXDN, 12348) == gb, "NXDN: the registry's country (12346 US, 12347 DE, 12348 GB)");
    OK(fv_flag_country(FVP_NXDN, 12345) == 0 && fv_flag_country(FVP_NXDN, 12349) == 0,
       "NXDN: not in the registry, or a country number out of range: none");
    OK(fv_flag_country(FVP_DMR, 12346) == 0 && fv_flag_country(FVP_YSF, 12346) == 0,
       "the NXDN registry is not consulted for other modes");
    OK(fv_flag_country(FVP_DMR, 0) == 0 && fv_flag_country(FVP_DMR, 99999) == 0, "low ids: none");
    OK(fv_flag_country(FVP_DMR, 10000000) == 0 && fv_flag_country(FVP_DMR, 0xFFFFFF) == 0, "8 digits: none");
    OK(fv_flag_country(FVP_DMR, 9991234) == 0 && fv_flag_country(FVP_DMR, 1001234) == 0, "unallocated MCC: none");
    /* the prefix route (2026-12-23): YSF / M17 from the call sign, NXDN from the call sign when the record has no
     * country. tests/test_fvpfx.py runs fv_pfx.h itself against tools/fvpfx.py over every series. */
    int fr = cc_of("FR"), au = cc_of("AU");
    OK(fv_flag_country_of(FVP_YSF, 0, "N0DEF     ") == us, "YSF N0DEF -> US");
    OK(fv_flag_country_of(FVP_YSF, 0, "DL0CALL") == de, "YSF DL0CALL -> DE");
    OK(fv_flag_country_of(FVP_M17, 0, "G0CALL M") == gb, "M17 'G0CALL M' -> GB");
    OK(fv_flag_country_of(FVP_M17, 0, "VK2ABC") == au, "M17 VK2ABC -> AU");
    OK(fv_flag_country_of(FVP_YSF, 0, "DL/N0CALL") == de, "DL/N0CALL -> DE: the leading prefix wins");
    OK(fv_flag_country_of(FVP_YSF, 0, "N0CALL/P") == us && fv_flag_country_of(FVP_YSF, 0, "N0CALL/QRP") == us,
       "/P and /QRP are ignored");
    OK(fv_flag_country_of(FVP_YSF, 0, "N0CALL/MM") == 0 && fv_flag_country_of(FVP_M17, 0, "N0CALL/AM") == 0,
       "/MM and /AM: no flag");
    OK(fv_flag_country_of(FVP_YSF, 0, "3112345") == 0, "an all-digit field (a DMR id in YSF): no flag");
    OK(fv_flag_country_of(FVP_YSF, 0, 0) == 0 && fv_flag_country_of(FVP_YSF, 0, "") == 0, "no call sign: none");
    OK(fv_flag_country_of(FVP_DSTAR, 0, "DL0CALL") == 0, "D-STAR stays stock");
    OK(fv_flag_country_of(FVP_DMR, 3112345, "DL0CALL") == us, "DMR keeps the MCC route, whatever the text");
    OK(fv_flag_country(FVP_NXDN, 12347) == de, "NXDN: the registry's country wins over the prefix (N0NXA)");
    OK(fv_flag_country(FVP_NXDN, 12350) == fr, "NXDN: no country in the record -> the call sign's prefix (F5ABC)");
    OK(fv_flag_country(FVP_NXDN, 12351) == 0, "NXDN: an ambiguous prefix (3D2): none");
}

static void test_gates(void)
{
    for (unsigned v = 0; v < 256; v++)
        OK(fv_flag_sq_free(v) == (v != 7 && v != 8), "squelch byte %u", v);
    for (unsigned tab = 0; tab < 3; tab++)
        for (unsigned var = 0; var < 2; var++)
            for (unsigned band = 0; band < 2; band++)
                for (unsigned e = 0; e < 55; e++) {
                    uint32_t row = 0xC01316C8u + tab * 0x6E0u + var * 0x370u + band * 0x1B8u + e * 8u;
                    OK(fv_flag_elem_of(row) == (int)e, "row %08x -> elem %u (%d)", row, e, fv_flag_elem_of(row));
                }
    OK(fv_flag_elem_of(0xC01316C8u - 8) == -1 && fv_flag_elem_of(0xC0132B68u) == -1, "outside the tables");
    OK(fv_flag_elem_of(0xC0131DA8u + 43 * 8 + 2) == -1, "a misaligned row");
    OK(fv_flag_elem_of(0) == -1, "r6 = 0");
    OK(fv_flag_ink(0x0000) == 0xFFFF, "Black background -> white ink");
    OK(fv_flag_ink(0xFFFF) == 0x0000, "White background -> black ink");
    OK(fv_flag_ink(0x2104) == 0xFFFF && fv_flag_ink(0xF79E) == 0x0000, "the stock inks either way");
}

static void test_draw(uint16_t bg)
{
    int us = cc_of("US"), gb = cc_of("GB");
    reset(bg);
    fv_flag_draw(BX, BY, (unsigned)us);
    OK(flag_matches(us), "bg %04x: the US glyph, pixel for pixel", bg);
    OK(outside_dirty() == 0, "bg %04x: nothing outside the box", bg);
    for (int y = 0; y < FV_FLAG_BOX_HI; y++) {
        OK(fb[BY + y][BX] == bg && fb[BY + y][BX + FV_FLAG_GX - 1] == bg, "bg %04x: left margin row %d", bg, y);
        OK(fb[BY + y][BX + FV_FLAG_GX + FV_FLAG_COLS] == bg, "bg %04x: right margin row %d", bg, y);
    }
    reset(bg);
    fv_flag_draw(BX, BY, (unsigned)gb);
    {
        uint16_t ink = bg ? 0x0000 : 0xFFFF;
        int inked = 0, other = 0;
        for (int y = 0; y < FV_FLAG_BOX_HI; y++)
            for (int x = 0; x < FV_FLAG_BOX_WIDE; x++) {
                uint16_t v = fb[BY + y][BX + x];
                inked += v == ink; other += v != ink && v != bg;
            }
        OK(inked > 40 && other == 0, "bg %04x: GB in contrasting ink only (%d inked, %d other)", bg, inked, other);
        OK(fb[BY + FV_FLAG_LY][BX + FV_FLAG_LX + 1] == ink, "bg %04x: G's top bar is where the font says", bg);
    }
    OK(outside_dirty() == 0, "bg %04x: letters stay inside the box", bg);
    reset(bg);
    fv_flag_draw(BX, BY, 0);
    fv_flag_draw(BX, BY, FV_CC_N + 1);
    OK(box_px_not(bg) == 0, "bg %04x: nothing for 0 or out of range", bg);
}

static void test_tick(uint16_t bg)
{
    int us = cc_of("US"), de = cc_of("DE"), gb = cc_of("GB");
    reset(bg);
    heard(FVP_DMR, 3112345);
    fv_flag_tick(0, FVP_DMR);
    OK(t_nposts == 0, "bg %04x: no post while the tag is not up (the call screen)", bg);
    fv_flag_tick(1, FVP_DMR);
    OK(t_nposts == 1 && t_posts[0].elem == 43 && t_posts[0].state == 1, "bg %04x: one post, 43 on", bg);
    OK(flag_matches(us) && fv_flag_shown() == us, "bg %04x: US on the glass", bg);
    for (int i = 0; i < 20; i++) fv_flag_tick(1, FVP_DMR);
    OK(t_nposts == 1, "bg %04x: steady - no more posts (%d)", bg, t_nposts);

    heard(FVP_DMR, 2621234);                                   /* a new caller: a real transition, 3 then 1 */
    t_nposts = 0;
    fv_flag_tick(1, FVP_DMR);
    OK(t_nposts == 2 && t_posts[0].state == 3 && t_posts[1].state == 1, "bg %04x: country change 3 -> 1", bg);
    OK(flag_matches(de), "bg %04x: DE drawn", bg);

    heard(FVP_DMR, 2341234);
    fv_flag_tick(1, FVP_DMR);
    OK(fv_flag_shown() == gb && box_px_not(bg) > 40, "bg %04x: GB letters drawn", bg);

    t_nposts = 0;                                              /* the recent window ends: hand back, blank */
    fv_flag_tick(1, 0);
    OK(t_nposts == 1 && t_posts[0].elem == 43 && t_posts[0].state == 3, "bg %04x: cleared with a force-off", bg);
    OK(box_px_not(bg) == 0 && fv_flag_shown() == 0, "bg %04x: box blank after the call", bg);
    for (int i = 0; i < 20; i++) fv_flag_tick(1, 0);
    OK(t_nposts == 1, "bg %04x: and silent afterwards", bg);
    OK(outside_dirty() == 0, "bg %04x: nothing outside the box through all of it", bg);

    /* a recent call whose mode fv_stat does not describe, NXDN, YSF: nothing */
    heard(FVP_P25, 3112345); fv_flag_tick(1, FVP_DMR);
    OK(fv_flag_shown() == 0 && !fv_flag_up, "bg %04x: recent DMR but fv_stat says P25: nothing", bg);
    heard(FVP_NXDN, 3112345); fv_flag_tick(1, FVP_NXDN);
    heard(FVP_YSF, 0); fv_flag_tick(1, FVP_YSF);
    OK(!fv_flag_up && box_px_not(bg) == 0, "bg %04x: NXDN not in the registry / YSF: nothing", bg);
    heard(FVP_NXDN, 12347); fv_flag_tick(1, FVP_NXDN);
    OK(flag_matches(de), "bg %04x: NXDN 12347 -> DE (the registry's country)", bg);
    heard(FVP_YSF, 0); fv_flag_tick(1, FVP_YSF);
    OK(!fv_flag_up && box_px_not(bg) == 0, "bg %04x: then YSF: cleared", bg);
    heard(FVP_P25, 3112345); fv_flag_tick(1, FVP_P25);
    OK(flag_matches(us), "bg %04x: P25 3112345 -> US", bg);
    /* YSF / M17: the prefix of the call sign in fv_stat.src_call */
    heard(FVP_YSF, 0); set_call("DL0CALL"); fv_flag_tick(1, FVP_YSF);
    OK(flag_matches(cc_of("DE")), "bg %04x: YSF DL0CALL -> the DE flag", bg);
    heard(FVP_M17, 0); set_call("N0CALL/P"); fv_flag_tick(1, FVP_M17);
    OK(flag_matches(us), "bg %04x: M17 N0CALL/P -> the US flag", bg);
    heard(FVP_YSF, 0); set_call("G0CALL"); fv_flag_tick(1, FVP_YSF);
    OK(fv_flag_shown() == gb && box_px_not(bg) > 40, "bg %04x: YSF G0CALL -> GB letters", bg);
    heard(FVP_YSF, 0); set_call("N0CALL/MM"); fv_flag_tick(1, FVP_YSF);
    OK(!fv_flag_up && box_px_not(bg) == 0, "bg %04x: YSF N0CALL/MM -> cleared, no flag", bg);
    heard(FVP_YSF, 0); set_call("DL0CALL"); fv_flag_tick(1, FVP_M17);
    OK(!fv_flag_up, "bg %04x: recent M17 but fv_stat says YSF: nothing", bg);
    set_call("");
}

static void test_squelch(uint16_t bg)
{
    reset(bg);
    heard(FVP_DMR, 3112345);
    fv_flag_t_sq = 7;                                          /* Code Squelch on, flag never up */
    fv_flag_tick(1, FVP_DMR);
    OK(t_nposts == 0, "bg %04x: 620 Code: the tick posts nothing", bg);
    kw_elem_post(0, 43, 1);                                    /* 0xC005428E's own DCS post */
    OK(t_stock_draws == 1 && fb[BY + 5][BX + 4] == T_STOCK_INK, "bg %04x: stock DCS drawn", bg);
    OK(fv_astat.flag_draws == 0, "bg %04x: H1 never drew a flag over DCS", bg);

    reset(bg);                                                 /* flag up, then the operator sets Code */
    heard(FVP_DMR, 3112345);
    fv_flag_tick(1, FVP_DMR);
    OK(fv_flag_up, "bg %04x: flag up", bg);
    fv_flag_t_sq = 7;
    kw_elem_post(0, 43, 1);                                    /* stock's post: already 1, so nothing redraws */
    OK(t_stock_draws == 0, "bg %04x: (the model agrees stock alone would leave the flag)", bg);
    t_nposts = 0;
    fv_flag_tick(1, FVP_DMR);
    OK(t_nposts == 2 && t_posts[0].elem == 43 && t_posts[0].state == 3 && t_posts[1].elem == 43 &&
       t_posts[1].state == 1, "bg %04x: yield: 43 off then 43 on", bg);
    OK(t_stock_draws == 1 && fb[BY + 5][BX + 4] == T_STOCK_INK && !fv_flag_up, "bg %04x: DCS back", bg);
    OK(fv_astat.flag_yields == 1, "bg %04x: one yield counted", bg);
    for (int i = 0; i < 10; i++) fv_flag_tick(1, FVP_DMR);
    OK(t_nposts == 2, "bg %04x: and nothing more while Code is on", bg);

    reset(bg);                                                 /* flag up, then Callsign */
    heard(FVP_DMR, 3112345);
    fv_flag_tick(1, FVP_DMR);
    fv_flag_t_sq = 8;
    t_nposts = 0;
    fv_flag_tick(1, FVP_DMR);
    OK(t_nposts == 2 && t_posts[1].elem == 42 && t_posts[1].state == 1, "bg %04x: yield to CCS posts 42", bg);
    OK(t_stock_draws == 1 && ((fv_flag_t_est[42] >> 1) & 3) == 1 && fv_flag_t_est[43] == 0, "bg %04x: CCS on", bg);

    fv_flag_t_sq = 6;                                          /* back to Off: the flag returns */
    fv_flag_tick(1, FVP_DMR);
    OK(fv_flag_up && flag_matches(cc_of("US")), "bg %04x: 620 Off again: the flag is back", bg);

    reset(bg);                                                 /* H1 with nothing to show and 620 Off: blank */
    {
        uint16_t p[8] = { BX, BY, 26, 12, 8, 0, 0x13, 0xFFFF };
        OK(fv_flag_h1(p, 1, 0, 43) == 1 && box_px_not(bg) == 0, "bg %04x: H1, no decision: blank, not DCS", bg);
        OK(fv_flag_h1(p, 1, 1, 43) == 0, "band B: stock");
        OK(fv_flag_h1(p, 0, 0, 43) == 0, "the erase pass: stock");
        OK(fv_flag_h1(p, 1, 0, 19) == 0 && fv_flag_h1(p, 1, 0, 44) == 0, "elements 19 / 44: stock");
        fv_flag_t_sq = 8;
        OK(fv_flag_h1(p, 1, 0, 42) == 0, "Callsign Squelch: stock CCS");
    }
}

static void test_lost(uint16_t bg)
{
    reset(bg);
    heard(FVP_DMR, 3112345);
    t_covered = 1;                                             /* posted while covered: recorded, not drawn */
    fv_flag_tick(1, FVP_DMR);
    for (int i = 0; i < 10; i++) fv_flag_tick(1, FVP_DMR);
    OK(fv_astat.flag_relost == FV_FLAG_TICKS_TRIES, "bg %04x: bounded retries (%u)", bg, fv_astat.flag_relost);
    OK(t_nposts <= 1 + 2 * FV_FLAG_TICKS_TRIES, "bg %04x: no post war (%d posts)", bg, t_nposts);
    t_covered = 0;
    heard(FVP_DMR, 2621234);                                   /* new text re-arms the budget */
    fv_flag_tick(1, FVP_DMR);
    OK(flag_matches(cc_of("DE")), "bg %04x: recovers on the next decision", bg);

    erase();                                                   /* something repainted the box under us */
    fv_flag_tick(1, FVP_DMR);
    OK(flag_matches(cc_of("DE")), "bg %04x: lost glass is redrawn", bg);
    fv_flag_t_est[43] = 3 << 1;                                /* stock forced 43 off (a channel step) */
    erase();
    fv_flag_tick(1, FVP_DMR);
    OK(flag_matches(cc_of("DE")) && ((fv_flag_t_est[43] >> 1) & 3) == 1, "bg %04x: re-posted after a force-off", bg);
}

int main(void)
{
    test_country();
    test_gates();
    for (int b = 0; b < 2; b++) {
        uint16_t bg = b ? 0xFFFF : 0x0000;
        test_draw(bg);
        test_tick(bg);
        test_squelch(bg);
        test_lost(bg);
    }
    printf("flag_test: %d checks, %d failed\n", checks, fails);
    return fails ? 1 : 0;
}
