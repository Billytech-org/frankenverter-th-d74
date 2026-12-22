/* SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * IMBE full-rate encoder (P25 phase 1). Sources: Griffin & Lim, "Multiband Excitation Vocoder", IEEE Trans. ASSP
 * 36(8) 1988, sec. III (harmonic least-squares amplitudes, per-band voicing error); US 5,715,365 (pitch by
 * normalised error over candidate fundamentals); US 5,517,511 eq. 2, 6, 9-21 (quantisation, prioritisation) with the
 * tables measured in vox_imbe_tab.h; de Cheveigne & Kawahara 2002 (YIN cumulative-mean difference for the initial
 * pitch). Thresholds tuned against the reference encoder's decisions on the corpus (JOURNAL B9). Freestanding.
 *
 *   struct vimbe_enc E; vimbe_enc_init(&E);
 *   vimbe_encode(&E, pcm160, u)        160 samples (float, PCM scale) -> info vectors u[8] */
#ifndef VOX_IMBE_ENC_H
#define VOX_IMBE_ENC_H
#include "vox_imbe.h"

#define VENC_N    256                 /* analysis FFT / window */
#define VENC_HIST 512                 /* input history */
#ifndef VENC_VTH
#define VENC_VTH  0.25f               /* band voicing threshold (normalised error) */
#endif
#ifndef VENC_LG
#define VENC_LG   0.25f               /* log2 level trim (measured, JOURNAL B9) */
#endif
#ifndef VENC_LOOK
#define VENC_LOOK 0                   /* analysis centre: samples before the newest input sample - VENC_N/2 */
#endif

struct vimbe_enc {
    float x[VENC_HIST];               /* newest sample last */
    float dc, dcy;                    /* DC blocker state */
    const float *win;                 /* analysis window, VENC_N (shared, built once: venc_tables)               */
    const float *wsp;                 /* |W| oversampled by 16 over +-4 bins (main lobe and first sidelobes), VENC_N * 8 */
    float prev_tau;
    int Lp; float logM[VMBE_LMAX + 2];  /* decoder prediction state, kept in step */
    int sync;
    float re[VENC_N], im[VENC_N], ex;   /* current frame spectrum (window-centre phase), input energy */
};

/* the window and its spectrum are constants: built on first use (about 0.5 M cosines), shared by all encoders */
static float venc_win[VENC_N], venc_wsp[VENC_N * 8]; static int venc_tabs;
static void venc_tables(void)
{
    if (venc_tabs) return;
    for (int i = 0; i < VENC_N; i++) venc_win[i] = 0.5f - 0.5f * vm_cos(2 * VMBE_PI * ((float)i + 0.5f) / (float)VENC_N);
    /* window spectrum W(f) for |f| < 4 bins, 16 points per bin (real: symmetric window centred) */
    for (int k = 0; k < VENC_N * 8; k++) {
        float f = ((float)k / 16.0f - 4.0f) * 2 * VMBE_PI / (float)VENC_N, s = 0;
        for (int i = 0; i < VENC_N; i++) s += venc_win[i] * vm_cos(f * ((float)i - (float)(VENC_N - 1) / 2));
        venc_wsp[k] = s;
    }
    venc_tabs = 1;
}
static void vimbe_enc_init(struct vimbe_enc *E)
{
    uint8_t *p = (uint8_t *)E;
    for (unsigned i = 0; i < sizeof *E; i++) p[i] = 0;
    venc_tables(); E->win = venc_win; E->wsp = venc_wsp;
    E->Lp = 30; E->prev_tau = 0;
}
static float venc_W(const struct vimbe_enc *E, float dbins)
{
    float t = (dbins + 4.0f) * 16.0f;
    if (t < 0 || t >= VENC_N * 8 - 1) return 0;
    int i = (int)t; float f = t - (float)i;
    return E->wsp[i] * (1 - f) + E->wsp[i + 1] * f;
}

/* YIN-style initial pitch period (samples) on the newest 2 x 160 samples; 0 if aperiodic */
static float venc_yin(const float *x, int n, float *conf)
{
    static float d[130];
    int tmin = 19, tmax = 125, W = n - tmax;
    float run = 0, best = 1e9f; int bt = 0;
    d[0] = 1;
    for (int t = 1; t <= tmax; t++) {
        float s = 0;
        for (int i = 0; i < W; i++) { float e = x[i] - x[i + t]; s += e * e; }
        run += s; d[t] = run > 0 ? vm_div(s * (float)t, run) : 1;
    }
    for (int t = tmin; t <= tmax; t++) {
        if (d[t] < 0.15f) { while (t + 1 <= tmax && d[t + 1] < d[t]) t++; bt = t; break; }
        if (d[t] < best) { best = d[t]; bt = t; }
    }
    float tau = (float)bt;
    if (bt > tmin && bt < tmax) {
        float a = d[bt - 1], b = d[bt], c = d[bt + 1], den = a - 2 * b + c;
        if (den > 0) tau += 0.5f * (a - c) / den;
    }
    *conf = d[bt];
    return tau;
}

/* analysis shared by the IMBE and AMBE+2 encoders: push 160 samples, window + FFT, return the refined fundamental
 * (radians / sample, unquantised) */
static float venc_analyse(struct vimbe_enc *E, const float *in)
{
    /* history + DC blocker */
    for (int i = 0; i < VENC_HIST - VMBE_N; i++) E->x[i] = E->x[i + VMBE_N];
    for (int i = 0; i < VMBE_N; i++) {
        float y = in[i] - E->dc + 0.99f * E->dcy; E->dc = in[i]; E->dcy = y;
        E->x[VENC_HIST - VMBE_N + i] = y;
    }
    const float *seg = E->x + VENC_HIST - VENC_N - VENC_LOOK;
    float *re = E->re, *im = E->im, ex = 0;
    for (int i = 0; i < VENC_N; i++) { re[i] = seg[i] * E->win[i]; im[i] = 0; ex += seg[i] * seg[i]; }
    E->ex = ex;
    vm_fft(re, im, VENC_N, 0);
    /* phase reference: window centre */
    for (int k = 0; k <= VENC_N / 2; k++) {
        float a = VMBE_PI * (float)k * (float)(VENC_N - 1) / (float)VENC_N, c = vm_cos(a), s = vm_sin(a);
        float r = re[k] * c - im[k] * s, q = re[k] * s + im[k] * c; re[k] = r; im[k] = q;
    }
    float conf;
    float tau0 = venc_yin(E->x + VENC_HIST - 2 * VMBE_N - 125 - VENC_LOOK, 2 * VMBE_N + 125, &conf);
    /* refine: candidate periods around tau0 and its halves / doubles, minimise the harmonic fit error */
    float bestE = 1e30f, bw0 = 2 * VMBE_PI / 100.0f;
    float cands[3] = { tau0, tau0 * 0.5f, tau0 * 2.0f };
    for (int c = 0; c < 3; c++) {
        for (float dt = -1.0f; dt <= 1.0f; dt += 0.25f) {
            float tau = cands[c] + dt;
            if (tau < 19.875f || tau > 123.125f) continue;
            float w0 = vm_div(2 * VMBE_PI, tau), err = 0, tot = 0;
            int L = (int)(0.9254f * (float)(int)(vm_div(VMBE_PI, w0) + 0.25f));
            float bw = w0 * VENC_N / (2 * VMBE_PI);
            for (int l = 1; l <= L; l++) {
                int a = (int)((l - 0.5f) * bw + 0.5f), b = (int)((l + 0.5f) * bw + 0.5f);
                float nr = 0, ni = 0, dd = 0;
                for (int k = a; k < b && k <= VENC_N / 2; k++) { float W = venc_W(E, (float)k - l * bw); nr += re[k] * W; ni += im[k] * W; dd += W * W; }
                float ar = dd > 0 ? vm_div(nr, dd) : 0, ai = dd > 0 ? vm_div(ni, dd) : 0;
                for (int k = a; k < b && k <= VENC_N / 2; k++) {
                    float W = venc_W(E, (float)k - l * bw), er = re[k] - ar * W, ei = im[k] - ai * W;
                    err += er * er + ei * ei; tot += re[k] * re[k] + im[k] * im[k];
                }
            }
            /* small bias toward the previous period (tracking) and against sub-multiples */
            float e = tot > 0 ? vm_div(err, tot) : 1;
            e *= 1.0f + 0.02f * (c == 1) + (E->prev_tau > 0 ? 0.002f * vm_fabs(tau - E->prev_tau) : 0);
            if (e < bestE) { bestE = e; bw0 = w0; }
        }
    }
    (void)conf;
    return bw0;
}

/* per harmonic at a given fundamental: voiced amplitude Mv, noise amplitude Mu, fit error and power of its band */
static void venc_harmonics(struct vimbe_enc *E, float w0, int L, float *Mv, float *Mu, float *herr, float *hpw)
{
    float *re = E->re, *im = E->im;
    float bw = w0 * VENC_N / (2 * VMBE_PI), s2 = 0;
    for (int i = 0; i < VENC_N; i++) s2 += E->win[i] * E->win[i];
    for (int l = 1; l <= L; l++) {
        int a = (int)((l - 0.5f) * bw + 0.5f), b = (int)((l + 0.5f) * bw + 0.5f);
        float nr = 0, ni = 0, dd = 0, pw = 0, err = 0;
        for (int k = a; k < b && k <= VENC_N / 2; k++) {
            float W = venc_W(E, (float)k - l * bw); nr += re[k] * W; ni += im[k] * W; dd += W * W; pw += re[k] * re[k] + im[k] * im[k];
        }
        float ar = dd > 0 ? vm_div(nr, dd) : 0, ai = dd > 0 ? vm_div(ni, dd) : 0;
        for (int k = a; k < b && k <= VENC_N / 2; k++) {
            float W = venc_W(E, (float)k - l * bw), er = re[k] - ar * W, ei = im[k] - ai * W; err += er * er + ei * ei;
        }
        herr[l] = err; hpw[l] = pw;
        Mv[l] = 2 * vm_sqrt(ar * ar + ai * ai);                      /* sinusoid amplitude (A = 2 |alpha|) */
        Mu[l] = vm_sqrt(vm_div(4 * pw, (float)VENC_N * s2));              /* M^2 / 2 = band power */
    }
}

/* encode one frame */
static void vimbe_encode(struct vimbe_enc *E, const float *in, uint16_t *u)
{
    float bw0 = venc_analyse(E, in), ex = E->ex;
    if (ex == 0.0f) {
        /* digital silence: the reference encoder sends this fixed pair (b0 127, all unvoiced, b2 0), alternating with
         * the sync bit (measured on corpus/silence_3s, JOURNAL B12); our decoder state follows by decoding it */
        static const uint16_t sil[2][8] = { { 0x7c3, 0xc47, 0xff8, 0x846, 0x000, 0x017, 0x7ff, 0x06 },
                                            { 0x7c4, 0x3b8, 0x007, 0x7b9, 0x000, 0x0e8, 0x000, 0x77 } };
        for (int i = 0; i < 8; i++) u[i] = sil[E->sync][i];
        E->sync ^= 1;
        struct vimbe_q qd; float Td[VMBE_LMAX + 2], prd[VMBE_LMAX + 2], s3 = 0;
        vimbe_parse(u, &qd); vimbe_dequant(&qd, Td);
        int L = qd.L; float rho = vimbe_rho(L);
        for (int l = 1; l <= L; l++) {
            float kh = vm_div((float)E->Lp, (float)L) * (float)l; int k = (int)kh; float dl = kh - (float)k;
            float a = k == 0 ? 0 : E->logM[k > E->Lp ? E->Lp : k], bb = E->logM[k + 1 > E->Lp ? E->Lp : k + 1];
            prd[l] = (1 - dl) * a + dl * bb; s3 += prd[l];
        }
        for (int l = 0; l <= VMBE_LMAX + 1; l++) E->logM[l] = 0;
        for (int l = 1; l <= L; l++) E->logM[l] = Td[l] + rho * prd[l] - rho * s3 / (float)L;
        E->Lp = L;
        return;
    }
    /* quantise the fundamental (eq. 2) and use the decoder's w0, L, K from here on */
    int b0 = (int)(4 * VMBE_PI / bw0 - 39.0f);
    if (b0 < 0) b0 = 0;
    if (b0 > 207) b0 = 207;
    float w0 = vimbe_w0(b0); int L = vimbe_L(b0), K = vimbe_K(L);
    E->prev_tau = 2 * VMBE_PI / w0;
    float Mv[VMBE_LMAX + 2], Mu[VMBE_LMAX + 2], Dk[13] = { 0 }, Ek[13] = { 0 }, herr[VMBE_LMAX + 2], hpw[VMBE_LMAX + 2];
    venc_harmonics(E, w0, L, Mv, Mu, herr, hpw);
    for (int l = 1; l <= L; l++) {
        int kb = l <= 36 ? (l + 2) / 3 : 12; if (kb > K) kb = K;
        Dk[kb] += herr[l]; Ek[kb] += hpw[l];
    }
    /* V/UV per band (eq. 6): normalised harmonic-fit error below a threshold that rises with confidence of the pitch */
    int b1 = 0;
    uint8_t v[VMBE_LMAX + 2];
    for (int k = 1; k <= K; k++) {
        int vk = Ek[k] > 0 && vm_div(Dk[k], Ek[k]) < VENC_VTH && ex > 1e3f;
        b1 = b1 << 1 | vk;
    }
    for (int l = 1; l <= L; l++) {
        int kb = l <= 36 ? (l + 2) / 3 : 12; if (kb > K) kb = K;
        v[l] = (uint8_t)(b1 >> (K - kb) & 1);
    }
    /* log amplitudes, prediction residual (eq. 9-14) against the decoder's state */
    float rho = vimbe_rho(L), pr[VMBE_LMAX + 2], sum = 0, T[VMBE_LMAX + 2];
    for (int l = 1; l <= L; l++) {
        float kh = vm_div((float)E->Lp, (float)L) * (float)l; int k = (int)kh; float dl = kh - (float)k;
        float a = k == 0 ? 0 : E->logM[k > E->Lp ? E->Lp : k], bb = E->logM[k + 1 > E->Lp ? E->Lp : k + 1];
        pr[l] = (1 - dl) * a + dl * bb; sum += pr[l];
    }
    for (int l = 1; l <= L; l++) {
        float m = v[l] ? Mv[l] : Mu[l];
        T[l] = vm_log2(m > 1e-2f ? m : 1e-2f) + VENC_LG - rho * pr[l] + rho * sum / (float)L;
    }
    /* blocks, DCT (eq. 15-18), quantise (eq. 19-20, Appendix E-G measured) */
    int J[6]; vimbe_blocks(L, J);
    const uint8_t *B = vimbe_alloc(L);
    const float *gs = vimbe_gstep[L - 9];
    float C[6][11], R[6], G[6];
    struct vimbe_q q; for (int m = 0; m < 58; m++) q.b[m] = 0;
    int o = 1;
    for (int i = 0; i < 6; i++) {
        for (int k = 0; k < J[i]; k++) {
            float c = 0;
            for (int j = 0; j < J[i]; j++) c += T[o + j] * vm_cos(vm_div(VMBE_PI * (float)k * ((float)j + 0.5f), (float)J[i]));
            C[i][k] = vm_div(c, (float)J[i]);
        }
        R[i] = C[i][0]; o += J[i];
    }
    for (int m = 0; m < 6; m++) {
        float c = 0;
        for (int i = 0; i < 6; i++) c += R[i] * vm_cos(VMBE_PI * (float)m * ((float)i + 0.5f) / 6.0f);
        G[m] = c / 6.0f;
    }
    int b2 = 0; float bd = 1e30f;
    for (int i = 0; i < 64; i++) { float d = vm_fabs(vimbe_gain[i] - G[0]); if (d < bd) { bd = d; b2 = i; } }
    for (int m = 3; m <= 7; m++) {
        int Bm = B[m - 3]; if (!Bm) continue;
        int bq = (int)(G[m - 2] / gs[m - 3] + (float)(1 << (Bm - 1)) + 100000.0f) - 100000;   /* floor */
        if (bq < 0) bq = 0;
        if (bq > (1 << Bm) - 1) bq = (1 << Bm) - 1;
        q.b[m] = (uint16_t)bq;
    }
    int m = 8;
    for (int i = 0; i < 6; i++)
        for (int k = 2; k <= J[i]; k++, m++) {
            int Bm = B[m - 3]; if (!Bm) continue;
            float st = vimbe_hstep[Bm] * vimbe_hsig[k > 10 ? 10 : k];
            int bq = (int)(C[i][k - 1] / st + (float)(1 << (Bm - 1)) + 100000.0f) - 100000;
            if (bq < 0) bq = 0;
        if (bq > (1 << Bm) - 1) bq = (1 << Bm) - 1;
            q.b[m] = (uint16_t)bq;
        }
    /* prioritise into the 88 info bits (inverse of vimbe_parse) */
    uint8_t ib[88];
    for (int i = 0; i < 88; i++) ib[i] = 0;
    for (int i = 0; i < 6; i++) ib[i] = (uint8_t)(b0 >> (7 - i) & 1);
    ib[6] = (uint8_t)(b2 >> 5 & 1); ib[7] = (uint8_t)(b2 >> 4 & 1); ib[8] = (uint8_t)(b2 >> 3 & 1);
    for (int i = 0; i < K; i++) ib[48 + i] = (uint8_t)(b1 >> (K - 1 - i) & 1);
    ib[48 + K] = (uint8_t)(b2 >> 2 & 1); ib[49 + K] = (uint8_t)(b2 >> 1 & 1); ib[84] = (uint8_t)(b2 & 1);
    ib[85] = (uint8_t)(b0 >> 1 & 1); ib[86] = (uint8_t)(b0 & 1); ib[87] = (uint8_t)E->sync; E->sync ^= 1;
    int p = 0;
    for (int n = 10; n >= 1; n--)
        for (int mm = 3; mm <= L + 1; mm++)
            if (B[mm - 3] >= n) { int pos = p < 39 ? 9 + p : 48 + K + 2 + (p - 39); ib[pos] = (uint8_t)(q.b[mm] >> (n - 1) & 1); p++; }
    vimbe_bits_to_u(ib, u);
    /* keep the prediction state exactly as the decoder will (decode our own bits) */
    {
        struct vimbe_q qd; float Td[VMBE_LMAX + 2], prd[VMBE_LMAX + 2], s3 = 0;
        vimbe_parse(u, &qd); vimbe_dequant(&qd, Td);
        for (int l = 1; l <= L; l++) {
            float kh = vm_div((float)E->Lp, (float)L) * (float)l; int k = (int)kh; float dl = kh - (float)k;
            float a = k == 0 ? 0 : E->logM[k > E->Lp ? E->Lp : k], bb = E->logM[k + 1 > E->Lp ? E->Lp : k + 1];
            prd[l] = (1 - dl) * a + dl * bb; s3 += prd[l];
        }
        for (int l = 0; l <= VMBE_LMAX + 1; l++) E->logM[l] = 0;
        for (int l = 1; l <= L; l++) E->logM[l] = Td[l] + rho * prd[l] - rho * s3 / (float)L;
        E->Lp = L;
    }
}
#endif
