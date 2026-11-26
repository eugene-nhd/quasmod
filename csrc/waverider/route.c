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

/* the record, into the half link.c does not read, then flipped */
static void build(void)
{
    u8 order[RL_N];
    u32 done = 0;
    for (int n = 0; n < RL_N; n++) {           /* every source before its targets */
        int pick = -1;
        for (int t = 0; t < RL_N && pick < 0; t++) {
            if (done >> t & 1)
                continue;
            int ready = 1;
            for (int s = 0; s < RL_N; s++)
                if (!(done >> s & 1) && s != t && rt_mask[s] >> t & 1)
                    ready = 0;
            if (ready)
                pick = t;
        }
        for (int t = 0; t < RL_N && pick < 0; t++)   /* (a loop: never, rt_toggle refuses them) */
            if (!(done >> t & 1))
                pick = t;
        order[n] = (u8)pick;
        done |= 1u << pick;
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

/* the project's routes (tune.c: loaded, NEW, reset): each kept that a track could have made */
void rt_load(const u16 *m)
{
    u16 k[RL_N];
    for (int s = 0; s < RL_N; s++)
        k[s] = 0;
    for (int s = 0; s < RL_N; s++)
        for (int t = 0; t < RL_N; t++)
            if (m && m[s] >> t & 1 && t != s && bits(k[s]) < RL_MAX_OUT && !reaches(k, t, s))
                k[s] |= (u16)(1u << t);
    for (int s = 0; s < RL_N; s++)
        rt_mask[s] = k[s];
    build();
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
static int planned D = 0;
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

/* S -> T added or taken away. -> 0, or why not ("MAX 5", "LOOP", "FULL") */
static const char *toggle(int s, int t)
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

/* the item's action (its functor's invoker): TRACK LAYERING's own, the view it makes in route mode */
void rt_open(void *anydata)
{
    pending = 1;
    rt_held = -1;
    msg = 0;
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

/* rec.c smp_ui_pop, a key with no overlay of ours up: 1 when it is taken */
int rt_fx_key(u32 code, int down, int func)
{
    extern void *wr_screen_obj;
    if (code != K_FX || !down || func || !wr_screen_obj || !screen_has(FX_PAGE_VT))
        return 0;
    nav_menu[25] = (u32)wr_screen_obj;
    nav_cap = nav_menu;
    nav_any = &nav_cap;
    rt_shortcuts++;
    rt_open(&nav_any);
    return 1;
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
        build();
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
    BOX(c, x0, y0, 12, RL_BOX_H, &empty, t == rt_held ? 1 : 4, 1);   /* 1 filled (inverted), 4 its outline */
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

static void title(void *c)
{
    static char line[40] D;
    char *p = line;
    if (rt_held < 0 || rt_held >= RL_N) {
        const char *t = "TRACK ROUTING";
        while (*t)
            *p++ = *t++;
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
