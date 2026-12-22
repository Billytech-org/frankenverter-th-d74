/* SPDX-License-Identifier: LicenseRef-BICAT-Proprietary */
/* ti_compat.h - GCC builtins the FRANKEN headers use, for TI CGT (pre-included by dsp/build.sh). */
#ifndef TI_COMPAT_H
#define TI_COMPAT_H
#include <c6x.h>
#define __builtin_clz(x) ((int)_lmbd(1u, (unsigned)(x)))   /* leftmost-bit detect = count of leading zeros */
float sqrtf(float);
#define __builtin_sqrtf(x) sqrtf(x)
#endif
