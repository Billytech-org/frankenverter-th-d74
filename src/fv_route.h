/* fv_route.h - Frank Mode routes: where a transmission goes, read from the D-STAR call fields of the radio's channel
 * (docs/ROUTES.md), and the same format written into the header of a call Frank Mode presents.
 *
 *   RPT1 (route string, 8 characters, the 8th ignored: it is the module letter in D-STAR)
 *       DMR<slot>C<cc>   DMR2C1 = timeslot 2, colour code 1; DMRC1 = colour code 1, slot not given
 *       P25<nac>         P25293 = NAC 0x293 (3 hex digits)
 *       NXD<ran>         NXD1 = RAN 1
 *       YSF<dgid>        YSF0 = DG-ID 0
 *       M17C<can>        M17C0 = CAN 0
 *   UR (destination)     TG3100 group, P3112345 private, a plain number = group, ALL = broadcast,
 *                        CQCQCQ / blank = reply to what was heard, anything else = a YSF / M17 callsign
 *   RPT2                 "FRANK  G" marks a Frank entry: only then is RPT1 read as a route
 *
 * A DV channel passes only UR (the radio sends RPT1 = RPT2 = DIRECT), so it can give a destination but no route.
 * A DR channel / Repeater List entry passes all three.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * Header-only, no libc.
 */
#ifndef FV_ROUTE_H
#define FV_ROUTE_H
#include "fv_pick.h"                 /* FVP_* (= DV_MODE_*), stdint */

#define FV_ROUTE_MARK FVP_MARK

struct fv_route {
    int fixed;                   /* 1: a Frank entry (RPT2 = FRANK  G and RPT1 a route string)                      */
    int mode;                    /* DV_MODE_*, 0 = none                                                             */
    int slot;                    /* DMR timeslot 1 / 2, 0 = not given                                               */
    int cc, nac, ran, dgid, can; /* channel parameter of the mode; -1 = not given                                   */
    int dest;                    /* 0: reply to what was heard; 1: dst / to below                                   */
    uint32_t dst; int group;     /* numeric destination (DMR / P25 / NXDN)                                          */
    char to[10];                 /* callsign destination (YSF / M17), "ALL" = broadcast                             */
};

static inline int fv__rdig(char c) { return c >= '0' && c <= '9' ? c - '0' : -1; }
static inline int fv__rhex(char c)
{ return c >= '0' && c <= '9' ? c - '0' : c >= 'A' && c <= 'F' ? c - 'A' + 10 : c >= 'a' && c <= 'f' ? c - 'a' + 10 : -1; }

/* a decimal number filling s[0..n): -1 if empty, not all digits, or above max */
static inline long fv__rnum(const char *s, int n, long max)
{
    long v = 0;
    if (n <= 0) return -1;
    for (int i = 0; i < n; i++) { int d = fv__rdig(s[i]); if (d < 0) return -1; v = v * 10 + d; if (v > max) return -1; }
    return v;
}
/* length of field f (at most n characters) without trailing blanks / NULs */
static inline int fv__rlen(const char *f, int n)
{ while (n > 0 && (f[n - 1] == ' ' || f[n - 1] == 0)) n--; return n; }
static inline int fv__rpre(const char *f, int n, const char *p)
{ int i = 0; for (; p[i]; i++) if (i >= n || f[i] != p[i]) return 0; return i; }

static inline void fv_route_clear(struct fv_route *r)
{
    char *p = (char *)r; for (unsigned i = 0; i < sizeof *r; i++) p[i] = 0;
    r->cc = r->nac = r->ran = r->dgid = r->can = -1;
}

/* RPT1: the route string (first 7 characters). Returns the mode, 0 if it is none. */
static inline int fv_route_rpt1(const char *rpt1, struct fv_route *r)
{
    int n = fv__rlen(rpt1, 7), k;
    long v;
    if ((k = fv__rpre(rpt1, n, "DMR"))) {
        int slot = 0;
        if (k < n && (rpt1[k] == '1' || rpt1[k] == '2')) slot = rpt1[k++] - '0';
        if (k >= n || rpt1[k] != 'C') return 0;
        k++;
        if ((v = fv__rnum(rpt1 + k, n - k, 15)) < 0) return 0;
        r->mode = FVP_DMR; r->slot = slot; r->cc = (int)v;
    } else if ((k = fv__rpre(rpt1, n, "P25"))) {
        if (n - k != 3) return 0;
        int a = fv__rhex(rpt1[k]), b = fv__rhex(rpt1[k + 1]), c = fv__rhex(rpt1[k + 2]);
        if (a < 0 || b < 0 || c < 0) return 0;
        r->mode = FVP_P25; r->nac = a << 8 | b << 4 | c;
    } else if ((k = fv__rpre(rpt1, n, "NXD"))) {
        if ((v = fv__rnum(rpt1 + k, n - k, 63)) < 0) return 0;
        r->mode = FVP_NXDN; r->ran = (int)v;
    } else if ((k = fv__rpre(rpt1, n, "YSF"))) {
        if ((v = fv__rnum(rpt1 + k, n - k, 127)) < 0) return 0;
        r->mode = FVP_YSF; r->dgid = (int)v;
    } else if ((k = fv__rpre(rpt1, n, "M17C"))) {
        if ((v = fv__rnum(rpt1 + k, n - k, 15)) < 0) return 0;
        r->mode = FVP_M17; r->can = (int)v;
    }
    return r->mode;
}

/* UR: the destination. Returns 1 if it names one, 0 for "reply to what was heard". */
static inline int fv_route_ur(const char *ur, struct fv_route *r)
{
    int n = fv__rlen(ur, 8), k;
    long v;
    r->dest = 0; r->dst = 0; r->group = 0; r->to[0] = 0;
    if (n == 0 || (n == 6 && fv__rpre(ur, n, "CQCQCQ"))) return 0;
    if ((k = fv__rpre(ur, n, "TG")) && (v = fv__rnum(ur + k, n - k, 16777215)) >= 0) { r->dst = (uint32_t)v; r->group = 1; }
    else if ((k = fv__rpre(ur, n, "P")) && (v = fv__rnum(ur + k, n - k, 16777215)) >= 0) { r->dst = (uint32_t)v; r->group = 0; }
    else if ((v = fv__rnum(ur, n, 16777215)) >= 0) { r->dst = (uint32_t)v; r->group = 1; }
    else { for (k = 0; k < n && k < 9; k++) r->to[k] = ur[k]; r->to[k] = 0; }
    r->dest = 1;
    return 1;
}

/* The fields of a transmit header (each 8 characters, space-padded). Fills r and returns r->fixed: 1 when RPT2 is
 * the Frank mark and RPT1 a route string. The destination from UR is filled either way (a DV channel gives only
 * UR). */
static inline int fv_route_parse(const char *rpt1, const char *rpt2, const char *ur, struct fv_route *r)
{
    fv_route_clear(r);
    int mark = 1;
    for (int i = 0; i < 8; i++) if (rpt2[i] != FV_ROUTE_MARK[i]) mark = 0;
    if (mark && fv_route_rpt1(rpt1, r)) r->fixed = 1;
    else fv_route_clear(r);                      /* not a Frank entry: no channel parameters from RPT1             */
    fv_route_ur(ur, r);
    return r->fixed;
}

/* ---------------------------------------------------------------- writing (the receive side) */
static inline int fv__rput(char *o, int n, const char *s) { int i = 0; for (; i < n && s[i]; i++) o[i] = s[i]; return i; }
static inline int fv__rdec(char *o, int n, uint32_t v)
{
    char t[10]; int k = 0, i = 0;
    do { t[k++] = (char)('0' + v % 10u); v /= 10u; } while (v && k < 10);
    for (; i < n && k; i++) o[i] = t[--k];
    return i;
}
/* RPT1 for a call heard in mode m with these channel parameters (slot 0 = unknown), NUL-terminated, up to 7
 * characters. Returns the length. */
static inline int fv_route_fmt(char *o, int m, int slot, int cc, int nac, int ran, int dgid, int can)
{
    int n = 0;
    switch (m) {
    case FVP_DMR:
        n = fv__rput(o, 7, "DMR");
        if (slot == 1 || slot == 2) o[n++] = (char)('0' + slot);
        o[n++] = 'C'; n += fv__rdec(o + n, 7 - n, (uint32_t)(cc & 15)); break;
    case FVP_P25:
        n = fv__rput(o, 7, "P25");
        for (int i = 0; i < 3; i++) o[n++] = "0123456789ABCDEF"[(nac >> (8 - 4 * i)) & 15];
        break;
    case FVP_NXDN: n = fv__rput(o, 7, "NXD"); n += fv__rdec(o + n, 7 - n, (uint32_t)(ran & 63)); break;
    case FVP_YSF:  n = fv__rput(o, 7, "YSF"); n += fv__rdec(o + n, 7 - n, (uint32_t)(dgid & 127)); break;
    case FVP_M17:  n = fv__rput(o, 7, "M17C"); n += fv__rdec(o + n, 7 - n, (uint32_t)(can & 15)); break;
    }
    o[n] = 0;
    return n;
}
/* UR for a numeric destination: TG<n> for a group, P<n> for a private call (up to 8 characters, NUL-terminated) */
static inline int fv_route_fmt_ur(char *o, uint32_t dst, int group)
{
    int n = fv__rput(o, 8, group ? "TG" : "P");
    n += fv__rdec(o + n, 8 - n, dst);
    o[n] = 0;
    return n;
}

/* the route fields a pick of mode m writes (ARM picker): RPT1 = the mode's route string with the settings' channel
 * parameters (v1 timeslot; extension CC / NAC / RAN / DG-ID / CAN, their defaults when e is NULL), RPT2 = the Frank
 * mark, UR = the mode's Frank-menu destination: TG<n> / P<n> (651 / 662 / 672) for DMR / P25 / NXDN, the 691 name
 * for M17, CQCQCQ for YSF (its destination is the DG-ID in RPT1) and for a blank destination. The destination is
 * IN the record so that Memory In stores it: a memory channel is a codeplug entry and its UR wins at key-up
 * (memch 2026-12-23; before that the pick wrote CQCQCQ and Menu 651 decided at key-up, even on a stored channel).
 * Each field 8 characters, space padded, not terminated. */
static inline void fv_route_pick(const uint8_t *v1, const uint8_t *e, int m, char *ur, char *rpt1, char *rpt2)
{
    char t[8];
    struct fvp_cfg c;
    int n, i, k;
    if (m < FVP_DMR || m > FVP_M17) return;                 /* not a Frank mode: write nothing */
    fvp_parse(v1, e, &c);                                   /* a value out of range falls back to its default */
    char u[9];
    n = fv_route_fmt(t, m, c.slot, c.cc, c.nac, c.ran, c.dgid, c.can);
    k = 0;
    if (m <= FVP_NXDN && c.dst[m]) {
        if (c.group[m] && c.dst[m] > 999999u) k = fv__rdec(u, 8, c.dst[m]);   /* TG + 7 digits is 9: bare = a group */
        else if (c.group[m] || c.dst[m] <= 9999999u) k = fv_route_fmt_ur(u, c.dst[m], c.group[m]);
    }                                                       /* P + 8 digits does not fit: CQCQCQ, 651 at key-up */
    if (!k) k = fv__rput(u, 8, m == FVP_M17 && c.m17[0] ? c.m17 : "CQCQCQ");
    for (i = 0; i < 8; i++) { rpt1[i] = i < n ? t[i] : ' '; ur[i] = i < k ? u[i] : ' '; rpt2[i] = FVP_MARK[i]; }
}
#endif
