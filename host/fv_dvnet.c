/* fv_dvnet.c - a known DMR / P25 / NXDN / M17 call for over-the-air tests through an MMDVM hotspot.
 *
 *   fv_dvnet MODE SPEECH8K.wav SRC DST OUT.frames [REPEAT]      MODE = dmr | p25 | nxdn | m17
 *                                                              (m17: SRC and DST are CALLSIGNS, not ids)
 *
 * The companion to fv_ysfnet, which could only make YSF - and YSF is the one mode whose network packet carries a
 * whole air frame, so it was the only mode a seeder could send without this. Everything else needed a generator.
 * Frank's own mode selection is recency or the front-panel MODE key, so until the hotspot could transmit DMR,
 * P25 and NXDN there was no way to measure those modes from here at all (docs/journey/raw/m43: "DMR, P25 and M17
 * cannot be made to transmit from here", option (c)).
 *
 * Encodes the speech (8 kHz mono WAV) with the FrankenVerter vocoder and frames it with FRANKEN's transmitter for
 * the chosen mode - call setup, voice frames, release - exactly as the radio would. Writes a simple container,
 * because P25's frames are three different lengths:
 *
 *     u8 type (0 header, 1 voice, 2 terminator) | u16 big-endian nbits | (nbits+7)/8 bytes, MSB first
 *
 * tools/dv_send.py wraps these in the network protocol MMDVMHost expects for the mode.
 *
 * DMR is emitted as whole 264-bit air bursts, because that is literally what a DMRD packet carries. NXDN is NOT:
 * MMDVMHost rebuilds the air frame itself from a 33-byte network form, so for NXDN this emits that form instead
 * (read out of MMDVMHost's own NXDNControl/NXDNIcomNetwork/NXDNLICH/NXDNSACCH/NXDNFACCH1, 2026-12-14):
 *
 *     [0]      LICH raw : RFCT<<6 | USC<<4 | OPTION<<2 | DIR<<1 | parity   (MMDVMHost recomputes the parity)
 *     [1..4]   SACCH raw: the 26 SACCH info bits - structure<<6 | RAN, then an 18-bit layer-3 fragment
 *     [5..18]  14 bytes: two 49-bit AMBE+2 PARAMETER sets, at bit 0 and bit 49 - no FEC, MMDVMHost adds it
 *     [19..32] the next two
 *
 * P25 is a third shape again: MMDVMHost's network is a SEQUENCE OF RECORDS, one UDP datagram each - 0x62 (22
 * bytes), 0x63 (14), 0x64..0x69 (17), 0x6A (16) for an LDU1, then 0x6B..0x73 for an LDU2, and 0x80 to end. Each
 * record carries ONE IMBE frame as its raw **88 info bits**, not the 144-bit on-air code word: MMDVMHost's
 * CP25Audio de-interleaves, de-whitens and strips the Golay/Hamming on the way in and puts them back on the way
 * out. The 88 bits go MSB first as u0(12) u1(12) u2(12) u3(12) u4(11) u5(11) u6(11) u7(7) - exactly the engine's
 * own vimbe_u_to_bits order, so vimbe_decode_air on the vocoder's air frame recovers them. Record fields: 0x64
 * [1] LCF [2] MFId, 0x65 [1..3] destination, 0x66 [1..3] source, 0x6A/0x73 [1..2] low-speed data, 0x70 [1] ALGID
 * [2..3] KID. For a clear call ALGID is 0x80 and the MI and KID are zero, which the templates already are.
 * For P25 this program emits the RECORDS, one per container frame, so the sender just adds the datagram
 * boundaries - a new LDU starts at every 0x62 or 0x6B.
 *
 * So NXDN carries raw AMBE+2 49, the same codec YSF V/D uses, not the 72-bit on-air frame DMR carries. The call
 * setup and release are SACCH_NS frames whose FACCH1 raw (12 bytes: 80 info + CRC-12 + 4 tail) holds the layer-3
 * VCALL / TX_REL. The voice frames carry the VCALL too, spread over the four-frame SACCH superframe.
 * M17 is a fourth shape: one UDP datagram per 40 ms stream frame, and the LSF rides in EVERY packet rather than
 * in a separate setup frame, so there are no header or release records at all - only voice. This emits the
 * 46 bytes of each packet that are mode data, and tools/dv_send.py adds the transport around them:
 *
 *     [0..27]  the LSF WITHOUT its own CRC: DST(6) SRC(6) TYPE(2) META(14), base-40 addresses big-endian
 *     [28..29] FN, big-endian, bit 15 clear - dv_send.py sets that bit on the last frame it actually sends,
 *              because it trims the call to the seconds asked for and the end-of-stream bit has to land there
 *     [30..45] two Codec 2 3200 frames of 8 bytes, 20 ms each
 *
 * The datagram layout MMDVMHost accepts was established by measurement against its own log, not from its source,
 * which is GPL-2.0 and must not be read into this tree: docs/ONAIR_20261215_m17.md has the probes and the lines
 * MMDVMHost answered with. The LSF is built by dv_tx_m17_begin (franken/dv_m17.h), the same code the radio's
 * transmitter uses, so the fields cannot drift apart from what Frank receives.
 * The output contains only frames this program made; no third-party traffic is replayed.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later when linked with fv_voc_neo.c (mbelib-neo)  (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../src/fv_engine.h"
#include "../src/fv_voc.h"
#include "../franken/vox_imbe.h"   /* vimbe_decode_air / vimbe_u_to_bits: the 88 info bits P25's network carries */

static int16_t *load_wav8k(const char *p, long *n)
{
    FILE *f = fopen(p, "rb"); if (!f) { perror(p); exit(1); }
    fseek(f, 0, SEEK_END); long sz = ftell(f); fseek(f, 0, SEEK_SET);
    uint8_t *b = malloc((size_t)sz); if (fread(b, 1, (size_t)sz, f) != (size_t)sz) { perror(p); exit(1); } fclose(f);
    long off = 12;
    while (off + 8 <= sz) {
        uint32_t len = b[off + 4] | b[off + 5] << 8 | b[off + 6] << 16 | (uint32_t)b[off + 7] << 24;
        if (!memcmp(b + off, "data", 4)) { *n = len / 2; int16_t *x = malloc(len + 2); memcpy(x, b + off + 8, len); free(b); return x; }
        off += 8 + len;
    }
    fprintf(stderr, "%s: no data chunk\n", p); exit(1);
}

static FILE *OUT; static int NF[3];
static void put_raw(int ty, const uint8_t *by, int nby)
{
    fputc(ty, OUT); fputc((nby * 8) >> 8, OUT); fputc((nby * 8) & 0xFF, OUT); fwrite(by, 1, (size_t)nby, OUT);
    NF[ty]++;
}
static void put(const struct dv_txframe *f)
{
    int nb = f->nbits, nby = (nb + 7) / 8;
    uint8_t by[256]; if (nby > (int)sizeof by) { fprintf(stderr, "frame too long: %d bits\n", nb); exit(1); }
    dv_bits_to_bytes(by, f->bits, nb);
    int ty = f->type == DV_TXF_VOICE ? 1 : f->type == DV_TXF_TERM ? 2 : 0;
    fputc(ty, OUT); fputc(nb >> 8, OUT); fputc(nb & 0xFF, OUT); fwrite(by, 1, (size_t)nby, OUT);
    NF[ty]++;
}

/* ---- P25: the record sequence MMDVMHost rebuilds its LDUs from ---- */
static const uint8_t P25_REC62[22] = { 0x62,0x02,0x02,0x0C,0x0B,0x12,0x64,0x00,0x00,0x80,0,0,0,0,0,0,0,0,0,0,0,0 };
static const uint8_t P25_REC63[14] = { 0x63,0,0,0,0,0,0,0,0,0,0,0,0,0x02 };
static const uint8_t P25_REC6B[22] = { 0x6B,0x02,0x02,0x0C,0x0B,0x12,0x64,0x00,0x00,0x80,0,0,0,0,0,0,0,0,0,0,0,0 };
static const uint8_t P25_REC6C[14] = { 0x6C,0,0,0,0,0,0,0,0,0,0,0,0,0x02 };
static const uint8_t P25_REC67[17] = { 0x67,0xF0,0x9D,0x6A,0,0,0,0,0,0,0,0,0,0,0,0,0x02 };
static const uint8_t P25_REC68[17] = { 0x68,0x19,0xD4,0x26,0,0,0,0,0,0,0,0,0,0,0,0,0x02 };
static const uint8_t P25_REC69[17] = { 0x69,0xE0,0xEB,0x7B,0,0,0,0,0,0,0,0,0,0,0,0,0x02 };
static const uint8_t P25_REC71[17] = { 0x71,0xAC,0xB8,0xA4,0,0,0,0,0,0,0,0,0,0,0,0,0x02 };
static const uint8_t P25_REC72[17] = { 0x72,0x9B,0xDC,0x75,0,0,0,0,0,0,0,0,0,0,0,0,0x02 };
static const uint8_t P25_REC80[17] = { 0x80,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0 };

/* the vocoder's 144-bit air frame -> the 11 bytes of raw IMBE info bits a record carries */
static void p25_imbe88(const uint8_t *air144, uint8_t *out11)
{
    uint16_t u[8]; int e[7]; uint8_t b88[88];
    vimbe_decode_air(air144, u, e);
    vimbe_u_to_bits(u, b88);
    dv_bits_to_bytes(out11, b88, 88);
}
/* one LDU as its nine records. ldu2 = 0 builds 0x62..0x6A with the link control, 1 builds 0x6B..0x73 clear. */
static void p25_ldu(int ldu2, uint32_t src, uint32_t dst, const uint8_t *vb, int nb)
{
    uint8_t r[22];
    const uint8_t *first = ldu2 ? P25_REC6B : P25_REC62, *second = ldu2 ? P25_REC6C : P25_REC63;
    dv_copy(r, first, 22);  p25_imbe88(vb + 0 * nb, r + 10); put_raw(1, r, 22);
    dv_copy(r, second, 14); p25_imbe88(vb + 1 * nb, r + 1);  put_raw(1, r, 14);
    for (int k = 2; k <= 8; k++) {
        uint8_t id = (uint8_t)((ldu2 ? 0x6B : 0x62) + k);
        int len = k == 8 ? 16 : 17;
        if (id == 0x67) dv_copy(r, P25_REC67, 17);
        else if (id == 0x68) dv_copy(r, P25_REC68, 17);
        else if (id == 0x69) dv_copy(r, P25_REC69, 17);
        else if (id == 0x71) dv_copy(r, P25_REC71, 17);
        else if (id == 0x72) dv_copy(r, P25_REC72, 17);
        else { dv_zero(r, 17); r[0] = id; if (len == 17) r[16] = 0x02; }
        if (id == 0x64) { r[1] = 0x00; r[2] = 0x00; }                      /* LCF group voice, MFId standard   */
        if (id == 0x65) { r[1] = (uint8_t)(dst >> 16); r[2] = (uint8_t)(dst >> 8); r[3] = (uint8_t)dst; }
        if (id == 0x66) { r[1] = (uint8_t)(src >> 16); r[2] = (uint8_t)(src >> 8); r[3] = (uint8_t)src; }
        if (id == 0x70) { r[1] = 0x80; r[2] = 0x00; r[3] = 0x00; }         /* ALGID clear, KID 0               */
        p25_imbe88(vb + k * nb, r + (len == 16 ? 4 : 5));
        put_raw(1, r, len);
    }
}

/* ---- NXDN: the 33-byte network form MMDVMHost rebuilds its air frame from ---- */
#define NX_RAN 1                                             /* /etc/mmdvmhost [NXDN] RAN=1                      */
static uint8_t nx_lich(int usc, int option)
{
    uint32_t v = (uint32_t)((1 << 6) | ((usc & 3) << 4) | ((option & 3) << 2) | (0 << 1));  /* RTCH, inbound */
    return (uint8_t)(v | (uint32_t)dv_parity32(v >> 4));
}
/* one SACCH_NS frame carrying a layer-3 message in its FACCH1, as the call setup (VCALL) or release (TX_REL) */
static void nx_msg(int mt, uint32_t src, uint32_t dst, int term)
{
    struct dv_txframe f; uint8_t n33[33]; uint8_t info[96], msg[10];
    dv_zero(n33, 33); dv_zero(msg, 10);
    struct nxdn_l3 m = { mt, 0, 1, 0, src, dst };
    nxdn_l3_put(msg, 9, &m);
    dv_bytes_to_bits(info, msg, 10);                         /* 80 info bits                                    */
    dv_bits_put(info + 80, 12, dv_crc_bits(info, 80, nxdn_facch1_cc.crcpoly, 12, 0xFFFFFFFFu));
    for (int i = 92; i < 96; i++) info[i] = 0;               /* 4 tail bits                                     */
    n33[0] = nx_lich(0 /* SACCH_NS */, 0 /* STEAL_FACCH */);
    dv_bits_to_bytes(n33 + 5, info, 96);                     /* FACCH1 raw: 12 bytes                            */
    f.mode = DV_MODE_NXDN; f.type = term ? DV_TXF_TERM : DV_TXF_HEADER; f.nbits = 264;
    dv_bytes_to_bits(f.bits, n33, 33);
    put(&f);
}
static void nxdn_net(uint32_t src, uint32_t dst, const uint8_t *vb, long nunit, int nvf, int nb)
{
    struct dv_txframe f; uint8_t vcall[9], vcbits[72];
    struct nxdn_l3 m = { NXDN_MT_VCALL, 0, 1, 0, src, dst };
    nxdn_l3_put(vcall, 9, &m);
    dv_bytes_to_bits(vcbits, vcall, 9);
    nx_msg(NXDN_MT_VCALL, src, dst, 0);
    for (long u = 0; u < nunit; u++) {
        uint8_t n33[33], info[26];
        int part = (int)(u & 3);
        dv_zero(n33, 33);
        n33[0] = nx_lich(2 /* SACCH_SS */, 3 /* STEAL_NONE */);
        dv_bits_put(info, 2, (uint32_t)(3 - part));          /* SR_1_4 = 3 carries fragment 0, as MMDVMHost reads */
        dv_bits_put(info + 2, 6, (uint32_t)NX_RAN);
        dv_copy(info + 8, vcbits + 18 * part, 18);
        dv_bits_to_bytes(n33 + 1, info, 26);                 /* 26 bits -> 4 bytes, the low 6 left zero          */
        for (int j = 0; j < 4; j++) {                        /* 49-bit parameter sets at bit 0 and bit 49        */
            uint8_t half[112]; int which = j >> 1, slot = j & 1;
            if (!slot) dv_zero(half, 112);
            else dv_bytes_to_bits(half, n33 + 5 + 14 * which, 14);
            dv_copy(half + 49 * slot, vb + ((size_t)u * nvf + j) * nb, 49);
            dv_bits_to_bytes(n33 + 5 + 14 * which, half, 112);
        }
        f.mode = DV_MODE_NXDN; f.type = DV_TXF_VOICE; f.nbits = 264;
        dv_bytes_to_bits(f.bits, n33, 33);
        put(&f);
    }
    nx_msg(NXDN_MT_TX_REL, src, dst, 1);
}

/* ---- M17: the 46 mode bytes of every stream packet; tools/dv_send.py wraps them in 'M17 ' | SID | ... | CRC ---- */
static void m17_net(const char *call, const char *to, int can, const uint8_t *vb, long nunit)
{
    struct dv_tx t;
    dv_tx_m17_begin(&t, call, to, can);                      /* LSF: DST | SRC | TYPE 0x0005 | META | CRC-16     */
    for (long u = 0; u < nunit; u++) {
        uint8_t rec[46];
        dv_copy(rec, t.lsf, 28);                             /* the network form carries no LSF CRC of its own   */
        uint16_t fn = (uint16_t)(u & 0x7FFF);                /* end-of-stream bit left clear: dv_send.py sets it */
        rec[28] = (uint8_t)(fn >> 8); rec[29] = (uint8_t)fn;
        dv_copy(rec + 30, vb + (size_t)u * 16, 16);          /* two Codec 2 3200 frames, 8 bytes each             */
        put_raw(1, rec, 46);
    }
}

int main(int argc, char **argv)
{
    if (argc < 6) { fprintf(stderr, "usage: fv_dvnet dmr|p25|nxdn|m17 SPEECH8K.wav SRC DST OUT.frames [REPEAT]\n"
                                    "       m17: SRC and DST are callsigns (e.g. N0CALL ALL), not numeric ids\n"); return 2; }
    const char *ms = argv[1], *wav = argv[2], *out = argv[5];
    int rep = argc > 6 ? atoi(argv[6]) : 1; if (rep < 1) rep = 1;
    int mode = !strcmp(ms, "dmr") ? DV_MODE_DMR : !strcmp(ms, "p25") ? DV_MODE_P25 : !strcmp(ms, "nxdn") ? DV_MODE_NXDN :
               !strcmp(ms, "m17") ? DV_MODE_M17 : 0;
    if (!mode) { fprintf(stderr, "mode must be dmr, p25, nxdn or m17 (ysf: use fv_ysfnet)\n"); return 2; }
    /* M17 addresses are callsigns; everything else is a numeric id, and strtoul on "N0CALL" would quietly be 0 */
    uint32_t src = mode == DV_MODE_M17 ? 0 : (uint32_t)strtoul(argv[3], 0, 0);
    uint32_t dst = mode == DV_MODE_M17 ? 0 : (uint32_t)strtoul(argv[4], 0, 0);

    struct dv_vocoder *voc = fv_voc_neo();
    if (!voc || !voc->encode) { fprintf(stderr, "no encoder\n"); return 1; }
    int codec = fv_tx_codec(mode), nb = fv_codec_bits(codec), nvf = fv_codec_frames(mode);
    if (mode == DV_MODE_NXDN) { codec = DV_VC_AMBE2_49; nb = 49; nvf = 4; }   /* the network form is FEC-free */

    long n1; int16_t *s1 = load_wav8k(wav, &n1);
    long n = n1 * rep;
    long nunit = (n + 160L * nvf - 1) / (160L * nvf);            /* transmit frames: nvf x 20 ms of speech each   */
    long nvc = nunit * nvf;                                      /* vocoder frames in all                         */
    int16_t *s = calloc((size_t)(nvc * 160 + 16), sizeof *s);
    for (long i = 0; i < n; i++) s[i] = s1[i % n1];

    uint8_t *vb = malloc((size_t)nvc * (size_t)nb);              /* one bit per byte, as the engine keeps them    */
    voc->reset(voc->state, -1 - codec);
    for (long k = 0; k < nvc; k++) voc->encode(voc->state, codec, s + 160 * k, 160, vb + (size_t)k * nb, nb);

    OUT = fopen(out, "wb"); if (!OUT) { perror(out); return 1; }
    struct dv_tx t; struct dv_txframe f;
    if (mode == DV_MODE_DMR) {
        dv_tx_dmr_begin(&t, 1, src, dst);                        /* colour code 1, as /etc/mmdvmhost [DMR]        */
        for (int i = 0; i < 3; i++) { dv_tx_dmr_lc(&t, 0, &f); put(&f); }   /* a real voice LC header repeats      */
        for (long u = 0; u < nunit; u++) { dv_tx_dmr_voice(&t, vb + (size_t)u * nvf * nb, &f); put(&f); }
        for (int i = 0; i < 2; i++) { dv_tx_dmr_lc(&t, 1, &f); put(&f); }
    } else if (mode == DV_MODE_P25) {
        long u;
        for (u = 0; u < nunit; u++)
            p25_ldu((int)(u & 1), src, dst, vb + (size_t)u * nvf * nb, nb);
        if (u & 1)                                               /* LDU1 and LDU2 go in pairs: finish the pair    */
            p25_ldu(1, src, dst, vb + (size_t)(u - 1) * nvf * nb, nb);
        put_raw(2, P25_REC80, 17);
    } else if (mode == DV_MODE_NXDN) {
        nxdn_net(src, dst, vb, nunit, nvf, nb);
    } else {
        m17_net(argv[3], argv[4], 0, vb, nunit);                 /* CAN 0, as /etc/mmdvmhost [M17] and the engine */
    }
    fclose(OUT);
    printf("%s: %d setup + %d voice + %d release frames, %ld vocoder frames of %d bits (%s)\n",
           out, NF[0], NF[1], NF[2], nvc, codec == DV_VC_C2_3200 ? 64 : nb, codec == DV_VC_AMBE2_72 ? "AMBE+2 72" :
           codec == DV_VC_IMBE_144 ? "IMBE 144" : codec == DV_VC_AMBE2_49 ? "AMBE+2 49" :
           codec == DV_VC_C2_3200 ? "Codec 2 3200" : "?");
    return 0;
}
