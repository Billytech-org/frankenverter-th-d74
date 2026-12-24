/* pick_test.c - src/fv_pick.h and fv_route_pick (part B: settings block, required info, transmit choice).
 *   build/pick_test            run the checks; exit status 0 = all PASS
 *   build/pick_test --defaults print fvp_ext_defaults() as hex (tests/test_frankcfg.py compares it)
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <string.h>
#include "../src/fv_route.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static void v1_make(uint8_t *b, int flags, int slot, uint32_t id)
{
    memset(b, 0xFF, 16); b[0] = 'F'; b[1] = 'V'; b[2] = 1; b[3] = (uint8_t)(flags | 0xFC); b[4] = (uint8_t)slot;
    b[6] = b[7] = 0; fvp_put(b + 8, 4, id); fvp_v1_seal(b);
}

/* --parse FILE.d74: what fv_pick.h makes of the block and the extension of a settings file (tests/test_frankcfg.py) */
static int parse_file(const char *path)
{
    uint8_t v1[16], e[80]; uint32_t d; int g, m;
    FILE *f = fopen(path, "rb");
    if (!f) return 2;
    if (fseek(f, 0x100 + FVP_V1_OFF, SEEK_SET) || fread(v1, 1, 16, f) != 16 ||
        fseek(f, 0x100 + FVP_EXT_OFF, SEEK_SET) || fread(e, 1, 80, f) != 80) { fclose(f); return 2; }
    fclose(f);
    printf("v1_state=%d rx=%d tx=%d id=%u slot=%d trim=%d\n", fvp_v1_state(v1), fvp_v1_rx(v1), fvp_v1_tx(v1),
           (unsigned)fvp_v1_id(v1), fvp_v1_slot(v1), fvp_v1_trim(v1));
    printf("ext_ok=%d\n", fvp_ext_ok(e));
    for (m = FVP_DMR; m <= FVP_NXDN; m++) {
        d = 0; g = 0; fvp_ext_dest(e, m, &d, &g);
        printf("mode%d own_id=%u dest=%u group=%d\n", m, (unsigned)fvp_own_id(v1, e, m), (unsigned)d, d ? g : 0);
    }
    for (m = FVP_DMR; m <= FVP_M17; m++) {
        char ur[8], r1[8], r2[8]; int n = 8;
        fv_route_pick(v1, e, m, ur, r1, r2);
        while (n > 0 && r1[n - 1] == ' ') n--;
        printf("pick%d=%.*s\n", m, n, r1);
    }
    return 0;
}

int main(int argc, char **argv)
{
    uint8_t v1[16], e[80];
    char ur[8], r1[8], r2[8];
    if (argc > 1 && !strcmp(argv[1], "--defaults")) {
        fvp_ext_defaults(e);
        for (int i = 0; i < 80; i++) printf("%02x", e[i]);
        printf("\n");
        return 0;
    }
    if (argc > 2 && !strcmp(argv[1], "--parse")) return parse_file(argv[2]);
    /* v1 */
    memset(v1, 0xFF, 16);
    CHECK(fvp_v1_state(v1) == 0 && fvp_v1_rx(v1) && fvp_v1_tx(v1) && fvp_v1_id(v1) == 0 && fvp_v1_slot(v1) == 2, "no block");
    v1_make(v1, 3, 1, 3112345);
    CHECK(fvp_v1_state(v1) == 1 && fvp_v1_tx(v1) && fvp_v1_id(v1) == 3112345 && fvp_v1_slot(v1) == 1, "valid block");
    v1[9] ^= 1;
    CHECK(fvp_v1_state(v1) == 2 && fvp_v1_rx(v1) && !fvp_v1_tx(v1) && fvp_v1_id(v1) == 0, "bad check: tx off, no id");
    v1_make(v1, 3, 2, 0); v1[2] = 2; fvp_v1_seal(v1);
    CHECK(fvp_v1_state(v1) == 2, "version 2 is bad (R3)");
    v1_make(v1, 1, 2, 0);
    CHECK(fvp_v1_state(v1) == 1 && fvp_v1_rx(v1) && !fvp_v1_tx(v1), "tx flag off");
    memset(v1, 0xFF, 16); fvp_v1_repair(v1);
    CHECK(fvp_v1_state(v1) == 1 && fvp_v1_tx(v1) && fvp_v1_slot(v1) == 2, "repair of no block: defaults, tx on");
    v1_make(v1, 3, 2, 5); v1[9] ^= 1; fvp_v1_repair(v1);
    CHECK(fvp_v1_state(v1) == 1 && !fvp_v1_tx(v1), "repair of a bad block: tx off");

    /* extension */
    fvp_ext_defaults(e);
    CHECK(fvp_ext_ok(e) && e[FVP_E_CC] == 1 && fvp_le(e + FVP_E_NAC, 2) == 0x293 && e[FVP_E_RAN] == 1, "defaults");
    CHECK(!memcmp(e + FVP_E_M17_DST, "ALL     ", 8) && e[FVP_E_ROUTE_A] == 0xFF && e[FVP_E_ENTERED] == 0, "defaults 2");
    uint32_t d; int g;
    CHECK(!fvp_ext_dest(e, FVP_DMR, &d, &g) && !fvp_ext_dest(0, FVP_DMR, &d, &g), "no destination");
    fvp_put(e + FVP_E_DMR_TG, 4, 0x80000000u | 3112345u); fvp_ext_seal(e);
    CHECK(fvp_ext_ok(e) && fvp_ext_dest(e, FVP_DMR, &d, &g) && d == 3112345 && !g && (e[FVP_E_ENTERED] & FVP_ENT_DMR_TG), "private");
    fvp_put(e + FVP_E_DMR_TG, 4, 91); fvp_put(e + FVP_E_P25_TG, 2, 10200); fvp_put(e + FVP_E_NXDN_TG, 2, 5); fvp_ext_seal(e);
    CHECK(fvp_ext_dest(e, FVP_DMR, &d, &g) && d == 91 && g, "TG91");
    CHECK(fvp_ext_dest(e, FVP_P25, &d, &g) && d == 10200 && g, "P25 TG");
    CHECK(fvp_ext_dest(e, FVP_NXDN, &d, &g) && d == 5 && g, "NXDN TG");
    CHECK(!fvp_ext_dest(e, FVP_YSF, &d, &g), "YSF has none");
    e[30] ^= 1;
    CHECK(!fvp_ext_ok(e), "bad check");
    e[30] ^= 1;

    /* own ids */
    v1_make(v1, 3, 2, 3112345);
    CHECK(fvp_own_id(v1, e, FVP_DMR) == 3112345 && fvp_own_id(v1, e, FVP_P25) == 3112345, "P25 falls back to DMR");
    fvp_put(e + FVP_E_P25_ID, 4, 777); fvp_ext_seal(e);
    CHECK(fvp_own_id(v1, e, FVP_P25) == 777, "P25 own id");
    CHECK(fvp_own_id(v1, e, FVP_NXDN) == 0, "NXDN never falls back (spec change 14)");
    fvp_put(e + FVP_E_NXDN_ID, 2, 1234); fvp_ext_seal(e);
    CHECK(fvp_own_id(v1, e, FVP_NXDN) == 1234 && fvp_own_id(v1, 0, FVP_NXDN) == 0, "NXDN id; no extension");

    /* required info */
    uint8_t v0[16]; memset(v0, 0xFF, 16);
    fvp_ext_defaults(e);
    CHECK(fvp_missing(FVP_DMR, FVP_SRC_ROUTE, v0, e, 0) == FVP_NEED_DMR_ID, "DMR needs the id first");
    CHECK(fvp_missing(FVP_DMR, FVP_SRC_ROUTE, v1, e, 0) == FVP_NEED_DMR_TG, "then a TG");
    CHECK(fvp_missing(FVP_DMR, FVP_SRC_ROUTE, v1, e, 1) == FVP_NEED_OK, "the route's UR gives the TG");
    CHECK(fvp_missing(FVP_DMR, FVP_SRC_HEARD, v1, e, 0) == FVP_NEED_OK, "a reply needs no TG");
    CHECK(fvp_missing(FVP_DMR, FVP_SRC_HEARD, v0, e, 0) == FVP_NEED_DMR_ID, "a reply needs the id");
    CHECK(fvp_missing(FVP_P25, FVP_SRC_ROUTE, v1, e, 0) == FVP_NEED_P25_TG, "P25: id from DMR, TG missing");
    CHECK(fvp_missing(FVP_P25, FVP_SRC_ROUTE, v0, e, 0) == FVP_NEED_P25_ID, "P25 id");
    CHECK(fvp_missing(FVP_NXDN, FVP_SRC_ROUTE, v1, e, 0) == FVP_NEED_NXDN_ID, "NXDN id");
    CHECK(fvp_missing(FVP_NXDN, FVP_SRC_ROUTE, v1, 0, 0) == FVP_NEED_NXDN_ID, "no extension");
    CHECK(fvp_missing(FVP_YSF, FVP_SRC_ROUTE, v0, 0, 0) == FVP_NEED_OK, "YSF: MY is the stock check's");
    CHECK(fvp_missing(FVP_M17, FVP_SRC_ROUTE, v0, 0, 0) == FVP_NEED_OK, "M17 likewise");
    CHECK(!strcmp(fvp_need_text(FVP_NEED_DMR_ID), "FRANK: set DMR ID (650)") && strlen(fvp_need_text(FVP_NEED_NXDN_TG)) <= 29, "texts");
    for (int n = FVP_NEED_DMR_ID; n <= FVP_NEED_NXDN_TG; n++) CHECK(strlen(fvp_need_text(n)) <= 29, "text %d too long", n);

    /* choice (spec section 2) */
    struct fvp_in in = { 0, 1, 0, 0 };
    struct fvp_out o = fvp_choose(&in);
    CHECK(o.how == FVP_STOCK && o.mode == 0, "VFO Auto, nothing heard: stock");
    in.lock_mode = FVP_YSF; o = fvp_choose(&in);
    CHECK(o.how == FVP_HEARD && o.mode == FVP_YSF, "VFO Auto, call heard: heard mode");
    in = (struct fvp_in){ FVP_DMR, 1, 0, 0 }; o = fvp_choose(&in);
    CHECK(o.how == FVP_ROUTE && o.mode == FVP_DMR, "VFO pick, nothing heard: pick");
    in.recent_mode = FVP_YSF; in.lock_mode = FVP_YSF; o = fvp_choose(&in);
    CHECK(o.how == FVP_HEARD && o.mode == FVP_YSF, "VFO pick, call heard: heard mode");
    in.recent_mode = FVP_DSTAR; o = fvp_choose(&in);
    CHECK(o.how == FVP_STOCK, "VFO pick, D-STAR heard: stock D-STAR");
    in.recent_mode = 0; o = fvp_choose(&in);
    CHECK(o.how == FVP_ROUTE && o.mode == FVP_DMR, "VFO pick, 10 s later: the pick again");
    in = (struct fvp_in){ FVP_P25, 0, FVP_YSF, FVP_YSF }; o = fvp_choose(&in);
    CHECK(o.how == FVP_ROUTE && o.mode == FVP_P25, "memory route wins over a call heard");

    /* A route the operator CHOSE beats a call heard, even on the VFO. The rule above - heard wins on a VFO -
     * is about a route left behind when the frequency moved, and it cost a real destination on the air: NXDN
     * was picked from the list as talkgroup 10200 and the radio transmitted to 65000, the destination of an
     * NXDN call heard earlier (docs/ONAIR_20261217.md section 5). Every case below has the COMPETING source
     * present, which is exactly what the old tests and the emulator gate lacked: they chose destinations on a
     * radio that had heard nothing, so this branch was never taken and the bug could not appear. */
    in = (struct fvp_in){ FVP_NXDN, FVP_RT_VFO | FVP_RT_PICKED, 0, FVP_NXDN }; o = fvp_choose(&in);
    CHECK(o.how == FVP_ROUTE && o.mode == FVP_NXDN, "VFO, picked, same mode heard: the pick wins");
    in = (struct fvp_in){ FVP_NXDN, FVP_RT_VFO, 0, FVP_NXDN }; o = fvp_choose(&in);
    CHECK(o.how == FVP_HEARD && o.mode == FVP_NXDN, "VFO, NOT picked, same mode heard: heard still wins");
    in = (struct fvp_in){ FVP_DMR, FVP_RT_VFO | FVP_RT_PICKED, 0, FVP_YSF }; o = fvp_choose(&in);
    CHECK(o.how == FVP_ROUTE && o.mode == FVP_DMR, "VFO, picked DMR, YSF heard: the pick, in its own mode");
    in = (struct fvp_in){ FVP_DMR, FVP_RT_VFO | FVP_RT_PICKED, 0, FVP_DSTAR }; o = fvp_choose(&in);
    CHECK(o.how == FVP_ROUTE && o.mode == FVP_DMR, "VFO, picked, D-STAR heard: the pick, not stock D-STAR");
    in = (struct fvp_in){ 0, FVP_RT_VFO | FVP_RT_PICKED, FVP_YSF, FVP_YSF }; o = fvp_choose(&in);
    CHECK(o.how == FVP_HEARD && o.mode == FVP_YSF, "picked means nothing with no route: Auto still answers");
    in = (struct fvp_in){ FVP_P25, FVP_RT_PICKED, FVP_YSF, FVP_YSF }; o = fvp_choose(&in);
    CHECK(o.how == FVP_ROUTE && o.mode == FVP_P25, "on a memory the route won already; picked changes nothing");
    /* b_memch M6 (owner, 2026-12-23): a memory channel's route is fixed - a call heard within 10 s does not take it,
     * whether the channel was recalled (not picked) or picked over and stored */
    in = (struct fvp_in){ FVP_DMR, 0, 0, FVP_YSF }; o = fvp_choose(&in);
    CHECK(o.how == FVP_ROUTE && o.mode == FVP_DMR, "M6 memory DMR, YSF heard: the channel, DMR");
    in = (struct fvp_in){ FVP_DMR, 0, FVP_YSF, FVP_DSTAR }; o = fvp_choose(&in);
    CHECK(o.how == FVP_ROUTE && o.mode == FVP_DMR, "M6 memory DMR, D-STAR heard: the channel, not stock");
    in = (struct fvp_in){ FVP_NXDN, FVP_RT_VFO | FVP_RT_PICKED, 0, 0 }; o = fvp_choose(&in);
    CHECK(o.how == FVP_ROUTE && o.mode == FVP_NXDN, "picked with nothing heard: the route, as before");

    /* recency: the heard state clears itself, a later clock wrap cannot revive the call */
    struct fvp_heard h = { FVP_YSF, 1000 };
    CHECK(fvp_recent(&h, 0, 0, 1000 + 480000, 480000) == FVP_YSF, "10 s exactly");
    h.mode = FVP_YSF; h.t_last = 1000;
    CHECK(fvp_recent(&h, 0, 0, 1001 + 480000, 480000) == 0 && h.mode == 0, "after 10 s: cleared");
    CHECK(fvp_recent(&h, 0, 0, 1000 + 100, 480000) == 0, "expired call is not revived by a wrap");
    h.mode = FVP_YSF; h.t_last = 1000;
    CHECK(fvp_recent(&h, 2000, 1, 3000, 480000) == 0 && h.mode == 0, "before the channel change");
    h.mode = FVP_YSF; h.t_last = 2000;
    CHECK(fvp_recent(&h, 2000, 1, 2500, 480000) == 0, "same tick as the channel change: dropped");
    h.mode = FVP_YSF; h.t_last = 2001;
    CHECK(fvp_recent(&h, 2000, 1, 2500, 480000) == FVP_YSF, "one tick after the channel change: kept");
    h.mode = FVP_YSF; h.t_last = 0xFFFFFF00u;
    CHECK(fvp_recent(&h, 0, 0, 0x100, 480000) == FVP_YSF, "clock wrap");
    h.mode = 0; h.t_last = 1000;
    CHECK(fvp_recent(&h, 0, 0, 1000, 480000) == 0, "nothing heard");
    h.mode = 9; h.t_last = 1000;
    CHECK(fvp_recent(&h, 0, 0, 1000, 480000) == 0 && h.mode == 0, "out-of-range mode");
    h.mode = FVP_DSTAR; h.t_last = 1000;
    CHECK(fvp_recent(&h, 0, 0, 1000, 480000) == FVP_DSTAR, "D-STAR is a heard mode");
    /* a time a tick or so ahead of now (difference >= 2^31) is "just now" (0) */
    h.mode = FVP_YSF; h.t_last = 1001;
    CHECK(fvp_recent(&h, 0, 0, 1000, 480000) == FVP_YSF && h.mode == FVP_YSF, "last frame one tick ahead: kept");
    h.mode = FVP_YSF; h.t_last = 1001;
    CHECK(fvp_recent(&h, 500, 1, 1000, 480000) == FVP_YSF, "last frame one tick ahead, change before it: kept");
    h.mode = FVP_YSF; h.t_last = 0;
    CHECK(fvp_recent(&h, 0, 0, 0xFFFFFFFFu, 480000) == FVP_YSF, "last frame one tick ahead across the wrap: kept");
    h.mode = FVP_YSF; h.t_last = 900;
    CHECK(fvp_recent(&h, 1001, 1, 1000, 480000) == 0 && h.mode == 0, "channel change one tick ahead: call before it dropped");
    h.mode = FVP_YSF; h.t_last = 0xFFFFFFF0u;
    CHECK(fvp_recent(&h, 0, 1, 0xFFFFFFFFu, 480000) == 0, "channel change one tick ahead across the wrap: dropped");
    h.mode = FVP_YSF; h.t_last = 0x80001000u;
    CHECK(fvp_recent(&h, 0, 0, 0x1000, 480000) == FVP_YSF, "2^31 ahead counts as just now");
    h.mode = FVP_YSF; h.t_last = 0x1000u;
    CHECK(fvp_recent(&h, 0, 0, 0x1000 + 0x7FFFFFFFu, 480000) == 0, "2^31 - 1 ago is old");
    /* a channel change older than the limit no longer matters: the caller forgets it before 2^31 makes it "ahead" */
    { int cs = 1;
      fvp_chan_age(&cs, 1000, 1000 + 480000, 480000); CHECK(cs == 1, "change exactly 10 s ago: kept");
      fvp_chan_age(&cs, 1000, 1001 + 480000, 480000); CHECK(cs == 0, "change over 10 s ago: forgotten");
      cs = 1; fvp_chan_age(&cs, 1001, 1000, 480000); CHECK(cs == 1, "change a tick ahead: kept");
      cs = 1; fvp_chan_age(&cs, 0xFFFFFF00u, 0x100, 480000); CHECK(cs == 1, "change across the wrap, 512 ticks ago: kept");
      cs = 1; fvp_chan_age(&cs, 0x10000000u, 0x90000010u, 480000); CHECK(cs == 1, "2^31 after: too late to tell, kept");
      h.mode = FVP_YSF; h.t_last = 0x90000000u; cs = 1;
      fvp_chan_age(&cs, 0x10000000u, 0x10000000u + 480001u, 480000);   /* the idle work, a second after 10 s */
      CHECK(cs == 0 && fvp_recent(&h, 0x10000000u, cs, 0x90000010u, 480000) == FVP_YSF,
            "a call 2^31 ticks after an aged-out change: kept");
      h.mode = FVP_YSF; h.t_last = 0x90000000u;
      CHECK(fvp_recent(&h, 0x10000000u, 1, 0x90000010u, 480000) == 0, "... dropped if the change was never aged out"); }

    /* choice: Auto rule (a call heard within 10 s wins over the lock), range checks */
    in = (struct fvp_in){ 0, 0, FVP_DMR, FVP_YSF }; o = fvp_choose(&in);
    CHECK(o.how == FVP_HEARD && o.mode == FVP_YSF, "Auto: a call heard beats the lock");
    in.recent_mode = FVP_DSTAR; o = fvp_choose(&in);
    CHECK(o.how == FVP_STOCK, "Auto: D-STAR heard: stock, not the lock");
    in.recent_mode = 9; o = fvp_choose(&in);
    CHECK(o.how == FVP_HEARD && o.mode == FVP_DMR, "Auto: recent value out of range = nothing heard: the lock");
    in.recent_mode = 0; o = fvp_choose(&in);
    CHECK(o.how == FVP_HEARD && o.mode == FVP_DMR, "Auto: the lock");
    in.lock_mode = 9; o = fvp_choose(&in);
    CHECK(o.how == FVP_STOCK, "lock out of range = none");
    in = (struct fvp_in){ 9, 1, 0, 0 }; o = fvp_choose(&in);
    CHECK(o.how == FVP_STOCK, "route out of range = none");
    in = (struct fvp_in){ FVP_DSTAR, 1, 0, 0 }; o = fvp_choose(&in);
    CHECK(o.how == FVP_STOCK, "route D-STAR = none");
    in = (struct fvp_in){ FVP_DMR, 1, 0, 9 }; o = fvp_choose(&in);
    CHECK(o.how == FVP_ROUTE && o.mode == FVP_DMR, "VFO pick, recent out of range: the pick");
    in = (struct fvp_in){ FVP_P25, 0, 0, FVP_DSTAR }; o = fvp_choose(&in);
    CHECK(o.how == FVP_ROUTE && o.mode == FVP_P25, "memory route wins over D-STAR heard");

    /* a damaged extension is "nothing entered" in every reader */
    uint8_t bad[80]; memset(bad, 0xA5, 80);
    v1_make(v1, 3, 2, 3112345);
    CHECK(fvp_missing(FVP_NXDN, FVP_SRC_ROUTE, v1, bad, 0) == FVP_NEED_NXDN_ID, "all-A5 extension: NXDN ID missing");
    CHECK(fvp_own_id(v1, bad, FVP_NXDN) == 0 && !fvp_ext_dest(bad, FVP_P25, &d, &g), "all-A5: own id / dest");
    memset(bad, 0xFF, 80); CHECK(!fvp_ext_ok(bad) && fvp_missing(FVP_DMR, FVP_SRC_ROUTE, v1, bad, 0) == FVP_NEED_DMR_TG, "all FF");
    memset(bad, 0, 80); CHECK(!fvp_ext_ok(bad) && !fvp_ext_dest(bad, FVP_DMR, &d, &g), "all 00");
    fvp_ext_defaults(bad); fvp_put(bad + FVP_E_NXDN_ID, 2, 1234); fvp_put(bad + FVP_E_P25_TG, 2, 5); bad[0] = 2; fvp_ext_seal(bad);
    CHECK(sizeof(bad) == 80 && fvp_sum(bad, 80) == 0 && !fvp_ext_ok(bad), "version 2 with a good check is not ok");
    CHECK(fvp_own_id(v1, bad, FVP_NXDN) == 0 && !fvp_ext_dest(bad, FVP_P25, &d, &g), "version 2: nothing entered");
    fvp_ext_defaults(bad); fvp_put(bad + FVP_E_NXDN_ID, 2, 1234); fvp_ext_seal(bad); bad[FVP_E_CHECK] ^= 1;
    CHECK(fvp_own_id(v1, bad, FVP_NXDN) == 0, "bad check: id ignored");
    fv_route_pick(v1, bad, FVP_DMR, ur, r1, r2);
    CHECK(!memcmp(r1, "DMR2C1  ", 8), "bad check: pick uses defaults");

    /* out-of-range values: defaults for parameters, missing for ids (never masked) */
    fvp_ext_defaults(e); e[FVP_E_CC] = 16; e[FVP_E_RAN] = 64; e[FVP_E_DGID] = 100; e[FVP_E_CAN] = 16;
    fvp_put(e + FVP_E_NAC, 2, 0x1000); fvp_ext_seal(e);
    v1_make(v1, 3, 1, 3112345);
    fv_route_pick(v1, e, FVP_DMR, ur, r1, r2);  CHECK(!memcmp(r1, "DMR1C1  ", 8), "CC 16 -> 1");
    fv_route_pick(v1, e, FVP_P25, ur, r1, r2);  CHECK(!memcmp(r1, "P25293  ", 8), "NAC 0x1000 -> 0x293");
    fv_route_pick(v1, e, FVP_NXDN, ur, r1, r2); CHECK(!memcmp(r1, "NXD1    ", 8), "RAN 64 -> 1");
    fv_route_pick(v1, e, FVP_YSF, ur, r1, r2);  CHECK(!memcmp(r1, "YSF0    ", 8), "DG-ID 100 -> 0 (no modulo)");
    fv_route_pick(v1, e, FVP_M17, ur, r1, r2);  CHECK(!memcmp(r1, "M17C0   ", 8), "CAN 16 -> 0");
    fvp_ext_defaults(e); fvp_put(e + FVP_E_P25_ID, 4, 0x1000000u); fvp_put(e + FVP_E_DMR_TG, 4, 0x01000000u | 91); fvp_ext_seal(e);
    CHECK(fvp_own_id(v1, e, FVP_P25) == 0 && fvp_missing(FVP_P25, FVP_SRC_HEARD, v1, e, 0) == FVP_NEED_P25_ID, "P25 id over 24 bits: missing");
    CHECK(!fvp_ext_dest(e, FVP_DMR, &d, &g), "DMR TG over 24 bits: none, not masked");
    fvp_ext_defaults(e); fvp_put(e + FVP_E_DMR_TG, 4, 0x7F000000u | 91); fvp_ext_seal(e);
    CHECK(!fvp_ext_dest(e, FVP_DMR, &d, &g), "DMR TG bits 24-30: none");

    /* v1 edge cases */
    v1_make(v1, 3, 2, 0x1000000u);
    CHECK(fvp_v1_state(v1) == 1 && fvp_v1_id(v1) == 0, "id over 24 bits: none");
    v1_make(v1, 3, 2, 0xFFFFFFFFu);
    CHECK(fvp_v1_id(v1) == 0, "id 0xFFFFFFFF: none");
    v1_make(v1, 3, 0, 5); CHECK(fvp_v1_slot(v1) == 2, "slot 0 -> 2");
    v1_make(v1, 3, 3, 5); CHECK(fvp_v1_slot(v1) == 2, "slot 3 -> 2");
    v1_make(v1, 2, 1, 5); CHECK(!fvp_v1_rx(v1) && fvp_v1_tx(v1) && fvp_v1_state(v1) == 1, "rx off");
    { uint8_t c[16]; v1_make(v1, 3, 1, 3112345); memcpy(c, v1, 16); fvp_v1_repair(v1);
      CHECK(!memcmp(c, v1, 16), "repair of a valid block: no change"); }

    /* the transmit frequency trim, v1 bytes +12..+13 (docs/TRIM.md). v1_make leaves them 0xFF, which is what
     * every block written before this field existed holds: it must read as no trim, not as -1 Hz. */
    {
        struct fvp_cfg c;
        v1_make(v1, 3, 1, 3112345);
        CHECK(v1[12] == 0xFF && v1[13] == 0xFF && v1[14] == 0xFF, "an old block leaves +12..+14 at 0xFF");
        CHECK(fvp_v1_trim(v1) == 0, "0xFFFF: no trim, not -1");
        fvp_parse(v1, 0, &c);
        CHECK(c.tx_trim_hz == 0, "fvp_parse agrees: no trim");
        for (int hz = -FVP_TRIM_MAX; hz <= FVP_TRIM_MAX; hz += 37) {
            if (hz == FVP_TRIM_UNSET) continue;             /* -1 is the "unset" encoding; see below */
            v1_make(v1, 3, 1, 3112345); fvp_put(v1 + FVP_V1_TRIM, 2, (uint32_t)(hz & 0xFFFF)); fvp_v1_seal(v1);
            fvp_parse(v1, 0, &c);
            CHECK(fvp_v1_trim(v1) == hz && c.tx_trim_hz == hz, "trim %d round trip (got %d)", hz, fvp_v1_trim(v1));
            CHECK(fvp_v1_id(v1) == 3112345 && fvp_v1_slot(v1) == 1 && fvp_v1_state(v1) == 1,
                  "trim %d leaves the rest of the block alone", hz);
        }
        v1_make(v1, 3, 1, 5); fvp_put(v1 + FVP_V1_TRIM, 2, (uint32_t)((-1 - FVP_TRIM_MAX) & 0xFFFF)); fvp_v1_seal(v1);
        CHECK(fvp_v1_trim(v1) == -FVP_TRIM_MAX, "below the range: clamped, not dropped");
        v1_make(v1, 3, 1, 5); fvp_put(v1 + FVP_V1_TRIM, 2, 9000); fvp_v1_seal(v1);
        CHECK(fvp_v1_trim(v1) == FVP_TRIM_MAX, "above the range: clamped, not dropped");
        v1_make(v1, 3, 1, 5); fvp_put(v1 + FVP_V1_TRIM, 2, 450); fvp_v1_seal(v1); v1[9] ^= 1;
        CHECK(fvp_v1_state(v1) == 2 && fvp_v1_trim(v1) == 0, "bad check: no trim (transmit is off anyway)");
        fvp_parse(v1, 0, &c);
        CHECK(c.tx_trim_hz == 0, "bad check: fvp_parse agrees");
        memset(v1, 0xFF, 16); fvp_v1_repair(v1);
        CHECK(fvp_v1_trim(v1) == 0, "repair does not invent a trim");
    }
    CHECK(sizeof(struct fvp_pub) == 32, "fvp_pub is 32 bytes");

    /* the pick's route fields */

    v1_make(v1, 3, 1, 3112345); fvp_ext_defaults(e); e[FVP_E_CC] = 3; fvp_ext_seal(e);
    fv_route_pick(v1, e, FVP_DMR, ur, r1, r2);
    CHECK(!memcmp(r1, "DMR1C3  ", 8) && !memcmp(r2, "FRANK  G", 8) && !memcmp(ur, "CQCQCQ  ", 8), "DMR pick");
    fv_route_pick(v1, 0, FVP_P25, ur, r1, r2);
    CHECK(!memcmp(r1, "P25293  ", 8), "P25 pick, defaults");
    fv_route_pick(v1, 0, FVP_M17, ur, r1, r2);
    CHECK(!memcmp(r1, "M17C0   ", 8), "M17 pick");
    struct fv_route rr;
    fv_route_pick(v1, e, FVP_NXDN, ur, r1, r2);
    CHECK(fv_route_parse(r1, r2, ur, &rr) == 1 && rr.mode == FVP_NXDN && rr.ran == 1 && !rr.dest, "round trip");
    /* UR = the menu's destination (memch 2026-12-23: Memory In has to store it) */
    fvp_ext_defaults(e); e[FVP_E_CC] = 3; fvp_put(e + FVP_E_DMR_TG, 4, 3100); fvp_put(e + FVP_E_P25_TG, 2, 10200);
    fvp_put(e + FVP_E_NXDN_TG, 2, 5); fvp_ext_seal(e);
    fv_route_pick(v1, e, FVP_DMR, ur, r1, r2);  CHECK(!memcmp(ur, "TG3100  ", 8) && !memcmp(r1, "DMR1C3  ", 8), "DMR UR %.8s", ur);
    CHECK(fv_route_parse(r1, r2, ur, &rr) == 1 && rr.dest && rr.group && rr.dst == 3100 && rr.cc == 3, "DMR round trip");
    fv_route_pick(v1, e, FVP_P25, ur, r1, r2);  CHECK(!memcmp(ur, "TG10200 ", 8), "P25 UR %.8s", ur);
    fv_route_pick(v1, e, FVP_NXDN, ur, r1, r2); CHECK(!memcmp(ur, "TG5     ", 8), "NXDN UR %.8s", ur);
    fv_route_pick(v1, e, FVP_YSF, ur, r1, r2);  CHECK(!memcmp(ur, "CQCQCQ  ", 8), "YSF UR stays CQCQCQ");
    fv_route_pick(v1, e, FVP_M17, ur, r1, r2);  CHECK(!memcmp(ur, "ALL     ", 8), "M17 UR = 691 (default ALL) %.8s", ur);
    for (int i = 0; i < 8; i++) e[FVP_E_M17_DST + i] = (uint8_t)"N0CALL B"[i];
    fvp_put(e + FVP_E_DMR_TG, 4, 3112345u | 0x80000000u); fvp_ext_seal(e);
    fv_route_pick(v1, e, FVP_DMR, ur, r1, r2);  CHECK(!memcmp(ur, "P3112345", 8), "DMR private UR %.8s", ur);
    CHECK(fv_route_parse(r1, r2, ur, &rr) == 1 && !rr.group && rr.dst == 3112345, "private round trip");
    fv_route_pick(v1, e, FVP_M17, ur, r1, r2);  CHECK(!memcmp(ur, "N0CALL  ", 8), "M17 UR (691 up to its first space) %.8s", ur);
    fvp_put(e + FVP_E_DMR_TG, 4, 3112345u); fvp_ext_seal(e);
    fv_route_pick(v1, e, FVP_DMR, ur, r1, r2);  CHECK(!memcmp(ur, "3112345 ", 8), "7-digit TG: bare number %.8s", ur);
    CHECK(fv_route_parse(r1, r2, ur, &rr) == 1 && rr.group && rr.dst == 3112345, "bare TG round trip");
    fvp_put(e + FVP_E_DMR_TG, 4, 16000000u | 0x80000000u); fvp_ext_seal(e);
    fv_route_pick(v1, e, FVP_DMR, ur, r1, r2);  CHECK(!memcmp(ur, "CQCQCQ  ", 8), "8-digit private does not fit: CQCQCQ");
    fvp_ext_defaults(e); e[FVP_E_DGID] = 12; fvp_ext_seal(e);
    fv_route_pick(v1, e, FVP_YSF, ur, r1, r2);
    CHECK(!memcmp(r1, "YSF12   ", 8) && !memcmp(r2, "FRANK  G", 8), "YSF pick");
    memset(ur, 'x', 8); memset(r1, 'x', 8); memset(r2, 'x', 8);
    fv_route_pick(v1, e, 0, ur, r1, r2); fv_route_pick(v1, e, FVP_DSTAR, ur, r1, r2); fv_route_pick(v1, e, 9, ur, r1, r2);
    CHECK(!memcmp(ur, "xxxxxxxx", 8) && !memcmp(r1, "xxxxxxxx", 8) && !memcmp(r2, "xxxxxxxx", 8), "no pick for a non-Frank mode");
    CHECK(fvp_is_mark("FRANK  G") && !fvp_is_mark("DIRECT  "), "mark");

    /* fvp_parse: the settings checked once, the fields the DSP module keeps for key-up (fvp_cfg_missing) */
    {
        struct fvp_cfg c;
        v1_make(v1, 3, 1, 3112345); v1[6] = 0x10; v1[7] = 0xFF; fvp_v1_seal(v1); fvp_ext_defaults(e);
        fvp_put(e + FVP_E_DMR_TG, 4, 91); fvp_put(e + FVP_E_P25_ID, 4, 1234); fvp_put(e + FVP_E_NXDN_ID, 2, 77);
        e[FVP_E_CC] = 7; fvp_put(e + FVP_E_NAC, 2, 0x5A5); e[FVP_E_RAN] = 9; e[FVP_E_DGID] = 42; e[FVP_E_CAN] = 3;
        memcpy(e + FVP_E_M17_DST, "N0TEST  ", 8); fvp_ext_seal(e);
        fvp_parse(v1, e, &c);
        CHECK(c.state == 1 && c.rx && c.tx && c.slot == 1 && c.adj == -240 && c.ext_ok, "parse: v1");
        CHECK(c.own[FVP_DMR] == 3112345 && c.own[FVP_P25] == 1234 && c.own[FVP_NXDN] == 77, "parse: own ids");
        CHECK(c.dst[FVP_DMR] == 91 && c.group[FVP_DMR] && !c.dst[FVP_P25] && !c.dst[FVP_NXDN], "parse: destinations");
        CHECK(c.cc == 7 && c.nac == 0x5A5 && c.ran == 9 && c.dgid == 42 && c.can == 3 && !strcmp(c.m17, "N0TEST"), "parse: channel");
        CHECK(fvp_cfg_missing(&c, FVP_DMR, FVP_SRC_ROUTE, 0) == FVP_NEED_OK, "parse: DMR route, menu TG 91");
        CHECK(fvp_cfg_missing(&c, FVP_P25, FVP_SRC_ROUTE, 0) == FVP_NEED_P25_TG, "parse: P25 route without a TG");
        CHECK(fvp_cfg_missing(&c, FVP_P25, FVP_SRC_ROUTE, 1) == FVP_NEED_OK, "parse: P25 route, UR names the TG");
        CHECK(fvp_cfg_missing(&c, FVP_NXDN, FVP_SRC_HEARD, 0) == FVP_NEED_OK, "parse: NXDN reply (id 77)");
        CHECK(fvp_cfg_missing(&c, FVP_NXDN, FVP_SRC_ROUTE, 0) == FVP_NEED_NXDN_TG, "parse: NXDN route without a TG");
        CHECK(fvp_cfg_missing(&c, FVP_YSF, FVP_SRC_ROUTE, 0) == FVP_NEED_OK && fvp_cfg_missing(&c, 9, FVP_SRC_ROUTE, 0) == FVP_NEED_OK,
              "parse: YSF needs nothing here; an unknown mode neither");
        e[FVP_E_CC] = 16; fvp_put(e + FVP_E_NAC, 2, 0x1000); e[FVP_E_RAN] = 64; e[FVP_E_DGID] = 100; e[FVP_E_CAN] = 16; fvp_ext_seal(e);
        fvp_parse(v1, e, &c);
        CHECK(c.ext_ok && c.cc == 1 && c.nac == 0x293 && c.ran == 1 && c.dgid == 0 && c.can == 0, "parse: out of range -> defaults");
        e[5] ^= 1;
        fvp_parse(v1, e, &c);
        CHECK(!c.ext_ok && c.own[FVP_P25] == 3112345 && !c.own[FVP_NXDN] && !c.dst[FVP_DMR] && !c.m17[0] && c.cc == 1, "parse: bad extension");
        fvp_parse(0, 0, &c);
        CHECK(c.state == 0 && c.rx && c.tx && c.slot == 2 && !c.own[FVP_DMR] && !c.ext_ok, "parse: nothing");
    }

    printf(fails ? "pick_test: %d FAILED\n" : "pick_test: all PASS\n", fails);
    return fails != 0;
}
