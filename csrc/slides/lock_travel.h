/* The stock RAM pool is 80 records, indexed by slot and exact track byte.
 * A lock is a raw parameter word, 0xffff means no lock on this step. */
static int sl_follow_record(unsigned char *pool, unsigned int track, unsigned int slot,
                            int previous, int next, int lo, int hi)
{
    if (lo >= hi || lo < -32768 || hi > 65535 || track >= 16 || slot > 100)
        return 0;
    int delta = lo < 0 ? (short)next - (short)previous : next - previous;
    if (!delta)
        return 0;
    for (int i = 0; i < 80; ++i) {
        unsigned char *r = pool + 258 * i;
        if (r[0] != slot || r[1] != track)
            continue;
        int changed = 0;
        for (int step = 0; step < 128; ++step) {
            unsigned short *word = (unsigned short *)(r + 2 + 2 * step);
            if (*word == 0xffff)
                continue;
            int value = (lo < 0 ? (short)*word : (int)*word) + delta;
            value = value < lo ? lo : value > hi ? hi : value;
            if ((unsigned short)value == 0xffff)
                value = value == -1 ? ((lo <= -2 && (delta < 0 || hi < 0)) ? -2 : 0) : 65534;
            if (*word != (unsigned short)value) {
                *word = (unsigned short)value;
                changed = 1;
            }
        }
        return changed;
    }
    return 0;
}
