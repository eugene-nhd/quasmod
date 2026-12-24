/* VA4 (notes/VA4.md, BATCH 1; the table: dnfw.va4.layout, as wr_gen.h's VA4_* lines).
 *
 * Once a block, in the frame ISR just before the frame builder (coldfire.VA4_FRAME_SITE, after the smoother, the
 * modulation and the LFOs have written OUT), for each voice playing a VA4 sound:
 *  1. each of VA4's 16 frame-side settings is copied into the LOW byte of one of the VA's own OUT words (its carrier;
 *     the DSP masks that byte off the control): a knob's value from OUT's high byte (smoothed, an LFO's move in it), a
 *     hidden value from SRC's low byte (exact, a p-lock's in it);
 *  2. the 5 borrowed OUT words get their neutral value, so stock's DSP (FLTR delay, base-width, AMP delay and hold)
 *     never sees VA4's settings. 2026-12-24 (layout 2): FX BR, SRR and OVER are stock's on a VA4 voice, as on FM's;
 *     a voice whose sound has no layout-2 marker (LFO3 MODE's low byte, SRC: no lock holds it) is layout 1's, saved
 *     by t15 or before: its six from BR, SRR and OVER's words (va4_host1), and those three neutral (0) as then;
 *  3. (2026-12-21) stock's AMP envelope is left open: VA4's AMP is the DSP program's own (the A4's). ATK DEC SUS REL keep
 *     their value in half steps (OUT >> 7, 0..254 = 0..127: p-locks, slides and LFOs in it; t44) in their LOW byte, for our DSP, under a high
 *     byte stock reads as open (ATK 8, DEC SUS REL 127: layout.AMP_OPEN); MODE is ADSR and RSET off (AMP_FIXED).
 *  4. (t44) the tuning-fork LFO's fields, packed (fork() below), for the DSP program, which runs it.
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

int va4_fork_on(int v, int j);   /* lfob.c */

/* t44: the tuning fork (dnfw.va4.layout FORK_*): LFO1 or LFO2 as FORK says, its fields packed into seven bytes
 * of frame words stock does not use on a VA4 voice (AMP HOLD whole; FLTR TYPE, DEL, RSET, KEY.T and AMP MODE's low
 * bytes), all 0 without one. A knob's value from OUT's high byte (smoothed, an LFO's move in it), the DEST from SRC (OUT's
 * is va4_lfo_pre's 0xFF), DST B from SRC (exact) */
static void fork(int v)
{
    u32 f[VA4_FK_N];
    unsigned char b[7];
    int j = va4_fork_on(v, 0) ? 0 : va4_fork_on(v, 1) ? 1 : -1;
    for (int k = 0; k < VA4_FK_N; k++)
        f[k] = 0;
    if (j >= 0) {
        u32 o = 8u * (u32)j;
#define HI(s) ((OUT[IDX(v, (s))] >> 8) & 0x7Fu)
        f[VA4_FK_M] = (SRC[IDX(v, VA4_FORK_SLOT)] & 0xFFu) - 12u * (u32)j;
        f[VA4_FK_J] = (u32)j;
        f[VA4_FK_SPD] = HI(o + 1u);
        f[VA4_FK_FAD] = HI(o + 3u);
        f[VA4_FK_WAV] = HI(o + 5u) > 6u ? 6u : HI(o + 5u);
        f[VA4_FK_SPH] = HI(o + 6u);
        f[VA4_FK_MODE] = HI(o + 7u) > 4u ? 4u : HI(o + 7u);
        f[VA4_FK_DA] = HI(o + 8u);
        f[VA4_FK_IA] = va4_fork_ia[(SRC[IDX(v, o + 4u)] >> 8) & 0x7Fu];
        f[VA4_FK_DB] = HI(va4_lfob_dep[j]);
        f[VA4_FK_IB] = va4_fork_ib[(SRC[IDX(v, va4_lfob_dst[j])] >> 8) & 0x7Fu];
#undef HI
    }
    for (int k = 0; k < 7; k++)
        b[k] = 0;
    for (int k = 0; k < VA4_FK_PARTS; k++) {
        const unsigned char *q = va4_fk_part[k];
        u32 at = 0;
        for (int i = 0; i < k; i++)
            if (va4_fk_part[i][0] == q[0])
                at += va4_fk_part[i][3];
        b[q[1]] = (unsigned char)(b[q[1]] | (((f[q[0]] >> at) & ((1u << q[3]) - 1u)) << q[2]));
    }
    for (int k = 0; k < 7; k++) {
        u32 h = IDX(v, va4_fork_wslot[k]);
        u32 sh = va4_fork_wshift[k];
        OUT[h] = (u16)((OUT[h] & ~(0xFFu << sh)) | ((u32)b[k] << sh));
    }
}

void va4_frame(void)
{
    int any = 0;
    for (int v = 0; v < NV; v++) {
        if (VTYPE(v) != VA4_TYPE)
            continue;
        any = 1;
        int l1 = (SRC[IDX(v, VA4_MARK_SLOT)] & 0xFFu) != VA4_MARK;    /* layout 1 (2026-12-24) */
        const unsigned char *host = l1 ? va4_host1 : va4_host, *hi = l1 ? va4_hi1 : va4_hi;
        for (int k = 0; k < VA4_CARRIED; k++) {
            u32 h = IDX(v, host[k]);
            int b = hi[k] ? (OUT[h] >> 8) & 0xFF : SRC[h] & 0xFF;
            u32 c = IDX(v, va4_carrier[k]);
            OUT[c] = (u16)((OUT[c] & 0xFF00u) | (u32)b);
        }
        for (int k = 0; k < VA4_BORROWED; k++)
            OUT[IDX(v, va4_borrowed[k])] = va4_neutral[k];
        for (int k = 0; l1 && k < VA4_OLD_N; k++)
            OUT[IDX(v, va4_old_slot[k])] = 0;
        for (int k = 0; k < VA4_AMP_N; k++) {
            u32 h = IDX(v, va4_amp_slot[k]);
            u32 b = (OUT[h] >> 7) & 0x1FFu;     /* half steps (2026-12-21): 0..254 = 0..127 */
            if (b > 254u)
                b = 254u;
            OUT[h] = (u16)(((u32)va4_amp_open[k] << 8) | b);
        }
        for (int k = 0; k < VA4_FIXED_N; k++)
            OUT[IDX(v, va4_fixed_slot[k])] = va4_fixed_word[k];
        fork(v);
    }
    if (any)
        va4_frames++;
}
