/* SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * Algorithm sources: D. Rowe, "Codec 2 Algorithm Description" (codec2/doc/codec2.pdf, rev. Feb 2025):
 * s. 3.3 sinusoidal synthesis (IDFT of impulses at the rounded harmonic bins, triangular overlap-add, N = 80,
 * Ndft = 512), s. 3.6 phase synthesis (excitation phase of the fundamental advanced by N w0, phi_m = m phi_1;
 * random phases for unvoiced, F0 = 50 Hz), s. 3.7 LPC/LSP decoder (LSP interpolation to 10 ms, eq. 33-34 LSP to
 * LPC, eq. 35-36 amplitude and phase sampling of the LPC spectrum, eq. 37 post filter beta 0.2, gamma 0.5, +3 dB
 * below 1 kHz), s. 4 table 2 (bits per mode). LSP theory: Itakura 1975; Makhoul, Proc. IEEE 63(4), 1975.
 * Measured, not read (docs/rewrite/codec2/JOURNAL.md steps C1-C4): the bit layout of the 1300 and 3200 frames, the
 * Gray coding, the pitch quantiser (F0 = 50 + 350 i / 128 Hz), the scalar LSP tables of 1300 and the LSP difference
 * tables of 3200 (uniform 25 / 50 / 100 / 200 Hz grids), the energy quantiser, the level.
 *
 * Codec 2 decoder, modes 3200 (64 bits / 20 ms) and 1300 (52 bits / 40 ms). Header-only, freestanding: no libc, no
 * malloc, float.
 *   struct c2dec d; c2dec_init(&d, 3200);   n = c2dec_frame(&d, bits, pcm);   bits MSB first; n = 160 or 320
 */
#ifndef OWN_C2DEC_H
#define OWN_C2DEC_H
#include <stdint.h>
#include "own_c2dsp.h"

#define C2_N     80                      /* samples per 10 ms subframe                                           */
#define C2_NDFT  512
#define C2_P     10                      /* LPC order                                                            */
#define C2_LMAX  80
#define C2_WOMIN (OC_2PI * 50.0f / 8000.0f)
#define C2_WOMAX (OC_2PI * 400.0f / 8000.0f)

#ifndef C2D_EMIN
#define C2D_EMIN   (-10.0f)              /* energy index 0, dB                                                   */
#endif
#ifndef C2D_ESTEP
#define C2D_ESTEP  (50.0f / 31.0f)       /* dB per index step                                                    */
#endif
#ifndef C2D_PFB
#define C2D_PFB    0.2f                  /* post filter exponent on the power ratio                              */
#endif
#ifndef C2D_PFG
#define C2D_PFG    0.5f                  /* post filter gamma                                                    */
#endif
#ifndef C2D_LF
#define C2D_LF     2.0f                  /* power factor below 1 kHz (+3 dB)                                     */
#endif
#ifndef C2D_UV50
#define C2D_UV50   1                     /* bit 0: 3200, bit 1: 1300 unvoiced subframes at F0 = 50 Hz (Rowe s. 3.6); measured best: 3200 only */
#endif
#ifndef C2D_WOLIN
#define C2D_WOLIN  0                     /* interpolate w0 whatever the voicing                                   */
#endif
#ifndef C2D_ELIN
#define C2D_ELIN   0                     /* energy interpolation: 0 in dB, 1 in power                            */
#endif
#ifndef C2D_GAIN
#define C2D_GAIN   0.876f                /* output scale (measured: level of the reference decode)                                                        */
#endif

struct c2_sub { float lsp[C2_P]; float e; float wo; int v; };   /* one 10 ms parameter set (lsp in Hz, e in dB) */

struct c2dec {
    int mode;
    struct c2_sub prev;                  /* parameters of the last subframe of the previous frame               */
    float phi1;                          /* excitation phase of the fundamental                                 */
    float olap[C2_N];
    uint32_t seed;
    float re[C2_NDFT], im[C2_NDFT], pw[C2_NDFT / 2 + 1], ph[C2_NDFT / 2 + 1];
};

static inline uint32_t c2__gray(uint32_t g) { uint32_t b = g; while (g >>= 1) b ^= g; return b; }
static inline uint32_t c2__get(const uint8_t *bits, int *pos, int n)
{
    uint32_t v = 0;
    for (int i = 0; i < n; i++, (*pos)++) v = v << 1 | ((bits[*pos >> 3] >> (7 - (*pos & 7))) & 1u);
    return v;
}

/* the quantiser tables (Hz), as measured: value = base + step * index, per LSP (1300) / difference (3200) */
static const int16_t c2_t1300_base[C2_P] = { 225, 325, 500, 700, 950, 1100, 1500, 2300, 2500, 2900 };
static const int16_t c2_t1300_step[C2_P] = {  25,  25,  50, 100, 100,  100,  100,  100,  100,  200 };
static const uint8_t c2_t1300_bits[C2_P] = {   4,   4,   4,   4,   4,    4,    4,    3,    3,    2 };
static inline float c2_d3200(int i, int v)   /* difference tables: 25 Hz grid; d4..d6 go to 50 Hz above 200 Hz  */
{
    if ((i == 3 || i == 4 || i == 5) && v > 7) return 200.0f + 50.0f * (float)(v - 7);
    return 25.0f * (float)(v + 1);
}
static inline float c2_wo(int i) { return C2_WOMIN + (C2_WOMAX - C2_WOMIN) * (float)i / 128.0f; }

static void c2dec_init(struct c2dec *d, int mode)
{
    uint8_t *p = (uint8_t *)d; for (unsigned i = 0; i < sizeof *d; i++) p[i] = 0;
    d->mode = mode; d->seed = 1;
    for (int i = 0; i < C2_P; i++) d->prev.lsp[i] = 4000.0f * (float)(i + 1) / (float)(C2_P + 1);
    d->prev.e = C2D_EMIN; d->prev.wo = C2_WOMIN; d->prev.v = 0;
}

/* LSP frequencies (rad) -> a[0..10] (Rowe eq. 33-34): P = (1 + z^-1) prod(1 - 2 cos w_odd z^-1 + z^-2), Q likewise
 * with (1 - z^-1) and the even LSPs, A = (P + Q) / 2 */
static void c2_lsp2lpc(const float *w, float *a)
{
    float P[C2_P + 2], Q[C2_P + 2];
    for (int i = 0; i < C2_P + 2; i++) P[i] = Q[i] = 0;
    P[0] = Q[0] = 1;
    int np = 0, nq = 0;
    for (int i = 0; i < C2_P; i++) {
        float c = -2.0f * oc_cos(w[i]);
        float *X = (i & 1) ? Q : P; int *n = (i & 1) ? &nq : &np;
        for (int k = *n + 2; k >= 2; k--) X[k] += c * X[k - 1] + X[k - 2];
        X[1] += c * X[0];
        *n += 2;
    }
    /* times (1 + z^-1) and (1 - z^-1) */
    for (int k = C2_P + 1; k >= 1; k--) { P[k] += P[k - 1]; Q[k] -= Q[k - 1]; }
    for (int k = 0; k <= C2_P; k++) a[k] = 0.5f * (P[k] + Q[k]);
}

/* LPC power spectrum with the post filter, on the 512 grid (k = 0..256), and the phase of 1/A */
static void c2__spectrum(struct c2dec *d, const float *a, float e_db)
{
    float g = 1;
    for (int k = 0; k < C2_NDFT; k++) { d->re[k] = 0; d->im[k] = 0; }
    for (int k = 0; k <= C2_P; k++) d->re[k] = a[k];
    oc_fft(d->re, d->im, C2_NDFT, 0);
    float E = oc_pow10(0.1f * e_db), s0 = 0, s1 = 0;
    for (int k = 0; k <= C2_NDFT / 2; k++) {
        float m2 = d->re[k] * d->re[k] + d->im[k] * d->im[k];
        d->pw[k] = m2 > 1e-12f ? E / m2 : E * 1e12f;
        d->ph[k] = -oc_atan2(d->im[k], d->re[k]);
    }
    /* A(z / gamma) */
    for (int k = 0; k < C2_NDFT; k++) { d->re[k] = 0; d->im[k] = 0; }
    for (int k = 0; k <= C2_P; k++) { d->re[k] = a[k] * g; g *= C2D_PFG; }
    oc_fft(d->re, d->im, C2_NDFT, 0);
    for (int k = 0; k <= C2_NDFT / 2; k++) {
        float m2g = d->re[k] * d->re[k] + d->im[k] * d->im[k];
        float r = m2g * d->pw[k] / (E > 0 ? E : 1);        /* |A(z/g)|^2 / |A|^2                                */
        float pf = oc_exp(C2D_PFB * oc_log(r > 1e-20f ? r : 1e-20f));
        s0 += d->pw[k]; d->pw[k] *= pf; s1 += d->pw[k];
    }
    float n = s1 > 0 ? s0 / s1 : 1;                          /* energy kept                                     */
    for (int k = 0; k <= C2_NDFT / 2; k++) { d->pw[k] *= n; if (k * 8000 < 1000 * C2_NDFT) d->pw[k] *= C2D_LF; }
}

/* one 10 ms subframe -> C2_N samples */
static void c2__synth(struct c2dec *d, const struct c2_sub *s, int16_t *out)
{
    float w[C2_P], a[C2_P + 1];
    for (int i = 0; i < C2_P; i++) w[i] = s->lsp[i] * (OC_2PI / 8000.0f);
    c2_lsp2lpc(w, a);
    c2__spectrum(d, a, s->e);
    float wo = s->v || !(C2D_UV50 & (d->mode == 1300 ? 2 : 1)) ? s->wo : C2_WOMIN;
    int L = (int)(OC_PI / wo); if (L > C2_LMAX) L = C2_LMAX;
    float r = wo * (float)C2_NDFT / OC_2PI;
    d->phi1 += (float)C2_N * wo;
    while (d->phi1 > OC_PI) d->phi1 -= OC_2PI;
    for (int k = 0; k < C2_NDFT; k++) { d->re[k] = 0; d->im[k] = 0; }
    for (int m = 1; m <= L; m++) {
        int am = (int)(((float)m - 0.5f) * r + 0.5f), bm = (int)(((float)m + 0.5f) * r + 0.5f), kc = (int)((float)m * r + 0.5f);
        if (bm > C2_NDFT / 2) bm = C2_NDFT / 2;
        if (kc >= C2_NDFT / 2) break;
        float p = 0; for (int k = am; k < bm; k++) p += d->pw[k];
        float A = oc_sqrt(p), th;
        if (s->v) { th = (float)m * d->phi1 + d->ph[kc]; }
        else th = OC_2PI * ((float)oc_rand(&d->seed) * (1.0f / 16777216.0f)) - OC_PI;
        d->re[kc] += A * oc_cos(th); d->im[kc] += A * oc_sin(th);
        d->re[C2_NDFT - kc] = d->re[kc]; d->im[C2_NDFT - kc] = -d->im[kc];
    }
    oc_fft(d->re, d->im, C2_NDFT, 1);                        /* real block centred on n = 0 (circular)          */
    for (int n = 0; n < C2_N; n++) {
        float t = md_div((float)n, (float)C2_N);                   /* rising half: tau = n - N                         */
        float v = d->olap[n] + d->re[(n - C2_N + C2_NDFT) & (C2_NDFT - 1)] * t;
        d->olap[n] = d->re[n] * (1.0f - t);                  /* falling half for the next subframe               */
        v *= C2D_GAIN;
        out[n] = (int16_t)(v > 32767.f ? 32767 : v < -32767.f ? -32767 : (int)(v + (v >= 0 ? 0.5f : -0.5f)));
    }
}

static void c2__interp(const struct c2_sub *a, const struct c2_sub *b, float f, int v, struct c2_sub *o)
{
    for (int i = 0; i < C2_P; i++) o->lsp[i] = (1 - f) * a->lsp[i] + f * b->lsp[i];
#if C2D_ELIN
    o->e = 10.0f * oc_log10((1 - f) * oc_pow10(0.1f * a->e) + f * oc_pow10(0.1f * b->e));
#else
    o->e = (1 - f) * a->e + f * b->e;
#endif
    o->v = v;
    if ((a->v && b->v) || C2D_WOLIN) o->wo = (1 - f) * a->wo + f * b->wo;
    else o->wo = b->v ? b->wo : a->v ? a->wo : C2_WOMIN;
}

/* decode one frame: 3200 -> 160 samples, 1300 -> 320 */
static int c2dec_frame(struct c2dec *d, const uint8_t *bits, int16_t *pcm)
{
    struct c2_sub cur, sub; int pos = 0, nsub = d->mode == 1300 ? 4 : 2, v[4];
    for (int i = 0; i < nsub; i++) v[i] = (int)c2__get(bits, &pos, 1);
    cur.wo = c2_wo((int)c2__gray(c2__get(bits, &pos, 7)));
    cur.e = C2D_EMIN + C2D_ESTEP * (float)c2__gray(c2__get(bits, &pos, 5));
    if (d->mode == 1300) {
        for (int i = 0; i < C2_P; i++)
            cur.lsp[i] = (float)c2_t1300_base[i] + (float)c2_t1300_step[i] * (float)c2__gray(c2__get(bits, &pos, c2_t1300_bits[i]));
    } else {
        float f = 0;
        for (int i = 0; i < C2_P; i++) { f += c2_d3200(i, (int)c2__gray(c2__get(bits, &pos, 5))); cur.lsp[i] = f; }
    }
    for (int i = 1; i < C2_P; i++) if (cur.lsp[i] < cur.lsp[i - 1] + 10.0f) cur.lsp[i] = cur.lsp[i - 1] + 10.0f;   /* keep them ordered */
    if (cur.lsp[C2_P - 1] > 3990.0f) cur.lsp[C2_P - 1] = 3990.0f;
    cur.v = v[nsub - 1];
    for (int j = 0; j < nsub; j++) {
        if (j == nsub - 1) sub = cur;
        else c2__interp(&d->prev, &cur, (float)(j + 1) / (float)nsub, v[j], &sub);
        c2__synth(d, &sub, pcm + C2_N * j);
    }
    d->prev = cur;
    return C2_N * nsub;
}
#endif
