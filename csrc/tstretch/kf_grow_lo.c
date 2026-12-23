/* kf_grow_lo.c: kf.c's analyzer, left side, apart (the right: kf_grow_hi.s). ep/stretch; heavylight's, AGPL-3.0 */
#include "kf.h"
/* ---- the PCM ------------------------------------------------------------ */

/* sample r (wrapped), int16, to x_: the aligned word and a shift, as the SHARC
   build reads it (no 16-bit loads there); the buffer is readable to the next word */
#define KX(pcm_, r_, x_) do { \
        if (((pcm_) & 1u) != 0u) {   /* ep/stretch (TSTRETCH): a stereo frame's mid */ \
            const uintptr_t s_ = ((pcm_) & ~(uintptr_t)1) + 4u * (uint32_t)(r_); \
            const int32_t sw_ = *(const int32_t *)s_; \
            x_ = (((int32_t)((uint32_t)sw_ << 16) >> 16) + (sw_ >> 16)) >> 1; \
        } else { \
        const uintptr_t a_ = (pcm_) + 2u * (uint32_t)(r_); \
        const uint32_t w_ = *(const uint32_t *)(a_ & ~(uintptr_t)3); \
        if ((a_ & 2u) != 0u) x_ = (int32_t)w_ >> 16; \
        else x_ = (int32_t)(w_ << 16) >> 16; \
        } \
    } while (0)

/* ep/stretch (TSTRETCH): x_l, x_r = sample r's channels (a mono sample: both its one) */
#define KX2(pcm_, r_, xl_, xr_) do { \
        if (((pcm_) & 1u) != 0u) { \
            const uintptr_t s_ = ((pcm_) & ~(uintptr_t)1) + 4u * (uint32_t)(r_); \
            const int32_t sw_ = *(const int32_t *)s_; \
            xl_ = (int32_t)((uint32_t)sw_ << 16) >> 16; \
            xr_ = sw_ >> 16; \
        } else { KX(pcm_, r_, xl_); xr_ = xl_; } \
    } while (0)

static int32_t kx(const kf_voice *v, int32_t r)
{
    int32_t x;
    KX(v->pcm, r, x);
    return x;
}

/* an unwrapped position into [0, n): positions stay within a few samples' or a
   leash's reach of the sample, so this loops at most a couple of times */
static int32_t kwrap(const kf_voice *v, int32_t r)
{
    while (r >= v->n) r -= v->n;
    while (r < 0) r += v->n;
    return r;
}

/* Is position c a keyframe? The derivative is the central difference
   d(u) = x(u+1) - x(u-1); an extremum lies where it changes sign between c-1 and
   c, snapped to c: d0 = x(c) - x(c-2), d1 = x(c+1) - x(c-1). Every input is the
   PCM around c, so the test is the same whichever direction the window grows --
   except the threshold, which compares x(c) with the outermost keyframe on the
   side being extended (vref). */
#define KTURN(xm2_, xm1_, x0_, xp1_, vref_, eps_, key_) do { \
        const int32_t d0_ = (x0_) - (xm2_); \
        const int32_t d1_ = (xp1_) - (xm1_); \
        int32_t t_ = 0; \
        if (d0_ > 0) { if (d1_ <= 0) t_ = 1; } \
        else if (d0_ < 0) { if (d1_ >= 0) t_ = 1; } \
        key_ = 0; \
        if (t_) { \
            int32_t df_ = (x0_) - (vref_); \
            if (df_ < 0) df_ = -df_; \
            if (df_ > (eps_)) key_ = 1; \
        } \
    } while (0)

/* Analyse up to hi_need on the right (kf_grow_hi), then down to lo_need on the
   left (kf_grow_lo). Full, a keyframe added on one side drops the outermost on
   the other. On the DSP these are kf/sharc/run.asm, which must match bit for bit. */
void kf_grow_lo(kf_voice *v, int32_t lo_need, int32_t eps)
{
    const uintptr_t pcm = v->pcm;
    const int32_t n = v->n;
    int32_t key;
    if (v->lo_stale) {   /* evicted at this end: its outermost keyframe now */
        v->lo_r = kwrap(v, v->lo);
        v->v_lo = kx(v, v->lo_r);
        v->lo_stale = 0;
    }
    int32_t c = v->lo - 1;
    int32_t rc = v->lo_r - 1;
    if (rc < 0) rc += n;
    int32_t r, xm2, xm1, x0, xp1;
    r = rc + 1; if (r >= n) r -= n; KX(pcm, r, xp1);
    KX(pcm, rc, x0);
    r = rc - 1; if (r < 0) r += n; KX(pcm, r, xm1);
    int32_t rm = rc - 2;
    if (rm < 0) rm += n;
    KX(pcm, rm, xm2);
    for (;;) {
        KTURN(xm2, xm1, x0, xp1, v->v_lo, eps, key);
        if (key) {
            if (v->count >= v->mask - 1) {   /* full: two slots stay free (the DSP's sentinels, above the top and below the base) */
                v->count--;
                v->hi = v->ring[(v->base + v->count - 1) & v->mask];
                v->hi_stale = 1;
            }
            v->base--;
            v->ring[v->base & v->mask] = c;
            v->count++;
            v->n_keys++;
            v->v_lo = x0;
        }
        if (c <= lo_need) break;
        c--;
        xp1 = x0;
        x0 = xm1;
        xm1 = xm2;
        rc = rc - 1;
        if (rc < 0) rc += n;
        rm = rc - 2;
        if (rm < 0) rm += n;
        KX(pcm, rm, xm2);
    }
    v->lo = c;
    v->lo_r = rc;
}
