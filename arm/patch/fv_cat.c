/* fv_cat.c - the `FK` CAT command: read the DSP module's counters and its captured audio out of a running radio.
 *
 * Why (docs/TELEMETRY.md): fv_stat counts about sixty things and fv_dbg holds the audio the module actually hears,
 * and until now none of it could be read off a real radio. On 2026-12-13 the bench ran out of hypotheses for a
 * receive fault that the radio alone can explain - it hears the signal (CAT: BY 0,1 / SM 0,5 through a known 8 s
 * transmission) and decodes nothing, while dv_rx decodes the same modem's output 69/69 on the bench.
 *
 * How it reaches the dispatcher: the standard CAT table is 53 rows of 8 bytes at 0xC002A82C, read by two `adr`
 * instructions (0xC002A720 and 0xC002A7DC, both resolving to the table). hooks.json copies the table, appends the
 * row below as fv_cat_extra, rewrites both `adr rX, #imm` into `ldr rX, [pc, #imm]` - ADR T1 and LDR-literal T1
 * share Rd and imm8, so only the opcode byte changes - points the shared literal at the copy, and raises both loop
 * bounds from 53 to 54. The same move hooks.json already makes for the picker's table.
 *
 * Commands (fixed width, so the parser cannot be the bug):
 *   FK          -> FK <magic:8><words:2><present:1>     is the module there, and how many words it publishes
 *   FK S<nn>    -> FK S<nn><8 words of hex>             fv_stat words nn.. (hex index), 8 at a time
 *   FK D<nn>    -> FK D<nn><16 samples of hex>          fv_dbg samples, 16 at a time, chunk nn
 *
 * The settings store over USB (docs/USBMENU.md). Every menu item the radio has is a field in the 320 KB settings
 * store, whose RAM copy lives at FVP_SET_RAM; Menu 170's pitch is the byte at 0x01024 and Frank's own block is
 * 0x0FA0-0x0FFF. These two commands make that store readable and writable from a host, which is what lets a menu
 * item be read, set, or FOUND (snapshot, change it on the radio, snapshot again, diff).
 *
 * Choosing a destination from a host (docs/DESTINATIONS.md). The F + [*MHz] list is a keypad screen, so until
 * 2026-12-17 a hardware test of any route needed a person at the radio. FK N reaches the same fv_pick_set the
 * keypad does, and only while the radio sits on the main screen - the store write runs in the CAT task, and a
 * menu editor open at the same time is the two-writers case docs/USBMENU.md warns about for FK P below.
 * Picking a row sets a mode and a destination; it NEVER keys. Transmit stays behind FK A / FK T / FK K.
 *
 *   FK N<nn>    -> FK N<nn><row><count>             pick row nn; row is where the picker now is, or a refusal:
 *                                                   FF = out of range, FE = band B has control, FD = band A is
 *                                                   not DV, FC = a screen is open over the main one,
 *                                                   FB = the row is a group heading (not a destination).
 *                                                   The count includes the favourites as the list would
 *                                                   show them now (re-read from the store, src/fv_fav.h)
 *
 * Pressing the keys. FK Y / FK U put a key press and its release into the radio exactly where the keypad
 * driver does: 0xC00C24C4 builds the driver's 0x14-byte message and posts it (0xC0098586) to the UI task, so
 * this is a queued event and not a reach into another task's state. The argument is a MATRIX code - the same
 * numbers the emulator's key harness uses - and the firmware's own table at 0xC004AF1C turns it into a key
 * number, so a code the radio does not use is refused here too. Press and release are separate commands
 * because the host owns the timing; a long press is just a later FK U, and nothing sleeps in the radio.
 *
 * This CANNOT transmit. PTT is not on the key matrix at all (it is a GPIO the sub-MPU reports separately,
 * docs/journey/07-keys-and-ptt.md), so no sequence of injected keys reaches the transmitter. Transmit stays
 * where the owner put it: behind FK A / FK T / FK K and the in-radio ceiling.
 *
 *   FK Y<kk>    -> FK Y<kk><key>                       press matrix code kk; key is what the radio made of it
 *   FK U<kk>    -> FK U<kk><key>                       release it
 *
 * Reading the glass. FK V is the answer to the one fault class telemetry cannot see: a draw that every counter
 * says succeeded and nobody can read, which is what hardcoded white ink on a white background was on
 * 2026-12-16. It is read-only and resolves the live page through kw_fb_px.
 *
 *   FK V<ooooo> -> FK V<ooooo><16 pixels of hex>       16 RGB565 pixels at panel offset ooooo (y * 240 + x)
 *
 *   FK G<ooooo> -> FK G<ooooo><32 bytes of hex>        32 bytes of the store at offset ooooo
 *   FK P<ooooo><cc><nn> -> FK P<ooooo><cur><st><rc>    compare-and-swap ONE byte: write nn only if it is cc now
 *
 * The write is a compare-and-swap on purpose. A blind poke at a wrong offset silently rewrites a setting nobody
 * was looking at, and the store has 327,680 of them; requiring the caller to state the byte it believes is there
 * turns every host-side offset bug into a refusal instead of a corrupted radio. The reply's `cur` is the byte as
 * it stands AFTER the attempt and `st` says what happened: '0' written and read back, 'C' the byte was not cc so
 * nothing was touched, 'E' the write was attempted and the byte did not change. `rc` is what kw_set_write
 * returned, carried for the bench only - the status comes from reading the byte back, not from rc, because the
 * store API's return convention has never been established here.
 *
 * It writes through Kenwood's own kw_set_write, which journals the change the way the menu does, so a value set
 * this way survives a power cycle exactly as one typed on the keypad. TWO THINGS A CALLER MUST KNOW, both in
 * docs/USBMENU.md: the store write runs in the CAT task rather than the UI task, so do not drive it while a menu
 * editor is open on the radio; and a setting the firmware caches at boot may not take effect until a restart.
 *
 * Software PTT, which the owner approved only behind an arming command, a hard in-radio ceiling and a dead-man
 * timer (all three below). Kenwood already ships software PTT - `TX` is row 15 of this very table and `RX` is
 * row 11 - so the keying is not ours to add, only ours to gate, and `FK T` goes through the stock handler:
 *
 *   FK A        -> FK A        arm for FV_PTT_ARM seconds. Expires by itself. FK T is refused unarmed.
 *   FK T        -> FK T        key up, for at most FV_PTT_CEIL seconds, whatever the host does next
 *   FK R        -> FK R        back to receive now
 *   FK K        -> FK K<ddd>   kick the dead-man; the reply says the ticks of key-up left
 *   FK Z        -> FK Z        disarm and unkey
 *   FK W        -> FK W<ssss><nn>  the start watchdog: ticks left to confirm, and key-ups that never started
 *
 * The ceiling and the dead-man count down in fv_ptt_tick, called from fv_badge_h4 - task 0xF's ADC scan, every
 * 5 ms - so they hold whether or not the host is still there, whether or not CAT is still answering, and whether
 * or not this task ever runs again. A host-side limit is not a limit. The stock `TX` row is left exactly as
 * Kenwood ships it: it was open before this patch and gating the dispatcher's own walk is not something to do
 * for the first time the night before an unattended run. Set the radio's own time-out timer as the backstop for
 * that one.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include "fv_kw.h"
#include "../../src/fv_pick.h"

/* the handler the dispatcher calls: handler(command text, length, context). The stock ID handler at 0xC002B078
 * checks its length and answers through 0xC002C134(name, payload, len), which adds the space and the CR. */
int fv_cat_fk(const volatile uint8_t *cmd, int len, volatile uint8_t *ctx);

/* The status byte a handler leaves in *ctx tells the stock CAT dispatcher what to do with the line queue. The receive
 * handler 0xC0163240 copies every line it dispatches into a 24-slot ring (0xC00635F0; read index 0xC234953C, write
 * 0xC234953D) BEFORE calling the handler. Status 2 = done now: the caller pops the line and runs the next queued one.
 * Status 1 = another task finishes the job and posts "CAT done" (message 0x11000101, 0xC002C190): its drain
 * 0xC00636A0 pops the head and runs the next entry. Kenwood's synchronous answers (ID, AI, PS...) return 2. FK
 * answered synchronously and returned 1, so every FK line stayed in the ring and a later drain or status-2 pop RE-RAN
 * AN OLD LINE (`FK A`, `FK T`: FK T ran twice). Fixed
 * 2026-12-26. FK T / R / Z keep the status Kenwood's own TX / RX handler wrote (1): their
 * completion posts "CAT done". */
#define FK_SYNC 2

__attribute__((section(".rodata.fv_tab_cat.1"), aligned(4), used))
const struct { void *handler; char name[4]; } fv_cat_extra = { (void *)fv_cat_fk, { 'F', 'K', 0, 0 } };

static const char HEX[] = "0123456789ABCDEF";
static char *put_hex(char *p, uint32_t v, int digits)
{
    for (int i = digits - 1; i >= 0; i--) p[i] = HEX[v & 0xF], v >>= 4;
    return p + digits;
}
static int hex2(const volatile uint8_t *p)                 /* two hex digits, or -1 */
{
    int v = 0;
    for (int i = 0; i < 2; i++) {
        int c = p[i], d;
        if (c >= '0' && c <= '9') d = c - '0';
        else if (c >= 'A' && c <= 'F') d = c - 'A' + 10;
        else if (c >= 'a' && c <= 'f') d = c - 'a' + 10;
        else return -1;
        v = v * 16 + d;
    }
    return v;
}

/* fv_stat as the module publishes it (dsp/hook/fv_hook.c). Its address is FIXED by dsp/hook/lnk_hook.cmd's FVSTAT
 * region precisely so this code can read it; before that it sat in .fardata and moved with every module build. */
#define FV_STAT_ADDR   0xC209FD80u
#define FV_STAT_MAGIC  0x33484B46u                         /* "FKH3" - a release module                          */
#define FV_STAT_MAGIC_T 0x33544B46u                        /* "FKT3" - a CW speaker-tap MEASUREMENT module. The ARM
                                                            * patch is the same binary in both builds, so it must
                                                            * accept either; the tools are what care which, and
                                                            * that is the point of the two values.                 */
#define FV_STAT_WORDS  96                                  /* 0x16C/4 = 91, plus dbg_addr, dbg_cap, and the three
                                                             * DMR polarity words appended for m50. 96 is the
                                                             * ceiling: .fvstat fills its region exactly (the
                                                             * note in dsp/hook/fv_hook.c says what to do next) */
/* The fv_stat word indices live in fv_kw.h: arm/patch/fv_log.c reads the same fields. */

static uint32_t stat_word(unsigned i)
{
    volatile const uint32_t *w = (volatile const uint32_t *)FV_STAT_ADDR + i;
    fv_dinval(w, 4);                                       /* the DSP wrote it; the ARM's line may be stale */
    return *w;
}
/* ---------------------------------------------------------------- shared with arm/patch/fv_log.c */
/* One fv_stat word, freshly read. fv_stat has been cache-coherent since 2026-12-15 (the module writes its
 * three lines back in the idle work); before that these reads could be minutes stale and nobody knew. */
uint32_t fv_stat_word(unsigned i) { return stat_word(i); }

/* `n` words of fv_stat as text, 4 characters a word, trimmed of trailing spaces and NULs. The module packs a
 * call sign this way (src_call, dst_call, my_call). */
void fv_stat_text(unsigned w, unsigned n, char *out, unsigned cap)
{
    unsigned k = 0;
    for (unsigned i = 0; i < n && k + 4 < cap; i++) {
        uint32_t v = stat_word(w + i);
        for (int b = 0; b < 4; b++) {
            char c = (char)(v >> (8 * b));
            out[k++] = (c >= ' ' && c < 0x7F) ? c : ' ';
        }
    }
    while (k > 0 && out[k - 1] == ' ') k--;
    out[k < cap ? k : cap - 1] = 0;
}

/* A counter clamped to 16 bits, for a record field that must not wrap into a small plausible number. */
unsigned fv_stat_sat16(unsigned i)
{
    uint32_t v = stat_word(i);
    return v > 0xFFFFu ? 0xFFFFu : v;
}

static int stat_present(void)
{
    uint32_t m = stat_word(FV_MAGIC_W);
    return m == FV_STAT_MAGIC || m == FV_STAT_MAGIC_T;
}

/* ---------------------------------------------------------------- software PTT, gated */
#define FV_PTT_HZ     200u                                 /* fv_badge_h4 is task 0xF's 5 ms ADC scan */
#define FV_PTT_ARM     60u                                 /* seconds of arming one FK A buys */
#define FV_PTT_CEIL    10u                                 /* seconds: the hard ceiling on one key-up */
#define FV_PTT_DEAD     2u                                 /* seconds of host silence before the dead-man unkeys */
#define FV_PTT_START    2u                                 /* seconds to confirm the key-up actually started      */

/* The start watchdog, and why the other three counters are not enough.
 *
 * Frank does not key the transmitter. It presents the transmission to the stock firmware as D-STAR and lets
 * Kenwood's own DV transmit path do the keying, so Frank inherits every precondition that path has - and the
 * stock DV transmitter refuses to key at all when Menu 610 `My Callsign` is blank, which a Full Reset makes it.
 * The Frank settings block at flash 0x00FF0 survives that reset, so the radio then looks fully configured for
 * Frank while being unable to transmit a single frame.
 *
 * When that happens the gate has already accepted `FK T`: it is counting its ceiling and its dead-man down
 * against a transmission that does not exist, and a host that keeps sending `FK K` holds that fiction up for the
 * full ceiling. On the owner's radio on 2026-12-14 this was how a blank 610 turned into a radio that stayed
 * powered and USB-enumerated and answered no CAT at all.
 *
 * So the gate also watches for the key-up to ARRIVE. fv_astat.gate_calls counts entries to tx_check, which was
 * measured to advance on every CAT key-up in both FM and DV (the probe is in the chapter; roughly 90 ms in-radio,
 * the rest of the 540 ms measured from the host being the CAT round trip itself). If it has not advanced within
 * FV_PTT_START seconds the key-up never reached the transmit path: go back to receive, drop the arming so the
 * next `FK T` has to be deliberate, and count it where a host can read it with `FK W`.
 *
 * Two seconds is about twenty times the measured latency. The margin is deliberately lopsided: releasing a
 * transmission that was about to start is far worse than holding a dead one for an extra second.
 *
 * Known limit: gate_calls counts ANY entry to tx_check, not specifically ours, so a front-panel key-up landing
 * inside the two seconds would satisfy the watchdog for a CAT key-up that was itself refused. That is left as it
 * is - it needs someone holding the radio during a remote transmission, and the ceiling and the dead-man still
 * bound what happens next - rather than carrying a second piece of state for it. */

/* Somewhere for Kenwood's `RX` handler to put its status byte when we call it from the 5 ms tick rather than from
 * a CAT command. It needs one: the handler ends `movs r0,#1; strb r0,[r4]` with r4 = the third argument, and it
 * does that unconditionally. Passing 0 there writes a byte to address 0x00000000 - the ARM exception vectors - and
 * the radio then runs on until something takes an exception and branches into whatever is left. That is exactly
 * what happened on the owner's radio on 2026-12-14: it stayed powered and USB-enumerated and answered no CAT at
 * all, on the first timer-driven release of the first on-air key-up. Under QEMU address 0 is plain writable RAM,
 * so the whole emulator suite - including the ceiling and dead-man rows that exist for this - passed. */
static volatile uint8_t ptt_sink;

/* Let go of the transmitter through Kenwood's own `RX` handler. Safe to call when not keyed. ctx may be 0, meaning
 * "no CAT command is waiting for a status byte"; the handler is still given somewhere real to write. */
static void ptt_release(volatile uint8_t *ctx)
{
    static const uint8_t rx[3] = { 'R', 'X', '\r' };
    fv_once.ptt_key = 0;
    fv_once.ptt_dead = 0;
    fv_once.ptt_start = 0;
    kw_cat_rx(rx, 3, ctx ? ctx : &ptt_sink);
}
/* Back to receive for arm/patch/fv_wx.c, with the PTT still held: a WIRES-X key-up must stop the moment its burst is
 * out, because the node answers about a second later and a radio still keyed then never hears it.
 *
 * Kenwood's CAT `RX` handler (ptt_release above) is NOT enough for that. It ends a transmission CAT keyed, and leaves a
 * front-panel one alone: in the emulator, with the PTT held, it was called and the DSP saw no type-2 command at all
 * until the key was let go (tests/emu/b_wiresx.py W8, 2026-12-21; the WIP that relied on it failed exactly there).
 *
 * What ends a front-panel transmission is the message the PTT release itself sends: 0x00E00601 "PTT released", posted
 * by task 0x10 (0xC0022204, reached from 0xC002871C) to task 0x0E, whose TX-state script runs the stop-TX step on it
 * (TH-D74 log/RE_LOG.md; journey chapter 7 watched exactly this message take a transmission down while the PTT was
 * still held, and the radio did not key again until the next press). 0xC0022204 builds it with 0xC0030404 /
 * 0xC0030474 / 0xC0030480, which share one global "message under construction" pointer (0xC235E1B4) between tasks and
 * allocate with timeout -1, so it is not called from here: the same 16 bytes are built with the no-wait twins, as
 * fv_sd.c does. Layout (0xC0030404): u16 +0 = 0x10, the sender (where task 0x0E's answer goes, as for the stock
 * message); u16 +2 = 0x0E; u32 +4 = 0x00E00601; u16 +0x0A = 4, the payload length; payload byte 0 = the band code of
 * 0xC0011562 (band A -> 1). The real release later sends the same message to a task already in receive.
 *
 * A CAT key-up is ended through the CAT handler as well, so the gate's counters are cleared with it. Returns 0 when
 * the message is posted, -1 when the message pool was empty (the caller tries again on its next tick). */
#define FV_DROP_TASK  0x0E
#define FV_DROP_FROM  0x10
#define FV_DROP_MSG   0x00E00601u
#define FV_DROP_LEN   16u
uint32_t fv_ptt_drops, fv_ptt_nomsg;
int fv_ptt_rx(void)
{
    void *m = 0;
    uint8_t *b;
    if (fv_once.ptt_key) ptt_release(0);                   /* a CAT key-up: its own handler, and its counters */
    if (kw_msg_alloc_nw(kw_cur_task(), FV_DROP_LEN, &m) || !m || m == (void *)(uintptr_t)-1) {
        fv_ptt_nomsg++;
        return -1;
    }
    b = (uint8_t *)m;
    for (unsigned i = 0; i < FV_DROP_LEN; i++) b[i] = 0;
    *(volatile uint16_t *)(b + 0x00) = FV_DROP_FROM;
    *(volatile uint16_t *)(b + 0x02) = FV_DROP_TASK;
    *(volatile uint32_t *)(b + 0x04) = FV_DROP_MSG;
    *(volatile uint16_t *)(b + 0x0A) = 4;
    b[0x0C] = 1;                                           /* band A (0xC0011562: band 0 -> 1)                */
    if (kw_msg_send_nw(FV_DROP_TASK, m)) { fv_ptt_nomsg++; return -1; }
    fv_ptt_drops++;
    return 0;
}

/* Every 5 ms, from fv_badge_h4. This is the whole gate: the ceiling and the dead-man run here, in the radio, on a
 * clock the host cannot reach. If either reaches zero the transmitter goes back to receive and the arming is
 * dropped with it, so a host that has crashed mid-transmission has to arm again before it can key anything. */
void fv_ptt_tick(void)
{
    if (fv_once.ptt_arm) fv_once.ptt_arm--;
    if (!fv_once.ptt_key) return;
    if (fv_once.ptt_start) {
        if (fv_astat.gate_calls != fv_once.ptt_gate0) {
            fv_once.ptt_start = 0;                         /* the transmit path ran: stop watching for it      */
        } else if (--fv_once.ptt_start == 0) {
            fv_astat.ptt_norun++;                          /* it never started - see FV_PTT_START above        */
            fv_once.ptt_arm = 0;
            ptt_release(0);
            return;
        }
    }
    if (--fv_once.ptt_key == 0 || (fv_once.ptt_dead && --fv_once.ptt_dead == 0)) {
        fv_once.ptt_arm = 0;                               /* a run-off means the host is gone: make it say so */
        ptt_release(0);                                /* no command is waiting; ptt_release finds it a sink */
    }
}

/* The settings store: 0x50000 bytes, RAM copy at FVP_SET_RAM. The length is the one tests/emu/b_cwpitch_store.py
 * snapshots, and docs/USBMENU.md is the map of what lives in it. */
#define FV_SET_LEN   0x50000u
#define FV_SET_READ  32u                                   /* bytes per FK G: 1 + 5 + 64 hex fits buf[96] */
#define FV_FB_WIDE      240                                   /* the panel, in pixels                        */
#define FV_FB_PX     (240L * 180L)                         /* ...all of it: 43,200                        */
#define FV_FB_READ   16L                                   /* pixels per FK V: 1 + 5 + 64 hex, same buf   */
volatile uint16_t *kw_fb_px(int y, int x);                 /* 0xC00788C2: resolves the LIVE page          */
#define KW_KEYTAB    0xC004AF1Cu                           /* 0x70 bytes, matrix code -> key number, 0xFF unused */
void kw_key_event(int key, int released);                  /* 0xC00C24C4: posts the keypad driver's own message  */

uint32_t fv_set_gets, fv_set_puts, fv_set_refused;         /* read over FK Q's tail is not worth a word; these
                                                            * exist so a bench can see the path was used */

static long hexn(const volatile uint8_t *p, int n)         /* n hex digits, or -1 */
{
    long v = 0;
    for (int i = 0; i < n; i++) {
        int c = p[i], d;
        if (c >= '0' && c <= '9') d = c - '0';
        else if (c >= 'A' && c <= 'F') d = c - 'A' + 10;
        else if (c >= 'a' && c <= 'f') d = c - 'a' + 10;
        else return -1;
        v = v * 16 + d;
    }
    return v;
}

int fv_cat_fk(const volatile uint8_t *cmd, int len, volatile uint8_t *ctx)
{
    char buf[96];           /* FK C is the longest: op + 20 hex/flag characters + the line (48) = 69 */
    char *p = buf;

    if (len == 3) {                                        /* "FK" + CR */
        p = put_hex(p, stat_word(FV_MAGIC_W), 8);
        p = put_hex(p, FV_STAT_WORDS, 2);
        *p++ = stat_present() ? '1' : '0';
        kw_cat_reply("FK", buf, (int)(p - buf));
        *ctx = FK_SYNC;
        return 0;
    }
#ifdef FV_SKYCMD
    if (len >= 6 && cmd[2] == ' ' && cmd[3] == 'X') {      /* Sky Command prototype: FK X... (arm/skycmd/fv_sky.c) */
        void fv_sky_cat(const volatile uint8_t *c, int n);
        fv_sky_cat(cmd, len);
        *ctx = FK_SYNC;
        return 0;
    }
#endif
    /* "FK <op>" + CR = 5 bytes: the PTT gate. Each one answers, so the host always knows what the radio did. */
    if (len == 5 && cmd[2] == ' ') {
        int op = cmd[3];
        *p++ = (char)op;
        switch (op) {
        case 'A':                                          /* arm; it expires on its own */
            fv_once.ptt_arm = (uint16_t)(FV_PTT_ARM * FV_PTT_HZ);
            break;
        case 'T':                                          /* key up - only armed, and only for the ceiling */
            if (!fv_once.ptt_arm) { kw_cat_qmark(); *ctx = 2; return 0; }
            fv_once.ptt_key = (uint16_t)(FV_PTT_CEIL * FV_PTT_HZ);
            fv_once.ptt_dead = (uint16_t)(FV_PTT_DEAD * FV_PTT_HZ);
            fv_once.ptt_gate0 = fv_astat.gate_calls;        /* set BEFORE keying: tx_check may run inside the   */
            fv_once.ptt_start = (uint16_t)(FV_PTT_START * FV_PTT_HZ);   /* call below, and must still count     */
            {
                static const uint8_t tx[3] = { 'T', 'X', '\r' };
                kw_cat_tx(tx, 3, ctx);                     /* Kenwood's own keying path, unchanged */
            }
            break;
        case 'K':                                          /* the host is still there: push the dead-man out */
            if (fv_once.ptt_key) fv_once.ptt_dead = (uint16_t)(FV_PTT_DEAD * FV_PTT_HZ);
            p = put_hex(p, fv_once.ptt_key, 4);            /* ticks of ceiling left, so the host can see it run */
            break;
        case 'W':                                          /* the start watchdog, so a host can see it work */
            p = put_hex(p, fv_once.ptt_start, 4);
            p = put_hex(p, fv_astat.ptt_norun, 2);
            break;
        case 'R':
            ptt_release(ctx);
            break;
        case 'Z':
            fv_once.ptt_arm = 0;
            ptt_release(ctx);
            break;
        case 'Q':                                          /* the contact log: how much of it there is */
            /* FK Q -> FK Q<held 4><ever 8><dropped 4><card 1><lines 4><nocard 4><nomsg 4><stock 4><fixed 4>.
             * `ever` is every
             * record written since power-on and `held` is how many are still in the ring, so a host can tell
             * "nothing happened" from "it all scrolled past while you were not reading". Records are then
             * taken with FK Q<nn>, oldest first.
             *
             * The last four fields are the microSD half (arm/patch/fv_sd.c), appended on 2026-12-16 and
             * appended at the END on purpose: tools/fvlog.py reads the first sixteen characters at fixed
             * offsets and an older host keeps working against a newer radio. `card` is 1 when a line written
             * now would reach the card - a mounted card and Menu 180 On - so "why is nothing in my log" is
             * one question with one answer, over the cable, without opening the battery door.
             *
             * `stock` and `fixed` (2026-12-16, same rule - appended at the end) are the firmware's OWN QSO
             * lines seen at the hook and how many of them were TX lines corrected to the Frank mode. They
             * answer the one question the card alone cannot: a Frank key-up that produced no corrected line
             * is a different fault from one that produced no line at all. */
            p = put_hex(p, fv_log_count(), 4);
            p = put_hex(p, fv_log_next(), 8);
            p = put_hex(p, fv_qso_dropped > 0xFFFFu ? 0xFFFFu : fv_qso_dropped, 4);
            *p++ = fv_sd_ready() ? '1' : '0';
            p = put_hex(p, fv_sd_lines, 4);
            p = put_hex(p, fv_sd_nocard, 4);
            p = put_hex(p, fv_sd_nomsg, 4);
            p = put_hex(p, fv_sd_stocks, 4);
            p = put_hex(p, fv_sd_fixed, 4);
            break;
        case 'L': {                                        /* the CW line ON THE SCREEN - the strip, not the text */
            /* FK L -> FK L<up><tnc 2><shown...>, the shown text last so the two fixed fields stay at fixed
             * offsets. `up` is 0 when the strip is not ours, else band+1. `tnc` is 0xC235DB44 raw, so a host
             * can tell "no CW text" (up 0, tnc < 4) from "yielded to a running TNC" (up 0, tnc 4..7) without
             * being told the rule. That distinction is the whole reason this command exists: after a flash
             * the owner needs to know WHY the line is not there, and a blank strip says nothing. */
            const char *l = fv_cwline_shown();
            int b = fv_cwline_band();
            *p++ = (char)('0' + (b < 0 ? 0 : b + 1));
            p = put_hex(p, *(volatile uint8_t *)0xC235DB44u, 2);
            for (int i = 0; l[i] && p < buf + sizeof buf - 1; i++)
                *p++ = (l[i] >= ' ' && l[i] < 0x7F) ? l[i] : ' ';
            break;
        }
        case 'C': {                                        /* CW receive: what the decoder has, and its health */
            /* FK C -> FK C<present><on><wpm 2><margin 4><windows 8><lost 4><stuck 4><line...>
             * The line is fv_cw_line_len() characters, space padded, and is sent last so a host can take the
             * rest at fixed offsets. Spaces are kept as spaces: the decoder's word gaps are the point of it. */
            const char *l = fv_cw_line();
            *p++ = fv_cw_present() ? '1' : '0';
            *p++ = fv_cw_on() ? '1' : '0';
            p = put_hex(p, (unsigned)fv_cw_wpm(), 2);
            p = put_hex(p, (unsigned)(fv_cw_margin() & 0xFFFF), 4);
            p = put_hex(p, fv_cw_windows(), 8);
            p = put_hex(p, fv_cw_lost > 0xFFFFu ? 0xFFFFu : fv_cw_lost, 4);
            p = put_hex(p, fv_cw_stuck() > 0xFFFFu ? 0xFFFFu : fv_cw_stuck(), 4);
            if (l) for (int i = 0, n = fv_cw_line_len(); i < n && p < buf + sizeof buf - 1; i++)
                *p++ = (l[i] >= ' ' && l[i] < 0x7F) ? l[i] : ' ';
            break;
        }
        default:
            kw_cat_qmark();
            *ctx = 2;
            return 0;
        }
        kw_cat_reply("FK", buf, (int)(p - buf));
        *ctx = (op == 'T' || op == 'R' || op == 'Z') ? 1 : FK_SYNC;     /* T/R/Z: Kenwood's TX/RX handler posts CAT done */
        return 0;
    }
    /* "FK V<ooooo>" + CR = 10: SIXTEEN PIXELS OF THE PANEL at pixel offset ooooo (y * 240 + x), RGB565.
     *
     * Why a screen read exists at all. On 2026-12-16 Frank drew the decoded CW line in hardcoded white and
     * the owner could not see it; FK L reported the draw had happened, every emulator shot showed the text,
     * and three wrong theories were chased before he found the cause himself - his Menu 906 Background Colour
     * is White, and white on white is invisible. No telemetry we had could show that, because every number
     * said the draw succeeded. Only the glass disagreed, and the glass was the one thing no host could read.
     *
     * It resolves every pixel through kw_fb_px rather than a stored base: the framebuffer is double buffered
     * and a base cached between calls would read the page the panel is not showing (fv_cwline.c says the same).
     * Read-only, 43,200 pixels; a whole screen is 2,700 of these, a region far fewer. */
    if (cmd[2] == ' ' && len == 10 && cmd[3] == 'V') {
        long off = hexn(cmd + 4, 5);
        if (off < 0 || off + FV_FB_READ > FV_FB_PX) { kw_cat_qmark(); *ctx = 2; return 0; }
        *p++ = 'V';
        p = put_hex(p, (uint32_t)off, 5);
        for (long i = 0; i < FV_FB_READ; i++) {
            long k = off + i;
            p = put_hex(p, *kw_fb_px((int)(k / FV_FB_WIDE), (int)(k % FV_FB_WIDE)), 4);
        }
        kw_cat_reply("FK", buf, (int)(p - buf));
        *ctx = FK_SYNC;
        return 0;
    }
    /* "FK G<ooooo>" + CR = 10, "FK P<ooooo><cc><nn>" + CR = 14: the settings store. */
    if (cmd[2] == ' ' && ((len == 10 && cmd[3] == 'G') || (len == 14 && cmd[3] == 'P'))) {
        long off = hexn(cmd + 4, 5);
        if (off < 0 || (unsigned long)off + (cmd[3] == 'G' ? FV_SET_READ : 1u) > FV_SET_LEN) {
            kw_cat_qmark(); *ctx = 2; return 0;
        }
        {
            volatile const uint8_t *r = (volatile const uint8_t *)(FVP_SET_RAM + (unsigned)off);
            if (cmd[3] == 'G') {
                fv_set_gets++;
                *p++ = 'G';
                p = put_hex(p, (uint32_t)off, 5);
                for (unsigned i = 0; i < FV_SET_READ; i++) p = put_hex(p, r[i], 2);
            } else {
                int want = hex2(cmd + 9), val = hex2(cmd + 11), rc = 0;
                unsigned cur;
                char st;
                if (want < 0 || val < 0) { kw_cat_qmark(); *ctx = 2; return 0; }
                cur = r[0];
                if (cur != (unsigned)want) {
                    st = 'C';                              /* not what the caller believed: change nothing */
                    fv_set_refused++;
                } else {
                    uint8_t b = (uint8_t)val;
                    rc = kw_set_write((unsigned)off, 1, &b);
                    cur = r[0];                            /* READ BACK rather than trust rc: the store API's
                                                            * return convention has never been established here,
                                                            * and the byte the radio will use is the only answer
                                                            * that matters. */
                    if (cur == (unsigned)val) { st = '0'; fv_set_puts++; }
                    else { st = 'E'; fv_set_refused++; }
                }
                *p++ = 'P';
                p = put_hex(p, (uint32_t)off, 5);
                p = put_hex(p, cur, 2);
                *p++ = st;
                p = put_hex(p, (uint32_t)(rc & 0xFF), 2);  /* for the bench: what kw_set_write said */
            }
        }
        kw_cat_reply("FK", buf, (int)(p - buf));
        *ctx = FK_SYNC;
        return 0;
    }
    /* "FK S<nn>" / "FK D<nn>" + CR = 7 bytes, with a space at index 2 as every stock handler expects */
    if (len != 7 || cmd[2] != ' ') { kw_cat_qmark(); *ctx = 2; return 0; }
    {
        int op = cmd[3], nn = hex2(cmd + 4);
        if (nn < 0) { kw_cat_qmark(); *ctx = 2; return 0; }
        if (op == 'Q') {                                   /* one contact record, oldest first */
            const struct fv_qso *q = fv_log_at((uint32_t)nn);
            if (!q) { kw_cat_qmark(); *ctx = 2; return 0; }
            *p++ = 'Q';
            p = put_hex(p, (unsigned)nn, 2);
            p += fv_log_format(q, p, (unsigned)(buf + sizeof buf - p));
            kw_cat_reply("FK", buf, (int)(p - buf));
            *ctx = FK_SYNC;
            return 0;
        }
        if (op == 'Y' || op == 'U') {                      /* press / release one key of the 5x5 matrix        */
            /* The firmware's own matrix-code table, not a copy: a code it does not use is refused here too. */
            volatile const uint8_t *tab = (volatile const uint8_t *)KW_KEYTAB;
            unsigned key = (nn < 0x70) ? tab[nn] : 0xFFu;
            if (key != 0xFFu) {
                kw_key_event((int)key, op == 'U');
                fv_astat.cat_keys++;
            }
            *p++ = (char)op;
            p = put_hex(p, (uint32_t)nn, 2);
            p = put_hex(p, key, 2);
            kw_cat_reply("FK", buf, (int)(p - buf));
            *ctx = FK_SYNC;
            return 0;
        }
        if (op == 'N') {                                   /* pick row nn of the Frank list, as the keypad does */
            int rc = fv_pick_cat(nn);
            *p++ = 'N';
            p = put_hex(p, (uint32_t)nn, 2);
            p = put_hex(p, (uint32_t)(rc & 0xFF), 2);      /* the row the picker now reports, or 0xFF.. a refusal */
            p = put_hex(p, (uint32_t)fv_pick_count(), 2);  /* how many rows exist, so a host can walk them       */
            kw_cat_reply("FK", buf, (int)(p - buf));
            *ctx = FK_SYNC;
            return 0;
        }
        if (!stat_present()) { kw_cat_qmark(); *ctx = 2; return 0; }
        if (op == 'S') {
            *p++ = 'S';
            p = put_hex(p, (uint32_t)nn, 2);
            for (int i = 0; i < 8; i++) {
                unsigned k = (unsigned)nn + (unsigned)i;
                p = put_hex(p, k < FV_STAT_WORDS ? stat_word(k) : 0, 8);
            }
        } else if (op == 'D') {
            uint32_t a = stat_word(FV_DBG_ADDR_W), cap = stat_word(FV_DBG_CAP_W);
            /* the module's own pointer, so this code never has to know where .fardata put fv_dbg. Refuse anything
             * outside the module's DDR window: a wild word here would read the Kenwood program's memory. */
            if (a < 0xC2025AA0u || a >= 0xC209FD80u || cap == 0 || cap > 0x4000u) { kw_cat_qmark(); *ctx = 2; return 0; }
            *p++ = 'D';
            p = put_hex(p, (uint32_t)nn, 2);
            for (int i = 0; i < 16; i++) {
                unsigned k = (unsigned)nn * 16u + (unsigned)i;
                uint16_t s = 0;
                if (k < cap) {
                    volatile const uint16_t *q = (volatile const uint16_t *)a + k;
                    fv_dinval(q, 2);
                    s = *q;
                }
                p = put_hex(p, s, 4);
            }
        } else {
            kw_cat_qmark();
            *ctx = 2;
            return 0;
        }
        kw_cat_reply("FK", buf, (int)(p - buf));
        *ctx = FK_SYNC;
        return 0;
    }
}
