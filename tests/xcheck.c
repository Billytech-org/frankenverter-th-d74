/* SPDX-License-Identifier: LicenseRef-BICAT-Proprietary */
/* xcheck.c - compile-only probe: every public function of fv_pick.h / fv_route.h / fv_cid.h, for
 * `make cross-check` (arm-none-eabi-gcc -mthumb and TI cl6x). Never linked or run. */
#include "src/fv_route.h"
#include "src/fv_cid.h"
/* every public function, non-inlined entry points so each is visible in the disassembly */
#define N __attribute__((noinline))
N uint32_t p_le4(const uint8_t *p) { return fvp_le(p, 4); }
N uint32_t p_le2(const uint8_t *p) { return fvp_le(p, 2); }
N void p_put(uint8_t *p, uint32_t v) { fvp_put(p, 4, v); }
N unsigned p_sum(const uint8_t *p) { return fvp_sum(p, 80); }
N int p_mark(const char *f) { return fvp_is_mark(f); }
N int p_state(const uint8_t *b) { return fvp_v1_state(b); }
N int p_rx(const uint8_t *b) { return fvp_v1_rx(b); }
N int p_tx(const uint8_t *b) { return fvp_v1_tx(b); }
N uint32_t p_id(const uint8_t *b) { return fvp_v1_id(b); }
N int p_slot(const uint8_t *b) { return fvp_v1_slot(b); }
N int p_trimd(int v) { return fvp_trim_decode(v); }
N int p_trim(const uint8_t *b) { return fvp_v1_trim(b); }
N void p_seal(uint8_t *b) { fvp_v1_seal(b); }
N void p_repair(uint8_t *b) { fvp_v1_repair(b); }
N int p_eok(const uint8_t *e) { return fvp_ext_ok(e); }
N void p_eseal(uint8_t *e) { fvp_ext_seal(e); }
N void p_edef(uint8_t *e) { fvp_ext_defaults(e); }
N int p_dest(const uint8_t *e, int m, uint32_t *d, int *g) { return fvp_ext_dest(e, m, d, g); }
N uint32_t p_own(const uint8_t *v, const uint8_t *e, int m) { return fvp_own_id(v, e, m); }
N int p_miss(int m, int s, const uint8_t *v, const uint8_t *e, int r) { return fvp_missing(m, s, v, e, r); }
N void p_cparse(const uint8_t *v, const uint8_t *e, struct fvp_cfg *c) { fvp_parse(v, e, c); }
N int p_cmiss(const struct fvp_cfg *c, int m, int s, int r) { return fvp_cfg_missing(c, m, s, r); }
N const char *p_text(int n) { return fvp_need_text(n); }
N const char *p_name(int m) { return fvp_mode_name(m); }
N struct fvp_out p_choose(const struct fvp_in *in) { return fvp_choose(in); }
N int p_recent(struct fvp_heard *h, uint32_t a, int s, uint32_t c, uint32_t lim) { return fvp_recent(h, a, s, c, lim); }
N void p_chan_age(int *s, uint32_t a, uint32_t c, uint32_t lim) { fvp_chan_age(s, a, c, lim); }
N uint32_t p_ago(uint32_t n, uint32_t t) { return fvp_ago(n, t); }
N void p_pick(const uint8_t *v, const uint8_t *e, int m, char *u, char *r1, char *r2) { fv_route_pick(v, e, m, u, r1, r2); }
N int p_parse(const char *r1, const char *r2, const char *ur, struct fv_route *r) { return fv_route_parse(r1, r2, ur, r); }
/* aligned globals: the realistic ARM case (the settings RAM copy at 0xC0C00FA0 is 32-byte aligned) */
uint8_t g_e[80] __attribute__((aligned(4))), g_v[16] __attribute__((aligned(4)));
N uint32_t p_glob(void) { uint32_t d; int g; return fvp_own_id(g_v, g_e, FVP_P25) + fvp_ext_dest(g_e, FVP_DMR, &d, &g) + d + fvp_le(g_e + 4, 4) + fvp_le(g_e + 12, 2); }
N uint32_t p_ram(void) { const uint8_t *e = (const uint8_t *)(FVP_SET_RAM + FVP_EXT_OFF); const uint8_t *v = (const uint8_t *)(FVP_SET_RAM + FVP_V1_OFF);
  return fvp_ext_ok(e) ? fvp_own_id(v, e, FVP_NXDN) + fvp_le(e + 4, 4) + fvp_v1_id(v) : 0; }
/* fv_cid.h: the caller-ID database lookup.  It runs on the ARM, but it goes through the same gate as the rest -
 * no libc, no unaligned access, and it has to compile under cl6x too so the host tools and a future DSP-side
 * consumer cannot drift apart from it. */
N int c_hdr(const uint8_t *b, uint32_t fb, struct fv_cid_hdr *h) { return fv_cid_parse_hdr(b, fb, h); }
N int c_open(struct fv_cid *c, fv_cid_read_fn r, void *x, uint32_t n) { return fv_cid_open(c, r, x, n); }
N void c_idx(struct fv_cid *c, const uint8_t *i, uint32_t n, uint32_t s) { fv_cid_set_index(c, i, n, s); }
N int c_find(struct fv_cid *c, uint32_t id, struct fv_cid_ent *e) { return fv_cid_find(c, id, e); }
N uint32_t c_crc(const void *p, uint32_t n) { return fv_cid_crc32(0, p, n); }
N unsigned c_mcc(uint32_t id) { return fv_cid_mcc(id); }
N int c_mccidx(const uint16_t *t, unsigned n, unsigned m) { return fv_cid_mcc_index(t, n, m); }
N void c_pack(uint8_t *r, uint32_t id, const char *s, const char *m) { fv_cid_pack(r, id, s, m, 1, 2); }
N void c_packh(uint8_t *b, const struct fv_cid_hdr *h) { fv_cid_pack_hdr(b, h); }
_Static_assert(sizeof(struct fvp_pub) == 32, "pub 32");
_Static_assert(FV_CID_BLK % FV_CID_REC == 0, "a record must not straddle a block");
_Static_assert(FV_CID_PER_BLK == 16, "sixteen records a block");
_Static_assert(4 + FV_CID_CALL + FV_CID_NAME + 2 == FV_CID_REC, "the record's fields fill it exactly");
