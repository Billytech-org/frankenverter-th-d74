/* route_test.c - src/fv_route.h: route strings and destinations (docs/ROUTES.md). Exit status 0 = all PASS.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <string.h>
#include "../franken/dv_tx.h"
#include "../src/fv_route.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

/* 8-character space-padded field */
static const char *F(const char *s) { static char b[4][9]; static int k; char *o = b[k++ & 3]; memset(o, ' ', 8); memcpy(o, s, strlen(s) > 8 ? 8 : strlen(s)); o[8] = 0; return o; }

int main(void)
{
    struct fv_route r;
    /* fixed routes */
    CHECK(fv_route_parse(F("DMR2C1 B"), F("FRANK  G"), F("TG3100"), &r) == 1, "DMR2C1");
    CHECK(r.mode == DV_MODE_DMR && r.slot == 2 && r.cc == 1 && r.dest && r.dst == 3100 && r.group, "DMR2C1 fields");
    fv_route_parse(F("DMR1C12"), F("FRANK  G"), F("P3112345"), &r);
    CHECK(r.fixed && r.slot == 1 && r.cc == 12 && r.dst == 3112345 && !r.group, "DMR1C12 private");
    fv_route_parse(F("DMRC7"), F("FRANK  G"), F("CQCQCQ"), &r);
    CHECK(r.fixed && r.slot == 0 && r.cc == 7 && !r.dest, "DMRC7, reply");
    CHECK(!fv_route_parse(F("DMR2C16"), F("FRANK  G"), F(""), &r) && r.mode == 0, "colour code 16 refused");
    CHECK(!fv_route_parse(F("DMR3C1"), F("FRANK  G"), F(""), &r), "slot 3 refused");
    fv_route_parse(F("P25293"), F("FRANK  G"), F("TG10200"), &r);
    CHECK(r.fixed && r.mode == DV_MODE_P25 && r.nac == 0x293 && r.dst == 10200, "P25293");
    fv_route_parse(F("P25F7E"), F("FRANK  G"), F(""), &r);
    CHECK(r.fixed && r.nac == 0xF7E && !r.dest, "P25F7E");
    CHECK(!fv_route_parse(F("P2529"), F("FRANK  G"), F(""), &r), "P25 needs 3 hex digits");
    fv_route_parse(F("NXD1"), F("FRANK  G"), F("65000"), &r);
    CHECK(r.fixed && r.mode == DV_MODE_NXDN && r.ran == 1 && r.dst == 65000 && r.group, "NXD1, plain number = group");
    fv_route_parse(F("YSF10"), F("FRANK  G"), F("ALL"), &r);
    CHECK(r.fixed && r.mode == DV_MODE_YSF && r.dgid == 10 && r.dest && !strcmp(r.to, "ALL"), "YSF10 ALL");
    fv_route_parse(F("M17C0"), F("FRANK  G"), F("W1AW"), &r);
    CHECK(r.fixed && r.mode == DV_MODE_M17 && r.can == 0 && !strcmp(r.to, "W1AW"), "M17C0 W1AW");
    /* not Frank entries */
    CHECK(!fv_route_parse(F("DIRECT"), F("DIRECT"), F("TG3100"), &r) && r.mode == 0 && r.dest && r.dst == 3100,
          "DV channel: UR only");
    CHECK(!fv_route_parse(F("DMR2C1 B"), F("W1AW   G"), F("CQCQCQ"), &r) && r.mode == 0 && r.cc == -1,
          "D-STAR gateway: RPT1 not read");
    CHECK(!fv_route_parse(F("FRANK  B"), F("FRANK  G"), F(""), &r), "bad route string");
    /* writing */
    char o[10];
    fv_route_fmt(o, DV_MODE_DMR, 2, 1, 0, 0, 0, 0);  CHECK(!strcmp(o, "DMR2C1"), "fmt %s", o);
    fv_route_fmt(o, DV_MODE_DMR, 0, 12, 0, 0, 0, 0); CHECK(!strcmp(o, "DMRC12"), "fmt %s", o);
    fv_route_fmt(o, DV_MODE_P25, 0, 0, 0x293, 0, 0, 0); CHECK(!strcmp(o, "P25293"), "fmt %s", o);
    fv_route_fmt(o, DV_MODE_NXDN, 0, 0, 0, 1, 0, 0); CHECK(!strcmp(o, "NXD1"), "fmt %s", o);
    fv_route_fmt(o, DV_MODE_YSF, 0, 0, 0, 0, 10, 0); CHECK(!strcmp(o, "YSF10"), "fmt %s", o);
    fv_route_fmt(o, DV_MODE_M17, 0, 0, 0, 0, 0, 3);  CHECK(!strcmp(o, "M17C3"), "fmt %s", o);
    fv_route_fmt_ur(o, 91, 1);        CHECK(!strcmp(o, "TG91"), "fmt %s", o);
    fv_route_fmt_ur(o, 3112345, 0);   CHECK(!strcmp(o, "P3112345"), "fmt %s", o);
    /* round trip: what is written for a heard call reads back as the same route */
    for (int m = DV_MODE_DMR; m <= DV_MODE_M17; m++) {
        char rp[9]; memset(rp, ' ', 8); rp[8] = 0;
        int n = fv_route_fmt(o, m, 2, 5, 0x1A3, 7, 20, 9); memcpy(rp, o, (size_t)n);
        fv_route_parse(rp, F("FRANK  G"), F("CQCQCQ"), &r);
        CHECK(r.fixed && r.mode == m, "round trip mode %d (%s)", m, o);
    }
    printf(fails ? "route_test: %d FAILED\n" : "route_test: PASS\n", fails);
    return fails != 0;
}
