/* pocsag_test.c - the POCSAG codeword layer (franken/dv_pocsag.h), against the specification's own numbers.
 *
 * What makes these checks non-circular (docs/HEADERS.md section 1): ITU-R M.584-2 annex 1 prints two whole
 * codewords bit by bit - the synchronisation codeword (table 1) and the idle codeword (table 2) - and separately
 * describes the BCH (31,21) generator polynomial in clause 1.4. The two are independent statements, so
 * re-encoding each printed codeword from its own 21 information bits and getting the printed value back is a
 * check of OUR coder against the STANDARD, not against itself. The same is then done against fourteen codewords
 * lifted from a real off-air transmission (tests/data/pocsag_1200_commons.pcm, public domain) - a third source
 * that knows nothing about either.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <string.h>
#include "../franken/dv_pocsag.h"

static int fails, checks;
#define CHECK(c) do { checks++; if (!(c)) { fails++; printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #c); } } while (0)
/* for loops: one line per run of failures, not one per iteration */
#define CHECK_EQ(a, b) do { checks++; if ((a) != (b)) { if (!fails++) printf("FAIL %s:%d: %s != %s\n", __FILE__, __LINE__, #a, #b); } } while (0)

/* M.584-2 1.3.1 table 1 and 1.3.4 table 2, transcribed from the Recommendation's "Bit No. / Bit" rows rather than
 * from any hexadecimal constant, so the hex in dv_pocsag.h is checked and not assumed. */
static const char *SYNC_BITS = "01111100110100100001010111011000";
/* Table 2 EXACTLY AS PRINTED. It is wrong: see check 2b. */
static const char *IDLE_BITS_AS_PRINTED = "01111010110010011100000110010111";
static uint32_t bits_to_u32(const char *s)
{
    uint32_t v = 0;
    for (int i = 0; i < 32; i++) v = (v << 1) | (uint32_t)(s[i] == '1');
    return v;
}

/* a tiny LCG, so the test is deterministic everywhere */
static uint32_t rs = 12345;
static uint32_t rnd(void) { rs = rs * 1664525u + 1013904223u; return rs >> 8; }

int main(void)
{
    pocsag_init();

    /* 1. the synchronisation codeword, bit by bit from table 1 */
    CHECK(bits_to_u32(SYNC_BITS) == POCSAG_SYNC);

    /* 2b. THE IDLE CODEWORD IN TABLE 2 IS MISPRINTED, by one bit, in the published Recommendation.
     *     Table 2 gives bit 10 = 1, which makes the word 0x7AC9C197. That word has BCH syndrome 0x1EE and ODD
     *     overall weight, so it violates clause 1.4 of the same Recommendation twice over; the BCH decoder puts
     *     it right in a single bit and lands on 0x7A89C197, which IS a valid codeword with even parity, IS the
     *     constant every implementation uses, and IS what the real transmission in tests/data sends - twice, as
     *     the fill at the end of its batch. Three independent witnesses against one printed table. We take the
     *     codeword, and this check exists so that nobody "corrects" dv_pocsag.h back to the table. */
    {
        uint32_t printed = bits_to_u32(IDLE_BITS_AS_PRINTED), fixed = printed;
        CHECK(printed == 0x7AC9C197u);
        CHECK(pocsag_bch_syn(printed >> 1) != 0 || dv_parity32(printed) != 0);
        CHECK(pocsag_cw_fix(&fixed, 2) == 1 && fixed == POCSAG_IDLE);
        CHECK(POCSAG_IDLE == 0x7A89C197u);
    }

    /* 2. 1.4: both are valid BCH (31,21) blocks with correct overall even parity, and re-encoding the 21
     *    information bits of each reproduces the printed 32 bits exactly. The sync codeword being a valid
     *    codeword is not stated in the Recommendation - it is a measured property of table 1, and it is a
     *    second independent confirmation of the generator polynomial. */
    CHECK(pocsag_bch_syn(POCSAG_IDLE >> 1) == 0 && dv_parity32(POCSAG_IDLE) == 0);
    CHECK(pocsag_cw_enc(POCSAG_IDLE >> 11) == POCSAG_IDLE);
    CHECK(pocsag_bch_syn(POCSAG_SYNC >> 1) == 0 && dv_parity32(POCSAG_SYNC) == 0);
    CHECK(pocsag_cw_enc(POCSAG_SYNC >> 11) == POCSAG_SYNC);

    /* 3. fourteen codewords of a real transmission (the address codeword and the thirteen message codewords of
     *    the Wikimedia Commons "POCSAG sample - 1200 bps" batch). Each must already be a valid codeword. */
    static const uint32_t real[14] = { 0x10AA5E2Eu, 0xEAD5AF90u, 0x8AC9B659u, 0xB46F031Eu, 0xE0C1858Cu,
                                       0xF660C063u, 0x9B3267ABu, 0xADAB57D9u, 0xEA2B212Au, 0xECD1BC11u,
                                       0xC18305C9u, 0xE1D98716u, 0xB06CC954u, 0x98B002E6u };
    for (int i = 0; i < 14; i++) {
        uint32_t c = real[i];
        CHECK(pocsag_cw_enc(real[i] >> 11) == real[i]);
        CHECK(pocsag_cw_fix(&c, 2) == 0 && c == real[i]);
    }

    /* 4. the extended code's minimum distance. Enumerating all 2^21 codewords is a second of CPU and it settles
     *    two things the references disagree about: BCH (31,21) is d = 5, and the 32nd parity bit makes the whole
     *    32-bit code d = 6 with every codeword of even weight. That even weight is why a 3-bit error can never be
     *    mistaken for a correctable one (checked in 7). */
    int minw31 = 99, minw32 = 99;
    for (uint32_t info = 1; info < (1u << 21); info++) {
        uint32_t cw = pocsag_cw_enc(info);
        int w32 = dv_popc32(cw), w31 = dv_popc32(cw >> 1);
        if (w32 < minw32) minw32 = w32;
        if (w31 < minw31) minw31 = w31;
        if ((w32 & 1) && minw32 >= 0) { minw32 = -1; }      /* an odd-weight codeword would break 7 */
    }
    CHECK(minw31 == 5);
    CHECK(minw32 == 6);

    /* 5. codeword classification, 1.3.2 / 1.3.3 / 1.3.4, and the RIC reconstruction of 1.2 */
    struct pocsag_cw c;
    pocsag_cw_parse(POCSAG_IDLE, &c);
    CHECK(c.kind == POCSAG_CW_IDLE);
    uint32_t addr = pocsag_cw_enc((0u << 20) | (0x2AAAAu << 2) | 2u);     /* flag 0, address 0x2AAAA, function 2 */
    pocsag_cw_parse(addr, &c);
    CHECK(c.kind == POCSAG_CW_ADDR && c.addr18 == 0x2AAAAu && c.func == 2);
    CHECK(pocsag_ric(c.addr18, 5) == (0x2AAAAu << 3 | 5u));
    uint32_t msg = pocsag_cw_enc((1u << 20) | 0x5A5A5u);
    pocsag_cw_parse(msg, &c);
    CHECK(c.kind == POCSAG_CW_MSG && c.msg20 == 0x5A5A5u);
    /* the real batch read the right way round: address 0x008552, function 3, frame 0 -> RIC 273040 */
    pocsag_cw_parse(real[0], &c);
    CHECK(c.kind == POCSAG_CW_ADDR && c.addr18 == 0x008552u && c.func == 3 && pocsag_ric(c.addr18, 0) == 273040u);

    /* 6. one- and two-bit correction, every position, over random codewords */
    int bad1 = 0, bad2 = 0;
    for (int k = 0; k < 4000; k++) {
        uint32_t cw = pocsag_cw_enc(rnd() & 0x1FFFFFu);
        for (int p = 0; p < 32; p++) {
            uint32_t x = cw ^ (1u << p); int e = pocsag_cw_fix(&x, 2);
            if (e != 1 || x != cw) bad1++;
        }
        int p = (int)(rnd() % 32), q = (int)(rnd() % 32);
        if (q == p) q = (q + 1) % 32;
        uint32_t x = cw ^ (1u << p) ^ (1u << q); int e = pocsag_cw_fix(&x, 2);
        if (e != 2 || x != cw) bad2++;
    }
    CHECK(bad1 == 0);
    CHECK(bad2 == 0);
    /* maxfix 1 must refuse the two-bit words it cannot reach, and never claim to have fixed them */
    int refused = 0;
    for (int k = 0; k < 2000; k++) {
        uint32_t cw = pocsag_cw_enc(rnd() & 0x1FFFFFu);
        int p = (int)(rnd() % 32), q = (int)(rnd() % 32);
        if (q == p) q = (q + 1) % 32;
        uint32_t x = cw ^ (1u << p) ^ (1u << q);
        if (pocsag_cw_fix(&x, 1) < 0) refused++;
    }
    CHECK(refused == 2000);

    /* 7. three bit errors: the extended code has distance 6 and only even-weight codewords, so a weight-3 error
     *    always leaves odd weight and is always REJECTED - never silently miscorrected into a plausible page. */
    int accepted3 = 0;
    for (int k = 0; k < 20000; k++) {
        uint32_t cw = pocsag_cw_enc(rnd() & 0x1FFFFFu);
        int p = (int)(rnd() % 32), q, t;
        do { q = (int)(rnd() % 32); } while (q == p);
        do { t = (int)(rnd() % 32); } while (t == p || t == q);
        uint32_t x = cw ^ (1u << p) ^ (1u << q) ^ (1u << t);
        if (pocsag_cw_fix(&x, 2) >= 0) accepted3++;
    }
    CHECK(accepted3 == 0);

    /* 8. numeric message format, 2.1 table 3. "12 - 345" packs five characters a codeword, bit No. 1 first,
     *    and the tail is filled with spaces, which must be trimmed. The expected bits are built here from the
     *    table's own 4-bit combinations. */
    {
        static const char *txt = "12 - 345";
        struct pocsag_msg m; pocsag_msg_begin(&m, 1234567u, 0);
        CHECK(m.fmt == POCSAG_FMT_NUMERIC && !m.fmt_guess);
        uint32_t w = 0; int nb = 0;
        for (int i = 0; i < 10; i++) {                       /* 8 characters then two spaces of fill            */
            int v = 12;                                      /* table 3: 1100 = Space                            */
            if (i < 8) { const char *q = pocsag_numtab; for (int j = 0; j < 16; j++) if (q[j] == txt[i]) v = j; }
            for (int b = 0; b < 4; b++) { w = (w << 1) | (uint32_t)((v >> b) & 1); if (++nb == 20) { pocsag_msg_bits(&m, w); w = 0; nb = 0; } }
        }
        pocsag_msg_end(&m);
        CHECK(m.ncw == 2);
        CHECK(!strcmp(m.text, "12 - 345"));
    }

    /* 9. alphanumeric, 2.2: 7 bits a character, bit No. 1 first, characters straddling codeword boundaries, the
     *    tail filled with NUL. 20 and 7 are coprime, so every character position is exercised by a long enough
     *    message - "FRANK MODE DE N0CALL" is 140 bits = exactly 7 codewords, so one more is added to force the
     *    straddle and the trimming. */
    {
        static const char *txt = "FRANK MODE DE N0CALL?";
        struct pocsag_msg m; pocsag_msg_begin(&m, 7u, 3);
        CHECK(m.fmt == POCSAG_FMT_ALPHA && !m.fmt_guess);
        uint32_t w = 0; int nb = 0, ncw = 0;
        for (int i = 0; txt[i]; i++)
            for (int b = 0; b < 7; b++) { w = (w << 1) | (uint32_t)((txt[i] >> b) & 1); if (++nb == 20) { pocsag_msg_bits(&m, w); ncw++; w = 0; nb = 0; } }
        while (nb) { w = (w << 1); if (++nb == 20) { pocsag_msg_bits(&m, w); ncw++; w = 0; nb = 0; } }  /* NUL fill */
        pocsag_msg_end(&m);
        CHECK(!strcmp(m.text, "FRANK MODE DE N0CALL?"));
        CHECK(m.ncw == ncw && ncw == 8);
    }

    /* 10. function bits 01 and 10 have no standard text format: assembled as alphanumeric, and SAID to be a guess */
    {
        struct pocsag_msg m; pocsag_msg_begin(&m, 7u, 1);
        CHECK(m.fmt == POCSAG_FMT_ALPHA && m.fmt_guess);
        pocsag_msg_begin(&m, 7u, 3);
        CHECK(!m.fmt_guess);
    }

    /* 11. 2.5.1: two successive indecipherable codewords end a message, one does not */
    {
        struct pocsag_msg m; pocsag_msg_begin(&m, 7u, 3);
        CHECK(pocsag_msg_bad(&m) == 0);
        CHECK(pocsag_msg_bad(&m) == 1);
        pocsag_msg_begin(&m, 7u, 3);
        CHECK(pocsag_msg_bad(&m) == 0);
        pocsag_msg_bits(&m, 0x02021u);                       /* a good codeword resets the run                   */
        CHECK(pocsag_msg_bad(&m) == 0);
    }

    /* 12. a message longer than the buffer is truncated and says so, and never writes past text[] */
    {
        struct pocsag_msg m; pocsag_msg_begin(&m, 7u, 3);
        uint32_t w = 0; int nb = 0;
        for (int i = 0; i < 200; i++)                        /* 'A' repeated: 7 bits into 20, so it straddles    */
            for (int b = 0; b < 7; b++) { w = (w << 1) | (uint32_t)(('A' >> b) & 1); if (++nb == 20) { pocsag_msg_bits(&m, w); w = 0; nb = 0; } }
        pocsag_msg_end(&m);
        CHECK(m.trunc == 1);
        CHECK((int)strlen(m.text) == POCSAG_TEXT_MAX);
        CHECK(m.nch > POCSAG_TEXT_MAX);
        for (int i = 0; i < POCSAG_TEXT_MAX; i++) CHECK_EQ(m.text[i], 'A');
    }

    printf("pocsag_test: %s: %d checks, %d failure(s)\n", fails ? "FAILED" : "PASSED", checks, fails);
    return fails ? 1 : 0;
}
