/* cw_test.c - src/fv_morse.h: the code table, the encoder and the speed-tracking decoder.
 *   build/cw_test            run the checks; exit status 0 = all PASS
 *   build/cw_test --dump     print the table as "INDEX PATTERN CHAR", for a human to read against a chart
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 *
 * The table is checked against a literal list of patterns written out here from ITU-R M.1677-1 table 1 and
 * the usual punctuation, NOT generated from the same source as the table: a typo in fv_morse.h has to fail
 * here rather than mis-copy on the air. docs/HEADERS.md section 8 is the reason that sentence is in a test.
 */
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "../src/fv_morse.h"

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); \
                                       printf(__VA_ARGS__); printf("\n"); } } while (0)
static int checks;
#define OK(c, ...) do { checks++; CHECK(c, __VA_ARGS__); } while (0)

/* ITU-R M.1677-1 table 1, written out independently of fv_morse.h. */
static const struct { char c; const char *p; } REF[] = {
    {'A',".-"},   {'B',"-..."}, {'C',"-.-."}, {'D',"-.."},  {'E',"."},    {'F',"..-."},
    {'G',"--."},  {'H',"...."}, {'I',".."},   {'J',".---"}, {'K',"-.-"},  {'L',".-.."},
    {'M',"--"},   {'N',"-."},   {'O',"---"},  {'P',".--."}, {'Q',"--.-"}, {'R',".-."},
    {'S',"..."},  {'T',"-"},    {'U',"..-"},  {'V',"...-"}, {'W',".--"},  {'X',"-..-"},
    {'Y',"-.--"}, {'Z',"--.."},
    {'1',".----"},{'2',"..---"},{'3',"...--"},{'4',"....-"},{'5',"....."},
    {'6',"-...."},{'7',"--..."},{'8',"---.."},{'9',"----."},{'0',"-----"},
    {'.',".-.-.-"},{',',"--..--"},{'?',"..--.."},{'\'',".----."},{'!',"-.-.--"},
    {'/',"-..-."},{'(',"-.--."},{')',"-.--.-"},{'&',".-..."},{':',"---..."},
    {';',"-.-.-."},{'=',"-...-"},{'+',".-.-."},{'-',"-....-"},{'_',"..--.-"},
    {'"',".-..-."},{'@',".--.-."},
};
#define NREF ((int)(sizeof REF / sizeof REF[0]))

static int path_index(const char *p)
{
    int i = 1;
    for (; *p; p++) i = 2 * i + (*p == '-');
    return i;
}

static void test_table(void)
{
    int i, seen[FV_MORSE_TREE_N];
    char pat[8];
    memset(seen, 0, sizeof seen);
    for (i = 0; i < NREF; i++) {
        int idx = path_index(REF[i].p);
        OK(idx > 0 && idx < FV_MORSE_TREE_N, "%c: path %s lands at %d, outside the table", REF[i].c, REF[i].p, idx);
        if (idx <= 0 || idx >= FV_MORSE_TREE_N) continue;
        OK(fv_morse_tree[idx] == REF[i].c, "tree[%d] is '%c', expected '%c' for %s",
           idx, fv_morse_tree[idx], REF[i].c, REF[i].p);
        seen[idx] = 1;
        /* and back the other way */
        OK(fv_morse_pattern(REF[i].c, pat) == (int)strlen(REF[i].p) && !strcmp(pat, REF[i].p),
           "pattern('%c') = \"%s\", expected \"%s\"", REF[i].c, pat, REF[i].p);
        OK(fv_morse_pattern(REF[i].c >= 'A' && REF[i].c <= 'Z' ? REF[i].c - 'A' + 'a' : REF[i].c, pat)
           && !strcmp(pat, REF[i].p), "lower case '%c' did not fold", REF[i].c);
    }
    /* Nothing is in the table that this test does not know about: an unreviewed character would decode as
     * itself and look authoritative. */
    for (i = 1; i < FV_MORSE_TREE_N; i++)
        OK(fv_morse_tree[i] == ' ' || seen[i], "tree[%d] = '%c' is not in the reference list", i, fv_morse_tree[i]);
    OK(fv_morse_tree[0] == ' ' && fv_morse_tree[1] == ' ', "index 0 and the root must be blank");
    OK(fv_morse_pattern(' ', pat) == 0 && pat[0] == 0, "a space is not a character");
    OK(fv_morse_pattern('%', pat) == 0, "an unknown character returns 0");
}

static void test_timing(void)
{
    OK(fv_morse_dit_ms(20) == 60, "20 WPM is a 60 ms dit, got %d", fv_morse_dit_ms(20));
    OK(fv_morse_dit_ms(12) == 100, "12 WPM is a 100 ms dit, got %d", fv_morse_dit_ms(12));
    OK(fv_morse_dit_ms(1) == fv_morse_dit_ms(FV_MORSE_WPM_MIN), "below the floor clamps");
    OK(fv_morse_dit_ms(999) == fv_morse_dit_ms(FV_MORSE_WPM_MAX), "above the ceiling clamps");
    OK(fv_morse_wpm(60) == 20, "60 ms is 20 WPM, got %d", fv_morse_wpm(60));
}

static void test_encode(void)
{
    struct fv_morse_el el[256];
    int n, i, dits = 0;
    /* PARIS is the yardstick: the word plus its trailing word gap is 50 dits. */
    n = fv_morse_encode("PARIS", el, 256);
    OK(n > 0 && n <= 256, "PARIS encoded to %d elements", n);
    for (i = 0; i < n; i++) dits += el[i].dits;
    OK(dits + FV_MORSE_GAP_WD == 50, "PARIS is %d dits plus a word gap, expected 50", dits + FV_MORSE_GAP_WD);

    /* No two gaps in a row, no leading or trailing gap. */
    n = fv_morse_encode("CQ  DE   N0CALL", el, 256);
    OK(el[0].mark == 1, "a schedule never starts with a gap");
    OK(el[n - 1].mark == 1, "a schedule never ends with a gap");
    for (i = 1; i < n; i++)
        OK(el[i].mark != el[i - 1].mark, "elements %d and %d are both %s", i - 1, i, el[i].mark ? "marks" : "gaps");
    /* A run of spaces is one word gap, not two. */
    for (i = 0; i < n; i++) OK(el[i].dits <= FV_MORSE_GAP_WD, "element %d is %d dits", i, el[i].dits);

    /* Truncation is reported, not hidden. */
    n = fv_morse_encode("CQ CQ CQ", el, 4);
    OK(n > 4, "a short buffer still returns the full length (%d)", n);
}

/* Play a schedule into the decoder at `dit_ms`. Marks and gaps get their own jitter, because they are not
 * the same defect: a hand key varies the ELEMENT lengths a great deal and the SPACING much less, and a
 * decoder that survives one does not automatically survive the other. Jitter is a cycling list rather than a
 * random number, so a failure here is reproducible. */
struct jit { const int *m; int nm; const int *g; int ng; };

static int jitter(int ms, const int *j, int n, int i)
{
    return (j && n) ? ms * (100 + j[i % n]) / 100 : ms;
}

static void play(struct fv_morse_rx *r, const struct fv_morse_el *el, int n, int dit_ms, const struct jit *j)
{
    int i, im = 0, ig = 0;
    for (i = 0; i < n; i++) {
        int ms = el[i].dits * dit_ms;
        if (j) ms = el[i].mark ? jitter(ms, j->m, j->nm, im++) : jitter(ms, j->g, j->ng, ig++);
        fv_morse_rx_event(r, el[i].mark, ms);
    }
    fv_morse_rx_idle(r, dit_ms * 10);
}

static void roundtrip(const char *text, const char *want, int wpm, int hint, const struct jit *j,
                      const char *what)
{
    struct fv_morse_el el[512];
    struct fv_morse_rx rx;
    int n = fv_morse_encode(text, el, 512);
    fv_morse_rx_init(&rx, hint);
    play(&rx, el, n, fv_morse_dit_ms(wpm), j);
    OK(!strcmp(rx.line, want), "%s: %d WPM sent \"%s\", decoded \"%s\", expected \"%s\"",
       what, wpm, text, rx.line, want);
    OK(rx.overrun == 0, "%s: %d elements walked off the table", what, rx.overrun);
}

static void test_decode(void)
{
    /* +-25% on the elements: a good operator with a straight key. */
    static const int m25[] = { -20, 15, -12, 22, -18, 8, 25, -25, 10, -16 };
    /* +-28% on the elements, +-15% on the spacing: a poor fist, and about the limit of what ANY decoder can
     * do. At +-33% a stretched dit (1.33 dits) and a shrunk dah (2 dits) are closer to each other than either
     * is to its own nominal, so the two populations overlap and no threshold separates them - a human cannot
     * copy it either. The number here is the edge of the possible, not the edge of our effort. */
    static const int m40[] = { -25, 28, -22, 24, 12, -28, 20, -15, 26, -18 };
    static const int g15[] = { 10, -12, 8, -15, 14, -8 };
    static const struct jit J25 = { m25, 10, m25, 10 };
    static const struct jit J40 = { m40, 10, g15, 6 };

    roundtrip("CQ CQ DE N0CALL K", "CQ CQ DE N0CALL K", 20, 20, NULL, "clean, speed known");
    roundtrip("CQ CQ DE N0CALL K", "CQ CQ DE N0CALL K", 13, 20, NULL, "clean, slower than the hint");
    roundtrip("CQ CQ DE N0CALL K", "CQ CQ DE N0CALL K", 30, 20, NULL, "clean, faster than the hint");
    roundtrip("THE QUICK BROWN FOX 73", "THE QUICK BROWN FOX 73", 18, 20, NULL, "clean, mixed");
    roundtrip("RST 599 QTH EM54 BK", "RST 599 QTH EM54 BK", 22, 20, NULL, "punctuation and digits");
    roundtrip("PARIS PARIS PARIS", "PARIS PARIS PARIS", 25, 20, &J25, "straight key, +-25%");
    roundtrip("CQ DE N0CALL K", "CQ DE N0CALL K", 15, 20, &J40, "poor fist, +-28% on the elements");

    /* Past that limit the output is wrong, and the only requirement is that it stays SANE: a terminated
     * line, no run-away speed estimate, and no overrun that is not counted. A decoder that garbles is a
     * decoder; a decoder that corrupts its own state is a defect. */
    {
        static const int wild[] = { -60, 80, -55, 70, 40, -70, 65, -45 };
        static const struct jit JW = { wild, 8, wild, 8 };
        struct fv_morse_el el[512];
        struct fv_morse_rx rx;
        int n = fv_morse_encode("CQ DE N0CALL K", el, 512);
        fv_morse_rx_init(&rx, 20);
        play(&rx, el, n, fv_morse_dit_ms(15), &JW);
        OK(rx.line[rx.len] == 0 && rx.len >= 0 && rx.len <= FV_MORSE_LINE, "line length %d", rx.len);
        OK(rx.dit_ms >= FV_MORSE_DIT_MIN && rx.dit_ms <= FV_MORSE_DIT_MAX,
           "the speed estimate ran away to %d ms", rx.dit_ms);
        OK(rx.dah_ms >= rx.dit_ms * 2, "the two estimates collapsed: dit %d, dah %d", rx.dit_ms, rx.dah_ms);
    }

    /* Farnsworth: the characters are sent at 18 WPM and the spacing stretched. The schedule is built at the
     * character speed and the gaps lengthened by hand, which is what a code-practice transmission does. */
    {
        struct fv_morse_el el[512];
        struct fv_morse_rx rx;
        int n = fv_morse_encode("CQ DE N0CALL", el, 512), i, dit = fv_morse_dit_ms(18);
        fv_morse_rx_init(&rx, 18);
        for (i = 0; i < n; i++) {
            int ms = el[i].dits * dit;
            if (!el[i].mark && el[i].dits == FV_MORSE_GAP_CH) ms = dit * 4;      /* 3 dits -> 4 */
            if (!el[i].mark && el[i].dits == FV_MORSE_GAP_WD) ms = dit * 10;     /* 7 dits -> 10 */
            fv_morse_rx_event(&rx, el[i].mark, ms);
        }
        fv_morse_rx_idle(&rx, dit * 10);
        OK(!strcmp(rx.line, "CQ DE N0CALL"), "Farnsworth spacing decoded \"%s\"", rx.line);
    }

    /* Acquisition. Starting at 40 WPM against 12 WPM sending, the estimator has one character's worth of
     * evidence before it can be right, and that character is lost. That is the cost of not having a speed
     * knob, it is bounded, and the test states it rather than hiding it behind a tolerant comparison. */
    {
        struct fv_morse_el el[512];
        struct fv_morse_rx rx;
        int n = fv_morse_encode("PARIS PARIS PARIS PARIS PARIS PARIS", el, 512);
        const char *tail = "ARIS PARIS PARIS PARIS PARIS PARIS";
        fv_morse_rx_init(&rx, 40);
        play(&rx, el, n, fv_morse_dit_ms(12), NULL);
        OK(fv_morse_wpm(rx.dit_ms) >= 11 && fv_morse_wpm(rx.dit_ms) <= 13,
           "started at 40 WPM, 12 WPM sent, estimate settled at %d WPM", fv_morse_wpm(rx.dit_ms));
        OK(strlen(rx.line) >= strlen(tail) && !strcmp(rx.line + strlen(rx.line) - strlen(tail), tail),
           "after acquisition the rest must be clean; got \"%s\"", rx.line);
        OK(strlen(rx.line) - strlen(tail) <= 2, "acquisition cost %d characters, expected at most 2",
           (int)(strlen(rx.line) - strlen(tail)));
    }

    /* The same, the other way round: 10 WPM hint against 30 WPM sending. */
    {
        struct fv_morse_el el[512];
        struct fv_morse_rx rx;
        int n = fv_morse_encode("TEST TEST TEST TEST", el, 512);
        fv_morse_rx_init(&rx, 10);
        play(&rx, el, n, fv_morse_dit_ms(30), NULL);
        OK(fv_morse_wpm(rx.dit_ms) >= 27 && fv_morse_wpm(rx.dit_ms) <= 33,
           "started at 10 WPM, 30 WPM sent, estimate settled at %d WPM", fv_morse_wpm(rx.dit_ms));
        OK(strstr(rx.line, "TEST TEST TEST") != NULL, "after acquisition: \"%s\"", rx.line);
    }

    /* A path with no character prints nothing and is counted. Seven dits is deeper than the table. */
    {
        struct fv_morse_rx rx;
        int i;
        fv_morse_rx_init(&rx, 20);
        for (i = 0; i < 7; i++) { fv_morse_rx_event(&rx, 1, 60); fv_morse_rx_event(&rx, 0, 60); }
        fv_morse_rx_idle(&rx, 600);
        OK(rx.line[0] == 0, "an over-long character printed \"%s\"", rx.line);
        OK(rx.overrun > 0, "an over-long character was not counted");
        OK(rx.chars == 0, "an over-long character must not count as a character");
    }

    /* The line scrolls instead of overflowing, and stays NUL terminated. */
    {
        struct fv_morse_el el[2048];
        struct fv_morse_rx rx;
        int n = fv_morse_encode("E E E E E E E E E E E E E E E E E E E E E E E E E E E E E E E E E E E E"
                                " E E E E E E E E E E E E E E E E E", el, 2048);
        fv_morse_rx_init(&rx, 20);
        play(&rx, el, n, 60, NULL);
        OK(rx.len == FV_MORSE_LINE, "the line should be full, it is %d", rx.len);
        OK(rx.line[FV_MORSE_LINE] == 0, "the line is not terminated");
        OK((int)strlen(rx.line) == FV_MORSE_LINE, "strlen %d", (int)strlen(rx.line));
        OK(rx.chars > (uint32_t)FV_MORSE_LINE, "only %u characters arrived", rx.chars);
    }

    /* A zero or negative duration is ignored rather than corrupting the state. */
    {
        struct fv_morse_rx rx;
        fv_morse_rx_init(&rx, 20);
        fv_morse_rx_event(&rx, 1, 0);
        fv_morse_rx_event(&rx, 0, -5);
        OK(rx.idx == 0 && rx.len == 0, "a zero-length event changed the state");
    }

    /* A transmission of nothing but dahs must not collapse the two estimates and start reading dahs as dits:
     * "0 0 0" is fifteen dahs and no dits at all. */
    {
        struct fv_morse_el el[256];
        struct fv_morse_rx rx;
        int n = fv_morse_encode("0 0 0", el, 256);
        fv_morse_rx_init(&rx, 20);
        play(&rx, el, n, 60, NULL);
        OK(!strcmp(rx.line, "0 0 0"), "all dahs decoded \"%s\"", rx.line);
    }
}

static void dump(void)
{
    int i, k;
    char pat[8];
    for (i = 1; i < FV_MORSE_TREE_N; i++) {
        if (fv_morse_tree[i] == ' ') continue;
        k = fv_morse_pattern(fv_morse_tree[i], pat);
        printf("%3d %-7s %c  (%d elements)\n", i, pat, fv_morse_tree[i], k);
    }
}

int main(int argc, char **argv)
{
    if (argc > 1 && !strcmp(argv[1], "--dump")) { dump(); return 0; }
    test_table();
    test_timing();
    test_encode();
    test_decode();
    printf("cw_test: %d checks, %d failures\n", checks, fails);
    return fails ? 1 : 0;
}
