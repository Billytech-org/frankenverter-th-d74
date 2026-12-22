/* nxdn_dump.c - put one whole NXDN transmission on stdout as air bits, for a decoder that is not ours.
 *
 * Writes the exact 384-bit frames dv_tx_nxdn_* hands the modulator - scrambled, in transmission order, one byte
 * per bit - so an independent receiver can be pointed at them. It exists because of docs/HEADERS.md section 8:
 * our own receiver shares every convention with our transmitter, so decoding our frames with it proves only that
 * we are self-consistent. third_party/mmdvm-nxdn/mmdvmnxdn.py reads what this writes.
 *
 *   build/nxdn_dump [RAN [SRC [DST [NVOICE [NHDR [NTERM]]]]]] > frames.bits
 *
 * NHDR and NTERM default to 1, which is figure 4.3-8's single frame at each end. The engine actually repeats them
 * (FV_HDR_NXDN = 4, FV_TRM_REP = 2) to cover the transmitter's ramp-up gap, so the test drives both.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include "dv_tx.h"

int main(int argc, char **argv)
{
    int ran    = argc > 1 ? atoi(argv[1]) : 1;
    uint32_t s = argc > 2 ? (uint32_t)strtoul(argv[2], 0, 0) : 1234u;
    uint32_t d = argc > 3 ? (uint32_t)strtoul(argv[3], 0, 0) : 91u;
    int nvoice = argc > 4 ? atoi(argv[4]) : 8;
    int nhdr   = argc > 5 ? atoi(argv[5]) : 1;
    int nterm  = argc > 6 ? atoi(argv[6]) : 1;

    struct dv_tx t; memset(&t, 0, sizeof t);
    struct dv_txframe f;
    uint8_t v[288];
    for (int i = 0; i < 288; i++) v[i] = (uint8_t)((i * 7 + 3) & 1);   /* not speech: the frame layer is the test */

    dv_tx_nxdn_begin(&t, ran, s, d);
    for (int i = 0; i < nhdr; i++) { dv_tx_nxdn_msg(&t, NXDN_MT_VCALL, &f); fwrite(f.bits, 1, 384, stdout); }
    for (int i = 0; i < nvoice; i++) { dv_tx_nxdn_voice(&t, v, &f); fwrite(f.bits, 1, 384, stdout); }
    for (int i = 0; i < nterm; i++) { dv_tx_nxdn_msg(&t, NXDN_MT_TX_REL, &f); fwrite(f.bits, 1, 384, stdout); }
    return 0;
}
