/* Parameter slides (A4 mk2 / Overtone style), the ColdFire half. docs/slides.md.
 *
 * A trig with SLIDE on: every continuous parameter its p-locks change glides from the value
 * the track had (the smoothed value of the track's last voice) to the locked one over SLEN,
 * instead of jumping. Nothing slides on a trig with no stock p-lock, or with SLIDE off: then
 * every routine below hands over to stock and writes nothing (OFF is stock, byte for byte).
 *
 * The mirror is per VOICE (16 blocks of 101 slots): the target the sound and the locks write
 * (SRC, 0x80003af0), the one-pole smoother's 16.16 state (STATE, 0x8000de60) and its output
 * the frame is built from (OUT, 0x800068e4), word index 17 + 101 v + s in each. A lock jumps
 * STATE (0x400db092); the slide puts it back on the previous value and then moves STATE and
 * OUT together every frame, after the smoother, before the modulation is added (so LFOs ride
 * on top). It lands on the target exactly, where the smoother then rests. A slot leaves the
 * slide the frame its SRC stops being the target (a knob, a new sound, a new trig): STATE
 * then holds the slide's last value and the smoother glides on from there.
 *
 * Length: SLEN in 1/24 of a step (sl_units), at the tempo the frame carries (BPM x 120,
 * frame word 108) and the track's scale (the pattern's, or the track's in per-track mode).
 *
 * Per-trig storage: lock records of their own in the pattern's lock pool, RAM header
 * (SL_RAM_SLD / SL_RAM_SLEN, track | SL_TAG), stored (SL_ID_SLD / SL_ID_SLEN, track). The
 * lock-list builder copies the step's two values past the list's stock entries (SL_EXT).
 */
#define SLIDE_C
#include "wr_gen.h"

typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;
typedef signed char s8;

#define D __attribute__((section(".data")))

#define NV 16
#define NS 101
#define IDX(v, s) (17u + 101u * (u32)(v) + (u32)(s))
#define STATE ((volatile u32 *)0x8000DE60u)
#define SRC ((volatile u16 *)0x80003AF0u)
#define OUT ((volatile u16 *)0x800068E4u)
#define OWNER ((volatile u32 *)0x80005308u)             /* voice -> track (0x40026a3c) */
#define VSOUND(v) (*(u8 *volatile *)(0x800052A8u + 4u * (u32)(v)))   /* voice -> sound */
#define SOUND_TYPE 0xDE
#define SOUND_FILTER 0xDF
#define SAMP_KIT (*(u8 *volatile *)0x800052a0u)
#define FRAMES (*(volatile u32 *)0x4058E8D4u)           /* frames since boot, 1,500 a second */
#define TEMPO (((volatile u16 *)0x80005E60u)[108])      /* the frame's BPM x 120 */
#define PATTERN (*(u8 *volatile *)0x42C5A9A0u)          /* the pattern playing */
#define SCALE_TICKS(i) (((const u8 *)0x401F6B08u)[4 * (i) + 3])   /* ticks a step: 3..48 */
#define SMOOTHER ((u32 (*)(void *))0x400DB12Au)
#define RECS 80
#define REC 258

/* the stock routines' bodies, entered past the bytes our hooks replaced (hooks.S) */
extern void sl_apply_stock(u32 v, u8 *list, void *mirror);
extern void sl_build_stock(int track, u8 *list, u8 *table, void *sound, int step, int a6, int a7);
extern int sl_clear_stock(void *model, int track, int step);
extern int sl_load_stock(u8 *ram, u8 *stored);
extern int sl_save_stock(u8 *stored, u8 *ram);

struct ext {                                    /* in a lock list at SL_EXT */
    u32 magic;                                  /* 'SL' << 16 | track << 8 | step */
    u16 sld, slen;                              /* the step's values, 0xffff: no lock */
    u32 frame;                                  /* FRAMES + 1 of its last apply; 0 never */
};
_Static_assert(SL_EXT + sizeof(struct ext) <= 20 + 202 * 8, "our values fit in the lock list's spare tail");

/* a record's head byte for each of our locks: k 0 SLD, 1 SLEN (v0.41..v0.634 also 2, FLEX's REC
 * trig, stored id 202: v0.635 LOADs none of them, docs/flex-removal.md) */
static u8 head_of(u32 k)
{
    return k == 0 ? SL_RAM_SLD : SL_RAM_SLEN;
}
static int our_head(u8 h)
{
    return h == SL_RAM_SLD || h == SL_RAM_SLEN;
}
static u32 k_of(u8 h)
{
    return h == SL_RAM_SLD ? 0 : 1;
}

struct slide {
    u16 n;                                      /* slots sliding, 0: none */
    u16 units;                                  /* length, 1/24 step */
    u32 prog;                                   /* elapsed, units << 16 */
    u32 mul;                                    /* 6 / ticks-a-step, 8.8 */
    u8 slot[NS];
    u16 from[NS], to[NS];
};

struct slide sl_v[NV] D;
u16 sl_cap[NV][NS] D;                           /* per track: the values before the trig */
u32 sl_cap_frame[NV] D = {0xFFFFFFFFu, 0xFFFFFFFFu, 0xFFFFFFFFu, 0xFFFFFFFFu, 0xFFFFFFFFu,
                          0xFFFFFFFFu, 0xFFFFFFFFu, 0xFFFFFFFFu, 0xFFFFFFFFu, 0xFFFFFFFFu,
                          0xFFFFFFFFu, 0xFFFFFFFFu, 0xFFFFFFFFu, 0xFFFFFFFFu, 0xFFFFFFFFu,
                          0xFFFFFFFFu};
u8 sl_cap_ok[NV] D;
s8 sl_lastv[NV] D = {-1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1};
u32 sl_started D;                               /* slides begun (a counter for the checks) */
u32 sl_ticks D;                                 /* frames the tick has run */

/* The original 1.32b host visits the three parameter pages once per eight
 * 16-sample output blocks (0x24802c, relocated routine 0x01000796).
 * DSP B sends a 0, 1 and 2 tag for three voices sharing one block. Only
 * tag zero increments the host counter. Its 7.16 page words move a
 * quarter of the remaining distance on that tick. At 32 samples/48 kHz
 * the tick increment is 147/640; the first native update is at sample 16.
 * Only a live DTIM panel turn arms the override. The stock target and lock
 * lists retain the instrument's full 8.8 parameter precision. */
struct dtim_turn {
    u8 *sound;
    u16 target;
    u8 slot, filter;
    u32 current;
};
static struct dtim_turn dtim_turns[NV] D;
static u32 dtim_active D;
static u32 dtim_phase D = 560;
static u8 dtim_lock_slot[NV] D;

static u32 dtim_slot(u8 filter)
{
    if (filter == 12) return 71;               /* legacy MnM Delay: ATK */
    if (filter == 13 || filter == 14) return 70; /* Flt+Dly: EDEL */
    return 0;
}

static void dtim_edit(u32 track, u8 *sound, int slot, u16 old, u16 target, int redirected)
{
    if ((u32)slot != dtim_slot(sound[SOUND_FILTER]) || slot == 0)
        return;
    /* Publish the target and its starting state together; the 32-sample
     * audio interrupt can preempt the encoder dispatcher. */
    u32 sr;
    __asm__ volatile ("move.w %%sr,%0\n\tmove.w #0x2700,%%sr" : "=d"(sr) : : "memory");
    u32 bit = 1u << track;
    struct dtim_turn *e = &dtim_turns[track];
    if (!(dtim_active & bit) || e->sound != sound || e->slot != slot || e->target != old)
        e->current = (u32)old << 8;
    e->sound = sound;
    e->filter = sound[SOUND_FILTER];
    e->slot = (u8)slot;
    e->target = target;
    if (redirected) {
        /* Legacy page one's FUNC+A writes A directly from the EDEL setter;
         * stock fans out EDEL only. Deliver A to unlocked voices of this sound. */
        for (u32 v = 0; v < NV; v++) {
            u32 i = IDX(v, slot);
            if (VSOUND(v) == sound && OWNER[v] == track && dtim_lock_slot[v] != slot && SRC[i] == old)
                SRC[i] = target;
        }
    }
    /* The stock setter repeats this same store on return. Publishing it
     * here makes the track edit and its override one atomic handoff. */
    *(volatile u16 *)(sound + 20 + 2*slot) = target;
    dtim_active |= bit;
    __asm__ volatile ("move.w %0,%%sr" : : "d"(sr) : "memory", "cc");
}

static void dtim_tick(void)
{
    int tick = dtim_phase >= 640;
    dtim_phase += 147;
    if (tick)
        dtim_phase -= 640;
    u32 active = dtim_active;
    if (!active)
        return;
    u8 *kit = SAMP_KIT;
    u32 apply = 0;
    for (u32 t = 0; t < NV; t++) {
        u32 bit = 1u << t;
        if (!(active & bit)) continue;
        struct dtim_turn *e = &dtim_turns[t];
        if (!kit || e->sound != kit + 52 + 1163*t || e->sound[SOUND_FILTER] != e->filter ||
            *(u16 *)(e->sound + 20 + 2*e->slot) != e->target) {
            dtim_active &= ~bit;
            continue;
        }
        if (tick) {
            u32 goal = (u32)e->target << 8;
            e->current = (3*e->current + goal) >> 2;
            /* Fixed-point ascent can rest 1..3 internal LSB below the
             * target. Finish the edit at its exact 8.8 value on the wire. */
            int distance = (int)goal - (int)e->current;
            if (distance >= -3 && distance <= 3) {
                e->current = goal;
                dtim_active &= ~bit;
            }
        }
        apply |= bit;
    }
    for (u32 v = 0; apply && v < NV; v++) {
        u32 t = OWNER[v];
        if (t >= NV || !(apply & (1u << t))) continue;
        struct dtim_turn *e = &dtim_turns[t];
        if (VSOUND(v) != e->sound || dtim_lock_slot[v] == e->slot)
            continue;
        u32 i = IDX(v, e->slot);
        if (SRC[i] == e->target) {
            /* Stock adds LFOs after this call. The slide capture reads STATE. */
            OUT[i] = (u16)(e->current >> 8);
            STATE[i] = e->current << 8;
        }
    }
}

static void capture(u32 t, u32 from_voice)
{
    for (u32 s = 0; s < NS; s++)
        sl_cap[t][s] = (u16)((STATE[IDX(from_voice, s)] + 0x8000u) >> 16);
    sl_cap_ok[t] = 1;
}

/* A note's voice v on track t, at 0x40026bac (before its sound copy, the locks' undo and the
 * applier): v's own slide ends (the voice plays something new); the track's values before
 * this trig are kept (once a frame: a chord's second voice finds them kept), from the voice
 * the track last played on. */
void sl_pre(u32 v, u32 t)
{
    if (v >= NV || t >= NV)
        return;
    sl_v[v].n = 0;
    dtim_lock_slot[v] = 0;
    u32 f = FRAMES;
    if (sl_cap_frame[t] != f) {
        sl_cap_frame[t] = f;
        sl_cap_ok[t] = 0;
        if (sl_lastv[t] >= 0)
            capture(t, (u32)sl_lastv[t]);
    }
    sl_lastv[t] = (s8)v;
}

static int continuous(int type, u32 slot, u32 v)
{
    if (slot > 100 || type < 0 || type == 4)
        return 0;
    if ((sl_shared[slot >> 5] >> (slot & 31)) & 1)
        return 1;
    if (type < 4)
        return (sl_machine[type][slot >> 5] >> (slot & 31)) & 1;
    /* v0.41 (dnfw.slides SAMPLE_SLIDE, MD_MIDNOTE): the sample machines' controls read while
     * the note sounds; PERC's track effects, and the controls of its machine (TYPE's value as
     * the DSP reads it: the voice's target, 0..127 over the machines) that its code hears
     * mid-note. Choices, and controls taken only at the note, never slide */
    if (type >= 8 && type <= 14)                /* ep/stretch: 14 TSTRETCH */
        return (sl_samp[type - 8][slot >> 5] >> (slot & 31)) & 1;
    if (type == SL_VA_TYPE)                         /* ep/va: the VA synth's continuous controls */
        return (sl_va[slot >> 5] >> (slot & 31)) & 1;
    if (type == SL_PERC_TYPE) {
        if ((sl_perc_fx[slot >> 5] >> (slot & 31)) & 1)
            return 1;
        u32 tv = SRC[IDX(v, SL_PERC_TYPE_SLOT)] >> 8;
        u32 m = (tv > 127 ? 127 : tv) * SL_PERC_N >> 7;
        for (u32 k = 0; k < 8; k++)
            if (sl_perc_slot[k] == slot)
                return (sl_perc_bits[m < SL_PERC_N ? m : SL_PERC_N - 1] >> k) & 1;
    }
    return 0;
}

static u32 ticks_a_step(u32 t)
{
    u8 *p = PATTERN;
    if (!p)
        return 6;
    s8 i = p[122201] == 1 ? (s8)p[1701u * t + 1167u] : (s8)p[122202];
    if (i < 0 || i > 6)
        return 6;
    u32 n = SCALE_TICKS(i);
    return n ? n : 6;
}

static void trigger(u32 v, u32 t, u8 *list)
{
    int count = *(int *)(list + 8);
    if (count <= 0 || !sl_cap_ok[t])
        return;
    struct ext *e = (struct ext *)(list + SL_EXT);
    if ((e->magic >> 16) != 0x534Cu || ((e->magic >> 8) & 0xFF) != t)
        return;
    e->frame = FRAMES + 1;                      /* (kept for the checks: when it last applied) */
    if (e->sld != 1)
        return;
    u8 *snd = VSOUND(v);
    if (!snd)
        return;
    int type = (s8)snd[SOUND_TYPE];
    struct slide *sl = &sl_v[v];
    u32 n = 0;
    if (count > NS)
        count = NS;
    /* v0.643 (owner: "verify if too many p-locks freeze the unit"; "potential areas for overruns"): the
     * slots already taken, a bit each (continuous() passes 0..100 only). v0.40..v0.642 searched them all for
     * each entry: a trig with 74 locked slots made 2,700 compares in the frame interrupt (the slides check's
     * full pool: its costliest trig 4,555 blocks against stock's 732). The same slots, in the same order */
    u32 taken[4];
    taken[0] = taken[1] = taken[2] = taken[3] = 0;  /* (an initialiser here is a call of memset: none linked) */
    for (int j = 0; j < count; j++) {
        u32 slot = *(u16 *)(list + 20 + 8 * j);
        if (!continuous(type, slot, v))
            continue;
        u32 i = IDX(v, slot);
        u16 to = SRC[i], from = sl_cap[t][slot];
        if (to == from)
            continue;
        u32 bit = 1u << (slot & 31);
        if (taken[slot >> 5] & bit)
            continue;
        taken[slot >> 5] |= bit;
        sl->slot[n] = (u8)slot;
        sl->from[n] = from;
        sl->to[n] = to;
        STATE[i] = (u32)from << 16;
        n++;
    }
    if (!n)
        return;
    u32 len = e->slen < SL_NLEN ? e->slen : SL_LEN_DEFAULT;
    sl->units = sl_units[len];
    sl->prog = 0;
    sl->mul = (6u << 8) / ticks_a_step(t);
    sl->n = (u16)n;
    sl_started++;
}

/* The lock applier 0x400db092(voice, list, mirror), both callers (a note's voice, and a
 * trigless lock on each voice of its track): stock's, then the slide this trig asks for. */
void sl_apply(u32 v, u8 *list, void *mirror)
{
    if (v >= NV || !list) {
        sl_apply_stock(v, list, mirror);
        return;
    }
    u32 t = OWNER[v];
    if (t >= NV) {
        sl_apply_stock(v, list, mirror);
        return;
    }
    u32 f = FRAMES;
    if (sl_cap_frame[t] != f) {                 /* trigless: the values are this voice's own */
        sl_cap_frame[t] = f;
        capture(t, v);
        sl_lastv[t] = (s8)v;
    }
    sl_v[v].n = 0;
    sl_apply_stock(v, list, mirror);
    u8 *sound = VSOUND(v);
    u32 slot = sound ? dtim_slot(sound[SOUND_FILTER]) : 0;
    if (slot) {
        int count = *(int *)(list + 8);
        for (int j = 0; j < count && j < NS; j++)
            if (*(u16 *)(list + 20 + 8*j) == slot) {
                dtim_lock_slot[v] = (u8)slot;
                break;
            }
    }
    trigger(v, t, list);
}



/* Every frame, at 0x4002717e: the stock smoother, then every slide one frame on. */
u32 sl_smooth(void *src)
{
    u32 base = SMOOTHER(src);
    dtim_tick();
    sl_ticks++;
    u32 w = TEMPO;
    if (w < 1200 || w > 60000)
        w = 120 * 120;
    u32 inc = (w << 16) / 112500u;              /* 1/24 steps a frame, 16.16, at 1x */
    for (u32 v = 0; v < NV; v++) {
        struct slide *sl = &sl_v[v];
        if (!sl->n)
            continue;
        sl->prog += (inc * sl->mul) >> 8;
        u32 frac = sl->prog / (2u * sl->units); /* 0..32768 */
        int done = frac >= 32768u;
        if (done)
            frac = 32768u;
        for (u32 k = 0; k < sl->n;) {
            u32 i = IDX(v, sl->slot[k]);
            if (SRC[i] != sl->to[k]) {          /* its source changed: it leaves the slide */
                u32 last = --sl->n;
                sl->slot[k] = sl->slot[last];
                sl->from[k] = sl->from[last];
                sl->to[k] = sl->to[last];
                continue;
            }
            int a = sl->from[k], d = (int)sl->to[k] - a;
            u32 val = (u32)(a + ((d * (int)frac) >> 15));
            OUT[i] = (u16)val;
            STATE[i] = val << 16;
            k++;
        }
        if (done)
            sl->n = 0;
    }
    return base;
}

/* ---- the lock records ---------------------------------------------------------------- */

static int ours(const u8 *r, u32 t)
{
    return our_head(r[0]) && r[1] == (SL_TAG | t);
}

/* the step's SLD (k 0) or SLEN (k 1) lock in TABLE, 0xffff: none */
u32 sl_lock_get(const u8 *table, u32 t, u32 step, u32 k)
{
    if (!table || t >= NV || step > 127 || k > 1)
        return 0xFFFF;
    u8 head = head_of(k);
    for (u32 i = 0; i < RECS; i++) {
        const u8 *r = table + REC * i;
        if (r[0] == head && r[1] == (SL_TAG | t))
            return *(const u16 *)(r + 2 + 2 * step);
    }
    return 0xFFFF;
}

/* set (VALUE <= 0x7fff) or clear (0xffff) a lock; -> 0 when no record is free. A new record is
 * taken only while more than RESERVE are free (v0.40 review: a paste leaves stock's locks still to
 * come the records they need; stock's own allocation skips a lock when none is free). */
static int lock_set(u8 *table, u32 t, u32 step, u32 k, u32 value, u32 reserve)
{
    if (!table || t >= NV || step > 127 || k > 1)
        return 0;
    u8 head = head_of(k);
    u8 *rec = 0, *free = 0;
    u32 nfree = 0;
    for (u32 i = 0; i < RECS; i++) {
        u8 *r = table + REC * i;
        if (r[0] == head && r[1] == (SL_TAG | t))
            rec = r;
        else if (r[0] == 0xFF) {
            if (!free)
                free = r;
            nfree++;
        }
    }
    if (!rec) {
        if (value == 0xFFFF)
            return 1;
        if (!free || nfree <= reserve)
            return 0;
        rec = free;
        for (u32 s = 0; s < 128; s++)
            *(u16 *)(rec + 2 + 2 * s) = 0xFFFF;
        rec[1] = SL_TAG | t;
        rec[0] = head;
    }
    *(u16 *)(rec + 2 + 2 * step) = (u16)value;
    if (value == 0xFFFF) {                      /* the record's last lock: the record freed */
        u32 s = 0;
        while (s < 128 && *(u16 *)(rec + 2 + 2 * s) == 0xFFFF)
            s++;
        if (s == 128) {
            rec[0] = 0xFF;
            rec[1] = 0xFF;
        }
    }
    return 1;
}

int sl_lock_set(u8 *table, u32 t, u32 step, u32 k, u32 value)
{
    return lock_set(table, t, step, k, value, 0);
}

/* the lock-list builder 0x400d85e8(track, list, table, sound, step, ...): stock's, then the
 * step's SLD and SLEN past its entries */
void sl_build(int track, u8 *list, u8 *table, void *sound, int step, int a6, int a7)
{
    sl_build_stock(track, list, table, sound, step, a6, a7);
    if (!list || track < 0 || track >= NV || step < 0 || step > 127)
        return;
    struct ext *e = (struct ext *)(list + SL_EXT);
    e->sld = (u16)sl_lock_get(table, (u32)track, (u32)step, 0);
    e->slen = (u16)sl_lock_get(table, (u32)track, (u32)step, 1);
    e->frame = 0;
    e->magic = 0x534C0000u | ((u32)track << 8) | (u32)step;
}

/* clear a step's locks 0x4003d14e(model, track, step): stock's, then ours on that step */
int sl_clear(void *model, int track, int step)
{
    int r = sl_clear_stock(model, track, step);
    if (!model)
        return r;
    if (track < 0) track = 0;
    if (track > 15) track = 15;
    if (step < 0) step = 0;
    if (step > 127) step = 127;
    /* the model's lock table (vtable +40). Declared as returning an integer: stock returns it
     * in d0, and GCC would take a returned pointer from a0 */
    u8 *table = (u8 *)((u32 (*)(void *))((*(void ***)model)[10]))(model);
    sl_lock_set(table, (u32)track, (u32)step, 0, 0xFFFF);
    sl_lock_set(table, (u32)track, (u32)step, 1, 0xFFFF);
    return r;
}

/* the pattern's lock table, RAM -> stored 0x400de718(stored, ram): stock's, then our
 * records' headers as their stored ids (stock wrote each record i to i) */
int sl_save(u8 *stored, u8 *ram)
{
    int r = sl_save_stock(stored, ram);
    if (!stored || !ram)
        return r;
    for (u32 i = 0; i < RECS; i++) {
        const u8 *m = ram + REC * i;
        u8 *s = stored + REC * i;
        if (our_head(m[0]) && (m[1] & 0xF0) == SL_TAG) {
            s[0] = m[0] == SL_RAM_SLD ? SL_ID_SLD : SL_ID_SLEN;
            s[1] = m[1] & 0x0F;
        }
    }
    return r;
}

/* stored -> RAM 0x400de51e(ram, stored): stock's (it skips our ids, leaving record i free),
 * then ours back in. v0.635: a REC trig's record (stored id 202, FLEX's, v0.41..v0.634) is not:
 * stock skipped it, so it is gone from the pattern (docs/flex-removal.md) */
int sl_load(u8 *ram, u8 *stored)
{
    int r = sl_load_stock(ram, stored);
    if (!ram || !stored)
        return r;
    for (u32 i = 0; i < RECS; i++) {
        const u8 *s = stored + REC * i;
        u8 *m = ram + REC * i;
        if ((s[0] != SL_ID_SLD && s[0] != SL_ID_SLEN) || s[1] > 15 || m[0] != 0xFF)
            continue;
        for (u32 b = 2; b < REC; b++)
            m[b] = s[b];
        m[1] = SL_TAG | s[1];
        m[0] = s[0] == SL_ID_SLD ? SL_RAM_SLD : SL_RAM_SLEN;
    }
    return r;
}

int sl_ours_any(const u8 *table, u32 t)
{
    for (u32 i = 0; i < RECS; i++)
        if (ours(table + REC * i, t))
            return 1;
    return 0;
}

/* Active track and the stock held-step selection for SAMP and regular sound locks. */
#define APP ((u32 (*)(void))0x4018A97Au)
#define TRACK_CTX ((u32 (*)(u32))0x4003EFDEu)
#define PATTERN_LEN ((u32 (*)(u32))0x4004F896u)
#define HELD_OBJ (*(u8 *volatile *)0x446478C8u)
#define BIT_TEST ((u32 (*)(void *, u32))0x4019C40Cu)
struct held {
    u8 *table;
    void *model;
    u32 track, len, first, any;
};

/* The stock recorder publishes its selected-step bitmap on key down. The
 * separate long-hold flag at +616 may still be zero on the first D detent.
 * Use the recorder's own grid-mode predicate (its result is one byte). */
static int grid_recording(u8 *recorder)
{
    return recorder && (((u32 (*)(void *))0x40055CCAu)(recorder) & 0xFFu);
}

static int active_lock_table(struct held *h)
{
    h->any = 0;
    u32 ctx = TRACK_CTX(APP());
    if (!ctx)
        return 0;
    void *model = *(void **)(ctx + 44);
    u32 t = *(u32 *)(ctx + 60);
    if (!model || t >= NV)
        return 0;
    u32 len = PATTERN_LEN(ctx);
    if (len > 128)
        len = 128;
    h->model = model;
    h->table = (u8 *)((u32 (*)(void *))((*(void ***)model)[10]))(model);
    h->track = t;
    h->len = len;
    return h->table != 0;
}

static int held(struct held *h)
{
    u8 *obj = HELD_OBJ;
    if (!grid_recording(obj) || !active_lock_table(h))
        return 0;
    for (u32 s = 0; s < h->len; s++)
        if (BIT_TEST(obj + 600, s) & 0xFF) {
            h->first = s;
            h->any = 1;
            return 1;
        }
    return 0;
}

/* The stock active-track p-lock methods used by Slice's CREATE LOCKS.
 * SAMP's descriptor ID and its frame slot are different. A selector value
 * is a whole byte in the high byte of the raw stock lock word, with 0=OFF.
 * Delta zero reads the first held step for the picker, without writing. */
#define SAMP_GRID_HOLD ((void (*)(void *, u32))0x40055BC4u)
#define SAMP_LOCK_GET ((u32 (*)(u32,u32,u32))0x40037C52u)
#define SAMP_LOCK_SET ((u32 (*)(u32,u32,u32,u32))0x40037CB6u)

#define SAMP_LOCK_CLEAR ((u32 (*)(u32,u32,u32))0x40037D22u)

/* One drawer owns only the steps it actually changes. Multiple selected
 * steps may start with different locks, including no lock (0xffff). */
struct sample_edit {
    u8 *table;
    u32 track, touched[4];
    u16 before[128], after[128];
};
static struct sample_edit samp_edit D;
static struct {
    u8 *pattern;
    u32 selected[4];
    int active, machine;
} sample_file D;

static void remember_sample(const struct held *h, u32 step, u16 before, u16 after)
{
    u32 word = step >> 5, bit = 1u << (step & 31u);
    if (samp_edit.table != h->table || samp_edit.track != h->track) {
        samp_edit.table = h->table;
        samp_edit.track = h->track;
        for (int i = 0; i < 4; i++)
            samp_edit.touched[i] = 0;
    }
    if (!(samp_edit.touched[word] & bit) || before != samp_edit.after[step])
        samp_edit.before[step] = before;
    samp_edit.after[step] = after;
    samp_edit.touched[word] |= bit;
}

void smp_held_sample_finish(int cancel)
{
    struct held h;
    if (cancel && samp_edit.table && active_lock_table(&h) && h.table == samp_edit.table && h.track == samp_edit.track) {
        for (u32 step = 0; step < 128; step++) {
            if (!(samp_edit.touched[step >> 5] & (1u << (step & 31u))))
                continue;
            u16 old = samp_edit.before[step];
            if (old == samp_edit.after[step] || (u16)SAMP_LOCK_GET(0, SMP_SAMP_ID, step) != samp_edit.after[step])
                continue;
            if (old == 0xffffu)
                SAMP_LOCK_CLEAR(0, SMP_SAMP_ID, step);
            else
                SAMP_LOCK_SET(0, SMP_SAMP_ID, old, step);
        }
    }
    samp_edit.table = 0;
}

/* The musician can release the trigs to navigate files. Only the steps held
 * at file entry receive the chosen slot, even after an asynchronous load. */
static int file_machine(u32 track)
{
    u8 *kit = SAMP_KIT;
    return kit ? kit[52u + 1163u * track + SOUND_TYPE] : -1;
}

int smp_held_file_begin(int track)
{
    struct held h;
    if (sample_file.active || !held(&h) || h.track != (u32)track)
        return 0;
    for (int i = 0; i < 4; i++)
        sample_file.selected[i] = 0;
    for (u32 step = h.first; step < h.len; step++) {
        if (!(BIT_TEST(HELD_OBJ + 600, step) & 0xffu))
            continue;
        u16 raw = (u16)SAMP_LOCK_GET(0, SMP_SAMP_ID, step);
        remember_sample(&h, step, raw, raw);
        sample_file.selected[step >> 5] |= 1u << (step & 31u);
    }
    /* Earlier edits to trigs already released belong to those trigs. File
     * cancellation owns only the selection that entered the browser. */
    for (int i = 0; i < 4; i++)
        samp_edit.touched[i] &= sample_file.selected[i];
    sample_file.pattern = PATTERN;
    sample_file.machine = file_machine(h.track);
    sample_file.active = 1;
    return 1;
}

int smp_held_file_active(void) { return sample_file.active; }

static int file_context(struct held *h)
{
    return sample_file.active && PATTERN == sample_file.pattern &&
        active_lock_table(h) && h->table == samp_edit.table && h->track == samp_edit.track &&
        file_machine(h->track) == sample_file.machine;
}

int smp_held_file_valid(void) { struct held h; return file_context(&h); }

int smp_held_file_finish(int value, int cancel)
{
    struct held h;
    if (!sample_file.active)
        return 0;
    int valid = file_context(&h);
    if (value < 1 || value > 127)
        cancel = 1;
    if (valid && !cancel) {
        /* Check all captured steps before assigning any. A separate editor
         * can change an individual p-lock while the browser owns focus. */
        for (u32 step = 0; step < 128; step++) {
            if (!(sample_file.selected[step >> 5] & (1u << (step & 31u))))
                continue;
            if (step >= h.len || (u16)SAMP_LOCK_GET(0, SMP_SAMP_ID, step) != samp_edit.after[step]) {
                cancel = 1;
                break;
            }
        }
        for (u32 step = 0; !cancel && step < h.len; step++) {
            if (!(sample_file.selected[step >> 5] & (1u << (step & 31u))))
                continue;
            u16 raw = (u16)(value << 8);
            SAMP_LOCK_SET(0, SMP_SAMP_ID, raw, step);
            if ((u16)SAMP_LOCK_GET(0, SMP_SAMP_ID, step) != raw)
                cancel = 1;
            else
                samp_edit.after[step] = raw;
        }
    }
    smp_held_sample_finish(valid && cancel);
    sample_file.active = 0;
    return valid && !cancel;
}

int smp_held_sample_step(u32 track, int base, int delta, int opening)
{
    struct held h;
    if (!held(&h) || h.track != track)
        return -1;
    u8 *keys = HELD_OBJ + 600;
    int first = -1;
    for (u32 step = h.first; step < h.len; ++step) {
        if (!(BIT_TEST(keys, step) & 0xFF))
            continue;
        u16 raw = (u16)SAMP_LOCK_GET(0, SMP_SAMP_ID, step);
        int slot = raw == 0xFFFFu ? base : raw >> 8;
        if (!delta && !opening)
            return slot;
        int next = opening ? slot : slot + delta;
        next = next < 0 ? 0 : next > 127 ? 127 : next;
        /* The first turn opens on the actual slot. Lock an inherited value
         * immediately, and keep any existing raw lock word exactly as stored. */
        if ((!opening || raw == 0xffffu) && raw != (u16)(next << 8)) {
            remember_sample(&h, step, raw, (u16)(next << 8));
            SAMP_LOCK_SET(0, SMP_SAMP_ID, (u32)next << 8, step);
        }
        if (step == h.first) {
            raw = (u16)SAMP_LOCK_GET(0, SMP_SAMP_ID, step);
            first = raw == 0xFFFFu ? base : raw >> 8;
        }
    }
    /* Claim the stock held editor after an actual detent. A short release
     * otherwise toggles the trig off and clears its new lock. The recorder
     * resets this state itself when the last selected trig is released. */
    if (first >= 0)
        SAMP_GRID_HOLD(HELD_OBJ, 1);
    return first;
}

/* VA4 (csrc/va4/pages.c, 2026-12-22): a step of TRACK is held for its locks (GRID RECORDING, a trig held). A trig
 * held to play a note (no GRID RECORDING) is not: the knob turns the sound, as on stock's pages */
int sl_held_any(u32 track)
{
    struct held h;
    return held(&h) && h.track == track;
}

/* VA4 (csrc/va4/pages.c): a knob on a VA4 word holding two values, turned DELTA counts with trigs held: each held
 * step's lock of record RID (its word: the step's lock, or BASE, the sound's, where it has none) gets its low byte
 * (LO) or its high one turned (va4_step, a value of KIND), the other byte as the step has it. -> 1: a held step was
 * written; 0: no step held (nothing written) */
int sl_held_words(u32 track, u32 rid, u32 base, int lo, int kind, int delta)
{
    extern int va4_step(int kind, int v, int delta);
    struct held h;
    if (!held(&h) || h.track != track)
        return 0;
    u8 *keys = HELD_OBJ + 600;
    int any = 0;
    for (u32 step = h.first; step < h.len; ++step) {
        if (!(BIT_TEST(keys, step) & 0xFF))
            continue;
        u16 raw = (u16)SAMP_LOCK_GET(0, rid, step);
        u32 w = raw == 0xFFFFu ? base & 0xFFFFu : raw;
        u32 n = lo ? (w & 0xFF00u) | (u32)va4_step(kind, (int)(w & 0xFF), delta)
                   : (u32)va4_step(kind, (int)(w >> 8), delta) << 8 | (w & 0xFFu);
        if (n != raw)
            SAMP_LOCK_SET(0, rid, n, step);
        any = 1;
    }
    if (any)
        SAMP_GRID_HOLD(HELD_OBJ, 1);
    return any;
}

/* Set only while the main UI loop dispatches an A..H knob event. A timer
 * or the last knob timestamp cannot identify the origin of a sound write. */
static const u8 *panel_turn D = 0;
static int play_acc D = 0;
static u32 play_owner D = 0xffffffffu, play_at D = 0;

int sl_panel_dispatch(void *ui, const u8 *event)
{
    const u8 *saved = panel_turn;
    int knob = *(const int *)(event + 12);
    panel_turn = knob >= 1 && knob <= 8 && *(const int *)(event + 16) != 0 ? event : 0;
    if (panel_turn && knob != 2)
        play_acc = 0;
    int result = ((int (*)(void *, const u8 *))0x4002C55Cu)(ui, event);
    panel_turn = saved;
    return result;
}

/* The shared knob scaler can report zero even after several physical detents.
 * A new held-step lock still needs the parameter page's normal create path.
 * Its virtual getter returns a negative value for an unassigned step. */
int sl_first_lock_delta(void *view, unsigned int id, int scaled)
{
    if (!panel_turn || id == 0)
        return scaled;
    /* PLAY is four choices, not a fine continuous parameter. Interpret its
     * physical reports before the native accelerator, equally for the live
     * sound and held locks. Two counts choose one mode; a batched fast turn
     * advances at most one mode so a reversal remains controllable. Stock
     * still owns lock creation, each held step's starting value and clamping. */
    if (id == SMP_PLAY_ID && *(const int *)(panel_turn + 12) == 2) {
        u32 ctx = TRACK_CTX(APP());
        u32 track = ctx ? *(u32 *)(ctx + 60) : NV;
        u8 *kit = SAMP_KIT;
        int kind = kit && track < NV ? (s8)kit[52 + 1163 * track + SOUND_TYPE] - 4 : -1;
        if (SMP_IDX(kind) >= 0) {
            int turn = *(const int *)(panel_turn + 16);
            u32 owner = track * SMP_N + (u32)SMP_IDX(kind);
            if (owner != play_owner || FRAMES - play_at > 375u ||
                (play_acc && (play_acc > 0) != (turn > 0)))
                play_acc = 0;
            play_owner = owner;
            play_at = FRAMES;
            play_acc += turn;
            if (play_acc > -2 && play_acc < 2)
                return 0;
            play_acc = 0;
            return turn < 0 ? -(32 << 8) : 32 << 8;
        }
    }
    if (scaled)
        return scaled;
    u8 *rec = HELD_OBJ;
    if (!rec)
        return 0;
    const u32 *selected = (const u32 *)(rec + 600);
    if (!(selected[0] | selected[1] | selected[2] | selected[3]) || !grid_recording(rec))
        return 0;
    /* Only the ordinary parameter page's held editor uses this getter ABI. */
    void **methods = *(void ***)view;
    if ((u32)methods[0x9c / 4] != 0x40065022u)
        return 0;
    int (*can_lock)(void *, u32) = methods[0x8c / 4];
    if (!(can_lock(view, id) & 0xff))
        return 0;
    /* (view, step, id): its first act is can_lock(view, id) on the third argument. 0.648-t18: the step and
     * the id were swapped here, so every step read as unassigned and every detent the scaler held back still
     * moved the lock one fine step (owner, 2026-12-11: encoder detent accuracy while parameter locking). */
    int (*read_lock)(void *, u32, u32) = methods[0x90 / 4];
    for (u32 i = 0; i < 4; i++) {
        if (!selected[i])
            continue;
        for (u32 b = 0; b < 32; b++) {
            if ((selected[i] & (1u << b)) && read_lock(view, i * 32 + b, id) < 0) {
                int turn = *(const int *)(panel_turn + 16);
                return turn < 0 ? -1 : 1;
            }
        }
    }
    return 0;
}

#include "lock_travel.h"
extern int smp_quant(u8 *, int, int, u32);

/* Live track edits and held-trig edits can reach the same sound setter. */
static u32 live_turn_context(const u8 *sound)
{
    if (!panel_turn)
        return 0;
    u32 ctx = TRACK_CTX(APP());
    if (!ctx)
        return 0;
    u32 t = *(u32 *)(ctx + 60);
    u8 *kit = *(u8 *volatile *)0x800052A0u;
    if (!kit || t >= NV || sound != kit + 52 + 1163 * t)
        return 0;
    u8 *keys = HELD_OBJ;
    if (grid_recording(keys)) {
        for (int k = 0; k < 16; ++k)
            if (keys[600 + k])
                return 0;
    }
    return ctx;
}

int sl_live_a_delta(const u8 *sound)
{
    return panel_turn && *(const int *)(panel_turn + 12) == 1 && live_turn_context(sound)
        ? *(const int *)(panel_turn + 16) : 0;
}

/* Adjust existing locks in the active sequence after this encoder commits an
 * effective delta. No record is allocated, so patterns with a full lock pool,
 * hidden steps after the loop end and custom SLIDE/ARP records keep their shape. */
static void follow_turn(u8 *sound, int slot, int previous, int next, u32 id, int redirected)
{
    u32 ctx = previous == next ? 0 : live_turn_context(sound);
    if (!ctx)
        return;
    u32 t = *(u32 *)(ctx + 60);
    dtim_edit(t, sound, slot, (u16)previous, (u16)next, redirected);
    /* In LIVE recording stock writes this turn at the current step. Shifting
     * the rest of the lane here would also move every earlier recorded value. */
    u8 *recorder = HELD_OBJ;
    if (recorder && (((u32 (*)(void *))0x40055DECu)(recorder) & 0xffu))
        return;
    void *model = *(void **)(ctx + 44);
    if (!model || (unsigned int)slot >= NS)
        return;
    const int *rec = (const int *)(0x401F7F94u + 60u * id);
    u8 *table = (u8 *)((u32 (*)(void *))((*(void ***)model)[10]))(model);
    if (table && sl_follow_record(table, t, slot, previous, next, rec[2], rec[3]))
        ((void (*)(void *, void *))((*(void ***)model)[4]))(model, 0);
}

int sl_sound_edit(u8 *sound, int slot, int proposed, u32 id)
{
    const u16 *values = (const u16 *)(sound + 20);
    int previous = values[slot];
    /* FUNC+A on filter pages uses record 44 to edit A (45) in smp_quant. */
    const u32 redirected = 45;
    int a_slot = id == 44 ? ((const int *)(0x401F7F94u + 60u * redirected))[1] : -1;
    int old_a = (unsigned int)a_slot < NS ? values[a_slot] : 0;
    int next = smp_quant(sound, slot, proposed, id);
    follow_turn(sound, slot, previous, (u16)next, id, 0);
    if ((unsigned int)a_slot < NS && a_slot != slot)
        follow_turn(sound, a_slot, old_a, values[a_slot], redirected, 1);
    return next;
}

/* ---- v0.40: copy and paste carry SLD/SLEN ----------------------------------------------
 *
 * v0.39's known issue: stock's copies match lock records by track, and ours are tagged
 * (track | SL_TAG), so no copy took them, and the trig copy keeps its own slot/value list.
 * The hooks (hooks.S) are the arp p-locks' sites and shapes (scripts/build_arp_plocks.py):
 *
 * - page and track paste (and their UNDO): the paste loops over the clipboard's records; one
 *   of ours of the copied track is written onto the destination track here (sl_paste), as
 *   stock writes its own. Stock cleared the destination's steps first through 0x4003d14e
 *   (sl_clear: ours on those steps too), so the pasted steps' slides are the clipboard's,
 *   exactly as their other locks, and the track's other steps keep theirs.
 * - track clear (0x400e745c, FUNC + PLAY): it frees the track's records by their track byte;
 *   the tag cleared there, ours go with them.
 * - shift and page autocopy: the tag cleared in their track compare, so ours move with
 *   their steps inside the record.
 * - trig copy / paste: each copied trig's two values kept by its clipboard entry (sl_tclip),
 *   written onto the step it is pasted on (cleared by stock just before).
 * - v0.40 review: a paste takes a free record for ours only while more are free than stock's
 *   locks still to come in the same paste need (lock_set's RESERVE), so a nearly full lock table
 *   drops slides, never a stock lock.
 * - pattern copy/paste: whole-pattern copies (122,478 bytes, the lock table inside) carry
 *   our records as bytes. */
static u8 *ctx_table(void *ctx)
{
    void *model = *(void **)((u8 *)ctx + 44);
    if (!model)
        return 0;
    return (u8 *)((u32 (*)(void *))((*(void ***)model)[10]))(model);
}

u32 sl_pasted D;                                /* our values written by pastes (for the checks) */
u32 sl_paste_dropped D;                         /* our values a paste left out: no record to spare */

/* does stock's paste still need a new record for this clipboard record? (its loop: a record of the
 * clipboard's track, slot byte not 0xff, and no record of that slot on the destination track in
 * the index at +20640; 0x40053246 and its three siblings). Counted generously: a slot out of the
 * index's range counts too. */
static int stock_needs(const u8 *r, const u8 *table, int dt, u32 ct)
{
    if (r[0] == 0xFF || (s8)r[1] != (int)ct)
        return 0;
    if (r[0] > 100)
        return 1;
    return (s8)table[20640 + 101 * (u32)dt + r[0]] < 0;
}

int sl_paste(const u8 *rec, const u8 *vals, u8 *table, int first, int count, int dt, u32 ct,
             const u8 *clip)
{
    int tb = (s8)rec[1];
    if (!our_head(rec[0]) || (rec[1] & 0xF0) != SL_TAG
        || (u32)(rec[1] & 0x0F) != ct || dt < 0 || dt >= NV || !table || first < 0 || count < 0)
        return tb;
    /* v0.40 review: stock's loop takes the clipboard's records in order and allocates each
     * destination record as it goes, skipping a lock when none is free; ours are written here,
     * inside that loop, so the stock records after this one keep the free records they need */
    u32 reserve = RECS;                         /* (no clipboard to read: never take a free one) */
    if (clip && rec >= clip && (u32)(rec - clip) < REC * RECS) {
        reserve = 0;
        for (u32 j = (u32)(rec - clip) / REC + 1; j < RECS; j++)
            reserve += (u32)stock_needs(clip + REC * j, table, dt, ct);
    }
    u32 k = k_of(rec[0]);
    for (int i = 0; i < count && first + i < 128; i++) {
        u32 v = *(const u16 *)(vals + 2 + 2 * i);
        if (v == 0xFFFF)
            continue;
        if (lock_set(table, (u32)dt, (u32)(first + i), k, v, reserve))
            sl_pasted++;
        else
            sl_paste_dropped++;
    }
    return -2;
}

#define TCLIP 128
u32 sl_tclip[TCLIP] D = {[0 ... TCLIP - 1] = 0xFFFFFFFFu};                          /* a copied trig's SLEN << 16 | SLD (0xffff none) */

void sl_tcopy(u32 off, void *ctx, u32 step)
{
    u32 e = off / 72u;
    if (e >= TCLIP)
        return;
    sl_tclip[e] = 0xFFFFFFFFu;
    u8 *table = ctx ? ctx_table(ctx) : 0;
    u32 t = ctx ? *(u32 *)((u8 *)ctx + 60) : NV;
    if (!table || t >= NV || step > 127)
        return;
    sl_tclip[e] = sl_lock_get(table, t, step, 0) | sl_lock_get(table, t, step, 1) << 16;
}

/* the records stock's trig paste still needs (v0.40 review): entries E.. of the clipboard's
 * vector (VEC: its entries from +4 to +8, 72 bytes each; an entry's locks from +48 to +52, 8 bytes
 * each, {value, slot}, written by 0x4003ceee after this hook), each slot of track T with no record
 * in the index counted once. Anything out of shape: RECS (no free record taken). */
static u32 tstock_needs(const u8 *vec, u32 e, const u8 *table, u32 t)
{
    if (!vec)
        return RECS;
    const u8 *b = *(const u8 *const *)(vec + 4), *end = *(const u8 *const *)(vec + 8);
    if (!b || end < b || (u32)(end - b) > 72u * 4096u)
        return RECS;
    u32 seen[4], n = 0;
    seen[0] = seen[1] = seen[2] = seen[3] = 0;
    for (const u8 *en = b + 72u * e; en + 72 <= end; en += 72) {
        const u8 *p = *(const u8 *const *)(en + 48), *q = *(const u8 *const *)(en + 52);
        if (!p || q < p || (u32)(q - p) > 8u * 4096u)
            return RECS;
        for (; p + 8 <= q; p += 8) {
            u32 slot = *(const u32 *)(p + 4);
            if (slot > 100 || (s8)table[20640 + 101 * t + slot] >= 0)
                continue;                       /* stock's setter refuses it, or has a record */
            if (!((seen[slot >> 5] >> (slot & 31)) & 1)) {
                seen[slot >> 5] |= 1u << (slot & 31);
                n++;
            }
        }
    }
    return n;
}

void sl_tpaste(u32 off, void *ctx, u32 step, const u8 *vec)
{
    u32 e = off / 72u;
    if (e >= TCLIP || !ctx || step > 127)
        return;
    u8 *table = ctx_table(ctx);
    u32 t = *(u32 *)((u8 *)ctx + 60);
    if (!table || t >= NV)
        return;
    u32 c = sl_tclip[e];
    if (c == 0xFFFFFFFFu)
        return;
    u32 reserve = tstock_needs(vec, e, table, t);
    for (u32 k = 0; k < 2; k++) {
        u32 v = (c >> (16 * k)) & 0xFFFF;
        if (v == 0xFFFF)
            continue;
        if (lock_set(table, t, step, k, v, reserve))
            sl_pasted++;
        else
            sl_paste_dropped++;
    }
}

