/* SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * Algorithm sources: textbook DSP only (complex mixing with a recursive oscillator; a triangular (two-boxcar, CIC-2
 * shaped) decimating filter, Hogenauer IEEE ASSP 1981 for the sinc^2 response; polynomial sine / arctangent
 * approximations after Abramowitz & Stegun 4.3.97 / 4.4.49 style minimax fits).
 *
 * Shared DSP primitives for the B-ICAT keyboard-mode modems (psk.h, rtty.h, morse.h). Header-only, freestanding:
 * no libc, no libm, no malloc, float only.
 *   md_sin(x), md_cos(x)       any argument (radians)
 *   md_atan2(y, x)             |error| < 0.0015 rad
 *   md_sqrt(x)                 x >= 0
 *   struct md_nco              complex oscillator: md_nco_set(&o, hz, fs); md_nco_step(&o) -> o.c, o.s
 *   struct md_dec              complex decimator by D with a triangular window of 2 D taps (nulls on every alias)
 *   md_fft64(re, im, tw)       in-place radix-2 complex FFT of 64 points (md_fft64_tw(tw) fills the 32 twiddles)
 */
#ifndef APP_MDSP_H
#define APP_MDSP_H
#include <stdint.h>

#define MD_UNUSED __attribute__((unused))
#ifndef MD_HOT
#define MD_HOT __attribute__((optimize("O2")))   /* inner loops stay at -O2 when the app is built with -Os */
#endif
#define MD_PI  3.14159265f
#define MD_2PI 6.28318531f

static inline float md_sin(float x)
{
    while (x > MD_PI) x -= MD_2PI;
    while (x < -MD_PI) x += MD_2PI;
    if (x > MD_PI / 2) x = MD_PI - x; else if (x < -MD_PI / 2) x = -MD_PI - x;
    float x2 = x * x;                                     /* odd Taylor series to x^9 on [-pi/2, pi/2]: < 4e-6 */
    return x * (1.f - x2 * (1.f / 6 - x2 * (1.f / 120 - x2 * (1.f / 5040 - x2 * (1.f / 362880)))));
}
static inline float md_cos(float x) { return md_sin(x + MD_PI / 2); }
static inline float md_fabs(float x) { return x < 0 ? -x : x; }
/* division in hot loops: on the C674x a/b is a library call, so reciprocal estimate + two Newton steps there;
 * elsewhere a plain division (host output unchanged) */
#if defined(__TI_COMPILER_VERSION__) && defined(_TMS320C6740)
static inline float md_div(float a, float b) { float r = _rcpsp(b); r = r * (2.0f - b * r); r = r * (2.0f - b * r); return a * r; }
#else
static inline float md_div(float a, float b) { return a / b; }
#endif
static inline float md_atan2(float y, float x)
{
    float ax = md_fabs(x), ay = md_fabs(y);
    if (ax == 0 && ay == 0) return 0;
    float a = ax > ay ? md_div(ay, ax) : md_div(ax, ay), s = a * a;
    float r = ((-0.0464964749f * s + 0.15931422f) * s - 0.327622764f) * s * a + a;   /* atan(a), 0 <= a <= 1 */
    if (ay > ax) r = MD_PI / 2 - r;
    if (x < 0) r = MD_PI - r;
    return y < 0 ? -r : r;
}
static inline float md_sqrt(float x)
{
    if (x <= 0) return 0;
    union { float f; uint32_t u; } v = { x };
    v.u = (v.u >> 1) + 0x1fbd1df5u;                       /* first guess from the exponent, then Newton x3   */
    float r = v.f;
    r = 0.5f * (r + x / r); r = 0.5f * (r + x / r); r = 0.5f * (r + x / r);
    return r;
}
static inline float md_clamp(float v, float lo, float hi) { return v < lo ? lo : v > hi ? hi : v; }

/* complex oscillator e^{j w n}: one complex multiply per sample, amplitude renormalised every 64 steps */
struct md_nco { float c, s, wc, ws; int n; };
static void md_nco_set(struct md_nco *o, float hz, float fs)
{
    float w = MD_2PI * hz / fs;
    o->wc = md_cos(w); o->ws = md_sin(w);
    if (o->c == 0 && o->s == 0) { o->c = 1; o->s = 0; }
}
static inline void md_nco_step(struct md_nco *o)
{
    float c = o->c * o->wc - o->s * o->ws, s = o->c * o->ws + o->s * o->wc;
    o->c = c; o->s = s;
    if (++o->n >= 64) { o->n = 0; float g = 1.5f - 0.5f * (c * c + s * s); o->c *= g; o->s *= g; }
}

/* decimate complex samples by D (<= 64) through a 2D-tap triangle (= two D-boxcars): sinc^2 response with a
 * double null on every frequency that folds onto 0 Hz. Feed one sample; returns 1 when (*or, *oi) is an output. */
struct md_dec { int d, j; float ar, ai, br, bi, g; };
static void md_dec_init(struct md_dec *q, int d) { q->d = d; q->j = 0; q->ar = q->ai = q->br = q->bi = 0; q->g = 1.f / ((float)d * (float)d); }
static inline int md_dec_feed(struct md_dec *q, float xr, float xi, float *or_, float *oi)
{
    float wa = (float)(q->j + 1), wb = (float)(q->d - q->j - 1);   /* rising half for the output due now, falling for the next */
    q->ar += wb * xr; q->ai += wb * xi;                     /* (falling part belongs to the current output)         */
    q->br += wa * xr; q->bi += wa * xi;
    if (++q->j < q->d) return 0;
    q->j = 0;
    *or_ = q->ar * q->g; *oi = q->ai * q->g;
    q->ar = q->br; q->ai = q->bi; q->br = q->bi = 0;
    return 1;
}

/* 64-point radix-2 decimation-in-time FFT (Cooley-Tukey), in place; tw = 32 complex twiddles e^{-j 2 pi k / 64} */
#define MD_FFTN 64
static void md_fft64_tw(float *tw) { for (int k = 0; k < MD_FFTN / 2; k++) { tw[2 * k] = md_cos(MD_2PI * k / MD_FFTN); tw[2 * k + 1] = -md_sin(MD_2PI * k / MD_FFTN); } }
static void md_fft64(float *re, float *im, const float *tw)
{
    for (int i = 1, j = 0; i < MD_FFTN; i++) {
        int b = MD_FFTN >> 1; while (j & b) { j ^= b; b >>= 1; } j |= b;
        if (i < j) { float t = re[i]; re[i] = re[j]; re[j] = t; t = im[i]; im[i] = im[j]; im[j] = t; }
    }
    for (int len = 2; len <= MD_FFTN; len <<= 1) {
        int h = len >> 1, st = MD_FFTN / len;
        for (int i = 0; i < MD_FFTN; i += len)
            for (int k = 0; k < h; k++) {
                float wr = tw[2 * k * st], wi = tw[2 * k * st + 1];
                float xr = re[i + k + h] * wr - im[i + k + h] * wi, xi = re[i + k + h] * wi + im[i + k + h] * wr;
                re[i + k + h] = re[i + k] - xr; im[i + k + h] = im[i + k] - xi; re[i + k] += xr; im[i + k] += xi;
            }
    }
}
#endif
