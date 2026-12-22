/* SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * IMBE full-rate (P25 phase 1, 7200 bit/s) frame layer. Sources: US 5,517,511 (bit vectors u0..u7, eq. 38-51 FEC and
 * PN modulation, eq. 52-56 error measures and frame repeat); interleave and the repeat threshold were measured from
 * the golden vectors (docs/rewrite/vocoder/JOURNAL.md, build side B1-B2), not copied from any implementation.
 *
 * Info format = the 88 bits u0(12) u1(12) u2(12) u3(12) u4(11) u5(11) u6(11) u7(7), MSB first.
 *   vimbe_encode_air(u, air)                  u[8] -> air[144] (one bit per byte, transmit order)
 *   vimbe_decode_air(air, u, e)               air[144] -> u[8]; e[7] = errors per code vector as the reference
 *                                             reports them (Golay: corrected data bits; Hamming: 0/1)
 *   vimbe_disp(&st, u, e)                     frame disposition (VIMBE_VOICE / _REPEAT / _MUTE) and error state */
#ifndef VOX_IMBE_H
#define VOX_IMBE_H
#include "vox_fec.h"

enum { VIMBE_VOICE = 0, VIMBE_REPEAT = 1, VIMBE_MUTE = 2 };

/* Air order (measured, JOURNAL B1): code bit i of c0..c7 concatenated (23,23,23,23,15,15,15,7) goes to air bit
 * 6 j + (r ^ (j & 1)) with r = i / 24, j = i % 24: six rows of 24, dibit pairs swapped on odd columns. */
static int vimbe_airpos(int i) { int r = i / 24, j = i % 24; return 6 * j + (r ^ (j & 1)); }

static const uint8_t vimbe_usz[8] = { 12, 12, 12, 12, 11, 11, 11, 7 };

static void vimbe_encode_air(const uint16_t *u, uint8_t *air)
{
    uint8_t c[144], pn[114];
    int o = 0;
    vfec_pn(u[0], pn, 114);
    for (int i = 0; i < 4; i++) {
        vfec_put(c + o, vfec_g23_enc(u[i]), 23);
        if (i) for (int k = 0; k < 23; k++) c[o + k] ^= pn[23 * (i - 1) + k];
        o += 23;
    }
    for (int i = 4; i < 7; i++) {
        vfec_put(c + o, vfec_h15_enc(u[i]), 15);
        for (int k = 0; k < 15; k++) c[o + k] ^= pn[69 + 15 * (i - 4) + k];
        o += 15;
    }
    vfec_put(c + o, u[7], 7);
    for (int i = 0; i < 144; i++) air[vimbe_airpos(i)] = c[i];
}

static void vimbe_decode_air(const uint8_t *air, uint16_t *u, int *e)
{
    uint8_t c[144], pn[114];
    int nd, nt, o = 23;
    for (int i = 0; i < 144; i++) c[i] = air[vimbe_airpos(i)];
    u[0] = (uint16_t)vfec_g23_dec(vfec_get(c, 23), &nd, &nt); e[0] = nd;
    vfec_pn(u[0], pn, 114);
    for (int i = 1; i < 4; i++, o += 23) {
        for (int k = 0; k < 23; k++) c[o + k] ^= pn[23 * (i - 1) + k];
        u[i] = (uint16_t)vfec_g23_dec(vfec_get(c + o, 23), &nd, &nt); e[i] = nd;
    }
    for (int i = 4; i < 7; i++, o += 15) {
        for (int k = 0; k < 15; k++) c[o + k] ^= pn[69 + 15 * (i - 4) + k];
        u[i] = (uint16_t)vfec_h15_dec(vfec_get(c + o, 15), &e[i]);
    }
    u[7] = (uint16_t)vfec_get(c + o, 7);
}

/* info bits <-> u vectors */
static void vimbe_bits_to_u(const uint8_t *b88, uint16_t *u)
{
    for (int i = 0, o = 0; i < 8; o += vimbe_usz[i], i++) u[i] = (uint16_t)vfec_get(b88 + o, vimbe_usz[i]);
}
static void vimbe_u_to_bits(const uint16_t *u, uint8_t *b88)
{
    for (int i = 0, o = 0; i < 8; o += vimbe_usz[i], i++) vfec_put(b88 + o, u[i], vimbe_usz[i]);
}

/* b0 (pitch index): 6 MSBs in u0 bits 11..6, 2 LSBs in u7 bits 2..1 (US 5,517,511 col. 15-16) */
static int vimbe_b0(const uint16_t *u) { return ((u[0] >> 6) << 2) | ((u[7] >> 1) & 3); }

struct vimbe_err { float er; int nrep; };

/* US 5,517,511 eq. 53-56 with the repeat threshold measured on the golden FEC sets (JOURNAL B2):
 * eps_R = 0.95 eps_R + 0.000365 eps_T; repeat if b0 > 207 or (eps_0 >= 2 and eps_T >= 10 + 40 eps_R);
 * mute after 4 successive repeats or eps_R > 0.085 (patent; never reached in the golden sets). */
static int vimbe_disp(struct vimbe_err *s, const uint16_t *u, const int *e)
{
    int et = 0, d;
    for (int i = 0; i < 7; i++) et += e[i];
    s->er = 0.95f * s->er + 0.000365f * (float)et;
    d = (vimbe_b0(u) > 207 || (e[0] >= 2 && (float)et >= 10.0f + 40.0f * s->er)) ? VIMBE_REPEAT : VIMBE_VOICE;
    s->nrep = d == VIMBE_REPEAT ? s->nrep + 1 : 0;
    if (s->nrep >= 4 || s->er > 0.085f) d = VIMBE_MUTE;
    return d;
}

/* ================= parameter decoder (US 5,517,511 eq. 3-36; tables measured, vox_imbe_tab.h) ================= */
#include "vox_mbe.h"
#ifdef VIMBE_TAB_FILE
#include VIMBE_TAB_FILE
#else
#include "vox_imbe_tab.h"
#endif

static float vimbe_w0(int b0) { return 4.0f * VMBE_PI / ((float)b0 + 39.5f); }                    /* eq. 3 */
static int vimbe_L(int b0) { return (int)(0.9254f * (float)(int)(VMBE_PI / vimbe_w0(b0) + 0.25f)); }  /* eq. 4 */
static int vimbe_K(int L) { return L <= 36 ? (L + 2) / 3 : 12; }                                      /* eq. 5 */
static void vimbe_blocks(int L, int *J)        /* eq. 15-16: six nearly equal, non-decreasing lengths */
{
    int b = L / 6, r = L - 6 * b;
    for (int i = 0; i < 6; i++) J[i] = b + (i >= 6 - r);
}
static float vimbe_rho(int L) { return L <= 15 ? 0.4f : (L <= 24 ? 0.03f * (float)L - 0.05f : 0.7f); }  /* eq. 12 */
static const float vimbe_hstep[11] = { 0, 1.2f, .85f, .65f, .40f, .28f, .15f, .08f, .04f, .02f, .01f };   /* Table 3 */
static const float vimbe_hsig[11] = { 0, 0, .307f, .241f, .207f, .190f, .190f, .179f, .173f, .165f, .170f }; /* Table 4 */

struct vimbe_q { int b0, L, K, b1, b2, sync; uint16_t b[58]; };

/* prioritised bits -> quantizer values (US 5,517,511 col. 15-16, FIG. 9-11): u0 = b0[8..3] b2[6..4] + 3 scan bits;
 * u1..u3 scan; u4.. = b1 (K bits), b2[3..2], scan ...; u7 last four = b2[1] b0[2] b0[1] sync. Scan: bit planes 10..1,
 * within a plane b3..b_{L+1} in order, every b_m with B_m >= plane. */
static void vimbe_parse(const uint16_t *u, struct vimbe_q *q)
{
    uint8_t ib[88];
    vimbe_u_to_bits(u, ib);
    q->b0 = vimbe_b0(u);
    q->L = q->b0 <= 207 ? vimbe_L(q->b0) : 0;
    if (!q->L) return;
    int L = q->L, K = vimbe_K(L);
    const uint8_t *B = vimbe_alloc(L);
    q->K = K;
    q->b1 = (int)vfec_get(ib + 48, K);
    q->b2 = ib[6] << 5 | ib[7] << 4 | ib[8] << 3 | ib[48 + K] << 2 | ib[49 + K] << 1 | ib[84];
    q->sync = ib[87];
    for (int m = 0; m < 58; m++) q->b[m] = 0;
    int p = 0;   /* index into the scan-position sequence 9,10,11,12..47, 50+K..83 */
    for (int n = 10; n >= 1; n--)
        for (int m = 3; m <= L + 1; m++)
            if (B[m - 3] >= n) {
                int pos = p < 39 ? 9 + p : 48 + K + 2 + (p - 39);
                q->b[m] |= (uint16_t)(ib[pos] << (n - 1)); p++;
            }
}

/* -> prediction residuals T[1..L] (eq. 24-31) */
static void vimbe_dequant(const struct vimbe_q *q, float *T)
{
    int L = q->L, J[6];
    const uint8_t *B = vimbe_alloc(L);
    const float *gs = vimbe_gstep[L - 9];
    float G[6], R[6], C[6][11];
    vimbe_blocks(L, J);
    G[0] = vimbe_gain[q->b2];
    for (int m = 3; m <= 7; m++) {
        int Bm = B[m - 3];
        G[m - 2] = Bm ? gs[m - 3] * ((float)q->b[m] - (float)(1 << (Bm - 1)) + 0.5f) : 0;
    }
    for (int i = 0; i < 6; i++) {
        float r = G[0];
        for (int m = 1; m < 6; m++) r += 2 * G[m] * vm_cos(VMBE_PI * (float)m * ((float)i + 0.5f) / 6.0f);
        R[i] = r;
    }
    int m = 8;
    for (int i = 0; i < 6; i++) {
        C[i][0] = R[i];
        for (int k = 2; k <= J[i]; k++, m++) {
            int Bm = B[m - 3];
            C[i][k - 1] = Bm ? vimbe_hstep[Bm] * vimbe_hsig[k > 10 ? 10 : k] * ((float)q->b[m] - (float)(1 << (Bm - 1)) + 0.5f) : 0;
        }
    }
    int o = 1;
    for (int i = 0; i < 6; i++) {
        for (int j = 0; j < J[i]; j++) {
            float t = C[i][0];
            for (int k = 1; k < J[i]; k++) t += 2 * C[i][k] * vm_cos(vm_div(VMBE_PI * (float)k * ((float)j + 0.5f), (float)J[i]));
            T[o++] = t;
        }
    }
}

struct vimbe_dec {
    struct vimbe_err err;
    struct vmbe_smooth sm;
    struct vmbe_syn syn;
    int Lp;                                   /* L(-1) */
    float logM[VMBE_LMAX + 2];                /* log2 M~(-1), unenhanced (prediction state) */
    struct vmbe_par last;                     /* last synthesised parameters (frame repeat) */
    int have;
};
static void vimbe_dec_init(struct vimbe_dec *d)
{
    uint8_t *p = (uint8_t *)d;
    for (unsigned i = 0; i < sizeof *d; i++) p[i] = 0;
    vmbe_smooth_init(&d->sm); vmbe_init(&d->syn);
    d->Lp = 30;                               /* eq. 35-36: M(-1) = 1, L(-1) = 30 */
    d->syn.uv_gain = VIMBE_UV_GAIN;
}

/* one frame: u[8] decoded info vectors, e[7] FEC error counts -> 160 samples. Returns the disposition. */
static int vimbe_decode(struct vimbe_dec *d, const uint16_t *u, const int *e, float *out)
{
    int disp = vimbe_disp(&d->err, u, e), et = 0;
    for (int i = 0; i < 7; i++) et += e[i];
    struct vmbe_par p;
    if (disp == VIMBE_VOICE) {
        struct vimbe_q q;
        float T[VMBE_LMAX + 2], pr[VMBE_LMAX + 3], P[VMBE_LMAX + 2];
        vimbe_parse(u, &q);
        int L = q.L, Lp = d->Lp;
        vimbe_dequant(&q, T);
        /* eq. 32-36: predict from the previous frame's log amplitudes resampled at the new harmonic positions */
        float rho = vimbe_rho(L), sum = 0;
        for (int l = 1; l <= L; l++) {
            float kh = (float)Lp / (float)L * (float)l;
            int k = (int)kh; float dl = kh - (float)k;
            float a = k == 0 ? 0 : d->logM[k > Lp ? Lp : k], b = d->logM[k + 1 > Lp ? Lp : k + 1];
            pr[l] = (1 - dl) * a + dl * b; sum += pr[l];
        }
        for (int l = 1; l <= L; l++) P[l] = T[l] + rho * pr[l] - rho * sum / (float)L;
        for (int l = 0; l <= VMBE_LMAX + 1; l++) d->logM[l] = 0;
        for (int l = 1; l <= L; l++) d->logM[l] = P[l];
        d->Lp = L;
        p.w0 = vimbe_w0(q.b0); p.L = L;
        for (int l = 1; l <= L; l++) {
            int kl = l <= 36 ? (l + 2) / 3 : 12;
            if (kl > q.K) kl = q.K;
            p.v[l] = (uint8_t)(q.b1 >> (q.K - kl) & 1);       /* eq. 7-8 */
            p.M[l] = vm_exp2(P[l]);
        }
        float R0 = vmbe_enhance(p.M, L, p.w0);
        vmbe_smooth(&d->sm, p.M, p.v, L, R0, d->err.er, et, e[4]);
        d->last = p; d->have = 1;
    } else if (disp == VIMBE_REPEAT && d->have) {
        p = d->last;                          /* eq. 57-62: previous model parameters, prediction state kept */
    } else {
        /* mute (or repeat before any voice frame): bypass synthesis, low-level noise in [-5, 5] */
        for (int i = 0; i < VMBE_N; i++) out[i] = (vm_randu(&d->syn.rng) * 2 - 1) * 5.0f;
        return disp;
    }
    vmbe_synth(&d->syn, &p, out);
    return disp;
}
#endif
