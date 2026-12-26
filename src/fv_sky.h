/* fv_sky.h - Kenwood Sky Command II, the Commander's protocol core (design notes).
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 *
 * WHAT GOES ON THE AIR (read in the TH-D72 V1.07 firmware and seen in its emulator, 2026-12-25;
 * our notes on it): every command is an AX.25 UI frame at 1200 bps AFSK,
 * from the Commander call to the fixed destination SC2, no digipeaters, PID F0 (TNC2 default), and its info field is
 * plain Kenwood CAT text, several commands per frame (`AI0;ID;IF;FT;`), at most 50 bytes. The Transporter copies that
 * text to the HF rig's COM port at 9600 8N1 and sends the rig's answers back the same way, from the Transporter call
 * to SC2. Each end accepts only frames whose SOURCE is the other end's call. There is no authentication.
 *
 * THIS FILE is freestanding C (no libc beyond what the ARM patch's fv_libc.c gives: nothing here calls anything), so
 * the same code runs on the host (tests/sky_test.c) and, behind FV_SKYCMD, in the ARM patch. It knows nothing about
 * the radio: the caller hands it received frames and a millisecond clock, and takes the frames it wants sent.
 *
 *   fvs_ui_build / fvs_ui_parse   AX.25 UI frame without the FCS (the D74's TX and RX rings carry the frame without
 *                                 FCS; the DSP modem adds and checks it - th-d74-re/re/APRS.md 2.3/2.4). fvs_fcs is
 *                                 here for the host tools and tests.
 *   fvs_rig_*                     the rig's CAT answers -> struct fvs_rig (IF; is the 38-character TS-480/TS-2000
 *                                 answer, TS-480 PC command reference p. "IF").
 *   fvs_cmdr_*                    the Commander: start (PS; -> PS1; -> AI0;ID;IF;FT;), 5 s answer timeout with
 *                                 retries, and the key -> CAT text map of the D72 sweep (strings tagged below).
 */
#ifndef FV_SKY_H
#define FV_SKY_H
#include <stdint.h>

#define FVS_DEST       "SC2"
#define FVS_INFO_MAX   50u            /* D72: copied up to the CR, 50 bytes at most (0xD2B00)                     */
#define FVS_FRAME_MAX  (14u + 2u + FVS_INFO_MAX)
#define FVS_CALL_MAX   9u             /* D72 menus 500/501: 9 characters, SSID included                           */
#define FVS_TIMEOUT_MS 5000u          /* D72 timer 10 after the end of the transmission                          */
#define FVS_PSOFF_MS   500u           /* D72 E19 [EMU]: PS0;/PS1; then PS; as the next frame, 1.0 s start to     */
                                      /* start (the setter's ~0.5 s on air + ~0.5 s). Not the 10 s read earlier.   */

/* ------------------------------------------------------------------------------------------------ small helpers */
static inline unsigned fvs_strlen(const char *s) { unsigned n = 0; while (s[n]) n++; return n; }
static inline int fvs_upper(int c) { return (c >= 'a' && c <= 'z') ? c - 32 : c; }

/* "N0CALL-1" -> base (up to 6 chars, upper case) + SSID 0-15. 0 = not a usable call. */
static inline int fvs_call_split(const char *call, char base[7], unsigned *ssid)
{
    unsigned i = 0, n = 0, s = 0, digits = 0;
    while (call[i] == ' ') i++;
    for (; call[i] && call[i] != '-' && call[i] != ' '; i++) {
        int c = fvs_upper((unsigned char)call[i]);
        if (n >= 6 || !((c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9'))) return 0;
        base[n++] = (char)c;
    }
    if (!n) return 0;
    base[n] = 0;
    if (call[i] == '-') {
        for (i++; call[i] >= '0' && call[i] <= '9'; i++) { s = s * 10u + (unsigned)(call[i] - '0'); digits++; }
        if (!digits || digits > 2 || s > 15) return 0;
    }
    while (call[i] == ' ') i++;
    if (call[i]) return 0;
    *ssid = s;
    return 1;
}

/* The D72 refuses to start while either call is NOCALL (0xD1197); so do we, and an unusable call too. */
static inline int fvs_call_ok(const char *call)
{
    char b[7]; unsigned s;
    if (!fvs_call_split(call, b, &s)) return 0;
    const char *nc = "NOCALL";
    for (unsigned i = 0; i < 7; i++) if (b[i] != nc[i]) return 1;
    return 0;                         /* NOCALL-n too: the D72's compare is 6 bytes                               */
}

static inline int fvs_addr_put(uint8_t *p, const char *call, int last)
{
    char b[7]; unsigned s;
    if (!fvs_call_split(call, b, &s)) return 0;
    unsigned n = fvs_strlen(b);
    for (unsigned i = 0; i < 6; i++) p[i] = (uint8_t)((i < n ? b[i] : ' ') << 1);
    p[6] = (uint8_t)(0x60u | (s << 1) | (last ? 1u : 0u));
    return 1;
}

/* Address field -> "CALL" or "CALL-n"; returns 1 when the extension bit ends the address field here. */
static inline int fvs_addr_get(const uint8_t *p, char out[10])
{
    unsigned n = 0;
    for (unsigned i = 0; i < 6; i++) { char c = (char)(p[i] >> 1); if (c != ' ') out[n++] = c; }
    unsigned s = (p[6] >> 1) & 15u;
    if (s) { out[n++] = '-'; if (s >= 10) out[n++] = '1'; out[n++] = (char)('0' + s % 10u); }
    out[n] = 0;
    return p[6] & 1u;
}

static inline int fvs_call_eq(const char *a, const char *b)
{
    char ba[7], bb[7]; unsigned sa, sb;
    if (!fvs_call_split(a, ba, &sa) || !fvs_call_split(b, bb, &sb) || sa != sb) return 0;
    for (unsigned i = 0; i < 7; i++) { if (ba[i] != bb[i]) return 0; if (!ba[i]) break; }
    return 1;
}

/* ------------------------------------------------------------------------------------------------ AX.25 UI frames */
/* dest + src (no digipeaters), control 0x03 (UI, P/F 0), PID 0xF0, info. Returns the length (no FCS) or 0. */
static inline unsigned fvs_ui_build(uint8_t *out, const char *src, const char *dst, const char *info, unsigned ilen)
{
    if (ilen > FVS_INFO_MAX) return 0;
    if (!fvs_addr_put(out, dst, 0) || !fvs_addr_put(out + 7, src, 1)) return 0;
    out[6] |= 0x80u;                  /* AX.25 v2 command: C bit on the destination, as a TNC2 sends a UI frame  */
    out[14] = 0x03;
    out[15] = 0xF0;
    for (unsigned i = 0; i < ilen; i++) out[16 + i] = (uint8_t)info[i];
    return 16u + ilen;
}

struct fvs_ui { char src[10], dst[10]; const uint8_t *info; unsigned ilen; unsigned ndigi; };

/* A UI frame without FCS -> fields. Digipeaters are skipped (a Transporter path is never digipeated, but an
 * answer that was is still an answer). 0 = not a UI frame / malformed. */
static inline int fvs_ui_parse(const uint8_t *f, unsigned len, struct fvs_ui *u)
{
    if (len < 16) return 0;
    fvs_addr_get(f, u->dst);
    unsigned p = 7, end = fvs_addr_get(f + 7, u->src);
    u->ndigi = 0;
    for (p = 14; !end; p += 7) {
        if (p + 7 > len || u->ndigi >= 8) return 0;
        char d[10];
        end = fvs_addr_get(f + p, d);
        u->ndigi++;
    }
    if (p + 2 > len || (f[p] & 0xEFu) != 0x03u || f[p + 1] != 0xF0u) return 0;
    u->info = f + p + 2;
    u->ilen = len - p - 2;
    return 1;
}

/* CRC-16/X.25 (the HDLC FCS, sent low byte first); check value 0x906E for "123456789". */
static inline uint16_t fvs_fcs(const uint8_t *p, unsigned n)
{
    uint16_t c = 0xFFFF;
    while (n--) { c ^= *p++; for (int k = 0; k < 8; k++) c = (c & 1) ? (uint16_t)((c >> 1) ^ 0x8408u) : (uint16_t)(c >> 1); }
    return (uint16_t)~c;
}

/* ------------------------------------------------------------------------------------------------ the HF rig */
enum { FVS_MD_NONE = 0, FVS_MD_LSB = 1, FVS_MD_USB = 2, FVS_MD_CW = 3, FVS_MD_FM = 4, FVS_MD_AM = 5,
       FVS_MD_FSK = 6, FVS_MD_CWR = 7, FVS_MD_FSKR = 9 };

struct fvs_rig {
    uint32_t hz;            /* IF P1: the displayed (receive) frequency                                         */
    int32_t  off;           /* IF P3: RIT/XIT offset, Hz                                                        */
    uint8_t  rit, xit;      /* IF P4/P5                                                                         */
    uint16_t mem;           /* IF P6P7: memory channel (TS-2000: 0-299)                                         */
    uint8_t  tx;            /* IF P8: 1 = transmitting                                                          */
    uint8_t  mode;          /* IF P9 / MD: FVS_MD_*                                                             */
    uint8_t  vfo;           /* IF P10 / FR: 0 A, 1 B, 2 memory                                                  */
    uint8_t  split;         /* IF P12                                                                           */
    uint8_t  txvfo;         /* FT                                                                               */
    uint8_t  power;         /* PS: 0 off, 1 on, 0xFF unknown                                                    */
    uint8_t  relay;         /* MO (the Transporter's HF-audio relay): 0/1                                       */
    uint16_t id;            /* ID: 19 TS-2000, 20 TS-480 (0 = not seen)                                         */
    uint8_t  have_if;       /* an IF answer has been seen                                                       */
    uint8_t  errors;        /* "?;" answers counted                                                             */
};

static inline int fvs_num(const uint8_t *p, unsigned n, uint32_t *v)
{
    uint32_t x = 0;
    for (unsigned i = 0; i < n; i++) { if (p[i] < '0' || p[i] > '9') return 0; x = x * 10u + (uint32_t)(p[i] - '0'); }
    *v = x;
    return 1;
}

/* One answer (the text before its ';'). Returns which one it was, as its first letters packed: 'I'<<8|'F' etc.,
 * '?' for the error answer, 0 if not understood. The D72 understands MO IF FT PS MR MD RT XT ? ID (0x6FD0A). */
#define FVS_A(a, b) (((unsigned)(a) << 8) | (unsigned)(b))
static inline unsigned fvs_rig_answer(struct fvs_rig *r, const uint8_t *a, unsigned n)
{
    uint32_t v;
    if (n == 1 && a[0] == '?') { r->errors++; return '?'; }
    if (n < 2) return 0;
    unsigned k = FVS_A(a[0], a[1]);
    const uint8_t *p = a + 2; unsigned m = n - 2;
    switch (k) {
    case FVS_A('I', 'F'):
        /* IF answer, 38 characters with the ';' for all three rigs (Kenwood's PC command references, 2026-12-25):
         *   TS-480 / TS-590: P1 11 | P2 5 spaces | P3 5 (sign + 4 digits)  | P4 P5 | P6 1 + P7 2 | P8..P13 | P14 2 | P15
         *   TS-2000 (manual B62-1223 p. E-125): P1 11 | P2 4 (step) | P3 6 (sign + 5 digits, +/-99999) | then the same
         * so everything after P3 sits at the same offset; P6P7 is the TS-2000's 3-digit channel (bank digit + 2).
         * The TS-2000 page adds: during Sky Command II+ (TS-2000 to TS-2000) P2 is 5 and P3 is 5, the TS-480 form.
         * The D72 copies 34 characters (0xD2CB4: it never uses P15), so a rig that drops P15 is accepted; any other
         * length is not this layout and is refused rather than misread. */
        if (m != 34 && m != 35) return 0;
        if (!fvs_num(p, 11, &v)) return 0;
        r->hz = v;
        if ((p[15] == '+' || p[15] == '-') && fvs_num(p + 16, 5, &v))          /* TS-2000: P3 = 6 characters   */
            r->off = p[15] == '-' ? -(int32_t)v : (int32_t)v;
        else if ((p[16] == '+' || p[16] == '-' || p[16] == ' ') && fvs_num(p + 17, 4, &v))
            r->off = p[16] == '-' ? -(int32_t)v : (int32_t)v;
        else if ((p[16] == '+' || p[16] == '-' || p[16] == ' ') && p[17] >= ':' && p[17] <= 'D' && fvs_num(p + 18, 3, &v))
            /* a TS-2000 in Sky Command II+ (5-character P3) past +/-9.99 kHz: the kHz digit runs on in ASCII,
             * ':'..'D' = 10..20. The D72 undoes exactly this, and only when the rig said ID019 (0xD351D). */
            r->off = (p[16] == '-' ? -1 : 1) * (int32_t)((uint32_t)(p[17] - '0') * 1000u + v);
        r->rit = p[21] == '1';
        r->xit = p[22] == '1';
        if (fvs_num(p + 23, 3, &v)) r->mem = (uint16_t)v;          /* P6P7: TS-480 '0'+2, TS-2000 3 digits */
        else if (fvs_num(p + 24, 2, &v)) r->mem = (uint16_t)v;
        r->tx = p[26] == '1';
        if (p[27] >= '0' && p[27] <= '9') r->mode = (uint8_t)(p[27] - '0');
        if (p[28] >= '0' && p[28] <= '2') r->vfo = (uint8_t)(p[28] - '0');
        r->split = p[30] == '1';
        r->have_if = 1;
        return k;
    case FVS_A('F', 'T'): if (m == 1 && fvs_num(p, 1, &v) && v <= 2) { r->txvfo = (uint8_t)v; return k; } return 0;
    case FVS_A('F', 'R'): if (m == 1 && fvs_num(p, 1, &v) && v <= 2) { r->vfo = (uint8_t)v; return k; } return 0;
    case FVS_A('P', 'S'): if (m == 1 && (p[0] == '0' || p[0] == '1')) { r->power = (uint8_t)(p[0] - '0'); return k; } return 0;
    case FVS_A('M', 'O'): if (m == 1 && (p[0] == '0' || p[0] == '1')) { r->relay = (uint8_t)(p[0] - '0'); return k; } return 0;
    case FVS_A('M', 'D'): if (m == 1 && fvs_num(p, 1, &v)) { r->mode = (uint8_t)v; return k; } return 0;
    case FVS_A('R', 'T'): if (m == 1 && (p[0] == '0' || p[0] == '1')) { r->rit = (uint8_t)(p[0] - '0'); return k; } return 0;
    case FVS_A('X', 'T'): if (m == 1 && (p[0] == '0' || p[0] == '1')) { r->xit = (uint8_t)(p[0] - '0'); return k; } return 0;
    case FVS_A('I', 'D'): if (m == 3 && fvs_num(p, 3, &v)) { r->id = (uint16_t)v; return k; } return 0;
    case FVS_A('F', 'A'): case FVS_A('F', 'B'):
        if (m == 11 && fvs_num(p, 11, &v)) { if ((unsigned)(a[1] - 'A') == r->vfo) r->hz = v; return k; } return 0;
    default: return 0;
    }
}

/* A whole info field: answers separated by ';' (a CR or LF at the end is ignored). Returns the count understood.
 * A field with no ';' at all is ONE answer without its ';': that is what a real TH-D72 Transporter sends (its rig
 * line dispatcher 0xD30DE strips the ';' and sends one UI frame per answer, read in the TH-D72's firmware). Safe with
 * our own 50-byte split (skyrelay): every rig answer is at most 38 characters, so a chunk always holds a ';'. */
static inline unsigned fvs_rig_text(struct fvs_rig *r, const uint8_t *t, unsigned n, unsigned *seen_mask)
{
    unsigned i = 0, got = 0, semi = 0;
    for (unsigned q = 0; q < n; q++) if (t[q] == ';') semi = 1;
    while (i < n) {
        unsigned j = i;
        while (j < n && t[j] != ';' && t[j] != '\r' && t[j] != '\n') j++;
        if ((j < n && t[j] == ';') || (!semi && i == 0 && j > 0)) {
            unsigned k = fvs_rig_answer(r, t + i, j - i);
            if (k) { got++; if (seen_mask) {
                if (k == FVS_A('I', 'F')) *seen_mask |= 1u; else if (k == FVS_A('P', 'S')) *seen_mask |= 2u;
                else if (k == '?') *seen_mask |= 4u; else *seen_mask |= 8u; } }
        }
        i = j + 1;
    }
    return got;
}

/* "14.195.00" (MHz . kHz . 10 Hz), the D72's frequency line. out >= 12 bytes. */
static inline void fvs_fmt_freq(uint32_t hz, char *out)
{
    char d[11]; unsigned n = 0;
    uint32_t mhz = hz / 1000000u, khz = (hz / 1000u) % 1000u, ten = (hz / 10u) % 100u;
    if (mhz >= 100) d[n++] = (char)('0' + mhz / 100u);
    if (mhz >= 10) d[n++] = (char)('0' + (mhz / 10u) % 10u);
    d[n++] = (char)('0' + mhz % 10u);
    for (unsigned i = 0; i < n; i++) out[i] = d[i];
    out[n++] = '.'; out[n++] = (char)('0' + khz / 100u); out[n++] = (char)('0' + (khz / 10u) % 10u);
    out[n++] = (char)('0' + khz % 10u); out[n++] = '.';
    out[n++] = (char)('0' + ten / 10u); out[n++] = (char)('0' + ten % 10u); out[n] = 0;
}

static const char *fvs_mode_name(unsigned m)
{
    static const char names[10][5] = { "---", "LSB", "USB", "CW", "FM", "AM", "FSK", "CW-R", "---", "FSKR" };
    return m < 10 ? names[m] : "---";
}

/* ------------------------------------------------------------------------------------------------ the Commander */
enum { FVS_OFF = 0, FVS_PROMPT,     /* "Push [0] to start": nothing sent yet                                      */
       FVS_WAIT_PS,                 /* PS; sent, waiting for PS1;/PS0;                                            */
       FVS_WAIT_SYNC,               /* AI0;ID;IF;FT; sent, waiting for IF                                         */
       FVS_READY,                   /* synced: the screen shows the rig                                           */
       FVS_WAIT_ANS,                /* a key's command sent, waiting for its answer                               */
       FVS_RIG_OFF,                 /* PS0; heard: "Push [1] to turn on the HF radio"                             */
       FVS_PSOFF_WAIT,              /* PS0; or PS1; sent by [1] (a setter: the rig answers nothing), PS; due      */
                                    /* FVS_PSOFF_MS after its end. D72 E19 [EMU]: the same for PS0 and PS1, and    */
                                    /* after PS1 the PS1; answer brings the AI0;ID;IF;FT; sync frame               */
       FVS_LOST,                    /* every retry unanswered: "No answer - [0] to resync"                        */
       FVS_TX_INH,                  /* S2c: the radio refused FVS_REFUSE_MAX requests in a row (Menu 110 TX       */
                                    /* Inhibit On refuses silently: kw_tnc_request 0, no pop-up); [0] to retry    */
       FVS_NO_APRS };               /* S10: the TNC is not APRS 1200 (off, 9600, KISS): nothing can go out or be  */
                                    /* heard; c->tnc says which. Back to FVS_PROMPT when APRS 1200 comes back     */

/* S10: the TNC state byte (D74 0xC235DB44, measured m54: 0x5F off at boot, 4 APRS 1200 or NAVITRA 12, 5 APRS 9600,
 * 6 KISS 1200, 7 KISS 9600, anything else off). The Commander sends and hears through APRS at 1200 bps only. */
enum { FVS_TNC_OK = 0, FVS_TNC_OFF, FVS_TNC_9600, FVS_TNC_KISS };
static inline uint8_t fvs_tnc_cause(unsigned code)
{
    return code == 4 ? FVS_TNC_OK : code == 5 ? FVS_TNC_9600 : (code == 6 || code == 7) ? FVS_TNC_KISS : FVS_TNC_OFF;
}

/* S2c: consecutive refused TX requests (no key-up) after which the Commander stops asking and says so. The firmware
 * asks again 1 s after a refusal (fv_sky.c), so this is ~5 s, the answer timeout's length. */
#define FVS_REFUSE_MAX 5u

enum { FVS_K_SYNC = 0, FVS_K_PWR, FVS_K_RX, FVS_K_MODE, FVS_K_RIT, FVS_K_XIT, FVS_K_CLR, FVS_K_SPLIT,
       FVS_K_VFO, FVS_K_AB, FVS_K_UP, FVS_K_DOWN, FVS_K_DIAL_UP, FVS_K_DIAL_DN, FVS_K_FAST, FVS_K_ENTER,
       FVS_K_MV };                  /* M>V (the D72's [8])                                                        */

struct fvs_cmdr {
    char my[10], trp[10];           /* Commander call (D72 menu 500), Transporter call (501)                      */
    struct fvs_rig rig;
    uint8_t state, tries, fast, relay_want;
    uint8_t tnc;                    /* S10: FVS_TNC_* while FVS_NO_APRS                                           */
    uint32_t due;                   /* ms: when the answer timeout (or the PS0 pause) ends; 0 = no timer          */
    uint32_t sent_at;
    char out[FVS_INFO_MAX + 1];     /* the text waiting to go out ("" = nothing)                                  */
    unsigned outlen;
    char last[FVS_INFO_MAX + 1];    /* the last text sent, for a retry                                            */
    unsigned lastlen;
    uint32_t frames_tx, frames_rx, frames_foreign, retries;
};

static inline void fvs_copy(char *d, const char *s, unsigned max)
{
    unsigned i = 0;
    for (; s[i] && i + 1 < max; i++) d[i] = s[i];
    d[i] = 0;
}

static inline void fvs_queue(struct fvs_cmdr *c, const char *t, unsigned tries)
{
    unsigned n = fvs_strlen(t);
    if (n > FVS_INFO_MAX) n = FVS_INFO_MAX;
    for (unsigned i = 0; i < n; i++) c->out[i] = c->last[i] = t[i];
    c->out[n] = c->last[n] = 0;
    c->outlen = c->lastlen = n;
    c->tries = (uint8_t)tries;
    c->due = 0;
}

static inline void fvs_u11(char *d, uint32_t v) { for (int i = 10; i >= 0; i--) { d[i] = (char)('0' + v % 10u); v /= 10u; } }

/* "<pre>F<A|B><11 digits>;IF;" (D72 dial/entry: `XT0;FB00014196000;IF;`). */
static inline void fvs_freq_cmd(struct fvs_cmdr *c, uint32_t hz)
{
    char t[FVS_INFO_MAX + 1]; unsigned n = 0;
    if (c->rig.xit) { t[n++] = 'X'; t[n++] = 'T'; t[n++] = '0'; t[n++] = ';'; }   /* INFERRED, see design notes  */
    t[n++] = 'F'; t[n++] = c->rig.vfo == 1 ? 'B' : 'A';
    fvs_u11(t + n, hz); n += 11;
    t[n++] = ';'; t[n++] = 'I'; t[n++] = 'F'; t[n++] = ';'; t[n] = 0;
    fvs_queue(c, t, 1);
    c->state = FVS_WAIT_ANS;
}

/* The tuning step: SSB/CW 10 Hz, FAST 1 kHz; FM/AM 1 kHz, FAST 10 kHz (Kenwood's key table, COMMANDS.md 1). */
static inline uint32_t fvs_step(const struct fvs_cmdr *c)
{
    int fm = c->rig.mode == FVS_MD_FM || c->rig.mode == FVS_MD_AM;
    return fm ? (c->fast ? 10000u : 1000u) : (c->fast ? 1000u : 10u);
}

static inline int fvs_cmdr_init(struct fvs_cmdr *c, const char *my, const char *trp)
{
    char *p = (char *)c;
    for (unsigned i = 0; i < sizeof *c; i++) p[i] = 0;
    c->rig.power = 0xFF;
    if (!fvs_call_ok(my) || !fvs_call_ok(trp) || fvs_call_eq(my, trp)) return 0;   /* D72: error beep, stays Off */
    /* fvs_call_ok refuses NOCALL with any SSID: the D72 compares the first 6 bytes with "NOCALL" (0xD1197) */
    fvs_copy(c->my, my, sizeof c->my);
    fvs_copy(c->trp, trp, sizeof c->trp);
    c->state = FVS_PROMPT;
    return 1;
}

/* The mode key steps the rig's mode. D72 E19 sweep [EMU], seven presses from USB: USB -> CW -> FM -> AM -> LSB -> USB
 * (`MD3;MD;` `MD4;MD;` `MD5;MD;` `MD1;MD;` `MD2;MD;`). (E15's "USB -> LSB" was the 40-character IF misparse.) From FSK,
 * CW-R or FSK-R (6/7/9) the next mode was not swept: USB is INFERRED. */
static inline uint8_t fvs_next_mode(uint8_t m)
{
    switch (m) { case FVS_MD_LSB: return FVS_MD_USB; case FVS_MD_USB: return FVS_MD_CW; case FVS_MD_CW: return FVS_MD_FM;
                 case FVS_MD_FM: return FVS_MD_AM; case FVS_MD_AM: return FVS_MD_LSB; default: return FVS_MD_USB; }
}

/* The dial (K1b): n detents in one direction (the D74 reports the encoder as a count, 1..100, message 0x01602202;
 * design notes). VFO: ONE frequency command for all n detents, n steps from the frequency shown, the first
 * step landing on the step grid as the single detent does. Memory mode: one channel per report (`UP;IF;` / `DN;IF;`,
 * E17). Only when synced and idle: one command in flight at a time, as every key (detents while an answer is due are
 * dropped, the D72's rule for its keys). Outside 30 kHz - 60 MHz nothing is sent. */
static inline int fvs_cmdr_dial(struct fvs_cmdr *c, int up, unsigned n)
{
    if (c->state != FVS_READY || !c->rig.have_if) return 0;
    if (c->rig.vfo == 2) { fvs_queue(c, up ? "UP;IF;" : "DN;IF;", 1); c->state = FVS_WAIT_ANS; return 1; }
    if (n < 1u) n = 1u;
    if (n > 100u) n = 100u;
    uint32_t base = c->rig.hz, s = fvs_step(c), f = base - base % s;
    if (up) f += s * n;
    else f = (f == base ? f - s * n : f - s * (n - 1u));
    if ((int32_t)f < 30000 || f > 60000000u) return 0;
    fvs_freq_cmd(c, f);
    return 1;
}

/* A key. Returns 1 if it queued a command. hz: the [ENT] entry's frequency (FVS_K_ENTER only). */
static inline int fvs_cmdr_key(struct fvs_cmdr *c, unsigned key, uint32_t hz)
{
    char t[16];
    if (c->state == FVS_OFF) return 0;
    if (key == FVS_K_SYNC) {                      /* [0]: the start, and the resync from any state                 */
        c->rig.have_if = 0;
        fvs_queue(c, "PS;", 3);
        c->state = FVS_WAIT_PS;
        return 1;
    }
    if (key == FVS_K_PWR) {
        if (c->state == FVS_RIG_OFF) { fvs_queue(c, "PS1;", 1); c->state = FVS_PSOFF_WAIT; }
        else if (c->state == FVS_READY) { fvs_queue(c, "PS0;", 1); c->state = FVS_PSOFF_WAIT; }
        else return 0;
        return 1;
    }
    if (c->state != FVS_READY) return 0;          /* one command in flight at a time, as the D72                   */
    switch (key) {
    case FVS_K_RX:    fvs_queue(c, c->rig.relay ? "MO0;" : "MO1;", 1); break;
    case FVS_K_MODE:  t[0] = 'M'; t[1] = 'D'; t[2] = (char)('0' + fvs_next_mode(c->rig.mode)); t[3] = ';';
                      t[4] = 'M'; t[5] = 'D'; t[6] = ';'; t[7] = 0; fvs_queue(c, t, 1); break;
    case FVS_K_RIT:   fvs_queue(c, c->rig.rit ? "RT0;RT;" : "RT1;RT;", 1); break;
    case FVS_K_XIT:   fvs_queue(c, c->rig.xit ? "XT0;XT;" : "XT1;XT;", 1); break;
    case FVS_K_CLR:   fvs_queue(c, "RC;IF;", 1); break;
    case FVS_K_SPLIT:                             /* D72 E19 [EMU]: the TX VFO steps A -> B -> memory -> A          */
                      t[0] = 'F'; t[1] = 'T'; t[2] = (char)('0' + (c->rig.txvfo + 1u) % 3u); t[3] = ';';
                      t[4] = 'I'; t[5] = 'F'; t[6] = ';'; t[7] = 'F'; t[8] = 'T'; t[9] = ';'; t[10] = 0;
                      fvs_queue(c, t, 1); break;
    case FVS_K_VFO:   fvs_queue(c, c->rig.vfo == 2 ? "FR0;IF;" : "FR2;IF;", 1); break;
    case FVS_K_AB:    if (c->rig.vfo == 2) return 0;   /* D72 [A/B] (E19: FR toggles; memory mode: nothing)       */
                      fvs_queue(c, c->rig.vfo == 0 ? "FR1;IF;FT;" : "FR0;IF;FT;", 1); break;
    case FVS_K_UP: case FVS_K_DOWN:               /* memory mode with RIT/XIT off: channel +/-1 (E17), else offset  */
                      if (c->rig.vfo == 2 && !c->rig.rit && !c->rig.xit) fvs_queue(c, key == FVS_K_UP ? "UP;IF;" : "DN;IF;", 1);
                      else fvs_queue(c, key == FVS_K_UP ? "RU00010;IF;" : "RD00010;IF;", 1);
                      break;
    case FVS_K_MV: {                              /* M>V (E17): memory mode only, built from standard commands      */
        if (c->rig.vfo != 2 || !c->rig.have_if) return 0;
        char m[FVS_INFO_MAX + 1]; unsigned n = 0;
        m[n++] = 'F'; m[n++] = 'A'; fvs_u11(m + n, c->rig.hz); n += 11; m[n++] = ';';
        m[n++] = 'F'; m[n++] = 'R'; m[n++] = '0'; m[n++] = ';';
        m[n++] = 'M'; m[n++] = 'D'; m[n++] = (char)('0' + c->rig.mode % 10u); m[n++] = ';';
        m[n++] = 'I'; m[n++] = 'F'; m[n++] = ';'; m[n] = 0;
        fvs_queue(c, m, 1); break;
    }
    case FVS_K_FAST:  c->fast ^= 1; return 0;     /* local, nothing on the air                                     */
    case FVS_K_DIAL_UP: case FVS_K_DIAL_DN: return fvs_cmdr_dial(c, key == FVS_K_DIAL_UP, 1);
    case FVS_K_ENTER:
        if (c->rig.vfo == 2) {                    /* memory mode: two digits, `MC0nn;IF;` (E17); hz = the channel   */
            if (hz > 99u) return 0;
            t[0] = 'M'; t[1] = 'C'; t[2] = '0'; t[3] = (char)('0' + hz / 10u); t[4] = (char)('0' + hz % 10u);
            t[5] = ';'; t[6] = 'I'; t[7] = 'F'; t[8] = ';'; t[9] = 0;
            fvs_queue(c, t, 1); break;
        }
        if (hz < 30000u || hz > 60000000u) return 0;   /* HF and 50 MHz only (TS-2000 manual)                    */
        fvs_freq_cmd(c, hz);
        return 1;
    default: return 0;
    }
    c->state = FVS_WAIT_ANS;
    return 1;
}

/* The text to send now, if any (cleared by the call). The caller sends it as one UI frame to SC2. */
static inline unsigned fvs_cmdr_take(struct fvs_cmdr *c, char *text)
{
    unsigned n = c->outlen;
    for (unsigned i = 0; i <= n; i++) text[i] = c->out[i];
    c->outlen = 0;
    c->out[0] = 0;
    if (n) c->frames_tx++;
    return n;
}

/* The caller says when the transmission of the frame ended (the D72 arms its 5 s timer then, 0xD1BFC). */
static inline void fvs_cmdr_sent(struct fvs_cmdr *c, uint32_t now)
{
    c->sent_at = now;
    c->due = now + (c->state == FVS_PSOFF_WAIT ? FVS_PSOFF_MS : FVS_TIMEOUT_MS);
    if (!c->due) c->due = 1;
}

/* A received frame (no FCS). Returns 1 if it was the Transporter's and was used. */
static inline int fvs_cmdr_rx(struct fvs_cmdr *c, const uint8_t *f, unsigned len)
{
    struct fvs_ui u;
    if (c->state == FVS_OFF || !fvs_ui_parse(f, len, &u)) return 0;
    if (!fvs_call_eq(u.dst, FVS_DEST) || !fvs_call_eq(u.src, c->trp)) { c->frames_foreign++; return 0; }
    c->frames_rx++;
    unsigned seen = 0;
    fvs_rig_text(&c->rig, u.info, u.ilen, &seen);
    switch (c->state) {
    case FVS_WAIT_PS:
        if (seen & 2u) {
            if (c->rig.power == 1) { fvs_queue(c, "AI0;ID;IF;FT;", 3); c->state = FVS_WAIT_SYNC; }
            else { c->state = FVS_RIG_OFF; c->due = 0; }
        }
        break;
    case FVS_WAIT_SYNC:
        if (seen & 1u) { c->state = FVS_READY; c->due = 0; }
        break;
    case FVS_WAIT_ANS:
        if (seen) { c->state = FVS_READY; c->due = 0; }
        break;
    default:
        break;                      /* an unasked answer (AI is off, so a late one): the fields are still updated */
    }
    return 1;
}

/* The clock. Retries the last command when its answer is late, gives up after the tries. */
static inline void fvs_cmdr_tick(struct fvs_cmdr *c, uint32_t now)
{
    if (!c->due || (int32_t)(now - c->due) < 0) return;
    c->due = 0;
    if (c->state == FVS_PSOFF_WAIT) { fvs_queue(c, "PS;", 3); c->state = FVS_WAIT_PS; return; }
    if (c->state != FVS_WAIT_PS && c->state != FVS_WAIT_SYNC && c->state != FVS_WAIT_ANS) return;
    if (c->tries > 1) {
        c->tries--;
        for (unsigned i = 0; i <= c->lastlen; i++) c->out[i] = c->last[i];
        c->outlen = c->lastlen;
        c->retries++;
        return;
    }
    c->state = c->state == FVS_WAIT_ANS ? FVS_READY : FVS_LOST;   /* a lost key answer keeps the screen          */
}

/* S2c: the radio will not transmit (FVS_REFUSE_MAX refusals in a row): drop the frame and its retries, stop the
 * timer, show "SKY TX INH" until [0] (the resync key works from any state). */
static inline void fvs_cmdr_inhibited(struct fvs_cmdr *c)
{
    if (c->state == FVS_OFF) return;
    c->outlen = 0; c->out[0] = 0;
    c->tries = 0; c->due = 0;
    c->state = FVS_TX_INH;
}

/* S10: the TNC's cause (fvs_tnc_cause, already debounced by the caller). Not APRS 1200: drop the frame and its
 * retries and show why (FVS_NO_APRS) - never wait silently. APRS 1200 back: the prompt ([0]), nothing sent unasked.
 * Returns 1 when the state changed. */
static inline int fvs_cmdr_tnc(struct fvs_cmdr *c, uint8_t cause)
{
    if (c->state == FVS_OFF) return 0;
    if (cause != FVS_TNC_OK) {
        if (c->state == FVS_NO_APRS && c->tnc == cause) return 0;
        c->outlen = 0; c->out[0] = 0;
        c->tries = 0; c->due = 0;
        c->state = FVS_NO_APRS; c->tnc = cause;
        return 1;
    }
    if (c->state != FVS_NO_APRS) return 0;
    c->state = FVS_PROMPT; c->tnc = FVS_TNC_OK;
    return 1;
}

/* Convenience: the next frame to send, built. Returns its length (no FCS) or 0. */
static inline unsigned fvs_cmdr_frame(struct fvs_cmdr *c, uint8_t *frame)
{
    char t[FVS_INFO_MAX + 1];
    unsigned n = fvs_cmdr_take(c, t);
    return n ? fvs_ui_build(frame, c->my, FVS_DEST, t, n) : 0;
}

/* S4b: the text for band A's BIG frequency digits (design notes): the stock text-object renderer 0xC00744DC
 * draws obj+0x14 ("144.005", MHz . kHz, 7 glyphs fill the 216 px erase rect) and has shown digits and '.' only, so
 * the HF frequency goes in the same form: "14.195", "7.074" (the 10 Hz digits stay in the TNC strip's line).
 * 0 = keep the stock digits (Commander off, not synced, lost, ...). out >= FVS_BIG_CHARS + 1 bytes. */
#define FVS_BIG_CHARS 7
static inline unsigned fvs_bigfreq(const struct fvs_cmdr *c, char *out)
{
    unsigned n = 0;
    out[0] = 0;
    if ((c->state != FVS_READY && c->state != FVS_WAIT_ANS) || !c->rig.have_if) return 0;
    uint32_t mhz = (c->rig.hz / 1000000u) % 1000u, khz = (c->rig.hz / 1000u) % 1000u;
    if (mhz >= 100) out[n++] = (char)('0' + mhz / 100u);
    if (mhz >= 10) out[n++] = (char)('0' + (mhz / 10u) % 10u);
    out[n++] = (char)('0' + mhz % 10u);
    out[n++] = '.';
    out[n++] = (char)('0' + khz / 100u); out[n++] = (char)('0' + (khz / 10u) % 10u); out[n++] = (char)('0' + khz % 10u);
    out[n] = 0;
    return n;
}

/* S4: the Commander's persistent line, FVS_LINE_CHARS (11) upper-case characters for band A's TNC indicator strip
 * (arm/patch/fv_cwline.c's rectangle and font). The stock pop-up stays for transient text; this line is what is
 * on the screen between pop-ups. Synced: "<freq> <mode>", the mode cut to fit ("14.195.00 U", "7.074.00 USB");
 * VFO B, split, RIT/XIT go in the pop-up, 11 characters do not carry them. Else the link state ("SKY SYNC..").
 * out >= FVS_LINE_CHARS + 1 bytes; returns the length. */
#define FVS_LINE_CHARS 11
static inline unsigned fvs_line(const struct fvs_cmdr *c, int entering, char *out)
{
    const char *t;
    unsigned n = 0;
    switch (c->state) {
    case FVS_OFF:        out[0] = 0; return 0;
    case FVS_PROMPT:     t = "SKY [0]"; break;
    case FVS_WAIT_PS:    t = "SKY HF?"; break;
    case FVS_WAIT_SYNC:  t = "SKY SYNC.."; break;
    case FVS_RIG_OFF:    t = "SKY HF OFF"; break;
    case FVS_PSOFF_WAIT: t = "SKY HF PWR"; break;
    case FVS_LOST:       t = "SKY NO ANS"; break;
    case FVS_TX_INH:     t = "SKY TX INH"; break;
    case FVS_NO_APRS:    t = "SKY NO APRS"; break;
    default:             t = c->rig.have_if ? 0 : "SKY SYNC.."; break;
    }
    if (entering) t = "SKY ENT";
    if (!t) {
        char fq[12];
        const char *m = fvs_mode_name(c->rig.mode);
        fvs_fmt_freq(c->rig.hz, fq);
        for (t = fq; *t && n < FVS_LINE_CHARS; ) out[n++] = *t++;
        if (n + 2 <= FVS_LINE_CHARS) {
            out[n++] = ' ';
            while (*m && n < FVS_LINE_CHARS) out[n++] = *m++;
        }
        out[n] = 0;
        return n;
    }
    while (*t && n < FVS_LINE_CHARS) out[n++] = *t++;
    out[n] = 0;
    return n;
}

#endif
