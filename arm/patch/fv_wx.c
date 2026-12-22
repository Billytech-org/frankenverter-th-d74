/* fv_wx.c - WIRES-X v1 from the radio (docs/WIRESX.md, "Built"): arm a command from the destination list, let the
 * next PTT press send it instead of voice, and show what the node answered.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 *
 * THE PATH. A [Wires-X] row of F + [*MHz] (arm/patch/fv_picker.c) sets band A to YSF on DG-ID 0 - the hotspot's
 * WIRES-X gateway, option A of docs/WIRESX.md 3.2 - and calls fv_wx_arm, which builds the command's seven frames,
 * already coded for the air (src/fv_wx.h fvw_build), into the TX block. Nothing is keyed: the operator presses PTT,
 * the DSP finds the block armed at the YSF key-up and sends those frames instead of voice (src/fv_engine.h), and
 * acknowledges, and the tick below disarms. One command per press; the operator decides when the radio transmits.
 *
 * BACK TO RECEIVE BY ITSELF. The node answers about a second after it has the command (YSFGateway's reply timer), so
 * on the air the answer starts some 2.0-2.3 s after the key-up - and the radio stays keyed for as long as the PTT
 * is held, sending a dead carrier after the burst. On 2026-12-20 every command reached the hotspot and was answered,
 * and the radio showed "no answer" every time: the owner's presses that day ran 1.7-2.9 s, so the answer came while
 * the radio was still transmitting (docs/WIRESX.md "The reply that never arrived"; tests/emu/b_wiresx.py W8
 * reproduces it with the real reply, tests/data/wx_reply_conn_alabama_ysfgw.bin). So once the DSP's transmitter has
 * finished the burst (its tx_state seen running, then idle) and the PTT is still down (the last type-2 command is
 * still the key-up's, not 0x22), the tick ends the transmission itself (fv_ptt_rx: the "PTT released" message the key
 * sends, posted to the PTT task - Kenwood's CAT RX handler leaves a front-panel key-up keyed, fv_cat.c) - as a Yaesu
 * radio's D-X key does. The DSP still holds that release until its modulation is out (fv__tx_release), so nothing is
 * cut, and the radio does not key again while the PTT stays down: the next press is the next transmission.
 *
 * THE ANSWER. The DSP passes every received Data FR frame up through the RX ring (dsp/hook/fv_hook.c fv__wx_rx).
 * The tick drains the ring, reassembles (franken/dv_wiresx.h wx_rx_frame: frames placed by block and number, a
 * frame with a bad CRC leaves a hole, so a damaged answer gives no answer, never a wrong one), parses, writes the
 * status row's text, and raises the stock pop-up with it.
 *
 * SAFETY RULES, from the design (docs/WIRESX.md 4.1):
 *   - no automatic retry, and no second command while the first is unanswered (FV_WX_BUSY);
 *   - armed for FV_WX_ARMED at most, and disarmed at once if band A leaves YSF (MODE, another row, a channel);
 *   - the DG-ID hang guard: DGIdGateway keeps the DG-ID of the last over for RFHangTime (240 s on this hotspot), so
 *     a burst on DG-ID 0 within that time of a YSF over on another DG-ID would go to THAT DG-ID's reflector. No
 *     command is armed until FV_WX_GUARD has passed since the end of such an over; the row says "WX wait 3m".
 *
 * Runs in two tasks: fv_wx_arm in the UI task (the list's ENT) or the CAT task (FK N), fv_wx_tick in task 0xF
 * every 5 ms (H4, arm/patch/fv_badge.c). The state they share changes with IRQs masked.
 */
#ifdef FV_WX_HOST_TEST
/* tests/wxarm_test.c supplies fv_dclean, fv_dinval, fv_irq_off / restore, fv_stat_word, fv_route_mode,
 * fv_band_class, fv_once, kw_popup and the KW_ / FV_ constants before including this file */
#else
#include "fv_kw.h"
#endif
#include "../../src/fv_wx.h"

#define FV_WX_HZ     200u                    /* fv_wx_tick calls a second (H4: 5 ms)                              */
#define FV_WX_ARMED  (30u * FV_WX_HZ)        /* an armed command not sent by then is dropped                      */
#define FV_WX_ANSWER (8u * FV_WX_HZ)         /* the node answers 1 s after the burst, a CONNECT can be 3 s busy    */
#define FV_WX_BUSY   (5u * FV_WX_HZ)         /* no new command this soon after a sent one that is unanswered       */
#define FV_WX_GUARD  (240u * FV_WX_HZ)       /* DGIdGateway RFHangTime on the hotspot (docs/WIRESX.md 3.2 item 3)  */
#define FV_WX_BURST  (3u * FV_WX_HZ)         /* the DSP starts the burst at the ack: not seen running by then, hands off */
#ifndef FV_WX_MY
#define FV_WX_MY     ((volatile const uint8_t *)0xC0C002B1u)   /* Menu 610 My Callsign in the settings store       */
#endif
#define FV_WX_ROW    11u                     /* the status row's text after "Status: ": 8 + 11 = the row's 19     */

/* The two shared blocks (src/fv_wx.h). The magics are image data, as fv_csb's is: the DSP writes the ring only when
 * it finds one, so it never writes into an ARM patch that has no ring at this address. */
__attribute__((aligned(128), section(".data.fv_wxtx"))) volatile struct fvw_tx fv_wxtx = { FVW_TX_MAGIC, 0, 0, 0,
                                                                                            { 0 }, { { 0 } } };
__attribute__((aligned(128), section(".data.fv_wxrx"))) volatile struct fvw_rx fv_wxrx = { FVW_RX_MAGIC, 0, 0,
                                                                                            { 0 }, { { 0 } } };

enum { WX_IDLE = 0, WX_ARMED, WX_SENT };
/* everything the two tasks share; reset by fv_wx_reset at every start (fv_boot_check) */
struct fv_wxs {
    uint32_t t;                              /* fv_wx_tick calls                                                  */
    uint32_t armed_t, sent_t, guard_t;       /* when armed / sent / the guarded over was last seen transmitting    */
    uint32_t txseq;                          /* the TX block seq that is armed (even, never 0)                    */
    uint32_t rd;                             /* the next ring slot to read                                        */
    uint32_t room;                           /* the room of the command armed or sent (CONNECT)                   */
    uint32_t replies, cmds, sent;            /* counted, for tests/emu/b_wiresx.py                                */
    uint8_t state, cmd, seq, rd_ok;          /* WX_*; WX_CMD_*; the message sequence number; rd synced to wr      */
    uint8_t guard, guard_tx, answered, rel;  /* a guarded YSF over happened; it was ours; the sent one answered;   */
                                             /* rel: 0 burst not seen yet, 1 transmitting it, 2 done (see above)  */
    char status[20];                         /* what the status row says after "Status: ", from the last event    */
    uint32_t unkeys;                         /* returns to receive the tick made itself (tests/emu/b_wiresx.py)   */
};
struct fv_wxs fv_wxs;
static struct wx_rx fv_wxr;                  /* reassembly: 1.1 KB, so not on any stack                           */
static char fv_wx_pp[24];                    /* the pop-up's text (fv_once.msg points here until it is shown)      */

static void fv__wx_cpy(char *d, const char *s, int n)
{
    int i = 0;
    for (; i < n - 1 && s[i]; i++) d[i] = s[i];
    d[i] = 0;
}
static int fv__wx_dec(char *o, uint32_t v, int w)          /* w digits, zero padded; returns w                    */
{
    for (int i = w - 1; i >= 0; i--) { o[i] = (char)('0' + v % 10u); v /= 10u; }
    return w;
}
/* An event: the status row's short text (FV_WX_ROW characters at most), and a pop-up "WX " + pop (pop 0: the same). */
static void fv__wx_said(const char *row, const char *pop)
{
    fv__wx_cpy(fv_wxs.status, row, FV_WX_ROW + 1);
    fv__wx_cpy(fv_wx_pp, "WX ", sizeof fv_wx_pp);
    fv__wx_cpy(fv_wx_pp + 3, pop ? pop : row, sizeof fv_wx_pp - 3);
    fv_once.msg = fv_wx_pp;
    kw_popup(3);
}

/* Disarm: the block's frame count to 0 with the seq made odd first, so the DSP can never take a half-cleared block. */
static void fv__wx_disarm(void)
{
    fv_wxtx.seq |= 1u;
    fv_dclean(&fv_wxtx, 32);
    fv_wxtx.n = 0;
    fv_dclean(&fv_wxtx, 32);
}
void fv_wx_reset(void)
{
    fv_wxs.state = WX_IDLE;
    fv__wx_disarm();
}

/* The DG-ID guard's time left, in ticks (0 = none). */
static uint32_t fv__wx_guard_left(void)
{
    uint32_t e = fv_wxs.t - fv_wxs.guard_t;
    return fv_wxs.guard && e < FV_WX_GUARD ? FV_WX_GUARD - e : 0;
}

/* The key-up (arm/patch/fv_gate.c fv_txid_set): a YSF over on a DG-ID other than 0 starts the guard. */
void fv_wx_keyup(int mode, int dgid)
{
    fv_wxs.guard_tx = mode == FVP_YSF;
    if (mode == FVP_YSF && dgid != 0) { fv_wxs.guard = 1; fv_wxs.guard_t = fv_wxs.t; }
}

/* Why a command cannot be armed now, as the pop-up says it; 0 = it can. */
const char *fv_wx_refuse(void)
{
    static char w[24];
    uint32_t g = fv__wx_guard_left();
    if (g) {
        fv__wx_cpy(w, "WX wait ", sizeof w);
        w[8] = (char)('0' + (g + 60u * FV_WX_HZ - 1u) / (60u * FV_WX_HZ));
        fv__wx_cpy(w + 9, "m (DG-ID)", sizeof w - 9);
        return w;
    }
    if (fv_wxs.state == WX_SENT && fv_wxs.t - fv_wxs.sent_t < FV_WX_BUSY) return "WX busy: wait";
    return 0;
}

/* Menu 610 My Callsign, up to 8 characters, as the CSD carries it (padded with NULs; anything else stops it). */
static void fv__wx_my(char *c)
{
    int i = 0;
    for (; i < 8; i++) {
        uint8_t b = FV_WX_MY[i];
        if (!((b >= 'A' && b <= 'Z') || (b >= '0' && b <= '9') || b == '/' || b == '-')) break;
        c[i] = (char)b;
    }
    for (; i < 11; i++) c[i] = 0;
}

/* Arm command `cmd` (WX_CMD_DX / DISC / CONN) to `room`; band A is already on YSF DG-ID 0 (the picker did that).
 * Returns the text for the pop-up. */
const char *fv_wx_arm(int cmd, uint32_t room)
{
    char my[11];
    uint8_t seq = fv_wxs.seq;
    uint32_t s, sum = 0;
    fv__wx_my(my);
    unsigned irq = fv_irq_off();
    fv_wxs.state = WX_IDLE;
    s = (fv_wxtx.seq | 1u) + 1u;                 /* the next even number: never 0, never the one acked before       */
    fv_wxtx.seq = s - 1u;                        /* odd: being written                                              */
    fv_dclean(&fv_wxtx, 32);
    fv_irq_restore(irq);
    int n = fvw_build((uint8_t (*)[FVW_FRAME])fv_wxtx.f, cmd, room, &seq, my, 0);
    if (n <= 0) { fv__wx_disarm(); return "WX: cannot build"; }
    const volatile uint8_t *fb = (const volatile uint8_t *)fv_wxtx.f;    /* the whole array, not row 0 */
    for (int i = 0; i < n * FVW_FRAME; i++) sum += fb[i];
    fv_wxtx.n = (uint32_t)n;
    fv_wxtx.chk = fvw_tx_chk(s, (uint32_t)n, sum);
    fv_wxtx.seq = s;                             /* even: whole                                                     */
    fv_wxtx.magic = FVW_TX_MAGIC;
    fv_dclean(&fv_wxtx, sizeof fv_wxtx);
    irq = fv_irq_off();
    fv_wxs.seq = seq;
    fv_wxs.txseq = s;
    fv_wxs.cmd = (uint8_t)cmd;
    fv_wxs.room = room;
    fv_wxs.armed_t = fv_wxs.t;
    fv_wxs.state = WX_ARMED;
    fv_wxs.cmds++;
    fv_irq_restore(irq);
    return "WX armed: press PTT";
}

/* A reassembled message: a node's reply, or (the parrot loopback of docs/WIRESX.md stage 2) our own command. */
/* The row says the state in FV_WX_ROW characters ("Status: XX-ALABAMA"); the pop-up says it in full ("WX 02034
 * XX-ALABAMA LINK"). A linked room is shown on the row by its name, which is what the operator chose it by; the
 * number is in the pop-up and on the Connect row. */
static void fv__wx_msg(const uint8_t *m, int n)
{
    struct wx_reply r;
    char t[20], p[20];
    int k = 0;
    uint32_t room;
    p[0] = 0;
    if (wx_parse_reply(m, n, &r, 0, 0) == WX_A_DX || r.kind == WX_A_CONN) {
        if (r.linked == 1) {
            for (; k < 5 && r.room.id[k]; k++) p[k] = r.room.id[k];
            p[k++] = ' ';
            for (int i = 0; k < 16 && r.room.name[i]; i++) p[k++] = r.room.name[i];
            p[k] = 0;
            fv__wx_cpy(t, r.room.name[0] ? r.room.name : r.room.id, FV_WX_ROW + 1);
            for (k = 0; t[k]; k++) ;
            while (k && t[k - 1] == ' ') t[--k] = 0;                /* "XX-ALABAMA LINK" cut at 11: no trailing space */
        } else if (!r.long_form && r.status == '1') fv__wx_cpy(t, "busy", sizeof t);
        else if (!r.long_form && r.status == '0' && fv_wxs.cmd == WX_CMD_CONN) {
            fv__wx_cpy(t, "fail ", sizeof t);
            fv__wx_dec(t + 5, fv_wxs.room, 5);
            t[10] = 0;
            fv__wx_cpy(p, "failed ", sizeof p);
            fv__wx_cpy(p + 7, t + 5, 6);
        } else if (!r.long_form && r.status == '0') fv__wx_cpy(t, "offline", sizeof t);
        else fv__wx_cpy(t, "not linked", sizeof t);               /* '2', or a Yaesu node's "12" [R]            */
    } else if (r.kind == WX_A_LIST) {
        fv__wx_cpy(t, "   rooms", sizeof t);
        fv__wx_dec(t, (uint32_t)(r.nrooms > 99 ? 99 : r.nrooms), 2);
        fv__wx_cpy(p, "list ", sizeof p);
        fv__wx_cpy(p + 5, t, sizeof p - 5);
    } else {
        int c = wx_parse_cmd(m, n, &room);
        if (c == WX_CMD_NONE) return;
        fv__wx_cpy(t, c == WX_CMD_DX ? "echo DX" : c == WX_CMD_DISC ? "echo DISC" : "echo ", sizeof t);
        if (c == WX_CMD_CONN) { fv__wx_dec(t + 5, room, 5); t[10] = 0; }
    }
    fv_wxs.replies++;
    fv_wxs.answered = 1;
    if (fv_wxs.state == WX_SENT) fv_wxs.state = WX_IDLE;
    fv__wx_said(t, p[0] ? p : 0);
}

/* The DSP's ring: every slot from our read index to its write index; a slot that is not the one expected, or whose
 * check word is wrong, is skipped - the reassembler sees a hole there, which spoils that message and no other. */
static void fv__wx_ring(void)
{
    volatile struct fvw_rx *x = &fv_wxrx;
    uint8_t d1[20], d2[20];
    fv_dinval(x, 32);
    uint32_t w = x->wr;
    if (!fv_wxs.rd_ok) { fv_wxs.rd = w; fv_wxs.rd_ok = 1; return; }
    if (w - fv_wxs.rd > FVW_RING) fv_wxs.rd = w - FVW_RING;          /* overrun: the oldest are gone          */
    for (; fv_wxs.rd != w; fv_wxs.rd++) {
        volatile struct fvw_slot *q = &x->s[fv_wxs.rd % FVW_RING];
        fv_dinval(q, sizeof *q);
        if (q->n != fv_wxs.rd || q->chk != fvw_slot_chk(q)) continue;
        for (int i = 0; i < 20; i++) { d1[i] = q->d1[i]; d2[i] = q->d2[i]; }
        int len = wx_rx_frame(&fv_wxr, q->fi, q->fn, q->ft, q->bn, q->bt, d1, q->ok & 1, d2, (q->ok >> 1) & 1);
        if (len > 0) fv__wx_msg(fv_wxr.buf, len);
    }
}

/* H4's 5 ms call. */
void fv_wx_tick(void)
{
    fv_wxs.t++;
    fv__wx_ring();
    if (fv_wxs.state == WX_ARMED) {
        fv_dinval(&fv_wxrx, 32);
        if (fv_wxrx.ack == fv_wxs.txseq) {                      /* the DSP took it at a key-up: sent          */
            unsigned irq = fv_irq_off();
            fv_wxs.state = WX_SENT;
            fv_wxs.sent_t = fv_wxs.t;
            fv_wxs.answered = 0;
            fv_wxs.rel = 0;
            fv_wxs.sent++;
            fv_irq_restore(irq);
            fv__wx_disarm();
            fv__wx_cpy(fv_wxs.status, "waiting", sizeof fv_wxs.status);
        } else if (fv_wxs.t - fv_wxs.armed_t >= FV_WX_ARMED) {
            fv_wxs.state = WX_IDLE;
            fv__wx_disarm();
            fv__wx_said("not sent", "not sent (30 s)");
        } else if (fv_wxs.t % 20u == 0 && (fv_band_class(0) != KW_CLASS_DV || fv_route_mode(0) != FVP_YSF)) {
            fv_wxs.state = WX_IDLE;                             /* band A left YSF: MODE, another row ...    */
            fv__wx_disarm();
            fv__wx_cpy(fv_wxs.status, "cancelled", sizeof fv_wxs.status);
        }
    } else if (fv_wxs.state == WX_SENT) {
        /* Back to receive once the burst is out (the header comment): tx_state seen running and then idle again,
         * with the PTT still down - the last type-2 command is still the key-up's 0x01 / 0x04, not the release
         * 0x22 or the return 0x01 [01]. Only "seen running" counts as the start: the ack is written back the moment
         * the DSP takes the block, fv_stat a little later, so a 0 read just after the ack is the old value. */
        if (fv_wxs.rel < 2 && fv_wxs.t % 4u == 0) {
            if (fv_stat_word(FV_TX_STATE_W) != 0) fv_wxs.rel = 1;
            else if (fv_wxs.rel == 1) {
                uint32_t last = fv_stat_word(FV_TX_LAST_W);
                if (last != 0x0100u && (last & 0xFF00u) != 0x0400u) fv_wxs.rel = 2;   /* already let go          */
                else if (fv_ptt_rx() == 0) { fv_wxs.rel = 2; fv_wxs.unkeys++; }   /* no message: next poll    */
            }
            /* never seen running: hands off. Seen running, it is waited for however long it takes (to the 8 s answer
             * window at most): the emulator's DSP runs at ~0.4x the ARM's tick, and a 1.05 s burst took 4 s of ticks */
            if (fv_wxs.rel == 0 && fv_wxs.t - fv_wxs.sent_t >= FV_WX_BURST) fv_wxs.rel = 2;
        }
        if (fv_wxs.t - fv_wxs.sent_t >= FV_WX_ANSWER) {
            fv_wxs.state = WX_IDLE;
            if (!fv_wxs.answered) fv__wx_said("no answer", 0);
        }
    }
    /* the guard runs from the END of a guarded over: keep restarting it while that over is still on the air */
    if (fv_wxs.guard && fv_wxs.guard_tx && fv_wxs.t % 20u == 0 && fv__wx_guard_left()
        && fv_stat_word(FV_TX_STATE_W) != 0)
        fv_wxs.guard_t = fv_wxs.t;
}

/* The status row of the list: "Status: " and the state, 19 characters at most - a field, not a command (owner,
 * 2026-12-20: "a status field should identify as a status field"). Choosing it still asks the node (WX_CMD_DX). */
void fv_wx_status(char *o)
{
    uint32_t g = fv__wx_guard_left();
    int k = 8;
    fv__wx_cpy(o, "Status: ", 9);
    if (g) {
        fv__wx_cpy(o + 8, "wait  m", 8);
        o[13] = (char)('0' + (g + 60u * FV_WX_HZ - 1u) / (60u * FV_WX_HZ));
        return;
    }
    const char *s = fv_wxs.state == WX_ARMED ? "press PTT" : fv_wxs.state == WX_SENT ? "waiting"
                  : fv_wxs.status[0] ? fv_wxs.status : "unknown";
    for (int i = 0; s[i] && k < 19; i++) o[k++] = s[i];
    o[k] = 0;
}
int fv_wx_armed(void) { return fv_wxs.state == WX_ARMED; }
