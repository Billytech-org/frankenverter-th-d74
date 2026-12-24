/* fv_picker.c - F + [*MHz] in DV on band A: the Frank mode list (Auto (D-STAR), DMR, P25, NXDN, YSF, M17) in the stock value
 * picker (screen 0xD, the screen F + [#PF2] STEP opens), its text, and what a choice writes (part B plan Task 7,
 * decisions D-B1 / D-B2 / D-B9).
 *
 * Step 1 read the stock code again (results in the commit message). Two things differ from the plan:
 *   - the ENT handler 0xC006C2B8 calls the entry's +8 with ONE argument, the chosen value: it loads the setter
 *     through the `adr` at 0xC006C2BC and does `ldrb r0, [state, #1]; blx r1`. Kind 3's setter 0xC006C744 reads the
 *     band itself from 0xC0010DEC, so fv_pick_set does the same.
 *   - the entry's +1 / +2 are the first and last value, +4 get(band) (called with the control band), +0xC an array
 *     of s16 message ids. The list draws at most six rows (the drawer's 0xEA-byte buffer, 6 x 39) and for a list of
 *     six values or fewer 0xC006C3E8 sets the top row to the first value, so kind 5's six rows need no scrolling.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include "fv_kw.h"
#include "fv_route.h"
#include "fv_dest_data.h"
#include "fv_fav.h"
#include "fv_wx.h"

#define FV_FN_STEP    0x35                                   /* F + [#PF2]: STEP, opens screen 0xD (R1)             */
#define FV_KIND       5                                      /* stock kinds 0-4 (table 0xC006C55C)                 */
#define KW_SCR_PICK   0x0D                                   /* the value picker's screen id                        */
#define KW_PICKSTATE  ((volatile uint8_t *)0xC235E27Cu)      /* screen 0xD: {kind, value now, top row}             */
#define FV_TITLE_TAG  0xFE                                   /* u8 title id: above every stock title (Step 1 (g))  */
#define FV_ROW_TAG    0x7000                                 /* s16 row ids 0x7000-0x7005 (Step 1 (g))             */

void orig_fine_key(int fn, int kind, const uint8_t *key);
void orig_mode_step(void);                                   /* 0xC002CCC0: posts "next mode" to the band chain    */
void orig_mode_key(int fn, int kind, const uint8_t *key);    /* 0xC0030A40: the key dispatcher, fn 0x44 = MODE     */
void orig_pick_build(int kind, int cur);
int  orig_pick_title(char *dst, int id);                     /* 0xC0000200: 20 bytes of title text                 */
int  orig_pick_row(char *dst, int id);                       /* 0xC0003D54: 20 bytes of message text               */
int  orig_pick_cur(char *dst, int id);                       /* 0xC0003D54                                         */

int fv_pick_get(int band);
int fv_route_mode(int band);
void fv_pick_set(int idx);
void fv_mode_step(void);
void fv_mode_key(int fn, int kind, const uint8_t *key);
void fv_pick_apply(int b, int m, uint8_t *v1, uint8_t *e);

/* kind 5 for screen 0xD, appended to the copy of the stock kind table (armhook "copy" kinds). +0xC is an array of
 * s16 message ids (audit B8), here tags that only fv_pick_row / fv_pick_cur resolve. */
/* The list is SIX MODE ROWS FOLLOWED BY EVERY DESTINATION, not a sub-list filtered to the mode in use, and
 * the reason is the table below: kw_kind lives in .rodata.fv_tab_kinds.1, immediately after the copy of the
 * stock table that armhook makes, and `last` is therefore fixed when the image is built. A per-mode list
 * would need that byte rewritten at run time, in our own rodata, every time the list opened. Instead the row
 * count is constant and fv_pick_get opens the cursor on the mode in use, which puts that mode's destinations
 * under the cursor without any of that. Each destination row carries its mode as a prefix, and choosing one
 * sets the mode AND the destination in a single press - the thing the owner actually asked for on
 * 2026-12-17: "a menu of them ... specific to you being in one of franks modes".
 *
 * The stock picker scrolls: measured 2026-12-17 with kind 5 widened to ten rows, the cursor ran 0 to 9, the
 * top row (screen 0xD's state byte +2) advanced from value 6 onward and the screen drew a scrollbar. Six is
 * how many rows are VISIBLE (the drawer's 0xEA-byte buffer, 6 x 39); the kind's first/last are bytes, so up
 * to 256 values are addressable. */
/* FAVOURITES (docs/DESTINATIONS.md section 7, 2026-12-19). The rows are now
 *     six mode rows | the owner's favourites (0..FVF_N, src/fv_fav.h) | the built-in destinations
 * and the number of favourites is only known when the list opens: they live in the settings store (0x0F00), a
 * host writes them over USB (tools/fvfav.py, FK P), and the list re-reads them EVERY time it opens. So `last`
 * is no longer fixed when the image is built - fv_fav_load rewrites it before the stock build reads it. That is
 * a write into our own table, in the patch's own DDR (the same region .data lives in), and the stock code reads
 * it through the relocated table pointer every time (the bounds check at 0xC006C314 included), so the list,
 * its scrolling and its wrap all follow. The ids array is sized for the most rows the list may ever have.
 *
 * The list stops short of row 0xF0: FK N carries a row in one byte and answers FB-FF for its refusals. */
#define FV_PICK_MODES 6
#define FV_PICK_MAX   (FV_PICK_MODES + FVF_N + FV_DEST_N)
_Static_assert(FV_PICK_MAX <= 0xF0, "the picker list must stay below row 0xF0 (FK N's refusal codes)");
#define FV_ID1(i)   FV_ROW_TAG + (i),
#define FV_ID4(i)   FV_ID1(i) FV_ID1((i) + 1) FV_ID1((i) + 2) FV_ID1((i) + 3)
#define FV_ID16(i)  FV_ID4(i) FV_ID4((i) + 4) FV_ID4((i) + 8) FV_ID4((i) + 12)
#define FV_ID64(i)  FV_ID16(i) FV_ID16((i) + 16) FV_ID16((i) + 32) FV_ID16((i) + 48)
static const int16_t fv_pick_ids[0xF0] = { FV_ID64(0) FV_ID64(64) FV_ID64(128) FV_ID16(192) FV_ID16(208)
                                           FV_ID16(224) };
struct kw_kind { uint8_t title, first, last, pad; int (*get)(int); void (*set)(int); const int16_t *ids; };
/* Not const: `last` is the row count of the list being opened (fv_fav_load). The section keeps it right after
 * the stock table's copy, which armhook checks. */
__attribute__((section(".rodata.fv_tab_kinds.1"), aligned(4), used))
struct kw_kind fv_kinds_extra = { FV_TITLE_TAG, 0, FV_PICK_MODES + FV_DEST_N - 1, 0, fv_pick_get, fv_pick_set,
                                  fv_pick_ids };

/* The favourites as the list last opened them: decoded from a private copy of the block, so a host rewriting
 * the store while the list is open cannot change a row under the cursor - the next open picks the change up. */
static uint8_t fv_favraw[FVF_LEN];
struct fvf_fav fv_favs[FVF_N];
int fv_nfav;

static void fv_fav_load(void)
{
    volatile const uint8_t *r = (volatile const uint8_t *)(FVP_SET_RAM + FVF_OFF);
    for (int i = 0; i < FVF_LEN; i++) fv_favraw[i] = r[i];
    int n = fvf_decode(fv_favraw, fv_favs);
    fv_nfav = n;
    *(volatile uint8_t *)&fv_kinds_extra.last = (uint8_t)(FV_PICK_MODES + n + FV_DEST_N - 1);
}
#define FV_ROW_FAV0   FV_PICK_MODES                          /* the first favourite row                            */
/* WIRES-X rows (docs/WIRESX.md, "Built"): fv_dest_tab mode FV_DEST_WX, generated by tools/frankdest.py under a
 * [Wires-X] heading below the YSF rooms. txt says which row: the status row (choosing it arms a status request),
 * Disconnect, or Connect to the room in value. A favourite of mode FVF_WX (src/fv_fav.h) is a Connect row too. */
#define FV_DEST_WX    7
enum { FV_WX_ROW_STATUS = 0, FV_WX_ROW_DISC, FV_WX_ROW_CONN };
#define FV_ROW_DEST0  (FV_PICK_MODES + fv_nfav)              /* the first built-in destination row                 */

/* Audit T13: the picker title lives at the end of the code space (frank.c defines it, so every build has one); if
 * the radio did not load that far, the title says so instead. */
static const char *fv_tail_title(void)
{
    const volatile struct fv_tail *t = &fv_tail;              /* volatile: read the flash copy, not a folded constant */
    if (t->magic[0] != 'F' || t->magic[1] != 'V' || t->magic[2] != 'T' || t->magic[3] != '1') return "TAIL NOT LOADED";
    for (int i = 0; i < 19; i++) if (t->title[i] == 0) return (const char *)t->title;
    return "TAIL NOT LOADED";
}

/* the stock getters copy exactly 20 bytes, NUL padded (Step 1 (g)); Frank's text is padded the same way */
static void fv_text20(char *dst, const char *s)
{
    int i = 0;
    for (; s[i] && i < 19; i++) dst[i] = s[i];
    for (; i < 20; i++) dst[i] = 0;
}
/* "BM", "P25", "NXDN", "YSF", "M17" - the prefix a destination row wears, so one list can hold them all. A DMR row
 * names its NETWORK, BrandMeister, and its talkgroup number, so "BM 3101 Alabama" cannot be taken for the YSF
 * reflector "YSF1 Alabama Link" (owner, 2026-12-20; tools/frankdest.py NET_DMR). */
static const char *fv_dest_mode_tag(int m)
{
    switch (m) {
    case FVP_DMR:  return "BM ";
    case FVP_P25:  return "P25 ";
    case FVP_NXDN: return "NXDN ";
    case FVP_YSF:  return "YSF ";
    default:       return "M17 ";
    }
}

/* "BM 311 Tac-311-Usa", "YSF3 US-North Ameri" into the stock getter's 20-byte NUL-padded buffer. The DG-ID goes in
 * the YSF tag because it is what Menu 680 and the route string ("YSF3") actually hold, and the talkgroup number in
 * the BM one because it is what Menu 651 holds. An empty label leaves the tag and the number alone ("*BM 31015"). */
static void fv_dest_text(char *dst, const struct fv_dest *d)
{
    const char *p = fv_dest_mode_tag(d->mode);
    int i = 0;
    for (; p[i] && p[i] != ' ' && i < 19; i++) dst[i] = p[i];
    if (d->mode == FVP_YSF && i < 19) {
        unsigned v = d->value;
        if (v >= 10 && i < 18) dst[i++] = (char)('0' + v / 10);
        dst[i++] = (char)('0' + v % 10);
    } else if (d->mode == FVP_DMR) {
        char num[9];
        int k = 8;
        uint32_t v = d->value & 0xFFFFFFu;
        do { num[--k] = (char)('0' + v % 10u); v /= 10u; } while (v && k);
        dst[i++] = ' ';
        for (; k < 8 && i < 19; k++) dst[i++] = num[k];
    }
    if (!d->label[0]) { for (; i < 20; i++) dst[i] = 0; return; }
    if (i < 19) dst[i++] = ' ';
    for (int k = 0; d->label[k] && i < 19; k++, i++) dst[i] = d->label[k];
    for (; i < 20; i++) dst[i] = 0;
}

/* "WX>02034 XX-Alabama", "WX Disconnect", and the status row "WX 00001 PARROT" (src: arm/patch/fv_wx.c). */
static void fv_wx_text(char *dst, int kind, uint32_t room, const char *label)
{
    int i = 0;
    if (kind == FV_WX_ROW_STATUS) { fv_wx_status(dst); for (i = 0; i < 20 && dst[i]; i++) ; }
    else {
        dst[i++] = 'W'; dst[i++] = 'X';
        if (kind == FV_WX_ROW_CONN) {
            dst[i++] = '>';
            for (int k = 4; k >= 0; k--) { dst[i + k] = (char)('0' + room % 10u); room /= 10u; }
            i += 5;
        }
        if (label[0]) dst[i++] = ' ';
        for (int k = 0; label[k] && i < 19; k++) dst[i++] = label[k];
    }
    for (; i < 20; i++) dst[i] = 0;
}

/* A favourite: "*BM 3101 Alabama", "*YSF3 Home room", "*M17 M17-ALL"; with no label, the number or the M17 name.
 * The star is the whole difference from a built-in row - the owner's own rows, at a glance. */
static void fv_fav_text(char *dst, const struct fvf_fav *f)
{
    struct fv_dest d;
    char num[11];
    const char *l = f->label;
    if (f->mode == FVF_WX) {                                  /* "*WX>21080 America": a Connect row of the owner's */
        char t[20];
        fv_wx_text(t, FV_WX_ROW_CONN, f->value, l);
        dst[0] = '*';
        for (int k = 0; k < 18; k++) dst[1 + k] = t[k];
        dst[19] = 0;
        return;
    }
    d.mode = f->mode;
    d.txt = 0;
    d.value = f->value;
    if (!l[0]) {
        if (f->mode == FVP_M17) {
            int k = 0;
            for (; k < 8 && f->m17[k] != ' '; k++) num[k] = f->m17[k];
            num[k] = 0;
        } else {
            int k = 10;
            uint32_t v = f->value;
            num[k] = 0;
            do { num[--k] = (char)('0' + v % 10); v /= 10; } while (v && k);
            l = num + k;
            if (f->mode == FVP_YSF || f->mode == FVP_DMR) l = "";   /* the number is in the tag: "*YSF3", "*BM 31015" */
        }
        if (f->mode == FVP_M17) l = num;
    }
    int k = 0;
    for (; l[k] && k < FV_DEST_LABEL - 1; k++) d.label[k] = l[k];
    d.label[k] = 0;
    char t[20];
    fv_dest_text(t, &d);                                      /* 20 bytes: the star goes in front, so copy 18     */
    dst[0] = '*';
    for (k = 0; k < 18; k++) dst[1 + k] = t[k];
    dst[19] = 0;
}

static int fv_row_text(char *dst, int id)
{
    int i = (int)(int16_t)id - FV_ROW_TAG;
    if (i < 0 || i >= FV_ROW_DEST0 + FV_DEST_N) return 0;
    if (i < FV_PICK_MODES) {
        fv_text20(dst, fvp_mode_label(i));                    /* "Auto (D-STAR)", "DMR", "P25", "NXDN", "YSF", "M17" */
        return 1;
    }
    if (i < FV_ROW_DEST0) {
        fv_fav_text(dst, &fv_favs[i - FV_ROW_FAV0]);
        return 1;
    }
    const struct fv_dest *d = &fv_dest_tab[i - FV_ROW_DEST0];
    if (d->mode == FVP_NONE) fv_text20(dst, d->label);         /* a group heading: "[DMR States]"                  */
    else if (d->mode == FV_DEST_WX) fv_wx_text(dst, d->txt, d->value, d->label);
    else fv_dest_text(dst, d);
    return 1;
}
/* hooks: screen 0xD's three getter calls (0xC006C490 title, 0xC006C510 each row, 0xC006C0A6 the current value).
 * No caller uses the return value (Step 1 (n)); the stock getters return dst. */
int fv_pick_title(char *dst, int id)
{
    fv_boot_check();
    if ((id & 0xFF) != FV_TITLE_TAG) return orig_pick_title(dst, id);
    fv_text20(dst, fv_tail_title());
    return (int)dst;
}
int fv_pick_row(char *dst, int id)
{
    fv_boot_check();
    return fv_row_text(dst, id) ? (int)dst : orig_pick_row(dst, id);
}
int fv_pick_cur(char *dst, int id)
{
    fv_boot_check();
    return fv_row_text(dst, id) ? (int)dst : orig_pick_cur(dst, id);
}

/* hook: the FINE handler's dispatcher call (BL at 0xC0068DBA, 0xC0030A40(0x2B, 1, &key)). FINE does nothing in DV
 * or DR (R1), so on band A in DV the key opens Frank's list instead. */
void fv_fine_key(int fn, int kind, const uint8_t *key)
{
    fv_boot_check();
    if (kw_ctl_band() == 0 && fv_band_class(0) == KW_CLASS_DV) {
        fv_once.msg = 0;
        fv_once.picking = 1;
        fv_astat.picks++;
        orig_fine_key(FV_FN_STEP, kind, key);
        if (KW_SCREEN[0] != KW_SCR_PICK) fv_once.picking = 0;  /* not opened (Step 1 (m): the dispatcher is synchronous) */
        return;
    }
    orig_fine_key(fn, kind, key);                             /* stock FINE (AM/SSB/CW/WFM; error beep elsewhere)   */
}

/* hook: screen 0xD's entry builds its list (BL 0xC006C3E8 at 0xC006C198); our kind while a pick is open. The entry
 * has already written the stock kind and value into the state and loaded them into r0 / r1, so both are replaced
 * here. The build itself sets the top row (state+2) for a short list. */
void fv_pick_build(int kind, int cur)
{
    fv_boot_check();
    if (fv_once.picking) {
        fv_once.picking = 0;
        fv_fav_load();                                        /* favourites are re-read at every open            */
        cur = fv_pick_get(kw_ctl_band());
        KW_PICKSTATE[0] = FV_KIND;
        KW_PICKSTATE[1] = KW_PICKSTATE[2] = (uint8_t)cur;
        kind = FV_KIND;
    }
    orig_pick_build(kind, cur);
}

/* kind 5's +4: the current choice, the working record's Frank route, else Auto */
/* The row to open the cursor on for mode m: the destination already in use if it is in the table, else that
 * mode's first destination, else the mode's own row. This is what makes one undivided list behave like a
 * per-mode one - the rows under the cursor when the list opens are the ones for the mode being used.
 *
 * Its own function, and not inlined into fv_pick_get, because fv_settings_load needs a 96-byte frame and the
 * patch holds every function to 256 bytes of stack (decision Q12); fv_pick_get already carries three 8-byte
 * call-sign buffers and a struct fv_route. */
/* the M17 destination in the settings (8 characters) against an 8-character candidate */
static int fv_m17_is(const uint8_t *e, int ok, const char *c)
{
    if (!ok) return 0;
    for (int i = 0; i < 8; i++) if (e[FVP_E_M17_DST + i] != (uint8_t)c[i]) return 0;
    return 1;
}

/* Favourites come first, in both senses: a destination that is one of the owner's favourites opens the list on
 * the favourite's row, and with no match the mode's first favourite wins over its first built-in row. */
static FVP_NOINLINE int fv__dest_row(int m)
{
    uint8_t v1[FVP_V1_LEN], e[FVP_EXT_LEN];
    uint32_t now = 0;
    int first = -1, ok;

    if (m < FVP_DMR || m > FVP_M17) return m;
    fv_settings_load(v1, e);
    ok = fvp_ext_ok(e);
    if (ok) {
        switch (m) {
        case FVP_DMR:  now = fvp_le(e + FVP_E_DMR_TG, 4) & 0xFFFFFFu; break;
        case FVP_P25:  now = fvp_le(e + FVP_E_P25_TG, 2); break;
        case FVP_NXDN: now = fvp_le(e + FVP_E_NXDN_TG, 2); break;
        case FVP_YSF:  now = e[FVP_E_DGID]; break;
        default:       now = 0; break;                        /* M17 is a call sign: compared as one, below      */
        }
    }
    for (int i = 0; i < fv_nfav; i++) {
        if (fv_favs[i].mode != m) continue;
        if (first < 0) first = FV_ROW_FAV0 + i;
        if (m == FVP_M17 ? fv_m17_is(e, ok, fv_favs[i].m17) : ok && fv_favs[i].value == now) return FV_ROW_FAV0 + i;
    }
    for (int i = 0; i < FV_DEST_N; i++) {
        if (fv_dest_tab[i].mode != m) continue;
        if (first < 0) first = FV_ROW_DEST0 + i;
        if (m == FVP_M17 ? fv_m17_is(e, ok, fv_dest_txt[fv_dest_tab[i].txt])
                         : ok && fv_dest_tab[i].value == now) return FV_ROW_DEST0 + i;
    }
    return first < 0 ? m : first;
}

/* The MODE band b's working record holds, FVP_NONE for no Frank route. Its own function, and NOT the same
 * thing as fv_pick_get: the list's cursor wants a ROW, the MODE key wants a MODE, and conflating the two
 * stuck the key cycle the moment the destination rows arrived. Found on the air by the owner, 2026-12-17:
 * "i tried mode again it got stuck on DMR mode". fv__dest_row returned row 11 for DMR, fv_mode_step's range
 * check read 11 as unreadable and so as Auto, and every press therefore applied Auto + 1 = DMR again. It
 * worked before the destination table only because fv__dest_row had no row of that mode to return and fell
 * back to handing the mode straight back. tests/emu/b_mode.py M8a is the gate. */
FVP_NOINLINE int fv_route_mode(int band)
{
    char ur[8], r1[8], r2[8];
    struct fv_route r;
    if (band < 0 || band > 1) return FVP_NONE;
    fv_rec_read(KW_WORK(band), ur, r1, r2);
    if (!fv_route_parse(r1, r2, ur, &r)) return FVP_NONE;
    return r.mode;
}
/* the ROW the list should open on: the mode in use, resolved to that mode's destination row when it has one */
int fv_pick_get(int band) { return fv__dest_row(fv_route_mode(band)); }

static void fv_route_copy(volatile uint8_t *dst, volatile const uint8_t *src)
{
    for (int i = 0; i < 8; i++) {
        dst[KW_REC_UR + i] = src[KW_REC_UR + i];
        dst[KW_REC_RPT1 + i] = src[KW_REC_RPT1 + i];
        dst[KW_REC_RPT2 + i] = src[KW_REC_RPT2 + i];
    }
}

/* write mode m (FVP_NONE = Auto) into band b's working record (decision D-B1 / D-B2):
 * VFO: also the VFO record + the stock VFO save (persistent); the first Frank pick keeps the D-STAR route in the
 *      extension (ext 31-54), and Auto puts it back;
 * memory / CALL: the working record only (temporary: a channel change recalls the memory; Memory In keeps it);
 *      Auto copies the route back from the recalled memory (memory) or writes CQCQCQ / blank (CALL).
 * The caller owns v1 / e (fv_settings_load'ed): two 96-byte frames in one call chain would pass the patch's
 * 256-byte per-function stack budget (decision Q12). e may be changed and saved here. */
void fv_pick_apply(int b, int m, uint8_t *v1, uint8_t *e)
{
    char ur[8], r1[8], r2[8];
    volatile uint8_t *w = KW_WORK(b);
    int vfo = fv_on_vfo(b), save = 0;
    int eok = fvp_ext_ok(e);
    fv_rec_read(w, ur, r1, r2);
    uint8_t *saved = e + (b ? FVP_E_ROUTE_B : FVP_E_ROUTE_A);
    if (m == FVP_NONE) {
        if (!fvp_is_mark(r2)) return;                          /* nothing of ours to undo                         */
        if (vfo && eok && saved[0] != 0xFF) {
            for (int i = 0; i < 8; i++) { ur[i] = (char)saved[i]; r1[i] = (char)saved[8 + i]; r2[i] = (char)saved[16 + i]; }
        } else if (KW_BANDST(b)[3] == KW_MODE_MR && !KW_BANDST(b)[2]) {
            fv_route_copy(w, KW_RECALL(b));
            fv_rt_refresh(b);
            fv_rt_picked(b, 0);                                /* undone, so no longer a choice of the operator's */
            return;
        } else {
            for (int i = 0; i < 8; i++) { ur[i] = "CQCQCQ  "[i]; r1[i] = ' '; r2[i] = ' '; }
        }
    } else {
        if (vfo && !fvp_is_mark(r2)) {                         /* first Frank pick: keep the D-STAR route         */
            if (!eok) fvp_ext_defaults(e);
            for (int i = 0; i < 8; i++) { saved[i] = (uint8_t)ur[i]; saved[8 + i] = (uint8_t)r1[i]; saved[16 + i] = (uint8_t)r2[i]; }
            fvp_ext_seal(e);                                   /* e changed: without this fv_route_pick read it as */
            save = 1;                                          /* invalid and wrote the DEFAULT CC/NAC/RAN (M1)    */
        }
        fv_route_pick(v1, eok || save ? e : 0, m, ur, r1, r2);
    }
    fv_rec_write(w, ur, r1, r2);
    if (vfo) {
        fv_rec_write(KW_VFOREC(KW_BANDST(b)[4]), ur, r1, r2);
        kw_vfo_save(b);
    }
    if (save) fv_settings_save(v1, e);
    fv_astat.pick_mode = (uint32_t)m;
    fv_rt_refresh(b);
    /* LAST, and after any kw_vfo_save above: saving the VFO can run the channel hook, which clears this bit. */
    fv_rt_picked(b, m != FVP_NONE);
}

/* A Frank menu edit was saved (fv_menu.c fv_edit_end). If band A is on the VFO and carries a Frank pick, the pick
 * is re-run, so RPT1 / UR follow 651 / 652 / 653 / 661 / 662 / 671 / 672 / 680 / 690 / 691 as they did when the
 * destination came from the menu at key-up. Only when the route actually changes (a 650 or trim edit writes
 * nothing). A MEMORY CHANNEL IS NEVER TOUCHED: its stored route is a codeplug entry (docs/ROUTES.md); a recalled
 * channel's working copy is left as the channel says. */
void fv_pick_follow(void)
{
    uint8_t v1[FVP_V1_LEN], e[FVP_EXT_LEN];
    char ur[8], r1[8], r2[8], nu[8], n1[8], n2[8];
    int m, same = 1;
    if (!fv_on_vfo(0) || (m = fv_route_mode(0)) == FVP_NONE) return;
    fv_settings_load(v1, e);
    fv_rec_read(KW_WORK(0), ur, r1, r2);
    fv_route_pick(v1, fvp_ext_ok(e) ? e : 0, m, nu, n1, n2);
    for (int i = 0; i < 8; i++) if (ur[i] != nu[i] || r1[i] != n1[i]) same = 0;
    if (!same) fv_pick_apply(0, m, v1, e);
}

/* Apply mode idx to band A and tell the user what is missing for it. Shared by the picker's ENT (close = 1: the
 * list is on the screen and has to go away) and by the MODE key (close = 0: the main screen is already up).
 * The two callers must not differ in anything else: a mode chosen with MODE has to behave exactly like the same
 * mode chosen in the list, or "which one did I use?" becomes a question about the radio's behaviour. */
static void fv__mode_apply(int idx, int close)
{
    uint8_t v1[FVP_V1_LEN], e[FVP_EXT_LEN];
    struct fv_dec d;
    fv_settings_load(v1, e);
    fv_pick_apply(0, idx, v1, e);
    /* the runtime word's "information missing" bit means the mode that would transmit (the gate's rule, which on
     * the VFO prefers a call just heard), so it is recomputed with fv_decide on the record just written. The
     * message below is about the mode the user picked, which is what they asked for. */
    fv_decide(&d);
    fv_rt_missing(0, d.frank && d.need ? 1 : 0);
    fv_settings_load(v1, e);                                   /* fresh: fv_pick_apply may have saved a route     */
    int need = idx ? fvp_missing(idx, FVP_SRC_ROUTE, v1, fvp_ext_ok(e) ? e : 0, 0) : FVP_NEED_OK;
    fv_astat.pick_need = (uint32_t)need;                       /* row P3 reads this when no pop-up appears      */
    /* Close the list, as every stock pick does. The stock commit handler (0xC006C2B8) only calls the entry's +8
     * and beeps 8; the screen goes away inside the stock setter's own apply (kind 3: 0xC002CD2A posts event 0x1A).
     * Proven in the emulator, 2026-12-10: stock STEP ENT leaves screen 0xD for the main screen, and without this
     * call Frank's list stayed open after ENT although the route had been written. kw_screen_push(0) is the F
     * handler's own way back (0xC006C218), so a pop-up raised below sits over the main screen, not over the list. */
    if (close) kw_screen_push(0);                              /* close the list first: see below                 */
    if (need) {
        /* Two things had to be learned here (rows P3 / P4, 2026-12-10). kw_popup only stores the index and posts
         * event 0xC, and the UI task draws the pop-up afterwards: fv_once.msg must therefore still be set when
         * this function returns, and fv_popup3 is what clears it (fv_gate.c). And the screen push has to come
         * first, because a push after the post takes the pending pop-up with it - with the push last, the text
         * was prepared, the event posted and nothing ever appeared. */
        fv_once.msg = fvp_need_text(need);
        kw_popup(3);
        kw_sound(0xA);                                         /* the stock handler's store beep (8) follows it    */
    }
}
/* kind 5's +8: the list's choice. ENT reaches it through the relocated table and calls it with the value alone
 * (Step 1 (b)); the band is the one the keys act on, as kind 3's setter does. Frank picks on band A only, so any
 * other band is left alone. */
/* A destination row: write the mode's own destination field, then apply the mode. The two happen in that
 * order because fv__mode_apply reloads the settings and recomputes what is still missing - with the
 * destination already stored, a row that completes the mode's requirements raises no "information missing"
 * pop-up, which is the whole point of picking from a list. */
/* A favourite row does exactly this too, with its own mode, number and M17 name: one press, one behaviour. */
static void fv__dest_apply(int mode, uint32_t value, const char *m17);

/* A WIRES-X row: band A to YSF on DG-ID 0 (the hotspot's WIRES-X gateway, option A), as the "YSF0" row does, then
 * arm the command for the next PTT press (arm/patch/fv_wx.c). Nothing is keyed here. Refused - list closed, nothing
 * written - while the DG-ID hang guard runs or a sent command is still unanswered; the pop-up says which. */
static void fv__wx_pick(int kind, uint32_t room)
{
    const char *m = fv_wx_refuse();
    if (m) kw_screen_push(0);
    else {
        fv__dest_apply(FVP_YSF, 0, "        ");
        m = fv_wx_arm(kind == FV_WX_ROW_DISC ? WX_CMD_DISC : kind == FV_WX_ROW_CONN ? WX_CMD_CONN : WX_CMD_DX, room);
    }
    fv_once.msg = m;
    kw_popup(3);
}

static void fv__dest_apply(int mode, uint32_t value, const char *m17)
{
    uint8_t v1[FVP_V1_LEN], e[FVP_EXT_LEN];
    fv_settings_load(v1, e);
    if (!fvp_ext_ok(e)) fvp_ext_defaults(e);
    switch (mode) {
    case FVP_DMR:  fvp_put(e + FVP_E_DMR_TG, 4, value & 0xFFFFFFu); break;   /* bit 31 clear = group call */
    case FVP_P25:  fvp_put(e + FVP_E_P25_TG, 2, value); break;
    case FVP_NXDN: fvp_put(e + FVP_E_NXDN_TG, 2, value); break;
    case FVP_YSF:  e[FVP_E_DGID] = (uint8_t)value; break;
    default:
        for (int i = 0; i < 8; i++) e[FVP_E_M17_DST + i] = (uint8_t)m17[i];
        break;
    }
    fv_settings_save(v1, e);
    fv_astat.dest_picks++;
    fv__mode_apply(mode, 1);
}

/* The same pick, reached from the CAT task instead of the keypad (fv_cat.c, "FK N<nn>").
 *
 * WHY THIS EXISTS. The destination list is a keypad screen, so until now every hardware test of a route had to
 * be driven by a person pressing DOWN and ENT - six handoffs for six modes, and no way to regression-test the
 * list on a real radio at all. This entry point calls fv_pick_set itself, so a host walks the whole list.
 *
 * It is NOT a transmit path: picking a row sets a route and a destination and nothing keys. Transmit stays
 * behind FK A / FK T / FK K and the in-radio ceiling, which is the arrangement the owner approved.
 *
 * ONLY FROM THE MAIN SCREEN. fv_pick_set writes the settings store and band A's working record, and the store
 * write runs in the CAT task while a menu editor would be writing from the UI task - the two-writers case
 * docs/USBMENU.md warns about for FK P. Refusing unless the radio is on screen 0 removes it outright rather
 * than documenting it.
 *
 * Like the keypad's list, it re-reads the favourites first (only on the main screen: with the list open, the UI
 * task owns the copy), so the row numbers a host sends are the rows the list would show if it opened now.
 *
 * Returns the row the picker now reports (0..count-1), or a negative refusal:
 *   -1 row out of range   -2 band B is the control band   -3 band A is not in a DV class   -4 a screen is open
 *   -5 the row is a group heading, which is not a destination */
int fv_pick_cat(int idx)
{
    fv_boot_check();
    if (*KW_SCREEN == 0) fv_fav_load();
    if (idx < 0 || idx >= fv_pick_count()) return -1;
    if (kw_ctl_band() != 0)                 return -2;
    if (fv_band_class(0) != KW_CLASS_DV)    return -3;
    if (*KW_SCREEN != 0)                    return -4;
    if (idx >= FV_ROW_DEST0 && fv_dest_tab[idx - FV_ROW_DEST0].mode == FVP_NONE) return -5;
    fv_pick_set(idx);
    fv_astat.cat_picks++;
    return fv_pick_get(0);
}

/* How many rows the list has, so a host can walk it without being told. */
int fv_pick_count(void) { return FV_ROW_DEST0 + FV_DEST_N; }

/* A group heading's ENT does nothing at all: no route, no store write, and - because nothing calls
 * kw_screen_push(0) - the list stays open with the cursor where it was, so ENT on a heading reads as "not a
 * choice" rather than as a choice that silently did nothing and closed. */
void fv_pick_set(int idx)
{
    fv_boot_check();
    if (idx < 0 || idx >= fv_pick_count()) return;
    if (kw_ctl_band() != 0 || fv_band_class(0) != KW_CLASS_DV) return;
    if (idx >= FV_ROW_DEST0) {
        const struct fv_dest *d = &fv_dest_tab[idx - FV_ROW_DEST0];
        if (d->mode == FVP_NONE) return;
        if (d->mode == FV_DEST_WX) { fv__wx_pick(d->txt, d->value); return; }
        fv__dest_apply(d->mode, d->value, fv_dest_txt[d->txt]);
        return;
    }
    if (idx >= FV_ROW_FAV0) {
        const struct fvf_fav *f = &fv_favs[idx - FV_ROW_FAV0];
        if (f->mode == FVF_WX) { fv__wx_pick(FV_WX_ROW_CONN, f->value); return; }
        fv__dest_apply(f->mode, f->value, f->m17);
        return;
    }
    fv__mode_apply(idx, 1);
}

/* hook: the mode step inside fn 0x44's handler (the BL to 0xC002CCC0 at 0xC00324AC; fn 0x44 is what the main
 * screen's MODE key posts, 0xC0051A7C). Every stock check in fn 0x44's chain has already passed when this runs,
 * and the handler writes its "done" result after it returns, so the only thing decided here is what the step does.
 *
 * What the stock step really is (read 2026-12-12 after the owner's radio would not come back to Frank; the message
 * 0xC002CCC0 posts, type 0x21021102, is handled by 0xC008D738 - found through the type table at 0xC0144F18):
 *
 *   mode = record byte 9 >> 4      (0 FM, 1 DV, 6 the DR pair's FM, 7 DR; 0xC0011F18)
 *   if (mode >= 6) mode -= 6;                                     the DR pair folds onto the plain pair
 *   mode = step(mode, band == 0 ? 1 : 5);                         0xC0027718: wrap at 1 on BAND A, at 5 on band B
 *   ... then corrections, of which three matter here:
 *   if (mode == 1 && !dv_allowed(range))  mode = band ? 2 : 0;    0xC00118E0: DV by frequency range and region
 *   if (mode == 0 && (byte9 & 8))         mode = 6;               0xC0011F5E: record flag bit 3
 *   if (mode == 1 && dvdr_select() == 0                           0xC0011E32: DV/DR Select, 1 = DV, 0 = DR
 *                 && dr_repeater() != 0xFFFF && ...) mode = 7;    0xC001717E: what the DR list has selected
 *
 * So BAND A's whole cycle is two entries, FM and DV - and when DV/DR Select says DR they are not FM and DV but
 * FM and *DR*. That is the owner's "FM to DR back to FM" exactly: the digital half of his cycle is mode 7, whose
 * class byte is 2 (DR), so the test below never saw KW_CLASS_DV and the Frank walk never started. Kenwood's user
 * manual says the same in one line - "Band A: FM/NFM -> DR (DV) -> (Returns to FM/NFM)", with DV/DR chosen in the
 * Digital Function Menu and not by this key. Band B is in FM on his radio (CAT: MD 1,0), so no other band was
 * ever holding DV - the first explanation, in chapter 39, was wrong.
 *
 * The step on DR therefore hands over to the firmware's own DV/DR switch (0xC008AD7E, the one the DR menu uses:
 * it writes class 3 and posts {1, 1}, which the handler above validates with 0xC0011950 and refuses with a beep
 * if the range says no). DR stays one press away, and the cycle on band A closes:
 *
 *     FM  ->  DR  ->  DV (Auto (D-STAR))  ->  DMR  ->  P25  ->  NXDN  ->  YSF  ->  M17  ->  [stock step]  ->  FM
 *
 * (with DV/DR Select = DV, or with no repeater selected in the DR list, the DR step never happens and the cycle
 *  is the shorter FM -> DV -> the five Frank modes -> FM, which is what the emulator runs by default)
 *
 * The five Frank modes are not classes - they are the same DV class with a different route in the working record,
 * which is what the picker writes - so the steps between them post nothing to the band chain at all: they write
 * the route and refresh the display, exactly as choosing that mode in the list does. Only the step that leaves
 * M17 hands over to the stock cycle, and it puts the route back to Auto first, so DV is always entered as Auto.
 * F + [*MHz] still opens the list and still jumps straight to any mode.
 *
 * Band B, and band A in any class but DV or DR, step as they always did. */
/* Both bands cannot be in D-STAR at once (TH-D74 chapter 35), and DR counts: band B in either class is a reason
 * not to ask for DV on band A. Returns the message to show, or 0 when band B is out of the way. */
static const char *fv_mode_b_holds(void)
{
    int b = fv_band_class(1);
    if (b == KW_CLASS_DV) return "FRANK: DV is on band B";
    if (b == KW_CLASS_DR) return "FRANK: DR is on band B";
    return 0;
}

void fv_mode_step(void)
{
    fv_boot_check();
    int cls = kw_ctl_band() == 0 ? fv_band_class(0) : -1;
    if (cls == KW_CLASS_DV) {
        int m = fv_route_mode(0);                              /* the MODE, not fv_pick_get's row - see above      */
        if (m < FVP_NONE || m > FVP_M17) m = FVP_NONE;         /* an unreadable route counts as Auto               */
        if (m != FVP_M17) { fv__mode_apply(m + 1, 0); return; }
        fv__mode_apply(FVP_NONE, 0);                           /* leaving DV: Auto, so the next DV starts there    */
        /* The lap came in from DR: give the owner's own DV/DR Select back. Only the setting byte, not the mode -
         * asking for mode 7 here would put the radio back INTO DR, and the step out of DR can be refused
         * (0xC008D738's step path bails on three conditions when the current mode is 7; the emulator's own
         * synthetic DR state hits one of them). That press would then land on DR instead of FM and the next
         * one would come back to DV: FM unreachable from the key, a worse fault than the one being fixed.
         * Writing the byte alone leaves this press stepping out of DV, which always works, and the setting is
         * read again at the next digital step - where it produces DR, exactly as it did before. */
        if (fv_once.mode_from_dr) {
            fv_once.mode_from_dr = 0;
            kw_dvdr_set(0);                                    /* DV/DR Select = DR, as it was found             */
        }
        orig_mode_step();
        return;
    }
    if (cls == KW_CLASS_DR) {                                  /* the DR half of band A's two-entry cycle          */
        const char *held = fv_mode_b_holds();
        if (held) {
            fv_once.mode_said = 1;
            fv_once.msg = held;
            kw_popup(3);
            orig_mode_step();                                  /* on to FM, as it always did                       */
            return;
        }
        /* The switch writes the class byte and only then asks for the mode, so a refusal would leave class DV
         * over mode DR. Ask the handler's own validator first (0xC0011950: band B not in DV or DR, and the
         * frequency range allows DV) and leave the press alone if the answer is no. */
        if (kw_mode_ok(0, 1) != 0) {
            fv_once.mode_said = 1;
            fv_once.msg = "FRANK: no DV on this band";
            kw_popup(3);
            orig_mode_step();
            return;
        }
        fv_astat.mode_dv++;
        fv_once.mode_from_dr = 1;                              /* remember to hand DR back when M17 is left        */
        kw_dvdr_toggle();                                      /* DR -> DV: the firmware's own switch              */
        kw_dvdr_after();
        return;                                                /* no stock step: this press IS the step            */
    }
    orig_mode_step();
}

/* hook: the MODE key's own dispatcher call on the main screen (BL at 0xC0051A88, 0xC0030A40(0x44, 1, &key);
 * descriptor 0's short-press table, key 0 -> 0xC0051A7C).
 *
 * Band A cannot enter DV while band B holds it: only one band may be in D-STAR at a time, and the stock firmware
 * says so in no way at all. Measured in the emulator with band B in DV: ten MODE presses on band A left it in FM,
 * with no display change and no message - fn 0x44's chain rejects the step before its handler runs, which is why
 * this has to sit at the key and not where fv_mode_step does. One MODE press on band B frees it.
 *
 * The stock step runs first either way: this only adds the explanation, and only when fv_mode_step has not
 * already given it (it runs inside the call below when the chain let the press through). */
void fv_mode_key(int fn, int kind, const uint8_t *key)
{
    fv_boot_check();
    fv_once.mode_said = 0;
    int a = kw_ctl_band() == 0 ? fv_band_class(0) : -1;        /* read before the step: the step is a posted event */
    const char *held = fv_mode_b_holds();
    orig_mode_key(fn, kind, key);
    if (!fv_once.mode_said && held && (a == KW_CLASS_FM || a == KW_CLASS_NFM || a == KW_CLASS_DR)) {
        fv_once.msg = held;
        kw_popup(3);
    }
}
