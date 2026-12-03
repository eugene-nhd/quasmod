/* BUG-01: integer-only view geometry shared by the firmware and native tests. */
#ifndef DN2_SLICE_ZOOM_H
#define DN2_SLICE_ZOOM_H
#define SLC_ZOOM_STEPS 16u
#define SLC_GLIDE_DURATION 144u /* 96 ms at 1,500 UI ticks/s */
static unsigned slc_zoom_max(unsigned frames)
{
    unsigned z = 0;
    while (z < 16u && (frames >> (z + 1u)) >= 128u) ++z;
    return z * SLC_ZOOM_STEPS;
}
static unsigned slc_zoom_span(unsigned frames, unsigned zoom)
{
    unsigned max = slc_zoom_max(frames);
    if (zoom > max) zoom = max;
    unsigned full = frames >> (zoom / SLC_ZOOM_STEPS);
    unsigned delta = full - (full >> 1), fraction = zoom % SLC_ZOOM_STEPS;
    /* Split before multiplying: no overflow even for a very long sample. */
    unsigned v = full - (delta / SLC_ZOOM_STEPS) * fraction
                      - ((delta % SLC_ZOOM_STEPS) * fraction) / SLC_ZOOM_STEPS;
    unsigned floor = frames < 128u ? frames : 128u;
    return v < floor ? floor : v;
}
static unsigned slc_ease(unsigned elapsed)
{
    if (elapsed >= SLC_GLIDE_DURATION) return 1024u;
    unsigned t = elapsed * 1024u / SLC_GLIDE_DURATION;
    return (t * t * (3072u - 2u * t)) >> 20; /* smoothstep, zero slope at both ends */
}
static unsigned slc_lerp(unsigned from, unsigned to, unsigned ease)
{
    unsigned d = from > to ? from - to : to - from;
    unsigned step = (d >> 10) * ease + (((d & 1023u) * ease) >> 10);
    return from > to ? from - step : from + step;
}
struct slc_glide_state { unsigned from0, fromn, to0, ton, start; };
static void slc_glide_retarget(struct slc_glide_state *s, unsigned now,
                               unsigned to0, unsigned ton, unsigned *vis0, unsigned *visn)
{
    if (s->to0 == to0 && s->ton == ton) return;
    unsigned e = slc_ease(now - s->start);
    /* Preserve sub-step time when either ease or movement rounds to zero;
     * restarting then would freeze a deep view during continuous fast turns. */
    unsigned next0 = slc_lerp(s->from0, s->to0, e);
    unsigned nextn = slc_lerp(s->fromn, s->ton, e);
    if (e && (next0 != *vis0 || nextn != *visn || e == 1024u)) {
        *vis0 = next0; *visn = nextn;
        s->from0 = *vis0; s->fromn = *visn; s->start = now;
    }
    s->to0 = to0; s->ton = ton;
}
#endif
