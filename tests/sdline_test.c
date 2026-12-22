/* sdline_test - Frank's QSO-log line against a line the radio actually wrote.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 *
 * The layout in src/fv_qso.h was read out of the stock formatter at 0xC00453EA. That is a derivation, and a
 * derivation agreeing with itself proves nothing (docs/LESSONS.md). tests/data/qso_stock_line.tsv is the
 * other half: 416 bytes the emulated radio wrote to a microSD card on 2026-12-16 with Menu 180 QSO Log On and
 * a stock DV key-up - a 194-byte column header and one 222-byte record. Every structural claim this test
 * makes is checked against THAT file, not against the table it is testing.
 *
 * Build: make build/sdline_test && build/sdline_test
 */
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <stdint.h>

#include "../src/fv_pick.h"
#include "../src/fv_qso.h"

static int fails;
static void check(int ok, const char *what)
{
    printf("%s %s\n", ok ? "PASS" : "FAIL", what);
    if (!ok) fails++;
}

/* The field as the radio would read it: up to the field's width, stopping at the first NUL. */
static void field(const char *line, int i, char *out)
{
    unsigned off = fv_tsv_cols[i][0], w = fv_tsv_cols[i][1], j;
    for (j = 0; j < w && line[off + j]; j++) out[j] = line[off + j];
    out[j] = 0;
}

static int field_is(const char *line, int i, const char *want)
{
    char got[32];
    field(line, i, got);
    if (strcmp(got, want)) printf("     column %d: wanted \"%s\", got \"%s\"\n", i, want, got);
    return !strcmp(got, want);
}

int main(void)
{
    static const char *NAMES[24] = {
        "TX/RX", "Date", "Frequency", "Mode", "My Latitude", "My Longitude", "My Altitude", "RF Power",
        "S Meter", "Caller", "Memo", "Called", "RPT1", "RPT2", "Message", "Repeater Control", "BK", "EMR",
        "Fast Data", "Latitude", "Longitude", "Altitude", "Course", "Speed" };
    char stock[512];
    FILE *f = fopen("tests/data/qso_stock_line.tsv", "rb");
    if (!f) { printf("FAIL cannot open tests/data/qso_stock_line.tsv (run from the repository root)\n"); return 1; }
    size_t n = fread(stock, 1, sizeof stock, f);
    fclose(f);
    check(n == 416, "the captured file is 416 bytes: a 194-byte header and one 222-byte record");
    const char *hdr = stock, *line = stock + 194;

    /* ---------------------------------------------------------------- 1. the layout, against the capture */
    check(hdr[192] == '\r' && hdr[193] == '\n', "the header ends CRLF");
    check(line[FV_TSV_LEN - 2] == '\r' && line[FV_TSV_LEN - 1] == '\n', "the record ends CRLF at 220");

    int tabs_ok = 1, names_ok = 1, hpos = 0;
    for (int i = 0; i < 24; i++) {
        unsigned end = (unsigned)fv_tsv_cols[i][0] + fv_tsv_cols[i][1];
        if (i < 23 && line[end] != '\t') { printf("     column %d (%s): no tab at %u\n", i, NAMES[i], end); tabs_ok = 0; }
        if (i == 23 && line[end] != '\r') tabs_ok = 0;
        /* and the header's own column names arrive in the same order */
        int len = (int)strlen(NAMES[i]);
        if (memcmp(hdr + hpos, NAMES[i], (size_t)len) || hdr[hpos + len] != '\t') names_ok = 0;
        hpos += len + 1;
    }
    check(tabs_ok, "every one of the 24 columns ends where the captured record puts its tab");
    check(names_ok, "the captured header names the same 24 columns in the same order");
    check(hpos == 192, "the 24 names and their tabs account for the whole header");

    /* The captured record's own contents, read through the table being tested. If an offset were wrong these
     * would come out as fragments of their neighbours. */
    check(field_is(line, 0, "TX"), "captured: TX/RX = TX");
    check(field_is(line, 1, "2026/12/16 17:57"), "captured: Date = 2026/12/16 17:57");
    check(field_is(line, 2, "144.000.000"), "captured: Frequency = 144.000.000");
    check(field_is(line, 3, "DV"), "captured: Mode = DV");
    check(field_is(line, 7, "HIGH"), "captured: RF Power = HIGH");
    check(field_is(line, 9, "N0CALL"), "captured: Caller = N0CALL");
    check(field_is(line, 11, "CQCQCQ  "), "captured: Called = CQCQCQ (space padded by the radio)");
    check(field_is(line, 12, "DIRECT  "), "captured: RPT1 = DIRECT");
    check(field_is(line, 18, "Normal"), "captured: Fast Data = Normal");

    /* ---------------------------------------------------------------- 2. a DMR call */
    char out[FV_TSV_LEN];
    struct fv_qso q;
    memset(&q, 0, sizeof q);
    q.y = 26; q.mo = 12; q.d = 16; q.h = 17; q.mi = 57; q.s = 54;
    q.mode = FVP_DMR;
    q.flags = FV_QSO_GROUP;
    q.src = 3112345; q.dst = 91;
    q.freq_hz = 446550000u;
    strcpy(q.text, "N0TEST");
    check(fv_qso_tsv(&q, out) == FV_TSV_LEN, "a record is 222 bytes");

    int same_shape = 1;
    for (int i = 0; i < 24; i++) {
        unsigned end = (unsigned)fv_tsv_cols[i][0] + fv_tsv_cols[i][1];
        if (out[end] != line[end]) same_shape = 0;
    }
    check(same_shape && out[220] == '\r' && out[221] == '\n',
          "ours puts its tabs and its CRLF exactly where the radio's record has them");

    check(field_is(out, 0, "RX"), "DMR: a heard call is RX");
    check(field_is(out, 1, "2026/12/16 17:57"), "DMR: the date is the radio's own format, no seconds");
    check(field_is(out, 2, "446.550.000"), "DMR: 446550000 Hz reads 446.550.000");
    check(field_is(out, 3, "DMR"), "DMR: the Mode column says DMR, not DV");
    check(field_is(out, 9, "3112345"), "DMR: Caller is the source ID");
    check(field_is(out, 11, "TG91"), "DMR: Called is the talkgroup");
    check(field_is(out, 14, "N0TEST"), "DMR: a decoded call sign goes in Message, beside the ID, not over it");

    /* A private call is a number, not a talkgroup. */
    q.flags = 0; q.dst = 3150001;
    fv_qso_tsv(&q, out);
    check(field_is(out, 11, "3150001"), "DMR: a private call puts the destination ID in Called with no TG");

    /* ------------------------------------------------- 2b. the S meter, in the radio's own one character */
    /* Kenwood's own formatter is 0xC0045D74: `level ? level * 2 + 0x2F : '0'`. Levels 1..5 are the odd units
       of a five-segment meter; the formula is what proves the range, because a level of 6 would print
       punctuation into Kenwood's own log. */
    check(field_is(out, 8, ""), "no reading: the S Meter column is empty, not a zero that means S0");
    static const char *units[] = { "0", "1", "3", "5", "7", "9" };
    int sm_ok = 1;
    for (unsigned lv = 0; lv <= 5; lv++) {
        q.flags = FV_QSO_SMETER;
        q.smeter = (uint8_t)(lv + 1);
        fv_qso_tsv(&q, out);
        if (!field_is(out, 8, units[lv])) sm_ok = 0;
    }
    check(sm_ok, "levels 0 to 5 read 0, 1, 3, 5, 7 and 9 - the radio's own formula");
    q.smeter = 9 + 1;
    fv_qso_tsv(&q, out);
    check(field_is(out, 8, "9") && out[0x50] == '\t',
          "a level above the scale is clamped to S9, never punctuation, and never over the tab");
    check(field_is(out, 7, ""),
          "RF Power stays EMPTY on a line of ours: it describes a transmission and these are receptions");
    q.flags = FV_QSO_GROUP; q.smeter = 0; q.dst = 91;

    /* ---------------------------------------------------------------- 3. the clock, and what it is not */
    q.flags = FV_QSO_NOTIME;
    fv_qso_tsv(&q, out);
    check(field_is(out, 1, ""), "an unset clock leaves Date EMPTY rather than writing 2020");
    check(field_is(out, 3, "DMR"), "an unset clock costs the record nothing else");

    /* ---------------------------------------------------------------- 4. CW */
    memset(&q, 0, sizeof q);
    q.y = 26; q.mo = 12; q.d = 16; q.h = 9; q.mi = 5;
    q.mode = FV_QSO_CW;
    q.freq_hz = 14060000u;
    strcpy(q.text, "CQ CQ DE N0TEST N0TEST K");
    fv_qso_tsv(&q, out);
    check(field_is(out, 3, "CW"), "CW: the Mode column says CW");
    check(field_is(out, 2, "14.060.000"), "CW: 14.060 MHz is ten characters, as the radio writes two-digit MHz");
    check(field_is(out, 14, "CQ CQ DE N0TEST N0TE"), "CW: the decoded line fills Message and is cut at 20, not past it");
    check(field_is(out, 9, ""), "CW: Caller is empty - a decoded line names nobody the radio can vouch for");

    /* ---------------------------------------------------------------- 5. a call sign mode */
    memset(&q, 0, sizeof q);
    q.mode = FVP_YSF; q.flags = FV_QSO_NOTIME;
    strcpy(q.text, "N0TEST");
    fv_qso_tsv(&q, out);
    check(field_is(out, 9, "N0TEST"), "YSF: with no numeric identity the call sign is the Caller");
    check(field_is(out, 3, "YSF"), "YSF: the Mode column says YSF");

    /* ---------------------------------------------------------------- 6. nothing overflows its column */
    memset(&q, 0, sizeof q);
    q.mode = FVP_NXDN; q.src = 99999999u; q.dst = 999999u; q.flags = FV_QSO_GROUP;
    q.freq_hz = 524000000u;                      /* the top of this radio's receive range */
    for (int i = 0; i < FV_QSO_TEXT; i++) q.text[i] = 'X';
    q.text[FV_QSO_TEXT - 1] = 0;
    q.y = 99; q.mo = 12; q.d = 31; q.h = 23; q.mi = 59;
    fv_qso_tsv(&q, out);
    int clean = 1;
    for (int i = 0; i < 24; i++) {
        unsigned end = (unsigned)fv_tsv_cols[i][0] + fv_tsv_cols[i][1];
        if (i < 23 && out[end] != '\t') clean = 0;
    }
    check(clean && out[220] == '\r' && out[221] == '\n',
          "the widest value in every column still leaves all 23 tabs and the CRLF in place");
    check(field_is(out, 9, "99999999"), "an eight-digit source ID fits the Caller column exactly");
    check(field_is(out, 11, "TG999999"), "TG plus six digits fits the Called column exactly");
    check(field_is(out, 2, "524.000.000"), "524 MHz, the top of the radio's range, is eleven characters");

    /* A frequency that cannot be written in eleven characters is left out, for the same reason an over-long
     * identity is: it would run into the next column. 1299999999 Hz is not a frequency this radio can reach,
     * so the only way to see one is a bad read - which is exactly when a log must not invent a band. */
    q.freq_hz = 1299999999u;
    fv_qso_tsv(&q, out);
    check(field_is(out, 2, ""), "a four-digit-MHz reading is omitted rather than written over the next tab");
    check(out[0x1F] == '\t', "and the tab after Frequency is still there");

    /* A source ID that does NOT fit is left out rather than cut: half an identity is a wrong identity. */
    q.src = 999999999u;
    fv_qso_tsv(&q, out);
    check(field_is(out, 9, ""), "a nine-digit source ID is omitted, not truncated to eight");

    /* ---------------------------------------------------------------- 7. which CW lines are worth logging */
    /* The exact line the emulator's idle CW band produced 31 times in a minute on 2026-12-16. */
    const char *noise = "E E E E E E E E E E";
    check(!fv_qso_cw_worth_logging(noise, (uint32_t)strlen(noise)),
          "a line of nothing but E's is noise and is not logged");
    check(!fv_qso_cw_worth_logging("T E T T E", 9), "and so is a line of E's and T's");
    check(!fv_qso_cw_worth_logging("", 0), "an empty line is not logged");
    check(!fv_qso_cw_worth_logging("E", 1), "nor is one character");
    check(fv_qso_cw_worth_logging("CQ DE N0TEST", 12), "a call for CQ is logged");
    check(fv_qso_cw_worth_logging("SOS", 3) == 0, "SOS alone is three characters - under the four-character bar");
    check(fv_qso_cw_worth_logging("SOS SOS", 7), "SOS SOS clears it");
    check(fv_qso_cw_worth_logging("599 TU", 6), "a signal report is logged");
    check(!fv_qso_cw_worth_logging("TEE", 3), "the heuristic's own cost, written down: TEE is not logged");

    /* ---------------------------------------------------------------- 8. one record per transmission */
    /* Both failures this state machine exists for were measured, so both are here as tests. */
    struct fv_qso_cw t;
    memset(&t, 0, sizeof t);
    const unsigned SETTLE = 30;
    int logged = 0;

    /* A line that arrives and then sits there for a minute: ONE record. The first version logged 22 copies
     * of one line in six seconds, because it treated "stopped growing" as the edge and then forgot. */
    for (int i = 0; i < 600; i++) logged += fv_qso_cw_tick(&t, "CQ DE N0TEST", 12, SETTLE);
    check(logged == 1, "a line that sits on the screen for a minute is ONE contact");

    /* It is logged at the settle, not before: a word gap mid-transmission must not end the record. */
    memset(&t, 0, sizeof t);
    int at = -1;
    for (int i = 0; i < 100; i++)
        if (fv_qso_cw_tick(&t, "CQ DE N0TEST", 12, SETTLE)) { at = i; break; }
    check(at == (int)SETTLE, "and it is logged on the settling look, not the first still one");

    /* More characters arrive: that is a new line, and a second record once it settles. */
    logged = 0;
    for (int i = 0; i < 100; i++) logged += fv_qso_cw_tick(&t, "CQ DE N0TEST K", 14, SETTLE);
    check(logged == 1, "the line growing and settling again is a second contact");

    /* The line empties and the same text comes back: that is a new transmission, so it logs again. */
    fv_qso_cw_tick(&t, "", 0, SETTLE);
    logged = 0;
    for (int i = 0; i < 100; i++) logged += fv_qso_cw_tick(&t, "CQ DE N0TEST K", 14, SETTLE);
    check(logged == 1, "the same text after the line empties is a new contact, not a duplicate");

    /* And noise never settles into one, however long it sits. */
    memset(&t, 0, sizeof t);
    logged = 0;
    for (int i = 0; i < 600; i++) logged += fv_qso_cw_tick(&t, "E E E E E E", 11, SETTLE);
    check(logged == 0, "a settled line of E's is still not a contact");

    printf(fails ? "\n%d FAILED\n" : "\nall passed\n", fails);
    return fails ? 1 : 0;
}
