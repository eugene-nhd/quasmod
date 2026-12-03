/* BUG-02: consume a held-picker key and return its direction in menu rows. */
#ifndef DN2_SAMPLE_LOCK_KEYS_H
#define DN2_SAMPLE_LOCK_KEYS_H
static int smp_lock_leaves(unsigned code)
{
    return (code >= 1u && code <= 9u) || code == 16u || code == 18u
           || (code >= 22u && code <= 24u) || (code >= 49u && code <= 51u);
}
static int smp_lock_arrow_item(unsigned char *it, int active)
{
    if (!active || it[0] != 0) return 0;
    unsigned code = (unsigned)it[4] << 24 | (unsigned)it[5] << 16
                  | (unsigned)it[6] << 8 | it[7];
    unsigned flags = (unsigned)it[8] << 24 | (unsigned)it[9] << 16
                   | (unsigned)it[10] << 8 | it[11];
    if ((code != 11u && code != 14u) || !(flags & 1u) || (flags & 16u)) return 0;
    it[0] = 0xFF;                              /* handled here, out of the stock event switch */
    return code == 14u ? 1 : -1;
}
#endif
