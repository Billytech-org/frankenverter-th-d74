/* fv_gate.c - PTT gate (tx_check's is_tx_inhibit BL), the DV transmit route for a Frank route (the working-record
 * copy in the TX route builder), and the status-bar text of pop-up 3. Spec section 2 required information; part B
 * plan Task 6 (route hook: R6b).
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include "fv_kw.h"
#include "fv_route.h"
#include "../../src/fv_qso.h"       /* struct fv_txid: what the stock QSO line's TX row should have said */

int  orig_tx_gate(void);
void orig_route_rec(unsigned band, uint8_t *dst);
void orig_popup3(int a0, int a1, int a2, int a3);

/* the last route-hook call, for the emulator tests (tests/emu/b_gate.py): band, selector, mode byte before / after */
__attribute__((aligned(4))) volatile struct fv_rlog fv_rlog;
/* the last gate call, for the same tests: band, real PTT or not, the need found, pre-built path calls */
__attribute__((aligned(4))) volatile struct fv_glog fv_glog;

/* The decision for band A, shared with the badge (Task 9). Split into small functions so that no frame passes
 * -Wstack-usage=256 and the deepest path stays about 400 bytes (task 0xF has 712 B of never-touched stack). */
static __attribute__((noinline)) void fv_dec_route(struct fv_dec *d, volatile const uint8_t *rec)
{
    char ur[8], r1[8], r2[8];
    struct fv_route rt;
    fv_rec_read(rec, ur, r1, r2);
    fv_route_parse(r1, r2, ur, &rt);
    d->route = (uint8_t)(rt.fixed ? rt.mode : 0);
    d->dest = (uint8_t)(rt.fixed && rt.dest);
}
static __attribute__((noinline)) void fv_dec_need(struct fv_dec *d)
{
    uint8_t v1[FVP_V1_LEN], e[FVP_EXT_LEN];
    fv_settings_load(v1, e);
    d->rx = (uint8_t)fvp_v1_rx(v1);
    if (d->how != FVP_STOCK)
        d->need = (uint8_t)fvp_missing(d->mode, d->how == FVP_ROUTE ? FVP_SRC_ROUTE : FVP_SRC_HEARD, v1,
                                       fvp_ext_ok(e) ? e : 0, d->how == FVP_ROUTE && d->dest);
}
/* rec: band A's working record, or a copy of it taken a moment ago (the route hook passes its stack copy) */
void fv_decide_rec(struct fv_dec *d, volatile const uint8_t *rec)
{
    struct fvp_pub p;
    uint8_t *z = (uint8_t *)d;
    for (unsigned i = 0; i < sizeof *d; i++) z[i] = 0;
    d->cls = (uint8_t)fv_band_class(0);
    d->pub_ok = (uint8_t)fv_pub_read(&p);
    if (d->pub_ok) { d->tx = p.tx; d->lock = p.lock_mode; d->recent = p.recent_mode; }
    fv_dec_route(d, rec);
    /* VFO live, PICKED from the published runtime byte - the same bit the DSP reads, so the line this gate
       puts on the screen cannot disagree with the destination the transmitter actually uses. */
    struct fvp_in in = { d->route, (fv_on_vfo(0) ? FVP_RT_VFO : 0) | (fv_rt[0] & FVP_RT_PICKED),
                         d->lock, d->recent };
    struct fvp_out o = fvp_choose(&in);
    d->how = (uint8_t)o.how;
    d->mode = (uint8_t)o.mode;
    fv_dec_need(d);
    d->frank = (uint8_t)(d->pub_ok && d->tx && (d->cls == KW_CLASS_DV || d->cls == KW_CLASS_DR) &&
                         d->how != FVP_STOCK);
}
void fv_decide(struct fv_dec *d) { fv_decide_rec(d, KW_WORK(0)); }

/* ------------------------------------------------------------------ the stock QSO log's TX line */
/* Frank rides the D-STAR transmitter, so the firmware writes a TX line for every Frank key-up and calls it
   "DV". arm/patch/fv_sd.c corrects that line on its way to the card; THIS is where the truth for it is
   recorded, at the one moment it is known - the route builder, where Frank Mode takes the transmission.

   It is recorded rather than looked up later because later is too late to be sure: by the time the line is
   written the operator may have turned the dial, changed a talkgroup or switched Frank Mode off, and a log
   is supposed to say what happened, not what the radio would do now. The settings are read here, at the
   key-up, for the same reason the DSP re-reads them at every key-up (spec 3.2).

   mode 0 means "the last transmission was not Frank's", and every PTT clears it (fv_tx_gate_c) before the
   route builder can set it again. */
static void txid_num(volatile char *f, uint32_t v, int group)
{
    char tmp[FV_TXID_N];
    unsigned i;
    for (i = 0; i < FV_TXID_N; i++) tmp[i] = 0;
    if (v) {
        if (group) { tmp[0] = 'T'; tmp[1] = 'G'; fv_tsv_u32(tmp, 2, FV_TXID_N - 2, v); }
        else fv_tsv_u32(tmp, 0, FV_TXID_N, v);
    }
    for (i = 0; i < FV_TXID_N; i++) f[i] = tmp[i];
}
void fv_txid_clear(void) { fv_txid.mode = 0; }
__attribute__((noinline)) void fv_txid_set(int mode)
{
    uint8_t v1[FVP_V1_LEN], e[FVP_EXT_LEN];
    struct fvp_cfg c;
    unsigned i;
    fv_txid.mode = 0;
    for (i = 0; i < FV_TXID_N; i++) { fv_txid.caller[i] = 0; fv_txid.called[i] = 0; }
    if (mode < FVP_DMR || mode > FVP_M17) return;        /* D-STAR needs no correcting, and CW cannot key */
    fv_settings_load(v1, e);
    fvp_parse(v1, fvp_ext_ok(e) ? e : 0, &c);
    fv_wx_keyup(mode, c.dgid);               /* WIRES-X: a YSF over off DG-ID 0 starts the DG-ID hang guard */
    if (mode == FVP_DMR || mode == FVP_P25 || mode == FVP_NXDN) {
        txid_num(fv_txid.caller, c.own[mode], 0);
        txid_num(fv_txid.called, c.dst[mode], c.group[mode]);
    } else if (mode == FVP_M17) {
        for (i = 0; i < FV_TXID_N && c.m17[i]; i++) fv_txid.called[i] = c.m17[i];
    }
    /* YSF leaves both empty: its identity IS the call sign the radio already put in Caller. */
    fv_txid.mode = (uint8_t)mode;            /* last, so a half-filled stash is never the one that is used */
}

/* A Direct Reply on the PTT path. When ret is 0xC0028517 the caller is 0xC00284B4(ctx, payload, ...): it starts with
 * `push {r0, r1, r4-r7, lr}; sub sp, #0xc` and moves sp no further before the call at 0xC0028512, so with tx_check's
 * own push (16 bytes) its saved ctx is tsp[7] and payload tsp[8] (gdb, Task 6 review: ctx 0xC234DBC8, payload
 * 0xC234DBCC). It hands both to 0xC00289D8, which calls the route builder with r2 / r3 = payload[0] / [1] when
 * ctx[1] == 2, else 0x5F / 0x5F; so "selector 0" (Direct Reply: the route from the received header, sent stock) is
 * exactly ctx[1] == 2 && payload[0] == 0 && payload[1] == 0. Pointers outside DDR are not followed. */
static int fv_is_reply(const volatile uint32_t *tsp)
{
    uint32_t c = tsp[KW_PTT_CTX], p = tsp[KW_PTT_PL];
    if (c - 0xC0000000u >= 0x04000000u || p - 0xC0000000u >= 0x04000000u) return 0;
    const volatile uint8_t *ctx = (const volatile uint8_t *)c, *pl = (const volatile uint8_t *)p;
    return ctx[1] == 2 && pl[0] == 0 && pl[1] == 0;
}

/* ret: tx_check's own return address; tsp: tx_check's sp at the hooked BL. tx_check has two callers (R6b, Task 6
 * Step 1): 0xC0028512 on the PTT path (PTT, Direct Reply, Break Call; it runs before the route builder) and
 * 0xC00285CE in 0xC002859A, the pre-built payload path of Auto Reply (kind 7) and the data senders (kinds 6 / 9),
 * whose route was built before this check. Only a real PTT that is not a Direct Reply is refused: an automatic,
 * data or reply transmission is never stopped by Frank's missing information. The route hook gives the Frank route
 * only when nothing is missing and never to a reply, so those go out stock. */
#ifdef FV_SKYCMD
int fv_sky_active(void);                                       /* arm/skycmd/fv_sky.c */
#endif
int fv_tx_gate_c(int band, unsigned ret, const volatile uint32_t *tsp)
{
    fv_boot_check();
#ifdef FV_SKYCMD
    /* K1c (design notes): the Commander's screen text waits in fv_once.msg for pop-up 3's
     * handler (it runs later, in the UI task). A command frame's TX request passes this gate (kind "other") between
     * the post and the draw; the suspicion was that clearing the text here made pop-up 3 fall back to a stock text.
     * A data transmission is never refused below, so its text is left alone while the Commander runs. This alone
     * did not fix K1c (run 14b: "TX Inhibit!" 1 s later); the rest was the stock redraw, see fv_popup3. */
    if (!fv_sky_active() || (ret | 1u) == KW_TXC_RET_PTT)
#endif
    fv_once.msg = 0;
    fv_once.txb_frank = 0;
    fv_txid_clear();            /* every PTT: a stock transmission must not inherit a Frank key-up's mode */
    fv_astat.gate_calls++;
    int ptt = (ret | 1u) == KW_TXC_RET_PTT;
    fv_glog.band = (uint8_t)band;
    fv_glog.ptt = (uint8_t)ptt;
    fv_glog.need = 0;
    int r = orig_tx_gate();                                     /* the stock TX Inhibit first (R6)                */
    if (r) return r;
    if (!ptt) { fv_glog.other++; return 0; }                   /* pre-built payload: never refused by Frank      */
    if (band != 0) return 0;                                    /* Frank Mode transmits on band A only            */
    if (fv_is_reply(tsp)) { fv_glog.ptt = 2; return 0; }        /* Direct Reply: its route is the received one    */
    struct fv_dec d;
    fv_decide(&d);
    fv_astat.gate_need = d.frank ? d.need : 0;
    fv_glog.need = (uint8_t)(d.frank ? d.need : 0);
    if (d.frank && d.need) {
        fv_once.msg = fvp_need_text(d.need);
        fv_rt_missing(0, 1);
        fv_astat.gate_refused++;
        return 1;                                              /* refuse: reason 2, pop-up 3 shows the text     */
    }
    fv_rt_missing(0, 0);
    fv_once.txb_frank = d.frank;                               /* informational: the route hook decides itself  */
    return 0;
}
/* the hooked BL in tx_check (0xC002897C) has no AAPCS argument: the band is in r4 (R6). tx_check 0xC0028970 starts
 * with `push {r4, r5, r6, lr}` and moves sp no further before the BL, so its saved lr (its caller) is [sp, #12];
 * r2 = that sp, for the caller's frame (fv_is_reply). */
__attribute__((naked)) void fv_tx_gate(void)
{
    __asm__ volatile("ldr r1, [sp, #12]\n\tadd r2, sp, #0\n\tpush {r4, lr}\n\tmovs r0, r4\n\tbl fv_tx_gate_c\n\t"
                     "pop {r4, pc}\n");
}

/* The TX route builder 0xC0017070(out, band, r2, r3) copies the working record to its stack with
 * `bl 0xC0011BC4(band, copy)` at 0xC001707E, then tests the copy's mode nibble (byte 9 >> 4) at 0xC00170D4: 1 (DV)
 * sends RPT1 = RPT2 = DIRECT, 7 (DR) sends the record's RPT1 / RPT2 (R6b). The shim passes the reply selector,
 * which the builder keeps in r6 / r7 (its r2 / r3): 0 = Direct Reply, whose route comes from the received header
 * (0xC235D614), so it stays stock. Flags and r0-r3 are dead after the call; r4-r7 are preserved (AAPCS). */
__attribute__((naked)) void fv_route_shim(void)
{
    __asm__ volatile("movs r2, r6\n\torr r2, r7\n\tb fv_route_rec\n");   /* divided syntax: adds r2, r6, #0; orrs */
}
/* Band A in DV, not a Direct Reply, RPT2 = the Frank mark and Frank Mode will transmit (fv_decide, the gate's rule):
 * the copy's mode becomes DR, so the header carries RPT1 / RPT2 exactly as a DR PTT with the same fields. Only the
 * builder's own stack copy changes: the working, VFO and DR records are not written. Every transmission that builds
 * its route here takes this path: PTT, Break Call PTT, and the two data senders (kind 6 DV fast data, kind 9 D-PRS
 * GPS). Auto Reply (kind 7) never reaches it (R6b). */
void fv_route_rec(unsigned band, uint8_t *dst, unsigned sel)
{
    fv_boot_check();
    orig_route_rec(band, dst);
    fv_astat.txb_calls++;
    fv_rlog.band = (uint8_t)band;
    fv_rlog.sel = (uint8_t)(sel != 0);
    fv_rlog.mode_in = dst[KW_REC_MODE];
    fv_rlog.mode_out = dst[KW_REC_MODE];
    if (band != 0 || sel == 0 || (dst[KW_REC_MODE] >> 4) != 1 || !fvp_is_mark((const char *)dst + KW_REC_RPT2))
        return;
    struct fv_dec d;
    fv_decide_rec(&d, dst);
    if (!d.frank || d.need) return;
    dst[KW_REC_MODE] = (uint8_t)((dst[KW_REC_MODE] & 0x0F) | 0x70);
    fv_rlog.mode_out = dst[KW_REC_MODE];
    fv_astat.txb_forced++;
    fv_txid_set(d.mode);        /* what the stock QSO log's TX line should say (arm/patch/fv_sd.c) */
}

/* pop-up 3's show function (table word 0xC002EECC): Frank's text when the gate set one, else stock. fv_pp is
 * rewritten in full before every use, so it is not one-shot state. */
static struct kw_popup fv_pp;
static char fv_pp_text[0x28];
void fv_show_msg(const char *text)
{
    char *d = (char *)&fv_pp;
    for (unsigned i = 0; i < sizeof fv_pp; i++) d[i] = 0;
    int i = 0;
    for (; text[i] && i < 29; i++) fv_pp_text[i] = text[i];
    fv_pp_text[i] = 0;
    fv_pp.flags = (uint8_t)(2 | (kw_lang() == 1 ? 0 : 8));     /* warning icon; |8 unless Japanese (R6)          */
    fv_pp.b4 = 1;
    fv_pp.text = fv_pp_text;
    kw_status_text(&fv_pp, 1);
    kw_status_overlay(1);
    fv_astat.popups++;
}
#ifdef FV_SKYCMD
/* K1c (S2, gdb run k1c1): the pop-up task calls the CURRENT pop-up's show function on every event 0xC, and
 * stock code raises 0xC without a new pop-up request (0xC001AB16, 0xC0026ACC, 0xC00322C4, ...: status redraws, one
 * right after a Commander key-up). The one-shot text is gone by then, so that redraw drew stock pop-up 3 = message
 * 0x73 "TX Inhibit!". While the Commander runs, a redraw keeps Frank's last text; the only stock REQUEST of pop-up 3
 * (0xC002625C, the TX-refused path) is hooked (fv_sky_inhibit) and drops it, so a real inhibit still shows. */
static uint8_t fv_pp3_frank;
void fv_pp3_stock(void) { fv_pp3_frank = 0; }
#endif
void fv_popup3(int a0, int a1, int a2, int a3)
{
    fv_boot_check();
    fv_astat.pp_calls++;                /* so a missing pop-up says whether the stock dispatch reached us */
    const char *m = fv_once.msg;
#ifdef FV_SKYCMD
    if (!m && fv_pp3_frank && fv_sky_active()) { kw_status_text(&fv_pp, 1); kw_status_overlay(1); return; }
    fv_pp3_frank = m != 0;
#endif
    if (!m) { orig_popup3(a0, a1, a2, a3); return; }
    fv_show_msg(m);
    fv_once.msg = 0;        /* one-shot: kw_popup only posts event 0xC, so this handler runs after its caller has
                             * returned (0xC002EA18). A caller must leave the text set until then - the picker's
                             * pop-up was lost because it cleared it straight after kw_popup(3) - and the message
                             * must not survive for the next pop-up 3, so it is cleared here, where it was used.
                             * The TX gate still clears it at its own entry, which is what it did before. */
}
