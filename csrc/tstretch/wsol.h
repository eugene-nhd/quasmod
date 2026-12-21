/* wsol.h -- TSTRETCH's MLDY mode (ep/stretch, 2026-12-20): WSOLA, after Mutable Instruments Clouds' WSOLASamplePlayer
   (MIT, Emilie Gillet; the idea, our own code: builds/wip/stretch-run/wsol.py is its model). AGPL-3.0-or-later, as the
   rest of csrc/tstretch.

   Two Hann windows of WS_N output samples, half overlapped (a new one every WS_H samples, 16 blocks), each reading the
   sample (both channels, linear interpolation) at the note's pitch. A reference moves at the tempo's rate; each new
   window starts where it best continues the last: the sign bits of L + R along the last window's continuation against
   the same taps from every candidate start near where the reference will be (SRCH: how near), WS_M taps, the
   candidates a tap apart. The search for the next window runs while the current one plays, a share of it each block.

   Written for selcc as kf.c is: no division, no library calls, no loop of a constant count (a hardware loop). */
#ifndef WSOL_H
#define WSOL_H
#include <stdint.h>

#define WS_N   1024                     /* a window, output samples */
#define WS_H   512                      /* the hop: half a window */
#define WS_M   384                      /* the search's taps (12 words) */
#define WS_MW  12
#define WS_SPAN 204                     /* candidates either side at SRCH 2 (WS_H / 2.5: the reach of a hop) */
#define WS_RW  26                       /* the candidates' row: 2 WS_SPAN + WS_M bits, a word to spare */

typedef struct {
    uintptr_t pcm;                      /* the sample's frame 0 (bit 0: stereo frames of one word) */
    int32_t   n;
    int32_t   h;                        /* samples into the hop */
    int32_t   o_ip; float o_fr;         /* the outgoing window's read position (whole frames, fraction) */
    int32_t   n_ip; float n_fr;         /* the incoming window's */
    int32_t   r_ip; float r_fr;         /* the reference */
    float     c1, c0;                   /* cos(2 pi (h + 1/2) / WS_N) at h and h - 1: the windows' weights */
    int32_t   f_ip; float f_fr;         /* the next window's start: the search's best so far */
    int32_t   st;                       /* the search: 0 done, 1 making bits, 2 scoring candidates */
    int32_t   b_ip; float b_fr;         /* the continuation's first tap */
    int32_t   t_ip; float t_fr;         /* the first candidate */
    float     incd;                     /* the taps' spacing, signed by the direction */
    int32_t   span, nb, nrow, k, best, bestk, budget, mw;
    int32_t   k_hi;                 /* the fine pass's last candidate (st 3) */
    uint32_t  src[WS_MW];
    uint32_t  row[WS_RW];
} ws_state;

typedef struct {
    int32_t   s, e;                     /* the region, frames */
    float     pitch, stretch;           /* the windows' rate, the reference's (signed: the direction) */
    int32_t   srch;                     /* 0..2 */
    int32_t   once;                     /* play once: the note ends as the reference leaves the region */
} ws_params;

void    ws_start(ws_state *w, uintptr_t pcm, int32_t n, int32_t pos, const ws_params *p);
int32_t ws_render(ws_state *w, const ws_params *p, float *out);   /* 32 samples, L then R 32 on; 1: the note ends */
#endif
