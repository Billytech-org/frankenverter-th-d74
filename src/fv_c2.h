/* fv_c2.h - Codec 2 3200 for the vocoder back ends: our own encoder and decoder (franken/own_c2*.h), 8 packed bytes
 * per 20 ms frame.  SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#ifndef FV_C2_H
#define FV_C2_H
#include "../franken/own_c2enc.h"
struct fv_c2 { struct c2enc enc; struct c2dec dec; };
static inline void fv_c2_reset_dec(struct fv_c2 *c) { c2dec_init(&c->dec, 3200); }
static inline void fv_c2_reset_enc(struct fv_c2 *c) { c2enc_init(&c->enc, 3200); }
static inline int fv_c2_decode(struct fv_c2 *c, const uint8_t *b8, int16_t *pcm) { c2dec_frame(&c->dec, b8, pcm); return 160; }
static inline int fv_c2_encode(struct fv_c2 *c, const int16_t *pcm, uint8_t *b8) { c2enc_frame(&c->enc, pcm, b8); return 8; }
#endif
