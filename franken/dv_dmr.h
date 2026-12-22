/* dv_dmr.h - DMR (Tier I/II direct mode) burst layer: sync patterns, slot type, EMB, BPTC (196,96), full LC with
 * RS (12,9), embedded LC (voice superframe B-E), CSBK / data header CRC, voice bursts; receive parsing and transmit
 * building. One burst = 264 bits = 132 symbols (27.5 ms).
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * Algorithm sources: ETSI TS 102 361-1 V2.7.1: 6.1 / 6.2 burst and voice superframe, 9.1.1 table 9.2 SYNC patterns,
 * 9.1.2 EMB (QR (16,7,6)), 9.1.3 slot type (Golay (20,8)), 6.1 table 6.1 data types, B.1.1 BPTC (196,96) with interleave
 * index = index x 181 mod 196 (tables B.2 / B.3), B.2.1 embedded signalling BPTC (Hamming (16,11,4) rows, column
 * parity, column-wise transmit order) with the 5-bit checksum of B.3.11, B.3.6 RS (12,9), B.3.12 CRC masks;
 * ETSI TS 102 361-2 V2.5.1 7.1.1.1 / 7.1.1.2 (Grp_V_Ch_Usr, UU_V_Ch_Usr LC), 7.2.x Pre_CSBK; -1 9.3 / 8.2 data header.
 * Header-only, no libc.
 */
#ifndef DV_DMR_H
#define DV_DMR_H
#include "dv_fec.h"

#define DMR_BURST_BITS 264
#define DMR_SYNC_POS   108                     /* bit index of the 48-bit SYNC / EMB+embedded field             */
/* 48-bit SYNC patterns (table 9.2) */
#define DMR_SYNC_BS_VOICE 0x755FD7DF75F7ull
#define DMR_SYNC_BS_DATA  0xDFF57D75DF5Dull
#define DMR_SYNC_MS_VOICE 0x7F7D5DD57DFDull
#define DMR_SYNC_MS_DATA  0xD5D7F77FD757ull
#define DMR_SYNC_TS1_VOICE 0x5D577F7757FFull
#define DMR_SYNC_TS1_DATA  0xF7FDD5DDFD55ull
#define DMR_SYNC_TS2_VOICE 0x7DFFD5F55D5Full
#define DMR_SYNC_TS2_DATA  0xD7557F5FF7F5ull

/* data types (slot type) */
enum { DMR_DT_PI = 0, DMR_DT_VOICE_LC = 1, DMR_DT_TERM_LC = 2, DMR_DT_CSBK = 3, DMR_DT_MBC_HDR = 4, DMR_DT_MBC_CONT = 5,
       DMR_DT_DATA_HDR = 6, DMR_DT_RATE12 = 7, DMR_DT_RATE34 = 8, DMR_DT_IDLE = 9, DMR_DT_RATE1 = 10, DMR_DT_USBD = 11 };

/* ---- slot type: CC(4) DT(4) + Golay(20,8) parity, split 10 | 10 around the SYNC field ---- */
static inline void dmr_slot_type_put(uint8_t *burst, int cc, int dt)
{
    uint32_t cw = dv_lin_enc(&dv_golay2087, (uint32_t)((cc & 15) << 4 | (dt & 15)));
    uint8_t b[20]; dv_bits_put(b, 20, cw);
    dv_copy(burst + 98, b, 10); dv_copy(burst + 156, b + 10, 10);
}
static inline int dmr_slot_type_get(const uint8_t *burst, int *cc, int *dt)   /* returns bit errors corrected      */
{
    uint8_t b[20]; dv_copy(b, burst + 98, 10); dv_copy(b + 10, burst + 156, 10);
    int e; uint32_t v = dv_lin_dec(&dv_golay2087, dv_bits_get(b, 20), &e);
    *cc = (int)(v >> 4); *dt = (int)(v & 15);
    return e;
}

/* ---- EMB: CC(4) PI(1) LCSS(2) + QR(16,7) parity, 8 | 32 embedded | 8 ---- */
static inline void dmr_emb_put(uint8_t *burst, int cc, int pi, int lcss)
{
    uint32_t cw = dv_lin_enc(&dv_qr1676, (uint32_t)((cc & 15) << 3 | (pi & 1) << 2 | (lcss & 3)));
    uint8_t b[16]; dv_bits_put(b, 16, cw);
    dv_copy(burst + 108, b, 8); dv_copy(burst + 148, b + 8, 8);
}
static inline int dmr_emb_get(const uint8_t *burst, int *cc, int *pi, int *lcss)
{
    uint8_t b[16]; dv_copy(b, burst + 108, 8); dv_copy(b + 8, burst + 148, 8);
    int e; uint32_t v = dv_lin_dec(&dv_qr1676, dv_bits_get(b, 16), &e);
    *cc = (int)(v >> 3); *pi = (int)((v >> 2) & 1); *lcss = (int)(v & 3);
    return e;
}

/* ---- BPTC (196,96): 13 x 15 matrix at indices 1..195 (index 0 = R(3)); rows 0-8 = 11 info + Hamming(15,11),
 *      rows 9-12 = Hamming(13,9) column parity; row 0 starts with R(2) R(1) R(0). Transmit bit k = matrix index j
 *      with j x 181 mod 196 = k. Burst bits: 0..97 and 166..263. ---- */
static inline int dmr__bptc_idx(int r, int c) { return 1 + 15 * r + c; }
static inline void dmr_bptc_enc(const uint8_t *info96, uint8_t *burst)
{
    uint8_t m[196]; dv_zero(m, 196);
    int k = 0;
    for (int r = 0; r < 9; r++) {
        uint32_t row = 0;
        for (int c = 0; c < 11; c++) {
            int bit = (r == 0 && c < 3) ? 0 : info96[k++];
            row = (row << 1) | (uint32_t)bit;
        }
        uint32_t cw = dv_lin_enc(&dv_ham1511, row);
        for (int c = 0; c < 15; c++) m[dmr__bptc_idx(r, c)] = (uint8_t)((cw >> (14 - c)) & 1u);
    }
    for (int c = 0; c < 15; c++) {
        uint32_t col = 0;
        for (int r = 0; r < 9; r++) col = (col << 1) | m[dmr__bptc_idx(r, c)];
        uint32_t cw = dv_lin_enc(&dv_ham139, col);
        for (int r = 9; r < 13; r++) m[dmr__bptc_idx(r, c)] = (uint8_t)((cw >> (12 - r)) & 1u);
    }
    for (int j = 0; j < 196; j++) {
        int t = (j * 181) % 196;
        burst[t < 98 ? t : t + 68] = m[j];
    }
}
/* decode: iterative row / column Hamming correction (2 passes). Returns the number of bits corrected, or -1 if a
 * row or column still fails its check. */
static inline int dmr_bptc_dec(const uint8_t *burst, uint8_t *info96)
{
    uint8_t m[196];
    for (int j = 0; j < 196; j++) { int t = (j * 181) % 196; m[j] = burst[t < 98 ? t : t + 68]; }
    int fixed = 0, bad = 0;
    /* product-code pass first: a row's single-error fix is applied only where that bit's column check also fails
     * (and the other way round), so a row or column with two errors is not made worse by a miscorrection */
    for (int it = 0; it < 6; it++) {
        int colbad[15], rowfix[13], ch = 0;
        for (int c = 0; c < 15; c++) {
            uint32_t col = 0; for (int r = 0; r < 13; r++) col = (col << 1) | m[dmr__bptc_idx(r, c)];
            int e; uint32_t v = dv_lin_dec(&dv_ham139, col, &e);
            colbad[c] = e ? (int)(31 - __builtin_clz(dv_lin_enc(&dv_ham139, v) ^ col)) : -1;   /* bit index, 0 = row 12 */
            if (e > 1) colbad[c] = 99;
        }
        for (int r = 0; r < 9; r++) {
            uint32_t row = 0; for (int c = 0; c < 15; c++) row = (row << 1) | m[dmr__bptc_idx(r, c)];
            int e; uint32_t v = dv_lin_dec(&dv_ham1511, row, &e);
            rowfix[r] = e ? 14 - (31 - __builtin_clz(dv_lin_enc(&dv_ham1511, v) ^ row)) : -1;   /* column to flip */
        }
        for (int r = 0; r < 9; r++) {
            int c = rowfix[r];
            if (c >= 0 && colbad[c] >= 0) { m[dmr__bptc_idx(r, c)] ^= 1; fixed++; ch = 1; }
        }
        if (!ch) break;
    }
    for (int pass = 0; pass < 3; pass++) {
        bad = 0;
        for (int c = 0; c < 15; c++) {                     /* columns: Hamming (13,9) */
            uint32_t col = 0; for (int r = 0; r < 13; r++) col = (col << 1) | m[dmr__bptc_idx(r, c)];
            int e; uint32_t v = dv_lin_dec(&dv_ham139, col, &e);
            if (e == 1) { uint32_t cw = dv_lin_enc(&dv_ham139, v), x = cw ^ col;
                          for (int r = 0; r < 13; r++) { if ((x >> (12 - r)) & 1u) m[dmr__bptc_idx(r, c)] ^= 1; }
                          fixed++; }
            else if (e > 1) bad++;
        }
        for (int r = 0; r < 9; r++) {                      /* rows: Hamming (15,11) */
            uint32_t row = 0; for (int c = 0; c < 15; c++) row = (row << 1) | m[dmr__bptc_idx(r, c)];
            int e; uint32_t v = dv_lin_dec(&dv_ham1511, row, &e);
            if (e == 1) { uint32_t cw = dv_lin_enc(&dv_ham1511, v), x = cw ^ row;
                          for (int c = 0; c < 15; c++) { if ((x >> (14 - c)) & 1u) m[dmr__bptc_idx(r, c)] ^= 1; }
                          fixed++; }
            else if (e > 1) bad++;
        }
        if (!bad) break;
    }
    int k = 0;
    for (int r = 0; r < 9; r++) for (int c = (r == 0 ? 3 : 0); c < 11; c++) info96[k++] = m[dmr__bptc_idx(r, c)];
    return bad ? -1 : fixed;
}

/* ---- RS (12,9) over GF(2^8) (alpha^8 + alpha^4 + alpha^3 + alpha^2 + 1), roots alpha^1..alpha^3 ---- */
static struct dv_gf dmr__gf256;
static inline const struct dv_gf *dmr_gf(void) { if (!dmr__gf256.m) dv_gf_init(&dmr__gf256, 8, 0x11D); return &dmr__gf256; }
#define DMR_MASK_VOICE_LC 0x969696u
#define DMR_MASK_TERM_LC  0x999999u
#define DMR_MASK_PI       0x6969u
#define DMR_MASK_CSBK     0xA5A5u
#define DMR_MASK_DATA_HDR 0xCCCCu
static inline void dmr_lc_rs_enc(uint8_t *lc12, uint32_t mask)    /* lc12[0..8] in, [9..11] parity ^ mask out */
{
    dv_rs_encode(dmr_gf(), lc12, 9, 3, 1, lc12 + 9);
    lc12[9] ^= (uint8_t)(mask >> 16); lc12[10] ^= (uint8_t)(mask >> 8); lc12[11] ^= (uint8_t)mask;
}
static inline int dmr_lc_rs_dec(uint8_t *lc12, uint32_t mask)     /* in place; >= 0 ok (symbols fixed), -1 bad    */
{
    lc12[9] ^= (uint8_t)(mask >> 16); lc12[10] ^= (uint8_t)(mask >> 8); lc12[11] ^= (uint8_t)mask;
    return dv_rs_decode(dmr_gf(), lc12, 12, 3, 1);
}
/* CRC-CCITT of B.3.8 over the first nbytes, inverted (+ mask) */
static inline uint16_t dmr_crc16(const uint8_t *by, int nbytes, uint16_t mask)
{
    uint8_t b[96]; dv_bytes_to_bits(b, by, nbytes);
    return (uint16_t)(dv_crc_bits(b, nbytes * 8, 0x1021, 16, 0) ^ 0xFFFFu ^ mask);
}
/* 32-bit message CRC of B.3.9 over the user data; octet order: least significant octet first */
static inline uint32_t dmr_crc32(const uint8_t *by, int nbytes)
{
    uint32_t r = 0;
    for (int i = 0; i < nbytes; i++) {                    /* words: octet pairs taken LSO first (figure B.8B)  */
        int j = (i & 1) ? i - 1 : i + 1;
        uint8_t v = j < nbytes ? by[j] : 0;
        for (int b = 7; b >= 0; b--) {
            uint32_t fb = (r >> 31) ^ ((v >> b) & 1u);
            r <<= 1; if (fb) r ^= 0x04C11DB7u;
        }
    }
    return r;
}

/* ---- full link control (LC) ---- */
struct dmr_lc { int pf, flco, fid, svc; uint32_t dst, src; };
static inline void dmr_lc_pack(const struct dmr_lc *l, uint8_t *lc9)
{
    lc9[0] = (uint8_t)((l->pf & 1) << 7 | (l->flco & 63)); lc9[1] = (uint8_t)l->fid; lc9[2] = (uint8_t)l->svc;
    lc9[3] = (uint8_t)(l->dst >> 16); lc9[4] = (uint8_t)(l->dst >> 8); lc9[5] = (uint8_t)l->dst;
    lc9[6] = (uint8_t)(l->src >> 16); lc9[7] = (uint8_t)(l->src >> 8); lc9[8] = (uint8_t)l->src;
}
static inline void dmr_lc_unpack(struct dmr_lc *l, const uint8_t *lc9)
{
    l->pf = lc9[0] >> 7; l->flco = lc9[0] & 63; l->fid = lc9[1]; l->svc = lc9[2];
    l->dst = (uint32_t)lc9[3] << 16 | (uint32_t)lc9[4] << 8 | lc9[5];
    l->src = (uint32_t)lc9[6] << 16 | (uint32_t)lc9[7] << 8 | lc9[8];
}

/* ---- embedded LC: 72 LC bits + 5-bit checksum -> 8 x 16 matrix -> 4 x 32 transmit fragments (bursts B..E) ---- */
static inline void dmr_emblc_enc(const uint8_t *lc9, uint8_t frag[4][32])
{
    uint8_t lcb[72]; dv_bytes_to_bits(lcb, lc9, 9);
    uint32_t sum = 0; for (int i = 0; i < 9; i++) sum += lc9[i];
    uint32_t cs = sum % 31;
    uint8_t m[8][16]; int k = 0;
    for (int r = 0; r < 7; r++) {
        uint32_t row = 0;
        for (int c = 0; c < 11; c++) {
            int bit;
            if (r >= 2 && c == 10) bit = (int)((cs >> (6 - r)) & 1u);   /* CS(4) in row 2 ... CS(0) in row 6 */
            else bit = lcb[k++];
            row = (row << 1) | (uint32_t)bit;
        }
        uint32_t cw = dv_lin_enc(&dv_ham1611, row);
        for (int c = 0; c < 16; c++) m[r][c] = (uint8_t)((cw >> (15 - c)) & 1u);
    }
    for (int c = 0; c < 16; c++) { int p = 0; for (int r = 0; r < 7; r++) p ^= m[r][c]; m[7][c] = (uint8_t)p; }
    for (int t = 0; t < 128; t++) frag[t >> 5][t & 31] = m[t & 7][t >> 3];
}
/* returns 0 = LC good (checksum + every row + column parity), -1 = bad */
static inline int dmr_emblc_dec(uint8_t frag[4][32], uint8_t *lc9)
{
    uint8_t m[8][16];
    for (int t = 0; t < 128; t++) m[t & 7][t >> 3] = frag[t >> 5][t & 31];
    for (int r = 0; r < 7; r++) {
        uint32_t row = 0; for (int c = 0; c < 16; c++) row = (row << 1) | m[r][c];
        int e; uint32_t v = dv_lin_dec(&dv_ham1611, row, &e);
        if (e > 1) return -1;
        uint32_t cw = dv_lin_enc(&dv_ham1611, v);
        for (int c = 0; c < 16; c++) m[r][c] = (uint8_t)((cw >> (15 - c)) & 1u);
    }
    for (int c = 0; c < 16; c++) { int p = 0; for (int r = 0; r < 8; r++) p ^= m[r][c]; if (p) return -1; }
    uint8_t lcb[72]; int k = 0; uint32_t cs = 0;
    for (int r = 0; r < 7; r++) for (int c = 0; c < 11; c++) {
        if (r >= 2 && c == 10) cs = (cs << 1) | m[r][c]; else lcb[k++] = m[r][c];
    }
    dv_bits_to_bytes(lc9, lcb, 72);
    uint32_t sum = 0; for (int i = 0; i < 9; i++) sum += lc9[i];
    return (sum % 31) == cs ? 0 : -1;
}

/* ---- whole bursts ---- */
static inline void dmr_put_sync(uint8_t *burst, uint64_t sync) { dv_bits_put64(burst + DMR_SYNC_POS, 48, sync); }
/* a data / control burst: info96 through BPTC, slot type, SYNC */
static inline void dmr_build_data(uint8_t *burst, const uint8_t *info96, int cc, int dt, uint64_t sync)
{ dmr_bptc_enc(info96, burst); dmr_slot_type_put(burst, cc, dt); dmr_put_sync(burst, sync); }
/* voice LC header (dt 1) or terminator with LC (dt 2) */
static inline void dmr_build_lc(uint8_t *burst, const struct dmr_lc *l, int cc, int dt, uint64_t sync)
{
    uint8_t lc12[12], info[96]; dmr_lc_pack(l, lc12);
    dmr_lc_rs_enc(lc12, dt == DMR_DT_TERM_LC ? DMR_MASK_TERM_LC : DMR_MASK_VOICE_LC);
    dv_bytes_to_bits(info, lc12, 12);
    dmr_build_data(burst, info, cc, dt, sync);
}
/* voice burst: ambe216 = burst bits 0..107 and 156..263; centre = SYNC (A) or EMB + 32 embedded bits (B..F) */
static inline void dmr_build_voice(uint8_t *burst, const uint8_t *ambe216, int seq, int cc, int pi, int lcss,
                                   const uint8_t *emb32, uint64_t sync)
{
    dv_copy(burst, ambe216, 108); dv_copy(burst + 156, ambe216 + 108, 108);
    if (seq == 0) { dmr_put_sync(burst, sync); return; }
    dmr_emb_put(burst, cc, pi, lcss);
    for (int i = 0; i < 32; i++) burst[116 + i] = emb32 ? emb32[i] : 0;
}
/* soft iterative BPTC decoding (rows Hamming (15,11) and columns (13,9) decoded by soft maximum likelihood in turn,
 * each decision fed back as a reinforced soft value). soft264: > 0 = 1. Returns 0 if every row and column ends
 * on a code word, else -1. Used as a second attempt when the hard decoder's CRC / RS check fails. */
static inline int dmr_bptc_dec_soft(const float *soft264, uint8_t *info96)
{
    float m[196];
    for (int j = 0; j < 196; j++) { int t = (j * 181) % 196; m[j] = soft264[t < 98 ? t : t + 68]; }
    for (int it = 0; it < 4; it++) {
        for (int r = 0; r < 9; r++) {
            float sv[15]; for (int c = 0; c < 15; c++) sv[c] = m[dmr__bptc_idx(r, c)];
            uint32_t cw = dv_lin_enc(&dv_ham1511, dv_lin_dec_soft(&dv_ham1511, sv, 0));
            for (int c = 0; c < 15; c++) { float a = sv[c] < 0 ? -sv[c] : sv[c]; m[dmr__bptc_idx(r, c)] = ((cw >> (14 - c)) & 1u) ? 0.5f + 0.5f * a : -0.5f - 0.5f * a; }
        }
        for (int c = 0; c < 15; c++) {
            float sv[13]; for (int r = 0; r < 13; r++) sv[r] = m[dmr__bptc_idx(r, c)];
            uint32_t cw = dv_lin_enc(&dv_ham139, dv_lin_dec_soft(&dv_ham139, sv, 0));
            for (int r = 0; r < 13; r++) { float a = sv[r] < 0 ? -sv[r] : sv[r]; m[dmr__bptc_idx(r, c)] = ((cw >> (12 - r)) & 1u) ? 0.5f + 0.5f * a : -0.5f - 0.5f * a; }
        }
    }
    int bad = 0;
    for (int r = 0; r < 9; r++) { uint32_t row = 0; for (int c = 0; c < 15; c++) row = (row << 1) | (m[dmr__bptc_idx(r, c)] > 0);
        int e; dv_lin_dec(&dv_ham1511, row, &e); bad |= e; }
    int k = 0;
    for (int r = 0; r < 9; r++) for (int c = (r == 0 ? 3 : 0); c < 11; c++) info96[k++] = m[dmr__bptc_idx(r, c)] > 0;
    return bad ? -1 : 0;
}
#endif
