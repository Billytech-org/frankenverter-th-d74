/* e5_test.c - routes, the lock and the DMR timeslot in the engine (step E5, docs/ROUTES.md). Exit status 0 = PASS.
 *
 *   1. a DMR call (CC1, 3112345 -> TG91) locks the receiving engine to DMR with its colour code
 *   2. a later DMR call (CC5, -> TG777) keeps the mode and CC1 but moves the destination (owner decision D1 (c))
 *   3. a P25 call on the locked channel does not change the mode (D1); every mode is still decoded (D2)
 *   4. a DV channel's UR names the destination; a Frank route (RPT2 FRANK  G) wins over the lock
 *   5. a channel change clears the lock: nothing to transmit in (D3, stock D-STAR)
 *   6. a repeater downlink (base-station sync, CACH) gives the slot: TC 1 -> TS2, TC 0 -> TS1; mobile sync: none
 *   7. after a downlink, a DMR key-up starts in the inbound slot: its first burst starts 30 ms after a downlink burst of
 *      the same slot (TS 102 361-1 4.2), 60 ms after one of the other slot (both modulo the 60 ms frame); after a mobile
 *      call it is not aligned
 *   8. YSF and M17 send the transmit header's MY (Menu 610) as the own call sign, as the DSP hook sets it at key-up
 *      (fv_txgate.h, fvg_set_call); a blank MY keeps the built-in default
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../src/fv_engine.h"
#include "../src/fv_txgate.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } \
                           else { printf("ok   "); printf(__VA_ARGS__); printf("\n"); } } while (0)

static const struct fv_config CFG_RX = { .default_mode = DV_MODE_DMR, .id = 3167890, .call = "N0BBB",
                                         .tg = 9, .cc = 0, .nac = 0x293, .ran = 0, .can = 0 };

static int16_t air[48000 * 20];
static long nair;
static struct fv_fir up2;              /* 24 kHz modulation -> 48 kHz, as fv_tx does                              */
static void out48(void *ctx, int16_t s) { (void)ctx; if (nair < (long)(sizeof air / sizeof air[0])) air[nair++] = s; }
static void out24(void *ctx, int16_t s) { float y[2]; fv_interp(&up2, (float)s, y); out48(ctx, fv_sat16(y[0])); out48(ctx, fv_sat16(y[1])); }
static void quiet(long n) { for (long i = 0; i < n; i++) out48(0, 0); }

/* a call as a mobile sends it, from the engine's own transmitter (configured channel parameters and destination) */
static void call(int mode, int cc, uint32_t src, uint32_t dst, double secs)
{
    static struct fv_engine A; static int16_t mic[960], mod[960];
    struct fv_config c = { .default_mode = mode, .id = src, .call = "N0CALL", .tg = dst,
                           .cc = cc, .nac = 0x293, .ran = 1, .can = 0 };
    fv_init(&A, &c, 0);
    fv_tx_start(&A, mode);
    for (long i = 0; i < (long)(secs * 48000); i += 960) { fv_tx(&A, mic, mod, 960); for (int j = 0; j < 960; j++) out48(0, mod[j]); }
    fv_tx_stop(&A);
    while (fv_tx_active(&A)) { int k = fv_tx(&A, 0, mod, 960); for (int j = 0; j < k; j++) out48(0, mod[j]); }
}
/* the same call on a repeater's downlink: every 30 ms a CACH and a burst; ours in the slot whose TC is tc, idle
 * bursts in the other */
static void dmr_repeater(int cc, uint32_t src, uint32_t dst, int nv, int tc)
{
    static struct dv_tx t; static struct dv_txframe f; struct dv_mod m;
    static uint8_t unit[288], idle[264]; uint8_t info[96];
    dv_zero(info, sizeof info);
    dmr_build_data(idle, info, cc, DMR_DT_IDLE, DMR_SYNC_BS_DATA);
    dv_mod_init(&m, DV_MODE_DMR, out24, 0);
    fv_fir_init(&up2, fv_h2, FV_H2_N, 2);
    dv_tx_dmr_begin(&t, cc, src, dst);
    for (int k = -1; k <= nv; k++) {
        if (k < 0) dv_tx_dmr_lc(&t, 0, &f);
        else if (k == nv) dv_tx_dmr_lc(&t, 1, &f);
        else { uint8_t v[216]; for (int j = 0; j < 3; j++) dv_voice_test_frame(DV_VC_AMBE2_72, v + 72 * j, 72); dv_tx_dmr_voice(&t, v, &f); }
        uint64_t sy = dv_bits_get64(f.bits + DMR_SYNC_POS, 48);
        if (sy == DMR_SYNC_MS_DATA) dmr_put_sync(f.bits, DMR_SYNC_BS_DATA);
        if (sy == DMR_SYNC_MS_VOICE) dmr_put_sync(f.bits, DMR_SYNC_BS_VOICE);
        dv_zero(unit, 24); unit[4] = (uint8_t)tc; dv_copy(unit + 24, f.bits, 264);           /* our slot */
        dv_mod_frame(&m, unit, 288);
        dv_zero(unit, 24); unit[4] = (uint8_t)!tc; dv_copy(unit + 24, idle, 264);           /* the other one */
        dv_mod_frame(&m, unit, 288);
    }
    dv_mod_flush(&m);
}
static void rt(struct fv_engine *e, const char *rpt1, const char *rpt2, const char *ur);
static void hear(struct fv_engine *e);
/* frame start positions (48 kHz index into x) of the DMR frames a receiver finds in x; every other sample to 24 kHz */
static long fpos[256]; static int nfpos;
static void capf(void *ctx, const struct dv_frame *f) { (void)ctx; if (f->mode == DV_MODE_DMR && nfpos < 256) fpos[nfpos++] = f->pos; }
static void frames_at(const int16_t *x, long n)
{
    static struct dv_rx R;
    dv_rx_init(&R, 24000); R.sink.frame = capf; nfpos = 0;
    for (long i = 0; i + 1 < n; i += 2) { int16_t v = x[i]; dv_rx_process(&R, &v, 1); }
    int16_t z = 0; for (int i = 0; i < 24000; i++) dv_rx_process(&R, &z, 1);
    for (int i = 0; i < nfpos; i++) fpos[i] *= 2;
}
static int16_t tl[48000 * 24];
            /* one timeline in B.now samples: the downlink, then B's modulation        */
/* B hears a repeater downlink (its slot dl_slot), then keys up with route slot tx_slot; returns the offset of B's
 * first burst from the downlink bursts, modulo 60 ms (48 kHz samples), and B's pad; -1 if not measured */
static long align_case(struct fv_engine *e, int dl_slot, int tx_slot, int mobile, int *pad)
{
    fv_lock_clear(e); nair = 0;
    quiet(4800 + 777); if (mobile) call(DV_MODE_DMR, 1, 3112345, 91, 1.5); else dmr_repeater(1, 3112345, 91, 12, dl_slot - 1);
    quiet(9600);
    long na = nair; dv_zero(tl, sizeof tl); memcpy(tl, air, (size_t)na * 2);
    uint32_t t0 = e->now; hear(e);
    char r1[9]; snprintf(r1, 9, "DMR%dC1", tx_slot); rt(e, r1, "FRANK  G", "TG91");
    long base = (long)(e->now - t0); base &= ~1L;
    static int16_t mod[960];
    fv_tx_start(e, fv_tx_choose(e));
    long at = (long)(e->now - t0);
    for (int k = 0; k < 50; k++) { fv_tx(e, 0, mod, 960); for (int j = 0; j < 960 && at < (long)(sizeof tl / 2); j++) tl[at++] = mod[j]; }
    fv_tx_stop(e);
    while (fv_tx_active(e)) { int k = fv_tx(e, 0, mod, 960); for (int j = 0; j < k && at < (long)(sizeof tl / 2); j++) tl[at++] = mod[j]; }
    *pad = e->tx_pad;
    if (mobile) return 0;
    frames_at(tl, na); if (!nfpos) return -1;
    long bs = fpos[0];
    frames_at(tl + base, at - base); if (!nfpos) return -1;
    long tx = base + fpos[0];
    return ((tx - bs) % 2880 + 2880) % 2880;
}
static void hear(struct fv_engine *e)
{
    for (long i = 0; i < nair; i += 960) { int b = nair - i < 960 ? (int)(nair - i) : 960; fv_rx(e, air + i, 0, b); }
    nair = 0;
}
static void rt(struct fv_engine *e, const char *rpt1, const char *rpt2, const char *ur)
{
    char a[9], b[9], c[9];
    snprintf(a, 9, "%-8s", rpt1); snprintf(b, 9, "%-8s", rpt2); snprintf(c, 9, "%-8s", ur);
    fv_route_parse(a, b, c, &e->route);
}

int main(void)
{
    static struct fv_engine B;
    fv_init(&B, &CFG_RX, 0);
    struct fv_txinfo p;

    /* 1 */
    quiet(4800); call(DV_MODE_DMR, 1, 3112345, 91, 2.0); quiet(48000); hear(&B);
    CHECK(B.heard[DV_MODE_DMR].valid && B.heard[DV_MODE_DMR].cc == 1 && B.heard[DV_MODE_DMR].dst == 91, "DMR call heard (CC %d, dst %u)", B.heard[DV_MODE_DMR].cc, B.heard[DV_MODE_DMR].dst);
    CHECK(B.lock_mode == DV_MODE_DMR && B.lock.cc == 1, "locked to DMR, CC %d", B.lock.cc);
    CHECK(fv_tx_choose(&B) == DV_MODE_DMR, "key-up: DMR");
    p = fv_tx_plan(&B, DV_MODE_DMR);
    CHECK(p.cc == 1 && p.dst == 91 && p.group && p.slot == 2 && p.src == 3167890, "plan CC %d dst %u slot %d (default TS2)", p.cc, p.dst, p.slot);
    CHECK(B.heard[DV_MODE_DMR].slot == 0, "mobile sync: no slot (%d)", B.heard[DV_MODE_DMR].slot);

    /* 2 */
    call(DV_MODE_DMR, 5, 3100001, 777, 2.0); quiet(48000); hear(&B);
    p = fv_tx_plan(&B, fv_tx_choose(&B));
    CHECK(B.heard[DV_MODE_DMR].cc == 5 && B.heard[DV_MODE_DMR].dst == 777, "second call heard (CC %d, dst %u)", B.heard[DV_MODE_DMR].cc, B.heard[DV_MODE_DMR].dst);
    CHECK(p.mode == DV_MODE_DMR && p.cc == 1 && p.dst == 777, "D1 (c): mode and CC1 locked (%d), destination follows (%u)", p.cc, p.dst);

    /* 3: a P25 call, as the host transmitter makes it */
    call(DV_MODE_P25, 1, 3112345, 91, 2.0); quiet(48000); hear(&B);
    CHECK(B.heard[DV_MODE_P25].valid && B.last_mode == DV_MODE_P25, "D2: P25 decoded on the DMR-locked channel (NAC %03x)", B.heard[DV_MODE_P25].nac);
    CHECK(fv_tx_choose(&B) == DV_MODE_DMR, "D1: still DMR after the P25 call");

    /* 4 */
    rt(&B, "DIRECT", "DIRECT", "TG3100");
    p = fv_tx_plan(&B, fv_tx_choose(&B));
    CHECK(!B.route.fixed && p.mode == DV_MODE_DMR && p.dst == 3100 && p.group, "DV channel UR TG3100: DMR to %u", p.dst);
    rt(&B, "DIRECT", "DIRECT", "P3112345");
    p = fv_tx_plan(&B, fv_tx_choose(&B));
    CHECK(p.dst == 3112345 && !p.group, "DV channel UR P3112345: private call to %u", p.dst);
    rt(&B, "P25293", "FRANK  G", "TG10200");
    p = fv_tx_plan(&B, fv_tx_choose(&B));
    CHECK(B.route.fixed && p.mode == DV_MODE_P25 && p.nac == 0x293 && p.dst == 10200, "route P25293 -> TG10200 wins over the lock (mode %d NAC %03x dst %u)", p.mode, p.nac, p.dst);
    rt(&B, "DMR1C7", "FRANK  G", "CQCQCQ");
    p = fv_tx_plan(&B, fv_tx_choose(&B));
    CHECK(p.mode == DV_MODE_DMR && p.slot == 1 && p.cc == 7 && p.dst == 777, "route DMR1C7, UR CQCQCQ: TS%d CC%d, reply to %u", p.slot, p.cc, p.dst);
    rt(&B, "YSF10", "FRANK  G", "ALL");
    p = fv_tx_plan(&B, fv_tx_choose(&B));
    CHECK(p.mode == DV_MODE_YSF && p.dgid == 10 && !strcmp(p.to, "ALL"), "route YSF10 ALL: DG-ID %d to %s", p.dgid, p.to);
    rt(&B, "DMR2C1 B", "W1AW   G", "CQCQCQ");
    CHECK(!B.route.fixed && fv_tx_choose(&B) == DV_MODE_DMR, "a D-STAR gateway entry is not a route");

    /* 5 */
    fv_lock_clear(&B);
    CHECK(fv_tx_choose(&B) == 0, "after a channel change: stock D-STAR");

    /* 6 */
    fv_lock_clear(&B);
    quiet(4800); dmr_repeater(1, 3112345, 91, 24, 1); quiet(48000); hear(&B);
    CHECK(B.heard[DV_MODE_DMR].slot == 2 && B.heard[DV_MODE_DMR].dst == 91, "repeater downlink, TC 1: slot %d (dst %u)", B.heard[DV_MODE_DMR].slot, B.heard[DV_MODE_DMR].dst);
    p = fv_tx_plan(&B, fv_tx_choose(&B));
    CHECK(p.slot == 2, "plan: the slot heard (%d)", p.slot);
    fv_lock_clear(&B);
    quiet(4800); dmr_repeater(1, 3112345, 92, 24, 0); quiet(48000); hear(&B);
    CHECK(B.heard[DV_MODE_DMR].slot == 1 && B.heard[DV_MODE_DMR].dst == 92, "repeater downlink, TC 0: slot %d (dst %u)", B.heard[DV_MODE_DMR].slot, B.heard[DV_MODE_DMR].dst);
    rt(&B, "DMR2C1", "FRANK  G", "TG91");
    p = fv_tx_plan(&B, fv_tx_choose(&B));
    CHECK(p.slot == 2, "route TS2 over the slot heard (%d)", p.slot);
    quiet(4800); call(DV_MODE_DMR, 1, 3112345, 93, 2.0); quiet(48000); hear(&B);
    CHECK(B.heard[DV_MODE_DMR].slot == 0 && B.heard[DV_MODE_DMR].dst == 93, "a mobile call after it: slot back to unknown (%d)", B.heard[DV_MODE_DMR].slot);

    /* 7 */
    int pad; long d;
    d = align_case(&B, 2, 2, 0, &pad);
    CHECK(pad >= 0 && labs(d - 1440) <= 12, "downlink TS2, key-up TS2: first burst %ld samples after a downlink burst (1440 = 30 ms), pad %d", d, pad);
    d = align_case(&B, 2, 1, 0, &pad);
    CHECK(pad >= 0 && (d <= 12 || d >= 2880 - 12), "downlink TS2, key-up TS1: %ld (0 = 60 ms), pad %d", d, pad);
    d = align_case(&B, 1, 1, 0, &pad);
    CHECK(pad >= 0 && labs(d - 1440) <= 12, "downlink TS1, key-up TS1: %ld, pad %d", d, pad);
    d = align_case(&B, 0, 2, 1, &pad);
    CHECK(pad == -1, "after a mobile call: not aligned (pad %d)", pad);

    /* 8 */
    {
        char hdr[40];
        memcpy(hdr, "\0\0\0" "DIRECT  " "DIRECT  " "CQCQCQ  " "N0TEST  " "    ", 39);
        fvg_set_call(B.cfg.call, hdr + FVG_TXHDR_MY, CFG_RX.call);
        p = fv_tx_plan(&B, DV_MODE_YSF);
        CHECK(!strcmp(p.call, "N0TEST"), "YSF source = MY: '%s'", p.call);
        p = fv_tx_plan(&B, DV_MODE_M17);
        CHECK(!strcmp(p.call, "N0TEST"), "M17 source = MY: '%s'", p.call);
        memcpy(hdr + FVG_TXHDR_MY, "        ", 8);
        fvg_set_call(B.cfg.call, hdr + FVG_TXHDR_MY, CFG_RX.call);
        p = fv_tx_plan(&B, DV_MODE_YSF);
        CHECK(!strcmp(p.call, "N0BBB"), "blank MY: the default '%s'", p.call);
    }

    printf(fails ? "e5_test: %d FAILED\n" : "e5_test: PASS\n", fails);
    return fails != 0;
}
