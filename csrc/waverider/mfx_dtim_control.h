/* FR-03: musical DTIM detents. Shared by the ColdFire UI and native M4 tests.
 * Monomachine time = (value + 1) / 64 beats: 63, not 64, is 1/4.
 * No global state and no change to stored parameter units. */
#ifndef MFX_DTIM_CONTROL_H
#define MFX_DTIM_CONTROL_H

/* The delay targets a 128-row ROM table. One unmodified live detent should
 * move one row, while a held step can still store its full 8.8 lock word. */
static inline int mfx_dtim_turn(int value, int delta)
{
    if (delta < -127)
        return 0;
    if (delta > 127)
        return 127 << 8;
    int next = value + delta * 256;
    return next < 0 ? 0 : next > (127 << 8) ? 127 << 8 : next;
}

static inline int mfx_dtim_snap(int value, int delta)
{
    static const unsigned char notes[] = {0, 1, 3, 7, 15, 31, 63, 127};
    if (delta > 0) {
        for (unsigned int i = 0; i < sizeof notes; i++)
            if (((int)notes[i] << 8) > value)
                return (int)notes[i] << 8;
        return 127 << 8;
    }
    if (delta < 0) {
        for (int i = (int)sizeof notes - 1; i >= 0; i--)
            if (((int)notes[i] << 8) < value)
                return (int)notes[i] << 8;
        return 0;
    }
    return value;
}

static inline const char *mfx_dtim_note(int value)
{
    switch (value) {
    case 0: return "1/256";
    case 1 << 8: return "1/128";
    case 3 << 8: return "1/64";
    case 7 << 8: return "1/32";
    case 15 << 8: return "1/16";
    case 31 << 8: return "1/8";
    case 63 << 8: return "1/4";
    case 127 << 8: return "1/2";
    default: return 0;
    }
}
#endif
