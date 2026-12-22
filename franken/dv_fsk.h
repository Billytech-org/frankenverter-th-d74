/* dv_fsk.h - 4-level FSK / C4FM symbol front end for the digital-voice receivers: 8 -> 24 kHz interpolation, root-
 * raised-cosine receive filters for 4800 Bd and 2400 Bd, filtered-sample rings, sync correlation with gain / DC / polarity
 * estimation (least squares against the known sync symbols), fractional timing (parabolic peak), symbol interpolation,
 * soft-bit mapping. All receivers share one front end; each keeps its own state (dv_rx.h).
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * Algorithm sources: matched filtering and symbol timing (J. G. Proakis, Digital Communications, ch. 5 / 9; F. M.
 * Gardner, "Interpolation in digital modems", IEEE Trans. Comm. 1993, linear interpolator); dibit <-> symbol mapping
 * TIA-102.BAAA-A table 9-1 / ETSI TS 102 361-1 10.2.1 (01 = +3, 00 = +1, 10 = -1, 11 = -3). Header-only, no libc.
 */
#ifndef DV_FSK_H
#define DV_FSK_H
#include <stdint.h>
#include "dv_taps.h"

/* ---- FV_POCSAG: is the POCSAG pager receiver (dv_pocsag.h, receiver slot 5 of dv_rx.h) compiled in at all?
 *
 * It is defined HERE, in the lowest header of the chain, because the first thing it changes is the length of
 * struct dv_sync's pattern below, and dv_rx.h includes this file before anything else.
 *
 * Default: ON everywhere, OFF under the TI compiler - which is to say, off in the DSP module and in nothing
 * else. FVDDR is 99.74 % full with POCSAG out (used 0x79DE3 of 0x7A2E0, 1277 bytes left): the module's .text
 * grew 5472 bytes when POCSAG went in and the link failed outright once the transmit trim landed beside it
 * (".const" wanted 0x3E73 into a 0x23D4 hole). The default is by COMPILER rather than by a flag in
 * dsp/hook/build.sh so that a DSP build cannot forget it and get a link error instead; -DFV_POCSAG=1 puts it
 * back in when there is room. docs/POCSAG.md section 10, docs/LESSONS.md. */
#ifndef FV_POCSAG
#  ifdef __TI_COMPILER_VERSION__
#    define FV_POCSAG 0
#  else
#    define FV_POCSAG 1
#  endif
#endif
#if FV_POCSAG
#define DV_SYNC_SYM 32                       /* POCSAG's sync codeword is 32 binary symbols                      */
#else
#define DV_SYNC_SYM 24                       /* the longest 4FSK pattern: DMR's 48 bits = 24 dibits              */
#endif

#define DV_RING     2048                     /* filtered samples kept per family (85 ms at 24 kHz)              */
#define DV_RMASK    (DV_RING - 1)
#define DV_N48      41                       /* taps of dv_rrc4800                                               */
#define DV_N24      81                       /* taps of dv_rrc2400                                               */
#define DV_DELAY48  20                       /* group delays (24 kHz samples)                                    */
#define DV_DELAY24  40

struct dv_front {
    int rate;                                /* input rate: 24000 or 8000                                         */
    long n;                                  /* 24 kHz samples produced so far (absolute index of the next one)    */
    float x[128]; int xp;                    /* 24 kHz input history (circular, for both FIRs)                    */
    float x8[16]; int x8p;                   /* 8 kHz input history for the interpolator                          */
    float r48[DV_RING], r24[DV_RING];        /* filtered outputs; r48[n & mask] = sample n                        */
    float lev;                               /* slow input level (mean |x|) for the level bar                     */
    /* R3 (m49): CONTINUOUS level tracking on the matched-filtered stream, independent of sync. DSD keeps a
     * sorted 24-symbol window and takes trimmed percentiles (3rd-5th of 24) into a moving average; this is the
     * O(1) equivalent - an EWMA of the centre and of the mean absolute deviation about it. For 4FSK with
     * equiprobable +-1 and +-3, E|x - centre| = 2 units, so one symbol unit is lvl_dev / 2. Having these before
     * any sync arrives is what lets a capture be sliced when the sync fit is unavailable (DMR bursts B-F carry
     * no sync at all) instead of re-using a stale gain and DC from up to 360 ms earlier.                      */
    float lvl_dc, lvl_dev;
};

static inline void dv_front_init(struct dv_front *f, int rate)
{
    uint8_t *p = (uint8_t *)f; for (unsigned i = 0; i < sizeof *f; i++) p[i] = 0;
    f->rate = rate == 8000 ? 8000 : 24000;
}
/* push one 24 kHz sample; runs both FIRs */
static inline void dv__front24(struct dv_front *f, float v)
{
    f->x[f->xp] = v;
    float a = 0, b = 0;
    int p = f->xp;
    for (int i = 0; i < DV_N48; i++) a += dv_rrc4800[i] * f->x[(p - i) & 127];
    for (int i = 0; i < DV_N24; i++) b += dv_rrc2400[i] * f->x[(p - i) & 127];
    f->xp = (f->xp + 1) & 127;
    f->r48[f->n & DV_RMASK] = a;
    f->r24[(f->n - (DV_DELAY24 - DV_DELAY48)) & DV_RMASK] = b;   /* align both families to the same delay        */
    f->n++;
    float av = v < 0 ? -v : v; f->lev += (av - f->lev) * 0.0005f;
    /* R3: track the MATCHED-FILTERED stream (a), not the raw input - that is what the correlator and the
     * slicer see. 0.0008 is about 1250 samples at 24 kHz = 52 ms = 250 symbols, the same order as DSD's
     * 24-symbol window behind its moving average. */
    f->lvl_dc += (a - f->lvl_dc) * 0.0008f;
    float dd = a - f->lvl_dc; if (dd < 0) dd = -dd;
    f->lvl_dev += (dd - f->lvl_dev) * 0.0008f;
}
/* one input sample (at f->rate) -> 1 (24 kHz) or 3 (8 kHz, interpolated) 24 kHz samples in out[];
 * the caller pushes each through dv_front_step() and runs the receivers after every one */
static inline int dv_front_input(struct dv_front *f, int16_t s, float *out)
{
    float v = (float)s;
    if (f->rate == 24000) { out[0] = v; return 1; }
    f->x8[f->x8p] = v; f->x8p = (f->x8p + 1) & 15;
    for (int ph = 0; ph < 3; ph++) {                               /* polyphase: tap index ph + 3 k               */
        float a = 0;
        for (int k = 0; k < 16; k++) a += dv_interp3[ph + 3 * k] * f->x8[(f->x8p - 1 - k) & 15];
        out[ph] = a;
    }
    return 3;
}
static inline void dv_front_step(struct dv_front *f, float v) { dv__front24(f, v); }
/* the 24 kHz filtered sample at fractional absolute time t (linear interpolation) */
static inline float dv_ring_at(const float *ring, double t)
{
    long i = (long)t; if ((double)i > t) i--;
    float fr = (float)(t - (double)i);
    return ring[i & DV_RMASK] * (1.f - fr) + ring[(i + 1) & DV_RMASK] * fr;
}
/* delay from input to the filtered rings, in 24 kHz samples (filter + interpolator) */
static inline int dv_front_delay(const struct dv_front *f) { return DV_DELAY48 + (f->rate == 8000 ? 22 : 0); }

/* float division for the hot paths. The C674x has no divider: a/b is a library call (__c6xabi_divf, 23 % of the
 * cycles in the first C674x profile). There, use the reciprocal estimate and two Newton steps (relative error
 * ~1e-7). Everywhere else, a plain division, so host results are unchanged. */
#if defined(__TI_COMPILER_VERSION__) && defined(_TMS320C6740)
static inline float dv_div(float a, float b) { float r = _rcpsp(b); r = r * (2.0f - b * r); r = r * (2.0f - b * r); return a * r; }
#else
static inline float dv_div(float a, float b) { return a / b; }
#endif

/* ---- sync patterns as symbol levels ---- */
struct dv_sync { int L, sps; int8_t p[DV_SYNC_SYM]; float pm, pv; uint32_t sgn; };
/* pm = mean, pv = sum (p - pm)^2.  sgn (R4, m49): the pattern's SIGN BITS, bit (L-1-k) = (p[k] < 0), so that a
 * shift-left register whose LSB is the newest symbol lines up with it directly. This is what lets the hunt reject
 * a sample position with one XOR and one popcount instead of a 24-tap least-squares fit. dv__dstar_sample has
 * used exactly this trick - a per-phase register, hard-sliced against a tracked DC - for the D-STAR detector all
 * along; R4 only generalises it to the 4FSK hunt. */
static inline void dv_sync_init(struct dv_sync *s, uint64_t bits, int nbits, int sps)
{
    static const int8_t lv[4] = { 1, 3, -1, -3 };
    s->L = nbits / 2; s->sps = sps;
    float sum = 0, sq = 0;
    for (int k = 0; k < s->L; k++) { int d = (int)((bits >> (nbits - 2 - 2 * k)) & 3u); s->p[k] = lv[d]; sum += lv[d]; sq += (float)(lv[d] * lv[d]); }
    s->pm = sum / (float)s->L; s->pv = sq - sum * sum / (float)s->L;
    s->sgn = 0;
    for (int k = 0; k < s->L; k++) if (s->p[k] < 0) s->sgn |= 1u << (s->L - 1 - k);
}
#if FV_POCSAG
/* 2-level (NRZ) patterns: one symbol per bit, bit 1 = the negative level, so the sign convention matches the
 * 4FSK families' first soft bit (dv_sym_soft). Used by POCSAG (dv_pocsag.h), whose sync word is 32 bits at
 * 1200 bit/s. Nothing else about the correlator changes: dv__sync_corr fits x = a p + b whatever p holds, and
 * because a POCSAG sync word is not its own complement the fitted sign of a IS the discriminator's polarity. */
static inline void dv_sync_init_bin(struct dv_sync *s, uint32_t bits, int nbits, int sps)
{
    s->L = nbits; s->sps = sps;
    float sum = 0, sq = 0;
    for (int k = 0; k < s->L; k++) { int b = (int)((bits >> (nbits - 1 - k)) & 1u); s->p[k] = (int8_t)(b ? -1 : 1); sum += s->p[k]; sq += 1.f; }
    s->pm = sum / (float)s->L; s->pv = sq - sum * sum / (float)s->L;
    s->sgn = 0;
    for (int k = 0; k < s->L; k++) if (s->p[k] < 0) s->sgn |= 1u << (s->L - 1 - k);
}
#endif
/* correlation of the sync whose last symbol is at absolute sample t (integer): returns a signed peak proxy
 * cov * |cov| / var_x (scale-free in level, sign = sign of the gain) and the LS gain / DC */
struct dv_corr { float q, a, b, rho2; };
/* sums and fits for one sync position. The hunt needs only rho2 (c = 0): that skips the q / gain / DC divisions */
static inline float dv__sync_corr(const struct dv_sync *s, const float *ring, double t, struct dv_corr *c)
{
    float sx = 0, sxx = 0, sxp = 0, x0;                           /* centred on one sample: no cancellation  */
    long ti = (long)t;
    if ((double)ti == t) {            /* whole-sample time (the hunt): the interpolation is ring[i], skip it (same sums) */
        x0 = ring[ti & DV_RMASK];
        const int8_t *p = s->p; int L = s->L, sps = s->sps; long i = ti - (long)(L - 1) * sps;
        int i0 = (int)(i & DV_RMASK);
        if (i0 + (L - 1) * sps <= DV_RMASK) {           /* the window does not wrap: plain strided loads           */
            const float *q = ring + i0;
            for (int k = 0; k < L; k++) {
                float x = q[k * sps] - x0;
                sx += x; sxx += x * x; sxp += x * (float)p[k];
            }
        } else
            for (int k = 0; k < L; k++, i += sps) {
                float x = ring[i & DV_RMASK] - x0;
                sx += x; sxx += x * x; sxp += x * (float)p[k];
            }
    } else {
        x0 = dv_ring_at(ring, t);
        for (int k = 0; k < s->L; k++) {
            float x = dv_ring_at(ring, t - (double)((s->L - 1 - k) * s->sps)) - x0;
            sx += x; sxx += x * x; sxp += x * (float)s->p[k];
        }
    }
    float L = (float)s->L, cov = sxp - sx * s->pm, vx = sxx - dv_div(sx * sx, L);
    if (vx < 1e-6f) vx = 1e-6f;
    float rho2 = dv_div(cov * cov, vx * s->pv);
    if (!c) return rho2;
    c->q = dv_div(cov * (cov < 0 ? -cov : cov), vx);
    c->rho2 = rho2;
    c->a = dv_div(cov, s->pv);
    c->b = dv_div(sx - c->a * s->pm * L, L) + x0;
    return rho2;
}
static inline void dv_sync_corr(const struct dv_sync *s, const float *ring, double t, struct dv_corr *c) { dv__sync_corr(s, ring, t, c); }
static inline float dv_sync_rho2(const struct dv_sync *s, const float *ring, double t) { return dv__sync_corr(s, ring, t, 0); }
/* hard symbol errors of the sync at t with gain a, dc b */
static inline int dv_sync_errs(const struct dv_sync *s, const float *ring, double t, float a, float b)
{
    int e = 0;
    for (int k = 0; k < s->L; k++) {
        float v = dv_div(dv_ring_at(ring, t - (double)((s->L - 1 - k) * s->sps)) - b, a);
        int d = v >= 2 ? 3 : v >= 0 ? 1 : v >= -2 ? -1 : -3;
        e += d != s->p[k];
    }
    return e;
}
#if FV_POCSAG
/* hard bit errors of a 2-level sync at t: only the sign of (x - b) a matters, so no division at all */
static inline int dv_sync_errs_bin(const struct dv_sync *s, const float *ring, double t, float a, float b)
{
    int e = 0;
    for (int k = 0; k < s->L; k++) {
        float v = (dv_ring_at(ring, t - (double)((s->L - 1 - k) * s->sps)) - b) * a;
        e += (v < 0) != (s->p[k] < 0);
    }
    return e;
}
#endif
/* symbol value -> soft bits (> 0 means 1): first bit = sign (1 for negative levels), second = outer (1 for +-3) */
static inline void dv_sym_soft(float v, float *s0, float *s1)
{                                                  /* clipped: FM clicks must not look like very sure bits         */
    float a = -v, b = (v < 0 ? -v : v) - 2.f;
    *s0 = a > 2.f ? 2.f : a < -2.f ? -2.f : a;
    *s1 = b > 1.5f ? 1.5f : b < -1.5f ? -1.5f : b;
}
#endif
