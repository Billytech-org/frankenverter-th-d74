/* SPDX-License-Identifier: LicenseRef-BICAT-Proprietary */
/* cwarm_test - the ARM patch's CW reader, compiled from the file that runs on the radio.
 *
 * tests/cwpub_test.c models both sides of the DSP -> ARM boundary and is where the poll deadline is measured.
 * This one is narrower and more literal: it compiles arm/patch/fv_cw.c itself, points the published block at
 * a buffer it fills, and checks what the real reader does with it. A model agreeing with a model has fooled
 * this repo before (docs/LESSONS.md), so the code that ships gets its own test.
 *
 * What is checked here is everything the reader does that the model did not:
 *   - it starts from the CURRENT window count, so the ring's history - which may predate the DSP load, the
 *     module's .far never being cleared - is not decoded;
 *   - it copies the block and re-checks the sequence lock, so a block that moves mid-read costs nothing;
 *   - it survives the window counter wrapping through zero;
 *   - a module with no CW detector leaves it permanently absent rather than quietly reading zeros.
 *
 * Build: make build/cwarm_test && build/cwarm_test
 */
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <math.h>
#include <stdint.h>

#include "../franken/cw_tone.h"
#include "../src/fv_pick.h"

/* the published block lives in a buffer here, not at 0xC209FF20 */
static struct fvc_pub pub;
#define FV_CW_HOST_TEST 1
#define FV_CW_PUB_AT (&pub)
void fv_dinval(const volatile void *p, unsigned n) { (void)p; (void)n; }   /* no ARM cache on the host */
void fv_dclean(const volatile void *p, unsigned n) { (void)p; (void)n; }   /* nor a write buffer to push   */
uint8_t fv_cw_t_menu170 = 4;              /* Menu 170's store byte: index 4 = 800 Hz, the radio's default */

#include "../arm/patch/fv_cw.c"

#define BLOCK 24

static int fails, checks;
#define OK(c, ...) do { checks++; if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); \
                                              printf(__VA_ARGS__); printf("\n"); } } while (0)

static uint32_t lcg = 1234567u;
static double urand(void) { lcg = lcg * 1103515245u + 12345u; return ((lcg >> 8) & 0xFFFFFF) / 16777216.0 + 1e-12; }
static double gauss(void) { return sqrt(-2.0 * log(urand())) * cos(6.283185307179586 * urand()); }

/* ---------------------------------------------------------------- a stand-in for the module */
static struct cw_tone tone;
static uint32_t pub_at;
static double phase, env, step_, amp_, noise_;

static void mod_init(int pitch, int detect_hz, double amp, double noise, uint32_t first_window)
{
    memset(&pub, 0, sizeof pub);
    cw_tone_init(&tone, detect_hz);
    tone.seq = first_window;                       /* let the counter start anywhere, including near the wrap */
    phase = env = 0.0;
    step_ = 6.283185307179586 * pitch / CW_TONE_RATE;
    amp_ = amp; noise_ = noise;
    pub.magic = FVC_PUB_MAGIC;
    pub.ring_n = FVC_RING;
    pub.win_ms = CW_TONE_MS;
    pub.pitch10 = (uint8_t)(detect_hz / 10);
    pub.windows = first_window;
    pub_at = first_window;
    /* The reader must not decode this. Fill the ring with a plausible loud tone, as the radio's uncleared .far
       really did on 2026-12-15, and check below that nothing of it reaches the decoded line. */
    for (int i = 0; i < FVC_RING; i++) pub.ring[i] = 0x4780;
}

static void mod_publish(void)
{
    uint32_t w = tone.seq;
    if (w - pub_at < 8) return;
    pub.seq++;
    for (int i = 0; i < FVC_RING; i++) pub.ring[i] = tone.ring[i];
    pub.windows = w;
    pub.seq++;
    pub_at = w;
}

/* `ms` of audio, polling the real reader every `poll_ms` */
static void mod_play(int key, int ms, int poll_ms)
{
    int total = ms * CW_TONE_RATE / 1000, since = 0, poll_at = poll_ms * CW_TONE_RATE / 1000;
    const double rise = 5.0 * CW_TONE_RATE / 1000.0;
    int32_t blk[BLOCK];
    for (int i = 0; i < total; i += BLOCK) {
        for (int k = 0; k < BLOCK; k++) {
            double want = key ? 1.0 : 0.0, v;
            env += (want - env) / rise * 3.1416;
            if (env > 1.0) env = 1.0;
            if (env < 0.0) env = 0.0;
            phase += step_;
            v = amp_ * env * sin(phase) + noise_ * gauss();
            if (v > 32767.0) v = 32767.0;
            if (v < -32768.0) v = -32768.0;
            blk[k] = (int32_t)v << 16;
        }
        cw_tone_block(&tone, blk, BLOCK, 16);
        mod_publish();
        since += BLOCK;
        if (poll_at && since >= poll_at) { fv_cw_tick(); since = 0; }
    }
}

static void send(const char *text, int wpm, int poll_ms)
{
    struct fv_morse_el el[512];
    int n = fv_morse_encode(text, el, 512), dit = fv_morse_dit_ms(wpm);
    mod_play(0, 300, poll_ms);
    for (int i = 0; i < n; i++) mod_play(el[i].mark, el[i].dits * dit, poll_ms);
    mod_play(0, 400, poll_ms);
    fv_cw_tick();
}

static void reset_reader(void) { fv_cw_ready = 0; fv_cw_lost = 0; fv_cw_batches = 0; }

/* ---------------------------------------------------------------- the tests */
static void test_the_real_reader_decodes(void)
{
    lcg = 1234567u;
    reset_reader();
    mod_init(800, 800, 8000.0, 50.0, 0);
    send("CQ DE N0CALL K", 20, 5);                  /* 5 ms: what fv_badge_h4 gives it */
    OK(fv_cw_present(), "the reader never saw a CW block");
    const char *l = fv_cw_line();
    OK(l && !strcmp(l, "CQ DE N0CALL K"), "arm/patch/fv_cw.c decoded \"%s\"", l ? l : "(null)");
    OK(fv_cw_lost == 0, "%u windows lost at a 5 ms poll", fv_cw_lost);
    OK(fv_cw_wpm() >= 17 && fv_cw_wpm() <= 23, "20 WPM read back as %d", fv_cw_wpm());
    OK(fv_cw_batches > 0, "no batch was ever taken");
}

/* The ring's history must never be decoded: it can predate the DSP load. */
static void test_it_does_not_decode_the_rings_history(void)
{
    lcg = 7u;
    reset_reader();
    mod_init(800, 800, 8000.0, 50.0, 5000);         /* 5,000 windows already produced before we ever look */
    fv_cw_tick();                                   /* the first poll: adopt the count, decode nothing */
    OK(fv_cw_present(), "the first poll did not take the block");
    const char *l = fv_cw_line();
    OK(l && l[0] == '\0', "the first poll decoded \"%s\" from the ring's history", l ? l : "(null)");
    OK(fv_cw_windows() == 5000, "cursor started at %u, not at the published 5000", fv_cw_windows());
    OK(fv_cw_lost == 0, "adopting the count was counted as %u lost windows", fv_cw_lost);
}

/* A block that moves between the sequence check and the copy must cost nothing at all. */
static void test_a_block_that_moves_is_dropped(void)
{
    lcg = 11u;
    reset_reader();
    mod_init(800, 800, 8000.0, 50.0, 0);
    mod_play(1, 200, 5);
    uint32_t cur = fv_cw_windows(), lost = fv_cw_lost;
    pub.seq |= 1u;                                  /* the DSP is mid-write */
    fv_cw_tick();
    OK(fv_cw_windows() == cur, "an odd seq moved the cursor from %u to %u", cur, fv_cw_windows());
    OK(fv_cw_lost == lost, "an odd seq counted a loss");
    pub.seq &= ~1u;
    pub.windows += 4;                               /* and now it settles with more to take */
    fv_cw_tick();
    OK(fv_cw_windows() == cur + 4, "after settling the cursor is %u, expected %u", fv_cw_windows(), cur + 4);
}

/* The window counter is a uint32 and will wrap. behind = w - c must stay correct across it. */
static void test_the_counter_may_wrap(void)
{
    lcg = 13u;
    reset_reader();
    mod_init(800, 800, 8000.0, 50.0, 0xFFFFFFF0u);  /* 16 windows before the wrap */
    fv_cw_tick();                                   /* adopt 0xFFFFFFF0 */
    OK(fv_cw_windows() == 0xFFFFFFF0u, "cursor %08x after adopting", fv_cw_windows());
    send("E", 20, 5);                               /* carries the counter through zero */
    OK(fv_cw_lost == 0, "%u windows lost across the wrap", fv_cw_lost);
    OK(fv_cw_windows() < 0x10000u, "cursor %08x did not wrap past zero", fv_cw_windows());
    const char *l = fv_cw_line();
    OK(l && strchr(l, 'E') != NULL, "across the wrap it decoded \"%s\", expected an E", l ? l : "(null)");
}

/* No magic: no CW detector in this module. It must stay absent, not read zeros as silence. */
static void test_a_module_without_the_detector(void)
{
    reset_reader();
    mod_init(800, 800, 8000.0, 50.0, 0);
    pub.magic = 0;
    for (int i = 0; i < 10; i++) fv_cw_tick();
    OK(!fv_cw_present(), "a module with no CW block was reported present");
    OK(fv_cw_line() == 0, "a module with no CW block returned a line");
    OK(fv_cw_wpm() == 0, "a module with no CW block returned %d WPM", fv_cw_wpm());
}

/* A reader that stalls past the ring must report the loss rather than join two characters. */
static void test_a_stall_is_reported(void)
{
    lcg = 17u;
    reset_reader();
    mod_init(800, 800, 8000.0, 50.0, 0);
    mod_play(0, 300, 5);
    mod_play(1, 600, 0);                            /* 600 ms with no poll at all: 150 windows, a 32 ring */
    fv_cw_tick();
    OK(fv_cw_lost > 0, "a reader 150 windows behind reported no loss");
    OK(fv_cw_windows() == pub.windows, "cursor %u did not catch up to %u", fv_cw_windows(), pub.windows);
}

/* THE MENU 170 HANDOFF. Added 2026-12-15, and until 2026-12-16 it had never executed anywhere: the host build
 * could not read FVP_SET_RAM, and the test that would have crashed on it could not link. So this is written
 * against the code as it stands, not as it was believed to behave. */
static void test_the_pitch_handoff(void)
{
    memset((void *)&fv_cwcfg, 0, sizeof fv_cwcfg);
    memset(&pub, 0, sizeof pub);                   /* no detector: fv_cw_tick returns early, AFTER the pitch */

    fv_cw_t_menu170 = 4;                           /* 400 + 100*4 = 800 Hz */
    for (int i = 0; i < 20; i++) fv_cw_tick();
    OK(fv_cw_pitch() == 800, "Menu 170 index 4 is 800 Hz, got %u", fv_cw_pitch());
    OK(fv_cwcfg.magic == FVC_CFG_MAGIC, "the block must be stamped before the DSP is asked to read it");
    uint16_t seq1 = fv_cwcfg.seq;
    OK(seq1 == 1, "the first install is sequence 1, got %u", seq1);

    for (int i = 0; i < 40; i++) fv_cw_tick();     /* the same pitch again */
    OK(fv_cwcfg.seq == seq1, "an unchanged pitch must not move the sequence (%u -> %u)", seq1, fv_cwcfg.seq);

    fv_cw_t_menu170 = 0;                           /* 400 Hz, the bottom of the menu */
    for (int i = 0; i < 20; i++) fv_cw_tick();
    OK(fv_cw_pitch() == 400, "Menu 170 index 0 is 400 Hz, got %u", fv_cw_pitch());
    OK(fv_cwcfg.seq == (uint16_t)(seq1 + 1), "a changed pitch moves the sequence once");

    /* Every index the menu can hold must either install a filter or leave the last one alone - never a
     * half-written block, and never a coefficient set for a pitch the block does not name. */
    for (unsigned ix = 0; ix < 256; ix++) {
        uint16_t was_pitch = fv_cw_pitch(), was_seq = fv_cwcfg.seq;
        fv_cw_t_menu170 = (uint8_t)ix;
        for (int i = 0; i < 20; i++) fv_cw_tick();
        uint16_t now = fv_cw_pitch();
        if (now != was_pitch) {
            OK(now == 400 + 100 * ix, "index %u installed %u Hz", ix, now);
            OK(fv_cwcfg.seq != was_seq, "index %u changed the pitch without moving the sequence", ix);
        } else {
            OK(fv_cwcfg.seq == was_seq, "index %u left the pitch alone but moved the sequence", ix);
        }
        OK(fv_cwcfg.magic == FVC_CFG_MAGIC, "index %u left the block unstamped", ix);
    }
}

int main(void)
{
    test_the_pitch_handoff();
    test_the_real_reader_decodes();
    test_it_does_not_decode_the_rings_history();
    test_a_block_that_moves_is_dropped();
    test_the_counter_may_wrap();
    test_a_module_without_the_detector();
    test_a_stall_is_reported();
    printf("cwarm_test: %d checks, %d failures\n", checks, fails);
    return fails ? 1 : 0;
}
