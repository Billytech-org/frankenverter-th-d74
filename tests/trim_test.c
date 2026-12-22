/* trim_test.c - arm/patch/fv_trim.h: the transmit frequency trim as menu item 655 reads, shows and writes it.
 *   build/trim_test          run the checks; exit status 0 = all PASS
 *   build/trim_test --dump   print "HZ SET HEX32" for a range of values, one per line; the 32 hex digits are the
 *                            sealed 16-byte v1 block. tests/test_trimmenu.py compares those bytes with the ones
 *                            tools/frankcfg.py writes, so the on-radio writer and the host writer cannot drift.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <string.h>
#include "../arm/patch/fv_trim.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

/* a valid v1 block with the trim field as an older block holds it (0xFFFF), exactly as fvp_v1_repair leaves it */
static void v1_make(uint8_t *b, uint32_t id, int slot)
{
    memset(b, 0xFF, 16);
    b[0] = 'F'; b[1] = 'V'; b[2] = 1; b[3] = 0xFF; b[4] = (uint8_t)slot;
    b[6] = b[7] = 0; fvp_put(b + 8, 4, id);
    fvp_v1_seal(b);
}

/* what the menu does on ENT: parse the field, write the two bytes, reseal (fv_settings_save's fvp_v1_seal) */
static int menu_enter(uint8_t *b, const char *field)
{
    int hz, set;
    if (!fv_trim_parse(field, &hz, &set)) return 0;
    fv_trim_store(b, hz, set);
    fvp_v1_seal(b);
    return 1;
}

static void dump_block(int hz, int set)
{
    uint8_t b[16];
    int i;
    v1_make(b, 3112345, 1);
    fv_trim_store(b, hz, set);
    fvp_v1_seal(b);
    printf("%d %d ", hz, set);
    for (i = 0; i < 16; i++) printf("%02x", b[i]);
    printf("\n");
}

int main(int argc, char **argv)
{
    uint8_t b[16];
    char f[FV_TRIM_FIELD + 1];
    int hz, set;

    if (argc > 1 && !strcmp(argv[1], "--dump")) {
        int v[] = { -1500, -903, -451, -450, -226, -113, -2, -1, 0, 1, 2, 113, 226, 450, 451, 903, 1354, 1500 };
        unsigned i;
        dump_block(0, 0);                                  /* the unset encoding */
        for (i = 0; i < sizeof v / sizeof *v; i++) dump_block(v[i], 1);
        return 0;
    }

    /* ---------------------------------------------------------------- the two states, and the byte that holds them */
    v1_make(b, 3112345, 1);
    CHECK(!fv_trim_is_set(b), "a block written before the field existed is unset");
    CHECK(fvp_v1_trim(b) == 0 && fv_trim_raw(b) == FVP_TRIM_UNSET, "and reads as no trim");
    fv_trim_format(b, f);
    CHECK(!strcmp(f, "     "), "unset shows a blank field, not a zero: %s", f);

    fv_trim_store(b, 0, 1); fvp_v1_seal(b);
    CHECK(fv_trim_is_set(b), "an explicit zero IS set - this is the state frankcfg cannot write");
    CHECK(fv_trim_raw(b) == 0 && fvp_v1_trim(b) == 0, "and still applies no trim");
    fv_trim_format(b, f);
    CHECK(!strcmp(f, "0    "), "an explicit zero shows as 0: %s", f);
    CHECK(fvp_v1_state(b) == 1 && fvp_sum(b, 16) == 0, "the block is still sealed");
    CHECK(b[14] == 0xFF, "byte +14 stays reserved");

    fv_trim_store(b, 0, 0); fvp_v1_seal(b);
    CHECK(!fv_trim_is_set(b) && b[12] == 0xFF && b[13] == 0xFF, "clearing writes 0xFFFF back");

    /* ---------------------------------------------------------------- the field text, both directions */
    {
        struct { int hz; const char *text; } t[] = {
            { 450, "450  " }, { -450, "-450 " }, { 1500, "1500 " }, { -1500, "-1500" },
            { 1, "1    " }, { -1, "     " },      /* -1 IS the unset encoding: it reads back blank (docs/TRIM.md) */
            { 903, "903  " }, { -2, "-2   " },
        };
        unsigned i;
        for (i = 0; i < sizeof t / sizeof *t; i++) {
            v1_make(b, 0, 2);
            fv_trim_store(b, t[i].hz, 1); fvp_v1_seal(b);
            fv_trim_format(b, f);
            CHECK(!strcmp(f, t[i].text), "%d shows as \"%s\", wanted \"%s\"", t[i].hz, f, t[i].text);
            if (t[i].hz != -1) {
                CHECK(fvp_v1_trim(b) == t[i].hz, "%d reads back", t[i].hz);
                CHECK(menu_enter(b, t[i].text) && fvp_v1_trim(b) == t[i].hz, "%d survives a retype", t[i].hz);
            }
        }
    }

    /* every value in range round-trips through the text the editor shows */
    for (hz = -FVP_TRIM_MAX; hz <= FVP_TRIM_MAX; hz++) {
        uint8_t c[16];
        if (hz == FVP_TRIM_UNSET) continue;                /* the documented quirk, checked above */
        v1_make(b, 3112345, 1);
        fv_trim_store(b, hz, 1); fvp_v1_seal(b);
        fv_trim_format(b, f);
        v1_make(c, 3112345, 1);
        if (!menu_enter(c, f)) { CHECK(0, "the field %s the editor showed for %d is refused", f, hz); continue; }
        CHECK(!memcmp(b, c, 16), "%d does not round-trip through \"%s\"", hz, f);
        CHECK(fvp_sum(c, 16) == 0, "%d leaves the block sealed", hz);
    }

    /* ---------------------------------------------------------------- what the editor refuses, and what it clears */
    CHECK(fv_trim_parse("     ", &hz, &set) && !set, "a blank field is no trim");
    CHECK(fv_trim_parse("", &hz, &set) && !set, "and so is an empty one");
    CHECK(fv_trim_parse("0", &hz, &set) && set && hz == 0, "a typed 0 is an explicit zero");
    CHECK(fv_trim_parse("-0", &hz, &set) && set && hz == 0, "and so is -0");
    CHECK(fv_trim_parse("1500", &hz, &set) && hz == 1500, "1500 is in range");
    CHECK(fv_trim_parse("-1500", &hz, &set) && hz == -1500, "-1500 is in range");
    CHECK(!fv_trim_parse("1501", &hz, &set), "1501 is refused, not clamped");
    CHECK(!fv_trim_parse("-1501", &hz, &set), "-1501 is refused");
    CHECK(!fv_trim_parse("99999", &hz, &set), "a field full of digits is refused");
    CHECK(!fv_trim_parse("-", &hz, &set), "a lone minus sign is refused");
    CHECK(!fv_trim_parse("4-50", &hz, &set), "a minus sign after a digit is refused");
    CHECK(!fv_trim_parse("--450", &hz, &set), "two minus signs are refused");
    CHECK(!fv_trim_parse("45A", &hz, &set), "a letter is refused");
    CHECK(fv_trim_parse(" 450", &hz, &set) && hz == 450, "a leading blank is skipped (the editor closes them up)");
    CHECK(fv_trim_parse("4 50", &hz, &set) && hz == 450, "and so is an inner one");

    /* a refused field must leave the block exactly as it was, beep and nothing else */
    v1_make(b, 3112345, 1);
    fv_trim_store(b, 450, 1); fvp_v1_seal(b);
    {
        uint8_t before[16];
        memcpy(before, b, 16);
        CHECK(!menu_enter(b, "9999"), "9999 is refused");
        CHECK(!memcmp(before, b, 16), "a refused value changes nothing");
    }

    /* ---------------------------------------------------------------- the read side still clamps (fvp_trim_decode) */
    v1_make(b, 0, 2);
    b[12] = 0x28; b[13] = 0x23; fvp_v1_seal(b);            /* 9000 Hz, which this editor cannot write */
    CHECK(fv_trim_is_set(b) && fvp_v1_trim(b) == FVP_TRIM_MAX, "a block written elsewhere is clamped on read");
    fv_trim_format(b, f);
    CHECK(!strcmp(f, "1500 "), "and is shown as what the module transmits: %s", f);

    printf(fails ? "trim_test: %d FAILED\n" : "trim_test: all PASS\n", fails);
    return fails != 0;
}
