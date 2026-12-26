/* sky_test.c - the Sky Command Commander core (src/fv_sky.h, design notes).
 *
 *   build/sky_test            the checks
 *   build/sky_test --script   the Commander as a line-driven process, for tests/test_skycmd.py and tools/skyrelay.py:
 *                             stdin  "key N [HZ]" | "rx HEX" | "sent MS" | "tick MS" | "show"
 *                             stdout "tx HEX" for each frame to send, "show ..." for the screen state
 *                             (argv: --script MYCALL TRPCALL)
 *
 * Every on-air string checked below is the TH-D72's, from its firmware and its emulator sweep
 * (our notes on its firmware), unless the check says INFERRED.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../src/fv_sky.h"
#include "../src/fv_skycfg.h"

static int fails, checks;
#define CHECK(c, ...) do { checks++; if (!(c)) { fails++; printf("FAIL %s:%d ", __FILE__, __LINE__); \
                           printf(__VA_ARGS__); printf("\n"); } } while (0)

static unsigned reply(uint8_t *f, const char *src, const char *text)
{
    return fvs_ui_build(f, src, "SC2", text, (unsigned)strlen(text));
}

/* the next frame's info text, "" if none */
static const char *next_text(struct fvs_cmdr *c)
{
    static char t[64];
    uint8_t f[FVS_FRAME_MAX];
    unsigned n = fvs_cmdr_frame(c, f);
    struct fvs_ui u;
    if (!n || !fvs_ui_parse(f, n, &u)) return "";
    memcpy(t, u.info, u.ilen);
    t[u.ilen] = 0;
    return t;
}

#define IF14195 "IF00014195000     +00000000002000000 ;"   /* 38: TS-480 layout, USB, VFO A, RIT/XIT off */
#define IF_STANDIN "IF00014195000     +00000000000200000000;"  /* 40: the D72 emulator stand-in before E17 (tnc.c), NOT Kenwood's */

static void t_frames(void)
{
    uint8_t f[FVS_FRAME_MAX];
    unsigned n = fvs_ui_build(f, "N0CALL", "SC2", "PS;", 3);
    static const uint8_t want[] = { 'S' << 1, 'C' << 1, '2' << 1, ' ' << 1, ' ' << 1, ' ' << 1, 0xE0,
                                    'N' << 1, '0' << 1, 'C' << 1, 'A' << 1, 'L' << 1, 'L' << 1, 0x61,
                                    0x03, 0xF0, 'P', 'S', ';' };
    CHECK(n == sizeof want && !memcmp(f, want, n), "UI frame bytes (n=%u)", n);
    n = fvs_ui_build(f, "n0call-1", "SC2", "x", 1);
    CHECK(n == 17 && f[13] == (0x61 | (1 << 1)), "SSID 1 and lower case (got %02x)", f[13]);
    n = fvs_ui_build(f, "N0CALL-15", "SC2", "x", 1);
    CHECK(n == 17 && ((f[13] >> 1) & 15) == 15, "SSID 15");
    CHECK(!fvs_ui_build(f, "N0CALL-16", "SC2", "x", 1), "SSID 16 refused");
    CHECK(!fvs_ui_build(f, "TOOLONG1", "SC2", "x", 1), "7-character call refused");
    CHECK(!fvs_ui_build(f, "N0 CALL", "SC2", "x", 1), "space inside a call refused");
    char big[60]; memset(big, 'A', sizeof big);
    CHECK(!fvs_ui_build(f, "N0CALL", "SC2", big, 51), "info over 50 bytes refused (D72 limit)");
    CHECK(fvs_ui_build(f, "N0CALL", "SC2", big, 50) == 66, "50 bytes accepted");

    struct fvs_ui u;
    n = fvs_ui_build(f, "N0CALL-1", "SC2", "PS1;", 4);
    CHECK(fvs_ui_parse(f, n, &u) && !strcmp(u.src, "N0CALL-1") && !strcmp(u.dst, "SC2") && u.ilen == 4 &&
          !memcmp(u.info, "PS1;", 4) && u.ndigi == 0, "parse own frame");
    /* the same with one digipeater inserted: still parsed, ndigi 1 */
    uint8_t g[FVS_FRAME_MAX + 7];
    memcpy(g, f, 14); g[13] &= 0xFE;
    static const uint8_t w1[] = { 'W' << 1, 'I' << 1, 'D' << 1, 'E' << 1, '1' << 1, ' ' << 1, 0x63 };
    memcpy(g + 14, w1, 7); memcpy(g + 21, f + 14, n - 14);
    CHECK(fvs_ui_parse(g, n + 7, &u) && u.ndigi == 1 && u.ilen == 4 && !strcmp(u.src, "N0CALL-1"), "parse via WIDE1-1");
    f[14] = 0x13;                                 /* UI with P/F set is still UI */
    CHECK(fvs_ui_parse(f, n, &u), "UI with P bit");
    f[14] = 0x00;                                 /* an I frame is not */
    CHECK(!fvs_ui_parse(f, n, &u), "I frame refused");
    f[14] = 0x03; f[15] = 0xCF;
    CHECK(!fvs_ui_parse(f, n, &u), "PID CF (NET/ROM) refused");
    CHECK(!fvs_ui_parse(f, 15, &u), "short frame refused");
    memset(g, 0, sizeof g);                       /* address field that never ends */
    CHECK(!fvs_ui_parse(g, 40, &u), "unterminated address refused");
    CHECK(fvs_fcs((const uint8_t *)"123456789", 9) == 0x906E, "FCS check value");
}

static void t_calls(void)
{
    CHECK(!fvs_call_ok("NOCALL"), "NOCALL refused (D72 0xD1197)");
    CHECK(!fvs_call_ok("nocall"), "nocall refused");
    CHECK(!fvs_call_ok("NOCALL-1"), "NOCALL-1 refused too (D72: 6-byte compare with NOCALL)");
    CHECK(fvs_call_ok("N0CALL"), "N0CALL ok");
    CHECK(!fvs_call_ok(""), "empty refused");
    CHECK(!fvs_call_ok("N0CALL-"), "dangling dash refused");
    CHECK(fvs_call_eq("N0CALL-0", "n0call"), "SSID 0 == none");
    CHECK(!fvs_call_eq("N0CALL-1", "N0CALL"), "SSID differs");
    struct fvs_cmdr c;
    CHECK(!fvs_cmdr_init(&c, "N0CALL", "NOCALL"), "Transporter NOCALL: no start");
    CHECK(!fvs_cmdr_init(&c, "N0CALL", "n0call-0"), "same call both ends: no start");
    CHECK(c.state == FVS_OFF, "stays off");
    CHECK(!fvs_cmdr_key(&c, FVS_K_SYNC, 0), "keys do nothing while off");
}

static void t_if(void)
{
    struct fvs_rig r; memset(&r, 0, sizeof r);
    unsigned seen = 0;
    const char *a = "IF00007074000     -01201101201101000 ;";
    CHECK(strlen(a) == 38, "test string is 38");
    CHECK(fvs_rig_text(&r, (const uint8_t *)a, 38, &seen) == 1 && (seen & 1), "IF parsed");
    CHECK(r.hz == 7074000 && r.off == -120 && r.rit == 1 && r.xit == 1 && r.mem == 12 && r.tx == 0 &&
          r.mode == 1 && r.vfo == 1 && r.split == 1, "IF fields hz=%u off=%d rit=%u xit=%u mem=%u mode=%u vfo=%u split=%u",
          r.hz, r.off, r.rit, r.xit, r.mem, r.mode, r.vfo, r.split);
    /* TS-2000 layout (manual p. E-125): P2 4, P3 6 (+/-99999), P6P7 = 3-digit channel; same 38 characters */
    memset(&r, 0, sizeof r); seen = 0;
    const char *t2 = "IF000210740000000-123451021211001000;";
    CHECK(strlen(t2) == 37 && fvs_rig_text(&r, (const uint8_t *)t2, 37, &seen) == 1, "TS-2000 IF without P15 parsed");
    memset(&r, 0, sizeof r); seen = 0;
    const char *t3 = "IF000210740000000-1234510212110010000;";
    CHECK(strlen(t3) == 38 && fvs_rig_text(&r, (const uint8_t *)t3, 38, &seen) == 1, "TS-2000 IF parsed");
    CHECK(r.hz == 21074000 && r.off == -12345 && r.rit == 1 && r.xit == 0 && r.mem == 212 && r.tx == 1 &&
          r.mode == 1 && r.vfo == 0 && r.split == 1, "TS-2000 IF fields off=%d mem=%u mode=%u vfo=%u split=%u",
          r.off, r.mem, r.mode, r.vfo, r.split);
    /* a TS-2000 in Sky Command II+ (5-character P3) past 9.99 kHz: ':'..'D' = 10..20 kHz (D72 0xD351D) */
    memset(&r, 0, sizeof r); seen = 0;
    CHECK(fvs_rig_text(&r, (const uint8_t *)"IF00014195000     -:5001000002000000 ;", 38, &seen) == 1 && r.off == -10500,
          "TS-2000 Sky overflow digit (off=%d)", r.off);
    memset(&r, 0, sizeof r); seen = 0;
    const char *b = "PS1;ID020;" IF14195 "FT0;";
    CHECK(fvs_rig_text(&r, (const uint8_t *)b, (unsigned)strlen(b), &seen) == 4, "four answers in one frame");
    CHECK(r.power == 1 && r.id == 20 && r.hz == 14195000 && r.mode == FVS_MD_USB && r.txvfo == 0, "sync fields");
    seen = 0;
    CHECK(fvs_rig_text(&r, (const uint8_t *)"?;", 2, &seen) == 1 && (seen & 4) && r.errors == 1, "rig error answer");
    seen = 0;
    CHECK(fvs_rig_text(&r, (const uint8_t *)"IF0001419;", 10, &seen) == 0 && r.hz == 14195000, "short IF ignored");
    CHECK(fvs_rig_text(&r, (const uint8_t *)"IFxx014195000     +00000000002000000 ;", 38, &seen) == 0, "junk IF");
    CHECK(fvs_rig_text(&r, (const uint8_t *)IF_STANDIN, 40, &seen) == 0 && r.hz == 14195000, "40-char stand-in IF refused");
    CHECK(fvs_rig_text(&r, (const uint8_t *)"MD3;\r", 5, NULL) == 1 && r.mode == FVS_MD_CW, "CR after the text");
    /* a real TH-D72 Transporter: one answer per frame WITHOUT its ';' (TH-D72_SKY_COMMAND.md, N1 0xD30DE) */
    CHECK(fvs_rig_text(&r, (const uint8_t *)"MD1", 3, NULL) == 1 && r.mode == FVS_MD_LSB, "D72 form: MD1 without ';'");
    seen = 0;
    CHECK(fvs_rig_text(&r, (const uint8_t *)"PS1", 3, &seen) == 1 && (seen & 2) && r.power == 1, "D72 form: PS1");
    CHECK(fvs_rig_text(&r, (const uint8_t *)"ID019", 5, NULL) == 1 && r.id == 19, "D72 form: ID019");
    memset(&r, 0, sizeof r); seen = 0;
    CHECK(fvs_rig_text(&r, (const uint8_t *)a, 37, &seen) == 1 && (seen & 1) && r.hz == 7074000 && r.off == -120,
          "D72 form: IF without ';' (37)");
    seen = 0;
    CHECK(fvs_rig_text(&r, (const uint8_t *)"?", 1, &seen) == 1 && (seen & 4), "D72 form: ?");
    CHECK(fvs_rig_text(&r, (const uint8_t *)"FT0\r", 4, NULL) == 1 && r.txvfo == 0, "D72 form: CR after the answer");
    CHECK(fvs_rig_text(&r, (const uint8_t *)"IF0001419", 9, NULL) == 0 && r.hz == 7074000, "D72 form: short IF refused");
    CHECK(fvs_rig_text(&r, (const uint8_t *)"PS1;MD3", 7, NULL) == 1 && r.mode == FVS_MD_LSB,
          "a field with a ';' keeps the strict rule (MD3 tail not taken)");
    char s[16];
    fvs_fmt_freq(14195000, s); CHECK(!strcmp(s, "14.195.00"), "freq %s", s);
    fvs_fmt_freq(7074010, s);  CHECK(!strcmp(s, "7.074.01"), "freq %s", s);
    fvs_fmt_freq(50125000, s); CHECK(!strcmp(s, "50.125.00"), "freq %s", s);
    fvs_fmt_freq(135700, s);   CHECK(!strcmp(s, "0.135.70"), "freq %s", s);
    CHECK(!strcmp(fvs_mode_name(FVS_MD_USB), "USB") && !strcmp(fvs_mode_name(42), "---"), "mode names");
}

/* start-up exactly as the D72: PS; -> PS1; -> AI0;ID;IF;FT; -> IF answer */
static void sync(struct fvs_cmdr *c, uint32_t *now)
{
    uint8_t f[FVS_FRAME_MAX];
    fvs_cmdr_key(c, FVS_K_SYNC, 0);
    CHECK(!strcmp(next_text(c), "PS;"), "start sends PS;");
    fvs_cmdr_sent(c, *now += 500);
    fvs_cmdr_rx(c, f, reply(f, "N0CALL-1", "PS1;"));
    CHECK(c->state == FVS_WAIT_SYNC, "PS1 -> wait sync (%u)", c->state);
    CHECK(!strcmp(next_text(c), "AI0;ID;IF;FT;"), "then AI0;ID;IF;FT; in one frame");
    fvs_cmdr_sent(c, *now += 700);
    fvs_cmdr_rx(c, f, reply(f, c->trp, "ID020;" IF14195 "FT0;"));
    CHECK(c->state == FVS_READY && c->rig.hz == 14195000, "synced (%u, %u)", c->state, c->rig.hz);
}

static void t_cmdr(void)
{
    struct fvs_cmdr c;
    uint8_t f[FVS_FRAME_MAX];
    uint32_t now = 1000;
    CHECK(fvs_cmdr_init(&c, "N0CALL", "N0CALL-1"), "init");
    CHECK(c.state == FVS_PROMPT && !*next_text(&c), "prompt, nothing sent before [0]");
    CHECK(!fvs_cmdr_key(&c, FVS_K_MODE, 0), "MODE before sync does nothing");
    sync(&c, &now);

    /* a frame from anyone else is not an answer (D72 source check 0xD2A6C) */
    unsigned n = reply(f, "N0TEST", "IF00007000000     +00000000002000000 ;");
    CHECK(!fvs_cmdr_rx(&c, f, n) && c.rig.hz == 14195000 && c.frames_foreign == 1, "foreign source ignored");
    n = fvs_ui_build(f, "N0CALL-1", "APRS", "IF00007000000     +00000000002000000 ;", 38);
    CHECK(!fvs_cmdr_rx(&c, f, n) && c.rig.hz == 14195000, "foreign destination ignored");

    struct { unsigned key; const char *want; const char *ans; } k[] = {
        { FVS_K_RX,    "MO1;",       "MO1;" },
        { FVS_K_MODE,  "MD3;MD;",    "MD3;" },       /* D72 E19: USB -> CW */
        { FVS_K_RIT,   "RT1;RT;",    "RT1;" },
        { FVS_K_XIT,   "XT1;XT;",    "XT1;" },
        { FVS_K_CLR,   "RC;IF;",     IF14195 },
        { FVS_K_SPLIT, "FT1;IF;FT;", "FT1;" },       /* D72 E19: FT0 -> FT1 -> FT2 -> FT0 */
        { FVS_K_SPLIT, "FT2;IF;FT;", "FT2;" },
        { FVS_K_SPLIT, "FT0;IF;FT;", "FT0;" },
        { FVS_K_UP,    "RU00010;IF;", IF14195 },
        { FVS_K_DOWN,  "RD00010;IF;", IF14195 },
    };
    for (unsigned i = 0; i < sizeof k / sizeof k[0]; i++) {
        CHECK(fvs_cmdr_key(&c, k[i].key, 0), "key %u queued", k[i].key);
        const char *t = next_text(&c);
        CHECK(!strcmp(t, k[i].want), "key %u sends '%s' (want '%s')", k[i].key, t, k[i].want);
        CHECK(!fvs_cmdr_key(&c, FVS_K_RIT, 0), "no second command while one is unanswered");
        fvs_cmdr_sent(&c, now += 600);
        fvs_cmdr_rx(&c, f, reply(f, "N0CALL-1", k[i].ans));
        CHECK(c.state == FVS_READY, "answered -> ready (%u)", c.state);
    }
    CHECK(c.rig.relay == 1 && c.rig.mode == FVS_MD_USB, "relay on; the later IF answers (USB) win over MD3");
    /* the MODE cycle, D72 E19: USB CW FM AM LSB USB */
    CHECK(fvs_next_mode(FVS_MD_USB) == FVS_MD_CW && fvs_next_mode(FVS_MD_CW) == FVS_MD_FM && fvs_next_mode(FVS_MD_FM) == FVS_MD_AM &&
          fvs_next_mode(FVS_MD_AM) == FVS_MD_LSB && fvs_next_mode(FVS_MD_LSB) == FVS_MD_USB, "MODE cycle");
    /* [A/B] toggles A/B (D72 E19 FR0 -> FR1), M>V does nothing in VFO mode (E17) */
    CHECK(fvs_cmdr_key(&c, FVS_K_AB, 0) && !strcmp(next_text(&c), "FR1;IF;FT;"), "A/B from A");
    fvs_cmdr_sent(&c, now += 600);
    fvs_cmdr_rx(&c, f, reply(f, "N0CALL-1", "IF00007100000     +00000000002100000 ;FT0;"));
    CHECK(c.rig.vfo == 1 && fvs_cmdr_key(&c, FVS_K_AB, 0) && !strcmp(next_text(&c), "FR0;IF;FT;"), "A/B from B");
    fvs_cmdr_sent(&c, now += 600);
    fvs_cmdr_rx(&c, f, reply(f, "N0CALL-1", IF14195 "FT0;"));
    CHECK(!fvs_cmdr_key(&c, FVS_K_MV, 0), "M>V in VFO mode: nothing");
    /* the IF answers above reset XIT to off (IF14195 has P5 = 0); set it again to see the dial's XT0; */
    c.rig.xit = 1; c.rig.mode = FVS_MD_USB;
    c.fast = 1;
    CHECK(fvs_cmdr_key(&c, FVS_K_DIAL_UP, 0) && !strcmp(next_text(&c), "XT0;FA00014196000;IF;"),
          "dial up 1 kHz with FS (D72: XT0;FB00014196000;IF; on VFO B)");
    fvs_cmdr_sent(&c, now += 600);
    fvs_cmdr_rx(&c, f, reply(f, "N0CALL-1", IF14195));
    CHECK(fvs_cmdr_key(&c, FVS_K_DIAL_DN, 0) && !strcmp(next_text(&c), "FA00014194000;IF;"), "dial down, XIT off");
    fvs_cmdr_sent(&c, now += 600);
    fvs_cmdr_rx(&c, f, reply(f, "N0CALL-1", IF14195));
    c.fast = 0; c.rig.hz = 14195005;
    CHECK(fvs_cmdr_key(&c, FVS_K_DIAL_DN, 0) && !strcmp(next_text(&c), "FA00014195000;IF;"),
          "dial down from an odd frequency lands on the step");
    fvs_cmdr_sent(&c, now += 600);
    fvs_cmdr_rx(&c, f, reply(f, "N0CALL-1", IF14195));
    /* K1b: the knob's report is a count of detents (1..100, message 0x01602202): one command for all of them */
    CHECK(fvs_cmdr_dial(&c, 1, 5) && !strcmp(next_text(&c), "FA00014195050;IF;"), "knob 5 detents up, 10 Hz");
    CHECK(!fvs_cmdr_dial(&c, 1, 1) && !c.outlen, "knob while an answer is due: dropped (one command in flight)");
    fvs_cmdr_sent(&c, now += 600);
    fvs_cmdr_rx(&c, f, reply(f, "N0CALL-1", IF14195));
    c.rig.hz = 14195005;
    CHECK(fvs_cmdr_dial(&c, 0, 3) && !strcmp(next_text(&c), "FA00014194980;IF;"),
          "knob 3 down from an odd frequency: the first detent lands on the step");
    fvs_cmdr_sent(&c, now += 600);
    fvs_cmdr_rx(&c, f, reply(f, "N0CALL-1", IF14195));
    CHECK(fvs_cmdr_dial(&c, 1, 250) && !strcmp(next_text(&c), "FA00014196000;IF;"), "knob count clamped to 100");
    fvs_cmdr_sent(&c, now += 600);
    fvs_cmdr_rx(&c, f, reply(f, "N0CALL-1", IF14195));
    c.rig.hz = 30000;
    CHECK(!fvs_cmdr_dial(&c, 0, 1) && !c.outlen, "knob below 30 kHz: nothing");
    c.rig.hz = 14195000;
    c.rig.vfo = 1;
    CHECK(fvs_cmdr_key(&c, FVS_K_ENTER, 7074000) && !strcmp(next_text(&c), "FB00007074000;IF;"), "entry on VFO B");
    fvs_cmdr_sent(&c, now += 600);
    fvs_cmdr_rx(&c, f, reply(f, "N0CALL-1", IF14195));
    CHECK(!fvs_cmdr_key(&c, FVS_K_ENTER, 144000000), "entry above 60 MHz refused");
    CHECK(!fvs_cmdr_key(&c, FVS_K_FAST, 0) && c.fast == 1, "FAST is local");

    /* memory mode (D72 E17): UP/DN and the dial step the channel, ENT takes two digits, M>V rebuilds the VFO */
    fvs_cmdr_rx(&c, f, reply(f, "N0CALL-1", "IF00007074000     +00000000502200000 ;"));
    CHECK(c.rig.vfo == 2 && c.rig.mem == 5 && c.rig.mode == FVS_MD_USB, "memory 05 (vfo %u mem %u)", c.rig.vfo, c.rig.mem);
    CHECK(fvs_cmdr_key(&c, FVS_K_UP, 0) && !strcmp(next_text(&c), "UP;IF;"), "memory UP");
    fvs_cmdr_sent(&c, now += 600);
    fvs_cmdr_rx(&c, f, reply(f, "N0CALL-1", "IF00007074000     +00000000502200000 ;"));
    CHECK(fvs_cmdr_key(&c, FVS_K_DIAL_DN, 0) && !strcmp(next_text(&c), "DN;IF;"), "memory dial down");
    fvs_cmdr_sent(&c, now += 600);
    fvs_cmdr_rx(&c, f, reply(f, "N0CALL-1", "IF00007074000     +00000000502200000 ;"));
    CHECK(fvs_cmdr_key(&c, FVS_K_ENTER, 5) && !strcmp(next_text(&c), "MC005;IF;"), "memory entry 05");
    fvs_cmdr_sent(&c, now += 600);
    fvs_cmdr_rx(&c, f, reply(f, "N0CALL-1", "IF00007074000     +00000000502200000 ;"));
    CHECK(!fvs_cmdr_key(&c, FVS_K_AB, 0), "A/B in memory mode: nothing");
    CHECK(fvs_cmdr_key(&c, FVS_K_MV, 0) && !strcmp(next_text(&c), "FA00007074000;FR0;MD2;IF;"), "M>V");
    fvs_cmdr_sent(&c, now += 600);
    fvs_cmdr_rx(&c, f, reply(f, "N0CALL-1", "IF00007074000     +00000000002000000 ;"));
    c.rig.rit = 1; c.rig.vfo = 2;
    CHECK(fvs_cmdr_key(&c, FVS_K_UP, 0) && !strcmp(next_text(&c), "RU00010;IF;"), "memory UP with RIT on: offset (E19)");
    fvs_cmdr_sent(&c, now += 600);
    fvs_cmdr_rx(&c, f, reply(f, "N0CALL-1", IF14195));

    /* retries: a key gets one try (D72 1 or 3), the start three */
    CHECK(fvs_cmdr_key(&c, FVS_K_CLR, 0) && !strcmp(next_text(&c), "RC;IF;"), "CLR");
    fvs_cmdr_sent(&c, now += 600);
    fvs_cmdr_tick(&c, now + FVS_TIMEOUT_MS - 1);
    CHECK(c.state == FVS_WAIT_ANS, "not yet timed out");
    fvs_cmdr_tick(&c, now + FVS_TIMEOUT_MS);
    CHECK(c.state == FVS_READY && !*next_text(&c), "key answer lost: back to ready, no retry");
    fvs_cmdr_key(&c, FVS_K_SYNC, 0);
    CHECK(!strcmp(next_text(&c), "PS;"), "resync");
    for (int i = 0; i < 2; i++) {
        fvs_cmdr_sent(&c, now += 600);
        fvs_cmdr_tick(&c, now += FVS_TIMEOUT_MS);
        CHECK(!strcmp(next_text(&c), "PS;"), "PS; retry %d", i + 1);
    }
    fvs_cmdr_sent(&c, now += 600);
    fvs_cmdr_tick(&c, now += FVS_TIMEOUT_MS);
    CHECK(c.state == FVS_LOST && !*next_text(&c) && c.retries == 2, "three tries, then lost (%u)", c.state);
    sync(&c, &now);

    /* S2c: the radio refuses every request (Menu 110 TX Inhibit On): the firmware calls fvs_cmdr_inhibited after
     * FVS_REFUSE_MAX refusals; the frame and its retries go, the timer stops, the line says so, [0] asks again */
    fvs_cmdr_key(&c, FVS_K_SYNC, 0);
    CHECK(c.state == FVS_WAIT_PS && c.outlen, "resync queued");
    fvs_cmdr_inhibited(&c);
    CHECK(c.state == FVS_TX_INH && !*next_text(&c) && c.due == 0, "inhibited: nothing queued, no timer (%u)", c.state);
    fvs_cmdr_tick(&c, now += 3 * FVS_TIMEOUT_MS);
    CHECK(c.state == FVS_TX_INH && !*next_text(&c), "inhibited: no retry on the clock");
    CHECK(!fvs_cmdr_key(&c, FVS_K_MODE, 0) && !*next_text(&c), "inhibited: other keys send nothing");
    { char l[FVS_LINE_CHARS + 1], b[FVS_BIG_CHARS + 1];
      fvs_line(&c, 0, l); CHECK(!strcmp(l, "SKY TX INH"), "inhibited line %s", l);
      CHECK(fvs_bigfreq(&c, b) == 0, "inhibited: stock digits"); }
    fvs_cmdr_key(&c, FVS_K_SYNC, 0);
    CHECK(c.state == FVS_WAIT_PS && !strcmp(next_text(&c), "PS;"), "inhibited: [0] asks again");
    sync(&c, &now);

    /* S10: the TNC state byte (m54): 4 APRS 1200 ok, 5 9600, 6/7 KISS, the boot 0x5F and the rest off */
    CHECK(fvs_tnc_cause(4) == FVS_TNC_OK && fvs_tnc_cause(5) == FVS_TNC_9600 && fvs_tnc_cause(6) == FVS_TNC_KISS
          && fvs_tnc_cause(7) == FVS_TNC_KISS && fvs_tnc_cause(0x5F) == FVS_TNC_OFF && fvs_tnc_cause(0) == FVS_TNC_OFF
          && fvs_tnc_cause(3) == FVS_TNC_OFF && fvs_tnc_cause(8) == FVS_TNC_OFF, "tnc causes");
    CHECK(!fvs_cmdr_tnc(&c, FVS_TNC_OK) && c.state == FVS_READY, "APRS on: nothing changes");
    fvs_cmdr_key(&c, FVS_K_MODE, 0);
    CHECK(c.state == FVS_WAIT_ANS && c.outlen, "a key's command queued");
    CHECK(fvs_cmdr_tnc(&c, FVS_TNC_KISS) && c.state == FVS_NO_APRS && c.tnc == FVS_TNC_KISS && !*next_text(&c)
          && c.due == 0, "KISS: no APRS, frame dropped");
    CHECK(!fvs_cmdr_tnc(&c, FVS_TNC_KISS), "same cause: no change");
    CHECK(fvs_cmdr_tnc(&c, FVS_TNC_OFF) && c.tnc == FVS_TNC_OFF, "cause changes: off");
    fvs_cmdr_tick(&c, now += 3 * FVS_TIMEOUT_MS);
    CHECK(c.state == FVS_NO_APRS && !*next_text(&c), "no APRS: no retry on the clock");
    { char l[FVS_LINE_CHARS + 1], b[FVS_BIG_CHARS + 1];
      fvs_line(&c, 0, l); CHECK(!strcmp(l, "SKY NO APRS"), "no APRS line %s", l);
      CHECK(fvs_bigfreq(&c, b) == 0, "no APRS: stock digits"); }
    CHECK(fvs_cmdr_tnc(&c, FVS_TNC_OK) && c.state == FVS_PROMPT && !*next_text(&c), "APRS back: the prompt, nothing sent");
    { struct fvs_cmdr o; memset(&o, 0, sizeof o);
      CHECK(!fvs_cmdr_tnc(&o, FVS_TNC_OFF) && o.state == FVS_OFF, "Commander off: ignored"); }
    sync(&c, &now);

    /* power: PS0; then PS; as the next frame (D72 E19: 1.0 s start to start); PS0 answer -> rig off; [1] -> PS1; */
    CHECK(fvs_cmdr_key(&c, FVS_K_PWR, 0) && !strcmp(next_text(&c), "PS0;"), "power off");
    fvs_cmdr_sent(&c, now += 600);
    fvs_cmdr_tick(&c, now + FVS_PSOFF_MS - 1);
    CHECK(!*next_text(&c), "nothing before the pause");
    fvs_cmdr_tick(&c, now + FVS_PSOFF_MS);
    CHECK(!strcmp(next_text(&c), "PS;"), "PS; after the pause");
    fvs_cmdr_sent(&c, now += FVS_PSOFF_MS + 600);
    fvs_cmdr_rx(&c, f, reply(f, "N0CALL-1", "PS0;"));
    CHECK(c.state == FVS_RIG_OFF, "rig off screen");
    CHECK(fvs_cmdr_key(&c, FVS_K_PWR, 0) && !strcmp(next_text(&c), "PS1;"), "power on");
    fvs_cmdr_sent(&c, now += 600);
    fvs_cmdr_tick(&c, now += FVS_PSOFF_MS);
    CHECK(!strcmp(next_text(&c), "PS;"), "PS1; is a setter: PS; check after the pause");
    fvs_cmdr_sent(&c, now += 600);
    fvs_cmdr_rx(&c, f, reply(f, "N0CALL-1", "PS1;"));
    CHECK(!strcmp(next_text(&c), "AI0;ID;IF;FT;"), "power on -> sync");

    /* a timer at the 32-bit wrap */
    struct fvs_cmdr w;
    fvs_cmdr_init(&w, "N0CALL", "N0CALL-1");
    fvs_cmdr_key(&w, FVS_K_SYNC, 0); next_text(&w);
    fvs_cmdr_sent(&w, 0xFFFFF000u);
    fvs_cmdr_tick(&w, 0xFFFFFF00u);
    CHECK(!*next_text(&w), "no early retry before the wrap");
    fvs_cmdr_tick(&w, 0xFFFFF000u + FVS_TIMEOUT_MS);
    CHECK(!strcmp(next_text(&w), "PS;"), "retry after the wrap");
}

/* ----------------------------------------------------------------------------------------- --script */
static int hexval(int c) { return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 :
                                  c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1; }

static void flush_tx(struct fvs_cmdr *c)
{
    uint8_t f[FVS_FRAME_MAX];
    unsigned n = fvs_cmdr_frame(c, f);
    if (!n) return;
    printf("tx ");
    for (unsigned i = 0; i < n; i++) printf("%02x", f[i]);
    printf("\n");
}

static int script(const char *my, const char *trp)
{
    struct fvs_cmdr c;
    char line[512];
    if (!fvs_cmdr_init(&c, my, trp)) { printf("error calls\n"); return 1; }
    setvbuf(stdout, NULL, _IOLBF, 0);
    while (fgets(line, sizeof line, stdin)) {
        unsigned key; unsigned long v = 0;
        if (sscanf(line, "key %u %lu", &key, &v) >= 1) fvs_cmdr_key(&c, key, (uint32_t)v);
        else if (sscanf(line, "sent %lu", &v) == 1) fvs_cmdr_sent(&c, (uint32_t)v);
        else if (sscanf(line, "tick %lu", &v) == 1) fvs_cmdr_tick(&c, (uint32_t)v);
        else if (!strncmp(line, "rx ", 3)) {
            uint8_t f[512]; unsigned n = 0;
            for (char *p = line + 3; hexval(p[0]) >= 0 && hexval(p[1]) >= 0 && n < sizeof f; p += 2)
                f[n++] = (uint8_t)(hexval(p[0]) << 4 | hexval(p[1]));
            fvs_cmdr_rx(&c, f, n);
        } else if (!strncmp(line, "show", 4)) {
            char fq[16]; fvs_fmt_freq(c.rig.hz, fq);
            printf("show state=%u freq=%s mode=%s vfo=%u rit=%u xit=%u off=%d split=%u relay=%u power=%u id=%u\n",
                   c.state, c.rig.have_if ? fq : "-", fvs_mode_name(c.rig.mode), c.rig.vfo, c.rig.rit, c.rig.xit,
                   c.rig.off, c.rig.split, c.rig.relay, c.rig.power, c.rig.id);
        } else if (!strncmp(line, "quit", 4)) break;
        flush_tx(&c);
    }
    return 0;
}

/* Menus 657-659: the settings in the extension block's band-B route slot (src/fv_skycfg.h) */
static void t_cfg(void)
{
    uint8_t e[FVP_EXT_LEN];
    char c[10], f[8];
    fvp_ext_defaults(e);
    CHECK(FVS_CFG_AT == 55 && FVS_CFG_AT + FVS_CFG_LEN == FVP_E_CHECK, "the slot is +55..+78");
    CHECK(!fvs_cfg_valid(e) && fvs_cfg_mode(e) == FVS_MODE_OFF && fvs_cfg_tone(e) == 8, "defaults: Off, 88.5");
    fvs_cfg_trp(e, c); CHECK(c[0] == 0, "no Transporter call by default");
    CHECK(fvs_cfg_set_trp(e, "N0CALL-1"), "set the call");
    fvs_cfg_trp(e, c); CHECK(!strcmp(c, "N0CALL-1"), "call back: %s", c);
    CHECK(e[55] == 'S' && fvs_cfg_mode(e) == FVS_MODE_OFF && fvs_cfg_tone(e) == 8, "claim keeps the defaults");
    CHECK(!fvs_cfg_set_trp(e, "n0call"), "lower case refused");
    CHECK(!fvs_cfg_set_trp(e, "N0 CALL"), "an inner space refused");
    fvs_cfg_trp(e, c); CHECK(!strcmp(c, "N0CALL-1"), "a refusal writes nothing");
    CHECK(fvs_cfg_set_trp(e, "N0CALL-1 "), "trailing spaces are fine");
    fvs_cfg_set_mode(e, FVS_MODE_CMDR); CHECK(fvs_cfg_mode(e) == FVS_MODE_CMDR, "Commander");
    CHECK(fvs_cfg_set_tone(e, 12) && fvs_cfg_tone(e) == 12, "tone 100.0");
    CHECK(!fvs_cfg_set_tone(e, 50) && fvs_cfg_tone(e) == 12, "tone 50 refused");
    fvp_ext_seal(e); CHECK(fvp_ext_ok(e), "the block still seals and checks");
    for (int i = FVP_E_ROUTE_A; i < FVP_E_ROUTE_B; i++) CHECK(e[i] == 0xFF, "band A's route untouched at %d", i);
    CHECK(fvs_tones[8] == 885 && fvs_tones[12] == 1000 && fvs_tones[49] == 2541, "the 50-tone table");
    fvs_tone_fmt(8, f); CHECK(!strcmp(f, "88.5"), "fmt %s", f);
    fvs_tone_fmt(49, f); CHECK(!strcmp(f, "254.1"), "fmt %s", f);
    fvs_tone_fmt(0, f); CHECK(!strcmp(f, "67.0"), "fmt %s", f);
    CHECK(fvs_tone_parse("88.5") == 8 && fvs_tone_parse("885") == 8 && fvs_tone_parse("88") == 8, "parse 88.5");
    CHECK(fvs_tone_parse("100.0") == 12 && fvs_tone_parse("100") == 12, "parse 100");
    CHECK(fvs_tone_parse("254.1") == 49 && fvs_tone_parse("150.0") == -1, "parse 254.1; 150.0 is not a tone");
    CHECK(fvs_tone_parse("88.") == -1 && fvs_tone_parse("8.8.5") == -1 && fvs_tone_parse("A") == -1, "bad input");
    for (int t = 0; t < FVS_NTONES; t++) { fvs_tone_fmt(t, f); CHECK(fvs_tone_parse(f) == t, "round trip %d %s", t, f); }
    uint8_t g[FVP_EXT_LEN]; memset(g, 0xFF, sizeof g); g[55] = 'S'; g[56] = 1; g[57] = 99;
    CHECK(fvs_cfg_tone(g) == 8, "an out-of-range stored tone reads as the default");
}

static void t_line(void)
{
    struct fvs_cmdr c; char l[FVS_LINE_CHARS + 1];
    memset(&c, 0, sizeof c);
    CHECK(fvs_line(&c, 0, l) == 0 && !l[0], "off: nothing");
    c.state = FVS_PROMPT;    fvs_line(&c, 0, l); CHECK(!strcmp(l, "SKY [0]"), "prompt %s", l);
    c.state = FVS_WAIT_SYNC; fvs_line(&c, 0, l); CHECK(!strcmp(l, "SKY SYNC.."), "sync %s", l);
    c.state = FVS_LOST;      fvs_line(&c, 0, l); CHECK(!strcmp(l, "SKY NO ANS"), "lost %s", l);
    c.state = FVS_RIG_OFF;   fvs_line(&c, 0, l); CHECK(!strcmp(l, "SKY HF OFF"), "rig off %s", l);
    c.state = FVS_READY;     fvs_line(&c, 0, l); CHECK(!strcmp(l, "SKY SYNC.."), "ready without IF %s", l);
    c.rig.have_if = 1; c.rig.hz = 14195000; c.rig.mode = FVS_MD_USB;
    fvs_line(&c, 0, l); CHECK(!strcmp(l, "14.195.00 U"), "20 m %s", l);
    c.rig.hz = 7074000;  fvs_line(&c, 0, l); CHECK(!strcmp(l, "7.074.00 US"), "40 m %s", l);
    c.rig.hz = 144390000; c.rig.mode = FVS_MD_FM; fvs_line(&c, 0, l); CHECK(!strcmp(l, "144.390.00"), "2 m %s", l);
    c.rig.hz = 3573000; c.rig.mode = FVS_MD_CW; fvs_line(&c, 0, l); CHECK(!strcmp(l, "3.573.00 CW"), "80 m %s", l);
    c.state = FVS_WAIT_ANS;  fvs_line(&c, 0, l); CHECK(!strcmp(l, "3.573.00 CW"), "a key in flight keeps the rig %s", l);
    fvs_line(&c, 1, l); CHECK(!strcmp(l, "SKY ENT"), "entry %s", l);
    for (unsigned hz = 100000; hz < 600000000u; hz = hz * 3 + 7)
        for (unsigned m = 0; m < 12; m++) { c.rig.hz = hz; c.rig.mode = (uint8_t)m;
            CHECK(fvs_line(&c, 0, l) <= FVS_LINE_CHARS && strlen(l) <= FVS_LINE_CHARS, "fits %u %u", hz, m); }
}

/* S4b: band A's big digits (stock text object, 7 glyphs max, digits and '.' seen) */
static void t_bigfreq(void)
{
    struct fvs_cmdr c; char b[FVS_BIG_CHARS + 1];
    memset(&c, 0, sizeof c);
    CHECK(fvs_bigfreq(&c, b) == 0 && !b[0], "off: stock digits");
    c.state = FVS_READY; CHECK(fvs_bigfreq(&c, b) == 0, "ready without IF: stock digits");
    c.state = FVS_WAIT_SYNC; c.rig.have_if = 1; c.rig.hz = 14195000;
    CHECK(fvs_bigfreq(&c, b) == 0, "syncing: stock digits");
    c.state = FVS_READY;  CHECK(fvs_bigfreq(&c, b) == 6 && !strcmp(b, "14.195"), "20 m %s", b);
    c.state = FVS_WAIT_ANS; CHECK(fvs_bigfreq(&c, b) == 6 && !strcmp(b, "14.195"), "key in flight %s", b);
    c.rig.hz = 7074000;   CHECK(fvs_bigfreq(&c, b) == 5 && !strcmp(b, "7.074"), "40 m %s", b);
    c.rig.hz = 144390000; CHECK(fvs_bigfreq(&c, b) == 7 && !strcmp(b, "144.390"), "2 m %s", b);
    c.rig.hz = 30000;     CHECK(fvs_bigfreq(&c, b) == 5 && !strcmp(b, "0.030"), "30 kHz %s", b);
    c.state = FVS_LOST;   CHECK(fvs_bigfreq(&c, b) == 0, "lost: stock digits");
    for (unsigned hz = 30000; hz < 1000000000u; hz = hz * 3 + 7) {
        c.state = FVS_READY; c.rig.hz = hz; unsigned n = fvs_bigfreq(&c, b);
        CHECK(n == strlen(b) && n <= FVS_BIG_CHARS, "fits %u", hz);
        for (unsigned i = 0; i < n; i++) CHECK((b[i] >= '0' && b[i] <= '9') || b[i] == '.', "charset %u %s", hz, b);
    }
}

int main(int argc, char **argv)
{
    if (argc == 4 && !strcmp(argv[1], "--script")) return script(argv[2], argv[3]);
    t_frames();
    t_calls();
    t_if();
    t_cmdr();
    t_cfg();
    t_line();
    t_bigfreq();
    printf("sky_test: %d checks, %d failed\n", checks, fails);
    return fails ? 1 : 0;
}
