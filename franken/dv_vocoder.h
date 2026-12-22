/* dv_vocoder.h - the interface between the FRANKEN protocol stack and a vocoder (separate track: apps/common/vox_*.h).
 * The protocol stack hands over every voice frame exactly as it was received (after the protocol's own de-interleaving
 * and descrambling, before any vocoder FEC); a vocoder turns such frames into 8 kHz PCM. No vocoder lives here.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * Frame formats (bits MSB first, one bit per byte):
 *   DV_VC_AMBE2_72  72 bits  AMBE+2 3600x2450 frame with its FEC as it sits on air (DMR: 3 per burst, burst bits 0-71,
 *                            72-107 + 156-191, 192-263; NXDN: 4 per frame, frame bits 96-383 descrambled; YSF V/D 1:
 *                            5 per frame)                                            -> 160 samples (20 ms)
 *   DV_VC_AMBE2_49  49 bits  AMBE+2 2450 parameters without FEC (YSF V/D 2, 5 per frame)   -> 160 samples
 *   DV_VC_IMBE_144 144 bits  IMBE 7200x4400 code word in LDU order (P25, 9 per LDU)       -> 160 samples
 *   DV_VC_C2_3200   64 bits  Codec 2 3200 frame (M17, 2 per stream frame)                  -> 160 samples
 * Header-only, no libc.
 */
#ifndef DV_VOCODER_H
#define DV_VOCODER_H
#include <stdint.h>

enum { DV_VC_NONE = 0, DV_VC_AMBE2_72, DV_VC_AMBE2_49, DV_VC_IMBE_144, DV_VC_C2_3200 };

/* a vocoder (decoder side): state is the vocoder's own memory (fixed size, from the app) */
struct dv_vocoder {
    void *state;
    int  (*codecs)(void);                                                    /* bit mask of 1 << DV_VC_*        */
    int  (*decode)(void *state, int codec, const uint8_t *bits, int nbits, int16_t *pcm, int maxpcm); /* samples */
    void (*reset)(void *state, int codec);                                   /* start of a call                 */
    /* encoder side (TX): PCM in -> frame out; 0 if not offered */
    int  (*encode)(void *state, int codec, const int16_t *pcm, int npcm, uint8_t *bits, int maxbits);
};

/* what the receiver calls for each voice frame (dv_rx.h): mode = DV_MODE_* (+16 for YSF V/D 1 frames) */
struct dv_voice_sink { void *ctx; void (*frame)(void *ctx, int mode, const uint8_t *bits, int nbits); };
static inline void dv_voice_frame(struct dv_voice_sink *v, int mode, const uint8_t *bits, int nbits)
{ if (v && v->frame) v->frame(v->ctx, mode, bits, nbits); }

/* A fixed voice frame for test transmissions without a vocoder: Codec 2 3200 silence (M17, as FRANKEN v0.22's
 * terminator sends it); for AMBE+2 / IMBE a fixed all-zero pattern (no encoder here: a vocoder decodes it as a
 * constant, not as silence; enough to test framing, keying and the air interface). */
static inline void dv_voice_test_frame(int codec, uint8_t *bits, int nbits)
{
    static const uint8_t c2sil[8] = { 0x01, 0x00, 0x09, 0x43, 0x9C, 0xE4, 0x21, 0x08 };
    for (int i = 0; i < nbits; i++) bits[i] = codec == DV_VC_C2_3200 ? (uint8_t)((c2sil[(i >> 3) & 7] >> (7 - (i & 7))) & 1) : 0;
}
/* the codec a receive mode's frame needs */
static inline int dv_voice_codec(int mode, int nbits)
{
    if (nbits == 144) return DV_VC_IMBE_144;
    if (nbits == 49) return DV_VC_AMBE2_49;
    if (nbits == 64) return DV_VC_C2_3200;
    return (nbits == 72 || nbits == 216) ? DV_VC_AMBE2_72 : (mode ? DV_VC_NONE : DV_VC_NONE);
}
#endif
