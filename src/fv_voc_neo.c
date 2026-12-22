/* fv_voc_neo.c - AMBE+2 3600x2450 / 2450 and IMBE 7200x4400 by mbelib-neo, Codec 2 3200 by our own coder, behind
 * struct dv_vocoder. On-air frames reach mbelib's FEC arrays through the permutations of fv_perm.h (tools/mkperm.c).
 * SPDX-License-Identifier: GPL-2.0-or-later  (links mbelib-neo)  (c) 2026 Billy G. Alexander */
#include <string.h>
#include <mbelib-neo/mbelib.h>
#include "fv_voc.h"
#include "fv_perm.h"
#include "fv_c2.h"

struct neo {
    mbe_parms ac, ap, ape;                       /* AMBE+2 decoder (72 and 49 share it: one call at a time)       */
    mbe_parms ic, ip, ipe;                       /* IMBE decoder                                                   */
    mbe_ambe2450_encoder *ae; mbe_parms aec, aep, aepe;
    mbe_imbe4400_encoder *ie; mbe_parms iec, iep, iepe;
    struct fv_c2 c2;
};
static struct neo N;

static int n_codecs(void) { return 1 << DV_VC_AMBE2_72 | 1 << DV_VC_AMBE2_49 | 1 << DV_VC_IMBE_144 | 1 << DV_VC_C2_3200; }
static void n_reset(void *st, int codec)
{
    struct neo *n = st;
    switch (codec) {
    case DV_VC_AMBE2_72: case DV_VC_AMBE2_49: mbe_initMbeParms(&n->ac, &n->ap, &n->ape); break;
    case DV_VC_IMBE_144: mbe_initMbeParms(&n->ic, &n->ip, &n->ipe); break;
    case DV_VC_C2_3200: fv_c2_reset_dec(&n->c2); break;
    case -1 - DV_VC_AMBE2_72: case -1 - DV_VC_AMBE2_49: mbe_initMbeParms(&n->aec, &n->aep, &n->aepe); break;
    case -1 - DV_VC_IMBE_144: mbe_initMbeParms(&n->iec, &n->iep, &n->iepe); break;
    case -1 - DV_VC_C2_3200: fv_c2_reset_enc(&n->c2); break;
    }
}
static int n_decode(void *st, int codec, const uint8_t *bits, int nbits, int16_t *pcm, int maxpcm)
{
    struct neo *n = st; mbe_process_result r; (void)nbits;
    if (maxpcm < 160) return 0;
    mbe_initProcessResult(&r);
    switch (codec) {
    case DV_VC_AMBE2_72: {
        char fr[4 * 24], d[49]; memset(fr, 0, sizeof fr);
        for (int i = 0; i < 72; i++) fr[fv_perm_ambe72[i]] = (char)bits[i];
        mbe_processAmbe3600x2450Frame(pcm, &r, (const char (*)[24])fr, d, &n->ac, &n->ap, &n->ape);
        return 160; }
    case DV_VC_AMBE2_49: {
        char d[49]; for (int i = 0; i < 49; i++) d[i] = (char)bits[i];
        mbe_processAmbe2450Data(pcm, &r, d, &n->ac, &n->ap, &n->ape);
        return 160; }
    case DV_VC_IMBE_144: {
        char fr[8 * 23], d[88]; memset(fr, 0, sizeof fr);
        for (int i = 0; i < 144; i++) fr[fv_perm_imbe144[i]] = (char)bits[i];
        mbe_processImbe7200x4400Frame(pcm, &r, (const char (*)[23])fr, d, &n->ic, &n->ip, &n->ipe);
        return 160; }
    case DV_VC_C2_3200: return fv_c2_decode(&n->c2, bits, pcm);
    }
    return 0;
}
static int n_encode(void *st, int codec, const int16_t *pcm, int npcm, uint8_t *bits, int maxbits)
{
    struct neo *n = st; (void)maxbits;
    if (npcm < 160) return 0;
    switch (codec) {
    case DV_VC_AMBE2_72: case DV_VC_AMBE2_49: {
        char d[49], fr[4 * 24];
        if (!n->ae && !(n->ae = mbe_ambe2450EncoderAlloc())) return 0;
        mbe_encodeAmbe2450ParmsShort(n->ae, pcm, d, &n->aec, &n->aep);
        mbe_moveMbeParms(&n->aec, &n->aep);
        if (codec == DV_VC_AMBE2_49) { for (int i = 0; i < 49; i++) bits[i] = (uint8_t)d[i]; return 49; }
        mbe_encodeAmbe3600x2450Frame(d, (char (*)[24])fr);
        for (int i = 0; i < 72; i++) bits[i] = (uint8_t)fr[fv_perm_ambe72[i]];
        return 72; }
    case DV_VC_IMBE_144: {
        char d[88], fr[8 * 23];
        if (!n->ie && !(n->ie = mbe_imbe4400EncoderAlloc())) return 0;
        mbe_encodeImbe4400ParmsShort(n->ie, pcm, d, &n->iec, &n->iep);
        mbe_moveMbeParms(&n->iec, &n->iep);
        mbe_encodeImbe7200x4400Frame(d, (char (*)[23])fr);
        for (int i = 0; i < 144; i++) bits[i] = (uint8_t)fr[fv_perm_imbe144[i]];
        return 144; }
    case DV_VC_C2_3200: return fv_c2_encode(&n->c2, pcm, bits);
    }
    return 0;
}
static struct dv_vocoder V = { &N, n_codecs, n_decode, n_reset, n_encode };
struct dv_vocoder *fv_voc_neo(void)
{
    static int init;
    if (!init) {
        init = 1;
        for (int c = DV_VC_AMBE2_72; c <= DV_VC_C2_3200; c++) { n_reset(&N, c); n_reset(&N, -1 - c); }
    }
    return &V;
}
