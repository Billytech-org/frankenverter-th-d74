/* dv_p25.h - APCO Project 25 phase 1 (FDMA, C4FM) frame layer: frame sync, status symbols, NID (BCH (63,16,23) + parity
 * bit), header data unit (RS (36,20,17) + Golay (18,6,8)), logical link data units LDU1 / LDU2 (9 IMBE code words,
 * link control / encryption sync with RS (24,12,13) / (24,16,9) + Hamming (10,6,3), low speed data (16,8,5)),
 * terminator data units. Receive parsing and transmit building.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * Algorithm sources: TIA-102.BAAA-A (Project 25 FDMA Common Air Interface): 5.2 header word, 5.4 encryption sync,
 * 5.5 link control (figure 5-6 formats LCF $00 / $03), 5.6 low speed data (table 5-2), 5.7 table 5-3 Golay, 5.8
 * table 5-4 Hamming (10,6,3), 5.9 RS codes over GF(2^6) (alpha^6 + alpha + 1), 8.2 data units (figures 8-2 .. 8-6),
 * 8.3 frame sync, 8.4 status symbols (one after every 70 bits), 8.5 NID (table 8-3, generator matrix of 8.5.2).
 * Header-only, no libc.
 */
#ifndef DV_P25_H
#define DV_P25_H
#include "dv_fec.h"

#define P25_FS          0x5575F5FF77FFull       /* frame sync, 48 bits (table 8-1 expanded)                      */
#define P25_HDU_BITS    792
#define P25_LDU_BITS    1728
#define P25_TDU_BITS    144
#define P25_TDULC_BITS  432
enum { P25_DUID_HDU = 0, P25_DUID_TDU = 3, P25_DUID_LDU1 = 5, P25_DUID_TSBK = 7, P25_DUID_LDU2 = 10, P25_DUID_PDU = 12,
       P25_DUID_TDULC = 15 };

/* status symbols: after every 70 data bits; raw (on-air) index of data bit d */
static inline int p25_raw_index(int d) { return d + 2 * (d / 70); }
static inline int p25_raw_len(int data_bits) { return data_bits + 2 * (data_bits / 70); }
static inline void p25_strip_status(const uint8_t *raw, int data_bits, uint8_t *data)
{ for (int d = 0; d < data_bits; d++) data[d] = raw[p25_raw_index(d)]; }
static inline void p25_insert_status(const uint8_t *data, int data_bits, uint8_t *raw, int status /* 2 bits */)
{
    int n = p25_raw_len(data_bits);
    for (int d = 0; d < data_bits; d++) raw[p25_raw_index(d)] = data[d];
    for (int k = 70; k < n; k += 72) { raw[k] = (uint8_t)((status >> 1) & 1); raw[k + 1] = (uint8_t)(status & 1); }
}

/* ---- NID: NAC (12) DUID (4) | 48 check bits, generator matrix of 8.5.2 (16 rows x 48 parity columns) ---- */
static const uint64_t p25_nid_rows[16] = {
    0xCD930BDD3B2AULL, 0xAB5A8E33A6BEULL, 0x983E4CC4E874ULL, 0x4C1F2662743AULL, 0xEB9C98EC0136ULL, 0xB85D47AB3BB0ULL,
    0x5C2EA3D59DD8ULL, 0x2E1751EACEECULL, 0x170BA8F56776ULL, 0xC616DFA78890ULL, 0x630B6FD3C448ULL, 0x3185B7E9E224ULL,
    0x18C2DBF4F112ULL, 0xC1F2662743A2ULL, 0xAD6A38CE9AFBULL, 0x9B2617BA7657ULL };
static inline uint64_t p25_nid_enc(int nac, int duid)
{
    uint32_t info = (uint32_t)((nac & 0xFFF) << 4 | (duid & 15));
    uint64_t p = 0;
    for (int i = 0; i < 16; i++) if ((info >> (15 - i)) & 1u) p ^= p25_nid_rows[i];
    return (uint64_t)info << 48 | p;
}
/* maximum-likelihood decode (Gray walk over 2^16 code words). hint_nac >= 0: try that NAC with all DUIDs first and
 * accept at once if within 6 bits. Returns bit distance; *nac, *duid out. */
static inline int p25_nid_dec(const uint8_t *nid64, int hint_nac, int *nac, int *duid)
{
    uint64_t rx = dv_bits_get64(nid64, 64);
    int best = 99; uint32_t bi = 0;
    if (hint_nac >= 0) {
        for (int d = 0; d < 16; d++) {
            int e = dv_popc64(p25_nid_enc(hint_nac, d) ^ rx);
            if (e < best) { best = e; bi = (uint32_t)(hint_nac << 4 | d); }
        }
        if (best <= 6) { *nac = (int)(bi >> 4); *duid = (int)(bi & 15); return best; }
    }
    uint64_t cur = 0; uint32_t info = 0;
    for (uint32_t g = 0; g < 65536u; g++) {
        if (g) { int i = 0; while (!((g >> i) & 1u)) i++; info ^= 1u << i; cur ^= ((uint64_t)1 << (48 + i)) | p25_nid_rows[15 - i]; }
        int e = dv_popc64(cur ^ rx);
        if (e < best) { best = e; bi = info; }
    }
    *nac = (int)(bi >> 4); *duid = (int)(bi & 15);
    return best;
}

/* ---- small codes ---- */
static const uint32_t p25_ham106_par[6] = { 0xE, 0xD, 0xB, 0x7, 0x3, 0xC };        /* table 5-4 */
static const struct dv_lin p25_ham106 = { 10, 6, p25_ham106_par };
static const uint32_t p25_golay186_par[6] = { 06165u >> 0, 0, 0, 0, 0, 0 };          /* filled by p25_init()        */
static uint32_t p25__g186[6];
static const struct dv_lin p25_golay186 = { 18, 6, p25__g186 };
static const uint32_t p25_lsd_par[8] = { 0x4E, 0x27, 0x8F, 0xDB, 0xF1, 0xE4, 0x72, 0x39 };   /* table 5-2 */
static const struct dv_lin p25_lsd = { 16, 8, p25_lsd_par };
static struct dv_gf p25__gf64;
static inline void p25_init(void)
{
    (void)p25_golay186_par;
    dv_golay24_init();
    for (int i = 0; i < 6; i++) p25__g186[i] = dv_golay24_par[6 + i];               /* (24,12,8) rows 7..12        */
    if (!p25__gf64.m) dv_gf_init(&p25__gf64, 6, 0x43);
}
#define P25_RS_B0 1

/* hex-bit helpers */
static inline void p25_bits_to_hex(const uint8_t *b, int nhex, uint8_t *hx) { for (int i = 0; i < nhex; i++) hx[i] = (uint8_t)dv_bits_get(b + 6 * i, 6); }
static inline void p25_hex_to_bits(const uint8_t *hx, int nhex, uint8_t *b) { for (int i = 0; i < nhex; i++) dv_bits_put(b + 6 * i, 6, hx[i]); }

/* ---- LDU layout (data bit indices, status symbols removed) ---- */
static const int16_t p25_vc_pos[9] = { 112, 256, 440, 624, 808, 992, 1176, 1360, 1536 };
static const int16_t p25_lc_pos[6] = { 400, 584, 768, 952, 1136, 1320 };              /* 40 bits each (4 words)     */
#define P25_LSD_POS 1504

/* link control (LDU1) / encryption sync (LDU2): 24 Hamming(10,6) words -> 24 hex bits -> RS (24,12) / (24,16).
 * Returns RS symbols corrected (>= 0) or -1. out: 9 (LC) or 12 (ES) bytes. */
static inline int p25_ldu_lcs_dec(const uint8_t *data, int ldu2, uint8_t *out, int *ham_err)
{
    p25_init();
    uint8_t hx[24], b[240]; int he = 0;
    for (int g = 0; g < 6; g++) dv_copy(b + 40 * g, data + p25_lc_pos[g], 40);
    for (int i = 0; i < 24; i++) { int e; hx[i] = (uint8_t)dv_lin_dec(&p25_ham106, dv_bits_get(b + 10 * i, 10), &e); he += e; }
    if (ham_err) *ham_err = he;
    int k = ldu2 ? 16 : 12;
    int r = dv_rs_decode(&p25__gf64, hx, 24, 24 - k, P25_RS_B0);
    uint8_t ib[96]; p25_hex_to_bits(hx, k, ib);
    dv_bits_to_bytes(out, ib, k * 6);
    return r;
}
static inline void p25_ldu_lcs_enc(uint8_t *data, int ldu2, const uint8_t *in)
{
    p25_init();
    int k = ldu2 ? 16 : 12;
    uint8_t ib[96], hx[24], b[240];
    dv_bytes_to_bits(ib, in, k * 6 / 8);
    p25_bits_to_hex(ib, k, hx);
    dv_rs_encode(&p25__gf64, hx, k, 24 - k, P25_RS_B0, hx + k);
    for (int i = 0; i < 24; i++) dv_bits_put(b + 10 * i, 10, dv_lin_enc(&p25_ham106, hx[i]));
    for (int g = 0; g < 6; g++) dv_copy(data + p25_lc_pos[g], b + 40 * g, 40);
}
/* header code word (HDU): 36 Golay(18,6) -> 36 hex bits -> RS (36,20,17) -> MI 72, MFID 8, ALGID 8, KID 16, TGID 16 */
static inline int p25_hdu_dec(const uint8_t *data, uint8_t *out15)
{
    p25_init();
    uint8_t hx[36];
    for (int i = 0; i < 36; i++) hx[i] = (uint8_t)dv_lin_dec(&p25_golay186, dv_bits_get(data + 112 + 18 * i, 18), 0);
    int r = dv_rs_decode(&p25__gf64, hx, 36, 16, P25_RS_B0);
    uint8_t ib[120]; p25_hex_to_bits(hx, 20, ib); dv_bits_to_bytes(out15, ib, 120);
    return r;
}
static inline void p25_hdu_enc(uint8_t *data, const uint8_t *in15)
{
    p25_init();
    uint8_t ib[120], hx[36];
    dv_bytes_to_bits(ib, in15, 15); p25_bits_to_hex(ib, 20, hx);
    dv_rs_encode(&p25__gf64, hx, 20, 16, P25_RS_B0, hx + 20);
    for (int i = 0; i < 36; i++) dv_bits_put(data + 112 + 18 * i, 18, dv_lin_enc(&p25_golay186, hx[i]));
}

/* ---- frame builders (data bits; then p25_insert_status) ---- */
static inline void p25_put_fs_nid(uint8_t *data, int nac, int duid)
{ dv_bits_put64(data, 48, P25_FS); dv_bits_put64(data + 48, 64, p25_nid_enc(nac, duid)); }
/* LC bytes for group voice (LCF 0) / unit-to-unit (LCF 3) */
static inline void p25_lc_voice(uint8_t *lc9, int lcf, int mfid, int svc, uint32_t dst, uint32_t src)
{
    lc9[0] = (uint8_t)lcf; lc9[1] = (uint8_t)mfid; lc9[2] = (uint8_t)svc;
    if (lcf == 0) { lc9[3] = 0; lc9[4] = (uint8_t)(dst >> 8); lc9[5] = (uint8_t)dst; }
    else { lc9[3] = (uint8_t)(dst >> 16); lc9[4] = (uint8_t)(dst >> 8); lc9[5] = (uint8_t)dst; }
    lc9[6] = (uint8_t)(src >> 16); lc9[7] = (uint8_t)(src >> 8); lc9[8] = (uint8_t)src;
}
/* LDU: 9 voice code words of 144 bits (vc[9][144]), lcs = LC (9 bytes, LDU1) or ES (12 bytes, LDU2), lsd 2 bytes */
static inline void p25_build_ldu(uint8_t *raw, int nac, int ldu2, const uint8_t *const *vc, const uint8_t *lcs,
                                 const uint8_t *lsd2, int status)
{
    uint8_t data[1680]; dv_zero(data, 1680);
    p25_put_fs_nid(data, nac, ldu2 ? P25_DUID_LDU2 : P25_DUID_LDU1);
    for (int i = 0; i < 9; i++) dv_copy(data + p25_vc_pos[i], vc[i], 144);
    p25_ldu_lcs_enc(data, ldu2, lcs);
    for (int i = 0; i < 2; i++) dv_bits_put(data + P25_LSD_POS + 16 * i, 16, dv_lin_enc(&p25_lsd, lsd2 ? lsd2[i] : 0));
    p25_insert_status(data, 1680, raw, status);
}
#endif
