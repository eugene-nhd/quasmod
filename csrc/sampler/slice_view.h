/* Slice display arithmetic. Keep this 32-bit: ColdFire must not link the
 * unsupported libgcc 64-bit helpers. Shared with the sample peak analyser. */
#ifndef DNFW_SLICE_VIEW_H
#define DNFW_SLICE_VIEW_H

#define SLC_WAVE_COLUMNS 126u
#define SLC_PEAK_COLUMNS 8192u
#define SLC_WINDOW_COLUMNS SLC_WAVE_COLUMNS
/* The stereo overview has the same angular resolution as the mono overview. */
#define SLC_STEREO_COLUMNS SLC_PEAK_COLUMNS
#define SLC_RAW_BANKS 6u
#define SLC_RAW_PAGE 2048u
#define SLC_MID_COLUMNS 4096u
#define SLC_MID_BASE 0x94000u
#define SLC_STEREO_BASE 0x9C000u
_Static_assert(SLC_MID_BASE + 8u*SLC_MID_COLUMNS <= SLC_STEREO_BASE &&
               SLC_STEREO_BASE + 4u*SLC_STEREO_COLUMNS <= 0x100000u,
               "two local envelope banks and one stereo overview fit below library RAM");

/* floor(value * scale / whole), 0 <= value <= whole, scale <= 8192.
 * A remainder accumulator avoids overflow even for a full 32-bit frame count. */
static inline unsigned int slc_ratio(unsigned int value, unsigned int whole,
                                     unsigned int scale)
{
    if (!whole || !scale) return 0;
    if (value >= whole) return scale;
    if (value <= 0xffffffffu / scale) return value * scale / whole;
    unsigned int q = 0, r = 0;
    for (unsigned int bit = 8192u; bit; bit >>= 1) {
        q <<= 1;
        if (r >= whole - r) { r -= whole - r; q++; }
        else r += r;
        if (scale & bit) {
            if (r >= whole - value) { r -= whole - value; q++; }
            else r += value;
        }
    }
    return q;
}

/* floor(total * part / parts), part <= parts <= 1024. Split BEFORE
 * multiplying, but retain the remainder so the final boundary is exact. */
static inline unsigned int slc_partition(unsigned int total, unsigned int part,
                                         unsigned int parts)
{
    if (!parts) return 0;
    return (total / parts) * part + (total % parts) * part / parts;
}

/* The Slice-only cache uses exact frame ranges. The recorder retains its
 * existing 1,024-column cache and is not affected by this format. */
static inline unsigned int slc_peak_bin(unsigned int frame, unsigned int frames)
{
    if (!frames) return 0;
    if (frame >= frames) frame = frames - 1u;
    return slc_ratio(frame, frames, SLC_PEAK_COLUMNS);
}

static inline unsigned int slc_wave_peak(const unsigned char *peaks,
        unsigned int frames, unsigned int start, unsigned int span, unsigned int column)
{
    if (!peaks || !frames || !span || start >= frames || column >= SLC_WAVE_COLUMNS)
        return 0;
    if (span > frames - start) span = frames - start;
    unsigned int first = start + slc_partition(span, column, SLC_WAVE_COLUMNS);
    unsigned int end = start + slc_partition(span, column + 1u, SLC_WAVE_COLUMNS);
    unsigned int lo = slc_peak_bin(first, frames);
    unsigned int hi = slc_peak_bin(end > first ? end - 1u : first, frames);
    unsigned int peak = 0;
    for (unsigned int k = lo; k <= hi; k++)
        if (peaks[k] > peak) peak = peaks[k];
    return peak;
}

static inline unsigned int slc_pcm_peak(int sample)
{
    unsigned int magnitude = (unsigned int)(sample < 0 ? -sample : sample);
    unsigned int peak = magnitude >> 7;
    return peak > 255u ? 255u : peak;          /* -32768 must not wrap to silence */
}

static inline int slc_pcm_signed(int sample)
{
    /* The signed top byte, with defined C rounding for negative input. */
    return sample < 0 ? -((-sample + 255) / 256) : sample / 256;
}

static inline void slc_bounds_add(unsigned int bin, signed char *low, signed char *high,
                                   int sample)
{
    if (bin >= SLC_PEAK_COLUMNS) return;
    int v = slc_pcm_signed(sample);
    if (v < low[bin]) low[bin] = (signed char)v;
    if (v > high[bin]) high[bin] = (signed char)v;
}

static inline void slc_cache_bounds(const signed char *low, const signed char *high,
        unsigned int frames, unsigned int cache_columns, unsigned int start,
        unsigned int span, unsigned int column,
        int *out_low, int *out_high)
{
    int bottom = 127, top = -128;
    if (low && high && frames && span && start < frames && column < SLC_WAVE_COLUMNS) {
        if (span > frames - start) span = frames - start;
        /* The freshly read viewport already has exact pixel footprints; do
         * not re-bin it, which would include a neighbour's extrema. */
        if (cache_columns == SLC_WAVE_COLUMNS && !start && span == frames) {
            if (low[column] <= high[column]) { bottom = low[column]; top = high[column]; }
            *out_low = bottom <= top ? bottom : 0;
            *out_high = bottom <= top ? top : 0;
            return;
        }
        unsigned int first = start + slc_partition(span, column, SLC_WAVE_COLUMNS);
        unsigned int end = start + slc_partition(span, column + 1u, SLC_WAVE_COLUMNS);
        unsigned int lo = slc_ratio(first, frames, cache_columns);
        unsigned int hi = slc_ratio(end > first ? end - 1u : first, frames, cache_columns);
        for (unsigned int k = lo; k <= hi; k++) {
            if (low[k] > high[k]) continue;   /* unoccupied bins when sample is short */
            if (low[k] < bottom) bottom = low[k];
            if (high[k] > top) top = high[k];
        }
    }
    if (bottom > top) bottom = top = 0;
    *out_low = bottom;
    *out_high = top;
}

static inline void slc_wave_bounds(const signed char *low, const signed char *high,
        unsigned int frames, unsigned int start, unsigned int span, unsigned int column,
        int *out_low, int *out_high)
{
    slc_cache_bounds(low, high, frames, SLC_PEAK_COLUMNS, start, span, column, out_low, out_high);
}

/* Advance floor(frame * SLC_PEAK_COLUMNS / frames) without division in the
 * sample loop. This preserves detail below 64 frames and has constant cost. */
struct slc_peak_cursor {
    unsigned int frames, bin, remainder, step, whole_step, columns;
};

static inline void slc_peak_cursor_width(struct slc_peak_cursor *c, unsigned int frames,
                                         unsigned int columns)
{
    c->frames = frames;
    c->columns = columns;
    c->bin = c->remainder = 0;
    c->step = frames ? columns % frames : 0;
    c->whole_step = frames ? columns / frames : 0;
}

static inline void slc_peak_cursor_reset(struct slc_peak_cursor *c, unsigned int frames)
{
    slc_peak_cursor_width(c, frames, SLC_PEAK_COLUMNS);
}

static inline void slc_pixel_cursor_reset(struct slc_peak_cursor *c, unsigned int frames)
{
    slc_peak_cursor_width(c, frames, SLC_WINDOW_COLUMNS);
    /* Bin i contains [floor(N*i/W), floor(N*(i+1)/W)). For frame f the
     * corresponding bin is floor(((f+1)*W-1)/N), with no wide multiply. */
    if (frames) {
        c->bin = (SLC_WINDOW_COLUMNS - 1u) / frames;
        c->remainder = (SLC_WINDOW_COLUMNS - 1u) % frames;
    }
}

static inline void slc_peak_cursor_next(struct slc_peak_cursor *c)
{
    if (!c->frames || c->bin >= c->columns) return;
    c->bin += c->whole_step;
    if (c->remainder >= c->frames - c->step) {
        c->remainder -= c->frames - c->step;
        c->bin++;
    } else c->remainder += c->step;
}

static inline void slc_peak_cursor_add(struct slc_peak_cursor *c, unsigned char *peaks,
                                        unsigned int peak)
{
    if (!c->frames || c->bin >= c->columns) return;
    if (peak > peaks[c->bin]) peaks[c->bin] = (unsigned char)peak;
    slc_peak_cursor_next(c);
}

static inline int slc_frame_x(unsigned int frame, unsigned int start, unsigned int span)
{
    if (!span || frame < start || frame - start > span) return -1;
    return 1 + (int)slc_ratio(frame - start, span, SLC_WAVE_COLUMNS);
}

/* Digitakt II 1.17, 0x4001b866..0x4001b8f2. Keep the original single-
 * precision anchor and its complement. Independent integer divisions can
 * round a detent to the adjacent frame, which accumulates while panning.
 * The binary32 helpers are present verbatim in stock Digitone II 1.11.
 * Pass their bits in integer registers, matching the original ColdFire ABI. */
#ifdef __m68k__
typedef unsigned int slc_fp;
#define SLC_FROM_INT ((slc_fp (*)(int))0x401794ce)
#define SLC_TO_INT   ((int (*)(slc_fp))0x40179732)
#define SLC_MUL      ((slc_fp (*)(slc_fp, slc_fp))0x40178624)
#define SLC_DIV      ((slc_fp (*)(slc_fp, slc_fp))0x40178766)
#define SLC_SUB      ((slc_fp (*)(slc_fp, slc_fp))0x4017833c)
#define SLC_HALF 0x3f000000u
#define SLC_ONE 0x3f800000u
#define SLC_TENTH 0x3dcccccdu
#else
typedef float slc_fp;
#define SLC_FROM_INT(x) ((float)(x))
#define SLC_TO_INT(x) ((int)(x))
#define SLC_MUL(a,b) ((a)*(b))
#define SLC_DIV(a,b) ((a)/(b))
#define SLC_SUB(a,b) ((a)-(b))
#define SLC_HALF 0.5f
#define SLC_ONE 1.0f
#define SLC_TENTH 0.1f
#endif

static inline void slc_zoom(unsigned int *start, unsigned int *span,
        unsigned int frames, unsigned int anchor, int delta)
{
    if (!delta || !*span || *span > frames || *start > frames - *span) return;
    unsigned int minimum = frames < 144u ? frames : 144u;
    if (*span < minimum) return;
    unsigned int step = *span / SLC_WAVE_COLUMNS;
    unsigned int magnitude = (unsigned int)(delta < 0 ? -delta : delta);
    if (!step || magnitude > 0xffffffffu / step) return;
    magnitude *= step;
    unsigned int a = *start, e = a + *span;
    if (magnitude > 0x7fffff80u || *span > 0x7fffffffu) return;
    slc_fp weight = SLC_HALF;
    if (anchor >= a && anchor <= e)
        weight = SLC_DIV(SLC_FROM_INT(anchor - a), SLC_FROM_INT(*span));
    slc_fp distance = SLC_FROM_INT(magnitude);
    unsigned int left = SLC_TO_INT(SLC_MUL(distance, weight));
    unsigned int right = SLC_TO_INT(SLC_MUL(distance, SLC_SUB(SLC_ONE, weight)));
    if (delta > 0) {
        a = left < frames - minimum - a ? a + left : frames - minimum;
        e = right < e - minimum ? e - right : minimum;
    } else {
        a = left < a ? a - left : 0;
        e = right < frames - e ? e + right : frames;
    }
    if (e >= a && e - a >= minimum) { *start = a; *span = e - a; }
}

static inline unsigned int slc_pan(unsigned int start, unsigned int span,
        unsigned int frames, int delta, int pressed)
{
    if (!span || span > frames || start > frames - span || !delta) return start;
    unsigned int step = pressed ? frames / 128u : span / 60u;
    unsigned int count = (unsigned int)(delta < 0 ? -delta : delta);
    if (!step || count > 0xffffffffu / step) return start;
    unsigned int distance = step * count;
    if (delta < 0) return distance <= start ? start - distance : start;
    return distance <= frames - span - start ? start + distance : start;
}

/* Digitakt II 1.17, 0x4001aac2, mode 3 with a 0.1f margin. Its strict
 * half-span test also repositions the view when an edit lands at center. */
static inline unsigned int slc_follow(unsigned int start, unsigned int span,
        unsigned int frames, unsigned int marker)
{
    if (!span || span > frames || start > frames - span) return start;
    unsigned int margin = span / 10u, origin = start;
    unsigned int near_center = start + span / 2u;
    unsigned int far_center = start + (span - span / 2u);
    if (marker == near_center || marker == far_center) {
        slc_fp weight = marker == near_center ? SLC_TENTH : SLC_SUB(SLC_ONE, SLC_TENTH);
        unsigned int offset = SLC_TO_INT(SLC_MUL(SLC_FROM_INT(span), weight));
        origin = marker > offset ? marker - offset : 0u;
    } else if (marker < start + margin) origin = marker > margin ? marker - margin : 0u;
    else if (marker > start + span - margin) origin = marker - (span - margin);
    return origin > frames - span ? frames - span : origin;
}

/* The DSP sends a fraction of the entire source, even for a reversed
 * or looped slice. Split the product first. Both terms fit in 32 bits
 * even on a full pool and rounding cannot carry past the final frame. */
static inline unsigned int slc_voice_frame(unsigned int frames, int pos)
{
    const unsigned int one = 65534u;
    if (!frames || (unsigned int)pos > one) return ~0u;
    unsigned int p = (unsigned int)pos;
    unsigned int f = (frames / one) * p + ((frames % one) * p + one/2u) / one;
    return f < frames ? f : frames - 1u;
}

/* The view that keeps an edited marker a tenth of it or more inside: moved only as far as that
 * takes (unlike slc_follow, which also jumps when the marker lands on the view's centre). */
static inline unsigned int slc_keep(unsigned int start, unsigned int span,
        unsigned int frames, unsigned int marker)
{
    unsigned int margin = span / 10u;
    if (!span || span >= frames) return 0;
    if (marker < start + margin) start = marker > margin ? marker - margin : 0u;
    else if (marker > start + span - margin) start = marker - (span - margin);
    return start > frames - span ? frames - span : start;
}

/* CMD_PREVIEW uses pairs of PCM16 frames. Match its alignment and first pass,
 * then wrap to the edited loop point rather than restarting at slice START. */
static inline unsigned int slc_preview_frame(unsigned int start, unsigned int end,
        unsigned int loop, int looping, unsigned int elapsed_frames)
{
    start &= ~1u;
    end &= ~1u;
    if (end <= start) return 0xffffffffu;
    unsigned int length = end - start;
    if (elapsed_frames < length) return start + elapsed_frames;
    if (!looping) return 0xffffffffu;
    loop &= ~1u;
    if (loop < start) loop = start;
    if (loop > end - 2u) loop = end - 2u;
    return loop + (elapsed_frames - length) % (end - loop);
}
#endif
