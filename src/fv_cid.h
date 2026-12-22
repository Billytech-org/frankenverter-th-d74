/* fv_cid.h - caller ID: the on-card identity database (`FRANKEN.CID`) and its lookup, and the country a DMR ID
 * was issued in.  Header-only, freestanding, no libc: the same source compiles for the host, for the ARM patch
 * (arm-none-eabi-gcc -mthumb, no unaligned access) and for the DSP's cl6x.  Host tested by tests/cid_test.c.
 *
 * The format and the arithmetic behind it are docs/CALLERID.md; in one line: a sorted array of 32-byte records,
 * sixteen to a 512-byte block so none ever straddles one, with an index of each block's first id.  With the index
 * resident a lookup is ONE block read; the reader may subsample the index to trade RAM for reads.
 *
 * Two things this file deliberately does not do:
 *
 *  - It does not read the card.  Every read goes through the caller's `read` callback, because the stock
 *    firmware's filesystem layer has not been reverse-engineered (docs/CALLERID.md section 3) and inventing one
 *    is not a thing to do blind.  The lookup is finished and tested; whoever supplies `read_block` later changes
 *    nothing here.
 *
 *  - It does not verify the record array.  `fv_cid_parse_hdr` checks the header's own CRC and then every offset
 *    and count against the file's real length, so a torn header can never send a read outside the file.  It does
 *    NOT check `crc_data`, because that means reading eight megabytes.  The residual hole is therefore: a file
 *    whose header is sound and whose BODY is corrupt answers with a wrong name.  It cannot answer with a wild
 *    read, and it cannot crash.  That is accepted on the same grounds as the `gate_calls` hole in
 *    arm/patch/fv_cat.c - a host tool can verify the body end to end with fv_cid_crc32, and a wrong name on a
 *    screen is not a class of failure worth eight megabytes of reads to prevent.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#ifndef FV_CID_H
#define FV_CID_H
#include <stdint.h>

#define FV_CID_BLK      512u                 /* the card's block, and the unit every read is counted in     */
#define FV_CID_REC      32u                  /* one record - see the note below on why it is not 33 or 48   */
#define FV_CID_PER_BLK  (FV_CID_BLK / FV_CID_REC)       /* 16, exactly: no record straddles a block         */
#define FV_CID_HDR_USED 48u                  /* bytes of the header block that mean anything                */
#define FV_CID_VERSION  1u
#define FV_CID_CALL     10u                  /* record field widths; the converter truncates and says so in  */
#define FV_CID_NAME     16u                  /* flags rather than shortening a name silently                 */

/* record flags (byte +31) */
#define FV_CID_F_RPT    0x01u                /* a six-digit repeater id, not a subscriber                   */
#define FV_CID_F_NTRUNC 0x02u                /* the name did not fit FV_CID_NAME                            */
#define FV_CID_F_CTRUNC 0x04u                /* the call sign did not fit FV_CID_CALL                       */
#define FV_CID_CC_NONE  0xFFu                /* the cc byte when the id is outside the allocation scheme:    */
                                             /* country index 0 is Andorra, so 0 cannot mean "unknown"       */

/* every way a lookup can answer.  Negative is a fault, FV_CID_MISS is a correct "nobody by that id". */
#define FV_CID_OK        0
#define FV_CID_MISS      1
#define FV_CID_E_MAGIC  (-1)                 /* not an FVCIDB file at all                                   */
#define FV_CID_E_VER    (-2)                 /* a version, or a record size, this reader does not know       */
#define FV_CID_E_CRC    (-3)                 /* the header's own CRC does not match: believe nothing in it   */
#define FV_CID_E_GEOM   (-4)                 /* the header is self-inconsistent, or reaches past the file    */
#define FV_CID_E_IO     (-5)                 /* the caller's read callback failed                           */
#define FV_CID_E_ARG    (-6)

struct fv_cid_hdr {                          /* the header, parsed into host order */
    uint32_t version, rec_size, count, index_off, index_count, data_off, data_bytes;
    uint32_t source_epoch, crc_data, crc_index, crc_hdr;
};

struct fv_cid_ent {                          /* one resolved identity, NUL terminated for printing */
    uint32_t id;
    char     call[FV_CID_CALL + 1];
    char     name[FV_CID_NAME + 1];
    uint8_t  cc, flags;
};

/* read one 512-byte block.  Returns 0 on success, anything else is an I/O fault. */
typedef int (*fv_cid_read_fn)(void *ctx, uint32_t lba, void *dst);

struct fv_cid {
    fv_cid_read_fn    read;
    void             *ctx;
    uint32_t          file_blocks;           /* the file's length in blocks: every range check ends here    */
    struct fv_cid_hdr h;
    const uint8_t    *idx;                   /* the resident index, raw little-endian bytes (may be 0)      */
    uint32_t          idx_n;                 /* entries resident                                            */
    uint32_t          idx_stride;            /* data blocks per resident entry; 0 = no resident index       */
    uint32_t          reads;                 /* block reads since open - the tests pin the worst case       */
    uint32_t          blk_lba;               /* which block blk holds, or FV_CID_NOBLK                      */
    uint8_t           blk[FV_CID_BLK];
};
#define FV_CID_NOBLK 0xFFFFFFFFu

/* ---------------------------------------------------------------- little-endian byte accessors.
 * Byte-wise on purpose: the ARM patch is built -mno-unaligned-access and the index is read straight out of a
 * block buffer, so nothing here may assume a cast is safe. */
static uint32_t fv_cid_le32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static uint32_t fv_cid_le16(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8);
}
static void fv_cid_put32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24);
}
static void fv_cid_put16(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8);
}

/* CRC-32 (the usual reflected 0xEDB88320 polynomial), computed a bit at a time.  No 1 KB table: the radio only
 * ever CRCs 44 bytes of header, and a table would cost more image than the loop costs time. */
static uint32_t fv_cid_crc32(uint32_t crc, const void *p, uint32_t n)
{
    const uint8_t *b = (const uint8_t *)p;
    uint32_t i, k;
    crc = ~crc;
    for (i = 0; i < n; i++) {
        crc ^= b[i];
        for (k = 0; k < 8; k++) crc = (crc >> 1) ^ (0xEDB88320u & (uint32_t)-(int32_t)(crc & 1u));
    }
    return ~crc;
}

/* The magic, as a function rather than a file-scope const: a `static const` array in a header is one copy per
 * translation unit and one -Wunused-const-variable away from failing the cross-check's -Werror. */
static char fv_cid_magic(unsigned i)
{
    static const char m[8] = { 'F', 'V', 'C', 'I', 'D', 'B', 0, 0 };
    return m[i & 7u];
}

/* ---------------------------------------------------------------- the header.
 * Pure: no I/O, so tests/cid_test.c can hand it a corrupt header directly.  `file_blocks` is the file's real
 * length; pass 0 to skip the "does it reach past the end" checks (the converter does, before the file exists). */
static int fv_cid_parse_hdr(const uint8_t *b, uint32_t file_blocks, struct fv_cid_hdr *h)
{
    uint32_t i, blocks, want;
    if (!b || !h) return FV_CID_E_ARG;
    for (i = 0; i < 8; i++) if ((char)b[i] != fv_cid_magic(i)) return FV_CID_E_MAGIC;
    /* the CRC comes before anything else is believed: a torn header must not be allowed to name an offset */
    if (fv_cid_crc32(0, b, FV_CID_HDR_USED - 4) != fv_cid_le32(b + 44)) return FV_CID_E_CRC;
    h->version     = fv_cid_le16(b + 8);
    h->rec_size    = fv_cid_le16(b + 10);
    h->count       = fv_cid_le32(b + 12);
    h->index_off   = fv_cid_le32(b + 16);
    h->index_count = fv_cid_le32(b + 20);
    h->data_off    = fv_cid_le32(b + 24);
    h->data_bytes  = fv_cid_le32(b + 28);
    h->source_epoch= fv_cid_le32(b + 32);
    h->crc_data    = fv_cid_le32(b + 36);
    h->crc_index   = fv_cid_le32(b + 40);
    h->crc_hdr     = fv_cid_le32(b + 44);
    if (h->version != FV_CID_VERSION || h->rec_size != FV_CID_REC) return FV_CID_E_VER;
    /* self-consistency.  count == 0 is a legal empty database and must not divide by anything. */
    if (h->count > 0xFFFFFFu) return FV_CID_E_GEOM;                       /* the id space is 24 bits         */
    want = (h->count + FV_CID_PER_BLK - 1u) / FV_CID_PER_BLK;
    if (h->index_count != want) return FV_CID_E_GEOM;
    if (h->data_bytes != h->count * FV_CID_REC) return FV_CID_E_GEOM;
    if ((h->index_off % FV_CID_BLK) != 0 || (h->data_off % FV_CID_BLK) != 0) return FV_CID_E_GEOM;
    if (h->index_off < FV_CID_BLK) return FV_CID_E_GEOM;                  /* never overlaps the header       */
    if (h->data_off < h->index_off + h->index_count * 4u) return FV_CID_E_GEOM;
    if (file_blocks) {                                                    /* and it all has to be there      */
        blocks = (h->data_off + h->data_bytes + FV_CID_BLK - 1u) / FV_CID_BLK;
        if (blocks > file_blocks) return FV_CID_E_GEOM;
    }
    return FV_CID_OK;
}

/* Open: read block 0 and validate it.  `file_blocks` is how long the file actually is - a truncated file is
 * caught here, by the geometry check, and never by a read that runs off the end. */
static int fv_cid_open(struct fv_cid *c, fv_cid_read_fn read, void *ctx, uint32_t file_blocks)
{
    int rc;
    uint32_t i;
    if (!c || !read) return FV_CID_E_ARG;
    for (i = 0; i < sizeof *c; i++) ((uint8_t *)c)[i] = 0;
    c->read = read; c->ctx = ctx; c->file_blocks = file_blocks; c->blk_lba = FV_CID_NOBLK;
    if (!file_blocks) return FV_CID_E_GEOM;
    if (read(ctx, 0, c->blk) != 0) { c->reads++; return FV_CID_E_IO; }
    c->reads++;
    rc = fv_cid_parse_hdr(c->blk, file_blocks, &c->h);
    c->blk_lba = FV_CID_NOBLK;                             /* the header is not a data block                */
    return rc;
}

/* Give the lookup a resident index: `n` entries of raw little-endian uint32, entry i being the first id of data
 * block i * stride.  stride 1 and n == index_count is the one-read case; a larger stride with fewer entries is
 * the RAM trade (docs/CALLERID.md 2.4).  Passing idx = 0 is legal and means "search the data blocks". */
static void fv_cid_set_index(struct fv_cid *c, const uint8_t *idx, uint32_t n, uint32_t stride)
{
    c->idx = (n && stride) ? idx : 0;
    c->idx_n = c->idx ? n : 0;
    c->idx_stride = c->idx ? stride : 0;
}

/* how many records data block b holds (the last one is short) */
static uint32_t fv_cid_blk_n(const struct fv_cid *c, uint32_t b)
{
    uint32_t first = b * FV_CID_PER_BLK;
    if (first >= c->h.count) return 0;
    return (c->h.count - first < FV_CID_PER_BLK) ? c->h.count - first : FV_CID_PER_BLK;
}

static int fv_cid_load(struct fv_cid *c, uint32_t b)
{
    uint32_t lba;
    if (c->blk_lba == b) return FV_CID_OK;                 /* already here: the stride search revisits one  */
    lba = c->h.data_off / FV_CID_BLK + b;
    if (lba >= c->file_blocks) return FV_CID_E_GEOM;
    if (c->read(c->ctx, lba, c->blk) != 0) { c->reads++; c->blk_lba = FV_CID_NOBLK; return FV_CID_E_IO; }
    c->reads++;
    c->blk_lba = b;
    return FV_CID_OK;
}

static uint32_t fv_cid_blk_first(const struct fv_cid *c) { return fv_cid_le32(c->blk); }

/* Find `id`.  FV_CID_OK and *out filled, FV_CID_MISS, or a negative fault.  `out` may be 0 (an existence test). */
static int fv_cid_find(struct fv_cid *c, uint32_t id, struct fv_cid_ent *out)
{
    uint32_t nblk, lo, hi, mid, i, n, k;
    const uint8_t *r;
    int rc;

    if (!c || !c->read) return FV_CID_E_ARG;
    if (out) { out->id = 0; out->call[0] = 0; out->name[0] = 0; out->cc = 0; out->flags = 0; }
    if (c->h.rec_size != FV_CID_REC) return FV_CID_E_VER;  /* never opened, or opened and refused            */
    if (c->h.count == 0) return FV_CID_MISS;
    nblk = c->h.index_count;
    lo = 0; hi = nblk - 1u;

    if (c->idx) {                                          /* narrow with the resident index: no reads       */
        uint32_t a = 0, b = c->idx_n - 1u, m;
        if (id < fv_cid_le32(c->idx)) return FV_CID_MISS;  /* below the first record there is nothing        */
        while (a < b) {                                    /* last entry <= id                               */
            m = a + (b - a + 1u) / 2u;
            if (fv_cid_le32(c->idx + 4u * m) <= id) a = m; else b = m - 1u;
        }
        lo = a * c->idx_stride;
        if (lo >= nblk) return FV_CID_MISS;                /* a resident index longer than the file's        */
        /* The last resident entry covers everything after it, not just its own stride: an index subsampled to
         * fewer entries than the file has blocks would otherwise lose the tail of the database entirely. */
        hi = (a + 1u == c->idx_n) ? nblk - 1u : lo + c->idx_stride - 1u;
        if (hi >= nblk) hi = nblk - 1u;
    }

    while (lo < hi) {                                      /* last block whose first id is <= id             */
        mid = lo + (hi - lo + 1u) / 2u;
        if ((rc = fv_cid_load(c, mid)) != FV_CID_OK) return rc;
        if (fv_cid_blk_first(c) <= id) lo = mid; else hi = mid - 1u;
    }
    if ((rc = fv_cid_load(c, lo)) != FV_CID_OK) return rc;

    n = fv_cid_blk_n(c, lo);
    if (!n) return FV_CID_MISS;
    {                                                      /* and the record inside it: four comparisons     */
        uint32_t a = 0, b = n - 1u, m;
        while (a < b) {
            m = a + (b - a + 1u) / 2u;
            if (fv_cid_le32(c->blk + FV_CID_REC * m) <= id) a = m; else b = m - 1u;
        }
        i = a;
    }
    r = c->blk + FV_CID_REC * i;
    if (fv_cid_le32(r) != id) return FV_CID_MISS;
    if (out) {
        out->id = id;
        for (k = 0; k < FV_CID_CALL; k++) out->call[k] = (char)r[4 + k];
        out->call[FV_CID_CALL] = 0;
        for (k = 0; k < FV_CID_NAME; k++) out->name[k] = (char)r[4 + FV_CID_CALL + k];
        out->name[FV_CID_NAME] = 0;
        out->cc    = r[30];
        out->flags = r[31];
    }
    return FV_CID_OK;
}

/* ---------------------------------------------------------------- the country, with no database at all.
 * DMR-MARC's scheme (docs/CALLERID.md section 5): a subscriber id is seven decimal digits XXXYZZZ and a repeater
 * id six, XXXYWW, where XXX is the country's ITU Mobile Country Code.  So the country is arithmetic, and it is
 * therefore available for every id the radio ever hears - including every id the database does not hold, and
 * every id when there is no card in the slot.  That is the whole reason layer 2 ships without layer 1. */
#define FV_CID_NOMCC 0                       /* not an id the allocation scheme covers */

static unsigned fv_cid_mcc(uint32_t id)
{
    if (id >= 1000000u && id <= 9999999u) return (unsigned)(id / 10000u);   /* subscriber */
    if (id >= 100000u  && id <= 999999u)  return (unsigned)(id / 1000u);    /* repeater   */
    return FV_CID_NOMCC;                     /* Capacity Plus low ids, and ids above the scheme's 7 digits */
}

/* Binary search a sorted uint16 MCC table (tools/fvflag.py generates one).  Returns the index, or -1. */
static int fv_cid_mcc_index(const uint16_t *tab, unsigned n, unsigned mcc)
{
    unsigned lo = 0, hi = n;
    if (!tab || !n || !mcc) return -1;
    while (lo < hi) {
        unsigned m = lo + (hi - lo) / 2u;
        if (tab[m] == mcc) return (int)m;
        if (tab[m] < mcc) lo = m + 1u; else hi = m;
    }
    return -1;
}

/* ---------------------------------------------------------------- writing a record (tools and tests).
 * The converter is Python, but the C side writes records too - tests/cid_test.c builds its own files, and route 3
 * of docs/CALLERID.md section 3 compiles a bounded subset straight into the image. */
static void fv_cid_pack(uint8_t *r, uint32_t id, const char *call, const char *name, unsigned cc, unsigned flags)
{
    uint32_t k;
    for (k = 0; k < FV_CID_REC; k++) r[k] = 0;
    fv_cid_put32(r, id);
    for (k = 0; k < FV_CID_CALL && call && call[k]; k++) r[4 + k] = (uint8_t)call[k];
    for (k = 0; k < FV_CID_NAME && name && name[k]; k++) r[4 + FV_CID_CALL + k] = (uint8_t)name[k];
    r[30] = (uint8_t)cc;
    r[31] = (uint8_t)flags;
}

static void fv_cid_pack_hdr(uint8_t *b, const struct fv_cid_hdr *h)
{
    uint32_t k;
    for (k = 0; k < FV_CID_HDR_USED; k++) b[k] = 0;
    for (k = 0; k < 8; k++) b[k] = (uint8_t)fv_cid_magic(k);
    fv_cid_put16(b + 8,  h->version);
    fv_cid_put16(b + 10, h->rec_size);
    fv_cid_put32(b + 12, h->count);
    fv_cid_put32(b + 16, h->index_off);
    fv_cid_put32(b + 20, h->index_count);
    fv_cid_put32(b + 24, h->data_off);
    fv_cid_put32(b + 28, h->data_bytes);
    fv_cid_put32(b + 32, h->source_epoch);
    fv_cid_put32(b + 36, h->crc_data);
    fv_cid_put32(b + 40, h->crc_index);
    fv_cid_put32(b + 44, fv_cid_crc32(0, b, FV_CID_HDR_USED - 4));
}
#endif
