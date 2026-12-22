/* Frank Mode contact log: one record per contact, in every mode, kept on the radio.
   SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander

   THE GOAL this serves (docs/LOGGING.md): every contact the radio hears or makes - DMR, P25, NXDN, YSF, M17,
   D-STAR and CW - ends up in the owner's logging program. ADIF is what every logging program imports, so ADIF
   is what the host tool emits; this file is the part that has to happen on the radio, because nothing else
   knows a call happened at the moment it happens.

   WHY THE ARM AND NOT THE DSP. Everything a record needs is already published: fv_stat carries last_mode, src,
   dst, group and src_call, and pres_calls counts presented calls, which is the event edge. The DSP has 425
   spare bytes; the ARM patch has about a megabyte. So the DSP publishes and the ARM remembers.

   THE CARD, since 2026-12-16. Each record is also written to the radio's own QSO log on the microSD -
   KENWOOD/TH-D74/QSO_LOG/MMDDYYYY_HHMMSS.tsv, the file Menu 180 keeps - in the radio's own fixed-width
   layout, so a Frank DMR call appears beside a stock D-STAR one with DMR in the Mode column. arm/patch/fv_sd.c
   holds the how and the why; src/fv_qso.h holds the line. The ring is unchanged and still the thing FK Q
   reads: the card is where it goes as well, not instead.

   WHAT IS NOT HERE YET, said plainly so it is not mistaken for finished:
     - ~~The frequency.~~ MEASURED 2026-12-15, see FV_RX_HZ_A below.
     - ~~Writing to the microSD.~~ DONE 2026-12-16 (arm/patch/fv_sd.c).
     - ~~Frank's own transmissions.~~ DONE 2026-12-16. There is still no record of ours for a key-up, and
       there should not be: the stock logger already writes one, because Frank rides the D-STAR transmitter,
       and a second would double-log every transmission. What was wrong with that line was its Mode column
       ("DV"), its Caller and Called (the D-STAR route) and its RPT2 (the Frank mark). All four are corrected
       in place between the firmware's line builder and the firmware's writer - arm/patch/fv_sd.c
       fv_sd_stock, with the truth for it recorded at the key-up by arm/patch/fv_gate.c fv_txid_set.
     - ~~No signal report.~~ DONE 2026-12-16: the S Meter column, read through the radio's own 0xC0062D90.
       RF Power stays empty on a record of ours and that is deliberate - see src/fv_qso.h.

   THE CLOCK is the OMAP-L138's own RTC at 0x01C23000, BCD, offsets SECOND 0x00 MINUTE 0x04 HOUR 0x08 DAY 0x0C
   MONTH 0x10 YEAR 0x14 and CTRL 0x40 bit 0 = running (TH-D74 qemu-machine/src/omapl138_rtc.c, journey ch. 7).
   The firmware sets it to 2020-01-01 and treats the time as unset when the clock has lost power, so a year
   below 21 is recorded as FV_QSO_NOTIME rather than silently logged as 2020 - a log with a wrong date in it is
   harder to notice than one that says it does not know. */
#include "fv_kw.h"
#include "../../src/fv_pick.h"
#include "../../src/fv_qso.h"               /* the record itself, and the radio's own line built from it     */

#define FV_QSO_N      128                  /* records kept; the oldest is overwritten                        */
#define FV_CW_SETTLE  30                   /* looks (100 ms each) a CW line must sit still to be a contact   */

static struct fv_qso fv_qso_ring[FV_QSO_N];
uint32_t fv_qso_next;                      /* records ever written; the index is fv_qso_next % FV_QSO_N      */
uint32_t fv_qso_dropped;                   /* records lost to a reader that never came - informational       */
static uint32_t qso_pres;                  /* fv_stat.pres_calls at the last look: the edge detector          */
static struct fv_qso_cw qso_cw;            /* the CW line's own edge detector - src/fv_qso.h                  */
static uint8_t  qso_ready;                 /* the edge detectors hold a real baseline                         */
uint8_t  fv_log_on;                        /* Menu 656: 1 while contacts are being recorded                  */

/* ------------------------------------------------------------------ the clock */
/* BAND A'S LIVE RECEIVE FREQUENCY, u32 little-endian hertz. Measured in the emulator on 2026-12-15, not
   guessed: band A was tuned 144.000 -> 144.020 and eleven addresses in 0xC235xxxx held both values in turn;
   band B was then tuned 440.000 -> 440.050 and ALL ELEVEN kept band A's, so they are band A's and not a
   "currently selected band" scratch value.

   This one of the eleven is chosen because it is the only one with independent corroboration: 0xC235C1A0 is
   one of the four RAM copies of a channel record that TH-D74 chapter 28 named, and that record's +0 is a
   MEASURED u32 of hertz (docs/journey/raw/chrec_channel_record.txt). Two investigations that knew nothing of
   each other agree on it. Band B's copy sits at +0x28.

   The range check below is the real guard. If a future firmware moves this, the field reads as something
   absurd and the record carries no frequency, which is the behaviour the log had before this address was
   known - never a plausible wrong band in the owner's log.

   Its lower bound was 100 MHz until 2026-12-16, on the grounds that nothing this radio receives is below it.
   That was wrong and the CW work is what showed it: band A hears from 0.1 MHz, and a CW contact on 20 m -
   14.060 MHz - was being logged with no frequency at all. It is 100 kHz now. The upper bound is 999,999,999
   because the QSO log's Frequency column is eleven characters and a fourth megahertz digit would not fit.

   Caveat, stated because it is not proven: this was measured on the VFO. Chapter 28 describes these as copies
   of a RECALLED channel's record, so a memory channel very likely lands here too, but nobody has checked. */
#define FV_RX_HZ_A   0xC235C1A0u
#define FV_HZ_MIN    100000u                   /* 100 kHz: the bottom of band A's receive range */
#define FV_HZ_MAX    999999999u                /* under a thousand MHz: the QSO log's column holds no more */

/* Band A is the record at +0, band B the one at +40 - the same stride the firmware's own 0xC0011F18 uses.
   A CW contact is band B's, because that is the band that decodes CW (docs/CW.md section 1.3); a presented
   DV call is band A's. */
static uint32_t rx_hz(int band)
{
    uint32_t hz = *(volatile const uint32_t *)(FV_RX_HZ_A + 40u * (unsigned)band);
    return (hz >= FV_HZ_MIN && hz <= FV_HZ_MAX) ? hz : 0u;
}

#define RTC_BASE 0x01C23000u
static unsigned rtc_rd(unsigned off)
{
    return *(volatile const uint32_t *)(RTC_BASE + off) & 0xFFu;
}
static unsigned from_bcd(unsigned v) { return (v >> 4) * 10u + (v & 0x0Fu); }

/* Stamp a record from the RTC. Reads SECOND first and again at the end: if it moved, the fields either side of
   it may be from two different seconds (the classic RTC rollover), so it is read once more. */
static void qso_stamp(struct fv_qso *q)
{
    unsigned s0 = rtc_rd(0x00), tries = 2;
    do {
        q->s  = (uint8_t)from_bcd(s0);
        q->mi = (uint8_t)from_bcd(rtc_rd(0x04));
        q->h  = (uint8_t)from_bcd(rtc_rd(0x08));
        q->d  = (uint8_t)from_bcd(rtc_rd(0x0C));
        q->mo = (uint8_t)from_bcd(rtc_rd(0x10));
        q->y  = (uint8_t)from_bcd(rtc_rd(0x14));
        unsigned s1 = rtc_rd(0x00);
        if (s1 == s0) break;
        s0 = s1;
    } while (--tries);
    /* The firmware parks an unpowered clock at 2020-01-01 and calls the time unset. Say so rather than log it:
       a log that admits it has no date can be fixed by hand, one that quietly says 2020 cannot be spotted. */
    if (q->y < 21 || q->mo < 1 || q->mo > 12 || q->d < 1 || q->d > 31)
        q->flags |= FV_QSO_NOTIME;
}

/* ------------------------------------------------------------------ writing a record */
static struct fv_qso *qso_new(int mode, unsigned flags)
{
    struct fv_qso *q = &fv_qso_ring[fv_qso_next % FV_QSO_N];
    for (unsigned i = 0; i < sizeof *q; i++) ((unsigned char *)q)[i] = 0;
    q->mode = (uint8_t)mode;
    q->flags = (uint8_t)flags;
    qso_stamp(q);
    return q;
}
/* A record is finished. It goes into the ring first and to the card second, in that order on purpose: the
   ring is what FK Q reads and what survives a card that is missing, full or switched off at Menu 180. */
static void qso_commit(void)
{
    const struct fv_qso *q = &fv_qso_ring[fv_qso_next % FV_QSO_N];
    if (fv_qso_next >= FV_QSO_N) fv_qso_dropped++;   /* the oldest just went: only informational */
    fv_qso_next++;
    fv_sd_write(q);
}

static void qso_text(struct fv_qso *q, const char *src, int n)
{
    int i = 0;
    for (; i < n && i < FV_QSO_TEXT && src[i]; i++)
        q->text[i] = (src[i] >= ' ' && src[i] < 0x7F) ? src[i] : ' ';
    /* trailing spaces are padding, not text */
    while (i > 0 && q->text[i - 1] == ' ') q->text[--i] = 0;
    if (n > FV_QSO_TEXT) q->flags |= FV_QSO_CUT;
}

/* BAND B'S MODE. The working record's byte 9, high nibble - the same byte and the same shift the firmware's
   own 0xC0011F18(band) reads, and the one fv_gate.c already tests for DV. Band B's cycle is FM, DV, AM, LSB,
   USB, CW (b_cw.py on Kenwood's own image, 2026-12-15), and tests/emu/b_sdlog.py checks the value rather
   than trusting this comment. CW decode is band B's: band B does not transmit, and the converter the
   detector hangs off only runs at full rate when band B demodulates in the DSP (docs/CW.md section 1.3). */
#define KW_MODE_CW  5
static int cw_band_is_cw(void)
{
    return (KW_WORK(1)[KW_REC_MODE] >> 4) == KW_MODE_CW;
}

/* ------------------------------------------------------------------ the S meter */
/* THE RADIO'S OWN READING, through the radio's own function. kw_smeter is 0xC0062D90, what the CAT `SM`
   command calls; it picks band B's receiver slot itself, which is the part we would get wrong by reading
   0xC235D970 + 4 * band directly (band B is slot 1 or 2 depending on 0xC00AA9F2). The level is 0..5, the
   five-segment meter the record's own formatter expects - src/fv_qso.h fv_qso_smeter_char. Anything outside
   that reads as no reading at all rather than as a number, because a wrong signal report in a log is worse
   than a missing one. */
static unsigned sm_read(int band)
{
    int v = kw_smeter(band ? 2 : 1);
    return (unsigned)v <= 15u ? (unsigned)v : 0u;
}
static void qso_sm(struct fv_qso *q, unsigned level)
{
    q->smeter = (uint8_t)(level + 1u);
    q->flags |= FV_QSO_SMETER;
}

/* BAND B's PEAK, for CW. A presented call is logged while it is still running (the DSP counts pres_calls at
   fvd_begin, not at the end), so for those the meter is read where it means something. A CW line is logged
   FV_CW_SETTLE looks - three seconds - after it stopped changing, by which time the sender has finished and
   the meter has fallen back to the noise floor. So band B's meter is tracked as a peak over a sliding three
   to six second window, which is the signal that produced the line rather than the silence after it.
   Two buckets, not a ring: cur collects, prev holds the bucket before it, and the peak is the larger. */
static uint8_t sm_cur, sm_prev, sm_n;
static void sm_tick(void)
{
    unsigned v = sm_read(1);
    if (v > sm_cur) sm_cur = (uint8_t)v;
    if (++sm_n >= FV_CW_SETTLE) { sm_prev = sm_cur; sm_cur = 0; sm_n = 0; }
}
static unsigned sm_peak(void) { return sm_cur > sm_prev ? sm_cur : sm_prev; }

/* ------------------------------------------------------------------ the poll */
/* Called from the 100 ms badge tick, not the 5 ms one: a call lasts seconds and nothing here needs to be
   quicker, while fv_stat is read over the bus with a cache invalidate each time. */
void fv_log_tick(void)
{
    uint32_t pres = fv_stat_word(FV_PRES_CALLS_W);
    uint32_t mode = fv_stat_word(FV_LAST_MODE_W);

    /* MENU 656 QSO Log. The setting is v1 flag bit 2, which the module reads from the settings block and
       republishes in fv_stat.set_flags, so this is the same bit the owner set on the screen - not a second
       copy of it. Off stops records being WRITTEN, which is the honest meaning of the switch: it does not
       erase what is already in the ring, and FK Q still reads that out.

       The edge detectors are still advanced below while the setting is off, so switching it back on does not
       suddenly log a contact that happened while it was off. */
    fv_log_on = (uint8_t)((fv_stat_word(FV_SET_FLAGS_W) >> FVP_V1_LOG_BIT) & 1u);

    if (!qso_ready) {                       /* adopt the counters; do not log the past */
        qso_pres = pres;
        qso_cw.last = qso_cw.hold = qso_cw.logged = 0;
        qso_ready = 1;
        return;
    }

    /* A PRESENTED CALL. pres_calls is the DSP's own count of calls handed to the ARM as D-STAR, so it is the
       one edge that means "a contact happened" in every Frank mode at once. */
    if (pres != qso_pres) {
        if (fv_log_on && mode >= FVP_DMR && mode <= FVP_DSTAR) {
            uint32_t grp = fv_stat_word(FV_GROUP_W);
            struct fv_qso *q = qso_new((int)mode, grp ? FV_QSO_GROUP : 0u);
            char call[12];
            q->freq_hz = rx_hz(0);
            q->src = fv_stat_word(FV_SRC_W);
            q->dst = fv_stat_word(FV_DST_W);
            q->frames = (uint16_t)fv_stat_sat16(FV_VFRAMES_W);
            q->lost = (uint16_t)(fv_stat_sat16(FV_IN24_LOST_W) + fv_stat_sat16(FV_VQ_LOST_W));
            fv_stat_text(FV_SRC_CALL_W, 3, call, sizeof call);
            qso_text(q, call, (int)sizeof call);
            qso_sm(q, sm_read(0));            /* the call is live: the meter means this contact */
            qso_commit();
        }
        qso_pres = pres;
    }

    /* A DECODED CW LINE. src/fv_qso.h owns the rule and the two measurements behind it: a line is a contact
       when it has sat unchanged for FV_CW_SETTLE looks (three seconds), says something, and is not the line
       already logged. Each of those three clauses is there because its absence was measured.

       AND ONLY WITH BAND B IN CW. The detector is a tone detector on the speaker: with the squelch open on
       any other mode it decodes noise, and noise decodes as a string of E's. Unlogged that is a line on the
       screen the operator can ignore; logged it is a contact record every tenth of a second. The first
       emulator run of the card writer produced 183 of them around one real call (2026-12-16), which is the
       measurement this gate exists for. docs/CW.md section 5 already says the detector only works properly
       with band B in CW or SSB - the same fact, from the other side.

       The settle is reset while the mode is wrong, so stepping into CW starts the clock rather than logging
       whatever had accumulated on the way there. The logged signature is NOT reset, so stepping out of CW
       and back does not re-log the line that is still on the screen. */
    if (fv_cw_present() && cw_band_is_cw()) {
        const char *l = fv_cw_line();
        uint32_t n = 0;
        sm_tick();
        if (l) while (n < (uint32_t)fv_cw_line_len() && l[n]) n++;
        if (fv_qso_cw_tick(&qso_cw, l, n, FV_CW_SETTLE) && fv_log_on) {
            struct fv_qso *q = qso_new(FV_QSO_CW, 0);
            q->freq_hz = rx_hz(1);
            qso_text(q, l, (int)n);
            qso_sm(q, sm_peak());             /* the sending, not the three seconds of silence after it */
            qso_commit();
        }
    } else {
        qso_cw.last = qso_cw.hold = 0;
        sm_cur = sm_prev = sm_n = 0;          /* out of CW: the window holds nothing worth carrying back in */
    }
}

/* ------------------------------------------------------------------ what the CAT handler asks */
uint32_t fv_log_count(void) { return fv_qso_next < FV_QSO_N ? fv_qso_next : FV_QSO_N; }
uint32_t fv_log_next(void) { return fv_qso_next; }

/* Record `i`, oldest first: 0 is the oldest still held. Returns 0 when there is no such record. */
const struct fv_qso *fv_log_at(uint32_t i)
{
    uint32_t have = fv_log_count();
    if (i >= have) return 0;
    return &fv_qso_ring[(fv_qso_next - have + i) % FV_QSO_N];
}

/* One record as the text FK Q sends. Fixed-width fields first and the text last, so a host takes the rest at
   fixed offsets - the same shape as FK C, and for the same reason: the text may contain anything, including
   spaces and the letter the op character would be.

       <yy><mo><dd><hh><mi><ss>  12  the RTC, decimal, 2 each; all zero and flag 02 means the clock is unset
       <mode>                     1  0-6 as FVP_*, 7 = CW
       <flags>                    2  hex: 01 group, 02 no time, 04 text cut
       <src>                      8  hex
       <dst>                      8  hex
       <freq>                     8  hex, hertz; 0 = not known on the radio (see the file header)
       <frames>                   4  hex
       <lost>                     4  hex
       <smeter>                   2  hex, ONLY when flags bit 0x10 is set: the level, 0..5
       <text>                 0..36  the source call sign, or a decoded CW line

   47 fixed characters, or 49 with an S-meter reading. With "FK Q" and the two-digit index that is 53 or 55,
   inside the length FK D already proves is safe.

   THE OPTIONAL FIELD IS SELF-DESCRIBING, which is the only reason it may sit in front of the variable-length
   text: flags bit FV_QSO_SMETER says whether it is there, so an older host (which never sees the bit set,
   because an older radio never sets it) and a newer host (which tests it) both read the text from the right
   place. Appending it after the text would have been worse, not better: the text may contain anything.
   Returns the number of characters written. */
static char *put2(char *p, unsigned v)
{
    *p++ = (char)('0' + (v / 10u) % 10u);
    *p++ = (char)('0' + v % 10u);
    return p;
}
static char *puthex(char *p, uint32_t v, int digits)
{
    for (int i = digits - 1; i >= 0; i--) {
        unsigned nyb = (v >> (4 * i)) & 0xFu;
        *p++ = (char)(nyb < 10 ? '0' + nyb : 'A' + nyb - 10);
    }
    return p;
}
int fv_log_format(const struct fv_qso *q, char *out, unsigned cap)
{
    if (cap < 50u + FV_QSO_TEXT) return 0;
    char *p = out;
    p = put2(p, q->y); p = put2(p, q->mo); p = put2(p, q->d);
    p = put2(p, q->h); p = put2(p, q->mi); p = put2(p, q->s);
    *p++ = (char)('0' + (q->mode <= 9 ? q->mode : 9));
    p = puthex(p, q->flags, 2);
    p = puthex(p, q->src, 8);
    p = puthex(p, q->dst, 8);
    p = puthex(p, q->freq_hz, 8);
    p = puthex(p, q->frames, 4);
    p = puthex(p, q->lost, 4);
    if (q->flags & FV_QSO_SMETER) p = puthex(p, (uint32_t)q->smeter - 1u, 2);
    for (int i = 0; i < FV_QSO_TEXT && q->text[i]; i++) *p++ = q->text[i];
    return (int)(p - out);
}
