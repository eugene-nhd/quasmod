/* VA4: LFO1 and LFO2's B routes (2026-12-21; the table: dnfw.va4.layout LFO_B, lfo_b_slot, as wr_gen.h's lines).
 *
 * The A4's LFOs each have two destinations; stock's have one (the A route: the LFO's DEST and DEP). On a VA4 voice
 * each block, from the frame hook (hooks.S va4_frame_stub, before va4_frame), after stock's LFO routine (0x40137726,
 * called at 0x400272d4) has run and written its A routes into OUT:
 *   LFO j's B destination (DST B, an A4 routing number in LFO3's record, SRC's high byte: exact) gets
 *   DEP B x the LFO's output, added to its OUT word and clamped to 0..0x7f00: stock's own arithmetic for its DEP
 *   (0x40137a8a..0x40137ad0): depth (word - 0x4000) x 2, a fractional multiply by the LFO's output (its state's +4,
 *   after fade and hold; the A route uses the same value), so DEP B 127 moves as DEP 127 does.
 * The output is the LFO's own (waveform, speed, phase, fade, trig mode: its A route's), as on the A4.
 * A routing number with no slot (lfo_b_slot 0) moves nothing. OUT is rewritten every block by the smoother, so a move
 * lasts one block, as stock's.
 *
 * LFO3 never modulates on a VA4 voice: its records hold the B settings and its DEST stays 0 (none). Should a VA4
 * voice's LFO3 DEST be anything else (a p-lock, MIDI), SRC's is put back to 0 here: the next block's LFO3 moves nothing.
 * No DSP time: ColdFire only.
 *
 * t44: a tuning-fork LFO (its MULT's low byte 1..12) is the DSP program's, both routes: va4_lfo_pre keeps stock's from
 * its A route, and its B route is skipped here. */
#include "wr_gen.h"

typedef unsigned int u32;
typedef unsigned short u16;
typedef signed char s8;
typedef short s16;

#define NV 16
#define IDX(v, s) (17u + 101u * (u32)(v) + (u32)(s))
#define SRC ((volatile u16 *)0x80003AF0u)
#define OUT ((volatile u16 *)0x800068E4u)
#define VTYPE(v) (*(volatile s8 *)(0x8000487Cu + 153u * (u32)(v)))
/* stock's LFO state (0x40137726's %a2: 0x4463fc18, 120 bytes a voice, 40 an LFO from LFO1); +4 the output */
#define LFO_OUT(v, j) (*(volatile int *)(0x4463FC18u + 120u * (u32)(v) + 40u * (u32)(j) + 4u))
#define LFO3_DEST 20

u32 va4_lfob_moves __attribute__((section(".data"))) = 0;   /* B moves made (the emulator checks) */
u32 va4_fork_neuts __attribute__((section(".data"))) = 0;   /* t44: A routes kept from stock's LFO (the emulator checks) */

/* t44: LFO J of voice V is the tuning fork: FORK, LFO1's MULT's low byte (SRC: exact; dnfw.va4.layout FORK_*), 1..12
 * LFO1 (x1..x2k), 13..24 LFO2 */
int va4_fork_on(int v, int j)
{
    u32 m = SRC[IDX(v, VA4_FORK_SLOT)] & 0xFFu;
    return j ? m >= 13u && m <= 24u : m >= 1u && m <= 12u;
}

/* t44: from hooks.S va4_lfo_stub, just before stock's LFO routine (0x40137726, called at 0x400272d4) each block. A
 * VA4 voice's fork LFO is the DSP program's (pitch-locked; the frame hook packs it): stock's must not also move its A
 * route, so its DEST word in OUT (the mirror the routine reads: mvsb %a4@(74), the high byte) gets 0xFF there, a
 * destination over 100, which the routine skips (cmpl / bcss at 0x40137a96). Its phase and output run on as ever.
 * Off again: OUT's DEST back from SRC. */
void va4_lfo_pre(void)
{
    for (int v = 0; v < NV; v++) {
        if (VTYPE(v) != VA4_TYPE)
            continue;
        for (int j = 0; j < 2; j++) {
            u32 h = IDX(v, 8u * (u32)j + 4u);
            if (va4_fork_on(v, j)) {
                OUT[h] = (u16)(0xFF00u | (OUT[h] & 0xFFu));
                va4_fork_neuts++;
            } else if ((OUT[h] & 0xFF00u) == 0xFF00u) {
                OUT[h] = SRC[h];
            }
        }
    }
}

/* (A x B) >> 31, A within +-0x8000: the EMAC's fractional mac.l + movclr.l as stock's DEP uses it (within one LSB) */
static int frac(int a, int b)
{
    int hi = b >> 16, lo = b & 0xFFFF;
    return (hi * a + ((lo * a) >> 16)) >> 15;
}

void va4_lfob(void)
{
    for (int v = 0; v < NV; v++) {
        if (VTYPE(v) != VA4_TYPE)
            continue;
        if (SRC[IDX(v, LFO3_DEST)] & 0xFF00u)
            SRC[IDX(v, LFO3_DEST)] = (u16)(SRC[IDX(v, LFO3_DEST)] & 0xFFu);
        for (int j = 0; j < 2; j++) {
            if (va4_fork_on(v, j))              /* t44: a tuning-fork LFO's routes are the DSP's */
                continue;
            u32 s = va4_lfob_slot[(SRC[IDX(v, va4_lfob_dst[j])] >> 8) & 0x7Fu];
            if (!s)
                continue;
            /* 2026-12-24 (layout 2): DEP B's knob byte only; its low byte holds another VA4 setting (VIB SPD, ENV2 DST B) */
            int d = ((int)(s16)(OUT[IDX(v, va4_lfob_dep[j])] & 0xFF00u) - 0x4000) * 2;
            int c = (int)(s16)OUT[IDX(v, s)] + frac(d, LFO_OUT(v, j));
            if (c < 0)
                c = 0;
            else if (c > 0x7F00)
                c = 0x7F00;
            OUT[IDX(v, s)] = (u16)c;
            va4_lfob_moves++;
        }
    }
}
