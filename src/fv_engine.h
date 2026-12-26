/* fv_engine.h - FrankenVerter for the TH-D74: the auto-matching DMR / P25 / NXDN / YSF / M17 transceiver that runs on
 * the radio's own sample streams.
 *
 *   receive   48 kHz discriminator (what the DSP reads from McASP AXR0)  ->  48 -> 24 kHz  ->  dv_rx (all five
 *             receivers at once, D-STAR detector)  ->  voice frames  ->  vocoder  ->  8 kHz  ->  48 kHz speaker
 *             samples (AXR1 slot 0). The mode, colour code / NAC / RAN / CAN and IDs of the last call heard are kept.
 *   transmit  48 kHz microphone  ->  8 kHz  ->  vocoder  ->  frames of the chosen mode (FV_AUTO: the mode and channel
 *             parameters of the last call heard, so a reply goes out the way the call came in)  ->  4FSK at 24 kHz  ->
 *             48 kHz modulation samples (AXR1 slot 1).
 *
 * D-STAR stays with the radio's own firmware: when the detector sees D-STAR, FV_AUTO answers DV_MODE_DSTAR and the
 * caller hands the transmission back to the native path.
 *
 * The vocoder is reached only through struct dv_vocoder (franken/dv_vocoder.h), so the engine itself carries no
 * vocoder code (src/fv_voc_neo.c: mbelib-neo, GPL-2.0-or-later; src/fv_voc_own.c: the clean-room coders). Frame
 * formats at that interface: AMBE+2 72 / IMBE 144 / AMBE+2 49 one bit per byte, Codec 2 3200 as 8 packed bytes (as
 * dv_rx.h hands it over and dv_tx.h takes it).
 *
 * Header-only, no libc, no malloc: one struct fv_engine holds everything (about 70 KB).
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#ifndef FV_ENGINE_H
#define FV_ENGINE_H
#include "../franken/dv_rx.h"
#include "fv_dsp.h"
#include "fv_route.h"
#ifndef __TI_COMPILER_VERSION__
_Static_assert(FVP_DMR == DV_MODE_DMR && FVP_P25 == DV_MODE_P25 && FVP_NXDN == DV_MODE_NXDN && FVP_YSF == DV_MODE_YSF
               && FVP_M17 == DV_MODE_M17 && FVP_DSTAR == DV_MODE_DSTAR, "fv_pick.h modes = DV_MODE_*");
#endif

#define FV_AUTO 0

struct fv_config {
    int      default_mode;               /* FV_AUTO with nothing heard yet: this mode                                */
    uint32_t id;                         /* own DMR / P25 radio ID (NXDN uses the low 16 bits)                       */
    char     call[10];                   /* own call sign (YSF, M17)                                                 */
    uint32_t tg;                         /* talkgroup when nothing was heard in the chosen mode                      */
    int      cc, nac, ran, can;          /* channel parameters when nothing was heard in the chosen mode            */
    /* float32 transmit path (fv_tx_f32): modulation full-scale fraction per kHz of deviation, and polarity.
     * 0 = the default FV_TX_FS_PER_KHZ, measured off the air on 2026-12-11 (docs/ONAIR_20261211.md section 6):
     * an RTL-SDR capture of a YSF key-up put the outer C4FM symbol at +-5.965 kHz where YSF wants +-2.400, so
     * the old derived 0.0436 transmitted 2.485x too wide. The old figure divided the 0.0523 FS peak of the stock
     * GMSK capture (chapter 24) by D-STAR's +-1.2 kHz, which the air confirms for the stock path - what it got
     * wrong is that Frank's path is not scaled like Kenwood's: Frank's samples reach the modulator with about
     * 2.6x the gain, for a reason not yet found. This constant is calibrated on Frank's own path, on one radio.
     * Polarity: NOT settled by that capture, whatever section 6 of the report said at the time. The demodulator
     * it relied on finds 4 of 159 frames in a signal a real receiver decodes, so its verdict was worthless. The
     * sign is now measured against an FT2D in the same capture, and it was wrong: see fv_tx_f32 below. */
    float    tx_fs_per_khz; int tx_invert;
    /* R1 (m49): RECEIVE polarity, as configuration rather than runtime inference. 0 = infer (pre-R1), +1 normal,
     * -1 inverted. The transmit side has been a configured constant since the FT2D capture showed the inferred
     * sign was wrong; receive was the only side still guessing, and it guessed in DMR, the one protocol whose
     * two sync words are each other's complement. MMDVM uses a static RXInvert and DSD a static inverted_dmr;
     * neither infers. Measured consequence of inferring: once pol latches, a later transmission at the other
     * polarity decodes 42 of 336 voice frames and never presents as a call (tests/air_rx.sh pol section). */
    int      rx_invert;
    int      slot;                       /* DMR timeslot when neither the route nor the call heard gives one; 0 = 2  */
    /* DMR through a repeater: the first burst is placed in the inbound slot timing taken from the repeater's last
     * downlink burst (TS 102 361-1 4.2: inbound and outbound burst centres aligned, inbound slot n 30 ms after
     * outbound slot n). dmr_tx_adj: 48 kHz samples added to the start (the radio's own receive + transmit delay,
     * to be measured on a bench); dmr_noalign: 1 = never align. */
    int      dmr_tx_adj, dmr_noalign;
    /* DIGITAL TRANSMIT FREQUENCY TRIM, Hz, positive = transmit higher. 0 = no trim, and 0 is the built-in default:
     * this is a per-radio hardware correction and no build-time value can be right for two radios. It comes from
     * the settings block's bytes +12..+13 (src/fv_pick.h, tools/frankcfg.py --tx-trim), and it is applied by
     * fv_tx_f32 below as a DC term in the modulation - so it shifts Frank Mode key-ups only, never FM and never
     * stock D-STAR, which do not pass through that function at all.
     *
     * Why a DC term shifts the carrier, and why that is not an assumption: the TH-D74 modulates two points (VCO
     * and reference) and its modulation path is flat to DC, which our own measurement shows rather than asserts.
     * m43 (TH-D74/docs/journey/raw/m43_per_mode_dc.txt) compared the unmodulated carrier and the modulated mean
     * INSIDE one burst and read YSF's symbol-stream DC imbalance on the air as -267 Hz and NXDN's as -12 Hz, with
     * an unmodulated FM control at +36 Hz (the method's own floor). A baseband DC offset therefore arrives on the
     * air as a frequency offset, and this field is that offset, asked for deliberately.
     *
     * Our radio needs about +450 Hz; the measurement and its arithmetic are in docs/TRIM.md. */
    int      tx_trim_hz;
};
struct fv_heard {                        /* the last call heard, per mode (index DV_MODE_*)                         */
    int      valid;
    uint32_t src, dst; int group;
    char     src_call[12], dst_call[12];
    int      cc, nac, ran, can, dgid;
    int      slot;                       /* DMR timeslot of the call (0 = not known)                                */
    uint32_t t;                          /* engine time (48 kHz samples) of the last frame                          */
    uint32_t tv;                         /* ... of the last voice frame. After a P25 call the flywheel can take      */
                                         /* digital silence for valid HDUs, which refresh t but carry no voice       */
    uint32_t ti;                         /* ... of the last caller / destination id                                  */
};
struct fv_txinfo { int mode; uint32_t src, dst; int group, cc, nac, ran, can, dgid, slot; char call[12], to[12]; };

/* optional taps for tests: every voice frame received (as handed to the vocoder) and every one transmitted (as the
 * framer took it, so what the air carried - fv__tx_voice, not fv__tx_encode) */
struct fv_taps { void *ctx; void (*rx_voice)(void *, int codec, const uint8_t *b, int n);
                 void (*tx_voice)(void *, int codec, const uint8_t *b, int n);
                 void (*event)(void *, const char *what, int mode, const struct fv_heard *h); };

enum { FV_TX_IDLE = 0, FV_TX_PREROLL, FV_TX_HEADER, FV_TX_VOICE, FV_TX_TERM, FV_TX_TAIL };

FV_RING(fv_ring8k, 8192);
FV_RING(fv_ring24k, 16384);
#define FV_VQ 32                         /* vocoder frames queued between the sample code and fv_work()            */
struct fv_vframe { uint8_t codec, nb; uint8_t b[144]; };

struct fv_engine {
    struct fv_config cfg;
    struct dv_vocoder *voc;
    struct fv_taps taps;
    uint32_t now;                        /* 48 kHz samples processed (receive and transmit)                         */
    /* a clock that runs whether or not fv_rx / fv_tx are called (48 kHz samples). clk_ext = 0: clk is now (host,
     * where fv_rx / fv_tx run without gaps); 1: the platform sets clk (DSP: the McASP block count x 24). */
    uint32_t clk; int clk_ext;
    uint32_t n24put, clk_put;            /* 24 kHz samples queued for the receivers; clock at the last one          */
    uint32_t dmr_bs_clk; int dmr_bs_slot; /* start (clock) and slot of the last repeater downlink burst; slot 0 = none */
    int tx_pad;                          /* 48 kHz samples of carrier put before the first DMR burst (-1: not aligned) */
    /* receive */
    struct dv_rx rx;
    struct fv_ring8k in24;               /* 24 kHz discriminator samples waiting for the receivers (fv_work)         */
    uint32_t in24_lost;
    struct dv_voice_sink vsink;
    struct fv_fir rx_dec, spk_int;
    struct fv_ring8k spk;  int spk_run;  /* 8 kHz speaker FIFO; spk_run: playing (after the pre-buffer)             */
    int spk_ext;                         /* 1: fv_spk_read8k() takes the FIFO (the radio's own 8 kHz voice path), and
                                          * fv_rx() leaves it alone and outputs silence                               */
    int tx_ahead;                        /* task mode: modulation kept queued ahead, 24 kHz samples (0 = 6000, 250 ms) */
    uint32_t mod_starve;                 /* 24 kHz samples the sample code had to invent because the ring was empty:
                                          * every one of them is a hole in the transmission (docs/ONAIR_20261211.md
                                          * section 6 measured 94 such holes in 11 s on the air). Must stay 0.      */
    uint32_t rx_work;                    /* samples the receivers were run over; 0 while transmitting               */
    uint32_t rx_drop;                    /* samples dropped unprocessed because they arrived while transmitting      */
    int mic_ext;                         /* 1: fv_mic_write8k() fills the microphone FIFO (the radio's own 8 kHz mic   */
                                         /* frames), and fv_tx() ignores its mic argument                            */
    float spk_y[6]; int spk_ph, spk_zeros;   /* spk_zeros: zero inputs in a row (filter history all zero: skip it) */
    struct fv_heard heard[DV_MODE_DSTAR + 1];
    int last_mode;                       /* mode of the last call heard (DV_MODE_*), 0: none                        */
    /* routes and the lock (docs/ROUTES.md). route: from the channel's call fields at the last key-up (fv_route_parse);
     * a fixed route always decides the mode. lock_mode: the first Frank Mode call heard on this channel; its channel
     * parameters are copied to lock while that call lasts (lock_open) and then stay; the destination still follows
     * the last call (owner decision D1 (c)). fv_lock_clear() on a channel change. */
    struct fv_route route;
    int lock_mode, lock_open; uint32_t lock_t;
    struct fv_heard lock;
    uint32_t vframes, verrs;             /* voice frames decoded                                                    */
    struct fv_vframe vq[FV_VQ]; volatile uint32_t vq_w, vq_r;   /* received frames waiting for the decoder         */
    uint32_t vq_lost;
    int work_inline, vq_codec;                     /* 1: fv_rx / fv_tx call fv_work themselves (host); 0: a task calls it      */
    int work_dec_max;                    /* voice frames decoded per fv_work call, 0 = all queued (a P25 LDU is 9 at once) */
    /* transmit */
    int tx_state, tx_stop, tx_voices, tx_nv, tx_rep;
    uint32_t tx_n;                       /* 48 kHz samples emitted since key-up; fv_tx only, so the receive
                                          * path cannot advance it (FV_TX_HOLD_MS)                           */
    struct fv_txinfo txi;
    struct dv_tx tx; struct dv_mod mod; struct dv_txframe txf;
    struct fv_fir mic_dec, mod_int;
    struct fv_ring8k mic; struct fv_ring24k mod24;
    struct fv_vframe tq[FV_VQ]; volatile uint32_t tq_w, tq_r;   /* encoded frames waiting for the framer           */
    uint32_t tx_enc;                     /* frames encoded in this transmission                                     */
    uint32_t tx_drop;                    /* speech frames dropped behind the start-up cover (fv__tx_next)            */
    float mod_y[2]; int mod_ph;
    /* WIRES-X (src/fv_wx.h): wx_n > 0 makes this YSF key-up send wx_n ready-made 960-bit frames (FVW_FRAME packed
     * bytes each, at wx) in place of the whole header / voice / terminator sequence. fv_tx_start clears it; the
     * radio's hook sets it after a YSF start when the ARM has a command armed, the host when it is asked to. */
    const volatile uint8_t *wx; int wx_n;
};

static inline uint32_t fv__clk(const struct fv_engine *e) { return e->clk_ext ? e->clk : e->now; }
#define FV_SPK_PREBUF 2000               /* 250 ms: covers P25's nine frames per LDU arriving at once                */

/* ---------------------------------------------------------------- helpers */
static inline int fv_codec_frames(int mode)    /* vocoder frames (20 ms) per transmitted frame                       */
{ return mode == DV_MODE_DMR ? 3 : mode == DV_MODE_P25 ? 9 : mode == DV_MODE_NXDN ? 4 : mode == DV_MODE_YSF ? 5 : 2; }
static inline int fv_tx_codec(int mode)
{ return mode == DV_MODE_P25 ? DV_VC_IMBE_144 : mode == DV_MODE_YSF ? DV_VC_AMBE2_49 : mode == DV_MODE_M17 ? DV_VC_C2_3200 : DV_VC_AMBE2_72; }
static inline int fv_codec_bits(int codec)
{ return codec == DV_VC_IMBE_144 ? 144 : codec == DV_VC_AMBE2_49 ? 49 : codec == DV_VC_C2_3200 ? 8 : 72; }

/* ---------------------------------------------------------------- receive */
/* ---------------------------------------------------------------- the lock */
#define FV_LOCK_CLOSE 24000u             /* 0.5 s at 48 kHz without voice in the locked mode: the first call is over  */
/* a frame of a Frank Mode call in mode m was heard: start the lock with the channel's first call, and take that
 * call's channel parameters while it lasts */
static inline void fv__lock_seen(struct fv_engine *e, int m)
{
    if (!e->lock_mode) { e->lock_mode = m; e->lock_open = 1; e->lock_t = e->now; }
    if (!e->lock_open || m != e->lock_mode) return;
    const struct fv_heard *h = &e->heard[m];
    uint32_t last = h->tv - e->lock_t < 0x80000000u ? h->tv : e->lock_t;   /* voice of this call, not an older one */
    if (e->now - last > FV_LOCK_CLOSE) { e->lock_open = 0; return; }
    e->lock = *h;
}
static inline void fv_lock_clear(struct fv_engine *e)
{ e->lock_mode = 0; e->lock_open = 0; dv_zero(&e->lock, sizeof e->lock); fv_route_clear(&e->route); e->dmr_bs_slot = 0; }
/* the mode a key-up transmits in (owner decisions D1-D3): the channel's fixed route, else the locked mode, else
 * 0 = the radio's own D-STAR transmitter */
static inline int fv_tx_choose(const struct fv_engine *e)
{
    if (e->route.fixed) return e->route.mode;
    if (e->lock_mode >= DV_MODE_DMR && e->lock_mode <= DV_MODE_M17) return e->lock_mode;
    return 0;
}

static inline void fv__voice(void *ctx, int mode, const uint8_t *bits, int nbits)
{
    struct fv_engine *e = (struct fv_engine *)ctx;
    int m = mode & 15, codec, step, n;
    if (m == DV_MODE_M17) { codec = DV_VC_C2_3200; step = 8; n = 1; }
    else if (nbits == 216) { codec = DV_VC_AMBE2_72; step = 72; n = 3; }
    else { codec = dv_voice_codec(m, nbits); step = nbits; n = 1; }
    for (int k = 0; k < n; k++) {                        /* queue for fv_work(): decoding runs outside the sample code */
        const uint8_t *b = bits + step * k;
        if (e->taps.rx_voice) e->taps.rx_voice(e->taps.ctx, codec, b, step);
        if (e->vq_w - e->vq_r >= FV_VQ) { e->vq_lost++; continue; }
        struct fv_vframe *q = &e->vq[e->vq_w % FV_VQ];
        q->codec = (uint8_t)codec; q->nb = (uint8_t)step; dv_copy(q->b, b, step);
        e->vq_w++;
    }
    struct fv_heard *h = &e->heard[m]; h->valid = 1; h->t = h->tv = e->now;
    if (m >= DV_MODE_DMR && m <= DV_MODE_M17) fv__lock_seen(e, m);
    if (e->last_mode != m) {
        e->last_mode = m;
        if (e->taps.event) e->taps.event(e->taps.ctx, "voice", m, h);
    }
}
static inline void fv__frame(void *ctx, const struct dv_frame *f)
{
    struct fv_engine *e = (struct fv_engine *)ctx;
    if (f->mode < 1 || f->mode > 5 || f->bad) return;
    struct fv_heard *h = &e->heard[f->mode]; h->valid = 1; h->t = e->now;
    if (f->has & DV_F_CC) h->cc = f->cc;
    /* P25: the NAC only from voice units. After a call the receiver's flywheel can take digital silence for a valid
     * all-zero header (NID NAC 0, HDU: every code word of zeros is valid), which must not become the reply's NAC. */
    if ((f->has & DV_F_NAC) && (f->ftype == DV_FT_P25_LDU1 || f->ftype == DV_FT_P25_LDU2)) h->nac = f->nac;
    if (f->has & DV_F_SACCH) h->ran = f->ran;
    if (f->has & DV_F_M17LSF) h->can = f->can;
    if (f->has & DV_F_FICH) h->dgid = f->dgid;
    if (f->has & DV_F_SLOT) h->slot = f->slot;
    if (f->mode == DV_MODE_DMR && (f->has & DV_F_SLOT) && f->slot > 0) {
        /* f->pos is the burst's first symbol in the receivers' 24 kHz count, which runs n24put samples behind the
         * queue; each 24 kHz sample is two clock ticks (contiguous while receiving) */
        e->dmr_bs_clk = e->clk_put - 2u * (e->n24put - 1u - (uint32_t)f->pos); e->dmr_bs_slot = f->slot;
    }
    e->last_mode = f->mode;
    fv__lock_seen(e, f->mode);
}
static inline void fv__idline(void *ctx, const struct dv_idline *l)
{
    struct fv_engine *e = (struct fv_engine *)ctx;
    if (l->mode < 1 || l->mode > 5) return;
    struct fv_heard *h = &e->heard[l->mode]; h->valid = 1; h->t = h->ti = e->now;
    if (l->numeric) { h->src = l->src; h->dst = l->dst; h->group = l->group; }
    else { dv__strcpy(h->src_call, l->src_call, 12); dv__strcpy(h->dst_call, l->dst_call, 12); }
    e->last_mode = l->mode;
    if (e->taps.event) e->taps.event(e->taps.ctx, "id", l->mode, h);
}
static inline void fv__dstar(void *ctx, long pos)
{
    struct fv_engine *e = (struct fv_engine *)ctx; (void)pos;
    struct fv_heard *h = &e->heard[DV_MODE_DSTAR]; h->valid = 1; h->t = e->now;
    if (e->last_mode != DV_MODE_DSTAR && e->taps.event) e->taps.event(e->taps.ctx, "dstar", DV_MODE_DSTAR, h);
    e->last_mode = DV_MODE_DSTAR;
}

static inline void fv_init(struct fv_engine *e, const struct fv_config *cfg, struct dv_vocoder *voc)
{
    dv_zero(e, sizeof *e);
    e->cfg = *cfg; e->voc = voc;
    dv_rx_init(&e->rx, 24000); e->rx.exclusive = 1;
    dv_rx_set_pol(&e->rx, cfg->rx_invert);          /* R1: pin receive polarity when configured */
    e->rx.sink.ctx = e; e->rx.sink.frame = fv__frame; e->rx.sink.idline = fv__idline; e->rx.sink.dstar = fv__dstar;
    e->vsink.ctx = e; e->vsink.frame = fv__voice; e->rx.voice = &e->vsink;
    fv_fir_init(&e->rx_dec, fv_h2, FV_H2_N, 2); fv_fir_init(&e->spk_int, fv_h6, FV_H6_N, 6);
    fv_fir_init(&e->mic_dec, fv_h6, FV_H6_N, 6); fv_fir_init(&e->mod_int, fv_h2, FV_H2_N, 2);
    e->spk_ph = 6; e->mod_ph = 2; e->work_inline = 1;
    fv_route_clear(&e->route);
}

static inline void fv_work(struct fv_engine *e);
/* n discriminator samples in (48 kHz), n speaker samples out (48 kHz) */
static inline void fv_rx(struct fv_engine *e, const int16_t *in, int16_t *spk, int n)
{
    for (int i = 0; i < n; i++, e->now++) {
        float y;
        if (fv_decim(&e->rx_dec, (float)in[i], &y)) {   /* the receivers run in fv_work()                    */
            if (FV_RN(&e->in24) < FV_RCAP(&e->in24)) {
                FV_RPUT(&e->in24, fv_sat16(y)); e->n24put++; e->clk_put = fv__clk(e);
            } else e->in24_lost++;
        }
        if (e->spk_ph == 6) {                            /* next 8 kHz speaker sample                               */
            float x = 0;
            if (!e->spk_ext) {
                if (!e->spk_run && FV_RN(&e->spk) >= FV_SPK_PREBUF) e->spk_run = 1;
                if (e->spk_run) { if (FV_RN(&e->spk)) x = FV_RGET(&e->spk); else e->spk_run = 0; }
            }
            e->spk_zeros = x == 0.f ? e->spk_zeros + 1 : 0;
            if (e->spk_zeros <= FV_H6_N / 6 + 1) fv_interp(&e->spk_int, x, e->spk_y);
            else { e->spk_int.z[e->spk_int.zp] = 0.f; e->spk_int.zp = (e->spk_int.zp + 1) & (FV_ZN - 1);
                   for (int k = 0; k < 6; k++) e->spk_y[k] = 0.f; }   /* the filter over zeros: exactly 0 */
            e->spk_ph = 0;
        }
        if (spk) spk[i] = fv_sat16(e->spk_y[e->spk_ph]);
        e->spk_ph++;
    }
    if (e->work_inline) fv_work(e);
}

/* With spk_ext: n speaker samples at 8 kHz, in the radio's own voice path (one 20 ms frame = 160). The FIFO plays
 * after the same pre-buffer as in fv_rx(); what is missing is zero. Returns the number of samples taken. Runs in
 * another context than fv_work() (which fills the FIFO); the ring is safe for one writer and one reader. */
static inline int fv_spk_read8k(struct fv_engine *e, int16_t *out, int n)
{
    int k = 0;
    if (!e->spk_run && FV_RN(&e->spk) >= FV_SPK_PREBUF) e->spk_run = 1;
    if (e->spk_run) {
        for (; k < n && FV_RN(&e->spk); k++) out[k] = FV_RGET(&e->spk);
        if (k < n) e->spk_run = 0;
    }
    for (int i = k; i < n; i++) out[i] = 0;
    return k;
}
/* With mic_ext: n microphone samples at 8 kHz (one 20 ms frame = 160) while a transmission takes speech. Runs in
 * another context than fv_work() (which empties the FIFO); one writer, one reader. Returns the samples taken. */
static inline int fv_mic_write8k(struct fv_engine *e, const int16_t *pcm, int n)
{
    int k = 0;
    if (e->tx_state == FV_TX_IDLE || e->tx_stop) return 0;
    for (; k < n && FV_RN(&e->mic) < FV_RCAP(&e->mic); k++) FV_RPUT(&e->mic, pcm[k]);
    return k;
}

/* The Kenwood DSP's own block format: float32, +-1.0 = full scale, 24 samples (0.5 ms) per block in its band chain
 * (0x1180B9E0, RE_LOG 2026-12-08). in_scale maps its samples to the int16 range the receivers expect; spk (may be 0)
 * gets the speaker samples in the same float format. */
static inline void fv_rx_f32(struct fv_engine *e, const float *in, float in_scale, float *spk, int n)
{
    int16_t a[48], b[48];
    while (n > 0) {
        int k = n < 48 ? n : 48;
        for (int i = 0; i < k; i++) a[i] = fv_sat16(in[i] * in_scale);
        fv_rx(e, a, b, k);
        if (spk) for (int i = 0; i < k; i++) spk[i] = (float)b[i] * (1.0f / 32768.0f);
        in += k; if (spk) spk += k; n -= k;
    }
}

/* ---------------------------------------------------------------- transmit */
static inline void fv__mod_out(void *ctx, int16_t s) { struct fv_engine *e = (struct fv_engine *)ctx; FV_RPUT(&e->mod24, s); }

/* the mode and parameters a transmission will use: FV_AUTO follows the last call heard. Channel parameters: the
 * call heard in that mode (or the configuration), replaced by the lock's when the mode is the locked one (D1 (c)),
 * replaced by the route's where it gives them. Destination: the route's UR when it names one, else the call heard
 * (talk back to its group), else the configured talkgroup. DMR timeslot: route, call heard, configuration (D4). */
static inline struct fv_txinfo fv_tx_plan(const struct fv_engine *e, int mode)
{
    struct fv_txinfo t; dv_zero(&t, sizeof t);
    if (mode == FV_AUTO) mode = e->last_mode ? e->last_mode : e->cfg.default_mode;
    t.mode = mode;
    const struct fv_heard *h = mode >= 1 && mode <= DV_MODE_DSTAR ? &e->heard[mode] : 0;
    int hv = h && h->valid;
    t.src = e->cfg.id; t.group = 1;
    t.dst = hv && h->dst ? h->dst : e->cfg.tg;           /* talk back to the group the call went to                */
    if (hv && !h->group && h->src && mode != DV_MODE_DMR) t.dst = h->src;
    t.cc = hv ? h->cc : e->cfg.cc; t.nac = hv && h->nac ? h->nac : e->cfg.nac;
    t.ran = hv ? h->ran : e->cfg.ran; t.can = hv ? h->can : e->cfg.can; t.dgid = hv ? h->dgid : 0;
    t.slot = hv && h->slot ? h->slot : 0;
    if (e->lock_mode == mode && e->lock.valid) {
        const struct fv_heard *l = &e->lock;
        t.cc = l->cc; if (l->nac) t.nac = l->nac; t.ran = l->ran; t.can = l->can; t.dgid = l->dgid;
        if (l->slot) t.slot = l->slot;
    }
    dv__strcpy(t.call, e->cfg.call, 12);
    if (hv && h->dst_call[0]) dv__strcpy(t.to, h->dst_call, 12); else dv__strcpy(t.to, "ALL", 12);        /* M17: "ALL" encodes the broadcast address */
    const struct fv_route *r = &e->route;
    if (r->fixed && r->mode == mode) {
        if (r->cc >= 0) t.cc = r->cc;
        if (r->nac >= 0) t.nac = r->nac;
        if (r->ran >= 0) t.ran = r->ran;
        if (r->can >= 0) t.can = r->can;
        if (r->dgid >= 0) t.dgid = r->dgid;
        if (r->slot) t.slot = r->slot;
    }
    if (r->dest) {
        if (r->to[0]) dv__strcpy(t.to, r->to, 12);
        else { t.dst = r->dst; t.group = r->group; }
    }
    if (!t.slot) t.slot = e->cfg.slot ? e->cfg.slot : 2;
    if (mode == DV_MODE_NXDN) {
        /* NXDN unit and group ids are 16 bits (nxdn_l3_put writes two bytes each). A DMR id does NOT fit, and
         * MASKING ONE IS IMPERSONATION: a real DMR id masked to 16 bits was once found to be an NXDN id issued
         * to another licensee, and 3112345 & 0xFFFF is 32153, which this repo's own txframes_test asserted as correct until 2026-12-15.
         * An identity is never silently narrowed. Out of range becomes 0 - not a valid NXDN unit id, so it can
         * claim nobody - and on the radio that state is unreachable anyway: fv__tx_choice sets cfg.id from
         * fvp_cfg.own[FVP_NXDN], which fv_pick.h reads as a uint16 from extension byte FVP_E_NXDN_ID and which
         * fvp_cfg_missing refuses to key at all when it is 0 (FVP_NEED_NXDN_ID, "FRANK: set NXDN ID (670)").
         * The destination is a talkgroup, not an identity, so it still masks. */
        if (t.src > 0xFFFF) t.src = 0;
        t.dst &= 0xFFFF;
    }
    return t;
}
/* key up: returns the mode used; DV_MODE_DSTAR means "native D-STAR", nothing is started */
static inline int fv_tx_start(struct fv_engine *e, int mode)
{
    e->txi = fv_tx_plan(e, mode);
    e->lock_open = 0;                                    /* the lock's parameters are now the ones used             */
    if (e->txi.mode < DV_MODE_DMR || e->txi.mode > DV_MODE_M17) return e->txi.mode;
    struct fv_txinfo *t = &e->txi;
    switch (t->mode) {
    case DV_MODE_DMR:  dv_tx_dmr_begin(&e->tx, t->cc, t->src, t->dst); if (!t->group) dv_tx_dmr_private(&e->tx); break;
    case DV_MODE_P25:  dv_tx_p25_begin(&e->tx, t->nac, t->src, t->dst); break;
    case DV_MODE_NXDN: dv_tx_nxdn_begin(&e->tx, t->ran, t->src, t->dst); break;
    case DV_MODE_YSF:  dv_tx_ysf_begin(&e->tx, t->call, t->to); e->tx.dgid = t->dgid & 127; break;
    case DV_MODE_M17:  dv_tx_m17_begin(&e->tx, t->call, t->to, t->can); break;
    }
    dv_mod_init(&e->mod, t->mode, fv__mod_out, e);
    e->mic.r = e->mic.w = 0; e->mod24.r = e->mod24.w = 0;
    fv_fir_init(&e->mic_dec, fv_h6, FV_H6_N, 6); fv_fir_init(&e->mod_int, fv_h2, FV_H2_N, 2); e->mod_ph = 2;
    e->tx_nv = fv_codec_frames(t->mode); e->tx_voices = 0; e->tx_stop = 0; e->tx_enc = 0; e->tq_r = e->tq_w;
    e->tx_drop = 0;
    e->tx_rep = 0; e->tx_n = 0;
    e->tx_state = FV_TX_PREROLL;
    if (e->voc && e->voc->reset) e->voc->reset(e->voc->state, -1 - fv_tx_codec(t->mode));   /* -1-codec: encoder */
    return t->mode;
}
static inline void fv_tx_stop(struct fv_engine *e) { e->tx_stop = 1; }
static inline int fv_tx_active(const struct fv_engine *e) { return e->tx_state != FV_TX_IDLE || FV_RN(&e->mod24) > 0; }
/* Abandon a transmission that can no longer reach the air, and come back to idle unconditionally.
 *
 * This exists because of 2026-12-16: the radio went deaf in all five modes after one key-up, with tx_state
 * pinned at FV_TX_VOICE, and dsp/hook/fv_hook.c feeds the five receivers only while the transmitter is idle.
 * The chain (reproduced in tests/txrel_test.c section 3, and on the radio by tests/emu/b_txstuck.py --mode p25):
 * P25 keeps the largest post-release backlog of any mode - the queue trim holds 2 * nv + 2 = 20 frames all
 * through the transmission and the end pads up to a whole LDU pair on top - so its tail runs past the hook's
 * FV_HOLD_MAX of 0.5 s. At 0.5 s the hook lets the stock PTT release go, the ARM answers with 0x01 [01], and
 * fv_t2_01 -> fvt_rx_back -> fvt_give_back clears TX.override. From that block on `if (TX.override)` is false,
 * fv_tx_f32 is never called again and NOTHING drains the modulation ring. In task mode the only thing that
 * steps the state machine is fv__mod_fill, and it steps it only while FV_RN(&e->mod24) < tx_ahead: a ring left
 * full is a transmitter stopped dead, for ever, in whatever state it stood in.
 *
 * So the engine must not be left holding a transmission whose output has been taken away. Everything still
 * queued here is unsendable by definition - the converter belongs to the stock firmware again - and dropping
 * it is the only honest thing to do with it. */
/* Five unconditional stores, no branch and no counter. Every byte of this body was measured against the TI
 * linker rather than guessed, because the --cwrx module sits at the edge of FVDDR - the staged build had 209
 * bytes of it free - and three versions of this function did not fit:
 *
 *   1. both rings drained with `while (FV_RN(q)) (void)FV_RGET(q)`, plus tx_abort and tx_abort_n:
 *      "placement with alignment fails for section .const size 0x3e5e", 0x3ed8 available. Refused.
 *   2. r = w instead of the drain loops: .switch 0xd4 wanted, 0x78 available. 87 bytes short.
 *   3. tx_abort_n and tx_stop = 1 dropped (both redundant - everything tx_stop gates is already gated on
 *      tx_state, which is IDLE below): 0x98 available. 60 bytes short.
 *
 * What went in the fourth: the early return, the FV_RN it needed, and the tx_abort counter. The stores are
 * idempotent - r = w on an empty ring and IDLE on an idle transmitter are both no-ops - so the guard bought
 * nothing but a branch. The counter is not missed either: a transmission that was aborted is one that reached
 * IDLE without passing through FV_TX_TERM, which `tests/txrel_test.c` reads off the states it saw. That is a
 * better signal than a self-report anyway, and it costs the radio nothing. The fifth version dropped
 * `tq_r = tq_w` as well: fv_tx_start already does it, nothing reads the frame queue while tx_state is IDLE,
 * and the hook's call site moved inside the existing req_stop branch (fv__tx_idle) instead of polling for the
 * hand-back on every idle call. There is no room in fv_stat to
 * publish either one - it is full at exactly 96 words - so the radio's own account of this is tx_state coming
 * back to 0, which is the thing that was broken. */
static inline void fv_tx_abort(struct fv_engine *e)
{
    e->mod24.r = e->mod24.w;
    e->mic.r = e->mic.w;                                 /* or the next transmission opens with this one's tail */
    e->tx_rep = 0;                                       /* nothing else resets it between transmissions        */
    e->tx_state = FV_TX_IDLE;
}

/* frames encoded per unit: one transmit frame, in every mode. P25 used to pad to a whole LDU1 + LDU2 PAIR "so the
 * link control is whole" - but dv_tx_p25_ldu puts the complete LC in every LDU1 and only the encryption sync in
 * LDU2, and a P25 call may end with a TDU after either. The pair cost up to 17 frames (340 ms) of silence after
 * the release that no queue trim could touch, and put the terminator past the ARM's 500 ms carrier hold: P25
 * logged "transmission lost" on every key-up (tests/txframes_test.c section 6, worst case +702 ms). */
static inline int fv__tx_group(const struct fv_engine *e) { return e->tx_nv; }
static inline void fv_work(struct fv_engine *e);
/* encode the vocoder frames of one transmit frame (mic FIFO, zero-padded at the end of the transmission) */
static inline void fv__tx_voice(struct fv_engine *e)
{
    int codec = fv_tx_codec(e->txi.mode), nb = fv_codec_bits(codec), nv = e->tx_nv;
    uint8_t v[9 * 144]; const uint8_t *vp[9];
    for (int k = 0; k < nv; k++) {                       /* encoded by fv_work(); silence if it fell behind         */
        uint8_t *b = v + nb * k; vp[k] = b;
        if (e->tq_w != e->tq_r) { dv_copy(b, e->tq[e->tq_r % FV_VQ].b, nb); e->tq_r++; }
        else if (codec == DV_VC_C2_3200) dv_copy(b, dv_m17_c2_silence, 8);
        else dv_voice_test_frame(codec, b, nb);
        /* the transmit tap fires here, not in fv__tx_encode: it means the frames that went on the air, which is
         * what a sent-against-received comparison can be made of. fv__tx_trim drops queued frames that never
         * reach a transmit frame, and the substitutes above reach one without ever passing the encoder. */
        if (e->taps.tx_voice) e->taps.tx_voice(e->taps.ctx, codec, b, nb);
    }
    switch (e->txi.mode) {
    case DV_MODE_DMR:  dv_tx_dmr_voice(&e->tx, v, &e->txf); break;
    case DV_MODE_P25:  dv_tx_p25_ldu(&e->tx, vp, &e->txf); break;
    case DV_MODE_NXDN: dv_tx_nxdn_voice(&e->tx, v, &e->txf); break;
    case DV_MODE_YSF:  dv_tx_ysf_voice(&e->tx, vp, &e->txf); break;
    case DV_MODE_M17:  dv_tx_m17_stream(&e->tx, v, 0, &e->txf); break;
    }
    dv_mod_txframe(&e->mod, &e->txf);
    e->tx_voices++;
}
/* DMR through a repeater: carrier (zero level) ahead of the LC header so that its burst starts in the inbound slot.
 * Inbound slot n starts 30 ms after outbound slot n (same burst length, centres aligned), and the outbound slots
 * alternate every 30 ms, so the inbound start is the last downlink burst's start + 30 ms if it was slot n, + 60 ms if
 * it was the other slot, + any number of 60 ms frames. The first header sample goes out after what is queued in
 * mod24. Only with a downlink heard in the last 10 s (the repeater's frame timing; the clocks drift a few ppm). */
#define FV_DMR_FRAME 2880u               /* 60 ms at 48 kHz                                                         */
static inline void fv__dmr_align(struct fv_engine *e)
{
    e->tx_pad = -1;
    if (e->cfg.dmr_noalign || !e->dmr_bs_slot || e->txi.slot < 1 || e->txi.slot > 2) return;
    uint32_t now = fv__clk(e);
    if (now - e->dmr_bs_clk > 480000u) return;
    uint32_t out = now + 2u * (uint32_t)FV_RN(&e->mod24);
    /* the engine's own delays: the burst time heard is late by the receive decimator (FV_H2_N - 1) / 2, and a burst
     * put into mod24 reaches the air after the modulator's RRC (40 taps at 24 kHz: 20) and the interpolator */
    uint32_t chain = (uint32_t)(FV_H2_N - 1) + 2u * 20u;
    uint32_t start = e->dmr_bs_clk + (e->txi.slot == e->dmr_bs_slot ? 1440u : 2880u) - chain + (uint32_t)e->cfg.dmr_tx_adj;
    int32_t d = (int32_t)(start - out) % (int32_t)FV_DMR_FRAME; /* signed: 2^32 is not a multiple of the frame    */
    uint32_t pad = (uint32_t)(d < 0 ? d + (int32_t)FV_DMR_FRAME : d);   /* the next inbound start at or after out */
    for (uint32_t i = 0; i < pad / 2; i++) FV_RPUT(&e->mod24, 0);
    e->tx_pad = (int)(pad & ~1u);
}
/* make the next transmit frame (into the 24 kHz modulation FIFO); 0 while waiting for microphone samples */
/* How many frames of call setup go out before the first voice frame, and of release after the last.
 *
 * Two faults are fixed here, both found on 2026-12-12 after a whole afternoon in which the hotspot decoded an
 * FT2D perfectly and reported nothing at all for Frank, whose signal measured correct in every respect:
 * deviation 2.98-3.06 kHz outer against the FT2D's 3.049, four levels at ratio 3.0, polarity +, carrier offset
 * within 1 kHz, frame cadence 87 gaps of exactly 100.0 ms, FICH and DCH CRCs clean, call sign right.
 *
 *   1. P25 and NXDN emitted NO setup or release frame whatever - the switch below simply had no case for them,
 *      so FV_TX_HEADER and FV_TX_TERM passed through in silence. Our own receiver opens a call on a P25 HDU and
 *      closes it on a TDU or an NXDN TX_REL (dv_rx.h), so the transmitter was missing frames its own receiver
 *      asks for. A loopback never showed it: that receiver also starts on a late voice frame and ends on a
 *      timeout, which is the same blindness that hid the transmit polarity for two days.
 *   2. The setup went out ONCE, as the very first thing on the air, while the modulator is still settling. A
 *      transmitter whose first frame is destroyed has no second chance: with MMDVMHost's SelfOnly set - the
 *      default on this hotspot - a transmission whose call sign never arrived is dropped without one line in
 *      the log. T9 measured a 360.9 ms gap at the start of one key-up: carrier up, modulation not yet running.
 *      So the setup is repeated to cover about 200 ms, and a receiver that misses the first copy gets the next.
 *
 * Frame times: DMR burst 27.5 ms, P25 HDU 82.5, NXDN 80, YSF 100, M17 40. */
/* The gap is not a risk to hedge against, it is a measurement, and the old counts were all shorter than it.
 * Measured on the radio on 2026-12-13 (docs/ONAIR_20261213.md): the carrier reaches half amplitude 40 ms after
 * PTT and is full by 100 ms, but the deviation stays at 20-25 Hz - an unmodulated carrier - until 400 ms. Every
 * frame emitted inside that window is never transmitted at all. So 200 ms of YSF headers was not "two copies
 * for robustness": both copies fell inside the gap and nothing was ever on the air, which is exactly why
 * MMDVMHost logged not one RF header from this radio in three days of testing while reading the owner's FT2D at
 * 0.2 % BER. A receiver with no header can only late-enter, and MMDVM delivers about one frame per acquisition
 * until a header or a late entry makes the host latch the modem into the mode - so it almost never catches the
 * one frame in eight (FN = 1) that late entry needs for the source call sign.
 * The cover is therefore stated in milliseconds and the counts derived from each mode's frame time. Nothing is
 * lost by overshooting: the frames that fall inside the gap were being thrown away either way. */
#define FV_TX_GAP_MS 400                 /* measured 360 ms, rounded up                                        */
/* Two mechanisms, because each alone covers only half the risk. FV_TX_HOLD_MS keeps the frame stream back until
 * the modulator is nearly live, which costs nothing - frames emitted into the gap were thrown away either way,
 * and holding them means the speech is transmitted late rather than lost. FV_HDR_AFTER_MS then repeats the setup
 * frames for long enough after the hold that several land on live air whatever the gap really is on this band.
 *   hold alone  fails if the gap is longer than measured: the first frames still vanish.
 *   repeats alone fail unless they cover the whole gap, which is what cost 518 495 work_calls across five modes.
 *   together: the hold pays for the bulk of the gap at zero cost and the repeats absorb the variance either way.
 * The hold is deliberately set *inside* the 360 ms measurement. Overshooting it would emit into live air late for
 * no reason; undershooting only means the first repeat or two is spent, which is what the repeats are for. */
#define FV_TX_HOLD_MS 350                /* just inside the 360 ms measured gap                                */
#define FV_HDR_AFTER_MS 250              /* setup frames to keep emitting once the hold is over                */
#define FV_HDR_COVER (FV_HDR_AFTER_MS)
#define FV_HDR_N(t10) (((FV_HDR_COVER) * 10 + (t10) - 1) / (t10))   /* t10 = frame time in tenths of a ms      */
/* Applied to YSF only for now, and that is a deliberate, measured limit rather than an oversight. Covering the
 * gap in all five modes at once (DMR 22 bursts, P25 8, NXDN 8, M17 15) put the DSP past its real-time budget:
 * b_dsp on 2026-12-13 went from 30 893 work_calls to 518 495, and the receive path starved so badly that the
 * radio stopped registering ANY heard call - YSF and D-STAR alike - for the rest of the session, which in turn
 * made Frank's Auto reply fall back to DMR. The other four modes keep their old, too-short counts until the
 * header theory is confirmed on the air and the cost can be paid somewhere cheaper than the setup sequence.
 * They are still wrong, and still need this. */
#define FV_HDR_DMR  FV_HDR_N(275)        /* 10 x 27.5 = 275 ms after the hold                                */
#define FV_HDR_P25  FV_HDR_N(825)        /* 4 x 82.5 = 330 ms                                                 */
#define FV_PRE_NXDN FV_HDR_N(800)        /* 4 x 80 = 320 ms of PREAMBLE, then the VCALL frames below          */
#define FV_HDR_NXDN (FV_PRE_NXDN + 4)    /* 4 x 80 = 320 ms of VCALL, unchanged - the preamble is additional  */
#define FV_HDR_YSF  FV_HDR_N(1000)       /* 3 x 100 = 300 ms (was 6 x 100 with no hold)                       */
#define FV_PRE_M17  FV_HDR_N(400)        /* M17's spec forbids a second LSF sync burst, so it buys its cover   */
#define FV_HDR_M17  (FV_PRE_M17 + 2)     /* in preamble: 7 x 40 = 280 ms of preamble, then two LSF             */
#define FV_TRM_REP  2                    /* every mode: the release frame twice                                 */

/* A WIRES-X key-up (src/fv_wx.h): frame i of the ARM's ready-made burst, unpacked into the transmit frame. Out of
 * line so the module holds one copy of the loop (the DSP has no room for a second, docs/BUDGET.md). */
static FVP_NOINLINE void fv__wx_frame(struct fv_engine *e, int i)
{
    const volatile uint8_t *p = e->wx + 120 * i;
    for (int k = 0; k < 960; k++) e->txf.bits[k] = (uint8_t)((p[k >> 3] >> (7 - (k & 7))) & 1u);
    e->txf.mode = DV_MODE_YSF; e->txf.type = DV_TXF_HEADER; e->txf.nbits = 960; e->txf.seq = 0;
}
/* One frame of the start-of-transmission sequence; i counts from 0. Returns 0 when the sequence is finished.
 *
 * A WIRES-X key-up (wx_n > 0) sends its whole burst from here, after the same hold as voice (FV_TX_HOLD_MS), and
 * nothing else. Past its last frame it hands fv__tx_next straight to the end of FV_TX_TERM - returning 1 with
 * tx_rep one short of FV_TRM_REP, so fv__tx_next's own tx_rep++ makes fv__tx_term finish at once: the modulator is
 * flushed, then TAIL and IDLE. No voice, and no voice terminator: the burst carries its own. All of it lives here and
 * nothing in fv__tx_next or fv_tx_start changed, because the DSP module's FVDDR is nearly full and cl6x re-decides
 * its inlining across the whole file when those hot functions change (docs/LESSONS.md 2026-12-19, twice: +1,544 and
 * +6,524 bytes from branches of a few words). The radio's key-up clears wx_n for every mode (fv__tx_idle). */
static inline int fv__tx_hdr(struct fv_engine *e, int i)
{
    if (e->wx_n) {                                       /* falls through to the one dv_mod_txframe below: a second */
        if (i >= e->wx_n) {                              /* call site inlined it again, +960 bytes of FVDDR         */
            e->wx_n = 0; e->tx_state = FV_TX_TERM; e->tx_rep = FV_TRM_REP - 1;
            return 1;
        }
        fv__wx_frame(e, i);
    } else switch (e->txi.mode) {
    case DV_MODE_DMR:
        if (i >= FV_HDR_DMR) return 0;
        if (i == 0) fv__dmr_align(e);
        dv_tx_dmr_lc(&e->tx, 0, &e->txf); break;
    case DV_MODE_P25:
        if (i >= FV_HDR_P25) return 0;
        dv_tx_p25_hdu(&e->tx, &e->txf); break;
    case DV_MODE_NXDN:
        /* Preamble first, then the VCALL frames - TS 1-B figure 4.1-7 step 3 ("After starting the transmission,
         * a specified Preamble is sent") before step 4's header frame. The hotspot has only ever entered a Frank
         * NXDN call by late entry, which needs four SACCH quarters off the voice frames; it has never once read
         * the VCALL off a header frame. A preamble is what TS 1-A 4.4.3 says buys "initial synchronization
         * capture", so the header frames arrive at a modem that is already locked instead of being the thing it
         * has to lock onto. The count is NOT paid for by shortening the VCALL run: a preamble frame costs no
         * FEC at all (dv_tx_nxdn_pre), which is why four more of them is affordable where four more VCALL frames
         * are the change that put the DSP past its real-time budget on 2026-12-13. Measure it, do not assume it:
         * tests/emu/b_dsp.py work_calls is the number that caught that, and it is why M17 is the only other mode
         * with a preamble. */
        if (i < FV_PRE_NXDN) dv_tx_nxdn_pre(&e->txf);
        else if (i < FV_HDR_NXDN) dv_tx_nxdn_msg(&e->tx, NXDN_MT_VCALL, &e->txf);
        else return 0;
        break;
    case DV_MODE_YSF:
        if (i >= FV_HDR_YSF) return 0;
        dv_tx_ysf_hdr(&e->tx, 0, &e->txf); break;
    case DV_MODE_M17:
        if (i < FV_PRE_M17) dv_tx_m17_pre(&e->txf);       /* the dead carrier lands on preamble, not on an LSF */
        else if (i < FV_HDR_M17) dv_tx_m17_lsf(&e->tx, &e->txf);
        else return 0;
        break;
    default: return 0;
    }
    dv_mod_txframe(&e->mod, &e->txf);
    return 1;
}
/* One frame of the release sequence; i counts from 0. Returns 0 when the sequence is finished. */
static inline int fv__tx_term(struct fv_engine *e, int i)
{
    if (i >= FV_TRM_REP) return 0;
    switch (e->txi.mode) {
    case DV_MODE_DMR:  dv_tx_dmr_lc(&e->tx, 1, &e->txf); break;
    case DV_MODE_P25:  dv_tx_p25_tdu(&e->tx, &e->txf); break;
    case DV_MODE_NXDN: dv_tx_nxdn_msg(&e->tx, NXDN_MT_TX_REL, &e->txf); break;
    case DV_MODE_YSF:  dv_tx_ysf_hdr(&e->tx, 1, &e->txf); break;
    case DV_MODE_M17:
        /* the last stream frame carries the end-of-stream bit, then the EOT marker for a receiver that lost it */
        if (i == 0) dv_tx_m17_stream(&e->tx, 0, 1, &e->txf);
        else dv_tx_m17_eot(&e->txf);
        break;
    default: return 0;
    }
    dv_mod_txframe(&e->mod, &e->txf);
    return 1;
}
/* Drop whole air frames of queued speech above keep, and return how many frames went. The queue is a jitter buffer,
 * not a recording: anything in it beyond the few frames the framer needs is pure delay, and that delay is paid back
 * after the PTT release, where it costs the terminator. fv__tx_voice pulls exactly nv frames per transmit frame in
 * every mode (fv__tx_group's P25 pairing is about the encoder finishing an LDU pair, not about which queued frame
 * goes where), so the queue can be cut by nv. */
static inline int fv__tx_trim(struct fv_engine *e, int ready, int keep)
{
    int extra = ready - keep, nv = e->tx_nv;
    if (nv <= 0 || extra < nv) return 0;
    uint32_t n = (uint32_t)(extra / nv * nv);
    e->tq_r += n; e->tx_drop += n;
    return (int)n;
}
static inline int fv__tx_next(struct fv_engine *e)
{
    if (e->work_inline) fv_work(e);
    int nv = e->tx_nv, ready = (int)(e->tq_w - e->tq_r);
    int p25 = e->txi.mode == DV_MODE_P25;
    int drained = e->tx_stop && FV_RN(&e->mic) == 0 && (p25 || e->tx_enc % fv__tx_group(e) == 0);  /* all encoded */
    switch (e->tx_state) {
    case FV_TX_PREROLL:      /* one frame of speech plus 40 ms encoded before the first bit goes out: every later   */
                             /* frame then finds its speech waiting, so the symbol stream has no gaps               */
        /* and nothing at all until the radio's own modulator is nearly live (FV_TX_HOLD_MS). The carrier is up
         * and this state is silent by design, so the hold costs no frames and loses no speech: the microphone is
         * still captured and encoded into tq, which holds FV_VQ = 32 frames = 640 ms, so 350 ms of speech waits
         * rather than being thrown into a window where nothing is transmitted. */
        if (e->tx_n < (uint32_t)FV_TX_HOLD_MS * 48u) return 0;
        if (ready < nv + 2 && !drained) return 0;
        e->tx_state = FV_TX_HEADER; /* fall through */
    case FV_TX_HEADER:
        if (fv__tx_hdr(e, e->tx_rep)) { e->tx_rep++; return 1; }
        e->tx_rep = 0; e->tx_state = FV_TX_VOICE;
        /* Throw away the speech that piled up behind the start-up cover. The hold (FV_TX_HOLD_MS) and the setup
         * frames carry no speech, but the microphone is encoded all through them, so when the first voice frame
         * finally goes out the queue holds every millisecond of that cover - and the whole backlog is paid back
         * at the END of the transmission. Measured on the host (tests/txframes_test.c section 6): the YSF
         * terminator did not begin until 650 ms after the PTT release and the last sample left at 852 ms, while
         * the ARM holds the carrier for only FV_HOLD_MAX = 500 ms (dsp/hook/fv_hook.c). So every Frank
         * transmission ended with the carrier cut before the terminator, and MMDVMHost logged "sync timed out,
         * lost lock" where a real transmitter gives "received RF end of transmission". A real DV radio loses the
         * same fraction of a second at the start - that is why operators pause after keying up - and losing it
         * there is far cheaper than losing the release frame at the end. Whole air frames only: fv__tx_voice pulls
         * exactly nv frames per transmit frame in every mode (fv__tx_group's P25 pairing is about the encoder
         * finishing an LDU pair, not about which queued frame goes where), so the queue can be cut by nv. */
        ready -= fv__tx_trim(e, ready, nv + 2);
        /* fall through: a mode with no setup sequence must not spend a frame doing nothing */
        if (ready < nv && !drained) return 0;
        fv__tx_voice(e); return 1;
    case FV_TX_VOICE:
        /* P25 ends on the last WHOLE LDU: what cannot fill one is dropped, not padded with silence. An LDU is
         * 180 ms, and padding one pushed the TDU past the carrier (docs/STATE.md, P25 terminator). */
        if (p25 && drained && ready < nv) { e->tq_r += (uint32_t)ready; e->tx_drop += (uint32_t)ready; ready = 0; }
        if (drained && ready == 0) { e->tx_state = FV_TX_TERM; return 1; }
        /* and keep it bounded for the rest of the transmission. The trim above runs once; if the air cadence is
         * slower than the 20 ms encoder the queue grows again from there and the tail grows with it. Measured on
         * the host: DMR reached 17 frames by two seconds in (0.34 s of delay that all has to go out after the
         * release) while YSF held 2 and M17 5. The slack here is a whole air frame wider than the trim above, so
         * ordinary jitter never reaches it. FV_TX_CADENCE in docs/LESSONS.md is the DMR cadence itself. */
        if (!e->tx_stop) ready -= fv__tx_trim(e, ready, 2 * nv + 2);
        if (ready < nv && !drained) return 0;
        fv__tx_voice(e); return 1;
    case FV_TX_TERM:
        if (fv__tx_term(e, e->tx_rep)) { e->tx_rep++; return 1; }
        e->tx_rep = 0;
        dv_mod_flush(&e->mod);
        e->tx_state = FV_TX_TAIL; return 1;
    case FV_TX_TAIL:
        e->tx_state = FV_TX_IDLE; return 0;
    }
    return 0;
}
/* n microphone samples in (48 kHz, may be 0 = silence), n modulation samples out (48 kHz). Returns the number of
 * samples that carry the transmission (n while it runs; fewer in the call that finishes it, 0 when idle). */
static inline int fv_tx(struct fv_engine *e, const int16_t *mic, int16_t *mod, int n)
{
    int live = 0;
    for (int i = 0; i < n; i++, e->now++, e->tx_n++) {
        float y;
        if (!e->mic_ext && e->tx_state != FV_TX_IDLE && fv_decim(&e->mic_dec, mic ? (float)mic[i] : 0.f, &y) && !e->tx_stop)
            FV_RPUT(&e->mic, fv_sat16(y));
        if (e->mod_ph == 2) {
            float x = 0;
            if (e->work_inline) while (e->tx_state != FV_TX_IDLE && FV_RN(&e->mod24) == 0 && fv__tx_next(e)) {}
            if (FV_RN(&e->mod24)) x = FV_RGET(&e->mod24);
            /* A hole in the data stream, never silently: PREROLL and TAIL are silent on purpose (carrier up
             * before the first bit, and after the terminator), but once HEADER has gone out and until TERM is
             * done every symbol period must come from the ring. Each one that does not is a gap on the air. */
            /* ...except the last silent PREROLL block: fv__tx_next stores FV_TX_HEADER before the first header
             * frame is built, and a converter call that preempts the idle task inside that build finds the ring
             * still empty. That block is carrier like every PREROLL block before it, not a hole: it counted as
             * exactly 12 (one 24-sample block at 24 kHz) on P25 key-ups (found on the TH-D75 emulator). */
            else if (e->tx_state >= FV_TX_HEADER && e->tx_state <= FV_TX_TERM
                     && (e->tx_state != FV_TX_HEADER || e->tx_rep)) e->mod_starve++;
            fv_interp(&e->mod_int, x, e->mod_y); e->mod_ph = 0;
        }
        if (mod) mod[i] = fv_sat16(e->mod_y[e->mod_ph]);
        e->mod_ph++;
        if (e->tx_state != FV_TX_IDLE || FV_RN(&e->mod24)) live = i + 1;
    }
    return live;
}
/* everything but the sample FIFOs, outside the sample code (a task on the DSP; called by fv_rx / fv_tx when
 * work_inline): the five receivers over the queued 24 kHz samples, decoding of the voice frames they queue into the
 * speaker FIFO, encoding of complete 20 ms microphone frames for the framer. The in24 FIFO (341 ms) and the speaker
 * pre-buffer (250 ms) give the task that much slack; only its average load has to fit. */
/* Frame and modulate ahead until tx_ahead samples of 24 kHz modulation are queued for the sample code. Task mode
 * only: with work_inline the sample code generates modulation on demand and cannot run dry. Out of line on purpose
 * (fv_work calls it twice and fv__tx_next inlines into a large body; the module area has no room for two copies). */
#if defined(__TI_COMPILER_VERSION__) || defined(__GNUC__)
#define FV_OUTLINE static __attribute__((noinline, unused))
#else
#define FV_OUTLINE static
#endif
FV_OUTLINE void fv__mod_fill(struct fv_engine *e)
{
    if (e->work_inline) return;
    int ahead = e->tx_ahead > 0 ? e->tx_ahead : 6000;
    while (e->tx_state != FV_TX_IDLE && FV_RN(&e->mod24) < ahead && fv__tx_next(e)) {}
}
static inline void fv__tx_encode(struct fv_engine *e);
static inline void fv_work(struct fv_engine *e)
{
    /* Transmitting: the modulation ring is the only thing in this task with a hard deadline - run dry and the
     * sample code puts an unmodulated carrier on the air (fv_tx above), which is what cost the 2026-12-11 test.
     * So while a transmission is up, fill the ring first and spend nothing on the five receivers or the speaker
     * decoder: the radio cannot hear anything while it transmits, so those samples are worthless. They are
     * dropped rather than left queued, so the task does not pay for them after the release either. */
    if (e->tx_state != FV_TX_IDLE) {
        fv__mod_fill(e);                                 /* before anything else: a late call must not leave a hole */
        while (FV_RN(&e->in24)) { (void)FV_RGET(&e->in24); e->rx_drop++; }
        fv__tx_encode(e);
        fv__mod_fill(e);                                 /* again: the frames just encoded still have to be modulated */
        return;
    }
    while (FV_RN(&e->in24)) {                            /* the receivers, then the frames they queued            */
        int16_t s = FV_RGET(&e->in24);
        dv_rx_process(&e->rx, &s, 1);
        e->rx_work++;
    }
    for (int nd = 0; e->vq_r != e->vq_w && (!e->work_dec_max || nd < e->work_dec_max); nd++) {
        struct fv_vframe *q = &e->vq[e->vq_r % FV_VQ];
        int16_t pcm[160]; int ns = 0;
        if (q->codec != e->vq_codec && e->voc && e->voc->reset) e->voc->reset(e->voc->state, q->codec);   /* new codec */
        e->vq_codec = q->codec;
        if (e->voc && e->voc->decode) ns = e->voc->decode(e->voc->state, q->codec, q->b, q->codec == DV_VC_C2_3200 ? 64 : q->nb, pcm, 160);
        for (int i = 0; i < ns; i++) FV_RPUT(&e->spk, pcm[i]);
        e->vframes++; e->vq_r++;
    }
    if (e->tx_state == FV_TX_IDLE) return;               /* a key-up between two calls: encode and modulate it now */
    fv__tx_encode(e);
    fv__mod_fill(e);
}
/* encode every complete 20 ms microphone frame the framer can take */
static inline void fv__tx_encode(struct fv_engine *e)
{
    int codec = fv_tx_codec(e->txi.mode), nb = fv_codec_bits(codec), grp = fv__tx_group(e);
    for (;;) {
        int have = FV_RN(&e->mic), pad = e->tx_stop && have == 0 && e->tx_enc % grp != 0   /* fill the last frame */
                                        && e->txi.mode != DV_MODE_P25;   /* ...except P25's: see fv__tx_next */
        if (e->tq_w - e->tq_r >= FV_VQ) break;
        if (have < 160 && !(e->tx_stop && have > 0) && !pad) break;
        int16_t pcm[160];
        for (int i = 0; i < 160; i++) pcm[i] = FV_RN(&e->mic) ? FV_RGET(&e->mic) : 0;
        uint8_t *b = e->tq[e->tq_w % FV_VQ].b;
        if (e->voc && e->voc->encode) e->voc->encode(e->voc->state, codec, pcm, 160, b, nb);
        else if (codec == DV_VC_C2_3200) dv_copy(b, dv_m17_c2_silence, 8);
        else dv_voice_test_frame(codec, b, nb);
        e->tq_w++; e->tx_enc++;
    }
}
/* Modulation full scale per kHz of deviation on the air. Measured twice, on two days, at two gains, and the
 * two agree to 0.7 %: the air carries 0.01440 FS per kHz (2026-12-11 capture 0.08559 FS -> 5.965 kHz = 0.01435;
 * 2026-12-12 capture 0.03446 FS -> 2.385 kHz = 0.01445), and the symbol level a capture shows is 1.088 x
 * dev_khz x this constant, a single pulse-shape factor that came out 1.084 / 1.088 / 1.092 for DMR / P25 / YSF.
 * So this is 0.01440 / 1.088 = 0.013234, and fv_dev_khz below then means kHz on the air for every mode. The
 * 2026-12-11 value, 0.01754, was fitted to a YSF burst while the YSF row of fv_dev_khz was being read from the
 * wrong index, so it baked that error in: every mode has been transmitting 32 % wide since (DMR at 2.57 kHz
 * instead of 1.944). Changing this changes every mode - re-measure on the air after doing so. */
#define FV_TX_FS_PER_KHZ 0.013234f
/* Deviation of the outer (+-3) symbols, kHz, indexed by DV_MODE_* - franken/dv_tx.h, and the index is the whole
 * trap: the order is NONE, DMR, P25, NXDN, **YSF, M17**, DSTAR, so YSF is 4 and M17 is 5. tools/modlevel.py had
 * those two swapped in a hand-written tuple, which made the YSF entry of this array look like M17's; a measured
 * YSF fix was written into M17's row and the radio transmitted exactly as before (docs/LESSONS.md, 2026-12-12).
 * Keep each row labelled.
 *   YSF 3.0 is measured, not nominal: an FT2D the hotspot decodes at 0.1-0.3 % BER puts +-2.992 kHz outer and
 *   +-0.981 inner on the air, in the same capture as Frank's +-2.385 / +-0.789 (docs/ONAIR_20261212.md). A radio
 *   that works beats a document.
 *   NXDN 1.05 is now confirmed on the air too (2026-12-14, docs/ONAIR_20261214.md section 8): an RTL-SDR capture
 *   of a Frank NXDN key-up puts the four levels at -0.92 / -0.25 / +0.42 / +1.08 kHz - spacing 0.67 / 0.67 / 0.66,
 *   outer +-1.00 kHz against the 1.05 asked for, DC offset +80 Hz. Left at 1.05: it is within 5 % and NXDN's fault
 *   is its LICH, not its deviation. DMR, P25 and M17 are still unmeasured nominals. */
static const float fv_dev_khz[7] = {
    1.0f,        /* 0 NONE  (unused)        */
    1.944f,      /* 1 DMR                   */
    1.8f,        /* 2 P25                   */
    1.05f,       /* 3 NXDN   measured, 12-14: +-1.00 kHz on the air, spacing 0.67/0.67/0.66, DC +80 Hz */
    3.0f,        /* 4 YSF   measured, 12-12 */
    2.4f,        /* 5 M17                   */
    1.2f,        /* 6 DSTAR                 */
};
/* dv_mod's sample value for the +3 symbol: franken/dv_tx.h dv_mod_a3, read from there and not copied, with 1
 * where that table has 0 (NONE and DSTAR) so the divide below is safe. */
#define FV_A3(m) ((float)(dv_mod_a3[m] ? dv_mod_a3[m] : 1))
/* transmit in the DSP's block format: mic float32 in (+-1.0 = full scale), modulation float32 out scaled to the
 * mode's deviation through cfg.tx_fs_per_khz (dv_mod's +3 level = -a3, hence the sign) */
static inline int fv_tx_f32(struct fv_engine *e, const float *mic, float *mod, int n)
{
    int16_t a[48], b[48]; int live = 0, m = e->txi.mode >= 0 && e->txi.mode < 7 ? e->txi.mode : 0;
    float fs = e->cfg.tx_fs_per_khz > 0 ? e->cfg.tx_fs_per_khz : FV_TX_FS_PER_KHZ;
    /* Sign: dv_mod emits the +3 symbol as a negative sample (dv_rx's "normal" convention), and the radio's
     * modulator inverts between this buffer and the air. Measured 2026-12-12, in one SDR capture, at one gain,
     * through one receiver: an FT2D's YSF needed polarity + (113 of 159 frames) and Frank's needed - (27 of
     * 33), and each forced to the other polarity found none (tools/c4fm_sync.py, docs/ONAIR_20261212.md). So
     * the module transmitted every mode inverted and no standard receiver could sync, while our own receiver
     * auto-detects polarity (dv_rx.h pol) and therefore could never show it. +3 must leave here NEGATIVE;
     * cfg.tx_invert = 1 puts it back, for a radio that does not invert. */
    float sgn = e->cfg.tx_invert ? -1.f : 1.f;
    float g = fv_dev_khz[m] * fs / FV_A3(m) * sgn;
    /* cfg.tx_trim_hz as a DC term, in the same units as g's output (see the field's comment, and docs/TRIM.md).
     * SIGN, derived from the polarity convention above and not from a second measurement: the +3 symbol leaves
     * here NEGATIVE and lands POSITIVE on the air, so a sample of -fs per kHz is +1 kHz on the air, i.e.
     * air_khz = -sgn * mod / fs. Inverting that for an asked-for shift gives mod = -sgn * fs * khz, which is the
     * line below with khz = tx_trim_hz / 1000. cfg.tx_invert = 1 flips it with everything else.
     * Confirm it on the air the first time it is used: a trim in the right direction must LOWER the hotspot's BER
     * at the owner's RXOffset, and the same magnitude negated must raise it. Getting this backwards is the one
     * way to make the problem exactly twice as bad, and no host test can tell the two apart. */
    float dc = -(float)e->cfg.tx_trim_hz * 0.001f * fs * sgn;
    while (n > 0) {
        int k = n < 48 ? n : 48;
        for (int i = 0; i < k; i++) a[i] = mic ? fv_sat16(mic[i] * 32768.0f) : 0;
        live += fv_tx(e, a, b, k);
        for (int i = 0; i < k; i++) mod[i] = (float)b[i] * g + dc;
        if (mic) mic += k;
        mod += k; n -= k;
    }
    return live;
}
#endif
