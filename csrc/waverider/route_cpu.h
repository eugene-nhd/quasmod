/* 0.648-t11 (owner, 2026-12-07, option B3: "Ensure that if a limit has to be imposed, that it's present"):
 * TRACK ROUTING refuses a new route ("CPU") when the effects of the tracks the routes would involve could
 * not all run in one frame, instead of the DSP leaving the last ones dry (dnfw.mfx2.program: until 0.648-t10 a
 * fifth MNM F+D in a chain was left dry every block).
 *
 * A track's effect runs on the DSP once a block when the track is a route's source or target and its filter
 * slot holds one of the effects (types 6..15). RC_EST is each effect's expected cost, the DSP's own admission
 * estimate (dnfw.mfx2.program.EST, measured per hop and x 1.25); RC_OVERHEAD the effect pass's own work;
 * RC_BUDGET the most the effects may take a frame (deadline: 5/16 of 666,667 cycles). The route is refused
 * when RC_OVERHEAD and the estimates of every involved track's effect pass RC_BUDGET. test/test_t11_route_cpu.py
 * holds these numbers to the DSP's and compiles this file natively.
 *
 * Pure C, no library calls: route.c includes it. */
#ifndef ROUTE_CPU_H
#define ROUTE_CPU_H

#define RC_N 16
#define RC_BUDGET 208333u                       /* 5/16 of the frame (dnfw.mfx2.program.deadline's most) */
#define RC_OVERHEAD 8600u                       /* the effect pass's own work a frame, 6,803 measured, x 1.25 */
/* dnfw.mfx2.program.EST, cycles (test_t11_route_cpu holds them equal) */
#define RC_EST_CHORUS 22500u
#define RC_EST_FLANGER 21400u
#define RC_EST_PHASER 18400u
#define RC_EST_REVERB 31900u
#define RC_EST_MFILT 10300u
#define RC_EST_MDLY 21000u                      /* 0.648-t18: with its EQ and SRR, at most 16,800 x 1.25 */
#define RC_EST_MCHN 21200u
#define RC_EST_MCHN2 25100u
#define RC_EST_DYNAMIX 10200u                   /* 0.648-t16: 8,101 measured x 1.25 */

/* by filter type: 6 CHORUS, 7 FLANGER, 8 PHASER, 10 REVERB, 11 MNM FILT, 12 MNM DLY, 13 MNM F+D, 14 MNM F+D v2,
 * 15 DYNAMIX (0.648-t16) */
static const unsigned int rc_est[RC_N] = {
    0, 0, 0, 0, 0, 0,
    RC_EST_CHORUS, RC_EST_FLANGER, RC_EST_PHASER, 0, RC_EST_REVERB,
    RC_EST_MFILT, RC_EST_MDLY, RC_EST_MCHN, RC_EST_MCHN2, RC_EST_DYNAMIX,
};

/* the effects' expected cost a frame for routes MASK (MASK[s] bit t: s feeds t), KIND[t] track t's filter type */
static unsigned int rc_cost(const unsigned short *mask, const signed char *kind)
{
    unsigned int involved = 0;
    for (int s = 0; s < RC_N; s++)
        if (mask[s])
            involved |= (1u << s) | mask[s];
    unsigned int sum = RC_OVERHEAD;
    for (int t = 0; t < RC_N; t++)
        if ((involved >> t & 1) && kind[t] >= 0 && kind[t] < RC_N)
            sum += rc_est[(int)kind[t]];
    return sum;
}

/* -> 1 when routes MASK would pass the effects' budget */
static int rc_over(const unsigned short *mask, const signed char *kind)
{
    return rc_cost(mask, kind) > RC_BUDGET;
}

#endif
