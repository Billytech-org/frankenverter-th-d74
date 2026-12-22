/* fv_cwtx.h - the ARM half of CW transmit: hold the operator's message, turn it into elements with
 * src/fv_morse.h, and feed franken/cw_key.h's ring as it drains. Integer only.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 *
 * The same split as receive, for the same reason: the DSP holds sixteen elements because sixteen elements is
 * 32 bytes and FVDDR has 1,272 free; the ARM holds the whole message and all of the Morse, because it has a
 * megabyte. The ring is refilled from a timer, and the DSP keys silence if the ARM ever falls behind -
 * cw_key's `starved` counts it, so "the message had a gap in it" is a number and not a guess.
 *
 * ELEMENT LENGTHS ARE IN CONVERTER BLOCKS, not milliseconds. fv_hook_conv runs every 24 samples at 48 kHz,
 * so a block is exactly 0.5 ms and a dit at W words a minute is 2400/W blocks, rounded down - within half a
 * millisecond at every speed, and exact at 20 WPM. Timing a transmission off a millisecond count
 * would quantise it against a clock that is not the one actually keying the carrier.
 */
#ifndef FV_CWTX_H
#define FV_CWTX_H

#include <stdint.h>
#include "fv_morse.h"

#define FV_CWTX_TEXT 64                               /* the longest message, characters */
#define FV_CWTX_ELS  (FV_CWTX_TEXT * 12)              /* its elements: the longest character is 6 marks and
                                                       * 5 gaps, plus the gap before it - so twelve */
#define FV_CWTX_BLOCK_HZ 2000                         /* converter blocks a second: 48000 / 24 */

struct fv_cwtx {
    struct fv_morse_el el[FV_CWTX_ELS];
    int      n;                                       /* elements in the message */
    int      sent;                                    /* elements already handed to the DSP */
    int      dit_blocks;                              /* a dit, in converter blocks */
    int      wpm;
    uint32_t pushed;                                  /* telemetry */
};

/* A dit in converter blocks: 20 WPM is 120 (60 ms exactly), 13 WPM is 184 (92 ms against a nominal 92.3). */
static inline int fv_cwtx_dit_blocks(int wpm)
{
    if (wpm < FV_MORSE_WPM_MIN) wpm = FV_MORSE_WPM_MIN;
    if (wpm > FV_MORSE_WPM_MAX) wpm = FV_MORSE_WPM_MAX;
    return FV_CWTX_BLOCK_HZ * 60 / (50 * wpm);   /* PARIS: 50 dits a word */
}

/* Load a message. Returns the number of elements, or 0 if the text has nothing sendable in it, or -1 if it
 * needs more elements than the buffer holds (the caller shortens the message rather than sending a truncated
 * one, because a transmission that stops in the middle of a character is worse than one that is refused). */
static inline int fv_cwtx_set(struct fv_cwtx *t, const char *text, int wpm)
{
    int n = fv_morse_encode(text, t->el, FV_CWTX_ELS);
    t->sent = 0;
    t->pushed = 0;
    t->wpm = wpm;
    t->dit_blocks = fv_cwtx_dit_blocks(wpm);
    if (n > FV_CWTX_ELS) { t->n = 0; return -1; }
    t->n = n;
    return n;
}

/* Peek the next element, as a key state and a length in converter blocks. Returns 0 when the message is
 * finished. The caller pushes it to the keyer and calls fv_cwtx_advance only if the push was accepted, so a
 * full ring never loses an element - a transmission already on the air cannot have a hole punched in it. */
static inline int fv_cwtx_next(const struct fv_cwtx *t, int *mark, uint32_t *blocks)
{
    if (t->sent >= t->n) return 0;
    *mark = t->el[t->sent].mark;
    *blocks = (uint32_t)t->el[t->sent].dits * (uint32_t)t->dit_blocks;
    return 1;
}

static inline void fv_cwtx_advance(struct fv_cwtx *t)
{
    if (t->sent < t->n) { t->sent++; t->pushed++; }
}

static inline int fv_cwtx_pending(const struct fv_cwtx *t) { return t->n - t->sent; }

/* How long the loaded message takes to send, in converter blocks - for a progress bar, and for the gate's
 * transmit ceiling, which must not cut a message off halfway. */
static inline uint32_t fv_cwtx_blocks(const struct fv_cwtx *t)
{
    uint32_t total = 0;
    int i;
    for (i = 0; i < t->n; i++) total += (uint32_t)t->el[i].dits * (uint32_t)t->dit_blocks;
    return total;
}

static inline uint32_t fv_cwtx_ms(const struct fv_cwtx *t)
{
    return fv_cwtx_blocks(t) * 1000u / FV_CWTX_BLOCK_HZ;
}

#endif /* FV_CWTX_H */
