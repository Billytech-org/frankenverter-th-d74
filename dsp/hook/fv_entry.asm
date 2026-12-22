; fv_entry.asm - Frank Mode entry points patched into the TH-D74 DSP program (V1.11 seg2).
;
; SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
;
; The band chain 0x1180B9E0 calls the GMSK receiver 0x118077E0 once per 0.5 ms block for a band in DV mode, from
; 0x1180BB34 (its only caller): A4 = band object + 0x1298, B4 = caller's stack + 0x68, A6 = obj[7], B6 = obj[8],
; A8 = 24 float32 samples (McASP s16 / 32768), B3 = return address.
;
; .fvstub replaces the first fetch packet of 0x118077E0 with a far branch to fv_entry (B0 is caller-saved). fv_entry
; switches to our own stack in DDR (the size of the Swi stack is not known), calls fv_hook_rx(A4, B4, A6, B6, A8) and
; returns to the band chain. fv_orig_gmsk runs the stock receiver: it executes the replaced fetch packet's
; instructions with absolute branches and continues at 0x1180780C.
        .nocmp                                  ; (build.sh also assembles with --no_compress: stubs are 8 plain words)

        .global fv_entry, fv_orig_gmsk, fv_hook_rx, fv_stack_top
        .global fv_idle_entry, fv_idle_prep, fv_idle, fv_stack, fv_wstack, fv_wstack_top
        .global fv_voc_entry, fv_voc_cmd
        .global fv_conv_entry, fv_hook_conv, fv_cstack
        .global fv_t2_01, fv_t2_04, fv_t2_22, fv_t4_01

; ---- the patch over 0x118077E0: exactly one fetch packet (8 words, no header) --------------------------------------
        .sect   ".fvstub"
        .retain
fv_stub:
        MVKL    .S2     fv_entry,B0
        MVKH    .S2     fv_entry,B0
        B       .S2     B0
        NOP     5
        NOP
        NOP
        NOP
        NOP

; ---- the patch over 0x8000BE80, the SYS/BIOS idle function (one fetch packet): --------------------------------------
;   8000be80  MV.L1X B3,A6 || MVK.S1 0,A4 || CALLP.S2 0x8000c100,B3
;   8000be88  CALLP.S2 0x8000c0f0,B3 || MVK.L1 0,A4
;   8000be90  CALLP.S2 0x8000c0e0,B3
;   8000be94  IDLE
;   8000be98  BNOP.S2X A6,5                                 (returns to the idle loop)
        .sect   ".fvistub"
        .retain
; The stub keeps the stock IDLE at 0x8000BE94 and the return at 0x8000BE98. A DSP that is resumed while idle (a
; saved state, an interrupt taken during IDLE) goes on there exactly as before the patch, and fv_idle_entry ends by
; calling 0x8000c0e0 with its return set to 0x8000BE94, as the stock code does.
fv_istub:
        MVKL    .S2     fv_idle_entry,B0        ; 8000be80
        MVKH    .S2     fv_idle_entry,B0        ; 8000be84
        B       .S2     B0                      ; 8000be88
        NOP     5                               ; 8000be8c
        NOP                                     ; 8000be90
        IDLE                                    ; 8000be94 (stock)
        BNOP    .S2X    A6,5                    ; 8000be98 (stock)
        NOP                                     ; 8000be9c

; ---- the patch over 0x1181FB60, the vocoder task's call into its command dispatcher (one fetch packet, a
; trampoline): STW B10,*B15--[2] || MVK 0x5000,B10; MVKH 0xC2020000,B10; B B10; LDW *++B15[2],B10; NOP 4.
; Its only caller is the vocoder task loop (0x118182B0): A4 = command, B4 = the message payload.
        .sect   ".fvvstub"
        .retain
fv_vstub:
        MVKL    .S2     fv_voc_entry,B0
        MVKH    .S2     fv_voc_entry,B0
        B       .S2     B0
        NOP     5
        NOP
        NOP
        NOP
        NOP

; ---- own stack ------------------------------------------------------------------------------------------------------
        .global fv_runwork
        .sect   ".fvrwstub"                     ; 0x1181FC60: the work-runner trampoline (E4), the stock one
        .retain                                 ; with fv_runwork in place of 0x80002AA0
        STW     .D2T2   B10,*B15--[2]
||      MVKL    .S2     fv_runwork,B10
        MVKH    .S2     fv_runwork,B10
        B       .S2     B10
        LDW     .D2T2   *++B15[2],B10
        NOP     4
        NOP
        NOP

        .sect   ".fvcstub"                      ; 0x11815120, the transmit-buffer converter (E4)
        .retain
fv_cstub:
        MVKL    .S2     fv_conv_entry,B0
        MVKH    .S2     fv_conv_entry,B0
        B       .S2     B0
        NOP     5
        NOP
        NOP
        NOP
        NOP

; type-2 command table 0x8000D0F8: entries 0x01, 0x04 and 0x22 point at Frank Mode's wrappers (fv_hook.c)
        .sect   ".fvt2a"
        .retain
        .word   fv_t2_01                        ; 0x8000D0FC
        .sect   ".fvt2b"
        .retain
        .word   fv_t2_04                        ; 0x8000D108
        .sect   ".fvt2c"
        .retain
        .word   fv_t2_22                        ; 0x8000D180

; type-4 command table 0x8000D278 (band A): entry 0x01, the channel change, clears the lock (fv_hook.c)
        .sect   ".fvt4a"
        .retain
        .word   fv_t4_01                        ; 0x8000D27C

FV_CSTACK_SIZE  .set    2048
fv_cstack       .usect  ".fvstack", FV_CSTACK_SIZE, 8
fv_cstack_top   .set    fv_cstack + FV_CSTACK_SIZE

FV_STACK_SIZE   .set    3072
fv_stack        .usect  ".fvstack", FV_STACK_SIZE, 8
fv_stack_top    .set    fv_stack + FV_STACK_SIZE
; 16,384 until 2026-12-17, when it was MEASURED rather than estimated. tests/emu/b_audio.py reads the high-water
; back from the FV_PAINT fill at the end of every mode (Radio.dsp_wmark); over all five Frank modes, each one
; received off the air and transmitted through the vocoder in one boot, the deepest was 10,060 bytes - M17,
; which pushed it 272 past the figure the other four shared. That leaves 3,252 bytes, 32 %, above the deepest
; use ever recorded. Nothing else runs on this stack: fv_idle_entry switches SP here and fv_idle calls fv_work
; and the codecs, so the exercise above covers every path on it. The CW tone detector is NOT on it (it runs in
; fv_hook_conv, on fv_cstack) and neither is any stock firmware (fv_orig_gmsk runs on fv_stack, below).
; Note what the static figure was worth: `ofd6x --call_graph` gave 9,688 for the deepest chain closed-world,
; and the radio went 372 bytes PAST it, because the analyser cannot see through eighteen indirect calls or
; round the fv_work -> fv__mod_fill -> fv_work cycle (docs/LESSONS.md, 2026-12-14). It was not a bound.
; Re-measure before changing this again: docs/BUDGET.md, and do not cut it on an estimate.
FV_WSTACK_SIZE  .set    13312
fv_wstack       .usect  ".fvstack", FV_WSTACK_SIZE, 8
fv_wstack_top   .set    fv_wstack + FV_WSTACK_SIZE

        .text
; ---- fv_entry: arguments as for 0x118077E0 ------------------------------------------------------------------------
fv_entry:
        MVKL    .S1     fv_stack_top,A0
        MVKH    .S1     fv_stack_top,A0
        STW     .D1T2   B15,*-A0[1]             ; caller's SP at top - 4
        STW     .D1T2   B3,*-A0[2]              ; return address at top - 8
        ADDK    .S1     -16,A0
        MV      .L2X    A0,B15                  ; our SP (8-byte aligned)
        MVKL    .S2     fv_hook_rx,B0
        MVKH    .S2     fv_hook_rx,B0
        MVKL    .S2     fv_ret,B3
        MVKH    .S2     fv_ret,B3
        B       .S2     B0
        NOP     5
fv_ret:
        MVKL    .S1     fv_stack_top,A0
        MVKH    .S1     fv_stack_top,A0
        LDW     .D1T2   *-A0[2],B3
        LDW     .D1T2   *-A0[1],B15
        NOP     4
        B       .S2     B3
        NOP     5

; ---- fv_orig_gmsk(A4, B4, A6, B6, A8): the stock receiver -----------------------------------------------------------
; The replaced fetch packet held four execute packets:
;   118077e0  CALLP.S1 0x1181e900,A3                       (register-save helper, returns to A3)
;   118077e4  ADD.L1 4,A4,A12 || ADDK.S2 -312,B15
;   118077ec  MV.L2 B3,B13 || MV.L1 A4,A5 || CALLP.S2 0x1181acc0,B3 || ADDK.S1 4,A4 || MV.D1X B4,A15
;   118077f8  CALLP.S2 0x1180fcc0,B3 || MV.L1 A6,A10 || MV.L2 B6,B12 || MV.S1 A8,A11 || MV.D2X A5,B10 || MV.D1 A5,A4
;             (this one ends in the next fetch packet; the stock code goes on at 0x1180780C)
; Parallel instructions read the values from before the packet, so each packet's moves come before its call.
; the converter on its own stack: the EDMA Swi may preempt the band chain's Swi, which uses fv_stack
fv_conv_entry:
        MVKL    .S1     fv_cstack_top,A0
        MVKH    .S1     fv_cstack_top,A0
        STW     .D1T2   B15,*-A0[1]             ; caller's SP at top - 4
        STW     .D1T2   B3,*-A0[2]              ; return address at top - 8
        ADDK    .S1     -16,A0
        MV      .L2X    A0,B15
        MVKL    .S2     fv_hook_conv,B0         ; A4 = audio table, B4 = buffer half: the C arguments
        MVKH    .S2     fv_hook_conv,B0
        MVKL    .S2     fv_cret,B3
        MVKH    .S2     fv_cret,B3
        B       .S2     B0
        NOP     5
fv_cret:
        MVKL    .S1     fv_cstack_top,A0
        MVKH    .S1     fv_cstack_top,A0
        LDW     .D1T2   *-A0[2],B3
        LDW     .D1T2   *-A0[1],B15
        NOP     4
        B       .S2     B3
        NOP     5

fv_orig_gmsk:
        MVKL    .S1     fv_o1,A3
        MVKH    .S1     fv_o1,A3
        MVKL    .S2     0x1181e900,B0
        MVKH    .S2     0x1181e900,B0
        B       .S2     B0
        NOP     5
fv_o1:
        ADD     .L1     4,A4,A12
||      ADDK    .S2     -312,B15
        MV      .L2     B3,B13
||      MV      .L1     A4,A5
||      ADDK    .S1     4,A4
||      MV      .D1X    B4,A15
        MVKL    .S2     0x1181acc0,B0
        MVKH    .S2     0x1181acc0,B0
        MVKL    .S2     fv_o2,B3
        MVKH    .S2     fv_o2,B3
        B       .S2     B0
        NOP     5
fv_o2:
        MV      .L1     A6,A10
||      MV      .L2     B6,B12
||      MV      .S1     A8,A11
||      MV      .D2X    A5,B10
||      MV      .D1     A5,A4
        MVKL    .S2     0x1180fcc0,B0
        MVKH    .S2     0x1180fcc0,B0
        MVKL    .S2     0x1180780c,B3           ; 0x1180fcc0 returns straight into the stock code
        MVKH    .S2     0x1180780c,B3
        B       .S2     B0
        NOP     5

; ---- fv_idle_entry: idle time. Run fv_idle() (Frank Mode background work) on its own stack, then the stock idle
; function. The Swi (fv_entry) can preempt fv_idle at any point; it uses the other stack.
fv_idle_entry:
        ; fv_idle_prep() runs first, on the Idle task's own stack (a leaf with no frame). It returns 0 when the
        ; Idle task cannot be given the work stack; then only the stock idle function runs.
        STW     .D2T2   B3,*B15--[2]
        MVKL    .S2     fv_idle_prep,B0
        MVKH    .S2     fv_idle_prep,B0
        MVKL    .S2     fv_ip1,B3
        MVKH    .S2     fv_ip1,B3
        B       .S2     B0
        NOP     5
fv_ip1:
        LDW     .D2T2   *++B15[2],B3
        MV      .L1     A4,A1
        NOP     4
  [!A1] B       .S1     fv_istock
        NOP     5
        MVKL    .S1     fv_wstack_top,A0
        MVKH    .S1     fv_wstack_top,A0
        STW     .D1T2   B15,*-A0[1]
        STW     .D1T2   B3,*-A0[2]
        ADDK    .S1     -16,A0
        MV      .L2X    A0,B15
        MVKL    .S2     fv_idle,B0
        MVKH    .S2     fv_idle,B0
        MVKL    .S2     fv_iret,B3
        MVKH    .S2     fv_iret,B3
        B       .S2     B0
        NOP     5
fv_iret:
        MVKL    .S1     fv_wstack_top,A0
        MVKH    .S1     fv_wstack_top,A0
        LDW     .D1T2   *-A0[2],B3
        LDW     .D1T2   *-A0[1],B15
        NOP     4
fv_istock:                                      ; the stock idle function
        MV      .L1X    B3,A6
||      MVK     .S1     0,A4
        MVKL    .S2     0x8000c100,B0
        MVKH    .S2     0x8000c100,B0
        MVKL    .S2     fv_i1,B3
        MVKH    .S2     fv_i1,B3
        B       .S2     B0
        NOP     5
fv_i1:
        MVK     .L1     0,A4
        MVKL    .S2     0x8000c0f0,B0
        MVKH    .S2     0x8000c0f0,B0
        MVKL    .S2     fv_i2,B3
        MVKH    .S2     fv_i2,B3
        B       .S2     B0
        NOP     5
fv_i2:
        MVKL    .S2     0x8000c0e0,B0
        MVKH    .S2     0x8000c0e0,B0
        MVKL    .S2     0x8000be94,B3           ; returns to the stock IDLE; then BNOP A6,5 back to the idle loop
        MVKH    .S2     0x8000be94,B3
        B       .S2     B0
        NOP     5

; ---- fv_voc_entry: a vocoder command (A4 = command, B4 = payload, B3 = return). Runs on the vocoder task's stack;
; fv_voc_cmd is small. When it returns 1 the command is done (Frank Mode filled the voice slot); otherwise the stock
; dispatcher 0xC2025000 runs it with the original registers and returns to the task loop.
fv_voc_entry:
        ADDK    .S2     -16,B15
        STW     .D2T2   B3,*+B15[1]
        STW     .D2T1   A4,*+B15[2]
        STW     .D2T2   B4,*+B15[3]
        MVKL    .S2     fv_voc_cmd,B0
        MVKH    .S2     fv_voc_cmd,B0
        MVKL    .S2     fv_vret,B3
        MVKH    .S2     fv_vret,B3
        B       .S2     B0
        NOP     5
fv_vret:
        MV      .L1     A4,A1
        LDW     .D2T2   *+B15[1],B3
        LDW     .D2T1   *+B15[2],A4
        LDW     .D2T2   *+B15[3],B4
        NOP     4
        ADDK    .S2     16,B15
  [ A1] MV      .L2     B3,B0                   ; handled: back to the task loop
  [!A1] MVKL    .S2     0xc2025000,B0           ; otherwise: the stock dispatcher, which returns to B3
  [!A1] MVKH    .S2     0xc2025000,B0
        B       .S2     B0
        NOP     5
