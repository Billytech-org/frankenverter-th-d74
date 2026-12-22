/* fv_ysfnet.c - a known YSF V/D mode 2 call for over-the-air tests through an MMDVM hotspot.
 *
 *   fv_ysfnet [-v neo|own] SPEECH8K.wav CALL TO OUT.ysf [REF8K.pcm] [REPEAT]
 *
 * Encodes the speech (8 kHz mono WAV) with the FrankenVerter AMBE+2 encoder, frames it with FRANKEN's YSF
 * transmitter (dv_tx.h: header, voice frames FN 0..7, terminator; CALL / TO in the CSD and DCH) and writes each
 * 960-bit air frame as 120 bytes (sync first, MSB first). A hotspot sender wraps them in YSFD network packets.
 * REF8K.pcm: the same AMBE+2 frames decoded by the same vocoder (16-bit 8 kHz), the reference for scoring what the
 * receiving radio plays. REPEAT: the speech is sent that many times in one call (default 1).
 * The output contains only frames this program made; no third-party traffic is replayed.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later when linked with fv_voc_neo.c (mbelib-neo)  (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../src/fv_engine.h"
#include "../src/fv_voc.h"

static int16_t *load_wav8k(const char *p, long *n)
{
    FILE *f = fopen(p, "rb"); if (!f) { perror(p); exit(1); }
    fseek(f, 0, SEEK_END); long sz = ftell(f); fseek(f, 0, SEEK_SET);
    uint8_t *b = malloc((size_t)sz); if (fread(b, 1, (size_t)sz, f) != (size_t)sz) { perror(p); exit(1); } fclose(f);
    long off = 12;
    while (off + 8 <= sz) {
        uint32_t len = b[off + 4] | b[off + 5] << 8 | b[off + 6] << 16 | (uint32_t)b[off + 7] << 24;
        if (!memcmp(b + off, "data", 4)) { *n = len / 2; int16_t *x = malloc(len + 2); memcpy(x, b + off + 8, len); free(b); return x; }
        off += 8 + len;
    }
    fprintf(stderr, "%s: no data chunk\n", p); exit(1);
}

static FILE *OUT; static int NF;
static void put(const struct dv_txframe *f) { uint8_t by[120]; dv_bits_to_bytes(by, f->bits, 960); fwrite(by, 1, 120, OUT); NF++; }

int main(int argc, char **argv)
{
    int a = 1; struct dv_vocoder *voc = fv_voc_neo();
    if (a + 1 < argc && !strcmp(argv[a], "-v")) { voc = !strcmp(argv[a + 1], "own") ? fv_voc_own() : fv_voc_neo(); a += 2; }
    if (argc - a < 4 || !voc || !voc->encode) {
        fprintf(stderr, "usage: fv_ysfnet [-v neo|own] SPEECH8K.wav CALL TO OUT.ysf [REF8K.pcm] [REPEAT]\n"); return 2; }
    const char *wav = argv[a], *call = argv[a + 1], *to = argv[a + 2], *out = argv[a + 3];
    const char *ref = argc - a > 4 ? argv[a + 4] : 0; int rep = argc - a > 5 ? atoi(argv[a + 5]) : 1;
    long n1; int16_t *s1 = load_wav8k(wav, &n1);
    long n = n1 * (rep < 1 ? 1 : rep); int16_t *s = malloc(sizeof *s * (size_t)(n + 800));
    for (long i = 0; i < n; i++) s[i] = s1[i % n1];
    long nv = (n + 799) / 800;                                   /* YSF voice frames: 5 x 20 ms each               */
    for (long i = n; i < nv * 800; i++) s[i] = 0;
    uint8_t (*a49)[49] = malloc(sizeof *a49 * (size_t)nv * 5);
    voc->reset(voc->state, -1 - DV_VC_AMBE2_49);
    for (long k = 0; k < nv * 5; k++) voc->encode(voc->state, DV_VC_AMBE2_49, s + 160 * k, 160, a49[k], 49);

    OUT = fopen(out, "wb"); if (!OUT) { perror(out); return 1; }
    struct dv_tx t; struct dv_txframe f;
    dv_tx_ysf_begin(&t, call, to); dv_tx_ysf_hdr(&t, 0, &f); put(&f);
    for (long v = 0; v < nv; v++) { const uint8_t *p[5]; for (int j = 0; j < 5; j++) p[j] = a49[5 * v + j]; dv_tx_ysf_voice(&t, p, &f); put(&f); }
    dv_tx_ysf_hdr(&t, 1, &f); put(&f); fclose(OUT);

    if (ref) {
        FILE *r = fopen(ref, "wb"); if (!r) { perror(ref); return 1; }
        int16_t pcm[160]; voc->reset(voc->state, DV_VC_AMBE2_49);
        for (long k = 0; k < nv * 5; k++) { int m = voc->decode(voc->state, DV_VC_AMBE2_49, a49[k], 49, pcm, 160); fwrite(pcm, 2, (size_t)m, r); }
        fclose(r);
    }
    printf("%d frames (%ld voice, %.1f s) %s -> %s\n", NF, nv, nv * 0.1, call, to);
    return 0;
}
