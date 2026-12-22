/* Frank Mode ARM patch: linked into the free code space after the stock ARM program (R7).
   SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander

   The first 0x80 bytes are fixed: header, runtime word, test counters (Task 5 of the part B plan).
   One loadable image: the boot program copies flash to DDR, so initialised data and zeroed .bss are file bytes
   (.bss goes inside the .data output section, which a leading zero word keeps PROGBITS; armbuild refuses any NOBITS section, a word into ARM local RAM and a call of 0xC0062868). Convention: code and globals named fv_* are
   the patch's API and survive --gc-sections. Stock firmware addresses may only be declared through the generated
   .thumb_set (orig_*) or a hand-written .S doing the same, never as plain absolute symbols (armbuild refuses NOTYPE ABS). Linked with --orphan-handling=error and --fatal-warnings. */
MEMORY
{
    CODE (rwx) : ORIGIN = 0xC016E000, LENGTH = 0x112000
}

ENTRY(__patch_start)

SECTIONS
{
    .fvhdr : {
        __patch_start = .;
        KEEP(*(.fv_hdr))
        . = 0x20;
        KEEP(*(.data.fv_shared))
        . = 0x40;
        KEEP(*(.data.fv_astat))
        . = 0xC0;                       /* fv_astat: 0x80 bytes, 0xC016E040-0xC016E0BF (it outgrew 0x40 when the
                                           picker's pick_need / pp_calls counters were added, 2026-12-10) */
        . = 0x100;                      /* the CW filter handoff starts on a 128-byte line, because the DSP
                                           invalidates it a whole line at a time (arm/patch/fv_cw.c) */
        KEEP(*(.data.fv_cwcfg))
        . = 0x180;                      /* fv_cwcfg: 0xC016E100-0xC016E17F, one line, 44 bytes used */
        KEEP(*(.data.fv_csb))
        . = 0x200;                      /* fv_csb (src/fv_csb.h, caller ID step d): 0xC016E180-0xC016E1FF, its own
                                           line for the same reason, 32 bytes used */
        KEEP(*(.data.fv_wxtx))
        . = 0x600;                      /* fv_wxtx (src/fv_wx.h, WIRES-X v1): 0xC016E200-0xC016E5FF, ARM -> DSP, the
                                           armed command's frames, 992 bytes used */
        KEEP(*(.data.fv_wxrx))
        . = 0x880;                      /* fv_wxrx: 0xC016E600-0xC016E87F, DSP -> ARM, the receive ring. Neither side
                                           writes the other's block, and each starts on a 128-byte DSP line */
    } > CODE

    .text : {
        KEEP(*(.fv_entry))
        KEEP(*(.text.fv_*))
        *(.text .text.*)
        *(.glue_7 .glue_7t)
        . = ALIGN(4);
    } > CODE

    .rodata : {
        /* The section prefix fv_tab_ is reserved for armhook "copy" tables: .rodata.fv_tab_<name>.0 is the copy,
           .rodata.fv_tab_<name>.1 its fv_<name>_extra. Use no other section with this prefix. */
        KEEP(*(SORT_BY_NAME(.rodata.fv_tab_*)))     /* armhook "copy" tables, each followed by its fv_<name>_extra */
        *(.rodata .rodata.*)
        . = ALIGN(4);
    } > CODE

    .data : {
        LONG(0)                     /* RR: keeps .data PROGBITS even when every input is .bss (armbuild checks) */
        KEEP(*(.data.fv_*))
        KEEP(*(.bss.fv_*))
        *(.data .data.*)
        *(.bss .bss.* COMMON)
        . = ALIGN(4);
    } > CODE

    __code_end = .;                 /* end of code and data: the canary below must stay above it */

    /* Audit T13: a canary at the end of the code space, so the first open of the picker says whether the radio's
       boot program loaded all of FIRMWARE. objcopy fills the gap with 0xFF (armbuild --gap-fill). */
    .fvtail 0xC027FF00 : {
        KEEP(*(.fvtail))
    } > CODE

    __patch_end = .;

    /* Constructors are not run: refuse them (see the ASSERT below). */
    .init_array : {
        *(.preinit_array*)
        *(.init_array*)
        *(.fini_array*)
        *(.ctors*)
        *(.dtors*)
    } > CODE

    /DISCARD/ : {
        *(.ARM.exidx*)
        *(.ARM.extab*)
        *(.ARM.attributes)
        *(.comment)
        *(.note*)
        *(.eh_frame*)
        *(.v4_bx)
        *(.vfp11_veneer)
        *(.iplt)
        *(.igot.plt)
        *(.rel.iplt)
        *(.debug*)              /* libgcc.a objects carry debug sections */
    }
}

ASSERT(SIZEOF(.init_array) == 0, "constructors / init_array are not supported in the patch")
ASSERT(__patch_end <= ORIGIN(CODE) + LENGTH(CODE), "patch image does not fit the code space")
ASSERT(fv_hdr == 0xC016E000, "fv_hdr must be at 0xC016E000 (src/fv_pick.h FVP_ARM_HDR)")
ASSERT(fv_rt == 0xC016E020, "fv_rt must be at 0xC016E020 (src/fv_pick.h FVP_ARM_RT)")
ASSERT(fv_astat == 0xC016E040, "fv_astat must be at 0xC016E040 (tests/emu/bemu.py ASTAT)")
/* THIS ASSERT IS PART OF THE SCRIPT'S CONTRACT: any patch linked with patch.ld must define .data.fv_cwcfg,
   because the DSP reads that address whether or not the ARM filled it. fv_hdr, fv_rt and fv_astat come from
   frank.c and so are always there; fv_cwcfg comes from fv_cw.c. tests/test_armbuild.py builds a minimal
   six-file patch that did not have it, so from 2026-12-15 (when this assert landed, unrun) until 2026-12-16
   all 27 of those tests failed at the linker with "undefined symbol fv_cwcfg". The test now supplies the
   pin; the assert is unweakened, deliberately.
   Two weaker forms were tried and are recorded so they are not tried again: `!DEFINED(x) || x == n` fails
   because ld evaluates both arms of || and the bare reference IS the error, and PROVIDE() creates a NOTYPE
   absolute symbol, which armbuild.py rejects by design (stock addresses only through .thumb_set). */
ASSERT(fv_cwcfg == 0xC016E100, "fv_cwcfg must be at 0xC016E100 (src/fv_pick.h FVC_CFG_ADDR)")
ASSERT(fv_csb == 0xC016E180, "fv_csb must be at 0xC016E180 (src/fv_csb.h FVS_CSB_ADDR)")
ASSERT(fv_wxtx == 0xC016E200, "fv_wxtx must be at 0xC016E200 (src/fv_wx.h FVW_TX_ADDR)")
ASSERT(fv_wxrx == 0xC016E600, "fv_wxrx must be at 0xC016E600 (src/fv_wx.h FVW_RX_ADDR)")
ASSERT(__code_end <= 0xC027FF00, "patch code reaches the tail canary")
ASSERT(ADDR(.fvtail) == 0xC027FF00, "tail canary moved")
