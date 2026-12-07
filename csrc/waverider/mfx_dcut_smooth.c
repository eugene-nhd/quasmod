/* The native smoother treats its Q16 state and source word as signed.
 * DCUT alone now spans both halves of the word. Its coefficients are
 * a=0x7c290000 and b=0x03d70000 in Q31, with a+b exactly 1.
 *
 * If the old state and target have the same sign bit, the native result
 * is already the unsigned interpolation modulo 2^32. If they differ,
 * the unsigned result differs by exactly +/- 2*b = 0x07ae0000. This is
 * an integral Q16 offset, so both the full state and rounded output can
 * be corrected without changing the native multiplication or rounding.
 *
 * The four-byte mask lives in this invocation's native stack frame. No
 * source parameter is modified, and no persistent state is introduced. */
#include "mfx_dcut_mirror.h"

typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;

#ifndef MFX_DCUT_SOURCE
#define MFX_DCUT_SOURCE ((const volatile u16 *)0x80003af0u)
#endif
#ifndef MFX_DCUT_SMOOTH_STATE
#define MFX_DCUT_SMOOTH_STATE ((volatile u32 *)0x8000de60u)
#endif
#ifndef MFX_DCUT_SMOOTH_OUT
#define MFX_DCUT_SMOOTH_OUT ((volatile u16 *)MFX_DCUT_MIRROR_BASE)
#endif
#ifndef MFX_DCUT_VSOUND
#define MFX_DCUT_VSOUND(v) (*(const u8 *volatile *)(0x800052a8u + 4u*(v)))
#endif

u32 mfx_dcut_smooth_mask(const volatile u16 *source)
{
    if (source != MFX_DCUT_SOURCE)
        return 0;
    u32 mask = 0;
    for (u32 voice = 0, cell = MFX_DCUT_FIRST_CELL; voice < MFX_DCUT_VOICES; ++voice, cell += MFX_DCUT_VOICE_WORDS) {
        const u8 *sound = MFX_DCUT_VSOUND(voice);
        if (!sound || sound[0xdf] != 14)
            continue;
        u32 high = source[cell] >> 15;
        if (high != MFX_DCUT_SMOOTH_STATE[cell] >> 31)
            mask |= 1u << (voice + (high ? 0 : 16));
    }
    return mask;
}

void mfx_dcut_smooth_correct(u32 mask)
{
    for (u32 voice = 0, cell = MFX_DCUT_FIRST_CELL; voice < MFX_DCUT_VOICES; ++voice, cell += MFX_DCUT_VOICE_WORDS) {
        u32 bit = 1u << voice;
        u32 correction;
        if (mask & bit)
            correction = 0x07ae0000u;
        else if (mask & (bit << 16))
            correction = 0u - 0x07ae0000u;
        else
            continue;
        MFX_DCUT_SMOOTH_STATE[cell] += correction;
        MFX_DCUT_SMOOTH_OUT[cell] += correction >> 16;
    }
}
