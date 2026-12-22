/* SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * PATENT NOTICE: this is a clean-room implementation written from US 8,359,197 ("Half-rate vocoder", DVSI),
 * which is in force until 2028-05-20 (adjusted expiry). No patent licence is granted (LICENSE section 6).
 * Whether you may make or use it where you are is your own responsibility. See docs/PUBLIC.md.
 * AMBE+2 half-rate encoder. Sources: US 8,359,197 eq. [1] (pitch), [3] and Table 2 (voicing codebook), [4]-[5] and
 * Table 3 (gain), Table 4 and eq. [6] (blocks, PRBA), Appendices A-B (codebooks, nearest-vector search), Table 6
 * (voice frame), Table 7 and Appendix C (tone frames; tone detection "energy around one or more located peaks exceeds
 * 99 % of the total"); analysis shared with the IMBE encoder (vox_imbe_enc.h). Thresholds tuned on the corpus
 * (JOURNAL B10).
 *   struct vambe_enc E; vambe_enc_init(&E); vambe_encode(&E, pcm160, bits49); */
#ifndef VOX_AMBE2_ENC_H
#define VOX_AMBE2_ENC_H
#include "vox_imbe_enc.h"
#include "vox_ambe2.h"

#ifndef VAENC_VTH
#define VAENC_VTH  0.25f
#endif
#ifndef VAENC_TONE
#define VAENC_TONE 0.998f   /* fitted on the corpus: no tone frames in speech (JOURNAL B12) */
#endif
#ifndef VAENC_LG
#define VAENC_LG   0.25f
#endif

struct vambe_enc { struct vimbe_enc a; struct vambe_dec d; int prev_tone; };   /* analysis + the decoder state it keeps in step */

static void vambe_enc_init(struct vambe_enc *E) { vimbe_enc_init(&E->a); vambe_dec_init(&E->d); E->prev_tone = -1; }

static void venc_put(uint8_t *b, int pos, uint32_t v, int n) { for (int i = 0; i < n; i++) b[pos + i] = (uint8_t)(v >> (n - 1 - i) & 1); }

/* tone detection on the current spectrum: returns the tone index (or -1) and the amplitude */
static int vambe_tone_detect(struct vimbe_enc *A, float *amp)
{
    float P[VENC_N / 2 + 1], tot = 0;
    for (int k = 0; k <= VENC_N / 2; k++) { P[k] = A->re[k] * A->re[k] + A->im[k] * A->im[k]; tot += P[k]; }
    if (tot <= 0 || A->ex < 1e4f) return -1;
    int pk[2] = { -1, -1 }; float pe[2] = { 0, 0 };
    for (int t = 0; t < 2; t++) {
        float best = 0;
        for (int k = 2; k < VENC_N / 2 - 1; k++) {
            if (t == 1 && k >= pk[0] - 3 && k <= pk[0] + 3) continue;
            if (P[k] > best) { best = P[k]; pk[t] = k; }
        }
        for (int k = pk[t] - 2; k <= pk[t] + 2; k++) if (k >= 0 && k <= VENC_N / 2) pe[t] += P[k];
    }
    float f[2], sw = 0;
    for (int i = 0; i < VENC_N; i++) sw += A->win[i];
    for (int t = 0; t < 2; t++) {
        int k = pk[t]; float a = vm_sqrt(P[k - 1]), b = vm_sqrt(P[k]), c = vm_sqrt(P[k + 1]), den = a - 2 * b + c, d = 0;
        if (den < 0) d = 0.5f * (a - c) / den;
        f[t] = ((float)k + d) * 8000.0f / (float)VENC_N;
    }
    float a1 = 2 * vm_sqrt(pe[0]) / sw, a2 = 2 * vm_sqrt(pe[1]) / sw;   /* ~ sinusoid amplitudes (main lobe energy) */
    if (pe[0] >= VAENC_TONE * tot) {
        int idx = (int)(f[0] / 31.25f + 0.5f);
        if (idx < 5 || idx > 122) return -1;
        *amp = a1; return idx;
    }
    if (pe[0] + pe[1] >= VAENC_TONE * tot && pe[1] > 0.05f * tot) {
        float lo = f[0] < f[1] ? f[0] : f[1], hi = f[0] < f[1] ? f[1] : f[0];
        for (int i = 0; i < 36; i++) {
            float fl = vambe_dual[i].f0 * (float)vambe_dual[i].h1, fh = vambe_dual[i].f0 * (float)vambe_dual[i].h2;
            if (vm_fabs(fl - lo) < 0.02f * lo && vm_fabs(fh - hi) < 0.02f * hi) { *amp = 0.5f * (a1 + a2); return 128 + i; }
        }
    }
    return -1;
}

static void vambe_encode(struct vambe_enc *E, const float *in, uint8_t *b)
{
    struct vimbe_enc *A = &E->a;
    float w0c = venc_analyse(A, in);
    for (int i = 0; i < 49; i++) b[i] = 0;
    float tamp;
    int tone = vambe_tone_detect(A, &tamp), pt = E->prev_tone;
    E->prev_tone = tone;
    /* a tone must be seen in two consecutive analyses (same index +-1) before it is sent as a tone frame */
    if (tone >= 0 && !(pt >= 0 && (tone >= 128 ? pt == tone : (pt < 128 && pt - tone <= 1 && tone - pt <= 1)))) tone = -1;
    if (tone >= 0) {   /* Table 7 tone frame; the decoder's voice state is untouched by tone frames */
        int am = (int)(8.467f * (vm_log2(tamp / VAMBE_TONE_K) + 1.0f) + 0.5f);
        if (am < 0) am = 0;
        if (am > 127) am = 127;
        venc_put(b, 0, 0x3F, 6); venc_put(b, 6, (uint32_t)(am >> 1), 6);
        for (int r = 0; r < 4; r++) venc_put(b, 12 + 8 * r, (uint32_t)tone, 8);
        b[44] = (uint8_t)(am & 1);
        return;
    }
    /* pitch (eq. [1]) and the decoder's f0, L */
    float f0c = w0c / (2 * VMBE_PI);
    int bf = (int)(-195.626f - 45.368f * vm_log2(f0c));
    if (bf < 0) bf = 0;
    if (bf > 119) bf = 119;
    float f0 = vambe_f0(bf), w0 = 2 * VMBE_PI * f0;
    int L = (int)(0.4627f / f0);
    if (L < 9) L = 9;
    if (L > 56) L = 56;
    A->prev_tau = 1.0f / f0;
    float Mv[VMBE_LMAX + 2], Mu[VMBE_LMAX + 2], herr[VMBE_LMAX + 2], hpw[VMBE_LMAX + 2], be[8] = { 0 }, bp[8] = { 0 };
    venc_harmonics(A, w0, L, Mv, Mu, herr, hpw);
    for (int l = 1; l <= L; l++) { int k = (int)((float)l * f0 * 16.0f); if (k > 7) k = 7; be[k] += herr[l]; bp[k] += hpw[l]; }
    /* voicing: per 500 Hz band, then the Table 2 codebook entry with the least energy-weighted mismatch */
    int vb[8], vuv = 0; float bestc = 1e30f;
    for (int k = 0; k < 8; k++) vb[k] = bp[k] > 0 && vm_div(be[k], bp[k]) < VAENC_VTH && A->ex > 1e3f;
    for (int i = 0; i < 17; i++) {
        float c = 0;
        for (int k = 0; k < 8; k++) if (((vambe_vuv[i] >> (7 - k)) & 1) != vb[k]) c += bp[k] + 1e-9f;
        if (c < bestc) { bestc = c; vuv = i; }
    }
    float lm[VMBE_LMAX + 2], mean = 0;
    for (int l = 1; l <= L; l++) {
        int k = (int)((float)l * f0 * 16.0f); if (k > 7) k = 7;
        float m = ((vambe_vuv[vuv] >> (7 - k)) & 1) ? Mv[l] : Mu[l];
        lm[l] = vm_log2(m > 1e-2f ? m : 1e-2f) + VAENC_LG; mean += lm[l];
    }
    mean /= (float)L;
    /* gain (eq. [4]-[5]) */
    float Gt = mean + 0.5f * vm_log2((float)L) - VAMBE_LVL, dG = Gt - 0.5f * E->d.G, bd = 1e30f; int gi = 0;
    for (int i = 0; i < 32; i++) { float d = vm_fabs(vambe_dgain[i] - dG); if (d < bd) { bd = d; gi = i; } }
    /* prediction residual against the decoder's zero-mean state */
    float pred[VMBE_LMAX + 2], ps = 0, T[VMBE_LMAX + 2];
    for (int l = 1; l <= L; l++) {
        float kh = vm_div((float)E->d.Lp, (float)L) * (float)l; int k = (int)kh; float dl = kh - (float)k;
        float a = k == 0 ? 0 : E->d.zm[k > E->d.Lp ? E->d.Lp : k], bb = E->d.zm[k + 1 > E->d.Lp ? E->d.Lp : k + 1];
        pred[l] = (1 - dl) * a + dl * bb; ps += pred[l];
    }
    for (int l = 1; l <= L; l++) T[l] = lm[l] - mean - 0.65f * (pred[l] - ps / (float)L);
    /* blocks (Table 4), DCT, PRBA vector (eq. [6]), 8-point DCT, codebook searches */
    const uint8_t *J = vambe_blk[L - 9];
    float C[4][17], pr[8], R[8];
    int o = 1;
    for (int j = 0; j < 4; j++) {
        for (int k = 0; k < J[j]; k++) {
            float c = 0;
            for (int n = 0; n < J[j]; n++) c += T[o + n] * vm_cos(vm_div(VMBE_PI * (float)k * ((float)n + 0.5f), (float)J[j]));
            C[j][k] = vm_div(c, (float)J[j]);
        }
        o += J[j];
        pr[2 * j] = C[j][0] + 1.414f * C[j][1]; pr[2 * j + 1] = C[j][0] - 1.414f * C[j][1];
    }
    for (int k = 0; k < 8; k++) {
        float c = 0;
        for (int n = 0; n < 8; n++) c += pr[n] * vm_cos(VMBE_PI * (float)k * ((float)n + 0.5f) / 8.0f);
        R[k] = c / 8.0f;
    }
    int p13 = 0, p47 = 0, h[4] = { 0, 0, 0, 0 };
    bd = 1e30f;
    for (int i = 0; i < 512; i++) { float d = 0; for (int k = 0; k < 3; k++) { float e = vambe_prba13[i][k] - R[1 + k]; d += e * e; } if (d < bd) { bd = d; p13 = i; } }
    bd = 1e30f;
    for (int i = 0; i < 128; i++) { float d = 0; for (int k = 0; k < 4; k++) { float e = vambe_prba47[i][k] - R[4 + k]; d += e * e; } if (d < bd) { bd = d; p47 = i; } }
    const int hn[4] = { 32, 16, 16, 8 };
    for (int j = 0; j < 4; j++) {
        int n = J[j] - 2; if (n > 4) n = 4;
        bd = 1e30f;
        for (int i = 0; i < hn[j]; i++) {
            const float *cb = j == 0 ? vambe_hoc0[i] : j == 1 ? vambe_hoc1[i] : j == 2 ? vambe_hoc2[i] : vambe_hoc3[i];
            float d = 0; for (int k = 0; k < n; k++) { float e = cb[k] - C[j][2 + k]; d += e * e; }
            if (d < bd) { bd = d; h[j] = i; }
        }
    }
    /* Table 6 voice frame */
    venc_put(b, 0, (uint32_t)(bf >> 3), 4); venc_put(b, 4, (uint32_t)(vuv >> 1), 4); venc_put(b, 8, (uint32_t)(gi >> 1), 4);
    venc_put(b, 12, (uint32_t)(p13 >> 1), 8); venc_put(b, 20, (uint32_t)(p47 >> 3), 4); venc_put(b, 24, (uint32_t)(h[0] >> 1), 4);
    venc_put(b, 28, (uint32_t)(h[1] >> 1), 3); venc_put(b, 31, (uint32_t)(h[2] >> 1), 3); venc_put(b, 34, (uint32_t)(h[3] >> 2), 1);
    b[35] = (uint8_t)(vuv & 1); b[36] = (uint8_t)(gi & 1); venc_put(b, 37, (uint32_t)(bf & 7), 3); b[40] = (uint8_t)(p13 & 1);
    venc_put(b, 41, (uint32_t)(p47 & 7), 3); b[44] = (uint8_t)(h[0] & 1); b[45] = (uint8_t)(h[1] & 1); b[46] = (uint8_t)(h[2] & 1);
    venc_put(b, 47, (uint32_t)(h[3] & 3), 2);
    /* keep the decoder state in step: decode our own bits */
    struct vmbe_par p;
    vambe_voice_params(&E->d, b, &p);
}
#endif
