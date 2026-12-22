/* SPDX-License-Identifier: LicenseRef-BICAT-Proprietary */
/* Frank Mode module for the TH-D74 DSP program: stubs over the first fetch packets of the stock GMSK receiver, the
 * SYS/BIOS idle function, the vocoder's command trampoline and the transmit-buffer converter; three words of the
 * type-2 command table (0x8000D0F8: commands 0x01, 0x04, 0x22); one of the type-4 table (0x8000D278: command 0x01); and everything else in the unused tail of the DSP's DDR window (0xC2025A90-0xC20A0000, emulator chapter 24), up to 0xC209FFE0 (docs/RADIO.md). The module starts at 0xC2025AA0: the stock image's last non-zero byte in the window is 0xC2025A8F (a table of DDR pointers ends there) and the whole tail from 0xC2025A90 is zeros that audit A-T11 watched through FM RX/TX, APRS, D-STAR TX and the GPS log with no DSP access at all; 0xC2025AA0 rather than 0xC2025A90 only to keep .text 32-byte aligned. Phase T needed the last 0x570 of it; and the DSP -> ARM structure fv_pub (src/fv_pick.h) at 0xC209FF00 (part B). The stock segment holds 32 bytes of 0xFF at 0xC209FFE0-0xC20A0000 whose use is not known: fvseg.py refuses to overwrite anything but zeros and fvupdater.py's module window ends there, so fv_pub takes the 128-byte L2 line 0xC209FF00-0xC209FF7F below that tail (one whole line: its write-back touches nothing else). */
MEMORY
{
    FVSTUB : origin = 0x118077E0, length = 0x00000020
    FVISTUB: origin = 0x8000BE80, length = 0x00000020
    FVVSTUB: origin = 0x1181FB60, length = 0x00000020
    FVCSTUB: origin = 0x11815120, length = 0x00000020
    FVRW   : origin = 0x1181FC60, length = 0x00000020
    FVT2A  : origin = 0x8000D0FC, length = 0x00000004
    FVT2B  : origin = 0x8000D108, length = 0x00000004
    FVT2C  : origin = 0x8000D180, length = 0x00000004
    FVT4A  : origin = 0x8000D27C, length = 0x00000004
    FVDDR  : origin = 0xC2025AA0, length = 0x0007A2E0   /* ends at 0xC209FD80 */
    FVSTAT : origin = 0xC209FD80, length = 0x00000180   /* fv_stat, at a FIXED address so the ARM's FK CAT
                                                         * command can read it: in .fardata it moved with
                                                         * every module build (docs/TELEMETRY.md)        */
    FVPUB  : origin = 0xC209FF00, length = 0x00000080   /* fv_pub; 0xC209FF80-0xC209FFDF stays free, 0xC209FFE0 on is stock */
}
SECTIONS
{
    .fvstub   > FVSTUB
    .fvistub  > FVISTUB
    .fvvstub  > FVVSTUB
    .fvcstub  > FVCSTUB
    .fvrwstub > FVRW
    .fvt2a    > FVT2A
    .fvt2b    > FVT2B
    .fvt2c    > FVT2C
    .fvt4a    > FVT4A
    .text     > FVDDR
    .const    > FVDDR
    .switch   > FVDDR
    .fardata  > FVDDR
    .far      > FVDDR
    .fvstack  > FVDDR
    /* must stay empty: near data would be addressed through B14, which belongs to the Kenwood program */
    .bss      > FVDDR
    .neardata > FVDDR
    .rodata   > FVDDR
    .cinit    > FVDDR
    .fvstat   > FVSTAT
    .fvpub    > FVPUB
}
