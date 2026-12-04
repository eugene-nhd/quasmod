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

/* 0.648-t3 (owner, v0.642's rule, "Holding FUNC, it should snap in relation to the length of the
 * encoder", applied to FR-03's divisions): a FUNC turn moves one note division for every
 * DTIM_FUNC_DETENTS detents of the knob's travel (its acceleration counted, as travel() in fmt.c
 * counts it), the first after half that, so 1/256..1/2 takes about 104 detents, near the knob's own
 * 127. Each knob event moves it once (SEQ: a second setter write for the same event passes the value
 * through). A new gesture (another sound or record, the other way, a pause over 3000 ticks, or a value
 * that changed underneath) anchors at the value's division: the one below turning up, the one above
 * turning down. Before the first step the value is returned untouched (its fine part kept); after it,
 * always an exact division row, never moved against the turn. */
#define DTIM_FUNC_DETENTS 16
/* The divisions are rows 2^i - 1, i 0..7 (1/256 .. 1/2). A gesture's anchor: the division at or
 * below VALUE turning up (DELTA > 0), at or above it turning down. */
static inline int mfx_dtim_func_anchor(int value, int delta)
{
    int i = 0;
    while (((2 << i) - 1) << 8 <= value)      /* stops by i 7: row 255 is past every value */
        i++;
    if (delta < 0 && ((1 << i) - 1) << 8 != value && i < 7)
        i++;
    return i;
}

/* The value after ACC detents (signed, the gesture's sum) from ANCHOR: before the first step VALUE
 * itself, untouched; then the division ANCHOR +- steps, held to 1/256..1/2, never against the turn. */
static inline int mfx_dtim_func_step(int anchor, int acc, int value)
{
    int steps = ((acc < 0 ? -acc : acc) + DTIM_FUNC_DETENTS / 2) / DTIM_FUNC_DETENTS;
    int i = anchor + (acc > 0 ? steps : -steps);
    i = i < 0 ? 0 : i > 7 ? 7 : i;
    int to = ((1 << i) - 1) << 8;
    return steps && (acc > 0 ? to > value : to < value) ? to : value;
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
