/* fv_txgate.h - when Frank Mode may take over the radio's transmitter (the DSP hook's transmit gate).
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 *
 * The ARM sends the same type-2 key-up (0x01 [00], 0x04 [01]) for every transmission the DSP
 * modulates, FM included, and for both bands. Before this gate, a Frank Mode lock on band A made an FM key-up on band B
 * go through Frank Mode: the converter wrote Frank Mode's (empty) modulation over the FM speech, an unmodulated carrier
 * (TH-D74 emulator T1, 2026-12-10). Now Frank Mode transmits only when all of these hold:
 *   (a) band A is in DV: its mode in shared RAM (0x80000C00) is 2;
 *   (b) this transmission is DV: the transmitting band's mode in shared 0x80000624 is 2. The ARM writes it (V1.11
 *       0xC0060C7A -> 0xC00A7874) and then sends type 0 0x12 [01] (transmit on), which comes before both type-2
 *       key-up commands (emulator: 0x02 for band A in DV, 0x00 for an FM transmission on either band). Only one band
 *       can be in DV, so (a) and (b) together mean "band A transmits in DV";
 *   (c) the vocoder confirms it: it sends an encode command (2) every 20 ms during a DV transmission and none during
 *       an FM one. The first comes about 235 ms after the 0x04 (emulator, DSP time), after the stock D-STAR preamble
 *       and most of its header, so waiting for it would put that much D-STAR on the air before Frank Mode's own
 *       preamble. Frank Mode therefore starts at the key-up when (a) and (b) hold, and gives the transmission back to
 *       the stock modulation (and lets the PTT release through) if no encode command comes within FVG_ENC_WAIT.
 *
 * struct fv_txflags holds what the hook's interrupt contexts share about one transmission (the converter's override,
 * the engine's start / stop requests, the held PTT release); the fvt_* functions are every change the hook makes to
 * it, each called with interrupts off.
 *
 * Times are in the caller's units (the DSP hook: 0.5 ms converter blocks). Header-only, no libc; host tested by
 * tests/txgate_test.c. */
#ifndef FV_TXGATE_H
#define FV_TXGATE_H
#include <stdint.h>

#ifndef FVG_ENC_WAIT
#define FVG_ENC_WAIT 800u                 /* 400 ms in 0.5 ms blocks: the first encode command came after 469 blocks */
#endif

/* IDLE: stock. TRIAL: Frank Mode transmits, no encode command yet. ON: confirmed. */
enum { FVG_IDLE = 0, FVG_TRIAL, FVG_ON };
/* why the last key-up stayed (or went back to) stock, or 0 when Frank Mode has it */
enum { FVG_WHY_FRANK = 0, FVG_WHY_NOMODE, FVG_WHY_NOTDV, FVG_WHY_NOTXDV, FVG_WHY_NOENC };
/* what the caller must do */
enum { FVG_EV_NONE = 0, FVG_EV_CONFIRM, FVG_EV_REVERT };

struct fv_txgate {
    int state, mode, why;
    uint32_t t_key;                       /* time of the key-up (0x04)                                              */
    uint32_t enc_delay;                   /* the key-up to the first encode command                                 */
};

/* the key-up (0x04): mode = the mode Frank Mode would answer in (0 = stock D-STAR),
 * band_a_dv = (a), tx_dv = (b). Returns 1 when Frank Mode takes the transmission (on trial). */
static inline int fvg_keyup(struct fv_txgate *g, int mode, int band_a_dv, int tx_dv, uint32_t now)
{
    g->mode = mode; g->t_key = now; g->enc_delay = 0; g->state = FVG_IDLE;
    if (!mode) g->why = FVG_WHY_NOMODE;
    else if (!band_a_dv) g->why = FVG_WHY_NOTDV;
    else if (!tx_dv) g->why = FVG_WHY_NOTXDV;
    else { g->state = FVG_TRIAL; g->why = FVG_WHY_FRANK; }
    return g->state == FVG_TRIAL;
}
/* an encode command: CONFIRM the first time in time, REVERT when it comes too late */
static inline int fvg_encode(struct fv_txgate *g, uint32_t now)
{
    if (g->state != FVG_TRIAL) return FVG_EV_NONE;
    if (now - g->t_key > FVG_ENC_WAIT) { g->state = FVG_IDLE; g->why = FVG_WHY_NOENC; return FVG_EV_REVERT; }
    g->state = FVG_ON; g->enc_delay = now - g->t_key;
    return FVG_EV_CONFIRM;
}
/* every block: REVERT when the trial ran out without an encode command */
static inline int fvg_tick(struct fv_txgate *g, uint32_t now)
{
    if (g->state == FVG_TRIAL && now - g->t_key > FVG_ENC_WAIT) { g->state = FVG_IDLE; g->why = FVG_WHY_NOENC; return FVG_EV_REVERT; }
    return FVG_EV_NONE;
}
/* back to receive (0x01 [01]) */
static inline void fvg_end(struct fv_txgate *g) { g->state = FVG_IDLE; }

/* ---------------------------------------------------------------- the transmission's shared flags */
struct fv_txflags {
    int override;                         /* the converter writes Frank Mode's modulation into entry 7              */
    int req_start, req_stop, started;     /* the idle work starts / stops the engine's transmitter                  */
    int hold22, pend22, hold_n;           /* hold a PTT release (0x22); one is queued and held; blocks held so far  */
};
/* the gate took the key-up: Frank Mode's modulation from now on, start the transmitter, hold the PTT release */
static inline void fvt_take(volatile struct fv_txflags *f)
{ f->started = 0; f->req_stop = 0; f->req_start = 1; f->hold22 = 1; f->pend22 = 0; f->hold_n = 0; f->override = 1; }
/* stock from now on: the gate refused the key-up or gave it back. Returns 1 when it let a held release go. */
static inline int fvt_give_back(volatile struct fv_txflags *f)
{
    f->override = 0; f->hold22 = 0; f->req_start = 0;
    if (f->started) f->req_stop = 1;
    if (f->pend22) { f->pend22 = 0; return 1; }
    return 0;
}
/* PTT released (0x22): returns 1 when it is held (queued, the work runner skips it) until fvt_hold_tick lets it go */
static inline int fvt_ptt_release(volatile struct fv_txflags *f)
{
    if (!f->hold22) return 0;
    f->pend22 = 1; f->req_stop = 1; f->hold_n = 0;
    return 1;
}
/* every block: a held release goes once Frank Mode's transmission is over (done: terminator sent, modulation FIFO
 * empty), or after max blocks in any case. Returns 1 when it lets it go. */
static inline int fvt_hold_tick(volatile struct fv_txflags *f, int done, int max)
{
    if (!f->pend22) return 0;
    if ((f->started && done) || ++f->hold_n > max) { f->pend22 = 0; f->hold22 = 0; return 1; }
    return 0;
}
/* back to receive (0x01 [01]): the same as fvt_give_back; a release still held must not be dropped (returns 1: the
 * caller counts it as let go) */
static inline int fvt_rx_back(volatile struct fv_txflags *f) { return fvt_give_back(f); }

/* ---------------------------------------------------------------- the own call sign */
#define FVG_TXHDR_MY 27                   /* MY in the transmit header 0x80000644: flags[3], RPT2, RPT1, UR, MY, suffix */
/* the own call sign for YSF / M17 from the transmit header's MY field (8 characters, space padded, as Menu 610 sets
 * it): control characters, NULs and bytes above 126 become spaces first, then trailing spaces are trimmed; a blank
 * field gives "" (the caller keeps its built-in default) */
static inline int fvg_my_call(const volatile char *my8, char *out10)
{
    int n = 0;
    for (int i = 0; i < 8; i++) {
        char c = my8[i];
        out10[i] = (c >= 32 && c < 127) ? c : ' ';
        if (out10[i] != ' ') n = i + 1;
    }
    out10[n] = 0;
    return n;
}
/* the engine's own call sign (fv_config.call, 10 bytes) for this key-up: MY, else the built-in default dflt */
static inline void fvg_set_call(char *call10, const volatile char *my8, const char *dflt)
{
    char c[10];
    const char *s = fvg_my_call(my8, c) ? c : dflt;
    int i = 0;
    for (; i < 9 && s[i]; i++) call10[i] = s[i];
    call10[i] = 0;
}
#endif
