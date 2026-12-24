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
#define TST_SCAN_MIN_ROOM 4000          /* ep/stretch (2026-12-24): the hit scan waits a block with less slack (cycles) */
#define TST_TRIG   1                    /* a note: the engine takes it (kf_trig) before this pass */
#define TST_REUSE  2                    /* a stereo voice's R run: the L run's buffers, nothing rendered */
#define TST_KILL   4                    /* the old note's pass of a note's first block */
/* mode */
#define TST_ONCE   1                    /* PLAY: once (forward or reverse), the note ends at the region's edge */
/* xmode: page 2's MODE (2026-12-20, Eugene: BEAT, TONE, TEXT, MLDY) */
#define TST_BEAT   0                    /* the keyframe engine, cut at the hits or a grid (CUT), each cut's decay (DCAY) */
#define TST_TONE   1                    /* the keyframe engine alone (SIZE: its grain) */
#define TST_TEXT   2                    /* the keyframe engine, each grain's start and length at random (SPRD, FLUX) */
#define TST_MLDY   3                    /* WSOLA (wsol.c): windows joined where they agree best */
/* cut */
#define TST_CUT_OFF  0
#define TST_CUT_HITS 1                  /* the sample's transients (the detector), those SENS lets through */
#define TST_CUT_16   2                  /* a grid of 1/16 over the region's BARS; 3 1/8, 4 1/4 */
#define TST_DCAY_OFF 127                /* DCAY at its top: no decay */

/* the mailbox: word offsets are dnfw.sampler.program's (TST_MB); keep them in step */
typedef struct {
    int32_t   op;       /* 0 */
    int32_t   t;        /* 1 the track */
    uintptr_t pcm;      /* 2 the slot's frame 0 (byte address); bit 0: stereo (frames of one word) */
    int32_t   n;        /* 3 its frames */
    int32_t   s, e;     /* 4, 5 the region, frames */
    int32_t   pos;      /* 6 the note's start (a note's pass) */
    int32_t   mode;     /* 7 TST_ONCE */
    float     stretch;  /* 8 the reference's rate, frames an output sample (signed: the direction) */
    float     pitch;    /* 9 the play head's (signed) */
    uint32_t  size_h;   /* 10 SIZE, 0..0x7800 */
    int32_t   slot;     /* 11 the pool slot (its cuts), -1 none */
    int32_t   blk;      /* 12 the block's count (the detector runs once a block) */
    float    *out;      /* 13 -> the pass's 64 samples (L then R) */
    int32_t   ended;    /* 14 <- 1: the note ends: fade this block, then the voice ends */
    int32_t   head;     /* 15 <- the play head after the block, frames in the sample (the screen's playhead) */
    int32_t   xmode;    /* 16 TST_BEAT .. TST_MLDY */
    int32_t   cut;      /* 17 TST_CUT_OFF .. 4 */
    int32_t   dcay;     /* 18 0..127 */
    int32_t   sens;     /* 19 0..127 (127: every hit) */
    int32_t   flux;     /* 20 0..127 */
    int32_t   sprd;     /* 21 0..127 */
    int32_t   srch;     /* 22 (unused since 2026-12-21: MLDY's search always WIDE) */
    int32_t   bars;     /* 23 BARS: 1 << bars bars */
    int32_t   room;     /* 24 the guard's plan's slack this block, cycles (-PLAN_OVER): the hit scan's time at most */
    int32_t   scan;     /* 25 <- += the DSP's cycles the hit scan spent (smp.asm's guard settle takes it off the voice's
                           cost word, then zeroes it; ep/stretch 2026-12-24) */
    int32_t   spare[6];
} tst_mbox;

/* a slot's cuts (DDR) */
typedef struct {
    uintptr_t pcm;
    int32_t   n;
    int32_t   ready;
    int32_t   nc;
    int32_t   cuts[64];                 /* TK_SLICES */
} tst_cuts;

/* a slot's hits' heights (DDR, TST_CVAL_DDR), beside its cuts: the envelope's peak at each, vmax their highest (cut 0,
   the sample's start, none: vmax) */
typedef struct {
    float     vmax;
    float     val[64];
    int32_t   pad[3];
} tst_cval;

/* a track's cuts in use (DDR, TST_TCUT_DDR): the hits SENS lets through or a grid, made again when what they are made
   from changes (key) */
#define TST_TCUT_MAX 128
typedef struct {
    int32_t   key[8];
    int32_t   n;
    int32_t   c[TST_TCUT_MAX];
    int32_t   pad[119];
} tst_tcut;

extern tst_mbox tst_mb;
void tst_block(void);
#endif
