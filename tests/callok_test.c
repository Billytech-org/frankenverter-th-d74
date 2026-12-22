/* callok_test.c - dv__call_ok: which 10-byte YSF call sign fields name a destination and which do not.
 *
 * Why this test exists. On 2026-12-17 the owner's radio showed `UR: *****FAbmm` beside a correctly decoded
 * `N0CALL` while receiving YSF. There was no decode fault: the SOURCE field of the same FEC block was perfect,
 * so the Dest bytes were exactly what the air carried - 2A 2A 2A 2A 2A 46 41 62 6D 6D, with lowercase letters
 * a call sign field cannot hold. The receiver now refuses a field that is not a call sign and lets the
 * broadcast fallback answer instead.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary   (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <string.h>
#include "../franken/dv_rx.h"

static int fails, checks;
#define CHECK(c, ...) do { checks++; if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); \
                           printf(__VA_ARGS__); printf("\n"); } } while (0)

int main(void)
{
    /* the field measured off the air, byte for byte */
    const char air[] = { 0x2A, 0x2A, 0x2A, 0x2A, 0x2A, 0x46, 0x41, 0x62, 0x6D, 0x6D, 0 };
    CHECK(!dv__call_ok(air), "the field from the owner's radio names no destination");

    CHECK(!dv__call_ok("**********"), "the YSF all-call field is a broadcast, not a destination");
    CHECK(!dv__call_ok("*"), "one star is still a broadcast");
    CHECK(!dv__call_ok(""), "an empty field names nothing");

    CHECK(dv__call_ok("N0CALL"), "a plain call sign is a destination");
    CHECK(dv__call_ok("N0CALL-7"), "a call sign with an SSID is a destination");
    CHECK(dv__call_ok("N0CALL/P"), "a call sign with a slash is a destination");
    CHECK(dv__call_ok("ALL"), "a named room is a destination");
    CHECK(dv__call_ok("N0CALL    "), "trailing spaces do not disqualify a call sign");
    CHECK(dv__call_ok("PARROT"), "a reflector name is a destination");

    /* one bad character anywhere is enough: these are the ones that actually turned up */
    CHECK(!dv__call_ok("N0CALl"), "a lowercase letter is not a call sign character");
    CHECK(!dv__call_ok("N0CAL\x01"), "a control byte is not a call sign character");
    CHECK(!dv__call_ok("N0CAL\xFF"), "a high byte is not a call sign character");
    CHECK(!dv__call_ok("N0CAL#"), "punctuation is not a call sign character");

    /* a star mixed with real characters is a wildcard pattern, not a broadcast: still a named destination */
    CHECK(dv__call_ok("KF4*"), "a star beside real characters is a pattern, and names something");

    printf("%s: %d checks, %d failed\n", fails ? "FAIL" : "OK", checks, fails);
    return fails ? 1 : 0;
}
