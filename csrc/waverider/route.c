/* v0.640, ROUTE AUDIO TO (owner, 2026-11-24/25): a track's audio sent through other tracks.
 *
 * SETUP (FUNC + FLTR), TRACK: ROUTE AUDIO TO... opens TRACK LAYERING's own screen (its view class,
 * TrackRelationsMenuView, made by its own menu action) in route mode: this file draws it, takes its
 * [TRIG] keys and lights them. Hold a track's [TRIG] and press the [TRIG]s of the tracks it should
 * feed; pressed again, a route goes. A track feeds at most RL_MAX_OUT others (the owner: "like a
 * real Monomachine, one track can only realistically be routed to 5 other instruments"); a route
 * that would bring a track's audio back to itself is refused (LOOP), and one the screen cannot
 * draw (route_layout.h: FULL). The source is then heard only through its targets: the DSP
 * (dnfw.mfx2.program) adds each source track's audio, after its own effect, into each target's
 * before the target's effect, in an order where every source comes before its targets.
 *
 * The routes are the project's: kept in its tuning record (tune.c, bytes 256..289) and sent to the
 * DSP as a record of RT_WORDS words at the pool's +0xF40 (link.c smp_tdm: when they change, and
 * every half second): magic | generation, the 16 target masks two to a word, the order (a byte a
 * track, four to a word), the sum. The DSP uses a record only when it checks out.
 *
 * The screen (route_layout.h): v0.642, a title bar as stock's pages have (TRACK ROUTING; a [TRIG] held,
 * ROUTE n TO and its targets); the sixteen boxes as TRACK LAYERING draws them, 9 rows tall (the held
 * track's filled); the routes as buses, dotted, the held track's solid. */
#include "wr_gen.h"

typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

#define D __attribute__((section(".data")))
#define RL_STATIC static __attribute__((section(".data")))

#define SET_PIXEL ((void (*)(void *, int, int, int))0x40113B90u)
#define RL_PUT(ctx, x, y) SET_PIXEL((ctx), (x), (y), 1)
#include "route_layout.h"
#include "route_cpu.h"

/* 0.648-t11 (option B3): each track's filter type, as the kit holds it (slide.c's SAMP_KIT, fmt.c's SOUND_FILTER) */
#define RT_KIT (*(u8 *volatile *)0x800052a0u)
#define RT_SOUND_FILTER 0xDF
#define RT_UI_TRACK (*(volatile u8 *)0x42431A6Cu)    /* the track the UI is on, 0..15 (page.c UI_TRACK) */
static int rt_cpu_over(const u16 *m)
{
    signed char kind[RL_N];
    u8 *kit = RT_KIT;
    for (int t = 0; t < RL_N; t++)
        kind[t] = kit ? (signed char)kit[52 + 1163 * t + RT_SOUND_FILTER] : -1;
    return rc_over((const unsigned short *)m, kind);
}

#define NOW (*(volatile u32 *)0x4058E8D4u)              /* the UI's clock (1,500 a second) */

/* stock: TRACK LAYERING's view and its menu item (0x400b9bf0 makes and shows the view) */
#define LAYER_OPEN ((void (*)(void *))0x400B9BF0u)      /* its action: (the item's functor storage) */
#define LAYER_CTOR ((void (*)(void *))0x4010F99Eu)
#define LAYER_KEY ((int (*)(void *, void *))0x401101FCu)
#define LAYER_DRAW ((int (*)(void *, void *))0x4010FB0Au)
#define LAYER_LEDS ((void (*)(void *, u32, u32))0x4011003Au)
#define VIEW_DIRTY ((void (*)(void *))0x4011C7BAu)
#define VIEW_PAGES 368                                  /* the view's page count (2: TRIGGER, CHOKES) */
#define CLEAR ((void (*)(void *, int, int))0x40114D94u)
#define TEXT ((void (*)(void *, u32, int, int, int, const char *, ...))0x4011545Cu)
#define BOX ((void (*)(void *, int, int, int, int, const void *, int, int))0x4010F7BCu)
#define FILL ((void (*)(void *, int, int, int, int, int))0x40114954u)   /* -1 inverts */
#define BOX_FONT 0x44507EE0u
#define MSG_FONT 0x44507EF8u
#define LEDS ((u32 (*)(void))0x4018AABCu)
#define LED ((void (*)(u32, u32, u32, u32))0x4002C318u)  /* (leds, 26 + track, 2, colour) */
#define LED_ACTIVE 17
#define LED_ON 65
#define LED_DIM 42
#define LED_OFF 1
/* the menu: an item is made from four std::function (name, action, its right-hand text, unused) */
/* The firmware returns in d0 only; this GCC reads a pointer result from a0, so its
   routines are declared as returning u32 and the value cast. */
#define NEW(n) ((void *)((u32 (*)(u32))0x40120264u)(n))
#define FN_DTOR ((void (*)(void *))0x40188086u)
#define ITEM_CTOR ((void (*)(void *, void *, void *, void *, void *, u32, u32))0x401170D8u)
#define NAME_MGR 0x400B5E9Au                            /* TRACK LAYERING's: an empty lambda's */
#define OPEN_MGR 0x400B5EECu                            /* its action's: a lambda holding the menu */
#define DOTS_MGR 0x400B5F48u                            /* its "..." */
#define DOTS_FN 0x400B5B0Au
#define SECTION_TRACK 2

typedef struct { void *p, *p2; u32 mgr, fn; } fn_t;
_Static_assert(sizeof(rl_t) % 4 == 0, "rl_t copied a word at a time");  /* libstdc++'s std::function, 16 bytes */

extern void rt_name_fn(void);                          /* route_hooks.S: the item's name */
extern void tn_touch(void);                            /* tune.c: the project's record is to be written */

/* -- the routes ------------------------------------------------------------------------------ */

u16 rt_mask[RL_N] D = {0};
u32 rt_words[2][RT_WORDS] D = {{0}};
volatile u32 rt_cur D = 0;
volatile u32 rt_gen D = 0;                              /* records built (link.c sends the newest) */
u32 rt_refused D = 0, rt_toggles D = 0, rt_solves D = 0;

u32 rt_stops D = 0;                                     /* v0.642: hard stops (STOP twice), in the record */

u32 rt_targets(int t) { return t >= 0 && t < RL_N ? rt_mask[t] : 0; }

static int bits(u32 m) { int n = 0; for (; m; m &= m - 1) n++; return n; }

/* does TO reach FROM's audio... : is there a path FROM -> .. -> TO */
static int reaches(const u16 *m, int from, int to)
{
    u32 seen = 1u << from, front = seen;
    while (front) {
        u32 next = 0;
        for (int t = 0; t < RL_N; t++)
            if (front >> t & 1)
                next |= m[t];
        next &= ~seen;
        if (next >> to & 1)
            return 1;
        seen |= next;
        front = next;
    }
    return 0;
}

/* the record, into the half link.c does not read, then flipped. v0.643: the order as before (the lowest
 * track whose sources are all placed, each time), counted rather than searched (each track's unplaced
 * sources), so it costs about 800 steps: it now also runs in the audio interrupt at a pattern change */
static void build(void)
{
    u8 order[RL_N], need[RL_N];
    u32 done = 0;
    for (int t = 0; t < RL_N; t++)
        need[t] = 0;
    for (int s = 0; s < RL_N; s++)
        for (int t = 0; t < RL_N; t++)
            if (s != t && rt_mask[s] >> t & 1)
                need[t]++;
    for (int n = 0; n < RL_N; n++) {           /* every source before its targets */
        int pick = -1;
        for (int t = 0; t < RL_N && pick < 0; t++)
            if (!(done >> t & 1) && !need[t])
                pick = t;
        for (int t = 0; t < RL_N && pick < 0; t++)   /* (a loop: never, rt_toggle refuses them) */
            if (!(done >> t & 1))
                pick = t;
        order[n] = (u8)pick;
        done |= 1u << pick;
        for (int t = 0; t < RL_N; t++)
            if (t != pick && rt_mask[pick] >> t & 1 && need[t])
                need[t]--;
    }
    u32 *w = rt_words[rt_cur ^ 1u];
    w[0] = (u32)RT_MAGIC << 16 | ((rt_gen + 1u) & 0xFFFFu);
    for (int k = 1; k < RT_WORDS; k++)
        w[k] = 0;
    for (int t = 0; t < RL_N; t++)
        w[1 + t / 2] |= (u32)rt_mask[t] << (16 * (t & 1));
    for (int i = 0; i < RL_N; i++)
        w[9 + i / 4] |= (u32)order[i] << (8 * (i & 3));
    w[RT_STOP] = rt_stops;                     /* v0.642: the DSP forgets every effect when it changes */
    u32 sum = 0;
    for (int k = 0; k < RT_WORDS - 1; k++)
        sum += w[k];
    w[RT_WORDS - 1] = sum;
    rt_cur ^= 1u;
    rt_gen++;
}

/* M as a track could have made it, into K: each route kept that the screen would have taken */
static void valid(const u16 *m, u16 *k)
{
    for (int s = 0; s < RL_N; s++)
        k[s] = 0;
    for (int s = 0; s < RL_N; s++)
        for (int t = 0; t < RL_N; t++)
            if (m && m[s] >> t & 1 && t != s && bits(k[s]) < RL_MAX_OUT && !reaches(k, t, s))
                k[s] |= (u16)(1u << t);
}

/* v0.643: the UI's writers and the audio interrupt's pattern change (rt_follow) never build at once: the
 * UI holds rt_busy while it changes the routes, and the interrupt waits for the next period */
volatile int rt_busy D = 0;

/* the routes now (tune.c: reset, a project's older record), checked */
void rt_load(const u16 *m)
{
    u16 k[RL_N];
    valid(m, k);
    rt_busy = 1;
    for (int s = 0; s < RL_N; s++)
        rt_mask[s] = k[s];
    build();
    rt_busy = 0;
}

/* -- v0.643, each pattern's routes ------------------------------------------------------------------
 * (owner, 2026-11-26: "Track routing should be remembered when patterns change. each pattern should
 * remember what has been assigned"): rt_pat[n] is pattern n's (0..127, bank x 16 + pattern), kept with the
 * project (tune.c, a block of its own per project). rt_mask is the playing pattern's; the screen edits it
 * and writes it back to rt_pat[rt_pat_cur]. When the pattern playing changes, the audio interrupt (link.c
 * smp_tdm, rt_follow) takes the new one's up and builds its record: the DSP has it about a millisecond
 * later, so a pattern's first step plays with its own routes */
u16 rt_pat[128][RL_N] D = {{0}};
volatile int rt_pat_cur D = -1;                 /* the pattern whose routes rt_mask holds, -1 none yet */
u32 rt_pat_switches D = 0;                      /* taken up at a change (the gate's check) */

#define SEQ_PATTERN_PTR (*(u8 *volatile *)0x42C5A9A0u)   /* the pattern playing (smp_page.c) */
#define KIT_LIVE (*(u8 *volatile *)0x800052A0u)         /* its kit, the live one */
#define PRJ_PATTERNS 0x1Cu                      /* 128 patterns at project + 0x1C, 122,478 bytes apart */
#define PRJ_PATTERN_BYTES 122478u
#define PRJ_KITS 0xEF371Cu                      /* their kits at project + 0xEF371C, 23,921 apart */
#define PRJ_KIT_BYTES 23921u

/* the pattern playing, 0..127, as smp_page.c's SELECT UNUSED finds it (the pattern and the live kit agree
 * on one index), or -1 (as they change, for a moment they do not) */
int rt_pattern(void)
{
    u32 pat = (u32)SEQ_PATTERN_PTR, kit = (u32)KIT_LIVE;
    if (!pat || !kit)
        return -1;
    int d = (int)(PRJ_KITS - PRJ_PATTERNS) - (int)(kit - pat);
    const int step = (int)PRJ_PATTERN_BYTES - (int)PRJ_KIT_BYTES;
    if (d < 0 || d % step || d / step > 127)
        return -1;
    return d / step;
}

static int planned D = 0;                       /* the screen's plan is of rt_mask now */

static void follow(void)                        /* the pattern playing changed: its routes up */
{
    int n = rt_pattern();
    if (n < 0 || n == rt_pat_cur)
        return;
    rt_pat_cur = n;
    rt_pat_switches++;
    int same = 1;                               /* (v0.643 rc3: the same routes as playing -- most patterns, */
    for (int t = 0; t < RL_N; t++)              /* none -- are not built again: nothing new goes to the DSP; */
        same &= rt_mask[t] == rt_pat[n][t];     /* the gate's FLEX-out check: no packet while a track plays) */
    if (same)
        return;
    for (int t = 0; t < RL_N; t++)
        rt_mask[t] = rt_pat[n][t];
    build();
    planned = 0;                                /* the screen, if it is up, draws them */
}

void rt_follow(void)                            /* the audio interrupt (smp_tdm), every period */
{
    if (!rt_busy)
        follow();
}

void rt_follow_ui(void)                         /* the UI loop (tune.c tn_poll), every pass: the same, */
{                                               /* should the interrupt not run (and the gate's check) */
    if (rt_busy)
        return;
    rt_busy = 1;
    follow();
    rt_busy = 0;
}

/* pattern N's routes (tune.c: a project's block), checked */
void rt_pat_set(int n, const u16 *m)
{
    if (n < 0 || n > 127)
        return;
    u16 k[RL_N];
    valid(m, k);
    rt_busy = 1;
    for (int t = 0; t < RL_N; t++)
        rt_pat[n][t] = k[t];
    rt_busy = 0;
}

/* OS 1.11 allocates its clear/paste undo control block plus embedded object
 * together. Its object starts at allocation+16 and ends at allocation+56.
 * The additional bytes live and die with that exact stock object. */
struct rt_undo {
    u32 project;
    u32 saved[4];
    u32 revision[128];
    u16 row[128][RL_N];
};
_Static_assert(sizeof(struct rt_undo) + 56 == 0x124c, "pattern undo allocation");
static u32 route_project D = 1;
static u32 route_revision[128] D;

void rt_undo_init(void *allocation)
{
    struct rt_undo *u = (struct rt_undo *)((u8 *)allocation + 56);
    u->project = route_project;
    for (int i = 0; i < 4; ++i)
        u->saved[i] = 0;
}

static void replace_routes(int n, const u16 *row)
{
    for (int t = 0; t < RL_N; ++t)
        rt_pat[n][t] = row ? row[t] : 0;
    if (n == rt_pat_cur) {
        for (int t = 0; t < RL_N; ++t)
            rt_mask[t] = rt_pat[n][t];
        build();
        planned = 0;
    }
    tn_touch();
}

/* Called only on the sequence-clear branch, after stock clears that row.
 * Stock clamps its wrapper index to 0..127. Duplicate IDs save only once. */
void rt_sequence_clear(void *object, int n)
{
    struct rt_undo *u = (struct rt_undo *)((u8 *)object + 40);
    n = n < 0 ? 0 : n > 127 ? 127 : n;
    u32 bit = 1u << (n & 31);
    if (u->saved[n >> 5] & bit)
        return;
    u->saved[n >> 5] |= bit;
    rt_busy = 1;
    int routed = 0;
    for (int t = 0; t < RL_N; ++t) {
        u->row[n][t] = rt_pat[n][t];
        routed |= u->row[n][t];
    }
    u->revision[n] = route_revision[n];
    if (routed)
        replace_routes(n, 0);
    rt_busy = 0;
}

/* OS 1.11 has accepted this selected ID and copied back both the sequence and
 * kit. Paste and kit-only objects have an empty bitmap. A subsequent routing
 * edit, or a project change, owns the newer row. */
void rt_sequence_restore(void *object, int n)
{
    struct rt_undo *u = (struct rt_undo *)((u8 *)object + 40);
    n = n < 0 ? 0 : n > 127 ? 127 : n;
    u32 bit = 1u << (n & 31);
    if (u->project != route_project || !(u->saved[n >> 5] & bit))
        return;
    u->saved[n >> 5] &= ~bit;
    if (route_revision[n] != u->revision[n])
        return;
    rt_busy = 1;
    int routed = 0;
    for (int t = 0; t < RL_N; ++t)
        routed |= u->row[n][t];
    if (routed)
        replace_routes(n, u->row[n]);
    rt_busy = 0;
}

/* every pattern's routes M (none, or a project saved before v0.643: its routes in each, as it played
 * them); the playing pattern's taken up again at the next period */
void rt_pat_reset(const u16 *m)
{
    ++route_project;
    u16 k[RL_N];
    valid(m, k);
    rt_busy = 1;
    for (int n = 0; n < 128; n++)
        for (int t = 0; t < RL_N; t++)
            rt_pat[n][t] = k[t];
    rt_pat_cur = -1;
    rt_busy = 0;
}

/* the playing pattern's routes up now (tune.c, a project loaded: the interrupt may not be running) */
void rt_pat_resync(void)
{
    ++route_project;
    rt_busy = 1;
    int n = rt_pattern();
    if (n >= 0) {
        for (int t = 0; t < RL_N; t++)
            rt_mask[t] = rt_pat[n][t];
    }
    rt_pat_cur = n;
    build();
    planned = 0;
    rt_busy = 0;
}

int rt_pat_any(void)                            /* any pattern routed (tune.c: something to keep) */
{
    for (int n = 0; n < 128; n++)
        for (int t = 0; t < RL_N; t++)
            if (rt_pat[n][t])
                return 1;
    return 0;
}

int rt_none(void)
{
    for (int s = 0; s < RL_N; s++)
        if (rt_mask[s])
            return 0;
    return 1;
}

/* -- the screen ------------------------------------------------------------------------------ */

void *rt_view D = 0;                                    /* the TRACK LAYERING view in route mode */
static int pending D = 0;
int rt_held D = -1;                                     /* the [TRIG] held, or -1 */
static rl_t plan D;
static rl_t cand D;
static const char *msg D = 0;
static u32 msg_at D = 0;

static void replan(void)
{
    for (int t = 0; t < RL_N; t++)
        plan.mask[t] = rt_mask[t];
    rl_solve(&plan);
    rt_solves++;
    planned = 1;
}

/* S -> T added or taken away. -> 0, or why not ("MAX 5", "LOOP", "CPU", "FULL"). 0.648-t11: CPU, the effects the
 * routes would then run could not all fit a frame (route_cpu.h); taking a route away is never refused */
static const char *toggle_(int s, int t)
{
    if (s < 0 || s >= RL_N || t < 0 || t >= RL_N || s == t)
        return 0;
    rt_toggles++;
    if (rt_mask[s] >> t & 1) {
        rt_mask[s] &= (u16)~(1u << t);
    } else {
        if (bits(rt_mask[s]) >= RL_MAX_OUT)
            return "MAX 5";
        if (reaches(rt_mask, t, s))
            return "LOOP";
        for (int u = 0; u < RL_N; u++)
            cand.mask[u] = rt_mask[u];
        cand.mask[s] |= (u16)(1u << t);
        if (rt_cpu_over(cand.mask))
            return "CPU";
        rl_solve(&cand);
        rt_solves++;
        if (!cand.fits)
            return "FULL";
        rt_mask[s] |= (u16)(1u << t);
        {                                       /* plan = cand (no memcpy here) */
            u32 *d = (u32 *)&plan;
            const u32 *q = (const u32 *)&cand;
            for (u32 i = 0; i < sizeof plan / 4u; i++)
                d[i] = q[i];
        }
        planned = 1;
        build();
        tn_touch();
        return 0;
    }
    build();
    tn_touch();
    replan();
    return 0;
}

/* v0.643: under rt_busy, and the result kept as the playing pattern's */
static const char *toggle(int s, int t)
{
    rt_busy = 1;
    u32 before = rt_gen;
    const char *why = toggle_(s, t);
    int n = rt_pat_cur;
    if (n >= 0 && n < 128 && rt_gen != before)
        ++route_revision[n];
    if (n >= 0 && n < 128)
        for (int u = 0; u < RL_N; u++)
            rt_pat[n][u] = rt_mask[u];
    rt_busy = 0;
    return why;
}

/* the item's action (its functor's invoker): TRACK LAYERING's own, the view it makes in route mode */
static void said_seen(void);                    /* (below, with the title) */
void rt_open(void *anydata)
{
    pending = 1;
    rt_held = -1;
    msg = 0;
    said_seen();                                /* v0.643: the bar's message from before is not ours */
    LAYER_OPEN(anydata);
    pending = 0;
}

/* v0.642 (owner, 2026-11-25: "create a shortcut within the FX menu that would allow me to go to the track
 * assignment page quickly ... via an unused shortcut"): [FX] pressed again on the FX page (stock: nothing,
 * the page has one page) opens TRACK ROUTING over it; NO goes back to it. The FX page is up when its view
 * (class FX_PAGE_VT, measured: the screen's third view on [FX], 0x401e2218 on FUNC + [FX]'s pages) is in
 * the screen's list (rec.c's walk). TRACK LAYERING's action reads one word of its menu, +100, the
 * screen it pushes onto (0x400b9c70): here a stand-in menu whose +100 is the screen itself */
#define FX_PAGE_VT 0x401E1038u
#define K_FX 5u
#define K_STOP 21u
static u32 nav_menu[26] D;
static void *nav_cap D = 0;
static void *nav_any D = 0;
u32 rt_shortcuts D = 0;

static int addr_ok(u32 a) { return a >= 0x44000000u && a < 0x48000000u && !(a & 1u); }

static int screen_holds(const void *view)        /* v0.643: VIEW is in the screen's list (alive, up) */
{
    extern void *wr_screen_obj;
    u32 s = (u32)wr_screen_obj;
    if (!addr_ok(s) || !view)
        return 0;
    u32 node = *(volatile u32 *)(s + 28);
    for (int n = 0; n < 32 && addr_ok(node) && node != s + 20; n++) {
        if (*(volatile u32 *)(node + 8) == (u32)view)
            return 1;
        node = *(volatile u32 *)node;
    }
    return 0;
}

static int screen_has(u32 vt)
{
    extern void *wr_screen_obj;
    u32 s = (u32)wr_screen_obj;
    if (!addr_ok(s))
        return 0;
    u32 node = *(volatile u32 *)(s + 28);
    for (int n = 0; n < 32 && addr_ok(node) && node != s + 20; n++) {
        u32 v = *(volatile u32 *)(node + 8);
        if (addr_ok(v) && *(volatile u32 *)v == vt)
            return 1;
        node = *(volatile u32 *)node;
    }
    return 0;
}

/* rec.c smp_ui_pop, a key with no overlay of ours up: 1 when it is taken. v0.643 (owner, 2026-11-26: "in FX menu,
 * if (YES) is pressed, should bring up the pattern routing menu"): YES on the FX page opens it too, unless
 * FUNC or a [TRIG] is held with it (TRIG + YES is stock's sound preview) */
#define K_YES 10u
u32 rt_yes_opens D = 0;
int rt_fx_key(u32 code, int down, int func)
{
    extern void *wr_screen_obj;
    if ((code != K_FX && code != K_YES) || !down || func || !wr_screen_obj || !screen_has(FX_PAGE_VT))
        return 0;
    if (code == K_YES) {
        extern int smp_trig_held(void);
        if (smp_trig_held())
            return 0;
        rt_yes_opens++;
    }
    nav_menu[25] = (u32)wr_screen_obj;
    nav_cap = nav_menu;
    nav_any = &nav_cap;
    rt_shortcuts++;
    rt_open(&nav_any);
    return 1;
}

/* v0.643 (owner, 2026-11-26: "FX menu should state YES = Track Routing somewhere"): YES:ROUTING was drawn at the
 * right of the FX page's title. v0.645 (owner, 2026-11-27: "please remove the yes: routing text as it's just
 * visible in page 2"): gone; the page marks below say it (YES and [FX] still open TRACK ROUTING). rt_hints counts
 * the FX page's marks drawn */
u32 rt_hints D = 0;
__attribute__((noipa)) static int px(void *c, int x, int y)     /* the canvas's pixel (smp_page.c pixel()) */
{
    const int *cv = (const int *)c;
    const u32 *b = (const u32 *)cv[4];
    if (x < 0 || y < 0 || x >= cv[1] || y >= cv[2])
        return 0;
    return (b[x * cv[3] + (y >> 5)] >> (31 - (y & 31))) & 1;
}

/* v0.645 (owner, 2026-11-27: "Add a page indicator on the right so users can see that the second FX page contains
 * track routing"): the FX page is page 1 of 2, TRACK ROUTING page 2 ([FX] again, or YES, opens it).
 * 0.648-t14 (owner, 2026-12-08: "the menu that goes to the track routing page is still long. That needs to be dots
 * like everything else"): v0.645's two 3 x 17 bars are gone; stock's own page dots instead, the routine our other
 * pages call (page.c PAGE_DOTS, 0x4006598a): two pages, this one a 3 x 3 square, the other a dot, 7 rows apart,
 * at x 125..127, canvas rows 22..31 (dark on both screens: the FX page's grid ends at x 121, TRACK ROUTING's boxes
 * at 122; the title bar and the refusal box are elsewhere). The routine reads only its canvas, count, page and
 * spacing (its stack +4..+16); its first argument, a view, it never reads (OS 1.11, disassembled), so none is
 * passed: the FX page's view is stock's, TRACK ROUTING's our TRACK LAYERING one */
#define PG_X0 125
#define PG_X1 127
#define PAGE_DOTS ((void (*)(void *, void *, int, int, int))0x4006598Au)
u32 rt_marks D = 0;
static void page_marks(void *c, int page)
{
    PAGE_DOTS(0, c, 2, page, 7);
    rt_marks++;
}

static int strip_dark(void *c, int y0, int y1)  /* the marks' columns hold nothing of the screen's own */
{
    for (int y = y0; y <= y1; y++)
        for (int x = PG_X0; x <= PG_X1; x++)
            if (px(c, x, y))
                return 0;
    return 1;
}

void rt_fx_hint(void *c)
{
    extern void *wr_screen_obj;
    if (!c || !wr_screen_obj || !screen_has(FX_PAGE_VT))
        return;
    /* the page's own canvas: its track box at the left (x 0..14, top-down rows 13..36) and the strip dark */
    if (px(c, 0, 49) && px(c, 14, 49) && px(c, 7, 50) && px(c, 7, 27) && !px(c, 7, 49) && strip_dark(c, 0, 53)) {
        page_marks(c, 0);
        rt_hints++;
    }
}

/* v0.642 (owner: "Add a hard stop. If I press the stop button twice, it cuts off audio to any delay or
 * feedback"): STOP pressed twice within a second: the count goes up and the record with it, and the DSP
 * forgets every effect's state (dnfw.mfx2.program: each clears its lines again before it runs) */
static u32 stop_at D = 0;
static int stop_armed D = 0;                   /* (v0.642 rc3: its own flag; a clock at 0 was "none") */
u32 rt_stop_presses D = 0;                     /* every STOP press seen (the gate's check) */
void rt_stop_key(u32 code, int down)
{
    if (code != K_STOP || !down)
        return;
    u32 now = NOW;
    rt_stop_presses++;
    if (stop_armed && now - stop_at < 1500u) {
        rt_stops++;
        rt_busy = 1;
        build();
        rt_busy = 0;
        stop_armed = 0;
    } else {
        stop_armed = 1;
        stop_at = now;
    }
}

/* TRACK LAYERING's constructor (its one call, 0x400b9c36): the view made for us is ours */
void rt_ctor(void *view)
{
    LAYER_CTOR(view);
    if (pending) {
        rt_view = view;
        *(int *)((char *)view + VIEW_PAGES) = 1;        /* one page: no CHOKES */
        planned = 0;
    } else if (rt_view == view) {
        rt_view = 0;                                    /* a plain TRACK LAYERING where ours was */
    }
}

static void box_draw(void *c, int t)
{
    static const char none[1] = {0};
    static const char *const empty = none;     /* a std::string: BOX reads it only for state 0 */
    int x0 = RL_BOX_X(t & 7), y0 = t >= 8 ? RL_ROW1_Y : RL_ROW0_Y;
    TEXT(c, BOX_FONT, x0 + 6, y0 + 2, 2, "%d", t + 1);     /* v0.642: 9 rows tall, the digit centred in it */
    /* 0.648-t14 (owner, 2026-12-08: "when the menu is open, I want it to just, by default, highlight and invert the
     * colors of the track it's on"): no [TRIG] held, the track the UI is on is the filled box; a [TRIG] held, that
     * track's, as before */
    int on = rt_held >= 0 && rt_held < RL_N ? t == rt_held : t == (int)RT_UI_TRACK;
    BOX(c, x0, y0, 12, RL_BOX_H, &empty, on ? 1 : 4, 1);   /* 1 filled (inverted), 4 its outline */
}

/* v0.642 (owner, 2026-11-25: "an indicator at the top that just says Track Routing. When you hold them,
 * it's like Route to ... it shows them"): the title bar, as stock's own pages draw theirs (TRACK
 * LAYERING's: MSG_FONT at 64, 58, centred, then y 57..63 inverted): TRACK ROUTING; a [TRIG] held,
 * ROUTE n TO and the tracks it feeds, lowest first */
static char *put_num(char *p, int n)
{
    if (n >= 10)
        *p++ = (char)('0' + n / 10);
    *p++ = (char)('0' + n % 10);
    return p;
}

/* v0.643 (owner, 2026-11-26: "holding down ptn brings up A??, no message menus for pattern clear etc"):
 * this screen is drawn whole, over stock's title bar, so a pattern's CLEAR, COPY or PASTE said nothing here.
 * Stock's title bar keeps its message in one object (its pointer at 0x446478c8; 0x4005628c SAY puts the
 * text in its std::string at +72 and a countdown at +76, 120 UI ticks, ticked down by 0x40055b7e; +69 set:
 * no messages). A message said while this screen is up (a new text, or its countdown started again) is
 * this bar's until its countdown ends (two seconds at most), as on stock's pages; one said before it opened
 * (a page's name: MASTER FX) is not. Nothing draws this screen again when stock says something (PTN held,
 * the PTN view has the keys), so the UI loop watches the bar's object and asks (rt_watch) */
#define TITLE_OBJ (*(u8 *volatile *)0x446478C8u)
u32 rt_said D = 0;                              /* titles that were stock's message (the gate's check) */
static char said_text[33] D;                     /* what the bar said when last looked at */
static int said_left D = 0, said_on D = 0;
static u32 said_at D = 0;

static const u8 *title_obj(void)
{
    const u8 *o = TITLE_OBJ;
    return (u32)o < 0x44000000u || (u32)o >= 0x48000000u || ((u32)o & 1u) ? 0 : o;
}

static const char *title_text(const u8 *o)
{
    const char *t = o ? *(const char *const *)(o + 72) : 0;
    return (u32)t < 0x40000000u || (u32)t >= 0x48000000u ? 0 : t;
}

static int said_new(const char *t)             /* T differs from what was last seen (and is kept as it) */
{
    int k = 0, diff = 0;
    for (; k < 32 && t && t[k]; k++) {
        diff |= said_text[k] != t[k];
        said_text[k] = t[k];
    }
    diff |= said_text[k] != 0;
    said_text[k] = 0;
    return diff;
}

static void said_seen(void)                     /* the screen opens: what the bar says now is old */
{
    const u8 *o = title_obj();
    said_new(title_text(o));
    said_left = o ? *(const int *)(o + 76) : 0;
    said_on = 0;
}

static const char *said(void)
{
    const u8 *o = title_obj();
    if (!o)
        return 0;
    const char *t = title_text(o);
    int left = *(const int *)(o + 76);
    int fresh = said_new(t);                    /* a new text, or the countdown started again */
    if (left > 0 && (fresh || left > said_left)) {
        said_on = 1;
        said_at = NOW;
    }
    said_left = left;
    if (said_on && (left <= 0 || o[69] || NOW - said_at >= 3000u || !t || !t[0]))
        said_on = 0;
    return said_on ? said_text : 0;
}

/* the UI loop (tune.c tn_poll), every pass: TRACK ROUTING up, and the bar's object said something new (or
 * its message ended): the screen drawn again.
 * v0.644 (owner, 2026-11-27: "Track routing visual doesn't update for each pattern ... the visual doesn't seem
 * to update for each one if it is changing"): the playing pattern's routes were taken up (rt_follow, in the
 * audio interrupt) and sent to the DSP, but nothing asked this screen to draw again: left open across a
 * pattern change it went on showing the last pattern's routes, its [TRIG] lights too, until a key was
 * pressed. Now a new pattern (rt_pat_cur) re-plans and redraws it at once, and a new record (rt_gen: a
 * route changed from anywhere) redraws it */
static u32 watch_sig D = 0;
static int watch_left D = 0;
static u32 watch_gen D = 0;
static int watch_pat D = -2;
static int watch_trk D = -1;                    /* 0.648-t14: the UI's track its last draw filled */
u32 rt_pat_redraws D = 0;                       /* v0.644: redraws asked for a pattern change (the gate's check) */
void rt_watch(void)
{
    if (!rt_view || !screen_holds(rt_view)) {
        watch_left = 0;
        watch_pat = -2;                         /* (opened again: drawn by its own open, nothing to ask) */
        return;
    }
    int pat = rt_pat_cur;
    u32 gen = rt_gen;
    int trk = (int)RT_UI_TRACK;
    if (watch_pat == -2) {                      /* just opened: what it shows now is what it drew */
        watch_pat = pat;
        watch_gen = gen;
        watch_trk = trk;
    } else if (pat != watch_pat || gen != watch_gen) {
        if (pat != watch_pat) {
            planned = 0;                        /* the routes are another pattern's: re-planned at the draw */
            rt_pat_redraws++;
        }
        watch_pat = pat;
        watch_gen = gen;
        VIEW_DIRTY(rt_view);
    }
    if (trk != watch_trk) {                     /* 0.648-t14: another track: its box is the filled one */
        watch_trk = trk;
        VIEW_DIRTY(rt_view);
    }
    const u8 *o = title_obj();
    if (!o)
        return;
    const char *t = title_text(o);
    int left = *(const int *)(o + 76);
    u32 sig = (u32)t ^ (left > 0 ? 0x80000000u : 0u);
    for (int k = 0; t && k < 32 && t[k]; k++)
        sig = sig * 31u + (u8)t[k];
    if (sig != watch_sig || left > watch_left || (said_on && left <= 0))
        VIEW_DIRTY(rt_view);
    watch_sig = sig;
    watch_left = left;
}

static void title(void *c)
{
    static char line[40] D;
    char *p = line;
    const char *m = said();
    if (m) {
        for (int k = 0; k < 32 && m[k]; k++)
            *p++ = m[k] >= 0x20 && m[k] < 0x7F ? m[k] : ' ';
        rt_said++;
    } else if (rt_held < 0 || rt_held >= RL_N) {
        const char *t = "TRACK ROUTING";
        while (*t)
            *p++ = *t++;
        int n = rt_pat_cur;                     /* v0.644: whose routes these are, as PTN names it (A01..H16); */
        if (n >= 0 && n < 128) {                /* none shown while the pattern playing is not known */
            int k = n % 16 + 1;
            *p++ = ' ';
            *p++ = (char)('A' + n / 16);
            *p++ = (char)('0' + k / 10);
            *p++ = (char)('0' + k % 10);
        }
    } else {
        const char *t = "ROUTE ";
        while (*t)
            *p++ = *t++;
        p = put_num(p, rt_held + 1);
        *p++ = ' ';
        *p++ = 'T';
        *p++ = 'O';
        for (int u = 0; u < RL_N; u++)
            if (rt_mask[rt_held] >> u & 1) {
                *p++ = ' ';
                p = put_num(p, u + 1);
            }
    }
    *p = 0;
    TEXT(c, MSG_FONT, 64, 58, 2, "%s", line);
    FILL(c, 0, RL_TITLE_Y, 127, 63, -1);
}

int rt_draw(void *view, void *c)
{
    if (view != rt_view)
        return LAYER_DRAW(view, c);
    if (!planned)
        replan();
    CLEAR(c, 0, 1);
    title(c);
    for (int t = 0; t < RL_N; t++)
        box_draw(c, t);
    rl_draw(&plan, rt_held, c);
    page_marks(c, 1);                                   /* v0.645: the FX page's second page */
    if (msg && NOW - msg_at < 1500u) {                  /* a refusal, a second: over the middle */
        /* v0.642: between the rows as they are now (19 .. 35: the boxes 9 rows tall) */
        FILL(c, 33, 21, 94, 33, 0);
        for (int x = 34; x <= 93; x++) {
            SET_PIXEL(c, x, 21, 1);
            SET_PIXEL(c, x, 33, 1);
        }
        for (int y = 22; y <= 32; y++) {
            SET_PIXEL(c, 33, y, 1);
            SET_PIXEL(c, 94, y, 1);
        }
        TEXT(c, MSG_FONT, 64, 24, 2, "%s", msg);
    } else if (msg) {
        msg = 0;
    }
    return 1;
}

/* the keys: a [TRIG] pressed while another is held routes the held track to it; UP and DOWN
 * (stock's pages) do nothing; the rest are stock's (NO closes) */
#define EV_CODE(e) (*(const u32 *)((const char *)(e) + 12))
#define EV_FLAGS(e) (*(const u32 *)((const char *)(e) + 16))
int rt_key(void *view, void *ev)
{
    if (view != rt_view)
        return LAYER_KEY(view, ev);
    u32 code = EV_CODE(ev), fl = EV_FLAGS(ev);
    if (code >= 25 && code <= 40) {
        int t = (int)code - 25;
        if ((fl & 1) && !(fl & 8)) {                    /* pressed */
            if (rt_held < 0) {
                rt_held = t;
            } else if (t != rt_held) {
                const char *why = toggle(rt_held, t);
                if (why) {
                    msg = why;
                    msg_at = NOW;
                    rt_refused++;
                }
            }
        } else if (!(fl & 1) && t == rt_held) {
            rt_held = -1;
        }
        VIEW_DIRTY(view);
        return 1;
    }
    if (code == 11 || code == 14)
        return 1;
    return LAYER_KEY(view, ev);
}

/* the [TRIG] lights: held, its targets; nothing held, the tracks that feed others dim */
void rt_leds(void *view, u32 a, u32 b)
{
    LAYER_LEDS(view, a, b);
    if (view != rt_view)
        return;
    u32 leds = LEDS();
    for (int t = 0; t < RL_N; t++) {
        u32 col = LED_OFF;
        if (rt_held >= 0)
            col = t == rt_held ? LED_ACTIVE : rt_mask[rt_held] >> t & 1 ? LED_ON : LED_OFF;
        else if (rt_mask[t])
            col = LED_DIM;
        LED(leds, 26u + (u32)t, 2, col);
    }
}

void rt_leds_thunk(void *sub, u32 a, u32 b)             /* the +104 interface's entry */
{
    rt_leds((char *)sub - 104, a, b);
}

/* the SETUP menu's builder, before its first TRACK item (route_hooks.S rt_menu_first; v0.640 added it at
 * the end): ROUTE AUDIO TO..., the TRACK section's first item, made as TRACK LAYERING's is (its managers,
 * our name and action) */
void rt_menu_add(void *menu)
{
    fn_t f[4];
    for (int i = 0; i < 4; i++) {
        f[i].p = f[i].p2 = 0;
        f[i].mgr = f[i].fn = 0;
    }
    f[0].p = NEW(1);
    f[0].mgr = NAME_MGR;
    f[0].fn = (u32)rt_name_fn;
    void **cap = (void **)NEW(4);
    *cap = menu;
    f[1].p = cap;
    f[1].mgr = OPEN_MGR;
    f[1].fn = (u32)rt_open;
    f[2].p = NEW(1);
    f[2].mgr = DOTS_MGR;
    f[2].fn = DOTS_FN;
    void *item = NEW(0x54);
    ITEM_CTOR(item, &f[0], &f[1], &f[2], &f[3], SECTION_TRACK, 8);
    ((void (*)(void *, void *))(*(void ***)menu)[2])(menu, item);
    for (int i = 3; i >= 0; i--)
        FN_DTOR(&f[i]);
}
