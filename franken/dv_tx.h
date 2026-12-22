/* dv_tx.h - digital-voice transmit framing for FRANKEN: logical call data + voice payload frames -> air frames (bits)
 * for DMR, P25, NXDN, YSF (V/D 2) and M17, plus the 4FSK baseband modulator (dibits -> 24 kHz audio).
 * The voice frames reproduce FRANKEN-Verter v0.22's transmitter bit for bit. Its CALL SETUP did not, and this
 * file copied that too until 2026-12-12: v0.22 sent one DMR LC header, P25 LDU1 / LDU2 with no HDU and no TDU,
 * NXDN voice frames with no VCALL announcement and no TX_REL, and M17 with no preamble and no EOT. Our own
 * receiver names every one of those frames and uses them to open and close a call, so the transmitter was
 * missing the frames its own receiver wanted - invisible in a loopback, because the receiver also starts on a
 * late voice frame and ends on a timeout. dv_tx_p25_hdu / dv_tx_p25_tdu / dv_tx_nxdn_msg / dv_tx_m17_pre /
 * dv_tx_m17_eot add them; src/fv_engine.h's FV_TX_HEADER and FV_TX_TERM emit them, repeated to cover the
 * transmitter's start-up (fv_engine.h FV_HDR_*).
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * Algorithm sources: the frame layers dv_dmr.h (ETSI TS 102 361-1/-2), dv_p25.h (TIA-102.BAAA-A), dv_nxdn.h (NXDN TS 1-A),
 * dv_ysf.h (measured), dv_m17.h (M17 spec); modulator: raised-cosine pulse shaping (TIA-102.BAAA-A 9.3 / M17 1.3 RRC).
 * Header-only, no libc.
 */
#ifndef DV_TX_H
#define DV_TX_H
#include "dv_dmr.h"
#include "dv_p25.h"
#include "dv_nxdn.h"
#include "dv_ysf.h"
#include "dv_m17.h"
#include "dv_vocoder.h"

enum { DV_MODE_NONE = 0, DV_MODE_DMR, DV_MODE_P25, DV_MODE_NXDN, DV_MODE_YSF, DV_MODE_M17, DV_MODE_DSTAR,
       DV_MODE_POCSAG };   /* POCSAG is RECEIVE ONLY: nothing in this file builds it, and fv_engine.h's mode
                            * logic is bounded by DV_MODE_M17, so it never reaches the transmit path.    */
enum { DV_TXF_HEADER = 0, DV_TXF_VOICE, DV_TXF_TERM, DV_TXF_LSF };
struct dv_txframe { uint8_t mode, type, seq; uint16_t nbits; uint8_t bits[1728]; };

struct dv_tx {
    int mode, n;                     /* frames sent so far (voice)                                             */
    /* DMR */ int cc, flco; uint32_t src, dst; uint8_t emb[4][32];
    /* P25 */ int nac;
    /* NXDN */ int ran; uint8_t vcall[9];
    /* YSF */ char call[11], to[11]; int dgid;
    /* M17 */ uint8_t lsf[30]; uint16_t fn;
};

static inline void dv__pad10(char *d, const char *s) { int i = 0; for (; i < 10 && s[i]; i++) d[i] = s[i]; for (; i < 10; i++) d[i] = ' '; d[10] = 0; }

/* ---- DMR: header, voice A-F (repeating), terminator with LC ---- */
static inline void dv_tx_dmr_begin(struct dv_tx *t, int cc, uint32_t src, uint32_t dst)
{
    t->mode = DV_MODE_DMR; t->n = 0; t->cc = cc; t->flco = 0; t->src = src; t->dst = dst;
    struct dmr_lc l = { 0, 0, 0, 0, dst, src }; uint8_t lc[9]; dmr_lc_pack(&l, lc);
    dmr_emblc_enc(lc, t->emb);
}
/* after dv_tx_dmr_begin: a private (unit to unit) call instead of a group call (FLCO 3) */
static inline void dv_tx_dmr_private(struct dv_tx *t)
{
    t->flco = 3;
    struct dmr_lc l = { 0, 3, 0, 0, t->dst, t->src }; uint8_t lc[9]; dmr_lc_pack(&l, lc);
    dmr_emblc_enc(lc, t->emb);
}
static inline void dv_tx_dmr_lc(struct dv_tx *t, int term, struct dv_txframe *f)
{
    struct dmr_lc l = { 0, t->flco, 0, 0, t->dst, t->src };
    f->mode = DV_MODE_DMR; f->type = term ? DV_TXF_TERM : DV_TXF_HEADER; f->nbits = 264; f->seq = 0;
    dmr_build_lc(f->bits, &l, t->cc, term ? DMR_DT_TERM_LC : DMR_DT_VOICE_LC, DMR_SYNC_MS_DATA);
}
static inline void dv_tx_dmr_voice(struct dv_tx *t, const uint8_t *ambe216, struct dv_txframe *f)
{
    static const uint8_t lcss[6] = { 0, 1, 3, 3, 2, 0 };
    int seq = t->n % 6;
    f->mode = DV_MODE_DMR; f->type = DV_TXF_VOICE; f->nbits = 264; f->seq = (uint8_t)seq;
    dmr_build_voice(f->bits, ambe216, seq, t->cc, 0, lcss[seq], (seq >= 1 && seq <= 4) ? t->emb[seq - 1] : 0, DMR_SYNC_MS_VOICE);
    t->n++;
}

/* ---- P25: LDU1 / LDU2 alternating, status symbols 00, LC group voice, ES clear ---- */
static inline void dv_tx_p25_begin(struct dv_tx *t, int nac, uint32_t src, uint32_t dst)
{ t->mode = DV_MODE_P25; t->n = 0; t->nac = nac; t->src = src; t->dst = dst; }
static inline void dv_tx_p25_ldu(struct dv_tx *t, const uint8_t *const *vc9, struct dv_txframe *f)
{
    int ldu2 = t->n & 1;
    uint8_t lcs[12]; dv_zero(lcs, 12);
    if (!ldu2) p25_lc_voice(lcs, 0, 0, 0, t->dst, t->src);
    else lcs[9] = 0x80;                                    /* MI 0 (72 bits), ALGID 0x80 (clear), KID 0       */
    f->mode = DV_MODE_P25; f->type = DV_TXF_VOICE; f->nbits = P25_LDU_BITS; f->seq = (uint8_t)ldu2;
    p25_build_ldu(f->bits, t->nac, ldu2, vc9, lcs, 0, 0);
    t->n++;
}

/* Header Data Unit (DUID 0) and Terminator (DUID 3). FRANKEN v0.22 sent neither, and this transmitter copied
 * that: a P25 transmission began with an LDU1 and ended by simply stopping. Our OWN receiver names both
 * (dv_rx.h DV_FT_P25_HDU, and P25_DUID_TDU sets end = 1), so the transmitter never produced the frames the
 * receiver uses to open and close a call - and a loopback test still passed, because the receiver starts on a
 * late LDU1 and ends on a timeout. Measured consequence on the air, 2026-12-12: a receiver that needs the call
 * setup gets nothing it can use.
 *   HDU data bits 770 (p25_raw_len(770) = 792 = P25_HDU_BITS), TDU 140 (-> 144). The HDU's 15 info bytes are
 * MI 0-8, MFID 9, ALGID 10, KID 11-12, TGID 13-14 (p25_hdu_dec's out15); ALGID 0x80 = clear, as the LDU2 ES. */
static inline void dv_tx_p25_hdu(struct dv_tx *t, struct dv_txframe *f)
{
    uint8_t data[770], in15[15];
    dv_zero(data, 770); dv_zero(in15, 15);
    in15[10] = 0x80;                                       /* ALGID: clear (MI, MFID, KID all zero)            */
    in15[13] = (uint8_t)(t->dst >> 8); in15[14] = (uint8_t)t->dst;        /* TGID                              */
    p25_put_fs_nid(data, t->nac, P25_DUID_HDU);
    p25_hdu_enc(data, in15);
    f->mode = DV_MODE_P25; f->type = DV_TXF_HEADER; f->nbits = P25_HDU_BITS; f->seq = 0;
    p25_insert_status(data, 770, f->bits, 0);
}
static inline void dv_tx_p25_tdu(struct dv_tx *t, struct dv_txframe *f)
{
    uint8_t data[140];
    dv_zero(data, 140);
    p25_put_fs_nid(data, t->nac, P25_DUID_TDU);            /* FS + NID, then the null field                    */
    f->mode = DV_MODE_P25; f->type = DV_TXF_TERM; f->nbits = P25_TDU_BITS; f->seq = 0;
    p25_insert_status(data, 140, f->bits, 0);
}

/* ---- NXDN: voice frames (LICH RTCH, SACCH superframe, voice in both halves, inbound), SACCH VCALL ---- */
static inline void dv_tx_nxdn_begin(struct dv_tx *t, int ran, uint32_t src, uint32_t dst)
{
    t->mode = DV_MODE_NXDN; t->n = 0; t->ran = ran; t->src = src; t->dst = dst;
    struct nxdn_l3 m = { NXDN_MT_VCALL, 0, 1, 0, src, dst };
    nxdn_l3_put(t->vcall, 9, &m);
}
static inline void dv_tx_nxdn_voice(struct dv_tx *t, const uint8_t *v288, struct dv_txframe *f)
{
    uint8_t *b = f->bits; int part = t->n & 3;
    f->mode = DV_MODE_NXDN; f->type = DV_TXF_VOICE; f->nbits = 384; f->seq = (uint8_t)part;
    dv_bits_put(b, 20, NXDN_FSW);
    /* RDCH because this is a conventional channel, not a trunked one (TS 1-A 4.2.1 / 4.3.1.3); SACCH superframe
     * with no steal is table 5.2-2's inbound "Voice Call Transmission: superframe SACCH, VCH Only". */
    struct nxdn_lich l = { NXDN_RFCT_RDCH, NXDN_USC_SACCH_SS, NXDN_STEAL_NONE, NXDN_DIR_INBOUND };
    nxdn_lich_put(b, &l);
    uint8_t vb[72], info[26]; dv_bytes_to_bits(vb, t->vcall, 9);
    nxdn_sacch_sf(info, t->ran, vb, part);
    nxdn_cc_enc(&nxdn_sacch_cc, info, b + 36);
    dv_copy(b + 96, v288, 288);
    nxdn_scramble(b);
    t->n++;
}

/* The single non-superframe frame that announces the call at the start (VCALL) and releases it at the end
 * (TX_REL). TS 1-A 4.3.2.2 and figure 4.3-8: on an RTCH/RDCH voice call "a superframe structure in a 4-frame
 * unit is adopted during transmission, and **non-superframe structure in a single frame unit is adopted at the
 * beginning and end of transmission**" - SA(Single), then 1/4 2/4 3/4 4/4 superframes, then SA(Single). Table
 * 5.2-2's inbound setting for that frame is "Voice Call Transmission: non-superframe SACCH, two FACCH1s", so the
 * layer-3 message rides both FACCH1 halves (TX_REL is an FA1/FA2 message in table 6.4-1 and is never carried in
 * a SACCH at all) while the SACCH carries a single 18-bit message of its own.
 *
 * This is defect NXDN-1 (docs/HEADERS.md section 5 - read 5.4 before crediting it with the 2026-12-14 on-air
 * result, which turned out not to say what it was read as saying). Until 2026-12-15 this
 * frame claimed LICH USC = SACCH **superframe** and filled its SACCH with one quarter of the 72-bit VCALL under
 * a counting-down structure field - a superframe fragment inside a frame that is not part of a superframe. The
 * RF channel type was RTCH, a trunked system's traffic channel, on a conventional channel.
 *
 * The voice frames carry the VCALL too, spread over the four-frame superframe, so a receiver can reach the same
 * call in 320 ms by late entry; this frame tells it in 80 ms, and it is what a receiver keying its header and
 * terminator handling off the LICH actually looks for. TX_REL had no transmitter at all before 2026-12-12. */
/* ---- NXDN preamble: the specification's own remedy for a transmitter whose first frames are not caught ----
 * TS 1-A 4.4.3: "Preamble shall be appended at the start of transmission on an RDCH to facilitate an initial
 * synchronization capture in receivers. The length of Preamble is defined as 24 bits, but a longer Preamble is
 * also acceptable. A symbol pattern in this case shall repeatedly employ the pattern of '+3 +3 -3 -3'." So the
 * LONGER preamble is explicitly permitted, the quoted pattern is the one for it (not table 4.4-1's 24-bit word
 * 0x5775FD, which is the minimum-length form), and "initial synchronization capture" is exactly what we are
 * short of: the hotspot has only ever entered a Frank NXDN call by LATE ENTRY, never on the VCALL header.
 *
 * Carries no FSW. The preamble precedes the first frame's sync word (figure 4.4-5: "P 24 or more | FSW 20 |
 * LICH 16 | ..."), so there is nothing here to frame - and therefore nothing to scramble either: nxdn_scramble
 * runs from bit 20, which is where a real frame's payload starts, and there is no such boundary in a dotting
 * pattern. Deliberately NOT calling it is what keeps the pattern on the air as the four symbols the spec names.
 *
 * With dv_dibit_level's {+1, +3, -1, -3} a symbol is two array bits: +3 = (0,1) and -3 = (1,1). This is also the
 * cheapest frame the engine can emit - no CRC, no convolutional encoder, no interleave, no scrambler - which is
 * the whole reason it is affordable where repeating the VCALL frame is not (see FV_PRE_NXDN in fv_engine.h). */
static inline void dv_tx_nxdn_pre(struct dv_txframe *f)
{
    f->mode = DV_MODE_NXDN; f->type = DV_TXF_HEADER; f->nbits = NXDN_FRAME_BITS; f->seq = 0;
    for (int i = 0; i < NXDN_FRAME_BITS; i += 8) {
        f->bits[i + 0] = 0; f->bits[i + 1] = 1;      /* +3 */
        f->bits[i + 2] = 0; f->bits[i + 3] = 1;      /* +3 */
        f->bits[i + 4] = 1; f->bits[i + 5] = 1;      /* -3 */
        f->bits[i + 6] = 1; f->bits[i + 7] = 1;      /* -3 */
    }
}
static inline void dv_tx_nxdn_msg(struct dv_tx *t, int mt, struct dv_txframe *f)
{
    uint8_t *b = f->bits, info[26], msg[9], mb[80];
    struct nxdn_l3 m = { mt, 0, 1, 0, t->src, t->dst };
    struct nxdn_lich l = { NXDN_RFCT_RDCH, NXDN_USC_SACCH_NS, NXDN_STEAL_FACCH1_BOTH, NXDN_DIR_INBOUND };
    int part = t->n & 3;
    f->mode = DV_MODE_NXDN; f->type = mt == NXDN_MT_TX_REL ? DV_TXF_TERM : DV_TXF_HEADER; f->nbits = 384;
    f->seq = (uint8_t)part;
    dv_bits_put(b, 20, NXDN_FSW);
    nxdn_lich_put(b, &l);
    /* "usually an idle and not interesting apart from the RAN" is exactly what a receiver expects here: IDLE is
     * the one call-control message short enough for 18 bits (one octet, figure 6.4-41). */
    nxdn_sacch_ns(info, t->ran, NXDN_MT_IDLE);
    nxdn_cc_enc(&nxdn_sacch_cc, info, b + 36);
    nxdn_l3_put(msg, 9, &m);
    dv_bytes_to_bits(mb, msg, 9);                          /* 72 of the 80 FACCH1 bits; the rest stay zero     */
    for (int i = 72; i < 80; i++) mb[i] = 0;
    for (int h = 0; h < 2; h++) nxdn_cc_enc(&nxdn_facch1_cc, mb, b + 96 + 144 * h);
    nxdn_scramble(b);
    return;
}

/* ---- YSF V/D mode 2: header, voice frames (FN 0..7), terminator ---- */
static inline void dv_tx_ysf_begin(struct dv_tx *t, const char *call, const char *to)
{ t->mode = DV_MODE_YSF; t->n = 0; t->dgid = 0; dv__pad10(t->call, call); dv__pad10(t->to, to); }
static inline void dv__ysf_common(uint8_t *b, const uint8_t *fich4)
{ dv_bits_put64(b, 40, YSF_SYNC); ysf_fich_encode(fich4, b); }
static inline void dv_tx_ysf_hdr(struct dv_tx *t, int term, struct dv_txframe *f)
{
    /* FICH, MEASURED off the air from two transmitters the hotspot decodes (2026-12-12, docs/ONAIR_20261212.md):
     * an FT2D terminator reads A0 06 02 00 and an MMDVMHost header 20 07 16 00. Both carry BN = BT = 0 and
     * FN = 0 with the same FT as their voice frames. This used to send A2 / 22 with byte 1 = 0x62, which is
     * BN = 2, BT = 1, FN = 4, FT = 2: block 2 of 0, frame 4 of 2. No real transmitter sends that, and MMDVMHost
     * dropped every Frank transmission without one line in its log while decoding the FT2D beside it at 0.3 %
     * BER. FT = 7 here matches dv_tx_ysf_voice's own FN/FT byte below; keep the two together. */
    uint8_t fich[4] = { (uint8_t)(term ? 0xA0 : 0x20), 0x07, 0x02, (uint8_t)(t->dgid & 0x7F) }, csd1[20], csd2[20];
    for (int i = 0; i < 10; i++) { csd1[i] = (uint8_t)t->to[i]; csd1[10 + i] = (uint8_t)t->call[i]; }
    for (int i = 0; i < 20; i++) csd2[i] = ' ';
    f->mode = DV_MODE_YSF; f->type = term ? DV_TXF_TERM : DV_TXF_HEADER; f->nbits = 960; f->seq = 0;
    dv__ysf_common(f->bits, fich);
    ysf_dch_encode(f->bits, 0, 72, csd1); ysf_dch_encode(f->bits, 72, 72, csd2);
}
static inline void dv_tx_ysf_voice(struct dv_tx *t, const uint8_t *const *a49x5, struct dv_txframe *f)
{
    int fn = t->n & 7;
    /* byte 0 was 0x62 - BN = 2 where the FT2D and MMDVMHost both send 0 (60 xx 02 00 / 60 xx 16 00). Measured. */
    uint8_t fich[4] = { 0x60, (uint8_t)(fn << 3 | 7), 0x02, (uint8_t)(t->dgid & 0x7F) }, dch[10];
    for (int i = 0; i < 10; i++) dch[i] = fn == 0 ? (uint8_t)t->to[i] : fn == 1 ? (uint8_t)t->call[i] : (uint8_t)' ';
    f->mode = DV_MODE_YSF; f->type = DV_TXF_VOICE; f->nbits = 960; f->seq = (uint8_t)fn;
    dv__ysf_common(f->bits, fich);
    ysf_dch_encode(f->bits, 0, 40, dch);
    for (int k = 0; k < 5; k++) ysf_vd2_voice_encode(f->bits, k, a49x5[k]);
    t->n++;
}

/* ---- M17 stream: LSF (TYPE 0x0005: stream, voice 3200, CAN 0), stream frames, terminator (Codec 2 silence, end) ---- */
static const uint8_t dv_m17_c2_silence[8] = { 0x01, 0x00, 0x09, 0x43, 0x9C, 0xE4, 0x21, 0x08 };
static inline void dv_tx_m17_begin(struct dv_tx *t, const char *call, const char *to, int can)
{
    t->mode = DV_MODE_M17; t->n = 0; t->fn = 0;
    dv_zero(t->lsf, 30);
    m17_call_encode(to, t->lsf); m17_call_encode(call, t->lsf + 6);
    uint16_t type = (uint16_t)(0x0005 | (can & 15) << 7);
    t->lsf[12] = (uint8_t)(type >> 8); t->lsf[13] = (uint8_t)type;
    uint16_t c = m17_crc(t->lsf, 28); t->lsf[28] = (uint8_t)(c >> 8); t->lsf[29] = (uint8_t)c;
}
static inline void dv_tx_m17_lsf(struct dv_tx *t, struct dv_txframe *f)
{
    f->mode = DV_MODE_M17; f->type = DV_TXF_LSF; f->nbits = 384; f->seq = 0;
    dv_bits_put(f->bits, 16, M17_SYNC_LSF); m17_lsf_encode(t->lsf, f->bits + 16);
}
/* Preamble (M17 spec 1.3): alternating +3 / -3 symbols for one frame time, so the transmitter's ramp-up lands
 * on it instead of on the LSF. With dv_dibit_level's mapping (01 = +3, 11 = -3) that is the bit pattern 0111
 * repeated, i.e. 0x77 bytes. Nothing sent a preamble before: the LSF was the first thing on the air, at the
 * moment the modulator is still settling. */
static inline void dv_tx_m17_pre(struct dv_txframe *f)
{
    f->mode = DV_MODE_M17; f->type = DV_TXF_HEADER; f->nbits = M17_FRAME_BITS; f->seq = 0;
    for (int i = 0; i < M17_FRAME_BITS; i += 16) dv_bits_put(f->bits + i, 16, 0x7777u);
}
/* End of transmission: the EOT sync word for a whole frame (M17 spec 1.3). */
static inline void dv_tx_m17_eot(struct dv_txframe *f)
{
    f->mode = DV_MODE_M17; f->type = DV_TXF_TERM; f->nbits = M17_FRAME_BITS; f->seq = 0;
    for (int i = 0; i < M17_FRAME_BITS; i += 16) dv_bits_put(f->bits + i, 16, M17_SYNC_EOT);
}
static inline void dv_tx_m17_stream(struct dv_tx *t, const uint8_t *data16, int last, struct dv_txframe *f)
{
    int cnt = t->n % 6; uint8_t lich[6];
    for (int i = 0; i < 5; i++) lich[i] = t->lsf[5 * cnt + i];
    lich[5] = (uint8_t)(cnt << 5);
    uint8_t sil[16];
    if (!data16) { for (int i = 0; i < 16; i++) sil[i] = dv_m17_c2_silence[i & 7]; data16 = sil; }
    f->mode = DV_MODE_M17; f->type = last ? DV_TXF_TERM : DV_TXF_VOICE; f->nbits = 384; f->seq = (uint8_t)cnt;
    dv_bits_put(f->bits, 16, M17_SYNC_STREAM);
    m17_stream_encode(lich, (uint16_t)((t->fn & 0x7FFF) | (last ? 0x8000 : 0)), data16, f->bits + 16);
    t->fn++; t->n++;
}

/* ---- 4FSK modulator: dibit -> symbol level (01 +3, 00 +1, 10 -1, 11 -3), root-raised-cosine pulses (the receive
 * filter's taps, dv_taps.h: transmit RRC x receive RRC = raised cosine, no inter-symbol interference) at 24 kHz.
 * Output sign as the golden files: +3 = negative sample. Outer level per mode = FRANKEN v0.22's TX audio level
 * (measured on tests/golden/franken/tx/ WAVs, 99th percentile), so the deviation the radio makes stays the same. ---- */
#include "dv_taps.h"
static inline int dv_dibit_level(int d) { static const int8_t lv[4] = { 1, 3, -1, -3 }; return lv[d & 3]; }
struct dv_mod {
    int sps, nt; const float *h; float amp;      /* amp: sample value of a +-1 level step                            */
    float z[96]; int zp, ph;                     /* symbol impulses (history at the symbol rate)                     */
    void (*out)(void *ctx, int16_t s); void *ctx;
};
/* dv_mod's sample value for the +3 symbol, per DV_MODE_*. These are the modulator's own units and they are NOT
 * proportional to the modes' deviations - the transmit path divides this out and multiplies the deviation back
 * in (fv_engine.h fv_tx_f32), so the only thing that matters is that both sides read the SAME table. It used to
 * be written twice, here and there; one table indexed by mode, written twice, is how a day was lost on 12-12
 * (docs/LESSONS.md). */
static const int16_t dv_mod_a3[7] = { 0, 1800, 2160, 900, 2600, 1840, 0 };
static inline void dv_mod_init(struct dv_mod *m, int mode, void (*out)(void *, int16_t), void *ctx)
{
    const int16_t *a3 = dv_mod_a3;
    for (int i = 0; i < 96; i++) m->z[i] = 0;
    m->sps = mode == DV_MODE_NXDN ? 10 : 5; m->h = mode == DV_MODE_NXDN ? dv_rrc2400 : dv_rrc4800;
    m->nt = mode == DV_MODE_NXDN ? 81 : 41; m->zp = 0; m->ph = 0;
    m->amp = -(float)a3[mode > 0 && mode < 7 ? mode : 1] / 3.f;
    m->out = out; m->ctx = ctx;
}
static inline void dv__mod_sym(struct dv_mod *m, float lev)
{
    m->z[m->zp] = lev; m->zp = (m->zp + 1) % 96;
    int ns = (m->nt + m->sps - 1) / m->sps + 1;                 /* symbols under the filter                          */
    for (int k = 0; k < m->sps; k++) {                          /* output sample k after the newest impulse          */
        float y = 0;
        for (int j = 0; j < ns; j++) {
            int t = k + j * m->sps; if (t >= m->nt) break;
            y += m->h[t] * m->z[(m->zp - 1 - j + 96) % 96];
        }
        float v = y * (float)m->sps * m->amp;
        if (v > 32000.f) v = 32000.f;
        if (v < -32000.f) v = -32000.f;
        m->out(m->ctx, (int16_t)v);
    }
}
static inline void dv_mod_frame(struct dv_mod *m, const uint8_t *bits, int nbits)
{ for (int i = 0; i + 1 < nbits; i += 2) dv__mod_sym(m, (float)dv_dibit_level(bits[i] << 1 | bits[i + 1])); }
static inline void dv_mod_flush(struct dv_mod *m) { for (int i = 0; i < 10; i++) dv__mod_sym(m, 0.f); }
/* one transmit frame: DMR direct mode sends one 27.5 ms burst per 60 ms (its time slot), the carrier unmodulated in
 * the other slot (156 symbols); the other modes are continuous */
static inline void dv_mod_txframe(struct dv_mod *m, const struct dv_txframe *f)
{
    dv_mod_frame(m, f->bits, f->nbits);
    if (f->mode == DV_MODE_DMR) for (int i = 0; i < 288 - 132; i++) dv__mod_sym(m, 0.f);
}
/* ---- a whole test transmission without a vocoder (fixed voice frames, dv_voice_test_frame): header / LSF, nvoice
 * voice frames, terminator where the mode's transmitter sends one. emit() gets every frame in transmit order. ---- */
struct dv_txparam { int cc, nac, ran, can; uint32_t src, dst; const char *call, *to; };
static inline void dv_tx_test_call(int mode, const struct dv_txparam *p, int nvoice, struct dv_txframe *f,
                                   void (*emit)(void *, const struct dv_txframe *), void *ctx)
{
    struct dv_tx t; uint8_t v[1296];
    switch (mode) {
    case DV_MODE_DMR:
        dv_tx_dmr_begin(&t, p->cc, p->src, p->dst); dv_tx_dmr_lc(&t, 0, f); emit(ctx, f);
        dv_voice_test_frame(DV_VC_AMBE2_72, v, 216);
        for (int i = 0; i < nvoice; i++) { dv_tx_dmr_voice(&t, v, f); emit(ctx, f); }
        dv_tx_dmr_lc(&t, 1, f); emit(ctx, f); break;
    case DV_MODE_P25: {
        dv_tx_p25_begin(&t, p->nac, p->src, p->dst); dv_voice_test_frame(DV_VC_IMBE_144, v, 1296);
        const uint8_t *vc[9]; for (int j = 0; j < 9; j++) vc[j] = v + 144 * j;
        for (int i = 0; i < nvoice; i++) { dv_tx_p25_ldu(&t, vc, f); emit(ctx, f); }
        break; }
    case DV_MODE_NXDN:
        dv_tx_nxdn_begin(&t, p->ran, p->src, p->dst); dv_voice_test_frame(DV_VC_AMBE2_72, v, 288);
        for (int i = 0; i < nvoice; i++) { dv_tx_nxdn_voice(&t, v, f); emit(ctx, f); }
        break;
    case DV_MODE_YSF: {
        dv_tx_ysf_begin(&t, p->call, p->to); dv_tx_ysf_hdr(&t, 0, f); emit(ctx, f);
        dv_voice_test_frame(DV_VC_AMBE2_49, v, 245);
        const uint8_t *a[5]; for (int j = 0; j < 5; j++) a[j] = v + 49 * j;
        for (int i = 0; i < nvoice; i++) { dv_tx_ysf_voice(&t, a, f); emit(ctx, f); }
        dv_tx_ysf_hdr(&t, 1, f); emit(ctx, f); break; }
    case DV_MODE_M17: {
        uint8_t by[16]; dv_tx_m17_begin(&t, p->call, p->to, p->can); dv_tx_m17_lsf(&t, f); emit(ctx, f);
        dv_voice_test_frame(DV_VC_C2_3200, v, 128); dv_bits_to_bytes(by, v, 128);
        for (int i = 0; i < nvoice; i++) { dv_tx_m17_stream(&t, by, 0, f); emit(ctx, f); }
        dv_tx_m17_stream(&t, 0, 1, f); emit(ctx, f); break; }
    }
}
#endif
