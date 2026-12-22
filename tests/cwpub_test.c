/* SPDX-License-Identifier: LicenseRef-BICAT-Proprietary */
/* cwpub_test - the DSP -> ARM boundary of the CW receiver.
 *
 * tests/cwtone_test.c already proves the chain end to end with the detector and the decoder in one process.
 * This tests the thing the radio actually does, which is not that: the DSP runs the detector and publishes
 * window powers into struct fvc_pub (src/fv_pick.h), and the ARM reads that block and runs the slicer and the
 * Morse decoder. docs/CW.md step 3 and step 4; the split is forced by the DSP having 1,272 bytes free.
 *
 * Three things can go wrong across that boundary and none of them show up in cwtone_test:
 *   - the publish cadence. fv__cw_publish writes the block every 16 windows, not every window, so a reader
 *     always sees a batch and never the newest window on its own.
 *   - the ring indexing. The entries are a circular buffer indexed by an ever-increasing window count, so an
 *     off-by-one in either writer or reader silently reorders or repeats windows.
 *   - lost windows. The ring holds 32; a reader more than 32 behind has lost some, and must account for the
 *     time rather than decode a shortened space.
 *
 * So this file models both sides literally: the writer does what fv__cw_publish does, the reader does what the
 * ARM patch will do, and the only thing passed between them is a struct fvc_pub.
 *
 * Build: make build/cwpub_test && build/cwpub_test
 */
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <math.h>
#include <stdint.h>

#include "../franken/cw_tone.h"
#include "../src/fv_cwrx.h"
#include "../src/fv_pick.h"

#define BLOCK 24                              /* the converter hook's block: 24 samples, 0.5 ms */

static int fails, checks;
#define OK(c, ...) do { checks++; if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); \
                                              printf(__VA_ARGS__); printf("\n"); } } while (0)

static uint32_t lcg = 1234567u;
static double urand(void) { lcg = lcg * 1103515245u + 12345u; return ((lcg >> 8) & 0xFFFFFF) / 16777216.0 + 1e-12; }
static double gauss(void) { return sqrt(-2.0 * log(urand())) * cos(6.283185307179586 * urand()); }

/* ------------------------------------------------------------------ the DSP side */
struct dsp {
    struct cw_tone t;
    struct fvc_pub pub;                       /* what the module publishes, byte for byte */
    uint32_t pub_at;                          /* cwt.seq at the last publish */
    double phase, env, step, amp, noise;
    uint32_t publishes;
};

static void dsp_init(struct dsp *d, int pitch, int detect_hz, double amp, double noise)
{
    memset(d, 0, sizeof(*d));
    cw_tone_init(&d->t, detect_hz);
    d->step = 6.283185307179586 * pitch / CW_TONE_RATE;
    d->amp = amp; d->noise = noise;
    d->pub.magic = FVC_PUB_MAGIC;
    d->pub.ring_n = FVC_RING;
    d->pub.win_ms = CW_TONE_MS;
    d->pub.pitch10 = (uint8_t)(detect_hz / 10);
}

/* exactly fv__cw_publish: every 8 windows, seq odd then even, the whole ring copied */
static void dsp_publish(struct dsp *d)
{
    uint32_t w = d->t.seq;
    if (w - d->pub_at < 8) return;
    d->pub.seq++;
    for (int i = 0; i < FVC_RING; i++) d->pub.ring[i] = d->t.ring[i];
    d->pub.windows = w;
    d->pub.seq++;
    d->pub_at = w;
    d->publishes++;
}

struct arm;
static int arm_poll(struct arm *a, const struct fvc_pub *p);

/* `ms` of audio with the key up or down, in converter-sized blocks, publishing as the module would. If `a` is
 * given, it is polled every `poll_ms` of audio - which is what the ARM will really do, a timer at a fixed rate,
 * not a poll per Morse element. The difference matters: see test_the_reader_has_a_deadline. */
static void dsp_play_poll(struct dsp *d, struct arm *a, int poll_ms, int key, int ms, int do_publish)
{
    int total = ms * CW_TONE_RATE / 1000;
    const double rise = 5.0 * CW_TONE_RATE / 1000.0;
    int32_t blk[BLOCK];
    int since = 0, poll_at = poll_ms * CW_TONE_RATE / 1000;
    for (int i = 0; i < total; i += BLOCK) {
        for (int k = 0; k < BLOCK; k++) {
            double want = key ? 1.0 : 0.0, v;
            d->env += (want - d->env) / rise * 3.1416;
            if (d->env > 1.0) d->env = 1.0;
            if (d->env < 0.0) d->env = 0.0;
            d->phase += d->step;
            v = d->amp * d->env * sin(d->phase) + d->noise * gauss();
            if (v > 32767.0) v = 32767.0;
            if (v < -32768.0) v = -32768.0;
            blk[k] = (int32_t)v << 16;        /* a 16-bit sample in the top half of the McASP slot */
        }
        cw_tone_block(&d->t, blk, BLOCK, 16);
        if (do_publish) dsp_publish(d);
        since += BLOCK;
        if (a && poll_at && since >= poll_at) { arm_poll(a, &d->pub); since = 0; }
    }
}

static void dsp_play(struct dsp *d, int key, int ms, int do_publish)
{ dsp_play_poll(d, NULL, 0, key, ms, do_publish); }

/* ------------------------------------------------------------------ the ARM side */
struct arm {
    struct fv_cwrx rx;
    uint32_t cursor;                          /* the next window this reader has not taken */
    uint32_t lost;
    uint32_t taken;
};

static void arm_init(struct arm *a, int wpm_hint)
{
    memset(a, 0, sizeof(*a));
    fv_cwrx_init(&a->rx, wpm_hint);
}

/* What the ARM patch does with the published block: take every window since its own cursor, oldest first.
 * The reader must tolerate a seq that is odd (the DSP is mid-write) by simply trying again later - modelled
 * here by refusing to read, because a real reader has no lock either. */
static int arm_poll(struct arm *a, const struct fvc_pub *p)
{
    if (p->magic != FVC_PUB_MAGIC) return 0;
    uint32_t s1 = p->seq;
    if (s1 & 1u) return 0;                    /* being written: come back */
    uint32_t w = p->windows;
    uint32_t behind = w - a->cursor;
    if (behind > p->ring_n) {                 /* we have lost windows; account for the time */
        uint32_t lost = behind - p->ring_n;
        fv_cwrx_idle(&a->rx, (int)lost);
        a->lost += lost;
        a->cursor = w - p->ring_n;
    }
    while (a->cursor != w) {
        fv_cwrx_level(&a->rx, (int)p->ring[a->cursor % p->ring_n]);
        a->cursor++;
        a->taken++;
    }
    return 1;
}

/* ------------------------------------------------------------------ the two together */
/* Send `text`, publishing as the module does and polling at a fixed rate, as the ARM will. */
static void run(struct dsp *d, struct arm *a, const char *text, int wpm, int poll_ms)
{
    struct fv_morse_el el[512];
    int n = fv_morse_encode(text, el, 512), dit = fv_morse_dit_ms(wpm);
    dsp_play_poll(d, a, poll_ms, 0, 300, 1);
    for (int i = 0; i < n; i++) dsp_play_poll(d, a, poll_ms, el[i].mark, el[i].dits * dit, 1);
    dsp_play_poll(d, a, poll_ms, 0, 400, 1);
    arm_poll(a, &d->pub);
    fv_cwrx_idle(&a->rx, 200);
}

static void test_the_block_carries_a_decodable_signal(void)
{
    struct dsp d; struct arm a;
    lcg = 1234567u;
    dsp_init(&d, 800, 800, 8000.0, 50.0);
    arm_init(&a, 20);
    run(&d, &a, "CQ DE N0CALL K", 20, 50);
    OK(!strcmp(fv_cwrx_line(&a.rx), "CQ DE N0CALL K"),
       "decoded through fvc_pub: \"%s\"", fv_cwrx_line(&a.rx));
    OK(a.lost == 0, "%u windows lost with the reader polling every 50 ms", a.lost);
    OK(d.publishes > 0, "the module never published");
    /* The reader must have seen every window the detector made, bar the ones still unpublished. */
    OK(d.t.seq - a.cursor < 8, "reader is %u windows behind, more than one publish interval",
       d.t.seq - a.cursor);
}

/* The published block is a copy. Prove the copy is faithful and correctly ordered by checking it against the
 * detector's own ring at the moment of a publish - a reversed or rotated copy would still decode sometimes. */
static void test_the_copy_is_faithful(void)
{
    struct dsp d;
    lcg = 99u;
    dsp_init(&d, 800, 800, 8000.0, 50.0);
    dsp_play(&d, 1, 500, 1);
    OK(d.pub.windows == d.pub_at, "published window count %u but published at %u", d.pub.windows, d.pub_at);
    int same = 1;
    for (int i = 0; i < FVC_RING; i++) if (d.pub.ring[i] != d.t.ring[i]) same = 0;
    /* windows produced since the publish may have overwritten part of the ring, so compare only the entries
     * that cannot have moved: those older than the publish point and still inside the ring. */
    if (!same) {
        same = 1;
        for (uint32_t w = d.pub.windows - FVC_RING; w < d.pub_at; w++)
            if (w >= d.t.seq - FVC_RING && d.pub.ring[w % FVC_RING] != d.t.ring[w % FVC_RING]) same = 0;
    }
    OK(same, "the published ring does not match the detector's");
    OK(d.pub.ring_n == CW_TONE_RING, "ring_n %u, CW_TONE_RING %u", d.pub.ring_n, (unsigned)CW_TONE_RING);
    OK(d.pub.win_ms == CW_TONE_MS, "win_ms %u, CW_TONE_MS %u", d.pub.win_ms, (unsigned)CW_TONE_MS);
}

/* A reader that stops polling for longer than the ring must notice, not silently join two characters. */
static void test_a_slow_reader_knows_it_lost_windows(void)
{
    struct dsp d; struct arm a;
    lcg = 4242u;
    dsp_init(&d, 800, 800, 8000.0, 50.0);
    arm_init(&a, 20);
    dsp_play(&d, 0, 300, 1);
    arm_poll(&a, &d.pub);
    /* 500 ms with no poll at all: 125 windows produced, a 32-window ring. */
    dsp_play(&d, 1, 500, 1);
    arm_poll(&a, &d.pub);
    OK(a.lost > 0, "a reader 125 windows behind reported no loss");
    OK(a.cursor == d.pub.windows, "cursor %u did not catch up to %u", a.cursor, d.pub.windows);
    /* and it must still be able to decode afterwards: the loss is accounted for, not fatal */
    run(&d, &a, "TEST", 20, 50);
    const char *l = fv_cwrx_line(&a.rx);
    OK(strstr(l, "TEST") != NULL, "after a loss the reader decoded \"%s\", expected TEST in it", l);
}

/* The sequence lock: a reader that catches the DSP mid-write must back off, and lose nothing by doing so. */
static void test_an_odd_seq_is_refused(void)
{
    struct dsp d; struct arm a;
    lcg = 7u;
    dsp_init(&d, 800, 800, 8000.0, 50.0);
    arm_init(&a, 20);
    dsp_play(&d, 1, 200, 1);
    uint32_t before = a.cursor;
    d.pub.seq |= 1u;                          /* pretend the DSP is halfway through writing */
    OK(arm_poll(&a, &d.pub) == 0, "a reader accepted a block with an odd seq");
    OK(a.cursor == before, "a refused poll still moved the cursor");
    d.pub.seq &= ~1u;
    OK(arm_poll(&a, &d.pub) == 1, "a reader refused a settled block");
    OK(a.cursor > before, "a settled poll took no windows");
}

/* Without the magic there is nothing to read: the module only sets it if the linker put the block where the
 * ARM looks, so a reader must treat its absence as "no CW receiver", not as "no signal". */
static void test_no_magic_no_read(void)
{
    struct dsp d; struct arm a;
    dsp_init(&d, 800, 800, 8000.0, 50.0);
    arm_init(&a, 20);
    dsp_play(&d, 1, 200, 1);
    d.pub.magic = 0;
    OK(arm_poll(&a, &d.pub) == 0, "a reader read a block with no magic");
    OK(a.taken == 0, "a reader took windows from a block with no magic");
}

/* THE READER HAS A DEADLINE, and it is a property of the design, not of the decoder: the published ring holds
 * FVC_RING windows of CW_TONE_MS each, so a reader that lets more than FVC_RING * CW_TONE_MS = 128 ms pass
 * between polls has lost audio whatever it does afterwards. This asserts where the cliff actually is, so that
 * the ARM side is written to a number somebody measured instead of a number somebody hoped for. */
static void test_the_reader_has_a_deadline(void)
{
    static const int poll_ms[] = { 20, 50, 100, 120, 200, 400 };
    const int cliff = FVC_RING * CW_TONE_MS;         /* 128 ms */
    printf("  poll interval   windows lost   decoded\n");
    for (unsigned i = 0; i < sizeof poll_ms / sizeof *poll_ms; i++) {
        struct dsp d; struct arm a;
        lcg = 2026u;
        dsp_init(&d, 800, 800, 8000.0, 50.0);
        arm_init(&a, 20);
        run(&d, &a, "CQ DE N0CALL K", 20, poll_ms[i]);
        const char *l = fv_cwrx_line(&a.rx);
        int ok = !strcmp(l, "CQ DE N0CALL K");
        printf("  %6d ms      %8u       \"%s\"%s\n", poll_ms[i], a.lost, l, ok ? "" : "  <- wrong");
        if (poll_ms[i] * 2 <= cliff) {               /* comfortably inside: must be clean */
            OK(a.lost == 0, "%d ms polling lost %u windows", poll_ms[i], a.lost);
            OK(ok, "%d ms polling decoded \"%s\"", poll_ms[i], l);
        }
        if (poll_ms[i] >= cliff * 2)                 /* comfortably outside: must report the loss */
            OK(a.lost > 0, "%d ms polling claimed to lose nothing", poll_ms[i]);
    }
}

/* THE ON-AIR LATCH, 2026-12-16. Band B in CW with the squelch open: the floor was primed while the band was
 * quiet, the noise then arrived and never stopped, and from that moment every window read as key-down. The
 * decoder sat keyed for 390 seconds (margin +422 dB), put one stray character on the screen and never decoded
 * anything again - because the floor only moves while the tone is ABSENT, so once everything is a mark the
 * floor can never catch up. This models exactly that: prime quiet, then a level that stays up for ever. */
static void test_a_signal_that_never_stops_is_not_a_signal(void)
{
    struct dsp d; struct arm a;
    lcg = 1234567u;
    dsp_init(&d, 800, 800, 8000.0, 50.0);
    arm_init(&a, 20);
    dsp_play_poll(&d, &a, 50, 0, 300, 1);              /* quiet: the floor primes down here */
    dsp_play_poll(&d, &a, 50, 1, 20000, 1);            /* and then twenty seconds of unbroken carrier */

    OK(!a.rx.on, "after 20 s of unbroken mark the slicer must not still be keyed down");
    OK(a.rx.stuck > 0, "the watchdog must have fired, stuck=%u", a.rx.stuck);
    OK(strlen(fv_cwrx_line(&a.rx)) <= 1,
       "a latch must not spell anything on the screen, line is \"%s\"", fv_cwrx_line(&a.rx));

    /* AND IT MUST STILL WORK AFTERWARDS. Releasing the key is only half the job: the floor has to re-prime at
     * the level the band is actually at, or the next real signal is sliced against a floor from another era. */
    run(&d, &a, "CQ DE N0CALL K", 20, 50);
    OK(strstr(fv_cwrx_line(&a.rx), "CQ DE N0CALL K") != NULL,
       "it must decode again after the latch: \"%s\"", fv_cwrx_line(&a.rx));
}

int main(void)
{
    test_the_block_carries_a_decodable_signal();
    test_the_copy_is_faithful();
    test_a_slow_reader_knows_it_lost_windows();
    test_an_odd_seq_is_refused();
    test_no_magic_no_read();
    test_the_reader_has_a_deadline();
    test_a_signal_that_never_stops_is_not_a_signal();
    printf("cwpub_test: %d checks, %d failures\n", checks, fails);
    return fails ? 1 : 0;
}
