/* fv_pick.h - Frank Mode part B: the settings block (version 1 + extension), the required information, the transmit
 * choice of spec section 2, and the DSP -> ARM state structure. Shared by the DSP module (dsp/hook/fv_hook.c) and
 * the ARM patch (the arm/patch sources), so both decide the same way.
 *
 * Settings store (RAM copy 0xC0C00000 + offset, docs/superpowers/plans/2026-12-10-part-b-mode-select.md):
 *   v1 block   0x00FF0, 16 bytes (tools/frankcfg.py docstring)  extension 0x00FA0, 80 bytes (FVP_E_* below)
 * Modes use the DV_MODE_* numbers (franken/dv_tx.h; fv_engine.h asserts they match).
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * Header-only, no libc, byte access only (the ARM patch has no unaligned access).
 *
 * Callers: copy the 96 bytes at 0xC0C00FA0 (extension + v1) to a local snapshot and pass pointers into that
 * snapshot. Every extension reader below checks fvp_ext_ok() itself (a bad extension reads as "nothing entered"),
 * so a snapshot also keeps the check and the fields consistent while the settings are being rewritten.
 * A caller that needs several fields at once (the DSP module at key-up) checks and parses the snapshot once with
 * fvp_parse() and keeps the struct fvp_cfg; fvp_ext_dest / fvp_own_id / fvp_missing are fvp_parse wrappers.
 *
 * FVP_NOINLINE: the validators and parsers are kept out of line on every compiler, so a program holds one copy of
 * each (cl6x at -O3 --opt_for_speed=5 inlined and unrolled the 80-byte check into every reader: 6.8 KB). */
#ifndef FV_PICK_H
#define FV_PICK_H
#include <stdint.h>
/* not "inline" (GCC warns about inline + noinline); "unused" because a program uses only some of them */
#if defined(__GNUC__) || defined(__TI_COMPILER_VERSION__)
#define FVP_NOINLINE __attribute__((noinline, unused))   /* GCC / arm-none-eabi-gcc, and TI cgt 8.5 (test-compiled) */
#else
#define FVP_NOINLINE
#endif

enum { FVP_NONE = 0, FVP_DMR, FVP_P25, FVP_NXDN, FVP_YSF, FVP_M17, FVP_DSTAR };

#define FVP_SET_RAM   0xC0C00000u
#define FVP_V1_OFF    0x0FF0u
#define FVP_EXT_OFF   0x0FA0u
#define FVP_SAVE_LEN  0x60u                /* one store write covers the extension and v1: 0xFA0-0xFFF          */
#define FVP_V1_LEN    16
#define FVP_EXT_LEN   80
#define FVP_EXT_VERSION 1

#define FVP_E_VER      0
#define FVP_E_ENTERED  1
#define FVP_E_CC       2
#define FVP_E_RSV3     3
#define FVP_E_DMR_TG   4                   /* u32: bits 0-23 the id, bit 31 = private                              */
#define FVP_E_P25_ID   8                   /* u32, 0 = the DMR id                                                   */
#define FVP_E_NAC      12                  /* u16                                                                   */
#define FVP_E_P25_TG   14                  /* u16                                                                   */
#define FVP_E_NXDN_ID  16                  /* u16                                                                   */
#define FVP_E_RAN      18
#define FVP_E_NXDN_TG  19                  /* u16                                                                   */
#define FVP_E_DGID     21
#define FVP_E_CAN      22
#define FVP_E_M17_DST  23                  /* 8 characters, space padded                                            */
#define FVP_E_ROUTE_A  31                  /* UR, RPT1, RPT2 (8 each); first byte 0xFF = none saved                 */
#define FVP_E_ROUTE_B  55
#define FVP_E_CHECK    79

/* v1 bytes +12..+13: the DIGITAL TRANSMIT FREQUENCY TRIM, int16 LE, Hz (docs/TRIM.md). Bytes +12..+14 were the
 * block's remaining 0xFF reserved tail, so this needs no version bump either - and a bump is still not available,
 * because a version of 2 makes every older module turn transmit off (fvp_v1_state). A module that does not know
 * these two bytes reads the rest of the block exactly as before, and a block written before 2026-12-14 reads
 * 0xFFFF there, which FVP_TRIM_UNSET defines as "no trim".
 *   Positive = transmit HIGHER. Applied to Frank Mode key-ups only, as a DC term in the modulation (fv_tx_f32,
 *   src/fv_engine.h); FM and stock D-STAR never reach that function and are never shifted.
 * +14 stays reserved (0xFF). */
#define FVP_V1_TRIM     12
#define FVP_TRIM_MAX    1500               /* Hz, either way: the clamp the parser applies and the range
                                            * tools/frankcfg.py accepts. Our measured need is about +450 Hz
                                            * (docs/TRIM.md), so this is three times it. */
#define FVP_TRIM_UNSET  (-1)               /* 0xFFFF: never written (an older block, or frankcfg writing 0)       */

#define FVP_ENT_DMR_TG  0x01               /* entered bits (informational, fvp_ext_seal computes them)             */
#define FVP_ENT_P25_TG  0x02
#define FVP_ENT_NXDN_ID 0x04
#define FVP_ENT_NXDN_TG 0x08
#define FVP_ENT_P25_ID  0x10

#define FVP_RT_VFO     0x01                /* ARM runtime word (0xC016E020 + band): band on the VFO                 */
#define FVP_RT_PICKED  0x02                /* the band's Frank route was CHOSEN - the list's ENT or the MODE key -   */
                                           /* rather than left over on the VFO. See fvp_choose.                     */
#define FVP_RT_MISSING 0x80                /* informational: the last PTT was refused for missing information       */

#define FVP_ARM_HDR    0xC016E000u         /* ARM patch header "FVA1" (arm/patch/frank.c)                           */
#define FVP_ARM_MAGIC  0x31415646u
#define FVP_ARM_RT     0xC016E020u
#define FVP_PUB_ADDR   0xC209FF00u         /* struct fvp_pub (dsp/hook/lnk_hook.cmd FVPUB): one 128-byte DSP L2 line,  */
                                          /* below the stock segment's 0xFF tail at 0xC209FFE0 (kept unused)       */
#define FVP_PUB_MAGIC  0x31445646u         /* "FVD1"                                                                */

#define FVP_MARK "FRANK  G"

/* ------------------------------------------------------------------------------------------- helpers */
static inline uint32_t fvp_le(const uint8_t *p, int n)
{ uint32_t v = 0; while (n-- > 0) v = v << 8 | p[n]; return v; }
static inline void fvp_put(uint8_t *p, int n, uint32_t v)
{ for (int i = 0; i < n; i++) { p[i] = (uint8_t)v; v >>= 8; } }
static FVP_NOINLINE unsigned fvp_sum(const uint8_t *p, int n)
{ unsigned s = 0; for (int i = 0; i < n; i++) s += p[i]; return s & 0xFFu; }
static inline int fvp_is_mark(const char *f)
{ for (int i = 0; i < 8; i++) if (f[i] != FVP_MARK[i]) return 0; return 1; }

/* ------------------------------------------------------------------------------------------- version 1 */
/* 0: no block (rx and tx on), 1: valid, 2: magic but a bad check or a version other than 1 (rx on, tx off) */
static FVP_NOINLINE int fvp_v1_state(const uint8_t *b)
{
    if (b[0] != 'F' || b[1] != 'V') return 0;
    if (fvp_sum(b, 16) || b[2] != 1) return 2;
    return 1;
}
static inline int fvp_v1_rx(const uint8_t *b) { return fvp_v1_state(b) != 1 || (b[3] & 1); }
static inline int fvp_v1_tx(const uint8_t *b) { int s = fvp_v1_state(b); return s == 0 ? 1 : s == 1 ? (b[3] >> 1) & 1 : 0; }
/* QSO LOGGING, flags bit 2 (Menu 656). ON unless a valid block says otherwise, which is deliberate twice over:
 * a radio with no Frank block at all logs, and so does every block written before this bit meant anything,
 * because frankcfg writes the flags byte as 0xFF. Logging is a no-op without a card, so defaulting it on costs
 * nothing and defaulting it off would quietly lose contacts nobody knew were not being kept. */
#define FVP_V1_LOG_BIT 2
static inline int fvp_v1_log(const uint8_t *b) { int s = fvp_v1_state(b); return s == 1 ? (b[3] >> 2) & 1 : 1; }
static inline uint32_t fvp_v1_id(const uint8_t *b)
{
    if (fvp_v1_state(b) != 1) return 0;
    uint32_t id = fvp_le(b + 8, 4);
    return id > 0xFFFFFFu ? 0 : id;                 /* 0xFFFFFFFF (never set) and anything above 24 bits: none */
}
static inline int fvp_v1_slot(const uint8_t *b) { return fvp_v1_state(b) == 1 && (b[4] == 1 || b[4] == 2) ? b[4] : 2; }
/* the raw trim bytes as the module applies them: 0xFFFF (unset) and anything outside +-FVP_TRIM_MAX are not
 * trusted to a transmitter - the first reads as none, the second is clamped rather than dropped, so a value typed
 * one digit too wide still transmits in the right direction. */
static inline int fvp_trim_decode(int v)
{
    if (v == FVP_TRIM_UNSET) return 0;
    return v > FVP_TRIM_MAX ? FVP_TRIM_MAX : v < -FVP_TRIM_MAX ? -FVP_TRIM_MAX : v;
}
static inline int fvp_v1_trim(const uint8_t *b)
{
    if (fvp_v1_state(b) != 1) return 0;
    return fvp_trim_decode((int16_t)(b[FVP_V1_TRIM] | b[FVP_V1_TRIM + 1] << 8));
}
static inline void fvp_v1_seal(uint8_t *b) { b[15] = 0; b[15] = (uint8_t)(0x100u - fvp_sum(b, 16)); }
/* make the block valid before an edit: no block -> defaults with tx on; a bad block -> defaults with tx off (a bad
 * check turned transmit off, an edit must not turn it on again) */
static inline void fvp_v1_repair(uint8_t *b)
{
    int s = fvp_v1_state(b);
    if (s == 1) return;
    for (int i = 0; i < 16; i++) b[i] = 0xFF;
    b[0] = 'F'; b[1] = 'V'; b[2] = 1; b[3] = s == 0 ? 0xFF : 0xFD; b[4] = 2;
    b[6] = b[7] = 0; fvp_put(b + 8, 4, 0);
    /* +5 (rx_invert) and +12..+14 (the trim and the last reserved byte) are left at the 0xFF written above, which
     * is "unset" for both: a repair must not invent a receive polarity or a frequency trim. */
    fvp_v1_seal(b);
}

/* ------------------------------------------------------------------------------------------- extension */
static FVP_NOINLINE int fvp_ext_ok(const uint8_t *e) { return e[FVP_E_VER] == FVP_EXT_VERSION && fvp_sum(e, FVP_EXT_LEN) == 0; }
static inline void fvp_ext_seal(uint8_t *e)
{
    uint8_t b = 0;
    if (fvp_le(e + FVP_E_DMR_TG, 4) & 0xFFFFFFu) b |= FVP_ENT_DMR_TG;
    if (fvp_le(e + FVP_E_P25_TG, 2)) b |= FVP_ENT_P25_TG;
    if (fvp_le(e + FVP_E_NXDN_ID, 2)) b |= FVP_ENT_NXDN_ID;
    if (fvp_le(e + FVP_E_NXDN_TG, 2)) b |= FVP_ENT_NXDN_TG;
    if (fvp_le(e + FVP_E_P25_ID, 4)) b |= FVP_ENT_P25_ID;
    e[FVP_E_ENTERED] = b;
    e[FVP_E_CHECK] = 0;
    e[FVP_E_CHECK] = (uint8_t)(0x100u - fvp_sum(e, FVP_EXT_LEN));
}
static inline void fvp_ext_defaults(uint8_t *e)
{
    for (int i = 0; i < FVP_EXT_LEN; i++) e[i] = 0;
    e[FVP_E_VER] = FVP_EXT_VERSION; e[FVP_E_CC] = 1; e[FVP_E_RSV3] = 0xFF;
    fvp_put(e + FVP_E_NAC, 2, 0x293); e[FVP_E_RAN] = 1;
    for (int i = 0; i < 8; i++) e[FVP_E_M17_DST + i] = (uint8_t)"ALL     "[i];
    for (int i = FVP_E_ROUTE_A; i < FVP_E_CHECK; i++) e[i] = 0xFF;
    fvp_ext_seal(e);
}
/* ------------------------------------------------------------------------------------------- parsed settings */
/* the v1 block and the extension checked and parsed once, with every rule of this header applied */
struct fvp_cfg {
    int state, rx, tx, slot;     /* v1: fvp_v1_state; receive / transmit on; DMR timeslot 1 or 2 (default 2)         */
    int adj;                     /* v1 bytes 6-7: DMR transmit adjustment (48 kHz samples), 0 unless v1 is valid      */
    int tx_trim_hz;              /* v1 bytes 12-13: DIGITAL TRANSMIT FREQUENCY TRIM, Hz, positive = transmit higher.
                                  * 0 unless v1 is valid; 0xFFFF (an older block) reads as 0; clamped to
                                  * +-FVP_TRIM_MAX. Frank key-ups only - see docs/TRIM.md and fv_tx_f32.            */
    int rx_invert;               /* v1 byte 5: RECEIVE POLARITY. 0 = infer at runtime (and what an older block, whose
                                  * byte 5 is the reserved 0xFF, means); +1 normal; -1 inverted. Byte 5 was the v1
                                  * block's one spare, so this needs no version bump - and a bump was not available:
                                  * a version of 2 makes every older module turn transmit off. A module that does
                                  * not know the byte reads the rest of the block exactly as before.              */
    int ext_ok;                  /* the extension is valid; else everything below is "nothing entered" / defaults    */
    uint32_t own[4];             /* own id, index FVP_DMR..FVP_NXDN: DMR from v1; P25 from the extension, else the   */
                                 /* DMR id; NXDN from the extension only. 0 = not set (missing information)          */
    uint32_t dst[4];             /* the Frank menu's destination, index FVP_DMR..FVP_NXDN; 0 = none                  */
    int group[4];                /* ... 1 = talkgroup, 0 = private id (DMR bit 31)                                   */
    int cc, nac, ran, dgid, can; /* channel parameters; a value out of range (or no extension) gives the default     */
    char m17[9];                 /* M17 destination without the padding, NUL-terminated; "" = none                   */
};
enum { FVP_NEED_OK = 0, FVP_NEED_DMR_ID, FVP_NEED_DMR_TG, FVP_NEED_P25_ID, FVP_NEED_P25_TG, FVP_NEED_NXDN_ID,
       FVP_NEED_NXDN_TG };
enum { FVP_SRC_ROUTE = 0, FVP_SRC_HEARD };
/* v1 = NULL: no block; e = NULL: no extension */
static FVP_NOINLINE void fvp_parse(const uint8_t *v1, const uint8_t *e, struct fvp_cfg *c)
{
    uint8_t *z = (uint8_t *)c;
    uint32_t v;
    int s = v1 ? fvp_v1_state(v1) : 0, k;
    for (unsigned i = 0; i < sizeof *c; i++) z[i] = 0;
    c->state = s;
    c->rx = s != 1 || (v1[3] & 1);
    c->tx = s == 0 ? 1 : s == 1 ? (v1[3] >> 1) & 1 : 0;
    c->slot = s == 1 && (v1[4] == 1 || v1[4] == 2) ? v1[4] : 2;
    /* byte 5: 1 = normal, 2 = inverted, anything else (0xFF unset, or an older block) = infer at runtime */
    c->rx_invert = s == 1 ? (v1[5] == 1 ? 1 : v1[5] == 2 ? -1 : 0) : 0;
    if (s == 1) {
        v = fvp_le(v1 + 8, 4);
        c->own[FVP_DMR] = v > 0xFFFFFFu ? 0 : v;   /* 0xFFFFFFFF (never set) and anything above 24 bits: none */
        c->adj = (int16_t)(v1[6] | v1[7] << 8);
        c->tx_trim_hz = fvp_trim_decode((int16_t)(v1[FVP_V1_TRIM] | v1[FVP_V1_TRIM + 1] << 8));
    }
    c->own[FVP_P25] = c->own[FVP_DMR];
    c->cc = 1; c->nac = 0x293; c->ran = 1;
    if (!e || !fvp_ext_ok(e)) return;
    c->ext_ok = 1;
    v = fvp_le(e + FVP_E_DMR_TG, 4);
    if (!(v & 0x7F000000u)) { c->dst[FVP_DMR] = v & 0xFFFFFFu; c->group[FVP_DMR] = !(v >> 31); }   /* bits 24-30: none */
    c->dst[FVP_P25] = fvp_le(e + FVP_E_P25_TG, 2); c->group[FVP_P25] = 1;
    c->dst[FVP_NXDN] = fvp_le(e + FVP_E_NXDN_TG, 2); c->group[FVP_NXDN] = 1;
    v = fvp_le(e + FVP_E_P25_ID, 4);
    if (v > 0xFFFFFFu) c->own[FVP_P25] = 0;          /* over 24 bits: missing, never masked */
    else if (v) c->own[FVP_P25] = v;
    c->own[FVP_NXDN] = fvp_le(e + FVP_E_NXDN_ID, 2);
    if (e[FVP_E_CC] <= 15) c->cc = e[FVP_E_CC];
    v = fvp_le(e + FVP_E_NAC, 2); if (v <= 0xFFFu) c->nac = (int)v;
    if (e[FVP_E_RAN] <= 63) c->ran = e[FVP_E_RAN];
    if (e[FVP_E_DGID] <= 99) c->dgid = e[FVP_E_DGID];
    if (e[FVP_E_CAN] <= 15) c->can = e[FVP_E_CAN];
    for (k = 0; k < 8 && e[FVP_E_M17_DST + k] != ' ' && e[FVP_E_M17_DST + k]; k++) c->m17[k] = (char)e[FVP_E_M17_DST + k];
}
/* what mode m still needs before Frank Mode may transmit in it. src: FVP_SRC_ROUTE when a route (memory / pick)
 * gives the mode, FVP_SRC_HEARD for a reply to a call heard (the call gives the destination). route_dest: the route's
 * UR names a destination. YSF / M17 need only MY, which the radio's own DV check enforces. */
static FVP_NOINLINE int fvp_cfg_missing(const struct fvp_cfg *c, int m, int src, int route_dest)
{
    int need_tg = src == FVP_SRC_ROUTE && !route_dest && !(m >= FVP_DMR && m <= FVP_NXDN && c->dst[m]);
    switch (m) {
    case FVP_DMR:  if (!c->own[m]) return FVP_NEED_DMR_ID;  if (need_tg) return FVP_NEED_DMR_TG;  break;
    case FVP_P25:  if (!c->own[m]) return FVP_NEED_P25_ID;  if (need_tg) return FVP_NEED_P25_TG;  break;
    case FVP_NXDN: if (!c->own[m]) return FVP_NEED_NXDN_ID; if (need_tg) return FVP_NEED_NXDN_TG; break;
    }
    return FVP_NEED_OK;
}

/* the extension's destination for mode m (e = NULL: no valid extension). 1 with *dst / *group when one is set;
 * 0 leaves them unchanged. */
static FVP_NOINLINE int fvp_ext_dest(const uint8_t *e, int m, uint32_t *dst, int *group)
{
    struct fvp_cfg c;
    if (m < FVP_DMR || m > FVP_NXDN) return 0;
    fvp_parse(0, e, &c);
    if (!c.dst[m]) return 0;
    *dst = c.dst[m]; *group = c.group[m];
    return 1;
}
/* own id for mode m: DMR from v1; P25 from the extension, else the DMR id; NXDN from the extension only. 0 = not set */
static FVP_NOINLINE uint32_t fvp_own_id(const uint8_t *v1, const uint8_t *e, int m)
{
    struct fvp_cfg c;
    if (m < FVP_DMR || m > FVP_NXDN) return 0;
    fvp_parse(v1, e, &c);
    return c.own[m];
}

/* ------------------------------------------------------------------------------------------- required information */
/* fvp_cfg_missing for the settings at v1 / e */
static FVP_NOINLINE int fvp_missing(int m, int src, const uint8_t *v1, const uint8_t *e, int route_dest)
{
    struct fvp_cfg c;
    fvp_parse(v1, e, &c);
    return fvp_cfg_missing(&c, m, src, route_dest);
}
/* the status-bar text (at most 29 characters, R6) */
static inline const char *fvp_need_text(int need)
{
    switch (need) {
    case FVP_NEED_DMR_ID:  return "FRANK: set DMR ID (650)";
    case FVP_NEED_DMR_TG:  return "FRANK: set DMR TG (651)";
    case FVP_NEED_P25_ID:  return "FRANK: set P25 ID (660)";
    case FVP_NEED_P25_TG:  return "FRANK: set P25 TG (662)";
    case FVP_NEED_NXDN_ID: return "FRANK: set NXDN ID (670)";
    case FVP_NEED_NXDN_TG: return "FRANK: set NXDN TG (672)";
    }
    return "";
}
static inline const char *fvp_mode_name(int m)
{
    static const char *const n[] = { "Auto", "DMR", "P25", "NXDN", "YSF", "M17", "D-STAR" };
    return m >= 0 && m <= FVP_DSTAR ? n[m] : "";
}
/* The label the picker list shows, which is not always the mode's name. "Auto" on its own said nothing about
 * what the radio would do: it follows the last Frank call heard and otherwise hands the transmission to the
 * stock D-STAR transmitter, and a user who has heard nothing yet has no way to know that from the word "Auto".
 * The parenthesis names the fallback (owner's request, 2026-12-12). 13 characters, inside the 19 the stock row
 * getter allows. */
static inline const char *fvp_mode_label(int m) { return m == FVP_NONE ? "Auto (D-STAR)" : fvp_mode_name(m); }

/* ------------------------------------------------------------------------------------------- transmit choice */
enum { FVP_STOCK = 0, FVP_ROUTE, FVP_HEARD };
struct fvp_in {
    int route_mode;          /* the transmit header's Frank route (RPT2 = FRANK  G): its mode, 0 = none             */
    int rt;                  /* the ARM runtime byte for band A, FVP_RT_* bits; 0 when the ARM patch is absent.     */
                             /* It is the byte and not a bool per field on purpose: the DSP module's FVDDR had 29   */
                             /* bytes left when `picked` was added and a second field would not link (BUDGET.md).   */
                             /* FVP_RT_VFO is 1, so every existing `on_vfo = 1` initialiser still means exactly     */
                             /* "on the VFO, not picked".                                                           */
    int lock_mode;           /* the first Frank Mode call on this channel (fv_engine lock), 0 = none               */
    int recent_mode;         /* a call heard in the last ~10 s since the last channel change (DSTAR too), 0 = none */
};
struct fvp_out { int how, mode; };
static inline int fvp_is_frank(int m) { return m >= FVP_DMR && m <= FVP_M17; }
/* spec section 2. A mode outside DMR..M17 in route_mode / lock_mode means none; recent_mode is DMR..M17 (a call heard
 * in the last ~10 s: reply in it), DSTAR (stock transmitter) or anything else = nothing heard.
 *   route + VFO: a call heard wins (D-STAR heard: stock), else the route.   route + memory: the route always.
 *   no route (Auto): a call heard within 10 s wins over the lock (D-STAR heard: stock); else the lock; else stock.
 *
 * ...EXCEPT a route the operator just chose. The VFO rule above exists because a Frank route on a VFO is sticky:
 * it stays after the frequency moves, so an old route should not outrank a call being heard right now. A route
 * written by the destination list's ENT or by the MODE key is not that - it is the operator saying what the next
 * key-up is for - and `picked` is how the ARM says which kind it is (fv_pick_apply sets the bit, fv_chan_hook
 * clears it when the channel moves).
 *
 * Found on the air on 2026-12-17 (docs/ONAIR_20261217.md): NXDN was chosen from the list as talkgroup 10200, the
 * settings held 10200, and the radio transmitted to 65000 - the destination of an NXDN call it had heard earlier
 * in the session - because the radio was on a VFO and the heard call cleared the route. DMR, P25 and M17 were
 * exposed to exactly the same thing and passed that day only because nothing had been heard in those modes. */
static FVP_NOINLINE struct fvp_out fvp_choose(const struct fvp_in *in)
{
    struct fvp_out o = { FVP_STOCK, 0 };
    int rec = fvp_is_frank(in->recent_mode) ? in->recent_mode : 0, dstar = in->recent_mode == FVP_DSTAR;
    if (fvp_is_frank(in->route_mode)) {
        if ((in->rt & (FVP_RT_VFO | FVP_RT_PICKED)) == FVP_RT_VFO && (rec || dstar)) {
            if (rec) { o.how = FVP_HEARD; o.mode = rec; }
            return o;
        }
        o.how = FVP_ROUTE; o.mode = in->route_mode;
        return o;
    }
    if (rec) { o.how = FVP_HEARD; o.mode = rec; return o; }
    if (dstar) return o;
    if (fvp_is_frank(in->lock_mode)) { o.how = FVP_HEARD; o.mode = in->lock_mode; }
    return o;
}
/* the last call heard: its mode and t_last = the time of the LAST frame heard (not the start of the call) */
struct fvp_heard { int mode; uint32_t t_last; };
/* how long ago t was: unsigned clock difference (the clock wraps); a difference of 2^31 or more is a time a tick or
 * so AHEAD of now (another context took now first, then wrote t), which counts as 0, "just now" */
static inline uint32_t fvp_ago(uint32_t now, uint32_t t) { uint32_t d = now - t; return d >= 0x80000000u ? 0u : d; }
/* the mode heard "recently": within limit of now and after the last channel change (t_chan, valid when chan_set; a
 * call on the same tick as the change is dropped, and so is one before a change a tick ahead of now). Clears h->mode
 * once it is stale, so a later wrap of the clock cannot revive the call. Returns DMR..DSTAR or 0.
 * Call it regularly, not only at key-up (the DSP module's idle work does, on every idle call), so a stale call is cleared
 * long before the clock difference reaches 2^31; and call it in the context that writes h (the receive path), or
 * with interrupts off around both the writer's update and this call. A reader in another context can pass a copy. */
static FVP_NOINLINE int fvp_recent(struct fvp_heard *h, uint32_t t_chan, int chan_set, uint32_t now, uint32_t limit)
{
    uint32_t ago;
    if (h->mode < FVP_DMR || h->mode > FVP_DSTAR) { h->mode = 0; return 0; }
    ago = fvp_ago(now, h->t_last);
    if (ago > limit || (chan_set && fvp_ago(now, t_chan) <= ago)) { h->mode = 0; return 0; }
    return h->mode;
}
/* forget a channel change older than limit (*chan_set = 0): a call kept by fvp_recent is then after it anyway. Call it
 * with fvp_recent, so the change is forgotten before its age reaches 2^31 and would read as "ahead" (just now). */
static inline void fvp_chan_age(int *chan_set, uint32_t t_chan, uint32_t now, uint32_t limit)
{
    if (*chan_set && now - t_chan > limit && now - t_chan < 0x80000000u) *chan_set = 0;
}

/* ------------------------------------------------------------------------------------------- DSP -> ARM */
/* written by the DSP module (fv__publish) at FVP_PUB_ADDR, zero after power-on (the ARM's DSP loader copies segment
 * 2, which holds zeros there); read by the ARM patch after a D-cache invalidate. 32 bytes, one ARM cache line.
 * seq is a sequence lock: the DSP makes it odd before it writes the fields and even after. The ARM reads seq, then
 * the fields, then seq again (each after an invalidate), and retries when seq is odd or the two reads differ; after a
 * few tries it treats the structure as absent (stock PTT). */
struct fvp_pub {
    uint32_t magic;          /* FVP_PUB_MAGIC once the module runs                                                  */
    uint32_t seq;            /* odd while the DSP writes, +2 per change (see above)                                 */
    uint8_t  tx;             /* 1: Frank transmit on (v1 flag) and the full image (the 0x04 wrapper is installed)   */
    uint8_t  lock_mode, recent_mode, set_state;
    uint8_t  ext_ok, arm_rt, arm_present, rsv0;
    uint8_t  key_mode, key_how, key_need, key_frank;   /* the last key-up: mode chosen, FVP_STOCK/ROUTE/HEARD,
                                                        * FVP_NEED_*, 1 = Frank Mode took the transmission          */
    uint32_t keyups, rsv1, rsv2;
};
#ifndef __TI_COMPILER_VERSION__
_Static_assert(sizeof(struct fvp_pub) == 32, "struct fvp_pub is 32 bytes (one ARM cache line)");
#endif

/* ------------------------------------------------------------------------------------- CW receive
 * The CW tone detector's output, published the same way as fvp_pub and in the same 128-byte L2 line: fvp_pub
 * is 32 bytes of FVPUB's 0x80, so this sits in the 96 above it and one write-back carries both.
 *
 * The DSP runs the detector and NOTHING ELSE - docs/CW.md step 3 - and the ARM runs the slicer and the Morse
 * decoder on what it reads here (step 4). That split is forced: building the decoder into the module as well
 * overflowed the DSP's .const by 3,235 bytes, and the DSP is the side with 1,272 bytes free in total.
 *
 * The window powers are COPIED into this block rather than left in the module's own ring and pointed at. The
 * module's ring is ordinary cached DSP memory, so an ARM that read it directly would get whatever happened to
 * have been written back - the exact fault that made fv_stat read minutes-old values before its write-back
 * existed. Copying them here means one structure, one write-back, one cache line, and no second address.
 *
 * Each ring entry is the top 16 bits of an IEEE 754 float holding that window's power, which makes it a
 * logarithmic level with 128 counts to a factor of two - FV_CWRX_OCTAVE, what fv_cwrx_level expects, with no
 * conversion at either end. `windows` counts every window ever produced; a reader keeps its own cursor and
 * takes (windows - cursor) entries, newest at index (windows - 1) % FVC_RING. If it falls more than FVC_RING
 * behind it has lost windows and must say so rather than decode a shortened space. */
/* ------------------------------------------------------------------------------- the CW filter, ARM -> DSP
 * The detector's nine Goertzel coefficients and the pitch they are for. The ARM owns this line and the DSP
 * only reads it - the same one-writer-per-line rule fvc_pub follows in the other direction.
 *
 * Why coefficients rather than a pitch: computing them needs cosf, which costs 864 bytes on a DSP with 425
 * free, so the table lives on the ARM (src/fv_cwcoef.h, from tools/cwcoef.py) and the DSP is handed the
 * answer. `seq` is what the DSP watches, so it need not compare nine floats on every idle call to notice a
 * change that happens when somebody opens a menu. */
#define FVC_CFG_ADDR   0xC016E100u                   /* in the ARM patch's header block (arm/patch/patch.ld) */
#define FVC_CFG_MAGIC  0x31574B46u                   /* "FKW1"                                               */

struct fvc_cfg {
    uint32_t magic;          /* FVC_CFG_MAGIC once the ARM has written a filter                              */
    uint16_t pitch_hz;       /* the pitch these coefficients are for, as Menu 170 has it                      */
    uint16_t seq;            /* bumped on every change; the DSP reinstalls when it moves                      */
    uint32_t k[9];           /* raw IEEE 754 words, read as floats on the DSP                                 */
};
#ifndef __TI_COMPILER_VERSION__
_Static_assert(sizeof(struct fvc_cfg) == 44, "struct fvc_cfg is 44 bytes");
#endif

#define FVC_PUB_ADDR   (FVP_PUB_ADDR + 32u)          /* 0xC209FF20, inside FVPUB's 0x80                     */
#define FVC_PUB_MAGIC  0x31574346u                   /* "FCW1"                                              */
#define FVC_RING       32                            /* CW_TONE_RING: 32 windows = 128 ms of slack          */

struct fvc_pub {
    uint32_t magic;              /* FVC_PUB_MAGIC once the detector has run                                 */
    uint32_t seq;                /* odd while the DSP writes, +2 per change                                 */
    uint32_t windows;            /* 4 ms windows ever produced; the reader's cursor compares against it      */
    uint16_t ring_n;             /* FVC_RING, so a reader need not assume it                                 */
    uint16_t win_ms;             /* milliseconds per window (4)                                             */
    uint8_t  pitch10;            /* the pitch the coefficients are for, in tens of Hz (800 Hz -> 80)         */
    uint8_t  rsv[3];
    uint16_t ring[FVC_RING];     /* window powers, 128 counts per octave; see above for the ordering         */
};
#ifndef __TI_COMPILER_VERSION__
_Static_assert(sizeof(struct fvc_pub) == 84, "struct fvc_pub is 84 bytes");
_Static_assert(32 + sizeof(struct fvc_pub) <= 128, "fvp_pub and fvc_pub share one 128-byte line");
#endif
#endif
