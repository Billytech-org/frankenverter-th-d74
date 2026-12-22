/* dv_ysf.h - Yaesu System Fusion (C4FM, 4800 symbols/s) frame layer: 40-bit sync, FICH (32 bits + CRC-16, 4 x
 * Golay (24,12), K = 5 rate 1/2 code, 20 x 5 dibit interleave), data channels (whitening, CRC-16, K = 5 code, dibit
 * interleave), V/D mode 2 voice channel (49 bits -> 104), header / terminator call signs. Frame = 960 bits (100 ms):
 * sync 40 | FICH 200 | 5 x 144-bit blocks.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * Sources: no public standard document exists. Frame sizes and field names (FICH FI / CS / CM / BN / BT / FN / FT / DT /
 * DG-ID, CSD1 / CSD2, V/D 1, V/D 2, FR data) from tests/golden/franken/README.md (public description of the air
 * interface). The coding parameters were MEASURED on the golden truth frames, nothing taken from any implementation
 * (docs/rewrite/franken.md "YSF by measurement"): FICH = Golay (24,12) of M17 appendix D / P25 table 5-3, convolutional
 * code G1 = 1 + D^3 + D^4, G2 = 1 + D + D^2 + D^4 with a zero tail, dibit interleave written 20 rows x 5 read by
 * column; CRC = CRC-CCITT preset 0, inverted (as ETSI TS 102 361-1 B.3.8); data whitening = x^9 + x^4 + 1 preset
 * 0x1C9 (same generator as NXDN TS 1-A 4.6); V/D 2 voice = bits 0-26 sent three times, bits 27-48, one 0, whitened,
 * written in 4 columns of 26 and read by rows. Header-only, no libc.
 */
#ifndef DV_YSF_H
#define DV_YSF_H
#include "dv_fec.h"

#define YSF_FRAME_BITS 960
#define YSF_SYNC 0xD471C9634Dull                /* 40 bits                                                        */
#define YSF_G1 0x19
#define YSF_G2 0x17
enum { YSF_FI_HEADER = 0, YSF_FI_COMM = 1, YSF_FI_TERM = 2, YSF_FI_TEST = 3 };
enum { YSF_DT_VD1 = 0, YSF_DT_FR = 1, YSF_DT_VD2 = 2, YSF_DT_VW = 3 };

static inline uint16_t ysf_crc(const uint8_t *by, int n)
{ uint8_t b[256]; dv_bytes_to_bits(b, by, n); return (uint16_t)(dv_crc_bits(b, n * 8, 0x1021, 16, 0) ^ 0xFFFFu); }
static inline void ysf_whiten(uint8_t *bits, int n)          /* x^9 + x^4 + 1, preset 0x1C9, output = S0             */
{
    uint32_t s = 0x1C9u;
    for (int i = 0; i < n; i++) { bits[i] ^= (uint8_t)(s & 1u); uint32_t fb = (s ^ (s >> 4)) & 1u; s = (s >> 1) | (fb << 8); }
}
/* dibit interleave: rows x cols, written row-wise (source), read column-wise (air): air dibit k = source dibit
 * (k % rows) * cols + k / rows */
static inline int ysf__src_dibit(int k, int rows, int cols) { return (k % rows) * cols + k / rows; }

/* generic: nbytes data + CRC16 (+ whitening of the data) + tail -> conv -> dibit interleave rows x cols */
static inline void ysf__cc_enc(const uint8_t *data, int nbytes, int whiten, int rows, int cols, uint8_t *out)
{
    uint8_t by[24], in[200], conv[400];
    for (int i = 0; i < nbytes; i++) by[i] = data[i];
    dv_bytes_to_bits(in, by, nbytes);
    if (whiten) { ysf_whiten(in, nbytes * 8); dv_bits_to_bytes(by, in, nbytes * 8); }
    uint16_t c = ysf_crc(by, nbytes);
    dv_bits_put(in + nbytes * 8, 16, c);
    int n = nbytes * 8 + 16; for (int i = 0; i < 4; i++) in[n + i] = 0;
    n += 4;
    dv_conv_enc(in, n, conv, YSF_G1, YSF_G2);
    for (int k = 0; k < n; k++) { int s = ysf__src_dibit(k, rows, cols); out[2 * k] = conv[2 * s]; out[2 * k + 1] = conv[2 * s + 1]; }
}
static inline int ysf__cc_dec(const float *s, int nbytes, int whiten, int rows, int cols, uint8_t *data, float *metric)
{
    float soft[400]; uint8_t out[200], by[24]; struct dv_vit v;
    int n = nbytes * 8 + 20;
    for (int k = 0; k < n; k++) { int q = ysf__src_dibit(k, rows, cols); soft[2 * q] = s[2 * k]; soft[2 * q + 1] = s[2 * k + 1]; }
    float m = dv_conv_dec(&v, soft, n, out, YSF_G1, YSF_G2);
    if (metric) *metric = m;
    dv_bits_to_bytes(by, out, nbytes * 8);
    int ok = ysf_crc(by, nbytes) == dv_bits_get(out + nbytes * 8, 16);
    if (whiten) ysf_whiten(out, nbytes * 8);
    dv_bits_to_bytes(data, out, nbytes * 8);
    return ok ? 0 : -1;
}

/* ---- FICH ---- */
struct ysf_fich { int fi, cs, cm, bn, bt, fn, ft, dev, mr, voip, dt, sql, dgid; };
static inline void ysf_fich_pack(const struct ysf_fich *f, uint8_t *b4)
{
    b4[0] = (uint8_t)((f->fi & 3) << 6 | (f->cs & 3) << 4 | (f->cm & 3) << 2 | (f->bn & 3));
    b4[1] = (uint8_t)((f->bt & 3) << 6 | (f->fn & 7) << 3 | (f->ft & 7));
    b4[2] = (uint8_t)((f->dev & 1) << 6 | (f->mr & 7) << 3 | (f->voip & 1) << 2 | (f->dt & 3));
    b4[3] = (uint8_t)((f->sql & 1) << 7 | (f->dgid & 0x7F));
}
static inline void ysf_fich_unpack(struct ysf_fich *f, const uint8_t *b4)
{
    f->fi = b4[0] >> 6; f->cs = (b4[0] >> 4) & 3; f->cm = (b4[0] >> 2) & 3; f->bn = b4[0] & 3;
    f->bt = b4[1] >> 6; f->fn = (b4[1] >> 3) & 7; f->ft = b4[1] & 7;
    f->dev = (b4[2] >> 6) & 1; f->mr = (b4[2] >> 3) & 7; f->voip = (b4[2] >> 2) & 1; f->dt = b4[2] & 3;
    f->sql = b4[3] >> 7; f->dgid = b4[3] & 0x7F;
}
static inline void ysf_fich_encode(const uint8_t *b4, uint8_t *frame)
{
    dv_golay24_init();
    uint8_t in[104], conv[208], d[6]; for (int i = 0; i < 4; i++) d[i] = b4[i];
    uint16_t c = ysf_crc(d, 4); d[4] = (uint8_t)(c >> 8); d[5] = (uint8_t)c;
    uint8_t b48[48]; dv_bytes_to_bits(b48, d, 6);
    for (int g = 0; g < 4; g++) dv_bits_put(in + 24 * g, 24, dv_lin_enc(&dv_golay24, dv_bits_get(b48 + 12 * g, 12)));
    for (int i = 96; i < 100; i++) in[i] = 0;
    dv_conv_enc(in, 100, conv, YSF_G1, YSF_G2);
    for (int k = 0; k < 100; k++) { int s = ysf__src_dibit(k, 20, 5); frame[40 + 2 * k] = conv[2 * s]; frame[41 + 2 * k] = conv[2 * s + 1]; }
}
/* s = soft bits of frame[40..239]; returns 0 CRC ok, -1 bad */
static inline int ysf_fich_decode(const float *s, uint8_t *b4, float *metric)
{
    dv_golay24_init();
    float soft[200], gs[24]; uint8_t out[100], b48[48], d[6]; struct dv_vit v;
    for (int k = 0; k < 100; k++) { int q = ysf__src_dibit(k, 20, 5); soft[2 * q] = s[2 * k]; soft[2 * q + 1] = s[2 * k + 1]; }
    float m = dv_conv_dec(&v, soft, 100, out, YSF_G1, YSF_G2);
    if (metric) *metric = m;
    for (int g = 0; g < 4; g++) {
        for (int k = 0; k < 24; k++) gs[k] = out[24 * g + k] ? 1.f : -1.f;
        dv_bits_put(b48 + 12 * g, 12, dv_lin_dec_soft(&dv_golay24, gs, 0));
    }
    dv_bits_to_bytes(d, b48, 48);
    for (int i = 0; i < 4; i++) b4[i] = d[i];
    return ysf_crc(d, 4) == (uint16_t)(d[4] << 8 | d[5]) ? 0 : -1;
}

/* ---- data channels. Block i (0..4) starts at frame bit 240 + 144 i.
 *  header / terminator / FR data: DCH1 = first 72 bits of each block (20 bytes), DCH2 = last 72 (20 bytes)
 *  V/D 1: DCH = first 72 (20 bytes), voice 72;  V/D 2: DCH = first 40 (10 bytes), voice 104 ---- */
static inline void ysf__gather(const float *frame_s, int off, int len, float *s)
{ for (int i = 0; i < 5; i++) for (int k = 0; k < len; k++) s[i * len + k] = frame_s[240 + 144 * i + off + k]; }
static inline int ysf_dch_decode(const float *frame_s, int off, int len, uint8_t *data, float *metric)
{
    float s[360]; ysf__gather(frame_s, off, len, s);
    if (len == 72) return ysf__cc_dec(s, 20, 1, 20, 9, data, metric);
    return ysf__cc_dec(s, 10, 1, 20, 5, data, metric);
}
static inline void ysf_dch_encode(uint8_t *frame, int off, int len, const uint8_t *data)
{
    uint8_t o[360];
    if (len == 72) ysf__cc_enc(data, 20, 1, 20, 9, o); else ysf__cc_enc(data, 10, 1, 20, 5, o);
    for (int i = 0; i < 5; i++) for (int k = 0; k < len; k++) frame[240 + 144 * i + off + k] = o[i * len + k];
}
/* V/D 2 voice channel of block i: 49 parameter bits <-> 104 air bits at frame bit 240 + 144 i + 40 */
static inline void ysf_vd2_voice_encode(uint8_t *frame, int blk, const uint8_t *a49)
{
    uint8_t c[104]; int n = 0;
    for (int i = 0; i < 27; i++) { c[n++] = a49[i]; c[n++] = a49[i]; c[n++] = a49[i]; }
    for (int i = 27; i < 49; i++) c[n++] = a49[i];
    c[n++] = 0;
    ysf_whiten(c, 104);
    for (int j = 0; j < 104; j++) frame[240 + 144 * blk + 40 + j] = c[(j % 4) * 26 + j / 4];
}
/* soft decode: majority (soft sum) over the three copies; returns repetition disagreements (quality) */
static inline int ysf_vd2_voice_decode(const float *frame_s, int blk, uint8_t *a49)
{
    float c[104]; uint8_t w[104]; dv_zero(w, 104); ysf_whiten(w, 104);
    for (int j = 0; j < 104; j++) { int q = (j % 4) * 26 + j / 4; float v = frame_s[240 + 144 * blk + 40 + j]; c[q] = w[q] ? -v : v; }
    int dis = 0;
    for (int i = 0; i < 27; i++) {
        float s = c[3 * i] + c[3 * i + 1] + c[3 * i + 2];
        a49[i] = s > 0;
        dis += ((c[3 * i] > 0) != a49[i]) + ((c[3 * i + 1] > 0) != a49[i]) + ((c[3 * i + 2] > 0) != a49[i]);
    }
    for (int i = 27; i < 49; i++) a49[i] = c[81 + i - 27] > 0;
    return dis;
}
#endif
