/* dv_nxdn.h - NXDN (4800 bit/s, 2400 symbols/s) RTCH / RDCH frame layer: FSW, scrambler, LICH, SACCH (CRC-6,
 * K = 5 rate 1/2 code, puncturing, interleave depth 5), FACCH1 (CRC-12, depth 9), voice channel (4 x 72 bits), layer-3
 * VCALL / TX_REL fields. Receive parsing and transmit building. One frame = 384 bits = 192 symbols (80 ms).
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * Algorithm sources: NXDN TS 1-A Ver. 1.3 (Common Air Interface): 4.4.2 RTCH / RDCH frame formats, 4.4.4 frame sync
 * word, 4.5.2.1 SACCH and 4.5.2.2 FACCH1 coding (CRC polynomials, tail, G1 = 1 + D^3 + D^4, G2 = 1 + D + D^2 + D^4,
 * puncturing matrices, interleave figures 4.5-11 / 4.5-12), 4.5.3 LICH (figure 4.5-7: parity over the 4 MSBs,
 * bit 1 -> dibit 11, 0 -> 01), 4.5.5 CRC (register preset to all ones), 4.6 scrambler (X^9 + X^4 + 1, preset
 * 0 1 1 1 0 0 1 0 0, per-symbol sign inversion); 6.3 SR / SACCH superframe, 6.4 VCALL / TX_REL message formats.
 * Header-only, no libc.
 */
#ifndef DV_NXDN_H
#define DV_NXDN_H
#include "dv_fec.h"

#define NXDN_FRAME_BITS 384
#define NXDN_FSW        0xCDF59u              /* 20 bits                                                        */
#define NXDN_G1 0x19
#define NXDN_G2 0x17

/* scrambler: PN9 x^9 + x^4 + 1, preset 0x0E4 (S8..S0); output bit inverts the symbol sign = the dibit's first bit */
static inline void nxdn_scramble(uint8_t *frame)
{
    uint32_t s = 0x0E4u;
    for (int i = 20; i < NXDN_FRAME_BITS; i += 2) {
        uint32_t out = s & 1u;
        frame[i] ^= (uint8_t)out;
        uint32_t fb = (s ^ (s >> 4)) & 1u;
        s = (s >> 1) | (fb << 8);
    }
}

/* ---- LICH: RFCT(2) FCT(2) option(2) direction(1) + even parity over the 4 MSBs; each bit -> dibit (b, 1) ----
 * Field values are NXDN TS 1-A Ver. 1.3 table 5.2-1 ("Configuration of LICH"), and the legal combinations a
 * subscriber unit may transmit are its table 5.2-2 ("LICH Settings"). Named here because every one of them was a
 * bare integer at the call site, and two of those integers were wrong for four weeks (docs/HEADERS.md section 5). */
#define NXDN_RFCT_RCCH   0        /* RF Control Channel  - trunked                                              */
#define NXDN_RFCT_RTCH   1        /* RF Traffic Channel  - trunked (4.2.1.2)                                    */
#define NXDN_RFCT_RDCH   2        /* RF Direct Channel   - CONVENTIONAL system (4.2.1, 4.3.1.3): what we are    */
#define NXDN_RFCT_RTCH_C 3        /* composite control channel                                                  */
#define NXDN_USC_SACCH_NS   0     /* SACCH, non-superframe structure: one frame, start and end of transmission  */
#define NXDN_USC_UDCH       1
#define NXDN_USC_SACCH_SS   2     /* SACCH, superframe structure: the four-frame unit carrying a voice call     */
#define NXDN_USC_SACCH_IDLE 3     /* superframe / idle: "not mandatory to receive from the next to SACCH"       */
#define NXDN_STEAL_FACCH1_BOTH 0  /* both halves are FACCH1                                                     */
#define NXDN_STEAL_FACCH1_1ST  1  /* the FIRST half's 2 VCHs are FACCH1  (table 5.2-1, steal flag 0 1)          */
#define NXDN_STEAL_FACCH1_2ND  2  /* the SECOND half's 2 VCHs are FACCH1 (table 5.2-1, steal flag 1 0)          */
#define NXDN_STEAL_NONE        3  /* no steal: VCH only                                                         */
#define NXDN_DIR_INBOUND  0
#define NXDN_DIR_OUTBOUND 1
/* SR structure field, 2 bits at the head of every SACCH (6.3.1 table 6.3-2 "Structure Field on RTCH/RDCH") */
#define NXDN_SR_SINGLE 0          /* 4/4 SACCH (last) **or a single, non-superframe SACCH**                     */
#define NXDN_SR_4_4    0
#define NXDN_SR_3_4    1
#define NXDN_SR_2_4    2
#define NXDN_SR_1_4    3          /* 1/4 SACCH (head of the superframe)                                         */
struct nxdn_lich { int rfct, fct, option, dir; };
static inline int nxdn_lich_get(const uint8_t *frame, struct nxdn_lich *l)   /* descrambled frame; 0 ok, -1 parity */
{
    uint32_t v = 0;
    for (int i = 0; i < 8; i++) v = (v << 1) | frame[20 + 2 * i];
    l->rfct = (int)(v >> 6) & 3; l->fct = (int)(v >> 4) & 3; l->option = (int)(v >> 2) & 3; l->dir = (int)(v >> 1) & 1;
    int p = dv_parity32(v >> 4);
    return p == (int)(v & 1u) ? 0 : -1;
}
static inline void nxdn_lich_put(uint8_t *frame, const struct nxdn_lich *l)
{
    uint32_t v = (uint32_t)((l->rfct & 3) << 6 | (l->fct & 3) << 4 | (l->option & 3) << 2 | (l->dir & 1) << 1);
    v |= (uint32_t)dv_parity32(v >> 4);
    for (int i = 0; i < 8; i++) { frame[20 + 2 * i] = (uint8_t)((v >> (7 - i)) & 1u); frame[21 + 2 * i] = 1; }
}

/* ---- punctured, interleaved convolutional channels ----
 * SACCH: 26 info + CRC-6 + 4 tail = 36 -> 72 -> puncture (G2 erased at steps 3, 6 of 6) -> 60 -> 5 x 12 interleave
 * FACCH1: 80 info + CRC-12 + 4 tail = 96 -> 192 -> puncture (G2 erased every other step) -> 144 -> 9 x 16 interleave */
struct nxdn_cc { int info, crcw, steps, coded, rows, cols, pperiod; uint8_t pmask2; uint32_t crcpoly; };
static const struct nxdn_cc nxdn_sacch_cc  = { 26, 6, 36, 60, 5, 12, 6, 0x1B /* 1 1 0 1 1 0 -> bits 0,1,3,4 */, 0x27 };
static const struct nxdn_cc nxdn_facch1_cc = { 80, 12, 96, 144, 9, 16, 2, 0x02 /* 0 1 */, 0x80F };
static inline int nxdn__keep2(const struct nxdn_cc *c, int step) { return (c->pmask2 >> (step % c->pperiod)) & 1; }

static inline void nxdn_cc_enc(const struct nxdn_cc *c, const uint8_t *info, uint8_t *out)
{
    uint8_t in[100], conv[200], p[160];
    dv_copy(in, info, c->info);
    uint32_t crc = dv_crc_bits(info, c->info, c->crcpoly, c->crcw, 0xFFFFFFFFu);
    dv_bits_put(in + c->info, c->crcw, crc);
    for (int i = c->info + c->crcw; i < c->steps; i++) in[i] = 0;
    dv_conv_enc(in, c->steps, conv, NXDN_G1, NXDN_G2);
    int n = 0;
    for (int i = 0; i < c->steps; i++) { p[n++] = conv[2 * i]; if (nxdn__keep2(c, i)) p[n++] = conv[2 * i + 1]; }
    for (int k = 0; k < c->coded; k++) {                   /* written row-wise (rows x cols), read column-wise */
        int r = k % c->rows, col = k / c->rows;
        out[k] = p[r * c->cols + col];
    }
}
/* soft in: s[k] > 0 = bit 1 (descrambled order of the frame field). Returns 0 = CRC ok, -1 = bad; *metric = Viterbi
 * disagreement (sum of |s| on the wrong side). */
static inline int nxdn_cc_dec(const struct nxdn_cc *c, const float *s, uint8_t *info, float *metric)
{
    float p[160], soft[200]; uint8_t in[100]; struct dv_vit v;
    for (int k = 0; k < c->coded; k++) { int r = k % c->rows, col = k / c->rows; p[r * c->cols + col] = s[k]; }
    int n = 0;
    for (int i = 0; i < c->steps; i++) { soft[2 * i] = p[n++]; soft[2 * i + 1] = nxdn__keep2(c, i) ? p[n++] : 0.f; }
    float m = dv_conv_dec(&v, soft, c->steps, in, NXDN_G1, NXDN_G2);
    if (metric) *metric = m;
    dv_copy(info, in, c->info);
    uint32_t crc = dv_crc_bits(in, c->info, c->crcpoly, c->crcw, 0xFFFFFFFFu);
    return crc == dv_bits_get(in + c->info, c->crcw) ? 0 : -1;
}

/* ---- layer 3: VCALL (message type 0x01) and TX_REL (0x08) fields: type, call type, option, source, destination ---- */
#define NXDN_MT_VCALL  0x01
#define NXDN_MT_TX_REL 0x08
#define NXDN_MT_IDLE   0x10       /* 01 0000, table 6.4-12; one octet (figure 6.4-41), so it fits 18 bits       */
/* octet 0: F1 F2 message type; 1: CC option; 2: call type (3) call option (5); 3-4 source unit; 5-6 destination */
struct nxdn_l3 { int mt, cc_opt, call_type, option; uint32_t src, dst; };
static inline void nxdn_l3_get(const uint8_t *by, struct nxdn_l3 *m)
{
    m->mt = by[0] & 0x3F; m->cc_opt = by[1]; m->call_type = by[2] >> 5; m->option = by[2] & 0x1F;
    m->src = (uint32_t)by[3] << 8 | by[4]; m->dst = (uint32_t)by[5] << 8 | by[6];
}
static inline void nxdn_l3_put(uint8_t *by, int nbytes, const struct nxdn_l3 *m)
{
    for (int i = 0; i < nbytes; i++) by[i] = 0;
    by[0] = (uint8_t)(m->mt & 0x3F); by[1] = (uint8_t)m->cc_opt; by[2] = (uint8_t)((m->call_type & 7) << 5 | (m->option & 0x1F));
    by[3] = (uint8_t)(m->src >> 8); by[4] = (uint8_t)m->src; by[5] = (uint8_t)(m->dst >> 8); by[6] = (uint8_t)m->dst;
}
static inline int nxdn_call_is_group(int call_type) { return call_type == 1; }   /* 1 conference (group), 4 individual */

/* ---- the 26-bit SACCH information field: SR (2-bit structure + 6-bit RAN, 6.3.1 / 6.3.2) then the message ----
 * 6.3.3 "Combining SR and Message": for the SACCH with superframe structure the 72-bit message is divided into
 * four 18-bit data and the SR is added to the head of each 18 bits; **for the SACCH without superframe structure
 * the bit length of the message is substantively 18 bits but not 72 bits** and the SR is added to the head of
 * that 18-bit message. The two cases are therefore different fields, not the same field with a different count,
 * which is the whole of defect NXDN-1 (docs/HEADERS.md section 5). */
static inline void nxdn_sacch_sf(uint8_t *info, int ran, const uint8_t *msg72, int part)   /* part 0 goes first  */
{
    dv_bits_put(info, 2, (uint32_t)(NXDN_SR_1_4 - part));       /* 1/4 head, 2/4, 3/4, 4/4 - table 6.3-2        */
    dv_bits_put(info + 2, 6, (uint32_t)ran);
    dv_copy(info + 8, msg72 + 18 * part, 18);
}
static inline void nxdn_sacch_ns(uint8_t *info, int ran, int mt)
{
    dv_bits_put(info, 2, NXDN_SR_SINGLE);                       /* a single SACCH, not a quarter of anything    */
    dv_bits_put(info + 2, 6, (uint32_t)ran);
    dv_bits_put(info + 8, 8, (uint32_t)(mt & 0x3Fu));           /* octet 0: F1 = F2 = 0 spare, message type      */
    for (int i = 16; i < 26; i++) info[i] = 0;                  /* the rest of the 18: spare = null pattern (9.1)*/
}
#endif
