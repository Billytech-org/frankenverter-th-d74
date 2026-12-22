/* cwtx_test.c - CW transmit: src/fv_cwtx.h feeding franken/cw_key.h, and then the whole way round - key a
 * message, make the audio a receiver would hear from it, and read it back with the decoder.
 *   build/cwtx_test            run the checks; exit status 0 = all PASS
 *   build/cwtx_test --dump     print the key schedule for a short message, one line per element
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 *
 * Two modes, two receivers. CW_KEY_TONE puts an audio tone into the modulator, so an FM receiver recovers
 * the modulation itself - the test feeds the keyer's own output straight into the detector, which also
 * proves the resonator's frequency and that its amplitude does not drift. CW_KEY_SHIFT moves the carrier, so
 * a CW or SSB receiver hears a tone at the operator's pitch during a mark and a different, lower one during
 * a space; the test synthesises exactly that.
 */
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <math.h>
#include "../franken/cw_key.h"
#include "../franken/cw_tone.h"
#include "../src/fv_cwtx.h"
#include "../src/fv_cwrx.h"

static int fails, checks;
#define OK(c, ...) do { checks++; if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); \
                                              printf(__VA_ARGS__); printf("\n"); } } while (0)
#define BLOCK 24
#define RATE  48000
#define SHIFT_REJECT 0.01    /* a 500 Hz CW filter 600 Hz out of band: -40 dB */

static uint32_t lcg = 1234567u;
static double urand(void) { lcg = lcg * 1664525u + 1013904223u; return ((lcg >> 8) + 1.0) / 16777218.0; }
static double gauss(void) { return sqrt(-2.0 * log(urand())) * cos(6.283185307179586 * urand()); }

/* The two numbers the ARM reads out of tools/cwcoef.py's table for a pitch. */
static float two_cos_w(int hz) { return (float)(2.0 * cos(2.0 * M_PI * hz / RATE)); }
static float amp_sin_w(int hz, double amp) { return (float)(amp * sin(2.0 * M_PI * hz / RATE)); }

/* Run a whole transmission. `mode` is CW_KEY_SHIFT or CW_KEY_TONE. The decoded line goes to `out`. */
static void transmit(const char *text, int wpm, int pitch, int mode, double noise, char *out, int *starved)
{
    struct fv_cwtx tx;
    struct cw_key key;
    struct cw_tone tone;
    struct fv_cwrx rx;
    uint32_t cursor = 0;
    double space_phase = 0.0;
    int guard = 0, tail = 0;

    lcg = 1234567u;
    *starved = 0;
    fv_cwtx_set(&tx, text, wpm);
    cw_key_init(&key, mode, mode == CW_KEY_TONE ? 0.0f : 8000.0f, two_cos_w(pitch), amp_sin_w(pitch, 8000.0));
    cw_tone_init(&tone, pitch);
    fv_cwrx_init(&rx, 20);

    /* A lead-in of nothing, so the decoder's floor settles on the noise before the first mark. */
    for (guard = 0; guard < 1200; guard++) {           /* 1200 blocks = 600 ms */
        float mod[BLOCK];
        int32_t air[BLOCK];
        int i;
        cw_key_block(&key, mod, BLOCK);
        for (i = 0; i < BLOCK; i++) air[i] = (int32_t)(noise * gauss()) << 16;
        cw_tone_block(&tone, air, BLOCK, 16);
        while (cursor != tone.seq) { fv_cwrx_level(&rx, tone.ring[cursor % CW_TONE_RING]); cursor++; }
    }
    key.starved = 0;                                   /* the lead-in is meant to starve it */

    for (guard = 0; guard < 400000; guard++) {
        float mod[BLOCK];
        int32_t air[BLOCK];
        int i, mark;
        uint32_t blocks;
        /* The ARM's refill: push whatever the ring will take. */
        while (fv_cwtx_next(&tx, &mark, &blocks)) {
            if (!cw_key_push(&key, mark, blocks)) break;
            fv_cwtx_advance(&tx);
        }
        if (!fv_cwtx_pending(&tx) && !cw_key_busy(&key)) {
            /* The transmission is over, but the receiver has not heard the end of the last mark yet. Keep the
             * channel running for 600 ms of quiet so the falling edge and the word gap after it arrive, which
             * is what really happens: the operator stops sending, the receiver keeps listening. The starve
             * count is taken here, before the tail deliberately starves the keyer. */
            if (!*starved) *starved = (int)key.starved + 1;   /* +1: 0 is "not taken yet" */
            if (++tail > 1200) break;
        }
        cw_key_block(&key, mod, BLOCK);
        for (i = 0; i < BLOCK; i++) {
            double v;
            if (mode == CW_KEY_TONE) {
                v = mod[i];                            /* an FM receiver recovers the modulation itself */
            } else {
                /* The carrier is `level` high during a mark, and 600 Hz lower during a space. A receiver
                 * tuned for the mark hears the pitch; during a space the shifted carrier falls outside the
                 * radio's own CW filter, which is what rejects it - our 4 ms window, a 250 Hz bin, could not.
                 * SHIFT_REJECT is that filter's stopband 600 Hz out: -40 dB for a 500 Hz CW filter. */
                double f = (mod[i] != 0.0f) ? pitch : pitch - 600.0;
                double a = (mod[i] != 0.0f) ? 8000.0 : 8000.0 * SHIFT_REJECT;
                space_phase += 2.0 * M_PI * f / RATE;
                v = a * sin(space_phase);
            }
            v += noise * gauss();
            if (v > 32767.0) v = 32767.0;
            if (v < -32768.0) v = -32768.0;
            air[i] = (int32_t)v << 16;
        }
        cw_tone_block(&tone, air, BLOCK, 16);
        while (cursor != tone.seq) { fv_cwrx_level(&rx, tone.ring[cursor % CW_TONE_RING]); cursor++; }
    }
    fv_cwrx_idle(&rx, 200);
    strcpy(out, fv_cwrx_line(&rx));
    if (*starved) (*starved)--;
}

static void test_timing(void)
{
    struct fv_cwtx tx;
    OK(fv_cwtx_dit_blocks(20) == 120, "20 WPM is 120 blocks, got %d", fv_cwtx_dit_blocks(20));
    OK(fv_cwtx_dit_blocks(10) == 240, "10 WPM is 240 blocks, got %d", fv_cwtx_dit_blocks(10));
    OK(fv_cwtx_dit_blocks(1) == fv_cwtx_dit_blocks(FV_MORSE_WPM_MIN), "below the floor clamps");
    OK(fv_cwtx_dit_blocks(999) == fv_cwtx_dit_blocks(FV_MORSE_WPM_MAX), "above the ceiling clamps");

    /* PARIS is 50 dits including the word gap that follows it, so the word alone is 43. */
    OK(fv_cwtx_set(&tx, "PARIS", 20) > 0, "PARIS did not encode");
    OK(fv_cwtx_blocks(&tx) == 43u * 120u, "PARIS at 20 WPM is %u blocks, expected %u",
       fv_cwtx_blocks(&tx), 43u * 120u);
    OK(fv_cwtx_ms(&tx) == 2580, "PARIS at 20 WPM is %u ms, expected 2580", fv_cwtx_ms(&tx));

    /* A message too long for the buffer is refused outright, not truncated. */
    {
        char big[FV_CWTX_TEXT * 4];
        int i;
        for (i = 0; i < (int)sizeof big - 1; i++) big[i] = '0';   /* '0' is five dahs: the longest character */
        big[sizeof big - 1] = 0;
        OK(fv_cwtx_set(&tx, big, 20) == -1, "an over-long message was not refused");
        OK(tx.n == 0, "a refused message left %d elements loaded", tx.n);
    }
}

static void test_ring(void)
{
    struct cw_key key;
    struct fv_cwtx tx;
    int mark = -1, pushed = 0;
    uint32_t blocks = 0;
    cw_key_init(&key, CW_KEY_SHIFT, 1.0f, two_cos_w(800), 0.0f);
    fv_cwtx_set(&tx, "CQ CQ CQ DE N0CALL", 20);
    while (fv_cwtx_next(&tx, &mark, &blocks)) {
        if (!cw_key_push(&key, mark, blocks)) break;
        fv_cwtx_advance(&tx);
        pushed++;
    }
    OK(pushed == CW_KEY_RING, "the ring took %d elements, expected %d", pushed, CW_KEY_RING);
    OK(cw_key_room(&key) == 0, "a full ring reports %u free", cw_key_room(&key));
    OK(key.dropped == 1, "a refused push was counted %u times, expected 1", key.dropped);
    OK(fv_cwtx_pending(&tx) > 0, "the message should not have fitted");
    /* The refused element is still the next one: nothing was lost. */
    {
        int m2 = -1;
        uint32_t b2 = 0;
        OK(fv_cwtx_next(&tx, &m2, &b2) && m2 == mark && b2 == blocks,
           "the refused element was not still pending");
    }
    /* An empty ring keys nothing and says so. */
    {
        struct cw_key k2;
        float mod[BLOCK];
        int i;
        cw_key_init(&k2, CW_KEY_SHIFT, 5.0f, two_cos_w(800), 0.0f);
        for (i = 0; i < 10; i++) cw_key_block(&k2, mod, BLOCK);
        OK(k2.starved == 10, "an empty ring starved %u times in 10 blocks", k2.starved);
        OK(mod[0] == 0.0f, "an empty ring put %g on the modulator", (double)mod[0]);
    }
}

static void test_tone_shape(void)
{
    /* The resonator must run at the pitch and keep its amplitude over a long mark - the usual objection to
     * generating a tone this way. Two seconds of key-down is 4000 blocks. */
    struct cw_key key;
    float mod[BLOCK];
    int i, b, zc = 0, prev = 0;
    double peak_first = 0, peak_last = 0;
    cw_key_init(&key, CW_KEY_TONE, 0.0f, two_cos_w(800), amp_sin_w(800, 8000.0));
    cw_key_push(&key, 1, 4000);
    for (b = 0; b < 4000; b++) {
        cw_key_block(&key, mod, BLOCK);
        for (i = 0; i < BLOCK; i++) {
            int s = mod[i] >= 0.0f ? 1 : -1;
            if (b > 2 && prev && s != prev) zc++;
            prev = s;
            if (b < 100 && fabs(mod[i]) > peak_first) peak_first = fabs(mod[i]);
            if (b > 3900 && fabs(mod[i]) > peak_last) peak_last = fabs(mod[i]);
        }
    }
    if (getenv("CWTX_SHOW")) printf("zc=%d peak_first=%.1f peak_last=%.1f\n", zc, peak_first, peak_last);
    OK(zc > 3150 && zc < 3250, "%d zero crossings in 2 s, expected about 3200 for 800 Hz", zc);
    OK(peak_first > 7900 && peak_first < 8100, "the tone starts at %.0f, expected 8000", peak_first);
    OK(fabs(peak_last - peak_first) < 80.0, "the amplitude drifted from %.0f to %.0f over two seconds",
       peak_first, peak_last);
}

static void test_round_trip(void)
{
    char line[FV_MORSE_LINE + 1];
    int starved;

    transmit("CQ DE N0CALL K", 20, 800, CW_KEY_TONE, 50.0, line, &starved);
    OK(!strcmp(line, "CQ DE N0CALL K"), "MCW at 20 WPM came back as \"%s\"", line);
    OK(starved == 0, "the ARM fell behind %d times", starved);

    transmit("CQ DE N0CALL K", 13, 600, CW_KEY_TONE, 50.0, line, &starved);
    OK(!strcmp(line, "CQ DE N0CALL K"), "MCW at 13 WPM, 600 Hz came back as \"%s\"", line);

    transmit("RST 599 73", 25, 800, CW_KEY_TONE, 50.0, line, &starved);
    OK(!strcmp(line, "RST 599 73"), "MCW at 25 WPM came back as \"%s\"", line);

    transmit("CQ DE N0CALL K", 20, 800, CW_KEY_SHIFT, 50.0, line, &starved);
    OK(!strcmp(line, "CQ DE N0CALL K"), "CW on FM at 20 WPM came back as \"%s\"", line);
    OK(starved == 0, "the ARM fell behind %d times", starved);

    transmit("CQ DE N0CALL", 18, 800, CW_KEY_TONE, 600.0, line, &starved);
    OK(!strcmp(line, "CQ DE N0CALL"), "MCW in noise came back as \"%s\"", line);
}

static void dump(void)
{
    struct fv_cwtx tx;
    int mark, i = 0;
    uint32_t blocks;
    fv_cwtx_set(&tx, "CQ DE", 20);
    printf("  \"CQ DE\" at %d WPM: %d elements, %u blocks, %u ms\n", tx.wpm, tx.n,
           fv_cwtx_blocks(&tx), fv_cwtx_ms(&tx));
    while (fv_cwtx_next(&tx, &mark, &blocks)) {
        printf("    %2d  %-4s %5u blocks  %5u ms\n", i++, mark ? "KEY" : "gap", blocks,
               blocks * 1000u / FV_CWTX_BLOCK_HZ);
        fv_cwtx_advance(&tx);
    }
}

int main(int argc, char **argv)
{
    if (argc > 1 && !strcmp(argv[1], "--dump")) { dump(); return 0; }
    test_timing();
    test_ring();
    test_tone_shape();
    test_round_trip();
    printf("cwtx_test: %d checks, %d failures\n", checks, fails);
    return fails ? 1 : 0;
}
