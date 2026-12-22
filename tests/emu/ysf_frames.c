/* Emulator test helper (written for the T1 gate; host build, never linked into QEMU): decode YSF frames found by
 * tests/emu/ysf_demod.py. Uses FrankenVerter's franken/dv_ysf.h (FICH, DCH, V/D 2) on hard bits.
 *   build/emu/ysf_frames FRAMES.bits      (960 bytes, one bit each, per frame; `make build/emu/ysf_frames`)
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * Prints per frame: FI, FN/FT, DT, DG-ID, FICH CRC; header / terminator CSD1 (dest, src) with CRC; V/D 2 DCH text;
 * totals: frames, FICH CRC errors, voice blocks, V/D 2 repetition disagreements. */
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include "dv_ysf.h"

static const char *FI[4] = { "HEADER", "COMM", "TERM", "TEST" };
static const char *DT[4] = { "VD1", "FR", "VD2", "VW" };

int main(int argc, char **argv)
{
    if (argc < 2) { fprintf(stderr, "usage: ysf_frames FRAMES.bits [-q]\n"); return 2; }
    int quiet = argc > 2;
    FILE *f = fopen(argv[1], "rb"); if (!f) { perror(argv[1]); return 1; }
    uint8_t b[960]; float s[960];
    int n = 0, fich_bad = 0, hdr = 0, term = 0, comm = 0, vblk = 0, dis = 0, dch_bad = 0, fnseq_bad = 0, lastfn = -1, lastft = -1;
    while (fread(b, 1, 960, f) == 960) {
        for (int i = 0; i < 960; i++) s[i] = b[i] ? 1.f : -1.f;
        uint8_t f4[4]; float met;
        int ok = ysf_fich_decode(s + 40, f4, &met) == 0;
        struct ysf_fich fi; ysf_fich_unpack(&fi, f4);
        /* The raw four bytes as well as the fields: the 2026-12-12 capture was settled by comparing these against
         * the same bytes from an FT2D and from MMDVMHost (20 / 60 / A0, BN = BT = 0), and b_dsp.py tx_fich()
         * reads them from this line. */
        char line[256]; int L = snprintf(line, sizeof line,
                                         "%4d FICH %s %02X %02X %02X %02X FI %-6s FN %d/FT %d BN %d/BT %d DT %s CM %d DGID %d SQL %d",
                                         n, ok ? "ok " : "BAD", f4[0], f4[1], f4[2], f4[3], FI[fi.fi], fi.fn, fi.ft,
                                         fi.bn, fi.bt, DT[fi.dt], fi.cm, fi.dgid, fi.sql);
        if (!ok) fich_bad++;
        else if (fi.fi == YSF_FI_HEADER || fi.fi == YSF_FI_TERM) {
            uint8_t d[24]; int c1 = ysf_dch_decode(s, 0, 72, d, &met) == 0;
            /* Printable only: a truncated last frame decodes to arbitrary bytes, and every caller here reads
             * this output as UTF-8 text. analyze.py died on exactly that on 2026-12-13, and bemu.decode()
             * discards stderr, so b_dsp reported "no YSF frames decoded" for a capture that decodes 18. */
            char dst[11], src[11];
            for (int i = 0; i < 10; i++) {
                dst[i] = (d[i] >= 32 && d[i] < 127) ? (char)d[i] : '.';
                src[i] = (d[10 + i] >= 32 && d[10 + i] < 127) ? (char)d[10 + i] : '.';
            }
            dst[10] = src[10] = 0;
            uint8_t d2[24]; int c2 = ysf_dch_decode(s, 72, 72, d2, &met) == 0;
            L += snprintf(line + L, sizeof line - L, "  CSD1 %s dest '%s' src '%s'  CSD2 %s", c1 ? "ok" : "BAD", dst, src, c2 ? "ok" : "BAD");
            if (!c1) dch_bad++;
            if (fi.fi == YSF_FI_HEADER) hdr++; else term++;
        } else if (fi.fi == YSF_FI_COMM) {
            comm++;
            if (lastft >= 0 && fi.ft == lastft && fi.fn != (lastfn + 1) % (lastft + 1)) fnseq_bad++;
            lastfn = fi.fn; lastft = fi.ft;
            if (fi.dt == YSF_DT_VD2) {
                uint8_t d[24]; int c = ysf_dch_decode(s, 0, 40, d, &met) == 0;
                char t[11]; for (int i = 0; i < 10; i++) t[i] = (d[i] >= 32 && d[i] < 127) ? (char)d[i] : '.';
                t[10] = 0;
                L += snprintf(line + L, sizeof line - L, "  DCH %s '%s'", c ? "ok " : "bad", t);
                if (!c) dch_bad++;
                for (int k = 0; k < 5; k++) { uint8_t a[49]; dis += ysf_vd2_voice_decode(s, k, a); vblk++; }
            }
        }
        if (!quiet || fi.fi != YSF_FI_COMM || n < 3) puts(line);
        n++;
    }
    printf("frames %d: header %d, communication %d, terminator %d; FICH CRC errors %d; DCH CRC errors %d; FN sequence breaks %d;\n"
           "V/D2 voice blocks %d (20 ms each = %.2f s of speech), repetition disagreements %d\n",
           n, hdr, comm, term, fich_bad, dch_bad, fnseq_bad, vblk, vblk * 0.02, dis);
    return 0;
}
