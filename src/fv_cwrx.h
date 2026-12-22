/* fv_cwrx.h - the ARM half of the CW decoder: turn the DSP's window levels into key-down and key-up events,
 * and hand them to src/fv_morse.h. Integer only - the ARM patch links no floating point helpers.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 *
 * THE LEVEL. franken/cw_tone.h publishes, once per 4 ms window, the top 16 bits of the IEEE 754 word for
 * that window's power. For a non-negative float those bits are monotone in the value, and the exponent field
 * sits in bits 7-14, so:
 *
 *     a factor of two in power  =  128 counts
 *     a factor of nine          =  log2(9) * 128  =  406 counts
 *
 * which makes every ratio this decoder needs an integer ADDITION. The mantissa's top seven bits sit below
 * the exponent, so the scale is smooth rather than a staircase. Nothing here is a float and nothing here is
 * an absolute level, which matters because the tap is post-volume: turning the volume knob moves the signal
 * and the floor together and the differences do not change.
 *
 * THE DECISION is hysteresis against a noise floor that is only updated while the tone is ABSENT, so a long
 * dah cannot lift the floor over its own signal. The floor is a one-pole average in the same log-ish domain,
 * which makes it a geometric mean - the right average for a noise power, and one shift to compute.
 */
#ifndef FV_CWRX_H
#define FV_CWRX_H

#include <stdint.h>
#include "fv_morse.h"

#ifndef CW_TONE_MS
#define CW_TONE_MS 4                                  /* kept in step with franken/cw_tone.h */
#endif

#define FV_CWRX_OCTAVE   128                          /* counts per factor of two, in the published level */
#define FV_CWRX_ON_DB    406                          /* a factor of nine: log2(9) * 128 - the weak-signal floor */
#define FV_CWRX_HYST     128                          /* a factor of two of hysteresis around the slice */
#define FV_CWRX_PEAK_SH  3                            /* how fast the peak follows a signal that is growing */
#define FV_CWRX_PEAK_DK  7                            /* and how slowly it falls back towards the floor */
#define FV_CWRX_FLOOR_SH 6                            /* the floor's one-pole shift: about a quarter second */
#define FV_CWRX_DEBOUNCE 2                            /* consecutive windows a decision needs - see below */
#define FV_CWRX_PRIME    16                           /* windows before the floor is trusted */
/* THE STUCK-MARK WATCHDOG. Nothing in Morse is this long: a dah at the slowest speed the decoder tracks
 * (FV_MORSE_WPM_MIN) is 3 x 240 = 720 ms, so 2 s of unbroken mark is not a signal, it is a slicer that has
 * latched. MEASURED ON THE RADIO 2026-12-16: band B in CW with the squelch open, the floor primed while the
 * band was quiet, and from then on every window read as key-down - 390 seconds of it, margin +422 dB, one
 * stray 'I' on the screen and no decode ever again. The floor is deliberately updated ONLY while the tone is
 * absent (so a long dah cannot lift it over its own signal), and that is exactly what makes the latch
 * permanent: once everything reads as mark, the floor can never catch up with the noise. */
#define FV_CWRX_STUCK_MS 2000
#define FV_CWRX_STUCK    (FV_CWRX_STUCK_MS / CW_TONE_MS)
#define FV_CWRX_MS_MAX   20000

struct fv_cwrx {
    struct fv_morse_rx morse;
    uint32_t cursor;                                  /* the next window we have not read */
    int32_t  floor;                                   /* the tracked noise floor, in published-level counts */
    int32_t  last;                                    /* the last level seen, for telemetry and a meter */
    int32_t  peak;                                    /* the level a key-down reaches, tracked - see below */
    uint16_t primed;                                  /* windows folded into the floor so far */
    uint8_t  on;                                      /* 1 while the tone is present */
    uint32_t stuck;                                   /* times the watchdog broke a latched mark */
    uint8_t  agree;                                   /* consecutive windows that disagree with `on` */
    uint16_t run;                                     /* windows in the current state */
    uint32_t marks, spaces;                           /* telemetry */
    uint32_t edges;                                   /* marks + spaces; a test or a meter watches this move */
    uint8_t  last_mark;                               /* the state that the last edge ended */
    uint16_t last_ms;                                 /* and how long it had lasted */
};

static inline void fv_cwrx_init(struct fv_cwrx *r, int wpm_hint)
{
    fv_morse_rx_init(&r->morse, wpm_hint);
    r->cursor = 0;
    r->floor = 0;
    r->last = 0;
    r->peak = 0;
    r->primed = 0;
    r->on = 0;
    r->agree = 0;
    r->run = 0;
    r->marks = r->spaces = 0;
    r->edges = 0;
    r->last_mark = 0;
    r->last_ms = 0;
}

/* One window. Call in order, once per published level.
 *
 * TWO WINDOWS, NOT ONE, and this was measured too. The power of filtered noise in one window is exponentially
 * distributed, and the floor tracked in the log domain converges on the GEOMETRIC mean, which for that
 * distribution sits 2.5 dB below the arithmetic one. The upshot is that a single window of pure noise crosses
 * a nine-times threshold about once in a thousand - which at 250 windows a second is a false dit every four
 * seconds, and tests/cwtone_test.c duly produced one 31 windows into a lead-in of nothing but noise.
 * Requiring FV_CWRX_DEBOUNCE consecutive windows squares that probability and costs one window of delay at
 * each edge, which cancels out of every duration because both edges move the same way.
 */
static inline void fv_cwrx_level(struct fv_cwrx *r, int level)
{
    int want = r->on, slice;
    r->last = level;
    if (r->primed < FV_CWRX_PRIME) {                  /* the first windows set the floor, whatever they hold */
        r->floor = r->primed ? r->floor + ((level - r->floor) >> 2) : level;
        r->peak = r->floor;
        r->primed++;
        return;
    }
    /* SLICE HALFWAY BETWEEN THE FLOOR AND THE PEAK, not at a fixed margin above the floor. A fixed margin
     * reads every mark LONG, and measurably so: a key-down envelope takes a few milliseconds to rise, and a
     * threshold 10 dB above the noise is crossed while the envelope is still 50 dB below full on a strong
     * signal - early at the start and late at the end, +12 ms on a 100 ms mark in tests/cwtone_test.c. The
     * geometric midpoint is crossed at the same point on the way up as on the way down, so the bias cancels
     * instead of stretching every element and squeezing every gap. The fixed margin stays as a FLOOR on the
     * slice, for signals too weak to have a useful peak. */
    /* The watchdog, before the slice is computed from a floor that cannot move. Re-prime rather than merely
     * release: the point is to let the floor find the level the band is ACTUALLY at. The bogus mark is
     * discarded without a morse event, so a latch leaves nothing on the screen. */
    if (r->on && r->run > FV_CWRX_STUCK) {
        r->primed = 0;
        r->on = 0;
        r->agree = 0;
        r->run = 0;
        r->stuck++;
        return;
    }
    slice = (r->floor + r->peak) / 2;
    if (slice < r->floor + FV_CWRX_ON_DB) slice = r->floor + FV_CWRX_ON_DB;
    if (r->on) {
        if (level > r->peak) r->peak += (level - r->peak) >> FV_CWRX_PEAK_SH;
        if (level < slice - FV_CWRX_HYST / 2) want = 0;
    } else {
        if (level > slice + FV_CWRX_HYST / 2) want = 1;
        else {
            /* The floor only moves while the tone is absent, so a long dah cannot lift it over its own
             * signal; the peak sags back towards the floor so a signal that has gone away stops setting the
             * slice for the next one. */
            r->floor += (level - r->floor) >> FV_CWRX_FLOOR_SH;
            r->peak -= (r->peak - r->floor) >> FV_CWRX_PEAK_DK;
        }
    }
    if (want != (int)r->on) {
        if (++r->agree < FV_CWRX_DEBOUNCE) { if (r->run < 0xFFFF) r->run++; return; }
        {
            int ms = ((int)r->run - (FV_CWRX_DEBOUNCE - 1)) * CW_TONE_MS;
            if (ms < 0) ms = 0;
            if (ms > FV_CWRX_MS_MAX) ms = FV_CWRX_MS_MAX;
            fv_morse_rx_event(&r->morse, r->on, ms);
            r->last_mark = r->on;
            r->last_ms = (uint16_t)ms;
            r->edges++;
            if (r->on) r->marks++; else r->spaces++;
        }
        r->on = (uint8_t)want;
        r->agree = 0;
        r->run = FV_CWRX_DEBOUNCE - 1;                /* the windows already spent in the new state */
    } else {
        r->agree = 0;
        if (r->run < 0xFFFF) r->run++;
    }
}

/* Nothing has been heard for `windows` windows: close a half-built character so it appears without waiting
 * for the next transmission. Does not disturb the floor. */
static inline void fv_cwrx_idle(struct fv_cwrx *r, int windows)
{
    if (!r->on) fv_morse_rx_idle(&r->morse, windows * CW_TONE_MS);
}

/* The decoded line, and the estimate of how fast it is being sent. */
static inline const char *fv_cwrx_line(const struct fv_cwrx *r) { return r->morse.line; }
static inline int fv_cwrx_wpm(const struct fv_cwrx *r) { return fv_morse_wpm(r->morse.dit_ms); }
/* How far the current level is above the tracked floor, in counts; 128 is a factor of two in power, so
 * dividing by 42 gives decibels. For a signal meter on the screen. */
static inline int fv_cwrx_margin(const struct fv_cwrx *r) { return r->last - r->floor; }
/* How many times the slicer latched and had to be broken out of. Nonzero on a quiet band means the squelch is
 * open and the floor was primed somewhere else; it is the first number to look at when nothing decodes. */
static inline uint32_t fv_cwrx_stuck(const struct fv_cwrx *r) { return r->stuck; }

#endif /* FV_CWRX_H */
