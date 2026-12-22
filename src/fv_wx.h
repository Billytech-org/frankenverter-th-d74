/* fv_wx.h - WIRES-X v1 on the radio (docs/WIRESX.md "Built"): the two blocks the ARM and the DSP share, and the
 * ARM's air coder for one YSF Data FR frame.
 *
 * WHO DOES WHAT. The ARM does every byte (franken/dv_wiresx.h: the message, its framing, reassembly and parsing)
 * and also the air coding, so that the DSP's part is a copy: at a YSF key-up it takes up to FVW_TX_MAX ready-made
 * 960-bit frames from the TX block and modulates them instead of voice (src/fv_engine.h fv__tx_hdr), and on receive
 * it decodes the two data channels of every Data FR frame it hears and puts them in the RX ring
 * (dsp/hook/fv_hook.c fv__wx_rx). Nothing else changes for the DSP, and nothing changes for the other modes.
 *
 * THE TX BLOCK (ARM writes, DSP reads), 0xC016E200, in the ARM patch's fixed header (arm/patch/patch.ld):
 *   seq odd while the ARM writes it; even, n > 0 and chk right = ARMED. The DSP takes it at a YSF key-up and answers
 *   with ack = seq in the RX block, and the ARM disarms when it sees that (one command per PTT press).
 * THE RX RING (DSP writes, ARM reads), 0xC016E600: a header line {magic, wr, ack} and FVW_RING slots of 64 bytes.
 *   The DSP writes a slot, its index and check word, writes the line back, then advances wr and writes the header
 *   back. The ARM accepts a slot only if its index is the one expected and its check word matches, so a slot read
 *   while the DSP was rewriting it is dropped (and the reassembler then sees a hole, never a wrong byte).
 * Each block has its own 128-byte lines (the DSP's L2 works a whole line at a time), and neither side ever writes
 * the other side's block: the magics come from the ARM image's initialised data, as fv_csb's does (src/fv_csb.h),
 * so a DSP running beside an older ARM patch finds no magic and does nothing at all.
 *
 * THE AIR CODER is written here rather than taken from franken/dv_ysf.h because that one builds bit arrays on the
 * stack (ysf__cc_enc: 600 bytes, ysf_crc: 256) and the ARM patch holds every function to 256 bytes (audit B18).
 * This one writes the packed frame directly and keeps nothing bigger than 23 bytes; tests/wiresx_test.c proves it
 * bit-exact against dv_wiresx.h's wx_frame_air for every frame of every command and reply it builds.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#ifndef FV_WX_H
#define FV_WX_H
#include <stdint.h>
#include "fv_pick.h"                                 /* FVP_NOINLINE */

#define FVW_TX_ADDR    0xC016E200u                 /* arm/patch/patch.ld asserts fv_wxtx lands here               */
#define FVW_RX_ADDR    0xC016E600u                 /* ... and fv_wxrx here                                        */
#define FVW_TX_MAGIC   0x31585746u                 /* "FWX1"                                                      */
#define FVW_RX_MAGIC   0x31525746u                 /* "FWR1"                                                      */
#define FVW_FRAME      120                         /* one YSF frame, 960 bits, packed MSB first                   */
#define FVW_TX_MAX     8                           /* header repeats + comm frames + terminator                    */
#define FVW_RING       8                           /* 0.8 s of frames: the ARM drains it every 5 ms                */
#define FVW_HDR_REP    3                           /* Data FR headers before the message (docs/WIRESX.md 2.6)      */

struct fvw_tx {
    uint32_t magic;                                /* FVW_TX_MAGIC, from the image                                */
    uint32_t seq;                                  /* odd while written; even when whole                           */
    uint32_t n;                                    /* frames; 0 = nothing armed                                    */
    uint32_t chk;                                  /* fvw_tx_chk(seq, n, sum of the n frames' bytes)               */
    uint32_t rsv[4];
    uint8_t  f[FVW_TX_MAX][FVW_FRAME];
};
struct fvw_slot {
    uint32_t n;                                    /* the ring index this slot holds                               */
    uint8_t  fi, fn, ft, bn, bt, dgid, ok, rsv;    /* the FICH; ok bit 0 / 1 = DCH1 / DCH2 CRC good                */
    uint8_t  d1[20], d2[20];
    uint32_t chk;                                  /* fvw_slot_chk                                                 */
    uint32_t pad[2];
};
struct fvw_rx {
    uint32_t magic;                                /* FVW_RX_MAGIC, from the image                                 */
    uint32_t wr;                                   /* DSP: slots written since the image was loaded                */
    uint32_t ack;                                  /* DSP: the TX block seq it took at its last key-up             */
    uint32_t rsv[29];                              /* the header is a 128-byte line of its own                     */
    struct fvw_slot s[FVW_RING];
};
#ifndef __TI_COMPILER_VERSION__
_Static_assert(sizeof(struct fvw_tx) <= 0x400, "the TX block fits 0xC016E200-0xC016E5FF");
_Static_assert(sizeof(struct fvw_slot) == 64, "two slots per 128-byte DSP line");
_Static_assert(sizeof(struct fvw_rx) == 128 + 64 * FVW_RING, "the RX block layout");
#endif

static inline uint32_t fvw_tx_chk(uint32_t seq, uint32_t n, uint32_t sum)
{
    return FVW_TX_MAGIC ^ seq ^ (n << 24 | n >> 8) ^ sum;
}
/* the check word of a slot: its index and its 48 bytes from fi to the end of d2, rotated in */
static inline uint32_t fvw_slot_chk(const volatile struct fvw_slot *q)
{
    const volatile uint8_t *b = &q->fi;
    uint32_t s = FVW_RX_MAGIC ^ q->n;
    for (int i = 0; i < 48; i++) s = (s << 5 | s >> 27) ^ b[i];
    return s;
}

#ifndef FVW_DSP_ONLY
/* ---------------------------------------------------------------- the ARM's air coder (and the host's) */
#define FVW_G1 0x19u                               /* the K = 5 code of dv_ysf.h: G1 = 1 + D^3 + D^4                */
#define FVW_G2 0x17u                               /*                            G2 = 1 + D + D^2 + D^4             */

static inline int fvw__get(const uint8_t *b, int i) { return (b[i >> 3] >> (7 - (i & 7))) & 1; }
static inline void fvw__set(uint8_t *b, int i) { b[i >> 3] = (uint8_t)(b[i >> 3] | (0x80u >> (i & 7))); }
static inline int fvw__par(uint32_t x) { x ^= x >> 16; x ^= x >> 8; x ^= x >> 4; x ^= x >> 2; x ^= x >> 1; return (int)(x & 1u); }
/* CRC-CCITT, preset 0, inverted: dv_ysf.h's ysf_crc, a byte at a time */
static inline uint16_t fvw__crc(const uint8_t *b, int n)
{
    uint32_t r = 0;
    for (int i = 0; i < n; i++) {
        r ^= (uint32_t)b[i] << 8;
        for (int k = 0; k < 8; k++) r = (r & 0x8000u) ? ((r << 1) ^ 0x1021u) & 0xFFFFu : (r << 1) & 0xFFFFu;
    }
    return (uint16_t)(r ^ 0xFFFFu);
}
/* Golay (24,12) of dv_fec.h: (23,12) by g(x) = 0xC75, then even parity over the 23 bits */
static inline uint32_t fvw__golay24(uint32_t info)
{
    uint32_t r = info << 11;
    for (int i = 22; i >= 11; i--) if (r & (1u << i)) r ^= 0xC75u << (i - 11);
    uint32_t cw23 = info << 11 | (r & 0x7FFu);
    return cw23 << 1 | (uint32_t)fvw__par(cw23);
}
/* `steps` input bits (packed in `in`, tail included) through the K = 5 code, dibit-interleaved rows x cols (air dibit
 * k = source step (k % rows) * cols + k / rows), written into the packed frame f. off < 0: the FICH, at frame bit 40;
 * else a data channel: output bit j at 240 + 144 * (j / 72) + off + j % 72. */
static FVP_NOINLINE void fvw__conv(uint8_t *f, const uint8_t *in, int steps, int rows, int cols, int off)
{
    for (int k = 0; k < steps; k++) {
        int s = (k % rows) * cols + k / rows;
        uint32_t r = 0;
        for (int j = 4; j >= 0; j--) r = r << 1 | (uint32_t)(s - j >= 0 ? fvw__get(in, s - j) : 0);
        for (int h = 0; h < 2; h++) {
            int j = 2 * k + h, p = off < 0 ? 40 + j : 240 + 144 * (j / 72) + off + j % 72;
            if (fvw__par(r & (h ? FVW_G2 : FVW_G1))) fvw__set(f, p);
        }
    }
}
/* one 20-byte data channel (DCH1: off 0, DCH2: off 72): whitened, CRC over the whitened bytes, 4 tail bits */
static FVP_NOINLINE void fvw__dch(uint8_t *f, int off, const uint8_t *d)
{
    uint8_t in[23];
    uint32_t s = 0x1C9u;
    for (int i = 0; i < 23; i++) in[i] = 0;
    for (int i = 0; i < 160; i++) {
        int b = fvw__get(d, i) ^ (int)(s & 1u);
        uint32_t fb = (s ^ (s >> 4)) & 1u;
        s = (s >> 1) | (fb << 8);
        if (b) fvw__set(in, i);
    }
    uint16_t c = fvw__crc(in, 20);
    in[20] = (uint8_t)(c >> 8); in[21] = (uint8_t)c;
    fvw__conv(f, in, 180, 20, 9, off);
}
/* A whole Data FR frame into f (FVW_FRAME bytes): sync, FICH {fi, CS 2, CM 0, bn, bt, fn, ft, DT 1, dgid}, DCH1, DCH2
 * - what wx_frame_air puts in a bit array. */
static FVP_NOINLINE void fvw_frame(uint8_t *f, int fi, int fn, int ft, int bn, int bt, int dgid,
                                   const uint8_t *d1, const uint8_t *d2)
{
    static const uint8_t sync[5] = { 0xD4, 0x71, 0xC9, 0x63, 0x4D };
    uint8_t d[6], in[13];
    for (int i = 0; i < FVW_FRAME; i++) f[i] = 0;
    for (int i = 0; i < 5; i++) f[i] = sync[i];
    d[0] = (uint8_t)((fi & 3) << 6 | 2 << 4 | (bn & 3));
    d[1] = (uint8_t)((bt & 3) << 6 | (fn & 7) << 3 | (ft & 7));
    d[2] = 1;                                                     /* DT 1 = Data FR                                */
    d[3] = (uint8_t)(dgid & 0x7F);
    uint16_t c = fvw__crc(d, 4);
    d[4] = (uint8_t)(c >> 8); d[5] = (uint8_t)c;
    for (int i = 0; i < 13; i++) in[i] = 0;
    for (int g = 0; g < 4; g++) {
        uint32_t info = 0;
        for (int i = 0; i < 12; i++) info = info << 1 | (uint32_t)fvw__get(d, 12 * g + i);
        uint32_t cw = fvw__golay24(info);
        for (int i = 0; i < 24; i++) if ((cw >> (23 - i)) & 1u) fvw__set(in, 24 * g + i);
    }
    fvw__conv(f, in, 100, 20, 5, -1);
    fvw__dch(f, 0, d1);
    fvw__dch(f, 72, d2);
}

/* ---------------------------------------------------------------- one command, ready for the DSP */
#include "../franken/dv_wiresx.h"
/* The frames of one v1 command (WX_CMD_DX, WX_CMD_DISC or WX_CMD_CONN to `room`) from `call` (own call sign, up to 10
 * characters, NUL-terminated or space-padded): FVW_HDR_REP Data FR headers, then FN 0 (CSD1 / CSD2), FN 1 (CSD3 and
 * the message, which is 17 bytes and fits one channel), and the terminator twice - 7 frames, 0.7 s on the air, every
 * one on `dgid`. Twice for the reason every Frank voice over sends its release frame twice (src/fv_engine.h
 * FV_TRM_REP): the last few milliseconds of a transmission do not reach the air (the emulator's capture of the first
 * build lost the end of its only terminator, tests/emu/b_wiresx.py W3). *seq is the message sequence number and is advanced (dv_wiresx.h wx_cmd). Returns the frame count, or
 * -1. The scratch is static: the ARM holds a function to 256 bytes of stack, and one caller (the UI task) builds. */
static FVP_NOINLINE int fvw_build(uint8_t (*out)[FVW_FRAME], int cmd, uint32_t room, uint8_t *seq, const char *call,
                                  int dgid)
{
    static uint8_t m[24], c1[20], c2[20], c3[20];
    static struct wx_frm f[4];
    int n, k, j = 0;
    if (cmd != WX_CMD_DX && cmd != WX_CMD_DISC && cmd != WX_CMD_CONN) return -1;
    n = wx_cmd(m, sizeof m, seq, cmd, WX_MODEL_FRANK, room, 0);
    if (n < 0 || n > 20) return -1;
    wx_csd_radio(call, c1, c2, c3);
    k = wx_frames(f, 4, m, n, c1, c2, c3, ' ');
    if (k != 4 || FVW_HDR_REP + k > FVW_TX_MAX) return -1;
    for (int r = 0; r < FVW_HDR_REP; r++, j++)
        fvw_frame(out[j], f[0].fi, f[0].fn, f[0].ft, f[0].bn, f[0].bt, dgid, f[0].d1, f[0].d2);
    for (int i = 1; i <= k; i++, j++) {                      /* i == k: the terminator again                     */
        int s = i < k ? i : k - 1;
        fvw_frame(out[j], f[s].fi, f[s].fn, f[s].ft, f[s].bn, f[s].bt, dgid, f[s].d1, f[s].d2);
    }
    return j;
}
#endif
#endif
