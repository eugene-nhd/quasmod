/* VA4's own pages on the FLTR, AMP and LFO keys (owner's design 2026-12-20; the table: dnfw.va4.layout PAGES, as
 * wr_gen.h's VA4_PG lines). Every A4 setting on a knob of its own, named; no FUNC + turn. (2026-12-21: AMP's first page
 * is ours too, so no stock knob shows a word VA4 borrows. 2026-12-24: the FX page is stock's again, layout 2.)
 *
 * Stock's page keys each show a view (FLTR, AMP, LFO: the main view's +0x114, +0x11c, +0x12c) whose pages are a list of
 * page ids (the view's std::vector<int> at +0x7c, its current page's index at +0x90); a page id is a 44-byte
 * descriptor (0x400c2474: title, subtitle, the 8 knobs' records, the tag). While the active track is VA4 (va4_poll,
 * every UI loop) each of the three views gets VA4's list instead (ids 37.. are ours: the accessor's hook answers them
 * from va4_desc), and stock's back on any other track. Our pages are drawn here (the views' draw method, patched in
 * their class: ours for an id of ours, stock's otherwise); AMP's own page-id and column methods answer ours too.
 *
 * A knob on a page of ours: a whole record (a VA control, filter 2, the FLTR envelope, a VA4 setting in its word's
 * high byte) is turned by stock, as any page's (fmt.c's quantisers keep a VA4 word's hidden byte). A hidden byte (its
 * record's low byte: a shape, a length, ENVF's destinations, ENV2's DST B) has record 0 in the descriptor, so stock
 * never turns it: va4_knob (rec.c smp_ui_pop) does, one value a click for a shape or a destination, and with a trig
 * held it p-locks that step's word (the other byte as the step has it). With a trig held, a knob on a word holding
 * two values (either byte) is ours too, so stock's lock never rewrites the other byte. */
#define VA4_PAGES_TABLES
#include "wr_gen.h"

typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

#define D __attribute__((section(".data")))
#define UI_TRACK (*(volatile u8 *)0x42431A6Cu)
#define KIT (*(volatile u32 *)0x800052A0u)
#define SOUND(t) ((u8 *)(KIT + 52u + 1163u * (u32)(t)))
#define SOUND_TYPE 0xDE
#define SOUND_VALUES 0x14
#define MAIN_VIEW (*(volatile u32 *)0x44647980u)
#define V_BEGIN 0x7C
#define V_END 0x80
#define V_CAP 0x84
#define V_INDEX 0x90
#define HEAP_NEW ((u32 (*)(u32))0x40120264u)
#define HEAP_FREE ((void (*)(void *))0x40120270u)
#define UI_OWNER ((u32 (*)(void))0x4018A97Au)
#define PARAM_SET ((u32 (*)(u32, u32, u32))0x40041A40u)
#define SET_VALUE ((u32 (*)(u32, u32, u32, u32, u32, u32, u32))0x40037326u)
#define GET_VALUE ((int (*)(void *, u32, u8 *))0x4006538Eu)
#define RECORD_FMT(id) (*(void **)(0x401F7F94u + 60u * (id) + 0x34u))
#define PAGE_DOTS ((void (*)(void *, void *, int, int, int))0x4006598Au)
#define DESC_STOCK ((u32 (*)(u32))0x400C2474u)   /* (hooked: ids of ours answered first) */
/* the views' stock methods our class entries pass the rest to (1.11) */
#define FLTR_DRAW 0x4006EF2Au
#define AMP_DRAW 0x4006DFB6u
#define LFO_DRAW 0x4010E0B4u
#define LFO_COLUMN 0x4010DAFCu
#define BASE_COLUMN 0x40063F24u

extern int smp_overlay_dirty;
extern void va4_show(int kind, int v, char *b);
extern int va4_step(int kind, int v, int dir);
extern int smp_question_up(void), smp_picker_trig_down(void);
extern int sl_held_words(u32 track, u32 rid, u32 base, int lo, int kind, int delta);
extern void smp_va4_cell(void *c, int i, int v, int top, const char *text, const char *label, const char *value,
                         int lockd);
extern int smp_va4_value(void *view, u32 id, int *top);
extern void fsc_cell(void *view, void *c, int i, int j, const char *label);
extern void *wr_screen_obj;

u32 va4_pg_on D = 0;                            /* VA4's lists are on the views (the emulator checks) */
u32 va4_pg_turns D = 0;                         /* hidden bytes turned / locked here (the emulator checks) */
u32 va4_pg_locks D = 0;
/* t46 (Eugene: "the default behaviour of all encoders is the white overlay at the very top"; t45's own box under the
 * title bar is gone): a knob va4_knob turns shows its name and value in stock's own title overlay, as stock's knob path
 * does for its knobs: the grid view's overlay model (the view's +108; the title bar draws it, 0x400f854a) set by
 * printf through 0x400562e6(model, "%s=%s", long name, value text) (stock's call: 0x4006782a), which also starts its
 * timer (0x40056266: 120 frames, 30 in one UI state). */
#define V_TITLE 108                             /* a grid view's title overlay model */
#define TITLE_SHOW ((void (*)(u32, const char *, ...))0x400562E6u)
u32 va4_titles D = 0;                           /* overlays shown (the emulator checks) */
/* Not with a trig held (a p-lock): set then (in the knob's event or in the next UI loop alike), stock took one more
 * page-key release later (the emulator: holding [TRIG 1] next moved FLTR's page on by one). A lock's turn shows the
 * cell's value in the cell only, as t45 */

static int ram_ok(u32 a)
{
    return a >= 0x40000000u && a < 0x48000000u && !(a & 3);
}

static int va4_track(void)
{
    u32 t = UI_TRACK;
    return t < 16 && KIT && (signed char)SOUND(t)[SOUND_TYPE] == VA4_TYPE;
}

/* the page id VIEW shows, or -1 */
static int view_id(u32 view)
{
    if (!ram_ok(view))
        return -1;
    int *b = *(int **)(view + V_BEGIN), *e = *(int **)(view + V_END);
    int i = *(int *)(view + V_INDEX);
    if (!ram_ok((u32)b) || i < 0 || b + i >= e)
        return -1;
    return b[i];
}

static int ours(int id)
{
    return id >= VA4_PG_FIRST && id < VA4_PG_FIRST + VA4_PG_N;
}

/* ---- the page lists ------------------------------------------------------------------------------------------- */
static u32 saved_view[VA4_KEYS] D;
static u32 saved_vec[VA4_KEYS][3] D;
static int *mine[VA4_KEYS] D;

static int vec_is(u32 view, const int *ids, int n)
{
    int *b = *(int **)(view + V_BEGIN), *e = *(int **)(view + V_END);
    if (!ram_ok((u32)b) || e - b != n)
        return 0;
    for (int i = 0; i < n; i++)
        if (b[i] != ids[i])
            return 0;
    return 1;
}

static void clamp_index(u32 view, int n)
{
    int *i = (int *)(view + V_INDEX);
    if (*i >= n)
        *i = n - 1;
    if (*i < 0)
        *i = 0;
}

static void restore(int k)
{
    u32 view = saved_view[k];
    if (mine[k] && ram_ok(view) && *(int **)(view + V_BEGIN) == mine[k]) {
        *(u32 *)(view + V_BEGIN) = saved_vec[k][0];
        *(u32 *)(view + V_END) = saved_vec[k][1];
        *(u32 *)(view + V_CAP) = saved_vec[k][2];
        clamp_index(view, (int)((saved_vec[k][1] - saved_vec[k][0]) >> 2));
        HEAP_FREE(mine[k]);
    }
    mine[k] = 0;
    saved_view[k] = 0;
}

static void sync(int on)
{
    u32 mv = MAIN_VIEW;
    if (!ram_ok(mv))
        return;
    for (int k = 0; k < VA4_KEYS; k++) {
        const va4_list_t *L = &va4_key_pages[k];
        u32 view = *(volatile u32 *)(mv + L->at);
        if (mine[k] && saved_view[k] != view)
            restore(k);                         /* (another view in its place: the old one gets stock's back) */
        if (!on) {
            if (mine[k])
                restore(k);
            continue;
        }
        if (mine[k] || !ram_ok(view) || *(u32 *)view != L->vt || !vec_is(view, L->sids, L->sn))
            continue;                           /* ours already, or not the view we know with stock's list */
        int *p = (int *)HEAP_NEW(4u * (u32)L->n);   /* (operator new: d0) */
        if (!p)
            continue;
        for (int i = 0; i < L->n; i++)
            p[i] = L->ids[i];
        saved_view[k] = view;
        saved_vec[k][0] = *(u32 *)(view + V_BEGIN);
        saved_vec[k][1] = *(u32 *)(view + V_END);
        saved_vec[k][2] = *(u32 *)(view + V_CAP);
        mine[k] = p;
        *(u32 *)(view + V_BEGIN) = (u32)p;
        *(u32 *)(view + V_END) = (u32)(p + L->n);
        *(u32 *)(view + V_CAP) = (u32)(p + L->n);
        clamp_index(view, L->n);
    }
}

/* ---- layout 2 (2026-12-24; dnfw.va4.layout MARK, OLD) ------------------------------------------------------------
 * A VA4 sound in the kit without layout 2's marker (LFO3 MODE's low byte) was saved by t15 or before: its six settings
 * in FX BR, SRR and OVER's words. Moved here, in the UI loop, when it is first seen: each to its low byte in LFO3's
 * words, BR SRR OVER to stock's defaults, the marker last. Until the marker the frame hook reads it as layout 1 (BR SRR
 * OVER neutral), so a voice playing it hears nothing move but, for the block or two between the writes, the six read
 * from BR SRR OVER's new value (0) */
#define REC_DEFAULT(id) (*(volatile u32 *)(0x401F7F94u + 60u * (id) + 16u))
u32 va4_relayouts D = 0;                        /* sounds moved to layout 2 (the emulator checks) */

/* TRACK's word of record RID (slot SLOT) set to N exactly (va4_quant's forced write: the setter clamps its value) */
static void put_word(u32 owner, u32 t, u32 rid, int slot, u32 n)
{
    volatile u16 *word = (volatile u16 *)(SOUND(t) + SOUND_VALUES + 2 * slot);
    u32 w = *word;
    u32 ps = PARAM_SET(owner, rid, t);
    if (!ps || n == w)
        return;
    extern int va4_force_slot, va4_force_word;
    const int *r = (const int *)(0x401F7F94u + 60u * rid);
    u32 lo_v = (u32)r[2] & 0xFF00u, hi_v = (u32)r[3] & 0xFF00u;
    va4_force_slot = slot;
    va4_force_word = (int)n;
    SET_VALUE(ps, rid, (w & 0xFF00u) == lo_v ? hi_v : lo_v, t, 0, 0, 0);
    va4_force_slot = -1;
}

static void relayout(u32 owner, u32 t)
{
    u8 *s = SOUND(t);
    volatile u16 *w = (volatile u16 *)(s + SOUND_VALUES);
    for (int k = 0; k < VA4_MOVED; k++) {
        u32 from = w[va4_mv_from[k]];
        u32 b = va4_mv_hi[k] ? (from >> 8) & 0xFFu : from & 0xFFu;
        put_word(owner, t, va4_mv_rid[k], va4_mv_slot[k], (w[va4_mv_slot[k]] & 0xFF00u) | b);
    }
    for (int k = 0; k < VA4_OLD_N; k++)
        put_word(owner, t, va4_old_rid[k], va4_old_slot[k], REC_DEFAULT(va4_old_rid[k]));
    put_word(owner, t, VA4_MARK_RID, VA4_MARK_SLOT, (w[VA4_MARK_SLOT] & 0xFF00u) | VA4_MARK);
    if ((w[VA4_MARK_SLOT] & 0xFFu) == VA4_MARK)
        va4_relayouts++;
}

static void va4_relayout(void)
{
    if (!KIT)
        return;
    u32 owner = 0;
    for (u32 t = 0; t < 16; t++) {
        u8 *s = SOUND(t);
        if ((signed char)s[SOUND_TYPE] != VA4_TYPE)
            continue;
        if ((((volatile u16 *)(s + SOUND_VALUES))[VA4_MARK_SLOT] & 0xFFu) == VA4_MARK)
            continue;
        if (!owner && !(owner = UI_OWNER()))
            return;
        relayout(owner, t);
    }
}

/* every UI loop (page.c wr_poll): VA4's lists while the active track is VA4; a layout-1 sound moved to layout 2 */
void va4_poll(void)
{
    int on = va4_track();
    sync(on);
    va4_pg_on = (u32)on;
    va4_relayout();
}

/* ---- the descriptors: 0x400c2474's hook (hooks.S va4_desc_stub) ----------------------------------------------- */
_Static_assert(VA4_PG_FIRST == 37 && VA4_PG_N == 7, "hooks.S va4_desc_stub's range");
u32 va4_desc_of(u32 id)
{
    return (u32)&va4_desc[id - VA4_PG_FIRST];
}

/* ---- the draw ------------------------------------------------------------------------------------------------- */
static void page_draw(void *view, void *c, int id)
{
    int p = id - VA4_PG_FIRST;
    for (int i = 0; i < 8; i++) {
        int x = 8 * p + i, kind = va4_pg_kind[x];
        if (kind == VA4_C_NONE)
            continue;
        u32 rid = va4_pg_rid[x];
        if (kind == VA4_C_VA) {
            fsc_cell(view, c, i, va4_pg_va[x], va4_pg_label[x]);
            continue;
        }
        char vb[32];
        vb[0] = 0;
        int top = 127, v;
        const char *text = 0;
        u8 flag = 0;
        int w = GET_VALUE(view, rid, &flag);
        if (va4_pg_lo[x]) {                     /* a hidden byte: VA4's names */
            v = w & 0xFF;
            va4_show(kind, v, vb);              /* (VA4_C_* 1..6 are ui.c's VA4_K_*) */
            if (kind == VA4_C_SHAPE) { top = 11; v = v > 11 ? 11 : v; }
            if (kind == VA4_C_FORK) { top = 24; v = v > 24 ? 0 : v; }
        } else {
            v = smp_va4_value(view, rid, &top);
            ((void (*)(int, char *))RECORD_FMT(rid))(w, vb);
        }
        vb[6] = 0;
        if (kind == VA4_C_SHAPE || kind == VA4_C_DEST || kind == VA4_C_F2TYPE || kind == VA4_C_FORK)
            text = vb;                          /* a list: its name in a box */
        smp_va4_cell(c, i, v, top, text, va4_pg_label[x], vb, flag != 0);
    }
    ((void (*)(void *, void *, int))(*(void ***)view)[46])(view, c, 0);
    int *b = *(int **)((u32)view + V_BEGIN), *e = *(int **)((u32)view + V_END);
    int n = (int)(e - b);
    if (n > 1)
        PAGE_DOTS(view, c, n, *(int *)((u32)view + V_INDEX), 7);
}

void va4_fltr_draw(void *view, void *c)
{
    int id = view_id((u32)view);
    if (ours(id))
        page_draw(view, c, id);
    else
        ((void (*)(void *, void *))FLTR_DRAW)(view, c);
}

void va4_amp_draw(void *view, void *c)
{
    int id = view_id((u32)view);
    if (ours(id))
        page_draw(view, c, id);
    else
        ((void (*)(void *, void *))AMP_DRAW)(view, c);
}

void va4_lfo_draw(void *view, void *c)
{
    int id = view_id((u32)view);
    if (ours(id))
        page_draw(view, c, id);
    else
        ((void (*)(void *, void *))LFO_DRAW)(view, c);
}

/* the LFO view's column method: LFO3's SPH column (record 101: LFO2 DST B on a VA4 sound) is stock's special case */
u32 va4_lfo_column(void *view, u32 col)
{
    if (ours(view_id((u32)view)))
        return ((u32 (*)(void *, u32))BASE_COLUMN)(view, col);
    return ((u32 (*)(void *, u32))LFO_COLUMN)(view, col);
}

/* 0x4006e452, the AMP view's page id (its MODE's: 14 AHD, 15 ADSR), for its column and page methods: ours first */
u32 va4_amp_id(void *view)
{
    int id = view_id((u32)view);
    if (ours(id))
        return (u32)id;
    u8 flag;
    return (GET_VALUE(view, 0x49, &flag) >> 8) ? 15u : 14u;
}

/* 0x4006e19e, the AMP view's column method: that page's descriptor's */
u32 va4_amp_column(void *view, u32 col)
{
    u32 d = DESC_STOCK(va4_amp_id(view));
    return *(u32 *)(d + 8 + 4 * col);
}

/* ---- the knobs ------------------------------------------------------------------------------------------------ */
static int view_listed(u32 view)                 /* VIEW is in the screen's list (its page is up) */
{
    u32 s = (u32)wr_screen_obj;
    if (!ram_ok(s))
        return 0;
    u32 node = *(volatile u32 *)(s + 28);
    for (int n = 0; n < 32 && ram_ok(node) && node != s + 20; n++) {
        if (*(volatile u32 *)(node + 8) == view)
            return 1;
        node = *(volatile u32 *)node;
    }
    return 0;
}

/* t46: cell X's name and its value now in stock's title overlay */
static void title(u32 view, int x)
{
    u32 rid = va4_pg_rid[x];
    /* a hidden byte: VA4's name for it (layout.TIPS); a word's high byte: its record's long name, VA4's as wr_names
     * swapped it in on a VA4 track (pages.va_named) */
    const char *name = va4_pg_tip[x][0] ? va4_pg_tip[x] : *(const char **)(0x401F7F94u + 60u * rid + 0x28u);
    if (!ram_ok(view) || !ram_ok(*(volatile u32 *)(view + V_TITLE)) || !name)
        return;
    char vb[32];
    u8 flag = 0;
    int w = GET_VALUE((void *)view, rid, &flag);
    vb[0] = 0;
    if (va4_pg_lo[x])
        va4_show(va4_pg_kind[x], w & 0xFF, vb);
    else
        ((void (*)(int, char *))RECORD_FMT(rid))(w, vb);
    vb[31] = 0;
    TITLE_SHOW(*(volatile u32 *)(view + V_TITLE), "%s=%s", name, vb);
    va4_titles++;
}

/* from smp_ui_pop (rec.c): knob CODE (1..8) turned DELTA counts. -> 1: ours (done; the item is dropped) */
int va4_knob(int code, int delta)
{
    if (!delta || !va4_track() || !va4_pg_on)
        return 0;
    u32 mv = MAIN_VIEW;
    if (!ram_ok(mv))
        return 0;
    int id = -1;
    u32 view = 0;
    for (int k = 0; k < VA4_KEYS && id < 0; k++) {
        u32 v = *(volatile u32 *)(mv + va4_key_pages[k].at);
        int i = view_id(v);
        if (ours(i) && view_listed(v)) {
            id = i;
            view = v;
        }
    }
    if (id < 0 || smp_question_up())
        return 0;
    int x = 8 * (id - VA4_PG_FIRST) + code - 1;
    int lo = va4_pg_lo[x], kind = va4_pg_kind[x];
    if (kind == VA4_C_NONE)
        return 0;
    /* 2026-12-22 (Eugene: a trig held to play a note, then a knob: nothing moved): a step's lock only where a step is
     * held for its locks (GRID RECORDING); a trig held to play turns the sound, as stock's pages do */
    extern int sl_held_any(u32 track);
    int lock = smp_picker_trig_down() && sl_held_any(UI_TRACK);
    if (!lo && !(va4_pg_host[x] && lock))
        return 0;                               /* a whole record, or a high byte with no step held: stock's */
    extern int va4_list_turn(int key, int kind, int delta);
    delta = va4_list_turn(x, kind, delta);      /* 2026-12-22: a list a few detents a value (ui.c) */
    if (!delta) {
        title(view, x);                         /* not yet: the value stays, its name shown */
        smp_overlay_dirty = 1;
        return 1;
    }
    u32 t = UI_TRACK, rid = va4_pg_rid[x];
    volatile u16 *word = (volatile u16 *)(SOUND(t) + SOUND_VALUES + 2 * va4_pg_slot[x]);
    if (lock) {                                 /* a step held: its lock */
        if (sl_held_words(t, rid, *word, lo, kind, delta))
            va4_pg_locks++;
        smp_overlay_dirty = 1;
        return 1;
    }
    u32 w = *word, b = w & 0xFF;
    u32 n = (w & 0xFF00) | (u32)va4_step(kind, (int)b, delta);
    if (n != w) {
        u32 owner = UI_OWNER();
        u32 ps = owner ? PARAM_SET(owner, rid, t) : 0;
        if (ps) {                               /* the setter's value: one in range that differs from the word's */
            extern int va4_force_slot, va4_force_word;    /* (its write is ui.c va4_quant's: the word N) */
            const int *r = (const int *)(0x401F7F94u + 60u * rid);
            u32 lo_v = (u32)r[2] & 0xFF00u, hi_v = (u32)r[3] & 0xFF00u;
            va4_force_slot = va4_pg_slot[x];
            va4_force_word = (int)n;
            SET_VALUE(ps, rid, (w & 0xFF00u) == lo_v ? hi_v : lo_v, t, 0, 0, 0);
            va4_force_slot = -1;
            va4_pg_turns++;
        }
    }
    title(view, x);
    smp_overlay_dirty = 1;
    return 1;
}
