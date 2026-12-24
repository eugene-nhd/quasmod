/* VA4's panel (notes/VA4.md BATCH 1; the table: dnfw.va4.layout ui_rows, wr_gen.h's VA4_UI lines).
 *
 * On a VA4 track (the VA's type, this firmware) stock records show VA4's settings: the FLTR page's Multimode TYPE
 * (filter 2's type), FLTR DEL BASE WDTH, AMP DEL HOLD and LFO3's (2026-12-24, layout 2: FX BR SRR OVER are stock's
 * again; their six went to LFO3's low bytes, under its MULT WAVE and MODE too, the marker under MODE). Most hold a
 * second, hidden value in their word's low byte:
 *  - a turn moves the knob's value and keeps the hidden one (stock's write would clear it);
 *  - the hidden ones have knobs of their own on VA4's pages (pages.c: FLTR, AMP, LFO), which turn and p-lock them.
 *    (Until 2026-12-20 FUNC + turn moved the hidden one, and the value shown with FUNC held was it: both gone, the
 *    owner's "things that should get their own control or page should".)
 * Lists (filter 2's type, a destination) step one a click; a MIDI CC lands on the nearest. */
#include "wr_gen.h"

typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

#define D __attribute__((section(".data")))
#define NOW (*(volatile u32 *)0x4058E8D4u)
#define UI_TRACK (*(volatile u8 *)0x42431A6Cu)
#define KIT (*(volatile u32 *)0x800052A0u)
#define SOUND(t) ((u8 *)(KIT + 52u + 1163u * (u32)(t)))
#define SOUND_TYPE 0xDE
#define SOUND_VALUES 0x14
#define RECORD_FMT(id) (*(void **)(0x401F7F94u + 60u * (id) + 0x34u))
#define KNOB_FRESH 150u

extern int smp_knob_d;
extern u32 smp_knob_at;

static int row_of_slot(int slot)
{
    for (int k = 0; k < VA4_UI_N; k++)
        if (va4_ui_slot[k] == slot)
            return k;
    return -1;
}

static int top_of(int kind)
{
    return kind == VA4_K_SHAPE ? 11 : kind == VA4_K_F2TYPE ? 6 : kind == VA4_K_FORK ? 24 : 127;
}

static int dest_at(int v)                       /* the list's place of an A4 number (the nearest above) */
{
    for (int i = 0; i < VA4_NDEST; i++)
        if (va4_dest[i] == v)
            return i;
    return 0;
}

/* one step of a KIND value V the way DIR goes */
static int step(int kind, int v, int dir)
{
    dir = dir > 0 ? 1 : dir < 0 ? -1 : 0;
    if (kind == VA4_K_DEST) {
        int i = dest_at(v) + dir;
        i = i < 0 ? 0 : i >= VA4_NDEST ? VA4_NDEST - 1 : i;
        return va4_dest[i];
    }
    v += dir;
    int top = top_of(kind);
    return v < 0 ? 0 : v > top ? top : v;
}

/* a hidden byte V of KIND turned DELTA counts (pages.c, slide.c): a list one item a click, a number by the counts */
int va4_step(int kind, int v, int delta)
{
    if (kind == VA4_K_SHAPE || kind == VA4_K_DEST || kind == VA4_K_F2TYPE || kind == VA4_K_FORK) {
        for (int i = delta < 0 ? -delta : delta; i > 0; i--)    /* DELTA values (va4_list_turn's count) */
            v = step(kind, v, delta);
        return v;
    }
    v += delta;
    return v < 0 ? 0 : v > 127 ? 127 : v;
}

/* 2026-12-22 (Eugene: "put some distance between each value"): a list's turn counted in detents, a few a value, as
 * the VA's own choices (fmt.c FSC_DETENTS) and the sample machines' (CHOICE_DETENTS) since v0.26. A pause, a turn
 * back or another knob (KEY) starts the count again; a fast turn's item carries several detents and counts them all.
 * -> the values to move (0: not yet); a number (not a list) moves by DELTA as before */
#define VA4_LIST_DETENTS 4                      /* up to 12 values: the shapes, filter 2's types */
#define VA4_LONG_DETENTS 2                      /* longer lists: the destinations, the tuning fork */
static int lt_acc D = 0;
static int lt_key D = -1;
static u32 lt_at D = 0;
int va4_list_turn(int key, int kind, int delta)
{
    if (kind != VA4_K_SHAPE && kind != VA4_K_DEST && kind != VA4_K_F2TYPE && kind != VA4_K_FORK)
        return delta;
    int need = kind == VA4_K_SHAPE || kind == VA4_K_F2TYPE ? VA4_LIST_DETENTS : VA4_LONG_DETENTS;
    u32 now = NOW;
    if (lt_key != key || now - lt_at > 3000u || (lt_acc > 0 && delta < 0) || (lt_acc < 0 && delta > 0))
        lt_acc = 0;
    lt_key = key;
    lt_at = now;
    lt_acc += delta;
    int n = lt_acc / need;                      /* (toward 0: the remainder kept) */
    lt_acc -= n * need;
    return n;
}

/* a jump (a MIDI CC, a far knob move): a list's nearest value to where the 0..127 value lands */
static int land(int kind, int c)
{
    if (kind == VA4_K_DEST) {
        int i = (c * VA4_NDEST) >> 7;
        return va4_dest[i >= VA4_NDEST ? VA4_NDEST - 1 : i];
    }
    int top = top_of(kind);
    return c > top ? top : c;
}

/* from smp_quant (csrc/sampler/fmt.c), a VA4 sound S's write of VALUE over OLD0 to SLOT -> the word to write, or -1
 * (not VA4's: as before) */
int va4_force_slot D = -1;                     /* pages.c: a hidden byte's write (the word as it says) */
int va4_force_word D = 0;

int va4_quant(u8 *s, int slot, int old0, int value)
{
    (void)s;
    if (slot == va4_force_slot)
        return va4_force_word;                  /* (the setter clamps the value to its record's range first: a word
                                                   with the high byte at the top and a hidden byte would not pass) */
    int k = row_of_slot(slot);
    if (k < 0)
        return -1;
    int hk = va4_ui_hi[k], lk = va4_ui_lo[k];
    int oh = (old0 >> 8) & 0xFF, ol = old0 & 0xFF, nh = (value >> 8) & 0xFF;
    int fresh = smp_knob_d && NOW - smp_knob_at <= KNOB_FRESH;
    if (hk == VA4_K_DEST || hk == VA4_K_F2TYPE) {
        int d = nh - oh;
        if (!d)
            return old0;
        int h;
        if (fresh && d >= -8 && d <= 8) {       /* a knob's turn: a few detents a value (va4_list_turn) */
            extern int va4_list_turn(int key, int kind, int delta);
            int n = va4_list_turn(0x100 + slot, hk, smp_knob_d);
            if (!n)
                return old0;
            h = oh;
            for (int i = n < 0 ? -n : n; i > 0; i--)
                h = step(hk, h, n);
        } else
            h = land(hk, nh);
        return (h << 8) | ol;
    }
    if (lk == VA4_K_NONE)
        return -1;                              /* (none now: every row with a knob byte of VA4's has a hidden one) */
    return (value & 0xFF00) | ol;               /* the knob's value; the hidden one kept */
}

static void put(char *b, const char *s)
{
    int i = 0;
    for (; s[i] && i < 6; i++)
        b[i] = s[i];
    b[i] = 0;
}

static void num(char *b, int v)
{
    char t[6];
    int n = 0, neg = v < 0;
    if (neg) v = -v;
    do { t[n++] = (char)('0' + v % 10); v /= 10; } while (v && n < 5);
    int i = 0;
    if (neg) b[i++] = '-';
    while (n) b[i++] = t[--n];
    b[i] = 0;
}

void va4_show(int kind, int v, char *b)
{
    switch (kind) {
    case VA4_K_SHAPE: put(b, va4_shape_name[v > 11 ? 11 : v]); break;
    case VA4_K_F2TYPE: put(b, va4_f2_name[v > 6 ? 6 : v]); break;
    case VA4_K_FORK: put(b, va4_fork_name[v > 24 ? 0 : v]); break;   /* t44: the tuning fork */
    case VA4_K_DEST: put(b, va4_dest_name[dest_at(v)]); break;
    case VA4_K_BIP:
        if (v == 64) put(b, "0");
        else { if (v > 64) { b[0] = '+'; num(b + 1, v - 64); } else num(b, v - 64); }
        break;
    default: num(b, v);
    }
}

static void fmt(int k, int v, char *b)
{
    va4_show(va4_ui_hi[k], (v >> 8) & 0xFF, b);
}
#define F(k) static void va4_f##k(int v, char *b) { fmt(k, v, b); }
F(0) F(1) F(2) F(3) F(4) F(5) F(6) F(7) F(8) F(9) F(10) F(11) F(12) F(13)
static void (*const va4_fns[])(int, char *) = {va4_f0, va4_f1, va4_f2, va4_f3, va4_f4, va4_f5, va4_f6, va4_f7,
                                                va4_f8, va4_f9, va4_f10, va4_f11, va4_f12, va4_f13};
_Static_assert(sizeof va4_fns / sizeof va4_fns[0] == VA4_UI_N, "one formatter a VA4 record");
static void *va4_stock_fmt[VA4_UI_N] D;
static int va4_saved D = 0;

/* from smp_formats (fmt.c), when the active track's machine changes: VA4's formatters on a VA4 track, stock's
 * otherwise */
void va4_formats(int on)
{
    if (!va4_saved) {
        for (int k = 0; k < VA4_UI_N; k++)
            va4_stock_fmt[k] = RECORD_FMT(va4_ui_rid[k]);
        va4_saved = 1;
    }
    for (int k = 0; k < VA4_UI_N; k++)                /* (t44: a "stock" knob, LFO1's MULT, keeps stock's) */
        RECORD_FMT(va4_ui_rid[k]) = on && va4_ui_hi[k] != VA4_K_STOCK ? (void *)va4_fns[k] : va4_stock_fmt[k];
}
