/*
 * wsol.c -- TSTRETCH's MLDY mode (ep/stretch, 2026-12-20): WSOLA (wsol.h). GNU AGPL-3.0-or-later.
 *
 * The state lives in DDR (tst.c's TST_WS_DDR): the block works on locals and writes them back.
 * The same operations in the same order on the host and the DSP (gcc -ffp-contract=off, selcc): the SHARC runner
 * holds the two to each other bit for bit.
 */
#include "wsol.h"

/* (not constants: selcc makes a loop of a constant count a hardware loop, and the engine runs none) */
static volatile int32_t ws_n32 = 32;
static volatile int32_t ws_nmw = WS_MW;
static volatile int32_t ws_nrw = WS_RW;

#define WS_CSTEP 4                           /* the coarse pass's step, candidates */
#define WS_GAIN  (1.0f / 32768.0f)

/* frame i's channels (a mono sample: both its one): as kf.c's KX2, aligned words only */
#define WS_RD(pcm_, i_, l_, r_) do { \
        if (((pcm_) & 1u) != 0u) { \
            const int32_t sw_ = *(const int32_t *)(((pcm_) & ~(uintptr_t)1) + 4u * (uint32_t)(i_)); \
            l_ = (int32_t)((uint32_t)sw_ << 16) >> 16; \
            r_ = sw_ >> 16; \
        } else { \
            const uintptr_t a_ = (pcm_) + 2u * (uint32_t)(i_); \
            const uint32_t w_ = *(const uint32_t *)(a_ & ~(uintptr_t)3); \
            if ((a_ & 2u) != 0u) l_ = (int32_t)w_ >> 16; \
            else l_ = (int32_t)(w_ << 16) >> 16; \
            r_ = l_; \
        } \
    } while (0)

#define WS_FLOOR(x_, i_) do { i_ = (int32_t)(x_); if ((float)(i_) > (x_)) i_--; } while (0)
#define WS_WRAP(ip_, s_, e_, len_) do { \
        while ((ip_) >= (e_)) (ip_) -= (len_); \
        while ((ip_) < (s_)) (ip_) += (len_); \
    } while (0)

/* a position (whole frames, a fraction that may have left [0, 1)) back to a fraction in [0, 1), inside [s, e) */
static void ws_norm(int32_t *ip, float *fr, int32_t s, int32_t e)
{
    int32_t i, x;
    WS_FLOOR(*fr, i);
    x = *ip + i;
    *fr = *fr - (float)i;
    WS_WRAP(x, s, e, e - s);
    *ip = x;
}

#ifndef KF_ASM
/* the sign of L + R at (ip0, fr0) + off frames, the frame below it */
static int32_t ws_bit(uintptr_t pcm, int32_t ip0, float fr0, float off, int32_t s, int32_t e)
{
    const float x = fr0 + off;
    int32_t i, l, r;
    WS_FLOOR(x, i);
    i += ip0;
    WS_WRAP(i, s, e, e - s);
    WS_RD(pcm, i, l, r);
    return (l + r) > 0;
}
#else
/* ep/stretch 2026-12-22, by hand (ws_fast.s, scripts/gen_ws_asm.py), the same operations: ws_work's sign bits
   (ws_bit's, ~170 instructions a bit in selcc's C), ws_render's 32 samples, both bit for bit the C below */
int32_t ws_bits_a(ws_state *w, int32_t s, int32_t e, int32_t u);
void    ws_loop_a(ws_state *w, float *out, const ws_params *p);
#endif

/* 1 / x, x > 0, by multiplications only */
static float ws_recip(float x)
{
    float r = 1.0f, u = x;
    while (u >= 2.0f) { u *= 0.5f; r *= 0.5f; }
    while (u < 1.0f) { u *= 2.0f; r *= 2.0f; }
    r *= 0.5f;
    r = r * (2.0f - x * r);
    r = r * (2.0f - x * r);
    r = r * (2.0f - x * r);
    r = r * (2.0f - x * r);
    r = r * (2.0f - x * r);
    return r;
}

/* a hop's length and its weights' recurrence (cos of a small angle by its series: no library call) */
static void ws_hop(ws_state *w, int32_t hop)
{
    const float x = 3.14159265f * ws_recip((float)hop), x2 = x * x, y2 = x2 * 0.25f;
    w->hop = hop;
    w->k2 = 2.0f * (1.0f - x2 * 0.5f + x2 * x2 * (1.0f / 24.0f));
    w->kc = 1.0f - y2 * 0.5f + y2 * y2 * (1.0f / 24.0f);
    w->c1 = w->kc;
    w->c0 = w->kc;
}

/* TEXT: the next grain: its start near the reference (SPRD), its hop (FLUX) */
static void ws_grain(ws_state *w, const ws_params *p)
{
    uint32_t sd = w->seed * 1664525u + 1013904223u;
    int32_t hop = p->ghop, j;
    if (p->flux > 0) {
        const int32_t u = (int32_t)((sd >> 9) & 0x7Fu);
        hop = hop - ((hop * p->flux * u * 3) >> 16);
    }
    hop = hop & ~31;
    if (hop < 64) hop = 64;
    sd = sd * 1664525u + 1013904223u;
    j = 0;
    if (p->sprd > 0) {
        const int32_t jm = (p->sprd * WS_SPRD_MAX) >> 7;
        j = (int32_t)((((sd >> 8) & 0xFFFFu) * (uint32_t)(2 * jm + 1)) >> 16) - jm;
    }
    w->seed = sd;
    w->n_ip = w->r_ip + j;
    w->n_fr = w->r_fr;
    ws_norm(&w->n_ip, &w->n_fr, p->s, p->e);
    w->st = 0;
    ws_hop(w, hop);
}

/* the search for the window after the incoming one: its continuation a hop on against the candidates around where
   the reference will be then */
static void ws_search(ws_state *w, const ws_params *p)
{
    const int32_t s = p->s, e = p->e;
    const float ap = p->pitch < 0.0f ? -p->pitch : p->pitch;
    const float inc = 2.5f * (ap > 1.0f ? ap : 1.0f);
    int32_t span = WS_SPAN, q;
    if (p->srch <= 0) span = WS_SPAN >> 2;
    else if (p->srch == 1) span = WS_SPAN >> 1;
    w->incd = p->pitch < 0.0f ? -inc : inc;
    w->span = span;
    w->b_ip = w->n_ip;
    w->b_fr = w->n_fr + (float)WS_H * p->pitch;
    ws_norm(&w->b_ip, &w->b_fr, s, e);
    w->t_ip = w->r_ip;
    w->t_fr = w->r_fr + (float)WS_H * p->stretch - (float)span * w->incd;
    ws_norm(&w->t_ip, &w->t_fr, s, e);
    w->f_ip = w->b_ip;                  /* (unfinished at the hop: the continuation) */
    w->f_fr = w->b_fr;
    w->st = 1;
    w->nb = 0;
    w->nrow = 2 * span + WS_M;
    w->k = 0;
    w->best = -1;
    w->bestk = 0;
    /* its work over 14 of the hop's 16 blocks: a bit 1, a candidate 10; candidates every WS_CSTEP, then the
       2 x WS_CSTEP - 1 around the best (coarse, then fine: SoundTouch's way; selcc's code makes a candidate dear) */
    w->budget = (int32_t)((float)(WS_M + w->nrow + 10 * ((2 * span) / WS_CSTEP + 2 * WS_CSTEP)) * 0.0715f) + 1;
    w->mw = ws_nmw;
    q = 0;
    while (q < w->mw) { w->src[q] = 0u; q++; }
    {
        const int32_t nrw = ws_nrw;
        q = 0;
        while (q < nrw) { w->row[q] = 0u; q++; }
    }
}

#ifndef KF_ASM
/* candidate k's mismatch: the continuation's bits against the row's from bit k */
static int32_t ws_score(const ws_state *w, int32_t k)
{
    int32_t q = 0, diff = 0;
    while (q < w->mw) {
        const int32_t o = k + (q << 5);
        const int32_t wd = o >> 5, r = o & 31;
        uint32_t x = w->row[wd];
        if (r != 0) x = (x << r) | (w->row[wd + 1] >> (32 - r));
        x ^= w->src[q];
        x = x - ((x >> 1) & 0x55555555u);
        x = (x & 0x33333333u) + ((x >> 2) & 0x33333333u);
        x = (x + (x >> 4)) & 0x0F0F0F0Fu;
        diff += (int32_t)((x * 0x01010101u) >> 24);
        q++;
    }
    return diff;
}
#endif

#ifdef KF_ASM   /* ep/stretch 2026-12-21: ws_score by hand (ws_fast.s, scripts/gen_ws_asm.py): ~100 instructions a word
                   -> ~22, the same sum */
int32_t ws_score_a(const ws_state *w, int32_t k);
#define WS_SCORE(w_, k_) ws_score_a(w_, k_)
#else
#define WS_SCORE(w_, k_) ws_score(w_, k_)
#endif

/* a candidate's score kept if it is the best (ties: the nearer the target) */
static void ws_take(ws_state *w, int32_t k, int32_t diff)
{
    int32_t dk = k - w->span, db = w->bestk - w->span;
    if (dk < 0) dk = -dk;
    if (db < 0) db = -db;
    if (w->best < 0) { w->best = diff; w->bestk = k; }
    else if (diff < w->best) { w->best = diff; w->bestk = k; }
    else if (diff == w->best) { if (dk < db) w->bestk = k; }
}

/* a block's share of the search */
static void ws_work(ws_state *w, int32_t s, int32_t e)
{
    int32_t u = w->budget;
#ifdef KF_ASM
    u = ws_bits_a(w, s, e, u);
#else
    const uintptr_t pcm = w->pcm;
    while (u > 0) {
        if (w->st != 1) break;
        {
            const int32_t j = w->nb;
            if (j < WS_M) {
                if (ws_bit(pcm, w->b_ip, w->b_fr, (float)j * w->incd, s, e)) w->src[j >> 5] |= 0x80000000u >> (j & 31);
            } else {
                const int32_t jj = j - WS_M;
                if (ws_bit(pcm, w->t_ip, w->t_fr, (float)jj * w->incd, s, e)) w->row[jj >> 5] |= 0x80000000u >> (jj & 31);
            }
            w->nb = j + 1;
            if (w->nb >= WS_M + w->nrow) w->st = 2;
        }
        u--;
    }
#endif
    while (u > 0) {
        if (w->st != 2) {
            if (w->st != 3) break;
        }
        {
            const int32_t k = w->k;
            ws_take(w, k, WS_SCORE(w, k));
            if (w->st == 2) {                   /* coarse: every WS_CSTEP */
                w->k = k + WS_CSTEP;
                if (w->k > 2 * w->span) {
                    w->st = 3;
                    w->k = w->bestk - (WS_CSTEP - 1);
                    if (w->k < 0) w->k = 0;
                    w->k_hi = w->bestk + (WS_CSTEP - 1);
                    if (w->k_hi > 2 * w->span) w->k_hi = 2 * w->span;
                }
            } else {                            /* fine: around the coarse pass's best */
                w->k = k + 1;
                if (w->k > w->k_hi) {
                    w->st = 0;
                    w->f_ip = w->t_ip;
                    w->f_fr = w->t_fr + (float)w->bestk * w->incd;
                    ws_norm(&w->f_ip, &w->f_fr, s, e);
                }
            }
        }
        u -= 10;
    }
}

void ws_start(ws_state *w, uintptr_t pcm, int32_t n, int32_t pos, const ws_params *p)
{
    int32_t x = pos;
    w->pcm = pcm;
    w->n = n;
    WS_WRAP(x, p->s, p->e, p->e - p->s);
    w->r_ip = x;
    w->r_fr = 0.0f;
    w->o_ip = x;                        /* both windows on the note's start: the first hop plays it as it is */
    w->o_fr = 0.0f;
    w->n_ip = x;
    w->n_fr = 0.0f;
    w->h = 0;
    w->st = 0;
    if (p->gran) ws_hop(w, p->ghop);
    else {
        ws_hop(w, WS_H);
        ws_search(w, p);
    }
}

int32_t ws_render(ws_state *w, const ws_params *p, float *out)
{
    const int32_t s = p->s, e = p->e, len = e - s;
    const int32_t count = ws_n32;
    int32_t ended = 0;
#ifdef KF_ASM
    ws_loop_a(w, out, p);
#else
    const uintptr_t pcm = w->pcm;
    int32_t pi, i = 0;
    int32_t n_ip = w->n_ip, o_ip = w->o_ip;
    float n_fr = w->n_fr, o_fr = w->o_fr, c1 = w->c1, c0 = w->c0, k2 = w->k2, pf;
    WS_FLOOR(p->pitch, pi);
    pf = p->pitch - (float)pi;
    WS_WRAP(n_ip, s, e, len);           /* (the region may have moved) */
    WS_WRAP(o_ip, s, e, len);
    while (i < count) {
        int32_t a, b, l0, r0, l1, r1;
        float yl, yr, zl, zr, wn, c2;
        a = n_ip;
        b = a + 1;
        if (b >= e) b = s;
        WS_RD(pcm, a, l0, r0);
        WS_RD(pcm, b, l1, r1);
        yl = (float)l0 + n_fr * (float)(l1 - l0);
        yr = (float)r0 + n_fr * (float)(r1 - r0);
        a = o_ip;
        b = a + 1;
        if (b >= e) b = s;
        WS_RD(pcm, a, l0, r0);
        WS_RD(pcm, b, l1, r1);
        zl = (float)l0 + o_fr * (float)(l1 - l0);
        zr = (float)r0 + o_fr * (float)(r1 - r0);
        wn = 0.5f - 0.5f * c1;
        out[i] = (zl + wn * (yl - zl)) * WS_GAIN;
        out[i + 32] = (zr + wn * (yr - zr)) * WS_GAIN;
        n_fr += pf;
        n_ip += pi;
        if (n_fr >= 1.0f) { n_fr -= 1.0f; n_ip++; }
        WS_WRAP(n_ip, s, e, len);
        o_fr += pf;
        o_ip += pi;
        if (o_fr >= 1.0f) { o_fr -= 1.0f; o_ip++; }
        WS_WRAP(o_ip, s, e, len);
        c2 = k2 * c1 - c0;
        c0 = c1;
        c1 = c2;
        i++;
    }
    w->n_ip = n_ip;
    w->n_fr = n_fr;
    w->o_ip = o_ip;
    w->o_fr = o_fr;
    w->c1 = c1;
    w->c0 = c0;
#endif
    /* the reference: a play-once note ends when it would leave the region within the next block */
    {
        const float ahead = (float)(w->r_ip - s) + w->r_fr + 64.0f * p->stretch;
        if (p->once) {
            if (p->stretch >= 0.0f) { if (ahead >= (float)len) ended = 1; }
            else { if (ahead < 0.0f) ended = 1; }
        }
        w->r_fr = w->r_fr + 32.0f * p->stretch;
        ws_norm(&w->r_ip, &w->r_fr, s, e);
    }
    w->h = w->h + count;
    if (w->h >= w->hop) {               /* the hop: the incoming window goes out, the search's best (TEXT: a grain
                                           near the reference) comes in */
        w->o_ip = w->n_ip;
        w->o_fr = w->n_fr;
        w->h = 0;
        if (p->gran) ws_grain(w, p);
        else {
            w->n_ip = w->f_ip;
            w->n_fr = w->f_fr;
            ws_hop(w, WS_H);
            ws_search(w, p);
        }
    } else if (!p->gran)
        ws_work(w, s, e);
    return ended;
}
