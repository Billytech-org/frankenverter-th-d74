/* cwfloor_test - the CW power floor (franken/cw_tone.h, CW_TONE_FLOOR1), without the emulator.
 *
 * TH-D75 night D17: on the D75 emulator the band B speaker stream in a key-up gap is sometimes not zero but a few
 * LSBs of the 32-bit word below it. The detector's `>> 16` floors those to -1, a DC whose window power (0.37)
 * publishes 16,061 against exact silence's 0; the ARM floor averages the two, the slice falls near 10,000 and the
 * -1 gaps read as key-down. Here: keyed 800 Hz, no noise, and every other key-up gap carries that -5 residual.
 * Built twice by the Makefile: with CW_TONE_FLOOR1 it must decode the text; without, the result is printed only
 * (it is the fault, kept visible).
 *
 * Build: make build/cwfloor_test && build/cwfloor_test
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 */
#include <stdio.h>
#include <string.h>
#include <math.h>
#include "../franken/cw_tone.h"
#include "../src/fv_cwrx.h"

#define BLOCK 24
static struct cw_tone t;
static struct fv_cwrx rx;
static uint32_t cursor;
static double phase, env;
static int gap;                                          /* key-up gaps so far: odd ones carry the residual */

static void play(int key, int ms)
{
    int total = ms * CW_TONE_RATE / 1000, i, k;
    int32_t blk[BLOCK];
    for (i = 0; i < total; i += BLOCK) {
        for (k = 0; k < BLOCK; k++) {
            double v;
            env += ((key ? 1.0 : 0.0) - env) / 240.0 * 3.1416;
            if (env > 1.0) env = 1.0;
            if (env < 0.0) env = 0.0;
            phase += 6.283185307179586 * 800 / CW_TONE_RATE;
            v = 8000.0 * env * sin(phase);
            blk[k] = (int32_t)v << 16;
            if (!key && (gap & 1) && blk[k] == 0) blk[k] = -5;   /* sub-LSB negative: >> 16 gives -1 */
        }
        cw_tone_block(&t, blk, BLOCK, 16);
        while (cursor != t.seq) fv_cwrx_level(&rx, t.ring[cursor++ % CW_TONE_RING]);
    }
    if (!key) gap++;
}

int main(void)
{
    const char *text = "CQ DE N0TEST";
    struct fv_morse_el el[256];
    int n = fv_morse_encode(text, el, 256), i, dit = fv_morse_dit_ms(20);
    cw_tone_init(&t, 800);
    fv_cwrx_init(&rx, 20);
    play(0, 300);
    for (i = 0; i < n; i++) play(el[i].mark, el[i].dits * dit);
    play(0, 400);
    fv_cwrx_idle(&rx, 200);
#ifdef CW_TONE_FLOOR1
    if (strstr(fv_cwrx_line(&rx), text) == NULL) {
        printf("FAIL cwfloor_test (floor 1.0): decoded \"%s\", want \"%s\"\n", fv_cwrx_line(&rx), text);
        return 1;
    }
    printf("cwfloor_test (floor 1.0): \"%s\" OK\n", fv_cwrx_line(&rx));
#else
    printf("cwfloor_test (no floor, the D17 fault): \"%s\"\n", fv_cwrx_line(&rx));
#endif
    return 0;
}
