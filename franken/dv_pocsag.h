/* dv_pocsag.h - POCSAG (CCIR Radiopaging Code No. 1) receive frame layer: batch framing, the 32-bit codeword, BCH
 * (31,21) with 2-bit error correction and the 32nd even-parity bit, address / message / idle classification, RIC
 * reconstruction from the frame slot, and per-RIC message assembly in both standard formats (numeric 4-bit BCD,
 * alphanumeric 7-bit IA5). Receive only - nothing here transmits, and POCSAG is not in dv_tx.h.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * Specification: ITU-R M.584-2 (1997) annex 1, "Radio-paging code No. 1". Every constant below cites its clause:
 *   1.1   preamble: reversals 1010..., at least 576 bits (a batch plus a codeword)   -> POCSAG_PREAMBLE_BITS
 *   1.2   batch = 1 synchronisation codeword + 8 frames x 2 codewords = 17 x 32 bits -> POCSAG_BATCH_*
 *         a pager's frame is the 3 LSBs of its 21-bit identity; address codewords appear only in that frame
 *   1.3   codewords are 32 bits, most significant bit first
 *   1.3.1 table 1, synchronisation codeword, bit by bit                              -> POCSAG_SYNC 0x7CD215D8
 *   1.3.2 address codeword: bit 1 flag = 0, bits 2-19 = the 18 MSBs of the identity, bits 20-21 function
 *   1.3.3 message codeword: bit 1 flag = 1, bits 2-21 = 20 message bits, concatenated across codewords
 *   1.3.4 table 2, idle codeword, bit by bit                                         -> POCSAG_IDLE 0x7A89C197
 *   1.4   BCH (31,21): info = coefficients of x^30..x^10, remainder mod
 *         g(x) = x^10 + x^9 + x^8 + x^6 + x^5 + x^3 + 1 = the check bits x^9..x^0     -> POCSAG_GEN 0x769
 *         plus bit 32, an even parity check over the whole codeword
 *   2.1   table 3, numeric-only set, 4 bits per character, bit No. 1 first (LSB first), 5 per codeword,
 *         address function bits 00; last codeword padded with spaces                 -> pocsag_numtab
 *   2.2   alphanumeric: IA5, 7 bits per character, bit No. 1 first, the message cut into contiguous 20-bit
 *         blocks so a character may straddle codewords; function bits 11; padded with non-printing characters
 *   2.5.1 a message ends at the next address or idle codeword, or at two successive indecipherable codewords
 * Modulation (not in M.584; Wikipedia "POCSAG", CCIR RPC No. 1): 2-FSK, NRZ, +-4.5 kHz (wideband) or +-2.5 kHz
 * (narrowband), the HIGH frequency a binary 0 and the LOW frequency a binary 1. The receiver does not rely on
 * that sense: the synchronisation codeword is not its own complement, so the least-squares sync fit in dv_rx.h
 * recovers the discriminator's polarity on every batch (unlike DMR, see dv_rx.h pol_fixed).
 *
 * COST (the DSP is nearly full - docs/POCSAG.md section 7 has the working). POCSAG adds NO filter: it samples the
 * 2400 Bd root-raised-cosine ring (dv_fsk.h r24) at 20 samples a symbol, because a 1200 bit/s NRZ signal fits
 * inside that filter's passband. What it does add, per 24 kHz sample, is one 64-bit shift register push and one
 * XOR-and-popcount gate; the 32-symbol correlation runs on the 0.6 % of sample positions the gate lets through
 * (measured on the off-air fixture), and the codeword decode runs once per 640 samples. Counted by hand on the
 * C674x that is about 75 cycles a sample, ~0.9 k cycles per 0.5 ms block per band, so a few per cent on top of
 * the ~56 k the existing two-band 4800 sym/s front end costs. The host A/B is +7.4 % of the whole receive chain
 * (379 -> 407 ns a sample, five receivers to six). NEITHER IS A C674x MEASUREMENT: CLAUDE.md rule 4 says the
 * number for a DSP commit comes from dsp/build.sh, and this work was not allowed to run it.
 * The receiver is OFF in dv_rx_init (dv_rx.h enabled = 31); turning it on is one bit.
 *
 * Header-only, no libc, no malloc. Bits are one per byte (0/1), most significant first, as everywhere in franken/.
 */
#ifndef DV_POCSAG_H
#define DV_POCSAG_H
#include "dv_fec.h"

#define POCSAG_SYNC          0x7CD215D8u   /* 1.3.1 table 1                                                      */
#define POCSAG_IDLE          0x7A89C197u   /* 1.3.4 table 2                                                      */
#define POCSAG_GEN           0x769u        /* 1.4, x^10+x^9+x^8+x^6+x^5+x^3+1                                    */
#define POCSAG_CW_BITS       32
#define POCSAG_BATCH_CW      17            /* 1.2: the sync codeword and 16 more                                 */
#define POCSAG_BATCH_FRAMES  8
#define POCSAG_BATCH_BITS    (POCSAG_BATCH_CW * POCSAG_CW_BITS)   /* 544                                         */
#define POCSAG_PREAMBLE_BITS 576           /* 1.1                                                                */
#define POCSAG_TEXT_MAX      128           /* characters kept per message (1.3.3 puts no limit on the length)     */

/* ---- BCH (31,21) over the 31 high bits. Bit p of w31 is the coefficient of x^p, so p = 30 is codeword bit 1
 * (the flag) and p = 0 is codeword bit 31 (the last check bit); codeword bit 32 is the parity bit, kept apart. */
static inline uint32_t pocsag_bch_syn(uint32_t w31)
{
    uint32_t r = w31 & 0x7FFFFFFFu;
    for (int i = 30; i >= 10; i--) if (r & (1u << i)) r ^= POCSAG_GEN << (i - 10);
    return r & 0x3FFu;
}
/* syndrome of a single error at bit p, x^p mod g(x). Built once (dv_rx_init); syn[0] = 1, so a set table is its
 * own "already done" marker - the same idiom as dv_golay24_init(). */
static uint16_t pocsag_syn[31];
static inline void pocsag_init(void)
{
    if (pocsag_syn[0]) return;
    for (int p = 0; p < 31; p++) pocsag_syn[p] = (uint16_t)pocsag_bch_syn(1u << p);
}
/* 21 information bits (MSB first, i.e. bit 1 of the codeword in bit 20) -> the whole 32-bit codeword */
static inline uint32_t pocsag_cw_enc(uint32_t info21)
{
    uint32_t w31 = (info21 & 0x1FFFFFu) << 10;
    w31 |= pocsag_bch_syn(w31);
    return (w31 << 1) | (uint32_t)dv_parity32(w31);
}
/* Correct *cw in place. maxfix is 1 or 2 (the code's distance is 5 over the 31 bits, 6 with the parity bit, so 2
 * is the whole correcting power of the standard's own "2 bit error corrector", M.584-2 annex 2 1.4.1). Returns the
 * number of bits corrected, or -1 if the word is further than maxfix from every codeword. Decoding is by syndrome:
 * zero means clean, a match against one of the 31 single-bit syndromes means one error, and a match against a pair
 * means two - 465 XOR-and-compare steps in the worst case, which only a word that is actually damaged ever pays.
 * The parity bit is handled last, because an odd-weight word after a successful BCH correction means one further
 * error and the parity bit is the only place left for it to be; three errors are rejected rather than guessed at. */
static inline int pocsag_cw_fix(uint32_t *cw, int maxfix)
{
    uint32_t w = *cw, w31 = w >> 1, s = pocsag_bch_syn(w31);
    int e = 0;
    if (s) {
        int found = 0;
        for (int p = 0; p < 31; p++) if (pocsag_syn[p] == s) { w31 ^= 1u << p; e = 1; found = 1; break; }
        if (!found && maxfix >= 2)
            for (int p = 0; p < 31 && !found; p++)
                for (int q = p + 1; q < 31; q++)
                    if ((uint32_t)(pocsag_syn[p] ^ pocsag_syn[q]) == s) { w31 ^= (1u << p) | (1u << q); e = 2; found = 1; break; }
        if (!found) return -1;
    }
    w = (w31 << 1) | (w & 1u);
    if (dv_parity32(w)) { if (e >= maxfix) return -1; w ^= 1u; e++; }
    *cw = w;
    return e;
}

/* ---- codeword classification (1.3.2 / 1.3.3 / 1.3.4) */
enum { POCSAG_CW_ADDR = 0, POCSAG_CW_MSG = 1, POCSAG_CW_IDLE = 2 };
struct pocsag_cw { int kind, func; uint32_t addr18, msg20; };
static inline void pocsag_cw_parse(uint32_t cw, struct pocsag_cw *c)
{
    c->addr18 = (cw >> 13) & 0x3FFFFu; c->func = (int)((cw >> 11) & 3u); c->msg20 = (cw >> 11) & 0xFFFFFu;
    c->kind = cw == POCSAG_IDLE ? POCSAG_CW_IDLE : (cw & 0x80000000u) ? POCSAG_CW_MSG : POCSAG_CW_ADDR;
}
/* 1.2: the 18 bits on the air are the identity's MSBs; its 3 LSBs are the frame the codeword arrived in */
static inline uint32_t pocsag_ric(uint32_t addr18, int frame) { return (addr18 << 3) | (uint32_t)(frame & 7); }

/* ---- message assembly. 2.1 / 2.2: the format follows from the address codeword's function bits. Only 00
 * (numeric) and 11 (alphanumeric) are defined; 01 and 10 are tone-only in practice and carry no standard text
 * format, so a message under them is assembled as alphanumeric and flagged (fmt_guess) rather than dropped. */
enum { POCSAG_FMT_NUMERIC = 0, POCSAG_FMT_ALPHA = 1 };
static const char pocsag_numtab[17] = "0123456789*U -][";
/* 2.1 table 3, in the table's own order (bit 4 bit 3 bit 2 bit 1). Index 10 is "Spare" - the standard defines no
 * glyph for it and '*' is this decoder's choice, not a specification value. 14 and 15 are the closing and opening
 * brackets: the published table draws them as box-border EQ fields, hence ']' then '['. */

struct pocsag_msg {
    int active, fmt, fmt_guess, func;
    uint32_t ric;
    uint32_t acc; int nacc;        /* character accumulator; bit No. 1 of a character arrives first (2.1 / 2.2)   */
    int nch, ncw, bad, trunc, keep;/* characters seen / codewords used / consecutive bad / text[] overflowed /
                                    * length after trailing fill is trimmed                                      */
    char text[POCSAG_TEXT_MAX + 1];
};
static inline void pocsag_msg_clear(struct pocsag_msg *m) { dv_zero(m, (int)sizeof *m); }
static inline void pocsag_msg_begin(struct pocsag_msg *m, uint32_t ric, int func)
{
    pocsag_msg_clear(m);
    m->active = 1; m->ric = ric; m->func = func;
    m->fmt = func == 0 ? POCSAG_FMT_NUMERIC : POCSAG_FMT_ALPHA;
    m->fmt_guess = func != 0 && func != 3;
}
static inline void pocsag__putc(struct pocsag_msg *m, char ch, int printable)
{
    if (m->nch < POCSAG_TEXT_MAX) { m->text[m->nch] = ch; if (printable) m->keep = m->nch + 1; }
    else m->trunc = 1;
    m->nch++;
}
/* one message codeword's 20 payload bits (1.3.3), bit 2 of the codeword first */
static inline void pocsag_msg_bits(struct pocsag_msg *m, uint32_t msg20)
{
    if (!m->active) return;
    m->ncw++; m->bad = 0;
    int w = m->fmt == POCSAG_FMT_NUMERIC ? 4 : 7;
    for (int i = 19; i >= 0; i--) {
        m->acc |= ((msg20 >> i) & 1u) << m->nacc;          /* bit No. 1 first = least significant first           */
        if (++m->nacc < w) continue;
        uint32_t v = m->acc; m->acc = 0; m->nacc = 0;
        if (w == 4) pocsag__putc(m, pocsag_numtab[v], v != 12);        /* 2.1: trailing spaces are the pad        */
        else pocsag__putc(m, (v >= 0x20 && v < 0x7F) ? (char)v : '.', v >= 0x20 && v < 0x7F);
    }
}
/* 2.5.1: two successive indecipherable information codewords end the message. Returns 1 when that has happened. */
static inline int pocsag_msg_bad(struct pocsag_msg *m) { return m->active && ++m->bad >= 2; }
/* trim the pad (2.1 spaces, 2.2 non-printing characters) and terminate */
static inline void pocsag_msg_end(struct pocsag_msg *m)
{
    int n = m->keep < m->nch ? m->keep : m->nch;
    if (n > POCSAG_TEXT_MAX) n = POCSAG_TEXT_MAX;
    m->text[n] = 0; m->active = 0;
}
#endif
