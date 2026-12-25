/* fv_hook.c - Frank Mode on the TH-D74 DSP: the receive hook and the idle-time work.
 *
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 *
 * fv_hook_rx runs in the band chain's Swi, once per 0.5 ms block for a band in DV mode (fv_entry, own stack). It
 * feeds band A's 24 float samples to the engine's sample code (FIFOs only), then passes the same block to the stock
 * GMSK receiver, so D-STAR still works natively. fv_idle runs from the SYS/BIOS idle function (fv_idle_entry, own
 * stack): first the engine's initialisation, then fv_work whenever input is waiting. So the receivers and the
 * vocoder run at the lowest priority, behind every Swi and Hwi.
 *
 * Step E3: a DMR / P25 / NXDN / YSF / M17 call is presented to the radio as a D-STAR call (src/fv_dstar.h). While
 * it lasts, the stock GMSK receiver gets the D-STAR transmission instead of band A's samples, so the firmware shows
 * the call and runs its speaker path as for D-STAR. The decoded voice reaches the speaker through the vocoder
 * (fv_voc_entry): each 20 ms command fills its slot of the voice ring with 160 samples from the engine's 8 kHz FIFO
 * instead of decoding the dummy AMBE frame. D-STAR calls on the air go to the stock receiver untouched.
 *
 * Step E4: transmit. When PTT starts a DV transmission (type-2 command 0x04) after a DMR / P25 / NXDN / YSF / M17
 * call was heard, Frank Mode answers in that mode: the microphone comes from the vocoder's encode command (2), and
 * the converter that fills the McASP transmit buffer (0x11815120, fv_conv_entry) gets Frank Mode's modulation in
 * place of the stock GMSK. PTT release (0x22) is held back until the terminator is out, so the radio unkeys after
 * it: the work runner's trampoline (0x1181FC60) calls fv_runwork, which skips the queued 0x22 work until then.
 * With nothing heard (or D-STAR heard) the stock D-STAR transmitter runs as before.
 * The transmit gate (src/fv_txgate.h): Frank Mode takes a key-up only when band A is in DV (shared 0x80000C00 = 2)
 * and the transmission is DV (shared 0x80000624 = 2, the transmitting band's mode), and keeps it only when the
 * vocoder's encode commands confirm it within 400 ms. The ARM sends the same 0x04 for an FM key-up and for band B's;
 * those stay stock (emulator T1, 2026-12-10: band B's FM speech was muted after a band A lock).
 * YSF and M17 send the transmit header's MY (Menu 610, My Callsign) as the own call sign.
 *
 * Step E5: routes and the lock (docs/ROUTES.md). At key-up the channel's call fields are read from the transmit
 * header (0x80000644): a DR channel / Repeater List entry with RPT2 = "FRANK  G" names the mode and channel
 * parameters in RPT1 (a fixed route), and UR the destination; a DV channel gives only UR. The mode is the fixed
 * route's, else the mode locked by the first Frank Mode call heard on this channel, else the stock D-STAR. A channel
 * change (type-4 command 0x01, band A) clears the lock; the 0x01 the ARM sends about 50 ms after every return to
 * receive (with type 5 0x01: both bands set up again) does not. A call heard is presented with RPT1 = its route string,
 * RPT2 = "FRANK  G", UR = TG<n> / P<n>, MY = the caller (cut to 8), and the full ids in the message.
 *
 * Part B (src/fv_pick.h): the Frank settings block (v1 at store 0x00FF0) and its extension (0x00FA0) are read,
 * checked and parsed (fvp_parse, struct fvp_cfg) at every key-up, which takes the transmit flag and the choice from
 * that one read, and at start and about once a second in the idle work, which keeps the receive flag, the DMR
 * timeslot / adjustment and what fv_pub shows. The ARM patch's runtime word (0xC016E020, used only under its header
 * "FVA1" at 0xC016E000) is read at the same times. The key-up chooses the mode with fvp_choose (spec section 2): the route, on
 * the VFO a call heard in the last 10 s, without a route a call heard in the last 10 s or else the lock; a mode that
 * lacks required information (an unset id or talkgroup) stays stock. The state the ARM needs comes back in fv_pub at
 * 0xC209FF00 (struct fvp_pub), written back from the cache when it changes.
 *
 * fv_stat counts what happened; fv_dbg keeps 0.5 s of the voice handed to the ring (8 kHz), from the first sample
 * above 100/32768, for checking against the host. Built with -DFV_CWTAP=1 it keeps 0.5 s of the SPEAKER stream
 * instead (docs/CW.md section 6 step 1); that build is a measurement, not a release.
 */
#include <c6x.h>
#ifndef FV_CWTAP                       /* a measurement build: see fv_hook_conv's tail and docs/CW.md section 6 */
#define FV_CWTAP 0
#endif
#define FV_CWTAP_ARM 3000              /* of 32768. 2,000 was chosen on the claim that "noise is far below" it; it is
                                        * not - on 2026-12-15 this radio armed the capture on receiver hiss peaking
                                        * at 2,119, at full volume, and spent its one-per-power-cycle buffer on
                                        * broadband noise. 6,000 was the first reaction and it is higher than the
                                        * evidence supports: what rejects hiss here is FV_CWTAP_RUN, not the level,
                                        * because hiss cannot hold ANY level for 8 ms. 3,000 sits just above the
                                        * measured noise peak and leaves the headroom to a real tone, which is the
                                        * side to err on when a miss costs a power cycle and a flash. */
#define FV_CWTAP_LVL (FV_DBG_N - 2)    /* two level meters live in the TAIL of fv_dbg: see the tap in fv_hook_conv */
#define FV_CWTAP_PK  (FV_DBG_N - 1)
#define FV_CWTAP_RUN 48                /* loudness has to PERSIST to arm, see the tap in fv_hook_conv */
/* Code size (part B made the module 0x243 bytes too big for FVDDR). The functions below never run per sample: part
 * B's run at key-up or in the idle work about once a second, fv_init once at start. They are compiled for size;
 * fv_init also stays out of line (inlined into fv_idle it grew by 0.9 KB). Every per-sample function keeps
 * --opt_for_speed=5 and the same inlining as before part B (per-function sizes from --gen_func_subsections,
 * docs/LESSONS.md). The pragmas must come before the first declaration, so before the headers. */
#pragma FUNCTION_OPTIONS(fvp_parse, "--opt_for_speed=0")
#pragma FUNCTION_OPTIONS(fvp_cfg_missing, "--opt_for_speed=0")
#pragma FUNCTION_OPTIONS(fvp_choose, "--opt_for_speed=0")
#pragma FUNCTION_OPTIONS(fvp_recent, "--opt_for_speed=0")
#pragma FUNCTION_OPTIONS(fvp_sum, "--opt_for_speed=0")
#pragma FUNCTION_OPTIONS(fvp_v1_state, "--opt_for_speed=0")
#pragma FUNCTION_OPTIONS(fvp_ext_ok, "--opt_for_speed=0")
#pragma FUNCTION_OPTIONS(fv__settings, "--opt_for_speed=0")
#pragma FUNCTION_OPTIONS(fv__set_read, "--opt_for_speed=0")
#pragma FUNCTION_OPTIONS(fv__arm_read, "--opt_for_speed=0")
#pragma FUNCTION_OPTIONS(fv__tx_choice, "--opt_for_speed=0")
#pragma FUNC_CANNOT_INLINE(fv__start)
#pragma FUNCTION_OPTIONS(fv__start, "--opt_for_speed=0")
#pragma FUNCTION_OPTIONS(fv__recent_idle, "--opt_for_speed=0")
#pragma FUNCTION_OPTIONS(fv__recent_keyup, "--opt_for_speed=0")
#pragma FUNCTION_OPTIONS(fv__publish, "--opt_for_speed=0")
#if FV_CW
/* NOT built for size, and that is a measurement, not an oversight. The CW idle work is not real-time - the
 * filter install runs when somebody opens a menu and the publish sixteen times a second - so
 * --opt_for_speed=0 on fv__cw_filter and fv__cw_publish, with FUNC_CANNOT_INLINE on the first, is the obvious
 * trick and it is the one that rescued fv__tx_hdr. Tried on 2026-12-15 it made the module BIGGER: FVDDR went
 * from 105 bytes free to 21, and .far then would not place at all ("program will not fit into available
 * memory"). Forcing these out of line costs more than letting the compiler fold them into fv_idle, which is
 * their only caller. Leave them alone; the sample loop in fv_hook_conv is where speed actually matters. */
#endif
/* The call setup and release sequences (2026-12-12): one or two frames at the start and the end of a
 * transmission, so once per key-up, never per sample and not even per frame. At --opt_for_speed=5 the five
 * modes' builders inlined into fv__tx_hdr made one 9.4 KB function - the second largest in the module - and
 * the module then missed FVDDR by 0x1257 bytes. Built for size they fit with room left. fv__tx_voice keeps
 * speed: that one does run on every frame. */
#pragma FUNCTION_OPTIONS(fv__tx_hdr, "--opt_for_speed=0")
#pragma FUNCTION_OPTIONS(fv__tx_term, "--opt_for_speed=0")
#pragma FUNC_CANNOT_INLINE(fv_init)
#pragma FUNCTION_OPTIONS(fv_init, "--opt_for_speed=0")
/* WIRES-X v1 (src/fv_wx.h, docs/WIRESX.md "Built"): the receiver hands every Data FR frame to fv__wx_rx below. Both
 * WIRES-X functions run once per key-up or once per received data frame, so they are built for size and kept out of
 * line, as fv__start is (docs/LESSONS.md 2026-12-19: an inline change let cl6x re-decide the file's inlining). */
static void fv__wx_rx(const float *s, const uint8_t *f4);
#define DV_YSF_FR(s, f4) fv__wx_rx(s, f4)
#pragma FUNC_CANNOT_INLINE(fv__wx_rx)
#pragma FUNCTION_OPTIONS(fv__wx_rx, "--opt_for_speed=0")
#pragma FUNC_CANNOT_INLINE(fv__wx_take)
#pragma FUNCTION_OPTIONS(fv__wx_take, "--opt_for_speed=0")
#pragma FUNCTION_OPTIONS(fv__wx_frame, "--opt_for_speed=0")
/* the data channel decoder stays ONE out-of-line copy: with the WIRES-X call site added, cl6x inlined it into both
 * dv__ysf_frame and fv__wx_rx in the CW receiver build, +1,544 bytes of FVDDR (it was out of line before) */
#pragma FUNC_CANNOT_INLINE(ysf__cc_dec)
/* ... and so do the start and end sequences, which were already out of line: with the burst's branch in
 * fv__tx_next, the CW build otherwise inlined fv__tx_term into both of its callers (+6,524 bytes, 2026-12-19) */
#pragma FUNC_CANNOT_INLINE(fv__tx_term)
#pragma FUNC_CANNOT_INLINE(fv__tx_hdr)
/* Two more decisions the WIRES-X change made cl6x flip in the CW receiver build, pinned to the cheaper side: the P25
 * link-control encoder was inlined into fv__tx_voice with its Hamming loop unrolled twice (+704 bytes), and the route
 * reader's text helper moved in and out of fv__route_read (+96). Both run once per P25 LDU (180 ms) or once per
 * key-up, so neither is a speed path; out of line and for size they are smaller than in HEAD in both builds. */
#pragma FUNC_CANNOT_INLINE(p25_ldu_lcs_enc)
#pragma FUNCTION_OPTIONS(p25_ldu_lcs_enc, "--opt_for_speed=0")
#pragma FUNC_CANNOT_INLINE(fv_route_ur)
#define FVW_DSP_ONLY 1
#include "../../src/fv_engine.h"
#include "../../src/fv_voc.h"
#include "../../src/fv_dstar.h"
#include "../../src/fv_txgate.h"
#include "../../src/fv_pick.h"
#include "../../src/fv_csb.h"
#include "../../src/fv_wx.h"
#if FV_CW
/* THE CW TONE DETECTOR, AND NOTHING ELSE. docs/CW.md step 3 is the DSP detector and step 4 is the ARM decoder,
 * and that split is not a preference: building the slicer and the Morse decoder in here as well overflowed
 * .const by 3,235 bytes on 2026-12-15. The DSP is the side with no room (1,272 bytes in all of FVDDR); the ARM
 * has kilobytes. So the module turns audio into a stream of 4 ms window powers and publishes the ring, and the
 * ARM reads the ring and does the slicing and the decoding - which is what cw_tone.h's ring was always for
 * ("windows held for the ARM: 128 ms of slack between polls").
 *
 * CW_TONE_NO_TRIG keeps cw__cosf out (864 bytes); the coefficients come from a table on the ARM side
 * (tools/cwcoef.py). fv_morse.h and fv_cwrx.h are deliberately NOT included here. */
#define CW_TONE_NO_TRIG 1
#define CW_TONE_FLOOR1 1    /* power floor of 1.0 in cw_tone.h: a -1 DC in key-up gaps read as key-down (TH-D75 night D17); owner 2026-12-25: D74 too */
#include "../../franken/cw_tone.h"
#endif

#define FV_OBJ_A  0x11821170u            /* band A object (the band chain's state); band B is 0x11823C38             */
#define FV_OBJ_B  0x11823C38u

extern void fv_orig_gmsk(void *a4, void *b4, void *a6, void *b6, float *buf);

struct fv_stat {
    uint32_t magic, blocks[2], other;    /* hook calls per band                                                     */
    uint32_t inited, idle_calls, work_calls;
    uint32_t vframes, last_mode, in24_lost, vq_lost, dbg_n;
    uint32_t src, dst, group;            /* the last call heard (DMR / P25 / NXDN ids)                              */
    char     src_call[12], dst_call[12];
    uint32_t prep;                       /* 1: the Idle task's stack range covers fv_wstack; 2: refused (see below)  */
    uint32_t pres_calls, pres_state, pres_frames;   /* D-STAR presentations started, the current state, frames sent  */
    uint32_t voc_cmds, voc_ours, voc_pcm;           /* vocoder commands; those Frank Mode filled; samples from the FIFO */
    char     hdr[41], pad[3];            /* the last D-STAR header sent                                             */
    uint32_t tx_cmds, tx_last, tx_mode;  /* type-2 commands seen; the last (cmd << 8 | argument); this TX's mode     */
    uint32_t held22, rel22, mic_n;       /* PTT releases held / passed on later; mic samples taken                  */
    uint32_t conv_calls, conv_ours, tx_voices, tx_state;   /* converter blocks; those with our modulation; frames   */
    uint32_t held_blk;                                     /* work-runner calls skipped while 0x22 was held          */
    uint32_t t4_01, route_mode, route_fixed, lock_mode;   /* channel changes; the key-up's route; the lock          */
    uint32_t tx_dst, tx_slot;                             /* this TX's destination and DMR timeslot                  */
    char     route_hdr[24];                               /* the key-up's RPT1, RPT2, UR as read                     */
    uint32_t t4_after_tx;                                 /* type-4 0x01 ignored: the set-up after a transmission    */
    int32_t  tx_pad;                                      /* DMR: carrier samples before the first burst, -1 = none  */
    /* 256: the Frank settings block (fv__settings): 0 = none (defaults), 1 = valid, 2 = magic but bad check */
    uint32_t set_state, set_flags, set_slot, set_reads;
    /* set_adj carries two int16 settings fields packed, because .fvstat is full (see dmr_pol below): the LOW half
     * is dmr_tx_adj (block +6..+7) and the HIGH half is tx_trim_hz (block +12..+13, docs/TRIM.md). With no trim
     * set it reads exactly as it did before the pack. tools/fkcat.py shows the two halves separately. */
    int32_t  set_adj; uint32_t set_id;
    /* 280: the transmit gate (fv_txgate.h) */
    uint32_t gate_state, gate_why, gate_mode;             /* FVG_*; why the last key-up stayed stock; its mode      */
    uint32_t enc_delay, band_a_mode, tx_rec_mode;         /* key-up to the first encode (0.5 ms blocks); 0x80000C00,
                                                           * 0x80000624 at the key-up                                */
    uint32_t gate_frank, gate_stock, gate_revert;         /* key-ups with a mode chosen: taken / left stock; taken
                                                           * and given back (no encode command in time)              */
    char     my_call[12];                                 /* the own call sign (YSF, M17) of the last key-up        */
    /* part B: the transmit choice of the last key-up (src/fv_pick.h) and the inputs it used */
    uint32_t ch_how, ch_need, ch_recent, ch_rt;           /* FVP_STOCK/ROUTE/HEARD; FVP_NEED_*; recent mode; ARM rt */
    uint32_t ext_ok, arm_present, pub_seq;                /* extension valid; ARM header seen; fv_pub.seq           */
    uint32_t t4_after_other;                              /* type-4 0x01 ignored: the set-up after a transmission of
                                                           * the radio's own (APRS, FM, stock voice; chapter 38)     */
    /* appended, so no word index above moves (docs/RADIO.md names fv_stat words by position): 24 kHz samples the
     * sample code invented because the modulation ring was empty. Every one is a hole on the air; 0 = healthy. */
    uint32_t mod_starve;
    /* appended for the FK CAT command (docs/TELEMETRY.md), so again no word index above moves: where fv_dbg is
     * (the linker places it in .fardata and it moves with every build) and how many samples it holds. The ARM
     * reads these after it has checked the magic, so it never has to know a module-internal address. */
    uint32_t dbg_addr, dbg_cap;
    /* appended, so no word index above moves: the DMR receiver's POLARITY STATE. m48 narrowed the on-air DMR
     * variance to receiver state carried between calls and could not confirm it from outside, because none of
     * this was published; m50 then reproduced it on the bench and showed that polarity is the whole of it (a
     * window opened mid-call decodes nothing at all until polarity is pinned). These three answer two questions
     * at once: whether the radio's pol is being latched wrongly, and - from a single successful DMR call - which
     * value fv_config.rx_invert should be set to for THIS radio, which the bench fixture cannot say because its
     * polarity is a property of the capture path.
     *   dmr_pol    +1 normal (+3 reads as a negative sample), -1 inverted, 0 = not yet determined.
     *              Read as a signed 32-bit word: fkcat shows it with the :s suffix.
     *   dmr_locked the DMR receiver's flywheel lock.
     *   dmr_try    1 while the polarity flip-retry is running (it should never be observed set; if it is, the
     *              retry is where a call is being spent).
     *
     * dmr_pol also reads back the settings block's byte +5 (fv_config.rx_invert), which is why there is no
     * separate set_rxinv word: dv__mrx_setup copies rx_invert into pol at init, so dmr_pol read BEFORE the
     * first DMR call is exactly the pinned value (0 = infer, +-1 = pinned), and that is what verifies the
     * settings byte end to end after a flash. After a call in infer mode it is the inferred value instead.
     * It has to work that way: .fvstat is FULL. The FVSTAT region in dsp/hook/lnk_hook.cmd is 0x180 bytes =
     * 96 words, fv_stat is now exactly 96 words, and the region cannot grow - fv_pub is pinned at 0xC209FF00
     * directly above it. A 97th word does not fail a test; it fails the TI link ("placement with alignment
     * fails for section .fvstat size 0x184"), which only dsp/hook/build.sh runs. Adding telemetry past this
     * point means moving fv_stat down and changing FV_STAT_ADDR in arm/patch/fv_cat.c with it. */
    int32_t  dmr_pol; uint32_t dmr_locked, dmr_try;
};
#pragma DATA_SECTION(fv_stat, ".fvstat")
/* The magic says WHICH MODULE this is, not just that one is present. A measurement build publishes "FKT3" so a
 * tool - or a person - can tell a tap image from a release image over CAT in one command. On 2026-12-15 an hour
 * of real-radio measurement was spent against a radio that had been flashed with the RELEASE updater by mistake:
 * every reading was correct and every one of them meant nothing, because the code being measured was not in the
 * radio, and nothing in the telemetry could say so (docs/ONAIR_20261215_postflash.md). The ARM patch accepts
 * both (arm/patch/fv_cat.c); only the tools care which. */
#if FV_CWTAP
volatile struct fv_stat fv_stat = { 0x33544B46u /* "FKT3" - the CW speaker-tap MEASUREMENT module */ };
#else
volatile struct fv_stat fv_stat = { 0x33484B46u /* "FKH3" */ };
#endif
#define FV_DBG_N 4000                  /* 0.5 s at 8 kHz (the module area is full: 1 s no longer fits) */
int16_t fv_dbg[FV_DBG_N];

/* The two stacks fv_entry.asm allocates in .fvstack. fv_wstack is declared WITHOUT a bound and its end is
 * taken from the assembler's own fv_wstack_top, so FV_WSTACK_SIZE is written down in exactly one place: an
 * `extern uint32_t fv_wstack[4096]` here used to repeat it, and fv_idle_prep below computed the Idle task's
 * stack bound from that index. Re-sizing the stack - which is the point of measuring it - would then have set
 * SYS/BIOS a bound that no longer matched where fv_idle_entry actually puts SP, and Task_checkStacks either
 * terminates the program or stops catching a real overflow. fv_stack keeps its bound: it is not being
 * re-sized, and the paint loop below needs one. */
extern uint32_t fv_stack[768], fv_wstack[], fv_wstack_top[];
#define FV_PAINT 0x5354464Bu                        /* "KFTS": never written by the stack's owner = not used yet */

static struct fv_engine E;
/* Receive polarity when the settings block does not say (byte +5 unset, which is every block written before
 * 2026-12-14 and every block frankcfg writes with --rx-invert auto).
 *
 * MEASURED ON THE OWNER'S RADIO, 2026-12-14: with the block unset the module inferred its polarity during a DMR
 * call and fv_stat.dmr_pol read -1 - this receiver's discriminator is INVERTED (docs/ONAIR_20261214_postflash.md:
 * YSF 595/595, DMR 399/399, P25 396/396, NXDN 400/400 frames, and dmr_pol -1). Inference only commits on a
 * FEC-bearing burst, and DMR has none between header and terminator, so a call joined after its header gets
 * nothing at all (m50). Pinning it is the point of R1; this is that value, so a radio flashed with this build
 * has it from the first sample instead of from the first complete call.
 *
 * It is a DEFAULT, not an override: byte +5 = 1 still forces normal, 2 still forces inverted. Set this to 0 to
 * go back to inferring. It is radio-specific - polarity is a property of this receiver's hardware - so a second
 * radio may need the opposite, which is exactly why byte +5 exists.
 */
#define FV_RX_INVERT_DEFAULT  (-1)

/* slot: the DMR timeslot when neither the route nor the call heard gives one (owner decision D4: TS2 unless the
 * Frank settings block in the radio's settings store chooses another, fv__settings) */
/* tx_fs_per_khz 0: use FV_TX_FS_PER_KHZ, the constant measured off the air (src/fv_engine.h). It was 0.0436f
 * here, set positionally, and that is what the radio transmitted - a name-based grep for tx_fs_per_khz does not
 * find a positional initialiser, so the deviation fix of 2026-12-11 did nothing until the emulator capture was
 * measured and still read 0.1012 FS. Set this field only to override the measured default for one radio. */
/* DESIGNATED, not positional. The comment above records tx_fs_per_khz being set positionally and the 2026-12-11
 * deviation fix doing nothing as a result. It happened again on 2026-12-14: inserting rx_invert ahead of slot in
 * struct fv_config silently turned "slot = 2" into "rx_invert = 2", pinning receive polarity to a nonsense value
 * in the module while every host test stayed green (fv_host's CFG_A stops at `can`, so its tail is all zero).
 * Naming the fields makes the struct's order stop mattering. Do not go back to positional. */
static const struct fv_config CFG = {
    .default_mode = DV_MODE_DMR, .id = 3112345, .call = "N0CALL", .tg = 91,
    .cc = 1, .nac = 0x293, .ran = 1, .can = 0,
    .tx_fs_per_khz = 0.f, .tx_invert = 0,
    .rx_invert = FV_RX_INVERT_DEFAULT,   /* see FV_RX_INVERT_DEFAULT; fv__settings re-applies it every read */
    .slot = 2, .dmr_tx_adj = 0, .dmr_noalign = 0,
    /* 0 = no transmit frequency trim. Deliberately not a build-time value: it is a per-radio hardware correction
     * (docs/TRIM.md) and the settings block's bytes +12..+13 carry it, so one image serves any radio. fv__settings
     * re-applies it every read, exactly like rx_invert. */
    .tx_trim_hz = 0,
};

/* ---------------------------------------------------------------- presenting a call as D-STAR */
#define FV_CALL_GAP  19200u              /* 0.4 s at 48 kHz without a voice frame: the call is over                  */
#define FV_ID_RECENT 48000u              /* an id heard within 1 s belongs to this call                              */
#define FV_ID_WAIT   24000u              /* start without ids after 0.5 s of voice                                   */
#define FV_CS_WAIT   9600u               /* 0.2 s for the ARM's call sign answer (it takes one 5 ms tick plus the
                                          * idle work's fv_stat write-back); then MY keeps the number                */
/* The D-STAR signal's peak, as the test calls of emulator chapter 16 / 23. Negative: the hook sees band A's samples
 * after 0x11805700 has flipped their sign (emulator chapter 16), and fv_dstar.h writes the polarity of the McASP
 * input. */
#define FV_DS_LEVEL  (-0.3f)
static struct fvd_tx D;
static int pres_mode;
static uint32_t pres_msg_t;
static uint32_t cs_id, cs_since;     /* the caller whose call sign we wait for (0 = none), and since when; set in
                                      * the idle work's first call, because .far is not cleared at load */

/* ---------------------------------------------------------------- settings */
/* The Frank settings block: 16 bytes of the ARM's settings store (RAM 0xC0C00000, flash and .d74 file: emulator
 * chapter 11; a .d74 file is this store behind a 0x100-byte header), at store offset 0x00FF0, the end of a 0xFF tail
 * after the first settings structure. Emulator chapter 30: bytes there go from a .d74 file through Menu 810 into
 * flash and RAM and back out with Menu 800 (0x4CEF0, tried first, is in a chunk Menu 810 does not load).
 * tools/frankcfg.py writes it into a .d74 file; src/fv_pick.h has the layout and every rule.
 *   +0 'F' 'V'  +2 version 1  +3 flags: bit 0 Frank Mode receives, bit 1 Frank Mode transmits
 *   +4 DMR timeslot (1 or 2) when neither the route nor the call heard gives one
 *   +5 receive polarity (1 normal, 2 inverted, anything else = FV_RX_INVERT_DEFAULT)
 *   +6 dmr_tx_adj (int16, 48 kHz samples)  +8 own DMR id, also P25's unless the extension gives one (uint32;
 *      0, 0xFFFFFFFF or above 24 bits = not set)
 *   +12 tx_trim_hz (int16, Hz, + = transmit higher; 0xFFFF = none), the digital transmit frequency trim of
 *      docs/TRIM.md - Frank key-ups only, never FM and never stock D-STAR     +14 reserved (0xFF)
 *   +15 check: the 16 bytes sum to 0 (mod 256)
 * Part B's 80-byte extension below it (store 0x00FA0) holds the talkgroups, the P25 / NXDN ids and the channel
 * parameters (src/fv_pick.h FVP_E_*). No block (no magic): receive and transmit on. A block that fails its check:
 * receive on, transmit OFF (a damaged block must not let the radio send in a mode the owner did not choose). An id
 * that is not set is missing information: Frank Mode does not transmit DMR / P25 / NXDN without one (spec change 15;
 * the built-in id is no longer sent). */
#define FV_SET_ADDR 0xC0C00FF0u
#define KW_L2IBAR   ((volatile uint32_t *)0x01844018u)
#define KW_L2IWC    ((volatile uint32_t *)0x0184401Cu)
static volatile int set_rx = 1, set_tx = 1;
/* The ARM writes the settings store in DDR, which the DSP caches: drop any cached copy of the 128 bytes at a (L2 and
 * L1D) before reading. Interrupts off: the idle work and the type-2 handler both call it, and the IBAR / IWC pair is
 * one. Shared RAM (0x80000000-0x8001FFFF: the mailbox, the band blocks, the transmit header) needs none: the Kenwood
 * program's MAR settings leave it uncached on the DSP side (emulator chapter 16), and its own code reads it without
 * any cache operation. */
static void fv__l2inv(uint32_t a)
{
    unsigned csr = _disable_interrupts();
    *KW_L2IBAR = a & ~127u;
    *KW_L2IWC = 32u;
    while (*KW_L2IWC) ;
    _restore_interrupts(csr);
}
/* part B: the settings extension (store 0x00FA0, src/fv_pick.h) and the ARM patch's runtime word (0xC016E020) */
#define FV_EXT_ADDR  (FVP_SET_RAM + FVP_EXT_OFF)          /* 0xC0C00FA0: same 128-byte L2 line as the v1 block      */
#define KW_L2WBAR    ((volatile uint32_t *)0x01844000u)
#define KW_L2WWC     ((volatile uint32_t *)0x01844004u)
#define FV_CPU_HZ    288000000u                           /* the DSP program's SYS/BIOS CPU frequency (TSCL rate)   */
#define FV_RECENT    480000u                              /* "a call heard just now": 10 s of E.now (48 kHz samples) */
/* the parsed settings, one copy per context. icfg: the idle work's (receive flag, fv_pub). fv_kcfg / ksnap: the key-up
 * handler's own read; static storage because that handler runs on a stock task's stack of unknown size. The idle work
 * reads fv_kcfg's timeslot / adjustment only at the transmit start, interrupts off (fv__tx_idle). fv_kcfg is global
 * only so the map names it: the emulator test reads the key-up's own parse result there (0 bytes of code; a fv_stat
 * word written at key-up cost 260 bytes through the inliner). */
static struct fvp_cfg icfg;
struct fvp_cfg fv_kcfg;
static uint8_t ksnap[FVP_SAVE_LEN];
/* the ARM patch: 0 = no header "FVA1"; else 0x100 | the band-A runtime byte. One word, read and stored with
 * interrupts off, so the idle work cannot store an older value over key-up's. */
static volatile int arm_w;
/* the last call heard (src/fv_pick.h fvp_recent) and the last channel change. Written only in the idle work (the
 * receive path's context: fv_work writes E.heard), each pair with interrupts off, so the key-up handler can copy a
 * consistent pair; the idle work ages them on every idle call (fv__recent_idle). */
static struct fvp_heard rh;
static int rh_mode; static uint32_t rh_t;                 /* the E.heard entry rh was last copied from               */
static uint32_t chan_t;                                   /* E.now at the last channel change (lock cleared)        */
static int chan_set;
static uint8_t key_v[4];                                  /* the last key-up: mode, how, need, Frank took it        */
static uint32_t keyups;
/* the DSP -> ARM structure (src/fv_pick.h); zero until fv__publish, its own 128-byte line */
#pragma DATA_SECTION(fv_pub, ".fvpub")
#pragma DATA_ALIGN(fv_pub, 128)
volatile struct fvp_pub fv_pub;
#if FV_CW
/* Immediately after fv_pub in the same section, so it lands at FVC_PUB_ADDR (0xC209FF20) and the one
 * fv__l2wb that publishes fv_pub's line carries this with it. Checked against FVC_PUB_ADDR at run time in
 * fv__cw_init rather than asserted here: the linker, not the compiler, decides where a section goes. */
#pragma DATA_SECTION(fvc_pub, ".fvpub")
#pragma DATA_ALIGN(fvc_pub, 8)
volatile struct fvc_pub fvc_pub;

static struct cw_tone cwt;          /* the detector: fed from the converter, 24 McASP words at a time      */
static uint32_t cw_pub_at;          /* cwt.seq at the last publish, so the window count cannot go stale    */
static uint16_t cw_filt_seq;        /* the ARM's fvc_cfg.seq we last installed; 0 = none yet               */
#endif

/* write fv_pub's line back to DDR so the ARM sees it (a no-op if the program's MAR leaves DDR uncached) */
static void fv__l2wb(uint32_t a)
{
    unsigned csr = _disable_interrupts();
    *KW_L2WBAR = a & ~127u;
    *KW_L2WWC = 32u;
    while (*KW_L2WWC) ;
    _restore_interrupts(csr);
}
/* WIRES-X receive (src/fv_wx.h): one Data FR frame into the ARM's ring - its FICH, and for a communications frame
 * both data channels with their CRC results. The ARM reassembles and parses (arm/patch/fv_wx.c). The ring is the
 * ARM image's; no magic there (an older ARM patch) means nothing is written. The DSP is the ring's only writer, so
 * its cached copy of `wr` is the true one and needs no invalidate; every write goes back to DDR at once. */
static void fv__wx_rx(const float *s, const uint8_t *f4)
{
    volatile struct fvw_rx *x = (volatile struct fvw_rx *)FVW_RX_ADDR;
    if (x->magic != FVW_RX_MAGIC) return;
    uint32_t w = x->wr;
    struct fvw_slot *q = (struct fvw_slot *)&x->s[w % FVW_RING];
    q->fi = f4[0] >> 6; q->bn = f4[0] & 3u;                        /* the FICH fields (dv_ysf.h ysf_fich_unpack) */
    q->bt = f4[1] >> 6; q->fn = (f4[1] >> 3) & 7u; q->ft = f4[1] & 7u;
    q->dgid = f4[3] & 0x7Fu; q->ok = 0;
    for (int c = 0; c < 2 && q->fi == YSF_FI_COMM; c++)             /* one call site: one copy of the decoder */
        if (ysf_dch_decode(s, 72 * c, 72, c ? q->d2 : q->d1, 0) == 0) q->ok |= (uint8_t)(1u << c);
    q->n = w;
    q->chk = fvw_slot_chk(q);
    fv__l2wb((uint32_t)q);
    x->wr = w + 1;
    fv__l2wb(FVW_RX_ADDR);
}
/* WIRES-X transmit: at a YSF key-up, the ARM's armed command - FVW_TX_MAX frames at most, each already coded for the
 * air - becomes this transmission (src/fv_engine.h fv__tx_hdr). Only a whole block is taken: even seq, a frame count
 * in range and the check word over every byte of it. The ack tells the ARM to disarm, so one press sends once. */
static void fv__wx_take(void)
{
    const volatile struct fvw_tx *t = (const volatile struct fvw_tx *)FVW_TX_ADDR;
    volatile struct fvw_rx *x = (volatile struct fvw_rx *)FVW_RX_ADDR;
    const volatile uint8_t *f = (const volatile uint8_t *)t->f;      /* all FVW_TX_MAX rows, as bytes */
    uint32_t a, seq, n, sum = 0;
    for (a = FVW_TX_ADDR; a < FVW_TX_ADDR + sizeof(struct fvw_tx); a += 128u) fv__l2inv(a);
    seq = t->seq; n = t->n;
    if (t->magic != FVW_TX_MAGIC || x->magic != FVW_RX_MAGIC || (seq & 1u) || !n || n > FVW_TX_MAX) return;
    for (a = 0; a < n * FVW_FRAME; a++) sum += f[a];
    if (t->chk != fvw_tx_chk(seq, n, sum)) return;
    E.wx = f; E.wx_n = (int)n;
    x->ack = seq;
    fv__l2wb(FVW_RX_ADDR);
}
#if FV_CW
/* Publish the detector's windows. Written like fv__publish: seq odd while the fields change, even when they
 * are consistent, and one write-back at the end - the same 128-byte line as fv_pub, so it costs no extra cache
 * traffic beyond its own.
 *
 * Every 8 windows (32 ms), not every window - about 31 write-backs a second instead of 250.
 *
 * 8 and not 16, because the reader's worst-case staleness is its own poll interval PLUS this one, against a
 * ring of 32 windows (128 ms). Publishing every 16 left the ARM only 64 ms, and tests/cwpub_test.c measured
 * that cliff: at a 100 ms poll the decode came back "5S 5I" instead of "CQ DE N0CALL K". At 8 the ARM has
 * 96 ms to play with, which a periodic hook can meet without being heroic. */
/* The ARM's filter, if it has changed. The pitch is the radio's own Menu 170 and the ARM turns it into nine
 * coefficients (src/fv_cwcoef.h) because computing them here needs cosf - 864 bytes on a module with 425
 * free. Watch `seq`, not the coefficients: comparing nine floats on every idle call to notice a change that
 * happens when somebody opens a menu would be absurd.
 *
 * Installing resets the detector's accumulators, so it is done only on a real change. The ARM writes `seq`
 * LAST and cleans the line, so a seq we can see has coefficients behind it. */
static void fv__cw_filter(void)
{
    fv__l2inv(FVC_CFG_ADDR);
    const volatile struct fvc_cfg *c = (const volatile struct fvc_cfg *)FVC_CFG_ADDR;
    if (c->magic != FVC_CFG_MAGIC || c->seq == cw_filt_seq || !c->seq) return;
    float k[CW_TONE_COEFFS];
    for (int i = 0; i < CW_TONE_COEFFS; i++) {
        union { uint32_t u; float f; } v;
        v.u = c->k[i];
        k[i] = v.f;
    }
    cw_tone_set(&cwt, k);
    cw_filt_seq = c->seq;
    fvc_pub.pitch10 = (uint8_t)(c->pitch_hz / 10u);
    cw_pub_at = cwt.seq;            /* the ring restarted: do not publish a window count that ran backwards */
}

static void fv__cw_publish(void)
{
    if (fvc_pub.magic != FVC_PUB_MAGIC) return;         /* the linker moved the block: publish nothing       */
    uint32_t w = cwt.seq;
    if (w - cw_pub_at < 8) return;
    fvc_pub.seq++;                                      /* odd: being written                               */
    for (int i = 0; i < FVC_RING; i++) fvc_pub.ring[i] = cwt.ring[i];
    fvc_pub.windows = w;
    fvc_pub.seq++;                                      /* even: complete                                   */
    cw_pub_at = w;
    fv__l2wb((uint32_t)&fv_pub);                        /* one line carries fv_pub and fvc_pub together      */
}
#endif
/* the ARM patch's header and band-A runtime byte (one 128-byte line, 0xC016E000-0xC016E07F) */
static void fv__arm_read(void)
{
    fv__l2inv(FVP_ARM_HDR);
    unsigned csr = _disable_interrupts();
    int w = *(volatile const uint32_t *)FVP_ARM_HDR == FVP_ARM_MAGIC ? 0x100 | *(volatile const uint8_t *)FVP_ARM_RT : 0;
    arm_w = w;
    _restore_interrupts(csr);
    fv_stat.arm_present = (uint32_t)(w >> 8); fv_stat.ch_rt = (uint32_t)(w & 0xFF);
}
/* the settings (v1 + extension) from DDR: one 96-byte snapshot into snap, checked and parsed once into c. v1 rules:
 * no block means rx and tx on; a bad block means rx on, tx off. Either context. */
static void fv__set_read(uint8_t *snap, struct fvp_cfg *c)
{
    fv__l2inv(FV_EXT_ADDR);                               /* 0xC0C00F80-0xC0C00FFF: extension and v1               */
    for (int i = 0; i < FVP_SAVE_LEN; i++) snap[i] = ((volatile const uint8_t *)FV_EXT_ADDR)[i];
    fvp_parse(snap + FVP_EXT_LEN, snap, c);
}
/* idle work: the receive flag, the DMR timeslot / adjustment (fv_tx_start runs here too) and what fv_pub shows. The
 * own id is not set here: key-up sets the one of the mode it transmits in (fv__tx_choice), and fv_tx_start must not
 * see it changed in between. */
static void fv__settings(void)
{
    uint8_t snap[FVP_SAVE_LEN];
    fv__set_read(snap, &icfg);
    if (icfg.state == 1) {
        E.cfg.slot = icfg.slot; E.cfg.dmr_tx_adj = icfg.adj;
        /* the transmit frequency trim (docs/TRIM.md): read here so a settings reload takes effect without a
         * restart, and read again at the key-up below so a transmission uses the value of its own read */
        E.cfg.tx_trim_hz = icfg.tx_trim_hz;
        /* receive polarity: applied to the live receiver, not just the config, because fv_init already ran */
        /* an unset byte +5 means "the build decides", not "infer": FV_RX_INVERT_DEFAULT says which. */
        int want = icfg.rx_invert ? icfg.rx_invert : FV_RX_INVERT_DEFAULT;
        if (want != E.cfg.rx_invert) { E.cfg.rx_invert = want; dv_rx_set_pol(&E.rx, want); }
    }
    set_rx = icfg.rx; set_tx = icfg.tx;
    fv_stat.set_reads++;
    fv_stat.set_state = (uint32_t)icfg.state; fv_stat.set_flags = snap[FVP_EXT_LEN + 3]; fv_stat.ext_ok = (uint32_t)icfg.ext_ok;
    fv_stat.set_slot = (uint32_t)E.cfg.slot; fv_stat.set_id = icfg.own[FVP_DMR];
    /* set_adj carries BOTH int16 settings fields: low half dmr_tx_adj (+6..+7), high half tx_trim_hz (+12..+13).
     * .fvstat is full at 96 words and cannot grow (see the note on dmr_pol), so a `set_trim` word is not
     * available; packing is the repurpose. With no trim set the word reads exactly as it always did, because
     * dmr_tx_adj is an int16 and the high half is then zero. tools/fkcat.py splits it (field kind ":h"). */
    fv_stat.set_adj = (int32_t)(((uint32_t)E.cfg.tx_trim_hz << 16) | ((uint32_t)E.cfg.dmr_tx_adj & 0xFFFFu));
    fv__arm_read();
}

static int fv__str(char *o, int n, const char *s) { int i = 0; for (; i < n && s[i]; i++) o[i] = s[i]; return i; }
static int fv__dec(char *o, int n, uint32_t v)
{
    char t[10]; int k = 0, i = 0;
    do { t[k++] = (char)('0' + v % 10u); v /= 10u; } while (v && k < 10);
    for (; i < n && k; i++) o[i] = t[--k];
    return i;
}
static int fv__hex3(char *o, uint32_t v)
{ for (int i = 0; i < 3; i++) o[i] = "0123456789ABCDEF"[(v >> (8 - 4 * i)) & 15]; return 3; }

/* the header's fields (NUL-terminated) and the message for the call heard in mode m (docs/ROUTES.md): RPT1 = the
 * route string of the call, RPT2 = the Frank mark, UR = its destination, MY = the caller cut to 8 characters, the
 * message = mode, the full caller and destination ("DMR 3112345>TG91", "YSF N0CALL/12>ALL") */
struct fv_names { char my[9], ur[9], rpt1[9], rpt2[9], sfx[5], msg[21]; };
static void fv__names(int m, struct fv_names *x)
{
    const struct fv_heard *h = &E.heard[m];
    static const char *const sfx[6] = { "", "DMR", "P25", "NXDN", "YSF", "M17" };
    char src[12], dst[12];
    int n;
    for (int i = 0; i < (int)sizeof *x; i++) ((char *)x)[i] = 0;
    for (int i = 0; i < 12; i++) src[i] = dst[i] = 0;
    fv__str(x->sfx, 4, sfx[m]);
    if (m == DV_MODE_YSF || m == DV_MODE_M17) {
        if (!fv__str(src, 11, h->src_call)) src[0] = '?';
        if (!fv__str(dst, 11, h->dst_call)) fv__str(dst, 11, m == DV_MODE_M17 ? "ALL" : "CQCQCQ");
    } else {
        if (h->src) fv__dec(src, 11, h->src); else src[0] = '?';
        fv_route_fmt_ur(dst, h->dst, h->group || !h->dst);
    }
    fv__str(x->my, 8, src);
    fv__str(x->ur, 8, dst);
    fv_route_fmt(x->rpt1, m, h->slot, h->cc, h->nac, h->ran, h->dgid, h->can);
    fv__str(x->rpt2, 8, FV_ROUTE_MARK);
    n = fv__str(x->msg, 20, x->sfx);
    if (n < 20) x->msg[n++] = ' ';
    n += fv__str(x->msg + n, 20 - n, src);
    if (n < 20) x->msg[n++] = '>';
    fv__str(x->msg + n, 20 - n, dst);
}

/* Caller ID step (d): 1 = keep waiting for the ARM's answer for `id`; 0 = make the header now, with MY replaced
 * by the call sign when the ARM has one (src/fv_csb.h). Only fv__start calls it. */
static int fv__csign(uint32_t id, char *my)
{
    const volatile struct fvs_csb *b = (const volatile struct fvs_csb *)FVS_CSB_ADDR;
    fv__l2inv(FVS_CSB_ADDR);
    if (!fvs_csb_take(b->magic, b->seq, b->id, b->w[0], b->w[1], b->chk, id, my)) {
        if (cs_id != id) { cs_id = id; cs_since = E.now; }
        if (E.now - cs_since < FV_CS_WAIT) return 1;
    }
    cs_id = 0;
    return 0;
}

/* Make the header of the call heard in mode m and start presenting it, unless fv__csign says to wait (then D stays
 * idle and the next block asks again).
 * Once per call, so out of line and compiled for size. Written inline in fv__present, step (d) cost 1,320 bytes of
 * FVDDR in the CW receiver build: cl6x re-decided inlining across the file (ysf__cc_dec copied into dv__ysf_frame,
 * fvd_message split out). Out of line it costs 552 in both builds, all of it in the functions step (d) touched
 * (--gen_func_subsections, docs/LESSONS.md 2026-12-19). */
static void fv__start(int m)
{
    struct fv_names x;
    uint32_t id = E.heard[m].src;
    fv__names(m, &x);
    /* Caller ID step (d): the ARM's call sign for this id goes into MY (src/fv_csb.h). The header is made once, so
     * wait for the ARM's answer - bounded by FV_CS_WAIT, the voice waiting in the speaker FIFO meanwhile - and with
     * no answer by then, MY keeps the number. No ARM block (an older ARM patch): no wait. NXDN (2026-12-22): the
     * same, keyed apart from DMR / P25 (fvs_csb_key: the NXDN registry is a separate numbering). */
    if (m >= DV_MODE_DMR && m <= DV_MODE_NXDN && id && fv__csign(fvs_csb_key(m == DV_MODE_NXDN, id), x.my)) return;
    fvd_begin(&D, x.rpt2, x.rpt1, x.ur, x.my, x.sfx, x.msg);
    pres_mode = m; pres_msg_t = E.now;
    fv_stat.pres_calls++;
    for (int i = 0; i < 41; i++) fv_stat.hdr[i] = (char)D.hdr[i];
}

/* once per band A block, in the Swi: returns the samples for the stock receiver */
static const float *fv__present(const float *air)
{
    static int v_on; static uint32_t v_since;
    static float syn[24];
    int m = E.last_mode;
    if (D.state == FVD_IDLE) {
        /* Start on voice, once the ids are known: a D-STAR header can't change during the call, and NXDN brings
         * its ids in the SACCH a few frames after the first voice. At most FV_ID_WAIT after the voice began, start
         * anyway (the voice waits in the speaker FIFO). */
        int voice = m >= DV_MODE_DMR && m <= DV_MODE_M17 && E.heard[m].valid && E.now - E.heard[m].tv < FV_CALL_GAP;
        if (!voice) { v_on = 0; cs_id = 0; }
        else if (!v_on) { v_on = 1; v_since = E.now; }
        if (voice && ((E.heard[m].ti && E.now - E.heard[m].ti < FV_ID_RECENT) || E.now - v_since >= FV_ID_WAIT)) {
            fv__start(m);                            /* or, for a DMR / P25 / NXDN call, wait for its call sign */
        }
    } else if (D.state == FVD_VOICE && !D.stop) {
        uint32_t gap = E.now - E.heard[pres_mode].tv;    /* voice, not any frame (fv_heard.tv) */
        if (m != pres_mode || (gap > FV_CALL_GAP && (!E.spk_run || FV_RN(&E.spk) == 0)))
            fvd_stop(&D);                            /* over (or another mode took over): the end pattern next     */
        else if (E.now - pres_msg_t >= 48000u) {     /* once a second: the message, with the ids known by now       */
            struct fv_names x;
            fv__names(pres_mode, &x);
            fvd_message(&D, x.msg);
            pres_msg_t = E.now;
        }
    }
    /* pres_state: D's state (FVD_IDLE..FVD_TAIL, 0-4), or 5 while a DMR / P25 / NXDN header waits for its call sign */
    fv_stat.pres_state = cs_id ? 5u : (uint32_t)D.state; fv_stat.pres_frames = D.nframe;
    if (D.state == FVD_IDLE) return air;
    fvd_samples(&D, syn, 24, FV_DS_LEVEL);
    return syn;
}

void fv_hook_rx(void *a4, void *b4, void *a6, void *b6, float *buf)
{
    uint32_t obj = (uint32_t)a4 - 0x1298u;
    if (obj == FV_OBJ_A) {
        fv_stat.blocks[0]++;
        if (fv_stat.inited && (set_rx || D.state != FVD_IDLE)) {   /* receive off: finish a presented call, then stock */
            /* not while we transmit: the samples are worthless (the radio is not listening) and queueing them
             * makes fv_work pay for five receivers at the one moment the modulation cannot wait */
            if (set_rx && E.tx_state == FV_TX_IDLE) fv_rx_f32(&E, buf, 32768.f, 0, 24);
            fv_orig_gmsk(a4, b4, a6, b6, (float *)fv__present(buf));
            return;
        }
    } else if (obj == FV_OBJ_B) fv_stat.blocks[1]++;
    else fv_stat.other++;
    fv_orig_gmsk(a4, b4, a6, b6, buf);
}

/* ---------------------------------------------------------------- E4: transmit */
/* Type-2 commands (ARM -> DSP, the DV transmitter; emulator chapters 14, 27). The type-2 dispatcher 0x11806568 calls
 * the handler from the table 0x8000D0F8 like a function; lnk_hook.cmd points three entries at the functions below,
 * which call the stock handlers. 0x01 [0] / [1]: transmit / receive; 0x04 [1]: start (header at 0x80000644);
 * 0x22: PTT released (the stock transmitter sends its end pattern, then A2). */
#define KW_T2_01   0x80004F20u
#define KW_T2_04   0x80004F60u
#define KW_T2_22   0x80004E60u
#define KW_T2_ARG  ((volatile uint8_t *)0x80000004u)
#define KW_TXHDR   ((volatile const char *)0x80000644u)   /* flags[3], RPT2, RPT1, UR, MY (8 characters each)     */
#define KW_BAND_A  0x80000C00u                            /* band A's block in shared RAM: +0 mode, 0 FM, 2 DV    */
#define KW_TX_MODE 0x80000624u                            /* the transmitting band's mode (ARM 0xC00A7874)        */
/* Type-4 command table (band A, 0x8000D278): 0x01 comes with every VFO step, MODE, MR and memory step (emulator
 * chapter 28); lnk_hook.cmd points its entry at fv_t4_01. */
#define KW_T4_01   0x80005120u
/* A handler only queues its work: it stores the work function in 0x8000CA64 and copies the message to 0x11820748
 * (0x800060e0, 0x800053e0); the EDMA Swi (0x11814E20, via 0x1181FC60 -> 0x80002AA0) runs the work in its next
 * block when bit 7 of the copy's first byte is set, then clears that bit and bit 7 of the mailbox byte 0x80000000
 * and raises CHIPSIG (the acknowledgement). The dispatcher copies the mailbox word to 0x11820748 again after every
 * handler returns (0x118065e0), so a handler can't clear the bit; the hold sits in the runner instead (fv_runwork,
 * patched into the trampoline 0x1181FC60): while 0x22 is held the runner is skipped, the message stays pending and
 * unacknowledged, as if the DSP were slow. */
#define KW_RUNWORK 0x80002AA0u
#define KW_MSGCOPY ((volatile uint8_t *)0x11820748u)
#define KW_TXBUF_A ((volatile uint32_t *)0x118286F0u)   /* McASP transmit buffer halves (0x11815120)             */
#define KW_TXBUF_B ((volatile uint32_t *)0x11828870u)
typedef void (*kw_fn)(void);

volatile uint32_t fv_tx_force;           /* tests: 1-5 = transmit in this mode, whatever was heard (dsprun -E)     */
static volatile int tx_mode;
static volatile struct fv_txflags TX;                 /* override, engine start / stop, the held 0x22 (fv_txgate.h)  */
static struct fv_txgate G;                            /* the transmit gate; changed with interrupts off             */
static void fv__gate_stat(void)
{
    fv_stat.gate_state = (uint32_t)G.state; fv_stat.gate_why = (uint32_t)G.why; fv_stat.enc_delay = G.enc_delay;
}

static volatile int lock_clear_req;
static volatile uint32_t rx_back_t, rx_back;          /* converter block of the last return to receive (0x01 [01]) */
#define FV_RXBACK_BLOCKS 400u                         /* 0.2 s: the ARM's set-up after a transmission comes in 50 ms */
/* A transmission the module did not take (APRS beacon or message ack, an FM key-up, a stock voice PTT). Its own
 * set-up after the transmission is a type 4 0x01 as well, and an APRS transmission never sends type 2 0x01 [01],
 * so rx_back is not armed for it and the type-4 0x01 would clear the Frank lock: with auto beaconing or messaging
 * the auto-match lock was lost at every beacon (TH-D74 chapter 38, APRS finding 2). Armed at a refused key-up and
 * spent by the first type-4 0x01 after it; cleared by a normal return to receive, which arms rx_back instead. */
static volatile uint32_t tx_other;

/* the idle work (the context that writes E.heard): copy a new call into rh, then age rh and the channel change. It
 * runs on every idle call (every few ms, at least once a second), so a stale call is cleared long before the clock
 * difference reaches 2^31. Returns the mode heard recently. */
static int fv__recent_idle(void)
{
    int m = E.last_mode;
    if (m >= DV_MODE_DMR && m <= DV_MODE_DSTAR && (m != rh_mode || E.heard[m].t != rh_t)) {
        rh_mode = m; rh_t = E.heard[m].t;
        unsigned csr = _disable_interrupts();
        rh.mode = m; rh.t_last = rh_t;
        _restore_interrupts(csr);
    }
    uint32_t now = E.now;
    unsigned csr = _disable_interrupts();                 /* the key-up handler copies these pairs                  */
    fvp_chan_age(&chan_set, chan_t, now, FV_RECENT);
    int r = fvp_recent(&rh, chan_t, chan_set, now, FV_RECENT);
    _restore_interrupts(csr);
    return r;
}
/* the key-up handler (another context): a copy of rh and the channel change, so it never writes rh itself */
static int fv__recent_keyup(void)
{
    unsigned csr = _disable_interrupts();
    struct fvp_heard h = rh; uint32_t ct = chan_t; int cs = chan_set;
    _restore_interrupts(csr);
    return fvp_recent(&h, ct, cs, E.now, FV_RECENT);
}
/* the mode to answer in (spec section 2, src/fv_pick.h fvp_choose): the route (a Frank memory, a DR entry, or the
 * ARM picker's VFO / memory pick); on the VFO a call heard in the last 10 s wins; without a route, a call heard in
 * the last 10 s, else the lock; else 0 (stock D-STAR). 0 too when the mode lacks required information (the ARM gate
 * refuses such a PTT first). */
static int fv__tx_choice(const struct fvp_cfg *c)
{
    struct fvp_in in;
    int w = arm_w;
    in.route_mode = E.route.fixed ? E.route.mode : 0;
    in.rt = (w & 0x100) ? w : 0;                         /* bit 8: the ARM patch published one at all */
    in.lock_mode = E.lock_mode;
    in.recent_mode = fv__recent_keyup();
    struct fvp_out o = fvp_choose(&in);
    if (fv_tx_force >= DV_MODE_DMR && fv_tx_force <= DV_MODE_M17) { o.how = FVP_HEARD; o.mode = (int)fv_tx_force; }
    /* a reply uses the call's parameters, not a Frank route's (which a VFO reply overrides). A plain DV channel's UR
     * destination (e.g. TG3100) stays: Auto answers to it (docs/ROUTES.md) */
    if (o.how == FVP_HEARD && E.route.fixed) fv_route_clear(&E.route);
    int need = o.mode ? fvp_cfg_missing(c, o.mode, o.how == FVP_ROUTE ? FVP_SRC_ROUTE : FVP_SRC_HEARD, E.route.dest)
                      : FVP_NEED_OK;
    fv_stat.ch_how = (uint32_t)o.how; fv_stat.ch_need = (uint32_t)need; fv_stat.ch_recent = (uint32_t)in.recent_mode;
    key_v[0] = (uint8_t)o.mode; key_v[1] = (uint8_t)o.how; key_v[2] = (uint8_t)need;
    if (!o.mode || need) return 0;
    int idm = o.mode <= DV_MODE_NXDN;                    /* DMR / P25 / NXDN: an own id and a numeric destination  */
    if (idm) E.cfg.id = c->own[o.mode];                  /* not 0: fvp_cfg_missing checked it                       */
    if (o.how == FVP_ROUTE && !E.route.dest) {           /* the route's UR gives none: the Frank menu's            */
        if (idm && c->dst[o.mode]) { E.route.dest = 1; E.route.dst = c->dst[o.mode]; E.route.group = c->group[o.mode]; }
        else if (o.mode == DV_MODE_M17 && c->m17[0]) {
            for (int k = 0; k < 9; k++) E.route.to[k] = c->m17[k];
            E.route.dest = 1;
        }
    }
    return o.mode;
}
/* key-up: the channel's route from the transmit header */
static void fv__route_read(void)
{
    char rpt2[8], rpt1[8], ur[8];
    for (int i = 0; i < 8; i++) { rpt2[i] = KW_TXHDR[3 + i]; rpt1[i] = KW_TXHDR[11 + i]; ur[i] = KW_TXHDR[19 + i]; }
    for (int i = 0; i < 8; i++) { fv_stat.route_hdr[i] = rpt1[i]; fv_stat.route_hdr[8 + i] = rpt2[i]; fv_stat.route_hdr[16 + i] = ur[i]; }
    fv_route_parse(rpt1, rpt2, ur, &E.route);
    fv_stat.route_mode = (uint32_t)E.route.mode; fv_stat.route_fixed = (uint32_t)E.route.fixed;
    fvg_set_call(E.cfg.call, KW_TXHDR + FVG_TXHDR_MY, CFG.call);   /* YSF / M17 source: MY, else the default        */
    for (int i = 0; i < 12; i++) fv_stat.my_call[i] = i < 10 ? E.cfg.call[i] : 0;
}
/* key-up: band A's mode and the transmission's (fv_txgate.h (a), (b)); shared RAM, uncached (see fv__l2inv) */
static int fv__band_a_dv(void)
{
    uint32_t m = *(volatile const uint8_t *)KW_BAND_A;
    fv_stat.band_a_mode = m;
    return m == 2u;
}
static int fv__tx_dv(void)
{
    uint32_t m = *(volatile const uint8_t *)KW_TX_MODE;
    fv_stat.tx_rec_mode = m;
    return m == 2u;
}

/* type 4 command 0x01 (band A): a channel change. The lock is cleared in the idle work (it shares the engine). */
void fv_t4_01(void)
{
    fv_stat.t4_01++;
    if (rx_back && fv_stat.conv_calls - rx_back_t < FV_RXBACK_BLOCKS) fv_stat.t4_after_tx++;
    else if (tx_other) fv_stat.t4_after_other++;               /* the set-up after a transmission of its own     */
    else lock_clear_req = 1;
    rx_back = 0; tx_other = 0;
    ((kw_fn)KW_T4_01)();
}

void fv_t2_01(void)
{
    uint8_t a = *KW_T2_ARG;
    fv_stat.tx_cmds++; fv_stat.tx_last = 0x0100u | a;
    if (a == 1) {                                     /* back to receive                                          */
        unsigned csr = _disable_interrupts();
        fvg_end(&G);
        int let = fvt_rx_back(&TX);                    /* stock; the transmitter stopped; a held release goes    */
        _restore_interrupts(csr);
        fv__gate_stat();
        rx_back_t = fv_stat.conv_calls; rx_back = 1; tx_other = 0;
        if (let) fv_stat.rel22 += 0x10000u;            /* never drop it                                          */
    }
    ((kw_fn)KW_T2_01)();
}
/* key-up: choose the mode; the gate decides whether Frank Mode takes the transmission (on trial until the vocoder's
 * first encode command, fv__gate_encode) */
void fv_t2_04(void)
{
    key_v[0] = key_v[1] = key_v[2] = 0;
    int dv = 0, txdv = 0;
    /* the settings and the ARM runtime word fresh at every key-up (spec 3.2): a change just before PTT (Frank TX
     * off, a new id or talkgroup, VFO <-> memory) counts. The transmit flag and the choice come from this one read. */
    int tx = 0;
    if (fv_stat.inited) {
        fv__set_read(ksnap, &fv_kcfg); tx = fv_kcfg.tx;
        fv__arm_read(); fv__route_read(); dv = fv__band_a_dv(); txdv = fv__tx_dv();
    }
    int m = tx ? fv__tx_choice(&fv_kcfg) : 0;
    fv_stat.tx_cmds++; fv_stat.tx_last = 0x0400u | *KW_T2_ARG; fv_stat.gate_mode = (uint32_t)m;
    unsigned csr = _disable_interrupts();
    tx_mode = m;
    int on = fvg_keyup(&G, m, dv, txdv, fv_stat.conv_calls), let = 0;
    key_v[3] = (uint8_t)on; keyups++;
    if (on) fvt_take(&TX);
    else let = fvt_give_back(&TX);                    /* refused: nothing left over from an earlier transmission */
    _restore_interrupts(csr);
    if (let) fv_stat.rel22++;
    if (!on) tx_other = 1;                            /* stock transmits: its type-4 0x01 is not a channel change */
    fv_stat.tx_mode = on ? (uint32_t)m : 0u;
    if (on) fv_stat.gate_frank++; else if (m) fv_stat.gate_stock++;
    fv__gate_stat();
    ((kw_fn)KW_T2_04)();
}
/* publish the state the ARM patch's PTT gate and picker read (src/fv_pick.h struct fvp_pub), when it changed. Idle
 * work only. */
static void fv__publish(int recent)
{
    uint8_t v[12];
    v[0] = (uint8_t)(set_tx && *(volatile const uint32_t *)0x8000D108u == (uint32_t)&fv_t2_04);   /* full image */
    v[1] = (uint8_t)E.lock_mode; v[2] = (uint8_t)recent; v[3] = (uint8_t)fv_stat.set_state;
    int w = arm_w;
    v[4] = (uint8_t)icfg.ext_ok; v[5] = (uint8_t)w; v[6] = (uint8_t)(w >> 8); v[7] = 0;
    unsigned csr = _disable_interrupts();                 /* the key-up handler writes these: one consistent copy    */
    for (int i = 0; i < 4; i++) v[8 + i] = key_v[i];
    uint32_t ku = keyups;
    _restore_interrupts(csr);
    volatile uint8_t *p = &fv_pub.tx;
    int ch = fv_pub.magic != FVP_PUB_MAGIC || fv_pub.keyups != ku;
    for (int i = 0; i < 12; i++) if (p[i] != v[i]) ch = 1;
    if (!ch) return;
    fv_pub.seq++;                                         /* odd: being written (src/fv_pick.h, the ARM retries)     */
    for (int i = 0; i < 12; i++) p[i] = v[i];
    fv_pub.keyups = ku; fv_pub.magic = FVP_PUB_MAGIC;
    fv_pub.seq++;                                         /* even: complete                                          */
    fv_stat.pub_seq = fv_pub.seq;
    fv__l2wb((uint32_t)&fv_pub);
}
/* an encode command (vocoder task): confirms Frank Mode's transmission, or gives it back when it comes too late */
static void fv__gate_encode(void)
{
    unsigned csr = _disable_interrupts();
    int ev = fvg_encode(&G, fv_stat.conv_calls), let = 0;
    if (ev == FVG_EV_REVERT) let = fvt_give_back(&TX);
    _restore_interrupts(csr);
    if (ev == FVG_EV_REVERT) { fv_stat.tx_mode = 0; fv_stat.gate_revert++; fv_stat.rel22 += (uint32_t)let; }
    if (ev != FVG_EV_NONE) fv__gate_stat();
}
void fv_t2_22(void)
{
    fv_stat.tx_cmds++; fv_stat.tx_last = 0x2200u;
    unsigned csr = _disable_interrupts();
    int held = fvt_ptt_release(&TX);                  /* Frank Mode transmits: queue the stock end, but held back */
    _restore_interrupts(csr);                         /* (fv_runwork, fv__tx_release)                             */
    ((kw_fn)KW_T2_22)();
    if (held) fv_stat.held22++;
}

/* in the EDMA Swi (the converter): let the held PTT release run once the transmission has ended (terminator sent,
 * modulation FIFO empty), or after FV_HOLD_MAX blocks in any case */
/* 0.65 s (was 0.5 s until 2026-12-18). The ARM waits about 0.7 s for A2, then switches to receive by itself
 * (docs/LESSONS.md, 2026-12-08). On the air P25's tail ends right at 0.5 s: held_blk read 942 / 1001 / 978 per key-up,
 * and the two P25 key-ups in ten that logged "transmission lost" had their final LDU cut tens of ms before the TDU
 * (docs/ONAIR_20261218.md section 2). The hold is let go the moment the ring is empty, so a longer ceiling costs a
 * mode that finishes early nothing. Running past the ARM's own 0.7 s fails safe: the ARM switches to receive, sends
 * 0x01 [01], fvt_rx_back takes the override away and fv__tx_idle aborts - the same path a cut takes at 0.5 s today
 * (tests/txrel_test.c section 4b). */
#define FV_HOLD_MAX 1300
static void fv__tx_release(void)
{
    if (!TX.pend22) return;
    unsigned csr = _disable_interrupts();
    int let = fvt_hold_tick(&TX, E.tx_stop && !fv_tx_active(&E), FV_HOLD_MAX);
    _restore_interrupts(csr);
    if (let) fv_stat.rel22++;
}

/* the work runner (EDMA Swi, every block, before the converter): skipped while the PTT release is held */
uint32_t fv_runwork(void)
{
    if (TX.pend22 && (KW_MSGCOPY[0] & 0x80)) { fv_stat.held_blk++; return 0xFFu; }
    return ((uint32_t (*)(void))KW_RUNWORK)();
}

/* encode command (vocoder task, every 20 ms while the radio transmits DV): payload {160 mic samples at 8 kHz, output
 * frame, state byte, ...}. The speech goes to Frank Mode's encoder. */
/* Modulation queued ahead of the sample code, 24 kHz samples. 100 ms was not enough on the radio: the task was
 * spending its time on the five receivers first, and the ring ran dry about 8.5 times a second
 * (docs/ONAIR_20261211.md section 6). fv_work now fills this before any receive work and skips the receivers
 * while transmitting; the cushion goes to 200 ms as well. The release is held until the ring is empty, so this
 * also sets the worst-case tail - 200 ms, inside the 0.5 s the work runner allows and the ARM's ~0.7 s. */
#define FV_TX_AHEAD 4800                /* 200 ms */
static void fv__tx_voc(const uint32_t *p)
{
    if (!TX.override || !TX.started) return;
    const volatile int16_t *mic = (const volatile int16_t *)p[0];
    int16_t pcm[160];
    for (int i = 0; i < 160; i++) {
        pcm[i] = mic[i];
        if (fv_stat.dbg_n < FV_DBG_N && (fv_stat.dbg_n || pcm[i] > 100 || pcm[i] < -100)) fv_dbg[fv_stat.dbg_n++] = pcm[i];
    }
    fv_stat.mic_n += (uint32_t)fv_mic_write8k(&E, pcm, 160);
}

/* idle: start and stop the engine's transmitter (it shares state with fv_work) */
static void fv__tx_idle(void)
{
    if (TX.req_start) {
        unsigned csr = _disable_interrupts();         /* the converter Swi must not see it half set up            */
        TX.req_start = 0;
        if (fv_kcfg.state == 1) {                                                               /* the key-up's read */
            E.cfg.slot = fv_kcfg.slot; E.cfg.dmr_tx_adj = fv_kcfg.adj; E.cfg.tx_trim_hz = fv_kcfg.tx_trim_hz;
        }
        E.wx_n = 0;                                                   /* WIRES-X: only a YSF key-up may carry one, */
        if (fv_tx_start(&E, tx_mode) == DV_MODE_YSF) fv__wx_take();   /* and only the command armed right now      */
        TX.started = 1;
        fv_stat.tx_dst = E.txi.dst; fv_stat.tx_slot = (uint32_t)E.txi.slot;
        _restore_interrupts(csr);
    }
    /* A stop to pass on, and which KIND of stop it is.
     *
     * fvt_ptt_release (0x22) sets req_stop with the override still ours: that is an ordinary release and the
     * engine is told to wind up, tail, terminator and all. fvt_give_back / fvt_rx_back (0x01 [01], or the gate
     * reverting) sets req_stop too - `if (f->started) f->req_stop = 1` - but clears the override first, and
     * that is a different event: the converter now belongs to the stock firmware, fv_tx_f32 will not be called
     * again, and nothing queued in the engine can ever reach the air. Winding up is then not merely pointless,
     * it is the 2026-12-16 fault: in task mode fv__mod_fill is the only thing that steps the state machine and
     * it steps it only while the modulation ring has room, so a ring nobody drains freezes tx_state wherever it
     * stands - and fv_rx_f32 below runs only when tx_state is IDLE, so the radio goes deaf in all five modes
     * until it is power-cycled. See fv_tx_abort in src/fv_engine.h for the chain and tests/txrel_test.c
     * section 3 for the reproduction.
     *
     * Reusing this branch rather than polling for `!override && started` on every idle call is not only
     * tidier, it is what fits: the module had 20 bytes too little for the separate test (fv_tx_abort records
     * all four measurements). Neither the abort nor its cause is published - .fvstat is full at exactly 96
     * words - so the radio's own account of it is tx_state coming back to 0, which is the thing that broke. */
    if (TX.req_stop && TX.started) {
        TX.req_stop = 0;
        if (TX.override) fv_tx_stop(&E);
        else { fv_tx_abort(&E); TX.started = 0; }
    }
    fv_stat.tx_state = (uint32_t)E.tx_state; fv_stat.tx_voices = (uint32_t)E.tx_voices; fv_stat.tx_pad = E.tx_pad;
    fv_stat.mod_starve = E.mod_starve;   /* holes put on the air; 0 on a healthy transmission */
}

/* THE MODULE'S .far IS UNINITIALIZED AND NOTHING CLEARS IT AT DSP LOAD. The linker map says so outright
 * (".far 0 c2060760 00035fd4 UNINITIALIZED") and .cinit is zero bytes long, because the module is linked
 * --ram_model: initialized data is placed in the image at its final address and there is no startup code to
 * copy or zero anything. On 2026-12-15 fv_dbg came up holding a clean 400 Hz tone at +/-12,183, static across
 * eight seconds of reads, left in that RAM by whatever used it before the module was loaded there.
 *
 * So NO state of ours can be assumed to start at zero. The CW receiver's detector, slicer and decoder are all
 * cleared through this guard for the same reason. In the tap build two things depended on it:
 *   - arm_run, the arming counter. Garbage >= FV_CWTAP_RUN arms the capture on the very first block, whatever
 *     is on the stream. The "it armed on receiver hiss" readings of 2026-12-15 may never have been hiss.
 *   - the two meters, which are a decay and a rising latch. Started from residue, the latch can only stay at
 *     or above it, so "peak 0 means the stream is silent" was a verdict that could never be reached.
 *
 * fv_fresh is the fix: a non-zero initializer puts it in .fardata, which IS part of the image, so its value
 * on the first call after a DSP load is known. That call clears the rest and sets it to 0, so it happens once.
 * This is the only state here that may be read before it is written. */
#if FV_CWTAP || FV_CW
static uint32_t fv_fresh = 0x43575431u;       /* "FRSH" would not fit a C constant any better */
#endif
#if FV_CWTAP
static int arm_run;
#endif

#if FV_CWTAP || FV_CW
/* Called from the idle work, and from nowhere else. The converter runs in an interrupt and must not race it,
 * so the converter does not initialise anything: it simply does nothing until fv_fresh has been cleared, which
 * happens within a few milliseconds of the DSP load. That ordering is the whole reason this is a function. */
static void fv__fresh(void)
{
    if (fv_fresh != 0x43575431u) return;
#if FV_CWTAP
    arm_run = 0;
    fv_dbg[FV_CWTAP_LVL] = 0;
    fv_dbg[FV_CWTAP_PK] = 0;
#endif
#if FV_CW
    /* NO cw_tone_set HERE, deliberately. It is an inline that zeroes a 32-entry ring and nine coefficients,
     * and at --opt_for_speed=5 a second call site means a second fully unrolled copy - which is where the 320
     * bytes went when the filter handoff landed (FVDDR 425 free -> 105, docs/BUDGET.md). fv__cw_filter is the
     * only caller now, so the detector simply does not run until the ARM has given it a filter. That is also
     * the honest behaviour: no pitch, no filter, nothing to detect with. */
    cw_pub_at = 0;
    cw_filt_seq = 0;            /* .far is not cleared at load: the ARM's filter must be installed again */
    fvc_pub.seq = 0;
    fvc_pub.windows = 0;
    fvc_pub.ring_n = FVC_RING;
    fvc_pub.win_ms = CW_TONE_MS;
    fvc_pub.pitch10 = 0;        /* no filter yet; fv__cw_filter sets this when one arrives */
    for (int i = 0; i < FVC_RING; i++) fvc_pub.ring[i] = 0;
    /* Only claim the block if the linker actually put it where the ARM looks. If a future layout change moves
     * it, the ARM finds no magic and shows nothing, rather than reading another section as a decoded line. */
    fvc_pub.magic = ((uint32_t)&fvc_pub == FVC_PUB_ADDR) ? FVC_PUB_MAGIC : 0u;
#endif
    fv_fresh = 0;                             /* last: the converter starts work the moment this is clear    */
}
#endif

/* The converter (replaces 0x11815120, in the EDMA Swi; fv_conv_entry, own stack): A4 = the audio table 0x118273F0,
 * whose entries 6-9 are this block's 24 McASP words per channel; B4 != 0: second half of the transmit buffer. Entry 7
 * is the modulation (AXR1 slot 1). While Frank Mode transmits it gets our modulation (silence before the first and
 * after the last sample). The copy below is the stock one: words of entries 6, 8, 7, 9 in turn, interrupts off. */
void fv_hook_conv(volatile uint32_t *tbl, uint32_t half)
{
    volatile uint32_t *e6 = (volatile uint32_t *)tbl[6], *e7 = (volatile uint32_t *)tbl[7];
    volatile uint32_t *e8 = (volatile uint32_t *)tbl[8], *e9 = (volatile uint32_t *)tbl[9];
    volatile uint32_t *d = half ? KW_TXBUF_B : KW_TXBUF_A;
    fv_stat.conv_calls++;
    E.clk = fv_stat.conv_calls * 24u;                    /* the engine's continuous clock (DMR slot timing)        */
    fv__tx_release();
    if (G.state == FVG_TRIAL) {                          /* no encode command in time: back to stock                 */
        unsigned csr = _disable_interrupts();
        int ev = fvg_tick(&G, fv_stat.conv_calls), let = 0;
        if (ev == FVG_EV_REVERT) let = fvt_give_back(&TX);
        _restore_interrupts(csr);
        if (ev == FVG_EV_REVERT) { fv_stat.tx_mode = 0; fv_stat.gate_revert++; fv_stat.rel22 += (uint32_t)let; fv__gate_stat(); }
    }
    if (TX.override) {
        float mod[24];
        if (TX.started) fv_tx_f32(&E, 0, mod, 24);
        else for (int i = 0; i < 24; i++) mod[i] = 0.f;
        for (int i = 0; i < 24; i++) {
            float v = mod[i] * 2147483648.f;
            if (v > 2147483520.f) v = 2147483520.f; else if (v < -2147483648.f) v = -2147483648.f;
            e7[i] = (uint32_t)(int32_t)v;
        }
        fv_stat.conv_ours++;
    }
    unsigned csr = _disable_interrupts();
    for (int i = 0; i < 24; i++) { d[4 * i] = e6[i]; d[4 * i + 1] = e8[i]; d[4 * i + 2] = e7[i]; d[4 * i + 3] = e9[i]; }
    _restore_interrupts(csr);
#if FV_CW
    /* THE CW TONE DETECTOR, on entry 6 - the speaker stream the 2026-12-15 capture proved carries demodulated
     * audio (800 Hz, peak 16,266, with a keying envelope; docs/CW.md section 6). 24 McASP words per call, 192
     * to a 4 ms window, three Goertzel bins; the shift of 16 puts the sample back in int16 range, which is where
     * the accumulator stays inside a float's mantissa.
     *
     * Nothing runs until the idle work has cleared our .far state (fv_fresh): the coefficients would otherwise
     * be whatever was in that RAM. The copy out of e6 is because e6 is volatile and cw_tone_block is not; 96
     * bytes against a 0x5400 stack. */
    if (!fv_fresh && cw_filt_seq) {          /* a filter has been installed: see fv__fresh */
        int32_t cb[24];
        for (int i = 0; i < 24; i++) cb[i] = (int32_t)e6[i];
        cw_tone_block(&cwt, cb, 24, 16);
    }
#endif
#if FV_CWTAP
    /* Nothing until the idle work has cleared the state that lives in .far, which the loader leaves as whatever
     * was in that RAM (see fv_fresh). Initialising here instead would race the idle work. */
    if (fv_fresh) return;
    /* TWO LEVEL METERS, so that a capture which never arms is still a measurement. On 2026-12-15 the capture sat
     * at dbg_n 0 for an hour and there was no way to ask the obvious question - is there ANY audio on this
     * stream, and how loud - without spending the one-per-power-cycle buffer to find out.
     *
     * They live in the last two samples of fv_dbg rather than in fv_stat, which is full at 96 words and whose
     * spare-looking fields are not spare: held_blk and t4_after_tx both looked unwritten and both are
     * incremented elsewhere (a grep for `= ` missed `++`). The buffer's tail has exactly one writer, this, and
     * `FK D F9` already reads it.
     *
     *   fv_dbg[FV_DBG_N-2]   |entry 6| with a slow decay (~128 ms): a live VU meter, readable at any moment
     *   fv_dbg[FV_DBG_N-1]   |entry 6| loudest since power-on: a latch, so a brief event is still there later
     *
     * Both on the capture's own scale, of 32,768. They stop before the capture can reach them, so a full
     * capture's last two samples are its own. */
    if (fv_stat.dbg_n < FV_CWTAP_LVL) {
        int32_t pk = 0;
        for (int i = 0; i < 24; i += 6) {
            int32_t v = (int32_t)e6[i] >> 16;
            if (v < 0) v = -v;
            if (v > pk) pk = v;
        }
        int32_t m = fv_dbg[FV_CWTAP_LVL];
        m -= m >> 8;
        if (pk > m) m = pk;
        fv_dbg[FV_CWTAP_LVL] = (int16_t)m;
        if (pk > fv_dbg[FV_CWTAP_PK]) fv_dbg[FV_CWTAP_PK] = (int16_t)pk;
    }
    /* docs/CW.md section 6 step 1, and nothing else: 0.5 s of the SPEAKER stream (entry 6, AXR1 slot 0),
     * decimated 6:1 to 8 kHz, into the buffer that normally holds transmit voice. It answers the one question
     * the whole CW feature rests on - whether the stock DSP puts CW audio on this stream at all - which the
     * emulator cannot answer, because the only input it can play into is a band's FM detector output, and that
     * is not where CW audio comes from.
     *
     * Armed by loudness, like the transmit capture above: nothing is written until a sample passes
     * FV_CWTAP_ARM, so the owner can power the radio on, tune band B to a CW signal and have the capture start
     * itself. It runs once per power cycle and only before anything has been transmitted, so it can never
     * collide with the transmit capture - and in a tap build fv_dbg is the speaker, not the voice. */
    if (!fv_stat.conv_ours) {
        /* Loudness alone cannot tell a CW tone from hiss. Over the minutes the owner needs to key a signal, a
         * random noise peak will eventually cross any level a tone also crosses - which is exactly what spent
         * the 2026-12-15 capture. Duration tells them apart: a dit at 20 WPM is 60 ms, 120 of these calls,
         * where a noise transient is a handful of samples.
         *
         * A plain run of consecutive loud calls will not do, because a tone's own samples pass through zero
         * twice per cycle and would reset it. So the run is a counter that rises fast and decays slowly: a
         * strong tone (nearly every call loud) arms in about 8 ms, a weak one during a dah, and an isolated
         * spike decays away long before it gets near FV_CWTAP_RUN.
         *
         * arm_run is at file scope and cleared by the fv_fresh guard above; it must NOT be a local static
         * relying on a zero start, because nothing zeroes .far at load. */
        if (!fv_stat.dbg_n) {
            int loud = 0;
            for (int i = 0; i < 24; i += 6) {
                int32_t v = (int32_t)e6[i] >> 16;
                if (v > FV_CWTAP_ARM || v < -FV_CWTAP_ARM) loud = 1;
            }
            arm_run = loud ? arm_run + 3 : (arm_run > 0 ? arm_run - 1 : 0);
        }
        if (fv_stat.dbg_n || arm_run >= FV_CWTAP_RUN) {
            for (int i = 0; i < 24 && fv_stat.dbg_n < FV_DBG_N; i += 6)
                fv_dbg[fv_stat.dbg_n++] = (int16_t)((int32_t)e6[i] >> 16);
        }
    }
#endif
}

/* A vocoder command, in the vocoder task (fv_voc_entry). Command 1 decodes one 20 ms frame: payload {input frame,
 * voice slot (160 samples at 8 kHz), the slot's state byte, 0x50, ...}; when done the decoder sets the state byte to
 * 2 (emulator RE: 0xC20248B2). While a call is presented, Frank Mode does the same with its own decoded voice.
 * Returns 1 when it handled the command. */
int fv_voc_cmd(uint32_t cmd, const uint32_t *p)
{
    fv_stat.voc_cmds++;
    if (cmd == 2) {                                      /* the stock encoder still runs; once Frank Mode has taken */
        if (G.state == FVG_TRIAL) fv__gate_encode();     /* over, its frames are not sent                          */
        fv__tx_voc(p);
        return 0;
    }
    if (cmd != 1 || !fv_stat.inited || D.state == FVD_IDLE) return 0;
    volatile int16_t *slot = (volatile int16_t *)p[1];
    int16_t pcm[160];
    fv_stat.voc_pcm += (uint32_t)fv_spk_read8k(&E, pcm, 160);
    for (int i = 0; i < 160; i++) {
        slot[i] = pcm[i];
        if (fv_stat.dbg_n < FV_DBG_N && (fv_stat.dbg_n || pcm[i] > 100 || pcm[i] < -100)) fv_dbg[fv_stat.dbg_n++] = pcm[i];
    }
    *(volatile uint8_t *)p[2] = 2;
    fv_stat.voc_ours++;
    return 1;
}

/* SYS/BIOS checks the stack of a task that is switched out (Task_checkStacks): stack[0] must still hold 0xBE and
 * stack <= SP <= stack + stackSize, or Error_raise terminates the program. fv_idle runs in the Idle task on
 * fv_wstack, and any task the Swi readies preempts it there. The Idle task (V1.11: object 0x1182F680, stack
 * 0x1182DEB0, 1 KiB, too small for fv_work) therefore gets a stackSize that reaches from its own stack up to the top
 * of fv_wstack. Its base and 0xBE marker stay, so an overflow of the real Idle stack is still caught. Runs on the
 * Idle stack, before the first switch; must stay a leaf without a frame. */
#define KW_IDLE_TASK   ((volatile uint32_t *)0x1182F680u)
#define KW_IDLE_STACK  0x1182DEB0u
int fv_idle_prep(void)
{
    if (fv_stat.prep == 0) {
        volatile uint32_t *t = KW_IDLE_TASK;
        if (t[8] == KW_IDLE_STACK && t[7] == 0x400u) {
            t[7] = (uint32_t)fv_wstack_top - KW_IDLE_STACK;   /* the assembler's symbol, not a length here */
            fv_stat.prep = 1;
        } else
            fv_stat.prep = 2;
    }
    return fv_stat.prep == 1;
}

void fv_idle(void)
{
    fv_stat.idle_calls++;
#if FV_CWTAP || FV_CW
    fv__fresh();                  /* before the early return below: it is what lets the converter start work */
#endif
    if (!fv_stat.inited) {
        /* paint the stacks for a high-water check (dump them): the work stack below our own frame, the hook stack
         * below its upper quarter (the hook may be running right now, near the top) */
        volatile uint32_t here = 0;
        for (uint32_t *p = fv_wstack; p < (uint32_t *)&here - 64; p++) *p = FV_PAINT;
        for (int i = 0; i < 576; i++) fv_stack[i] = FV_PAINT;
        fv_init(&E, &CFG, fv_voc_own());
        cs_id = 0; cs_since = 0;
        E.work_inline = 0; E.work_dec_max = 2; E.spk_ext = 1; E.mic_ext = 1;
        E.tx_ahead = FV_TX_AHEAD; E.clk_ext = 1;
        fv__settings();
        fv_stat.dbg_addr = (uint32_t)&fv_dbg[0];   /* so the ARM's FK command need not know where .fardata put it */
        fv_stat.dbg_cap = FV_DBG_N;                /* capacity; dbg_n above is the fill count and is NOT touched here */
        fv_stat.inited = 1;
        return;
    }
    {   /* the settings again about once a second by the CPU's time-stamp counter, which runs in every mode (the
         * converter runs only about 84 blocks a second in FM; the band receivers only in DV). The stock program
         * starts it (SYS/BIOS Timestamp; a write cannot reset it), 288 MHz = its SYS/BIOS CPU frequency. */
        static uint32_t st;
        uint32_t t = TSCL;
        if (t - st >= FV_CPU_HZ) { st = t; fv__settings(); }
    }
    if (lock_clear_req) {
        lock_clear_req = 0; fv_lock_clear(&E);
        unsigned csr = _disable_interrupts();
        chan_t = E.now; chan_set = 1;
        _restore_interrupts(csr);
    }
    fv__publish(fv__recent_idle());
    fv__tx_idle();
    fv_stat.lock_mode = (uint32_t)E.lock_mode;
    {   /* the DMR receiver's polarity state - see the fv_stat comment. Published every hook call, not only when
         * fv_work runs, so a call that fails to present still leaves its polarity readable afterwards. */
        const struct dv_mrx *dm = &E.rx.m[DV_MODE_DMR - 1];
        fv_stat.dmr_pol = (int32_t)dm->pol;
        fv_stat.dmr_locked = (uint32_t)dm->locked;
        fv_stat.dmr_try = (uint32_t)dm->dmr_try;
    }
    if (FV_RN(&E.in24) >= 480 || E.vq_r != E.vq_w || E.tx_state != FV_TX_IDLE) {
        fv_work(&E);
        fv_stat.work_calls++;
        fv_stat.vframes = E.vframes; fv_stat.last_mode = (uint32_t)E.last_mode;
        fv_stat.in24_lost = E.in24_lost; fv_stat.vq_lost = E.vq_lost;
        if (E.last_mode > 0 && E.last_mode <= DV_MODE_DSTAR) {
            const struct fv_heard *h = &E.heard[E.last_mode];
            fv_stat.src = h->src; fv_stat.dst = h->dst; fv_stat.group = (uint32_t)h->group;
            for (int i = 0; i < 12; i++) { fv_stat.src_call[i] = h->src_call[i]; fv_stat.dst_call[i] = h->dst_call[i]; }
        }
    }
    /* AND NOW MAKE THE ARM ABLE TO SEE ANY OF IT. fv_stat is written here and read over the bus by the ARM's FK
     * command, but it is ordinary cached DDR: until its lines are evicted, the ARM reads whatever was last
     * written back, which can be minutes old. fv_pub has had this write-back since part B; fv_stat never did,
     * and on 2026-12-15 that cost most of a day. conv_calls read 2,464 four times over twenty minutes and then
     * 2,207,523 the moment a mode change churned the cache - and in between, dbg_n read 0 while the capture
     * buffer was in fact full. Every "nothing is happening" reading taken in a quiet radio is suspect without
     * this (docs/TELEMETRY.md, docs/LESSONS.md).
     *
     * Three lines cover the whole 0x180-byte structure, and FVSTAT's origin is 128-aligned so they are exactly
     * its own: no neighbouring data is written back with it. This runs in the idle hook, after every field above
     * has been stored, so what reaches DDR is the finished snapshot and not a half-updated one. */
    fv__l2wb((uint32_t)&fv_stat);
    fv__l2wb((uint32_t)&fv_stat + 128u);
    fv__l2wb((uint32_t)&fv_stat + 256u);
#if FV_CW
    fv__cw_filter();           /* Menu 170, if the ARM has changed it */
    fv__cw_publish();          /* the windows the converter has produced; the ARM slices and decodes them */
#endif
}
