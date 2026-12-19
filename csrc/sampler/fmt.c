/* The sample machines' controls as the DT2 handles them (v0.15, docs/sampler.md):
 *
 *   smp_quant   one detent a choice. A control with a few choices (PLAY, MODE, BARS,
 *               SEG, GRID, SLCE, the recorder's SRC) sits on a record of 0..127 or so;
 *               the stock setter (0x40037b74) now asks smp_quant before it writes the
 *               value, and a small turn moves to the next choice instead of the next
 *               value. Only for a sound whose machine is one of ours, only these slots.
 *   smp_formats the value the header shows when a control moves: the choice's name
 *               (FWD, 1/4, 1/16, a sample's name, IN, TRK3, MONO L, ON ...) instead of
 *               WaveTone's (Prim., Harm., a number). The records' formatters are swapped
 *               while a sample machine's track is the active one, as wr_names swaps their
 *               names, and put back otherwise.
 */
#include "wr_gen.h"
#include "slice_select.h"
#include "../waverider/mfx_dtim_control.h"
#include "../waverider/mfx_dsnd_control.h"
#include "../waverider/mfx_dcut_control.h"

typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

#define SEG_DETENTS 3                           /* v0.25: WERP's SEG, detents a choice */
#define CHOICE_DETENTS 4                        /* v0.26: PLAY, MODE, BARS, GRID */
#define PLAY_DETENTS 2                          /* v0.53 (owner: PLAY's four took too much turning, above all
                                                 * locking a trig): FWD .. RLOOP in 6 detents, not 12 */
#define SOUND_TYPE 0xDE                         /* the sound's machine type byte */
#define SOUND_VALUES 0x14                       /* its values, a 16-bit word a slot */
#define MNM_TUNE_J 7                            /* TUNE: knob H on every Monomachine machine */
#define MNM_TUNE_REC 240u                       /* its record (perc_param_ids[7]) */
#define RECORD_FMT(id) (*(void **)(0x401F7F94u + 60u * (id) + 0x34u))
#define RECORD_LO(id) (((const int *)(0x401F7F94u + 60u * (id)))[2] >> 8)

extern int smp_count(void);
extern const char *smp_name(int k);

static int zone_of(const struct smp_q *q, int c)
{
    int z = 0;
    while (z < q->n - 1 && c >= q->th[z])
        z++;
    return z;
}

/* v0.27: the Monomachine machines' choices (waves, switches, consonants, PCH's steps) as the
 * sample machines' (owner: "remember the detents ... on the ones with choices"): a short list
 * (8 or fewer) four detents a choice, a long one (the 32/64 waves, the 21 consonants, PCH's 33
 * steps) one detent a choice; a knob as it is. The choice is the page's (page.c mnm_text):
 * knob = the value over its record's span x 127, rounded; choice = knob x n / 128, or PCH's
 * table. A choice is written as the middle of its knob range. */
static int mnm_kn(int j, int v)
{
    int top = mnm_top[j];
    v -= mnm_lo[j];
    v = v < 0 ? 0 : v > top ? top : v;
    return (v * 254 + top) / (2 * top);
}

static int mnm_ch(int n, int k)
{
    return mnm_choice(n, k);                    /* v0.60: wr_gen.h's (PCH, FM+'s listed) */
}

static int mnm_rep(int j, int n, int c)        /* the value (coarse) in the middle of choice C */
{
    int a = -1, b = -1;
    for (int k = 0; k < 128; k++)
        if (mnm_ch(n, k) == c) {
            if (a < 0)
                a = k;
            b = k;
        }
    if (a < 0)
        a = b = 0;
    int k = (a + b) / 2, top = mnm_top[j];
    return mnm_lo[j] + (k * 2 * top + 127) / 254;
}

/* v0.47: the Monomachine's TUNE (owner: FUNC + turn did not snap; the header said 0%..100%).
 * TUNE is the Monomachine's knob 0..127, 64 in tune, 32 a semitone (dnfw.mnm.machines: F =
 * note x 2048 / 12 + TUNE x 683 / 128): -2..+2 semitones. Its record spans 0..100, and the
 * knob is that x 127 / 100, rounded (page.c mnm_knob, the DSP's), so not every knob is there:
 * a value is written as the record value whose knob is nearest (perc.live.knob_word). FUNC +
 * turn moves to the next semitone the knob's way: 0, 32, 64, 96, 127. */
static int mnm_val_for(int j, int k, int t, int dir)
{
    /* the record's coarse value whose knob is past K the knob's way and nearest T (a tie: the
     * one further that way), so a click always moves */
    int top = mnm_top[j], best = -1, bd = 1000;
    for (int v = 0; v <= top; v++) {
        int kv = (v * 254 + top) / (2 * top);
        if (dir > 0 ? kv <= k : kv >= k)
            continue;
        int d = kv - t;
        if (d < 0) d = -d;
        if (d < bd || (d == bd && dir > 0)) { bd = d; best = v; }
    }
    return best < 0 ? -1 : mnm_lo[j] + best;
}

static int mnm_tune_step(int old, int dir)
{
    int k = mnm_kn(MNM_TUNE_J, old >> 8), t;
    if (dir > 0)
        t = k >= 127 ? 127 : (k / 32 + 1) * 32;
    else
        t = k <= 0 ? 0 : ((k - 1) / 32) * 32;
    if (t > 127) t = 127;
    int v = mnm_val_for(MNM_TUNE_J, k, t, dir);
    return v < 0 ? old : v << 8;                /* at the end already: as it is */
}

static int fq_click __attribute__((section(".data"))) = 0;      /* v0.32: a FUNC click (+1/-1), else 0 */

static int mnm_quant(int mi, int slot, int old, int value)
{
    int j = 0;
    while (j < 8 && mnm_slot[j] != slot)
        j++;
    if (j == 8 || !mnm_choices[mi][j] || mnm_cont(mnm_choices[mi][j]))
        return value;                           /* not one of the eight, or a knob (v0.60: DYN's FRQs too) */
    int n = mnm_choices[mi][j], count = mnm_count(n);
    int oc = old >> 8, nc = (value >> 8) & 0xFF, d = nc - oc;
    if (nc == oc)
        return value;
    int c;
    if (d >= -8 && d <= 8) {
        static int m_acc __attribute__((section(".data"))) = 0;
        static u32 m_at __attribute__((section(".data"))) = 0;
        static int m_slot __attribute__((section(".data"))) = -1;
        int need = fq_click ? 1 : count <= 8 ? 4 : 1;   /* v0.32: FUNC: one a click */
        u32 now = *(volatile u32 *)0x4058E8D4u;
        int dir = d > 0 ? 1 : -1;
        if (now - m_at > 3000u || (m_acc > 0) != (dir > 0) || m_slot != slot)   /* 2 s */
            m_acc = 0;
        m_at = now;
        m_slot = slot;
        m_acc += dir;
        if (m_acc > -need && m_acc < need)
            return old;                         /* not yet: the choice stays */
        m_acc = 0;
        c = mnm_ch(n, mnm_kn(j, oc)) + dir;
    } else {
        c = mnm_ch(n, mnm_kn(j, nc));          /* a jump: the choice it lands in */
    }
    if (c < 0) c = 0;
    if (c > count - 1) c = count - 1;
    return mnm_rep(j, n, c) << 8;
}

/* v0.45: the choices of a machine with a wr_mach_t (FASCIA's; ep/va: the VA synth's, dnfw.va.machines), four
 * detents a choice, every one of them (the owner: the v0.26 feel; mnm_quant gives a list of
 * more than eight one detent each). The knob is the value over its record's span x 127,
 * rounded (0..127 records: the value), the choice (knob x n) >> 7, the model's choice(); a
 * choice is written as the middle of its knob range; a jump lands in the choice it reaches. */
#define FSC_DETENTS 4

static int fsc_j(const wr_mach_t *M, int slot)                      /* the control on SLOT, or -1 */
{
    for (int j = 0; j < M->n; j++)
        if (M->slot[j] == slot)
            return j;
    return -1;
}

static int fsc_kn(const wr_mach_t *M, int j, int c)                 /* coarse value -> knob 0..127 */
{
    int top = M->top[j];
    c -= M->lo[j];
    c = c < 0 ? 0 : c > top ? top : c;
    return top == 127 ? c : (c * 254 + top) / (2 * top);
}

static int fsc_rep(const wr_mach_t *M, int j, int o)                /* the coarse value in the middle of choice O */
{
    int n = M->choices[j], a = -1, b = -1;
    for (int k = 0; k < 128; k++)
        if (((k * n) >> 7) == o) {
            if (a < 0)
                a = k;
            b = k;
        }
    if (a < 0)
        a = b = 0;
    int k = (a + b) / 2, top = M->top[j];
    if (top == 127)
        return M->lo[j] + k;
    int best = 0, bd = 1000;                    /* the value whose knob is nearest k (as */
    for (int v = 0; v <= top; v++) {            /* dnfw.va.machines rep_word) */
        int d = (v * 254 + top) / (2 * top) - k;
        d = d < 0 ? -d : d;
        if (d < bd) {
            bd = d;
            best = v;
        }
    }
    return M->lo[j] + best;
}

int fsc_q_off __attribute__((section(".data"))) = 0;   /* MACHINE SEL's defaults (rec.c): as written */

extern u32 smp_knob_at;
#define KNOB_FRESH 150u                         /* 100 ms: the turn this write comes from */
static int fsc_quant(const wr_mach_t *M, int slot, int old, int value)
{
    int j = fsc_j(M, slot);
    if (fsc_q_off || j < 0)
        return value;                           /* not the machine's */
    if (!M->choices[j]) {                       /* a knob: inside the machine's range (the VA's tunes: */
        int lo = M->lo[j], hi = lo + M->top[j], c = (value >> 8) & 0xFF;    /* -24..+24 of the record's -60..+60) */
        return c < lo ? lo << 8 : c > hi ? hi << 8 : value;
    }
    int n = M->choices[j];
    int oc = old >> 8, nc = (value >> 8) & 0xFF, d = nc - oc;
    if (nc == oc)
        return value;
    int c, step = d >= -8 && d <= 8;
    if (M->top[j] <= 8 && *(volatile u32 *)0x4058E8D4u - smp_knob_at > KNOB_FRESH)
        step = 0;                               /* a short record's every move is this small: only the knob's */
    if (step) {                                 /* own is a detent, a MIDI CC's lands where it says */
        static int f_acc __attribute__((section(".data"))) = 0;
        static u32 f_at __attribute__((section(".data"))) = 0;
        static int f_slot __attribute__((section(".data"))) = -1;
        int need = fq_click || n > 8 ? 1 : FSC_DETENTS;   /* FUNC, or a long list (ep/va: ENV2's DST, 22): one a click */
        u32 now = *(volatile u32 *)0x4058E8D4u;
        int dir = d > 0 ? 1 : -1;
        if (now - f_at > 3000u || (f_acc > 0) != (dir > 0) || f_slot != slot)   /* 2 s */
            f_acc = 0;
        f_at = now;
        f_slot = slot;
        f_acc += dir;
        if (f_acc > -need && f_acc < need)
            return old;                         /* not yet: the choice stays */
        f_acc = 0;
        c = ((fsc_kn(M, j, oc) * n) >> 7) + dir;
    } else
        c = (fsc_kn(M, j, nc) * n) >> 7;           /* a jump: the choice it lands in */
    if (c < 0) c = 0;
    if (c > n - 1) c = n - 1;
    return fsc_rep(M, j, c) << 8;
}

/* v0.32: FUNC + turn on our machines' controls (a tester's list, v0.30; the owner: a
 * control that jumps with FUNC should go on jumping to its next value, one that does not
 * should not move). Stock gives some parameter records a FUNC jump (WaveTone's TUNE by
 * octaves, its waves). Our controls sit on stock records, and on most of the ones that
 * carry a jump the stock jump lands on one fixed value and stays there (TUNE at 50, BR1 SU
 * at 0, PLAY MODE at 0 ...). So, with FUNC held, a fresh knob turn and a track on one of
 * our machines, each control is one of:
 *   KEEP    stock's jump is right for it: the sample machines' TUNE and PERC's first
 *           control (record 238: by octaves), PERC's TYPE;
 *   CHOICE  a control of choices (waves, modes, voice types, SEG, BARS, PCH): the next
 *           choice the way the knob turned, one a click;
 *   NONE    anything else: (v0.32..v0.639) it did not move, as a stock control with no jump;
 *           v0.640: the next quarter of its range (QUARTER, below).
 * The knob comes from the UI item (rec.c smp_ui_pop: smp_knob_d, smp_knob_at). */
extern int smp_func_held;
extern int smp_knob_d;
extern u32 smp_knob_at;
/* v0.640 (owner, 2026-11-24: "holding func and turning an encoder should snap to 25, 50, 75, 100. Kind
 * of just how it does it for everything else"): what was NONE (it did not move) goes to the next
 * quarter of the control's range the way the knob turned (QUARTER); a control of two to nine values to
 * its next value. And on an effect's FLTR pages (the track's filter one of ours) every control does,
 * stock's jumps or not; FUNC + A there, which stock turns into the envelope's DELAY (record 44, unused
 * by the effects: the owner's "unused value"), turns A itself (DEL_TO_A) */
enum { F_OFF, F_KEEP, F_CHOICE, F_NONE, F_TUNE, F_QUARTER, F_DEL_TO_A, F_DTIM, F_OCT };
#define OWN_REC_FIRST 238u                      /* our records (dnfw.perc / dnfw.sampler machines) */
#define OWN_REC_LAST 260u
#define SOUND_FILTER 0xDF                       /* the sound's filter type byte (page.c mfx_active) */
#define MFX_EDEL 44u                            /* the envelope's delay: FUNC + A's on stock's page 1 */
#define MFX_A 45u                               /* A on the effects' page 1 */
#define REC(id) ((const int *)(0x401F7F94u + 60u * (id)))

static int mfx_of(const u8 *s)
{
    for (int k = 0; k < MFX_SETS; k++)
        if ((signed char)s[SOUND_FILTER] == mfx_filters[k])
            return k;
    return -1;
}

static int mfx_rec(u32 id)
{
    for (int k = 0; k < MFX_NAMED; k++)
        if (mfx_named_ids[k] == id)
            return 1;
    return 0;
}

/* VALUE (coarse << 8 | fine, as stored) to the next quarter of record ID's range DIR's way (a short
 * range: its next value) */
static int quarter(int value, u32 id, int dir)
{
    int lo = REC(id)[2] >> 8, hi = REC(id)[3] >> 8, v = value;
    if (hi <= lo)
        return value;
    if (hi - lo <= 8) {
        int c = (v >> 8) + dir;
        c = c < lo ? lo : c > hi ? hi : c;
        return c << 8;
    }
    int to = dir > 0 ? hi << 8 : lo << 8;
    for (int k = 0; k <= 4; k++) {
        int m = (lo + ((hi - lo) * k + 2) / 4) << 8;
        if (dir > 0 && m > v) { to = m; break; }
        if (dir < 0 && m < v) to = m;
    }
    return to;
}

/* v0.642 (owner, 2026-11-25: "Holding FUNC, it should snap in relation to the length of the encoder.
 * Right now ... it snaps way too quickly"): v0.640 jumped a whole quarter each detent. Now the knob
 * keeps its own travel and the value shows it in quarters: a FUNC turn tracks where the knob would be
 * without FUNC (RAW = the value the turn started from + every detent since, as the knob reports them,
 * its acceleration with them) and the value is the last quarter RAW has reached the way it turns, never
 * moving against the turn. A quarter is about a quarter of the knob's full travel (32 detents on 0..127).
 * A new turn (another control, the other way, a pause of 2 s, or a value that changed under it)
 * starts from where the value is. Short ranges (nine values or fewer) keep one value a click */
static int fq_acc __attribute__((section(".data"))) = 0;
static int fq_anchor __attribute__((section(".data"))) = 0;
static int fq_last __attribute__((section(".data"))) = -1;
static u32 fq_rec __attribute__((section(".data"))) = 0xFFFFFFFFu;
static u8 *fq_snd __attribute__((section(".data"))) = 0;
static u32 fq_when __attribute__((section(".data"))) = 0;

static int qpoint(int lo, int hi, int k)
{
    return lo + ((hi - lo) * k + 2) / 4;
}

/* 0.648-t3: the gesture's bookkeeping, shared by travel() and dtim_func(): a new one (another control,
 * the other way, a pause of 2 s, or a value that changed under it) starts its sum over (1 is returned:
 * the caller anchors it); the turn D added to the sum */
static int fq_gesture(u8 *s, int old0, u32 id, int d)
{
    u32 now = *(volatile u32 *)0x4058E8D4u;
    int fresh = fq_rec != id || fq_snd != s || now - fq_when > 3000u || fq_last != old0
        || (fq_acc != 0 && (fq_acc > 0) != (d > 0));
    if (fresh)
        fq_acc = 0;
    fq_rec = id;
    fq_snd = s;
    fq_when = now;
    fq_acc += d;
    return fresh;
}

static int travel(u8 *s, int old0, u32 id, int d)
{
    int lo = REC(id)[2] >> 8, hi = REC(id)[3] >> 8, c = old0 >> 8;
    if (hi <= lo || d == 0)
        return old0;
    if (hi - lo <= 8)
        return quarter(old0, id, d > 0 ? 1 : -1);
    if (fq_gesture(s, old0, id, d))
        fq_anchor = c;
    int raw = fq_anchor + fq_acc;
    raw = raw < lo ? lo : raw > hi ? hi : raw;
    int v = c;
    for (int k = 0; k <= 4; k++) {
        int m = qpoint(lo, hi, k);
        if (d > 0 && m <= raw && m > v)
            v = m;
        if (d < 0 && m >= raw && m < c && (v == c || m < v))
            v = m;
    }
    if (v == c) {
        fq_last = old0;                         /* not there yet: as it is (fine kept) */
        return old0;
    }
    fq_last = v << 8;
    return v << 8;
}

/* 0.648-t3 (owner's v0.642 rule, "Holding FUNC, it should snap in relation to the length of the
 * encoder", applied to FR-03's divisions): FUNC + DTIM moves a note division every DTIM_FUNC_DETENTS
 * detents of the knob's travel (the first after half that), not one a detent. The gesture is
 * travel()'s (another record or sound, the other way, a 3000-tick pause or a value changed
 * underneath starts a new one, anchored at the value's division), and each knob event moves it once:
 * a second setter write for the same event (smp_knob_seq, rec.c) passes the value through. */
extern u32 smp_knob_seq;
static u32 fq_seq __attribute__((section(".data"))) = 0xFFFFFFFFu;

static __attribute__((noinline)) int dtim_func(u8 *s, u32 id, int old0)
{
    if (smp_knob_seq == fq_seq)
        return old0;
    fq_seq = smp_knob_seq;
    if (fq_gesture(s, old0, id, smp_knob_d))
        fq_anchor = mfx_dtim_func_anchor(old0, smp_knob_d);
    fq_last = mfx_dtim_func_step(fq_anchor, fq_acc, old0);
    return fq_last;
}

static int func_kind(u8 *s, int slot, u32 id)
{
    if (!smp_func_held || !smp_knob_d || *(volatile u32 *)0x4058E8D4u - smp_knob_at > KNOB_FRESH)
        return F_OFF;
    int ty = (signed char)s[SOUND_TYPE];
    int fx = mfx_of(s);
    if (fx >= 0 && mfx_rec(id)) {               /* v0.640: an effect's FLTR pages */
        extern int mfx_page_shown;
        if (id == MFX_EDEL && !mfx_page_shown)
            return F_DEL_TO_A;
        if (((mfx_filters[fx] == 13 || mfx_filters[fx] == 14) && id == MFX_EDEL)
            || (mfx_filters[fx] == 12 && id == MFX_A))
            return F_DTIM;                    /* FR-03: note lengths, not quarters of 127 */
        return F_QUARTER;
    }
    /* v0.33: only our machines' own controls, records 238..260 (PERC's, the Monomachine's
     * and the sample machines' pages); LFO, filter, amp and FX keep stock's FUNC jumps (the
     * owner and a tester: LFO DEPTH and SPEED snapped to nothing on our tracks in v0.32) */
    const wr_mach_t *M = wr_mach_type(ty);
    if (M) {                                    /* v0.45, ep/va: the VA's 40 (some on FM Tone's records): */
        int j = fsc_j(M, slot);                 /* a choice steps, a tune goes by octaves, a knob by quarters */
        if (j < 0 || M->rid[j] != id)
            return F_OFF;
        return M->choices[j] ? F_CHOICE : M->bipolar[j] && M->top[j] < 127 ? F_OCT : F_NONE;
    }
    if (id < OWN_REC_FIRST || id > OWN_REC_LAST)
        return F_OFF;
    if (ty == 5)                                /* PERC */
        return slot == PERC_PTCH_SLOT || slot == PERC_TYPE_SLOT ? F_KEEP : F_NONE;
    int mi = mnm_index(ty - 4);
    if (mi >= 0) {
        for (int j = 0; j < 8; j++)
            if (mnm_slot[j] == slot) {
                if (j == MNM_TUNE_J && mnm_labels[mi][j][0] == 'T' && mnm_labels[mi][j][1] == 'U')
                    return F_TUNE;              /* v0.47: by semitones (the owner) */
                return mnm_choices[mi][j] && !mnm_cont(mnm_choices[mi][j]) ? F_CHOICE : F_NONE;
            }
        return F_NONE;
    }
    int type = SMP_IDX(ty - 4);                 /* the sample row */
    if (type < 0)
        return F_OFF;                           /* a stock machine: stock's */
    if (slot == SMP_TUNE_SLOT)
        return F_KEEP;
    for (int k = 0; k < SMP_NQ; k++)
        if (smp_q[k].slot == slot && (smp_q[k].types & (1 << type)))
            return F_CHOICE;
    for (int k = 0; k < SMP_NQS; k++)
        if (smp_qs[k].slot == slot && (smp_qs[k].types & (1 << type)))
            return F_CHOICE;
    return F_NONE;
}

/* from the setter's write (hooks.S, smp_quant_hook): S = the sound, SLOT, VALUE the
 * value about to be written (coarse << 8 | fine), ID its record -> the value to write */
int smp_quant(u8 *s, int slot, int value, u32 id)
{
    int fk = func_kind(s, slot, id);
    int old0 = *(volatile u16 *)(s + SOUND_VALUES + 2 * slot);
    if (fk == F_DTIM)                           /* 0.648-t3: a division per DTIM_FUNC_DETENTS detents */
        return dtim_func(s, id, old0);
    if (!smp_func_held && (id == MFX_EDEL || id == MFX_A)) {
        extern int mfx_page_shown;
        extern int sl_live_a_delta(const u8 *);
        int filter = (signed char)s[SOUND_FILTER];
        if ((id == MFX_EDEL && mfx_page_shown && (filter == 13 || filter == 14))
            || (id == MFX_A && !mfx_page_shown && filter == 12)) {
            int delta = sl_live_a_delta(s);
            if (delta)
                return mfx_dtim_turn(old0, delta);
        }
    }
    if (fk == F_NONE || fk == F_QUARTER)
        return travel(s, old0, id, smp_knob_d);
    if (fk == F_DEL_TO_A) {                     /* A takes the turn; the delay stays as it was */
        volatile u16 *a = (volatile u16 *)(s + SOUND_VALUES + 2 * REC(MFX_A)[1]);
        *a = (u16)((signed char)s[SOUND_FILTER] == 12
            ? dtim_func(s, MFX_A, *a)            /* legacy MNM DLY's page-one DTIM */
            : travel(s, *a, MFX_A, smp_knob_d));
        return old0;
    }
    if (fk == F_OCT) {                          /* RIFT v0.3: a tune by octaves, kept in the machine's range */
        const wr_mach_t *M = wr_mach_type((signed char)s[SOUND_TYPE]);
        return fsc_quant(M, slot, old0, old0 + (smp_knob_d > 0 ? 12 << 8 : -(12 << 8)));
    }
    if (fk == F_TUNE)
        return mnm_tune_step(old0, smp_knob_d > 0 ? 1 : -1);
    if (fk == F_CHOICE) {                       /* one choice a click, the knob's way: a */
        fq_click = smp_knob_d > 0 ? 1 : -1;     /* detent's worth past the old value, */
        int oc0 = old0 >> 8;                    /* each table's own step below */
        if ((oc0 == 0 && fq_click < 0) || (oc0 == 255 && fq_click > 0)) {
            fq_click = 0;
            return old0;                        /* at the end already */
        }
        value = (oc0 + fq_click) << 8;
    } else
        fq_click = 0;
    if (wr_mach_type((signed char)s[SOUND_TYPE]))           /* v0.45: FASCIA; ep/va: the VA synth */
        return fsc_quant(wr_mach_type((signed char)s[SOUND_TYPE]), slot, *(volatile u16 *)(s + SOUND_VALUES + 2 * slot), value);
    int mi = mnm_index((signed char)s[SOUND_TYPE] - 4);     /* v0.27: is_wr's kind */
    if (mi >= 0)
        return mnm_quant(mi, slot, *(volatile u16 *)(s + SOUND_VALUES + 2 * slot), value);
    int type = SMP_IDX((signed char)s[SOUND_TYPE] - 4);
    if (type < 0)
        return value;
    if (slot == SMP_SAMP_SLOT) {                /* v0.27: SAMP turned by hand (smp_page.c's list) */
        extern u32 smp_samp_turned;
        smp_samp_turned = *(volatile u32 *)0x4058E8D4u;
    }
    int old = *(volatile u16 *)(s + SOUND_VALUES + 2 * slot);
    int oc = old >> 8, nc = (value >> 8) & 0xFF, d = nc - oc;
    for (int k = 0; k < SMP_NQ; k++) {
        const struct smp_q *q = &smp_q[k];
        if (q->slot != slot || !(q->types & (1 << type)))
            continue;
        if (nc == oc)
            return value;                       /* a fine move: as it is */
        int zo = zone_of(q, oc), z = zone_of(q, nc);
        if (d >= -8 && d <= 8) {
            /* a few detents a choice: v0.25, WERP's SEG three (owner: one detent each made
             * the middle choice easy to skip, and left the knob most of its turn with
             * nothing to do); v0.26, PLAY, MODE, BARS and GRID four (owner: their choices
             * sat in a sliver of the turn). A pause or a turn back starts the count again */
            static int q_acc __attribute__((section(".data"))) = 0;
            static u32 q_at __attribute__((section(".data"))) = 0;
            static int q_slot __attribute__((section(".data"))) = -1;
            int need = fq_click ? 1 : slot == SMP_SEG_SLOT ? SEG_DETENTS
                     : id == SMP_PLAY_REC ? PLAY_DETENTS : CHOICE_DETENTS;
            u32 now = *(volatile u32 *)0x4058E8D4u;
            int dir = d > 0 ? 1 : -1;
            if (now - q_at > 3000u || (q_acc > 0) != (dir > 0) || q_slot != slot)   /* 2 s */
                q_acc = 0;
            q_at = now;
            q_slot = slot;
            q_acc += dir;
            if (q_acc > -need && q_acc < need)
                return old;                     /* not yet: the choice stays */
            q_acc = 0;
        }
        if (d >= -8 && d <= 8) {                /* a detent (or a pushed one): the next choice */
            z = zo + (d > 0 ? 1 : -1);
            if (z < 0) z = 0;
            if (z > q->n - 1) z = q->n - 1;
        }
        return q->rep[z] << 8;
    }
    for (int k = 0; k < SMP_NQS; k++) {
        const struct smp_qs *q = &smp_qs[k];
        if (q->slot != slot || !(q->types & (1 << type)))
            continue;
        if (nc == oc)
            return value;
        if (id == SMP_SLICE_ID) {
            int choice = smp_slice_number(nc);
            if (d >= -8 && d <= 8)
                choice = smp_slice_number(oc) + (d > 0 ? 1 : -1);
            return smp_slice_raw(choice < 0 ? 0 : choice) << 8;
        }
        int c = nc;
        if (d >= -8 && d <= 8)
            c = oc + (d > 0 ? q->step : -q->step);
        c = q->lo + (c - q->lo) / q->step * q->step;
        if (c < q->lo) c = q->lo;
        if (c > q->hi) c = q->hi - (q->hi - q->lo) % q->step;
        return c << 8;
    }
    return value;
}

/* -- the header's text -------------------------------------------------------------------- */

static void put(char *buf, const char *s, int max)
{
    int k = 0;
    while (k < max && s[k]) {
        buf[k] = s[k];
        k++;
    }
    buf[k] = 0;
}

static void put_num(char *buf, int v)
{
    char t[8];
    int n = 0, neg = v < 0;
    if (neg) v = -v;
    do {
        t[n++] = '0' + v % 10;
        v /= 10;
    } while (v && n < 6);
    int k = 0;
    if (neg) buf[k++] = '-';
    while (n)
        buf[k++] = t[--n];
    buf[k] = 0;
}

static int coarse(int v, u32 id)
{
    return ((v >> 8) & 0xFF) - RECORD_LO(id);
}

static int steps_at(int v, const unsigned char *steps)
{
    int k = 0;
    while (k < 7 && v >= steps[k])
        k++;
    return k;
}

static void f_play(int v, char *buf)
{
    static const char *n[4] = {"REV", "REV LOOP", "FWD LOOP", "FWD"};
    int c = coarse(v, SMP_PLAY_REC) >> 5;
    put(buf, n[c > 3 ? 3 : c], 9);
}

static void f_mode(int v, char *buf)
{
    static const char *n[4] = {"REV", "REV LOOP", "FWD LOOP", "FWD"};
    int c = coarse(v, SMP_MODE_REC) >> 5;
    put(buf, n[c > 3 ? 3 : c], 9);
}

static void f_bars(int v, char *buf)
{
    put(buf, smp_bars[steps_at(coarse(v, SMP_BARS_REC), smp_bars_steps)], 4);
}

static void f_seg(int v, char *buf)
{
    int n = 32 >> steps_at(coarse(v, SMP_SEG_REC), smp_seg_steps);   /* v0.18: 1/32, 1/16, 1/8 (the DT2's) */
    if (n == 1) {
        put(buf, "1", 2);
        return;
    }
    buf[0] = '1';
    buf[1] = '/';
    put_num(buf + 2, n);
}

static void f_grid(int v, char *buf)
{
    int g = coarse(v, SMP_GRID_REC) / 24;
    put_num(buf, smp_grids[g > 4 ? 4 : g]);
}

static void f_samp(int v, char *buf)
{
    int s = coarse(v, SMP_SAMP_REC);
    if (s <= 0) {
        put(buf, "OFF", 4);
        return;
    }
    int n = smp_count();
    if (n >= 0 && s <= n) {                     /* your samples: their names */
        const char *nm = smp_name(s - 1);
        if (nm[0]) {
            put(buf, nm, 7);
            return;
        }
    }
    put_num(buf, s);                            /* nothing there (v0.20: no test sounds) */
}

static void f_slce(int v, char *buf)            /* GRID and SLICE: NOTE, then 1..64 */
{
    int s = smp_slice_number(coarse(v, SMP_SLICE_ID));
    if (s <= 0)
        put(buf, "NOTE", 4);
    else
        put_num(buf, s);
}

static void f_slen(int v, char *buf)            /* GRID's LEN: how many slices, 1..64 */
{
    put_num(buf, (coarse(v, SMP_SLEN_ID) >> 1) + 1);
}

/* v0.47: the Monomachine's TUNE as a signed knob, -64..+63 (0 in tune, 32 a semitone),
 * not stock's percentage of the record it sits on */
static void f_mtune(int v, char *buf)
{
    int k = mnm_kn(MNM_TUNE_J, (v >> 8) & 0xFF) - 64;
    if (k > 0) {
        buf[0] = '+';
        put_num(buf + 1, k);
    } else
        put_num(buf, k);
}

/* v0.45: the values in the header (and the page's with SYN held) of a machine with a wr_mach_t
 * (ep/va: the VA synth): a knob 0..127, a bipolar one -64..+63 (a tune its semitones), a choice its
 * option's name. One formatter a control: the stock formatter is handed the value only. */
static void fsc_text(const wr_mach_t *M, int j, int v, char *buf)
{
    int n = M->choices[j], k = fsc_kn(M, j, (v >> 8) & 0xFF);
    if (n) {
        int o = (k * n) >> 7;
        put(buf, M->choice_name[M->choice_at[j] + (o > n - 1 ? n - 1 : o)], 7);
    } else if (M->bipolar[j]) {
        if (M->top[j] < 127) {                  /* a tune: the value itself, 0 at 64 */
            int lo = M->lo[j], hi = lo + M->top[j];
            k = (v >> 8) & 0xFF;
            k = k < lo ? lo : k > hi ? hi : k;
        }
        if (k == 64)
            put(buf, "0", 2);
        else {
            buf[0] = k > 64 ? '+' : '-';
            put_num(buf + 1, k > 64 ? k - 64 : 64 - k);
        }
    } else
        put_num(buf, k);
}
#define VA_F(j) static void va_f##j(int v, char *b) { fsc_text(&wr_mach_va, j, v, b); }
VA_F(0) VA_F(1) VA_F(2) VA_F(3) VA_F(4) VA_F(5) VA_F(6) VA_F(7)
VA_F(8) VA_F(9) VA_F(10) VA_F(11) VA_F(12) VA_F(13) VA_F(14) VA_F(15)
VA_F(16) VA_F(17) VA_F(18) VA_F(19) VA_F(20) VA_F(21) VA_F(22) VA_F(23)
VA_F(24) VA_F(25) VA_F(26) VA_F(27) VA_F(28) VA_F(29) VA_F(30) VA_F(31)
VA_F(32) VA_F(33) VA_F(34) VA_F(35) VA_F(36) VA_F(37) VA_F(38) VA_F(39)
static void (*const va_fns[])(int, char *) = {
va_f0, va_f1, va_f2, va_f3, va_f4, va_f5, va_f6, va_f7,
va_f8, va_f9, va_f10, va_f11, va_f12, va_f13, va_f14, va_f15,
va_f16, va_f17, va_f18, va_f19, va_f20, va_f21, va_f22, va_f23,
va_f24, va_f25, va_f26, va_f27, va_f28, va_f29, va_f30, va_f31,
va_f32, va_f33, va_f34, va_f35, va_f36, va_f37, va_f38, va_f39,
};
_Static_assert(sizeof va_fns / sizeof va_fns[0] == VA_N, "one formatter a VA control");
static void *va_stock_fmt[VA_N] __attribute__((section(".data")));

/* the records whose text is ours on a sample machine's track; 239, SLCE's and LEN's
 * records only on GRID's (ONESHOT's STRT, LOOP and CFAD are the same records) */
static const u16 fmt_ids[] = {SMP_PLAY_REC, SMP_MODE_REC, SMP_BARS_REC, SMP_SEG_REC, SMP_GRID_REC,
                              SMP_SAMP_REC, SMP_SLICE_ID, SMP_SLEN_ID, MNM_TUNE_REC};
static void (*const fmt_fns[])(int, char *) = {f_play, f_mode, f_bars, f_seg, f_grid, f_samp,
                                               f_slce, f_slen, f_mtune};   /* (v0.22: the recorder's are a screen's now) */
#define NFMT (int)(sizeof fmt_ids / sizeof fmt_ids[0])
static void *stock_fmt[NFMT] __attribute__((section(".data")));
static int fmt_saved __attribute__((section(".data"))) = 0;

void smp_fine(int kind);

/* from wr_names, when the active track's machine changes: KIND as is_wr answers it
 * (SMP_KIND0.. for the sample machines) */
void smp_formats(int kind)
{
    if (!fmt_saved) {
        for (int k = 0; k < NFMT; k++)
            stock_fmt[k] = RECORD_FMT(fmt_ids[k]);
        for (int j = 0; j < VA_N; j++)         /* v0.45: the VA's, before anything is swapped */
            va_stock_fmt[j] = RECORD_FMT(va_rid[j]);
        fmt_saved = 1;
    }
    for (int j = 0; j < VA_N; j++)             /* v0.45: stock's back first (the sample */
        RECORD_FMT(va_rid[j]) = va_stock_fmt[j];   /* machines' share five of the records) */
    int smp = SMP_IDX(kind) >= 0;   /* (v0.26: 10.. the Monomachine's) */
    for (int k = 0; k < NFMT; k++) {
        void *f = stock_fmt[k];
        if (fmt_ids[k] == MNM_TUNE_REC) {       /* v0.47: on a Monomachine machine's track only */
            RECORD_FMT(fmt_ids[k]) = mnm_index(kind) >= 0 ? (void *)fmt_fns[k] : f;
            continue;
        }
        int grid_only = fmt_ids[k] == SMP_GRID_REC;
        int slices = fmt_ids[k] == SMP_SLICE_ID || fmt_ids[k] == SMP_SLEN_ID;  /* GRID's, SLICE's */
        if (smp && (!grid_only || kind == SMP_GRID_KIND)
            && (!slices || kind == SMP_GRID_KIND || kind == SMP_SLICE_KIND)
            && (fmt_ids[k] != SMP_MODE_REC || kind == SMP_WERP_KIND))
            f = (void *)fmt_fns[k];
        RECORD_FMT(fmt_ids[k]) = f;
    }
    smp_fine(kind);
    if (kind == VA_KIND)                       /* v0.45: the VA's, last */
        for (int j = 0; j < VA_N; j++)
            RECORD_FMT(va_rid[j]) = (void *)va_fns[j];
}

/* v0.48 (impbox, the owner: "exact dt2"): STRT, LEN and LOOP as the DT2's own controls.
 * Its 1.17 OS gives them fine-resolution records (range 0x7800 = 120.00, LEN's default
 * 120.00, the fine flag set), so the knob moves in 1/256 and the screen shows 0.00..120.00.
 * The DN2's own fine controls (FREQ, record 36) are the reference: while the active track is
 * ONESHOT (all three), STRETCH or REPITCH (STRT and LEN), records 239/258/257 get
 * that range, default and flag, FREQ's value type (the 4 words at +4 of its runtime entry,
 * which the knob step 0x4011336e reads: 1/256 a count, push for whole steps) and FREQ's
 * two-decimal formatter (0x400e2ef6, generic); otherwise the stock words go back, so
 * WaveTone, GRID and SLICE see exactly what they had. To pull this out: drop the call above
 * (the records are never touched) and ctl_pos in dnfw.sampler.program (back to ctl). */
#define POS_RANGE 0x7800
#define FINE_REF 36u                            /* FREQ: stock's fine unipolar control */
#define REC_W(id) ((int *)(0x401F7F94u + 60u * (id)))
#define ENTRY_TYPE(id) ((u32 *)(0x4243325Cu + 68u * (id) + 4u))   /* the value type, 4 words */
static const u16 pos_ids[3] = {SMP_STRT_ID, SMP_LEN_ID, SMP_LOOP_ID};
static int pos_rec[3][3] __attribute__((section(".data")));   /* stock range, default, flag */
static u32 pos_type[3][4] __attribute__((section(".data")));
static void *pos_fmt[3] __attribute__((section(".data")));
static int pos_saved __attribute__((section(".data"))) = 0;
int smp_fine_on __attribute__((section(".data"))) = 0;   /* which of the three are fine now (bits) */

int smp_fine_mask(int kind)
{
    if (kind == SMP_KIND0)
        return 7;                               /* ONESHOT: STRT, LEN, LOOP */
    if (kind == SMP_STRETCH_KIND || kind == SMP_REPITCH_KIND)
        return 3;                               /* STRT, LEN */
    return 0;
}

void smp_fine(int kind)
{
    if (!pos_saved) {
        for (int k = 0; k < 3; k++) {
            int *r = REC_W(pos_ids[k]);
            pos_rec[k][0] = r[3];
            pos_rec[k][1] = r[4];
            pos_rec[k][2] = r[5];
            for (int j = 0; j < 4; j++)
                pos_type[k][j] = ENTRY_TYPE(pos_ids[k])[j];
            pos_fmt[k] = RECORD_FMT(pos_ids[k]);
        }
        pos_saved = 1;
    }
    int mask = smp_fine_mask(kind);
    for (int k = 0; k < 3; k++) {
        u32 id = pos_ids[k];
        int *r = REC_W(id);
        if (mask & (1 << k)) {
            r[3] = POS_RANGE;
            r[4] = id == SMP_LEN_ID ? POS_RANGE : 0;
            r[5] = REC_W(FINE_REF)[5];
            for (int j = 0; j < 4; j++)
                ENTRY_TYPE(id)[j] = ENTRY_TYPE(FINE_REF)[j];
            RECORD_FMT(id) = RECORD_FMT(FINE_REF);
        } else if (smp_fine_on & (1 << k)) {
            r[3] = pos_rec[k][0];
            r[4] = pos_rec[k][1];
            r[5] = pos_rec[k][2];
            for (int j = 0; j < 4; j++)
                ENTRY_TYPE(id)[j] = pos_type[k][j];
            if (RECORD_FMT(id) == RECORD_FMT(FINE_REF))
                RECORD_FMT(id) = pos_fmt[k];    /* (smp_formats has set GRID's/SLICE's own) */
        }
    }
    smp_fine_on = mask;
}

/* Set the two Flt+Dly v2 controls to stock SUS's integer input form while
 * they belong to this page. Keep each record ID, slot and minimum so locks
 * and the sound table address the original words. Restore on selection. */
void mfx_color_controls(int filter)
{
    static const u16 ids[2] = {50, 60};
    static int saved __attribute__((section(".data"))) = 0;
    static int active __attribute__((section(".data"))) = 0;
    static int desc[2][3] __attribute__((section(".data")));
    static u32 types[2][4] __attribute__((section(".data")));
    static void *formats[2] __attribute__((section(".data")));
    static void *send_fmt __attribute__((section(".data")));
    int on = filter == 14;
    if (!saved) {
        for (int k = 0; k < 2; k++) {
            for (int j = 0; j < 3; j++)
                desc[k][j] = REC_W(ids[k])[3 + j];
            for (int j = 0; j < 4; j++)
                types[k][j] = ENTRY_TYPE(ids[k])[j];
            formats[k] = RECORD_FMT(ids[k]);
        }
        send_fmt = RECORD_FMT(53);
        saved = 1;
    }
    if (on == active)
        return;
    for (int k = 0; k < 2; k++) {
        u32 id = ids[k];
        REC_W(id)[3] = on ? (id == 60 ? 0xfe00 : 0x7f00) : desc[k][0];
        REC_W(id)[4] = on ? (id == 60 ? 0x7f00 : 0) : desc[k][1];
        REC_W(id)[5] = on ? REC_W(47)[5] : desc[k][2];
        for (int j = 0; j < 4; j++)
            ENTRY_TYPE(id)[j] = on ? ENTRY_TYPE(47)[j] : types[k][j];
        RECORD_FMT(id) = on ? (id == 60 ? (void *)mfx_dcut_text : (void *)0x400e2eccu) : formats[k];
    }
    RECORD_FMT(53) = on ? (void *)mfx_dsnd_text : send_fmt;
    active = on;
}

/* FR-03: show the musical length at a snap point, the exact fine value elsewhere. */
static void mfx_dtim_format(int value, char *buf)
{
    const char *note = mfx_dtim_note(value);
    if (note)
        put(buf, note, 6);
    else
        ((void (*)(int, char *))0x400E2EF6u)(value, buf); /* stock FREQ, two decimals */
}

/* BUG-05: DTIM's record must accept the same 8.8 precision which the DSP now
 * keeps. Only the active MnM delay's control borrows stock FREQ's fine type;
 * saved flags, formatter and runtime type return on every filter/track change.
 * Range, slot, default, lock ID and serialization are never changed. */
void mfx_dtim_fine(int filter)
{
    static const u16 ids[2] = {44, 45};         /* F+D page 2; legacy DLY page 1 */
    static int saved __attribute__((section(".data"))) = 0;
    static int on __attribute__((section(".data"))) = -1;
    static int flags[2] __attribute__((section(".data")));
    static u32 types[2][4] __attribute__((section(".data")));
    static void *formats[2] __attribute__((section(".data")));
    if (!saved) {
        for (int k = 0; k < 2; k++) {
            flags[k] = REC_W(ids[k])[5];
            formats[k] = RECORD_FMT(ids[k]);
            for (int j = 0; j < 4; j++)
                types[k][j] = ENTRY_TYPE(ids[k])[j];
        }
        saved = 1;
    }
    int next = (filter == 13 || filter == 14) ? 0 : filter == 12 ? 1 : -1;
    if (on == next)
        return;
    for (int k = 0; k < 2; k++) {
        int fine = k == next;
        REC_W(ids[k])[5] = fine ? REC_W(FINE_REF)[5] : flags[k];
        RECORD_FMT(ids[k]) = fine ? (void *)mfx_dtim_format : formats[k];
        for (int j = 0; j < 4; j++)
            ENTRY_TYPE(ids[k])[j] = fine ? ENTRY_TYPE(FINE_REF)[j] : types[k][j];
    }
    on = next;
}
