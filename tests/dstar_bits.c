/* dstar_bits.c - check src/fv_dstar.h against an independent D-STAR generator (tests/dstar_check.sh).
 *
 *   dstar_bits MY MESSAGE NFRAMES BITS.txt WAVE.f32
 *
 * Sends a header (RPT2 = RPT1 = "DIRECT", UR = "CQCQCQ", MY, suffix blank) and NFRAMES voice frames with MESSAGE,
 * then the end pattern. BITS.txt gets the bits as 0/1 characters; WAVE.f32 the samples at level 1.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <stdlib.h>
#include "../src/fv_dstar.h"

int main(int argc, char **argv)
{
    if (argc != 6) { fprintf(stderr, "usage: dstar_bits MY MESSAGE NFRAMES BITS.txt WAVE.f32\n"); return 2; }
    static struct fvd_tx t;
    int nf = atoi(argv[3]);
    fvd_begin(&t, "DIRECT", "DIRECT", "CQCQCQ", argv[1], "", argv[2]);
    FILE *fb = fopen(argv[4], "w"), *fw = fopen(argv[5], "wb");
    if (!fb || !fw) return 1;
    /* the bits: run a copy of the state machine to the end */
    static struct fvd_tx c;
    c = t;
    for (int b; ; ) {
        if (c.state == FVD_VOICE && c.nframe + 1 >= (uint32_t)nf) c.stop = 1;
        if ((b = fvd__bit(&c)) < 0) break;
        fputc('0' + b, fb);
    }
    fputc('\n', fb);
    /* the waveform, stopping after the same number of frames */
    float y[24];
    for (;;) {
        if (t.state == FVD_VOICE && t.nframe + 1 >= (uint32_t)nf) t.stop = 1;
        int live = fvd_samples(&t, y, 24, 1.0f);
        fwrite(y, sizeof y[0], 24, fw);
        if (!live) break;
    }
    fclose(fb); fclose(fw);
    return 0;
}
