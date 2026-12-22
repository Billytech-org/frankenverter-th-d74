/* ARM926EJ-S data cache maintenance for memory shared with the DSP. The coprocessor operations are ARM-state
   only, so these two functions are compiled as ARM; Thumb callers reach them with BLX (the linker converts the BL).
   SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander

   The data cache is probably write-back, so stores to shared words (fv_rt) may sit in the cache and stay invisible
   to the DSP until cleaned. TO CONFIRM IN THE EMULATOR: how the MMU maps 0xC016E000+ (read/write, cacheable and
   bufferable or not). If the region is uncached these calls are harmless but unneeded.
   The lines are 32 bytes. */
#define LINE 32u

/* Write the lines holding [p, p+n) back to memory, then drain the write buffer (ARM -> DSP data). */
__attribute__((target("arm"))) void fv_dclean(const volatile void *p, unsigned n)
{
    unsigned a = (unsigned)p & ~(LINE - 1u);
    unsigned end = (unsigned)p + n;
    for (; a < end; a += LINE)
        __asm__ volatile("mcr p15, 0, %0, c7, c10, 1" :: "r"(a) : "memory");    /* clean D line by MVA */
    __asm__ volatile("mcr p15, 0, %0, c7, c10, 4" :: "r"(0) : "memory");        /* drain write buffer */
}

/* Discard the lines holding [p, p+n) so the next load reads memory (DSP -> ARM data). A first or last line that
   [p, p+n) covers only partly may hold dirty neighbouring data, so it is cleaned and invalidated; whole lines are
   just invalidated. The write buffer is drained at the end. */
__attribute__((target("arm"))) void fv_dinval(const volatile void *p, unsigned n)
{
    unsigned start = (unsigned)p;
    unsigned end = start + n;
    unsigned a;
    for (a = start & ~(LINE - 1u); a < end; a += LINE) {
        if (a >= start && a + LINE <= end)
            __asm__ volatile("mcr p15, 0, %0, c7, c6, 1" :: "r"(a) : "memory");     /* invalidate D line */
        else
            __asm__ volatile("mcr p15, 0, %0, c7, c14, 1" :: "r"(a) : "memory");    /* clean + invalidate D line */
    }
    __asm__ volatile("mcr p15, 0, %0, c7, c10, 4" :: "r"(0) : "memory");            /* drain write buffer */
}

/* Mask IRQs (review M5: fv_boot_check runs in tasks 6, 0xF and 0x10). Every hook site measured so far runs in System
   mode (docs/LESSONS.md B5), where msr cpsr_c sets the I bit. The stock idiom at 0xC00F2758 adds `svceq #1` for
   User-mode callers; it is not copied because SVC 1's exact return state is unproven, and in User mode msr cpsr_c
   changes nothing (no trap): the section would only lose its atomicity. Returns the old cpsr for fv_irq_restore. */
__attribute__((target("arm"), naked)) unsigned fv_irq_off(void)
{
    __asm__ volatile("mrs r0, cpsr\n\torr r1, r0, #0x80\n\tmsr cpsr_c, r1\n\tbx lr\n");
}

/* Put back the control byte (mode, I, F) fv_irq_off saw. */
__attribute__((target("arm"), naked)) void fv_irq_restore(unsigned cpsr)
{
    __asm__ volatile("msr cpsr_c, r0\n\tbx lr\n");
}
