/* fv_dstar.h - present a call to the TH-D74's own firmware as a D-STAR call.
 *
 * While Frank Mode receives a DMR / P25 / NXDN / YSF / M17 call, the radio's D-STAR receiver gets this D-STAR
 * transmission instead of the air signal: preamble, frame sync, a radio header that names the call (MY = the caller,
 * suffix = the mode, UR = the talkgroup or destination, RPT2 = colour code / NAC / RAN / CAN), voice frames with a
 * slow-data message, and the end pattern. The radio's firmware then does everything it does for D-STAR: the call
 * screen, the call log, the busy and end reports, the speaker gate. The voice frames carry the AMBE silence frame;
 * the decoded audio goes into the radio's voice path separately (dsp/hook: the vocoder command).
 *
 * The output is what the radio's FM discriminator gives for such a signal: 4800 bit/s, Gaussian-filtered NRZ
 * (BT 0.5), 48 kHz, in the polarity the TH-D74 DSP program decodes (the other one reads as the end pattern).
 *
 * Written from the D-STAR air interface (JARL): bytes go out LSB first. The 41-byte header (3 flag bytes, RPT2,
 * RPT1, UR, MY, suffix, CRC-CCITT) is coded with a rate-1/2 K=3 convolutional code (1+D+D^2, 1+D^2; 2 tail bits,
 * 660 bits), interleaved (sent by columns of a 24-wide table) and scrambled (x^7+x^4+1, all ones at the start).
 * Voice frames are 72 AMBE bits plus 24 slow-data bits; every 21st frame carries the data sync 55 2D 16, the others
 * slow data scrambled with 70 4F 93. Slow data comes in 6-byte blocks; 0x40-0x43 carry a 20-character message.
 * Each superframe (a sync frame and 20 data frames) starts the message over and fills the rest with 'f': the
 * TH-D74 files message blocks in the order they arrive from the start of a superframe, not by their index, so a
 * message cycling freely across superframes comes out rotated.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#ifndef FV_DSTAR_H
#define FV_DSTAR_H
#include <stdint.h>

#define FVD_SPB   10                     /* samples per bit at 48 kHz                                              */
#define FVD_GN    25                     /* Gaussian taps (+-1.2 bits; the rest adds up to 2e-6)                   */
#define FVD_NHEAD (64 + 15 + 660)        /* preamble, frame sync, coded header                                      */
static const float fvd_g[FVD_GN] = {     /* exp(-(a t)^2), a = sqrt(2 / ln 2) pi BT, normalised over +-2 bits       */
    5.312253663e-06f, 2.731624380e-05f, 1.218217140e-04f, 4.711833994e-04f, 1.580581180e-03f, 4.598383434e-03f,
    1.160259431e-02f, 2.539022693e-02f, 4.818807833e-02f, 7.931844341e-02f, 1.132322945e-01f, 1.401935338e-01f,
    1.505383696e-01f, 1.401935338e-01f, 1.132322945e-01f, 7.931844341e-02f, 4.818807833e-02f, 2.539022693e-02f,
    1.160259431e-02f, 4.598383434e-03f, 1.580581180e-03f, 4.711833994e-04f, 1.218217140e-04f, 2.731624380e-05f,
    5.312253663e-06f };
static const uint8_t fvd_silence[9] = { 0x9E, 0x8D, 0x32, 0x88, 0x26, 0x1A, 0x3F, 0x61, 0xE8 };   /* AMBE silence  */
static const uint8_t fvd_dsync[3] = { 0x55, 0x2D, 0x16 }, fvd_sdscr[3] = { 0x70, 0x4F, 0x93 };
static const uint8_t fvd_filler[3] = { 0x66 ^ 0x70, 0x66 ^ 0x4F, 0x66 ^ 0x93 };                 /* 'f', scrambled */
static const uint8_t fvd_end[48] = { 1,0,1,0,1,0,1,0, 1,0,1,0,1,0,1,0, 1,0,1,0,1,0,1,0, 1,0,1,0,1,0,1,0,
                                     0,0,0,1,0,0,1,1, 0,1,0,1,1,1,1,0 };

enum { FVD_IDLE, FVD_HEAD, FVD_VOICE, FVD_END, FVD_TAIL };

struct fvd_tx {
    int      state, pos;                 /* section and bit within it                                               */
    uint8_t  head[FVD_NHEAD];            /* one bit per byte                                                        */
    uint8_t  frame[96];
    uint8_t  slow[24]; int nslow, spos;  /* the message's blocks, sent from the start of each superframe            */
    uint32_t nframe;                     /* voice frames sent                                                       */
    int      stop;                       /* send the end pattern after the current voice frame                      */
    float    cur, z[FVD_GN]; int sub, zp, tail;
    uint8_t  hdr[41];                    /* the header as sent (for checks)                                         */
};

static inline uint16_t fvd_crc(const uint8_t *d, int n)          /* CRC-CCITT, reflected, init and final 0xFFFF */
{
    uint16_t c = 0xFFFF;
    for (int i = 0; i < n; i++) {
        c ^= d[i];
        for (int k = 0; k < 8; k++) c = (c & 1) ? (uint16_t)((c >> 1) ^ 0x8408) : (uint16_t)(c >> 1);
    }
    return (uint16_t)~c;
}

static inline void fvd__field(uint8_t *dst, const char *s, int n)  /* copy, pad with spaces                          */
{
    int i = 0;
    if (s) for (; i < n && s[i]; i++) dst[i] = (uint8_t)s[i];
    for (; i < n; i++) dst[i] = ' ';
}

/* the slow-data message: four blocks 0x40-0x43 of 5 characters (none for an empty message) */
static inline void fvd_message(struct fvd_tx *t, const char *msg)
{
    uint8_t m[20];
    if (!msg || !*msg) { t->nslow = 0; return; }
    fvd__field(m, msg, 20);
    for (int k = 0; k < 4; k++) {
        t->slow[6 * k] = (uint8_t)(0x40 | k);
        for (int i = 0; i < 5; i++) t->slow[6 * k + 1 + i] = m[5 * k + i];
    }
    t->nslow = 24;
}

/* start a transmission; fields are padded with spaces (RPT2, RPT1, UR, MY: 8 characters, suffix: 4) */
static inline void fvd_begin(struct fvd_tx *t, const char *rpt2, const char *rpt1, const char *ur, const char *my,
                             const char *sfx, const char *msg)
{
    uint8_t *h = t->hdr, in[332], coded[660];
    h[0] = h[1] = h[2] = 0;
    fvd__field(h + 3, rpt2, 8); fvd__field(h + 11, rpt1, 8); fvd__field(h + 19, ur, 8);
    fvd__field(h + 27, my, 8);  fvd__field(h + 35, sfx, 4);
    uint16_t c = fvd_crc(h, 39);
    h[39] = (uint8_t)c; h[40] = (uint8_t)(c >> 8);
    for (int i = 0; i < 328; i++) in[i] = (uint8_t)((h[i >> 3] >> (i & 7)) & 1);
    in[328] = in[329] = 0;
    int s1 = 0, s2 = 0;                                            /* rate 1/2, K = 3: (1+D+D^2, 1+D^2)          */
    for (int i = 0; i < 330; i++) {
        int b = in[i];
        coded[2 * i] = (uint8_t)(b ^ s1 ^ s2); coded[2 * i + 1] = (uint8_t)(b ^ s2);
        s2 = s1; s1 = b;
    }
    uint8_t *o = t->head;
    for (int i = 0; i < 64; i++) *o++ = (uint8_t)(!(i & 1));      /* 1010...                                    */
    static const uint8_t fs[15] = { 1,1,1,0,1,1,0,0,1,0,1,0,0,0,0 };
    for (int i = 0; i < 15; i++) *o++ = fs[i];
    int reg = 0x7F;                                                /* interleave by columns, then scramble        */
    for (int r = 0; r < 24; r++)
        for (int k = r; k < 660; k += 24) {
            int fb = ((reg >> 3) ^ (reg >> 6)) & 1;
            reg = ((reg << 1) | fb) & 0x7F;
            *o++ = (uint8_t)(coded[k] ^ fb);
        }
    fvd_message(t, msg);
    t->spos = 0; t->nframe = 0; t->stop = 0;
    t->state = FVD_HEAD; t->pos = 0; t->sub = 0; t->tail = 0;
    t->cur = 0; t->zp = 0;
    for (int i = 0; i < FVD_GN; i++) t->z[i] = 0;
}

/* end after the current voice frame */
static inline void fvd_stop(struct fvd_tx *t) { if (t->state != FVD_IDLE) t->stop = 1; }

static inline void fvd__frame(struct fvd_tx *t)
{
    uint8_t sd[3];
    if (t->nframe % 21 == 0) { for (int i = 0; i < 3; i++) sd[i] = fvd_dsync[i]; t->spos = 0; }
    else if (t->spos < t->nslow) {
        for (int i = 0; i < 3; i++) sd[i] = (uint8_t)(t->slow[t->spos + i] ^ fvd_sdscr[i]);
        t->spos += 3;
    } else for (int i = 0; i < 3; i++) sd[i] = fvd_filler[i];
    for (int i = 0; i < 72; i++) t->frame[i] = (uint8_t)((fvd_silence[i >> 3] >> (i & 7)) & 1);
    for (int i = 0; i < 24; i++) t->frame[72 + i] = (uint8_t)((sd[i >> 3] >> (i & 7)) & 1);
}

/* the next bit, or -1 after the end pattern */
static inline int fvd__bit(struct fvd_tx *t)
{
    for (;;) switch (t->state) {
    case FVD_HEAD:
        if (t->pos < FVD_NHEAD) return t->head[t->pos++];
        t->state = FVD_VOICE; t->pos = 0; fvd__frame(t); break;
    case FVD_VOICE:
        if (t->pos < 96) return t->frame[t->pos++];
        t->nframe++; t->pos = 0;
        if (t->stop) t->state = FVD_END; else fvd__frame(t);
        break;
    case FVD_END:
        if (t->pos < 48) return fvd_end[t->pos++];
        t->state = FVD_TAIL; t->tail = FVD_GN; break;
    default:
        return -1;
    }
}

/* n discriminator samples (+-level at the peaks); 0 once idle. Returns 1 while the transmission lasts. */
static inline int fvd_samples(struct fvd_tx *t, float *out, int n, float level)
{
    for (int i = 0; i < n; i++) {
        if (t->state == FVD_IDLE) { out[i] = 0; continue; }
        if (t->sub == 0) { int b = fvd__bit(t); t->cur = b < 0 ? 0.f : b ? 1.f : -1.f; }
        if (++t->sub == FVD_SPB) t->sub = 0;
        t->z[t->zp] = t->cur;
        if (++t->zp == FVD_GN) t->zp = 0;
        float y = 0;
        for (int k = 0, p = t->zp; k < FVD_GN; k++) { y += fvd_g[k] * t->z[p]; if (++p == FVD_GN) p = 0; }
        out[i] = -level * y;
        if (t->state == FVD_TAIL && --t->tail <= 0) t->state = FVD_IDLE;
    }
    return t->state != FVD_IDLE;
}
#endif
