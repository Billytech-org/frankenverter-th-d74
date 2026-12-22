/* dv_m17.h - M17 (stream mode) frame layer: sync bursts, randomizer, QPP interleaver, LSF (CRC-16 0x5935, K = 5 code,
 * P1 puncturing), stream frames (LICH = 4 x Golay (24,12) over a 40-bit LSF chunk + counter, FN + 128-bit payload with
 * P2 puncturing), callsign (base-40) coding. Receive parsing and transmit building. Frame = 384 bits (40 ms).
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * Algorithm sources: M17 Protocol Specification (spec.m17project.org, M17_spec.pdf): 1.4.2 sync burst, 1.4.4 and
 * appendix B randomizer, 2.4 table 2.3 sync bursts, 2.5 / 2.6 LSD, LSF and CRC, 2.7 LSF ECC, 2.8.1 stream frames (LICH
 * table 2.8 / 2.9, stream contents table 2.10, frame combiner), appendix A callsign encoding, C convolutional encoder,
 * D Golay (24,12), E puncturing P1 / P2, F QPP interleaver pi(x) = (45 x + 92 x^2) mod 368.
 * Header-only, no libc.
 */
#ifndef DV_M17_H
#define DV_M17_H
#include "dv_fec.h"

#define M17_FRAME_BITS 384
#define M17_SYNC_LSF    0x55F7u
#define M17_SYNC_STREAM 0xFF5Du
#define M17_SYNC_PACKET 0x75FFu
#define M17_SYNC_BERT   0xDF55u
/* End-of-transmission marker (M17 spec 1.3 "EOT"): the sync word repeated for a whole frame. A receiver that
 * misses the last stream frame's end-of-stream bit still sees this and closes the call. */
#define M17_SYNC_EOT    0x555Du
#define M17_G1 0x19
#define M17_G2 0x17

static const uint8_t m17_rand[46] = {
    0xD6, 0xB5, 0xE2, 0x30, 0x82, 0xFF, 0x84, 0x62, 0xBA, 0x4E, 0x96, 0x90, 0xD8, 0x98, 0xDD, 0x5D, 0x0C, 0xC8, 0x52, 0x43,
    0x91, 0x1D, 0xF8, 0x6E, 0x68, 0x2F, 0x35, 0xDA, 0x14, 0xEA, 0xCD, 0x76, 0x19, 0x8D, 0xD5, 0x80, 0xD1, 0x33, 0x87, 0x13,
    0x57, 0x18, 0x2D, 0x29, 0x78, 0xC3 };
static inline int m17_rand_bit(int i) { return (m17_rand[i >> 3] >> (7 - (i & 7))) & 1; }
static inline int m17_qpp(int x) { return (int)((45u * (uint32_t)x + 92u * (uint32_t)x * (uint32_t)x) % 368u); }
static inline int m17_p1_keep(int i) { int k = i % 61; return k == 0 ? 1 : ((k - 1) % 4) != 1; }   /* 1, M x 15 */
static inline int m17_p2_keep(int i) { return (i % 12) != 11; }

/* payload (368 type-4 bits, randomized on air) <-> type-3 bits */
static inline void m17_payload_from_type3(const uint8_t *t3, uint8_t *payload)
{ for (int x = 0; x < 368; x++) payload[m17_qpp(x)] = t3[x]; for (int i = 0; i < 368; i++) payload[i] ^= (uint8_t)m17_rand_bit(i); }
static inline void m17_soft_to_type3(const float *s_payload, float *t3)   /* derandomize + deinterleave soft bits */
{ for (int x = 0; x < 368; x++) { int p = m17_qpp(x); t3[x] = m17_rand_bit(p) ? -s_payload[p] : s_payload[p]; } }

static inline uint16_t m17_crc(const uint8_t *by, int n)
{ uint8_t b[240]; dv_bytes_to_bits(b, by, n); return (uint16_t)dv_crc_bits(b, n * 8, 0x5935, 16, 0xFFFF); }

/* ---- LSF ---- */
static inline void m17_lsf_encode(const uint8_t *lsf30, uint8_t *payload)
{
    uint8_t in[244], conv[488], t3[368];
    dv_bytes_to_bits(in, lsf30, 30); for (int i = 240; i < 244; i++) in[i] = 0;
    dv_conv_enc(in, 244, conv, M17_G1, M17_G2);
    int n = 0; for (int i = 0; i < 488; i++) if (m17_p1_keep(i)) t3[n++] = conv[i];
    m17_payload_from_type3(t3, payload);
}
/* soft payload (> 0 = 1, as received, randomized) -> lsf30; returns 0 if the CRC is good; *metric = Viterbi loss */
static inline int m17_lsf_decode(const float *s_payload, uint8_t *lsf30, float *metric)
{
    float t3[368], soft[488]; uint8_t out[244]; struct dv_vit v;
    m17_soft_to_type3(s_payload, t3);
    int n = 0; for (int i = 0; i < 488; i++) soft[i] = m17_p1_keep(i) ? t3[n++] : 0.f;
    float m = dv_conv_dec(&v, soft, 244, out, M17_G1, M17_G2);
    if (metric) *metric = m;
    dv_bits_to_bytes(lsf30, out, 240);
    return m17_crc(lsf30, 30) == 0 ? 0 : -1;
}
/* ---- stream frame: LICH (96 Golay bits) + 272 P2-punctured bits of FN(16) + payload(128) ---- */
static inline void m17_stream_encode(const uint8_t *lich6 /* 5 chunk bytes + cnt << 5 */, uint16_t fn,
                                     const uint8_t *data16, uint8_t *payload)
{
    dv_golay24_init();
    uint8_t t3[368], in[148], conv[296], b48[48];
    dv_bytes_to_bits(b48, lich6, 6);
    for (int g = 0; g < 4; g++) dv_bits_put(t3 + 24 * g, 24, dv_lin_enc(&dv_golay24, dv_bits_get(b48 + 12 * g, 12)));
    dv_bits_put(in, 16, fn); dv_bytes_to_bits(in + 16, data16, 16); for (int i = 144; i < 148; i++) in[i] = 0;
    dv_conv_enc(in, 148, conv, M17_G1, M17_G2);
    int n = 96; for (int i = 0; i < 296; i++) if (m17_p2_keep(i)) t3[n++] = conv[i];
    m17_payload_from_type3(t3, payload);
}
/* returns the number of LICH Golay words that decoded with <= 3 errors (4 = all); lich6, fn, data16 out */
static inline int m17_stream_decode(const float *s_payload, uint8_t *lich6, uint16_t *fn, uint8_t *data16,
                                    float *metric, int *lich_err)
{
    dv_golay24_init();
    float t3[368], soft[296]; uint8_t out[148], b48[48]; struct dv_vit v;
    m17_soft_to_type3(s_payload, t3);
    int good = 0, le = 0;
    for (int g = 0; g < 4; g++) {
        uint32_t cw = 0; for (int k = 0; k < 24; k++) cw = (cw << 1) | (t3[24 * g + k] > 0 ? 1u : 0u);
        int e; uint32_t d = dv_lin_dec_soft(&dv_golay24, t3 + 24 * g, &e);
        (void)cw; le += e; if (e <= 3) good++;
        dv_bits_put(b48 + 12 * g, 12, d);
    }
    dv_bits_to_bytes(lich6, b48, 48);
    int n = 96; for (int i = 0; i < 296; i++) soft[i] = m17_p2_keep(i) ? t3[n++] : 0.f;
    float m = dv_conv_dec(&v, soft, 148, out, M17_G1, M17_G2);
    if (metric) *metric = m;
    if (lich_err) *lich_err = le;
    *fn = (uint16_t)dv_bits_get(out, 16);
    dv_bits_to_bytes(data16, out + 16, 128);
    return good;
}

/* ---- base-40 callsigns ---- */
static inline void m17_call_decode(const uint8_t *a6, char *out /* >= 10 */)
{
    uint64_t v = 0; for (int i = 0; i < 6; i++) v = (v << 8) | a6[i];
    int n = 0;
    if (v == 0xFFFFFFFFFFFFull) { const char *s = "ALL"; while (*s) out[n++] = *s++; out[n] = 0; return; }
    if (v >= 0xEE6B28000000ull) { out[0] = '?'; out[1] = 0; return; }
    static const char al[] = " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-/.";
    while (v && n < 9) { out[n++] = al[v % 40]; v /= 40; }
    while (n && out[n - 1] == ' ') n--;
    out[n] = 0;
}
static inline void m17_call_encode(const char *c, uint8_t *a6)
{
    uint64_t v = 0; int n = 0; while (c[n] && n < 9) n++;
    if (n == 3 && c[0] == 'A' && c[1] == 'L' && c[2] == 'L') v = 0xFFFFFFFFFFFFull;
    else for (int i = n - 1; i >= 0; i--) {
        char ch = c[i]; int k = 0;
        if (ch >= 'a' && ch <= 'z') ch = (char)(ch - 32);
        if (ch >= 'A' && ch <= 'Z') k = ch - 'A' + 1; else if (ch >= '0' && ch <= '9') k = ch - '0' + 27;
        else if (ch == '-') k = 37; else if (ch == '/') k = 38; else if (ch == '.') k = 39;
        v = v * 40 + (uint64_t)k;
    }
    for (int i = 5; i >= 0; i--) { a6[i] = (uint8_t)v; v >>= 8; }
}
#endif
