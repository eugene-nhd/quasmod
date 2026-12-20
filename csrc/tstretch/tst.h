/* tst.h -- TSTRETCH's glue (tst.c): the mailbox smp.asm fills, the memory it uses. ep/stretch; AGPL-3.0-or-later.
   The addresses are dnfw.waverider.dsp's (TST_*); scripts/build_tstretch.py passes them with -D and checks them. */
#ifndef TST_H
#define TST_H
#include <stdint.h>

#define TST_TRACKS 16
#define TST_RING   2048                 /* a track's keyframe ring (words): the renders' (kflink's); smaller changes the sound */
#define TST_SLOTS  128                  /* the pool's slots (dnfw.sampler.machines.POOL_SLOTS) */
#ifndef TST_HITS_FRAMES
#define TST_HITS_FRAMES 256             /* the detector's frames a block: ~82 instructions each by tk_fast.s (the C's: ~400,
                                           64 a block until 2026-12-20), so a sample's hits are ready 4x sooner (a 2 s
                                           sample at 48 kHz: ~0.25 s) for about the C's old cost a block */
#endif

/* op */
#define TST_TRIG   1                    /* a note: the engine takes it (kf_trig) before this pass */
#define TST_REUSE  2                    /* a stereo voice's R run: the L run's buffers, nothing rendered */
#define TST_KILL   4                    /* the old note's pass of a note's first block */
/* mode */
#define TST_ONCE   1                    /* PLAY: once (forward or reverse), the note ends at the region's edge */
#define TST_HITS   2                    /* HITS on: the sample's transients as borders */

/* the mailbox: word offsets are dnfw.sampler.program's (TST_MB); keep them in step */
typedef struct {
    int32_t   op;       /* 0 */
    int32_t   t;        /* 1 the track */
    uintptr_t pcm;      /* 2 the slot's frame 0 (byte address); bit 0: stereo (frames of one word) */
    int32_t   n;        /* 3 its frames */
    int32_t   s, e;     /* 4, 5 the region, frames */
    int32_t   pos;      /* 6 the note's start (a note's pass) */
    int32_t   mode;     /* 7 TST_ONCE, TST_HITS */
    float     stretch;  /* 8 the reference's rate, frames an output sample (signed: the direction) */
    float     pitch;    /* 9 the play head's (signed) */
    uint32_t  size_h;   /* 10 SIZE, 0..0x7800 */
    int32_t   slot;     /* 11 the pool slot (its cuts), -1 none */
    int32_t   blk;      /* 12 the block's count (the detector runs once a block) */
    float    *out;      /* 13 -> the pass's 64 samples (L then R) */
    int32_t   ended;    /* 14 <- 1: the note ends: fade this block, then the voice ends */
    int32_t   head;     /* 15 <- the play head after the block, frames in the sample (the screen's playhead) */
    int32_t   spare[16];
} tst_mbox;

/* a slot's cuts (DDR) */
typedef struct {
    uintptr_t pcm;
    int32_t   n;
    int32_t   ready;
    int32_t   nc;
    int32_t   cuts[64];                 /* TK_SLICES */
} tst_cuts;

extern tst_mbox tst_mb;
void tst_block(void);
#endif
