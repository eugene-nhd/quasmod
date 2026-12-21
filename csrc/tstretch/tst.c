/*
 * tst.c -- TSTRETCH's glue (ep/stretch): heavylight's keyframe engine (kf.c) and transient detector (tkeo.c),
 * one engine a track, for the sample machines' DSP program (smp.asm, dnfw.sampler.program.render_tstretch).
 * GNU AGPL-3.0-or-later, as the engine.
 *
 * smp.asm fills tst_mb and calls tst_entry (bridge.s: its own stack, the C ABI's registers), once a pass of a
 * TSTRETCH voice. A pass renders the block's 32 samples, both channels, into the track's buffer for that pass
 * (L at out[0..31], R at out[32..63]); smp.asm reads its channel from it. A stereo voice's R run (op TST_REUSE)
 * renders nothing: it reads the buffers its L run made, so the engine advances once a block.
 *
 * A note's first block has two passes when the old note still sounds (TST_KILL: the old note, which smp.asm fades
 * out over the block; then the new one, op TST_TRIG, which it fades in): the engine renders the old note's block,
 * then takes the new note (kf_trig) and renders that. One engine a track does both.
 *
 * MODE (page 2, 2026-12-20, Eugene): BEAT, TONE, TEXT, MLDY (tst.h).
 * BEAT: the keyframe engine with cuts as its borders (CUT): the sample's transients (tkeo.c, a VOL grid of up to
 * TK_SLICES, as the renders Eugene chose: kfrender's --trans 1), those at least SENS's share of the highest; or a
 * grid of 1/16, 1/8 or 1/4 over the region's BARS. The detector runs once a sample (a pool slot, until its frames or
 * length change), TST_HITS_FRAMES frames a block, in the voice's own time; the cuts and their heights are kept per
 * slot. Until they are ready the voice plays without them. DCAY: each cut's sound fades over its time (the play
 * head's distance past the cut, in output time), the note's start the cut when there are none.
 * TONE: the keyframe engine alone. TEXT: each grain (a leash splice) starts up to SPRD of half its K keyframes from
 * the reference and lasts K less up to FLUX of three quarters of it, at random (kf.c's KF_HOOK_SPLICE, tst_splice).
 * MLDY: wsol.c's WSOLA, the engine's own state in DDR; a note switched to or from it mid-way carries its play head.
 *
 * The device's selcc has no runtime library: no division, no library calls (kf.h's rules).
 */
#include <stdint.h>
#include "kf.h"
#include "tkeo.h"
#include "tst.h"
#include "wsol.h"

tst_mbox tst_mb;

/* bridge.s's: the caller's registers while the glue runs, and the glue's stack (its top word: the first push) */
int32_t tst_s_i12, tst_s_i6, tst_s_i7, tst_s_mode1, tst_s_astatx, tst_s_astaty, tst_s_i0, tst_s_i1, tst_s_i2, tst_s_i3, tst_s_i4, tst_s_i5, tst_s_i13, tst_s_m4, tst_s_m12, tst_s_r0, tst_s_r1, tst_s_r2, tst_s_r3, tst_s_r4, tst_s_r5, tst_s_r6, tst_s_r7, tst_s_r8, tst_s_r9, tst_s_r10, tst_s_r11, tst_s_r12, tst_s_r13, tst_s_r14, tst_s_r15, tst_s_l0, tst_s_l1, tst_s_l2, tst_s_l3, tst_s_l4, tst_s_l5, tst_s_l6, tst_s_l7, tst_s_l8, tst_s_l9, tst_s_l10, tst_s_l11, tst_s_l12, tst_s_l13, tst_s_l14, tst_s_l15;
int32_t tst_stack[1024];
int32_t tst_stack_top[4];


static kf_voice tv[TST_TRACKS];
float tst_out[TST_TRACKS][2][64];          /* each track's two passes' blocks (L then R): smp.asm reads them */
int32_t tst_ready[TST_TRACKS];            /* (global: the SHARC runner reads it, to know a fresh engine) */
static int32_t tslot[TST_TRACKS];       /* the slot the voice's note plays (its cuts), -1 none */
float tst_sil[64];                      /* zeros: a pass with nothing to play */

/* the detector: one sample at a time (its working state in DDR) */
static int32_t det_slot = -1;
static int32_t det_blk = -1;            /* the block it last ran in: once a block, whichever voice asks */
static uintptr_t det_pcm;               /* the sample it runs on */
static int32_t det_n;
static int32_t tend[TST_TRACKS];        /* the L run's end flag, for the R run */
static uint32_t tsz_h[TST_TRACKS];      /* (2026-12-20) SIZE's last h and its K, a track's: K made again only when */
static int32_t tsz_k[TST_TRACKS];       /*  SIZE moves (tsz_k 0: none yet; K is at least 1) */
static int32_t det_phase;               /* 1: the detector's cuts made, their heights next block */
/* MODE's (2026-12-20) */
static int32_t txm[TST_TRACKS];         /* the mode the note played last block (-1: none) */
static int32_t tnote[TST_TRACKS];       /* the note's start (DCAY's cut when there are none) */
static float   tenv[TST_TRACKS];        /* DCAY's gain at the last block's end */
static int32_t tdl_d[TST_TRACKS];       /* DCAY's value and its time, output samples (made when it moves) */
static float   tdl_l[TST_TRACKS];
static uint32_t tseed[TST_TRACKS];      /* TEXT's random numbers */
static int32_t tkg[TST_TRACKS];         /* TEXT: this grain's K (0: SIZE's) */
static uint32_t tnb[TST_TRACKS], tnf[TST_TRACKS];   /* TEXT: border and forced splices seen (none of them jitter) */
int32_t tst_tx_on, tst_tx_t, tst_tx_spr, tst_tx_flux, tst_tx_k;   /* tst_splice's, for the block's kf_render */

#ifdef TST_HOST                         /* the host's build (dnfw.tstretch.host: the DSL's run mode, the tests) */
extern int32_t tst_h_rings[], tst_h_scr[];
extern tst_cuts tst_h_cuts[];
extern tst_cval tst_h_cval[];
extern tst_tcut tst_h_tcut[];
extern ws_state tst_h_ws[];
extern tk_state tst_h_det;
extern tk_event tst_h_ev[];
#define RINGS   tst_h_rings
#define CACHE   tst_h_cuts
#define DET     (&tst_h_det)
#define DET_EV  tst_h_ev
#define DET_SCR tst_h_scr
#define CVAL    tst_h_cval
#define TCUT    tst_h_tcut
#define WSS     tst_h_ws
#else                                   /* the DSP's: DDR (dnfw.waverider.dsp TST_*) */
#define RINGS   ((int32_t *)TST_RINGS_DDR)
#define CACHE   ((tst_cuts *)TST_CUTS_DDR)
#define DET     ((tk_state *)TST_DET_DDR)
#define DET_EV  ((tk_event *)TST_DETEV_DDR)
#define DET_SCR ((int32_t *)TST_DETSCR_DDR)
#define CVAL    ((tst_cval *)TST_CVAL_DDR)
#define TCUT    ((tst_tcut *)TST_TCUT_DDR)
#define WSS     ((ws_state *)TST_WS_DDR)
#endif

/* K from SIZE h (0..0x7800, the record's coarse 0..120 and its fine byte): 2^(h / 2560), at most the ring less 512:
   heavylight's (kf/host/kfweb.c kw_size_k, as the Digitakt plays it) */
static int32_t tst_size_k(uint32_t h)
{
    if (h > 0x7800u) h = 0x7800u;
    const uint32_t a = (h * 26215u) >> 26;
    const uint32_t u = ((h - a * 2560u) * 1677722u) >> 16;
    uint32_t r = 5186u;
    r = ((r * u) >> 16) + 14742u;
    r = ((r * u) >> 16) + 45608u;
    r = ((r * u) >> 16) + 65536u;
    {
        const uint32_t k = ((r << a) + 32768u) >> 16;
        return (int32_t)(k > (uint32_t)(TST_RING - 512) ? (uint32_t)(TST_RING - 512) : k);
    }
}

static volatile int32_t tst_n64 = 64;    /* (not a constant: no hardware loop, kf.h's rule) */
static volatile int32_t tst_n32 = 32;
static int32_t cache_ok;                /* the cuts' cache cleared (DDR holds anything at power-on) */

static void tst_zero(float *o)
{
    const int32_t n = tst_n64;
    int32_t i = 0;
    while (i < n) { o[i] = 0.0f; i++; }
}

static void tst_cache_clear(void)
{
    const int32_t n = tst_n64 * 2;      /* TST_SLOTS */
    int32_t i = 0;
    while (i < n) { CACHE[i].ready = 0; CACHE[i].pcm = 0; CACHE[i].n = 0; i++; }
    cache_ok = 1;
}

/* 2^x, x >= 0 (a whole part by doublings, the fraction by a polynomial: no library call) */
static float tst_exp2(float x)
{
    int32_t i = (int32_t)x;
    const float f = x - (float)i;
    float r = 1.0f;
    while (i > 0) { r *= 2.0f; i--; }
    return r * (1.0f + f * (0.6931472f + f * (0.2402265f + f * (0.0555041f + f * 0.0096181f))));
}

/* 1 / x, x > 0, by multiplications only (tkeo.c's tk_recip) */
static float tst_recip(float x)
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

/* the detector's cuts' heights: each cut's event (the events in time order, a cut at its own event's pos; a few
   either side looked at), none found (the sample's start) the highest */
static void tst_hits_vals(const tst_cuts *d, tst_cval *cv)
{
    const tk_event *ev = DET_EV;
    const int32_t count = DET->count;
    int32_t i = 0, j = 0, k;
    float vmax = 0.0f;
    while (i < d->nc) {
        const int32_t c = d->cuts[i];
        float val = -1.0f;
        while (j < count) {
            if (ev[j].pos >= c) break;
            j++;
        }
        k = j;
        while (k < count) {
            if (k >= j + 8) break;
            if (ev[k].pos == c) { val = ev[k].value; break; }
            k++;
        }
        if (val < 0.0f) {
            k = j - 1;
            while (k >= 0) {
                if (k < j - 8) break;
                if (ev[k].pos == c) { val = ev[k].value; break; }
                k--;
            }
        }
        cv->val[i] = val;
        if (val > vmax) vmax = val;
        i++;
    }
    i = 0;
    while (i < d->nc) {
        if (cv->val[i] < 0.0f) cv->val[i] = vmax;
        i++;
    }
    cv->vmax = vmax;
}

/* the slot's cuts for the voice's note (its pcm and frames): ready, or the detector on it (started when it is free;
   one detection at a time, run once a block) */
static void tst_hits_step(const kf_voice *v, int32_t slot, int32_t blk)
{
    if (!cache_ok) tst_cache_clear();
    tst_cuts *c = &CACHE[slot];
    if (c->pcm == v->pcm && c->n == v->n && c->ready) return;
    if (det_slot >= 0 && det_slot != slot) {
        tst_cuts *o = &CACHE[det_slot];
        if (o->pcm != det_pcm || o->n != det_n || o->ready) det_slot = -1;   /* (its slot taken by another sample) */
    }
    if (det_slot < 0) {                     /* the detector is free: on this slot */
        det_phase = 0;
        c->ready = 0;
        c->pcm = v->pcm;
        c->n = v->n;
        c->nc = 0;
        {
            const uintptr_t b = v->pcm & ~(uintptr_t)1;
            if ((v->pcm & 1u) != 0u) tk_init(DET, b | 1u, (b + 2u) | 1u, v->n, DET_EV);
            else tk_init(DET, b, b, v->n, DET_EV);
        }
        det_pcm = v->pcm;
        det_n = v->n;
        det_slot = slot;
        det_blk = blk;
        return;
    }
    if (det_blk == blk) return;             /* (it ran this block already, for another voice) */
    det_blk = blk;
    if (det_phase) {                        /* the cuts' heights, a block after the cuts (the detector's last block
                                               is its dearest) */
        tst_hits_vals(&CACHE[det_slot], &CVAL[det_slot]);
        CACHE[det_slot].ready = 1;
        det_slot = -1;
        det_phase = 0;
        return;
    }
    {
        tst_cuts *d = &CACHE[det_slot];
        if (tk_run(DET, TST_HITS_FRAMES)) {
            const int32_t nc = tk_grid_mode(DET, DET_EV, DET->count, DET->n, TK_SLICES, TK_LOUD, 0, d->cuts, DET_SCR);
            int32_t i = 1;
            while (i < nc) {                /* in time order (kfrender's) */
                int32_t j = i;
                while (j > 0 && d->cuts[j - 1] > d->cuts[j]) {
                    const int32_t x = d->cuts[j];
                    d->cuts[j] = d->cuts[j - 1];
                    d->cuts[j - 1] = x;
                    j--;
                }
                i++;
            }
            d->nc = nc;
            det_phase = 1;
        }
    }
}

/* the track's cuts in use (BEAT): the slot's hits at least SENS's share of the highest, or CUT's grid over the region
   [s, e) of 1 << bars bars; made again only when what they come from changes */
static void tst_tcut_make(int32_t t, const kf_voice *v, const tst_mbox *m, int32_t s, int32_t e)
{
    tst_tcut *tc = &TCUT[t];
    int32_t key[8], i;
    const tst_cuts *c = 0;
    key[0] = m->cut;
    key[1] = s;
    key[2] = e;
    key[3] = m->bars;
    key[4] = 0;
    key[5] = 0;
    key[6] = 0;
    key[7] = 0;
    if (m->cut == TST_CUT_HITS) {
        key[1] = tslot[t];
        key[2] = m->sens;
        key[3] = 0;
        if (tslot[t] >= 0) {
            c = &CACHE[tslot[t]];
            if (c->ready && c->pcm == v->pcm && c->n == v->n) {
                key[3] = 1;
                key[4] = (int32_t)c->pcm;
                key[5] = c->n;
            } else c = 0;
        }
    }
    if (tc->key[0] == key[0] && tc->key[1] == key[1] && tc->key[2] == key[2] && tc->key[3] == key[3]
        && tc->key[4] == key[4] && tc->key[5] == key[5]) return;
    tc->key[0] = key[0];
    tc->key[1] = key[1];
    tc->key[2] = key[2];
    tc->key[3] = key[3];
    tc->key[4] = key[4];
    tc->key[5] = key[5];
    tc->n = 0;
    if (m->cut == TST_CUT_HITS) {
        if (c) {
            const tst_cval *cv = &CVAL[tslot[t]];
            const float thr = cv->vmax * tst_exp2((float)(127 - m->sens) * (12.0f / 127.0f)) * (1.0f / 4096.0f);
            int32_t n = 0;
            i = 0;
            while (i < c->nc) {
                if (cv->val[i] >= thr) { tc->c[n] = c->cuts[i]; n++; }
                i++;
            }
            tc->n = n;
        }
    } else if (m->cut >= TST_CUT_16) {
        int32_t sh = 4 + m->bars - (m->cut - TST_CUT_16), cells, k;
        float step = (float)(e - s);
        if (sh < 0) sh = 0;
        if (sh > 7) sh = 7;
        cells = 1 << sh;
        k = sh;
        while (k > 0) { step *= 0.5f; k--; }
        k = 0;
        while (k < cells) { tc->c[k] = s + (int32_t)(step * (float)k); k++; }
        tc->n = cells;
    }
}

/* DCAY (BEAT): the block's gain from the play head's distance past its cut (the last at or before it running forward,
   the next after it running back; none: the note's start, or the region's edge), in output time against DCAY's: a
   square of 1 - x. A cut passed in this block starts from full; the gain moves in a line over the block */
static void tst_decay(int32_t t, const kf_voice *v, const tst_mbox *m, float *o, int32_t s, int32_t e)
{
    const kf_head *h = v->splicing ? &v->temp : &v->play;
    const int32_t pos = h->ri;
    const float ap = m->pitch < 0.0f ? -m->pitch : m->pitch;
    int32_t c, d, i, lo, hi;
    float x, e0, e1, g, dg;
    if (tdl_d[t] != m->dcay) {
        tdl_d[t] = m->dcay;
        tdl_l[t] = 480.0f * tst_exp2((float)m->dcay * (1.0f / 16.0f));
    }
    if (v->tn > 0) {
        lo = 0;
        hi = v->tn;
        while (lo < hi) {                   /* lo: the first cut after pos */
            const int32_t mid = (lo + hi) >> 1;
            if (v->tp[mid] <= pos) lo = mid + 1;
            else hi = mid;
        }
        if (m->pitch >= 0.0f) c = lo > 0 ? v->tp[lo - 1] : s;
        else c = lo < v->tn ? v->tp[lo] : e;
    } else {
        c = tnote[t];
        if (m->pitch >= 0.0f) { if (c > pos) c = s; }
        else { if (c < pos) c = e; }
    }
    d = m->pitch >= 0.0f ? pos - c : c - pos;
    if (d < 0) d = 0;
    x = (float)d * tst_recip(tdl_l[t] * (ap > 0.001f ? ap : 0.001f));
    e1 = 0.0f;
    if (x < 1.0f) e1 = (1.0f - x) * (1.0f - x);
    e0 = tenv[t];
    if ((float)d < 48.0f * ap) e0 = 1.0f;
    g = e0;
    dg = (e1 - e0) * (1.0f / 32.0f);
    {
        const int32_t n = tst_n32;
        i = 0;
        while (i < n) {
            o[i] *= g;
            o[i + 32] *= g;
            g += dg;
            i++;
        }
    }
    tenv[t] = e1;
}

/* TEXT: kf.c's ksplice and kborder end here (KF_HOOK_SPLICE). A leash splice's incoming head (at the reference) moves
   to a keyframe up to half its grain's K from it, SPRD's share of that, and the grain's K is less by up to FLUX's
   share of three quarters, at random; border and forced splices are left as they are */
void tst_splice(kf_voice *v)
{
    const int32_t t = tst_tx_t;
    uint32_t sd;
    int32_t kg;
    if (!tst_tx_on) return;
    if (v->n_border != tnb[t] || v->n_forced != tnf[t]) {
        tnb[t] = v->n_border;
        tnf[t] = v->n_forced;
        return;
    }
    sd = tseed[t] * 1664525u + 1013904223u;
    kg = tst_tx_k;
    if (tst_tx_flux > 0) {
        const int32_t u = (int32_t)((sd >> 9) & 0x7Fu);
        kg = tst_tx_k - ((tst_tx_k * tst_tx_flux * u * 3) >> 16);
        if (kg < 1) kg = 1;
    }
    tkg[t] = kg;
    if (tst_tx_spr > 0) {
        const int32_t jm = (kg * tst_tx_spr) >> 8;
        if (jm > 0) {
            int32_t j, mm, top, ip, ri;
            sd = sd * 1664525u + 1013904223u;
            j = (((int32_t)((sd >> 8) & 0xFFFFu) * (2 * jm + 1)) >> 16) - jm;
            mm = v->temp.m + j;
            top = v->base + v->count - 1;
            if (mm > top) mm = top;
            if (mm < v->base) mm = v->base;
            ip = v->ring[mm & v->mask];
            if (ip >= v->r_s) {
                if (ip < v->r_e - 1) {
                    ri = ip;
                    while (ri >= v->n) ri -= v->n;
                    while (ri < 0) ri += v->n;
                    v->temp.ip = ip;
                    v->temp.fq = 0u;
                    v->temp.ri = ri;
                    v->temp.m = mm;
                }
            }
        }
    }
    tseed[t] = sd;
}

void tst_block(void)
{
    tst_mbox *m = &tst_mb;
    const int32_t t = m->t;
    m->ended = 0;
    m->head = 0;
    m->out = tst_sil;
    if (t < 0 || t >= TST_TRACKS) return;
    {
        const int32_t pass = (m->op & TST_KILL) ? 0 : 1;
        float *o = tst_out[t][pass];
        kf_voice *v = &tv[t];
        int32_t xm = m->xmode, s, e;
        ws_params wp;
        m->out = o;
        m->head = v->play.ri;
        if (m->op & TST_REUSE) {            /* the R run: the L run's block */
            m->ended = (pass == 1) ? tend[t] : 0;
            return;
        }
        if (xm < TST_BEAT || xm > TST_MLDY) xm = TST_BEAT;
        if (!tst_ready[t]) {
            kf_init(v, RINGS + t * TST_RING, TST_RING);
            tst_ready[t] = 1;
            tslot[t] = -1;
            txm[t] = -1;
            tdl_d[t] = -1;
            TCUT[t].key[0] = -1;            /* (DDR holds anything at power-on) */
        }
        if ((m->op & TST_TRIG) && pass == 1) {
            if (m->n < 4) {                 /* (kf_trig takes no such sample) */
                v->n = 0;
                tst_zero(o);
                return;
            }
            kf_trig(v, m->pcm, m->n, m->pos);
            v->once = (m->mode & TST_ONCE) ? 3 : 0;
            v->tn = 0;
            v->tp = 0;
            tslot[t] = (m->slot >= 0 && m->slot < TST_SLOTS) ? m->slot : -1;
            tnote[t] = m->pos;
            tenv[t] = 1.0f;
            tkg[t] = 0;
            tseed[t] = tseed[t] * 1103515245u + 12345u + (uint32_t)m->pos;
            txm[t] = -1;                    /* (MLDY starts its windows below) */
        }
        if (v->n < 4) { tst_zero(o); return; }
        /* the region as kf_render keeps it (inside the sample, two frames at least) */
        s = m->s;
        e = m->e;
        if (s < 0) s = 0;
        if (s > v->n - 2) s = v->n - 2;
        if (e > v->n) e = v->n;
        if (e < s + 2) e = s + 2;
        wp.s = s;
        wp.e = e;
        wp.pitch = m->pitch;
        wp.stretch = m->stretch;
        wp.srch = m->srch;
        wp.once = (m->mode & TST_ONCE) ? 1 : 0;
        /* MODE moved to or from MLDY mid-note: the other engine takes over at the play head */
        if (xm == TST_MLDY) {
            if (txm[t] != TST_MLDY) ws_start(&WSS[t], v->pcm, v->n, (txm[t] < 0) ? tnote[t] : v->play.ri, &wp);
        } else if (txm[t] == TST_MLDY) {
            const int32_t once = v->once;
            kf_trig(v, v->pcm, v->n, WSS[t].n_ip);
            v->once = once;
        }
        txm[t] = xm;
        if (xm == TST_MLDY) {
            const int32_t end = ws_render(&WSS[t], &wp, o);
            if (v->once) m->ended = end;
            if (pass == 1) tend[t] = m->ended;
            m->head = WSS[t].n_ip;
            return;
        }
        v->tn = 0;
        v->tp = 0;
        if (pass == 1 && xm == TST_BEAT && m->cut != TST_CUT_OFF) {
            if (m->cut == TST_CUT_HITS && tslot[t] >= 0) tst_hits_step(v, tslot[t], m->blk);
            tst_tcut_make(t, v, m, s, e);
            if (TCUT[t].n > 0) {
                v->tp = TCUT[t].c;
                v->tn = TCUT[t].n;
            }
        }
        {
            kf_params p;
            p.stretch = m->stretch;
            p.pitch = m->pitch;
            if (tsz_k[t] == 0 || tsz_h[t] != m->size_h) {
                tsz_h[t] = m->size_h;
                tsz_k[t] = tst_size_k(m->size_h);
            }
            p.k = tsz_k[t];
            tst_tx_on = 0;
            if (xm == TST_TEXT) {           /* (tst_splice: this grain's K, at most SIZE's) */
                tst_tx_on = 1;
                tst_tx_t = t;
                tst_tx_k = p.k;
                tst_tx_spr = m->sprd;
                tst_tx_flux = m->flux;
                if (m->flux > 0) {
                    if (tkg[t] > 0) { if (tkg[t] < p.k) p.k = tkg[t]; }
                }
            }
            p.s = m->s;
            p.e = m->e;
            p.eps = KF_EPS;
            p.max_fade = 0;
            p.gain = 1.0f / 32768.0f;
            kf_render(v, &p, o, 32);
            tst_tx_on = 0;
            /* a play-once note: its end within the next two blocks (the reference 64 samples on reaches the edge,
               or reached it), as the DT2's end_fade: smp.asm fades this block and ends the voice */
            if (v->once) {
                const float ahead = 64.0f * p.stretch;
                const float r = (float)v->ref.ip + ahead;
                if (v->ended != 0) m->ended = 1;
                else if (p.stretch >= 0.0f && r >= (float)p.e) m->ended = 1;
                else if (p.stretch < 0.0f && r < (float)p.s) m->ended = 1;
            }
            if (pass == 1 && xm == TST_BEAT && m->dcay < TST_DCAY_OFF) tst_decay(t, v, m, o, s, e);
            if (pass == 1) tend[t] = m->ended;
            m->head = v->play.ri;
        }
    }
}

#ifdef TST_HOST
/* the host's: every engine and the detector as at power-on (a test's start) */
int32_t tst_h_rings[TST_TRACKS * TST_RING], tst_h_scr[TK_MAX_EV];
tst_cuts tst_h_cuts[TST_SLOTS];
tst_cval tst_h_cval[TST_SLOTS];
tst_tcut tst_h_tcut[TST_TRACKS];
ws_state tst_h_ws[TST_TRACKS];
tk_state tst_h_det;
tk_event tst_h_ev[TK_MAX_EV];

void tst_host_reset(void)
{
    int32_t t;
    for (t = 0; t < TST_TRACKS; t++) {
        tst_ready[t] = 0; tslot[t] = -1; tend[t] = 0; tsz_k[t] = 0;
        txm[t] = -1; tnote[t] = 0; tenv[t] = 0.0f; tdl_d[t] = 0; tdl_l[t] = 0.0f; tseed[t] = 0u; tkg[t] = 0;
        tnb[t] = 0u; tnf[t] = 0u;
    }
    det_phase = 0;
    tst_tx_on = 0;
    det_slot = -1;
    det_blk = -1;
    det_pcm = 0;
    det_n = 0;
    cache_ok = 0;
}
#endif
