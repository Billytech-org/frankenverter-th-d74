/* fv_morse.h - the Morse layer: the code table, a text-to-element encoder, and a decoder that estimates the
 * sending speed as it goes. Integer arithmetic only, no libc, no allocation: this is compiled into the ARM
 * patch (which has no floating point helpers linked) as well as into the host tests.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 *
 * WHERE THIS SITS. docs/CW.md section 3: the DSP sees the samples and publishes nothing but edges - a ring of
 * (mark/space, milliseconds) events from a Goertzel on the speaker block. Everything in this file runs on the
 * ARM, where there are 1.09 MB free, because none of it needs a sample.
 *
 * THE TABLE. A Morse character is a path down a binary tree: dit takes the left branch, dah the right. Index 1
 * is the root and a child of index i is 2*i (dit) or 2*i+1 (dah), so a six-element character lands in 64..127
 * and the whole code is a 128-byte string. A blank means "no character at this path" - either an unused path
 * or an accent this firmware does not carry. tests/cw_test.c rebuilds the table from a literal list of
 * patterns and compares, so a typo here fails a test rather than mis-decoding on the air.
 *
 * TIMING. ITU-R M.1677-1 / the PARIS convention: a dah is three dits, the gap inside a character one dit, the
 * gap between characters three dits, the gap between words seven dits, and the word PARIS plus its trailing
 * word gap is 50 dits - so dit_ms = 1200 / WPM exactly.
 *
 * WHY THE SPEED IS ESTIMATED AND NOT A SETTING. A decoder with a speed knob is a decoder nobody uses: real
 * sending wanders, and a hand key wanders a lot. fv_morse_rx keeps a running dit estimate blended from every
 * mark it classifies, clamped to 5-50 WPM, and classifies against that. The cost is that a long run of dahs
 * drags the estimate; the blend is slow enough (7/8) that a character cannot capture it.
 */
#ifndef FV_MORSE_H
#define FV_MORSE_H

#include <stdint.h>

/* Index 1 is the root; child of i is 2*i for a dit and 2*i+1 for a dah. 128 bytes, depth 6. */
#define FV_MORSE_TREE_N 128
static const char fv_morse_tree[FV_MORSE_TREE_N + 1] =
    "  ETIANMSURWDKGOHVF L PJBXCYZQ  54 3   2& +    16=/   ( 7   8 90"
    "            ?_    \"  .    @   '  -        ;! )     ,    :       ";

/* Timing, in dits. */
#define FV_MORSE_DAH      3
#define FV_MORSE_GAP_EL   1
#define FV_MORSE_GAP_CH   3
#define FV_MORSE_GAP_WD   7

/* Speed limits for the estimator. 5 WPM is slower than anyone sends; 50 WPM is faster than this radio's
 * transmit path can key (docs/cw: the carrier is not full until 100 ms after PTT). */
#define FV_MORSE_WPM_MIN  5
#define FV_MORSE_WPM_MAX  50
#define FV_MORSE_DIT_MAX  (1200 / FV_MORSE_WPM_MIN)   /* 240 ms */
#define FV_MORSE_DIT_MIN  (1200 / FV_MORSE_WPM_MAX)   /*  24 ms */

static inline int fv_morse_dit_ms(int wpm)
{
    if (wpm < FV_MORSE_WPM_MIN) wpm = FV_MORSE_WPM_MIN;
    if (wpm > FV_MORSE_WPM_MAX) wpm = FV_MORSE_WPM_MAX;
    return 1200 / wpm;
}

static inline int fv_morse_wpm(int dit_ms)
{
    if (dit_ms <= 0) return FV_MORSE_WPM_MAX;
    return 1200 / dit_ms;
}

/* ------------------------------------------------------------------ encode */

/* The pattern for one character, into `out` (at least 8 bytes) as '.' and '-', NUL terminated. Returns the
 * number of elements, or 0 if the character is not in the table. Case is folded; a space is not a character
 * and returns 0, because a word gap is the caller's business and not an element. */
static inline int fv_morse_pattern(int ch, char *out)
{
    int i, k, n, idx = -1;
    if (ch >= 'a' && ch <= 'z') ch -= 'a' - 'A';
    for (i = 1; i < FV_MORSE_TREE_N; i++)
        if (fv_morse_tree[i] == (char)ch) { idx = i; break; }
    out[0] = 0;
    if (idx < 1) return 0;
    for (n = 0, i = idx; i > 1; i >>= 1) n++;         /* the depth is the length of the path */
    out[n] = 0;
    for (k = n, i = idx; i > 1; i >>= 1) out[--k] = (char)((i & 1) ? '-' : '.');
    return n;
}

/* One element of a keying schedule: `mark` 1 for key down, 0 for key up, `dits` its length in dits. */
struct fv_morse_el { uint8_t mark; uint8_t dits; };

/* Turn `text` into a schedule. Spaces become word gaps; an unknown character is skipped. Writes at most `max`
 * elements and returns how many it wanted, so a caller can detect truncation. Never emits a leading gap, and
 * never two gaps in a row. */
static inline int fv_morse_encode(const char *text, struct fv_morse_el *out, int max)
{
    int n = 0, first = 1, gap = 0;
    char pat[8];
    const char *p;
#define FV__EL(m, d) do { if (n < max) { out[n].mark = (uint8_t)(m); out[n].dits = (uint8_t)(d); } n++; } while (0)
    for (p = text; *p; p++) {
        if (*p == ' ') {                              /* a run of spaces is still one word gap */
            if (!first) gap = FV_MORSE_GAP_WD;
            continue;
        }
        if (!fv_morse_pattern((unsigned char)*p, pat)) continue;
        if (!first) FV__EL(0, gap ? gap : FV_MORSE_GAP_CH);
        gap = 0;
        first = 0;
        for (int i = 0; pat[i]; i++) {
            if (i) FV__EL(0, FV_MORSE_GAP_EL);
            FV__EL(1, pat[i] == '-' ? FV_MORSE_DAH : 1);
        }
    }
#undef FV__EL
    return n;
}

/* ------------------------------------------------------------------ decode */

#define FV_MORSE_LINE 48                              /* the decoded line the ARM keeps and draws */

struct fv_morse_rx {
    int      dit_ms;                                  /* the running dit estimate; fv_morse_wpm() turns it into WPM */
    int      dah_ms;                                  /* the running dah estimate - see fv__morse_track */
    int      marks;                                   /* marks seen, so acquisition can blend faster than tracking */
    int      idx;                                     /* the tree index of the character being built, 0 = none */
    int      overrun;                                 /* elements that walked off the table: a mis-copy counter */
    uint32_t chars;                                   /* characters emitted, for telemetry */
    uint8_t  pending_space;                           /* a word gap is owed before the next character */
    char     line[FV_MORSE_LINE + 1];
    int      len;
};

#define FV_MORSE_ACQUIRE 8                            /* marks blended at 1/2 before tracking settles to 1/8 */

static inline void fv_morse_rx_init(struct fv_morse_rx *r, int wpm_hint)
{
    int i;
    r->dit_ms = fv_morse_dit_ms(wpm_hint ? wpm_hint : 20);
    r->dah_ms = r->dit_ms * FV_MORSE_DAH;
    r->marks = 0;
    r->idx = 0; r->overrun = 0; r->chars = 0; r->pending_space = 0; r->len = 0;
    for (i = 0; i <= FV_MORSE_LINE; i++) r->line[i] = 0;
}

static inline void fv__morse_put(struct fv_morse_rx *r, char c)
{
    int i;
    if (r->len >= FV_MORSE_LINE) {                    /* scroll: the newest text is the useful text */
        for (i = 1; i < FV_MORSE_LINE; i++) r->line[i - 1] = r->line[i];
        r->len = FV_MORSE_LINE - 1;
    }
    r->line[r->len++] = c;
    r->line[r->len] = 0;
}

/* Close the character being built and append it. A path with no character in the table appends nothing and
 * counts an overrun, because printing a wrong letter is worse than printing none. */
static inline void fv__morse_flush(struct fv_morse_rx *r)
{
    char c;
    if (!r->idx) return;
    c = (r->idx < FV_MORSE_TREE_N) ? fv_morse_tree[r->idx] : ' ';
    r->idx = 0;
    if (c == ' ') { r->overrun++; return; }
    /* A word gap before anything has been decoded is not a space in the text - it is the quiet the receiver
     * was sitting in before the transmission started - so an empty line never starts with one. */
    if (r->pending_space) { if (r->len) fv__morse_put(r, ' '); r->pending_space = 0; }
    fv__morse_put(r, c);
    r->chars++;
}

/* Classify one mark and fold it into the two running estimates.
 *
 * A single dit estimate is not enough. When the hint is far from the sending speed - the decoder is switched on
 * mid-transmission, or the operator before was sending at twice the speed - a threshold at two dits
 * misclassifies everything and the estimate never recovers, because a misclassified dah is divided by three
 * and drags the dit estimate the wrong way. Two estimates, dit and dah, with the boundary halfway between
 * them, recover in one character: a long mark raises the dah estimate without touching the dit one, and the
 * boundary moves with it.
 *
 * The blend is 1/2 for the first FV_MORSE_ACQUIRE marks and 1/8 after, so acquisition is fast and tracking is
 * steady. The estimates are kept at least a factor of two apart, because a transmission of nothing but dahs
 * ("0" is five of them) would otherwise collapse them together and start reading dahs as dits.
 */
static inline int fv__morse_track(struct fv_morse_rx *r, int ms)
{
    int is_dah = ms * 2 >= r->dit_ms + r->dah_ms;     /* the boundary is halfway between the two estimates */
    int w = r->marks < FV_MORSE_ACQUIRE ? 2 : 8;
    r->marks++;
    if (is_dah) r->dah_ms = (r->dah_ms * (w - 1) + ms) / w;
    else        r->dit_ms = (r->dit_ms * (w - 1) + ms) / w;
    /* Keep the pair plausible, and repair the one that was NOT just measured. Repairing the measured one
     * instead is what made a 40 WPM hint unable to follow 12 WPM sending: every long mark raised the dah
     * estimate and the ceiling immediately pulled it back down to three times a dit estimate that nothing
     * was updating. */
    if (is_dah) {
        if (r->dah_ms > r->dit_ms * 6) r->dit_ms = r->dah_ms / FV_MORSE_DAH;
        if (r->dah_ms < r->dit_ms * 2) r->dit_ms = r->dah_ms / FV_MORSE_DAH;
    } else {
        if (r->dah_ms < r->dit_ms * 2 || r->dah_ms > r->dit_ms * 6) r->dah_ms = r->dit_ms * FV_MORSE_DAH;
    }
    if (r->dit_ms < FV_MORSE_DIT_MIN) r->dit_ms = FV_MORSE_DIT_MIN;
    if (r->dit_ms > FV_MORSE_DIT_MAX) r->dit_ms = FV_MORSE_DIT_MAX;
    if (r->dah_ms < r->dit_ms * 2) r->dah_ms = r->dit_ms * FV_MORSE_DAH;
    return is_dah;
}

/* One edge event from the DSP: `mark` 1 for a key-down that has just ended, 0 for a gap that has just ended,
 * `ms` its length. Call in order. A gap longer than a word gap also ends the character. */
static inline void fv_morse_rx_event(struct fv_morse_rx *r, int mark, int ms)
{
    if (ms <= 0) return;
    if (mark) {
        int is_dah = fv__morse_track(r, ms);
        if (r->idx == 0) r->idx = 1;
        if (r->idx < FV_MORSE_TREE_N / 2) r->idx = 2 * r->idx + (is_dah ? 1 : 0);
        else { r->idx = FV_MORSE_TREE_N; r->overrun++; }   /* deeper than the table: poison this character */
    } else {
        if (ms >= r->dit_ms * 5) { fv__morse_flush(r); r->pending_space = 1; }
        else if (ms >= r->dit_ms * 2) fv__morse_flush(r);
        /* shorter than two dits: the gap inside a character, nothing to do */
    }
}

/* No signal for `ms`: close whatever is half built. The ARM calls this from its own timer so a last character
 * appears without waiting for the next transmission. */
static inline void fv_morse_rx_idle(struct fv_morse_rx *r, int ms)
{
    if (ms >= r->dit_ms * 2) fv__morse_flush(r);
    if (ms >= r->dit_ms * 5) r->pending_space = 1;
}

#endif /* FV_MORSE_H */
