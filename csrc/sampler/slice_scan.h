/* A scan run never crosses a change of waveform pixel, peak bin, RMS
 * window or the 64-frame legacy overview group. Process the native PCM
 * exactly once and update each envelope once per run. All arithmetic is
 * 32-bit, including on ColdFire. */
#ifndef DNFW_SLICE_SCAN_H
#define DNFW_SLICE_SCAN_H
#include "slice_view.h"

static inline unsigned scan_limit(const struct slc_peak_cursor *c, unsigned n)
{
    if (c->whole_step) return 1;
    if (c->step * n <= c->frames - c->remainder) return n;
    return 1 + (c->frames - 1 - c->remainder) / c->step;
}

static inline void scan_advance(struct slc_peak_cursor *c, unsigned n)
{
    c->bin += c->whole_step * n;
    c->remainder += c->step * n;
    if (c->remainder >= c->frames) {
        c->remainder -= c->frames;
        c->bin++;
    }
}

struct scan_bounds { int low, high; };
static inline void scan_add(struct scan_bounds *b, int value)
{
    if (value < b->low) b->low = value;
    if (value > b->high) b->high = value;
}

static inline void scan_merge(const struct scan_bounds *b, signed char *lo, signed char *hi, unsigned at)
{
    int l = slc_pcm_signed(b->low), h = slc_pcm_signed(b->high);
    if (l < lo[at]) lo[at] = (signed char)l;
    if (h > hi[at]) hi[at] = (signed char)h;
}

static inline int scan_pcm(const unsigned char *p)
{
    return (short)(p[0] | p[1] << 8);
}

static inline int scan_mag(int v) { return v < 0 ? -v : v; }

/* Inputs start and end at valid PCM frames, not sector padding. An
 * incomplete RMS window carries across chunks just like the bin cursors. */
static void scan_pcm_chunk(const unsigned char *p, unsigned i, unsigned end,
        unsigned fb, unsigned frames, struct slc_peak_cursor *fine,
        struct slc_peak_cursor *pixel, struct slc_peak_cursor *src,
        signed char *lows, signed char *highs, signed char *pixel_lo, signed char *pixel_hi,
        signed char (*channels)[SLC_STEREO_COLUMNS], signed char (*contour)[96],
        unsigned char *peaks, int *peak, unsigned *env, unsigned env_max,
        unsigned hop, unsigned *count, unsigned *acc, unsigned *out)
{
    while (i < end) {
        unsigned n = 64u - (i & 63u);
        if (n > end - i) n = end - i;
        if (n > hop - *count) n = hop - *count;
        n = scan_limit(fine, n);
        n = scan_limit(pixel, n);
        n = scan_limit(src, n);
        struct scan_bounds mix = {32767,-32768}, left = mix, right = mix;
        unsigned energy = *acc;
        int top = 0;
        const unsigned char *stop = p + n * fb;
        if (fb == 4) {
            while (p < stop) {
                int l = scan_pcm(p), r = scan_pcm(p + 2);
                scan_add(&left, l);
                scan_add(&right, r);
                scan_add(&mix, (l + r) >> 1);
                int a = scan_mag(l), b = scan_mag(r);
                if (b > a) a = b;
                if (a > top) top = a;
                unsigned q = (unsigned)a >> 6;
                energy += q*q;
                p += 4;
            }
            scan_merge(&right, contour[2], contour[3], src->bin);
            scan_merge(&left, channels[0], channels[1], fine->bin);
            scan_merge(&right, channels[2], channels[3], fine->bin);
        } else {
            while (p < stop) {
                int v = scan_pcm(p);
                scan_add(&mix, v);
                unsigned q = (unsigned)scan_mag(v) >> 6;
                energy += q*q;
                p += 2;
            }
            left = mix;
            top = -mix.low > mix.high ? -mix.low : mix.high;
        }
        scan_merge(&left, contour[0], contour[1], src->bin);
        scan_merge(&mix, lows, highs, fine->bin);
        scan_merge(&mix, pixel_lo, pixel_hi, pixel->bin);
        scan_advance(fine, n);
        scan_advance(pixel, n);
        scan_advance(src, n);
        unsigned col = (i >> 6) * 1024u / ((frames >> 6) + 1u);
        unsigned pk = top >= 32768 ? 255 : (unsigned)top >> 7;
        if (pk > peaks[col]) peaks[col] = (unsigned char)pk;
        if ((top >> 8) > *peak) *peak = top >> 8;
        *count += n;
        if (*count == hop) {
            if (*out < env_max) env[(*out)++] = energy / hop;
            *count = energy = 0;
        }
        *acc = energy;
        i += n;
    }
}
#endif
