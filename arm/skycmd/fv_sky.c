/* fv_sky.c - Sky Command II COMMANDER on the TH-D74, experimental (design notes).
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 *
 * Compiled ONLY when the ARM patch is built with FV_SKYCMD=1 (tools/armbuild.py adds this directory, its hooks.json
 * and -DFV_SKYCMD). A release build never sees this file: its patch.bin stays byte-identical (design notes).
 *
 * The protocol is src/fv_sky.h (host-tested, tests/sky_test.c + tests/test_skycmd.py). This file only connects it:
 *
 *   SEND     as KISS does outside a running data transmission: ask the TX manager (0xC007E7B4). Its grant runs the
 *            beacon's action (0xC010B3DC: TX parameters, the "pending TX" flag), which in APRS mode builds the APRS
 *            frame at 0xC010B416 (bl 0xC010CE44). A bl hook there writes OUR frame into the TX ring instead
 *            (0xC010B2FC) when one is pending, so the whole stock key-up follows (type 1 0x07, TX start 0xC00C5610,
 *            unkey on 0x91 [00]). Posting 0x0A02 (0xC0022664) alone keys up without modulating: run 1, T1.
 *            Band: the APRS data band (Menu 506), chosen by the TX manager itself.
 *   RECEIVE  a bl hook at 0xC010B55E (the call to 0xC00C8A10 that picks APRS vs KISS after the RX ring copy):
 *            r4 = the frame (0xC232254C), r5 = its length, in the mailbox-0xE task. Every frame is offered to the
 *            Commander; the stock path continues unchanged (the call's result is passed through).
 *   CLOCK    fv_sky_tick from H4 (task 0xF, every 5 ms, arm/patch/fv_badge.c, under #ifdef FV_SKYCMD).
 *   KEYS     K1: bl hooks at all six calls of the UI task's key dispatcher 0xC004E780(key, kind): 0xC004E01E (kind 0,
 *            the press), 0xC004E054 / 0xC004E08A (kind 1, the release, where most stock digit functions run: gdb, [0]
 *            -> fn 0x4B after kind 1), and 0xC004E1FC / 0xC004E204 / 0xC004E26C (the 0xC004E1C4 message path and the
 *            long-press timer). The main screen's keys arrive through 0xC004E01E/054 [P gdb 2026-12-25].
 *            While the Commander is on AND the main screen is up (descriptor index [0xC235DF98] = 0 AND screen id
 *            [0xC235DB20] = 0: the descriptor alone is 0 in the menu grid too, S5 run 22p), the 18 Commander keys never reach the stock tables; [F], [MENU], [MONI] and every key of
 *            another screen (the F list, the menus) go to the stock code as before - as on the D72, where [F]
 *            opens the radio's own F menu. The action runs on kind 0; kinds 1 and 2 of a Commander key are eaten.
 *   CONTROL  menus are not built yet: `FK X` over CAT starts and stops it (arm/patch/fv_cat.c, under #ifdef FV_SKYCMD).
 *            FK XS<my>,<trp>   start the Commander with these calls (refused: NOCALL, equal calls)
 *            FK XK<k>[,<hz>]   a Commander key, FVS_K_* (0 = SYNC ... 15 = ENTER with the frequency in Hz)
 *            FK XO             off
 *            FK X?             -> FK X<state:1><hz:11><mode:1><vfo:1><rit><xit><split><relay><tx:4><rx:4><used:4><refused:4>
 *                                      <txreal:1><txms:4> (Q5: the last transmission, ring write to TX end, ms)
 *                                      <busy:4> (Q6: request slots skipped because the channel was busy)
 *                                      <keys:4> (K1: keypad presses the Commander took)
 *                                      <db:1><pkt:1><rec+10:2><rec+11:2><quiet:4> (R1: the data band's tone bytes)
 *                                      <dials:4> (K1b: knob reports the Commander took)
 *                                      <stale:4><pend:1> (S7b: pending retries dropped by an answer; sky_pend now)
 *                                      <bigs:4> (S4b: band A big-digit draws that showed the HF frequency)
 *                                      <bposts:4> (S4b: band A redraws Frank posted)
 *   SCREEN   the stock pop-up (fv_once.msg + kw_popup(3), as WIRES-X does): "SKY 14.195.00 USB" whenever the rig's
 *            frequency, mode or the Commander's state changes.
 *
 * The two tasks share `sky`; each touches it with IRQs masked (the work is a few hundred instructions).
 */
#include "fv_kw.h"
#include "../../src/fv_sky.h"
#include "../../src/fv_skycfg.h"

int  kw_tnc_request(void *ctx);                             /* 0xC007E7B4, fv_sky_stock.S */
int  kw_tnc_ringw(const void *frame, int len);              /* 0xC010B2FC */
int  kw_tnc_dcd(void);                                      /* 0xC007E85C: 0 clear, 0x7F busy (KISS's check)  */
int  kw_tnc_persist(void);                                  /* 0xC007E882: 0 go, 0x7F wait (KISS's draw)      */
int  orig_sky_bcn(int a0, int a1, int a2, int a3);          /* 0xC010CE44 the APRS frame builder */
int  orig_sky_rx(int a0, int a1, int a2, int a3);
void orig_sky_key0(int key, int kind);                      /* 0xC004E780: the key dispatcher (key no., kind)  */
void orig_sky_dial(int code, int n);                        /* 0xC004E8C2: the dial dispatcher (0 up/0x4F down, n) */
void orig_sky_freq(void *obj, const void *layout);          /* 0xC00744DC: the text-object renderer (S4b, D74)   */

#define FV_SKY_TICK_MS   5u
#define FV_SKY_TXDELAY   300u          /* ms, stock Menu 507 default 200 ms + key-up; an estimate of the air time  */
/* Q5: the data transmission's real end. 0xC235DD38 is the TNC's TX state byte, the one KISS's "transmission running"
 * check reads (0xC007B944: state 2 or 3 = running; that function also writes [+11], so we read the byte instead).
 * After our frame is in the TX ring the clock watches it: running, then not = the frame is out, and the 5 s answer
 * timer starts there (the D72 starts it at the TNC's end-of-TX report, 0xD1BFC). The estimate is only the fallback
 * when the state is never seen running within FV_SKY_TXEND_MAX ms of the ring write. */
#define FV_SKY_TXSTATE   ((volatile const uint8_t *)0xC235DD38u)
/* S10: the TNC state byte (m54; arm/patch/fv_cwline.c reads the same byte): 4 APRS 1200, 5 9600, 6/7 KISS, else off */
#define FV_SKY_TNC       ((volatile const uint8_t *)0xC235DB44u)
#define FV_SKY_TNC_TICKS 200u                       /* 1 s of the same reading before the Commander acts on it     */
#define FV_SKY_TXEND_MAX 8000u

static struct fvs_cmdr sky;
static uint8_t sky_on, sky_shown_state = 0xFF, sky_shown_mode = 0xFF;
static uint32_t sky_ms, sky_shown_hz = 0xFFFFFFFFu;
static uint8_t sky_txf[FVS_FRAME_MAX];
static volatile uint8_t sky_pend;               /* sky_txf waits for the TX manager's grant                       */
static volatile unsigned sky_pendlen;
static uint8_t sky_ctx[16];                     /* the request's context (0xC002859A writes ctx+4)                */
static uint32_t sky_req_ms;
static char sky_pp[30];
/* counters, for tests/emu/b_skycmd.py (read through FK X?) */
static uint32_t sky_tx, sky_rx, sky_used, sky_txfail, sky_busy, sky_stale;
static uint8_t sky_tnc_seen, sky_tnc_n;               /* S10: the TNC cause being debounced, its ticks     */
static uint32_t sky_refrun, sky_inh;                  /* S2c: refusals in a row; TX-inhibit stops        */
static volatile uint8_t sky_txw;                /* our frame is in the TX ring; its end not seen yet              */
static uint8_t sky_txbusy;                      /* the TX state was seen running since the ring write             */
static uint32_t sky_txw_ms, sky_txms;           /* when the ring write was seen; the last measured TX (ms)       */
static uint8_t sky_txreal;                      /* 1 = sky_txms is a real end, 0 = the fallback                   */
static uint16_t sky_estlen;                     /* the frame's estimate, for the fallback                         */

/* ------------------------------------------------------------------------------------------------ R1: the tone */
/* R1 (design notes, b_skytone T1): a packet key-up carries the data band's CTCSS, so with the tone on every
 * command frame would key the HF rig. The working record of the data band (KW_WORK, chrec 2.6/2.9: +10 bits 7..4 =
 * Tone / CTCSS / DCS / Cross, +11 = the Tone index into the 50-entry table, 88.5 Hz = 8) is what a key-up reads.
 * At start the Commander saves +10/+11 and sets Tone on with the Sky tone, CTCSS/DCS/Cross off, so a voice PTT
 * carries the Sky tone. From the TX request of a command frame to the end of that transmission, the four flag bits
 * are cleared (no tone on a packet); then the voice setting comes back. At exit the user's bytes are restored. The
 * working record only: kw_vfo_save is never called, so nothing of this reaches the store. */
#define SKY_REC_TFLAGS 10
#define SKY_REC_TONE   11
#define SKY_TONE_BITS  0xF0u
#define SKY_DATABAND   0x120Bu                  /* Menu 506 Data Band: 0 A, 1 B, 2 TX A / RX B, 3 TX B / RX A [I]  */
static uint8_t sky_db, sky_tone_idx = 8, sky_u10, sky_u11, sky_tsaved;
static uint8_t sky_r1 = 1;                      /* 0: R1 off (FK XS ...,99: the A/B diagnostic of run 10)          */
static uint8_t sky_pkt;                         /* 1 = the tone is off for a command frame                         */
static uint32_t sky_pkts_quiet;                 /* frames whose key-up had the flags cleared (FK X?)               */

static void sky_tone_voice(void)
{
    if (!sky_r1) return;
    volatile uint8_t *w = KW_WORK(sky_db);
    w[SKY_REC_TONE] = sky_tone_idx;
    w[SKY_REC_TFLAGS] = (uint8_t)((w[SKY_REC_TFLAGS] & ~SKY_TONE_BITS) | 0x80u);
    sky_pkt = 0;
}
static void sky_tone_packet(void)
{
    if (!sky_r1) return;
    volatile uint8_t *w = KW_WORK(sky_db);
    w[SKY_REC_TFLAGS] = (uint8_t)(w[SKY_REC_TFLAGS] & ~SKY_TONE_BITS);
    if (!sky_pkt) sky_pkts_quiet++;
    sky_pkt = 1;
}
static void sky_tone_start(void)
{
    if (!sky_r1) return;
    /* the settings image in RAM (as fv_settings_load reads it): kw_set_read from the CAT task with IRQs masked
     * reset the radio (run 9) */
    uint8_t v = *(volatile const uint8_t *)(FVP_SET_RAM + SKY_DATABAND);
    sky_db = (uint8_t)(v == 1 || v == 3);
    volatile uint8_t *w = KW_WORK(sky_db);
    sky_u10 = w[SKY_REC_TFLAGS]; sky_u11 = w[SKY_REC_TONE]; sky_tsaved = 1;
    sky_tone_voice();
}
static void sky_tone_stop(void)
{
    if (!sky_tsaved) return;
    volatile uint8_t *w = KW_WORK(sky_db);
    w[SKY_REC_TFLAGS] = sky_u10; w[SKY_REC_TONE] = sky_u11;
    sky_tsaved = 0; sky_pkt = 0;
}
int fv_sky_active(void) { return sky_on; }

/* K1c: hook on the stock TX-refused path's kw_popup(3) (0xC002625C, the only stock request of pop-up 3, "TX
 * Inhibit!"): a real inhibit is never covered by the Commander's redrawn text (fv_popup3, arm/patch/fv_gate.c).
 * S2b: this path is reason 2 of TX-result message 0x21020704 (handler 0xC00261AE), posted by 0xC0023980 for
 * tx_check code 2 = Menu 110 TX Inhibit On (0xC0023BB8, store 0x1001) OR a Frank gate refusal (fv_tx_gate_c
 * returns 1 with its own text in fv_once.msg). Callers: the PTT path (0xC008D09C) and a data sender
 * (0xC0019928). Only the Commander's own pending text is dropped; Frank's refusal text must still show (the first
 * K1c fix cleared any text, so a Frank refusal drew "TX Inhibit!" in every FV_SKYCMD build). The Commander's own
 * request (kw_tnc_request, 0xC007E7B4) never comes here: a refusal there returns 0 silently. */
void fv_pp3_stock(void);
static uint32_t sky_inhibit;
void fv_sky_inhibit(int idx)
{
    fv_pp3_stock();
    if (fv_once.msg == sky_pp) fv_once.msg = 0;
    sky_inhibit++;
    kw_popup(idx);
}

/* ------------------------------------------------------------------------------------------------ S2: the menus */
/* Menus 657-659 (arm/patch/fv_menu.c, src/fv_skycfg.h). Own call: Menu 500 APRS My Callsign, store 0x1200
 * (written as write(0x1200, 6, ...) for "N0CALL"; up to 9 characters with the SSID [I]), read from the settings
 * image in RAM. Start/stop run in the UI task (the menu) or the CAT task (FK X); IRQs are masked around them. */
#define SKY_MYCALL 0x1200u
static uint8_t sky_boot;
static uint16_t sky_boot_ticks;
static int sky_start(const char *my, const char *trp, unsigned tone)
{
    unsigned s = fv_irq_off();
    if (sky_on) sky_tone_stop();
    sky_r1 = (uint8_t)(tone < FVS_NTONES);
    sky_tone_idx = (uint8_t)(tone < FVS_NTONES ? tone : FVS_TONE_DEF);
    sky_on = (uint8_t)fvs_cmdr_init(&sky, my, trp);
    if (sky_on) sky_tone_start();
    sky_shown_state = 0xFF;
    sky_refrun = 0;
    sky_tnc_seen = 0; sky_tnc_n = 0;
    fv_irq_restore(s);
    return sky_on;
}
static void sky_stop(void)
{
    unsigned s = fv_irq_off();
    sky_tone_stop();
    sky_on = 0;
    sky.state = FVS_OFF;
    fv_irq_restore(s);
}
static void sky_mycall(char *out)
{
    volatile const uint8_t *r = (volatile const uint8_t *)(FVP_SET_RAM + SKY_MYCALL);
    int i = 0;
    for (; i < 9; i++) { uint8_t c = r[i]; if (c <= ' ' || c > 0x7E) break; out[i] = (char)c; }
    out[i] = 0;
}
static void sky_cfg(uint8_t *e)
{
    volatile const uint8_t *r = (volatile const uint8_t *)(FVP_SET_RAM + FVP_EXT_OFF);
    for (int i = 0; i < FVP_EXT_LEN; i++) e[i] = r[i];
    if (!fvp_ext_ok(e)) for (int i = 0; i < FVP_EXT_LEN; i++) e[i] = 0xFF;   /* a bad block: Sky reads Off   */
}
int fv_sky_menu_start(void)
{
    uint8_t e[FVP_EXT_LEN];
    char my[10], trp[10];
    sky_cfg(e);
    sky_mycall(my);
    fvs_cfg_trp(e, trp);
    return sky_start(my, trp, (unsigned)fvs_cfg_tone(e));
}
void fv_sky_menu_stop(void) { sky_stop(); }
void fv_sky_menu_tone(int t)
{
    unsigned s = fv_irq_off();
    sky_tone_idx = (uint8_t)(t >= 0 && t < FVS_NTONES ? t : FVS_TONE_DEF);
    if (sky_on && !sky_pkt) sky_tone_voice();
    fv_irq_restore(s);
}

/* ------------------------------------------------------------------------------------------------ receive */
/* S7b (run 23d72): a slow Transporter's answer can arrive while the Commander's RETRY of the same
 * command waits for a clear channel (sky_pend 1: the answer itself held the channel busy). The answer moved the
 * Commander on (PS1 -> AI0;ID;IF;FT; queued) but the stale retry still went out first (a third PS; on the air,
 * after the D72's PS1). Drop a not-yet-granted frame when the received answer advanced the wait state: in a wait
 * state the pending frame is the answered command (or its retry), and what the answer queued goes next. A granted
 * request (sky_pend 2) is not touched: the TX manager owns it. Called with interrupts off. */
static void sky_rx_used(const uint8_t *f, unsigned len)
{
    uint8_t before = sky.state;
    if (!fvs_cmdr_rx(&sky, f, len)) return;
    sky_used++;
    if (sky_pend == 1 && sky.state != before &&
        (before == FVS_WAIT_PS || before == FVS_WAIT_SYNC || before == FVS_WAIT_ANS)) {
        sky_pend = 0;
        sky_stale++;
    }
}

__attribute__((used)) int fv_sky_rx_c(const uint8_t *f, unsigned len, int a0, int a1)
{
    int r = orig_sky_rx(a0, a1, 0, 0);
    if (!sky_on || len < 16 || len > 512) return r;
    unsigned s = fv_irq_off();
    sky_rx++;
    sky_rx_used(f, len);
    fv_irq_restore(s);
    return r;
}
/* hook: bl 0xC00C8A10 at 0xC010B55E; r4 = frame, r5 = length (static RE). r0/r1 pass through to the stock call. */
__attribute__((naked)) void fv_sky_rx_hook(void)
{
    __asm__ volatile("push {r4, lr}\n\tmov r2, r0\n\tmov r3, r1\n\tmov r0, r4\n\tmov r1, r5\n\t"
                     "bl fv_sky_rx_c\n\tpop {r4, pc}\n");
}

/* hook: bl 0xC010CE44 at 0xC010B416, the granted data transmission's APRS frame builder (mailbox-0xE task). */
__attribute__((used)) int fv_sky_bcn(int a0, int a1, int a2, int a3)
{
    if (sky_pend) {
        unsigned s = fv_irq_off();
        unsigned n = sky_pendlen;
        sky_pend = 0;
        fv_irq_restore(s);
        if (kw_tnc_ringw(sky_txf, (int)n) == 0) { sky_tx++; sky_txw = 1; } else sky_txfail++;
        return 0;                                   /* the result is not used at the site (r0 reloaded)           */
    }
    return orig_sky_bcn(a0, a1, a2, a3);
}

/* ------------------------------------------------------------------------------------------------ keys (K1, UI task) */
/* Firmware key numbers (matrix table 0xC004AF1C, TH-D74 journey chapter 9): MODE 0, MENU 1, A/B 2, F 3, MONI 4, up 5,
 * down 6, left 7, right 8, ENT 9, digit n 0x0A + n, [*MHz] 0x14, [#PF2] 0x15. The D72's legends on the digits; the
 * D72's own keys where the D74 has the same one; the scroll key stands in for the dial (no encoder in the emulator). */
#define KW_KEYDESC ((volatile const uint8_t *)0xC235DF98u)   /* key-table descriptor index; 0 on the main screen  */
/* ...AND in the menu grid: b_skymenu --probe (run 22p) read 0 there after MENU, MENU 6 5 6 fed three digits to the
 * Commander and Menu 657 could not switch it off (runs 21 SM6/SM8). The screen id (KW_SCREEN, 0 = main screen, the
 * menu grid 1; the picker's own test, fv_picker.c) is what tells them apart. Both must read 0. */
#define SKY_MAIN() (*KW_KEYDESC == 0 && *KW_SCREEN == 0)
#define SKY_NONE   0xFE                                     /* a Commander key with no action (eaten)            */
#define SKY_ENT    0xFD
static const uint8_t sky_keymap[0x16] __attribute__((aligned(4))) = {   /* aligned: at an odd address its bytes ff 09 ff ff read as a local-RAM word to armbuild */
    /* MODE */ SKY_NONE, /* MENU */ 0xFF, /* A/B */ FVS_K_AB, /* F */ 0xFF, /* MONI */ 0xFF,
    /* up */ FVS_K_UP, /* down */ FVS_K_DOWN, /* left */ FVS_K_DIAL_DN, /* right */ FVS_K_DIAL_UP, /* ENT */ SKY_ENT,
    /* 0-9 */ FVS_K_SYNC, FVS_K_PWR, FVS_K_RX, FVS_K_MODE, FVS_K_RIT, FVS_K_XIT, FVS_K_CLR, FVS_K_SPLIT, FVS_K_MV, SKY_NONE,
    /* MHz */ FVS_K_FAST, /* PF2 */ FVS_K_VFO };
static uint8_t sky_ent, sky_entn;                           /* [ENT] digits [ENT]: entering?, digits so far       */
static uint32_t sky_entv;
static uint32_t sky_keys;                                   /* Commander keys taken (FK X?)                       */
static uint32_t sky_dials;                                  /* K1b: knob reports taken                             */
static volatile uint8_t sky_reshow;

__attribute__((used)) void fv_sky_key(int key, int kind)
{
    unsigned k = (unsigned)key, f = k < sizeof sky_keymap ? sky_keymap[k] : 0xFF;
    if (!sky_on || !SKY_MAIN() || f == 0xFF) { orig_sky_key0(key, kind); return; }
    if (kind != 0) return;                                  /* hold / long press of a Commander key: eaten       */
    unsigned s = fv_irq_off();
    sky_keys++;
    if (f == SKY_ENT) {
        if (!sky_ent) { sky_ent = 1; sky_entn = 0; sky_entv = 0; }
        else {
            uint32_t v = sky_entv;
            if (sky.rig.vfo != 2) for (unsigned i = sky_entn; i < 8u; i++) v *= 10u;   /* first digit = 10 MHz     */
            sky_ent = 0;
            if (sky_entn) fvs_cmdr_key(&sky, FVS_K_ENTER, v);
        }
    } else if (sky_ent && k >= 0x0A && k <= 0x13) {
        if (sky_entn < (sky.rig.vfo == 2 ? 2u : 7u)) { sky_entv = sky_entv * 10u + (k - 0x0A); sky_entn++; }
    } else if (f != SKY_NONE) {
        sky_ent = 0;
        fvs_cmdr_key(&sky, f, 0);
    }
    sky_reshow = 1;
    fv_irq_restore(s);
}

/* K1b: the tuning knob. The encoder is not a matrix key: its A/B pins (logical pins 0x26/0x25) count detents into
 * [0xC235E304] around 0x80 (0xC00319C0); a periodic poll (0xC0031A4A) posts message 0x01602202 with +0xC = 1 up /
 * 0 down and +0xD = the count, and the UI task's handler 0xC004E214 calls 0xC004E8C2(0 up / 0x4F down, count), which
 * runs the current screen's dial function. The CAT commands UP / DW [nnn] post the same message (0xC0031942), so the
 * emulator, which has no encoder model, drives this very path. Hook: the bl at 0xC004E226. While the Commander runs
 * on the main screen the report becomes ONE Commander dial command (src/fv_sky.h fvs_cmdr_dial); anywhere else, and
 * whenever it is off, the stock dial runs. */
__attribute__((used)) void fv_sky_dial(int code, int n)
{
    if (!sky_on || !SKY_MAIN()) { orig_sky_dial(code, n); return; }
    unsigned s = fv_irq_off();
    sky_keys++;
    sky_dials++;
    sky_ent = 0;
    fvs_cmdr_dial(&sky, code == 0, (unsigned)n & 0xFFu);
    sky_reshow = 1;
    fv_irq_restore(s);
}

/* ------------------------------------------------------------------------------------------------ screen */
static void sky_show(void)
{
    char *p = sky_pp;
    const char *t;
    *p++ = 'S'; *p++ = 'K'; *p++ = 'Y'; *p++ = ' ';
    switch (sky.state) {
    case FVS_PROMPT:     t = "Push [0] to start"; break;
    case FVS_WAIT_PS:    t = "HF check..."; break;
    case FVS_WAIT_SYNC:  t = "sync..."; break;
    case FVS_RIG_OFF:    t = "HF off: [1] on"; break;
    case FVS_PSOFF_WAIT: t = "HF power..."; break;
    case FVS_LOST:       t = "no answer [0]"; break;
    case FVS_TX_INH:     t = "TX inhibit [0]"; break;
    case FVS_NO_APRS:    t = sky.tnc == FVS_TNC_KISS ? "KISS on: F+LIST" :          /* S10 */
                             sky.tnc == FVS_TNC_9600 ? "APRS 9600: 1200" : "APRS off: F+LIST"; break;
    default:             t = 0; break;
    }
    if (sky_ent) {
        *p++ = 'E'; *p++ = 'N'; *p++ = 'T'; *p++ = ' ';
        uint32_t v = sky_entv; char d[8]; unsigned n = sky_entn;
        for (unsigned i = n; i > 0; i--) { d[i - 1] = (char)('0' + v % 10u); v /= 10u; }
        for (unsigned i = 0; i < (sky.rig.vfo == 2 ? 2u : 7u); i++) {
            if (sky.rig.vfo != 2 && i == 2) *p++ = '.';
            *p++ = i < n ? d[i] : '-';
        }
    } else if (t) {
        while (*t && p < sky_pp + sizeof sky_pp - 1) *p++ = *t++;
    } else {
        char fq[12];
        fvs_fmt_freq(sky.rig.hz, fq);
        for (t = fq; *t; ) *p++ = *t++;
        *p++ = ' ';
        for (t = fvs_mode_name(sky.rig.mode); *t; ) *p++ = *t++;
        if (sky.rig.vfo == 1) { *p++ = ' '; *p++ = 'B'; }
        if (sky.rig.split) { *p++ = ' '; *p++ = 'S'; *p++ = 'P'; }
        if (sky.rig.rit || sky.rig.xit) { *p++ = ' '; *p++ = sky.rig.rit ? 'R' : 'X'; }
    }
    *p = 0;
    fv_once.msg = sky_pp;
    kw_popup(3);
}

/* S4: the persistent line for band A's TNC strip (arm/patch/fv_cwline.c, FV_SKYCMD). 0 = the Commander is off. */
int fv_sky_line(char *out)
{
    unsigned s = fv_irq_off();
    unsigned n = sky_on ? fvs_line(&sky, sky_ent, out) : 0;
    fv_irq_restore(s);
    if (!n) out[0] = 0;
    return (int)n;
}

/* S4b: band A's BIG frequency digits (design notes). Their only drawer is the text-object renderer
 * 0xC00744DC(obj, layout), called from the bl at 0xC00733D0 (hooked here); band A's object draws with layout record
 * 0xC013C904 (x 4, y 44) and its string pointer at obj+0x14 ("144.005"). While the Commander has the rig, that
 * pointer is swapped to the HF frequency for this one call and put back: the stock renderer draws it in its own font,
 * size and colours (both Menu 906 colours), and nothing of band A's own state changes. */
static uint32_t sky_bigs;                                   /* big-digit draws swapped (FK X?)                    */
#define SKY_BIG_LAYOUT 0xC013C904u
#define SKY_BIG_STR    0x14u
static char sky_big[FVS_BIG_CHARS + 1];
/* The redraw. obj is NOT a screen record: it sits inside the display-task message 0x6000F1 that carries it
 * (dispatcher 0xC007039C, table 0xC014FE7C: id 0x6000F1 -> 0xC00732E0(msg), obj = msg + 0xC), built and sent by
 * 0xC0038264(desc) -> 0xC003965A(msg, 0x28) from ~50 stock callers. Band A's digits are redrawn only when the stock
 * code posts that message (at our key-up/unkey: run 28a, one command late), so the hook keeps a copy of band A's last
 * message and the tick sends it again (own task id as the sender, as 0xC0038264 writes it) when Frank's text no
 * longer matches what was drawn; the renderer then swaps the string as for any stock draw. On stop, one more send
 * puts the stock digits back (the copy's string pointer is the stock buffer). */
#define SKY_BIG_MSG    0x28u                                /* 0xC0038264's message length; obj = msg + 0xC       */
#define SKY_BIG_OBJ    0x0Cu
static uint8_t sky_bigmsg[SKY_BIG_MSG] __attribute__((aligned(4)));
static uint8_t sky_bigmsg_ok;                               /* a band A message has been seen                     */
static char sky_bigdrawn[FVS_BIG_CHARS + 1];                /* what band A's digits show ("" = stock digits)      */
static char sky_bigsent[FVS_BIG_CHARS + 1];                 /* what the last own post asked for                   */
static uint32_t sky_bigpost_ms;
static uint32_t sky_bigposts;                               /* own redraw posts (FK X?)                           */
int  kw_tid(void);
void kw_disp_send(void *msg, unsigned len);
__attribute__((used)) void fv_sky_freq(void *obj, const void *layout)
{
    if ((uint32_t)layout == SKY_BIG_LAYOUT) {
        const uint8_t *m = (const uint8_t *)obj - SKY_BIG_OBJ;
        unsigned s = fv_irq_off();
        for (unsigned i = 0; i < SKY_BIG_MSG; i++) sky_bigmsg[i] = m[i];
        sky_bigmsg_ok = 1;
        unsigned n = (sky_on && SKY_MAIN()) ? fvs_bigfreq(&sky, sky_big) : 0;
        fv_irq_restore(s);
        if (n) {
            char **sp = (char **)((uint8_t *)obj + SKY_BIG_STR);
            char *keep = *sp;
            *sp = sky_big;
            orig_sky_freq(obj, layout);
            *sp = keep;
            for (unsigned i = 0; i <= n; i++) sky_bigdrawn[i] = sky_big[i];
            sky_bigs++;
            return;
        }
        sky_bigdrawn[0] = 0;
    }
    orig_sky_freq(obj, layout);
}
static int sky_streq(const char *a, const char *b)
{
    while (*a && *a == *b) { a++; b++; }
    return *a == *b;
}
/* Task 0xF: one post per disagreement, again after 2 s if the screen still disagrees (a post lost to a hidden screen) */
static void sky_big_tick(void)
{
    char want[FVS_BIG_CHARS + 1];
    unsigned s = fv_irq_off();
    unsigned n = (sky_on && sky_bigmsg_ok) ? fvs_bigfreq(&sky, want) : 0;
    if (!n) want[0] = 0;
    int differ = sky_bigmsg_ok && SKY_MAIN() && !sky_streq(want, sky_bigdrawn) &&
                 (!sky_streq(want, sky_bigsent) || sky_ms - sky_bigpost_ms >= 2000u);
    uint8_t msg[SKY_BIG_MSG] __attribute__((aligned(4)));
    if (differ) for (unsigned i = 0; i < SKY_BIG_MSG; i++) msg[i] = sky_bigmsg[i];
    fv_irq_restore(s);
    if (!differ) return;
    for (unsigned i = 0; i <= FVS_BIG_CHARS; i++) { sky_bigsent[i] = want[i]; if (!want[i]) break; }
    sky_bigpost_ms = sky_ms;
    *(uint16_t *)msg = (uint16_t)kw_tid();
    kw_disp_send(msg, SKY_BIG_MSG);
    sky_bigposts++;
}

/* ------------------------------------------------------------------------------------------------ clock (task 0xF) */
void fv_sky_tick(void)
{
    /* Menu 657 stored as Commander: resume 3 s after the start (the settings image is loaded by then) */
    if (!sky_boot && ++sky_boot_ticks >= 600u) {
        uint8_t e[FVP_EXT_LEN];
        sky_boot = 1;
        sky_cfg(e);
        if (fvs_cfg_mode(e) == FVS_MODE_CMDR) fv_sky_menu_start();
    }
    sky_big_tick();                                    /* S4b: also after a stop, to put the stock digits back */
    if (!sky_on) return;
    sky_ms += FV_SKY_TICK_MS;
    unsigned s = fv_irq_off();
    {   /* S10: APRS 1200 must be on; not while one of our frames is granted or on the air */
        uint8_t cause = fvs_tnc_cause(*FV_SKY_TNC);
        if (cause != sky_tnc_seen || sky_pend == 2 || sky_txw) { sky_tnc_seen = cause; sky_tnc_n = 0; }
        else if (sky_tnc_n < FV_SKY_TNC_TICKS) sky_tnc_n++;
        if (sky_tnc_n >= FV_SKY_TNC_TICKS && fvs_cmdr_tnc(&sky, cause) && cause != FVS_TNC_OK) {
            if (sky_pend == 1) { sky_pend = 0; sky_tone_voice(); }
        }
    }
    fvs_cmdr_tick(&sky, sky_ms);
    unsigned n = sky_pend ? 0 : fvs_cmdr_frame(&sky, sky_txf);
    if (n) { sky_pendlen = n; sky_pend = 1; sky_req_ms = sky_ms - 1000u; }
    int show = sky_reshow || sky.state != sky_shown_state || (sky.state == FVS_READY &&
               (sky.rig.hz != sky_shown_hz || sky.rig.mode != sky_shown_mode));
    if (show) { sky_reshow = 0; sky_shown_state = sky.state; sky_shown_hz = sky.rig.hz; sky_shown_mode = sky.rig.mode; }
    if (n) sky_estlen = (uint16_t)(FV_SKY_TXDELAY + (n + 4u) * 8u * 1000u / 1200u);
    if (sky_txw == 1) { sky_txw = 2; sky_txw_ms = sky_ms; sky_txbusy = 0; }   /* the bcn hook wrote the ring     */
    if (sky_txw == 2) {
        uint8_t st = *FV_SKY_TXSTATE;
        if (st == 2 || st == 3) sky_txbusy = 1;
        else if (sky_txbusy || sky_ms - sky_txw_ms >= FV_SKY_TXEND_MAX) {
            sky_txreal = sky_txbusy;
            sky_txms = sky_ms - sky_txw_ms;
            fvs_cmdr_sent(&sky, sky_txbusy ? sky_ms : sky_txw_ms + sky_estlen);
            sky_txw = 0;
            if (sky_pend != 2) sky_tone_voice();        /* R1: the frame is out; PTT carries the Sky tone again   */
        }
    }
    fv_irq_restore(s);
    /* Q6: the TX request alone keys up on a busy channel (b_skytone T3: band A at S9, keyed 0.07 s after the ask).
     * So ask as KISS does (0xC007E4EC): carrier check, then the persistence draw, then the request; a busy channel
     * or a lost draw tries again on the next 100 ms slot. */
    /* K1c: a refused request draws the stock "TX Inhibit!" pop-up (run 3, after [3]). Never ask while a data
     * transmission is still running (the TX state byte, Q5), and after a refusal wait 1 s before asking again. */
    if (sky_pend == 1 && (int32_t)(sky_ms - sky_req_ms) >= 100) {
        uint8_t st = *FV_SKY_TXSTATE;
        sky_req_ms = sky_ms;
        if (st == 2 || st == 3) sky_busy++;
        else if (kw_tnc_dcd() != 0) sky_busy++;
        else if (kw_tnc_persist() == 0) {
            sky_tone_packet();                          /* R1: before the request, so its key-up has no tone      */
            if (kw_tnc_request(sky_ctx) == 1) { sky_pend = 2; sky_refrun = 0; }
            else {
                sky_txfail++; sky_req_ms = sky_ms + 900u; sky_tone_voice();
                /* S2c: Menu 110 TX Inhibit On refuses here SILENTLY (b_skyrefuse run 26 F3: no pop-up, the bar
                 * stayed "HF check..." for ever). After FVS_REFUSE_MAX in a row stop asking and say so. */
                if (++sky_refrun >= FVS_REFUSE_MAX) {
                    unsigned s2 = fv_irq_off();
                    fvs_cmdr_inhibited(&sky);
                    sky_pend = 0; sky_refrun = 0; sky_inh++;
                    fv_irq_restore(s2);
                    sky_reshow = 1;          /* drawn on the next tick */
                }
            }
        }
    }
    if (show) sky_show();
}

/* ------------------------------------------------------------------------------------------------ FK X (CAT task) */
static void put_hex(char **pp, uint32_t v, int digits)
{
    for (int i = digits - 1; i >= 0; i--) { unsigned d = (v >> (4 * i)) & 15u; *(*pp)++ = (char)(d < 10 ? '0' + d : 'A' + d - 10); }
}

/* cmd = "FK X..." + CR, len counts the CR */
void fv_sky_cat(const volatile uint8_t *cmd, int len)
{
    char buf[96], *p = buf;                         /* the FK X? answer is 79 bytes (S2c)     */
    char a[12], b[12];
    int n = len - 1, op = n > 4 ? cmd[4] : '?';
    *p++ = 'X';
    unsigned s = fv_irq_off();
    if (op == 'S') {                                /* FK XS<my>,<trp> */
        int i = 5, k = 0;
        for (; i < n && cmd[i] != ',' && k < 11; i++) a[k++] = (char)cmd[i];
        a[k] = 0; k = 0;
        for (i++; i < n && cmd[i] != ',' && k < 11; i++) b[k++] = (char)cmd[i];
        b[k] = 0;
        unsigned t = FVS_TONE_DEF;                  /* FK XS<my>,<trp>[,<tone index 0-49>]: default 88.5 Hz        */
        if (i < n && cmd[i] == ',') for (t = 0, i++; i < n && cmd[i] >= '0' && cmd[i] <= '9'; i++) t = t * 10u + (cmd[i] - '0');
        /* Night S3: the CAT dispatcher calls this handler a second time from a message copy of an EARLIER line
         * (gdb: fv_cat_fk entered from 0xC232E22C and again from 0xC2348xxx), and in b_skycmd run 16 a stale
         * `FK XS` re-ran while the Commander was synced and put it back to its prompt. A start with the calls and
         * tone it already runs with is therefore a no-op. */
        if (sky_on && fvs_call_eq(a, sky.my) && fvs_call_eq(b, sky.trp)
            && (t < FVS_NTONES ? t : FVS_TONE_DEF) == sky_tone_idx && (uint8_t)(t < FVS_NTONES) == sky_r1)
            *p++ = '1';
        else
            *p++ = sky_start(a, b, t) ? '1' : '0';  /* masks IRQs itself; nested masking restores the outer state */
    } else if (op == 'K' && sky_on) {               /* FK XK<k>[,<hz>] */
        unsigned k = 0, i = 5; uint32_t hz = 0;
        for (; i < (unsigned)n && cmd[i] >= '0' && cmd[i] <= '9'; i++) k = k * 10u + (cmd[i] - '0');
        if (i < (unsigned)n && cmd[i] == ',') for (i++; i < (unsigned)n && cmd[i] >= '0' && cmd[i] <= '9'; i++)
            hz = hz * 10u + (uint32_t)(cmd[i] - '0');
        *p++ = fvs_cmdr_key(&sky, k, hz) ? '1' : '0';
    } else if (op == 'O') {
        sky_stop();
        *p++ = '0';
    } else {                                        /* FK X? */
        { unsigned st = sky_on ? sky.state : 0; *p++ = (char)(st < 10 ? '0' + st : 'A' + st - 10); }  /* S10: 10 = A */
        uint32_t hz = sky.rig.hz;
        for (int i = 10; i >= 0; i--) { p[i] = (char)('0' + hz % 10u); hz /= 10u; }
        p += 11;
        *p++ = (char)('0' + (sky.rig.mode % 10u));
        *p++ = (char)('0' + (sky.rig.vfo % 10u));
        *p++ = (char)('0' + sky.rig.rit); *p++ = (char)('0' + sky.rig.xit);
        *p++ = (char)('0' + sky.rig.split); *p++ = (char)('0' + sky.rig.relay);
        put_hex(&p, sky_tx, 4); put_hex(&p, sky_rx, 4); put_hex(&p, sky_used, 4); put_hex(&p, sky_txfail, 4);
        *p++ = (char)('0' + sky_txreal); put_hex(&p, sky_txms, 4);         /* Q5: real end seen?, the TX in ms */
        put_hex(&p, sky_busy, 4);                                          /* Q6: 100 ms slots found busy      */
        put_hex(&p, sky_keys, 4);                                          /* K1: Commander keys taken         */
        *p++ = (char)('0' + sky_db); *p++ = (char)('0' + sky_pkt);         /* R1: data band, tone off now?     */
        put_hex(&p, KW_WORK(sky_db)[SKY_REC_TFLAGS], 2); put_hex(&p, KW_WORK(sky_db)[SKY_REC_TONE], 2);
        put_hex(&p, sky_pkts_quiet, 4);                                    /* R1: frames keyed with no tone    */
        put_hex(&p, sky_dials, 4);                                         /* K1b: knob reports taken          */
        put_hex(&p, sky_stale, 4);                                         /* S7b: stale retries dropped       */
        *p++ = (char)('0' + sky_pend);                                     /* S7b: 0 none, 1 asking, 2 granted */
        put_hex(&p, sky_bigs, 4);                                          /* S4b: big-digit draws swapped     */
        put_hex(&p, sky_bigposts, 4);                                      /* S4b: own band A redraw posts     */
        put_hex(&p, sky_inh, 4);                                           /* S2c: TX-inhibit stops            */
    }
    fv_irq_restore(s);
    kw_cat_reply("FK", buf, (int)(p - buf));
}
