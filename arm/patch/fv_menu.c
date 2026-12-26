/* fv_menu.c - the Frank menu: group 6 Digital, pages 65-69, items 650-691 (part B plan Task 8, R2).
 * The item table, the group-6 page table and the number / text / list editor maps and descriptor tables are stock
 * copies (armhook "copy") with Frank's entries appended, and every reference addrrefs.py finds is hooked (audit
 * B7/B9/B10); names come from the name hook (ids <= -16). Items 201-215 are mapped to group 6 (B13), and a saved
 * menu index is always a stock item (B14).
 *
 * Item 655 TX Freq Trim was added on 2026-12-15 (docs/TRIM.md). Like 654 it is a whole-radio setting that shares
 * the DMR page, and it is a typed field rather than a stepped number because the number editor's setter only ever
 * receives a byte - see its own comment below. Adding it moved every item index above 654 by one, in the pages,
 * both editor maps and the three constants in hooks.json; tests/test_trimmenu.py now compares those against NITEMS,
 * which nothing did before (CLAUDE.md rule 2).
 *
 * The editor contracts are Task 8 Step 1's read-out ($SP/re/MENU_EDITORS.md), which corrected the plan twice:
 * a number descriptor's setter is +0x10 and takes the value alone, already truncated to a byte by the editor
 * (+0x14 is a no-argument after-hook, left 0 here), and there is no descriptor-id bound in the text editor.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include "fv_kw.h"
#include "fv_trim.h"

#define KW_FMT_NUMBER ((const void *)0xC013015Fu)     /* items of kind 2 (stock 120, 126)                        */
#define KW_FMT_TEXT   ((const void *)0xC013016Fu)     /* items of kind 3 (R2)                                    */
#define KW_NUMFMT19   ((const void *)0xC006A2D7u)     /* number descriptor 19's value format (+0x18)             */
#define KW_ROWS_EMPTY ((const void *)0xC011EA70u)     /* an empty key table                                      */
#define KW_CS_CALL    ((const void *)0xC011F7BCu)     /* text descriptor 8's charset (call signs)                */
#define KW_KM_CALL    ((const void *)0xC011FF90u)     /* text descriptor 8's keymap                              */
#define KW_FMT_LIST   ((const void *)0xC013014Fu)     /* items of kind 0 (list editor)                           */
#define KW_OPTS_OFFON ((const uint16_t *)0xC014BEFCu) /* stock "Off" / "On" option ids (lists 1, 4, 27, ...)     */
#define NUM_ID0 27                                    /* stock number descriptors 0-26                           */
#define TXT_ID0 47                                    /* stock text descriptors 0-46                             */
#define LIST_ID0 130                                  /* stock list descriptors 0-129                            */
#define ITEM0   201                                   /* stock items 0-200                                       */
#ifndef FV_SKYCMD
#define NITEMS  16                                    /* Frank items 201-216 (bounds 0xD9 / wrap 0xD8)           */
#else
#define NITEMS  19                                    /* + Sky 657-659 (bounds 0xDC / wrap 0xDB, skycmd/hooks.json) */
#endif
#define KW_MENU_GROUP (*(volatile uint8_t *)0xC235E332u)  /* the current group index (Step 1 (p))                */
#define FV_GROUP_DIGITAL 5                            /* group 6 Digital, index 5                                */
#define FV_IDX_OFF  0x38Cu                            /* store offset of the saved menu index (B14)              */
#define FV_IDX_SAFE 0x72u                             /* Menu 600, group 6's first item                          */

void orig_name_copy(char *dst, const char *src, int n);
int  orig_grp_enter(int a0, int a1, int a2, int a3);
int  orig_menu_idx_save(unsigned off, unsigned len, const void *src);
int  orig_menu_blk_save1(unsigned off, unsigned len, const void *src);
int  orig_menu_blk_save2(unsigned off, unsigned len, const void *src);

/* ---------------------------------------------------------------- names: pages -16..-20, items -21..-35 */
static const char fv_names[21][20] = {
    "Frank DMR", "Frank P25", "Frank NXDN", "Frank YSF", "Frank M17",
    "DMR ID", "DMR Talkgroup", "DMR Color Code", "DMR Time Slot", "Frank TX", "TX Freq Trim", "QSO Log",
    "P25 ID", "P25 NAC", "P25 Talkgroup",
    "NXDN ID", "NXDN RAN", "NXDN Talkgroup",
    "YSF DG-ID",
    "M17 CAN", "M17 Destination",
};
#define FV_NAME(k) ((int16_t)(-16 - (k)))
#ifdef FV_SKYCMD
/* Sky Command (design notes): items 657-659 and the 657 option "Commander", names -37..-40 */
#define FV_SKY_NNAMES 4
static const char fv_names_sky[FV_SKY_NNAMES][20] = { "Sky Command", "Sky Transporter", "Sky Tone", "Commander" };
#endif
__attribute__((used)) void fv_name_copy_c(char *dst, const char *src, int n, int id)
{
    fv_boot_check();
    int16_t i16 = (int16_t)id;
    int k = -16 - i16;
    if (i16 <= -16 && k < 21) {
        for (int i = 0; i < 20; i++) dst[i] = fv_names[k][i];
        return;
    }
#ifdef FV_SKYCMD
    if (i16 <= -16 && k < 21 + FV_SKY_NNAMES) {
        for (int i = 0; i < 20; i++) dst[i] = fv_names_sky[k - 21][i];
        return;
    }
#endif
    orig_name_copy(dst, src, n);
}
/* hook: the 20-byte copy (BL 0xC00105DE at 0xC0000264) in the menu-name getter 0xC0000238(dst, id); r5 = id */
__attribute__((naked)) void fv_name_copy(void)
{
    __asm__ volatile("push {r4, lr}\n\tmov r3, r5\n\tbl fv_name_copy_c\n\tpop {r4, pc}\n");
}
#ifdef FV_SKYCMD
/* hook (Sky, S5b): the same 20-byte copy (BL 0xC00105DE at 0xC0003D80) in the LIST OPTION text getter
 * 0xC0003D54(dst, id), table 0xC0003D88 (40 bytes an id, entry 1 "Off"); r5 = id. 657's option FV_NAME(24) is
 * drawn through this getter, not 0xC0000238, so without it the second option was blank. */
__attribute__((naked)) void fv_optname_copy(void)
{
    __asm__ volatile("push {r4, lr}\n\tmov r3, r5\n\tbl fv_name_copy_c\n\tpop {r4, pc}\n");
}
#endif

/* ---------------------------------------------------------------- the settings edit */
static uint8_t m_v1[FVP_V1_LEN], m_e[FVP_EXT_LEN];
static void fv_edit_begin(void)                      /* every editor entry (get/set/load/save) starts here */
{
    fv_boot_check();
    fv_settings_load(m_v1, m_e);
    fvp_v1_repair(m_v1);
    if (!fvp_ext_ok(m_e)) fvp_ext_defaults(m_e);
}
void fv_pick_follow(void);                           /* fv_picker.c: the VFO's Frank pick follows the menu */
static void fv_edit_end(void) { fv_settings_save(m_v1, m_e); fv_pick_follow(); }

/* ---------------------------------------------------------------- number items (u16 editor; Step 1 (g)/(h)/(k)) */
#define NUM_ITEM(name, rd, wr)  /* set() takes the value alone, already a byte (Step 1 (k)) */              \
    uint16_t fv_num_get_##name(void) { fv_edit_begin(); return (uint16_t)(rd); }                               \
    void fv_num_set_##name(unsigned v) { fv_edit_begin(); wr; fv_edit_end(); }
NUM_ITEM(cc,   m_e[FVP_E_CC],     m_e[FVP_E_CC] = (uint8_t)(v & 15))
NUM_ITEM(ts,   fvp_v1_slot(m_v1), m_v1[4] = (uint8_t)(v == 1 ? 1 : 2))
NUM_ITEM(ran,  m_e[FVP_E_RAN],    m_e[FVP_E_RAN] = (uint8_t)(v & 63))
NUM_ITEM(dgid, m_e[FVP_E_DGID],   m_e[FVP_E_DGID] = (uint8_t)(v % 100))
NUM_ITEM(can,  m_e[FVP_E_CAN],    m_e[FVP_E_CAN] = (uint8_t)(v & 15))

/* descriptor (28 bytes, R2; stock 19 = 00 00 63 00 00 00 00 00 02 00 00 5F | get | 0 | after | fmt)
 * +0xC get(void), +0x10 set(value), +0x14 unused (0), +0x18 format; byte 0xB = 0x5F keeps the init loop away */
struct kw_numdesc { uint16_t min, max; uint32_t z4; uint8_t digits, z9, za, f5; uint16_t (*get)(void);
                    void (*set)(unsigned); const void *after; const void *fmt; };
#define ND(lo, hi, dg, n) { lo, hi, 0, dg, 0, 0, 0x5F, fv_num_get_##n, fv_num_set_##n, 0, KW_NUMFMT19 }
__attribute__((section(".rodata.fv_tab_numdesc.1"), aligned(4), used))
const struct kw_numdesc fv_numdesc_extra[5] = { ND(0, 15, 2, cc), ND(1, 2, 1, ts), ND(0, 63, 2, ran),
                                                ND(0, 99, 2, dgid), ND(0, 15, 2, can) };

/* ---------------------------------------------------------------- text items */
static void fv_put_dec(char *b, int n, uint32_t v)            /* left-aligned decimal; 0 = blank (not set)        */
{
    char t[10]; int k = 0;
    for (int i = 0; i < n; i++) b[i] = ' ';
    while (v && k < 10) { t[k++] = (char)('0' + v % 10u); v /= 10u; }
    for (int i = 0; i < k && i < n; i++) b[i] = t[k - 1 - i];
}
static uint32_t fv_get_dec(const char *b, int n, uint32_t max, int *ok)
{
    uint32_t v = 0; *ok = 1;
    for (int i = 0; i < n && b[i]; i++) {
        if (b[i] == ' ') continue;
        if (b[i] < '0' || b[i] > '9') { *ok = 0; return 0; }
        v = v * 10u + (uint32_t)(b[i] - '0');
        if (v > max) { *ok = 0; return 0; }
    }
    return v;
}
#define TEXT_DEC(name, len, max, rd, wr)                                                                       \
    void fv_txt_load_##name(char *b) { fv_edit_begin(); fv_put_dec(b, len, (rd)); b[len] = 0; }               \
    void fv_txt_save_##name(const char *b) { int ok; uint32_t v = fv_get_dec(b, len, max, &ok);                \
        if (!ok) { kw_sound(0xA); return; } fv_edit_begin(); wr; fv_edit_end(); }
TEXT_DEC(dmr_id,  8, 0xFFFFFFu, fvp_v1_id(m_v1),                          fvp_put(m_v1 + 8, 4, v))
/* 651 (lead decision Q4): a leading P = private id (bit 31), as frankcfg's P<id> */
void fv_txt_load_dmr_tg(char *b)
{
    fv_edit_begin();
    uint32_t v = fvp_le(m_e + FVP_E_DMR_TG, 4);
    int p = v && (v >> 31);
    if (p) b[0] = 'P';
    fv_put_dec(b + p, 8, v & 0xFFFFFFu);
    b[8 + p] = 0;
}
void fv_txt_save_dmr_tg(const char *b)
{
    int ok, p = b[0] == 'P';
    uint32_t v = fv_get_dec(b + p, 9 - p, 0xFFFFFFu, &ok);   /* the field is 9 wide: P + 8 digits, or 9 digits */
    if (!ok || (p && !v)) { kw_sound(0xA); return; }
    fv_edit_begin(); fvp_put(m_e + FVP_E_DMR_TG, 4, v | (p ? 0x80000000u : 0u)); fv_edit_end();
}
TEXT_DEC(p25_id,  8, 0xFFFFFFu, fvp_le(m_e + FVP_E_P25_ID, 4),            fvp_put(m_e + FVP_E_P25_ID, 4, v))
TEXT_DEC(p25_tg,  5, 0xFFFFu,   fvp_le(m_e + FVP_E_P25_TG, 2),            fvp_put(m_e + FVP_E_P25_TG, 2, v))
TEXT_DEC(nxdn_id, 5, 0xFFFFu,   fvp_le(m_e + FVP_E_NXDN_ID, 2),           fvp_put(m_e + FVP_E_NXDN_ID, 2, v))
TEXT_DEC(nxdn_tg, 5, 0xFFFFu,   fvp_le(m_e + FVP_E_NXDN_TG, 2),           fvp_put(m_e + FVP_E_NXDN_TG, 2, v))
void fv_txt_load_nac(char *b)
{
    fv_edit_begin();
    uint32_t v = fvp_le(m_e + FVP_E_NAC, 2) & 0xFFFu;
    for (int i = 0; i < 3; i++) b[i] = "0123456789ABCDEF"[(v >> (8 - 4 * i)) & 15];
    b[3] = 0;
}
void fv_txt_save_nac(const char *b)
{
    uint32_t v = 0;
    for (int i = 0; i < 3; i++) {
        int c = b[i], d = c >= '0' && c <= '9' ? c - '0' : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1;
        if (d < 0) { kw_sound(0xA); return; }
        v = v << 4 | (uint32_t)d;
    }
    fv_edit_begin(); fvp_put(m_e + FVP_E_NAC, 2, v); fv_edit_end();
}
void fv_txt_load_m17(char *b) { fv_edit_begin(); for (int i = 0; i < 8; i++) b[i] = (char)m_e[FVP_E_M17_DST + i]; b[8] = 0; }
void fv_txt_save_m17(const char *b)
{
    fv_edit_begin();
    int end = 0;
    for (int i = 0; i < 8; i++) { if (!b[i]) end = 1; m_e[FVP_E_M17_DST + i] = (uint8_t)(end ? ' ' : b[i]); }
    fv_edit_end();
}

/* 655 TX Freq Trim (v1 bytes +12..+13, docs/TRIM.md). A TYPED signed field, not a stepped number: the number
 * editor's commit path truncates the value to a byte before it reaches the setter ($SP/re/MENU_EDITORS.md section
 * 2, measured - every stock descriptor whose max exceeds 255 has no setter at all and takes a path we have not
 * read), so +-1500 Hz cannot travel through a number descriptor. Typing is also the faster editor for the value
 * this feature exists to sweep: "450" is three keys and ENT, where a 50 Hz step would be nine presses of UP.
 * Unset and an explicit zero are different states and look different on screen - see arm/patch/fv_trim.h. */
void fv_txt_load_trim(char *b) { fv_edit_begin(); fv_trim_format(m_v1, b); }
void fv_txt_save_trim(const char *b)
{
    int hz, set;
    if (!fv_trim_parse(b, &hz, &set)) { kw_sound(0xA); return; }   /* out of range or a stray character: no write */
    fv_edit_begin();
    fv_trim_store(m_v1, hz, set);
    fv_edit_end();                                                 /* fvp_v1_seal recomputes +15 (fv_state.c) */
}

/* key tables in the stock format: 11 rows (keys 0-9, the extra key) x 19 characters, NUL padded, + 3 pad */
struct kw_rows { char row[11][19]; char pad[3]; };
static const struct kw_rows fv_rows_digits = { { "0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "" }, { 0, 0, 0 } };
static const struct kw_rows fv_rows_hex = { { "0", "1", "2ABC", "3DEF", "4", "5", "6", "7", "8", "9", "" }, { 0, 0, 0 } };
static const struct kw_rows fv_rows_tg = { { "0", "1", "2", "3", "4", "5", "6", "7P", "8", "9", "" }, { 0, 0, 0 } };
/* 655: digits, with the minus sign on BOTH key 0's row (a second press, exactly as 651 reaches 'P' on key 7) and
 * the eleventh row, the extra key [*MHz], where Kenwood's own call-sign charset keeps its '-'. Either reaches it;
 * neither has been pressed on a radio yet, which is why there are two. */
static const struct kw_rows fv_rows_signed = { { "0-", "1", "2", "3", "4", "5", "6", "7", "8", "9", "-" }, { 0, 0, 0 } };
static const void *const fv_cs_digits[6] = { KW_ROWS_EMPTY, &fv_rows_digits, KW_ROWS_EMPTY, KW_ROWS_EMPTY, KW_ROWS_EMPTY, KW_ROWS_EMPTY };
static const void *const fv_cs_hex[6] = { KW_ROWS_EMPTY, &fv_rows_hex, KW_ROWS_EMPTY, KW_ROWS_EMPTY, KW_ROWS_EMPTY, KW_ROWS_EMPTY };
static const void *const fv_cs_tg[6] = { KW_ROWS_EMPTY, &fv_rows_tg, KW_ROWS_EMPTY, KW_ROWS_EMPTY, KW_ROWS_EMPTY, KW_ROWS_EMPTY };
static const void *const fv_cs_signed[6] = { KW_ROWS_EMPTY, &fv_rows_signed, KW_ROWS_EMPTY, KW_ROWS_EMPTY, KW_ROWS_EMPTY, KW_ROWS_EMPTY };

/* descriptor (20 bytes): maxlen, 0x7F, 0x7F, 0, load, save, charset, keymap */
struct kw_txtdesc { uint8_t maxlen, a, b, z; void (*load)(char *); void (*save)(const char *); const void *cs, *km; };
#define TD(len, n, cs) { len, 0x7F, 0x7F, 0, fv_txt_load_##n, fv_txt_save_##n, cs, KW_KM_CALL }
#ifndef FV_SKYCMD
__attribute__((section(".rodata.fv_tab_txtdesc.1"), aligned(4), used))
const struct kw_txtdesc fv_txtdesc_extra[9] = {
#else
/* 659: digits and the decimal point (key 0's second press, and the extra key), as 655 reaches its '-' */
void fv_txt_load_skytrp(char *b);
void fv_txt_save_skytrp(const char *b);
void fv_txt_load_skytone(char *b);
void fv_txt_save_skytone(const char *b);
static const struct kw_rows fv_rows_tone = { { "0.", "1", "2", "3", "4", "5", "6", "7", "8", "9", "." }, { 0, 0, 0 } };
static const void *const fv_cs_tone[6] = { KW_ROWS_EMPTY, &fv_rows_tone, KW_ROWS_EMPTY, KW_ROWS_EMPTY, KW_ROWS_EMPTY, KW_ROWS_EMPTY };
/* 658: a Transporter call needs its SSID, and the extra key gives a blank, not '-', with the stock call charset
 * (KW_CS_CALL) and with a row of our own (b_skymenu runs 12, 13: "N0CALL 1"). So '-' is key 0's second press, as
 * 655 reaches its '-' and 659 its '.'. Letters on 2-9 as the keys print them. */
static const struct kw_rows fv_rows_ssid = { { "0-", "1", "ABC2", "DEF3", "GHI4", "JKL5", "MNO6", "PQRS7", "TUV8", "WXYZ9", "-" },
                                             { 0, 0, 0 } };
static const void *const fv_cs_ssid[6] = { KW_ROWS_EMPTY, &fv_rows_ssid, KW_ROWS_EMPTY, KW_ROWS_EMPTY, KW_ROWS_EMPTY, KW_ROWS_EMPTY };
__attribute__((section(".rodata.fv_tab_txtdesc.1"), aligned(4), used))
const struct kw_txtdesc fv_txtdesc_extra[11] = {
#endif
    TD(8, dmr_id, fv_cs_digits), TD(9, dmr_tg, fv_cs_tg), TD(8, p25_id, fv_cs_digits), TD(3, nac, fv_cs_hex),
    TD(5, p25_tg, fv_cs_digits), TD(5, nxdn_id, fv_cs_digits), TD(5, nxdn_tg, fv_cs_digits), TD(8, m17, KW_CS_CALL),
    TD(FV_TRIM_FIELD, trim, fv_cs_signed)                         /* id TXT_ID0 + 8 = 55, item 655 */
#ifdef FV_SKYCMD
    , TD(9, skytrp, fv_cs_ssid), TD(5, skytone, fv_cs_tone)       /* ids 56, 57: items 658, 659 */
#endif
    };

/* ---------------------------------------------------------------- 654 Frank TX: list editor (kind 0, D-B13) */
int fv_list_get_tx(void) { fv_edit_begin(); return (m_v1[3] >> 1) & 1; }           /* 0 Off, 1 On (v1 flag bit 1) */
void fv_list_set_tx(int idx)
{
    fv_edit_begin();
    m_v1[3] = (uint8_t)((m_v1[3] & ~2u) | (idx ? 2u : 0u));
    fv_edit_end();
}
/* ---------------------------------------------------------------- 656 QSO Log: list editor (kind 0)
 * Whether contacts are written to the microSD. Like 654 and 655 it is a whole-radio setting sharing the DMR
 * page. It is v1 flag BIT 2, beside 654's bit 1, so it rides the settings block the radio already saves and
 * the DSP already publishes (fv_stat.set_flags) - no new plumbing in either direction.
 *
 * ON IS THE DEFAULT, and it comes for free: tools/frankcfg.py writes the flags byte as 0xFF, so every block
 * ever written - including every one from before this bit meant anything - reads bit 2 as set. That is what the
 * owner asked for ("logs to the sdcard if present and fail quietly if no sdcard is present or its full"). An
 * older module ignores the bit, so a block written here still means what it said. */
int fv_list_get_log(void) { fv_edit_begin(); return (m_v1[3] >> 2) & 1; }           /* 0 Off, 1 On */
void fv_list_set_log(int idx)
{
    fv_edit_begin();
    m_v1[3] = (uint8_t)((m_v1[3] & ~4u) | (idx ? 4u : 0u));
    fv_edit_end();
}
#ifdef FV_SKYCMD
/* ---------------------------------------------------------------- 657-659 Sky Command (design notes)
 * The settings live in the extension block's unused band-B route slot (src/fv_skycfg.h). 657 Commander starts the
 * Commander at once with Menu 500's call and 658's call; if either is missing or they are equal, the radio beeps
 * and 657 stays Off, as the D72 does. 659 is typed ("88.5", ENT): a value that is not one of the 50 tones beeps. */
#include "../../src/fv_skycfg.h"
int  fv_sky_menu_start(void);                        /* arm/skycmd/fv_sky.c: 1 = running                        */
void fv_sky_menu_stop(void);
void fv_sky_menu_tone(int t);
int fv_list_get_sky(void) { fv_edit_begin(); return fvs_cfg_mode(m_e); }
void fv_list_set_sky(int idx)
{
    fv_edit_begin();
    fvs_cfg_set_mode(m_e, idx ? FVS_MODE_CMDR : FVS_MODE_OFF);
    fv_edit_end();                                   /* saved first: the Commander reads the block itself       */
    if (!idx) { fv_sky_menu_stop(); return; }
    if (!fv_sky_menu_start()) {
        kw_sound(0xA);
        fv_edit_begin(); fvs_cfg_set_mode(m_e, FVS_MODE_OFF); fv_edit_end();
    }
}
void fv_txt_load_skytrp(char *b) { fv_edit_begin(); fvs_cfg_trp(m_e, b); }
void fv_txt_save_skytrp(const char *b)
{
    fv_edit_begin();
    if (!fvs_cfg_set_trp(m_e, b)) { kw_sound(0xA); return; }
    fv_edit_end();
}
void fv_txt_load_skytone(char *b) { fv_edit_begin(); fvs_tone_fmt(fvs_cfg_tone(m_e), b); }
void fv_txt_save_skytone(const char *b)
{
    int t = fvs_tone_parse(b);
    if (t < 0) { kw_sound(0xA); return; }
    fv_edit_begin(); fvs_cfg_set_tone(m_e, t); fv_edit_end();
    fv_sky_menu_tone(t);
}
#endif
/* descriptor (20 bytes, Step 1 section 4): 0, last option, default, 0x5F, get, set, apply, option ids */
struct kw_listdesc { uint8_t z, last, def, f5; int (*get)(void); void (*set)(int); void (*apply)(void);
                     const uint16_t *opts; };
#ifndef FV_SKYCMD
__attribute__((section(".rodata.fv_tab_listdesc.1"), aligned(4), used))
const struct kw_listdesc fv_listdesc_extra[2] = {
    { 0, 1, 1, 0x5F, fv_list_get_tx, fv_list_set_tx, 0, KW_OPTS_OFFON },      /* LIST_ID0 + 0, item 654 */
    { 0, 1, 1, 0x5F, fv_list_get_log, fv_list_set_log, 0, KW_OPTS_OFFON } };  /* LIST_ID0 + 1, item 656 */
#else
/* 657's options: the stock "Off" id (KW_OPTS_OFFON[0]) and "Commander" through the name hook (id -40) */
static const uint16_t fv_opts_sky[2] = { 1, (uint16_t)FV_NAME(24) };   /* stock Off = id 1 (0xC014BEFC: 1, 2) */
__attribute__((section(".rodata.fv_tab_listdesc.1"), aligned(4), used))
const struct kw_listdesc fv_listdesc_extra[3] = {
    { 0, 1, 1, 0x5F, fv_list_get_tx, fv_list_set_tx, 0, KW_OPTS_OFFON },      /* LIST_ID0 + 0, item 654 */
    { 0, 1, 1, 0x5F, fv_list_get_log, fv_list_set_log, 0, KW_OPTS_OFFON },    /* LIST_ID0 + 1, item 656 */
    { 0, 1, 0, 0x5F, fv_list_get_sky, fv_list_set_sky, 0, fv_opts_sky } };    /* LIST_ID0 + 2, item 657 */
#endif

/* ---------------------------------------------------------------- items 201-214, pages 65-69, editor maps */
struct kw_item { int16_t name; uint8_t kind, b3, b4, b5, b6, b7; const void *cond, *fmt; };
#define IT(k, kind, fmt) { FV_NAME(k), kind, 0, 0, 0x7F, 0, 0, 0, fmt }
#ifndef FV_SKYCMD
__attribute__((section(".rodata.fv_tab_items.1"), aligned(4), used))
const struct kw_item fv_items_extra[NITEMS] = {
    IT(5, 3, KW_FMT_TEXT), IT(6, 3, KW_FMT_TEXT), IT(7, 2, KW_FMT_NUMBER), IT(8, 2, KW_FMT_NUMBER),   /* 650-653 */
    IT(9, 0, KW_FMT_LIST), IT(10, 3, KW_FMT_TEXT), IT(11, 0, KW_FMT_LIST),                       /* 654-656 */
    IT(12, 3, KW_FMT_TEXT), IT(13, 3, KW_FMT_TEXT), IT(14, 3, KW_FMT_TEXT),                          /* 660-662 */
    IT(15, 3, KW_FMT_TEXT), IT(16, 2, KW_FMT_NUMBER), IT(17, 3, KW_FMT_TEXT),                        /* 670-672 */
    IT(18, 2, KW_FMT_NUMBER),                                                                         /* 680     */
    IT(19, 2, KW_FMT_NUMBER), IT(20, 3, KW_FMT_TEXT) };                                               /* 690-691 */
#else
/* 657 list, 658 text, 659 text after 656: every Frank index above 656 moves up by 3 (SKY_N), here and in the
 * pages and the maps below; the stock walker's bound/wrap are overridden in arm/skycmd/hooks.json. */
#define SKY_N 3
__attribute__((section(".rodata.fv_tab_items.1"), aligned(4), used))
const struct kw_item fv_items_extra[NITEMS] = {
    IT(5, 3, KW_FMT_TEXT), IT(6, 3, KW_FMT_TEXT), IT(7, 2, KW_FMT_NUMBER), IT(8, 2, KW_FMT_NUMBER),   /* 650-653 */
    IT(9, 0, KW_FMT_LIST), IT(10, 3, KW_FMT_TEXT), IT(11, 0, KW_FMT_LIST),                       /* 654-656 */
    IT(21, 0, KW_FMT_LIST), IT(22, 3, KW_FMT_TEXT), IT(23, 3, KW_FMT_TEXT),                         /* 657-659 */
    IT(12, 3, KW_FMT_TEXT), IT(13, 3, KW_FMT_TEXT), IT(14, 3, KW_FMT_TEXT),                          /* 660-662 */
    IT(15, 3, KW_FMT_TEXT), IT(16, 2, KW_FMT_NUMBER), IT(17, 3, KW_FMT_TEXT),                        /* 670-672 */
    IT(18, 2, KW_FMT_NUMBER),                                                                         /* 680     */
    IT(19, 2, KW_FMT_NUMBER), IT(20, 3, KW_FMT_TEXT) };                                               /* 690-691 */
#endif
struct kw_page { uint16_t first; int16_t name; uint16_t n, z; };
#ifndef FV_SKYCMD
__attribute__((section(".rodata.fv_tab_pages.1"), aligned(4), used))
const struct kw_page fv_pages_extra[5] = {    /* page 65 now holds seven, 650-656; stock group-6 page 66 */
    { ITEM0 + 0, FV_NAME(0), 7, 0 }, { ITEM0 + 7, FV_NAME(1), 3, 0 }, { ITEM0 + 10, FV_NAME(2), 3, 0 },
    { ITEM0 + 13, FV_NAME(3), 1, 0 }, { ITEM0 + 14, FV_NAME(4), 2, 0 } }; /* holds ten, so seven is unremarkable */
#else
__attribute__((section(".rodata.fv_tab_pages.1"), aligned(4), used))
const struct kw_page fv_pages_extra[5] = {    /* page 65 holds ten with Sky Command: 650-659 */
    { ITEM0 + 0, FV_NAME(0), 7 + SKY_N, 0 }, { ITEM0 + 10, FV_NAME(1), 3, 0 }, { ITEM0 + 13, FV_NAME(2), 3, 0 },
    { ITEM0 + 16, FV_NAME(3), 1, 0 }, { ITEM0 + 17, FV_NAME(4), 2, 0 } };
#endif

/* editor maps: the copies stop before the stock end marker; Frank's entries and a marker follow */
struct kw_map { uint16_t item; uint8_t id, z; };
#ifndef FV_SKYCMD
__attribute__((section(".rodata.fv_tab_nummap.1"), aligned(4), used))
const struct kw_map fv_nummap_extra[6] = {   /* 652, 653, 671, 680, 690 (+1 again on every index above 655) */
    { ITEM0 + 2, NUM_ID0 + 0, 0 }, { ITEM0 + 3, NUM_ID0 + 1, 0 }, { ITEM0 + 11, NUM_ID0 + 2, 0 },
    { ITEM0 + 13, NUM_ID0 + 3, 0 }, { ITEM0 + 14, NUM_ID0 + 4, 0 }, { 0xFFFF, 0, 0 } };
__attribute__((section(".rodata.fv_tab_txtmap.1"), aligned(4), used))
const struct kw_map fv_txtmap_extra[10] = {  /* 650, 651, 655, 660, 661, 662, 670, 672, 691 */
    { ITEM0 + 0, TXT_ID0 + 0, 0 }, { ITEM0 + 1, TXT_ID0 + 1, 0 }, { ITEM0 + 5, TXT_ID0 + 8, 0 },
    { ITEM0 + 7, TXT_ID0 + 2, 0 }, { ITEM0 + 8, TXT_ID0 + 3, 0 }, { ITEM0 + 9, TXT_ID0 + 4, 0 },
    { ITEM0 + 10, TXT_ID0 + 5, 0 }, { ITEM0 + 12, TXT_ID0 + 6, 0 }, { ITEM0 + 15, TXT_ID0 + 7, 0 },
    { 0xFFFF, 1, 0 } };
__attribute__((section(".rodata.fv_tab_listmap.1"), aligned(4), used))
const struct kw_map fv_listmap_extra[3] = { { ITEM0 + 4, LIST_ID0 + 0, 0 },      /* 654 Frank TX */
                                           { ITEM0 + 6, LIST_ID0 + 1, 0 },      /* 656 QSO Log  */
                                           { 0xFFFF, 0, 0 } };
#else
__attribute__((section(".rodata.fv_tab_nummap.1"), aligned(4), used))
const struct kw_map fv_nummap_extra[6] = {   /* 652, 653, 671, 680, 690 */
    { ITEM0 + 2, NUM_ID0 + 0, 0 }, { ITEM0 + 3, NUM_ID0 + 1, 0 }, { ITEM0 + 14, NUM_ID0 + 2, 0 },
    { ITEM0 + 16, NUM_ID0 + 3, 0 }, { ITEM0 + 17, NUM_ID0 + 4, 0 }, { 0xFFFF, 0, 0 } };
__attribute__((section(".rodata.fv_tab_txtmap.1"), aligned(4), used))
const struct kw_map fv_txtmap_extra[12] = {  /* 650, 651, 655, 658, 659, 660, 661, 662, 670, 672, 691 */
    { ITEM0 + 0, TXT_ID0 + 0, 0 }, { ITEM0 + 1, TXT_ID0 + 1, 0 }, { ITEM0 + 5, TXT_ID0 + 8, 0 },
    { ITEM0 + 8, TXT_ID0 + 9, 0 }, { ITEM0 + 9, TXT_ID0 + 10, 0 },
    { ITEM0 + 10, TXT_ID0 + 2, 0 }, { ITEM0 + 11, TXT_ID0 + 3, 0 }, { ITEM0 + 12, TXT_ID0 + 4, 0 },
    { ITEM0 + 13, TXT_ID0 + 5, 0 }, { ITEM0 + 15, TXT_ID0 + 6, 0 }, { ITEM0 + 18, TXT_ID0 + 7, 0 },
    { 0xFFFF, 1, 0 } };
__attribute__((section(".rodata.fv_tab_listmap.1"), aligned(4), used))
const struct kw_map fv_listmap_extra[4] = { { ITEM0 + 4, LIST_ID0 + 0, 0 },      /* 654 Frank TX     */
                                           { ITEM0 + 6, LIST_ID0 + 1, 0 },      /* 656 QSO Log      */
                                           { ITEM0 + 7, LIST_ID0 + 2, 0 },      /* 657 Sky Command  */
                                           { 0xFFFF, 0, 0 } };
#endif

/* ---------------------------------------------------------------- B13: items 201-214 belong to group 6 */
void kw_menu_redraw(int what);                   /* 0xC0037D78, fv_stock.S (Step 1 (p))                     */
void kw_menu_grp_draw(void);                        /* 0xC002EB4C, fv_stock.S                                  */
volatile uint16_t *kw_menu_idx(void);                 /* 0xC001CC9C: pointer to the current item index           */
/* the group-select enter function (word 0xC015B02C): stock for stock items; for Frank's items the same steps with
 * group index 5 instead of the 8 the stock scan finds */
int fv_grp_enter(int a0, int a1, int a2, int a3)
{
    fv_boot_check();
    unsigned idx = *kw_menu_idx();
    if (idx < ITEM0 || idx >= ITEM0 + NITEMS) return orig_grp_enter(a0, a1, a2, a3);
    KW_MENU_GROUP = FV_GROUP_DIGITAL;
    kw_menu_redraw(5);
    kw_menu_grp_draw();
    return 1;
}

/* ---------------------------------------------------------------- B14: the saved menu index is a stock item */
typedef int (*kw_write_fn)(unsigned off, unsigned len, const void *src);
/* a write that covers store 0x38C with a Frank index goes out from a private copy holding Menu 600 instead; the
 * live RAM index keeps the Frank item for this session (D-B11). buf: one per hook site, never shared by two tasks. */
static int fv_store_san(unsigned off, unsigned len, const void *src, kw_write_fn orig, uint8_t *buf, unsigned cap)
{
    const uint8_t *s = (const uint8_t *)src;
    if (off > FV_IDX_OFF || off + len < FV_IDX_OFF + 2 || len > cap) return orig(off, len, src);
    unsigned k = FV_IDX_OFF - off, idx = s[k] | (unsigned)s[k + 1] << 8;
    if (idx < ITEM0) return orig(off, len, src);
    for (unsigned i = 0; i < len; i++) buf[i] = s[i];
    buf[k] = (uint8_t)FV_IDX_SAFE;
    buf[k + 1] = (uint8_t)(FV_IDX_SAFE >> 8);
    fv_astat.idx_sanitized++;
    return orig(off, len, buf);
}
int fv_menu_idx_save(unsigned off, unsigned len, const void *src)
{
    static uint8_t b[2];
    fv_boot_check();
    return fv_store_san(off, len, src, orig_menu_idx_save, b, sizeof b);
}
int fv_menu_blk_save1(unsigned off, unsigned len, const void *src)
{
    static uint8_t b[0xB8];
    fv_boot_check();
    return fv_store_san(off, len, src, orig_menu_blk_save1, b, sizeof b);
}
int fv_menu_blk_save2(unsigned off, unsigned len, const void *src)
{
    static uint8_t b[0xB8];
    fv_boot_check();
    return fv_store_san(off, len, src, orig_menu_blk_save2, b, sizeof b);
}
