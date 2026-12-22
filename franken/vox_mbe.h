/* SPDX-License-Identifier: LicenseRef-BICAT-Proprietary  (c) 2026 Billy G. Alexander
 * MBE model synthesis shared by the IMBE and AMBE+2 decoders. Sources: Griffin & Lim, "Multiband Excitation Vocoder",
 * IEEE Trans. ASSP 36(8) 1988, sec. IV (voiced harmonic oscillators, unvoiced shaped noise, overlap-add);
 * US 5,081,681 eq. 1-8 (phase regeneration from the fundamental, random phase scaled by the unvoiced fraction);
 * US 5,517,511 eq. 63-74 (spectral amplitude enhancement, V/UV smoothing, amplitude threshold). Window lengths,
 * the unvoiced level and the interpolation rules were tuned against the golden probes (JOURNAL B6), not taken from
 * any implementation. Freestanding: own sin/cos/exp2/log2, no libc, float only, fixed arrays.
 *
 *   struct vmbe_syn S; vmbe_init(&S);
 *   struct vmbe_par p;  (w0, L, M[1..L] enhanced amplitudes in PCM units, v[1..L] voicing)
 *   vmbe_synth(&S, &p, out160);                           160 output samples (float, PCM scale)
 *   vmbe_enhance(M, L, w0)  in place (eq. 63-68), returns R_M0 */
#ifndef VOX_MBE_H
#define VOX_MBE_H
#include <stdint.h>

#define VMBE_N     160
#define VMBE_LMAX  56
#define VMBE_FFT   256
#define VMBE_PI    3.14159265358979f

/* ---- freestanding math ---- */
static float vm_fabs(float x) { return x < 0 ? -x : x; }
/* division in inner loops: on the C674x a/b is a library call, so use the reciprocal estimate + two Newton steps
 * (the compiler hoists it for a loop-invariant divisor); elsewhere a plain division (host output unchanged) */
#if defined(__TI_COMPILER_VERSION__) && defined(_TMS320C6740)
static inline float vm_div(float a, float b) { float r = _rcpsp(b); r = r * (2.0f - b * r); r = r * (2.0f - b * r); return a * r; }
#else
static inline float vm_div(float a, float b) { return a / b; }
#endif
static float vm_sqrt(float x) { return x > 0 ? __builtin_sqrtf(x) : 0.0f; }
static float vm_wrap(float x)   /* to [-pi, pi) */
{
    float k = (float)(int)(x * (0.5f / VMBE_PI) + (x >= 0 ? 0.5f : -0.5f));
    return x - k * 2.0f * VMBE_PI;
}
static float vm_sin(float x)
{
    x = vm_wrap(x);
    if (x > 0.5f * VMBE_PI) x = VMBE_PI - x; else if (x < -0.5f * VMBE_PI) x = -VMBE_PI - x;
    float x2 = x * x;   /* odd Taylor to x^11 on [-pi/2, pi/2], error < 6e-8 */
    return x * (1 - x2 / 6 * (1 - x2 / 20 * (1 - x2 / 42 * (1 - x2 / 72 * (1 - x2 / 110)))));
}
static float vm_cos(float x) { return vm_sin(x + 0.5f * VMBE_PI); }
static float vm_exp2(float x)
{
    if (x < -126) return 0;
    if (x > 126) x = 126;
    int i = (int)x; if (x < i) i--;
    float f = x - (float)i, p = 1 + f * (0.6931472f + f * (0.2402265f + f * (0.0555041f + f * (0.0096181f + f * 0.0013333f))));
    union { float f; uint32_t u; } v; v.u = (uint32_t)(i + 127) << 23; return p * v.f;
}
static float vm_log2(float x)
{
    if (x <= 0) return -126;
    union { float f; uint32_t u; } v; v.f = x;
    int e = (int)((v.u >> 23) & 255) - 127; v.u = (v.u & 0x7FFFFFu) | 0x3F800000u;
    float m = v.f, t = (m - 1) / (m + 1), t2 = t * t;          /* log2(m) = 2/ln2 atanh(t) */
    return (float)e + 2.8853901f * t * (1 + t2 * (0.3333333f + t2 * (0.2f + t2 * (0.1428571f + t2 * 0.1111111f))));
}

/* ---- enhancement, US 5,517,511 eq. 63-68 (M[1..L], M[0] unused) ---- */
static float vmbe_enhance(float *M, int L, float w0)
{
    float R0 = 0, R1 = 0, E = 0;
    for (int l = 1; l <= L; l++) { float m2 = M[l] * M[l]; R0 += m2; R1 += m2 * vm_cos(w0 * (float)l); }
    if (R0 <= 0) return 0;
    float den = w0 * R0 * (R0 * R0 - R1 * R1);
    float Me[VMBE_LMAX + 1];
    for (int l = 1; l <= L; l++) {
        float w = 1.0f;
        if (8 * l > L && den > 0) {
            float num = 0.96f * VMBE_PI * (R0 * R0 + R1 * R1 - 2 * R0 * R1 * vm_cos(w0 * (float)l));
            w = vm_sqrt(M[l]) * vm_sqrt(vm_sqrt(num / den));
            if (w > 1.2f) w = 1.2f; else if (w < 0.5f) w = 0.5f;
        }
        Me[l] = w * M[l]; E += Me[l] * Me[l];
    }
    float g = E > 0 ? vm_sqrt(R0 / E) : 1;
    for (int l = 1; l <= L; l++) M[l] = g * Me[l];
    return R0;
}

/* ---- adaptive smoothing state, US 5,517,511 eq. 69-74 ---- */
#ifndef VMBE_TAU_K
#define VMBE_TAU_K 0.7f    /* eq. 73 as printed has 1.0 (unbounded); fitted on the FEC sets, JOURNAL B6 */
#endif
#ifndef VMBE_TAU_B
#define VMBE_TAU_B 10000.0f
#endif
struct vmbe_smooth { float SE, tauM; };
static void vmbe_smooth_init(struct vmbe_smooth *s) { s->SE = 75000.0f; s->tauM = 20480.0f; }
/* er, et, e4: error rate, total errors, errors in u4 of the frame; v[] modified, M[] scaled */
static void vmbe_smooth(struct vmbe_smooth *s, float *M, uint8_t *v, int L, float R0, float er, int et, int e4)
{
    float se = 0.95f * s->SE + 0.05f * R0;
    s->SE = se >= 10000.0f ? se : 10000.0f;
    float VM;
    int inf = er <= 0.005f && et <= 4;
    if (!inf) {
        float p = vm_exp2(0.375f * vm_log2(s->SE));
        if (er <= 0.0125f && e4 == 0) VM = 45.255f * p / vm_exp2(277.26f * er * 1.442695f);
        else VM = 1.414f * p;
        for (int l = 1; l <= L; l++) if (M[l] > VM) v[l] = 1;
    }
    float AM = 0;
    for (int l = 1; l <= L; l++) AM += M[l];
    s->tauM = (er <= 0.005f && et <= 6) ? 20480.0f : VMBE_TAU_B - 300.0f * (float)et + VMBE_TAU_K * s->tauM;
    if (AM > s->tauM && AM > 0) { float g = s->tauM / AM; for (int l = 1; l <= L; l++) M[l] *= g; }
}

/* ---- synthesis ---- */
struct vmbe_par { float w0; int L; float M[VMBE_LMAX + 2]; uint8_t v[VMBE_LMAX + 2]; };
struct vmbe_syn {
    struct vmbe_par prev;
    float psi[VMBE_LMAX + 2], phi[VMBE_LMAX + 2];
    float uvbuf[VMBE_N];               /* unvoiced overlap tail */
    uint32_t rng;
    float uv_gain;                     /* unvoiced level (tuned, JOURNAL B6) */
    int ramp;                          /* voiced overlap-add crossfade length */
    float rph;                         /* random phase scale (US 5,081,681 alpha) */
    int lsmooth;                       /* harmonics below this use the smooth phase/amplitude track */
};
static uint32_t vm_rand(uint32_t *s) { *s = *s * 1664525u + 1013904223u; return *s >> 8; }
static float vm_randu(uint32_t *s) { return (float)vm_rand(s) * (1.0f / 16777216.0f); }   /* [0,1) */

static void vmbe_init(struct vmbe_syn *S)
{
    uint8_t *p = (uint8_t *)S;
    for (unsigned i = 0; i < sizeof *S; i++) p[i] = 0;
    S->prev.w0 = 0.02985f * 2 * VMBE_PI; S->prev.L = 30;
    S->rng = 0x1234567u; S->uv_gain = 1.0f; S->ramp = 160; S->rph = 1.0f; S->lsmooth = 8;
}

/* in-place radix-2 complex FFT, n = 256; inv = 1 for the inverse (unscaled) */
/* twiddles of every stage, from the same recurrence the plain loop runs (so the results are bit-identical), cached
 * per (n, direction): the butterfly loop then has no loop-carried twiddle update and can be software-pipelined */
#define VM_TWN 512
#define VM_TWS 3                          /* sizes in use: 512 forward / inverse (unvoiced), 256 forward (encoder) */
static struct vm_twtab { int n, inv; float c[VM_TWN], s[VM_TWN]; } vm__tws[VM_TWS]; static int vm__ntw;
static const struct vm_twtab *vm__tw(int n, int inv)
{
    for (int i = 0; i < vm__ntw; i++) if (vm__tws[i].n == n && vm__tws[i].inv == inv) return &vm__tws[i];
    if (n > VM_TWN || vm__ntw == VM_TWS) return 0;
    struct vm_twtab *t = &vm__tws[vm__ntw]; int o = 0;
    for (int len = 2; len <= n; len <<= 1) {
        float a = (inv ? 2 : -2) * VMBE_PI / (float)len, wr = vm_cos(a), wi = vm_sin(a), cr = 1, ci = 0;
        for (int k = 0; k < len / 2; k++, o++) {
            t->c[o] = cr; t->s[o] = ci;
            float nr = cr * wr - ci * wi; ci = cr * wi + ci * wr; cr = nr;
        }
    }
    t->n = n; t->inv = inv; vm__ntw++;
    return t;
}
static void vm_fft(float *re, float *im, int n, int inv)
{
    for (int i = 1, j = 0; i < n; i++) {
        int b = n >> 1;
        for (; j & b; b >>= 1) j ^= b;
        j ^= b;
        if (i < j) { float t = re[i]; re[i] = re[j]; re[j] = t; t = im[i]; im[i] = im[j]; im[j] = t; }
    }
    const struct vm_twtab *tw = vm__tw(n, inv);
    int o = 0;
    for (int len = 2; len <= n; len <<= 1) {
        int h = len / 2;
        if (tw) {
            const float *C = tw->c + o, *S = tw->s + o;
            for (int i = 0; i < n; i += len) {
                float *restrict pr = re + i, *restrict pi = im + i, *restrict qr = re + i + h, *restrict qi = im + i + h;
                for (int k = 0; k < h; k++) {
                    float cr = C[k], ci = S[k];
                    float tr = qr[k] * cr - qi[k] * ci, ti = qr[k] * ci + qi[k] * cr;
                    qr[k] = pr[k] - tr; qi[k] = pi[k] - ti; pr[k] += tr; pi[k] += ti;
                }
            }
            o += h;
            continue;
        }
        float a = (inv ? 2 : -2) * VMBE_PI / (float)len, wr = vm_cos(a), wi = vm_sin(a);
        for (int i = 0; i < n; i += len) {
            float cr = 1, ci = 0;
            for (int k = 0; k < h; k++) {
                int p = i + k, q = p + h;
                float tr = re[q] * cr - im[q] * ci, ti = re[q] * ci + im[q] * cr;
                re[q] = re[p] - tr; im[q] = im[p] - ti; re[p] += tr; im[p] += ti;
                float nr = cr * wr - ci * wi; ci = cr * wi + ci * wr; cr = nr;
            }
        }
    }
}

/* unvoiced component: per frame a 2N-sample block of white noise centred on the frame end (where the frame's
 * parameters apply), shaped per harmonic band in a 512-point FFT, then a sine synthesis window. Consecutive blocks
 * overlap by N and sin^2 + cos^2 = 1, so the noise power is continuous. Band l gets power uv_gain^2 * M_l^2 / 2. */
#define VMBE_UFFT 512
static void vmbe_unvoiced(struct vmbe_syn *S, const struct vmbe_par *p, float *out)
{
    static float re[VMBE_UFFT], im[VMBE_UFFT];
    for (int i = 0; i < VMBE_UFFT; i++) { re[i] = i < 2 * VMBE_N ? vm_randu(&S->rng) * 2 - 1 : 0; im[i] = 0; }
    vm_fft(re, im, VMBE_UFFT, 0);
    int L = p->L;
    float w0 = p->w0, bin = 2 * VMBE_PI / VMBE_UFFT;
    float k0 = vm_sqrt(3.0f * VMBE_PI / (2.0f * w0)) * S->uv_gain / (float)VMBE_UFFT;
    for (int k = 0; k <= VMBE_UFFT / 2; k++) {
        int l = (int)(vm_div((float)k * bin, w0) + 0.5f);
        float g = (l >= 1 && l <= L && !p->v[l]) ? p->M[l] * k0 : 0;
        re[k] *= g; im[k] *= g;
        if (k && k < VMBE_UFFT / 2) { re[VMBE_UFFT - k] = re[k]; im[VMBE_UFFT - k] = -im[k]; }
    }
    vm_fft(re, im, VMBE_UFFT, 1);
    for (int i = 0; i < VMBE_N; i++) {
        float wa = vm_sin(VMBE_PI * ((float)i + 0.5f) / (float)(2 * VMBE_N));            /* rising half  */
        out[i] += S->uvbuf[i] + re[i] * wa;
        S->uvbuf[i] = re[i + VMBE_N] * vm_cos(VMBE_PI * ((float)i + 0.5f) / (float)(2 * VMBE_N));  /* falling half */
    }
}

static void vmbe_synth(struct vmbe_syn *S, const struct vmbe_par *cur, float *out)
{
    const struct vmbe_par *pv = &S->prev;
    int Lmax = cur->L > pv->L ? cur->L : pv->L;
    float w1 = pv->w0, w2 = cur->w0;
    int nuv = 0;
    for (int l = 1; l <= cur->L; l++) nuv += !cur->v[l];
    float frac = cur->L ? (float)nuv / (float)cur->L : 0;
    for (int i = 0; i < VMBE_N; i++) out[i] = 0;
    /* phase regeneration (US 5,081,681): psi integrates the linearly interpolated fundamental */
    for (int l = 1; l <= VMBE_LMAX; l++) {
        S->psi[l] = vm_wrap(S->psi[l] + (w1 + w2) * (float)l * (float)VMBE_N * 0.5f);
        float r = (4 * l > cur->L) ? S->rph * frac * (vm_randu(&S->rng) * 2 - 1) * VMBE_PI : 0;
        float phi_old = S->phi[l];
        S->phi[l] = vm_wrap(S->psi[l] + r);
        if (l > Lmax) continue;
        float m1 = (l <= pv->L && pv->v[l]) ? pv->M[l] : 0;
        float m2 = (l <= cur->L && cur->v[l]) ? cur->M[l] : 0;
        if (m1 == 0 && m2 == 0) continue;
        float dw = w2 - w1; if (dw < 0) dw = -dw;
        if (m1 > 0 && m2 > 0 && l < S->lsmooth && dw < 0.1f * w2) {
            /* smooth: linear amplitude, phase cubic-free: frequency ramps linearly and a constant offset
             * dwc makes the phase meet phi_new at n = N */
            float dphi = vm_wrap(S->phi[l] - phi_old - (w1 + w2) * (float)l * (float)VMBE_N * 0.5f);
            float dwc = dphi / (float)VMBE_N;
            for (int n = 0; n < VMBE_N; n++) {
                float t = (float)n;
                float th = phi_old + (w1 * (float)l + dwc) * t + (w2 - w1) * (float)l * t * t / (2.0f * VMBE_N);
                out[n] += (m1 + (m2 - m1) * t / (float)VMBE_N) * vm_cos(th);
            }
        } else {
            for (int n = 0; n < VMBE_N; n++) {
                float t = (float)n, a = vm_div((float)(n - (VMBE_N - S->ramp) / 2), (float)S->ramp);
                if (a < 0) a = 0; else if (a > 1) a = 1;
                float s = 0;
                if (m1 > 0) s += (1 - a) * m1 * vm_cos(phi_old + w1 * (float)l * t);
                if (m2 > 0) s += a * m2 * vm_cos(S->phi[l] + w2 * (float)l * (t - (float)VMBE_N));
                out[n] += s;
            }
        }
    }
    vmbe_unvoiced(S, cur, out);
    S->prev = *cur;
}
#endif
