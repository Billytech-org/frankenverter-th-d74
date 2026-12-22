/* fv_kw.h - stock TH-D74 V1.11 RAM addresses (chapter 34 R notes) and the patch's shared declarations.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#ifndef FV_KW_H
#define FV_KW_H
#include <stdint.h>
#include "fv_pick.h"                         /* armbuild adds -I src */

#define KW_BANDST(b)    ((volatile uint8_t *)(0xC235AB70u + 0x10u * (unsigned)(b)))  /* +0 mem, +2 CALL, +3 mode, +4 VFO */
#define KW_WORK(b)      ((volatile uint8_t *)(0xC235C1A0u + 40u * (unsigned)(b)))    /* the working record             */
#define KW_RECALL(b)    ((volatile uint8_t *)(0xC235C29Cu + 40u * (unsigned)(b)))    /* the recalled memory            */
#define KW_VFOREC(i)    ((volatile uint8_t *)(0xC2354D2Cu + 40u * (unsigned)(i)))
#define KW_CLASS(b)     (*(volatile uint8_t *)(0xC235D3C8u + 20u * (unsigned)(b) + 2u))
#define KW_SCREEN       ((volatile uint8_t *)0xC235DB20u)                            /* +0 current screen id           */
#define KW_TXC_RET_PTT 0xC0028517u            /* tx_check's return address from 0xC0028512: PTT,   */
                                             /* Direct Reply, Break Call (0xC00285CE: pre-built) */
#define KW_PTT_CTX  7                         /* tx_check sp words: 0xC00284B4's saved r0 (ctx)   */
#define KW_PTT_PL   8                         /* and r1 (payload) on the PTT path (review fix 1)  */
#define KW_REC_MODE 9                         /* high nibble: 0 FM, 1 DV, 7 DR (R6b)          */
#define KW_REC_UR   15
#define KW_REC_RPT1 23
#define KW_REC_RPT2 31
#define KW_CLASS_FM 0
#define KW_CLASS_NFM 1
#define KW_CLASS_DR 2
#define KW_CLASS_DV 3
#define KW_MODE_VFO 0
#define KW_MODE_MR  1
#define KW_MODE_DR  2

/* boot epoch (D-B10, audit A4): an ARM-only word in the DSP image's unused line after FVPUB. The ARM program's DSP
 * loader rewrites it from segment 2 (zeros) at every start, so "not FVB1" means "first hook call of this start". */
#define FV_EPOCH_ADDR  0xC209FF80u
#define FV_EPOCH_MAGIC 0x31425646u           /* "FVB1" */

int  kw_set_write(unsigned off, unsigned len, const void *src);
int  kw_set_read(unsigned off, unsigned len, void *dst);
void kw_vfo_save(int band);
int  kw_ctl_band(void);
int  kw_lang(void);
void kw_popup(int idx);
struct kw_popup { uint8_t flags, pad[3]; uint8_t b4, b5, b6, pad2; char *text; };
void kw_status_text(struct kw_popup *p, int on);
void kw_status_overlay(int on);
void kw_sound(int id);
void kw_screen_push(int id);
int  kw_mode_ok(int band, int mode);             /* 0xC0011950: the set path's own validator, 0 = allowed    */
/* fv_cat.c: the CAT reply senders read off the stock ID handler (0xC002B078). kw_cat_qmark has 72 stock
 * callers, so it may be called but must never be hooked. */
void kw_cat_reply(const char *name, const void *payload, int len);
int  kw_cat_tx(const volatile uint8_t *cmd, int len, volatile uint8_t *ctx);
int  kw_cat_rx(const volatile uint8_t *cmd, int len, volatile uint8_t *ctx);
void kw_cat_qmark(void);
void kw_dvdr_set(int dv);                        /* 0xC0011E2A: DV/DR Select, 1 = DV, 0 = DR (no mode change) */
void kw_dvdr_toggle(void);                       /* 0xC008AD7E: DR -> DV (and DV -> DR) on the control band */
void kw_dvdr_after(void);                        /* 0xC008AE0E: the redraw its stock caller runs after it    */
void kw_f_cancel(void);
void kw_f_set_cursor(int c);

/* The microSD QSO log: the stock message calls fv_sd.c posts through (fv_stock.S explains why the no-wait
 * twins and not the blocking ones). */
int  kw_cur_task(void);
int  kw_smeter(int sel);                         /* 0xC0062D90: 1 = band A, 2 = band B; the level the CAT SM reads */
int  kw_msg_alloc_nw(int task, unsigned size, void **msg);
int  kw_msg_send_nw(int task, void *msg);
int  fv_sd_ready(void);
struct fv_qso;
int  fv_sd_write(const struct fv_qso *q);
extern uint32_t fv_sd_lines, fv_sd_hdrs, fv_sd_nocard, fv_sd_nomsg;
/* The radio's own QSO line, corrected where Frank rode the D-STAR transmitter (arm/patch/fv_sd.c, and
   src/fv_qso.h struct fv_txid for what the fields mean). fv_gate.c fills fv_txid at the key-up. */
struct fv_txid;
extern volatile struct fv_txid fv_txid;
extern uint32_t fv_sd_stocks, fv_sd_fixed;
void fv_sd_stock(char *line);
void fv_txid_clear(void);
void fv_txid_set(int mode);

void fv_dclean(const volatile void *p, unsigned n);
void fv_dinval(const volatile void *p, unsigned n);
unsigned fv_irq_off(void);                   /* fv_cache.c: IRQs masked, returns the old cpsr */
void fv_irq_restore(unsigned cpsr);

/* test counters at 0xC016E040 (tests/emu/bemu.py ASTAT_NAMES; append only, up to 32 words) */
struct fv_astat {
    uint32_t chan_calls, chan_band, gate_calls, gate_refused, gate_need, txb_calls, txb_forced, picks, pick_mode,
             menu_saves, popups, boots, pub_torn, idx_sanitized, badge_draws, badge_posts,
             pick_need,                          /* what fv_pick_set found missing for the mode just picked      */
             pp_calls,                           /* entries to fv_popup3, ours and the stock pop-ups alike       */
             mode_dv,                            /* MODE presses that turned band A's DR step into DV (ch.39b)   */
             ptt_norun,                          /* gated key-ups the transmit path never ran: see fv_cat.c       */
             cwl_draws, cwl_posts, cwl_yields,   /* fv_cwline.c: strip draws, posts, and ticks that yielded to   */
             cwl_relost,                         /* ...a running TNC; and times the glass had lost the strip     */
             dest_picks,                         /* fv_picker.c: destinations chosen from the F + [*MHz] list    */
             cat_picks,                          /* fv_picker.c: rows picked over CAT (FK N), not the keypad     */
             cat_keys,                           /* fv_cat.c: key events injected over CAT (FK Y / FK U)         */
             flag_draws, flag_posts,             /* fv_flag.c: caller-country draws by H1, posts by the tick     */
             flag_yields, flag_relost,           /* ...boxes handed back to Menu 620's DCS/CCS; lost re-posts    */
             cs_pub;                             /* fv_csign.c: call sign answers published (low 16 bits) and    */
                                                 /* how many found a call sign (high 16). The 32nd word: FULL    */
                                                 /* a running TNC. New fields go at the END - bemu.py reads      */
                                                 /* ptt_arm..ptt_dead out of fv_once at a fixed offset and the   */
                                                 /* same habit is cheap to keep here.                            */
};
extern volatile struct fv_astat fv_astat;

/* audit T13: the canary at the end of the code space, 0xC027FF00 (frank.c defines it, patch.ld places it; the
 * picker's title is read from it, so a short load shows on screen instead of running 0xFF bytes) */
struct fv_tail { char magic[4]; char title[20]; };
extern const struct fv_tail fv_tail;
extern volatile unsigned char fv_rt[32];

/* every one-shot flag of the patch, cleared by fv_boot_check at the first hook call of each start (D-B10). Later
 * tasks use these fields; add new one-shot state here, never as a separate static. */
struct fv_once {
    const char *msg;                         /* fv_gate.c: the text pop-up 3 shows, 0 = stock                     */
    int txb_frank;                           /* fv_gate.c: the last gate call chose Frank Mode (informational;    */
                                             /* the route hook decides by itself, R6b)                            */
    int picking;                             /* fv_picker.c: the next screen-0xD build is Frank's list            */
    uint8_t badge[2];                        /* fv_badge.c: the decided badge per band (0 = stock tag)            */
    uint8_t badge_drawn, badge_tick;         /* fv_badge.c: the badge H1 last drew; H4's tick divider             */
    uint8_t mode_said;                       /* fv_picker.c: fv_mode_step gave the band-B message this press     */
    uint8_t mode_from_dr;                    /* fv_picker.c: this lap entered DV from DR, so DR is put back      */
    /* fv_cat.c: the gate on software PTT, all three counted down by fv_ptt_tick on H4's 5 ms call. Boot clears
     * them with the rest of fv_once, so a radio that restarts is never left armed or keyed. */
    uint16_t ptt_arm;                        /* ticks of arming left (FK A); 0 = FK T is refused                  */
    uint16_t ptt_key;                        /* ticks of this key-up left; 0 = not keyed by us. THE CEILING       */
    uint16_t ptt_dead;                       /* ticks until the dead-man unkeys unless the host speaks again      */
    /* The start watchdog. The three counters above assume the radio IS transmitting; this one asks whether it
     * ever began. Frank rides the stock D-STAR transmitter, so every precondition that transmitter has - Menu 610
     * My Callsign above all - can make it refuse a key-up that the gate has already accepted and is now counting
     * down. New fields go after ptt_dead on purpose: bemu.py reads the three counters at a fixed +18. */
    uint16_t ptt_start;                      /* ticks left to confirm the key-up reached tx_check; 0 = settled    */
    uint32_t ptt_gate0;                      /* fv_astat.gate_calls when we keyed, to see it advance              */
};
extern volatile struct fv_once fv_once;

/* CW receive (arm/patch/fv_cw.c): the 5 ms poll of the DSP's window block, and what it decoded. */
void fv_cw_tick(void);
int fv_cw_present(void);
const char *fv_cw_line(void);
int fv_cw_line_len(void);
int fv_cw_wpm(void);
int fv_cw_margin(void);
int fv_cw_on(void);
uint32_t fv_cw_windows(void);
uint32_t fv_cw_edges(void);
uint32_t fv_cw_stuck(void);
uint16_t fv_cw_pitch(void);        /* the pitch the detector's filter is built for, 0 if none */
extern uint32_t fv_cw_lost;
extern uint32_t fv_cw_batches;

/* WORD INDICES INTO fv_stat. Every one is FV_<field>_W for the field of that name in tools/fkcat.py's FIELDS,
 * and tests/test_statlayout.py checks every constant in this file against that list by name - so a field
 * inserted in the middle of the struct cannot leave these pointing at its neighbour. Before that test existed
 * the two below were hand-maintained and unguarded, which is the same fault that had pres_frames read as a
 * counter in m48. */
#define FV_MAGIC_W      0                                  /* the module's own identity word */
#define FV_DBG_ADDR_W  91
#define FV_DBG_CAP_W   92
#define FV_VFRAMES_W    7
#define FV_LAST_MODE_W  8
#define FV_IN24_LOST_W  9
#define FV_VQ_LOST_W   10
#define FV_SRC_W       12
#define FV_DST_W       13
#define FV_GROUP_W     14
#define FV_SRC_CALL_W  15                                  /* three words of packed text */
#define FV_PRES_CALLS_W 22
#define FV_SET_FLAGS_W 65                                  /* v1 byte +3, as the module read it */
#define FV_TX_STATE_W  48                                  /* the engine's transmit state: 0 = idle (arm/patch/fv_wx.c) */
#define FV_TX_LAST_W   40                                  /* the last type-2 command: cmd << 8 | arg (arm/patch/fv_wx.c) */

/* fv_stat accessors shared with arm/patch/fv_log.c (defined in fv_cat.c, which owns FV_STAT_ADDR). */
uint32_t fv_stat_word(unsigned i);
void fv_stat_text(unsigned w, unsigned n, char *out, unsigned cap);
unsigned fv_stat_sat16(unsigned i);

/* The contact log (arm/patch/fv_log.c): one record per contact, in every mode, read with FK Q. */
struct fv_qso;
void fv_log_tick(void);
/* The caller's call sign into the presented header's MY (arm/patch/fv_csign.c, src/fv_csb.h). */
void fv_cs_tick(void);
int  fv_cs_lookup(uint32_t id, char *out);
uint32_t fv_log_count(void);
uint32_t fv_log_next(void);
const struct fv_qso *fv_log_at(uint32_t i);
int fv_log_format(const struct fv_qso *q, char *out, unsigned cap);
extern uint32_t fv_qso_next;
extern uint32_t fv_qso_dropped;
extern uint8_t fv_log_on;          /* Menu 656 QSO Log, as the module last published it */

/* The decoded CW line on the screen (arm/patch/fv_cwline.c): the TNC indicator strip, 70 x 12, 11 characters.
 * The safety case is docs/CWDISPLAY.md (and the emulator project's m54 notes, not published). */
int  fv_cwline_h1(uint16_t *p, int mode, int band);   /* 1 = we drew the rectangle; 0 = let stock draw */
void fv_cwline_tick(void);
const char *fv_cwline_shown(void);                    /* what is on the glass now, "" for nothing      */
int  fv_cwline_band(void);                            /* the band it is on, -1 when it is not up       */
int  fv_cwline_chars(void);

/* The caller's country beside the badge (arm/patch/fv_flag.c): DV elements 42/43's box, Menu 620 Off only. */
int  fv_flag_elem_of(uint32_t row);                   /* the element id from the draw's rect-table row    */
int  fv_flag_h1(uint16_t *p, int mode, int band, int elem);   /* 1 = handled; 0 = let stock draw          */
void fv_flag_tick(int shown, int recent);
int  fv_flag_shown(void);                             /* country + 1 on the glass, 0 = nothing            */

/* fv_cat.c */
void fv_ptt_tick(void);
int  fv_ptt_rx(void);                        /* back to receive now, PTT held or not: 0x00E00601 to task 0x0E (fv_wx.c) */

/* WIRES-X v1 (arm/patch/fv_wx.c, src/fv_wx.h, docs/WIRESX.md "Built") */
void fv_wx_tick(void);                       /* H4's 5 ms call: the receive ring, the ack, the timers            */
void fv_wx_reset(void);                      /* fv_boot_check: nothing stays armed across a start                */
void fv_wx_keyup(int mode, int dgid);        /* fv_txid_set: the DG-ID hang guard                                */
const char *fv_wx_refuse(void);              /* why no command can be armed now, or 0                            */
const char *fv_wx_arm(int cmd, uint32_t room);   /* arm a command; returns the pop-up text                     */
void fv_wx_status(char *o);                  /* the [Wires-X] status row, 20 bytes                               */
int  fv_wx_armed(void);

/* fv_state.c */
void fv_boot_check(void);
int  fv_band_class(int b);
int  fv_route_mode(int band);                /* fv_picker.c: the Frank MODE in a band's working record      */
int  fv_pick_cat(int idx);                   /* fv_picker.c: pick a row of the Frank list from the CAT task */
int  fv_pick_count(void);                    /* ...and how many rows there are (modes + favourites + table) */
int  fv_on_vfo(int b);
void fv_rt_refresh(int b);
void fv_rt_missing(int b, int on);
void fv_rt_picked(int b, int on);
int  fv_pub_read(struct fvp_pub *p);
void fv_settings_load(uint8_t *v1, uint8_t *ext);
void fv_settings_save(const uint8_t *v1, const uint8_t *ext);
void fv_rec_read(volatile const uint8_t *rec, char *ur, char *rpt1, char *rpt2);
void fv_rec_write(volatile uint8_t *rec, const char *ur, const char *rpt1, const char *rpt2);
/* fv_gate.c */
void fv_show_msg(const char *text);
/* what band A would do at PTT now (fv_decide; the PTT gate, the route hook and the badge share it) */
struct fv_dec {
    uint8_t pub_ok, tx, rx, cls;             /* module present (fv_pub_read); Frank TX on; Frank RX on (v1); class */
    uint8_t route, dest, how, mode;          /* the record's Frank route mode (0 none), route names a destination; */
                                             /* fvp_choose: FVP_STOCK/ROUTE/HEARD and the mode                     */
    uint8_t need, lock, recent, frank;       /* FVP_NEED_*; pub lock / recent mode; 1 = PTT goes out in Frank Mode */
};
void fv_decide(struct fv_dec *d);
void fv_decide_rec(struct fv_dec *d, volatile const uint8_t *rec);
/* the route hook's last call (tests): band, selector != 0, the copy's mode byte before and after the hook */
struct fv_rlog { uint8_t band, sel, mode_in, mode_out; };
extern volatile struct fv_rlog fv_rlog;
/* the PTT gate's last call (tests): band; ptt 1 = real PTT (tx_check called from 0xC0028512), 2 = a Direct Reply on
 * that path (never refused), 0 = the pre-built payload path; the need it found (0 when not checked); and a count of
 * calls from the pre-built payload path (Auto Reply, data senders) */
struct fv_glog { uint8_t band, ptt, need, other; };
extern volatile struct fv_glog fv_glog;
#endif
