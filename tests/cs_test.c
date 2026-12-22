/* cs_test - caller ID step (d): the id -> call sign lookup and the ARM -> DSP call sign block, compiled from the
 * files that run on the radio: arm/patch/fv_csign.c (the lookup, the writer and the 5 ms tick) and src/fv_csb.h
 * (the reader the DSP runs), and src/fv_dstar.h for what MY then looks like in the header.
 *
 *   build/cs_test EXPECT.txt      EXPECT: tools/fvcs.py --dump of the same CSV the table was generated from
 *
 * WHAT IT HUNTS:
 *   - a wrong call sign: every record of the table, both neighbours of every record, every id of the covered range
 *     that is not in the table, and the range's edges and beyond (BASE - 1, END, 0, 2^24 - 1, 2^32 - 1);
 *   - a torn or stale answer presented as a call sign: the block read part-way through a publish, every mixture of
 *     an old and a new answer field by field, an odd seq, a wrong id, a missing magic;
 *   - an answer for the wrong calls: NXDN / YSF / M17 / D-STAR / none must not publish, id 0 must not, and the same
 *     id must not be re-published every 5 ms;
 *   - MY in the header: the call sign space-padded to 8, the number kept when the table has none, a valid CRC.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

#define FV_CS_HOST_TEST 1
#define FV_LAST_MODE_W 8                 /* arm/patch/fv_kw.h; tests/test_statlayout.py checks them against fv_stat */
#define FV_SRC_W      12
static uint32_t fv_cs_t_stat[96];
#define fv_stat_word(i) (fv_cs_t_stat[(i)])
static struct { uint32_t cs_pub; } fv_astat;

/* the DSP's view at each clean: what reached memory (the publisher cleans twice per answer) */
static struct fvs_csb_snap { uint32_t magic, seq, id, w0, w1, chk; } snaps[2];
static int nsnap;
#define fv_dclean(p, n) snap_take()
static void snap_take(void);
#include "../arm/patch/fv_csign.c"
#undef fv_dclean
static void snap_take(void)
{
    if (nsnap < 2) {
        struct fvs_csb_snap *s = &snaps[nsnap++];
        s->magic = fv_csb.magic; s->seq = fv_csb.seq; s->id = fv_csb.id;
        s->w0 = fv_csb.w[0]; s->w1 = fv_csb.w[1]; s->chk = fv_csb.chk;
    }
}
#include "../src/fv_dstar.h"

static int checks, fails;
#define CHECK(c, ...) do { checks++; if (!(c)) { fails++; if (fails < 40) { printf("FAIL %s:%d: ", __FILE__, __LINE__); \
                           printf(__VA_ARGS__); printf("\n"); } } } while (0)

static char *want_of;                    /* 8 bytes an id of the covered range: the expected call sign, "" = none */
#define SPAN (FV_CS_END - FV_CS_BASE)

static const char *want(uint32_t id)
{
    if (id < FV_CS_BASE || id >= FV_CS_END) return "";
    return want_of + 8 * (id - FV_CS_BASE);
}

static int take_into(char *my, uint32_t id, const struct fvs_csb_snap *s)
{
    return fvs_csb_take(s->magic, s->seq, s->id, s->w0, s->w1, s->chk, id, my);
}

static struct fvs_csb_snap live(void)
{
    struct fvs_csb_snap s = { fv_csb.magic, fv_csb.seq, fv_csb.id, fv_csb.w[0], fv_csb.w[1], fv_csb.chk };
    return s;
}

static void my_of(uint32_t id, char *my)       /* what fv__names puts in MY before the call sign: the number */
{
    memset(my, 0, 9);
    snprintf(my, 9, "%u", (unsigned)id);
}

int main(int argc, char **argv)
{
    FILE *f;
    uint32_t id, n = 0;
    char call[16], out[8], my[9];
    if (argc != 2 || !(f = fopen(argv[1], "r"))) { printf("usage: cs_test EXPECT.txt\n"); return 2; }
    want_of = calloc(SPAN, 8);
    while (fscanf(f, "%u %15s", &id, call) == 2) {
        CHECK(id >= FV_CS_BASE && id < FV_CS_END && strlen(call) <= 6, "expect line %u %s", (unsigned)id, call);
        if (id >= FV_CS_BASE && id < FV_CS_END) memcpy(want_of + 8 * (id - FV_CS_BASE), call, strlen(call));
        n++;
    }
    fclose(f);
    CHECK(n == FV_CS_N, "the expect file has %u records, the table %u", (unsigned)n, (unsigned)FV_CS_N);

    /* 1. the lookup, over the whole covered range plus a margin either side: every record, every neighbour, every
     *    id not in the table */
    uint32_t found = 0, bad = 0;
    for (id = FV_CS_BASE - 300; id < FV_CS_END + 300; id++) {
        int r = fv_cs_lookup(id, out);
        const char *w = want(id);
        char got[9] = { 0 };
        memcpy(got, out, 8);
        found += (uint32_t)r;
        if (r != (w[0] != 0) || strncmp(got, w, 8) || (r == 0 && memcmp(out, "\0\0\0\0\0\0\0\0", 8))) {
            if (bad++ < 10) CHECK(0, "lookup %u: got %d '%s', want '%s'", (unsigned)id, r, got, w);
        }
        for (int k = (int)strlen(got); k < 8; k++)
            if (out[k] != 0 && bad++ < 10) CHECK(0, "lookup %u: byte %d after the call sign is not NUL", (unsigned)id, k);
    }
    CHECK(bad == 0, "%u ids looked up wrong", (unsigned)bad);
    CHECK(found == FV_CS_N, "%u ids found, the table holds %u", (unsigned)found, (unsigned)FV_CS_N);
    static const uint32_t edge[] = { 0, 1, 1234, 2341234, 3099999, 3180000, 3180001, 9999999, 0xFFFFFFu,
                                     0x1000000u, 0xFFFFFFFFu, 0x80000000u };
    for (unsigned i = 0; i < sizeof edge / sizeof edge[0]; i++)
        CHECK(fv_cs_lookup(edge[i], out) == 0, "id %u outside the table found", (unsigned)edge[i]);

    /* 2. the block: a publish, as the DSP sees it at each of the publisher's two cleans and after */
    uint32_t a = 0, b = 0;                                     /* one id the table has, one it has not */
    for (id = FV_CS_BASE; id < FV_CS_END && (!a || !b); id++) {
        if (want(id)[0] && !a) a = id;
        if (!want(id)[0] && !b) b = id;
    }
    CHECK(a && b, "the table needs an id it has and one it has not (%u %u)", (unsigned)a, (unsigned)b);
    struct fvs_csb_snap s0 = live();
    CHECK(s0.magic == FVS_CSB_MAGIC, "the magic is in the image's data before any publish");
    my_of(a, my);
    CHECK(take_into(my, a, &s0) == 0, "before any publish: no answer for %u", (unsigned)a);
    for (int round = 0; round < 3; round++) {
        uint32_t x = round == 1 ? b : a;
        struct fvs_csb_snap before = live();
        nsnap = 0;
        fv_cs_publish(x);
        struct fvs_csb_snap after = live();
        CHECK(nsnap == 2, "two cleans per publish (%d)", nsnap);
        my_of(x, my);
        CHECK(take_into(my, x, &snaps[0]) == 0, "the first clean (seq %u) must not be an answer", (unsigned)snaps[0].seq);
        CHECK(snaps[0].seq & 1, "the first clean carries an odd seq");
        my_of(x, my);
        CHECK(take_into(my, x, &snaps[1]) == 1, "the second clean is the answer for %u", (unsigned)x);
        CHECK(!memcmp(&snaps[1], &after, sizeof after), "nothing is written after the second clean");
        char m2[9];
        my_of(x, m2);
        if (want(x)[0]) {
            char w8[9] = { 0 };
            strncpy(w8, want(x), 8);
            CHECK(!strncmp(my, w8, 8), "MY for %u: '%.8s', want '%s'", (unsigned)x, my, w8);
        } else
            CHECK(!strcmp(my, m2), "MY for %u not in the table keeps the number: '%s'", (unsigned)x, my);
        my_of(x + 1, my);
        CHECK(take_into(my, x + 1, &after) == 0, "an answer for %u is not one for %u", (unsigned)x, (unsigned)x + 1);
        /* 3. torn: every mixture of the previous and this answer, field by field, must be refused or be whole */
        if (round) {
            const uint32_t *o = &before.magic, *nw = &after.magic;
            for (unsigned mask = 1; mask < 63; mask++) {
                struct fvs_csb_snap t;
                uint32_t *tw = &t.magic;
                for (int k = 0; k < 6; k++) tw[k] = (mask >> k & 1) ? nw[k] : o[k];
                for (int which = 0; which < 2; which++) {
                    uint32_t q = which ? x : before.id;
                    char mq[9], ref[9];
                    my_of(q, mq); my_of(q, ref);
                    int r = take_into(mq, q, &t);
                    if (r == 1) {
                        if (want(q)[0]) { memset(ref, 0, 9); strncpy(ref, want(q), 8); }
                        CHECK(!strncmp(mq, ref, 8), "torn mask %#x id %u gave '%.8s', want '%s'", mask, (unsigned)q, mq, ref);
                    }
                }
            }
        }
    }
    struct fvs_csb_snap t = live();
    my_of(b, my);
    t.magic = 0; CHECK(take_into(my, t.id, &t) == -1, "no magic: no ARM, do not wait");
    t = live(); t.seq |= 1; CHECK(take_into(my, t.id, &t) == 0, "odd seq refused");
    t = live(); t.chk ^= 0x100; CHECK(take_into(my, t.id, &t) == 0, "bad check refused");
    t = live(); t.w0 ^= 1; CHECK(take_into(my, t.id, &t) == 0, "a changed call sign byte refused");

    /* 4. the tick: which calls publish, and only once an id */
    static const struct { uint32_t mode; int pub; } md[] = {
        { 0, 0 }, { FVP_DMR, 1 }, { FVP_P25, 1 }, { FVP_NXDN, 0 }, { FVP_YSF, 0 }, { FVP_M17, 0 }, { FVP_DSTAR, 0 } };
    for (unsigned i = 0; i < sizeof md / sizeof md[0]; i++) {
        uint32_t p0 = fv_astat.cs_pub, nid = 3112000u + i;
        fv_cs_t_stat[FV_LAST_MODE_W] = md[i].mode;
        fv_cs_t_stat[FV_SRC_W] = nid;
        fv_cs_tick();
        CHECK((fv_astat.cs_pub != p0) == md[i].pub, "mode %u: published %d, want %d", (unsigned)md[i].mode,
              fv_astat.cs_pub != p0, md[i].pub);
        p0 = fv_astat.cs_pub;
        fv_cs_tick(); fv_cs_tick();
        CHECK(fv_astat.cs_pub == p0, "mode %u: the same id is not re-published", (unsigned)md[i].mode);
        if (md[i].pub) CHECK(fv_csb.id == nid && !(fv_csb.seq & 1), "mode %u: the block answers %u", (unsigned)md[i].mode, (unsigned)nid);
    }
    fv_cs_t_stat[FV_LAST_MODE_W] = FVP_DMR;
    fv_cs_t_stat[FV_SRC_W] = 0;
    uint32_t p0 = fv_astat.cs_pub;
    fv_cs_tick();
    CHECK(fv_astat.cs_pub == p0, "id 0 (no caller yet) is not published");
    fv_cs_t_stat[FV_SRC_W] = a;
    fv_cs_tick();
    CHECK(fv_astat.cs_pub == p0 + 0x10001u, "a found id counts in both halves (%#x)", (unsigned)(fv_astat.cs_pub - p0));
    fv_csb.seq |= 1;                                           /* a publish interrupted: the tick repairs it */
    fv_cs_tick();
    CHECK(!(fv_csb.seq & 1) && fv_csb.id == a, "an odd seq is re-published");

    /* 5. MY in the header the DSP makes: the call sign padded to 8, else the number, and the CRC good */
    {
        static struct fvd_tx d;
        uint32_t ids[2] = { a, b };
        for (int i = 0; i < 2; i++) {
            fv_cs_publish(ids[i]);
            char m[9];
            my_of(ids[i], m);
            struct fvs_csb_snap s = live();
            CHECK(take_into(m, ids[i], &s) == 1, "answer for %u", (unsigned)ids[i]);
            fvd_begin(&d, "FRANK  G", "DMR2C1", "TG91", m, "DMR", "DMR x>TG91");
            char want8[17];
            snprintf(want8, sizeof want8, "%-8s", want(ids[i])[0] ? want(ids[i]) : (snprintf(call, 16, "%u", (unsigned)ids[i]), call));
            CHECK(!memcmp(d.hdr + 27, want8, 8), "header MY for %u: '%.8s', want '%s'", (unsigned)ids[i], d.hdr + 27, want8);
            uint16_t c = fvd_crc(d.hdr, 39);
            CHECK(d.hdr[39] == (uint8_t)c && d.hdr[40] == (uint8_t)(c >> 8), "header CRC for %u", (unsigned)ids[i]);
        }
    }
    printf("cs_test: %d checks, %d failed (%u call signs, ids %u..%u)\n", checks, fails, (unsigned)FV_CS_N,
           (unsigned)FV_CS_BASE, (unsigned)FV_CS_END - 1);
    free(want_of);
    return fails != 0;
}
