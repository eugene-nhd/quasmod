/* BUG-08: display the native MnM send, unsigned storage with centre at 64. */
#ifndef MFX_DSND_CONTROL_H
#define MFX_DSND_CONTROL_H
static inline void mfx_dsnd_text(int raw, char *out)
{
    int v = raw >> 8;
    v = v < 0 ? 0 : v > 127 ? 127 : v;
    v -= 64;
    if (v < 0) { *out++ = '-'; v = -v; }
    else if (v > 0) *out++ = '+';
    if (v >= 10) *out++ = (char)('0' + v / 10);
    *out++ = (char)('0' + v % 10);
    *out = 0;
}
#endif
