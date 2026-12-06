/* Signed DCUT display; preserve the existing 0..127 low-pass sound words.
 * 127 is neutral, 0..126 low-pass, 128..254 high-pass. */
#ifndef MFX_DCUT_CONTROL_H
#define MFX_DCUT_CONTROL_H
static inline void mfx_dcut_text(int raw, char *out)
{
    int v = raw >> 8;
    v = v < 0 ? 0 : v > 254 ? 254 : v;
    v -= 127;
    if (v < 0) { *out++ = '-'; v = -v; }
    else if (v > 0) *out++ = '+';
    if (v >= 100) { *out++ = (char)('0' + v / 100); v %= 100;
        *out++ = (char)('0' + v / 10); }
    else if (v >= 10) *out++ = (char)('0' + v / 10);
    *out++ = (char)('0' + v % 10);
    *out = 0;
}
#endif
