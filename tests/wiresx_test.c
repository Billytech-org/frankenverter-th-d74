/* wiresx_test.c - the WIRES-X prototype (franken/dv_wiresx.h, docs/WIRESX.md): message bytes, framing, the air coding
 * round trip, reassembly with lost and damaged frames, and reply parsing.
 *
 * Provenance of every fixed byte sequence below:
 *   [G]  gc0ezq.com "How WIRES-X Actually Works, Byte by Byte" (2026-11-01): the CONNECT 12345 worked example
 *        (01 5D 23 5F 20 31..35 03 02, 8 spaces), the DX command in its timeline figure (00 5D 71 5F 03 30, 14 spaces),
 *        the frame counts (a DX reply is a header, five communications frames and a terminator; a 1,031-byte room
 *        list is 34 frames) and the reply offset tables the synthetic replies here are built from.
 *   [R]  radiofoundry.org docs/spec/ysf-app.md section 2: 01 22 61 5F 2B 03 11 (a voice-kind message from a Yaesu
 *        portable) and the long reply form of section 5.2.
 *   [P]  computed for this test, independently of the header, with a three-line Python sum (docs/WIRESX.md section
 *        2.6 shows the command line): the request bodies follow [R] section 5.1.
 * The "hotspot model" (gw_accepts) is written from the DESCRIPTION in [G] of what the gateway checks: FN == FT, the
 * first 0x03 found scanning back from the end of the frames received, its sum, then bytes 1-3. It is not the
 * gateway's code.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../franken/dv_wiresx.h"

static int fails, checks;
#define CHECK(c, ...) do { checks++; if (!(c)) { fails++; printf("FAIL %s:%d ", __FILE__, __LINE__); \
                           printf(__VA_ARGS__); printf("\n"); } } while (0)

static int same(const uint8_t *a, const uint8_t *b, int n) { return memcmp(a, b, (size_t)n) == 0; }
static const uint8_t SP20[20] = "                    ";

/* ---- the air: frames -> 960 bits -> soft, with `flips` scattered bit errors per frame -> frames ---- */
static uint32_t rng = 12345;
static uint32_t rnd(void) { rng = rng * 1103515245u + 12345u; return rng >> 8; }

static int air_rx(const struct wx_frm *tx, int n, int dgid, int flips, int kill_frame, struct wx_rx *x, int *dgid_seen)
{
    int len = 0;
    for (int k = 0; k < n; k++) {
        uint8_t bits[YSF_FRAME_BITS]; float s[YSF_FRAME_BITS];
        memset(bits, 0, sizeof bits);
        wx_frame_air(&tx[k], dgid, bits);
        for (int i = 0; i < YSF_FRAME_BITS; i++) s[i] = bits[i] ? 1.f : -1.f;
        for (int e = 0; e < flips; e++) { int i = 240 + (int)(rnd() % 720u); s[i] = -s[i]; }
        if (k == kill_frame) for (int i = 240; i < 960; i += 2) s[i] = -s[i];   /* every other data bit: both CRCs fail */
        struct wx_frm w; int ok1, ok2, dg;
        if (wx_frame_from_air(s, &w, &ok1, &ok2, &dg) != 0) { printf("  frame %d: FICH lost\n", k); continue; }
        if (dgid_seen) *dgid_seen = dg;
        int r = wx_rx_frame(x, w.fi, w.fn, w.ft, w.bn, w.bt, w.d1, ok1, w.d2, ok2);
        if (r != 0) len = r;
    }
    return len;
}

/* ---- a model of what the hotspot checks (from [G]'s description) ---- */
static int gw_accepts(const struct wx_frm *f, int n, int *cmd_type)
{
    uint8_t cmd[300];
    memset(cmd, ' ', sizeof cmd);
    for (int k = 0; k < n; k++) {
        if (f[k].fi != YSF_FI_COMM || f[k].fn == 0) continue;
        if (f[k].fn == 1) memcpy(cmd, f[k].d2, 20);
        else { memcpy(cmd + (f[k].fn - 2) * 40 + 20, f[k].d1, 20); memcpy(cmd + (f[k].fn - 2) * 40 + 40, f[k].d2, 20); }
        if (f[k].fn == f[k].ft) {
            int end = (f[k].fn - 1) * 40 + 20;
            for (int i = end; i > 0; i--)
                if (cmd[i] == WX_END) {
                    if (wx_sum(cmd, i + 1) != cmd[i + 1]) return 0;
                    if (cmd[1] != 0x5D || cmd[3] != 0x5F) return 0;
                    *cmd_type = cmd[2];
                    return 1;
                }
            return 0;
        }
    }
    return 0;
}

/* ---- synthetic replies, laid out by the offset tables in [G] (short form) and [R] (long form) ---- */
static void put(uint8_t *m, int at, const char *s) { memcpy(m + at, s, strlen(s)); }
static int mk_dx_reply(uint8_t *m, int linked)                        /* 129 bytes [G] */
{
    memset(m, 0, 150); memset(m, ' ', 128);
    const uint8_t h[5] = { 0x07, 0x5D, 0x51, 0x5F, 0x26 }; memcpy(m, h, 5);
    put(m, 5, "45409"); put(m, 10, "N0CALL-Y  "); put(m, 20, "N0CALL_WPSD   ");
    m[34] = '1'; m[35] = linked ? '3' : '2';
    if (linked) { put(m, 36, "02034"); put(m, 41, "XX-ALABAMA LINK "); put(m, 57, "012"); put(m, 70, "Alabama Link  "); }
    else put(m, 57, "000");
    put(m, 84, "00446.550000-000.000000");
    m[127] = WX_END; m[128] = wx_sum(m, 128);
    return 129;
}
static int mk_conn_reply(uint8_t *m, char status)                     /* 91 bytes [G]: connect, failed, disconnect */
{
    memset(m, 0, 110); memset(m, ' ', 90);
    const uint8_t h[5] = { 0x08, 0x5D, 0x41, 0x5F, 0x26 }; memcpy(m, h, 5);
    put(m, 5, "45409"); put(m, 10, "N0CALL-Y  "); put(m, 20, "N0CALL_WPSD   ");
    m[34] = '1'; m[35] = (uint8_t)status;
    if (status == '3') { put(m, 36, "00001"); put(m, 41, "PARROT          "); put(m, 57, "000"); put(m, 70, "Parrot        "); }
    else put(m, 57, "000");
    put(m, 84, "00000");
    m[89] = WX_END; m[90] = wx_sum(m, 90);
    return 91;
}
static int mk_list_reply(uint8_t *m, int nreal, int total)            /* 1,031 bytes [G], padded to 20 entries */
{
    static const char *ids[3] = { "00001", "02034", "10200" };
    static const char *names[3] = { "PARROT          ", "XX-ALABAMA LINK ", "US-NORTH AMERICA" };
    memset(m, 0, 1100);
    const uint8_t h[5] = { 0x09, 0x5D, 0x46, 0x5F, 0x26 }; memcpy(m, h, 5);
    put(m, 5, "21"); put(m, 7, "45409"); put(m, 12, "N0CALL-Y  ");
    char t[8]; snprintf(t, sizeof t, "020%03d", total); put(m, 22, t);
    m[28] = 0x0D;
    int off = 29;
    for (int j = 0; j < 20; j++, off += 50) {
        memset(m + off, ' ', 50);
        if (j < nreal) { m[off] = '5'; put(m, off + 1, ids[j]); put(m, off + 6, names[j]); put(m, off + 22, "003");
                         put(m, off + 35, "Description   "); }
        m[off + 49] = 0x0D;
    }
    m[off] = WX_END; m[off + 1] = wx_sum(m, off + 1);
    return off + 2;
}
static int mk_long_dx(uint8_t *m)                                     /* a Yaesu node's long form [R] 5.2 */
{
    memset(m, ' ', 140);
    const uint8_t h[5] = { 0x02, 0x5D, 0x52, 0x5F, 0x26 }; memcpy(m, h, 5);
    put(m, 23, "12345"); put(m, 28, "N0CALL-ND "); put(m, 38, "Somewhere     ");
    put(m, 52, "15"); put(m, 54, "21080"); put(m, 59, "AMERICA-LINK    "); put(m, 75, "042"); put(m, 88, "Place name    ");
    put(m, 102, "446.55000+000.00000");
    m[127] = WX_END; m[128] = wx_sum(m, 128);
    return 129;
}

static int frames_of(struct wx_frm *f, const uint8_t *m, int n)
{
    uint8_t c1[20], c2[20], c3[20];
    wx_csd_radio("N0CALL", c1, c2, c3);
    return wx_frames(f, WX_FRM_MAX, m, n, c1, c2, c3, ' ');
}

int main(void)
{
    uint8_t m[WX_MSG_MAX]; struct wx_frm f[WX_FRM_MAX]; struct wx_rx x; struct wx_reply r; struct wx_room rooms[20];
    int n, k, t;

    /* 1. [G] CONNECT 12345, sequence 1, filler 0x20: the generic builder reproduces it, and it rides in FN 1's DCH2 */
    {
        static const uint8_t want[20] = { 0x01, 0x5D, 0x23, 0x5F, 0x20, 0x31, 0x32, 0x33, 0x34, 0x35, 0x03, 0x02,
                                          ' ', ' ', ' ', ' ', ' ', ' ', ' ', ' ' };
        n = wx_msg(m, sizeof m, 1, 0x5D, WX_Q_CONN, 0x20, (const uint8_t *)"12345", 5);
        CHECK(n == 12 && same(m, want, 12), "[G] CONNECT 12345 bytes");
        k = frames_of(f, m, n);
        CHECK(k == 4, "[G] a 20-byte command is header, FN 0, FN 1, terminator: got %d frames", k);
        CHECK(f[2].fn == 1 && f[2].ft == 1 && same(f[2].d2, want, 20) && same(f[2].d1, SP20, 20), "[G] FN 1 DCH2 = the 20 bytes, DCH1 = CSD3");
        CHECK(f[1].fn == 0 && same(f[1].d1, (const uint8_t *)"**********N0CALL    ", 20), "CSD1 = ten '*' + own call");
        CHECK(f[0].fi == YSF_FI_HEADER && f[3].fi == YSF_FI_TERM && f[0].bt == 0 && f[3].fn == 0, "header / terminator FICH");
        uint32_t room; CHECK(wx_parse_cmd(m, n, &room) == WX_CMD_CONN && room == 12345, "parse it back: connect 12345");
        CHECK(gw_accepts(f, k, &t) && t == WX_Q_CONN, "hotspot model accepts [G]'s CONNECT");
    }
    /* 2. [G] DX with no model byte: 00 5D 71 5F 03 30 + 14 spaces */
    {
        static const uint8_t want[20] = { 0x00, 0x5D, 0x71, 0x5F, 0x03, 0x30, ' ', ' ', ' ', ' ', ' ', ' ', ' ', ' ',
                                          ' ', ' ', ' ', ' ', ' ', ' ' };
        n = wx_msg(m, sizeof m, 0, 0x5D, WX_Q_DX, WX_MODEL_NONE, 0, 0);
        k = frames_of(f, m, n);
        CHECK(n == 6 && same(f[2].d2, want, 20), "[G] DX without a model byte");
        CHECK(wx_parse_cmd(m, n, 0) == WX_CMD_DX, "parse [G] DX");
        CHECK(gw_accepts(f, k, &t) && t == WX_Q_DX, "hotspot model accepts [G]'s DX");
    }
    /* 3. [R] 01 22 61 5F 2B 03 11: the same frame and sum for another kind of message */
    {
        static const uint8_t want[7] = { 0x01, 0x22, 0x61, 0x5F, 0x2B, 0x03, 0x11 };
        n = wx_msg(m, sizeof m, 1, 0x22, 0x61, 0x2B, 0, 0);
        CHECK(n == 7 && same(m, want, 7), "[R] voice-kind example");
        uint8_t padded[20]; memcpy(padded, want, 7); memset(padded + 7, 0, 13);
        CHECK(wx_find_end(padded, 20) == 7, "[R] end found with zero padding after it");
    }
    /* 4. [P] the requests as Frank would send them (model 0x20, the bodies of [R] 5.1) */
    {
        static const struct { int cmd; uint8_t seq; uint32_t arg; const char *text; int n; uint8_t want[32]; } v[] = {
            { WX_CMD_CONN, 3, 2034, 0, 17, { 0x03,0x5D,0x23,0x5F,0x20,0x30,0x32,0x30,0x33,0x34,0x20,0x20,0x20,0x20,0x20,0x03,0x9E } },
            { WX_CMD_DX,   0, 0, 0, 17,    { 0x00,0x5D,0x71,0x5F,0x20,0x20,0x20,0x20,0x20,0x20,0x20,0x20,0x20,0x20,0x20,0x03,0x90 } },
            { WX_CMD_DISC, 7, 0, 0, 17,    { 0x07,0x5D,0x2A,0x5F,0x20,0x20,0x20,0x20,0x20,0x20,0x20,0x20,0x20,0x20,0x20,0x03,0x50 } },
            { WX_CMD_ALL,  9, 1, 0, 17,    { 0x09,0x5D,0x66,0x5F,0x20,0x30,0x31,0x30,0x30,0x31,0x20,0x20,0x20,0x20,0x20,0x03,0xE0 } },
            { WX_CMD_SEARCH, 10, 1, "alabama", 28,
              { 0x0A,0x5D,0x66,0x5F,0x20,0x31,0x31,0x30,0x30,0x31,0x41,0x4C,0x41,0x42,0x41,0x4D,0x41,0x20,0x20,0x20,0x20,0x20,
                0x20,0x20,0x20,0x20,0x03,0x41 } },
        };
        for (unsigned i = 0; i < sizeof v / sizeof v[0]; i++) {
            uint8_t seq = v[i].seq; uint32_t arg;
            n = wx_cmd(m, sizeof m, &seq, v[i].cmd, WX_MODEL_FRANK, v[i].arg, v[i].text);
            CHECK(n == v[i].n && same(m, v[i].want, n) && seq == v[i].seq + 1, "[P] request %u bytes (n %d)", i, n);
            CHECK(wx_parse_cmd(m, n, &arg) == v[i].cmd && arg == v[i].arg, "[P] request %u parses back", i);
            k = frames_of(f, m, n);
            CHECK(gw_accepts(f, k, &t) && t == m[2], "[P] request %u: hotspot model accepts it", i);
            CHECK(k == (n <= 20 ? 4 : 5) && f[k - 2].fn == f[k - 2].ft, "[P] request %u framing: %d frames", i, k);
        }
        uint8_t seq = 0;
        CHECK(wx_cmd(m, sizeof m, &seq, WX_CMD_CONN, 0x20, 100000, 0) < 0, "a room id over five digits is refused");
        CHECK(wx_cmd(m, sizeof m, &seq, WX_CMD_ALL, 0x20, 0, 0) < 0, "list entry 0 is refused (entries count from 1)");
        CHECK(wx_cmd(m, sizeof m, &seq, WX_CMD_SEARCH, 0x20, 1, "bad\x01") < 0, "a control character in a search is refused");
    }
    /* 5. A sum of 0x03 would be read as the end marker by a receiver that stops at the first 0x03 from the end:
     *    the hotspot model rejects it, and wx_cmd never sends one. [P]: DX, model 0x20, sequence 115 sums to 0x03. */
    {
        n = wx_msg(m, sizeof m, 115, 0x5D, WX_Q_DX, 0x20, SP20, 10);
        CHECK(m[n - 1] == 0x03, "[P] DX sequence 115 sums to 0x03");
        k = frames_of(f, m, n);
        CHECK(!gw_accepts(f, k, &t), "hotspot model rejects a message whose sum is 0x03");
        CHECK(wx_find_end(m, n) == n, "...though the full end rule still finds it");
        uint8_t seq = 115;
        n = wx_cmd(m, sizeof m, &seq, WX_CMD_DX, 0x20, 0, 0);
        k = frames_of(f, m, n);
        CHECK(m[0] == 116 && seq == 117 && m[n - 1] != 0x03 && gw_accepts(f, k, &t), "wx_cmd skips to sequence 116");
        int bad = 0;
        for (int s = 0; s < 256; s++) for (int c = WX_CMD_DX; c <= WX_CMD_DISC; c++) {
            if (c == WX_CMD_CAT) continue;
            uint8_t q = (uint8_t)s;
            n = wx_cmd(m, sizeof m, &q, c, 0x20, c == WX_CMD_CONN ? 21080u : 1u, "ROOM");
            k = frames_of(f, m, n);
            if (n < 0 || m[n - 1] == 0x03 || !gw_accepts(f, k, &t)) bad++;
        }
        CHECK(bad == 0, "every sequence number x every request is accepted by the hotspot model (%d bad)", bad);
    }
    /* 6. Framing sizes against [G]: a DX reply (129 bytes) is a header, five comm frames and a terminator; a page of
     *    rooms (1,031 bytes) is four blocks and 34 frames, and later blocks start FN 1's DCH2 with 0x00. */
    {
        n = mk_dx_reply(m, 1);
        k = frames_of(f, m, n);
        CHECK(n == 129 && k == 7 && f[1].ft == 4, "[G] DX reply: 7 frames, FT 4 (got %d, FT %d)", k, f[1].ft);
        n = mk_list_reply(m, 3, 3);
        k = frames_of(f, m, n);
        CHECK(n == 1031 && k == 34 && f[0].bt == 3, "[G] room list: 1,031 bytes, 34 frames, BT 3 (got %d, %d, BT %d)", n, k, f[0].bt);
        int zero_ok = 1;
        for (int i = 0; i < k; i++) if (f[i].fi == YSF_FI_COMM && f[i].fn == 1 && f[i].bn > 0 && f[i].d2[0] != 0x00) zero_ok = 0;
        CHECK(zero_ok, "[G] FN 1 of every later block starts with 0x00");
        CHECK(wx_blocks(260) == 1 && wx_blocks(261) == 2 && wx_blocks(519) == 2 && wx_blocks(520) == 3, "block boundaries 260 / 259");
    }
    /* 7. Over the air and back, with 6 scattered bit errors per frame (the code corrects them), for every reply */
    {
        int lens[6], kinds[6];
        for (int c = 0; c < 6; c++) {
            n = c == 0 ? mk_dx_reply(m, 1) : c == 1 ? mk_dx_reply(m, 0) : c == 2 ? mk_conn_reply(m, '3') :
                c == 3 ? mk_conn_reply(m, '2') : c == 4 ? mk_list_reply(m, 3, 3) : mk_long_dx(m);
            k = frames_of(f, m, n);
            wx_rx_reset(&x);
            int dg = -1;
            lens[c] = air_rx(f, k, 0, 6, -1, &x, &dg);
            CHECK(lens[c] == n && same(x.buf, m, n) && x.bad == 0 && dg == 0, "reply %d over the air: len %d of %d, bad %d", c, lens[c], n, x.bad);
            kinds[c] = wx_parse_reply(x.buf, lens[c] > 0 ? lens[c] : 0, &r, rooms, 20);
            switch (c) {
            case 0: CHECK(kinds[c] == WX_A_DX && r.linked == 1 && !strcmp(r.room.id, "02034") && !strcmp(r.room.name, "XX-ALABAMA LINK")
                          && !strcmp(r.node_call, "N0CALL-Y") && !strcmp(r.node_id, "45409") && r.model == 0x26, "DX reply, linked"); break;
            case 1: CHECK(kinds[c] == WX_A_DX && r.linked == 0 && r.status == '2' && r.room.id[0] == 0, "DX reply, not linked"); break;
            case 2: CHECK(kinds[c] == WX_A_CONN && r.linked == 1 && !strcmp(r.room.id, "00001") && !strcmp(r.room.name, "PARROT"), "CONNECT reply"); break;
            case 3: CHECK(kinds[c] == WX_A_CONN && r.linked == 0 && r.status == '2', "DISCONNECT reply"); break;
            case 4: CHECK(kinds[c] == WX_A_LIST && r.nrooms == 3 && r.total == 3 && r.on_page == 20 && !r.search
                          && !strcmp(rooms[1].id, "02034") && !strcmp(rooms[2].name, "US-NORTH AMERICA") && !strcmp(rooms[0].users, "003"),
                          "room list: 3 rooms of a page padded to 20 (got %d)", r.nrooms); break;
            case 5: CHECK(kinds[c] == WX_A_DX && r.long_form && r.linked == 1 && !strcmp(r.room.id, "21080")
                          && !strcmp(r.node_id, "12345") && !strcmp(r.room.name, "AMERICA-LINK"), "[R] long-form DX reply"); break;
            }
        }
        /* a request over the air: DG-ID 127, the break-out DG-ID [R] puts on a status request */
        uint8_t seq = 4;
        n = wx_cmd(m, sizeof m, &seq, WX_CMD_DX, 0x20, 0, 0);
        k = frames_of(f, m, n);
        wx_rx_reset(&x); int dg = -1;
        int got = air_rx(f, k, 127, 6, -1, &x, &dg);
        CHECK(got == n && dg == 127 && wx_parse_cmd(x.buf, got, 0) == WX_CMD_DX, "DX over the air on DG-ID 127 (parrot loopback shape)");
    }
    /* 8. Damage: a frame whose channels both fail CRC leaves a hole, and the result is "no message", never a wrong
     *    one - for every frame of a list reply that carries data. */
    {
        n = mk_list_reply(m, 3, 3);
        k = frames_of(f, m, n);
        int wrong = 0, missed = 0;
        for (int kill = 0; kill < k; kill++) {
            wx_rx_reset(&x);
            int got = air_rx(f, k, 0, 0, kill, &x, 0);
            int data = f[kill].fi == YSF_FI_COMM && f[kill].fn > 0;
            if (data) { if (got > 0) wrong++; }
            else if (got != n) missed++;
        }
        CHECK(wrong == 0, "a damaged data frame never yields a message (%d did)", wrong);
        CHECK(missed == 0, "losing a header, terminator or FN 0 (CSD only) loses nothing (%d lost)", missed);
    }
    /* 9. Joined late (no header) and lost terminator: still complete */
    {
        n = mk_dx_reply(m, 1);
        k = frames_of(f, m, n);
        wx_rx_reset(&x);
        int got = air_rx(f + 1, k - 1, 0, 0, -1, &x, 0);
        CHECK(got == n, "no header: complete at the terminator (%d)", got);
        wx_rx_reset(&x);
        got = air_rx(f, k - 1, 0, 0, -1, &x, 0);
        CHECK(got == n && !x.active, "no terminator: complete at FN == FT of the last block (%d)", got);
        wx_rx_reset(&x);
        got = air_rx(f, 3, 0, 0, -1, &x, 0);
        CHECK(got == 0 && x.active, "a reply cut short is still pending, not reported");
    }
    /* 10. Every single-byte change to a valid reply is refused by the parser (the end rule's sum), and random bytes
     *     never parse */
    {
        n = mk_conn_reply(m, '3');
        int accepted = 0;
        for (int i = 0; i < n; i++) for (int d = 1; d < 256; d += 17) {
            uint8_t c[128]; memcpy(c, m, (size_t)n); c[i] = (uint8_t)(c[i] + d);
            if (wx_parse_reply(c, n, &r, 0, 0) && wx_find_end(c, n) == n) accepted++;
        }
        CHECK(accepted == 0, "a one-byte change is never accepted as the same message (%d were)", accepted);
        int parsed = 0;
        for (int it = 0; it < 100000; it++) {
            uint8_t c[200]; int len = 8 + (int)(rnd() % 190u);
            for (int i = 0; i < len; i++) c[i] = (uint8_t)rnd();
            if (wx_parse_reply(c, len, &r, rooms, 20)) parsed++;
        }
        CHECK(parsed == 0, "random bytes parsed as a reply %d times in 100,000", parsed);
    }

    printf("wiresx_test: %d checks, %d failed\n", checks, fails);
    return fails != 0;
}
