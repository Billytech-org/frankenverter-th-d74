/* SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * Algorithm sources: textbook DSP only. Radix-2 decimation-in-time FFT (Cooley & Tukey, Math. Comp. 19, 1965);
 * natural logarithm / exponential by exponent split and a short series (Abramowitz & Stegun 4.1.27, 4.2.1).
 *
 * Shared primitives of the own Codec 2 coder (own_c2enc.h, own_c2dec.h) and the own FreeDV 1600 modem
 * (own_fdv1600.h). Header-only, freestanding: no libc, no libm, no malloc, float only.
 *   oc_fft(re, im, n, inv)     in-place complex FFT, n = power of two <= 1024, inv = 1: e^{+j}, no 1/n
 *   oc_sin oc_cos oc_atan2 oc_sqrt oc_log oc_exp oc_log10 oc_pow10   (|rel error| < 1e-5 where it matters)
 *   oc_rand(&s)                32-bit LCG (Numerical Recipes constants), top 24 bits
 */
#ifndef OWN_C2DSP_H
#define OWN_C2DSP_H
#include <stdint.h>
#include "mdsp.h"

#define OC_PI  3.14159265358979f
#define OC_2PI 6.28318530717959f

static inline float oc_sqrt(float x) { return x > 0 ? __builtin_sqrtf(x) : 0.0f; }
static inline float oc_fabs(float x) { return x < 0 ? -x : x; }
static inline float oc_sin(float x) { return md_sin(x); }
static inline float oc_cos(float x) { return md_sin(x + OC_PI / 2); }
static inline float oc_atan2(float y, float x) { return md_atan2(y, x); }

/* ln(x), x > 0: x = m 2^e, m in [sqrt(.5), sqrt(2)), ln m = 2 atanh((m-1)/(m+1)) series to s^9 */
static float oc_log(float x)
{
    if (x <= 0) return -87.0f;
    union { float f; uint32_t u; } v = { x };
    int e = (int)((v.u >> 23) & 255u) - 127;
    v.u = (v.u & 0x007FFFFFu) | 0x3F800000u;               /* m in [1, 2) */
    float m = v.f;
    if (m > 1.41421356f) { m *= 0.5f; e++; }
    float s = (m - 1.0f) / (m + 1.0f), s2 = s * s;
    float l = 2.0f * s * (1.0f + s2 * (1.0f / 3 + s2 * (1.0f / 5 + s2 * (1.0f / 7 + s2 * (1.0f / 9)))));
    return l + (float)e * 0.69314718f;
}
/* e^x: x = k ln2 + r, |r| <= ln2/2, Taylor to r^7 */
static float oc_exp(float x)
{
    if (x < -87.0f) return 0.0f;
    if (x > 88.0f) x = 88.0f;
    float kf = x * 1.44269504f; int k = (int)(kf + (kf >= 0 ? 0.5f : -0.5f));
    float r = x - (float)k * 0.69314718f;
    float p = 1.0f + r * (1.0f + r * (0.5f + r * (1.0f / 6 + r * (1.0f / 24 + r * (1.0f / 120 + r * (1.0f / 720 + r * (1.0f / 5040)))))));
    union { float f; uint32_t u; } v; v.u = (uint32_t)(k + 127) << 23;
    return p * v.f;
}
static inline float oc_log10(float x) { return oc_log(x) * 0.43429448f; }
static inline float oc_pow10(float x) { return oc_exp(x * 2.30258509f); }

static inline uint32_t oc_rand(uint32_t *s) { *s = *s * 1664525u + 1013904223u; return *s >> 8; }

/* in-place radix-2 FFT; twiddles from a quarter-wave table built on first use per size (n <= 1024) */
static float oc__tw[1024 / 4 + 1]; static int oc__twn;
static void oc__twinit(int n)
{
    if (oc__twn == n) return;
    for (int k = 0; k <= n / 4; k++) oc__tw[k] = oc_sin(OC_2PI * (float)k / (float)n);
    oc__twn = n;
}
static inline float oc__s(int k, int n) { k &= n - 1; int q = n / 4; if (k <= q) return oc__tw[k]; if (k <= 2 * q) return oc__tw[2 * q - k]; if (k <= 3 * q) return -oc__tw[k - 2 * q]; return -oc__tw[n - k]; }
/* per-stage twiddle tables (the same oc__s values, so bit-identical), for the transform sizes used (n <= 512) */
#define OC_TWN 512
#define OC_TWS 2                           /* in use: 512 forward and inverse                                     */
static struct oc_twtab { int n, inv; float c[OC_TWN], s[OC_TWN]; } oc__tws[OC_TWS]; static int oc__ntw;
static const struct oc_twtab *oc__twtab(int n, int inv)
{
    for (int i = 0; i < oc__ntw; i++) if (oc__tws[i].n == n && oc__tws[i].inv == inv) return &oc__tws[i];
    if (n > OC_TWN || oc__ntw == OC_TWS) return 0;
    struct oc_twtab *t = &oc__tws[oc__ntw]; int o = 0;
    for (int len = 2; len <= n; len <<= 1) {
        int h = len >> 1, st = n / len;
        for (int k = 0; k < h; k++, o++) {
            float wr = oc__s(k * st + n / 4, n), wi = oc__s(k * st, n);
            if (!inv) wi = -wi;
            t->c[o] = wr; t->s[o] = wi;
        }
    }
    t->n = n; t->inv = inv; oc__ntw++;
    return t;
}
static void oc_fft(float *re, float *im, int n, int inv)
{
    oc__twinit(n);
    for (int i = 1, j = 0; i < n; i++) {
        int b = n >> 1; while (j & b) { j ^= b; b >>= 1; } j |= b;
        if (i < j) { float t = re[i]; re[i] = re[j]; re[j] = t; t = im[i]; im[i] = im[j]; im[j] = t; }
    }
    const struct oc_twtab *tw = oc__twtab(n, inv);
    int o = 0;
    for (int len = 2; len <= n; len <<= 1) {
        int h = len >> 1, st = n / len;
        if (tw) {                                         /* blocks outside, butterflies of one block inside       */
            const float *C = tw->c + o, *S = tw->s + o;
            for (int i = 0; i < n; i += len) {
                float *restrict ar = re + i, *restrict ai = im + i, *restrict br = re + i + h, *restrict bi = im + i + h;
                for (int k = 0; k < h; k++) {
                    float wr = C[k], wi = S[k];
                    float xr = br[k] * wr - bi[k] * wi, xi = br[k] * wi + bi[k] * wr;
                    br[k] = ar[k] - xr; bi[k] = ai[k] - xi; ar[k] += xr; ai[k] += xi;
                }
            }
            o += h;
            continue;
        }
        for (int k = 0; k < h; k++) {
            float wr = oc__s(k * st + n / 4, n), wi = oc__s(k * st, n);   /* cos, sin of 2 pi k st / n */
            if (!inv) wi = -wi;
            for (int i = 0; i < n; i += len) {
                float *ar = re + i + k, *ai = im + i + k, *br = ar + h, *bi = ai + h;
                float xr = *br * wr - *bi * wi, xi = *br * wi + *bi * wr;
                *br = *ar - xr; *bi = *ai - xi; *ar += xr; *ai += xi;
            }
        }
    }
}
#endif
