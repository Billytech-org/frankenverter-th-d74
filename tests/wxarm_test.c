/* wxarm_test.c - the ARM side of WIRES-X v1 (arm/patch/fv_wx.c), compiled for the host with the shared memory, the
 * stock calls and the DSP played by this file: the DSP's two jobs are written here exactly as dsp/hook/fv_hook.c
 * does them (fv__wx_take: take a whole armed block and ack it; fv__wx_rx: a Data FR frame into the ring).
 * Rows: arming builds a block the DSP accepts and that decodes to the command; the ack disarms it (one press, one
 * command); the timers (30 s armed, 8 s answer, 5 s busy); band A leaving YSF cancels; the DG-ID hang guard (240 s
 * from the END of an over on DG-ID != 0) refuses and says so; a node's reply, a failed connect, "not linked" and our
 * own command echoed back are each shown; a torn ring slot gives no message, never a wrong one; a ring overrun;
 * N the REAL reply YSFGateway sent on the air on 2026-12-20 (tests/data/wx_reply_conn_alabama_ysfgw.bin) through the
 * ring to the status row; O the return to receive once the burst is out while the PTT is still held (the cause of
 * that day's "no answer"), and never when the PTT was already released or the burst was never seen.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <string.h>
#include <stdint.h>

#define FV_WX_HOST_TEST 1
#define FV_TX_STATE_W 48                 /* arm/patch/fv_kw.h (tests/test_statlayout.py checks it)             */
#define FV_TX_LAST_W  40
#define KW_CLASS_DV 3
static uint32_t stat_w[96];
#define fv_stat_word(i) (stat_w[(i)])
#define fv_dclean(p, n) ((void)0)
#define fv_dinval(p, n) ((void)0)
static unsigned fv_irq_off(void) { return 0; }
static void fv_irq_restore(unsigned c) { (void)c; }
static int route_mode = 4, band_class = KW_CLASS_DV;
static int fv_route_mode(int b) { (void)b; return route_mode; }
static int fv_band_class(int b) { (void)b; return band_class; }
static struct { const char *msg; } fv_once;
static int popups;
static char popped[32];
static void kw_popup(int i) { (void)i; popups++; snprintf(popped, sizeof popped, "%s", fv_once.msg ? fv_once.msg : ""); }
static uint8_t my_call[8] = "N0CALL";
static int unkeyed, nomsg;                                       /* fv_ptt_rx: the "PTT released" post, counted; */
static int fv_ptt_rx(void) { if (nomsg) { nomsg--; return -1; } unkeyed++; return 0; }   /* nomsg: pool empty */
#define FV_WX_MY ((volatile const uint8_t *)my_call)
#include "../arm/patch/fv_wx.c"

static int checks, fails;
#define CHECK(c, ...) do { checks++; if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); \
                           printf(__VA_ARGS__); printf("\n"); } } while (0)

/* ---- the DSP, as dsp/hook/fv_hook.c ---- */
static const volatile uint8_t *dsp_wx; static int dsp_n;
static int dsp_take(void)                                        /* fv__wx_take at a YSF key-up */
{
    const volatile struct fvw_tx *t = &fv_wxtx;
    uint32_t seq = t->seq, n = t->n, sum = 0;
    dsp_n = 0;
    if (t->magic != FVW_TX_MAGIC || fv_wxrx.magic != FVW_RX_MAGIC || (seq & 1u) || !n || n > FVW_TX_MAX) return 0;
    const volatile uint8_t *f = (const volatile uint8_t *)t->f;
    for (uint32_t a = 0; a < n * FVW_FRAME; a++) sum += f[a];
    if (t->chk != fvw_tx_chk(seq, n, sum)) return 0;
    dsp_wx = f; dsp_n = (int)n;
    fv_wxrx.ack = seq;
    return (int)n;
}
static int torn_next;
static void dsp_rx(const uint8_t *pk)                            /* fv__wx_rx for one frame, from its packed bits */
{
    float s[YSF_FRAME_BITS]; uint8_t f4[4];
    for (int b = 0; b < YSF_FRAME_BITS; b++) s[b] = fvw__get(pk, b) ? 1.f : -1.f;
    if (ysf_fich_decode(s + 40, f4, 0) != 0) return;
    uint32_t w = fv_wxrx.wr;
    volatile struct fvw_slot *q = &fv_wxrx.s[w % FVW_RING];
    q->fi = f4[0] >> 6; q->bn = f4[0] & 3u; q->bt = f4[1] >> 6; q->fn = (f4[1] >> 3) & 7u; q->ft = f4[1] & 7u;
    q->dgid = f4[3] & 0x7Fu; q->ok = 0;
    for (int c = 0; c < 2 && q->fi == YSF_FI_COMM; c++)
        if (ysf_dch_decode(s, 72 * c, 72, (uint8_t *)(c ? q->d2 : q->d1), 0) == 0) q->ok |= (uint8_t)(1u << c);
    q->n = w;
    q->chk = fvw_slot_chk(q);
    if (torn_next) { torn_next = 0; q->d2[3] ^= 0x40; }        /* the ARM read it mid-rewrite                  */
    fv_wxrx.wr = w + 1;
}
static void ticks(uint32_t n) { while (n--) fv_wx_tick(); }

/* a message, framed as a node frames it, through the DSP's receive path */
static void send_msg(const uint8_t *m, int n, int torn_frame)
{
    static struct wx_frm f[16]; uint8_t c1[20], c2[20], c3[20], pk[FVW_FRAME];
    memset(c1, ' ', 20); memcpy(c1 + 10, "N0CALL-Y", 8); memset(c2, ' ', 20); memset(c3, ' ', 20);
    int k = wx_frames(f, 16, m, n, c1, c2, c3, ' ');
    for (int i = 0; i < k; i++) {
        fvw_frame(pk, f[i].fi, f[i].fn, f[i].ft, f[i].bn, f[i].bt, 0, f[i].d1, f[i].d2);
        if (i == torn_frame) torn_next = 1;
        dsp_rx(pk);
        fv_wx_tick();                                            /* 5 ms per 100 ms frame is plenty; one is enough */
    }
}
static int reply(uint8_t *m, int kind, char status, const char *room, const char *name)
{
    int n = kind == WX_A_DX ? 129 : 91;
    memset(m, ' ', (size_t)n);
    const uint8_t h[5] = { 0x08, 0x5D, (uint8_t)kind, 0x5F, 0x26 }; memcpy(m, h, 5);
    memcpy(m + 5, "45409", 5); memcpy(m + 10, "N0CALL-Y  ", 10); memcpy(m + 20, "N0CALL_WPSD   ", 14);
    m[34] = '1'; m[35] = (uint8_t)status;
    if (room) { memcpy(m + 36, room, 5); memcpy(m + 41, name, strlen(name)); }
    memcpy(m + 57, "000", 3);
    m[n - 2] = WX_END; m[n - 1] = wx_sum(m, n - 1);
    return n;
}
static const char *row(void) { static char o[20]; fv_wx_status(o); return o; }

int main(void)
{
    uint8_t m[200];
    /* boot */
    fv_wx_reset();
    ticks(3);
    CHECK(!strcmp(row(), "Status: unknown") && !dsp_take(), "nothing armed at the start: row '%s'", row());

    /* A. arm CONNECT 00001: a block the DSP takes, decoding to the command from N0CALL */
    const char *r = fv_wx_arm(WX_CMD_CONN, 1);
    CHECK(!strcmp(r, "WX armed: press PTT") && fv_wx_armed() && !strcmp(row(), "Status: press PTT"), "A arm: '%s' / '%s'", r, row());
    CHECK(dsp_take() == 7, "A the DSP takes a whole 7-frame block");
    {
        struct wx_rx x; wx_rx_reset(&x); int len = 0;
        float s[YSF_FRAME_BITS]; struct wx_frm w; int ok1, ok2, dg;
        for (int i = 0; i < dsp_n; i++) {
            for (int b = 0; b < YSF_FRAME_BITS; b++) s[b] = fvw__get((const uint8_t *)dsp_wx + FVW_FRAME * i, b) ? 1.f : -1.f;
            if (wx_frame_from_air(s, &w, &ok1, &ok2, &dg) == 0) {
                int l = wx_rx_frame(&x, w.fi, w.fn, w.ft, w.bn, w.bt, w.d1, ok1, w.d2, ok2);
                if (l > 0) len = l;
                if (i == 3) CHECK(!memcmp(w.d1, "**********N0CALL    ", 20) && dg == 0, "A CSD1 from Menu 610, DG-ID 0");
            }
        }
        uint32_t room;
        CHECK(len == 17 && wx_parse_cmd(x.buf, len, &room) == WX_CMD_CONN && room == 1 && x.buf[4] == 0x20, "A it is CONNECT 00001, model 0x20");
    }
    /* B. the ack: sent, disarmed (a second key-up sends voice), busy */
    ticks(1);
    CHECK(!fv_wx_armed() && !strcmp(row(), "Status: waiting") && !dsp_take() && fv_wxs.sent == 1, "B ack -> sent, disarmed: '%s'", row());
    CHECK(fv_wx_refuse() && !strcmp(fv_wx_refuse(), "WX busy: wait"), "B a second command is refused while unanswered");
    /* C. the reply: linked to 00001 PARROT */
    popups = 0;
    send_msg(m, reply(m, WX_A_CONN, '3', "00001", "PARROT"), -1);
    CHECK(!strcmp(row(), "Status: PARROT") && popups == 1 && !strcmp(popped, "WX 00001 PARROT") && !fv_wx_refuse(),
          "C a CONNECT reply: row '%s', pop-up '%s' (%d)", row(), popped, popups);
    /* D. a torn slot: no message at all; the next whole reply is shown */
    popups = 0;
    send_msg(m, reply(m, WX_A_DX, '2', 0, ""), 3);
    CHECK(popups == 0 && !strcmp(row(), "Status: PARROT"), "D a torn slot spoils that reply and shows nothing wrong (%d)", popups);
    send_msg(m, reply(m, WX_A_DX, '2', 0, ""), -1);
    CHECK(popups == 1 && !strcmp(row(), "Status: not linked"), "D the clean repeat: '%s'", row());
    /* E. a failed CONNECT names the room asked for */
    fv_wx_arm(WX_CMD_CONN, 2034); dsp_take(); ticks(1);
    send_msg(m, reply(m, WX_A_CONN, '0', 0, ""), -1);
    CHECK(!strcmp(row(), "Status: fail 02034") && !strcmp(popped, "WX failed 02034"), "E failed: '%s' / '%s'", row(), popped);
    /* F. no answer within 8 s */
    fv_wx_arm(WX_CMD_DX, 0); dsp_take(); ticks(1);
    popups = 0;
    ticks(FV_WX_ANSWER - 2);
    CHECK(popups == 0 && !strcmp(row(), "Status: waiting"), "F still waiting just before 8 s");
    ticks(2);
    CHECK(popups == 1 && !strcmp(row(), "Status: no answer") && !strcmp(popped, "WX no answer") && !unkeyed,
          "F no answer: '%s' (and no return to receive: the burst was never seen, %d)", row(), unkeyed);
    /* G. armed but never sent: dropped after 30 s */
    fv_wx_arm(WX_CMD_DISC, 0);
    ticks(FV_WX_ARMED + 1);
    CHECK(!fv_wx_armed() && !dsp_take() && !strcmp(row(), "Status: not sent") && !strcmp(popped, "WX not sent (30 s)"),
          "G 30 s: '%s' / '%s'", row(), popped);
    /* H. band A leaves YSF: cancelled */
    fv_wx_arm(WX_CMD_DISC, 0);
    route_mode = 1; ticks(25); route_mode = 4;
    CHECK(!fv_wx_armed() && !dsp_take() && !strcmp(row(), "Status: cancelled"), "H MODE away: '%s'", row());
    /* I. our own command echoed (the parrot loopback, stage 2) */
    { uint8_t q = 0; int n = wx_cmd(m, sizeof m, &q, WX_CMD_CONN, 0x20, 2034, 0); send_msg(m, n, -1); }
    CHECK(!strcmp(row(), "Status: echo 02034") && !strcmp(popped, "WX echo 02034"), "I echo: '%s'", row());
    /* J. the DG-ID guard: from the END of a YSF over on DG-ID 2 */
    fv_wx_keyup(FVP_YSF, 2);
    stat_w[FV_TX_STATE_W] = 3;                                   /* the over goes on for 60 s                   */
    ticks(60 * FV_WX_HZ);
    stat_w[FV_TX_STATE_W] = 0;
    CHECK(fv_wx_refuse() && !strcmp(fv_wx_refuse(), "WX wait 4m (DG-ID)") && !strcmp(row(), "Status: wait 4m"),
          "J guard right after a 60 s over: '%s' / '%s'", fv_wx_refuse() ? fv_wx_refuse() : "-", row());
    ticks(200 * FV_WX_HZ);
    CHECK(fv_wx_refuse() && !strcmp(row(), "Status: wait 1m"), "J 200 s later: '%s'", row());
    ticks(41 * FV_WX_HZ);
    CHECK(!fv_wx_refuse() && strcmp(row(), "Status: wait 1m"), "J 241 s after the over ended: free ('%s')", row());
    fv_wx_keyup(FVP_YSF, 0);
    CHECK(!fv_wx_refuse(), "J a YSF over on DG-ID 0 does not start the guard");
    fv_wx_keyup(FVP_DMR, 0);
    CHECK(!fv_wx_refuse(), "J another mode does not start it");
    /* K. ring overrun: 20 frames with no tick, then one: nothing breaks, the reader catches up */
    {
        uint8_t pk[FVW_FRAME], d[20];
        memset(d, ' ', 20);
        for (int i = 0; i < 20; i++) { fvw_frame(pk, YSF_FI_COMM, 2, 3, 0, 0, 0, d, d); dsp_rx(pk); }
        ticks(1);
        CHECK(fv_wxs.rd == fv_wxrx.wr, "K overrun: read index caught up (%u / %u)", fv_wxs.rd, fv_wxrx.wr);
    }
    /* L. a start (fv_boot_check) disarms */
    fv_wx_arm(WX_CMD_DX, 0);
    fv_wx_reset();
    CHECK(!fv_wx_armed() && !dsp_take(), "L a restart leaves nothing armed");
    /* M. no call sign in Menu 610 (Full Reset): the CSD carries spaces, the command still builds */
    memset(my_call, 0, sizeof my_call);
    CHECK(!strcmp(fv_wx_arm(WX_CMD_DX, 0), "WX armed: press PTT") && dsp_take() == 7, "M blank Menu 610 still arms");
    memcpy(my_call, "N0CALL", 7);
    fv_wx_reset();

    /* O. back to receive by itself once the burst is out, PTT held - the 2026-12-20 "no answer" (fv_wx.c header).
     * The DSP's tx_state as fv_stat publishes it: still 0 (stale) right after the ack, running, then idle. */
    {
        unkeyed = 0;
        ticks(FV_WX_BUSY);
        stat_w[FV_TX_STATE_W] = 0; stat_w[FV_TX_LAST_W] = 0x0401;   /* keyed: 0x01 [00], 0x04 [01]               */
        fv_wx_arm(WX_CMD_CONN, 2034); dsp_take();
        ticks(40);                                                 /* the ack seen; fv_stat not caught up yet    */
        CHECK(unkeyed == 0 && fv_wxs.rel == 0, "O a stale idle tx_state right after the ack releases nothing (%d)", unkeyed);
        stat_w[FV_TX_STATE_W] = 2; ticks(150);                     /* the burst, 0.75 s                          */
        CHECK(unkeyed == 0 && fv_wxs.rel == 1, "O nothing while the burst is on the air (%d)", unkeyed);
        stat_w[FV_TX_STATE_W] = 0; ticks(4);
        CHECK(unkeyed == 1 && fv_wxs.unkeys == 1, "O the burst is out and the PTT still down: back to receive (%d)", unkeyed);
        ticks(400);
        CHECK(unkeyed == 1, "O once per command (%d)", unkeyed);
        /* a slow burst (the emulator's DSP runs at ~0.4x the ARM's tick): still released when it ends */
        ticks(FV_WX_ANSWER);
        unkeyed = 0;
        fv_wx_arm(WX_CMD_DX, 0); dsp_take(); ticks(1);
        stat_w[FV_TX_STATE_W] = 2; ticks(5 * FV_WX_HZ); stat_w[FV_TX_STATE_W] = 0; ticks(4);
        CHECK(unkeyed == 1, "O a burst that took 5 s of ticks is still followed by the release (%d)", unkeyed);
        /* the PTT already released (0x22 seen): the stock release is under way - leave it alone */
        ticks(FV_WX_ANSWER);
        unkeyed = 0;
        fv_wx_arm(WX_CMD_DX, 0); dsp_take(); ticks(1);
        stat_w[FV_TX_STATE_W] = 2; ticks(40); stat_w[FV_TX_LAST_W] = 0x2200; stat_w[FV_TX_STATE_W] = 0; ticks(40);
        CHECK(unkeyed == 0, "O PTT released before the burst ended: no second release (%d)", unkeyed);
        /* ... or already back in receive (0x01 [01]) */
        ticks(FV_WX_ANSWER);
        fv_wx_arm(WX_CMD_DX, 0); dsp_take(); ticks(1);
        stat_w[FV_TX_LAST_W] = 0x0401; stat_w[FV_TX_STATE_W] = 2; ticks(40);
        stat_w[FV_TX_LAST_W] = 0x0101; stat_w[FV_TX_STATE_W] = 0; ticks(40);
        CHECK(unkeyed == 0, "O already back in receive: nothing (%d)", unkeyed);
        ticks(FV_WX_ANSWER);
        /* the message pool empty at the first try: the next poll posts it, once */
        fv_wx_arm(WX_CMD_DX, 0); dsp_take(); ticks(1);
        nomsg = 2;
        stat_w[FV_TX_LAST_W] = 0x0401; stat_w[FV_TX_STATE_W] = 2; ticks(40); stat_w[FV_TX_STATE_W] = 0; ticks(4);
        CHECK(unkeyed == 0 && fv_wxs.rel == 1 && fv_wxs.unkeys == 2, "O no message: not counted, tried again (%d)", unkeyed);
        ticks(40);
        CHECK(unkeyed == 1 && nomsg == 0 && fv_wxs.rel == 2 && fv_wxs.unkeys == 3,
              "O posted on a later poll, once (%d, unkeys %u)", unkeyed, (unsigned)fv_wxs.unkeys);
        ticks(FV_WX_ANSWER);
        stat_w[FV_TX_LAST_W] = 0;
    }

    /* N. the REAL reply (YSFGateway, on the air 2026-12-20): six frames, through the DSP's ring, after a CONNECT
     * 02034 whose key-up went back to receive by itself */
    {
        static uint8_t fr[8][FVW_FRAME];
        FILE *fp = fopen("tests/data/wx_reply_conn_alabama_ysfgw.bin", "rb");
        int n = fp ? (int)fread(fr, FVW_FRAME, 8, fp) : 0;
        if (fp) fclose(fp);
        if (!fp) printf("wxarm_test: N SKIP: tests/data/wx_reply_conn_alabama_ysfgw.bin is not distributed (a private on-air capture)\n");
        else {
        CHECK(n == 6, "N the fixture holds six frames (%d)", n);
        unkeyed = 0;
        fv_wx_arm(WX_CMD_CONN, 2034); dsp_take(); ticks(1);
        stat_w[FV_TX_LAST_W] = 0x0401; stat_w[FV_TX_STATE_W] = 2; ticks(200); stat_w[FV_TX_STATE_W] = 0; ticks(4);
        CHECK(unkeyed == 1 && !strcmp(row(), "Status: waiting"), "N sent, back to receive: '%s' (%d)", row(), unkeyed);
        ticks(200);                                                /* the node's 1 s reply timer                   */
        popups = 0;
        for (int i = 0; i < n; i++) { dsp_rx(fr[i]); ticks(20); }
        CHECK(popups == 1 && !strcmp(row(), "Status: XX-ALABAMA") && !strcmp(popped, "WX 02034 XX-ALABAMA")
              && fv_wxs.state == WX_IDLE && fv_wxs.answered, "N the real reply: row '%s', pop-up '%s' (%d)", row(), popped, popups);
        ticks(FV_WX_ANSWER);
        CHECK(!strcmp(row(), "Status: XX-ALABAMA"), "N no 'no answer' after it: '%s'", row());
        stat_w[FV_TX_LAST_W] = 0;
            }
    }

    printf("wxarm_test: %d checks, %d failed\n", checks, fails);
    return fails != 0;
}
