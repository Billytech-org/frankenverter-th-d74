/* cw_tone.h - the DSP half of the CW decoder, and nothing more than that half: a three-bin Goertzel on the
 * speaker block, publishing one number per 4 ms window into a ring the ARM reads. No threshold, no
 * hysteresis, no timing, no Morse. src/fv_cwrx.h is the other half and runs on the ARM.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 *
 * WHY THE SPLIT IS *HERE* AND NOT ONE STAGE LATER. It was going to be: Goertzel, threshold, hysteresis and
 * edge events on the DSP, and only Morse on the ARM. Then it was measured with the shipped flags (TI CGT
 * 8.5.0, -mv6740 --abi=eabi --c99 --mem_model:data=far -O2 --fp_mode=relaxed):
 *
 *     coefficients from a pitch (cos, sin)   864 bytes      -> moved to a build-time table in the ARM patch
 *     set + block + decide + ring + read   1,120 bytes      -> still too much
 *     struct cw_tone                         116 bytes
 *
 * against 1,272 contiguous bytes free in FVDDR (dsp/hook/build.sh's map, 2026-12-15 - docs/BUDGET.md's 1,176
 * is an older build). 1,236 of 1,272 is not a fit, it is a cliff, and that is before a line of glue in
 * fv_hook.c. So the decision stage went to the ARM as well, where it is integer code in a 1.09 MB region.
 * docs/BUDGET.md's rule - decide which processor a feature lands on before writing it - is the rule that was
 * followed, and this is what it cost to follow it honestly. What is left here, measured the same way:
 *
 *     cw_tone_set + cw_tone_block            608 bytes  (.text, -DCW_TONE_NO_TRIG)
 *     struct cw_tone                         132 bytes
 *                                            ---------
 *                                            740 of 1,272, leaving 532 for the hook's own glue
 *
 * and the ARM half (src/fv_cwrx.h plus src/fv_morse.h) is 932 bytes of Thumb code, 129 of rodata and 120 of
 * bss, against 1.09 MB. The expensive half is the cheap one.
 *
 * WHAT THE RING CARRIES. The top 16 bits of the IEEE 754 word for the window's power. For a non-negative
 * float those bits are monotone in the value, so the ARM can compare and order them without any float
 * support at all, and they are close enough to a logarithm that a RATIO becomes a DIFFERENCE: the exponent
 * field lands in bits 7-14, so one octave is 128 counts and the 9x "key down" threshold is +406. That is why
 * this is not a hack - the comparison the decision needs is exactly the comparison these bits support.
 *
 * THE INPUT is tbl[6] in fv_hook_conv: 24 McASP words, AXR1 slot 0, the speaker, every 0.5 ms, already in a
 * register when the hook runs. The words are POST-VOLUME (measured, docs/CW.md 2.3), which is why nothing
 * here or in fv_cwrx.h ever compares against an absolute level.
 *
 * THE FILTER is a Goertzel at the operator's pitch over CW_TONE_WIN samples: one multiply and two adds a
 * sample a bin, against a whole FFT for a spectrum nobody needs. 192 samples at 48 kHz is a 4 ms window and
 * a 250 Hz bin. The cost is that element lengths quantise to 4 ms - 6.7% of a 20 WPM dit, 17% of a 50 WPM
 * one - and that is the mechanism that sets the decoder's speed ceiling.
 *
 * THREE BINS, NOT ONE, and that was a measurement. A plain Goertzel is a rectangular window whose first
 * sidelobe is 13 dB down; tests/cwtone_test.c keyed an 800 Hz detector with a 1500 Hz tone, because at 44 dB
 * signal-to-noise a 13 dB sidelobe is still 31 dB above the floor. A Hann window is a three-point convolution
 * in the frequency domain - Y = X[k]/2 - (X[k-1] + X[k+1])/4 - so three Goertzels at adjacent bins and one
 * combination at the end of the window buy 35 dB at 700 Hz off, for two extra multiplies a sample and
 * twenty-four bytes. NOT a window table, which would be 192 floats and would not fit.
 */
#ifndef CW_TONE_H
#define CW_TONE_H

#include <stdint.h>

#ifndef CW_TONE_RATE
#define CW_TONE_RATE 48000
#endif
#define CW_TONE_WIN    192                /* samples per window: 4 ms, a 250 Hz bin */
#define CW_TONE_MS     (CW_TONE_WIN * 1000 / CW_TONE_RATE)
#define CW_TONE_RING   32                 /* windows held for the ARM: 128 ms of slack between polls */
#define CW_TONE_COEFFS 9                  /* {2cos, cos, sin} x {k-1, k, k+1} */
#define CW_TONE_HZ_MIN 300
#define CW_TONE_HZ_MAX 1500

struct cw_tone {
    float    k[CW_TONE_COEFFS];           /* the nine coefficients; cw_tone_set installs them */
    float    a1, a2, b1, b2, c1, c2;      /* the three Goertzel states, as scalars so the sample loop keeps
                                           * them in registers - it is the only code here that runs 48,000
                                           * times a second */
    int      n;                           /* samples into the window */
    uint16_t ring[CW_TONE_RING];          /* the top 16 bits of each window's power, as an IEEE 754 word */
    uint32_t seq;                         /* windows ever written; the ARM's cursor compares against it */
};

/* Install coefficients and start clean. */
static inline void cw_tone_set(struct cw_tone *t, const float *k)
{
    int i;
    for (i = 0; i < CW_TONE_COEFFS; i++) t->k[i] = k[i];
    t->a1 = t->a2 = t->b1 = t->b2 = t->c1 = t->c2 = 0.0f;
    t->n = 0;
    t->seq = 0;
    for (i = 0; i < CW_TONE_RING; i++) t->ring[i] = 0;
}

/* Feed one block. `x` is `n` McASP words as fv_hook_conv has them; `shift` divides them down so the Goertzel
 * accumulator stays inside a float's mantissa (16 puts a 16-bit sample back in [-32768, 32767]). */
static inline void cw_tone_block(struct cw_tone *t, const int32_t *x, int n, int shift)
{
    float a1 = t->a1, a2 = t->a2, b1 = t->b1, b2 = t->b2, c1 = t->c1, c2 = t->c2;
    const float ka = t->k[0], kb = t->k[3], kc = t->k[6];
    int i, m = t->n;
    for (i = 0; i < n; i++) {
        float v = (float)(x[i] >> shift), s0;
        s0 = v + ka * a1 - a2; a2 = a1; a1 = s0;
        s0 = v + kb * b1 - b2; b2 = b1; b1 = s0;
        s0 = v + kc * c1 - c2; c2 = c1; c1 = s0;
        if (++m >= CW_TONE_WIN) {
            float re = 0.5f * (b1 - t->k[4] * b2) - 0.25f * ((a1 - t->k[1] * a2) + (c1 - t->k[7] * c2));
            float im = 0.5f * (t->k[5] * b2)      - 0.25f * ((t->k[2] * a2)     + (t->k[8] * c2));
            float p = re * re + im * im;
            /* A FLOOR OF ONE: below 1.0 (a 1-LSB tone) the power is quantisation, not signal. Without the
             * clamp, digital silence publishes 0 while a speaker word that is a few LSBs of 32 below zero
             * becomes -1 after the shift, a DC whose power (0.37) publishes 16,061: the ARM floor then
             * averages 0 and 16,061, the slice sits near 10,000, and every -1 gap reads as key-down (TH-D75
             * night D17, band B CW in the emulator: "E E E E" instead of the call). Real band noise is far
             * above 1.0, so on the air nothing changes. Opt-in (CW_TONE_FLOOR1): fv_hook.c sets it for the
             * D74 and D75 modules (owner 2026-12-25); host tests that leave it out keep the old behaviour. */
#ifdef CW_TONE_FLOOR1
            if (p < 1.0f) p = 1.0f;
#endif
            union { float f; uint32_t u; } cast;
            cast.f = p;
            t->ring[t->seq % CW_TONE_RING] = (uint16_t)(cast.u >> 16);
            t->seq++;
            a1 = a2 = b1 = b2 = c1 = c2 = 0.0f;
            m = 0;
        }
    }
    t->a1 = a1; t->a2 = a2; t->b1 = b1; t->b2 = b2; t->c1 = c1; t->c2 = c2;
    t->n = m;
}

/* ---------------------------------------------------------------- not compiled into the module */
#ifndef CW_TONE_NO_TRIG
/* cos without libm (the module links none) - a Taylor series about 0 after folding the argument into the
 * first quadrant, where five terms are good to about 1e-7. Only the host and the coefficient tool use it;
 * CW_TONE_NO_TRIG keeps it out of the DSP build, where it measured 864 bytes. */
static inline float cw__cosf(float x)
{
    float x2, t, s;
    int k = 1;
    const float PI2 = 6.28318530717958647692f;
    while (x >= PI2) x -= PI2;
    while (x < 0.0f) x += PI2;
    if (x > PI2 * 0.5f) x = PI2 - x;                  /* cos is even about 2 pi */
    if (x > PI2 * 0.25f) { x = PI2 * 0.5f - x; k = -1; }   /* cos(pi - y) = -cos(y) */
    x2 = x * x;
    t = 1.0f; s = 1.0f;
    t *= -x2 / (1 * 2);  s += t;
    t *= -x2 / (3 * 4);  s += t;
    t *= -x2 / (5 * 6);  s += t;
    t *= -x2 / (7 * 8);  s += t;
    t *= -x2 / (9 * 10); s += t;
    return k > 0 ? s : -s;
}

static inline float cw__sinf(float x) { return cw__cosf(x - 1.57079632679489661923f); }

/* The nine coefficients for a pitch. tools/cwcoef.py calls this through the host build to produce the table
 * the ARM patch carries, so the radio never computes a cosine. */
static inline void cw_tone_coeffs(int hz, float *k)
{
    const float TWO_PI = 6.28318530717958647692f;
    const float BIN = (float)CW_TONE_RATE / (float)CW_TONE_WIN;
    int i;
    if (hz < CW_TONE_HZ_MIN) hz = CW_TONE_HZ_MIN;
    if (hz > CW_TONE_HZ_MAX) hz = CW_TONE_HZ_MAX;
    for (i = 0; i < 3; i++) {
        float w = TWO_PI * ((float)hz + (float)(i - 1) * BIN) / (float)CW_TONE_RATE;
        k[3 * i + 0] = 2.0f * cw__cosf(w);
        k[3 * i + 1] = cw__cosf(w);
        k[3 * i + 2] = cw__sinf(w);
    }
}

static inline void cw_tone_init(struct cw_tone *t, int hz)
{
    float k[CW_TONE_COEFFS];
    cw_tone_coeffs(hz, k);
    cw_tone_set(t, k);
}
#endif /* CW_TONE_NO_TRIG */

#endif /* CW_TONE_H */
