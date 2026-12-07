/* Native modulation assumes a 0..127 parameter. Only the new DCUT slot of
 * an actually sounding filter-14 sound extends that range to 0..254.
 * The destination address identifies the voice, including sound locks. */
#include "mfx_dcut_mirror.h"

typedef unsigned char u8;
typedef unsigned short u16;
#ifndef MFX_DCUT_OUT_BASE
#define MFX_DCUT_OUT_BASE MFX_DCUT_MIRROR_BASE
#endif
#ifndef MFX_DCUT_VSOUND
#define MFX_DCUT_VSOUND(v) (*(const u8 *volatile *)(0x800052a8ul + 4ul*(v)))
#endif

int mfx_dcut_modulate(const u16 *destination, int delta, int fractional_subtract)
{
    unsigned long address = (unsigned long)destination;
    unsigned long first = MFX_DCUT_OUT_BASE + 2ul*MFX_DCUT_FIRST_CELL;
    if (address < first) return -1;
    unsigned long offset = address - first;
    unsigned long voice = offset / (2 * MFX_DCUT_VOICE_WORDS);
    if (voice >= MFX_DCUT_VOICES || offset % (2 * MFX_DCUT_VOICE_WORDS)) return -1;
    const u8 *sound = MFX_DCUT_VSOUND(voice);
    if (!sound || sound[0xdf] != 14) return -1;
    int value;
    if (fractional_subtract) {
        /* Native fixed-point modulation subtracts before taking the high
         * word. Keep its floor rounding, including a negative fraction,
         * without overflowing a signed 32-bit Q16 intermediate. */
        int whole = (delta >> 16) + ((delta & 65535) != 0);
        value = (int)*destination - whole;
    } else {
        if (delta > 65024) return 65024;
        if (delta < -65024) return 0;
        value = (int)*destination + delta;
    }
    return value < 0 ? 0 : value > 65024 ? 65024 : value;
}
