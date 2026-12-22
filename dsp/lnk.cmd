/* SPDX-License-Identifier: LicenseRef-BICAT-Proprietary */
-stack 0x10000
-heap  0x10000
MEMORY
{
    L2:  o = 0x11800000  l = 0x00040000
    DDR: o = 0xC0000000  l = 0x04000000
}
SECTIONS
{
    .text > DDR   .cinit > DDR   .const > DDR   .switch > DDR   .bss > DDR   .far > DDR   .fardata > DDR
    .neardata > DDR   .rodata > DDR   .data > DDR   .stack > L2   .sysmem > DDR   .cio > DDR
    .init_array > DDR   .c6xabi.exidx > DDR   .c6xabi.extab > DDR
}
