/* cw_key.h - the DSP half of CW transmit: turn a schedule of key-up and key-down elements into modulation,
 * one converter block at a time. No text, no Morse table, no timing policy - src/fv_morse.h turns the
 * operator's message into elements on the ARM, and the ARM streams them here.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 *
 * WHY THE MODULATION AND NOT THE PTT. Measured on the air 2026-12-13 (docs/cw/, src/fv_engine.h:468): the
 * carrier is at half amplitude 40 ms after PTT and full at 100 ms, and deviation stays at an unmodulated
 * 20-25 Hz until 400 ms. A 20 WPM dit is 60 ms. **Per-element PTT cannot work on this radio** and no amount
 * of care in software changes that. So the transmitter is held on and the MODULATION is keyed, which is what
 * every published build that works does, and reaches 10-35 WPM.
 *
 * WHERE THE MODULATION COMES FROM. fv_hook_conv already owns entry 7 of the audio table - AXR1 slot 1, the
 * two-point modulator - for every Frank transmission, and Menu 655's transmit frequency trim already proves
 * that a DC term there shifts the carrier by a known number of hertz (docs/TRIM.md, measured and shipped).
 * CW transmit is that same DC term switched on a schedule. There is no new path, no new buffer and no new
 * calibration: the trim's hertz-per-unit is the keyer's hertz-per-unit.
 *
 * TWO MODES, because they are for different listeners:
 *   CW_KEY_SHIFT  the carrier sits CW_KEY_SHIFT hertz high during a mark and nominal during a space. A
 *                 receiver in CW or SSB hears real CW. An FM receiver hears almost nothing. This is "CW on
 *                 FM" and it is the cheap one: a DC term, no oscillator.
 *   CW_KEY_TONE   an audio tone into the modulator during a mark, so an FM receiver hears beeps. MCW, F2A.
 *                 The oscillator is a resonator recurrence - one multiply a sample - seeded at every mark,
 *                 so its amplitude cannot drift, and its coefficient is 2cos(w), the SAME number the receive
 *                 side's Goertzel uses, out of the same table the ARM already carries (tools/cwcoef.py).
 *
 * THE SCHEDULE is a ring of 16 elements written by the ARM and read here. An element is one uint16: bit 15
 * is the key state and bits 0-14 are its length in converter blocks of 0.5 ms, so up to 8.1 seconds - long
 * enough for a word gap at 5 WPM, which a byte would not be. Sixteen elements is about two characters at
 * 20 WPM; the ARM refills on its own timer and an empty ring simply keys up nothing, which is the right
 * failure: a transmitter that runs out of message sends silence, not noise.
 */
#ifndef CW_KEY_H
#define CW_KEY_H

#include <stdint.h>

#define CW_KEY_RING   16                  /* elements the DSP holds; about two characters at 20 WPM */
#define CW_KEY_OFF    0
#define CW_KEY_SHIFT  1                   /* two-level carrier shift: real CW to a CW or SSB receiver */
#define CW_KEY_TONE   2                   /* an audio tone: MCW, F2A, beeps to an FM receiver */

struct cw_key {
    uint16_t ring[CW_KEY_RING];           /* bit 15 = key state, bits 0-14 = blocks */
    uint32_t wr, rd;                      /* the ARM's write cursor and ours */
    uint32_t left;                        /* blocks remaining in the element being played */
    uint8_t  state;                       /* the key state being played */
    uint8_t  mode;                        /* CW_KEY_OFF / _SHIFT / _TONE */
    uint32_t dropped;                     /* elements the ARM wrote over before we played them */
    uint32_t starved;                     /* blocks played with an empty ring: the ARM fell behind */
    float    level;                       /* the mark's modulation value, in the trim's own units */
    float    seed;                        /* amplitude * sin(w): the tone resonator's first sample */
    float    k, s1, s2;                   /* the tone resonator: s0 = k*s1 - s2, k = 2cos(w) */
};

/* `level` is the mark's modulation value for CW_KEY_SHIFT, and the tone's peak for CW_KEY_TONE. `two_cos_w`
 * and `amp_sin_w` are 2cos(w) and amplitude*sin(w) for the tone; the ARM has both in tools/cwcoef.py's table
 * already, because they are the same two numbers the receive side's centre Goertzel bin uses. */
static inline void cw_key_init(struct cw_key *k, int mode, float level, float two_cos_w, float amp_sin_w)
{
    int i;
    for (i = 0; i < CW_KEY_RING; i++) k->ring[i] = 0;
    k->wr = k->rd = 0;
    k->left = 0;
    k->state = 0;
    k->mode = (uint8_t)mode;
    k->dropped = k->starved = 0;
    k->level = level;
    k->seed = amp_sin_w;
    k->k = two_cos_w;
    k->s1 = k->s2 = 0.0f;
}

/* The ARM appends one element. Returns 0 if the ring was full, in which case nothing is written and the
 * caller must come back - silently overwriting an element the DSP has not played would corrupt the timing
 * of a transmission already on the air. */
static inline int cw_key_push(struct cw_key *k, int mark, uint32_t blocks)
{
    if (k->wr - k->rd >= CW_KEY_RING) { k->dropped++; return 0; }
    if (blocks > 0x7FFFu) blocks = 0x7FFFu;
    k->ring[k->wr % CW_KEY_RING] = (uint16_t)((mark ? 0x8000u : 0u) | blocks);
    k->wr++;
    return 1;
}

static inline uint32_t cw_key_room(const struct cw_key *k) { return CW_KEY_RING - (k->wr - k->rd); }
static inline int cw_key_busy(const struct cw_key *k) { return k->left != 0 || k->wr != k->rd; }

/* Play one converter block: fill `out[0..n-1]` with the modulation this block should carry. The caller adds
 * nothing and subtracts nothing - during a CW transmission this IS the modulation. */
static inline void cw_key_block(struct cw_key *k, float *out, int n)
{
    int i;
    if (k->left == 0) {
        if (k->wr != k->rd) {
            uint16_t e = k->ring[k->rd % CW_KEY_RING];
            k->rd++;
            k->state = (uint8_t)((e & 0x8000u) ? 1 : 0);
            k->left = e & 0x7FFFu;
            if (k->state && k->mode == CW_KEY_TONE) {
                    /* A*sin(m*w) satisfies the recurrence, so seeding the two previous samples with
                     * A*sin(0) and A*sin(w) makes the next output A*sin(2w) and every one after it exact.
                     * Re-seeding at every mark is also why the resonator's amplitude cannot drift over a
                     * long transmission, which is the usual objection to generating a tone this way. */
                    k->s2 = 0.0f;
                    k->s1 = k->seed;
                }
        } else {
            k->state = 0;
            k->starved++;
        }
    }
    if (k->left) k->left--;
    if (!k->state || k->mode == CW_KEY_OFF) {
        for (i = 0; i < n; i++) out[i] = 0.0f;
        return;
    }
    if (k->mode == CW_KEY_SHIFT) {
        for (i = 0; i < n; i++) out[i] = k->level;
        return;
    }
    for (i = 0; i < n; i++) {                        /* CW_KEY_TONE: one multiply a sample */
        float s0 = k->k * k->s1 - k->s2;
        k->s2 = k->s1;
        k->s1 = s0;
        out[i] = s0;
    }
}

#endif /* CW_KEY_H */
