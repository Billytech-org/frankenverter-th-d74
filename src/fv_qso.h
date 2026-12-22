/* fv_qso.h - a Frank contact record, and the radio's own QSO-log line built from it.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 *
 * WHY THIS FORMAT AND NOT OURS. The TH-D74 already writes `KENWOOD/TH-D74/QSO_LOG/MMDDYYYY_HHMMSS.tsv` when
 * Menu 180 QSO Log is On: a 194-byte column header, then one 222-byte fixed-width tab-separated record per
 * contact, CRLF at the end. Everything that makes writing to a microSD hard - FAT, the controller, the file
 * name, a card that is absent or full - is already solved inside that path. What the radio does NOT do is log
 * a call it heard in Frank Mode, because to the rest of the firmware a Frank call is a D-STAR call with no
 * header (TH-D74 journey chapter 29 section 6: a DMR call through Frank left only the TX line, and a stock
 * D-STAR control did the same, so the radio logs no received calls at all in the emulator).
 *
 * So Frank writes ITS OWN LINES INTO THE RADIO'S OWN FILE, in the radio's own layout. The owner's log opens in
 * the same spreadsheet, in the same folder, with one file per session, and a DMR call appears beside a D-STAR
 * one with `DMR` in the Mode column instead of `DV`.
 *
 * THE LAYOUT IS MEASURED, TWICE. It was read out of the formatter at 0xC00453EA (every field is a memcpy to a
 * fixed offset followed by a tab), and then confirmed byte for byte against a file the emulated radio wrote on
 * 2026-12-16: tests/data/qso_stock_line.tsv, a stock DV key-up with Menu 180 On. Both agree on all 24 columns,
 * 23 tabs and the trailing CRLF. tests/sdline_test.c checks this header against that file, so a wrong offset
 * is a failed test rather than a wrong column in the owner's log.
 *
 * PADDING IS NUL, not space, because that is what Kenwood writes: `DV\0`, `N0CALL\0\0`, and whole empty fields
 * of NULs. Following it means one parser reads both kinds of line.
 */
#ifndef FV_QSO_H
#define FV_QSO_H
#include <stdint.h>

#define FV_QSO_TEXT   36                   /* a source call sign, or a decoded CW line, cut to fit           */
#define FV_QSO_CW     7                    /* a mode of its own, above FVP_DSTAR (6)                         */

#define FV_QSO_GROUP   0x01                /* the destination is a talkgroup, not a person                   */
#define FV_QSO_NOTIME  0x02                /* the radio's clock is not set: the timestamp is not a time      */
#define FV_QSO_CUT     0x04                /* the text did not fit                                           */
#define FV_QSO_TX      0x08                /* the radio transmitted this one. NOTHING SETS IT, and nothing
                                            * should: Frank writes no TX record, because the firmware's own
                                            * logger already writes one per key-up and a second would
                                            * double-log it. That line is CORRECTED instead - struct
                                            * fv_txid below, arm/patch/fv_sd.c fv_sd_stock. The flag stays
                                            * because the line builder reads it and a host parses it.     */
#define FV_QSO_SMETER  0x10                /* `smeter` holds a reading; without it the column stays empty    */

struct fv_qso {
    uint8_t  y, mo, d, h, mi, s;           /* RTC, decoded from BCD. y is the year less 2000                 */
    uint8_t  mode;                         /* FVP_DMR..FVP_DSTAR, or FV_QSO_CW                               */
    uint8_t  flags;                        /* FV_QSO_*                                                       */
    uint32_t src, dst;                     /* the identities as numbers; 0 when the mode has none            */
    uint32_t freq_hz;                      /* 0 when the frequency is not known - never a guessed one        */
    uint16_t frames, lost;                 /* voice frames received and lost, saturating                     */
    uint8_t  smeter;                       /* the radio's own S-meter level + 1, so 0 is "not read"           */
    char     text[FV_QSO_TEXT];
};

/* IS THERE ANYTHING IN THIS LINE? Band B in CW is necessary and not sufficient: a CW band with no signal on
   it is noise, noise slices into single elements, and single elements decode as E and T. Measured in the
   emulator on 2026-12-16 with band B stepped to CW and nothing playing - 31 records in a minute, every one of
   them "E E E E E E E E E E". On the screen that is a line the operator discounts at a glance; in the owner's
   log it is a contact record every few seconds, for as long as the radio is on.

   So a line has to say something. Every character of one or two elements - E T I A N M - is one noise can
   produce by accident; a character of three or more needs three consistent element lengths in a row, which
   noise does not sustain. Four characters with two of them solid is the bar. It is a heuristic and it is
   stated as one: a real exchange of nothing but "TEE" would not be logged, and the operator would still see
   it on the screen and in FK L. The alternative - every idle minute writing records - is worse, and the
   screen is deliberately NOT filtered, because an advisory line and an authoritative one have different
   costs for the same false positive (docs/LESSONS.md, 2026-12-16). */
static inline int fv_qso_cw_worth_logging(const char *l, uint32_t n)
{
    unsigned letters = 0, solid = 0;
    for (uint32_t i = 0; i < n; i++) {
        char c = l[i];
        if (c == ' ' || c == '\0') continue;
        letters++;
        if (c != 'E' && c != 'T' && c != 'I' && c != 'A' && c != 'N' && c != 'M') solid++;
    }
    return letters >= 4 && solid >= 2;
}

/* WHEN IS A DECODED LINE A CONTACT? The decoder keeps one rolling line and extends it character by character,
   so "the line stopped growing" is the only edge there is - and on its own it is not enough. Two failures,
   both measured in the emulator on 2026-12-16 rather than imagined:

     - an idle CW band decodes its own noise, so the line grows and stops over and over. 31 records in a
       minute, every one of them "E E E E E E E E E E". fv_qso_cw_worth_logging above is the answer to that.
     - a line that has stopped growing stays stopped. The first fix logged "stopped" as the edge and cleared
       its length, so the SAME text was logged again on the next pair of ticks: 22 copies of one poked line in
       six seconds. On a radio that is one record every fifth of a second for as long as the last decode sits
       on the screen, which is until the next transmission.

   So a line is a contact when it has been UNCHANGED for a settling time and is not the line already logged.
   The settle is why a word gap mid-transmission does not end a record: at 12 WPM a gap between words is about
   350 ms, and three seconds of nothing is a transmission that has finished. The signature is why a line that
   simply sits there is logged once.

   An emptied line clears the signature, so the same text sent again later is a second contact - which it is. */
struct fv_qso_cw {
    uint32_t last;                     /* the signature at the previous look                                */
    uint32_t hold;                     /* consecutive looks the line has been unchanged                     */
    uint32_t logged;                   /* the signature of the line already logged; 0 = none                */
};

static inline uint32_t fv_qso_sig(const char *l, uint32_t n)
{
    uint32_t h = 2166136261u;          /* FNV-1a: cheap, and nothing here depends on it being a good hash    */
    for (uint32_t i = 0; i < n; i++) { h ^= (unsigned char)l[i]; h *= 16777619u; }
    return h | 1u;                     /* never 0: 0 means "nothing logged yet"                              */
}

/* One look at the line. Returns 1 exactly once per settled, worthwhile, not-already-logged line. */
static inline int fv_qso_cw_tick(struct fv_qso_cw *t, const char *l, uint32_t n, uint32_t settle)
{
    uint32_t sig;
    if (n == 0) { t->last = 0; t->hold = 0; t->logged = 0; return 0; }
    sig = fv_qso_sig(l, n);
    if (sig != t->last) { t->last = sig; t->hold = 0; return 0; }
    if (++t->hold != settle) return 0;                  /* == , so exactly one look qualifies               */
    if (sig == t->logged || !fv_qso_cw_worth_logging(l, n)) return 0;
    t->logged = sig;
    return 1;
}

/* ------------------------------------------------------------------ the radio's line */
#define FV_TSV_LEN  222                    /* one record, CRLF included - the length the firmware passes     */

/* Every column, in order: offset in the record, width, and the name the header gives it. The tab that follows
 * a column sits at off+width, which is how the table is checked: 23 tabs, then CRLF at 220. */
#define FV_TSV_TXRX     0,  2
#define FV_TSV_DATE     3,  16             /* "YYYY/MM/DD HH:MM" - no seconds, as the radio writes it        */
#define FV_TSV_FREQ     0x14, 11           /* "446.550.000" - dots, not commas                               */
#define FV_TSV_MODE     0x20, 3
#define FV_TSV_MYLAT    0x24, 12
#define FV_TSV_MYLON    0x31, 13
#define FV_TSV_MYALT    0x3F, 9
#define FV_TSV_POWER    0x49, 5
#define FV_TSV_SMETER   0x4F, 1
#define FV_TSV_CALLER   0x51, 8
#define FV_TSV_MEMO     0x5A, 4
#define FV_TSV_CALLED   0x5F, 8
#define FV_TSV_RPT1     0x68, 8
#define FV_TSV_RPT2     0x71, 8
#define FV_TSV_MESSAGE  0x7A, 20
#define FV_TSV_RPTCTL   0x8F, 10
#define FV_TSV_BK       0x9A, 2
#define FV_TSV_EMR      0x9D, 3
#define FV_TSV_FASTDATA 0xA1, 6
#define FV_TSV_LAT      0xA8, 12
#define FV_TSV_LON      0xB5, 13
#define FV_TSV_ALT      0xC3, 9
#define FV_TSV_COURSE   0xCD, 4
#define FV_TSV_SPEED    0xD2, 10

static const uint16_t fv_tsv_cols[24][2] = {
    {FV_TSV_TXRX}, {FV_TSV_DATE}, {FV_TSV_FREQ}, {FV_TSV_MODE}, {FV_TSV_MYLAT}, {FV_TSV_MYLON},
    {FV_TSV_MYALT}, {FV_TSV_POWER}, {FV_TSV_SMETER}, {FV_TSV_CALLER}, {FV_TSV_MEMO}, {FV_TSV_CALLED},
    {FV_TSV_RPT1}, {FV_TSV_RPT2}, {FV_TSV_MESSAGE}, {FV_TSV_RPTCTL}, {FV_TSV_BK}, {FV_TSV_EMR},
    {FV_TSV_FASTDATA}, {FV_TSV_LAT}, {FV_TSV_LON}, {FV_TSV_ALT}, {FV_TSV_COURSE}, {FV_TSV_SPEED},
};

/* Mode names, three characters, indexed FVP_NONE..FV_QSO_CW. NXDN is "NXD" because the column is three wide -
 * the same cut Kenwood's own three-character column forces on every mode name. */
static const char fv_tsv_mode[8][4] = { "", "DMR", "P25", "NXD", "YSF", "M17", "DV", "CW" };

static inline void fv_tsv_put(char *line, unsigned off, unsigned width, const char *s, unsigned n)
{
    unsigned i;
    for (i = 0; i < n && i < width && s[i]; i++)
        line[off + i] = s[i];
}

/* An unsigned decimal, left-aligned in the field, as the radio writes its own numbers. Nothing is written when
 * it does not fit: a truncated identity is a wrong identity. */
static inline void fv_tsv_u32(char *line, unsigned off, unsigned width, uint32_t v)
{
    char tmp[11];
    unsigned n = 0, i;
    do { tmp[n++] = (char)('0' + v % 10u); v /= 10u; } while (v);
    if (n > width) return;
    for (i = 0; i < n; i++) line[off + i] = tmp[n - 1 - i];
}

/* THE S METER, in the one character the column holds, written exactly as the radio writes it. Kenwood's own
 * formatter (0xC0045D74) is `level ? level * 2 + 0x2F : '0'`, so levels 1..5 print 1, 3, 5, 7 and 9 - the odd
 * S-units of a five-segment meter - and level 0 prints 0. Anything above 5 would print punctuation, so it is
 * clamped: a log that says S9 for a reading off the top of the scale is wrong by less than one that says ';'.
 * The level itself comes from the radio, not from us: fv_log.c reads it through Kenwood's own 0xC0062D90, the
 * function the CAT `SM` command uses, so Frank's column and the radio's own column mean the same thing. */
#define FV_SM_MAX 5
static inline char fv_qso_smeter_char(unsigned level)
{
    if (level > FV_SM_MAX) level = FV_SM_MAX;
    return level ? (char)(level * 2u + 0x2Fu) : '0';
}

static inline void fv_tsv_2d(char *p, unsigned v)
{
    p[0] = (char)('0' + (v / 10u) % 10u);
    p[1] = (char)('0' + v % 10u);
}

/* WHAT THE RADIO'S OWN TX LINE SHOULD HAVE SAID. Frank rides the D-STAR transmitter, so every Frank key-up
 * makes the stock logger write a TX line - with "DV" in the Mode column, the D-STAR route fields in Caller
 * and Called, and the Frank mark "FRANK  G" in RPT2, because that is what the working record holds. Frank
 * does not add a second line (that would double-log the transmission); it corrects that one, in place,
 * between the firmware's line builder and the firmware's writer. This is what the key-up left behind for it:
 * the mode it actually went out in, and the two identities, already formatted to the column width.
 *
 * An EMPTY string means "leave the radio's own value alone", which is right for the modes whose identity IS
 * a call sign: YSF's Caller really is MY, and M17's source really is MY. mode 0 means the last transmission
 * was not Frank's, and the fix-up is skipped. arm/patch/fv_gate.c fills it; arm/patch/fv_sd.c spends it. */
#define FV_TXID_N 8                            /* the Caller and Called columns are eight wide           */
struct fv_txid {
    uint8_t mode;                              /* FVP_DMR..FV_QSO_CW; 0 = not Frank's                    */
    char    caller[FV_TXID_N], called[FV_TXID_N];
};

/* Build one record. `out` must hold FV_TSV_LEN bytes; every byte is written, so no clearing is needed first.
 * Returns FV_TSV_LEN. */
static inline int fv_qso_tsv(const struct fv_qso *q, char *out)
{
    unsigned i;
    for (i = 0; i < FV_TSV_LEN; i++) out[i] = 0;
    for (i = 0; i < 24; i++) {
        unsigned end = (unsigned)fv_tsv_cols[i][0] + fv_tsv_cols[i][1];
        if (end < FV_TSV_LEN - 2) out[end] = '\t';
    }
    out[FV_TSV_LEN - 2] = '\r';
    out[FV_TSV_LEN - 1] = '\n';

    fv_tsv_put(out, 0, 2, (q->flags & FV_QSO_TX) ? "TX" : "RX", 2);

    /* The date, or nothing at all. An unpowered clock parks at 2020-01-01 and the firmware calls the time
     * unset; a log that admits it has no date can be fixed by hand, one that quietly says 2020 cannot. */
    if (!(q->flags & FV_QSO_NOTIME)) {
        char *p = out + 3;
        p[0] = '2'; p[1] = '0';
        fv_tsv_2d(p + 2, q->y);
        p[4] = '/'; fv_tsv_2d(p + 5, q->mo);
        p[7] = '/'; fv_tsv_2d(p + 8, q->d);
        p[10] = ' '; fv_tsv_2d(p + 11, q->h);
        p[13] = ':'; fv_tsv_2d(p + 14, q->mi);
    }

    /* 446550000 -> "446.550.000". Nothing when the frequency is not known, and nothing when the megahertz
     * part needs a fourth digit: the column is eleven wide, and a twelfth character would land on the tab
     * that ends it. This radio tops out at 524 MHz, so no real reading reaches that, but a corrupt word read
     * out of RAM would - and a record that silently ran into the next column is worse than one with no
     * frequency in it. */
    if (q->freq_hz && q->freq_hz < 1000000000u) {
        char *p = out + 0x14;
        uint32_t mhz = q->freq_hz / 1000000u, khz = (q->freq_hz / 1000u) % 1000u, hz = q->freq_hz % 1000u;
        unsigned n = 0;
        char tmp[4];
        do { tmp[n++] = (char)('0' + mhz % 10u); mhz /= 10u; } while (mhz && n < 4);
        for (i = 0; i < n; i++) p[i] = tmp[n - 1 - i];
        p[n] = '.';
        fv_tsv_2d(p + n + 1, khz / 10u); p[n + 3] = (char)('0' + khz % 10u);
        p[n + 4] = '.';
        fv_tsv_2d(p + n + 5, hz / 10u); p[n + 7] = (char)('0' + hz % 10u);
    }

    fv_tsv_put(out, 0x20, 3, fv_tsv_mode[q->mode < 8 ? q->mode : 0], 3);

    /* The S Meter column, when there is a reading. RF Power is deliberately LEFT EMPTY on these lines: it
     * describes a transmission, and every line Frank writes itself is a reception, so a number there would
     * be the operator's own power setting masquerading as something about the contact. The radio's own TX
     * lines carry both, and since 2026-12-16 those say the right mode too (arm/patch/fv_sd.c, fv_sd_stock). */
    if (q->flags & FV_QSO_SMETER)
        out[0x4F] = fv_qso_smeter_char((unsigned)q->smeter - 1u);

    /* Caller and Called. A mode with numeric identities puts the numbers here, because that is what the owner
     * will search the log for; a call sign the DSP decoded goes in Message beside it rather than instead of
     * it. A mode whose identity IS a call sign (YSF, M17, D-STAR) puts the call sign in Caller. */
    if (q->mode == FV_QSO_CW) {
        fv_tsv_put(out, 0x7A, 20, q->text, FV_QSO_TEXT);
    } else if (q->src || q->dst) {
        if (q->src) fv_tsv_u32(out, 0x51, 8, q->src);
        if (q->dst) {
            if (q->flags & FV_QSO_GROUP) {
                out[0x5F] = 'T'; out[0x60] = 'G';
                fv_tsv_u32(out, 0x61, 6, q->dst);
            } else {
                fv_tsv_u32(out, 0x5F, 8, q->dst);
            }
        }
        fv_tsv_put(out, 0x7A, 20, q->text, FV_QSO_TEXT);
    } else {
        fv_tsv_put(out, 0x51, 8, q->text, FV_QSO_TEXT);
    }
    return FV_TSV_LEN;
}

#endif /* FV_QSO_H */
