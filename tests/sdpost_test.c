/* sdpost_test - the microSD QSO writer, compiled from the file that runs on the radio.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 *
 * tests/sdline_test.c checks the LINE against a file the radio wrote. This one checks the MESSAGE: it
 * compiles arm/patch/fv_sd.c itself, with the three stock bytes and the two stock message calls pointed at
 * the test's own, and inspects every byte the radio would hand to task 18.
 *
 * What is checked here is everything that is a decision rather than a layout:
 *   - nothing is written with no card, with Menu 180 Off, or when the message pool is empty, and each of
 *     those is counted separately rather than lumped into one "failed";
 *   - the column header goes in once per file, before the first record, and the "header still to come" byte
 *     is cleared only after the message is away - a failed post must leave a file whose first row is a
 *     record impossible;
 *   - the message itself: destination 18, command 0x01200601, a twelve-byte payload of pointer, length and
 *     flag, exactly as 0xC003BADA builds it;
 *   - the line buffers rotate, because the message carries a POINTER and task 18 reads it after we return.
 *
 * Build: make build/sdpost_test && build/sdpost_test
 */
#include <stdio.h>
#include <string.h>
#include <stdint.h>

#include "../src/fv_pick.h"
#include "../src/fv_qso.h"

/* ---------------------------------------------------------------- the seam arm/patch/fv_sd.c compiles against */
uint8_t fv_sd_t_card, fv_sd_t_logon, fv_sd_t_hdr;
const char fv_sd_t_header[194] = "TX/RX\tDate\t...";

#define MSGS 16
static struct { uint16_t to, dest, paylen; uint32_t cmd, ptr, len; uint8_t flag; } posted[MSGS];
static int nposted;
static int alloc_fails;                 /* the pool is empty for this many more calls */
static int send_fails;
static uint8_t blocks[MSGS][0x18];
static int nalloc, nfreed_never;

int kw_cur_task(void) { return 0x0F; }

/* The firmware's own QSO writer, 0xC00455D0, which the hook at 0xC00452E4 calls through us. */
static char wrote[8][FV_TSV_LEN];
static int nwrote;
void orig_qso_write(char *line)
{
    if (nwrote < 8) memcpy(wrote[nwrote], line, FV_TSV_LEN);
    nwrote++;
}

int kw_msg_alloc_nw(int task, unsigned size, void **out)
{
    (void)task;
    if (alloc_fails > 0) { alloc_fails--; *out = (void *)(uintptr_t)-1; return 1; }
    if (nalloc >= MSGS || size > sizeof blocks[0]) { *out = 0; return 1; }
    memset(blocks[nalloc], 0xAA, sizeof blocks[0]);     /* so "we wrote every field" is a real claim */
    *out = blocks[nalloc++];
    return 0;
}

int kw_msg_send_nw(int task, void *msg)
{
    const uint8_t *b = msg;
    if (send_fails > 0) { send_fails--; nfreed_never++; return 1; }
    if (nposted >= MSGS) return 1;
    posted[nposted].to = (uint16_t)(b[0] | b[1] << 8);
    posted[nposted].dest = (uint16_t)(b[2] | b[3] << 8);
    posted[nposted].cmd = (uint32_t)(b[4] | b[5] << 8 | b[6] << 16 | (uint32_t)b[7] << 24);
    posted[nposted].paylen = (uint16_t)(b[0x0A] | b[0x0B] << 8);
    posted[nposted].ptr = (uint32_t)(b[0x0C] | b[0x0D] << 8 | b[0x0E] << 16 | (uint32_t)b[0x0F] << 24);
    posted[nposted].len = (uint32_t)(b[0x10] | b[0x11] << 8 | b[0x12] << 16 | (uint32_t)b[0x13] << 24);
    posted[nposted].flag = b[0x14];
    nposted++;
    (void)task;
    return 0;
}

#define FV_SD_HOST_TEST 1
#include "../arm/patch/fv_sd.c"

/* The radio is 32-bit and the message field is a u32; this host is not, so a pointer read back out of a
   message is compared as the low 32 bits rather than cast back into a pointer. */
#define PTR32(p) ((uint32_t)(uintptr_t)(p))

/* ---------------------------------------------------------------- the test */
static int fails;
/* A stock DV TX line as the firmware's own builder leaves it: the tabs, the CRLF, and the columns a D-STAR
   key-up fills. Rebuilt before every case, because fv_sd_stock corrects the line IN PLACE. */
static void mkline(char *line)
{
    unsigned i;
    memset(line, 0, FV_TSV_LEN);
    for (i = 0; i < 24; i++) {
        unsigned end = (unsigned)fv_tsv_cols[i][0] + fv_tsv_cols[i][1];
        if (end < FV_TSV_LEN - 2) line[end] = '\t';
    }
    line[FV_TSV_LEN - 2] = '\r';
    line[FV_TSV_LEN - 1] = '\n';
    memcpy(line + 0x00, "TX", 2);
    memcpy(line + 0x20, "DV", 2);
    memcpy(line + 0x49, "HIGH", 4);
    line[0x4F] = '3';
    memcpy(line + 0x51, "N0CALL", 6);
    memcpy(line + 0x5F, "CQCQCQ", 6);
    memcpy(line + 0x68, "DIRECT", 6);
    memcpy(line + 0x71, "FRANK  G", 8);         /* the Frank mark, which is what a Frank route leaves here */
}

static char *col(const char *line, unsigned off, unsigned width, char *out)
{
    unsigned i;
    for (i = 0; i < width; i++) out[i] = line[off + i];
    out[width] = 0;
    return out;
}
static void check(int ok, const char *what)
{
    printf("%s %s\n", ok ? "PASS" : "FAIL", what);
    if (!ok) fails++;
}

static struct fv_qso rec(uint32_t src)
{
    struct fv_qso q;
    memset(&q, 0, sizeof q);
    q.y = 26; q.mo = 12; q.d = 16; q.h = 12; q.mi = 0;
    q.mode = FVP_DMR;
    q.flags = FV_QSO_GROUP;
    q.src = src;
    q.dst = 91;
    q.freq_hz = 446550000u;
    return q;
}

static void reset(int card, int logon, int hdr)
{
    fv_sd_t_card = (uint8_t)card;
    fv_sd_t_logon = (uint8_t)logon;
    fv_sd_t_hdr = (uint8_t)hdr;
    nposted = nalloc = alloc_fails = send_fails = nfreed_never = 0;
    fv_sd_lines = fv_sd_hdrs = fv_sd_nocard = fv_sd_nomsg = 0;
    sd_slot = 0;
}

int main(void)
{
    struct fv_qso q = rec(3112345);

    /* ------------------------------------------------------------ 1. the three refusals */
    reset(0, 1, 1);
    check(fv_sd_write(&q) < 0 && nposted == 0, "no card: nothing is posted");
    check(fv_sd_nocard == 1 && fv_sd_nomsg == 0 && fv_sd_lines == 0, "no card: counted as nocard and nothing else");
    check(fv_sd_t_hdr == 1, "no card: the header is still owed, so the next file still gets one");
    check(!fv_sd_ready(), "no card: fv_sd_ready says so");

    reset(2, 0, 1);
    check(fv_sd_write(&q) < 0 && nposted == 0, "Menu 180 Off: nothing is posted");
    check(fv_sd_nocard == 0, "Menu 180 Off is the owner's choice, not a card fault, and is not counted as one");
    check(!fv_sd_ready(), "Menu 180 Off: fv_sd_ready says so");

    reset(2, 1, 1);
    check(fv_sd_ready(), "a mounted card with Menu 180 On is ready");
    alloc_fails = 99;
    check(fv_sd_write(&q) < 0 && nposted == 0, "an empty message pool: nothing is posted");
    check(fv_sd_nomsg == 1 && fv_sd_lines == 0, "an empty message pool is counted as nomsg");
    check(fv_sd_t_hdr == 1, "a failed header post leaves the header owed - never a file that starts with a record");

    /* ------------------------------------------------------------ 2. the first write: header, then record */
    reset(2, 1, 1);
    check(fv_sd_write(&q) == 0, "the first write succeeds");
    check(nposted == 2, "the first write posts two messages: the column header and the record");
    check(posted[0].len == 194 && posted[0].flag == 1, "the header is 194 bytes with flag 1 (start the file)");
    check(posted[0].ptr == PTR32(fv_sd_t_header), "the header is the firmware's own column names");
    check(posted[1].len == FV_TSV_LEN && posted[1].flag == 0, "the record is 222 bytes with flag 0 (append)");
    check(fv_sd_t_hdr == 0, "the header is not owed again");
    check(fv_sd_hdrs == 1 && fv_sd_lines == 1, "one header and one line are counted");

    for (int i = 0; i < 2; i++) {
        check(posted[i].dest == 0x12, "the message goes to task 18, the file task");
        check(posted[i].to == 0x10, "the reply is addressed to task 16, where the stock logger's replies go");
        check(posted[i].cmd == 0x01200601u, "the command is 0x01200601, append to the QSO log");
        check(posted[i].paylen == 12, "the payload length is 12: pointer, length, flag");
    }

    /* the bytes behind the record pointer are the line src/fv_qso.h would build */
    char want[FV_TSV_LEN];
    fv_qso_tsv(&q, want);
    check(posted[1].ptr == PTR32(sd_buf[0]) && !memcmp(sd_buf[0], want, FV_TSV_LEN),
          "the bytes handed to task 18 are exactly the record src/fv_qso.h builds");

    /* ------------------------------------------------------------ 3. after the first, one message each */
    check(fv_sd_write(&q) == 0 && nposted == 3, "the second write posts the record alone");
    check(fv_sd_hdrs == 1, "and no second header");

    /* ------------------------------------------------------------ 4. the buffers rotate */
    reset(2, 1, 0);
    uint32_t seen[5];
    for (int i = 0; i < 5; i++) {
        struct fv_qso qi = rec((uint32_t)(3112345 + i));
        fv_sd_write(&qi);
        seen[i] = posted[i].ptr;
    }
    int rotates = 1;
    for (int i = 0; i < 5; i++)
        if (seen[i] != PTR32(sd_buf[i % SD_RING])) rotates = 0;
    check(rotates, "four records in flight use four different buffers - the message carries a pointer");
    check(seen[4] == seen[0], "the fifth comes round to the first, as a ring of four does");
    check(fv_sd_lines == 5, "all five were posted");

    /* ------------------------------------------------------------ 5. a send that fails is counted, not lost silently */
    reset(2, 1, 0);
    send_fails = 1;
    check(fv_sd_write(&q) < 0, "a refused send is reported to the caller");
    check(fv_sd_nomsg == 1 && fv_sd_lines == 0, "a refused send is counted and no line is claimed");

    /* ------------------------------------------------------------ 6. the radio's own TX line, corrected */
    {
        char line[FV_TSV_LEN], ref[FV_TSV_LEN], f[24];
        unsigned i;
        mkline(ref);

        /* no key-up of ours: the line goes through untouched */
        mkline(line);
        nwrote = 0; fv_sd_stocks = fv_sd_fixed = 0;
        fv_txid.mode = 0;
        fv_sd_stock(line);
        check(nwrote == 1 && memcmp(wrote[0], ref, FV_TSV_LEN) == 0,
              "a stock transmission's line reaches the firmware's writer unchanged");
        check(fv_sd_stocks == 1 && fv_sd_fixed == 0, "it is counted as seen and not as corrected");

        /* a Frank DMR key-up */
        mkline(line);
        nwrote = 0; fv_sd_stocks = fv_sd_fixed = 0;
        fv_txid.mode = FVP_DMR;
        memset((void *)fv_txid.caller, 0, FV_TXID_N);
        memset((void *)fv_txid.called, 0, FV_TXID_N);
        memcpy((void *)fv_txid.caller, "3112345", 7);
        memcpy((void *)fv_txid.called, "TG91", 4);
        fv_sd_stock(line);
        check(fv_sd_fixed == 1, "a Frank key-up's TX line is corrected");
        check(strcmp(col(wrote[0], 0x20, 3, f), "DMR") == 0, "Mode is the mode it went out in, not DV");
        check(memcmp(wrote[0] + 0x51, "3112345\0", 8) == 0, "Caller is our DMR id");
        check(memcmp(wrote[0] + 0x5F, "TG91\0\0\0\0", 8) == 0, "Called is the talkgroup");
        for (i = 0; i < 8; i++)
            if (wrote[0][0x68 + i] || wrote[0][0x71 + i]) break;
        check(i == 8, "RPT1 and RPT2 are cleared - no Frank mode has a D-STAR repeater, and RPT2 held the mark");
        check(memcmp(wrote[0] + 0x49, "HIGH", 4) == 0 && wrote[0][0x4F] == '3',
              "RF Power and S Meter are Kenwood's and are left alone");
        check(wrote[0][0x23] == '\t' && wrote[0][0x59] == '\t' && wrote[0][0x67] == '\t' &&
              wrote[0][0x70] == '\t' && wrote[0][0x79] == '\t',
              "every tab the correction writes across is still where the format puts it");
        check(fv_txid.mode == 0, "one key-up corrects one line: the stash is spent");

        /* ... and the next stock transmission does not inherit it */
        mkline(line);
        nwrote = 0; fv_sd_fixed = 0;
        fv_sd_stock(line);
        check(fv_sd_fixed == 0 && strcmp(col(wrote[0], 0x20, 3, f), "DV") == 0,
              "the transmission after a Frank one keeps its own mode");

        /* an RX line, and a line the D-STAR transmitter did not write, are never touched */
        mkline(line);
        line[0] = 'R'; line[1] = 'X';
        nwrote = 0; fv_sd_fixed = 0;
        fv_txid.mode = FVP_YSF;
        fv_sd_stock(line);
        check(fv_sd_fixed == 0, "an RX line is never corrected by a key-up");

        mkline(line);
        memcpy(line + 0x20, "FM\0", 3);
        nwrote = 0; fv_sd_fixed = 0;
        fv_txid.mode = FVP_YSF;
        fv_sd_stock(line);
        check(fv_sd_fixed == 0, "an FM TX line is never corrected: only a line the D-STAR transmitter wrote");

        /* YSF: the mode is wrong, the call sign is not - Caller and Called stay Kenwood's */
        mkline(line);
        nwrote = 0; fv_sd_fixed = 0;
        fv_txid.mode = FVP_YSF;
        memset((void *)fv_txid.caller, 0, FV_TXID_N);
        memset((void *)fv_txid.called, 0, FV_TXID_N);
        fv_sd_stock(line);
        check(fv_sd_fixed == 1 && strcmp(col(wrote[0], 0x20, 3, f), "YSF") == 0, "YSF: the mode is corrected");
        check(memcmp(wrote[0] + 0x51, "N0CALL\0\0", 8) == 0,
              "YSF: Caller is left alone - its identity IS the call sign the radio already wrote");
        check(memcmp(wrote[0] + 0x5F, "CQCQCQ\0\0", 8) == 0, "YSF: Called is left alone too");

        /* a value that fills the column exactly must not run past it */
        mkline(line);
        nwrote = 0;
        fv_txid.mode = FVP_P25;
        memcpy((void *)fv_txid.caller, "16777215", 8);
        memcpy((void *)fv_txid.called, "12345678", 8);
        fv_sd_stock(line);
        check(memcmp(wrote[0] + 0x51, "16777215", 8) == 0 && wrote[0][0x59] == '\t',
              "an eight-character Caller fills the column and leaves the tab after it");
        check(memcmp(wrote[0] + 0x5F, "12345678", 8) == 0 && wrote[0][0x67] == '\t',
              "an eight-character Called does the same");
    }

    printf(fails ? "\n%d FAILED\n" : "\nall passed\n", fails);
    return fails ? 1 : 0;
}
