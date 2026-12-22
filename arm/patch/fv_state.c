/* fv_state.c - boot epoch, band state, the runtime word, the DSP's fv_pub, the settings block, the channel hook.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include "fv_kw.h"

int orig_chan(int band);

volatile struct fv_once fv_once;

int fv_band_class(int b) { return KW_CLASS(b); }
/* on the VFO: channel mode 0 and not on the CALL channel (R5) */
int fv_on_vfo(int b) { volatile uint8_t *s = KW_BANDST(b); return s[3] == KW_MODE_VFO && s[2] == 0; }

/* D-B10 / audit A4: the first statement of every hook entry. The epoch word is ARM-only (no DSP symbol, the stock
 * DSP never forms that address, audit D1), so no cache operation is needed; the ARM program's DSP loader rewrites
 * it from segment 2 at every start, and also at each DSP reload (0xC00C49CC, up to 5 per boot: LESSONS B5). So a new
 * epoch can come in the middle of a session: the runtime bytes of both bands are recomputed from the band state,
 * never just zeroed (only the calling hook's band would be refreshed after it). The test and the clear run with
 * IRQs masked, so a hook in another task (6, 0xF, 0x10) never sees half-cleared state and boots counts once. */
void fv_boot_check(void)
{
    volatile uint32_t *ep = (volatile uint32_t *)FV_EPOCH_ADDR;
    if (*ep == FV_EPOCH_MAGIC) return;                 /* the usual case, no masking; the magic is written last */
    unsigned s = fv_irq_off();
    if (*ep != FV_EPOCH_MAGIC) {
        volatile uint8_t *o = (volatile uint8_t *)&fv_once;
        for (unsigned i = 0; i < sizeof fv_once; i++) o[i] = 0;
        for (unsigned i = 2; i < sizeof fv_rt; i++) fv_rt[i] = 0;
        fv_rt[0] = fv_on_vfo(0) ? FVP_RT_VFO : 0;
        fv_rt[1] = fv_on_vfo(1) ? FVP_RT_VFO : 0;
        fv_dclean(fv_rt, sizeof fv_rt);
        fv_wx_reset();                                 /* WIRES-X: no command stays armed across a start */
        *ep = FV_EPOCH_MAGIC;
        fv_astat.boots++;
    }
    fv_irq_restore(s);
}

static void fv_rt_put(int b, unsigned v)
{
    if (fv_rt[b] == v) return;
    fv_rt[b] = (unsigned char)v;
    fv_dclean(fv_rt, sizeof fv_rt);
}
void fv_rt_refresh(int b) { fv_rt_put(b, (fv_rt[b] & ~FVP_RT_VFO) | (fv_on_vfo(b) ? FVP_RT_VFO : 0)); }
void fv_rt_missing(int b, int on) { fv_rt_put(b, (fv_rt[b] & ~FVP_RT_MISSING) | (on ? FVP_RT_MISSING : 0)); }
/* "this band's Frank route was chosen, not left over" - fvp_choose uses it to keep a destination the operator
 * just picked from losing to a call heard earlier (src/fv_pick.h, docs/ONAIR_20261217.md section 5). */
void fv_rt_picked(int b, int on) { fv_rt_put(b, (fv_rt[b] & ~FVP_RT_PICKED) | (on ? FVP_RT_PICKED : 0)); }

/* the DSP module's state (D-B14, audit E1): seq is odd while the DSP writes and changes with every write, so read
 * seq, the fields, then seq again, each after an invalidate; up to 3 tries. 0 = no module / no stable copy. */
int fv_pub_read(struct fvp_pub *p)
{
    volatile const uint32_t *w = (volatile const uint32_t *)FVP_PUB_ADDR;
    uint32_t *d = (uint32_t *)p;
    for (int t = 0; t < 3; t++) {
        fv_dinval(w, sizeof *p);
        uint32_t s0 = w[1];
        if (w[0] != FVP_PUB_MAGIC) return 0;
        if (s0 & 1) continue;
        for (unsigned i = 0; i < sizeof *p / 4; i++) d[i] = w[i];
        fv_dinval(w, sizeof *p);
        if (w[1] == s0 && d[1] == s0 && p->magic == FVP_PUB_MAGIC) return 1;
    }
    fv_astat.pub_torn++;
    return 0;
}

/* the RAM copy of v1 (16) and the extension (80) */
void fv_settings_load(uint8_t *v1, uint8_t *ext)
{
    volatile const uint8_t *r = (volatile const uint8_t *)(FVP_SET_RAM + FVP_EXT_OFF);
    for (int i = 0; i < FVP_EXT_LEN; i++) ext[i] = r[i];
    for (int i = 0; i < FVP_V1_LEN; i++) v1[i] = r[FVP_EXT_LEN + i];
}
/* seal both and write them through the store API (one 0x60-byte write, 0xFA0-0xFFF), from a separate buffer so a
 * compare-before-write API still sees the change; then clean the RAM copy's lines for the DSP. UI task only (the
 * menu); the static buffer is not shared with another task. */
void fv_settings_save(const uint8_t *v1, const uint8_t *ext)
{
    static uint8_t buf[FVP_SAVE_LEN];
    for (int i = 0; i < FVP_EXT_LEN; i++) buf[i] = ext[i];
    for (int i = 0; i < FVP_V1_LEN; i++) buf[FVP_EXT_LEN + i] = v1[i];
    fvp_ext_seal(buf);
    fvp_v1_seal(buf + FVP_EXT_LEN);
    kw_set_write(FVP_EXT_OFF, FVP_SAVE_LEN, buf);
    fv_dclean((const volatile void *)(FVP_SET_RAM + FVP_EXT_OFF), FVP_SAVE_LEN);
    fv_astat.menu_saves++;
}

void fv_rec_read(volatile const uint8_t *rec, char *ur, char *rpt1, char *rpt2)
{
    for (int i = 0; i < 8; i++) { ur[i] = (char)rec[KW_REC_UR + i]; rpt1[i] = (char)rec[KW_REC_RPT1 + i]; rpt2[i] = (char)rec[KW_REC_RPT2 + i]; }
}
void fv_rec_write(volatile uint8_t *rec, const char *ur, const char *rpt1, const char *rpt2)
{
    for (int i = 0; i < 8; i++) { rec[KW_REC_UR + i] = (uint8_t)ur[i]; rec[KW_REC_RPT1 + i] = (uint8_t)rpt1[i]; rec[KW_REC_RPT2 + i] = (uint8_t)rpt2[i]; }
}

/* hook: the BL to 0xC002F618 inside BANDSTATE 0xC002F5E4(band), which runs after every channel change, VFO / MR /
 * CALL / DR switch and mode change (R5), about twice per change. The working record already holds the new channel. */
int fv_chan_hook(int band)
{
    fv_boot_check();
    int r = orig_chan(band);
    fv_astat.chan_calls++;
    fv_astat.chan_band = (uint32_t)band;
    /* The channel moved, so whatever route is on this band is no longer the thing the operator just chose:
     * from here a call being heard outranks it again, which is what the VFO rule is for. */
    if (band == 0 || band == 1) { fv_rt_refresh(band); fv_rt_picked(band, 0); }
    return r;
}
