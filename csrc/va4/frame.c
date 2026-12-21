/* VA4 (notes/VA4.md, BATCH 1; the table: dnfw.va4.layout, as wr_gen.h's VA4_* lines).
 *
 * Once a block, in the frame ISR just before the frame builder (coldfire.VA4_FRAME_SITE, after the smoother, the
 * modulation and the LFOs have written OUT), for each voice playing a VA4 sound:
 *  1. each of VA4's 16 frame-side settings is copied into the LOW byte of one of the VA's own OUT words (its carrier;
 *     the DSP masks that byte off the control): a knob's value from OUT's high byte (smoothed, an LFO's move in it), a
 *     hidden value from SRC's low byte (exact, a p-lock's in it);
 *  2. the 8 borrowed OUT words get their neutral value, so stock's DSP (FLTR delay, base-width, AMP delay and hold,
 *     bit and sample-rate reduction, overdrive) never sees VA4's settings.
 * OUT and SRC are rewritten every block by stock (the smoother), so nothing here outlives the block.
 */
#include "wr_gen.h"

typedef unsigned int u32;
typedef unsigned short u16;
typedef signed char s8;

#define NV 16
#define IDX(v, s) (17u + 101u * (u32)(v) + (u32)(s))
#define SRC ((volatile u16 *)0x80003AF0u)
#define OUT ((volatile u16 *)0x800068E4u)
#define VTYPE(v) (*(volatile s8 *)(0x8000487Cu + 153u * (u32)(v)))   /* the voice's copy of sound+222: its type */

u32 va4_frames __attribute__((section(".data"))) = 0;   /* blocks with a VA4 voice (the emulator checks) */

void va4_frame(void)
{
    int any = 0;
    for (int v = 0; v < NV; v++) {
        if (VTYPE(v) != VA4_TYPE)
            continue;
        any = 1;
        for (int k = 0; k < VA4_CARRIED; k++) {
            u32 h = IDX(v, va4_host[k]);
            int b = va4_hi[k] ? (OUT[h] >> 8) & 0xFF : SRC[h] & 0xFF;
            u32 c = IDX(v, va4_carrier[k]);
            OUT[c] = (u16)((OUT[c] & 0xFF00u) | (u32)b);
        }
        for (int k = 0; k < VA4_BORROWED; k++)
            OUT[IDX(v, va4_borrowed[k])] = va4_neutral[k];
    }
    if (any)
        va4_frames++;
}
