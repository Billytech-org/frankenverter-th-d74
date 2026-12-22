/* txgate_test.c - the DSP hook's transmit gate (src/fv_txgate.h): when Frank Mode may take a key-up over, and the
 * own call sign from the transmit header's MY field, and the hook's shared transmit flags (fvt_*).
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <string.h>
#include "../src/fv_txgate.h"

static int fails, checks;
#define CHECK(c) do { checks++; if (!(c)) { fails++; printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #c); } } while (0)
#define CHECK_QUIET(c) do { if (!(c)) { fails++; printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #c); } } while (0)

int main(void)
{
    struct fv_txgate g;
    memset(&g, 0, sizeof g);

    /* 1. no mode chosen (nothing heard, D-STAR heard): stock, encode commands change nothing */
    CHECK(fvg_keyup(&g, 0, 1, 1, 100) == 0);
    CHECK(g.state == FVG_IDLE && g.why == FVG_WHY_NOMODE);
    CHECK(fvg_encode(&g, 140) == FVG_EV_NONE && g.state == FVG_IDLE);

    /* 2. a mode, band A not in DV (band A FM; band B transmitting with band A in FM) */
    CHECK(fvg_keyup(&g, 4, 0, 0, 100) == 0 && g.why == FVG_WHY_NOTDV);
    CHECK(fvg_keyup(&g, 4, 0, 1, 100) == 0 && g.why == FVG_WHY_NOTDV);   /* band B in DV: not Frank Mode's */
    CHECK(fvg_encode(&g, 140) == FVG_EV_NONE && g.state == FVG_IDLE);

    /* 3. band A in DV but an FM transmission (band B FM, the T1 defect): stock, nothing held, no timer */
    CHECK(fvg_keyup(&g, 4, 1, 0, 100) == 0 && g.state == FVG_IDLE && g.why == FVG_WHY_NOTXDV);
    CHECK(fvg_tick(&g, 100 + 10 * FVG_ENC_WAIT) == FVG_EV_NONE && g.state == FVG_IDLE);

    /* 4. band A transmits DV: Frank Mode at the key-up, on trial; the first encode command 469 blocks later (the
     *    emulator's 234.5 ms) confirms it, once */
    CHECK(fvg_keyup(&g, 4, 1, 1, 1000) == 1 && g.state == FVG_TRIAL && g.why == FVG_WHY_FRANK && g.mode == 4);
    CHECK(fvg_tick(&g, 1469) == FVG_EV_NONE && g.state == FVG_TRIAL);
    CHECK(fvg_encode(&g, 1469) == FVG_EV_CONFIRM && g.state == FVG_ON && g.enc_delay == 469);
    CHECK(fvg_encode(&g, 1509) == FVG_EV_NONE && g.state == FVG_ON);   /* later ones: nothing more */
    CHECK(fvg_tick(&g, 1000 + 10 * FVG_ENC_WAIT) == FVG_EV_NONE && g.state == FVG_ON);   /* confirmed: no timeout */
    fvg_end(&g);
    CHECK(g.state == FVG_IDLE);

    /* 5. on trial, no encode command: given back after FVG_ENC_WAIT, exactly once */
    fvg_keyup(&g, 1, 1, 1, 2000);
    CHECK(fvg_tick(&g, 2000 + FVG_ENC_WAIT) == FVG_EV_NONE && g.state == FVG_TRIAL);   /* at the limit: still on */
    CHECK(fvg_tick(&g, 2001 + FVG_ENC_WAIT) == FVG_EV_REVERT && g.state == FVG_IDLE && g.why == FVG_WHY_NOENC);
    CHECK(fvg_tick(&g, 2002 + FVG_ENC_WAIT) == FVG_EV_NONE);
    CHECK(fvg_encode(&g, 2003 + FVG_ENC_WAIT) == FVG_EV_NONE && g.state == FVG_IDLE);

    /* 6. an encode command right at the limit confirms; one after it gives the transmission back (no tick between) */
    fvg_keyup(&g, 5, 1, 1, 3000);
    CHECK(fvg_encode(&g, 3000 + FVG_ENC_WAIT) == FVG_EV_CONFIRM && g.enc_delay == FVG_ENC_WAIT);
    fvg_keyup(&g, 5, 1, 1, 4000);
    CHECK(fvg_encode(&g, 4001 + FVG_ENC_WAIT) == FVG_EV_REVERT && g.state == FVG_IDLE && g.why == FVG_WHY_NOENC);

    /* 7. the window covers the measured delay with room to spare */
    CHECK(FVG_ENC_WAIT >= 469u + 200u && FVG_ENC_WAIT <= 1000u);   /* 100 ms over it, at most 0.5 s */

    /* 8. the block counter wraps; a new key-up resets the delay */
    fvg_keyup(&g, 1, 1, 1, 0xFFFFFFF0u);
    CHECK(fvg_tick(&g, 0x20u) == FVG_EV_NONE && g.state == FVG_TRIAL);
    CHECK(fvg_encode(&g, 0x30u) == FVG_EV_CONFIRM && g.enc_delay == 0x40u);
    fvg_keyup(&g, 4, 1, 1, 6000);
    CHECK(g.state == FVG_TRIAL && g.enc_delay == 0);
    fvg_end(&g);

    /* 10. the hook's give-back sequence with the shared flags: Frank Mode takes a key-up, PTT is released (held),
     *     no encode command comes within FVG_ENC_WAIT: stock again and the held release goes, exactly once */
    {
        struct fv_txflags f;
        memset(&f, 0, sizeof f);
        CHECK(fvg_keyup(&g, 4, 1, 1, 7000) == 1);
        fvt_take(&f);
        CHECK(f.override && f.req_start && f.hold22 && !f.pend22);
        f.req_start = 0; f.started = 1;                           /* the idle work started the transmitter */
        CHECK(fvt_ptt_release(&f) == 1 && f.pend22 && f.req_stop);  /* 0x22 at 7100: held */
        f.req_stop = 0;                                           /* the idle work stopped it */
        int let = 0;
        for (uint32_t t = 7101; t <= 7000 + FVG_ENC_WAIT; t++) {  /* the converter's blocks: nothing yet */
            CHECK_QUIET(fvg_tick(&g, t) == FVG_EV_NONE);
            let += fvt_hold_tick(&f, 0, 1000000);
        }
        CHECK(let == 0 && f.pend22 && f.override);
        CHECK(fvg_tick(&g, 7001 + FVG_ENC_WAIT) == FVG_EV_REVERT && g.why == FVG_WHY_NOENC);
        CHECK(fvt_give_back(&f) == 1);                            /* the held release goes */
        CHECK(!f.override && !f.hold22 && !f.pend22 && !f.req_start && f.req_stop);
        CHECK(fvt_hold_tick(&f, 1, 0) == 0 && fvt_give_back(&f) == 0 && fvt_rx_back(&f) == 0);   /* only once */
        CHECK(fvt_ptt_release(&f) == 0);                          /* a later 0x22 is not held */
    }
    /* 11. a refused key-up clears what an earlier transmission left (the hook calls fvt_give_back on refusal) */
    {
        struct fv_txflags f;
        memset(&f, 0, sizeof f);
        fvt_take(&f); f.req_start = 0; f.started = 1; fvt_ptt_release(&f);    /* 0x22 held, 0x01 [01] lost */
        CHECK(fvg_keyup(&g, 4, 1, 0, 8000) == 0);                 /* band B FM next */
        CHECK(fvt_give_back(&f) == 1 && !f.override && !f.hold22 && !f.pend22 && f.req_stop);
        CHECK(fvt_ptt_release(&f) == 0);                          /* its 0x22 goes straight through */
    }
    /* 12. a held release goes when the terminator is out, or after max blocks */
    {
        struct fv_txflags f;
        memset(&f, 0, sizeof f);
        fvt_take(&f); f.started = 1; fvt_ptt_release(&f);
        CHECK(fvt_hold_tick(&f, 0, 3) == 0 && fvt_hold_tick(&f, 1, 3) == 1 && !f.pend22 && !f.hold22);
        fvt_take(&f); f.started = 1; fvt_ptt_release(&f);
        CHECK(fvt_hold_tick(&f, 0, 2) == 0 && fvt_hold_tick(&f, 0, 2) == 0 && fvt_hold_tick(&f, 0, 2) == 1);
        fvt_take(&f); f.started = 1; fvt_ptt_release(&f);
        CHECK(fvt_rx_back(&f) == 1 && !f.override && f.req_stop);  /* back to receive while held: let go, counted */
    }

    /* 9. MY from the transmit header as the ARM writes it at 0x80000644 (emulator chapter 14: flags, RPT2, RPT1, UR,
     * MY, suffix, 39 bytes on-air order): MY at 27..34, space padded */
    {
        char hdr[39 + 1];
        memcpy(hdr, "\0\0\0" "DIRECT  " "DIRECT  " "CQCQCQ  " "N0TEST  " "    ", 39);
        char c[10], call[10];
        CHECK(fvg_my_call(hdr + FVG_TXHDR_MY, c) == 6 && !strcmp(c, "N0TEST"));
        fvg_set_call(call, hdr + FVG_TXHDR_MY, "N0CALL");
        CHECK(!strcmp(call, "N0TEST"));
        memcpy(hdr + FVG_TXHDR_MY, "        ", 8);                          /* blank: the built-in default */
        fvg_set_call(call, hdr + FVG_TXHDR_MY, "N0CALL");
        CHECK(!strcmp(call, "N0CALL"));
        memset(hdr + FVG_TXHDR_MY, 0, 8);                                   /* NULs count as blank */
        CHECK(fvg_my_call(hdr + FVG_TXHDR_MY, c) == 0 && c[0] == 0);
        memcpy(hdr + FVG_TXHDR_MY, "N0CALL/P", 8);                          /* all 8 used */
        CHECK(fvg_my_call(hdr + FVG_TXHDR_MY, c) == 8 && !strcmp(c, "N0CALL/P"));
        memcpy(hdr + FVG_TXHDR_MY, "N0 X\x01   ", 8);                       /* control character -> space, then trimmed */
        CHECK(fvg_my_call(hdr + FVG_TXHDR_MY, c) == 4 && !strcmp(c, "N0 X"));
        memcpy(hdr + FVG_TXHDR_MY, "N0\x01X\x7f\x01  ", 8);                    /* inner ones stay as spaces */
        CHECK(fvg_my_call(hdr + FVG_TXHDR_MY, c) == 4 && !strcmp(c, "N0 X"));
        memcpy(hdr + FVG_TXHDR_MY, "\x01\x02\x03\x04\x05\x06\x07\x08", 8);   /* all control characters: blank */
        CHECK(fvg_my_call(hdr + FVG_TXHDR_MY, c) == 0 && c[0] == 0);
        fvg_set_call(call, hdr + FVG_TXHDR_MY, "N0CALL");
        CHECK(!strcmp(call, "N0CALL"));
        memcpy(hdr + FVG_TXHDR_MY, "N0TEST\0 ", 8);                         /* NUL then space: both trimmed */
        CHECK(fvg_my_call(hdr + FVG_TXHDR_MY, c) == 6 && !strcmp(c, "N0TEST"));
    }

    printf("txgate_test: %d checks, %d failed\n", checks, fails);
    return fails != 0;
}
