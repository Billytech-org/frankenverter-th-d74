/* dv_wiresx.h - WIRES-X room control over YSF Data FR (DT = 1): the message layer (commands a radio sends, replies a
 * node sends), its framing into header / communications / terminator frames, reassembly on receive, and the air
 * coding of one frame through dv_ysf.h. HOST PROTOTYPE (docs/WIRESX.md): nothing in arm/ or dsp/ includes it yet.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * Written from the protocol as DESCRIBED, not from any implementation's code:
 *   [G] gc0ezq.com "How WIRES-X Actually Works, Byte by Byte" (MW0AXD, 2026-11-01): the frame table, the message
 *       frame [seq][command][params][0x03][sum], the request/reply codes, the 260/259 block rule, the DX/CONNECT
 *       reply offsets, the 50-byte room entry, and two worked byte sequences (tests/wiresx_test.c uses both).
 *   [R] radiofoundry.org docs/spec/ysf-app.md section 2 and 5 (from captures of Yaesu radios and nodes): byte 4 is
 *       the SENDER'S MODEL, the request bodies (room id + 5 spaces, 10 spaces), "the last 0x03 whose next byte is
 *       the sum", DG-ID 127 on a status request, and the long reply form a real Yaesu node sends (5D 52 5F / 5D 42 5F).
 *   YSFGateway's WiresX.cpp (G4KLX, GPL-2.0) was READ to confirm which bytes the hotspot actually checks
 *   (bytes 1-3 of a request, the body from byte 5, FN == FT completes a command). No code was taken from it.
 * Header-only, no libc. The air coding (whitening, CRC-CCITT, K = 5 code, 9 x 20 interleave) is dv_ysf.h's 72-bit data
 * channel, which already carries CSD1 / CSD2 in every Frank YSF header. */
#ifndef DV_WIRESX_H
#define DV_WIRESX_H
#include "dv_ysf.h"

#define WX_MSG_MAX   1100                /* the longest reply: a page of 20 rooms is 1,031 bytes [G]                   */
#define WX_FRM_MAX   48                  /* header + up to 5 blocks of 8 + terminator, with room to spare               */
#define WX_END       0x03u
#define WX_KIND_ROOM 0x5Du               /* byte 1 of every room message [R]                                            */
#define WX_MODEL_NONE (-1)               /* no model byte: the form qradiolink sends and YSFGateway accepts [G]          */
#define WX_MODEL_FRANK 0x20              /* proposed default: a space, i.e. "no model". docs/WIRESX.md open question 3   */

/* byte 2 of a request [G][R]; byte 3 is always 0x5F */
enum { WX_Q_DX = 0x71, WX_Q_ALL = 0x66, WX_Q_CAT = 0x67, WX_Q_CONN = 0x23, WX_Q_DISC = 0x2A };
/* byte 2 of a reply: the short form YSFGateway sends [G], and the long form a Yaesu node sends [R] */
enum { WX_A_DX = 0x51, WX_A_CONN = 0x41, WX_A_LIST = 0x46, WX_A_DX_LONG = 0x52, WX_A_CONN_LONG = 0x42 };
enum { WX_CMD_NONE = 0, WX_CMD_DX, WX_CMD_ALL, WX_CMD_SEARCH, WX_CMD_CAT, WX_CMD_CONN, WX_CMD_DISC };

/* ---- the message: [seq] [5D kk 5F] [model] [body] [03] [sum of every byte before it, low 8 bits] ---- */
static inline uint8_t wx_sum(const uint8_t *b, int n) { uint32_t s = 0; for (int i = 0; i < n; i++) s += b[i]; return (uint8_t)s; }

/* the generic builder. model < 0 leaves the byte out. Returns the length including the sum, or -1 if it won't fit. */
static inline int wx_msg(uint8_t *out, int cap, uint8_t seq, uint8_t kind, uint8_t type, int model,
                         const uint8_t *body, int nbody)
{
    int n = 0;
    if (cap < 7 + nbody) return -1;
    out[n++] = seq; out[n++] = kind; out[n++] = type; out[n++] = 0x5F;
    if (model >= 0) out[n++] = (uint8_t)model;
    for (int i = 0; i < nbody; i++) out[n++] = body[i];
    out[n++] = WX_END;
    out[n] = wx_sum(out, n);
    return n + 1;
}

/* The end of a message: the LAST 0x03 whose next byte is the sum of everything before that next byte [R]. Returns the
 * message length (index of the sum + 1), or -1. Scanning every candidate, not only the last 0x03, is deliberate: a
 * receiver that stops at the first 0x03 from the end (the hotspot's does) is fooled by a sum byte that is itself
 * 0x03, which is why wx_cmd never sends one. */
static inline int wx_find_end(const uint8_t *b, int n)
{
    for (int i = n - 2; i >= 4; i--)
        if (b[i] == WX_END && wx_sum(b, i + 1) == b[i + 1]) return i + 2;
    return -1;
}

static inline void wx__fill(uint8_t *d, int n, uint8_t c) { for (int i = 0; i < n; i++) d[i] = c; }
static inline int wx__digits(uint8_t *d, uint32_t v, int n)       /* n decimal digits, zero padded; -1 if v won't fit */
{
    for (int i = n - 1; i >= 0; i--) { d[i] = (uint8_t)('0' + v % 10u); v /= 10u; }
    return v ? -1 : 0;
}

/* A request as a radio sends it [R]: status / disconnect = 10 spaces; connect = room id (5 digits) + 5 spaces;
 * list = "01" + first entry (3 digits) + 5 spaces; search = "11" + first entry + 16 characters, upper case.
 * `room` is the room id for CONN and the first entry (1-based) for ALL / SEARCH; `text` only for SEARCH.
 * *seq is the sequence number to use; it is advanced past every number used. If the sum would be 0x03 the next
 * sequence number is taken instead (see wx_find_end). Returns the message length, or -1. */
static inline int wx_cmd(uint8_t *out, int cap, uint8_t *seq, int cmd, int model, uint32_t room, const char *text)
{
    uint8_t body[24], type; int nb = 10;
    wx__fill(body, sizeof body, ' ');
    switch (cmd) {
    case WX_CMD_DX:   type = WX_Q_DX; break;
    case WX_CMD_DISC: type = WX_Q_DISC; break;
    case WX_CMD_CONN:
        type = WX_Q_CONN;
        if (wx__digits(body, room, 5) < 0) return -1;
        break;
    case WX_CMD_ALL:
        type = WX_Q_ALL; body[0] = '0'; body[1] = '1';
        if (room < 1 || wx__digits(body + 2, room, 3) < 0) return -1;
        break;
    case WX_CMD_SEARCH:
        type = WX_Q_ALL; body[0] = '1'; body[1] = '1'; nb = 21;
        if (room < 1 || wx__digits(body + 2, room, 3) < 0 || !text) return -1;
        for (int i = 0; i < 16 && text[i]; i++) {
            uint8_t c = (uint8_t)text[i];
            if (c >= 'a' && c <= 'z') c = (uint8_t)(c - 32);
            if (c < 0x20 || c > 0x7E) return -1;
            body[5 + i] = c;
        }
        break;
    default: return -1;
    }
    for (int tries = 0; tries < 2; tries++) {
        int n = wx_msg(out, cap, *seq, WX_KIND_ROOM, type, model, body, nb);
        *seq = (uint8_t)(*seq + 1);
        if (n < 0) return -1;
        if (out[n - 1] != WX_END) return n;
    }
    return -1;                                       /* unreachable: consecutive sequence numbers change the sum by 1  */
}

/* What a received request asks for (the parrot loopback, docs/WIRESX.md stage 2, hears Frank's own). Returns the
 * WX_CMD_ kind or WX_CMD_NONE; *room gets the room id (CONN) or first entry (ALL / SEARCH). The body starts at byte 5
 * when the model byte is there; the form without one (qradiolink's DX) is recognised by length. */
static inline int wx_parse_cmd(const uint8_t *m, int n, uint32_t *room)
{
    int len = wx_find_end(m, n);
    if (len < 6 || m[1] != WX_KIND_ROOM || m[3] != 0x5F) return WX_CMD_NONE;
    const uint8_t *b = m + 5; int nb = len - 7;
    uint32_t v = 0;
    if (room) *room = 0;
    switch (m[2]) {
    case WX_Q_DX: return WX_CMD_DX;
    case WX_Q_DISC: return WX_CMD_DISC;
    case WX_Q_CAT: return WX_CMD_CAT;
    case WX_Q_CONN:
        if (nb < 5) return WX_CMD_NONE;
        for (int i = 0; i < 5; i++) { if (b[i] < '0' || b[i] > '9') return WX_CMD_NONE; v = v * 10u + (uint32_t)(b[i] - '0'); }
        if (room) *room = v;
        return WX_CMD_CONN;
    case WX_Q_ALL:
        if (nb < 5) return WX_CMD_NONE;
        for (int i = 2; i < 5; i++) { if (b[i] < '0' || b[i] > '9') return WX_CMD_NONE; v = v * 10u + (uint32_t)(b[i] - '0'); }
        if (room) *room = v;
        return b[0] == '1' && b[1] == '1' ? WX_CMD_SEARCH : b[0] == '0' && b[1] == '1' ? WX_CMD_ALL : WX_CMD_NONE;
    }
    return WX_CMD_NONE;
}

/* ---- replies ---- */
struct wx_room  { char id[6], name[17], users[4], desc[15]; };
struct wx_reply {
    int kind;                    /* WX_A_DX, WX_A_CONN (connect AND disconnect share it), WX_A_LIST, or 0              */
    int long_form;               /* 1 = a Yaesu node's layout [R], 0 = YSFGateway's [G]                                */
    uint8_t seq, model;
    char node_id[6], node_call[11], node_name[15];
    int linked;                  /* 1 in a room, 0 not, -1 the reply does not say                                      */
    char status;                 /* short form byte 35: '0' offline / failed, '1' busy, '2' not linked, '3' linked [G]  */
    struct wx_room room;         /* the room it is in (DX / CONN)                                                      */
    char list_type[3];           /* list replies, bytes 5-6: "21" list, "02" / "01" search found / not [G], "03" "04" [R] */
    int search, on_page, total, nrooms;
};

/* copy n bytes of text, drop trailing spaces, NUL terminate (dst holds n + 1) */
static inline void wx__str(char *dst, const uint8_t *src, int n)
{
    int k = 0;
    for (int i = 0; i < n; i++) dst[i] = (char)((src[i] >= 0x20 && src[i] < 0x7F) ? src[i] : ' ');
    for (k = n; k > 0 && dst[k - 1] == ' '; k--) ;
    dst[k] = 0;
}
static inline int wx__num(const uint8_t *s, int n)             /* decimal digits, spaces ignored; -1 if anything else */
{
    int v = 0, any = 0;
    for (int i = 0; i < n; i++) {
        if (s[i] == ' ') continue;
        if (s[i] < '0' || s[i] > '9') return -1;
        v = v * 10 + (s[i] - '0'); any = 1;
    }
    return any ? v : -1;
}
static inline void wx__zero(void *p, int n) { uint8_t *d = (uint8_t *)p; for (int i = 0; i < n; i++) d[i] = 0; }

/* Parse a reassembled reply. `rooms` (up to maxr) receives a list reply's entries. Returns r->kind, 0 if the bytes are
 * not a well-formed room reply (bad end / sum, wrong code, too short for its fields). */
static inline int wx_parse_reply(const uint8_t *m, int n, struct wx_reply *r, struct wx_room *rooms, int maxr)
{
    wx__zero(r, sizeof *r);
    r->linked = -1;
    int len = wx_find_end(m, n);
    if (len < 8 || m[1] != WX_KIND_ROOM || m[3] != 0x5F) return 0;
    int body = len - 2;                                          /* index of the 0x03: every field must end before it */
    r->seq = m[0]; r->model = m[4];
    switch (m[2]) {
    case WX_A_DX: case WX_A_CONN:                                /* YSFGateway, 91 / 129 bytes [G]                     */
        if (body < 84) return 0;
        wx__str(r->node_id, m + 5, 5); wx__str(r->node_call, m + 10, 10); wx__str(r->node_name, m + 20, 14);
        r->status = (char)m[35];
        r->linked = m[35] == '3';
        if (r->linked) {
            wx__str(r->room.id, m + 36, 5); wx__str(r->room.name, m + 41, 16);
            wx__str(r->room.users, m + 57, 3); wx__str(r->room.desc, m + 70, 14);
        }
        r->kind = m[2];
        return r->kind;
    case WX_A_DX_LONG: case WX_A_CONN_LONG:                      /* a Yaesu node [R]. Not yet seen by this project    */
        if (body < 102) return 0;
        r->long_form = 1;
        wx__str(r->node_id, m + 23, 5); wx__str(r->node_call, m + 28, 10); wx__str(r->node_name, m + 38, 14);
        r->status = (char)m[53];
        r->linked = m[52] == '1' && m[53] == '5' ? 1 : m[52] == '1' && m[53] == '2' ? 0 : -1;
        if (r->linked == 1) {
            wx__str(r->room.id, m + 54, 5); wx__str(r->room.name, m + 59, 16);
            wx__str(r->room.users, m + 75, 3); wx__str(r->room.desc, m + 88, 14);
        }
        r->kind = m[2] == WX_A_DX_LONG ? WX_A_DX : WX_A_CONN;
        return r->kind;
    case WX_A_LIST: {
        if (body < 29) return 0;
        wx__str(r->list_type, m + 5, 2);
        wx__str(r->node_id, m + 7, 5); wx__str(r->node_call, m + 12, 10);
        r->search = m[22] == '1';
        r->on_page = wx__num(m + 23, 2);
        r->total = wx__num(m + 25, 3);
        if (r->on_page < 0 || r->total < 0) return 0;
        /* YSFGateway pads every page to 20 entries of spaces [G], so an entry counts only if its id is five digits */
        for (int off = 29; off + 50 <= body && r->nrooms < r->on_page; off += 50) {
            if (wx__num(m + off + 1, 5) < 0) break;
            if (rooms && r->nrooms < maxr) {
                struct wx_room *q = &rooms[r->nrooms];
                wx__str(q->id, m + off + 1, 5); wx__str(q->name, m + off + 6, 16);
                wx__str(q->users, m + off + 22, 3); wx__str(q->desc, m + off + 35, 14);
            }
            r->nrooms++;
        }
        r->kind = WX_A_LIST;
        return r->kind;
    }
    }
    return 0;
}

/* ---- framing: header, communications frames, terminator [G] ----
 * Block 0: FN 0 carries CSD1 / CSD2, FN 1 carries CSD3 (DCH1) and message bytes 0-19 (DCH2), FN 2-7 carry 40 bytes
 * each: 260. Every later block: FN 1's DCH2 starts with 0x00 and carries 19, so 259. FT is the last FN of the block;
 * BN / BT number the blocks. The last frame is filled out with `pad`. */
struct wx_frm { uint8_t fi, fn, ft, bn, bt; uint8_t d1[20], d2[20]; };

static inline int wx__ft(int left)            /* the last FN of a block that still has `left` message bytes to carry */
{
    int f = 1;
    if (left > 20) { int more = (left - 20 + 39) / 40; f += more > 6 ? 6 : more; }
    return f;
}
static inline int wx_blocks(int n) { return n <= 260 ? 1 : 1 + (n - 260 + 258) / 259; }

/* The radio's CSD for a command: CSD1 = ten '*' (to everyone) + the own call sign, CSD2 and CSD3 spaces. */
static inline void wx_csd_radio(const char *my, uint8_t *csd1, uint8_t *csd2, uint8_t *csd3)
{
    int end = 0;
    for (int i = 0; i < 10; i++) csd1[i] = '*';
    for (int i = 0; i < 10; i++) { if (!my[i]) end = 1; csd1[10 + i] = (uint8_t)(end ? ' ' : my[i]); }
    wx__fill(csd2, 20, ' '); wx__fill(csd3, 20, ' ');
}

/* Returns the number of frames written to f (header + comm + terminator), or -1. The header and terminator carry
 * FN 0, BN 0 and the first block's FT, as Frank's YSF voice header and terminator do (dv_tx.h: measured from an FT2D
 * and MMDVMHost; a header with BN > BT got every Frank transmission dropped). */
static inline int wx_frames(struct wx_frm *f, int maxf, const uint8_t *msg, int n,
                            const uint8_t *csd1, const uint8_t *csd2, const uint8_t *csd3, uint8_t pad)
{
    if (n < 1 || n > WX_MSG_MAX) return -1;
    int nb = wx_blocks(n), k = 0, off = 0;
    for (int b = 0; b < nb; b++) {
        int left = n - off, ft = wx__ft(b ? left + 1 : left);       /* +1: the 0x00 of a later block's FN 1      */
        if (b == 0) {
            if (k >= maxf) return -1;
            struct wx_frm *h = &f[k++];
            h->fi = YSF_FI_HEADER; h->fn = 0; h->ft = (uint8_t)ft; h->bn = 0; h->bt = (uint8_t)(nb - 1);
            for (int i = 0; i < 20; i++) { h->d1[i] = csd1[i]; h->d2[i] = csd2[i]; }
        }
        for (int fn = 0; fn <= ft; fn++) {
            if (k >= maxf) return -1;
            struct wx_frm *c = &f[k++];
            c->fi = YSF_FI_COMM; c->fn = (uint8_t)fn; c->ft = (uint8_t)ft; c->bn = (uint8_t)b; c->bt = (uint8_t)(nb - 1);
            if (fn == 0) { for (int i = 0; i < 20; i++) { c->d1[i] = csd1[i]; c->d2[i] = csd2[i]; } continue; }
            uint8_t *dst[2] = { c->d1, c->d2 };
            int ch = 0, i0 = 0;
            if (fn == 1) {
                for (int i = 0; i < 20; i++) c->d1[i] = csd3[i];
                ch = 1;
                if (b) { c->d2[0] = 0x00; i0 = 1; }
            }
            for (; ch < 2; ch++, i0 = 0)
                for (int i = i0; i < 20; i++) dst[ch][i] = off < n ? msg[off++] : pad;
        }
    }
    if (k >= maxf) return -1;
    struct wx_frm *t = &f[k++];
    *t = f[0];
    t->fi = YSF_FI_TERM;
    return k;
}

/* ---- reassembly on receive ----
 * Frames are placed by (BN, FN), not by arrival order, and a channel whose CRC failed leaves a hole. A message is
 * complete when a terminator (or the last FN of a block numbered BT) arrives and wx_find_end finds an end with no
 * hole before it. */
struct wx_rx { uint8_t buf[WX_MSG_MAX], have[(WX_MSG_MAX + 7) / 8]; int hi, active, frames, bad; };

static inline void wx_rx_reset(struct wx_rx *x) { wx__zero(x, sizeof *x); }
static inline int wx__pos(int bn, int fn)            /* message offset of a frame's first byte (FN 1 / FN >= 2)        */
{
    int base = bn ? 260 + (bn - 1) * 259 : 0;
    return fn == 1 ? base : base + (bn ? 19 : 20) + (fn - 2) * 40;
}
static inline void wx__put(struct wx_rx *x, int pos, const uint8_t *s, int len, int ok)
{
    for (int i = 0; i < len && pos + i < WX_MSG_MAX; i++) {
        if (ok) { x->buf[pos + i] = s[i]; x->have[(pos + i) >> 3] |= (uint8_t)(1u << ((pos + i) & 7)); }
        if (pos + i + 1 > x->hi) x->hi = pos + i + 1;
    }
    if (!ok) x->bad++;
}
static inline int wx__done(const struct wx_rx *x)
{
    int len = wx_find_end(x->buf, x->hi);
    if (len < 0) return -1;
    for (int i = 0; i < len; i++) if (!(x->have[i >> 3] & (1u << (i & 7)))) return -1;
    return len;
}
/* Feed one Data FR frame: its FICH fields and the two decoded channels with their CRC results. Returns the message
 * length when one is complete (x->buf holds it), 0 while collecting, -1 when a transmission ended without a valid
 * message. Frames that are not Data FR are not fed (the caller checks DT). */
static inline int wx_rx_frame(struct wx_rx *x, int fi, int fn, int ft, int bn, int bt,
                              const uint8_t *d1, int ok1, const uint8_t *d2, int ok2)
{
    if (fi == YSF_FI_HEADER) { wx_rx_reset(x); x->active = 1; x->frames = 1; return 0; }
    if (fi == YSF_FI_TERM) {
        if (!x->active) return 0;
        int len = wx__done(x);
        x->active = 0;
        return len > 0 ? len : -1;
    }
    if (fi != YSF_FI_COMM) return 0;
    if (!x->active) { wx_rx_reset(x); x->active = 1; }          /* joined after the header: collect anyway [G]   */
    x->frames++;
    if (fn == 0) return 0;                                      /* CSD only                                      */
    if (fn == 1) {
        if (bn) wx__put(x, wx__pos(bn, 1), d2 + 1, 19, ok2); else wx__put(x, 0, d2, 20, ok2);
    } else {
        int p = wx__pos(bn, fn);
        wx__put(x, p, d1, 20, ok1); wx__put(x, p + 20, d2, 20, ok2);
    }
    if (fn == ft && bn >= bt) { int len = wx__done(x); if (len > 0) { x->active = 0; return len; } }
    return 0;
}

/* ---- one frame on the air (dv_ysf.h): 960 bits, sync | FICH | five blocks of 72 bits DCH1 + 72 bits DCH2 ----
 * FICH: CS 2, CM 0 and DT 1 (Data FR), as Frank's voice frames carry CS 2 / DT 2. */
static inline void wx_frame_air(const struct wx_frm *w, int dgid, uint8_t *bits)
{
    struct ysf_fich fi = { .fi = w->fi, .cs = 2, .cm = 0, .bn = w->bn, .bt = w->bt, .fn = w->fn, .ft = w->ft,
                           .dev = 0, .mr = 0, .voip = 0, .dt = YSF_DT_FR, .sql = 0, .dgid = dgid & 0x7F };
    uint8_t b4[4];
    ysf_fich_pack(&fi, b4);
    dv_bits_put64(bits, 40, YSF_SYNC);
    ysf_fich_encode(b4, bits);
    ysf_dch_encode(bits, 0, 72, w->d1);
    ysf_dch_encode(bits, 72, 72, w->d2);
}
/* The receive side of the same: soft bits (> 0 = 1) of one frame. Returns 0 if the FICH decoded and is Data FR, -1
 * otherwise; *ok1 / *ok2 are the two channels' CRC results. *dgid may be NULL. */
static inline int wx_frame_from_air(const float *soft, struct wx_frm *w, int *ok1, int *ok2, int *dgid)
{
    uint8_t b4[4]; struct ysf_fich fi;
    if (ysf_fich_decode(soft + 40, b4, 0) != 0) return -1;
    ysf_fich_unpack(&fi, b4);
    if (fi.dt != YSF_DT_FR) return -1;
    w->fi = (uint8_t)fi.fi; w->fn = (uint8_t)fi.fn; w->ft = (uint8_t)fi.ft; w->bn = (uint8_t)fi.bn; w->bt = (uint8_t)fi.bt;
    if (dgid) *dgid = fi.dgid;
    *ok1 = ysf_dch_decode(soft, 0, 72, w->d1, 0) == 0;
    *ok2 = ysf_dch_decode(soft, 72, 72, w->d2, 0) == 0;
    return 0;
}
#endif
