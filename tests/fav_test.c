/* fav_test.c - the favourites block (src/fv_fav.h): encode, decode, the check byte, and what garbage reads as.
 *
 *   build/fav_test               the checks
 *   build/fav_test --dump FILE   decode a 160-byte block and print it one favourite per line - the drift guard
 *                                tests/test_fvfav.py runs tools/fvfav.py's encoder through, so the Python tool and
 *                                the C the radio runs cannot disagree about the format without a test failing
 *
 * The store at 0x0F00 can hold anything: 0xFF on a radio that never had favourites, a half-written block if a
 * host stopped mid-write, junk from a future format. None of it may become a row or a route.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../src/fv_fav.h"

static int fails, checks;
#define CHECK(c, ...) do { checks++; if (!(c)) { fails++; printf("FAIL %s:%d ", __FILE__, __LINE__); \
                           printf(__VA_ARGS__); printf("\n"); } } while (0)

static struct fvf_fav mk(int mode, uint32_t v, const char *m17, const char *label)
{
    struct fvf_fav f;
    memset(&f, 0, sizeof f);
    f.mode = (uint8_t)mode;
    f.value = v;
    memset(f.m17, ' ', sizeof f.m17);
    if (m17) memcpy(f.m17, m17, strlen(m17));
    snprintf(f.label, sizeof f.label, "%s", label);
    return f;
}

static void block(uint8_t *b, const struct fvf_fav *f, int n)
{
    fvf_empty(b);
    for (int i = 0; i < n; i++) fvf_put(b, i, &f[i]);
    fvf_seal(b);
}

static int dump(const char *path)
{
    uint8_t b[FVF_LEN];
    struct fvf_fav f[FVF_N];
    FILE *fp = fopen(path, "rb");
    if (!fp || fread(b, 1, FVF_LEN, fp) != FVF_LEN) { fprintf(stderr, "fav_test: cannot read %s\n", path); return 2; }
    fclose(fp);
    int n = fvf_decode(b, f);
    printf("ok %d n %d\n", fvf_block_ok(b), n);
    for (int i = 0; i < n; i++) {
        if (f[i].mode == FVP_M17) printf("%d %.8s|%s\n", f[i].mode, f[i].m17, f[i].label);
        else printf("%d %u|%s\n", f[i].mode, (unsigned)f[i].value, f[i].label);
    }
    return 0;
}

int main(int argc, char **argv)
{
    if (argc == 3 && !strcmp(argv[1], "--dump")) return dump(argv[2]);

    uint8_t b[FVF_LEN];
    struct fvf_fav out[FVF_N];
    struct fvf_fav in[FVF_N] = {
        mk(FVP_DMR, 3101, 0, "Alabama"), mk(FVP_P25, 10200, 0, ""), mk(FVP_NXDN, 65000, 0, "NXDN WW"),
        mk(FVP_YSF, 3, 0, "Home room"), mk(FVP_M17, 0, "M17-ALL", "M17 all"), mk(FVP_DMR, 9990, 0, "Parrot"),
        mk(FVP_DMR, 0xFFFFFF, 0, "max id"), mk(FVP_YSF, 0, 0, "1234567890"),
    };

    /* a full round trip */
    block(b, in, FVF_N);
    CHECK(fvf_block_ok(b), "a sealed block is valid");
    CHECK(fvp_sum(b, FVF_LEN) == 0, "it sums to zero");
    int n = fvf_decode(b, out);
    CHECK(n == FVF_N, "all eight decode (%d)", n);
    for (int i = 0; i < n && i < FVF_N; i++) {
        CHECK(out[i].mode == in[i].mode && out[i].value == in[i].value && !memcmp(out[i].m17, in[i].m17, 8)
              && !strcmp(out[i].label, in[i].label), "favourite %d round-trips", i);
    }
    CHECK(b[0] == 'F' && b[1] == 'A' && b[2] == 1 && b[3] == 0, "header FA 01 00");
    CHECK(b[FVF_HDR + FVF_ENT * FVF_N] == 0 && b[157] == 0 && b[158] == 0, "the reserved tail is zero");

    /* never written: the store's own 0xFF */
    memset(b, 0xFF, sizeof b);
    CHECK(!fvf_block_ok(b) && fvf_decode(b, out) == 0, "0xFF everywhere: no favourites");
    memset(b, 0, sizeof b);
    CHECK(fvf_decode(b, out) == 0, "zeros everywhere: no favourites");

    /* every single-byte corruption of a valid block is caught by the check (the sum moves) */
    block(b, in, 3);
    int missed = 0;
    for (int i = 0; i < FVF_LEN; i++) {
        for (int d = 1; d < 256; d++) {
            uint8_t s = b[i];
            b[i] = (uint8_t)(s + d);
            if (fvf_block_ok(b)) missed++;
            b[i] = s;
        }
    }
    CHECK(missed == 0, "every one-byte change of a valid block invalidates it (%d missed)", missed);

    /* the host's write order: magic cleared first, written last -> every intermediate state reads as nothing */
    {
        uint8_t old[FVF_LEN], want[FVF_LEN], cur[FVF_LEN];
        block(old, in, 2);
        block(want, in + 3, 5);
        memcpy(cur, old, FVF_LEN);
        cur[0] = 0;
        int shown = fvf_decode(cur, out);
        for (int i = 1; i < FVF_LEN; i++) {
            cur[i] = want[i];
            shown += fvf_decode(cur, out);
        }
        CHECK(shown == 0, "a write interrupted anywhere shows no favourites (%d rows leaked)", shown);
        cur[0] = want[0];
        CHECK(fvf_decode(cur, out) == 5 && !memcmp(cur, want, FVF_LEN), "and the last byte completes it");
    }

    /* wrong version or magic */
    block(b, in, 2);
    b[2] = 2; fvf_seal(b);
    CHECK(fvf_decode(b, out) == 0, "version 2 is not read by a version-1 radio");
    block(b, in, 2);
    b[1] = 'B'; fvf_seal(b);
    CHECK(fvf_decode(b, out) == 0, "a wrong magic is not read");

    /* entry rules: one bad slot is skipped, the rest still show and close up */
    struct fvf_fav bad[] = {
        mk(FVP_DMR, 91, 0, "WW"),
        mk(FVP_DMR, 0, 0, "zero tg"),            /* DMR 0: not a talkgroup                 */
        mk(FVP_P25, 70000, 0, "too big"),        /* P25 is u16                             */
        mk(FVP_YSF, 100, 0, "dgid"),             /* DG-ID 0-99                             */
        mk(FVP_M17, 0, "", "blank"),             /* M17 all spaces                         */
        mk(FVP_NXDN, 10200, 0, "NA"),
        mk(FVP_M17, 0, "m17-all", "lower"),      /* lower case is not in the M17 alphabet  */
        mk(7, 1, 0, "mode 7"),                   /* no such mode                           */
    };
    block(b, bad, 8);
    {   /* WIRES-X rooms (mode 6, 2026-12-19): 1..99999, and 0 / six digits are skipped */
        struct fvf_fav wx[3] = { mk(FVF_WX, 21080, 0, "America"), mk(FVF_WX, 0, 0, "zero"), mk(FVF_WX, 100000, 0, "6 dig") };
        uint8_t w[FVF_LEN];
        block(w, wx, 3);
        n = fvf_decode(w, out);
        CHECK(n == 1 && out[0].mode == FVF_WX && out[0].value == 21080 && !strcmp(out[0].label, "America"),
              "a WIRES-X room favourite is read; room 0 and a six-digit room are skipped (%d)", n);
    }
    n = fvf_decode(b, out);
    CHECK(n == 2 && out[0].value == 91 && out[1].mode == FVP_NXDN && out[1].value == 10200,
          "bad entries are skipped and the good ones close up (%d)", n);

    /* raw-byte entry corruptions the encoder cannot produce */
    block(b, in, 1);
    b[FVF_HDR + 6] = 1; fvf_seal(b);          /* a numeric mode with a non-zero high destination byte */
    CHECK(fvf_decode(b, out) == 0, "a numeric destination with junk in +5..+8 is skipped");
    block(b, in, 1);
    b[FVF_HDR + 1 + FVF_DST + 2] = 0x07; fvf_seal(b);          /* BEL in the label */
    CHECK(fvf_decode(b, out) == 0, "a label with a control character is skipped");
    block(b, in, 1);                           /* "Alabama" then NUL then a letter */
    b[FVF_HDR + 1 + FVF_DST + 8] = 'x'; fvf_seal(b);
    CHECK(fvf_decode(b, out) == 0, "text after the label's NUL is skipped");
    block(b, in, 1);
    b[FVF_HDR + 1 + FVF_DST + 7] = 0xFF; fvf_seal(b);
    CHECK(fvf_decode(b, out) == 0, "0xFF in a label is skipped");

    /* empty slots between favourites are squeezed out */
    block(b, in, 4);
    b[FVF_HDR + 1 * FVF_ENT] = 0; fvf_seal(b);
    n = fvf_decode(b, out);
    CHECK(n == 3 && out[0].mode == FVP_DMR && out[1].mode == FVP_NXDN && out[2].mode == FVP_YSF,
          "an empty slot in the middle closes up (%d)", n);

    /* an empty, valid block */
    fvf_empty(b);
    CHECK(fvf_block_ok(b) && fvf_decode(b, out) == 0, "a valid empty block: no favourites");

    /* a label of exactly ten characters has no NUL and is still read */
    block(b, in + 7, 1);
    n = fvf_decode(b, out);
    CHECK(n == 1 && !strcmp(out[0].label, "1234567890") && out[0].value == 0, "a full ten-character label");

    /* random garbage almost never passes, and when it does every row is still within the rules */
    srand(1);
    int passed = 0, rows = 0;
    for (int t = 0; t < 200000; t++) {
        for (int i = 0; i < FVF_LEN; i++) b[i] = (uint8_t)rand();
        if (t & 2)                             /* plausible garbage: small modes, short numbers, printable labels */
            for (int e = 0; e < FVF_N; e++) {
                uint8_t *p = b + FVF_HDR + e * FVF_ENT;
                p[0] = (uint8_t)(rand() % 8);
                for (int k = 3; k < 1 + FVF_DST; k++) if (rand() % 4) p[k] = 0;
                for (int k = 0; k < FVF_LABEL; k++) p[1 + FVF_DST + k] = (uint8_t)(0x20 + rand() % 0x5F);
            }
        if (t & 1) { b[0] = 'F'; b[1] = 'A'; b[2] = 1; fvf_seal(b); }      /* garbage that passes the block check */
        n = fvf_decode(b, out);
        if (fvf_block_ok(b)) passed++;
        for (int i = 0; i < n; i++) {
            const struct fvf_fav *f = &out[i];
            rows++;
            int ok = ((f->mode >= FVP_DMR && f->mode <= FVP_M17) || f->mode == FVF_WX) && strlen(f->label) <= FVF_LABEL;
            for (int k = 0; f->label[k]; k++) ok &= f->label[k] >= 0x20 && f->label[k] <= 0x7E;
            if (f->mode == FVP_YSF) ok &= f->value <= 99;
            if (f->mode == FVF_WX) ok &= f->value >= 1 && f->value <= 99999;
            CHECK(ok, "garbage row %d is within the rules", i);
        }
    }
    printf("fav_test: random garbage: %d of 200000 blocks valid (100000 forced), %d rows, all within the rules\n",
           passed, rows);

    printf("fav_test: %d checks, %d failed\n", checks, fails);
    return fails != 0;
}
