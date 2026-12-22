/* Freestanding mem* routines: gcc emits calls to them for struct copies and "= {0}" even with -ffreestanding.
   SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander */
typedef unsigned int size_t;

/* The barrier keeps gcc from turning the loops back into calls to the function being defined. */
#define KEEP_LOOP() __asm__ volatile("" ::: "memory")

void *memcpy(void *d, const void *s, size_t n)
{
    unsigned char *dp = d;
    const unsigned char *sp = s;
    while (n--) {
        *dp++ = *sp++;
        KEEP_LOOP();
    }
    return d;
}

void *memmove(void *d, const void *s, size_t n)
{
    unsigned char *dp = d;
    const unsigned char *sp = s;
    if (dp < sp) {
        while (n--) {
            *dp++ = *sp++;
            KEEP_LOOP();
        }
    } else {
        dp += n;
        sp += n;
        while (n--) {
            *--dp = *--sp;
            KEEP_LOOP();
        }
    }
    return d;
}

void *memset(void *d, int c, size_t n)
{
    unsigned char *dp = d;
    while (n--) {
        *dp++ = (unsigned char)c;
        KEEP_LOOP();
    }
    return d;
}

int memcmp(const void *a, const void *b, size_t n)
{
    const unsigned char *ap = a, *bp = b;
    while (n--) {
        if (*ap != *bp)
            return *ap - *bp;
        ap++;
        bp++;
    }
    return 0;
}
