#ifndef SMP_SLICE_GRID_H
#define SMP_SLICE_GRID_H

/* The fixed-count editor grid may move a boundary to a nearby attack.
 * On quiet material, or without analysis, keep that boundary exactly on the grid.
 * Digitakt II OS 1.17 searches [nominal - 2880, nominal + 2880). On tiny
 * slices, shrink the window so every selected region stays at least a frame wide. */
static inline unsigned slc_grid_noise_floor(const unsigned *energy, unsigned bins)
{
    unsigned peak = 0;
    for (unsigned i = 0; i < bins; ++i)
        if (energy[i] > peak) peak = energy[i];
    return peak / 10000u;
}

static inline int slc_grid_attack(const unsigned *energy, unsigned i, unsigned floor)
{
    if (!i || energy[i] <= floor) return 0;
    unsigned first = i > 4u ? i - 4u : 0u, sum = 0;
    for (unsigned j = first; j < i; ++j) sum += energy[j] / 4u;
    return energy[i] / 4u > sum * 4u / (i - first);
}

static inline int slc_grid_starts(unsigned *out, unsigned frames, int count,
                                  const unsigned *energy, unsigned bins, unsigned hop)
{
    if (!frames || count < 1) return 0;
    if (count > 64) count = 64;
    if (frames < (unsigned)count) count = (int)frames;
    unsigned width = frames / (unsigned)count, remainder = frames % (unsigned)count;
    unsigned radius = width / 2u;
    if (radius > 2880u) radius = 2880u;
    unsigned floor = energy ? slc_grid_noise_floor(energy, bins) : 0;
    for (unsigned i = 0; i < (unsigned)count; ++i) {
        /* floor(i * frames / count), including samples longer than 2^32 / 64. */
        unsigned nominal = width * i + remainder * i / (unsigned)count;
        out[i] = nominal;
        if (!energy || !bins || !hop || !radius) continue;
        unsigned lo = nominal > radius ? nominal - radius : 0u;
        unsigned first = lo / hop;
        if (first * hop < lo) ++first;
        unsigned last = (nominal + radius - 1u) / hop;
        if (last >= bins) last = bins - 1u;
        unsigned best_distance = radius + 1u;
        int rising = first && first <= last && slc_grid_attack(energy, first - 1u, floor);
        for (unsigned k = first; k <= last; ++k) {
            int attack = k ? slc_grid_attack(energy, k, floor) : energy[0] > floor;
            if (attack && !rising) {
                unsigned frame = k * hop;
                unsigned distance = frame < nominal ? nominal - frame : frame - nominal;
                if (distance < best_distance) {
                    out[i] = frame;
                    best_distance = distance;
                }
            }
            rising = attack;
        }
    }
    return count;
}

#endif
