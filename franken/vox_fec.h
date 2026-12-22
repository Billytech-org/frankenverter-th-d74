/* SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * Sources: Golay (23,12) generator g(x) = x^11+x^10+x^6+x^5+x^4+x^2+1 and Hamming (15,11) parity matrix as printed in
 * US 5,517,511 col. 17 (P_G, P_H); extended Golay (24,12) and data-dependent scrambling: US 8,359,197 col. 5;
 * PN generator p(0) = 16 u0, p(n) = (173 p(n-1) + 13849) mod 65536: US 5,517,511 eq. 41-42. Decoding by syndrome
 * search (textbook, e.g. Lin & Costello, "Error Control Coding", ch. 5).
 *
 * Vocoder FEC primitives shared by the IMBE and AMBE+2 frame layers (vox_imbe.h, vox_ambe2.h). Freestanding: no libc,
 * no tables beyond the 12 Golay parity rows. All words are MSB first: data bit 11 of a (23,12) word is code bit 22.
 *   uint32_t c = vfec_g23_enc(d12);             23-bit codeword, data in bits 22..11, parity in 10..0
 *   int d = vfec_g23_dec(c, &nd, &nt);          nearest codeword's data; nd = corrected data bits, nt = all corrected
 *   uint32_t c = vfec_g24_enc(d12);             (23,12) codeword << 1 | overall parity
 *   int d = vfec_g24_dec(c, &nt);               nt = corrected bits incl. the parity bit (4 = detected, uncorrectable)
 *   uint32_t c = vfec_h15_enc(d11);  int d = vfec_h15_dec(c, &n);
 *   vfec_pn(u0, bits, n);                       n modulation bits (0/1) for key u0 */
#ifndef VOX_FEC_H
#define VOX_FEC_H
#include <stdint.h>

static int vfec__pop(uint32_t v) { int n = 0; while (v) { v &= v - 1u; n++; } return n; }

static uint32_t vfec_g23_par(uint32_t d12)
{
    uint32_t r = (d12 & 0xFFFu) << 11;
    for (int i = 22; i >= 11; i--) if (r >> i & 1u) r ^= 0xC75u << (i - 11);
    return r & 0x7FFu;
}
static uint32_t vfec_g23_enc(uint32_t d12) { return ((d12 & 0xFFFu) << 11) | vfec_g23_par(d12); }

/* Golay (23,12) is perfect: every word is within distance 3 of exactly one codeword. Systematic search over the
 * data-bit error patterns of weight 0..3 (the parity part is then fixed by the syndrome). */
static uint32_t vfec_g23_dec(uint32_t c, int *ndata, int *ntot)
{
    uint32_t d = (c >> 11) & 0xFFFu, s = vfec_g23_par(d) ^ (c & 0x7FFu);
    uint32_t row[12];
    for (int i = 0; i < 12; i++) row[i] = vfec_g23_par(1u << i);
    if (vfec__pop(s) <= 3) { *ndata = 0; *ntot = vfec__pop(s); return d; }
    for (int i = 0; i < 12; i++) {
        int w = vfec__pop(s ^ row[i]);
        if (w <= 2) { *ndata = 1; *ntot = 1 + w; return d ^ (1u << i); }
    }
    for (int i = 0; i < 12; i++) for (int j = i + 1; j < 12; j++) {
        int w = vfec__pop(s ^ row[i] ^ row[j]);
        if (w <= 1) { *ndata = 2; *ntot = 2 + w; return d ^ (1u << i) ^ (1u << j); }
    }
    for (int i = 0; i < 12; i++) for (int j = i + 1; j < 12; j++) for (int k = j + 1; k < 12; k++)
        if ((s ^ row[i] ^ row[j] ^ row[k]) == 0) { *ndata = 3; *ntot = 3; return d ^ (1u << i) ^ (1u << j) ^ (1u << k); }
    *ndata = 0; *ntot = 0; return d;   /* unreachable for a perfect code */
}

static uint32_t vfec_g24_enc(uint32_t d12)
{
    uint32_t c = vfec_g23_enc(d12);
    return (c << 1) | (uint32_t)(vfec__pop(c) & 1);
}
static uint32_t vfec_g24_dec(uint32_t c24, int *ntot)
{
    int nd, nt;
    uint32_t d = vfec_g23_dec(c24 >> 1, &nd, &nt);
    int par = vfec__pop(vfec_g23_enc(d)) & 1;
    *ntot = nt + (par != (int)(c24 & 1u));
    return d;
}

/* Hamming (15,11): parity nibble of data bit 10..0 (MSB first): f e d c b a 9 7 6 5 3 (US 5,517,511 P_H) */
static uint32_t vfec_h15_par(uint32_t d11)
{
    static const uint8_t row[11] = { 0xf, 0xe, 0xd, 0xc, 0xb, 0xa, 0x9, 0x7, 0x6, 0x5, 0x3 };
    uint32_t p = 0;
    for (int i = 0; i < 11; i++) if (d11 >> (10 - i) & 1u) p ^= row[i];
    return p;
}
static uint32_t vfec_h15_enc(uint32_t d11) { return ((d11 & 0x7FFu) << 4) | vfec_h15_par(d11); }
static uint32_t vfec_h15_dec(uint32_t c, int *nerr)
{
    static const uint8_t row[11] = { 0xf, 0xe, 0xd, 0xc, 0xb, 0xa, 0x9, 0x7, 0x6, 0x5, 0x3 };
    uint32_t d = (c >> 4) & 0x7FFu, s = vfec_h15_par(d) ^ (c & 0xFu);
    *nerr = s != 0;
    for (int i = 0; i < 11; i++) if (s == row[i]) return d ^ (1u << (10 - i));
    return d;
}

static void vfec_pn(uint32_t u0, uint8_t *out, int n)
{
    uint32_t p = 16u * u0;
    for (int i = 0; i < n; i++) { p = (173u * p + 13849u) & 0xFFFFu; out[i] = (uint8_t)(p >> 15); }
}

/* bit-array helpers: b[] holds one bit per byte, MSB first */
static uint32_t vfec_get(const uint8_t *b, int n) { uint32_t v = 0; for (int i = 0; i < n; i++) v = v << 1 | b[i]; return v; }
static void vfec_put(uint8_t *b, uint32_t v, int n) { for (int i = 0; i < n; i++) b[i] = (uint8_t)(v >> (n - 1 - i) & 1u); }

#endif
