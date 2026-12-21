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
 * HITS: the sample's transients (tkeo.c, a VOL grid of up to TK_SLICES, as the renders Eugene chose: kfrender's
 * --trans 1) as the engine's borders. The detector runs once a sample (a pool slot, until its frames or length
 * change), TST_HITS_FRAMES frames a block, in the voice's own time; the cuts are kept per slot. Until they are
 * ready the voice plays without them.
 *
 * The device's selcc has no runtime library: no division, no library calls (kf.h's rules).
 */
#include <stdint.h>
#include "kf.h"
#include "tkeo.h"
#include "tst.h"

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

#ifdef TST_HOST                         /* the host's build (dnfw.tstretch.host: the DSL's run mode, the tests) */
extern int32_t tst_h_rings[], tst_h_scr[];
extern tst_cuts tst_h_cuts[];
extern tk_state tst_h_det;
extern tk_event tst_h_ev[];
#define RINGS   tst_h_rings
#define CACHE   tst_h_cuts
#define DET     (&tst_h_det)
#define DET_EV  tst_h_ev
#define DET_SCR tst_h_scr
#else                                   /* the DSP's: DDR (dnfw.waverider.dsp TST_*) */
#define RINGS   ((int32_t *)TST_RINGS_DDR)
#define CACHE   ((tst_cuts *)TST_CUTS_DDR)
#define DET     ((tk_state *)TST_DET_DDR)
#define DET_EV  ((tk_event *)TST_DETEV_DDR)
#define DET_SCR ((int32_t *)TST_DETSCR_DDR)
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
            d->ready = 1;
            det_slot = -1;
        }
    }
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
        m->out = o;
        m->head = v->play.ri;
        if (m->op & TST_REUSE) {            /* the R run: the L run's block */
            m->ended = (pass == 1) ? tend[t] : 0;
            return;
        }
        if (!tst_ready[t]) {
            kf_init(v, RINGS + t * TST_RING, TST_RING);
            tst_ready[t] = 1;
            tslot[t] = -1;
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
        }
        if (v->n < 4) { tst_zero(o); return; }
        v->tn = 0;
        if (pass == 1 && (m->mode & TST_HITS) && tslot[t] >= 0) {
            tst_cuts *c = &CACHE[tslot[t]];
            tst_hits_step(v, tslot[t], m->blk);
            if (c->ready && c->pcm == v->pcm && c->n == v->n) {
                v->tp = c->cuts;
                v->tn = c->nc;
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
            p.s = m->s;
            p.e = m->e;
            p.eps = KF_EPS;
            p.max_fade = 0;
            p.gain = 1.0f / 32768.0f;
            kf_render(v, &p, o, 32);
            /* a play-once note: its end within the next two blocks (the reference 64 samples on reaches the edge,
               or reached it), as the DT2's end_fade: smp.asm fades this block and ends the voice */
            if (v->once) {
                const float ahead = 64.0f * p.stretch;
                const float r = (float)v->ref.ip + ahead;
                if (v->ended != 0) m->ended = 1;
                else if (p.stretch >= 0.0f && r >= (float)p.e) m->ended = 1;
                else if (p.stretch < 0.0f && r < (float)p.s) m->ended = 1;
            }
            if (pass == 1) tend[t] = m->ended;
            m->head = v->play.ri;
        }
    }
}

#ifdef TST_HOST
/* the host's: every engine and the detector as at power-on (a test's start) */
int32_t tst_h_rings[TST_TRACKS * TST_RING], tst_h_scr[TK_MAX_EV];
tst_cuts tst_h_cuts[TST_SLOTS];
tk_state tst_h_det;
tk_event tst_h_ev[TK_MAX_EV];

void tst_host_reset(void)
{
    int32_t t;
    for (t = 0; t < TST_TRACKS; t++) { tst_ready[t] = 0; tslot[t] = -1; tend[t] = 0; tsz_k[t] = 0; }
    det_slot = -1;
    det_blk = -1;
    det_pcm = 0;
    det_n = 0;
    cache_ok = 0;
}
#endif
