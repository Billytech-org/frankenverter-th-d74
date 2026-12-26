/* fv_skycfg.h - the Sky Command settings (Menus 657-659 on the TH-D74, reserved: 697-699) in the Frank
 * extension block (design notes).
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 *
 * WHERE. The extension block (src/fv_pick.h, 80 bytes, every byte assigned) has a 24-byte slot at +55
 * (FVP_E_ROUTE_B) for the "saved D-STAR route of band B". No code writes it: fv_pick_apply is only ever called for
 * band 0 (Frank transmits on band A only), fvp_ext_defaults fills it with 0xFF and tools/frankcfg.py carries it
 * as raw bytes (`raw_routes`), so a host edit keeps whatever is there. Sky Command takes the slot:
 *
 *   +55        'S' (0x53)  the Sky marker; anything else = the defaults below (an untouched block reads Off)
 *   +56        mode        0 Off, 1 Commander (2 Transporter is reserved for phase 2)
 *   +57        tone        index into the 50-entry CTCSS table, 0..49 (88.5 Hz = 8, the default)
 *   +58..+66   Transporter call, 9 characters (SSID included), space padded
 *   +67..+78   0xFF (unused)
 *
 * The block's check byte is recomputed by fvp_ext_seal when it is saved (fv_settings_save). The DSP module checks
 * only the version and the sum and never reads +55..+78, so it is unaffected. If band B's route slot is ever used,
 * Sky Command must move first: tests/sky_test.c pins this layout.
 * Host-tested by tests/sky_test.c; used by arm/patch/fv_menu.c and arm/skycmd/fv_sky.c (FV_SKYCMD builds only). */
#ifndef FV_SKYCFG_H
#define FV_SKYCFG_H
#include <stdint.h>
#include "fv_pick.h"

#define FVS_CFG_AT     FVP_E_ROUTE_B        /* 55 */
#define FVS_CFG_MAGIC  0x53u                /* 'S' */
#define FVS_CFG_MODE   1
#define FVS_CFG_TONE   2
#define FVS_CFG_TRP    3
#define FVS_CFG_TRPLEN 9
#define FVS_CFG_LEN    24
#define FVS_TONE_DEF   8                    /* 88.5 Hz, the D72's and the TS-2000's default */
#define FVS_NTONES     50
enum { FVS_MODE_OFF = 0, FVS_MODE_CMDR = 1 };

/* the 50 CTCSS tones in tenths of a hertz, the radio's own order (chrec 2.9: 67.0 Hz at 0 .. 254.1 Hz at 49) */
static const uint16_t fvs_tones[FVS_NTONES] = {
    670, 693, 719, 744, 770, 797, 825, 854, 885, 915, 948, 974, 1000, 1035, 1072, 1109, 1148, 1188, 1230, 1273,
    1318, 1365, 1413, 1462, 1514, 1567, 1598, 1622, 1655, 1679, 1713, 1738, 1773, 1799, 1835, 1862, 1899,
    1928, 1966, 1995, 2035, 2065, 2107, 2181, 2257, 2291, 2336, 2418, 2503, 2541 };

static inline int fvs_cfg_valid(const uint8_t *e) { return e[FVS_CFG_AT] == FVS_CFG_MAGIC; }
static inline int fvs_cfg_mode(const uint8_t *e)
{
    return fvs_cfg_valid(e) && e[FVS_CFG_AT + FVS_CFG_MODE] == FVS_MODE_CMDR ? FVS_MODE_CMDR : FVS_MODE_OFF;
}
static inline int fvs_cfg_tone(const uint8_t *e)
{
    unsigned t = fvs_cfg_valid(e) ? e[FVS_CFG_AT + FVS_CFG_TONE] : FVS_TONE_DEF;
    return t < FVS_NTONES ? (int)t : FVS_TONE_DEF;
}
/* the Transporter call, NUL-terminated, trailing spaces dropped; "" when unset. out: 10 bytes */
static inline void fvs_cfg_trp(const uint8_t *e, char *out)
{
    int n = 0;
    if (fvs_cfg_valid(e))
        for (int i = 0; i < FVS_CFG_TRPLEN; i++) {
            uint8_t c = e[FVS_CFG_AT + FVS_CFG_TRP + i];
            if (c < 0x20 || c > 0x7E) break;
            out[i] = (char)c;
            if (c != ' ') n = i + 1;
        }
    out[n] = 0;
}
/* first write: the marker and the defaults, the rest of the slot 0xFF */
static inline void fvs_cfg_claim(uint8_t *e)
{
    if (fvs_cfg_valid(e)) return;
    uint8_t *s = e + FVS_CFG_AT;
    for (int i = 0; i < FVS_CFG_LEN; i++) s[i] = 0xFF;
    s[0] = FVS_CFG_MAGIC; s[FVS_CFG_MODE] = FVS_MODE_OFF; s[FVS_CFG_TONE] = FVS_TONE_DEF;
    for (int i = 0; i < FVS_CFG_TRPLEN; i++) s[FVS_CFG_TRP + i] = ' ';
}
static inline void fvs_cfg_set_mode(uint8_t *e, int m) { fvs_cfg_claim(e); e[FVS_CFG_AT + FVS_CFG_MODE] = (uint8_t)(m == FVS_MODE_CMDR); }
static inline int fvs_cfg_set_tone(uint8_t *e, int t)
{
    if (t < 0 || t >= FVS_NTONES) return 0;
    fvs_cfg_claim(e); e[FVS_CFG_AT + FVS_CFG_TONE] = (uint8_t)t; return 1;
}
/* call charset: A-Z 0-9 '-', at most 9; a NUL or a space ends it. 0 = refused (nothing written) */
static inline int fvs_cfg_set_trp(uint8_t *e, const char *c)
{
    int n = 0;
    while (n < FVS_CFG_TRPLEN && c[n] && c[n] != ' ') {
        char ch = c[n];
        if (!((ch >= 'A' && ch <= 'Z') || (ch >= '0' && ch <= '9') || ch == '-')) return 0;
        n++;
    }
    for (int i = n; i < FVS_CFG_TRPLEN && c[i]; i++) if (c[i] != ' ') return 0;
    fvs_cfg_claim(e);
    for (int i = 0; i < FVS_CFG_TRPLEN; i++) e[FVS_CFG_AT + FVS_CFG_TRP + i] = (uint8_t)(i < n ? c[i] : ' ');
    return 1;
}
/* "88.5" / "254.1": the tone as the menu shows it. out: 6 bytes */
static inline void fvs_tone_fmt(int t, char *out)
{
    unsigned v = fvs_tones[t >= 0 && t < FVS_NTONES ? t : FVS_TONE_DEF], w = v / 10u, k = 0;
    if (w >= 100) out[k++] = (char)('0' + w / 100u);
    out[k++] = (char)('0' + w / 10u % 10u); out[k++] = (char)('0' + w % 10u);
    out[k++] = '.'; out[k++] = (char)('0' + v % 10u); out[k] = 0;
}
/* "88.5", "885", "88" (a whole number matches the tone whose integer part it is, if exactly one); -1 = none */
static inline int fvs_tone_parse(const char *s)
{
    unsigned v = 0, frac = 0, dot = 0, nd = 0;
    for (int i = 0; s[i] && s[i] != ' '; i++) {
        char c = s[i];
        if (c == '.') { if (dot) return -1; dot = 1; continue; }
        if (c < '0' || c > '9') return -1;
        if (dot) { if (frac) return -1; v = v * 10u + (unsigned)(c - '0'); frac = 1; }
        else { v = v * 10u + (unsigned)(c - '0'); nd++; if (nd > 4) return -1; }
    }
    if (dot && !frac) return -1;
    if (dot) { for (int t = 0; t < FVS_NTONES; t++) if (fvs_tones[t] == v) return t; return -1; }
    for (int t = 0; t < FVS_NTONES; t++) if (fvs_tones[t] == v) return t;          /* "885" = 88.5 */
    int hit = -1;
    for (int t = 0; t < FVS_NTONES; t++) if (fvs_tones[t] / 10u == v) { if (hit >= 0) return -1; hit = t; }
    return hit;
}
#endif
