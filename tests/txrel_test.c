/* txrel_test.c - does the transmitter come back to idle after the PTT is released, in the configuration the
 * RADIO runs, and when the converter is taken away from it?
 *
 * Why this test exists. tests/txframes_test.c section 6 already measures the release tail of all five modes, and
 * every mode passes it - but it runs the engine with work_inline = 1 and no microphone at all, which is the HOST
 * tool's configuration, not the radio's. The hook sets `E.work_inline = 0; E.work_dec_max = 2; E.spk_ext = 1;
 * E.mic_ext = 1; E.tx_ahead = FV_TX_AHEAD` (dsp/hook/fv_hook.c), so on the radio the vocoder frames are encoded
 * by fv_work in the idle task, the speech arrives through fv_mic_write8k, and - the part that matters - the
 * state machine is only stepped when fv_work finds room in the modulation ring.
 *
 * What it cost: on 2026-12-16 the radio went deaf in all five modes after a single CAT key-up. The receivers are
 * fed only while the transmitter is idle -
 *
 *     if (set_rx && E.tx_state == FV_TX_IDLE) fv_rx_f32(&E, buf, 32768.f, 0, 24);   (fv_hook.c)
 *
 * - so one transmission that never ends makes the radio deaf, with nothing in the receive counters to say why.
 * `fv_stat.tx_state` read 3 = FV_TX_VOICE and never cleared, through FK R, FK Z and a complete fresh cycle.
 * tests/emu/b_txstuck.py reproduces it in the emulator (P25, 2026-12-16), which takes about ten minutes a mode;
 * this test is the same sequence in the engine alone, in milliseconds, so a fix can be iterated on at all.
 *
 * Section 1 is the release with the converter still ours: fv_tx_start, speech written at 8 kHz in 20 ms frames
 * while fv_work and fv_tx_f32 run per 24-sample converter block, then fv_tx_stop in the middle of the speech - a
 * PTT release, not an end of file.
 *
 * Section 2 adds the one thing the radio does and no earlier test did: it takes the converter back. The ARM's
 * release sequence is 0x22 (PTT up), which the hook holds for up to FV_HOLD_MAX = 0.65 s, and then 0x01 [01]
 * (back to receive), whose handler calls fvt_rx_back -> fvt_give_back, which clears TX.override. From that block
 * on `if (TX.override)` is false and fv_tx_f32 is never called again, so NOTHING drains the modulation ring. In
 * task mode the only thing that steps the state machine is fv__mod_fill, and it steps it only while
 * `FV_RN(&e->mod24) < ahead`. A full ring that is never drained therefore stops the state machine dead,
 * wherever it stood - and if that is FV_TX_VOICE, the radio is deaf until it is power-cycled.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary   (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <string.h>
#include <math.h>
#include "../src/fv_engine.h"

static int fails, checks;
#define CHECKF(c, ...) do { checks++; if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); \
    printf(__VA_ARGS__); printf("\n"); } } while (0)

static const char *MODE[7] = { "NONE", "DMR", "P25", "NXDN", "YSF", "M17", "DSTAR" };
static const char *STATE[6] = { "IDLE", "PREROLL", "HEADER", "VOICE", "TERM", "TAIL" };

#define T_DMR_ID   3112345u
#define T_NXDN_ID  1234u
#define FV_TX_AHEAD 4800                  /* 200 ms, the hook's value                                             */
#define BLK         2000                  /* converter blocks a second: 24 samples at 48 kHz                      */
#define HOLD_BLK    1300                  /* FV_HOLD_MAX (dsp/hook/fv_hook.c): 0.65 s of held PTT release         */

/* 20 ms of speech-like sound at 8 kHz: the vocoders are real, so silence is not a fair input (an encoder given
 * digital silence can take a different path through its frame types). */
static void speech(int16_t *pcm, int n, long t)
{
    for (int i = 0; i < n; i++, t++) {
        double x = 6000.0 * sin(2.0 * 3.14159265358979 * 210.0 * t / 8000.0)
                 + 2500.0 * sin(2.0 * 3.14159265358979 * 1370.0 * t / 8000.0);
        pcm[i] = (int16_t)x;
    }
}

/* One key-up in the radio's configuration. give_back: blocks after the release at which the converter stops
 * being ours (TX.override = 0, so no more fv_tx_f32), or -1 to keep it for ever. Returns the block the engine
 * reached FV_TX_IDLE at, counted from the release, or -1 if it never did; *end is the state it was left in. */
static long keyup(int m, const struct fv_config *cfg, long give_back, int abort_on_give_back, double keyed_s,
                  double run_s, int *end, int *states, struct fv_engine *out)
{
    static struct fv_engine e;
    memset(&e, 0, sizeof e);
    fv_init(&e, cfg, 0);
    e.work_inline = 0; e.work_dec_max = 2; e.spk_ext = 1; e.mic_ext = 1;   /* exactly as fv_hook.c sets it */
    e.tx_ahead = FV_TX_AHEAD;
    e.cfg.id = m == DV_MODE_NXDN ? T_NXDN_ID : T_DMR_ID;                   /* NXDN unit ids are 16 bits    */
    if (fv_tx_start(&e, m) != m) { *end = -1; return -1; }

    long t8 = 0, stop_blk = (long)(keyed_s * BLK), idle_blk = -1;
    *states = 0;
    float mod[24];
    for (long blk = 0; blk < stop_blk + (long)(run_s * BLK); blk++) {
        if (blk == stop_blk) fv_tx_stop(&e);
        if (blk % 40 == 0 && blk < stop_blk) {           /* 20 ms of speech, as the vocoder task delivers it */
            int16_t pcm[160];
            speech(pcm, 160, t8); t8 += 160;
            fv_mic_write8k(&e, pcm, 160);
        }
        fv_work(&e);                                     /* the idle task: encode and fill the modulation ring  */
        int ours = give_back < 0 || blk < stop_blk + give_back;
        /* what fv__tx_idle does on every hook call once the override has gone: nothing queued can reach the air,
         * so let go of the transmission rather than leave the state machine holding a full ring */
        if (!ours && abort_on_give_back) fv_tx_abort(&e);
        if (ours) fv_tx_f32(&e, 0, mod, 24);             /* the converter, while it is still ours               */
        *states |= 1 << e.tx_state;
        if (blk > stop_blk && e.tx_state == FV_TX_IDLE && idle_blk < 0) idle_blk = blk - stop_blk;
    }
    *end = e.tx_state;
    if (out) *out = e;
    return idle_blk;
}

static void report(int m, long idle_blk, int end, int states, const struct fv_engine *e, double run_s)
{
    printf("  %-4s states seen", MODE[m]);
    for (int s = 0; s < 6; s++) if (states & (1 << s)) printf(" %s", STATE[s]);
    if (idle_blk < 0) printf("  -- STILL %s %.1f s after the release", STATE[end], run_s);
    else printf("  -- idle %.3f s after the release", idle_blk / (double)BLK);
    printf("  (enc %u, drop %u, starve %u, ring %d)\n",
           e->tx_enc, e->tx_drop, e->mod_starve, FV_RN(&e->mod24));
}

int main(void)
{
    struct fv_config cfg;
    memset(&cfg, 0, sizeof cfg);
    cfg.id = T_DMR_ID; cfg.tg = 91; cfg.cc = 1; cfg.nac = 0x293; cfg.ran = 1; cfg.can = 0;
    memcpy(cfg.call, "N0CALL", 7);

    /* 0.5 s is FV_HOLD_MAX in the hook: the carrier is held that long after the release and no longer. A
     * transmission still running after it is one the radio has already switched away from. The clock here runs
     * five seconds past the release, which is ten times that, so a mode that fails this is not slow - it is
     * stuck. */
    const double hold_s = HOLD_BLK / (double)BLK, run_s = 5.0;

    /* ---- 1. the release, with the converter still ours ---- */
    printf("1. release in the radio's configuration (work_inline 0, mic_ext 1, tx_ahead 200 ms):\n");
    for (int m = DV_MODE_DMR; m <= DV_MODE_M17; m++) {
        static struct fv_engine e; int end = 0, states = 0;
        long idle = keyup(m, &cfg, -1, 0, 1.0, run_s, &end, &states, &e);
        report(m, idle, end, states, &e, run_s);
        CHECKF(idle >= 0, "%s: the transmitter never came back to idle - it is stuck in %s, and the radio is deaf "
               "in every mode while it is (fv_hook.c feeds the receivers only when tx_state is IDLE)",
               MODE[m], STATE[end]);
        CHECKF(idle < 0 || idle <= HOLD_BLK, "%s: came back to idle %.3f s after the release, past the %.1f s "
               "carrier hold (FV_HOLD_MAX) - the last %.0f ms went out with the transmitter already switched away",
               MODE[m], idle / (double)BLK, hold_s, (idle - HOLD_BLK) / (double)BLK * 1000.0);
    }

    /* ---- 2. the release as the RADIO does it: the converter is taken back after the hold ----
     * This is the 2026-12-16 fault. Everything above passes and the radio still goes deaf, because the radio
     * does one more thing: after the held PTT release (FV_HOLD_MAX) the ARM sends 0x01 [01] and fv_t2_01 clears TX.override.
     * Nothing drains the modulation ring from that block on, and in task mode a full ring is what stops
     * fv__mod_fill calling fv__tx_next - so the state machine stops wherever it stood. */
    printf("2. and then the ARM takes the converter back after the hold (0x01 [01] -> fvt_rx_back -> override 0):\n");
    for (int m = DV_MODE_DMR; m <= DV_MODE_M17; m++) {
        static struct fv_engine e; int end = 0, states = 0;
        long idle = keyup(m, &cfg, HOLD_BLK, 0, 1.0, run_s, &end, &states, &e);
        report(m, idle, end, states, &e, run_s);
        CHECKF(idle >= 0, "%s: stuck in %s once the converter was taken back - this is the radio's fault exactly: "
               "the modulation ring holds %d samples and nothing will ever drain them, so fv__mod_fill never "
               "calls fv__tx_next again and tx_state stays %s until the radio is power-cycled. The receivers are "
               "gated on IDLE, so the radio is deaf in all five modes.",
               MODE[m], STATE[end], FV_RN(&e.mod24), STATE[end]);
    }

    /* ---- 3. the same, after a key-down long enough to build a backlog, with the converter taken back EARLY ----
     * One second of speech leaves almost nothing queued. The radio is keyed for seconds at a time, and the
     * queue trim deliberately holds 2 * nv + 2 frames through the whole transmission while tx_ahead keeps
     * 200 ms of modulation in the ring. Both of those have to be paid out after the release.
     *
     * Until 2026-12-18 this section took the converter back after the full 0.5 s hold and P25 stuck, because
     * P25 alone padded its tail past the hold. P25 now ends on its last whole LDU (fv__tx_next) and finishes
     * inside the hold like every other mode - but the freeze itself is untouched: a ring nobody drains still
     * stops fv__mod_fill stepping the state machine. The converter can be taken back at ANY moment, not only
     * after the hold (the gate's revert, FVG_EV_REVERT -> fvt_give_back, has no notion of a release), so the
     * freeze is reproduced here with the converter gone 0.1 s after the release, while every mode still has
     * modulation queued. */
#define GIVE_EARLY 200                    /* 0.1 s after the release                                              */
    printf("3. an eight-second key-down, released mid-speech, converter taken back 0.1 s later, NO abort\n"
           "   (the freeze fv_tx_abort exists for; at least one mode is expected to stick):\n");
    int stuck = 0;
    for (int m = DV_MODE_DMR; m <= DV_MODE_M17; m++) {
        static struct fv_engine e; int end = 0, states = 0;
        long idle = keyup(m, &cfg, GIVE_EARLY, 0, 8.0, run_s, &end, &states, &e);
        report(m, idle, end, states, &e, run_s);
        if (idle < 0) stuck++;
    }
    /* A characterization check, deliberately the opposite way round from the others: it asserts that the fault
     * is still THERE when the abort is not applied. If this ever fails, the freeze in fv__mod_fill has been
     * fixed at its source and fv_tx_abort may no longer be load-bearing - which is good news that needs this
     * file and docs/LESSONS.md updated, not a check to delete quietly. */
    CHECKF(stuck > 0, "no mode stuck without the abort - the underlying freeze (a full modulation ring stops "
           "fv__mod_fill stepping the state machine) appears to be gone, so re-read this test and the hook");

    /* ---- 4. with fv__tx_idle's fv_tx_abort in place ----
     * (a) The ordinary release: converter taken back after the full 0.5 s hold. Every mode must come back AND
     *     must have sent its terminator on the way: an IDLE reached without FV_TX_TERM is a transmission the
     *     abort cut short, whose release sequence never went on the air. Until 2026-12-18 P25 was the one mode
     *     expected to fail this (padding to a whole LDU pair put its tail past the hold, and the hotspot logged
     *     "transmission lost" on every P25 key-up). No mode is excused any more.
     * (b) The early give-back of section 3: every mode must still come back - this is what makes the abort
     *     load-bearing, and section 3 shows what happens without it. */
    printf("4a. the same eight-second key-down, normal hold (FV_HOLD_MAX), with fv_tx_abort in place:\n");
    for (int m = DV_MODE_DMR; m <= DV_MODE_M17; m++) {
        static struct fv_engine e; int end = 0, states = 0;
        long idle = keyup(m, &cfg, HOLD_BLK, 1, 8.0, run_s, &end, &states, &e);
        report(m, idle, end, states, &e, run_s);
        CHECKF(idle >= 0, "%s: STILL stuck in %s with the abort in place - the radio would still be deaf",
               MODE[m], STATE[end]);
        CHECKF(idle < 0 || idle <= HOLD_BLK, "%s: %.3f s to come back, past the %.1f s carrier hold",
               MODE[m], idle / (double)BLK, hold_s);
        CHECKF(states & (1 << FV_TX_TERM), "%s: came back to idle without reaching TERM - the abort cut it short "
               "and its release sequence never went on the air", MODE[m]);
    }
    printf("4b. converter taken back 0.1 s after the release, with fv_tx_abort in place:\n");
    for (int m = DV_MODE_DMR; m <= DV_MODE_M17; m++) {
        static struct fv_engine e; int end = 0, states = 0;
        long idle = keyup(m, &cfg, GIVE_EARLY, 1, 8.0, run_s, &end, &states, &e);
        report(m, idle, end, states, &e, run_s);
        CHECKF(idle >= 0, "%s: STILL stuck in %s after an early give-back with the abort in place", MODE[m], STATE[end]);
    }

    /* ---- 5. when does the terminator reach the AIR, across the release point ----
     * Sections 1-4 time tx_state reaching IDLE. That is when the terminator has been put INTO the modulation
     * ring, which holds up to tx_ahead (200 ms) plus one whole air frame more - so it is not when the terminator
     * goes out. Here the time is taken when the ring's read side passes the LAST sample of the terminator (the
     * ring's write side when the state leaves TERM; it includes the ten-symbol filter flush) - the end, not the
     * start, because the start cannot be marked from outside fv_work, and the end is the stricter of the two.
     *
     * The bound is calibrated on the air, not derived: at RXOffset -1050 (2026-12-17) NXDN logged "end of
     * transmission" on 6 of 6 key-ups and YSF on every key-up, and on this fixture their terminators are out
     * by +664 ms and +642 ms at worst. P25 at the time finished its TDU at +532 to +882 ms and logged "transmission
     * lost" 6 of 6 - the hotspot's frame after the last good LDU2 had no carrier (MMDVM-2026-12-17.log 17:34:42,
     * 17:38:49). The release lands anywhere in an air frame, so it is swept over 400 ms in 10 ms steps and the
     * worst is checked. The converter is drained to the end here: where the radio really cuts is what the bound
     * calibrates, so the fixture must not assume it. */
#define TERM_AIR_MAX 1328                 /* +664 ms in converter blocks: NXDN's latest, proven on the air        */
    printf("5. terminator fully on the air, worst of 40 release points (bound +%d ms, proven by NXDN):\n",
           TERM_AIR_MAX / 2);
    for (int m = DV_MODE_DMR; m <= DV_MODE_M17; m++) {
        long worst = -1;
        for (int off = 0; off < 40; off++) {
            static struct fv_engine e;
            memset(&e, 0, sizeof e);
            fv_init(&e, &cfg, 0);
            e.work_inline = 0; e.work_dec_max = 2; e.spk_ext = 1; e.mic_ext = 1; e.tx_ahead = FV_TX_AHEAD;
            e.cfg.id = m == DV_MODE_NXDN ? T_NXDN_ID : T_DMR_ID;
            fv_tx_start(&e, m);
            long t8 = 0, stop = 2 * BLK + off * 20, at = -1; float mod[24]; uint32_t w0 = 0; int marked = 0, termed = 0;
            for (long blk = 0; blk < stop + 3 * BLK && at < 0; blk++) {
                if (blk == stop) fv_tx_stop(&e);
                if (blk % 40 == 0 && blk < stop) { int16_t pcm[160]; speech(pcm, 160, t8); t8 += 160; fv_mic_write8k(&e, pcm, 160); }
                fv_work(&e);
                if (e.tx_state == FV_TX_TERM) termed = 1;
                if (termed && !marked && e.tx_state != FV_TX_TERM) { w0 = e.mod24.w; marked = 1; }  /* TAIL or IDLE */
                fv_tx_f32(&e, 0, mod, 24);
                if (marked && (int32_t)(e.mod24.r - w0) >= 0) at = blk - stop;
            }
            if (at < 0) at = 99999;                      /* never finished at all                             */
            if (at > worst) worst = at;
        }
        printf("  %-4s terminator out by +%.0f ms\n", MODE[m], worst / 2.0);
        CHECKF(worst <= TERM_AIR_MAX, "%s: the terminator ends as late as +%.0f ms after the release, past the "
               "+%d ms NXDN proves on the air - the receiver logs \"transmission lost\" instead of the end",
               MODE[m], worst / 2.0, TERM_AIR_MAX / 2);
    }

    printf("%d checks, %d failed\n", checks, fails);
    return fails ? 1 : 0;
}
