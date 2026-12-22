/* cwtone_test.c - franken/cw_tone.h (the DSP tone detector) on its own, and then end to end into
 * src/fv_morse.h: synthesise the audio a CW signal puts on the speaker, run the detector over it in the same
 * 24-sample blocks fv_hook_conv gets, and check the text that comes out of the Morse decoder.
 *   build/cwtone_test             run the checks; exit status 0 = all PASS
 *   build/cwtone_test --sweep     print the decode against signal-to-noise ratio, one line per SNR
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 *
 * The audio model: a sine at the pitch while the key is down, plus Gaussian noise throughout, plus a raised
 * cosine of 5 ms on each edge, because a real receiver's filter does not produce square keying and a decoder
 * that only works on square edges is a decoder that only works in a test.
 */
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <math.h>
#include "../franken/cw_tone.h"
#include "../src/fv_cwrx.h"

static int fails, checks;
#define OK(c, ...) do { checks++; if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); \
                                              printf(__VA_ARGS__); printf("\n"); } } while (0)

/* A deterministic Gaussian: two uniforms from a 32-bit LCG, Box-Muller. No rand(), so a failure repeats. */
static uint32_t lcg = 1234567u;
static double urand(void) { lcg = lcg * 1664525u + 1013904223u; return ((lcg >> 8) + 1.0) / 16777218.0; }
static double gauss(void) { return sqrt(-2.0 * log(urand())) * cos(6.283185307179586 * urand()); }

#define BLOCK 24                                        /* the converter hook's block: 24 samples, 0.5 ms */

struct gen {
    struct cw_tone  t;
    struct fv_cwrx  rx;
    uint32_t cursor;
    double   phase, env, step;
    double   amp, noise;
    int      hz;
    uint32_t lost;                                      /* windows the reader missed, if it ever does */
    int      nev;
    struct { int mark, ms; } ev[512];
};

static void gen_init(struct gen *g, int pitch, int detect_hz, double amp, double noise, int wpm_hint)
{
    cw_tone_init(&g->t, detect_hz);
    fv_cwrx_init(&g->rx, wpm_hint);
    g->cursor = 0;
    g->phase = 0.0; g->env = 0.0;
    g->step = 6.283185307179586 * pitch / CW_TONE_RATE;
    g->amp = amp; g->noise = noise; g->hz = pitch;
    g->lost = 0; g->nev = 0;
}

/* Push `ms` of audio with the key up or down, in 24-sample blocks, draining the event ring as it fills. */
static void gen_play(struct gen *g, int key, int ms)
{
    int total = ms * CW_TONE_RATE / 1000, i, k;
    int32_t blk[BLOCK];
    const double rise = 5.0 * CW_TONE_RATE / 1000.0;     /* 5 ms raised-cosine edges */
    for (i = 0; i < total; i += BLOCK) {
        for (k = 0; k < BLOCK; k++) {
            double want = key ? 1.0 : 0.0, v;
            g->env += (want - g->env) / rise * 3.1416;   /* close enough to a raised cosine for this purpose */
            if (g->env > 1.0) g->env = 1.0;
            if (g->env < 0.0) g->env = 0.0;
            g->phase += g->step;
            v = g->amp * g->env * sin(g->phase) + g->noise * gauss();
            if (v > 32767.0) v = 32767.0;
            if (v < -32768.0) v = -32768.0;
            blk[k] = (int32_t)v << 16;                   /* a 16-bit sample in the top half of the slot */
        }
        cw_tone_block(&g->t, blk, BLOCK, 16);
        /* Drain the window ring exactly as the ARM would: read every level published since last time, and
         * note any edge the decision stage produced. A cursor that fell behind the ring counts the loss. */
        while (g->cursor != g->t.seq) {
            uint32_t before;
            int level;
            if (g->t.seq - g->cursor > CW_TONE_RING) {
                g->lost += (g->t.seq - g->cursor) - CW_TONE_RING;
                g->cursor = g->t.seq - CW_TONE_RING;
            }
            level = g->t.ring[g->cursor % CW_TONE_RING];
            g->cursor++;
            before = g->rx.edges;
            fv_cwrx_level(&g->rx, level);
            if (g->rx.edges != before && g->nev < 512) {
                g->ev[g->nev].mark = g->rx.last_mark;
                g->ev[g->nev].ms = g->rx.last_ms;
                g->nev++;
            }
        }
    }
}

static void gen_text(struct gen *g, const char *text, int wpm)
{
    struct fv_morse_el el[512];
    int n = fv_morse_encode(text, el, 512), i, dit = fv_morse_dit_ms(wpm);
    gen_play(g, 0, 300);                                 /* lead-in: the floor has to settle on noise alone */
    for (i = 0; i < n; i++) gen_play(g, el[i].mark, el[i].dits * dit);
    gen_play(g, 0, 400);
    fv_cwrx_idle(&g->rx, 200);
}

static void test_cos(void)
{
    int i;
    for (i = -720; i <= 720; i += 7) {
        double a = i * 3.141592653589793 / 180.0;
        double d = cw__cosf((float)a) - cos(a);
        OK(fabs(d) < 2e-5, "cw__cosf(%d deg) is off by %g", i, d);
    }
}

static void test_detector(void)
{
    struct gen g;
    /* A clean 800 Hz tone, 100 ms on and 100 ms off, repeated: the events must be 100 ms +- one window. */
    gen_init(&g, 800, 800, 8000.0, 50.0, 20);
    gen_play(&g, 0, 300);
    {
        int i, nm = 0, ng = 0, bad = 0;
        for (i = 0; i < 6; i++) { gen_play(&g, 1, 100); gen_play(&g, 0, 100); }
        int msum = 0;
        for (i = 1; i < g.nev; i++) {                   /* event 0 is the lead-in gap, which is not 100 ms */
            /* The edge moves by a window or two because the threshold crossing moves with the noise: at
             * 4 ms a window that is +-8 ms on an element, and the Morse layer's dit/dah bands are far wider
             * than that. So the per-event bound is loose and the MEAN is where the accuracy is asserted. */
            if (g.ev[i].ms < 70 || g.ev[i].ms > 130) bad++;
            if (g.ev[i].mark) { nm++; msum += g.ev[i].ms; } else ng++;
        }
        OK(nm >= 5, "only %d marks were detected out of 6", nm);
        OK(ng >= 5, "only %d gaps were detected out of 6", ng);
        OK(bad == 0, "%d events were outside 70-130 ms", bad);
        OK(nm && msum / nm >= 95 && msum / nm <= 105, "the marks average %d ms, expected 100",
           nm ? msum / nm : 0);
        OK(g.lost == 0, "%u windows were lost while draining the ring", g.lost);
    }

    /* The filter, measured rather than asserted. Drive the detector with a steady tone at each frequency and
     * take the best window power; the shape is the thing a user feels as selectivity. A 192-sample Hann
     * window is about 250 Hz wide, so this is not a CW filter and does not pretend to be - it is roughly what
     * an operator hears with the radio's own SSB audio filtering. */
    {
        double peak = 0, resp[31];
        int f, i;
        for (f = 200, i = 0; f <= 3200; f += 100, i++) {
            struct cw_tone t;
            double ph = 0.0, step = 6.283185307179586 * f / CW_TONE_RATE, best = 0;
            int w, k;
            int32_t blk[BLOCK];
            cw_tone_init(&t, 800);
            for (w = 0; w < 20 * CW_TONE_WIN / BLOCK; w++) {
                uint32_t seq = t.seq;
                for (k = 0; k < BLOCK; k++) { ph += step; blk[k] = (int32_t)(8000 * sin(ph)) << 16; }
                cw_tone_block(&t, blk, BLOCK, 16);
                /* The ring holds the top 16 bits of the IEEE word; put a representative float back so the
                 * response is read in the units a dB is computed in. */
                if (t.seq != seq) {
                    union { float f; uint32_t u; } c;
                    c.u = (uint32_t)t.ring[(t.seq - 1) % CW_TONE_RING] << 16;
                    if (c.f > best) best = c.f;
                }
            }
            resp[i] = best;
            if (f == 800) peak = best;
        }
        OK(peak > 0, "no response at the centre");
        OK(10 * log10(resp[(800 - 200) / 100] / peak) > -0.1, "the peak is not at the centre");
        /* Half a bin out the response is still useful - this is what lets an untuned operator decode. */
        OK(10 * log10(resp[(900 - 200) / 100] / peak) > -2.0, "100 Hz off is %.1f dB down",
           10 * log10(resp[(900 - 200) / 100] / peak));
        /* Two bins out it is 25 dB down, and 2.8 bins out 35 dB. A plain rectangular Goertzel managed 13 dB
         * and keyed on a 1500 Hz tone in this very test; that is why cw_tone.h carries three bins. */
        OK(10 * log10(resp[(1300 - 200) / 100] / peak) < -25.0, "500 Hz off is only %.1f dB down",
           10 * log10(resp[(1300 - 200) / 100] / peak));
        OK(10 * log10(resp[(1500 - 200) / 100] / peak) < -35.0, "700 Hz off is only %.1f dB down",
           10 * log10(resp[(1500 - 200) / 100] / peak));
        OK(10 * log10(resp[(2000 - 200) / 100] / peak) < -50.0, "1200 Hz off is only %.1f dB down",
           10 * log10(resp[(2000 - 200) / 100] / peak));
    }

    /* And the consequence, keyed rather than plotted: a 1500 Hz tone at an ordinary on-air signal-to-noise
     * ratio does not key an 800 Hz detector. It WOULD if it were 40 dB above the noise, because the filter is
     * 40 dB deep there and no threshold can tell a signal from one louder than the rejection - which is also
     * true of the operator's ears, and is the reason this is a measured limit and not a bug. */
    gen_init(&g, 1500, 800, 8000.0, 600.0, 20);
    gen_play(&g, 0, 300);
    {
        int i;
        for (i = 0; i < 4; i++) { gen_play(&g, 1, 100); gen_play(&g, 0, 100); }
        OK(g.nev == 0, "a 1500 Hz tone at 22 dB SNR produced %d events in an 800 Hz detector", g.nev);
    }

    /* Silence produces nothing, and the floor does not run away to zero and start keying on rounding. */
    gen_init(&g, 800, 800, 0.0, 0.0, 20);
    gen_play(&g, 0, 2000);
    {
        OK(g.nev == 0, "digital silence produced %d events", g.nev);
        OK(fv_cwrx_margin(&g.rx) < FV_CWRX_ON_DB, "digital silence sits %d counts above the floor",
           fv_cwrx_margin(&g.rx));
    }
    /* The window ring reports loss rather than quietly wrapping. A reader that is CW_TONE_RING behind has
     * lost 128 ms, which is two dits at 20 WPM - the ARM has to be told, not left to decode a hole. */
    {
        struct cw_tone t;
        uint32_t cur = 0, lost = 0;
        int i;
        cw_tone_init(&t, 800);
        for (i = 0; i < CW_TONE_RING + 5; i++) { t.ring[t.seq % CW_TONE_RING] = (uint16_t)i; t.seq++; }
        if (t.seq - cur > CW_TONE_RING) { lost = (t.seq - cur) - CW_TONE_RING; cur = t.seq - CW_TONE_RING; }
        OK(lost == 5, "%u windows lost, expected 5", lost);
        OK(t.ring[cur % CW_TONE_RING] == 5, "the oldest window held is %u, expected 5",
           t.ring[cur % CW_TONE_RING]);
    }
}

static int decode(const char *text, int wpm, int pitch, int detect, double amp, double noise, char *out)
{
    struct gen g;
    lcg = 1234567u;                                      /* each case gets the same noise, so a failure repeats */
    gen_init(&g, pitch, detect, amp, noise, 20);
    gen_text(&g, text, wpm);
    strcpy(out, fv_cwrx_line(&g.rx));
    return g.rx.morse.overrun;
}

static void test_end_to_end(void)
{
    char line[FV_MORSE_LINE + 1];
    int over;

    over = decode("CQ DE N0CALL K", 20, 800, 800, 8000.0, 50.0, line);
    OK(!strcmp(line, "CQ DE N0CALL K"), "clean 20 WPM decoded \"%s\"", line);
    OK(over == 0, "%d overruns on a clean signal", over);

    over = decode("CQ DE N0CALL K", 13, 800, 800, 8000.0, 50.0, line);
    OK(!strcmp(line, "CQ DE N0CALL K"), "clean 13 WPM decoded \"%s\"", line);

    over = decode("RST 599 QTH EM54", 25, 600, 600, 8000.0, 50.0, line);
    OK(!strcmp(line, "RST 599 QTH EM54"), "600 Hz pitch at 25 WPM decoded \"%s\"", line);

    /* The operator has not tuned exactly: the tone is 60 Hz off the detector, well inside the 250 Hz bin. */
    over = decode("CQ DE N0CALL", 18, 860, 800, 8000.0, 50.0, line);
    OK(!strcmp(line, "CQ DE N0CALL"), "60 Hz off tune decoded \"%s\"", line);

    /* A weak signal: the tone is only 6 dB above the noise in the detector's bin. */
    over = decode("CQ DE N0CALL", 18, 800, 800, 1200.0, 600.0, line);
    OK(!strcmp(line, "CQ DE N0CALL"), "weak signal decoded \"%s\"", line);

    /* The volume knob is turned down. Everything is a ratio, so an eighth of the amplitude changes nothing. */
    over = decode("CQ DE N0CALL", 18, 800, 800, 1000.0, 6.0, line);
    OK(!strcmp(line, "CQ DE N0CALL"), "quiet decoded \"%s\"", line);
}

static void sweep(void)
{
    static const double amp[] = { 12000, 6000, 3000, 1500, 800, 500, 350, 250 };
    char line[FV_MORSE_LINE + 1];
    int i;
    printf("  amp  noise   SNR(dB)  decoded\n");
    for (i = 0; i < (int)(sizeof amp / sizeof amp[0]); i++) {
        double n = 600.0;
        lcg = 1234567u;
        decode("CQ DE N0CALL", 18, 800, 800, amp[i], n, line);
        printf("%6.0f %6.0f  %7.1f  \"%s\"\n", amp[i], n, 20.0 * log10(amp[i] / n / 1.41), line);
    }
}

int main(int argc, char **argv)
{
    if (argc > 1 && !strcmp(argv[1], "--sweep")) { sweep(); return 0; }
    test_cos();
    test_detector();
    test_end_to_end();
    printf("cwtone_test: %d checks, %d failures\n", checks, fails);
    return fails ? 1 : 0;
}
