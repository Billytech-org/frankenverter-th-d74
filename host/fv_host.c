/* fv_host.c - FrankenVerter engine on the host: the TH-D74's 48 kHz streams as raw 16-bit files.
 *
 *   fv_host [-v neo|own] rx IN.pcm SPK.pcm                 discriminator in -> speaker out, events on stdout
 *   fv_host pocsag IN.pcm                                 POCSAG pager receive only: one line per page decoded
 *        (only in a build with FV_POCSAG - see franken/dv_fsk.h; the DSP module is built without it)
 *   fv_host [-v neo|own] tx MODE MIC.pcm MOD.pcm           MODE dmr|p25|nxdn|ysf|m17; microphone -> modulation
 *   fv_host [-v neo|own] selftest SPEECH8K.wav [OUTDIR] [NOISE]
 *        for every mode: station A transmits the speech, station B receives it (voice frames compared bit by bit
 *        with what A sent), then B answers in FV_AUTO and station C checks that the answer came back in A's mode
 *        with A's channel parameters and talkgroup / destination. NOISE: Gaussian RMS added to each link.
 * SPDX-License-Identifier: GPL-2.0-or-later when linked with fv_voc_neo.c (mbelib-neo)  (c) 2026 Billy G. Alexander */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include "../src/fv_engine.h"
#include "../src/fv_voc.h"
#include "../src/fv_wx.h"

static const char *MN[] = { "none", "DMR", "P25", "NXDN", "YSF", "M17", "D-STAR" };
static int mode_of(const char *s)
{ for (int m = 1; m <= 5; m++) { const char *a = MN[m], *b = s; while (*a && (*a | 32) == (*b | 32)) a++, b++; if (!*a && !*b) return m; } return -1; }

static int16_t *load(const char *p, long *n)
{
    FILE *f = fopen(p, "rb"); if (!f) { perror(p); exit(1); }
    fseek(f, 0, SEEK_END); long sz = ftell(f); fseek(f, 0, SEEK_SET);
    int16_t *x = malloc((size_t)sz + 2); *n = (long)fread(x, 2, (size_t)sz / 2, f); fclose(f); return x;
}
static void save(const char *p, const int16_t *x, long n) { FILE *f = fopen(p, "wb"); if (!f) { perror(p); exit(1); } fwrite(x, 2, (size_t)n, f); fclose(f); }
static int16_t *load_wav8k(const char *p, long *n)          /* 8 kHz mono 16-bit WAV: skip to the data chunk */
{
    long nb; int16_t *raw = load(p, &nb); uint8_t *b = (uint8_t *)raw; long off = 12;
    while (off + 8 <= nb * 2) { uint32_t len = b[off + 4] | b[off + 5] << 8 | b[off + 6] << 16 | (uint32_t)b[off + 7] << 24;
        if (!memcmp(b + off, "data", 4)) { *n = len / 2; int16_t *x = malloc(len + 2); memcpy(x, b + off + 8, len); free(raw); return x; }
        off += 8 + len; }
    fprintf(stderr, "%s: no data chunk\n", p); exit(1);
}
static int16_t *up6(const int16_t *x, long n, long *m)       /* 8 -> 48 kHz with the engine's own filter */
{
    struct fv_fir f; fv_fir_init(&f, fv_h6, FV_H6_N, 6); int16_t *y = malloc(sizeof *y * (size_t)n * 6); float t[6];
    for (long i = 0; i < n; i++) { fv_interp(&f, x[i], t); for (int k = 0; k < 6; k++) y[6 * i + k] = fv_sat16(t[k]); }
    *m = n * 6; return y;
}
static uint32_t rs = 1;
static double gauss(void) { double u, v, s; do { rs = rs * 1664525u + 1013904223u; u = rs / 2147483648.0 - 1; rs = rs * 1664525u + 1013904223u; v = rs / 2147483648.0 - 1; s = u * u + v * v; } while (s >= 1 || s == 0); return u * sqrt(-2 * log(s) / s); }

/* ---- taps: collect voice frames and events ---- */
struct col { int quiet; int n; uint8_t (*f)[144]; int cap; char ev[4096]; int evn; };
static void tap_voice(void *ctx, int codec, const uint8_t *b, int n)
{
    struct col *c = ctx; (void)codec;
    if (c->n == c->cap) { c->cap = c->cap ? c->cap * 2 : 1024; c->f = realloc(c->f, sizeof *c->f * (size_t)c->cap); }
    memset(c->f[c->n], 0, 144); memcpy(c->f[c->n], b, (size_t)n); c->n++;
}
static void tap_event(void *ctx, const char *what, int mode, const struct fv_heard *h)
{
    struct col *c = ctx;
    static char last[256]; char cur[256];
    snprintf(cur, sizeof cur, "%d %s %u %u %s %s", mode, what, h->src, h->dst, h->src_call, h->dst_call);
    if (!strcmp(cur, last)) return;
    strcpy(last, cur);
    if (!c->quiet) {
        if (!strcmp(what, "id")) printf("  [%s] %s: src %u dst %u%s  calls %s -> %s  cc %d nac %03x ran %d can %d\n", MN[mode], what, h->src, h->dst, h->group ? " (group)" : "", h->src_call, h->dst_call, h->cc, h->nac, h->ran, h->can);
        else printf("  [%s] %s\n", MN[mode], what);
    }
}

/* rx: each call's record when it ends (frames decoded, frames lost between good ones), for the emulator tests */
#if FV_POCSAG
/* one decoded POCSAG page. RIC and text are printed raw: a real pager transmission is somebody else's traffic,
 * so fixtures committed here must be ones whose contents may be published (tests/data/pocsag_1200_commons.pcm is
 * public domain). */
static void host_page(void *ctx, const struct dv_page *p)
{
    (void)ctx;
    printf("page RIC %u func %d %s%s chars %d cw %d%s: \"%s\"\n", p->ric, p->func,
           p->fmt == POCSAG_FMT_NUMERIC ? "numeric" : "alpha", p->fmt_guess ? "?" : "",
           p->chars, p->cws, p->trunc ? " TRUNCATED" : "", p->text);
}
#endif
static void host_call_end(void *ctx, const struct dv_callrec *c)
{
    (void)ctx;
    printf("  call [%s]: frames %d lost %d src %u dst %u%s %s -> %s  at %.2f-%.2f s\n", MN[c->mode], c->frames, c->bad,
           c->src, c->dst, c->group ? " (group)" : "", c->src_call, c->dst_call, c->t0 / 24000.0, c->t1 / 24000.0);
}

static struct dv_vocoder *VOC;
static int TASK;                       /* FV_TASK=1: work_inline = 0, fv_work() once per 20 ms block (as a DSP task) */
/* FV_TASK_LATE=n: run fv_work only every n-th block, so the task is late by n * 20 ms. The radio's task is not
 * late in that sense - it is called often but used to spend its time on the five receivers first - and this is the
 * knob that reproduces the consequence either way: the modulation ring runs dry. FV_TASK_RXFEED=1 also pushes
 * receive samples in while transmitting, the way fv_hook_rx did until 2026-12-11. */
static int TASK_LATE = 1, TASK_RXFEED;
static void prep(struct fv_engine *e) { if (TASK) { e->work_inline = 0; e->work_dec_max = 2; } }
/* DESIGNATED, not positional - see the note on CFG in dsp/hook/fv_hook.c. These two stopped at `can` and so
 * survived rx_invert being inserted into struct fv_config; the module's did not. */
static const struct fv_config CFG_A = { .default_mode = DV_MODE_DMR, .id = 3112345, .call = "N0CALL",
                                        .tg = 91, .cc = 1, .nac = 0x293, .ran = 1, .can = 0 };
static const struct fv_config CFG_B = { .default_mode = DV_MODE_DMR, .id = 3167890, .call = "N0BBB",
                                        .tg = 9,  .cc = 0, .nac = 0x293, .ran = 0, .can = 0 };

/* transmit mic (48 kHz) with engine e in mode; returns the modulation (48 kHz) */
static int16_t *transmit(struct fv_engine *e, int mode, const int16_t *mic, long n, long *outn, int *used)
{
    long cap = n + 48000 * 3, k = 0; int16_t *out = malloc(sizeof *out * (size_t)cap);
    *used = fv_tx_start(e, mode);
    if (*used < 1 || *used > 5) { *outn = 0; return out; }
    long blk = 0;
    for (long i = 0; i < n && k + 960 <= cap; i += 960) {
        int b = n - i < 960 ? (int)(n - i) : 960;
        fv_tx(e, mic + i, out + k, b); k += b;
        if (TASK_RXFEED) for (int j = 0; j < b / 2; j++) FV_RPUT(&e->in24, (int16_t)(j * 37));  /* junk, as on the air */
        if (TASK && ++blk % TASK_LATE == 0) fv_work(e);
    }
    fv_tx_stop(e);
    while (fv_tx_active(e) && k + 960 <= cap) { k += fv_tx(e, 0, out + k, 960); if (TASK && ++blk % TASK_LATE == 0) fv_work(e); }
    *outn = k; return out;
}
static void receive(struct fv_engine *e, const int16_t *x, long n, int16_t *spk)
{
    static int16_t z[48000]; for (int i = 0; i < 48000; i++) z[i] = 0;
    for (long i = 0; i < n; i += 960) { int b = n - i < 960 ? (int)(n - i) : 960; fv_rx(e, x + i, spk ? spk + i : 0, b); if (TASK) fv_work(e); }
    for (int i = 0; i < 48000; i += 960) { fv_rx(e, z, 0, 960); if (TASK) fv_work(e); }   /* a second of quiet: calls time out */
    dv_rx_flush(&e->rx);
}
static void add_noise(int16_t *x, long n, double rms) { if (rms <= 0) return; for (long i = 0; i < n; i++) x[i] = fv_sat16((float)(x[i] + rms * gauss())); }

static int selftest(const char *wav, const char *dir, double noise)
{
    long n8, n48; int16_t *s8 = load_wav8k(wav, &n8), *mic = up6(s8, n8, &n48);
    static struct fv_engine A, B, C; int fails = 0;
    printf("speech %s: %.2f s; noise RMS %.0f\n", wav, n8 / 8000.0, noise);
    for (int mode = 1; mode <= 5; mode++) {
        struct col ta = { 1 }, rb = { 0 }, tb = { 1 }, rc = { !getenv("FV_CEV") };
        fv_init(&A, &CFG_A, VOC); fv_init(&B, &CFG_B, VOC); fv_init(&C, &CFG_A, VOC); prep(&A); prep(&B); prep(&C);
        A.taps = (struct fv_taps){ &ta, 0, tap_voice, 0 };
        B.taps = (struct fv_taps){ &rb, tap_voice, 0, tap_event };
        printf("%s: A -> B\n", MN[mode]);
        long nm; int used; int16_t *m = transmit(&A, mode, mic, n48, &nm, &used);
        add_noise(m, nm, noise);
        int16_t *spk = calloc((size_t)nm, 2); receive(&B, m, nm, spk);
        int same = 0, off = 0;                     /* receivers without a header lose the first frame: align */
        for (int o = -12; o <= 12; o++) {
            int s = 0; for (int i = 0; i < ta.n; i++) if (i + o >= 0 && i + o < rb.n) s += !memcmp(ta.f[i], rb.f[i + o], 144);
            if (s > same) same = s, off = o;
        }
        double e2 = 0; for (long i = 0; i < nm; i++) e2 += (double)spk[i] * spk[i];
        printf("  sent %d voice frames (%.2f s on air), received %d, identical %d (offset %d); B heard %s; speaker RMS %.0f\n",
               ta.n, nm / 48000.0, rb.n, same, off, MN[B.last_mode], sqrt(e2 / (nm ? nm : 1)));
        int ok1 = B.last_mode == mode && rb.n >= ta.n - fv_codec_frames(mode) && (noise > 0 || same >= ta.n - fv_codec_frames(mode));
        if (dir && *dir) { char p[512]; snprintf(p, sizeof p, "%s/%s_air.pcm", dir, MN[mode]); save(p, m, nm);
                   snprintf(p, sizeof p, "%s/%s_spk.pcm", dir, MN[mode]); save(p, spk, nm); }
        /* B answers in FV_AUTO */
        B.taps = (struct fv_taps){ &tb, 0, tap_voice, 0 };
        struct fv_txinfo plan = fv_tx_plan(&B, FV_AUTO);
        long nr; int16_t *r = transmit(&B, FV_AUTO, mic, n48 / 3, &nr, &used);
        add_noise(r, nr, noise);
        C.taps = (struct fv_taps){ &rc, tap_voice, 0, getenv("FV_CEV") ? tap_event : 0 };
        receive(&C, r, nr, 0);
        const struct fv_heard *hc = &C.heard[mode];
        int ok2 = used == mode && C.last_mode == mode && rc.n >= tb.n - fv_codec_frames(mode);
        printf("  B answers (auto): %s, src %u dst %u cc %d nac %03x ran %d can %d call %s -> %s\n", MN[used], plan.src, plan.dst, plan.cc, plan.nac, plan.ran, plan.can, plan.call, plan.to);
        printf("  C heard: %s, src %u dst %u  %s -> %s  cc %d nac %03x ran %d can %d; voice frames %d of %d\n", MN[C.last_mode], hc->src, hc->dst, hc->src_call, hc->dst_call, hc->cc, hc->nac, hc->ran, hc->can, rc.n, tb.n);
        /* T3: the modulation ring must never run dry, and a transmission must not run the receivers. Both are
         * conditions on the transmit path itself, not on the decode, so they are checked even when the decode
         * passes - a hole in the modulation can leave the decode intact and still be unlistenable on the air
         * (docs/ONAIR_20261211.md section 6: 12 frames of 110 survived). */
        int ok3 = A.mod_starve == 0 && B.mod_starve == 0, ok4 = A.rx_work == 0;
        if (!ok3) printf("  STARVED: modulation ring empty for %u + %u samples at 24 kHz (holes on the air)\n",
                         A.mod_starve, B.mod_starve);
        if (!ok4) printf("  RX WORK DURING TX: the receivers ran over %u samples while transmitting\n", A.rx_work);
        if (TASK_RXFEED) printf("  during TX: %u receive samples arrived, %u dropped unprocessed, %u given to the receivers\n",
                                A.rx_drop + A.rx_work, A.rx_drop, A.rx_work);
        printf("  %s\n", ok1 && ok2 && ok3 && ok4 ? "PASS" : "FAIL"); fails += !(ok1 && ok2 && ok3 && ok4);
        free(m); free(spk); free(r); free(ta.f); free(rb.f); free(tb.f); free(rc.f);
    }
    printf("%s\n", fails ? "SELFTEST FAILED" : "SELFTEST PASSED");
    return fails ? 1 : 0;
}

/* WIRES-X (docs/WIRESX.md): the air of a node's reply or of a radio's command, sent through the engine's own
 * burst path (E.wx, as the radio's key-up does), for tests/emu/b_wiresx.py to play into the emulated receiver.
 *   linked   CONNECT reply, linked to 00001 PARROT        notlinked  DX reply, not linked
 *   failed   CONNECT reply, status 0 (failed)             dx         a radio's DX command (model 0x20) */
static int wx_reply(uint8_t *m, int kind, char status)
{
    int n = kind == WX_A_DX ? 129 : 91;
    memset(m, ' ', (size_t)n);
    const uint8_t h[5] = { 0x08, 0x5D, (uint8_t)kind, 0x5F, 0x26 }; memcpy(m, h, 5);
    memcpy(m + 5, "45409", 5); memcpy(m + 10, "N0CALL-Y  ", 10); memcpy(m + 20, "N0CALL_WPSD   ", 14);
    m[34] = '1'; m[35] = (uint8_t)status;
    if (status == '3') { memcpy(m + 36, "00001", 5); memcpy(m + 41, "PARROT          ", 16); memcpy(m + 70, "Parrot", 6); }
    memcpy(m + 57, "000", 3);
    m[n - 2] = WX_END; m[n - 1] = wx_sum(m, n - 1);
    return n;
}
/* what = a FILE of consecutive 120-byte air frames (tests/data/wx_*.bin, captured on the hotspot): those frames
 * exactly, sent the way the hotspot sends them - lead_ms of unmodulated carrier, pre preamble frames (0x77, MMDVM's
 * TXDelay pattern: +3 / -3 alternating), then the frames back to back. Without a file: the 350 ms hold of a Frank
 * key-up, then the frames. */
static int wx_air(const char *what, const char *out, int lead_ms, int pre)
{
    static uint8_t m[200], pk[FVW_TX_MAX][FVW_FRAME], c1[20], c2[20], c3[20];
    static struct wx_frm f[FVW_TX_MAX];
    static struct fv_engine E;
    int n, k;
    FILE *fp = fopen(what, "rb");
    if (fp) {
        if (pre < 0 || pre > 2) pre = 0;
        for (int i = 0; i < pre; i++) memset(pk[i], 0x77, FVW_FRAME);
        k = pre + (int)fread(pk[pre], FVW_FRAME, (size_t)(FVW_TX_MAX - pre), fp);
        fclose(fp);
        if (k <= pre) { fprintf(stderr, "wx: no frames in %s\n", what); return 1; }
        fv_init(&E, &CFG_A, 0);
        if (fv_tx_start(&E, DV_MODE_YSF) != DV_MODE_YSF) return 1;
        E.wx = pk[0]; E.wx_n = k;
        long cap = 48000 * 6, len = (long)lead_ms * 48, hold = -1; int16_t *y = calloc((size_t)cap, 2);
        fv_tx_stop(&E);
        while (len + 960 <= cap) {                          /* the hold's silence is dropped: lead_ms replaces it */
            int l = fv_tx(&E, 0, y + len, 960);
            if (hold < 0) { int z = 1; for (int i = 0; i < 960; i++) if (y[len + i]) { z = 0; break; } if (z) continue; hold = len; }
            len += 960;
            if (!l && !fv_tx_active(&E)) break;
        }
        save(out, y, len);
        printf("wx %s: %d frames (+%d preamble) after %d ms of carrier, %.2f s of modulation\n", what, k - pre, pre,
               lead_ms, len / 48000.0);
        return 0;
    }
    if (!strcmp(what, "dx")) { uint8_t q = 0; n = wx_cmd(m, sizeof m, &q, WX_CMD_DX, WX_MODEL_FRANK, 0, 0); }
    else if (!strcmp(what, "linked")) n = wx_reply(m, WX_A_CONN, '3');
    else if (!strcmp(what, "failed")) n = wx_reply(m, WX_A_CONN, '0');
    else if (!strcmp(what, "notlinked")) n = wx_reply(m, WX_A_DX, '2');
    else { fprintf(stderr, "wx: linked | notlinked | failed | dx\n"); return 2; }
    memset(c1, ' ', 20); memcpy(c1 + 10, what[1] == 'x' ? "N0CALL" : "N0CALL-Y", what[1] == 'x' ? 6 : 8);
    memset(c2, ' ', 20); memset(c3, ' ', 20);
    if (what[1] == 'x') for (int i = 0; i < 10; i++) c1[i] = '*';
    k = wx_frames(f, FVW_TX_MAX, m, n, c1, c2, c3, ' ');
    if (k < 0) { fprintf(stderr, "wx: does not fit %d frames\n", FVW_TX_MAX); return 1; }
    for (int i = 0; i < k; i++) fvw_frame(pk[i], f[i].fi, f[i].fn, f[i].ft, f[i].bn, f[i].bt, 0, f[i].d1, f[i].d2);
    fv_init(&E, &CFG_A, 0);
    if (fv_tx_start(&E, DV_MODE_YSF) != DV_MODE_YSF) return 1;
    E.wx = pk[0]; E.wx_n = k;
    long cap = 48000 * 4, len = 0; int16_t *y = calloc((size_t)cap, 2);
    fv_tx_stop(&E);
    while (len + 960 <= cap) { int l = fv_tx(&E, 0, y + len, 960); len += 960; if (!l && !fv_tx_active(&E)) break; }
    save(out, y, len);
    printf("wx %s: %d bytes, %d frames, %.2f s of modulation\n", what, n, k, len / 48000.0);
    return 0;
}

int main(int argc, char **argv)
{
    int a = 1; VOC = fv_voc_neo(); TASK = getenv("FV_TASK") && atoi(getenv("FV_TASK"));
    if (getenv("FV_TASK_LATE") && atoi(getenv("FV_TASK_LATE")) > 0) TASK_LATE = atoi(getenv("FV_TASK_LATE"));
    TASK_RXFEED = getenv("FV_TASK_RXFEED") && atoi(getenv("FV_TASK_RXFEED"));
    if (a + 1 < argc && !strcmp(argv[a], "-v")) { VOC = !strcmp(argv[a + 1], "own") ? fv_voc_own() : fv_voc_neo(); a += 2; }
    if (!VOC) { fprintf(stderr, "vocoder not built in\n"); return 1; }
    if (a < argc && !strcmp(argv[a], "selftest") && a + 1 < argc)
        return selftest(argv[a + 1], a + 2 < argc ? argv[a + 2] : 0, a + 3 < argc ? atof(argv[a + 3]) : 0);
    if (a + 2 < argc && !strcmp(argv[a], "rx")) {
        static struct fv_engine E; struct col c = { 0 }; long n; int16_t *x = load(argv[a + 1], &n), *spk = calloc((size_t)n, 2);
        struct fv_config cfg = CFG_A;                   /* FV_RX_INVERT pins receive polarity (R1, m49) */
        if (getenv("FV_RX_INVERT")) cfg.rx_invert = atoi(getenv("FV_RX_INVERT"));
        fv_init(&E, &cfg, VOC); E.taps = (struct fv_taps){ &c, tap_voice, 0, tap_event };
        E.rx.sink.call_end = host_call_end;
        receive(&E, x, n, spk); save(argv[a + 2], spk, n);
        printf("%d voice frames; last mode %s\n", c.n, MN[E.last_mode]); return 0;
    }
    if (a + 1 < argc && !strcmp(argv[a], "pocsag")) {
#if FV_POCSAG
        static struct fv_engine E; long n; int16_t *x = load(argv[a + 1], &n);
        fv_init(&E, &CFG_A, VOC);
        E.rx.enabled |= DV_RX_POCSAG;                   /* dv_rx_init leaves POCSAG off; this is how to ask for it */
        E.rx.sink.page = host_page;
        receive(&E, x, n, 0);
        const struct dv_counters *c = &E.rx.m[DV_RX_POCSAG_SLOT].cnt;
        printf("pocsag: codewords %u bad %u lost %u stray %u\n", c->accepted, c->rejected, c->lost, E.rx.ps_stray);
        return 0;
#else
        fprintf(stderr, "this build has FV_POCSAG = 0: no POCSAG receiver compiled in\n");
        return 2;
#endif
    }
    if (a + 2 < argc && !strcmp(argv[a], "wx"))
        return wx_air(argv[a + 1], argv[a + 2], a + 3 < argc ? atoi(argv[a + 3]) : 0, a + 4 < argc ? atoi(argv[a + 4]) : 1);
    if (a + 3 < argc && !strcmp(argv[a], "tx")) {
        static struct fv_engine E; int m = mode_of(argv[a + 1]); long n, k; int used;
        if (m < 0) { fprintf(stderr, "mode?\n"); return 1; }
        /* FV_TX_ID: the source id to send (default CFG_A's 3112345) - caller-ID stimuli from other countries
         * for tests/emu/b_cid3c.py, without a second config */
        struct fv_config cfg = CFG_A;
        if (getenv("FV_TX_ID")) cfg.id = (uint32_t)strtoul(getenv("FV_TX_ID"), 0, 10);
        /* FV_TX_CALL: the own call sign YSF and M17 send (default N0CALL) - tests/emu/b_sfx.py tells two calls
         * apart by it */
        if (getenv("FV_TX_CALL")) { memset(cfg.call, 0, sizeof cfg.call); strncpy(cfg.call, getenv("FV_TX_CALL"), sizeof cfg.call - 1); }
        int16_t *x = load(argv[a + 2], &n); fv_init(&E, &cfg, VOC);
        int16_t *y = transmit(&E, m, x, n, &k, &used); save(argv[a + 3], y, k);
        printf("%s: %.2f s of modulation\n", MN[used], k / 48000.0); return 0;
    }
    fprintf(stderr, "usage: fv_host [-v neo|own] rx IN SPK | tx MODE MIC MOD | pocsag IN"
                    " | selftest SPEECH8K.wav [OUTDIR] [NOISE]\n");
    return 2;
}
