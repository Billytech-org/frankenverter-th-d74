/* cid_test.c - the caller-ID database lookup (src/fv_cid.h), exhaustively.
 *
 * Two modes:
 *   build/cid_test                 the unit tests below, against files this program builds in memory
 *   build/cid_test FILE ID ...      resolve ids out of a real .CID file, one line each, so tests/test_fvcid.py can
 *                                   hold this C reader against the Python one in tools/fvcid.py on the same bytes
 *
 * The file is built here rather than read from disk because the interesting cases are the broken ones: a header
 * whose CRC does not match, offsets that reach past the end, a count that disagrees with the index.  Those are
 * awkward to keep as fixtures and trivial to construct.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../src/fv_cid.h"

static int fails, checks;
#define CHECK(c) do { checks++; if (!(c)) { fails++; printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #c); } } while (0)
#define CHECKV(c, f, v) do { checks++; if (!(c)) { fails++; printf("FAIL %s:%d: %s (" f ")\n", __FILE__, __LINE__, #c, v); } } while (0)

/* ---------------------------------------------------------------- a database in memory */
#define NREC   100u
#define STEP   7u                                  /* a gap either side of every id, so "one less" is a real miss */
#define BASE   3100000u
#define NBLK   ((NREC + FV_CID_PER_BLK - 1u) / FV_CID_PER_BLK)     /* 7 */
#define IDXB   1u                                  /* 100 entries x 4 = 400 B: one block of index */
#define FBLK   (1u + IDXB + NBLK)                   /* header + index + data */

static uint8_t file_img[FBLK * FV_CID_BLK];
static int io_fail_lba = -1;                        /* make one block read fail, to exercise FV_CID_E_IO */
static unsigned io_calls;

static uint32_t rec_id(unsigned i) { return BASE + STEP * i; }

static void build_file(uint32_t count)
{
    struct fv_cid_hdr h;
    unsigned i;
    char call[FV_CID_CALL + 1], name[FV_CID_NAME + 1];
    memset(file_img, 0, sizeof file_img);
    h.version = FV_CID_VERSION;
    h.rec_size = FV_CID_REC;
    h.count = count;
    h.index_off = FV_CID_BLK;
    h.index_count = (count + FV_CID_PER_BLK - 1u) / FV_CID_PER_BLK;
    h.data_off = FV_CID_BLK * (1u + IDXB);
    h.data_bytes = count * FV_CID_REC;
    h.source_epoch = 1765670400u;
    h.crc_data = 0; h.crc_index = 0; h.crc_hdr = 0;
    for (i = 0; i < count; i++) {
        uint8_t *r = file_img + h.data_off + FV_CID_REC * i;
        /* a full-width call sign on record 3 and a full-width name on record 4: the copy must still terminate */
        if (i == 3) strcpy(call, "N0ABCDEFGH"); else sprintf(call, "N0%03u", i);
        if (i == 4) strcpy(name, "Sixteen Chars XY"); else sprintf(name, "Op %u", i);
        fv_cid_pack(r, rec_id(i), call, name, (unsigned)(i % 200u), (i & 1u) ? FV_CID_F_RPT : 0u);
        if (i % FV_CID_PER_BLK == 0)
            fv_cid_put32(file_img + h.index_off + 4u * (i / FV_CID_PER_BLK), rec_id(i));
    }
    h.crc_data  = fv_cid_crc32(0, file_img + h.data_off, h.data_bytes);
    h.crc_index = fv_cid_crc32(0, file_img + h.index_off, h.index_count * 4u);
    fv_cid_pack_hdr(file_img, &h);
}

static int rd(void *ctx, uint32_t lba, void *dst)
{
    (void)ctx;
    io_calls++;
    if ((int)lba == io_fail_lba) return -1;
    if (lba >= FBLK) return -1;
    memcpy(dst, file_img + lba * FV_CID_BLK, FV_CID_BLK);
    return 0;
}

/* ---------------------------------------------------------------- the tests */
static void t_open_and_find(void)
{
    struct fv_cid c;
    struct fv_cid_ent e;
    unsigned i;

    build_file(NREC);
    CHECK(fv_cid_open(&c, rd, 0, FBLK) == FV_CID_OK);
    CHECK(c.h.version == FV_CID_VERSION && c.h.rec_size == FV_CID_REC);
    CHECK(c.h.count == NREC && c.h.index_count == NBLK);
    CHECK(c.h.source_epoch == 1765670400u);
    CHECK(c.reads == 1);                                    /* opening costs exactly the header block */

    /* 1. with the index resident at stride 1: every record found, and never more than ONE block read.
     *    Cold - with the block buffer invalidated, which is what the first lookup of a call sees - it is
     *    EXACTLY one.  Warm it is often zero, because a run of ids in the same block reuses the buffer; that is
     *    the cache doing its job and the bound that matters is the cold one. */
    fv_cid_set_index(&c, file_img + c.h.index_off, NBLK, 1);
    for (i = 0; i < NREC; i++) {
        uint32_t before = c.reads;
        int rc = fv_cid_find(&c, rec_id(i), &e);
        CHECKV(rc == FV_CID_OK, "i=%u", i);
        CHECKV(e.id == rec_id(i), "i=%u", i);
        CHECKV(c.reads - before <= 1, "warm i=%u", i);
    }
    for (i = 0; i < NREC; i++) {
        uint32_t before;
        c.blk_lba = FV_CID_NOBLK;                           /* cold: nothing in the buffer */
        before = c.reads;
        CHECKV(fv_cid_find(&c, rec_id(i), &e) == FV_CID_OK, "cold i=%u", i);
        CHECKV(c.reads - before == 1, "cold i=%u", i);
        c.blk_lba = FV_CID_NOBLK;
        before = c.reads;
        CHECKV(fv_cid_find(&c, rec_id(i) + 1u, &e) == FV_CID_MISS, "cold miss i=%u", i);
        CHECKV(c.reads - before == 1, "cold miss i=%u", i);  /* a miss costs one read too, never more */
    }
    /* 2. the first and the last record by name, and their fields */
    CHECK(fv_cid_find(&c, rec_id(0), &e) == FV_CID_OK && e.id == BASE && !strcmp(e.call, "N0000"));
    CHECK(fv_cid_find(&c, rec_id(NREC - 1), &e) == FV_CID_OK && e.id == BASE + STEP * (NREC - 1));
    CHECK(!strcmp(e.name, "Op 99"));
    /* 3. a field that exactly fills its width still comes back NUL terminated */
    CHECK(fv_cid_find(&c, rec_id(3), &e) == FV_CID_OK && !strcmp(e.call, "N0ABCDEFGH") && strlen(e.call) == 10);
    CHECK(fv_cid_find(&c, rec_id(4), &e) == FV_CID_OK && !strcmp(e.name, "Sixteen Chars XY") && strlen(e.name) == 16);
    CHECK(fv_cid_find(&c, rec_id(1), &e) == FV_CID_OK && e.flags == FV_CID_F_RPT);
    CHECK(fv_cid_find(&c, rec_id(2), &e) == FV_CID_OK && e.flags == 0 && e.cc == 2);

    /* 4. one either side of every record: STEP is 7 so id-1 and id+1 are never another record */
    for (i = 0; i < NREC; i++) {
        CHECKV(fv_cid_find(&c, rec_id(i) - 1u, &e) == FV_CID_MISS, "below i=%u", i);
        CHECKV(fv_cid_find(&c, rec_id(i) + 1u, &e) == FV_CID_MISS, "above i=%u", i);
        CHECKV(e.id == 0 && e.call[0] == 0, "a miss must not leave i=%u's fields behind", i);
    }
    /* 5. either side of every BLOCK boundary, which is the case an index gets wrong */
    for (i = FV_CID_PER_BLK; i < NREC; i += FV_CID_PER_BLK) {
        CHECKV(fv_cid_find(&c, rec_id(i - 1u), &e) == FV_CID_OK && e.id == rec_id(i - 1u), "last of block %u", i);
        CHECKV(fv_cid_find(&c, rec_id(i), &e) == FV_CID_OK && e.id == rec_id(i), "first of block %u", i);
        CHECKV(fv_cid_find(&c, rec_id(i - 1u) + 1u, &e) == FV_CID_MISS, "the gap before block %u", i);
        CHECKV(fv_cid_find(&c, rec_id(i) - 1u, &e) == FV_CID_MISS, "the gap after block %u", i);
    }
    /* 6. outside the database entirely */
    CHECK(fv_cid_find(&c, 0, &e) == FV_CID_MISS);
    CHECK(fv_cid_find(&c, BASE - 1u, &e) == FV_CID_MISS);
    CHECK(fv_cid_find(&c, rec_id(NREC - 1) + 1u, &e) == FV_CID_MISS);
    CHECK(fv_cid_find(&c, 0xFFFFFFu, &e) == FV_CID_MISS);
    /* 7. out == 0 is a legal existence test */
    CHECK(fv_cid_find(&c, rec_id(5), 0) == FV_CID_OK);
    CHECK(fv_cid_find(&c, rec_id(5) + 1u, 0) == FV_CID_MISS);
}

/* Every stride: the same answers, and no more reads than docs/CALLERID.md 2.4 promises. */
static void t_strides(void)
{
    static const uint32_t strides[] = { 1, 2, 4, 8, 16, 128 };
    uint8_t sub[NBLK * 4];
    struct fv_cid c;
    struct fv_cid_ent e;
    unsigned s, i, n;

    build_file(NREC);
    for (s = 0; s < sizeof strides / sizeof strides[0]; s++) {
        uint32_t st = strides[s], worst = 0;
        CHECK(fv_cid_open(&c, rd, 0, FBLK) == FV_CID_OK);
        for (n = 0, i = 0; i < NBLK; i += st, n++)
            memcpy(sub + 4u * n, file_img + c.h.index_off + 4u * i, 4);
        fv_cid_set_index(&c, sub, n, st);
        for (i = 0; i < NREC; i++) {
            uint32_t before;
            c.blk_lba = FV_CID_NOBLK;                       /* measure the cold cost, not the cached one */
            before = c.reads;
            CHECKV(fv_cid_find(&c, rec_id(i), &e) == FV_CID_OK && e.id == rec_id(i), "stride %u", st);
            if (c.reads - before > worst) worst = c.reads - before;
            CHECKV(fv_cid_find(&c, rec_id(i) + 1u, &e) == FV_CID_MISS, "stride %u miss", st);
        }
        /* a search bounded to `st` blocks is ceil(log2 st) probes plus the one that answers; the whole file is
         * only NBLK blocks, so a stride wider than that is bounded by the file, not the stride */
        {
            uint32_t span = st < NBLK ? st : NBLK, bound = 1;
            while ((1u << (bound - 1u)) < span) bound++;
            CHECKV(worst <= bound, "stride %u", st);
        }
        CHECK(fv_cid_find(&c, BASE - 1u, &e) == FV_CID_MISS);
        CHECK(fv_cid_find(&c, rec_id(NREC - 1) + 1u, &e) == FV_CID_MISS);
    }
    /* no resident index at all: still correct, bounded by log2 of the whole file */
    CHECK(fv_cid_open(&c, rd, 0, FBLK) == FV_CID_OK);
    fv_cid_set_index(&c, 0, 0, 0);
    for (i = 0; i < NREC; i++) {
        uint32_t before;
        c.blk_lba = FV_CID_NOBLK;
        before = c.reads;
        CHECK(fv_cid_find(&c, rec_id(i), &e) == FV_CID_OK && e.id == rec_id(i));
        CHECKV(c.reads - before <= 4, "no index, i=%u", i);  /* ceil(log2 7) probes plus the one that answers */
    }
    /* set_index with a zero count or a zero stride must disable it, not divide by it */
    fv_cid_set_index(&c, file_img + c.h.index_off, 0, 1);
    CHECK(c.idx == 0 && fv_cid_find(&c, rec_id(9), &e) == FV_CID_OK);
    fv_cid_set_index(&c, file_img + c.h.index_off, NBLK, 0);
    CHECK(c.idx == 0 && fv_cid_find(&c, rec_id(9), &e) == FV_CID_OK);
}

/* A header this reader must refuse, one broken field at a time. */
static void t_bad_header(void)
{
    struct fv_cid_hdr h;
    struct fv_cid c;
    uint8_t save[FV_CID_HDR_USED];

    build_file(NREC);
    CHECK(fv_cid_parse_hdr(file_img, FBLK, &h) == FV_CID_OK);
    memcpy(save, file_img, sizeof save);

#define BREAK(what, expect) do { \
        memcpy(file_img, save, sizeof save); what; \
        CHECKV(fv_cid_parse_hdr(file_img, FBLK, &h) == (expect), "%s", #what); \
        CHECKV(fv_cid_open(&c, rd, 0, FBLK) == (expect), "open: %s", #what); \
    } while (0)

    BREAK(file_img[0] = 'X', FV_CID_E_MAGIC);
    BREAK(file_img[7] = 1, FV_CID_E_MAGIC);
    BREAK(memset(file_img, 0, 8), FV_CID_E_MAGIC);
    /* every one below also has to re-seal the CRC, or it would be caught as a CRC fault instead of its own */
    BREAK(fv_cid_put32(file_img + 44, ~fv_cid_le32(file_img + 44)), FV_CID_E_CRC);
    BREAK(file_img[12] ^= 0x55, FV_CID_E_CRC);               /* a flipped bit anywhere, with the CRC left alone */
    BREAK(file_img[32] ^= 0xFF, FV_CID_E_CRC);

#define BREAK_SEALED(what, expect) do { \
        memcpy(file_img, save, sizeof save); what; \
        fv_cid_put32(file_img + 44, fv_cid_crc32(0, file_img, FV_CID_HDR_USED - 4)); \
        CHECKV(fv_cid_parse_hdr(file_img, FBLK, &h) == (expect), "%s", #what); \
        CHECKV(fv_cid_open(&c, rd, 0, FBLK) == (expect), "open: %s", #what); \
    } while (0)

    BREAK_SEALED(fv_cid_put16(file_img + 8, 2), FV_CID_E_VER);              /* a version we do not know */
    BREAK_SEALED(fv_cid_put16(file_img + 8, 0), FV_CID_E_VER);
    BREAK_SEALED(fv_cid_put16(file_img + 10, 48), FV_CID_E_VER);            /* a record size we do not know */
    BREAK_SEALED(fv_cid_put32(file_img + 20, NBLK + 1u), FV_CID_E_GEOM);    /* index_count disagrees with count */
    BREAK_SEALED(fv_cid_put32(file_img + 20, NBLK - 1u), FV_CID_E_GEOM);
    BREAK_SEALED(fv_cid_put32(file_img + 28, NREC * FV_CID_REC + 1u), FV_CID_E_GEOM);   /* data_bytes disagrees */
    BREAK_SEALED(fv_cid_put32(file_img + 16, FV_CID_BLK + 1u), FV_CID_E_GEOM);          /* index_off unaligned */
    BREAK_SEALED(fv_cid_put32(file_img + 24, FV_CID_BLK * 2u + 3u), FV_CID_E_GEOM);     /* data_off unaligned */
    BREAK_SEALED(fv_cid_put32(file_img + 16, 0), FV_CID_E_GEOM);            /* index over the header */
    BREAK_SEALED(fv_cid_put32(file_img + 24, FV_CID_BLK), FV_CID_E_GEOM);   /* data over the index */
    BREAK_SEALED(fv_cid_put32(file_img + 12, 0x1000000u), FV_CID_E_GEOM);   /* more records than the id space */
    /* and the one that matters most: a header that is internally consistent but describes a bigger file than
     * there is.  This is the truncated-file case, and it must be caught here and not by a read off the end. */
    {
        uint32_t big = (FBLK + 1u) * FV_CID_PER_BLK;
        BREAK_SEALED((fv_cid_put32(file_img + 12, big),
                      fv_cid_put32(file_img + 20, (big + FV_CID_PER_BLK - 1u) / FV_CID_PER_BLK),
                      fv_cid_put32(file_img + 28, big * FV_CID_REC)), FV_CID_E_GEOM);
    }
#undef BREAK
#undef BREAK_SEALED
    memcpy(file_img, save, sizeof save);

    /* a file the reader is told is shorter than the header says */
    CHECK(fv_cid_open(&c, rd, 0, FBLK - 1u) == FV_CID_E_GEOM);
    CHECK(fv_cid_open(&c, rd, 0, 1) == FV_CID_E_GEOM);
    CHECK(fv_cid_open(&c, rd, 0, 0) == FV_CID_E_GEOM);
    /* the whole file replaced by zeros, and by 0xFF - the two things a dead card actually returns */
    memset(file_img, 0, FV_CID_BLK);
    CHECK(fv_cid_open(&c, rd, 0, FBLK) == FV_CID_E_MAGIC);
    memset(file_img, 0xFF, FV_CID_BLK);
    CHECK(fv_cid_open(&c, rd, 0, FBLK) == FV_CID_E_MAGIC);
    /* bad arguments */
    CHECK(fv_cid_open(0, rd, 0, FBLK) == FV_CID_E_ARG);
    CHECK(fv_cid_open(&c, 0, 0, FBLK) == FV_CID_E_ARG);
    CHECK(fv_cid_parse_hdr(0, FBLK, &h) == FV_CID_E_ARG);
    CHECK(fv_cid_parse_hdr(file_img, FBLK, 0) == FV_CID_E_ARG);
}

static void t_io_and_empty(void)
{
    struct fv_cid c;
    struct fv_cid_ent e;

    /* the header block itself will not read */
    build_file(NREC);
    io_fail_lba = 0;
    CHECK(fv_cid_open(&c, rd, 0, FBLK) == FV_CID_E_IO);
    io_fail_lba = -1;

    /* a data block will not read: the fault reaches the caller, nothing is invented */
    CHECK(fv_cid_open(&c, rd, 0, FBLK) == FV_CID_OK);
    fv_cid_set_index(&c, file_img + c.h.index_off, NBLK, 1);
    io_fail_lba = (int)(c.h.data_off / FV_CID_BLK);
    CHECK(fv_cid_find(&c, rec_id(0), &e) == FV_CID_E_IO);
    CHECK(e.id == 0 && e.call[0] == 0);
    io_fail_lba = -1;
    CHECK(fv_cid_find(&c, rec_id(0), &e) == FV_CID_OK);      /* and it recovers on the next call */

    /* a find before any open answers, and does not read */
    memset(&c, 0, sizeof c);
    c.read = rd;
    CHECK(fv_cid_find(&c, rec_id(0), &e) == FV_CID_E_VER);
    CHECK(fv_cid_find(0, rec_id(0), &e) == FV_CID_E_ARG);

    /* an empty but valid database: a legal state, and it must not divide by its count */
    build_file(0);
    CHECK(fv_cid_open(&c, rd, 0, FBLK) == FV_CID_OK && c.h.count == 0 && c.h.index_count == 0);
    {
        uint32_t before = c.reads;
        CHECK(fv_cid_find(&c, rec_id(0), &e) == FV_CID_MISS);
        CHECK(c.reads == before);                            /* nothing to read: nothing was read */
    }
    fv_cid_set_index(&c, file_img + c.h.index_off, 0, 1);
    CHECK(fv_cid_find(&c, rec_id(0), &e) == FV_CID_MISS);

    /* exactly one record, and exactly one block short of full: the off-by-one cases of fv_cid_blk_n */
    build_file(1);
    CHECK(fv_cid_open(&c, rd, 0, FBLK) == FV_CID_OK && c.h.index_count == 1);
    fv_cid_set_index(&c, file_img + c.h.index_off, 1, 1);
    CHECK(fv_cid_find(&c, rec_id(0), &e) == FV_CID_OK && e.id == BASE);
    CHECK(fv_cid_find(&c, rec_id(1), &e) == FV_CID_MISS);
    build_file(FV_CID_PER_BLK + 1u);
    CHECK(fv_cid_open(&c, rd, 0, FBLK) == FV_CID_OK && c.h.index_count == 2);
    fv_cid_set_index(&c, file_img + c.h.index_off, 2, 1);
    CHECK(fv_cid_find(&c, rec_id(FV_CID_PER_BLK), &e) == FV_CID_OK);    /* the only record of the last block */
    CHECK(fv_cid_find(&c, rec_id(FV_CID_PER_BLK + 1u), &e) == FV_CID_MISS);
}

static void t_country(void)
{
    static const uint16_t tab[] = { 202, 234, 235, 262, 310, 311, 315, 505, 658 };
    const unsigned n = sizeof tab / sizeof tab[0];

    /* seven digits: XXXYZZZ */
    CHECK(fv_cid_mcc(3112345u) == 311);                       /* the repo's standing test id */
    CHECK(fv_cid_mcc(1000000u) == 100);
    CHECK(fv_cid_mcc(9999999u) == 999);
    CHECK(fv_cid_mcc(2340001u) == 234);
    CHECK(fv_cid_mcc(2359999u) == 235);
    /* six digits: XXXYWW, a repeater */
    CHECK(fv_cid_mcc(310123u) == 310);
    CHECK(fv_cid_mcc(100000u) == 100);
    CHECK(fv_cid_mcc(999999u) == 999);
    /* outside the scheme */
    CHECK(fv_cid_mcc(0) == FV_CID_NOMCC);
    CHECK(fv_cid_mcc(1u) == FV_CID_NOMCC);
    CHECK(fv_cid_mcc(99999u) == FV_CID_NOMCC);                /* Capacity Plus low ids */
    CHECK(fv_cid_mcc(10000000u) == FV_CID_NOMCC);
    CHECK(fv_cid_mcc(0xFFFFFFu) == FV_CID_NOMCC);             /* the top of the 24-bit space */

    CHECK(fv_cid_mcc_index(tab, n, 202) == 0);
    CHECK(fv_cid_mcc_index(tab, n, 658) == (int)n - 1);
    CHECK(fv_cid_mcc_index(tab, n, 310) == 4);
    CHECK(fv_cid_mcc_index(tab, n, 201) == -1);               /* below every entry */
    CHECK(fv_cid_mcc_index(tab, n, 999) == -1);               /* above every entry */
    CHECK(fv_cid_mcc_index(tab, n, 312) == -1);               /* in a gap */
    CHECK(fv_cid_mcc_index(tab, n, 263) == -1);
    CHECK(fv_cid_mcc_index(tab, n, 0) == -1);
    CHECK(fv_cid_mcc_index(0, n, 310) == -1);
    CHECK(fv_cid_mcc_index(tab, 0, 310) == -1);
    /* every entry of the table, and both neighbours of every entry */
    {
        unsigned i;
        for (i = 0; i < n; i++) {
            CHECKV(fv_cid_mcc_index(tab, n, tab[i]) == (int)i, "mcc %u", tab[i]);
            if (i && tab[i] - tab[i - 1] > 1)
                CHECKV(fv_cid_mcc_index(tab, n, tab[i] - 1u) == -1, "below mcc %u", tab[i]);
        }
    }
}

static void t_crc_and_pack(void)
{
    uint8_t r[FV_CID_REC];
    unsigned k;
    /* the standard check value of CRC-32 over "123456789" */
    CHECK(fv_cid_crc32(0, "123456789", 9) == 0xCBF43926u);
    CHECK(fv_cid_crc32(0, "", 0) == 0);
    /* streaming in two pieces must equal one pass - the converter and a verify menu would do it in blocks */
    CHECK(fv_cid_crc32(fv_cid_crc32(0, "1234", 4), "56789", 5) == 0xCBF43926u);

    fv_cid_pack(r, 3112345u, "N0CALL", "Nobody Atall", 42, FV_CID_F_RPT);
    CHECK(fv_cid_le32(r) == 3112345u);
    CHECK(!memcmp(r + 4, "N0CALL\0\0\0\0", 10));
    CHECK(!memcmp(r + 14, "Nobody Atall\0\0\0\0", 16));
    CHECK(r[30] == 42 && r[31] == FV_CID_F_RPT);
    /* over-long input is cut at the field, never past it */
    fv_cid_pack(r, 1u, "ABCDEFGHIJKLMNOP", "0123456789ABCDEFGHIJ", 0, 0);
    CHECK(!memcmp(r + 4, "ABCDEFGHIJ", 10));
    CHECK(!memcmp(r + 14, "0123456789ABCDEF", 16));
    CHECK(r[30] == 0 && r[31] == 0);
    /* and a null string is not a crash */
    fv_cid_pack(r, 2u, 0, 0, FV_CID_CC_NONE, 0);
    for (k = 4; k < 30; k++) CHECK(r[k] == 0);
    CHECK(r[30] == FV_CID_CC_NONE);
}

/* ---------------------------------------------------------------- the cross-check mode */
static FILE *xf;
static int xrd(void *ctx, uint32_t lba, void *dst)
{
    (void)ctx;
    if (fseek(xf, (long)lba * FV_CID_BLK, SEEK_SET) != 0) return -1;
    memset(dst, 0, FV_CID_BLK);
    (void)fread(dst, 1, FV_CID_BLK, xf);                    /* a short tail block reads as zeros, as on a card */
    return 0;
}

static int cross(int argc, char **argv)
{
    struct fv_cid c;
    struct fv_cid_ent e;
    uint8_t *idx;
    long len;
    int i, rc;

    xf = fopen(argv[1], "rb");
    if (!xf) { fprintf(stderr, "cid_test: cannot open %s\n", argv[1]); return 2; }
    fseek(xf, 0, SEEK_END);
    len = ftell(xf);
    rc = fv_cid_open(&c, xrd, 0, (uint32_t)(len / FV_CID_BLK));
    if (rc != FV_CID_OK) { printf("open %d\n", rc); return 1; }
    idx = malloc(c.h.index_count * 4u + 4u);
    fseek(xf, (long)c.h.index_off, SEEK_SET);
    if (c.h.index_count && fread(idx, 4, c.h.index_count, xf) != c.h.index_count) return 2;
    fv_cid_set_index(&c, idx, c.h.index_count, 1);
    for (i = 2; i < argc; i++) {
        uint32_t id = (uint32_t)strtoul(argv[i], 0, 10), before = c.reads;
        rc = fv_cid_find(&c, id, &e);
        /* pipe separated, because a name has spaces in it and a test that splits on whitespace would lie */
        if (rc == FV_CID_OK)
            printf("%u|OK|%s|%s|%u|%u|%u|%u\n", id, e.call, e.name, e.cc, e.flags,
                   fv_cid_mcc(id), c.reads - before);
        else
            printf("%u|%s|||||%u|%u\n", id, rc == FV_CID_MISS ? "MISS" : "ERR",
                   fv_cid_mcc(id), c.reads - before);
    }
    free(idx);
    fclose(xf);
    return 0;
}

int main(int argc, char **argv)
{
    if (argc > 2) return cross(argc, argv);
    t_open_and_find();
    t_strides();
    t_bad_header();
    t_io_and_empty();
    t_country();
    t_crc_and_pack();
    printf("cid_test: %d checks, %d failures (%u block reads simulated)\n", checks, fails, io_calls);
    return fails ? 1 : 0;
}
