/* BUG-01: integer-only view geometry shared by the firmware and native tests. */
#ifndef DN2_SLICE_ZOOM_H
#define DN2_SLICE_ZOOM_H
#define SLC_ZOOM_STEPS 16u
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
#endif
