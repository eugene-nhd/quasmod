/* The SYN pages of our machines on the ColdFire: PERC (type 5, docs/perc.md),
 * RESONATOR (6) and CZ (7); and the names on the Monomachine effects' filter pages (v0.632,
 * docs/mfx.md).
 *
 * The layout is Tonverk's Wavefinder page (User Manual OS 1.4.1, p. 94), on a screen of
 * the same size, drawn with our own widgets: encoders A..D are a strip above a picture,
 * E..H a strip below it, and each control is its label with a small indicator, not a
 * dial. (Waverider, type 5 until v0.11, drew its wave there; PERC draws its machine's
 * name.) `docs/waverider-m7-pages.md`, "M8.1".
 *
 * Entered from `wr_grid` (dnfw.waverider.pages) in place of the stock grid
 * `0x40017428(view, canvas)`, on one of our tracks only. It keeps the grid's own
 * tail: the level meter on the left (`view->vtable[184]`) and the page dots on
 * the right (`0x4006598a`). The encoders, the value line in the header, p-locks
 * and SAVE/LOAD are untouched: they go through the page descriptor's record ids,
 * which stay WaveTone's.
 *
 * Coordinates are the canvas's own: 128 x 64, y counting up from the bottom
 * edge (the SYN page's blits place cell row 0 at y 34..51). The header takes
 * the top ten rows, the level meter and track box the left 18 columns.
 *
 * One subject: drawing the page. What the controls are is `wr_gen.h`, generated
 * from dnfw.waverider.pages.
 */
#include "wr_gen.h"
#include "../sampler/slice_select.h"
#include "transpose_preview.h"

typedef unsigned int u32;
typedef unsigned char u8;

#define GET_VALUE  ((int (*)(void *, u32, u8 *))0x4006538E)   /* (view, id, &flag) */
#define SET_PIXEL  ((void (*)(void *, int, int, int))0x40113B90)  /* (canvas, x, y, on) */
#define TEXT       ((void (*)(void *, u32, int, int, int, const char *, ...))0x4011545C)
#define PAGE_COUNT ((int (*)(void *))0x400173CA)
#define PAGE_DOTS  ((void (*)(void *, void *, int, int, int))0x4006598A)
#define IS_DIRTY   ((int (*)(void *))0x4011D2F4u)               /* screen: a redraw due? */
#define SET_DIRTY  ((void (*)(void *))0x4011D2FEu)              /* screen: ask for one */
#define FRAMES_NOW (*(volatile u32 *)0x4058E8D4u)               /* 1,500 a second */
#define REC_REDRAW 60u                                          /* the recorder's: 25 a second */
#define PH_REDRAW 40u                                           /* v0.40: a playhead's, 37 a second at most */
#define FONT       0x44507ED8u                                  /* the grid's label font */
#define CENTRED    2                                            /* TEXT flag: x is the centre */

/* a parameter record: +8 min, +12 max, +16 default (TUN1: 0x400, 0x7c00, 0x4000) */
#define RECORD(id) ((const int *)(0x401F7F94u + 60u * (id)))

/* W2: the record's name pointers, as every stock reader takes them (0x401f7f94 +
 * 60 id, then +0x28 the long name, +0x30 the short one: getLongName 0x400365c8,
 * getShortName 0x400372da, and the eleven places that read +0x30 directly, among
 * them the LFO destination list's row label 0x40105b72) */
#define NAME_LONG(id)  (*(const char **)(0x401F7F94u + 60u * (id) + 0x28u))
#define NAME_SHORT(id) (*(const char **)(0x401F7F94u + 60u * (id) + 0x30u))
#define KIT_POINTER (*(unsigned char *volatile *)0x800052A0u)
#define UI_TRACK    (*(volatile u8 *)0x42431A6Cu)

/* the strips: four columns of 25 across x 22..121 */
#define COL0  22
#define COLW  25
#define TOP_LABEL_Y 46
#define TOP_BAR_Y   43
#define BOT_BAR_Y   9
#define BOT_LABEL_Y 1
#define BAR_HALF    10

/* the wave, and the position bar under it */
#define WAVE_X  24
#define WAVE_CY 28
#define WAVE_AMP 11
#define POS_Y   15
#define CURSOR_Y (POS_Y - 2)    /* the LFO's position cursor: under the bar (owner) */
#define MARK    3

#define WR_WIDTH 96              /* the picture's width, from WAVE_X */

/* is the active track one of ours? (pages.is_wr's test: the active track's sound,
 * [0x800052a0] + 52 + 1163 t, has machine type 5..12 at +0xDE) -> 1 PERC,
 * 2 RESONATOR, 3 CZ, 4..8 the sample machines (types 8..12, docs/sampler.md), 0 none */
static int wr_active(void)
{
    u8 t = UI_TRACK;
    unsigned char *kit = KIT_POINTER;
    if (t > 15 || !kit)
        return 0;
    signed char m = (signed char)kit[52u + 1163u * t + 0xDEu];
    return m >= 5 && m <= WR_TYPES_LAST ? m - 4 : 0;   /* v0.19: 13 SLICE; v0.26: the Monomachine's 14.. */
}

/* v0.22: the LFOs' destination list (0x4003951e) asks each of the track's 101 slots'
 * record for its modulation mask (0x400dc30e) and lists it if the LFO's bit is set. On a
 * track of ours, a WaveTone record our machine does not use (its name made "-" by
 * wr_names) answers 0, and is left out of the list. Every other record, and every other
 * track, as stock. */
#define STOCK_MASK ((u32 (*)(u32))0x400DC30Eu)
u32 wr_lfo_mask(u32 rec)
{
    if (rec >= 238u && rec <= 262u && wr_active()) {
        const char *sh = NAME_SHORT(rec);
        if (sh && sh[0] == '-' && sh[1] == 0)
            return 0;
    }
    return STOCK_MASK(rec);
}

/* TYPE's value (0..0x7f00) -> the machine, as the DSP reads it (dnfw.perc.program) */
static int perc_of(int v)
{
    v >>= 8;
    if (v < 0) v = 0;
    if (v > 127) v = 127;
    return (v * PERC_N) >> 7;
}

/* the machine the PERC page last read from TYPE (GET_VALUE, as the page draws it). v0.11
 * read the sound's target array instead, and on the instrument that did not follow TYPE:
 * every machine kept one set of names. */
static int perc_seen __attribute__((section(".data"))) = 0;

/* v0.35: the names follow the ACTIVE track's TYPE, read from its sound in the kit (the value
 * word at +0x14 + 2 slot, as smp_quant reads and the setter writes it). perc_seen alone was
 * the last PERC page drawn: on a stock page (the LFO's), TRK to another PERC track left the
 * first track's names on the DEST list and the header (B10, a tester, v0.30+). The page
 * draw still reads its own view's TYPE (GET_VALUE). */
static int perc_type(void)
{
    u8 t = UI_TRACK;
    unsigned char *kit = KIT_POINTER;
    if (t > 15 || !kit)
        return perc_seen;
    return perc_of((int)*(volatile unsigned short *)(kit + 52u + 1163u * t + 0x14u + 2u * PERC_TYPE_SLOT));
}

/* While the active track is one of ours, WaveTone's records carry our names, so the LFO
 * and modulation destination lists, the LFO page's DEST field, the header's parameter
 * line and our own page all say what the record does on this machine; as soon as it is
 * not, the stock pointers go back. On a PERC track the parameters' names follow TYPE
 * (perc_short / perc_long). Only the two name pointers of the records in wr_named_ids are
 * written, and only on a change. The table is in RAM, and ACR0 (0x4007e020, set at
 * 0x40000564) leaves 0x40000000-0x47ffffff writable: its W bit is clear. */
static const char *stock_long[WR_NAMED] __attribute__((section(".data")));
static const char *stock_short[WR_NAMED] __attribute__((section(".data")));
static int names_on __attribute__((section(".data"))) = -1;

static void wr_names(void)
{
    int on = wr_active();
    int key = on == 1 ? 16 + perc_type() : on;   /* PERC: one set of names a machine */
    if (key == names_on)
        return;
    extern void smp_formats(int kind);
    smp_formats(on);                            /* v0.15: the sample machines' value text */
    for (int k = 0; k < WR_NAMED; k++) {
        u32 id = wr_named_ids[k];
        if (names_on < 0) {                     /* the first call: keep the stock pointers */
            stock_long[k] = NAME_LONG(id);
            stock_short[k] = NAME_SHORT(id);
        }
        const char *l = on ? wr_named_long[on - 1][k] : 0;
        const char *sh = on ? wr_named_short[on - 1][k] : 0;
        if (on == 1)
            for (int j = 0; j < 8; j++)
                if (perc_param_ids[j] == id) {
                    l = perc_longs[perc_long[key - 16][j]];
                    sh = perc_short[key - 16][j];
                }
        NAME_LONG(id) = l ? l : stock_long[k];
        NAME_SHORT(id) = sh ? sh : stock_short[k];
    }
    names_on = key;
}

/* v0.632, the Monomachine effects in the filter slot (src/dnfw/mfx/pages.py): while the active
 * track's filter is one of them (types 6.., the byte at sound+0xDF), Multi-Mode's and the filter
 * envelope's records carry that effect's names; the stock pointers go back when it is not. The
 * same mechanism as wr_names, on records it does not touch (PING's, v0.4..v0.44). */
static const char *mfx_stock_long[MFX_NAMED] __attribute__((section(".data")));
static const char *mfx_stock_short[MFX_NAMED] __attribute__((section(".data")));
static int mfx_on __attribute__((section(".data"))) = -2;   /* -2: not yet run */

/* -> which of mfx_filters the active track's filter is (0..MFX_SETS-1), or -1 */
static int mfx_active(void)
{
    u8 t = UI_TRACK;
    unsigned char *kit = KIT_POINTER;
    if (t > 15 || !kit)
        return -1;
    signed char f = (signed char)kit[52u + 1163u * t + 0xDFu];
    for (int k = 0; k < MFX_SETS; k++)
        if (f == mfx_filters[k])
            return k;
    return -1;
}

/* v0.633: and the value each shows as it turns. B and D are the envelope's DEC and REL, whose
 * format is a time ending in INF at 127; on an effect they are plain values, ATK's and SUS's
 * format (0x400e2ecc: the value, 0..127), as the effect's other controls are */
#define FORMAT(id) (*(void **)(0x401F7F94u + 60u * (id) + 0x34u))
#define FORMAT_PLAIN ((void *)0x400E2ECCu)
static const unsigned char mfx_fmt_ids[2] = {46, 48};
static void *mfx_stock_fmt[2] __attribute__((section(".data")));

static void mfx_names(void)
{
    int on = mfx_active();
    if (on == mfx_on)
        return;
    for (int k = 0; k < MFX_NAMED; k++) {
        u32 id = mfx_named_ids[k];
        if (mfx_on == -2) {                     /* the first call: keep the stock pointers */
            mfx_stock_long[k] = NAME_LONG(id);
            mfx_stock_short[k] = NAME_SHORT(id);
        }
        const char *l = on >= 0 ? mfx_named_long[on][k] : 0;
        const char *sh = on >= 0 ? mfx_named_short[on][k] : 0;
        NAME_LONG(id) = l ? l : mfx_stock_long[k];
        NAME_SHORT(id) = sh ? sh : mfx_stock_short[k];
    }
    for (int k = 0; k < 2; k++) {
        u32 id = mfx_fmt_ids[k];
        if (mfx_on == -2)
            mfx_stock_fmt[k] = FORMAT(id);
        FORMAT(id) = on >= 0 ? FORMAT_PLAIN : mfx_stock_fmt[k];
    }
    extern void mfx_dtim_fine(int filter);
    extern void mfx_color_controls(int filter);
    mfx_color_controls(on >= 0 ? mfx_filters[on] : -1);
    mfx_dtim_fine(on >= 0 ? mfx_filters[on] : -1);
    mfx_on = on;
}

/* v0.633 (owner, 2026-11-20: "take the UI from the already existing Monomachine instruments
 * ... it does not need to show an ADSR"): the FLTR pages of a track whose filter is one of the
 * effects drawn as the Monomachine's screen (md_page.c mfx_page_draw), from the stubs at the
 * stock draws' entries (mfx_hooks.S): page 1 is page id 12, page 2 13 (the view's +136, as the
 * stock draw reads it before the response curve). -> 1 drawn; 0, and the stock draw runs (any
 * other track, any other page, or no Machinedrum graphics in RAM) */
static void *method(void *obj, int offset);
int mfx_page_shown __attribute__((section(".data"))) = 0;   /* v0.640: the effect's FLTR page drawn last (fmt.c) */
int mfx_fltr_draw(void *view, void *canvas, int page)
{
    if (mfx_active() < 0)
        return 0;
    if (((int (*)(void *))method(view, 136))(view) != (page ? 13 : 12))
        return 0;
    mfx_page_shown = page;
    mfx_names();                                /* the effect's names, before they are drawn */
    extern int mfx_page_draw(void *view, void *canvas, int fx, int page);
    if (!mfx_page_draw(view, canvas, mfx_active(), page))
        return 0;
    int n = PAGE_COUNT(view);
    if (n > 1)
        PAGE_DOTS(view, canvas, n, page, 7);
    return 1;
}

/* v0.22: the UI loop's draw of its screen (0x4011d32a(screen, canvas), at 0x4002e4ca),
 * then, while it is up, the RECORDER over all of it (rec.c, smp_page.c) */
#define SCREEN_DRAW ((void (*)(void *, void *))0x4011D32Au)
void *wr_screen_obj __attribute__((section(".data"), aligned(4))) = 0;   /* v0.30: its views (rec.c) */
u32 wr_draws __attribute__((section(".data"), aligned(4))) = 0;   /* v0.40: the screen's draws (smp_page.c) */
/* v0.642 (owner, 2026-11-25: "when just that FX menu is opened, it's stated just at the top: instead of just FX,
 * it says Master FX"): the [FX] page's title is its page record's name (page 16 of the 37 at 0x42432c00, 44
 * bytes each, the name a std::string at +4: the title getters, 0x40063f56 and 0x400177b2, copy it each draw).
 * Once its text is "FX" it is made "MASTER FX" by stock's std::string constructor, in place (the old one is
 * left as it was: a few bytes, once) */
#define PAGE_NAME_FX (0x42432C00u + 44u * 16u + 4u)
#define STR_CTOR ((void (*)(void *, const char *, void *))0x401CE69Eu)
int wr_fx_named __attribute__((section(".data"), aligned(4))) = 0;
/* noinline: wr_screen stays the short hop to stock's draw it has been (test_waverider_mod: its call within
 * 128 bytes) */
static __attribute__((noinline)) void fx_title(void)
{
    const char *t = *(const char *const *)PAGE_NAME_FX;
    u32 a = (u32)t;
    if (a < 0x40000000u || a >= 0x48000000u)
        return;                                 /* not made yet: the next draw */
    wr_fx_named = 1;
    if (t[0] == 'F' && t[1] == 'X' && t[2] == 0) {
        char alloc = 0;
        STR_CTOR((void *)PAGE_NAME_FX, "MASTER FX", &alloc);
        wr_fx_named = 2;
    }
}

void wr_screen(void *screen, void *canvas)
{
    wr_screen_obj = screen;
    wr_draws++;
    if (!wr_fx_named)
        fx_title();
    extern int rec_visible(void);
    extern void rec_screen_draw(void *canvas);
    extern int slc_visible(void);
    extern void slc_draw(void *canvas);
    extern int smp_fb_visible(void);
    extern void smp_fb_draw(void *canvas, int samp);
    extern int smp_samp_of(int track);
    extern int smp_list_on_screen(void);
    extern volatile u8 smp_d_owner;
    extern void smp_list_draw(void *canvas);
    SCREEN_DRAW(screen, canvas);
    smp_d_owner = 0xff;
    extern int sn_up(void);
    if (sn_up()) {                              /* v0.54: the stock NAME screen: nothing of ours over it */
        return;
    }
    extern int tn_visible(void);                /* v0.61: TUNING (csrc/sampler/tune.c) */
    extern void tn_draw(void *canvas);
    extern void tn_kb_draw(void *canvas);
    if (tn_visible())
        tn_draw(canvas);
    else if (rec_visible())
        rec_screen_draw(canvas);
    else if (slc_visible())
        slc_draw(canvas);
    else if (smp_fb_visible())                  /* v0.25: the folder browser (ASSIGN SAMPLE) */
        smp_fb_draw(canvas, smp_samp_of(UI_TRACK));
    else if (smp_list_on_screen())                /* v0.25: the sample list, over the title bar too */
        smp_list_draw(canvas);
    else {
        tn_kb_draw(canvas);                     /* KB SETUP's H slot, when KB SETUP is on top */
        extern void rt_fx_hint(void *canvas);   /* v0.645: the FX page's page marks (route.c) */
        rt_fx_hint(canvas);
    }
}

/* the UI loop's redraw test, as stock (and the names kept current, once a loop; and
 * v0.15: the sample link's +Drive copy loaded once the device is up) */
extern void smp_boot(void);

int wr_poll(void *screen)
{
    extern void rec_poll(void);
    extern int rec_visible(void);
    extern void jmp_poll(void);
    extern void smp_er_poll(void);
    smp_er_poll();                              /* v0.39: ERASE MOD DATA, a step a pass (erase.c) */
    smp_boot();
    jmp_poll();                                 /* DIRECT JUMP's setting, read and written (csrc/jump) */
    rec_poll();
    wr_names();
    mfx_names();
    /* the RECORDER's meter and state move: a redraw asked for as stock asks (the dirty
     * byte), 25 times a second. v0.15..v0.19 answered 1 here without setting the byte:
     * the loop then pushed its other buffer undrawn (0x4011d32a draws only when the byte
     * is set), and the page flashed between the last two screens it had (owner, v0.19) */
    static u32 rec_next __attribute__((section(".data"))) = 0;
    extern void slc_poll(void);
    extern int slc_visible(void);
    extern int slc_busy(void);
    slc_poll();
    static int slc_was __attribute__((section(".data"))) = 0;
    int slc = slc_visible() || slc_busy();      /* v0.23: SLICE's menus, and their notes */
    extern int smp_wants_redraw(void);          /* v0.25: a sample page's moving playhead */
    extern int smp_overlay_dirty;               /* v0.25: the sample list and the browser */
    extern int slc_state;                       /* v0.25: a SLICE/GRID menu opening or moving */
    static int slc_last __attribute__((section(".data"))) = 0;   /* on is drawn at once, not */
    {                                           /* BUG-09: the live semitone preview changed */
        static u32 tr_sig __attribute__((section(".data"))) = 0;
        u32 sig = tp_signature((u32)screen);
        if (sig != tr_sig) {
            tr_sig = sig;
            if (wr_active() > 0 || mfx_active() >= 0)
                smp_overlay_dirty = 1;
        }
    }
    if (smp_overlay_dirty || slc_state != slc_last) {            /* at the next redraw tick */
        smp_overlay_dirty = 0;
        slc_last = slc_state;
        SET_DIRTY(screen);
    }
    if ((rec_visible() || slc || slc_was) && (int)(FRAMES_NOW - rec_next) >= 0) {
        rec_next = FRAMES_NOW + REC_REDRAW;
        SET_DIRTY(screen);
        slc_was = slc;                          /* once more after it closes: the page again */
    }
    /* v0.40: a sample page's playhead (and SLICE / GRID's playing slice): redrawn as soon as
     * its column moves (smp_page.c), 37 a second at most; v0.25..v0.39: 25 a second, and
     * not at all once the page had gone 1.2 s undrawn (the owner: the marker lagged) */
    static u32 ph_next __attribute__((section(".data"))) = 0;
    if (smp_wants_redraw() && (int)(FRAMES_NOW - ph_next) >= 0) {
        ph_next = FRAMES_NOW + PH_REDRAW;
        SET_DIRTY(screen);
    }
    return IS_DIRTY(screen);
}

static void *method(void *obj, int offset)
{
    return *(void **)(*(char **)obj + offset);
}

/* the pool's names: the sample link's (csrc/sampler/link.c) once a pool has been sent,
 * the built-in test sounds until then; 0 for a slot the pool does not hold (K from 1) */
extern int smp_count(void);
extern const char *smp_name(int k);

void wr_page_draw(void *view, void *canvas)
{
    int page = ((int (*)(void *))method(view, 132))(view);
    int kind = wr_active();
    int smp = SMP_IDX(kind) >= 0;   /* a sample machine's */
    if (page < 0 || page >= (smp ? 2 : WR_PAGES))
        page = 0;
    wr_names();
    if (kind == WR_FX_KIND) {                   /* v0.640: the FX machine's page (md_page.c) */
        extern int fx_page_draw(void *view, void *canvas);
        /* The FX page already draws LEV. Stock's left meter would cover
         * the track, octave and FX > THRU labels. Keep it on fallback only. */
        if (!fx_page_draw(view, canvas)) {
            TEXT(canvas, FONT, 64, 30, CENTRED, "FX: ROUTE TRACKS IN (SETUP)");
            ((void (*)(void *, void *, int))method(view, 184))(view, canvas, 0);
        }
        return;
    }
    if (smp) {                                  /* the DT2's SRC pages 1 and 2 (v0.22: the recorder is FUNC + VOICE) */
        extern void smp_page_draw(void *view, void *canvas, int kind, int wave);
        smp_page_draw(view, canvas, kind, page == 1);
        ((void (*)(void *, void *, int))method(view, 184))(view, canvas, 0);
        int n = PAGE_COUNT(view);
        if (n > 1)
            PAGE_DOTS(view, canvas, n, page, 7);
        return;
    }
    /* quasmod 1.0: no Machinedrum or Monomachine page. No track has a retired type (LOAD makes them ONESHOTs),
     * so nothing else comes here; were it to, the stock grid's tail is drawn and nothing of ours. */
    ((void (*)(void *, void *, int))method(view, 184))(view, canvas, 0);
}
