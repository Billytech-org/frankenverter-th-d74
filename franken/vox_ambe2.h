/* SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * PATENT NOTICE: this is a clean-room implementation written from US 8,359,197 ("Half-rate vocoder", DVSI),
 * which is in force until 2028-05-20 (adjusted expiry). No patent licence is granted (LICENSE section 6).
 * Whether you may make or use it where you are is your own responsibility. See docs/PUBLIC.md.
 * AMBE+2 half-rate (3600 bit/s: DMR, NXDN, YSF V/D 2, P25 phase 2) frame layer. Sources: US 8,359,197 col. 5
 * (FEC: [24,12] + [23,12] Golay, data-dependent scrambling, 4x18 interleaver, frame repeat / mute), Table 6 (voice
 * frame format), Table 7 (tone frame format); PN generator as US 5,517,511 eq. 41-42 (confirmed by measurement).
 * Interleave, error-count convention and repeat / mute constants measured from the golden vectors (JOURNAL B1-B2).
 *
 * Info format = 49 bits u0(12) u1(12) u2(11) u3(14), MSB first (= voice-frame bit positions 0..48 of Table 6).
 *   vambe_encode_air(u, air)   u[4] -> air[72]          vambe_decode_air(air, u, e)   e[0] Golay24, e[1] Golay23 */
#ifndef VOX_AMBE2_H
#define VOX_AMBE2_H
#include "vox_fec.h"

enum { VAMBE_VOICE = 0, VAMBE_REPEAT = 1, VAMBE_MUTE = 2, VAMBE_TONE = 3, VAMBE_ERASURE = 4 };
static const uint8_t vambe_usz[4] = { 12, 12, 11, 14 };

/* 4 x 18 row-column interleaver (measured): code bit i -> air bit 4 (i % 18) + i / 18 */
static int vambe_airpos(int i) { return 4 * (i % 18) + i / 18; }

static void vambe_encode_air(const uint16_t *u, uint8_t *air)
{
    uint8_t c[72], pn[23];
    vfec_put(c, vfec_g24_enc(u[0]), 24);
    vfec_put(c + 24, vfec_g23_enc(u[1]), 23);
    vfec_pn(u[0], pn, 23);
    for (int k = 0; k < 23; k++) c[24 + k] ^= pn[k];
    vfec_put(c + 47, u[2], 11);
    vfec_put(c + 58, u[3], 14);
    for (int i = 0; i < 72; i++) air[vambe_airpos(i)] = c[i];
}
static void vambe_decode_air(const uint8_t *air, uint16_t *u, int *e)
{
    uint8_t c[72], pn[23];
    int nd;
    for (int i = 0; i < 72; i++) c[i] = air[vambe_airpos(i)];
    u[0] = (uint16_t)vfec_g24_dec(vfec_get(c, 24), &e[0]);
    vfec_pn(u[0], pn, 23);
    for (int k = 0; k < 23; k++) c[24 + k] ^= pn[k];
    u[1] = (uint16_t)vfec_g23_dec(vfec_get(c + 24, 23), &nd, &e[1]);
    u[2] = (uint16_t)vfec_get(c + 47, 11);
    u[3] = (uint16_t)vfec_get(c + 58, 14);
}
static void vambe_bits_to_u(const uint8_t *b, uint16_t *u)
{
    for (int i = 0, o = 0; i < 4; o += vambe_usz[i], i++) u[i] = (uint16_t)vfec_get(b + o, vambe_usz[i]);
}
static void vambe_u_to_bits(const uint16_t *u, uint8_t *b)
{
    for (int i = 0, o = 0; i < 4; o += vambe_usz[i], i++) vfec_put(b + o, u[i], vambe_usz[i]);
}

/* frame class from the 49 info bits (Table 6 / 7): tone id 0x3F in bits 0-5; b_fund >= 120 otherwise = erasure */
static int vambe_bfund(const uint8_t *b) { return (int)(vfec_get(b, 4) << 3 | vfec_get(b + 37, 3)); }
static int vambe_tone_index(const uint8_t *b)
{   /* the index is sent four times (bits 12-43); a value seen at least twice wins, else -1 */
    int v[4];
    for (int i = 0; i < 4; i++) v[i] = (int)vfec_get(b + 12 + 8 * i, 8);
    for (int i = 0; i < 4; i++) for (int j = i + 1; j < 4; j++) if (v[i] == v[j]) return v[i];
    return -1;
}

struct vambe_err { float er; int nrep; };
/* measured (JOURNAL B2): eps_T = e0 + e1 (all corrected bits incl. the Golay24 parity bit); eps_R = 0.95 eps_R +
 * 0.001064 eps_T; repeat if the Golay24 word is uncorrectable (4 errors), on erasure frames and on tone frames whose
 * index copies disagree; mute if eps_R > 0.096 or more than 3 repeats in a row (US 8,359,197: "muting after three
 * consecutive frame repeats"). */
static int vambe_disp(struct vambe_err *s, const uint8_t *b, const int *e)
{
    int d;
    s->er = 0.95f * s->er + 0.001064f * (float)(e[0] + e[1]);
    if (e[0] >= 4) d = VAMBE_REPEAT;
    else if (vfec_get(b, 6) == 0x3Fu) d = vambe_tone_index(b) < 0 ? VAMBE_REPEAT : VAMBE_TONE;
    else if (vambe_bfund(b) >= 120) d = VAMBE_REPEAT;   /* erasure frame: played as a repeat */
    else d = VAMBE_VOICE;
    s->nrep = d == VAMBE_REPEAT ? s->nrep + 1 : 0;
    if (s->er > 0.096f || s->nrep > 3) d = VAMBE_MUTE;
    return d;
}

/* ================= half-rate parameter decoder (PRIVATE) =================
 * US 8,359,197: eq. [1] pitch (decoded at the bin centre, measured), Table 2 voicing codebook over eight 500 Hz bands,
 * eq. [4]-[5] gain (G = dG + 0.5 G(-1), mean log2 M = G - 0.5 log2 L), Table 4 blocks, eq. [6] PRBA vector from the
 * first two DCT coefficients of each block, 8-point DCT R1..R7 from the PRBA13 / PRBA47 codebooks (R0 unused),
 * HOC codebooks for the remaining coefficients, prediction from the previous zero-mean log magnitudes with
 * rho = 0.65 (fitted: 0.635-0.652), Table 7 tone frames with Appendix C. DCT convention as the full-rate coder. */
#include "vox_mbe.h"
#include "vox_ambe2_tab.h"
#ifndef VAMBE_UV_GAIN
#define VAMBE_UV_GAIN 1.0f
#endif
#ifndef VAMBE_TONE_K
#define VAMBE_TONE_K 2.12f   /* tone amplitude scale to PCM: measured on tone_1000hz, JOURNAL B8 */
#endif
#ifndef VAMBE_LVL
#define VAMBE_LVL 1.12f     /* +1 log2 level offset: measured on the corpus, JOURNAL B8 */
#endif

struct vambe_dec {
    struct vambe_err err;
    struct vmbe_smooth sm;
    struct vmbe_syn syn;
    int Lp; float zm[VMBE_LMAX + 2]; float G;
    struct vmbe_par last; int have;
};
static void vambe_dec_init(struct vambe_dec *d)
{
    uint8_t *p = (uint8_t *)d;
    for (unsigned i = 0; i < sizeof *d; i++) p[i] = 0;
    vmbe_smooth_init(&d->sm); vmbe_init(&d->syn); d->Lp = 30; d->syn.uv_gain = VAMBE_UV_GAIN;
}
static float vambe_f0(int bf) { return vm_exp2(-((float)bf + 195.626f + 0.5f) / 45.368f); }   /* cycles / sample */
static void vambe_idct(const float *c, int nc, int J, float *x)
{
    for (int j = 0; j < J; j++) {
        float s = 0;
        for (int k = 0; k < nc && k < J; k++) s += (k ? 2.0f : 1.0f) * c[k] * vm_cos(VMBE_PI * (float)k * ((float)j + 0.5f) / (float)J);
        x[j] = s;
    }
}
static int vambe_voice_params(struct vambe_dec *d, const uint8_t *b, struct vmbe_par *p)
{
    int bf = vambe_bfund(b);
    int vuv = (int)(vfec_get(b + 4, 4) << 1 | b[35]), gi = (int)(vfec_get(b + 8, 4) << 1 | b[36]);
    int p13 = (int)(vfec_get(b + 12, 8) << 1 | b[40]), p47 = (int)(vfec_get(b + 20, 4) << 3 | vfec_get(b + 41, 3));
    int h[4] = { (int)(vfec_get(b + 24, 4) << 1 | b[44]), (int)(vfec_get(b + 28, 3) << 1 | b[45]),
                 (int)(vfec_get(b + 31, 3) << 1 | b[46]), (int)(b[34] << 2 | vfec_get(b + 47, 2)) };
    const float *hc[4] = { vambe_hoc0[h[0]], vambe_hoc1[h[1]], vambe_hoc2[h[2]], vambe_hoc3[h[3]] };
    float f0 = vambe_f0(bf);
    int L = (int)(0.4627f / f0);
    if (L < 9) L = 9;
    if (L > 56) L = 56;
    const uint8_t *J = vambe_blk[L - 9];
    float R[8] = { 0, vambe_prba13[p13][0], vambe_prba13[p13][1], vambe_prba13[p13][2],
                   vambe_prba47[p47][0], vambe_prba47[p47][1], vambe_prba47[p47][2], vambe_prba47[p47][3] };
    float pr[8], T[VMBE_LMAX + 2], c[17];
    vambe_idct(R, 8, 8, pr);
    int o = 1;
    for (int j = 0; j < 4; j++) {
        c[0] = 0.5f * (pr[2 * j] + pr[2 * j + 1]); c[1] = (pr[2 * j] - pr[2 * j + 1]) / (2.0f * 1.414f);
        int nc = 2;
        for (int k = 0; k < 4 && 2 + k < J[j]; k++) c[nc++] = hc[j][k];
        vambe_idct(c, nc, J[j], T + o); o += J[j];
    }
    /* prediction from the previous zero-mean log magnitudes, resampled by the L ratio */
    float rho = 0.65f, sum = 0, pred[VMBE_LMAX + 2], m = 0;
    for (int l = 1; l <= L; l++) {
        float kh = vm_div((float)d->Lp, (float)L) * (float)l; int k = (int)kh; float dl = kh - (float)k;
        float a = k == 0 ? 0 : d->zm[k > d->Lp ? d->Lp : k], bb = d->zm[k + 1 > d->Lp ? d->Lp : k + 1];
        pred[l] = (1 - dl) * a + dl * bb; sum += pred[l];
    }
    for (int l = 1; l <= L; l++) { T[l] += rho * (pred[l] - sum / (float)L); m += T[l]; }
    m /= (float)L;
    d->G = vambe_dgain[gi] + 0.5f * d->G;
    float mean = d->G - 0.5f * vm_log2((float)L) + VAMBE_LVL;   /* level offset: measured, JOURNAL B8 */
    for (int l = 0; l <= VMBE_LMAX + 1; l++) d->zm[l] = 0;
    for (int l = 1; l <= L; l++) d->zm[l] = T[l] - m;
    d->Lp = L;
    p->w0 = 2 * VMBE_PI * f0; p->L = L;
    uint8_t cv = vambe_vuv[vuv];
    for (int l = 1; l <= L; l++) {
        int k = (int)((float)l * f0 * 16.0f); if (k > 7) k = 7;
        p->v[l] = (uint8_t)(cv >> (7 - k) & 1);
        p->M[l] = vm_exp2(T[l] - m + mean);
    }
    return L;
}
static void vambe_tone_params(const uint8_t *b, int idx, struct vmbe_par *p)
{
    int amp = (int)(vfec_get(b + 6, 6) << 1 | b[44]);
    float A = VAMBE_TONE_K * vm_exp2((float)amp / 8.467f - 1.0f);
    float f0; int h1, h2 = 0;
    if (idx >= 128 && idx <= 163) { f0 = vambe_dual[idx - 128].f0; h1 = vambe_dual[idx - 128].h1; h2 = vambe_dual[idx - 128].h2; }
    else { float f = (float)idx * 31.25f; h1 = (int)((f + 399.999f) / 400.0f); if (h1 < 1) h1 = 1; f0 = f / (float)h1; }
    p->w0 = 2 * VMBE_PI * f0 / 8000.0f;
    p->L = (int)(3800.0f / f0); if (p->L > VMBE_LMAX) p->L = VMBE_LMAX; if (p->L < (h2 > h1 ? h2 : h1)) p->L = h2 > h1 ? h2 : h1;
    for (int l = 1; l <= p->L; l++) { p->v[l] = 1; p->M[l] = (l == h1 || l == h2) ? A : 0; }
}
/* one frame from 49 info bits + FEC error counts e[2] (all zero for info input) */
static int vambe_decode(struct vambe_dec *d, const uint8_t *b, const int *e, float *out)
{
    int disp = vambe_disp(&d->err, b, e), et = e[0] + e[1];
    struct vmbe_par p;
    if (disp == VAMBE_VOICE) {
        vambe_voice_params(d, b, &p);
        float R0 = vmbe_enhance(p.M, p.L, p.w0);
        vmbe_smooth(&d->sm, p.M, p.v, p.L, R0, d->err.er, et, e[1]);
        d->last = p; d->have = 1;
    } else if (disp == VAMBE_TONE) {
        vambe_tone_params(b, vambe_tone_index(b), &p);
        d->last = p; d->have = 1;
    } else if (disp == VAMBE_REPEAT && d->have) {
        p = d->last;
    } else {
        for (int i = 0; i < VMBE_N; i++) out[i] = (vm_randu(&d->syn.rng) * 2 - 1) * 5.0f;
        return disp;
    }
    vmbe_synth(&d->syn, &p, out);
    return disp;
}
#endif
