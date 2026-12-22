/* SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * Algorithm sources: D. Rowe, "Codec 2 Algorithm Description" (codec2/doc/codec2.pdf, rev. Feb 2025): s. 3.2
 * sinusoidal analysis (Nw = 279 shifted Hann window, Ndft = 512, eq. 2-9), s. 3.4 non-linear pitch estimator
 * (square law, DC notch (1 - z^-1) / (1 - 0.95 z^-1), 48-tap FIR low-pass at 600 Hz, decimation by 5, 512-point
 * DFT, sub-multiple search, refinement by eq. 17), s. 3.5 MBE voicing (eq. 18-25, SNR > 6 dB over the bands up to
 * 1 kHz; Griffin & Lim, IEEE TASSP 36(8), 1988), s. 3.7 LPC order 10, LSP quantisation; LPC by the autocorrelation
 * method and Levinson-Durbin (Makhoul, Proc. IEEE 63(4), 1975); LSPs as the roots of P and Q on the unit circle
 * (Itakura 1975; Kabal & Ramachandran, IEEE TASSP 34(6), 1986, Chebyshev search).
 * Measured, not read (docs/rewrite/codec2/JOURNAL.md): frame layout, Gray coding, quantiser grids (own_c2dec.h),
 * the analysis window position (centred 80 samples before the newest subframe), the energy reference.
 * Our own choices: the voicing post-rules, the pitch tracker thresholds, the energy calibration.
 *
 * Codec 2 encoder, modes 3200 (160 samples -> 64 bits) and 1300 (320 samples -> 52 bits). Header-only,
 * freestanding: no libc, no malloc, float. Needs own_c2dec.h (tables, Gray code, LSP helpers).
 *   struct c2enc e; c2enc_init(&e, 1300);   c2enc_frame(&e, pcm, bits);   bits MSB first (8 / 7 bytes)
 */
#ifndef OWN_C2ENC_H
#define OWN_C2ENC_H
#include <stdint.h>
#include "own_c2dsp.h"
#include "own_c2dec.h"

#define C2E_NW    279                    /* analysis window                                                      */
#define C2E_BUF   420                    /* input history: the window ends 59 samples into the newest subframe   */
#define C2E_NLPM  320                    /* NLP window                                                           */
#define C2E_NLPT  48                     /* NLP low-pass taps                                                    */
#ifndef C2E_EOFF
#define C2E_EOFF  (-25.5f)                  /* energy calibration, dB                                               */
#endif
#ifndef C2E_NLPTHR
#define C2E_NLPTHR 0.3f                  /* sub-multiple threshold (share of the global maximum)                 */
#endif
#ifndef C2E_NLPSH
#define C2E_NLPSH 20                      /* NLP over the newest 320 samples */
#endif
#ifndef C2E_OPENLOOP
#define C2E_OPENLOOP 0                   /* 3200: differences of the unquantised LSPs (1) or closed loop (0)     */
#endif
#ifndef C2E_BW
#define C2E_BW    0.995f                 /* LPC bandwidth expansion per coefficient                              */
#endif
#ifndef C2E_VSNR
#define C2E_VSNR  6.0f                   /* voicing threshold, dB (Rowe eq. 25)                                  */
#endif

struct c2enc {
    int mode, nsub;
    float x[C2E_BUF];                    /* input history, oldest first                                          */
    float w[C2E_NW];                     /* analysis window, sum w^2 = 1 / Ndft... scaled at init               */
    float Wr[C2_NDFT];                   /* DFT of the window (real, even), shifted by Ndft/2 (Rowe eq. 19)       */
    float lp[C2E_NLPT];
    float sq[C2E_NLPM], sqn_x, sqn_y;    /* NLP: notched squared signal history                                  */
    float dec[C2E_NLPM / 5];
    float prev_f0;
    float re[C2_NDFT], im[C2_NDFT];
    float Sr[C2_NDFT / 2 + 1], Si[C2_NDFT / 2 + 1];
    int v[4]; float wo, e, lsp[C2_P];    /* last subframe's analysis                                             */
    float qlsp_prev[C2_P];
};

static void c2enc_init(struct c2enc *e, int mode)
{
    uint8_t *p = (uint8_t *)e; for (unsigned i = 0; i < sizeof *e; i++) p[i] = 0;
    e->mode = mode; e->nsub = mode == 1300 ? 4 : 2;
    float s = 0;
    for (int n = 0; n < C2E_NW; n++) { e->w[n] = 0.5f - 0.5f * oc_cos(OC_2PI * (float)n / (float)(C2E_NW - 1)); s += e->w[n] * e->w[n]; }
    for (int n = 0; n < C2E_NW; n++) e->w[n] /= oc_sqrt(s * (float)C2_NDFT);       /* Rowe eq. 5            */
    /* W(k): window centred on n = 0, real and even */
    for (int k = 0; k < C2_NDFT; k++) { e->re[k] = 0; e->im[k] = 0; }
    for (int n = 0; n < C2E_NW; n++) { int t = n - C2E_NW / 2; e->re[(t + C2_NDFT) & (C2_NDFT - 1)] = e->w[n]; }
    oc_fft(e->re, e->im, C2_NDFT, 0);
    for (int k = 0; k < C2_NDFT; k++) e->Wr[(k + C2_NDFT / 2) & (C2_NDFT - 1)] = e->re[k];
    /* NLP low-pass: 48 taps, cut-off 600 Hz, Hann-windowed sinc */
    float g = 0;
    for (int n = 0; n < C2E_NLPT; n++) {
        float t = (float)n - (float)(C2E_NLPT - 1) * 0.5f, x = OC_2PI * 600.0f / 8000.0f * t;
        float h = oc_fabs(t) < 1e-6f ? OC_2PI * 600.0f / 8000.0f / OC_PI : oc_sin(x) / (OC_PI * t);
        e->lp[n] = h * (0.5f - 0.5f * oc_cos(OC_2PI * ((float)n + 0.5f) / (float)C2E_NLPT)); g += e->lp[n];
    }
    for (int n = 0; n < C2E_NLPT; n++) e->lp[n] /= g;
    e->prev_f0 = 0;
    for (int i = 0; i < C2_P; i++) e->qlsp_prev[i] = 4000.0f * (float)(i + 1) / 11.0f;
}

/* DFT of the windowed speech: the window is centred on x[c] */
static void c2e__dft(struct c2enc *e, int c)
{
    for (int k = 0; k < C2_NDFT; k++) { e->re[k] = 0; e->im[k] = 0; }
    for (int n = 0; n < C2E_NW; n++) { int t = n - C2E_NW / 2; e->re[(t + C2_NDFT) & (C2_NDFT - 1)] = e->x[c + t] * e->w[n]; }
    oc_fft(e->re, e->im, C2_NDFT, 0);
    for (int k = 0; k <= C2_NDFT / 2; k++) { e->Sr[k] = e->re[k]; e->Si[k] = e->im[k]; }
}

/* NLP coarse pitch over the last C2E_NLPM squared, notched, low-passed samples (Rowe s. 3.4) */
static float c2e__nlp(struct c2enc *e)
{
    int M = C2E_NLPM, D = M / 5;
    for (int j = 0; j < D; j++) {                              /* low-pass at the decimated instants              */
        int n = j * 5 + 4; float acc = 0;
        for (int k = 0; k < C2E_NLPT; k++) { int i = n - k; if (i >= 0) acc += e->lp[k] * e->sq[i]; }
        e->dec[j] = acc;
    }
    for (int k = 0; k < C2_NDFT; k++) { e->re[k] = 0; e->im[k] = 0; }
    for (int j = 0; j < D; j++) e->re[j] = e->dec[j] * (0.5f - 0.5f * oc_cos(OC_2PI * ((float)j + 0.5f) / (float)D));
    oc_fft(e->re, e->im, C2_NDFT, 0);
    /* power spectrum at 1600 Hz / 512 = 3.125 Hz per bin; F0 50..400 Hz = bins 16..128 */
    float F[130]; int kmin = 16, kmax = 128, kb = kmin; float best = 0;
    for (int k = 0; k <= kmax + 1; k++) F[k] = e->re[k] * e->re[k] + e->im[k] * e->im[k];
    for (int k = kmin; k <= kmax; k++) if (F[k] > best) { best = F[k]; kb = k; }
    if (best <= 0) return 0;
    /* sub-multiples: the lowest one with a local maximum above the threshold wins; near the previous F0 the
     * threshold is lower (backward tracking) */
    int sel = kb;
    for (int mlt = 2; mlt <= 8; mlt++) {
        int c = (int)((float)kb / (float)mlt + 0.5f);
        if (c < kmin) break;
        int lo = c - 2 < kmin ? kmin : c - 2, hi = c + 2, km = lo;
        for (int k = lo; k <= hi; k++) if (F[k] > F[km]) km = k;
        if (!(F[km] > F[km - 1] && F[km] > F[km + 1])) continue;   /* a real local maximum only               */
        float thr = C2E_NLPTHR;
        if (e->prev_f0 > 0 && oc_fabs((float)km * 3.125f - e->prev_f0) < 0.2f * e->prev_f0) thr = 0.15f;
        if (F[km] > thr * best) sel = km;
    }
    /* parabolic peak */
    float f = (float)sel;
    if (sel > 0 && sel < 129) { float a = F[sel - 1], b = F[sel], c = F[sel + 1], d = a - 2 * b + c; if (d < 0) f += 0.5f * (a - c) / d; }
    return f * 3.125f;
}

/* refine w0 by maximising sum |Sw(round(r m))|^2 (Rowe eq. 17) */
static float c2e__refine(struct c2enc *e, float f0)
{
    float bestv = -1, bw = OC_2PI * f0 / 8000.0f;
    for (float df = -5.0f; df <= 5.0f; df += 0.25f) {
        float f = f0 + df; if (f < 50.0f || f > 400.0f) continue;
        float wo = OC_2PI * f / 8000.0f, r = wo * (float)C2_NDFT / OC_2PI, v = 0;
        int L = (int)(OC_PI / wo);
        for (int m = 1; m <= L; m++) {
            int k = (int)((float)m * r + 0.5f); if (k > C2_NDFT / 2) break;
            v += e->Sr[k] * e->Sr[k] + e->Si[k] * e->Si[k];
        }
        if (v > bestv) { bestv = v; bw = wo; }
    }
    return bw;
}

/* MBE voicing (Rowe eq. 18-25) on the bands up to 1 kHz */
static int c2e__voicing(struct c2enc *e, float wo, float *snr_out)
{
    float r = wo * (float)C2_NDFT / OC_2PI, sig = 0, err = 0;
    int L = (int)(OC_PI / wo), m1000 = (int)((float)L * 0.25f + 0.5f);
    for (int m = 1; m <= m1000; m++) {
        int am = (int)(((float)m - 0.5f) * r + 0.5f), bm = (int)(((float)m + 0.5f) * r + 0.5f), b = (int)((float)m * r + 0.5f);
        float nr = 0, ni = 0, d = 0, A = 0;
        for (int k = am; k < bm; k++) {
            float u = e->Wr[(k - b + C2_NDFT / 2) & (C2_NDFT - 1)];
            nr += e->Sr[k] * u; ni += e->Si[k] * u; d += u * u;
            A += e->Sr[k] * e->Sr[k] + e->Si[k] * e->Si[k];
        }
        float Br = d > 0 ? nr / d : 0, Bi = d > 0 ? ni / d : 0, E = 0;
        for (int k = am; k < bm; k++) {
            float u = e->Wr[(k - b + C2_NDFT / 2) & (C2_NDFT - 1)];
            float xr = e->Sr[k] - Br * u, xi = e->Si[k] - Bi * u; E += xr * xr + xi * xi;
        }
        sig += E > 0 ? A / E : 1e6f; err += E;           /* Rowe eq. 24: the sum of the per-band ratios    */
    }
    float snr = 10.0f * oc_log10(sig + 1e-12f);
    if (snr_out) *snr_out = snr;
    return snr > C2E_VSNR;
}

/* LPC by autocorrelation + Levinson-Durbin; returns the prediction error energy */
static float c2e__lpc(struct c2enc *e, int c, float *a)
{
    float R[C2_P + 1], s[C2E_NW];
    for (int n = 0; n < C2E_NW; n++) s[n] = e->x[c - C2E_NW / 2 + n] * (0.5f - 0.5f * oc_cos(OC_2PI * (float)n / (float)(C2E_NW - 1)));
    for (int k = 0; k <= C2_P; k++) { float acc = 0; for (int n = k; n < C2E_NW; n++) acc += s[n] * s[n - k]; R[k] = acc; }
    R[0] = R[0] * 1.0001f + 1e-3f;
    float t[C2_P + 1], err = R[0];
    for (int i = 0; i <= C2_P; i++) a[i] = 0;
    a[0] = 1;
    for (int i = 1; i <= C2_P; i++) {
        float acc = R[i];
        for (int j = 1; j < i; j++) acc += a[j] * R[i - j];
        float k = -acc / err;
        for (int j = 0; j <= i; j++) t[j] = a[j];
        for (int j = 1; j < i; j++) a[j] = t[j] + k * t[i - j];
        a[i] = k;
        err *= 1.0f - k * k;
    }
    float g = 1;                                               /* bandwidth expansion 0.995 (measured best fit)  */
    for (int i = 1; i <= C2_P; i++) { g *= C2E_BW; a[i] *= g; }
    return err;
}

/* LSPs (Hz) from a[]: sign changes of P and Q on a grid of the unit circle, then bisection */
static float c2e__cheb(const float *a, int q, float w)
{
    /* value of P (q = 0) or Q (q = 1) / (1 +- z^-1) at z = e^{jw}, as a real function: sum c_k cos((5 - k) w) */
    float f[C2_P / 2 + 1], g = 0;
    f[0] = 1;
    for (int i = 1; i <= C2_P / 2; i++) {
        float pi = a[i] + (q ? -a[C2_P + 1 - i] : a[C2_P + 1 - i]);
        f[i] = pi - (q ? -f[i - 1] : f[i - 1]);
    }
    for (int i = 0; i < C2_P / 2; i++) g += f[i] * oc_cos((float)(C2_P / 2 - i) * w);
    return g + 0.5f * f[C2_P / 2];
}
static int c2e__lsp(const float *a, float *lsp_hz)
{
    int n = 0; const int G = 256;
    float prev[2], wprev = 0;
    prev[0] = c2e__cheb(a, 0, 0.0f); prev[1] = c2e__cheb(a, 1, 0.0f);
    for (int i = 1; i <= G && n < C2_P; i++) {
        float w = OC_PI * (float)i / (float)G;
        int q = n & 1;                                         /* roots alternate: P, Q, P, ...                   */
        float v = c2e__cheb(a, q, w);
        if ((v <= 0 && prev[q] > 0) || (v >= 0 && prev[q] < 0)) {
            float lo = wprev, hi = w, vl = prev[q];
            for (int it = 0; it < 12; it++) {
                float mid = 0.5f * (lo + hi), vm = c2e__cheb(a, q, mid);
                if ((vm <= 0) == (vl <= 0)) { lo = mid; vl = vm; } else hi = mid;
            }
            lsp_hz[n++] = 0.5f * (lo + hi) * 4000.0f / OC_PI;
            prev[q] = c2e__cheb(a, q, w); prev[q ^ 1] = c2e__cheb(a, q ^ 1, w);
        } else { prev[q] = v; prev[q ^ 1] = c2e__cheb(a, q ^ 1, w); }
        wprev = w;
    }
    for (; n < C2_P; n++) lsp_hz[n] = n ? lsp_hz[n - 1] + 50.0f : 100.0f;
    return 0;
}

/* analyse one 10 ms subframe; the newest 80 samples are at x[C2E_BUF-80 ..] */
static void c2e__subframe(struct c2enc *e, int j, int full)
{
    int c = C2E_BUF - 80 - 80 + 0;                              /* window centre: 80 samples before the newest subframe */
    /* NLP: squared, DC-notched signal history over the last 320 samples ending at the window's end */
    for (int n = 0; n < C2E_NLPM; n++) e->sq[n] = 0;
    {
        int st = c + C2E_NW / 2 - C2E_NLPM + C2E_NLPSH;          /* NLP window: ends C2E_NLPSH after the analysis window */
        float px = e->x[st] * e->x[st], py = 0;
        for (int n = 0; n < C2E_NLPM; n++) {
            float s = e->x[st + n], x2 = s * s, y = x2 - px + 0.95f * py;
            px = x2; py = y; e->sq[n] = y;
        }
    }
    float f0 = c2e__nlp(e);
    c2e__dft(e, c);
    float wo = f0 > 0 ? c2e__refine(e, f0) : C2_WOMIN;
    float snr;
    int v = c2e__voicing(e, wo, &snr);
    e->prev_f0 = wo * 8000.0f / OC_2PI;
    e->v[j] = v;
    if (full) {
        float a[C2_P + 1];
        float err = c2e__lpc(e, c, a);
        c2e__lsp(a, e->lsp);
        e->wo = wo;
        /* energy: prediction error of the windowed speech, in dB, on the decoder's scale */
        e->e = 10.0f * oc_log10(err / (float)C2E_NW * 2.0f + 1e-9f) + C2E_EOFF;
    }
}

static void c2e__put(uint8_t *bits, int *pos, uint32_t v, int n)
{
    for (int i = n - 1; i >= 0; i--, (*pos)++) {
        if ((v >> i) & 1u) bits[*pos >> 3] |= (uint8_t)(0x80u >> (*pos & 7));
    }
}
static inline uint32_t c2__bin2gray(uint32_t b) { return b ^ (b >> 1); }

static int c2enc_frame(struct c2enc *e, const int16_t *pcm, uint8_t *bits)
{
    for (int j = 0; j < e->nsub; j++) {
        for (int n = 0; n < C2E_BUF - 80; n++) e->x[n] = e->x[n + 80];
        for (int n = 0; n < 80; n++) e->x[C2E_BUF - 80 + n] = (float)pcm[80 * j + n];
        c2e__subframe(e, j, j == e->nsub - 1);
    }
    int nb = e->mode == 1300 ? 7 : 8, pos = 0;
    for (int i = 0; i < nb; i++) bits[i] = 0;
    for (int j = 0; j < e->nsub; j++) c2e__put(bits, &pos, (uint32_t)e->v[j], 1);
    int wi = (int)((e->wo - C2_WOMIN) / ((C2_WOMAX - C2_WOMIN) / 128.0f) + 0.5f);
    wi = wi < 0 ? 0 : wi > 127 ? 127 : wi;
    c2e__put(bits, &pos, c2__bin2gray((uint32_t)wi), 7);
    int ei = (int)((e->e - C2D_EMIN) / C2D_ESTEP + 0.5f);
    ei = ei < 0 ? 0 : ei > 31 ? 31 : ei;
    c2e__put(bits, &pos, c2__bin2gray((uint32_t)ei), 5);
    if (e->mode == 1300) {
        for (int i = 0; i < C2_P; i++) {
            int n = 1 << c2_t1300_bits[i];
            int q = (int)((e->lsp[i] - (float)c2_t1300_base[i]) / (float)c2_t1300_step[i] + 0.5f);
            q = q < 0 ? 0 : q >= n ? n - 1 : q;
            c2e__put(bits, &pos, c2__bin2gray((uint32_t)q), c2_t1300_bits[i]);
        }
    } else {
        float prev = 0;
        for (int i = 0; i < C2_P; i++) {
            float d = e->lsp[i] - prev; int bq = 0; float be = 1e9f;
            for (int v = 0; v < 32; v++) { float x = oc_fabs(c2_d3200(i, v) - d); if (x < be) { be = x; bq = v; } }
            prev = C2E_OPENLOOP ? e->lsp[i] : prev + c2_d3200(i, bq);
            c2e__put(bits, &pos, c2__bin2gray((uint32_t)bq), 5);
        }
    }
    return nb;
}
#endif
