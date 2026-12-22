/* fv_voc.h - the vocoder back ends behind struct dv_vocoder (franken/dv_vocoder.h), as fv_engine.h uses it.
 *
 *   decode(state, codec, bits, nbits, pcm, 160) -> 160 samples at 8 kHz
 *   encode(state, codec, pcm, 160, bits, nbits) -> nbits
 *   reset(state, codec)        codec >= 0: decoder of that codec; -1 - codec: encoder of that codec
 *
 * Frame formats: DV_VC_AMBE2_72 / DV_VC_IMBE_144 / DV_VC_AMBE2_49 one bit per byte in FRANKEN's on-air order;
 * DV_VC_C2_3200 eight packed bytes (MSB first). Codec 2 3200 is always our own coder (franken/own_c2*.h).
 *
 *   fv_voc_neo  AMBE+2 and IMBE by mbelib-neo (third_party/mbelib-neo, GPL-2.0-or-later). src/fv_voc_neo.c is
 *               GPL-2.0-or-later; a binary that contains it is GPL-2.0-or-later as a whole.
 *   fv_voc_own  AMBE+2 and IMBE by the clean-room coders (franken/vox_*.h). The AMBE+2 half implements US 8,359,197
 *               (in force until 2028-05-20; see docs/PUBLIC.md). FV_NO_AMBE2=1 leaves it out.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#ifndef FV_VOC_H
#define FV_VOC_H
#include "../franken/dv_vocoder.h"
struct dv_vocoder *fv_voc_neo(void);   /* NULL if not built in */
struct dv_vocoder *fv_voc_own(void);
#endif
