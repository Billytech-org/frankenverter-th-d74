/* fv_dsp.h - rate changes between the TH-D74 DSP's 48 kHz sample streams and the FRANKEN rates (24 kHz modem,
 * 8 kHz vocoder): FIR decimators and polyphase interpolators over the tables of fv_taps.h. Header-only, no libc.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#ifndef FV_DSP_H
#define FV_DSP_H
#include <stdint.h>
#include "fv_taps.h"

#define FV_ZN 256                                /* history (power of two, > the longest filter)                   */
struct fv_fir { const float *h; int nt, m, ph; float z[FV_ZN]; int zp; };

static inline void fv_fir_init(struct fv_fir *f, const float *h, int nt, int m)
{
    uint8_t *p = (uint8_t *)f; for (unsigned i = 0; i < sizeof *f; i++) p[i] = 0;
    f->h = h; f->nt = nt; f->m = m;
}
/* decimate by m: one input; returns 1 and the output in *y every m-th input */
static inline int fv_decim(struct fv_fir *f, float x, float *y)
{
    f->z[f->zp] = x; int p = f->zp; f->zp = (f->zp + 1) & (FV_ZN - 1);
    if (++f->ph < f->m) return 0;
    f->ph = 0;
    float a = 0; for (int i = 0; i < f->nt; i++) a += f->h[i] * f->z[(p - i) & (FV_ZN - 1)];
    *y = a; return 1;
}
/* interpolate by m: one input -> m outputs in y[] (zero stuffing; only the non-zero taps are summed) */
static inline void fv_interp(struct fv_fir *f, float x, float *y)
{
    f->z[f->zp] = x; int p = f->zp; f->zp = (f->zp + 1) & (FV_ZN - 1);
    for (int k = 0; k < f->m; k++) {
        float a = 0;
        for (int i = k, j = 0; i < f->nt; i += f->m, j++) a += f->h[i] * f->z[(p - j) & (FV_ZN - 1)];
        y[k] = a * (float)f->m;
    }
}
static inline int16_t fv_sat16(float v)
{ return (int16_t)(v > 32767.f ? 32767 : v < -32768.f ? -32768 : (v < 0 ? v - 0.5f : v + 0.5f)); }

/* a ring of int16 samples. One writer and one reader, which on the DSP run in different contexts that preempt
 * each other (the Swi, the Idle task, the vocoder task). Everything is volatile, so the compiler keeps each data
 * store before the index update that publishes it, and each read before the index update that frees it. */
#define FV_RING(name, n) struct name { volatile int16_t b[n]; volatile uint32_t w, r; }
#define FV_RN(q) ((int)((q)->w - (q)->r))
#define FV_RCAP(q) ((int)(sizeof (q)->b / sizeof (q)->b[0]))
#define FV_RPUT(q, v) do { if (FV_RN(q) < FV_RCAP(q)) { (q)->b[(q)->w % FV_RCAP(q)] = (v); (q)->w++; } } while (0)
#define FV_RGET(q) ((q)->b[(q)->r++ % FV_RCAP(q)])
#endif
