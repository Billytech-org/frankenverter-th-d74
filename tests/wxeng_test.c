/* wxeng_test.c - WIRES-X v1 on the radio's code paths (docs/WIRESX.md "Built"), on the host:
 *   1. the ARM's air coder (src/fv_wx.h fvw_frame) is bit-exact against dv_wiresx.h's wx_frame_air for every frame of
 *      every command at every sequence number, and for multi-block replies, on DG-IDs 0, 9 and 127;
 *   2. fvw_build: seven frames (three headers, FN 0, FN 1, the terminator twice), DG-ID 0, model byte 0x20, the exact bytes;
 *   3. the ENGINE sends a burst handed to it (src/fv_engine.h fv__tx_hdr, as dsp/hook/fv_hook.c fv__wx_take hands it)
 *      instead of voice, in the radio's task configuration, and comes back to idle - with the shortest PTT press
 *      that still gets the whole burst out inside the hook's 0.65 s release hold measured, not assumed;
 *   4. its modulation, through the engine's own receiver and the Data FR hook franken/dv_rx.h calls (DV_YSF_FR, the
 *      same decode fv__wx_rx does), reassembles to the exact command: CONNECT 00001, model 0x20, DG-ID 0;
 *   5. a node's reply sent the same way parses to "linked to 00001 PARROT";
 *   6. the next YSF key-up with nothing armed is ordinary voice: V/D 2 frames, the route's DG-ID, no Data FR;
 *   7. the REAL reply YSFGateway put on the air on 2026-12-20 (tests/data/wx_reply_conn_alabama_ysfgw.bin, six frames),
 *      modulated as the hotspot sends it (a TXDelay preamble, then the frames back to back), received by the SAME
 *      engine that has just sent a CONNECT burst - its key-up released, its transmitter idle, the reply starting 1.0 s
 *      later as YSFGateway's reply timer has it - through the receiver and the Data FR hook to the exact message:
 *      CONNECT, linked, 02034 XX-ALABAMA LINK. And again with the reply starting the moment the transmitter is idle.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <string.h>
#include <math.h>
#include <stdlib.h>

/* the receive hook: what fv__wx_rx does on the DSP, into a host-side reassembler (and a count of frame kinds) */
static void host_wx_rx(const float *s, const unsigned char *f4);
#define DV_YSF_FR(s, f4) host_wx_rx(s, f4)
#include "../src/fv_engine.h"
#include "../src/fv_wx.h"

static int fails, checks;
#define CHECK(c, ...) do { checks++; if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); \
    printf(__VA_ARGS__); printf("\n"); } } while (0)

static struct wx_rx RX;
static int rx_len, rx_fr, rx_dgid = -1, rx_bad;
static uint8_t rx_msg[WX_MSG_MAX];
static void host_wx_rx(const float *s, const unsigned char *f4)
{
    struct fvw_slot q;
    struct ysf_fich fi;
    memset(&q, 0, sizeof q);
    ysf_fich_unpack(&fi, f4);
    q.fi = (uint8_t)fi.fi; q.fn = (uint8_t)fi.fn; q.ft = (uint8_t)fi.ft; q.bn = (uint8_t)fi.bn; q.bt = (uint8_t)fi.bt;
    q.dgid = (uint8_t)fi.dgid;
    for (int c = 0; c < 2 && fi.fi == YSF_FI_COMM; c++)
        if (ysf_dch_decode(s, 72 * c, 72, c ? q.d2 : q.d1, 0) == 0) q.ok |= (uint8_t)(1u << c);
    q.chk = fvw_slot_chk(&q);
    rx_fr++; rx_dgid = q.dgid;
    if (q.fi == YSF_FI_COMM && q.ok != 3) rx_bad++;
    int n = wx_rx_frame(&RX, q.fi, q.fn, q.ft, q.bn, q.bt, q.d1, q.ok & 1, q.d2, (q.ok >> 1) & 1);
    if (n > 0) { rx_len = n; memcpy(rx_msg, RX.buf, (size_t)n); }
}

/* frames from the voice path, seen through the frame sink: DT of every YSF frame, and the DG-ID */
static int vd2_frames, fr_frames, any_dgid = -1;
static void sink_frame(void *ctx, const struct dv_frame *f)
{
    (void)ctx;
    if (f->mode != DV_MODE_YSF || !(f->has & DV_F_FICH)) return;
    if (f->ysf_dt == YSF_DT_VD2) vd2_frames++;
    if (f->ysf_dt == YSF_DT_FR) fr_frames++;
    any_dgid = f->dgid;
}

#define BLK 2000                                     /* converter blocks a second (24 samples at 48 kHz)        */
#define HOLD_BLK 1300                                /* FV_HOLD_MAX in dsp/hook/fv_hook.c                       */
static struct fv_config CFG;
static int16_t AIR[48000 * 6];

/* One key-up in the radio's task configuration (as tests/txrel_test.c): PTT held `keyed_s`, the burst (or nothing)
 * handed over after fv_tx_start as fv__wx_take does. Returns blocks from the release to idle (-1 never); the
 * modulation goes to AIR (int16, 48 kHz), *nair samples. */
static long keyup(uint8_t (*burst)[FVW_FRAME], int nburst, double keyed_s, long *nair, int dgid)
{
    static struct fv_engine e;
    memset(&e, 0, sizeof e);
    fv_init(&e, &CFG, 0);
    e.work_inline = 0; e.work_dec_max = 2; e.spk_ext = 1; e.mic_ext = 1; e.tx_ahead = 4800;
    if (fv_tx_start(&e, DV_MODE_YSF) != DV_MODE_YSF) return -2;
    e.tx.dgid = dgid;                                 /* what the route "YSF<n>" gives the radio's key-up         */
    if (nburst) { e.wx = burst[0]; e.wx_n = nburst; }
    long stop = (long)(keyed_s * BLK), idle = -1, k = 0;
    for (long blk = 0; blk < stop + 6 * BLK && k + 24 <= (long)(sizeof AIR / 2); blk++) {
        if (blk == stop) fv_tx_stop(&e);
        if (blk % 40 == 0 && blk < stop) { int16_t pcm[160]; memset(pcm, 0, sizeof pcm); fv_mic_write8k(&e, pcm, 160); }
        fv_work(&e);
        fv_tx(&e, 0, AIR + k, 24);                       /* the converter's call (fv_tx_f32 is this plus scaling) */
        k += 24;
        if (blk >= stop && e.tx_state == FV_TX_IDLE && idle < 0 && FV_RN(&e.mod24) == 0) idle = blk - stop;
        if (idle >= 0 && blk > stop + idle + 400) break;
    }
    *nair = k;
    return idle;
}
static void receive(const int16_t *x, long n)
{
    static struct fv_engine r;
    static int16_t z[960];
    fv_init(&r, &CFG, 0);
    r.rx.sink.frame = sink_frame;                     /* the engine's own sink is not needed here                */
    wx_rx_reset(&RX); rx_len = 0; rx_fr = 0; rx_bad = 0; rx_dgid = -1;
    vd2_frames = fr_frames = 0; any_dgid = -1;
    for (long i = 0; i < n; i += 960) fv_rx(&r, x + i, 0, n - i < 960 ? (int)(n - i) : 960);
    for (int i = 0; i < 48; i++) fv_rx(&r, z, 0, 960);
    dv_rx_flush(&r.rx);
}

/* a YSFGateway CONNECT reply, 91 bytes, laid out by [G] (tests/wiresx_test.c mk_conn_reply) */
static int conn_reply(uint8_t *m)
{
    memset(m, ' ', 90);
    const uint8_t h[5] = { 0x08, 0x5D, 0x41, 0x5F, 0x26 }; memcpy(m, h, 5);
    memcpy(m + 5, "45409", 5); memcpy(m + 10, "N0CALL-Y  ", 10); memcpy(m + 20, "N0CALL_WPSD   ", 14);
    m[34] = '1'; m[35] = '3';
    memcpy(m + 36, "00001", 5); memcpy(m + 41, "PARROT          ", 16); memcpy(m + 57, "000", 3);
    memcpy(m + 70, "Parrot        ", 14); memcpy(m + 84, "00000", 5);
    m[89] = WX_END; m[90] = wx_sum(m, 90);
    return 91;
}

/* The hotspot's air for raw frames: one TXDelay preamble frame (0x77: +3 / -3, MMDVM's YSF preamble) and the frames
 * back to back, through an engine's burst path with its 350 ms hold dropped - what tools fv_host wx FILE does. */
static long hotspot_air(uint8_t (*fr)[FVW_FRAME], int n, int16_t *out, long cap)
{
    static struct fv_engine h;
    static uint8_t all[FVW_TX_MAX][FVW_FRAME];
    long len = 0, k = 0;
    memset(all[0], 0x77, FVW_FRAME);
    memcpy(all[1], fr, (size_t)n * FVW_FRAME);
    fv_init(&h, &CFG, 0);
    if (fv_tx_start(&h, DV_MODE_YSF) != DV_MODE_YSF) return 0;
    h.wx = all[0]; h.wx_n = n + 1;
    fv_tx_stop(&h);
    while (len + 960 <= cap) { int l = fv_tx(&h, 0, out + len, 960); len += 960; if (!l && !fv_tx_active(&h)) break; }
    while (k < len && !out[k]) k++;                        /* the hold: silence until the first symbol           */
    memmove(out, out + k, (size_t)(len - k) * 2);
    return len - k;
}
/* One engine, as the DSP has one: a CONNECT burst sent from a key-up released after `press` seconds, then - once the
 * transmitter is idle, which is when dsp/hook/fv_hook.c starts feeding the receivers again - `gap` seconds of
 * silence and the hotspot's reply. Returns the receive hook's frame count; RX / rx_msg hold what it reassembled. */
static int16_t REPLY[48000 * 2];
static int tx_then_rx(uint8_t (*burst)[FVW_FRAME], int nburst, double press, const int16_t *rep, long nrep, double gap)
{
    static struct fv_engine e;
    static int16_t mod[24], z[24];
    memset(&e, 0, sizeof e);
    fv_init(&e, &CFG, 0);
    e.work_inline = 0; e.work_dec_max = 2; e.spk_ext = 1; e.mic_ext = 1; e.tx_ahead = 4800;
    wx_rx_reset(&RX); rx_len = 0; rx_fr = 0; rx_bad = 0; rx_dgid = -1;
    if (fv_tx_start(&e, DV_MODE_YSF) != DV_MODE_YSF) return -1;
    e.wx = burst[0]; e.wx_n = nburst;
    long stop = (long)(press * BLK), blk = 0;
    for (; blk < 6 * BLK && (blk <= stop || e.tx_state != FV_TX_IDLE || FV_RN(&e.mod24)); blk++) {
        if (blk == stop) fv_tx_stop(&e);
        fv_work(&e);
        fv_tx(&e, 0, mod, 24);
    }
    if (e.tx_state != FV_TX_IDLE) return -2;
    long g = (long)(gap * 48000), n = g + nrep + 48000;
    for (long i = 0; i < n; i += 24) {                     /* the converter's 24-sample blocks, the receivers in work */
        const int16_t *x = i >= g && i - g + 24 <= nrep ? rep + (i - g) : z;
        fv_rx(&e, x, 0, 24);
        fv_work(&e);
    }
    return rx_fr;
}

int main(void)
{
    static uint8_t burst[FVW_TX_MAX][FVW_FRAME];
    memset(&CFG, 0, sizeof CFG);
    CFG.id = 3112345u; CFG.tg = 91; CFG.cc = 1; CFG.nac = 0x293; CFG.ran = 1;
    memcpy(CFG.call, "N0CALL", 7);

    /* 1. fvw_frame == wx_frame_air, bit for bit */
    {
        int bad = 0, n_frames = 0;
        uint8_t m[WX_MSG_MAX], c1[20], c2[20], c3[20], pk[FVW_FRAME], bits[YSF_FRAME_BITS];
        static struct wx_frm f[WX_FRM_MAX];
        wx_csd_radio("N0CALL", c1, c2, c3);
        for (int s = 0; s < 256; s++) for (int c = 0; c < 3; c++) {
            uint8_t q = (uint8_t)s;
            int cmd = c == 0 ? WX_CMD_DX : c == 1 ? WX_CMD_DISC : WX_CMD_CONN;
            int n = wx_cmd(m, sizeof m, &q, cmd, WX_MODEL_FRANK, (uint32_t)(s * 389 % 100000), 0);
            int k = wx_frames(f, WX_FRM_MAX, m, n, c1, c2, c3, ' ');
            for (int i = 0; i < k; i++) {
                int dg = s % 3 == 0 ? 0 : s % 3 == 1 ? 9 : 127;
                memset(bits, 0, sizeof bits);
                wx_frame_air(&f[i], dg, bits);
                fvw_frame(pk, f[i].fi, f[i].fn, f[i].ft, f[i].bn, f[i].bt, dg, f[i].d1, f[i].d2);
                for (int b = 0; b < YSF_FRAME_BITS; b++) if (bits[b] != fvw__get(pk, b)) { bad++; break; }
                n_frames++;
            }
        }
        /* and a long message of several blocks (BN / BT > 0) with arbitrary bytes */
        for (int i = 0; i < 1031; i++) m[i] = (uint8_t)(i * 7 + 3);
        int k = wx_frames(f, WX_FRM_MAX, m, 1031, c1, c2, c3, ' ');
        for (int i = 0; i < k; i++) {
            memset(bits, 0, sizeof bits);
            wx_frame_air(&f[i], 0, bits);
            fvw_frame(pk, f[i].fi, f[i].fn, f[i].ft, f[i].bn, f[i].bt, 0, f[i].d1, f[i].d2);
            for (int b = 0; b < YSF_FRAME_BITS; b++) if (bits[b] != fvw__get(pk, b)) { bad++; break; }
            n_frames++;
        }
        CHECK(bad == 0 && n_frames > 3000, "1. fvw_frame is bit-exact against wx_frame_air (%d of %d frames differ)", bad, n_frames);
    }

    /* 2. the seven frames of CONNECT 00001 */
    uint8_t seq = 5;
    int nb = fvw_build(burst, WX_CMD_CONN, 1, &seq, "N0CALL", 0);
    {
        float soft[YSF_FRAME_BITS];
        struct wx_frm w; int ok1, ok2, dg, fis = 0;
        CHECK(nb == 7 && seq == 6, "2. CONNECT is 7 frames (%d) and uses one sequence number", nb);
        for (int i = 0; i < nb; i++) {
            for (int b = 0; b < YSF_FRAME_BITS; b++) soft[b] = fvw__get(burst[i], b) ? 1.f : -1.f;
            if (wx_frame_from_air(soft, &w, &ok1, &ok2, &dg) == 0 && ok1 && ok2 && dg == 0) fis |= 1 << (w.fi * 4 + w.fn);
            if (i == 4) {
                static const uint8_t want[17] = { 0x05, 0x5D, 0x23, 0x5F, 0x20, '0', '0', '0', '0', '1',
                                                  ' ', ' ', ' ', ' ', ' ', 0x03, 0 };
                uint8_t wb[17]; memcpy(wb, want, 17); wb[16] = wx_sum(wb, 16);
                CHECK(w.fn == 1 && !memcmp(w.d2, wb, 17), "2. FN 1 carries 05 5D 23 5F 20 '00001' + 5 spaces 03 sum");
            }
            if (i == 3) CHECK(!memcmp(w.d1, "**********N0CALL    ", 20), "2. FN 0 CSD1 = ten '*' + N0CALL");
        }
        CHECK(fis == (1 << 0 | 1 << 4 | 1 << 5 | 1 << 8), "2. headers, FN 0, FN 1, terminators, all DG-ID 0, all CRCs good (%#x)", fis);
        uint8_t s2 = 0x73;                           /* DX at 115 would sum to 0x03: fvw_build skips to 116 like wx_cmd */
        CHECK(fvw_build(burst, WX_CMD_DX, 0, &s2, "N0CALL", 0) == 7 && s2 == 0x75, "2. the sum-0x03 skip applies");
        CHECK(fvw_build(burst, WX_CMD_ALL, 1, &s2, "N0CALL", 0) == -1, "2. v1 builds DX / DISC / CONN only");
        seq = 5;
        nb = fvw_build(burst, WX_CMD_CONN, 1, &seq, "N0CALL", 0);
    }

    /* 3. the engine sends it, and the shortest PTT press that still gets it all out inside the release hold */
    long nair = 0;
    {
        double shortest = -1;
        for (int ms = 20; ms <= 1200; ms += 20) {
            long idle = keyup(burst, nb, ms / 1000.0, &nair, 0);
            if (idle >= 0 && idle <= HOLD_BLK) { shortest = ms / 1000.0; break; }
        }
        printf("  3. shortest PTT press that finishes the burst inside the %.2f s hold: %.2f s\n", HOLD_BLK / (double)BLK, shortest);
        CHECK(shortest > 0 && shortest <= 0.45, "3. a press of 0.45 s or less is enough (%.2f s)", shortest);
        long idle = keyup(burst, nb, 3.0, &nair, 0);
        CHECK(idle >= 0 && idle < 10, "3. held 3 s: the burst is long over and the release finds the engine idle (%ld)", idle);
        idle = keyup(burst, nb, 0.5, &nair, 0);
        CHECK(idle >= 0 && idle <= HOLD_BLK, "3. a 0.5 s press: idle %.3f s after the release", idle / (double)BLK);
    }
    /* 4. its air, received: the exact command */
    {
        receive(AIR, nair);
        uint32_t room = 0;
        int c = wx_parse_cmd(rx_msg, rx_len, &room);
        CHECK(rx_len == 17 && c == WX_CMD_CONN && room == 1 && rx_msg[4] == 0x20 && rx_msg[0] == 5,
              "4. received: %d bytes, command %d room %u model %#x", rx_len, c, room, rx_len ? rx_msg[4] : 0);
        CHECK(rx_dgid == 0 && rx_fr == 7 && rx_bad == 0 && vd2_frames == 0,
              "4. DG-ID %d, %d Data FR frames, %d bad, %d voice frames", rx_dgid, rx_fr, rx_bad, vd2_frames);
    }
    /* 5. a node's reply, the same way */
    {
        uint8_t m[100], c1[20], c2[20], c3[20], pk[FVW_TX_MAX][FVW_FRAME];
        static struct wx_frm f[8];
        int n = conn_reply(m);
        memset(c1, ' ', 20); memcpy(c1 + 10, "N0CALL-Y", 8); memset(c2, ' ', 20); memset(c3, ' ', 20);
        int k = wx_frames(f, 8, m, n, c1, c2, c3, ' ');
        for (int i = 0; i < k; i++) fvw_frame(pk[i], f[i].fi, f[i].fn, f[i].ft, f[i].bn, f[i].bt, 0, f[i].d1, f[i].d2);
        long idle = keyup(pk, k, 2.0, &nair, 0);
        receive(AIR, nair);
        struct wx_reply r;
        int kind = wx_parse_reply(rx_msg, rx_len, &r, 0, 0);
        CHECK(k == 6 && idle >= 0 && kind == WX_A_CONN && r.linked == 1 && !strcmp(r.room.id, "00001")
              && !strcmp(r.room.name, "PARROT"), "5. a CONNECT reply (%d frames) parses: kind %#x linked %d room '%s' '%s'",
              k, kind, r.linked, r.room.id, r.room.name);
    }
    /* 6. the next YSF key-up with nothing armed is voice */
    {
        long idle = keyup(burst, 0, 1.5, &nair, 3);
        receive(AIR, nair);
        CHECK(idle >= 0 && vd2_frames >= 8 && fr_frames == 0 && rx_fr == 0 && any_dgid == 3,
              "6. plain YSF after a command: %d V/D 2 frames, %d Data FR, DG-ID %d", vd2_frames, fr_frames, any_dgid);
    }

    /* 7. the real reply, received by the engine that has just transmitted */
    {
        static uint8_t fr[FVW_TX_MAX][FVW_FRAME];
        FILE *fp = fopen("tests/data/wx_reply_conn_alabama_ysfgw.bin", "rb");
        int n = fp ? (int)fread(fr, FVW_FRAME, FVW_TX_MAX - 1, fp) : 0;
        if (fp) fclose(fp);
        if (!fp) printf("wxeng_test: 7. SKIP: tests/data/wx_reply_conn_alabama_ysfgw.bin is not distributed (a private on-air capture)\n");
        else {
        CHECK(n == 6, "7. the fixture holds six frames (%d)", n);
        long nrep = hotspot_air(fr, n, REPLY, (long)(sizeof REPLY / 2));
        uint8_t q = 9;
        int nb2 = fvw_build(burst, WX_CMD_CONN, 2034, &q, "N0CALL", 0);
        for (int k = 0; k < 2; k++) {
            double gap = k ? 0.0 : 1.0;
            int got = tx_then_rx(burst, nb2, 0.5, REPLY, nrep, gap);
            struct wx_reply r;
            int kind = wx_parse_reply(rx_msg, rx_len, &r, 0, 0);
            CHECK(got == 6 && rx_bad == 0 && rx_len == 91 && kind == WX_A_CONN && r.linked == 1 && !strcmp(r.room.id, "02034")
                  && !strcmp(r.room.name, "XX-ALABAMA LINK") && rx_dgid == 0,
                  "7. the real reply %.1f s after our own burst: %d frames (%d bad), %d bytes, kind %#x linked %d '%s' '%s'",
                  gap, got, rx_bad, rx_len, kind, r.linked, r.room.id, r.room.name);
        }
            }
    }

    printf("wxeng_test: %d checks, %d failed\n", checks, fails);
    return fails != 0;
}
