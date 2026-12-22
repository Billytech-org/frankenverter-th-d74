/* Frank Mode CW receive, ARM half: read the DSP's window powers and decode Morse from them.
   SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander

   The DSP runs the Goertzel tone detector on entry 6 and publishes 4 ms window powers in struct fvc_pub at
   0xC209FF20 (src/fv_pick.h). This file runs the slicer and the Morse decoder on them. docs/CW.md step 3 and
   step 4, and the split is not a preference: putting the decoder in the module overflowed the DSP's .const by
   3,235 bytes against 1,272 free in all of FVDDR, while the ARM patch has 1,099,396 bytes free - 98 % of its
   region (docs/BUDGET.md). Everything that can live here, lives here.

   THE DEADLINE. A reader's worst-case staleness is its own poll interval plus the module's publish interval
   (8 windows, 32 ms), against a published ring of 32 windows = 128 ms. tests/cwpub_test.c measures the cliff:
   at a 50 ms poll it decodes "CQ DE N0CALL K" clean, at 100 ms it loses 952 windows and returns "5II".
   fv_cw_tick is called from fv_badge_h4, which the stock ADC scan runs every 5 ms - ten times inside budget.
   The margin is deliberate: a decode that misses windows is not quiet, it is confidently wrong, because lost
   windows shorten a space and join two characters.

   WHAT THIS DOES NOT ASSUME. The module's .far is not cleared at DSP load (docs/LESSONS.md), so the first
   block this reader sees may contain windows from before the module was even loaded. It therefore starts its
   cursor at whatever the current window count is and decodes only what arrives afterwards - never the history
   sitting in the ring. */
/* ONE SEAM, FOR THE HOST TEST. tests/cwarm_test.c compiles THIS FILE - not a copy of it and not a model of it -
   with the published block pointed at a buffer it fills itself. tests/cwpub_test.c models both sides and is
   where the deadline is measured; this file is the code that actually runs on the radio, and a model agreeing
   with itself has fooled this repo before. The seam costs the real build nothing: FV_CW_PUB_AT is FVC_PUB_ADDR
   unless a test says otherwise, and fv_dinval is the real one. */
#ifdef FV_CW_HOST_TEST
#include <stdint.h>
void fv_dinval(const volatile void *p, unsigned n);
#else
#include "fv_kw.h"
#endif
#include "../../src/fv_pick.h"
#include "../../src/fv_cwrx.h"
#include "../../src/fv_cwcoef.h"

#ifndef FV_CW_PUB_AT
#define FV_CW_PUB_AT FVC_PUB_ADDR
#endif

/* The slicer and the decoder. Integer only: no floating point reaches the ARM side, the detector having done
   all of it on the DSP, and each ring entry already being a logarithmic level with 128 counts per octave. */
static struct fv_cwrx fv_cw_rx;
static uint32_t fv_cw_cursor;          /* the next window this reader has not taken                          */
uint32_t fv_cw_lost;                   /* windows it was too late for: should stay 0, and is published       */
uint32_t fv_cw_batches;                /* polls that took at least one window                                */
uint8_t  fv_cw_ready;                  /* the decoder is initialised and the cursor is meaningful            */

/* ------------------------------------------------------------------ Menu 170 -> the detector's filter
 * The radio's own CW pitch is a one-byte INDEX in the settings store at 0x01024, measured 2026-12-15
 * (tests/emu/b_cwpitch_store.py, docs/CW.md section 5.6): pitch = 400 + 100 * index. Changing it sends the
 * DSP nothing - Kenwood's code has no reason to - so Frank reads it and hands the DSP a filter built for it.
 *
 * The coefficients come from a table here rather than being computed there: computing them needs cosf, 864
 * bytes on a DSP with 425 left. src/fv_cwcoef.h runs 300-1250 Hz in 50 Hz steps, so every pitch the radio
 * offers lands on an exact entry (400 Hz is index 2, the 800 Hz default is index 10).
 *
 * This is polled rather than hooked. A menu edit is rare, the read is two bytes of the radio's own DDR, and a
 * hook on the settings writer would be a new patch site for a setting that changes when somebody is looking
 * at a menu. */
/* The handoff block itself. Declared here rather than written through a bare FVC_CFG_ADDR pointer so the
   LINKER places it and arm/patch/patch.ld can ASSERT it landed at the address src/fv_pick.h promises the DSP.
   An absolute pointer would compile and silently miss. */
struct fvc_cfg fv_cwcfg __attribute__((section(".data.fv_cwcfg"), aligned(4), used));

/* The Menu 170 store byte. A SEAM, for the same reason FV_CW_PUB_AT is one: a host has no 0xC2... and a read
 * of one is a segfault, not a failed check. This was not a seam when the pitch handoff landed on 2026-12-15,
 * and because tests/cwarm_test.c would not LINK at the time (fv_dclean had no host stub either) nobody saw
 * that the test it was supposed to be covered by had stopped running altogether. Both are fixed; the lesson
 * is in docs/LESSONS.md - a test that does not build is not a test that passes, and `make test` says so only
 * if it is run. */
#ifdef FV_CW_HOST_TEST
extern uint8_t fv_cw_t_menu170;
#define FV_MENU170_AT (&fv_cw_t_menu170)
#else
#define FV_MENU170_AT ((volatile const uint8_t *)(FVP_SET_RAM + 0x01024u))
#endif
#define FV_PITCH_BASE    400                   /* index 0, observed: four DOWN presses from the default */
#define FV_PITCH_STEP    100
#define FV_PITCH_MAX_IX  20                    /* a sanity bound, not a measured ceiling */

#pragma GCC diagnostic push
static uint16_t cw_pitch_now(void)
{
    unsigned ix = *FV_MENU170_AT;
    if (ix > FV_PITCH_MAX_IX) return 0;                       /* not a pitch: leave the filter alone */
    return (uint16_t)(FV_PITCH_BASE + FV_PITCH_STEP * ix);
}
#pragma GCC diagnostic pop

/* Install the filter for `hz`, if it is not the one already published. Returns 1 when it wrote. */
static int cw_filter_set(uint16_t hz)
{
    volatile struct fvc_cfg *c = &fv_cwcfg;
    if (!hz) return 0;
    if (c->magic == FVC_CFG_MAGIC && c->pitch_hz == hz) return 0;
    int ix = ((int)hz - FV_CW_PITCH_MIN) / FV_CW_PITCH_STEP;
    if (ix < 0 || ix >= FV_CW_PITCH_N) return 0;              /* outside the table: keep what is there */
    if (FV_CW_PITCH_MIN + FV_CW_PITCH_STEP * ix != (int)hz) return 0;   /* not an exact entry */
    uint16_t seq = (c->magic == FVC_CFG_MAGIC) ? (uint16_t)(c->seq + 1u) : 1u;
    for (int i = 0; i < 9; i++) c->k[i] = (uint32_t)fv_cw_coef[ix][i];
    c->pitch_hz = hz;
    c->magic = FVC_CFG_MAGIC;
    c->seq = seq;                                             /* LAST: the DSP acts on seq, so it must not
                                                               * move until the coefficients are all there */
    fv_dclean(c, sizeof *c);                                  /* the DSP reads this over the bus */
    return 1;
}

uint16_t fv_cw_pitch(void)
{
    volatile const struct fvc_cfg *c = &fv_cwcfg;
    return c->magic == FVC_CFG_MAGIC ? c->pitch_hz : 0u;
}

/* One poll. Called every 5 ms from fv_badge_h4. */
void fv_cw_tick(void)
{
    const volatile struct fvc_pub *p = (const volatile struct fvc_pub *)FV_CW_PUB_AT;
    struct fvc_pub s = { 0 };          /* zeroed so no field can be read before the copy below fills it */
    uint32_t seq0, w, c, behind, i;

    {   /* the pitch, about ten times a second: a menu edit is rare and this is two bytes of our own DDR */
        static uint8_t every;
        if (++every >= 20) { every = 0; cw_filter_set(cw_pitch_now()); }
    }
    fv_dinval(p, sizeof *p);                       /* the DSP wrote it; the ARM's lines may be stale */
    if (p->magic != FVC_PUB_MAGIC) {               /* no CW detector in this module: nothing to do, ever */
        fv_cw_ready = 0;
        return;
    }
    seq0 = p->seq;
    if (seq0 & 1u) return;                         /* the DSP is mid-write: come back in 5 ms */

    /* Copy before using any of it. Feeding the decoder cannot be undone, so the sequence lock has to be
       confirmed against a snapshot, not against the live block halfway through consuming it.

       BYTE BY BYTE, THROUGH unsigned char. The obvious version copies 32 bits at a time through a
       `(uint32_t *)&s`, and that is undefined: writing a struct through a pointer to unrelated type breaks
       strict aliasing, and gcc is entitled to assume the struct still holds its initialiser. It does exactly
       that - with `s` zero-initialised it folded s.ring_n to 0 and the reader decided every module was
       publishing nonsense (tests/cwarm_test.c, 12 failures). A character pointer may alias anything, which is
       the one copy the language guarantees. */
    {
        unsigned char *d = (unsigned char *)&s;
        const volatile unsigned char *q = (const volatile unsigned char *)p;
        for (i = 0; i < sizeof s; i++) d[i] = q[i];
    }
    if (p->seq != seq0) return;                    /* it changed under us: drop the batch, keep the cursor */
    if (!s.ring_n) return;                         /* a module that published nonsense */

    if (!fv_cw_ready) {
        /* Start from NOW. The ring may hold windows from before this DSP load - see the file header. */
        fv_cwrx_init(&fv_cw_rx, 20);               /* 20 WPM to start from; the decoder tracks the real speed */
        fv_cw_cursor = s.windows;
        fv_cw_lost = 0;
        fv_cw_batches = 0;
        fv_cw_ready = 1;
        return;
    }

    w = s.windows;
    c = fv_cw_cursor;
    behind = w - c;                                /* unsigned: correct across the counter wrapping */
    if (behind > s.ring_n) {
        /* More windows were produced than the ring holds. Hand the decoder the time anyway, so a lost stretch
           reads as a long space rather than silently shortening the one that follows it. */
        uint32_t lost = behind - s.ring_n;
        fv_cwrx_idle(&fv_cw_rx, (int)lost);
        fv_cw_lost += lost;
        c = w - s.ring_n;
    }
    while (c != w) {
        fv_cwrx_level(&fv_cw_rx, (int)s.ring[c % s.ring_n]);
        c++;
    }
    fv_cw_cursor = c;
    if (behind) fv_cw_batches++;

    /* CLOSE A HALF-BUILT CHARACTER. The slicer only tells the Morse layer about an element at an EDGE, so the
       last character of a transmission sits in the element buffer until the next transmission starts - on the
       radio that means every message missing its final letter. fv_cwrx_idle exists for exactly this and takes
       the length of the current space, not an increment, so the slicer's own run counter is the right thing to
       hand it; fv__morse_flush returns immediately once there is nothing pending, so calling this every tick
       costs nothing. tests/cwarm_test.c caught this: "CQ DE N0CALL K" decoded as "CQ DE N0CALL". */
    if (!fv_cw_rx.on) fv_cwrx_idle(&fv_cw_rx, (int)fv_cw_rx.run);
}

/* ------------------------------------------------------------------ what the rest of the patch may ask */
int fv_cw_present(void) { return fv_cw_ready; }
/* The decoded line's length. Exposed as a function so that callers need not include fv_morse.h, whose tree
   table is a static const in the header and would be duplicated into every object that pulled it in. */
int fv_cw_line_len(void) { return FV_MORSE_LINE; }
const char *fv_cw_line(void) { return fv_cw_ready ? fv_cwrx_line(&fv_cw_rx) : 0; }
int fv_cw_wpm(void) { return fv_cw_ready ? fv_cwrx_wpm(&fv_cw_rx) : 0; }
int fv_cw_margin(void) { return fv_cw_ready ? fv_cwrx_margin(&fv_cw_rx) : 0; }
int fv_cw_on(void) { return fv_cw_ready ? fv_cw_rx.on : 0; }
uint32_t fv_cw_windows(void) { return fv_cw_cursor; }
uint32_t fv_cw_edges(void) { return fv_cw_ready ? fv_cw_rx.edges : 0; }
/* Times the slicer latched on a mark that never ended and the watchdog had to break it. On a quiet band this
 * should stay 0; climbing means the squelch is open and the floor was primed somewhere else (src/fv_cwrx.h). */
uint32_t fv_cw_stuck(void) { return fv_cw_ready ? fv_cwrx_stuck(&fv_cw_rx) : 0; }
