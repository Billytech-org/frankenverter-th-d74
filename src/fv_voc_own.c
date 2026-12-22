/* fv_voc_own.c - AMBE+2 and IMBE by the clean-room coders (franken/vox_*.h), Codec 2 3200 by our own coder, behind
 * struct dv_vocoder. No third-party code.
 *
 * AMBE+2 (DMR, YSF DN, NXDN voice) is covered by US 8,359,197 ("Half-rate vocoder", adjusted expiration 2028-05-20).
 * A clean-room rewrite defeats copyright, not a patent: franken/vox_ambe2*.h were written from that patent's own
 * equations and tables. The project publishes them with the patent named (docs/PUBLIC.md); whether you may make or
 * use them where you are is your own responsibility. IMBE cites the long-expired US 5,517,511; Codec 2 is our own.
 *
 * FV_NO_AMBE2=1 builds this file WITHOUT the AMBE+2 coder, for anyone who prefers not to: P25 and M17 keep their
 * voice, DMR / YSF / NXDN keep their complete signalling layer, and the codec mask reports AMBE+2 absent.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include "fv_voc.h"
#include "../franken/vox_imbe.h"
#include "../franken/vox_imbe_enc.h"
#include "fv_c2.h"

#ifndef FV_NO_AMBE2
#define FV_NO_AMBE2 0
#endif

#if !FV_NO_AMBE2
#include "../franken/vox_ambe2.h"
#include "../franken/vox_ambe2_enc.h"
#endif

struct own {
#if !FV_NO_AMBE2
    struct vambe_dec ad; struct vambe_enc ae;
#endif
    struct vimbe_dec id; struct vimbe_enc ie; struct fv_c2 c2;
};
static struct own O;

static void pcm_out(const float *f, int16_t *pcm)
{ for (int i = 0; i < 160; i++) { float x = f[i]; x = x > 32767 ? 32767 : (x < -32768 ? -32768 : x); pcm[i] = (int16_t)(x < 0 ? x - 0.5f : x + 0.5f); } }

/* The mask is the whole public contract of a guarded build: a caller asks what this vocoder offers and gets an
 * honest answer, instead of calling AMBE+2 and receiving silence. fv_engine.h already refuses a mode whose codec
 * is not offered, so DMR/YSF/NXDN receive and transmit their signalling and carry no voice. */
static int o_codecs(void)
{
    return
#if !FV_NO_AMBE2
        1 << DV_VC_AMBE2_72 | 1 << DV_VC_AMBE2_49 |
#endif
        1 << DV_VC_IMBE_144 | 1 << DV_VC_C2_3200;
}
static void o_reset(void *st, int codec)
{
    struct own *o = st;
    switch (codec) {
#if !FV_NO_AMBE2
    case DV_VC_AMBE2_72: case DV_VC_AMBE2_49: vambe_dec_init(&o->ad); break;
    case -1 - DV_VC_AMBE2_72: case -1 - DV_VC_AMBE2_49: vambe_enc_init(&o->ae); break;
#endif
    case DV_VC_IMBE_144: vimbe_dec_init(&o->id); break;
    case DV_VC_C2_3200: fv_c2_reset_dec(&o->c2); break;
    case -1 - DV_VC_IMBE_144: vimbe_enc_init(&o->ie); break;
    case -1 - DV_VC_C2_3200: fv_c2_reset_enc(&o->c2); break;
    }
}
static int o_decode(void *st, int codec, const uint8_t *bits, int nbits, int16_t *pcm, int maxpcm)
{
    struct own *o = st; float out[160]; uint16_t u[8]; int e[7] = { 0 }; (void)nbits;
    if (maxpcm < 160) return 0;
    switch (codec) {
#if !FV_NO_AMBE2
    case DV_VC_AMBE2_72: { uint8_t b[49]; vambe_decode_air(bits, u, e); vambe_u_to_bits(u, b); vambe_decode(&o->ad, b, e, out); break; }
    case DV_VC_AMBE2_49: vambe_decode(&o->ad, bits, e, out); break;
#endif
    case DV_VC_IMBE_144: vimbe_decode_air(bits, u, e); vimbe_decode(&o->id, u, e, out); break;
    case DV_VC_C2_3200: return fv_c2_decode(&o->c2, bits, pcm);
    default: return 0;                               /* includes AMBE+2 in a guarded build: no voice, never noise */
    }
    pcm_out(out, pcm);
    return 160;
}
static int o_encode(void *st, int codec, const int16_t *pcm, int npcm, uint8_t *bits, int maxbits)
{
    struct own *o = st; float in[160]; uint16_t u[8]; (void)maxbits;
    if (npcm < 160) return 0;
    for (int i = 0; i < 160; i++) in[i] = (float)pcm[i];
    switch (codec) {
#if !FV_NO_AMBE2
    case DV_VC_AMBE2_49: vambe_encode(&o->ae, in, bits); return 49;
    case DV_VC_AMBE2_72: { uint8_t b[49]; vambe_encode(&o->ae, in, b); vambe_bits_to_u(b, u); vambe_encode_air(u, bits); return 72; }
#endif
    case DV_VC_IMBE_144: vimbe_encode(&o->ie, in, u); vimbe_encode_air(u, bits); return 144;
    case DV_VC_C2_3200: return fv_c2_encode(&o->c2, pcm, bits);
    }
    return 0;
}
static struct dv_vocoder V = { &O, o_codecs, o_decode, o_reset, o_encode };
struct dv_vocoder *fv_voc_own(void)
{
    static int init;
    /* Reset every codec this build offers, decoder and encoder. Guarded-out codecs fall through o_reset's switch
     * untouched, so the loop bound does not need its own guard - but it is spelled from the mask rather than from
     * the enum so that adding a codec cannot silently leave it uninitialised. */
    if (!init) {
        init = 1;
        int have = o_codecs();
        for (int c = DV_VC_AMBE2_72; c <= DV_VC_C2_3200; c++)
            if (have & 1 << c) { o_reset(&O, c); o_reset(&O, -1 - c); }
    }
    return &V;
}
