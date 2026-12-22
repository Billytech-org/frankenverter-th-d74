/* fv_fav.h - the destination picker's FAVOURITES block: the owner's own talkgroups and rooms, kept in the radio's
 * settings store and drawn above the built-in destination rows of F + [*MHz] (docs/DESTINATIONS.md section 7).
 *
 * WHERE. Store offset 0x0F00, 160 bytes (RAM 0xC0C00F00-0xC0C00F9F), directly below Frank's extension block
 * (0x0FA0) in the same 256-byte journal chunk 0x00F. Not inside the extension: that block is 80 bytes with every
 * byte assigned, and its version byte is checked by the DSP module (fvp_ext_ok), so a version bump would make
 * every DSP module read "no extension" - and the module is not part of this change. Evidence that 0x0F00-0x0F9F
 * is unused by the stock firmware is in docs/DESTINATIONS.md section 7.3: the constant-offset scan of every
 * store call (TH-D74 chapter 37, C1: nothing in 0xF00-0x1000), all 0xFF in seven Menu 800 files the owner's
 * radio wrote in 2018-2020, Menu 800 / 810 table entry 11 carries it, and tests/emu/b_destfav.py S1-S7.
 *
 * FORMAT (version 1), little endian, byte access only:
 *   +0  'F' 'A'   magic. Written LAST by a host (tools/fvfav.py), and cleared FIRST, so a write that stops half
 *                 way leaves a block that reads as no favourites at all, never as a mix of old and new.
 *   +2  1         version
 *   +3  0         reserved
 *   +4  8 entries of 19 bytes:
 *         +0      mode, FVP_DMR..FVP_M17 (1-5), or FVF_WX (6, a WIRES-X room, 2026-12-19); anything else = an
 *                 empty slot. Mode 6 needed no version bump: a reader from before it skips the entry as empty,
 *                 which is the rule this byte always had.
 *         +1..+8  destination: DMR / P25 / NXDN talkgroup or YSF DG-ID as a u32 in +1..+4 with +5..+8 zero;
 *                 M17: eight characters, space padded (the FVP_E_M17_DST format)
 *                 WIRES-X: the room id, 1..99999, as a u32 in +1..+4 (the picker's row is "*WX>21080 label")
 *         +9..+18 label, up to 10 printable ASCII characters, NUL padded (empty: the row shows the number)
 *   +156..+158    reserved (0)
 *   +159          check: the 160 bytes sum to 0 mod 256 (the same rule as the v1 and extension blocks)
 *
 * A block that fails the magic, the version or the sum gives NO favourites. An entry that fails its own checks
 * (mode, value range, M17 characters, label characters) is skipped and the rest still show: the store can hold
 * 0xFF or garbage, and neither may ever reach the screen or a route.
 *
 * Shared by the ARM patch (arm/patch/fv_picker.c) and the host tests (tests/fav_test.c, and fav_dump for the
 * drift guard against tools/fvfav.py). Not included by the DSP module.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#ifndef FV_FAV_H
#define FV_FAV_H
#include <stdint.h>
#include "fv_pick.h"

#define FVF_OFF      0x0F00u
#define FVF_LEN      160
#define FVF_VERSION  1
#define FVF_N        8                    /* favourites                                                      */
#define FVF_HDR      4
#define FVF_ENT      19                   /* bytes per entry                                                 */
#define FVF_DST      8                    /* destination bytes                                               */
#define FVF_LABEL    10                   /* label characters                                                */
#define FVF_CHECK    (FVF_LEN - 1)
#define FVF_MAGIC0   'F'
#define FVF_MAGIC1   'A'
#define FVF_DMR_MAX  0xFFFFFFu            /* a 24-bit DMR id                                                 */
#define FVF_TG16_MAX 0xFFFFu              /* P25 and NXDN talkgroups are u16                                  */
#define FVF_DGID_MAX 99                   /* YSF DG-ID                                                       */
#define FVF_WX       6                    /* mode byte of a WIRES-X room (arm/patch/fv_wx.c); NOT FVP_DSTAR    */
#define FVF_WX_MAX   99999u               /* a WIRES-X room id is five digits                                */

#if FVF_HDR + FVF_N * FVF_ENT > FVF_CHECK - 3
#error "fv_fav.h: the entries overrun the reserved bytes and the check"
#endif

struct fvf_fav {
    uint8_t  mode;                        /* FVP_DMR..FVP_M17                                                 */
    uint32_t value;                       /* talkgroup / DG-ID; 0 for M17                                     */
    char     m17[FVF_DST];                /* M17 only: eight characters, space padded                         */
    char     label[FVF_LABEL + 1];        /* NUL terminated, may be empty                                     */
};

static FVP_NOINLINE int fvf_block_ok(const uint8_t *b)
{
    return b[0] == FVF_MAGIC0 && b[1] == FVF_MAGIC1 && b[2] == FVF_VERSION && fvp_sum(b, FVF_LEN) == 0;
}

/* the characters an M17 callsign field can carry (base-40: A-Z, 0-9, '-', '/', '.') plus the padding space */
static inline int fvf_m17_char(uint8_t c)
{
    return (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '-' || c == '/' || c == '.' || c == ' ';
}

/* entry i of a block already known to be valid -> f; 1 = a favourite, 0 = an empty or unusable slot */
static FVP_NOINLINE int fvf_entry(const uint8_t *b, int i, struct fvf_fav *f)
{
    const uint8_t *e = b + FVF_HDR + i * FVF_ENT;
    const uint8_t *d = e + 1, *l = e + 1 + FVF_DST;
    int k, end = 0;

    if ((e[0] < FVP_DMR || e[0] > FVP_M17) && e[0] != FVF_WX) return 0;
    f->mode = e[0];
    f->value = 0;
    for (k = 0; k < FVF_DST; k++) f->m17[k] = ' ';
    if (e[0] == FVP_M17) {
        int any = 0;
        for (k = 0; k < FVF_DST; k++) {
            if (!fvf_m17_char(d[k])) return 0;
            if (d[k] != ' ') any = 1;
            f->m17[k] = (char)d[k];
        }
        if (!any) return 0;
    } else {
        uint32_t v = fvp_le(d, 4);
        if (d[4] | d[5] | d[6] | d[7]) return 0;
        if (e[0] == FVP_YSF ? v > FVF_DGID_MAX
                            : (v == 0 || v > (e[0] == FVP_DMR ? FVF_DMR_MAX : e[0] == FVF_WX ? FVF_WX_MAX
                                                                                    : FVF_TG16_MAX))) return 0;
        f->value = v;
    }
    for (k = 0; k < FVF_LABEL; k++) {
        if (l[k] == 0) end = 1;
        else if (end || l[k] < 0x20 || l[k] > 0x7E) return 0;      /* text after the NUL, or not printable */
        f->label[k] = end ? 0 : (char)l[k];
    }
    f->label[FVF_LABEL] = 0;
    return 1;
}

/* the whole block -> up to FVF_N favourites, in slot order with the empty slots squeezed out; returns how many */
static FVP_NOINLINE int fvf_decode(const uint8_t *b, struct fvf_fav *out)
{
    int n = 0;
    if (!fvf_block_ok(b)) return 0;
    for (int i = 0; i < FVF_N; i++)
        if (fvf_entry(b, i, &out[n])) n++;
    return n;
}

/* host side (tests, tools): write entry i and seal. The ARM never writes this block. */
static inline void fvf_put(uint8_t *b, int i, const struct fvf_fav *f)
{
    uint8_t *e = b + FVF_HDR + i * FVF_ENT;
    int k;
    e[0] = f->mode;
    for (k = 0; k < FVF_DST; k++) e[1 + k] = 0;
    if (f->mode == FVP_M17) for (k = 0; k < FVF_DST; k++) e[1 + k] = (uint8_t)f->m17[k];
    else fvp_put(e + 1, 4, f->value);
    for (k = 0; k < FVF_LABEL && f->label[k]; k++) e[1 + FVF_DST + k] = (uint8_t)f->label[k];
    for (; k < FVF_LABEL; k++) e[1 + FVF_DST + k] = 0;
}
static inline void fvf_seal(uint8_t *b)
{
    b[FVF_CHECK] = 0;
    b[FVF_CHECK] = (uint8_t)(0x100u - fvp_sum(b, FVF_LEN));
}
static inline void fvf_empty(uint8_t *b)
{
    for (int i = 0; i < FVF_LEN; i++) b[i] = 0;
    b[0] = FVF_MAGIC0; b[1] = FVF_MAGIC1; b[2] = FVF_VERSION;
    fvf_seal(b);
}

#endif
