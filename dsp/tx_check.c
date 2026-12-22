/* tx_check.c - transmit the bench microphone (3 s) in each mode, a fixed 4 s of modulation per mode, raw int16 to
 * stdout. Built for the host (gcc) and the DSP (cl6x -O3, run on c6xrun) by dsp/tx_check.sh, which compares them.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include "../src/fv_engine.h"
#include "../src/fv_voc.h"
extern const int fv_bench_n;
extern const int16_t fv_mic[];
static struct fv_engine E;
static int16_t out[960], z[960];
static const struct fv_config CFG = { .default_mode = DV_MODE_DMR, .id = 3112345, .call = "N0CALL",
                                     .tg = 91, .cc = 1, .nac = 0x293, .ran = 1, .can = 0 };
int main(void)
{
    for (int m = 1; m <= 5; m++) {
        fv_init(&E, &CFG, fv_voc_own()); E.work_inline = 0; E.work_dec_max = 2;
        fv_tx_start(&E, m);
        for (int i = 0; i < 200; i++) {                  /* 4 s in 20 ms blocks */
            const int16_t *in = (i + 1) * 960 <= fv_bench_n ? fv_mic + i * 960 : z;
            if (i * 960 == fv_bench_n) fv_tx_stop(&E);
            for (int j = 0; j < 40; j++) fv_tx(&E, in + 24 * j, out + 24 * j, 24);
            fv_work(&E);
            fwrite(out, 2, 960, stdout);
        }
    }
    fflush(stdout);
    return 0;
}
