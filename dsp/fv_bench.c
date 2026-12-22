/* fv_bench.c - the FrankenVerter engine on a C674x: cycles per 20 ms of receive (each mode, and listening to noise)
 * and of transmit, with the clean-room vocoder back end. Built with TI CGT (dsp/build.sh), run on the emulator's
 * C674x simulator (th-d74-emulator emu/build/c6x/c6xrun, a separate GPL program) or on the radio later.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <c6x.h>
#include "../src/fv_engine.h"
#include "../src/fv_voc.h"

extern const int fv_bench_n;
extern const int16_t fv_air_DMR[], fv_air_P25[], fv_air_NXDN[], fv_air_YSF[], fv_air_M17[], fv_mic[];
static const int16_t *const AIR[6] = { 0, fv_air_DMR, fv_air_P25, fv_air_NXDN, fv_air_YSF, fv_air_M17 };
static const char *const MN[6] = { "noise", "DMR", "P25", "NXDN", "YSF", "M17" };
static struct fv_engine E;
static int16_t out[960], noise[960];
static const struct fv_config CFG = { .default_mode = DV_MODE_DMR, .id = 3112345, .call = "N0CALL",
                                     .tg = 91, .cc = 1, .nac = 0x293, .ran = 1, .can = 0 };
#define BLK 960                                           /* 20 ms at 48 kHz */
#define BUDGET 5760000.0                                  /* cycles in 20 ms at 288 MHz */
static uint64_t now(void) { return _itoll(TSCH, TSCL); }
struct acc { uint64_t sum, mx, mx_blk; int nb; };
static void report(const char *what, const char *mode, const struct acc *smp, const struct acc *wk)
{
    printf("%s %-5s sample code %5.1f %% (worst 0.5 ms block %6.0f cycles = %5.1f %% of it)  vocoder %5.1f %% (worst 20 ms %5.1f %%)  total %5.1f %%\n",
           what, mode, 100.0 * smp->sum / smp->nb / BUDGET, (double)smp->mx_blk, 100.0 * smp->mx_blk / (BUDGET / 40),
           100.0 * wk->sum / wk->nb / BUDGET, 100.0 * wk->mx / BUDGET, 100.0 * (smp->sum + wk->sum) / smp->nb / BUDGET);
}
/* one 20 ms block as the DSP would run it: forty 0.5 ms sample blocks (the Swi), then the vocoder work (a task) */
static void run20(int tx, const int16_t *in, struct acc *smp, struct acc *wk)
{
    uint64_t s = 0;
    for (int j = 0; j < 40; j++) {
        uint64_t t0 = now();
        if (tx) fv_tx(&E, in + 24 * j, out, 24); else fv_rx(&E, in + 24 * j, out, 24);
        uint64_t dt = now() - t0; s += dt; if (dt > smp->mx_blk) smp->mx_blk = dt;
    }
    smp->sum += s; if (s > smp->mx) smp->mx = s; smp->nb++;
    uint64_t t0 = now(); fv_work(&E); uint64_t dt = now() - t0;
    wk->sum += dt; if (dt > wk->mx) wk->mx = dt; wk->nb++;
}
int main(void)
{
    TSCL = 0;
    uint32_t r = 1;
    for (int i = 0; i < BLK; i++) { r = r * 1664525u + 1013904223u; noise[i] = (int16_t)((int32_t)r >> 20); }
    printf("engine state %u bytes\n", (unsigned)sizeof E);
    for (int m = 0; m <= 5; m++) {
        struct acc a = { 0 }, w = { 0 };
        fv_init(&E, &CFG, fv_voc_own()); E.work_inline = 0; E.work_dec_max = 2;
        for (int i = 0; i + BLK <= fv_bench_n; i += BLK) run20(0, m ? AIR[m] + i : noise, &a, &w);
        report("RX", MN[m], &a, &w);
        if (m) printf("         heard %s, %u voice frames\n", MN[E.last_mode < 6 ? E.last_mode : 0], (unsigned)E.vframes);
    }
    for (int m = 1; m <= 5; m++) {
        struct acc a = { 0 }, w = { 0 };
        fv_init(&E, &CFG, fv_voc_own()); E.work_inline = 0; E.work_dec_max = 2;
        fv_tx_start(&E, m);
        for (int i = 0; i + BLK <= fv_bench_n; i += BLK) run20(1, fv_mic + i, &a, &w);
        report("TX", MN[m], &a, &w);
    }
    return 0;
}
