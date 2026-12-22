/* fv_trim.h - the digital transmit frequency trim as the Frank menu edits it: settings v1 bytes +12..+13.
 * The field itself, its range and the way the module applies it are src/fv_pick.h and docs/TRIM.md; this header is
 * only the editor's half - the two states the field can hold, the text the stock text editor shows, and the text it
 * gives back. It is freestanding and has no radio address in it, so tests/trim_test.c compiles it on the host and
 * tests/test_trimmenu.py holds the bytes it writes against tools/frankcfg.py's.
 *
 * Why it is here and not in src/fv_pick.h, which is where the rest of the field lives: fv_pick.h is included by the
 * DSP module, and FVDDR is at 99.74 % with 1,277 bytes left (docs/BUDGET.md, docs/POCSAG.md section 10). An unused
 * `static inline` should cost the module nothing, but "should" is not a measurement and dsp/hook/build.sh is the
 * only thing that can take one. The ARM patch region has 1.07 MB free, so the editor's half sits on the ARM side
 * where the byte cost is not a question. The *rules* are not duplicated: the clamp and the 0xFFFF meaning stay in
 * fvp_trim_decode / FVP_TRIM_UNSET and are called from here.
 *
 * TWO STATES, NOT ONE. 0xFFFF is "never written" and 0x0000 is "the user set it to zero". The module applies no
 * trim for either (fvp_trim_decode maps both to 0), so nothing on the air distinguishes them - but the block does,
 * docs/STATE.md calls the field inert until set, and the screen should not claim a field is set when it is not.
 * Blank field = unset; "0" = an explicit zero. tools/frankcfg.py cannot write the second one: it writes 0xFFFF for
 * a trim of 0 so that a no-trim block stays byte-for-byte what it wrote before the field existed. That is the one
 * place the two writers differ by design, and tests/test_trimmenu.py pins it rather than letting it drift.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#ifndef FV_TRIM_H
#define FV_TRIM_H
#include <stdint.h>
#include "fv_pick.h"

/* the text field's width: "-1500" is the longest value FVP_TRIM_MAX allows */
#define FV_TRIM_FIELD 5

static inline int fv_trim_raw(const uint8_t *v1)
{ return (int16_t)(v1[FVP_V1_TRIM] | (uint16_t)v1[FVP_V1_TRIM + 1] << 8); }

/* has the field ever been written? 0xFFFF is what an older block, a repaired block and frankcfg's "no trim" hold */
static inline int fv_trim_is_set(const uint8_t *v1)
{ return fv_trim_raw(v1) != FVP_TRIM_UNSET; }

/* write the two bytes; the caller seals the block (fv_settings_save -> fvp_v1_seal recomputes +15). set = 0 writes
 * the unset encoding whatever hz says. Byte +14 is not touched: it stays the block's last reserved 0xFF. */
static inline void fv_trim_store(uint8_t *v1, int hz, int set)
{
    unsigned v = (unsigned)(set ? hz : FVP_TRIM_UNSET);
    v1[FVP_V1_TRIM] = (uint8_t)v;
    v1[FVP_V1_TRIM + 1] = (uint8_t)(v >> 8);
}

/* the field as the text editor shows it: FV_TRIM_FIELD characters, space padded, NUL terminated. Unset is a blank
 * field - item 650's own "not set" convention - and an explicit zero is "0". A value outside +-FVP_TRIM_MAX (only
 * reachable from a block written by something else) is shown clamped, because clamped is what the module transmits. */
static inline void fv_trim_format(const uint8_t *v1, char *b)
{
    int i, hz, p = 0, k = 0;
    char t[8];
    for (i = 0; i < FV_TRIM_FIELD; i++) b[i] = ' ';
    b[FV_TRIM_FIELD] = 0;
    if (!fv_trim_is_set(v1)) return;
    hz = fvp_v1_trim(v1);
    if (hz < 0) { b[0] = '-'; hz = -hz; p = 1; }
    if (hz == 0) { b[p] = '0'; return; }
    while (hz && k < 8) { t[k++] = (char)('0' + hz % 10); hz /= 10; }
    for (i = 0; i < k && p + i < FV_TRIM_FIELD; i++) b[p + i] = t[k - 1 - i];
}

/* the field as the user leaves it. Returns 1 with *hz / *set filled in, or 0 for something the field cannot hold,
 * which the caller refuses with a beep and no write. The editor closes blanks up on ENT and skips them anyway.
 *   blank (the editor's Clear, a long press of [A/B])  -> set = 0, no trim
 *   "-" with no digits, a stray character, > +-1500     -> refused
 * Out of range is REFUSED here, not clamped: that matches tools/frankcfg.py's own argument parser, and matches the
 * other Frank text items, which beep 0xA and change nothing. The clamp in fvp_trim_decode is the read side's
 * defence against a block written by other means, not an input rule (docs/TRIM.md section 4). */
static inline int fv_trim_parse(const char *b, int *hz, int *set)
{
    int neg = 0, dig = 0, i, v = 0;
    for (i = 0; i < FV_TRIM_FIELD && b[i]; i++) {
        char c = b[i];
        if (c == ' ') continue;
        if (c == '-') { if (neg || dig) return 0; neg = 1; continue; }
        if (c < '0' || c > '9') return 0;
        v = v * 10 + (c - '0');
        dig++;
        if (v > FVP_TRIM_MAX) return 0;
    }
    if (neg && !dig) return 0;
    *set = dig != 0;
    *hz = dig ? (neg ? -v : v) : 0;
    return 1;
}
#endif
