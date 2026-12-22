/* Frank Mode ARM patch: the image header, the runtime word and the test counters, at fixed addresses (patch.ld
 * .fvhdr). The DSP module finds the patch by the header (src/fv_pick.h FVP_ARM_MAGIC) and reads fv_rt.
 * SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
#include "fv_kw.h"

struct fv_hdr { uint32_t magic, version; const void *rt, *astat, *end; uint32_t rsv[3]; };
extern const char __patch_end[];
__attribute__((section(".fv_hdr"), used)) const struct fv_hdr fv_hdr =
    { FVP_ARM_MAGIC, 1, (const void *)FVP_ARM_RT, (const void *)(FVP_ARM_RT + 0x20), __patch_end, { 0, 0, 0 } };

/* one byte per band (src/fv_pick.h FVP_RT_*); it owns a whole 32-byte cache line */
__attribute__((aligned(32), section(".data.fv_shared"))) volatile unsigned char fv_rt[32];
/* test counters (tests/emu/bemu.py) */
__attribute__((aligned(32), section(".data.fv_astat"))) volatile struct fv_astat fv_astat;

int fv_patch_probe(int x)
{
    return x + 1;
}

/* Make the runtime word visible to the DSP. */
void fv_patch_sync(void)
{
    fv_dclean(fv_rt, sizeof fv_rt);
}

/* audit T13: the tail canary. Defined here so every build carries one, read by fv_picker.c's title getter. */
__attribute__((section(".fvtail"), used)) const struct fv_tail fv_tail = { { 'F', 'V', 'T', '1' }, "FRANK MODE" };
