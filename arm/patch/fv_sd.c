/* fv_sd.c - Frank's contacts into the radio's own QSO log on the microSD card.
   SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander

   THE OWNER ASKED FOR THIS THREE TIMES, and the answer each time was that there is no card write path. That
   answer was wrong in the way that matters: there is no path OF OURS, but the radio has had one all along.
   With Menu 180 QSO Log On the firmware writes KENWOOD/TH-D74/QSO_LOG/MMDDYYYY_HHMMSS.tsv - a column header
   and one fixed-width record per contact - and everything hard about a card (FAT, the controller, the file
   name, a card that is missing or full) lives behind it. What it will not do is log a call heard in Frank
   Mode: to the rest of the firmware that is a D-STAR call with no header, and TH-D74 journey chapter 29
   section 6 found the radio logs no received call at all. So Frank writes its own lines into the radio's own
   file, in the radio's own layout (src/fv_qso.h).

   HOW A LINE REACHES THE CARD. The firmware's own QSO writer is 0xC00455D0, and all it does is:

       strlen(line) != 0, else refuse                               (a sanity check)
       *(u8 *)0xC235E005 == 2, else refuse                          (the card is mounted and ready)
       if *(u8 *)0xC235E219 == 1: write the 194-byte column header at 0xC0045628 with flag 1, clear the byte
       write the 222-byte record with flag 0

   and a "write" is one message to task 18, built by 0xC003BADA:

       u16 +0x00 = the task the REPLY goes to (the QSO logger says 16, and so do we - see below)
       u16 +0x02 = 18, the file task
       u32 +0x04 = 0x01200601, "append this to the QSO log file"
       u16 +0x0A = 12, the payload length
       u32 +0x0C = the bytes; u32 +0x10 = how many; u8 +0x14 = 1 to start the file, 0 to append

   Task 18's own handler (0xC0080108) takes 0x01200601 to 0xC00804B8 and replies 0x01200603 to the task named
   in +0x00. Naming 16 means the reply lands where every stock QSO line's reply already lands, in a task that
   has a handler for it; naming ourselves would post a message task 15 has no idea what to do with.

   WHY NOT JUST CALL 0xC00455D0. Because of one word inside it. 0xC003BADA allocates its message with
   0xC001C612, whose timeout is -1: if the message pool is empty that call BLOCKS FOREVER. We run inside task
   15's ADC scan, and TH-D74 journey chapter 29 established that SD housekeeping (task 13) stalls when task 15
   stops answering - so blocking there is the one failure this code must not be able to cause. Kenwood ships
   no-wait twins of both calls, 0xC001C648 (alloc, timeout 0) and 0xC001C4F2 (send, timeout 0), and uses them
   itself from task 26 for exactly this reason. We use those, and a line we cannot post is a line we drop and
   count. Nothing about logging may ever make the radio worse at being a radio (docs/LOGGING.md section 3).

   THE BUFFER RING. The message carries a POINTER: task 18 reads those 222 bytes after we have returned. The
   stock logger passes one global buffer and accepts the race; we rotate through four, so a second contact
   inside the write latency cannot rewrite the first one's bytes under the file task.

   TWO SWITCHES, AND THEY MEAN DIFFERENT THINGS. Menu 656 QSO Log (Frank's) decides whether a contact is
   RECORDED at all - it gates the ring in fv_log.c. Menu 180 QSO Log (the radio's) decides whether the radio
   is keeping a file on the card, and Frank obeys it rather than overriding it: with 180 Off nothing here
   creates a file the owner did not ask for, and FK Q still reads the ring over the cable. */
#ifdef FV_SD_HOST_TEST
#include <stdint.h>
/* The seam, as arm/patch/fv_cw.c has one and for the same reason: a host has no 0xC2... and a read of one is
   a segfault rather than a failed check. tests/sdpost_test.c compiles THIS FILE and owns these. */
extern uint8_t fv_sd_t_card, fv_sd_t_logon, fv_sd_t_hdr;
extern const char fv_sd_t_header[];
#define SD_CARD_AT   (&fv_sd_t_card)
#define SD_LOGON_AT  (&fv_sd_t_logon)
#define SD_HDR_AT    (&fv_sd_t_hdr)
#define SD_HDR_TEXT  ((const void *)fv_sd_t_header)
int kw_msg_alloc_nw(int task, unsigned size, void **out);
int kw_msg_send_nw(int task, void *msg);
int kw_cur_task(void);
void orig_qso_write(char *line);
#else
#include "fv_kw.h"
void orig_qso_write(char *line);                               /* hooks.json "qso_write": 0xC00455D0     */
#define SD_CARD_AT   ((volatile const uint8_t *)0xC235E005u)   /* 2 = a card is mounted and ready        */
#define SD_LOGON_AT  ((volatile const uint8_t *)0xC235E218u)   /* Menu 180 QSO Log: 1 = On               */
#define SD_HDR_AT    ((volatile uint8_t *)0xC235E219u)         /* 1 = the file's header is still to come */
#define SD_HDR_TEXT  ((const void *)0xC0045628u)               /* the 24 column names, tabs and CRLF     */
#endif

#include "../../src/fv_qso.h"

#define SD_HDR_LEN   194u                      /* measured: tests/data/qso_stock_line.tsv is 194 + 222     */
#define SD_TASK_UI   0x10                      /* where the file task's reply goes, as the stock logger says */
#define SD_TASK_FILE 0x12                      /* the file task                                            */
#define SD_CMD_QSO   0x01200601u               /* append to the QSO log file                               */
#define SD_MSG_LEN   0x18u
#define SD_RING      4                         /* line buffers in flight; a contact lasts seconds          */

uint32_t fv_sd_lines;                          /* records handed to the file task                          */
uint32_t fv_sd_hdrs;                           /* column headers written (one per file)                    */
uint32_t fv_sd_nocard;                         /* records dropped because no card was ready                */
uint32_t fv_sd_nomsg;                          /* records dropped because the message pool was empty       */
uint32_t fv_sd_stocks;                         /* lines the firmware's own logger wrote, hook calls        */
uint32_t fv_sd_fixed;                          /* ... of those, TX lines corrected to the Frank mode       */

/* The last Frank key-up, left by arm/patch/fv_gate.c for fv_sd_stock below. */
volatile struct fv_txid fv_txid;

static char sd_buf[SD_RING][FV_TSV_LEN];
static unsigned sd_slot;

/* One append. Returns 0 when the file task has the message, -1 when it has not. */
static int sd_post(const void *src, uint32_t len, uint8_t flag)
{
    void *m = 0;
    uint8_t *b;
    if (kw_msg_alloc_nw(kw_cur_task(), SD_MSG_LEN, &m) || !m || m == (void *)(uintptr_t)-1) {
        fv_sd_nomsg++;
        return -1;
    }
    b = (uint8_t *)m;
    for (unsigned i = 0; i < SD_MSG_LEN; i++) b[i] = 0;
    *(volatile uint16_t *)(b + 0x00) = SD_TASK_UI;
    *(volatile uint16_t *)(b + 0x02) = SD_TASK_FILE;
    *(volatile uint32_t *)(b + 0x04) = SD_CMD_QSO;
    *(volatile uint16_t *)(b + 0x0A) = 0x0C;
    *(volatile uint32_t *)(b + 0x0C) = (uint32_t)(uintptr_t)src;
    *(volatile uint32_t *)(b + 0x10) = len;
    b[0x14] = flag;
    if (kw_msg_send_nw(SD_TASK_FILE, m)) {
        fv_sd_nomsg++;
        return -1;
    }
    return 0;
}

/* Is the card able to take a line right now? Three bytes of the radio's own state, no side effects. */
int fv_sd_ready(void)
{
    return *SD_CARD_AT == 2 && *SD_LOGON_AT == 1;
}

/* Write one contact. Fails quiet and counts: no card, Menu 180 Off, or an empty message pool all mean the
   record stays in the ring and FK Q still has it. */
int fv_sd_write(const struct fv_qso *q)
{
    char *line;
    if (*SD_LOGON_AT != 1) return -1;                  /* the owner has the radio's QSO log switched off   */
    if (*SD_CARD_AT != 2) { fv_sd_nocard++; return -1; }

    /* The header goes in first, once per file, exactly as 0xC00455D0 does it - including clearing the byte
       only after the message is away, so a failed post leaves the next line to try again rather than
       producing a file whose first row is a record. */
    if (*SD_HDR_AT == 1) {
        if (sd_post(SD_HDR_TEXT, SD_HDR_LEN, 1)) return -1;
        *SD_HDR_AT = 0;
        fv_sd_hdrs++;
    }

    line = sd_buf[sd_slot];
    fv_qso_tsv(q, line);
    if (sd_post(line, FV_TSV_LEN, 0)) return -1;
    sd_slot = (sd_slot + 1) % SD_RING;
    fv_sd_lines++;
    return 0;
}

/* ------------------------------------------------------------------ the radio's own line, corrected */
/* Overwrite one column: clear it to NUL first, because the firmware has already filled it and a shorter
   value would otherwise leave the tail of the old one behind. Never writes past the column. */
static void sd_col(char *line, unsigned off, unsigned width, const char *s, unsigned n)
{
    unsigned i;
    for (i = 0; i < width; i++) line[off + i] = 0;
    for (i = 0; i < width && i < n && s[i]; i++) line[off + i] = s[i];
}

/* THE HOOK AT 0xC00452E4, the one BL in the whole image that reaches the QSO writer 0xC00455D0 (checked: it
   has exactly one caller). The firmware has just built its 222 bytes and is about to post them; this is the
   last moment at which they can be made true, and the cheapest - every other column, the date, the frequency,
   the RF power and the S meter, is Kenwood's and already right.

   WHAT IS CORRECTED, and only when the last key-up was Frank's and this is a TX line whose Mode column the
   D-STAR transmitter wrote (DV or DR - an FM or SSB line is never touched):

       Mode      "DV"        -> "DMR" / "P25" / "NXD" / "YSF" / "M17"
       Caller    MY          -> our numeric id, for the modes whose identity is a number
       Called    UR          -> the talkgroup or id we called
       RPT1/2    the route   -> cleared: none of Frank's modes has a D-STAR repeater field, and RPT2 holds
                                the Frank mark "FRANK  G", which is a marker and not a repeater

   ONE KEY-UP CORRECTS ONE LINE. The stash is spent here rather than left to expire, so a stock transmission
   that follows a Frank one can never inherit its mode - belt as well as the braces of fv_tx_gate_c clearing
   it at every PTT.

   NO LOCK, deliberately. This runs in the logger's task and fv_txid is written from the transmit path's, so
   in principle a key-up could land between our read of `mode` and our copy of the two strings. It cannot in
   practice - tx_check, the route builder, the transmission and its log line are one sequence for one
   transmission - and the worst case if it ever did is one log line carrying the next key-up's identities.
   A lock on the path that writes the owner's log is a worse bargain than that, and this whole file exists
   because the stock writer's one blocking call was unacceptable (see the head of this file). */
void fv_sd_stock(char *line)
{
    unsigned m = fv_txid.mode;
    fv_sd_stocks++;
    if (m && m < 8 && line[0] == 'T' && line[1] == 'X' && line[0x20] == 'D') {
        char caller[FV_TXID_N], called[FV_TXID_N];
        unsigned i;
        for (i = 0; i < FV_TXID_N; i++) { caller[i] = fv_txid.caller[i]; called[i] = fv_txid.called[i]; }
        fv_txid.mode = 0;
        sd_col(line, 0x20, 3, fv_tsv_mode[m], 3);
        if (caller[0]) sd_col(line, 0x51, 8, caller, FV_TXID_N);
        if (called[0]) sd_col(line, 0x5F, 8, called, FV_TXID_N);
        sd_col(line, 0x68, 8, "", 0);                  /* RPT1 */
        sd_col(line, 0x71, 8, "", 0);                  /* RPT2: the Frank mark, not a repeater */
        fv_sd_fixed++;
    }
    orig_qso_write(line);
}
