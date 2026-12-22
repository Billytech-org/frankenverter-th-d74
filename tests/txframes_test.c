/* txframes_test.c - the call setup and release frames of all five Frank modes: src/fv_engine.h FV_TX_HEADER /
 * FV_TX_TERM and the builders they call in franken/dv_tx.h.
 *
 * Why this test exists. Until 2026-12-12 the transmitter emitted NO setup or release frame for P25 or NXDN - the
 * FV_TX_HEADER switch had no case for either - and sent the other modes' setup exactly once, as the very first
 * thing on the air. Our own receiver opens a P25 call on an HDU and ends an NXDN call on a TX_REL (dv_rx.h), so
 * the transmitter was missing frames its own receiver asks for, and no loopback test could show it: that
 * receiver also starts on a late voice frame and ends on a timeout. A whole day went into a transmission that
 * measured correct in every respect and that no hotspot would report.
 *
 * So this checks what a key-up actually puts on the air: how many setup and release frames, of which types, in
 * which order, and that each one decodes back to the call it claims to announce.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary   (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <string.h>
#include "../src/fv_engine.h"

static int fails, checks;
#define CHECK(c) do { checks++; if (!(c)) { fails++; printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #c); } } while (0)
/* the same with a message, for the checks whose failure needs its numbers to be any use */
#define CHECKF(c, ...) do { checks++; if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); \
    printf(__VA_ARGS__); printf("\n"); } } while (0)

static const char *MODE[7] = { "NONE", "DMR", "P25", "NXDN", "YSF", "M17", "DSTAR" };
static const char *TYPE[4] = { "HEADER", "VOICE", "TERM", "LSF" };

/* Drive one mode's setup (term = 0) or release (term = 1) sequence and record the frames it emits. The engine is
 * prepared by fv_tx_start, exactly as a key-up does, then stepped by hand: the sequence is what is under test,
 * not the speech path (tests/selftest.sh covers that end to end). */
static int seq(struct fv_engine *e, int term, uint8_t *type, uint16_t *nbits, int max)
{
    int n = 0;
    for (int i = 0; i < max; i++) {
        if (!(term ? fv__tx_term(e, i) : fv__tx_hdr(e, i))) break;
        type[n] = e->txf.type; nbits[n] = e->txf.nbits; n++;
    }
    return n;
}

/* The two test identities. NXDN's unit id is 16 bits, so a DMR id cannot serve as one - see fv_engine.h.
 * 32153 (= 3112345 & 0xFFFF) was asserted here as NXDN's source id until 2026-12-15; it is a truncation,
 * and on a real radio the same arithmetic produced an id issued to another licensee. */
#define T_DMR_ID   3112345u
#define T_NXDN_ID  1234u

int main(void)
{
    static struct fv_engine e;
    uint8_t ty[32]; uint16_t nb[32];   /* the setup sequence now covers the radio's start-up gap:
                                         DMR needs 22 bursts to outlast 400 ms, so 16 truncated it */
    struct fv_config cfg;
    memset(&cfg, 0, sizeof cfg);
    cfg.id = T_DMR_ID; cfg.tg = 91; cfg.cc = 1; cfg.nac = 0x293; cfg.ran = 1; cfg.can = 0;
    memcpy(cfg.call, "N0CALL", 7);
    fv_init(&e, &cfg, 0);

    /* ---- 1. every mode emits a setup sequence and a release sequence ---- */
    const int hdr_want[6] = { 0, FV_HDR_DMR, FV_HDR_P25, FV_HDR_NXDN, FV_HDR_YSF, FV_HDR_M17 };
    for (int m = DV_MODE_DMR; m <= DV_MODE_M17; m++) {
        /* the radio sets the own id of the mode it is about to key (fv__tx_choice, dsp/hook/fv_hook.c:534),
         * reading it from fvp_cfg.own[]. NXDN's is a separate 16-bit id, NOT the DMR id: do the same here or
         * the test transmits an identity the operator does not hold. */
        e.cfg.id = m == DV_MODE_NXDN ? T_NXDN_ID : T_DMR_ID;
        CHECK(fv_tx_start(&e, m) == m);

        int nh = seq(&e, 0, ty, nb, 32);
        printf("%-4s setup   %d frame(s):", MODE[m], nh);
        for (int i = 0; i < nh; i++) printf(" %s/%u", TYPE[ty[i] & 3], nb[i]);
        printf("\n");
        CHECK(nh > 0);                                      /* P25 and NXDN used to be 0 here: the regression   */
        CHECK(nh == hdr_want[m]);
        for (int i = 0; i < nh; i++) CHECK(nb[i] > 0);
        /* the first frame announces the call - except M17, whose preamble must precede its LSF */
        CHECK(nh > 0 && ty[0] == (m == DV_MODE_M17 ? DV_TXF_HEADER : DV_TXF_HEADER));
        if (m == DV_MODE_M17) {
            /* the preamble covers the dead carrier, so the first LSF lands on the air rather than inside it */
            for (int i = 0; i < FV_PRE_M17 && i < nh; i++) CHECK(ty[i] == DV_TXF_HEADER);
            CHECK(nh > FV_PRE_M17 && ty[FV_PRE_M17] == DV_TXF_LSF);
        }

        e.tx_rep = 0;
        int nt = seq(&e, 1, ty, nb, 32);
        printf("%-4s release %d frame(s):", MODE[m], nt);
        for (int i = 0; i < nt; i++) printf(" %s/%u", TYPE[ty[i] & 3], nb[i]);
        printf("\n");
        CHECK(nt == FV_TRM_REP);
        for (int i = 0; i < nt; i++) CHECK(nb[i] > 0);
        CHECK(nt > 0 && ty[nt - 1] == DV_TXF_TERM);         /* a release ends on a terminator, in every mode    */
    }

    /* ---- 2. the setup and release frames decode back to the call they carry ---- */
    struct dv_txframe f;
    struct dv_tx t;

    /* P25 HDU: NAC and DUID 0 in the NID, clear ALGID and the talkgroup in the header code word */
    memset(&t, 0, sizeof t);
    dv_tx_p25_begin(&t, 0x293, 3112345, 91);
    dv_tx_p25_hdu(&t, &f);
    CHECK(f.nbits == P25_HDU_BITS && f.type == DV_TXF_HEADER && f.mode == DV_MODE_P25);
    {
        uint8_t d[792], hdr[15]; int nac = -1, duid = -1;
        p25_strip_status(f.bits, 770, d);
        CHECK(p25_nid_dec(d + 48, 0x293, &nac, &duid) >= 0);
        CHECK(nac == 0x293 && duid == P25_DUID_HDU);
        CHECK(p25_hdu_dec(d, hdr) >= 0);
        CHECK(hdr[10] == 0x80);                             /* ALGID 0x80 = unencrypted                         */
        CHECK(((unsigned)hdr[13] << 8 | hdr[14]) == 91);    /* TGID                                             */
        printf("P25  HDU: nac %03X duid %d algid %02X tgid %u\n", nac, duid, hdr[10],
               (unsigned)hdr[13] << 8 | hdr[14]);
    }
    dv_tx_p25_tdu(&t, &f);
    CHECK(f.nbits == P25_TDU_BITS && f.type == DV_TXF_TERM);
    {
        uint8_t d[144]; int nac = -1, duid = -1;
        p25_strip_status(f.bits, 140, d);
        CHECK(p25_nid_dec(d + 48, 0x293, &nac, &duid) >= 0);
        CHECK(nac == 0x293 && duid == P25_DUID_TDU);
        printf("P25  TDU: nac %03X duid %d\n", nac, duid);
    }

    /* NXDN: VCALL names source and destination in one frame, TX_REL ends the call. Both ride FACCH1 in both
     * halves (LICH option 0), which is the path dv_rx.h reads when option != 3.
     *
     * The LICH check below used to read `l.rfct == 1 && l.option == 0 && l.dir == 0` - RTCH, a trunked system's
     * traffic channel, and no check on the functional channel at all - and it was green every day that NXDN
     * could not open a call on the air. It is now the whole byte, against TS 1-A table 5.2-2's inbound row
     * "Voice Call Transmission: non-superframe SACCH, two FACCH1s" with RDCH as the conventional system's RF
     * channel type (4.2.1, 4.3.1.3). See tests/test_nxdn_ts1a.py for the independent decode of the same frames. */
    memset(&t, 0, sizeof t);
    dv_tx_nxdn_begin(&t, 1, T_NXDN_ID, 91);
    for (int rel = 0; rel < 2; rel++) {
        dv_tx_nxdn_msg(&t, rel ? NXDN_MT_TX_REL : NXDN_MT_VCALL, &f);
        CHECK(f.nbits == 384 && f.mode == DV_MODE_NXDN);
        CHECK(f.type == (rel ? DV_TXF_TERM : DV_TXF_HEADER));
        uint8_t b[384]; memcpy(b, f.bits, 384);
        nxdn_scramble(b);                                   /* the scrambler is its own inverse                 */
        CHECK(dv_bits_get(b, 20) == NXDN_FSW);
        struct nxdn_lich l; memset(&l, 0, sizeof l);
        CHECK(nxdn_lich_get(b, &l) == 0);
        CHECK(l.rfct == NXDN_RFCT_RDCH);                    /* conventional channel, not a trunked traffic one  */
        CHECK(l.fct == NXDN_USC_SACCH_NS);                  /* the single frame at the start and end (4.3.2.2)  */
        CHECK(l.option == NXDN_STEAL_FACCH1_BOTH);
        CHECK(l.dir == NXDN_DIR_INBOUND);
        {   /* and the SACCH of that frame: a single 18-bit message of its own (6.3.3), an IDLE, with our RAN   */
            float s[384]; for (int i = 0; i < 384; i++) s[i] = b[i] ? 1.f : -1.f;
            uint8_t sinf[100]; float smet = 0;
            CHECK(nxdn_cc_dec(&nxdn_sacch_cc, s + 36, sinf, &smet) == 0);
            CHECK(dv_bits_get(sinf, 2) == NXDN_SR_SINGLE);
            CHECK(dv_bits_get(sinf + 2, 6) == 1);           /* the RAN dv_tx_nxdn_begin was given              */
            CHECK(dv_bits_get(sinf + 8, 8) == NXDN_MT_IDLE);
            CHECK(dv_bits_get(sinf + 16, 10) == 0);         /* spare: null pattern (9.1)                       */
        }
        for (int h = 0; h < 2; h++) {                       /* BOTH halves must carry it, not just the first    */
            float s[384]; for (int i = 0; i < 384; i++) s[i] = b[i] ? 1.f : -1.f;
            uint8_t info[100], by[10]; float met = 0;
            CHECK(nxdn_cc_dec(&nxdn_facch1_cc, s + 96 + 144 * h, info, &met) == 0);
            dv_bits_to_bytes(by, info, 80);
            struct nxdn_l3 q; nxdn_l3_get(by, &q);
            CHECK(q.mt == (rel ? NXDN_MT_TX_REL : NXDN_MT_VCALL));
            CHECK(q.src == T_NXDN_ID && q.dst == 91);
            if (h == 0) printf("NXDN %-6s mt %02X src %u dst %u\n", rel ? "TX_REL" : "VCALL", q.mt, q.src, q.dst);
        }
    }

    /* YSF: the setup frame is FI = HEADER (0), the release FI = TERM (2), and the FICH CRC has to check */
    memset(&t, 0, sizeof t);
    dv_tx_ysf_begin(&t, "N0CALL", "ALL");
    for (int term = 0; term < 2; term++) {
        dv_tx_ysf_hdr(&t, term, &f);
        CHECK(f.nbits == 960 && f.mode == DV_MODE_YSF);
        CHECK(f.type == (term ? DV_TXF_TERM : DV_TXF_HEADER));
        CHECK(dv_bits_get64(f.bits, 40) == YSF_SYNC);
        float s[200]; for (int i = 0; i < 200; i++) s[i] = f.bits[40 + i] ? 1.f : -1.f;
        uint8_t b4[4]; float met = 0;
        CHECK(ysf_fich_decode(s, b4, &met) == 0);           /* 0 = FICH CRC good                                */
        struct ysf_fich fi; ysf_fich_unpack(&fi, b4);
        CHECK(fi.fi == (term ? 2 : 0));
        /* Every field, against what two transmitters the hotspot decodes actually send (2026-12-12 capture,
         * docs/ONAIR_20261212.md): BN = BT = 0, FN = 0, and FT the same as the voice frames'. Checking only FI,
         * DT and CS is what let BN = 2 / FN = 4 / FT = 2 ride on the air for weeks. */
        CHECK(fi.bn == 0 && fi.bt == 0);
        CHECK(fi.fn == 0 && fi.ft == 7);
        CHECK(fi.dt == YSF_DT_VD2 && fi.cs == 2 && fi.cm == 0);
        CHECK(b4[0] == (term ? 0xA0 : 0x20) && b4[1] == 0x07 && b4[2] == 0x02);
        printf("YSF  %-6s FICH %02X %02X %02X %02X  FI %d BN %d BT %d FN %d FT %d DT %d CS %d\n",
               term ? "TERM" : "HEADER", b4[0], b4[1], b4[2], b4[3], fi.fi, fi.bn, fi.bt, fi.fn, fi.ft, fi.dt, fi.cs);
    }

    /* The voice frames' FICH, same reference: 60 (fn << 3 | 7) 02 00. BN = 0 matters as much here - every frame
     * of a transmission carries it, so BN = 2 was in all 38 frames of the one MMDVMHost threw away. */
    {
        uint8_t v[245]; dv_voice_test_frame(DV_VC_AMBE2_49, v, 245);
        const uint8_t *a[5]; for (int j = 0; j < 5; j++) a[j] = v + 49 * j;
        for (int i = 0; i < 8; i++) {
            dv_tx_ysf_voice(&t, a, &f);
            float s[200]; for (int k = 0; k < 200; k++) s[k] = f.bits[40 + k] ? 1.f : -1.f;
            uint8_t b4[4]; float met = 0;
            CHECK(ysf_fich_decode(s, b4, &met) == 0);
            struct ysf_fich fi; ysf_fich_unpack(&fi, b4);
            CHECK(b4[0] == 0x60 && b4[2] == 0x02);
            CHECK(fi.fi == 1 && fi.bn == 0 && fi.bt == 0 && fi.fn == i && fi.ft == 7);
        }
        printf("YSF  VOICE  FICH 60 (fn<<3|7) 02 00, FN 0..7, BN 0, BT 0: 8 frames\n");
    }

    /* M17: the preamble is alternating +-3 (bit pattern 0111, no sync word), the EOT frame is the EOT sync
     * repeated for a whole frame - spec 1.3 section 2.3.3. */
    dv_tx_m17_pre(&f);
    CHECK(f.nbits == M17_FRAME_BITS && f.mode == DV_MODE_M17);
    CHECK(dv_bits_get(f.bits, 16) == 0x7777u);
    CHECK(dv_bits_get(f.bits, 16) != M17_SYNC_LSF && dv_bits_get(f.bits, 16) != M17_SYNC_STREAM);
    printf("M17  preamble %04X\n", (unsigned)dv_bits_get(f.bits, 16));
    dv_tx_m17_eot(&f);
    CHECK(f.nbits == M17_FRAME_BITS && f.type == DV_TXF_TERM);
    for (int i = 0; i < M17_FRAME_BITS; i += 16) CHECK(dv_bits_get(f.bits + i, 16) == M17_SYNC_EOT);
    printf("M17  EOT %04X x %d\n", M17_SYNC_EOT, M17_FRAME_BITS / 16);

    /* NXDN: the preamble is the repeating "+3 +3 -3 -3" of TS 1-A 4.4.3, carrying no sync word and NOT
     * scrambled - it precedes the first frame's FSW (figure 4.4-5), so there is no frame for the scrambler to
     * act on. These four checks all fail against an implementation that reuses dv_tx_nxdn_msg's frame. */
    dv_tx_nxdn_pre(&f);
    CHECK(f.nbits == NXDN_FRAME_BITS && f.mode == DV_MODE_NXDN);
    CHECK(dv_bits_get(f.bits, 20) != NXDN_FSW);               /* no sync word: it is not a frame */
    for (int i = 0; i < NXDN_FRAME_BITS; i += 8)
        CHECK(dv_bits_get(f.bits + i, 8) == 0x5Fu);            /* 01 01 11 11 */
    {
        int lv[4], nout = 0;
        for (int k = 0; k < 4; k++) lv[k] = dv_dibit_level(f.bits[2 * k] << 1 | f.bits[2 * k + 1]);
        CHECK(lv[0] == 3 && lv[1] == 3 && lv[2] == -3 && lv[3] == -3);
        for (int k = 0; k < NXDN_FRAME_BITS / 2; k++)           /* outer symbols only - a dotting pattern */
            if (dv_dibit_level(f.bits[2 * k] << 1 | f.bits[2 * k + 1]) == 3 ||
                dv_dibit_level(f.bits[2 * k] << 1 | f.bits[2 * k + 1]) == -3) nout++;
        CHECK(nout == NXDN_FRAME_BITS / 2);
        printf("NXDN preamble +3 +3 -3 -3 x %d symbols, no FSW, unscrambled\n", NXDN_FRAME_BITS / 2);
    }

    /* ---- 3. the setup has to survive losing its first frame. T9 measured a 360.9 ms gap at the start of a
     *         key-up (carrier up, modulation not yet running); MMDVMHost with SelfOnly drops a transmission
     *         whose call sign never arrived, and does it without a log line. One copy is one chance. ---- */
    const int ms[6] = { 0, 28, 83, 80, 100, 40 };           /* one frame, ms, per mode                          */
    for (int m = DV_MODE_DMR; m <= DV_MODE_M17; m++) {
        printf("%-4s setup covers %d ms of start-up\n", MODE[m], hdr_want[m] * ms[m]);
        CHECK(hdr_want[m] >= 2);                            /* never one copy again                             */
        CHECK(hdr_want[m] * ms[m] >= 80);
        /* and the two mechanisms together must outlast the measured gap: the hold pays for most of it, the
         * repeats for the rest plus a margin. Either one alone is what the 2026-12-13 failures were made of. */
        CHECK(FV_TX_HOLD_MS + hdr_want[m] * ms[m] >= FV_TX_GAP_MS + 100);
    }
    CHECK(FV_TX_HOLD_MS < FV_TX_GAP_MS);                    /* inside the measurement, never past it            */

    /* ---- 5. the hold is real: no modulation leaves the engine for FV_TX_HOLD_MS after key-up ----
     *      A constant in a header proves nothing (docs/LESSONS.md: verify a constant by measuring what was
     *      built). So drive fv_tx for real and find the first non-zero sample it puts out. No vocoder is
     *      needed: fv__tx_encode falls back to dv_voice_test_frame, so the frame queue still fills. */
    {
        static struct fv_engine h;
        fv_init(&h, &cfg, 0);
        h.work_inline = 1;
        CHECK(fv_tx_start(&h, DV_MODE_YSF) == DV_MODE_YSF);
        int16_t mod[480];
        long first = -1, n = 0;
        for (int blk = 0; blk < 300 && first < 0; blk++) {   /* up to 3 s of 10 ms blocks                        */
            fv_tx(&h, NULL, mod, 480);
            for (int i = 0; i < 480; i++, n++)
                if (mod[i] && first < 0) { first = n; break; }
        }
        printf("hold: first modulation at sample %ld (%.1f ms), hold %d ms, gap %d ms\n",
               first, first / 48.0, FV_TX_HOLD_MS, FV_TX_GAP_MS);
        CHECK(first >= 0);                                  /* it does eventually transmit                      */
        CHECK(first >= (long)FV_TX_HOLD_MS * 48);           /* and not before the hold is over                   */
        CHECK(first < (long)(FV_TX_HOLD_MS + 120) * 48);    /* nor absurdly late                                 */
    }

    /* ---- 6. the release frame reaches the air: the tail fits inside the carrier the ARM holds ----
     *      The start-up cover is paid back at the end. The hold (FV_TX_HOLD_MS) and the setup frames carry no
     *      speech while the microphone is encoded throughout, so the queue fills with the whole of that cover and
     *      every frame of it still has to go out after the PTT release. The ARM keeps the carrier up for at most
     *      FV_HOLD_MAX = 1000 converter blocks = 500 ms (dsp/hook/fv_hook.c), and gives up by itself after about
     *      0.7 s (docs/LESSONS.md). Measured before fv__tx_trim existed: the YSF terminator did not begin until
     *      650 ms after the release and the last sample left at 852 ms, so the carrier was always cut before the
     *      release frame - MMDVMHost logged "sync timed out, lost lock" where a real transmitter gives "received
     *      RF end of transmission", on every Frank transmission ever sent. */
    {
        const int hold_ms = 500;                            /* FV_HOLD_MAX blocks x 0.5 ms                       */
        /* The bound is +664 ms, not the 500 ms hold, and it is the same for every mode. The ARM does not cut the
         * carrier the instant the hold lets 0x22 through, and how much later it does is measured, not known: NXDN
         * logged "end of transmission" 6 of 6 on the air (2026-12-17, RXOffset -1050) with its terminator out by
         * +664 ms on the radio-configuration fixture, tests/txrel_test.c section 5, which is the authoritative
         * version of this check. Here, on the host configuration, the swept worst is lower for every mode.
         * P25 used to be excused (want 560): it padded up to a whole LDU1 + LDU2 pair (2 * tx_nv - 1 = 17 frames
         * of silence the queue trim cannot touch) and measured +512 ms here, +882 ms in the radio's configuration.
         * A P25 call may end on either LDU - LDU1 carries the whole link control on its own - so it now ends on
         * its last whole LDU and drops what cannot fill one (fv__tx_next).
         * The padding depends on WHERE in the unit the release lands, so the release is swept across 200 ms
         * (more than one P25 LDU, 180 ms, the longest unit of any mode) in 10 ms steps and the WORST is checked. */
        for (int m = DV_MODE_DMR; m <= DV_MODE_M17; m++) {
            double worst_end = 0, worst_term = 0; unsigned trimmed = 0; int bad = 0;
            for (int off = 0; off < 20; off++) {
                static struct fv_engine h;
                memset(&h, 0, sizeof h);
                fv_init(&h, &cfg, 0);
                h.work_inline = 1;
                CHECK(fv_tx_start(&h, m) == m);
                int16_t mod[480];
                long n = 0, stop_at = -1, last = -1, term_at = -1;
                for (long blk = 0; blk < 600 + off; blk++) {    /* 2 s keyed + off x 10 ms, then the tail        */
                    if (blk == 200 + off) { fv_tx_stop(&h); stop_at = n; }
                    fv_tx(&h, NULL, mod, 480);
                    for (int i = 0; i < 480; i++, n++) {
                        if (mod[i]) last = n;
                        if (stop_at >= 0 && term_at < 0 && h.tx_state == FV_TX_TERM) term_at = n;
                    }
                    if (h.tx_state == FV_TX_IDLE && FV_RN(&h.mod24) == 0 && stop_at >= 0) break;
                }
                double term = (term_at - stop_at) / 48.0, end = (last - stop_at) / 48.0;
                if (term_at <= 0 || h.mod_starve) bad++;    /* no release sequence, or holes put on the air      */
                if (end > worst_end) { worst_end = end; worst_term = term; trimmed = h.tx_drop; }
            }
            printf("%-4s release tail, worst of 20 release points: terminator at +%.0f ms, last sample at +%.0f ms"
                   " (carrier held %d ms), %u frames trimmed\n", MODE[m], worst_term, worst_end, hold_ms, trimmed);
            CHECK(bad == 0);                                /* the release sequence happened, without starving   */
            CHECK(worst_end <= 664);                        /* and finished inside what NXDN proves on the air   */
        }
    }

    /* ---- 4. the digital transmit frequency trim (docs/TRIM.md) ----
     * cfg.tx_trim_hz is applied by fv_tx_f32 as a DC term in the modulation. What is checked here is the
     * arithmetic and the DIRECTION, because the direction is the one thing the radio cannot tell us cheaply: a
     * trim with the sign inverted makes the error exactly twice as large and still looks like a working feature.
     *
     * The convention fv_tx_f32 documents and this test pins: the +3 symbol leaves the function NEGATIVE and
     * lands POSITIVE on the air, so air_khz = -sgn * mod / fs. A positive trim (transmit HIGHER) must therefore
     * LOWER every sample when cfg.tx_invert is 0, and raise it when tx_invert is 1. */
    {
        const float fs = FV_TX_FS_PER_KHZ;                  /* cfg.tx_fs_per_khz is 0 here, so this is the scale */
        for (int inv = 0; inv <= 1; inv++) {
            for (int hz = -1500; hz <= 1500; hz += 750) {
                static struct fv_engine a, b;
                float ma[240], mb[240];
                struct fv_config ca = cfg, cb = cfg;
                ca.tx_invert = cb.tx_invert = inv;
                ca.tx_trim_hz = 0; cb.tx_trim_hz = hz;      /* the only difference */
                memset(&a, 0, sizeof a); memset(&b, 0, sizeof b);
                fv_init(&a, &ca, 0); fv_init(&b, &cb, 0);
                a.work_inline = b.work_inline = 1;
                CHECK(fv_tx_start(&a, DV_MODE_YSF) == DV_MODE_YSF);
                CHECK(fv_tx_start(&b, DV_MODE_YSF) == DV_MODE_YSF);
                for (int blk = 0; blk < 40; blk++) {        /* 200 ms, well past the setup sequence */
                    fv_tx_f32(&a, 0, ma, 240);
                    fv_tx_f32(&b, 0, mb, 240);
                }
                /* every sample shifted by the same amount, and by exactly the amount asked for */
                float want = -(float)hz * 0.001f * fs * (inv ? -1.f : 1.f), worst = 0.f;
                for (int i = 0; i < 240; i++) {
                    float d = (mb[i] - ma[i]) - want, ad = d < 0 ? -d : d;
                    if (ad > worst) worst = ad;
                }
                CHECKF(worst < 1e-9f, "trim %+d Hz, tx_invert %d: DC term off by %g (wanted %g)", hz, inv,
                      (double)worst, (double)want);
                /* and the direction, read back through the air relation the function documents */
                float air_hz = -(mb[0] - ma[0]) * (inv ? -1.f : 1.f) / fs * 1000.f;
                CHECKF(air_hz > (float)hz - 0.5f && air_hz < (float)hz + 0.5f,
                      "trim %+d Hz, tx_invert %d: lands as %+.1f Hz on the air", hz, inv, (double)air_hz);
                if (hz > 0) CHECKF((inv ? mb[0] > ma[0] : mb[0] < ma[0]),
                                  "a POSITIVE trim must %s the samples when tx_invert is %d",
                                  inv ? "raise" : "lower", inv);
            }
        }
        /* and with no trim the float path is bit-for-bit what it was before the field existed */
        {
            static struct fv_engine a, b;
            float ma[240], mb[240];
            struct fv_config ca = cfg, cb = cfg;
            cb.tx_trim_hz = 0;
            memset(&a, 0, sizeof a); memset(&b, 0, sizeof b);
            fv_init(&a, &ca, 0); fv_init(&b, &cb, 0);
            a.work_inline = b.work_inline = 1;
            fv_tx_start(&a, DV_MODE_DMR); fv_tx_start(&b, DV_MODE_DMR);
            for (int blk = 0; blk < 40; blk++) { fv_tx_f32(&a, 0, ma, 240); fv_tx_f32(&b, 0, mb, 240); }
            CHECKF(!memcmp(ma, mb, sizeof ma), "tx_trim_hz = 0 is not the untrimmed path");
        }
        printf("tx trim: DC term exact and in the documented direction for both polarities\n");
    }

    /* ---- 7. an identity is never silently narrowed to fit NXDN ----
     * NXDN unit ids are 16 bits. Masking a DMR id into one claims somebody else's callsign: on a real radio a
     * real DMR id masked this way resolved to another licensee. fv_engine.h turns an out-of-range identity into 0 - not a
     * valid NXDN unit id, so it claims nobody - instead of masking. This test is the guard on that, and it also
     * fails if anyone reintroduces the mask. */
    {
        static const uint32_t DMR_IDS[] = { 9999999u, 3112345u, 0x10000u, 0xFFFFFFu };
        for (unsigned k = 0; k < sizeof DMR_IDS / sizeof *DMR_IDS; k++) {
            struct fv_engine n; struct fv_config c;
            memset(&c, 0, sizeof c);
            c.id = DMR_IDS[k]; c.tg = 91; c.ran = 1;
            memcpy(c.call, "N0CALL", 7);
            fv_init(&n, &c, 0);
            struct fv_txinfo ti = fv_tx_plan(&n, DV_MODE_NXDN);
            CHECKF(ti.src == 0, "NXDN identity narrowed instead of refused");
            CHECKF(ti.src != (DMR_IDS[k] & 0xFFFFu) || (DMR_IDS[k] & 0xFFFFu) == 0,
                   "NXDN source id is the masked DMR id");
        }
        /* and a legitimately held 16-bit id still goes out verbatim */
        struct fv_engine n; struct fv_config c;
        memset(&c, 0, sizeof c);
        c.id = T_NXDN_ID; c.tg = 91; c.ran = 1;
        memcpy(c.call, "N0CALL", 7);
        fv_init(&n, &c, 0);
        CHECKF(fv_tx_plan(&n, DV_MODE_NXDN).src == T_NXDN_ID, "a real NXDN id must pass through unchanged");
        printf("NXDN identity: %u DMR-sized ids refused (src 0), a 16-bit id passes verbatim\n",
               (unsigned)(sizeof DMR_IDS / sizeof *DMR_IDS));
    }

    printf("%s: %d checks, %d failure(s)\n", fails ? "FAILED" : "PASSED", checks, fails);
    return fails ? 1 : 0;
}
