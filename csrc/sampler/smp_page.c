/* The sample machines' SRC page, after the Digitakt II's own (v0.15, docs/sampler.md).
 *
 *   ONESHOT, GRID: the top row's four widgets (TUNE, PLAY, the dotted box, SAMP), the
 *   sample's waveform across the middle with its markers, and the bottom row's labels.
 *   WERP, STRETCH, REPITCH: the two rows of widgets and labels, as the DT2 draws them.
 *
 * Drawn with our own widgets in the DT2's shapes (its widget classes are not in the DN2):
 * the bipolar box, the play-mode icon, the dotted empty box, the SAMP box (an inverted
 * bank letter and the slot), the knob, the fader, the segment ring and the bars.
 * Page 2, the recorder (smp_rec_draw): REC, SRC, THRS on top, RLEN and DEST below.
 *
 * Entered from page.c's wr_page_draw for a sample machine's track; page.c then draws the
 * stock grid's own tail (the level meter on the left and the page dots).
 *
 * Canvas: 128 x 64, y counting up from the bottom. The cells are the stock grid's:
 * columns at x 25 + 26 k, 24 wide; widgets in y 34..51 (top) and 7..24 (bottom), their
 * labels at y 27 and 0.
 */
#include "wr_gen.h"
#include "slice_select.h"
#include "slice_view.h"
#include "sample_actions.h"

typedef unsigned int u32;
typedef unsigned char u8;
typedef unsigned short u16;

#define GET_VALUE ((int (*)(void *, u32, u8 *))0x4006538E)
#define SET_PIXEL ((void (*)(void *, int, int, int))0x40113B90)
#define BLIT      ((void (*)(void *, u32, int, int, int))0x401157FC)
#define TEXT      ((void (*)(void *, u32, int, int, int, const char *, ...))0x4011545C)
#define FONT      0x44507ED8u
#define RECORD_FMT(id) (*(void **)(0x401F7F94u + 60u * (id) + 0x34u))   /* v0.35: its value text */
#define LABEL_FONT 0x40291760u                  /* the stock grid's 4 x 5 label font: the DT2's labels' */
/* the stock grid's label text (0x40115668, as 0x4006448a calls it for each cell's name):
 * (canvas, font, x, y, align 1 centred, frame 0 none, width template 0, format, ...) */
#define LABEL_TEXT ((void (*)(void *, u32, int, int, int, int, const char *, const char *, ...))0x40115668u)
#define LABEL(c, x, y, fmt, ...) LABEL_TEXT((c), LABEL_FONT, (x), (y), 1, 0, 0, fmt, __VA_ARGS__)
#define CENTRED   2
#define RECORD(id) ((const int *)(0x401F7F94u + 60u * (id)))
extern int smp_values_held(void);                /* v0.35: SYN held long: the pages show their values (rec.c) */
#define NAME_SHORT(id) (*(const char **)(0x401F7F94u + 60u * (id) + 0x30u))
#define SMP_MAIN_VIEW (*(volatile u32 *)0x44647980u)
#define SMP_UI_TRACK ((u32 (*)(u32))0x4003EFDEu)
#define SMP_UI_TRANSPOSE ((int (*)(u32))0x40050A1Eu)
#define SMP_UI_WORD(a) (*(volatile u32 *)(a))
#define SMP_UI_BYTE(a) (*(volatile u8 *)(a))

#define CELL_X(k) (21 + 26 * (k))         /* v0.20: the DT2's centres, 33 + 26 k (its own screen, measured) */
#define TOP_Y 34
#define BOT_Y 7

extern int smp_count(void);
extern int smp_slot_empty(int k);
extern int smp_lstate;                  /* link.c: 0 idle, 4 done, else loading */
extern const char *smp_name(int k);
extern const u8 *smp_overview(int k);    /* 100 column peaks, 0..255 (link.c, v0.16) */
extern const u8 *smp_slices(int k, int *n);   /* v0.19: SLICE's starts as columns (link.c) */
extern int smp_slice_end_col(int k, int j);   /* and an edited slice's end (-1: not known) */
static int end_x(int k, int j, int next, int x0, int w)  /* slice J's end on the strip, else NEXT */
{
    int e = k < 0 ? -1 : smp_slice_end_col(k, j);
    return e < 0 ? next : x0 + e * (w - 1) / (100 - 1);
}

static void on(void *c, int x, int y) { SET_PIXEL(c, x, y, 1); }

static void hline(void *c, int x0, int x1, int y, int dotted)
{
    for (int x = x0; x <= x1; x++)
        if (!dotted || ((x - x0) & 1) == 0)
            on(c, x, y);
}

static void vline(void *c, int x, int y0, int y1, int dotted)
{
    if (y0 > y1) { int t = y0; y0 = y1; y1 = t; }
    for (int y = y0; y <= y1; y++)
        if (!dotted || ((y - y0) & 1) == 0)
            on(c, x, y);
}

/* a rectangle with its corners cut (the DT2's rounded boxes), solid or dotted */
static void box(void *c, int x0, int y0, int x1, int y1, int dotted)
{
    hline(c, x0 + 1, x1 - 1, y0, dotted);
    hline(c, x0 + 1, x1 - 1, y1, dotted);
    vline(c, x0, y0 + 1, y1 - 1, dotted);
    vline(c, x1, y0 + 1, y1 - 1, dotted);
}

static void fill(void *c, int x0, int y0, int x1, int y1)
{
    for (int y = y0; y <= y1; y++)
        hline(c, x0, x1, y, 0);
}

/* the 3x5 glyphs (src/dnfw/font3x5.json), lit or cut out of a filled area */
static void glyph(void *c, int x, int y, char ch, int lit)
{
    for (int k = 0; smp_glyph_chars[k]; k++)
        if (smp_glyph_chars[k] == ch) {
            for (int r = 0; r < 5; r++)
                for (int b = 0; b < 3; b++)
                    if (smp_glyph[k][r] & (4 >> b))
                        SET_PIXEL(c, x + b, y + 4 - r, lit);
            return;
        }
}

/* a control's 0..top value, as the DSP reads it (dnfw.sampler.program.ctl), and its top */
static int value(void *view, u32 id, int *top)
{
    u8 flag;
    int v = GET_VALUE(view, id, &flag) >> 8;
    const int *r = RECORD(id);
    int lo = r[2] >> 8, t = (r[3] >> 8) - lo;
    v -= lo;
    if (top)
        *top = t;
    return v < 0 ? 0 : v > t ? t : v;
}

/* v0.48: STRT, LEN, LOOP's place across W, from the whole word (0..120.00 in 1/256, fmt.c
 * smp_fine), as the DSP reads it (dnfw.sampler.program.ctl_pos) */
static int pos_x(void *view, u32 id, int w)
{
    u8 flag;
    int v = GET_VALUE(view, id, &flag);
    v = v < 0 ? 0 : v > 0x7800 ? 0x7800 : v;
    return v * w / 0x7800;
}

static int widget_of(u32 id, int kind)
{
    if (kind == SMP_GRID_KIND && id == SMP_GRID_ID)
        return W_BARS;                          /* GRID: the slice count, drawn as bars */
    if ((kind == SMP_GRID_KIND || kind == SMP_SLICE_KIND) && id == SMP_SLEN_ID)
        return W_KNOB;
    if (kind == SMP_SMEAR_KIND && id != SMP_SAMP_ID && id != SMR_LEV_ID && id != SMR_TUNE_ID)
        return W_KNOB;                          /* ep/stretch, SMEAR (RIFT v0.16): its controls are knobs (TUNE, SAMP, LEV as every machine's) */
    for (int k = 0; k < SMP_WIDGETS; k++)
        if (smp_widget_ids[k] == id)
            return smp_widget_kind[k];
    return W_NONE;
}

/* a small sine from the CZ page's table: x in 1/256 turn -> -127..127 */
static int sin256(int x)
{
    static const signed char q[17] = {0, 12, 25, 37, 49, 60, 71, 81, 90, 98, 106, 112, 117,
                                      122, 125, 126, 127};
    x &= 255;
    int s = x < 128 ? 1 : -1;
    x &= 127;
    int i = x < 64 ? x : 128 - x;               /* 0..64 */
    int a = q[i >> 2], b = q[(i >> 2) + (i < 64 ? 1 : 0)];
    return s * (a + (b - a) * (i & 3) / 4);
}

/* v0.20: the widgets in the DT2's own geometry, measured from its SRC page (OS 1.17 in
 * the emulator, digikit): a cell is 26 wide, centred at X + 12; a widget 17 rows tall from
 * Y; its label 7 below, in the 4 x 5 label font. */

/* Registered OS 1.17 SRC symbols, read from the supplied 128 x 64 panel capture.
 * Each bit is one pixel. The first row is the top and bit zero is the left edge. */
static void icon_rows(void *c, int x, int top, const u32 *rows, int height)
{
    for (int row = 0; row < height; row++) {
        u32 bits = rows[row];
        for (int col = x; bits; col++, bits >>= 1)
            if (bits & 1u) on(c, col, top - row);
    }
}

static const u32 play_full[4][15] = {
    {0, 0x10001, 0x10001, 0x10001, 0x10001, 0x10011, 0x10019, 0x1fffd, 0x10019, 0x10011, 0x10001, 0x10001, 0x10001, 0x10001, 0},
    {0x80, 0xc0, 0x7ee, 0x8c1, 0x881, 0x1c801, 0x14801, 0xc801, 0x14801, 0x14801, 0x811, 0x831, 0x77e, 0x30, 0x10},
    {0x10, 0x30, 0x77e, 0x831, 0x811, 0x1c801, 0x4801, 0x1c801, 0x4801, 0x4801, 0x881, 0x8c1, 0x7ee, 0xc0, 0x80},
    {0, 0x10001, 0x10001, 0x10001, 0x10001, 0x11001, 0x13001, 0x17fff, 0x13001, 0x11001, 0x10001, 0x10001, 0x10001, 0x10001, 0},
};

static const u32 play_mini[4][9] = {
    {0, 0x10001, 0x10011, 0x10019, 0x1fffd, 0x10019, 0x10011, 0x10001, 0},
    {0x80, 0xc0, 0x1c7ee, 0x148c1, 0xc891, 0x14831, 0x1477e, 0x30, 0x10},
    {0x10, 0x30, 0x1c77e, 0x4831, 0x1c891, 0x48c1, 0x47ee, 0xc0, 0x80},
    {0, 0x10001, 0x11001, 0x13001, 0x17fff, 0x13001, 0x11001, 0x10001, 0},
};

static const u32 segment_mode_full[4][13] = {
    {0x4001, 0, 0x4001, 0, 0x4011, 0x18, 0x5ffd, 0x18, 0x4011, 0, 0x4001, 0, 0x4001},
    {0x4001, 0x100, 0x4181, 0xfd8, 0x5185, 0x1104, 0x4005, 0xe24, 0x5265, 0xef8, 0x5261, 0x1220, 0x4001},
    {0x4001, 0x40, 0x40c1, 0xdf8, 0x50c5, 0x1044, 0x5005, 0x1104, 0x5185, 0xfd8, 0x4181, 0x100, 0x4001},
    {0x4001, 0, 0x4001, 0, 0x4401, 0xc00, 0x5ffd, 0xc00, 0x4401, 0, 0x4001, 0, 0x4001},
};

static const u32 segment_mode_mini[4][5] = {
    {0x1c801, 0x14008, 0xcbfd, 0x14008, 0x14801},
    {0x1c841, 0x141e8, 0xca45, 0x14204, 0x149f9},
    {0x1c821, 0x4178, 0x1ca25, 0x4204, 0x49f9},
    {0x1c801, 0x4100, 0x1cbfd, 0x4100, 0x4801},
};

static const u32 segment_full[3][13] = {
    {0x3fce, 0x401f, 0x509f, 0x401f, 0x3fce, 0, 0, 0, 0x7742, 0x4443, 0x7722, 0x1412, 0x7717},
    {0x39ce, 0x43e1, 0x53e5, 0x43e1, 0x39ce, 0, 0, 0, 0x7242, 0x1343, 0x7222, 0x5212, 0x7717},
    {0x39fe, 0x7c01, 0x7c85, 0x7c01, 0x39fe, 0, 0, 0, 0x1d08, 0x150c, 0x1c88, 0x1448, 0x1c5c},
};

static const u32 segment_mini[3][5] = {
    {0x208, 0xa0, 0x2e8, 0xa0, 0x208},
    {0x404, 0x110, 0x5f4, 0x110, 0x404},
    {0x1001, 0x404, 0x17fd, 0x404, 0x1001},
};

static const u32 bars_full[4][12] = {
    {0x7fff, 0x7fff, 0x7fff, 0, 0, 0, 0, 0x80, 0xc0, 0x80, 0x80, 0x1c0},
    {0x7f7f, 0x7f7f, 0x7f7f, 0, 0, 0, 0, 0x1c0, 0x100, 0x1c0, 0x40, 0x1c0},
    {0x7777, 0x7777, 0x7777, 0, 0, 0, 0, 0x140, 0x140, 0x1c0, 0x100, 0x100},
    {0x5555, 0x5555, 0x5555, 0, 0, 0, 0, 0x1c0, 0x140, 0x1c0, 0x140, 0x1c0},
};

static const u32 bars_mini[4][3] = {
    {0x7fff, 0x7fff, 0x7fff},
    {0x7f7f, 0x7f7f, 0x7f7f},
    {0x7777, 0x7777, 0x7777},
    {0x5555, 0x5555, 0x5555},
};

static void w_play(void *c, int x, int y, int mode, int compact, int segment)
{
    if (segment) {
        if (compact) icon_rows(c, x + 4, y + 6, segment_mode_mini[mode], 5);
        else icon_rows(c, x + 5, y + 14, segment_mode_full[mode], 13);
    } else {
        if (compact) icon_rows(c, x + 4, y + 8, play_mini[mode], 9);
        else icon_rows(c, x + 4, y + 15, play_full[mode], 15);
    }
}

/* v0.51 (impbox: "the tuning display could probably also just use the WAVETONE's display"; the
 * owner's photos of WaveTone's Osc1 Tune, the same record 238): a ruler that scrolls under a fixed
 * centre tick, a pixel a semitone: the octave's number every 12 (-5..5), a dot every 3 between,
 * the value itself in the label while turned (7.22). v0.20..v0.50 showed the DT2's box with the
 * whole semitones in it */
static void glyph_in(void *c, int x, int y, char ch, int xa, int xb)   /* a glyph cut at xa..xb */
{
    for (int k = 0; smp_glyph_chars[k]; k++)
        if (smp_glyph_chars[k] == ch) {
            for (int r = 0; r < 5; r++)
                for (int b = 0; b < 3; b++)
                    if ((smp_glyph[k][r] & (4 >> b)) && x + b >= xa && x + b <= xb)
                        SET_PIXEL(c, x + b, y + 4 - r, 1);
            return;
        }
}

static void w_bipolar(void *c, int x, int y, int word, u32 id, int compact)
{
    int cx = x + 12, x0 = cx - 10, x1 = cx + 10, y0 = y + !compact, y1 = y + (compact ? 8 : 15);
    box(c, x0, y0, x1, y1, 0);
    if (!compact) vline(c, cx, y1 - 2, y1 - 1, 0);
    else SET_PIXEL(c, cx, y1, 0);
    if (!compact) vline(c, cx, y0 + 1, y0 + 2, 0);
    else SET_PIXEL(c, cx, y0, 0);
    const int *r = RECORD(id);
    int d = word - (r[2] + r[3]) / 2;           /* from the middle, in 1/256 semitone */
    int s0 = (d >> 8) - 11;
    for (int s = s0; s <= s0 + 23; s++) {
        if (s < -60 || s > 60)
            continue;
        int q = s * 256 - d;
        int px = cx + (q + (q >= 0 ? 128 : -128)) / 256;
        if (s % 12 == 0) {
            int n = s / 12;
            glyph_in(c, px - 1, y + (compact ? 2 : 6), (char)('0' + (n < 0 ? -n : n)), x0 + 1, x1 - 1);
            if (n < 0)
                glyph_in(c, px - 5, y + (compact ? 2 : 6), '-', x0 + 1, x1 - 1);
        } else if (s % 3 == 0 && px > x0 && px < x1)
            SET_PIXEL(c, px, y + (compact ? 2 : 6), 1);
    }
}

static void w_empty(void *c, int x, int y, int compact)
{
    int cx = x + 12;                            /* the DT2's empty place: a dotted square */
    for (int k = -7; k <= 7; k += 2) {
        on(c, cx + k, y);
        on(c, cx + k, y + (compact ? 8 : 16));
    }
    for (int r = 1; r < (compact ? 8 : 16); r += 2) {
        on(c, cx - 8, y + r);
        on(c, cx + 8, y + r);
    }
}

static void w_samp(void *c, int x, int y, int slot, int compact)
{
    /* the DT2's SAMP: a box 22 x 15, its left seven columns filled with the bank letter
     * cut out, the slot's number on the right */
    int cx = x + 12, x0 = cx - 10, x1 = cx + 10, y0 = y + !compact, y1 = y + (compact ? 8 : 15);
    hline(c, x0 + 1, x1 - 1, y0, 0);
    hline(c, x0 + 1, x1 - 1, y1, 0);
    vline(c, x1, y0 + 1, y1 - 1, 0);
    fill(c, x0, y0 + 1, x0 + 6, y1 - 1);
    /* the bank letter, cut out: the DT2's flat-topped A */
    static const unsigned char bank[5] = {7, 5, 7, 5, 5};        /* rows top..bottom, bit 2 = left */
    for (int r = 0; r < 5; r++)
        for (int b = 0; b < 3; b++)
            if (bank[r] & (4 >> b))
                SET_PIXEL(c, x0 + 2 + b, y + (compact ? 6 : 10) - r, 0);
    if (slot == 0) {                            /* OFF: two dashes */
        glyph(c, cx + 0, y + (compact ? 2 : 6), '-', 1);
        glyph(c, cx + 4, y + (compact ? 2 : 6), '-', 1);
        return;
    }
    char d[4];
    int n = 0;
    if (slot >= 100) d[n++] = '0' + slot / 100;
    if (slot >= 10) d[n++] = '0' + slot / 10 % 10;
    d[n++] = '0' + slot % 10;
    int gx = cx + 2 - 2 * (n - 1);
    for (int k = 0; k < n; k++)
        glyph(c, gx + 4 * k, y + (compact ? 2 : 6), d[k], 1);
}

/* v0.47: the RECORDER's INTO, smaller than SAMP's (the owner: "shorter and slightly less
 * wide"): a box 20 x 11 (SAMP's 21 x 15), its left six columns filled with the bank letter cut out */
static void w_samp_small(void *c, int x, int y, int slot)
{
    int cx = x + 12, x0 = cx - 9, x1 = cx + 10, y0 = y + 3, y1 = y + 13;
    hline(c, x0 + 1, x1 - 1, y0, 0);
    hline(c, x0 + 1, x1 - 1, y1, 0);
    vline(c, x1, y0 + 1, y1 - 1, 0);
    fill(c, x0, y0 + 1, x0 + 5, y1 - 1);
    static const unsigned char bank[5] = {7, 5, 7, 5, 5};
    for (int r = 0; r < 5; r++)
        for (int b = 0; b < 3; b++)
            if (bank[r] & (4 >> b))
                SET_PIXEL(c, x0 + 2 + b, y + 10 - r, 0);
    if (slot == 0) {
        glyph(c, cx + 0, y + 6, '-', 1);
        glyph(c, cx + 4, y + 6, '-', 1);
        return;
    }
    char d[4];
    int n = 0;
    if (slot >= 100) d[n++] = '0' + slot / 100;
    if (slot >= 10) d[n++] = '0' + slot / 10 % 10;
    d[n++] = '0' + slot % 10;
    int gx = cx + 2 - 2 * (n - 1);
    for (int k = 0; k < n; k++)
        glyph(c, gx + 4 * k, y + 6, d[k], 1);
}

/* the DT2's knob: a circle of radius 8 (its own pixels, by row from the centre) */
static const signed char knob_x[9][2] = {
    {8, 8}, {8, 8}, {8, 8}, {7, 7}, {7, 7}, {6, 6}, {5, 5}, {3, 4}, {0, 2}};

static void w_knob_ring(void *c, int cx, int cy)
{
    for (int r = 0; r <= 8; r++) {
        int a = knob_x[r][0], b = knob_x[r][1];
        for (int k = a; k <= b; k++) {
            on(c, cx - k, cy + r); on(c, cx + k, cy + r);
            on(c, cx - k, cy - r); on(c, cx + k, cy - r);
        }
    }
}

static void w_knob_at(void *c, int x, int y, int v, int top, int dotted)
{
    int cx = x + 12, cy = y + 8;
    w_knob_ring(c, cx, cy);
    int ang = 160 + v * 192 / (top ? top : 1);  /* 7 o'clock .. 5 o'clock, clockwise */
    /* the pointer: a line from the centre, 7 long (at 7:30, five steps on the diagonal,
     * as the DT2's); dotted, every other point of it */
    int ex = (sin256(ang) * 7 + (sin256(ang) < 0 ? -63 : 63)) / 127;
    int ey = (sin256(ang + 64) * 7 + (sin256(ang + 64) < 0 ? -63 : 63)) / 127;
    int dx = ex < 0 ? -ex : ex, dy = ey < 0 ? -ey : ey, sx = ex < 0 ? -1 : 1, sy = ey < 0 ? -1 : 1;
    int err = dx - dy, px = 0, py = 0;
    for (int k = 0; k < 16; k++) {
        if (!dotted || !(k & 1))
            on(c, cx + px, cy + py);
        if (px == ex && py == ey)
            break;
        int e2 = 2 * err;
        if (e2 > -dy) { err -= dy; px += sx; }
        if (e2 < dx) { err += dx; py += sy; }
    }
}

static void w_fader(void *c, int x, int y, int v, int top)
{
    /* the DT2's level fader: a 9 x 17 outline, filled from the bottom; two marks at its top */
    int cx = x + 12, x0 = cx - 4, x1 = cx + 4;
    hline(c, x0 + 1, x1 - 1, y, 0);
    hline(c, x0 + 1, x1 - 1, y + 16, 0);
    vline(c, x0, y + 1, y + 15, 0);
    vline(c, x1, y + 1, y + 15, 0);
    vline(c, cx - 2, y + 2, y + 14, 1);
    vline(c, cx + 2, y + 2, y + 14, 1);
    int h = top ? v * 13 / top : 0;
    if (h > 13) h = 13;
    if (h > 0)
        fill(c, cx - 2, y + 2, cx + 2, y + 1 + h);
}

/* a level as the DT2's ONESHOT shows it on its bottom row: a pill, filled to the value */
static void w_pill(void *c, int x, int y, int v, int top)
{
    int x0 = x + 4, x1 = x + 20, y0 = y, y1 = y + 4;
    box(c, x0, y0, x1, y1, 0);
    int w = v * (x1 - x0 - 3) / (top ? top : 1);
    if (v) fill(c, x0 + 2, y0 + 2, x0 + 1 + w, y1 - 2);
}

static void w_seg(void *c, int x, int y, int idx, int compact)
{
    if (compact) icon_rows(c, x + 6, y + 4, segment_mini[idx], 5);
    else icon_rows(c, x + 5, y + 14, segment_full[idx], 13);
}

static void w_bars(void *c, int x, int y, int idx, int compact)
{
    if (compact) icon_rows(c, x + 5, y + 13, bars_mini[idx], 3);
    else icon_rows(c, x + 5, y + 13, bars_full[idx], 12);
}

static int steps_index(int v, const unsigned char *steps)
{
    int k = 0;
    while (k < 7 && v >= steps[k])
        k++;
    return k;
}

/* v0.22, GRID's and SLICE's own widgets, as the DT2 draws them: SLCE a keyboard while
 * NOTE picks the slice, else the slice's number; LEN the slices it plays on, under a
 * bracket; GRID a grid of four squares (its count is in the header as it turns) */
/* 5 x 9 numeric glyphs used for the selected slice and slice length. */
static void slice_number(void *c, int cx, int y, int n)
{
    static const u8 digits[10][9] = {
        {14, 17, 17, 17, 21, 17, 17, 17, 14},
        {4, 12, 20, 4, 4, 4, 4, 4, 31},
        {14, 17, 1, 1, 14, 16, 16, 16, 31},
        {14, 17, 1, 1, 6, 1, 1, 17, 14},
        {2, 6, 10, 10, 18, 31, 2, 2, 2},
        {31, 16, 16, 16, 30, 1, 1, 17, 14},
        {6, 8, 16, 16, 30, 17, 17, 17, 14},
        {31, 1, 1, 2, 2, 2, 4, 4, 4},
        {14, 17, 17, 17, 14, 17, 17, 17, 14},
        {14, 17, 17, 17, 15, 1, 1, 2, 12},
    };
    int count = n >= 10 ? 2 : 1;
    int left = cx - (count == 2 ? 5 : 2);
    for (int digit = 0; digit < count; digit++) {
        const u8 *glyph = digits[count == 2 && !digit ? n / 10 : n % 10];
        for (int row = 0; row < 9; row++)
            for (int col = 0; col < 5; col++)
                if (glyph[row] & (16 >> col)) on(c, left + digit * 6 + col, y + 8 - row);
    }
}

static void w_slce(void *c, int x, int y, int s)
{
    int cx = x + 12;
    if (s <= 0) {                               /* NOTE: three white keys, two black */
        fill(c, cx - 5, y + 3, cx - 4, y + 13);
        fill(c, cx + 4, y + 3, cx + 5, y + 13);
        vline(c, cx, y + 3, y + 13, 0);
        vline(c, cx - 3, y + 3, y + 7, 0);
        vline(c, cx + 3, y + 3, y + 7, 0);
        vline(c, cx - 1, y + 3, y + 7, 0);
        vline(c, cx + 1, y + 3, y + 7, 0);
        return;
    }
    vline(c, cx - 8, y + 1, y + 15, 1);
    on(c, cx - 6, y + 15); on(c, cx - 6, y + 13);
    hline(c, cx - 6, cx - 5, y + 14, 0);
    slice_number(c, cx, y + 3, s);
}

static void w_slen(void *c, int x, int y, int n)
{
    int cx = x + 12;
    hline(c, cx - 7, cx + 7, y + 14, 1);
    vline(c, cx - 8, y + 13, y + 15, 0);
    vline(c, cx + 8, y + 13, y + 15, 0);
    on(c, cx - 7, y + 14); on(c, cx + 7, y + 14);
    slice_number(c, cx, y + 3, n);
}

/* v0.25: GRID's icon as the DT2 draws it: the slice count as a grid of cells (2: 2 x 1,
 * 4: 2 x 2, 8: 4 x 2, 16: 4 x 4, 32: 8 x 4, 64: 8 x 8) in a 16 x 16 square */
static void w_gridicon(void *c, int x, int y, int n)
{
    int cx = x + 12, cols = 1, rows = 1;
    while (cols * rows < n) {
        if (cols <= rows) cols *= 2; else rows *= 2;
    }
    int w = 16 / cols, h = 16 / rows, x0 = cx - 7, y0 = y + 1;
    for (int r = 0; r < rows; r++)
        for (int k = 0; k < cols; k++) {
            int a = x0 + k * w, b = y0 + r * h;
            fill(c, a, b, a + w - 2, b + h - 2);
        }
}

/* v0.27: a p-locked control drawn as stock draws it, its cell inverted (owner's photo: a
 * trig held, its locked parameters lit). The stock getter's flag (0x4006538e's third
 * argument) is what the stock grid (0x40017498) tests to draw a cell highlighted. The
 * canvas, as 0x40113b90 reads it: +4 width, +8 height, +12 words a column, +16 the bits
 * (a column's words, bit 31 - (y & 31) of word y >> 5). */
static int locked(void *view, u32 id)
{
    u8 flag = 0;
    if (!id)
        return 0;
    (void)GET_VALUE(view, id, &flag);
    return flag != 0;
}

/* Clip once. The canvas stores two vertical 32-bit words per column.
 * Invert a partial or full word at a time. Keep rows 54 through 63 intact. */
static void invert(void *c, int x0, int y0, int x1, int y1)
{
    const int *cv = (const int *)c;
    u32 *bits = (u32 *)cv[4];
    if (x0 < 0) x0 = 0;
    if (y0 < 0) y0 = 0;
    if (x1 >= cv[1]) x1 = cv[1] - 1;
    if (y1 >= cv[2]) y1 = cv[2] - 1;
    if (y1 > 53) y1 = 53;
    if (x0 > x1) return;
    while (y0 <= y1) {
        int end = y0 | 31;
        if (end > y1) end = y1;
        u32 mask = (0xffffffffu >> (y0 & 31)) & (0xffffffffu << (31 - (end & 31)));
        u32 *p = bits + x0 * cv[3] + (y0 >> 5);
        int remaining = x1 - x0;
        for (;;) {
            *p ^= mask;
            if (!remaining--) break;
            p += cv[3];
        }
        y0 = end + 1;
    }
}

/* v0.48 (impbox: "no numbers show below [the knob] when moving or locking parameter values
 * on the sample based machines"): as stock's pages, the control a knob has just turned (a
 * value or, with a trig held, its lock) shows its value in its label's place for a second;
 * with SYN held, every control's (v0.35). CELL_I is the cell being drawn: knob A..H's place */
#define VALUE_SHOW 1500u                        /* a second of frames */
static int cell_i __attribute__((section(".data"))) = -1;
static int shows(int i)
{
    extern int smp_knob_code;
    extern u32 smp_knob_at;
    return smp_values_held() || (i >= 0 && smp_knob_code == i + 1
                                 && *(volatile u32 *)0x4058E8D4u - smp_knob_at < VALUE_SHOW);
}

/* one cell: its widget at (X, Y) and, LABELLED, its label under it */
/* a control's value text as its record writes it */
static void val_text(void *view, u32 id, char *vb)
{
    u8 flag;
    ((void (*)(int, char *))RECORD_FMT(id))(GET_VALUE(view, id, &flag), vb);
}

static void cell(void *c, void *view, int kind, u32 id, int x, int y, int labelled, int pill)
{
    int top, v, w = id ? widget_of(id, kind) : W_EMPTY;
    if (id)
        v = value(view, id, &top);
    else
        v = top = 0;
    const char *label = id ? NAME_SHORT(id) : "";
    int sliced = kind == SMP_GRID_KIND || kind == SMP_SLICE_KIND;
    if (sliced && id == SMP_SLICE_ID)
        w_slce(c, x, y, smp_slice_number(v));
    else if (sliced && id == SMP_SLEN_ID)
        w_slen(c, x, y, (v >> 1) + 1);
    else if (kind == SMP_GRID_KIND && id == SMP_GRID_ID) {
        int gi = v / 24;
        w_gridicon(c, x, y, smp_grids[gi > 4 ? 4 : gi]);
    }
    else if (w == W_BIPOLAR) {
        u8 bflag;
        w_bipolar(c, x, y, GET_VALUE(view, id, &bflag), id, !labelled);
    }
    else if (w == W_PLAY)
        w_play(c, x, y, v * 4 / 128, !labelled, id == SMP_MODE_ID);
    else if (w == W_EMPTY)
        w_empty(c, x, y, !labelled);
    else if (w == W_SAMP)
        w_samp(c, x, y, v, !labelled);
    else if (w == W_KNOB) {
        /* LOOP's pointer dotted while PLAY does not loop, as the DT2 draws it */
        int mode = kind == SMP_KIND0 && id == SMP_LOOP_ID ? value(view, SMP_PLAY_ID, 0) * 4 / 128 : 1;
        w_knob_at(c, x, y, v, top, mode != 1 && mode != 2);
    }
    else if (w == W_FADER) {
        if (pill)
            w_pill(c, x, y, v, top);
        else
            w_fader(c, x, y, v, top);
    } else if (w == W_SEG)
        w_seg(c, x, y, steps_index(v, smp_seg_steps), 0);    /* v0.18: a segment, 1/32 .. 1/8 */
    else if (w == W_BARS)
        w_bars(c, x, y, steps_index(v, smp_bars_steps), 0);
    extern int smp_values_held(void);
    if (labelled && id && shows(cell_i)) {      /* v0.35: SYN held (v0.48: or just turned): the value, as the record's */
        char vb[32];                            /* formatter writes it for the header (O14) */
        vb[0] = 0;
        val_text(view, id, vb);
        vb[6] = 0;
        LABEL(c, x + 12, y - 7, "%s", vb);
    } else if (labelled && id)
        LABEL(c, x + 12, y - 7, "%.4s", label);
    if (locked(view, id))
        invert(c, x - 1, labelled ? y - 8 : y - 1, x + 24, labelled ? y + 19 : y + 9);
}

/* v0.20: RESONATOR's and CZ's first pages (page.c), as the Elektron grid: eight knobs at
 * the DT2's centres, each its label under it; an empty place (id 0) is left empty */
void smp_knob_page(void *view, void *c, const unsigned short *ids, const char *const *labels,
                   const char *const *texts)
{
    for (int i = 0; i < 8; i++) {
        int x = CELL_X(i & 3), y = i < 4 ? TOP_Y : BOT_Y;
        if (!ids[i])
            continue;
        if (texts[i]) {                         /* a choice: its name in a box, as the DT2's */
            int cx = x + 12;
            box(c, cx - 11, y + 3, cx + 11, y + 13, 0);
            LABEL(c, cx, y + 6, "%.5s", texts[i]);
        } else {
            int top, v = value(view, ids[i], &top);
            w_knob_at(c, x, y, v, top, 0);
        }
        if (shows(i)) {                         /* v0.35: SYN held (v0.48: or just turned): the value (O14) */
            char vb[32];
            vb[0] = 0;
            val_text(view, ids[i], vb);
            vb[6] = 0;
            LABEL(c, x + 12, y - 7, "%s", vb);
        } else
            LABEL(c, x + 12, y - 7, "%.5s", labels[i]);
    }
}

/* v0.45: the pages of a machine with a wr_mach_t (De-Pattern's FASCIA, RIFT's ORGAN; ep/va: the VA
 * synth, dnfw.va.machines; page.c sends such a track here): the Elektron grid of smp_knob_page, eight
 * cells at the DT2's centres, each its label under it. A continuous control is the knob; a choice its
 * option's name in a box. A p-locked control's cell is inverted as stock lights it (cell(), above),
 * and with SYN held each label is the value, as the header's formatter writes it (fmt.c). */
void fsc_page_draw(void *view, void *c, int page, int kind)
{
    const wr_mach_t *M = wr_mach_kind(kind);
    if (!M)
        return;
    for (int i = 0; i < 8; i++) {
        int j = M->place ? M->place[8 * page + i] : 8 * page + i;   /* ep/va: -1 an empty place */
        if (j < 0)
            continue;
        if (j >= M->n)
            break;
        u32 id = M->rid[j];
        int x = CELL_X(i & 3), y = i < 4 ? TOP_Y : BOT_Y;
        int top, v = value(view, id, &top), n = M->choices[j], o = 0;
        if (n) {                                /* a choice: its name in a box, as the DT2's */
            int k = top == 127 ? v : (v * 254 + top) / (2 * top), cx = x + 12;
            o = (k * n) >> 7;
            if (o > n - 1)
                o = n - 1;
            box(c, cx - 11, y + 3, cx + 11, y + 13, 0);
            LABEL(c, cx, y + 6, "%.4s", M->choice_box[M->choice_at[j] + o]);
        } else {
            if (top != M->top[j]) {             /* a part of its record's range (the VA's tunes) */
                v += (RECORD(id)[2] >> 8) - M->lo[j];
                top = M->top[j];
                v = v < 0 ? 0 : v > top ? top : v;
            }
            w_knob_at(c, x, y, v, top, 0);
        }
        if (smp_values_held() && n)             /* SYN held: a choice's short name (the header */
            LABEL(c, x + 12, y - 7, "%.4s", M->choice_box[M->choice_at[j] + o]);   /* has it whole) */
        else if (smp_values_held()) {           /* SYN held: the value (O14) */
            char vb[32];
            u8 flag;
            vb[0] = 0;
            ((void (*)(int, char *))RECORD_FMT(id))(GET_VALUE(view, id, &flag), vb);
            vb[6] = 0;
            LABEL(c, x + 12, y - 7, "%s", vb);
        } else
            LABEL(c, x + 12, y - 7, "%.5s", NAME_SHORT(id));
        if (locked(view, id))
            invert(c, x - 1, y - 8, x + 24, y + 19);
    }
}

/* the waveform strip: the slot's sound, peak per column, from X0 across SRC_WAVE_COLUMNS at
 * CY; 0 drawn if the slot is off or empty (a flat dotted line) */
#define SRC_WAVE_COLUMNS 96
extern const signed char *smp_src_contours(int);
extern int smp_slot_fmt(int);
extern void smp_src_mono(void *, const signed char *);
static void waveform(void *c, int slot, int x0, int cy)
{
    /* v0.20: no test sounds any more (gone from the DSP since v0.17): a slot with nothing
     * loaded says so, rather than showing a wave that does not play */
    /* No +Drive scan for the slot the open sample list (or browser) auditions: each detent
     * restarted a whole-sample read behind the list. The overview shows meanwhile; the
     * chosen slot is scanned once the list closes. */
    extern int smp_lst_open, smp_fb_open;
    const signed char *contours = slot >= 1 && !smp_lst_open && !smp_fb_open ? smp_src_contours(slot - 1) : 0;
    if (contours) {
        if (smp_slot_fmt(slot - 1) == 2) {
            for (int i = 0; i < SRC_WAVE_COLUMNS; i++) {
                /* OS 1.17 SRC stereo centers are 16 pixels apart in its 96 x 32 strip. */
                vline(c, x0 + i, cy + 8 + contours[i] * 7 / 127,
                      cy + 8 + contours[SRC_WAVE_COLUMNS + i] * 7 / 127, 0);
                vline(c, x0 + i, cy - 8 + contours[2*SRC_WAVE_COLUMNS + i] * 7 / 127,
                      cy - 8 + contours[3*SRC_WAVE_COLUMNS + i] * 7 / 127, 0);
            }
        } else smp_src_mono(c, contours);
        return;
    }
    const u8 *ov = slot >= 1 ? smp_overview(slot - 1) : 0;
    /* Eugene 2026-12-18 (the first picture shorter, then the scan's taller): as the DT2's
     * SourcePageView (1.17 4010eebc: its waveform record not ready -> 4010f008, a line), a
     * sample whose scan is still to come shows the centre line only, then its one picture.
     * The overview (every 16th frame: its peaks short) only where no scan comes. */
    extern int smp_analysis(int *pct), smp_analysis_slot(void);
    int fmt = slot >= 1 ? smp_slot_fmt(slot - 1) : 0;
    if (ov && (fmt == 1 || fmt == 2) && !(smp_analysis_slot() == slot - 1 && smp_analysis(0) < 0)) {
        hline(c, x0, x0 + SRC_WAVE_COLUMNS - 1, cy, 0);           /* solid, colour 1 (DT2 40112660) */
        return;
    }
    if (!ov) {
        hline(c, x0, x0 + SRC_WAVE_COLUMNS - 1, cy, 1);
        if (smp_lst_open || smp_fb_open)        /* the list over it: the line only, no text cut in half */
            return;
        int bx = x0 + SRC_WAVE_COLUMNS / 2;
        int named = slot >= 1 && slot <= smp_count() && smp_name(slot - 1)[0];
        int loading = named && smp_lstate != 0 && smp_lstate != 4;
        extern u32 smp_walk, smp_walk_total;    /* v0.31: how far the pool's load is */
        static char pc[12] __attribute__((section(".data")));
        if (loading && smp_walk_total) {
            u32 p = smp_walk_total > 0x01000000u ? smp_walk / (smp_walk_total / 100u)
                                                 : smp_walk * 100u / smp_walk_total;
            if (p > 99u)
                p = 99u;
            const char *w = "LOADING ";
            int i = 0;
            while (w[i]) { pc[i] = w[i]; i++; }
            if (p >= 10u)
                pc[i++] = (char)('0' + p / 10u);
            pc[i++] = (char)('0' + p % 10u);
            pc[i++] = '%';
            pc[i] = 0;
        }
        const char *t = slot < 1 ? "OFF" : loading ? (smp_walk_total ? pc : "LOADING") : "EMPTY";
        int hw = 2;                             /* the line cleared under the whole text: 7 px a character at most */
        for (const char *q = t; *q; q++)        /* (v0.31's 49 px fit LOADING, not LOADING 37%) */
            hw += 4;
        for (int y = cy - 4; y <= cy + 4; y++)
            for (int x = bx - hw; x <= bx + hw; x++)
                SET_PIXEL(c, x, y, 0);
        TEXT(c, FONT, bx, cy - 3, CENTRED, "%s", t);
        return;
    }
    /* At the finished scan's scale (Eugene, 2026-12-16: the waveform drew, then redrew with taller
     * peaks): an overview byte is |sample| >> 7, a contour sample >> 8, which smp_src_mono draws
     * x 30 / 254 (15 px at full scale) and the stereo lanes x 7 / 127 about cy -+ 8. The overview
     * holds L's peaks: a stereo slot shows them in both lanes until the scan is in. */
    int st = slot >= 1 && smp_slot_fmt(slot - 1) == 2;
    for (int k = 0; k < SRC_WAVE_COLUMNS; k++) {
        int o = ov[k * 100 / SRC_WAVE_COLUMNS];
        if (st) {
            int h = o * 7 / 255;
            vline(c, x0 + k, cy - 8 - h, cy - 8 + h, 0);
            vline(c, x0 + k, cy + 8 - h, cy + 8 + h, 0);
        } else {
            int h = o * 15 / 255;
            vline(c, x0 + k, cy - h, cy + h, 0);
        }
    }
}

/* The stock dotted marker XORs the trace so it stays legible through a peak. */
static void marker(void *c, int x, int cy, int phase)
{
    const int *cv = (const int *)c;
    u32 *bits = (u32 *)cv[4];
    if (x < 0 || x >= cv[1]) return;
    for (int y = cy - 16 + phase; y <= cy + 15; y += 2)
        bits[x * cv[3] + (y >> 5)] ^= 0x80000000u >> (y & 31);
}

/* v0.25: the playhead, as the DT2 draws it over the strip: a double line where the voice
 * is reading (the DSP sends each track's position every block, link.c), cleared either
 * side so it reads over the wave */
extern int smp_playhead(int t);
#define UI_TRACK (*(volatile u8 *)0x42431A6Cu)

static int ph_was __attribute__((section(".data"))) = -1;         /* the playhead it drew (-1 none) */
/* v0.40 (owner: "the slice machine's on-screen indicators are a little slow to catch up"; the
 * main cause was the voice drawn, link.c's smp_playhead): v0.25..v0.39 asked for a redraw 25
 * times a second while anything played, and took the page as up while drawn in the last
 * 1.2 s (stock redraws an idle page about every 0.4 s, emulator). Now the page is up while
 * the screen's LAST draw drew it (page.c counts the draws), and a redraw is asked for when
 * the column the playhead falls in differs from the one drawn (nothing else on the page is
 * drawn from the position: the playhead, SLICE / GRID's playing-slice bar), 37 a second at
 * most; a still playhead asks for none */
extern u32 wr_draws;
static u32 ph_draw_n __attribute__((section(".data"))) = 0xFFFFFFFFu;   /* wr_draws when last drawn */
static int ph_x0 __attribute__((section(".data"))) = 0, ph_w __attribute__((section(".data"))) = 2;
static int ph_col __attribute__((section(".data"))) = -1;        /* the column drawn (-1 none) */

static int ph_column(int ph)                    /* the playhead's column, or -1 */
{
    return ph < 0 ? -1 : ph_x0 + (int)((unsigned)ph * (unsigned)(ph_w - 2) / POS_ONE);
}

/* the UI loop asks (page.c's wr_poll): the waveform page is up, and its playhead (and the
 * slice it lights) would be drawn elsewhere now */
int smp_wants_redraw(void)
{
    if (ph_draw_n != wr_draws)                  /* the last screen drawn was not the page */
        return 0;
    return ph_column(smp_playhead(UI_TRACK)) != ph_col;
}

static void playhead(void *c, int x0, int w, int cy)
{
    int ph = smp_playhead(UI_TRACK);
    ph_draw_n = wr_draws;
    ph_x0 = x0;
    ph_w = w;
    ph_was = ph;
    ph_col = ph_column(ph);
    if (ph < 0)
        return;
    int x = x0 + (int)((unsigned)ph * (unsigned)(w - 2) / POS_ONE);
    for (int y = cy - SMP_WAVE_AMP - 1; y <= cy + SMP_WAVE_AMP + 1; y++) {
        SET_PIXEL(c, x - 1, y, 0);
        SET_PIXEL(c, x, y, 1);
        SET_PIXEL(c, x + 1, y, 0);
        SET_PIXEL(c, x + 2, y, 1);
        SET_PIXEL(c, x + 3, y, 0);
    }
}

/* the machine box at the left, as the DT2 labels it: SMP over the page number (the stock
 * page draws SYN there; its letters are overwritten in the same 3 x 6 hand) */
/* (noipa: not inlined nor cloned for its constant x, where GCC folds x x words x 4 into a scaled index of 8, a 68020 mode
 * the ColdFire refuses -- cbuild's check caught it on 2026-11-12) */
__attribute__((noipa)) static int pixel(void *c, int x, int y)   /* the canvas's pixel (invert()'s layout) */
{
    const int *cv = (const int *)c;
    const u32 *bits = (const u32 *)cv[4];
    if (x < 0 || y < 0 || x >= cv[1] || y >= cv[2])
        return 0;
    return (bits[x * cv[3] + (y >> 5)] >> (31 - (y & 31))) & 1;
}

static int smp_box_ram(u32 a, u32 bytes)
{
    return a >= 0x40000000u && a <= 0x48000000u - bytes && !(a & 3u);
}

/* The preview is a signed semitone count in MainScreenView. For a saved value,
 * query the currently bound track just as MainScreenView does. Stock takes over
 * the SMP label area throughout the preview and for any nonzero saved value. */
static int smp_stock_track_badge(void)
{
    extern void *wr_screen_obj;
    u32 main = SMP_MAIN_VIEW;
    if (!smp_box_ram(main, 552u) || !wr_screen_obj
        || SMP_UI_WORD(main) != 0x401E02E0u  /* MainScreenView, constructor 0x40060f78 */
        || SMP_UI_WORD(main + 44u) != (u32)wr_screen_obj)
        return 0;
    if (SMP_UI_BYTE(main + 545u))
        return 1;
    u32 context = SMP_UI_WORD(main + 152u);
    if (!smp_box_ram(context, 64u))
        return 0;
    u32 track = SMP_UI_TRACK(context);
    if (!smp_box_ram(track, 44u))
        return 0;
    /* The stock getter returns a byte in d0; its upper bits are unspecified. */
    return (signed char)SMP_UI_TRANSPOSE(track) != 0;
}

static void smp_box_draw(void *c, int filled)
{
    static const char *g[3][6] = {
        {".##", "#..", "##.", ".##", "..#", "##."},             /* S */
        {"#.#", "###", "###", "#.#", "#.#", "#.#"},             /* M */
        {"##.", "#.#", "#.#", "##.", "#..", "#.."},             /* P */
    };
    /* v0.50 (impbox: "holding TRK inverts the track area, but a sample track's text is not
     * inverted"): with TRK held stock draws the box filled and SYN cut out of it. Stock's S is
     * ours, so its first pixel (a gap in S's top row) is the box's ground: lit, the box is
     * filled and SMP is cut out of it as SYN was */
    for (int k = 0; k < 3; k++)
        for (int r = 0; r < 6; r++)
            for (int b = 0; b < 3; b++)
                SET_PIXEL(c, 2 + 4 * k + b, 48 - r, (g[k][r][b] == '#') != filled);
}

/* Stock draws the track transpose and both phases of its blink in the left
 * badge. Only substitute SMP for the normal SYN badge. */
static void smp_transpose_prepare(void *c)
{
    if (!smp_stock_track_badge())
        smp_box_draw(c, pixel(c, 2, 48));
}

/* a small icon for WERP's waveform page, as the DT2 draws its bottom row there */
/* v0.25: the sample list as the DT2's (its manual 9.7): turning SAMP brings it up over the
 * right of the page, and it stays: SAMP (or UP / DOWN) moves through the slots -- the
 * track plays the one outlined, so its [TRIG] previews it -- YES keeps it, NO puts SAMP
 * back as it was, FUNC + YES opens the folder browser (ASSIGN SAMPLE, below). Pushing
 * SAMP keeps it too, and a page key closes it as YES does. Its keys are rec.c's
 * (smp_ui_pop). Long names and folders come from the import tool (link.c's meta). */
extern const char *smp_long_name(int k);
extern int smp_folder_count(void);
extern const char *smp_folder_name(int f);
extern int smp_folder_of(int k);
#define PICKER_ROWS 6
static int picker_first __attribute__((section(".data"))) = 0;

static void picker_reset(int slot)
{
    picker_first = slot >= PICKER_ROWS ? slot - PICKER_ROWS + 1 : 0;
}

#define LIST_IDLE 30000u                         /* FRAMES (~1500 a second): 20 s untouched, it closes */
int smp_lst_open __attribute__((section(".data"))) = 0;
int smp_lst_orig __attribute__((section(".data"))) = 0;   /* SAMP when it came up */
void *smp_list_view __attribute__((section(".data"))) = 0;   /* the page it is on */
static int list_slot __attribute__((section(".data"))) = -1;
static u32 list_at __attribute__((section(".data"))) = 0;
int smp_overlay_dirty __attribute__((section(".data"))) = 0;   /* page.c's wr_poll redraws */

static void slot_name(int k, char *out, int max)   /* SAMP value K (0 OFF) */
{
    const char *n = 0;
    int cnt = smp_count();
    extern int smp_dir_ok;
    if (k <= 0)
        n = "OFF";
    else if (smp_dir_ok && k - 1 >= REC_FIRST && k - 1 < REC_FIRST + 4)
        n = "---";      /* the recorder's own slots (v0.41 named two REC 1, REC 2; v0.57: no names) */
    else if (cnt >= 0 && k <= cnt && !smp_slot_empty(k - 1))
        n = smp_long_name(k - 1);
    if (k > 0 && !(n && n[0]) && !smp_slot_empty(k - 1))
        n = "SAMPLE";                           /* something there, without a name (v0.15's recordings) */
    if (!(n && n[0]))
        n = "---";                              /* the DT2's empty slot */
    int j = 0;
    for (; j < max && n[j]; j++)
        out[j] = n[j];
    out[j] = 0;
}

/* v0.39: a name in W characters, as the DT2's lists: whole if it fits (a file's extension
 * dropped); else its head, "...", its tail (the part a pack's names differ in: v0.38 showed
 * six hi-hats as one "AT BIRDHOUSE HI-HA"); OFF >= 0: the W characters from OFF (the
 * selected row's marquee, below) -> OUT */
static int name_len(const char *n)
{
    int L = 0;
    while (n[L] && L < 64)
        L++;
    for (int e = L - 1; e >= L - 5 && e > 0; e--)
        if (n[e] == '.') {
            char x[5] = {0, 0, 0, 0, 0};
            for (int j = 0; j < 4 && e + 1 + j < L; j++)
                x[j] = (char)(n[e + 1 + j] >= 'a' && n[e + 1 + j] <= 'z' ? n[e + 1 + j] - 32 : n[e + 1 + j]);
            if (L - e - 1 >= 3 && ((x[0] == 'W' && x[1] == 'A' && x[2] == 'V' && !x[3])
                                   || (x[0] == 'A' && x[1] == 'I' && x[2] == 'F' && (!x[3] || x[3] == 'F'))
                                   || (x[0] == 'M' && x[1] == 'P' && x[2] == '3' && !x[3])
                                   || (x[0] == 'F' && x[1] == 'L' && x[2] == 'A' && x[3] == 'C')))
                return e;
            break;
        }
    return L;
}

static void fit_name(const char *n, int w, int off, char *out)
{
    int L = name_len(n), o = 0;
    if (L <= w) {
        for (; o < L; o++)
            out[o] = n[o];
    } else if (off >= 0) {
        if (off > L - w)
            off = L - w;
        for (; o < w; o++)
            out[o] = n[off + o];
    } else {
        int head = (w - 3) / 2 + 1, tail = w - 3 - head;
        for (; o < head; o++)
            out[o] = n[o];
        out[o++] = '.';
        out[o++] = '.';
        out[o++] = '.';
        for (int j = L - tail; j < L; j++)
            out[o++] = n[j];
    }
    out[o] = 0;
}

/* v0.39: the selected row's marquee: a long name rests a second on its start, steps on five
 * characters a second to its end, rests a second there and starts again; a new selection
 * starts it from the start, and the row left shows head...tail again. smp_marquee_poll
 * (rec_poll, every UI pass) asks for a redraw only when the shown part moves */
#define MQ_REST 1500u                           /* the 1.5 kHz ticks of 0x4058e8d4: a second */
#define MQ_STEP 300u                            /* a character each 0.2 s */
static u32 mq_key __attribute__((section(".data"))) = 0xFFFFFFFFu;
static u32 mq_at __attribute__((section(".data"))) = 0;
int smp_mq_off __attribute__((section(".data"))) = 0;      /* the selected row's first character */
/* the shown part of the row selected now: from its start until the poll has seen it */
static int mq_off(u32 key) { return key == mq_key ? smp_mq_off : 0; }
#define LIST_KEY(slot) (0x40000000u | (u32)(slot))

static int mq_steps __attribute__((section(".data"))) = 0;  /* its characters past the row's */

/* the row KEY selected now (its name N in W characters; N 0: none) */
static void mq_follow(u32 key, const char *n, int w)
{
    u32 now = *(volatile u32 *)0x4058E8D4u;
    if (key != mq_key) {
        mq_key = key;
        mq_at = now;
        mq_steps = n ? name_len(n) - w : 0;
        if (smp_mq_off)
            smp_overlay_dirty = 1;
        smp_mq_off = 0;
        return;
    }
    int steps = mq_steps;
    if (steps <= 0)
        return;
    u32 t = (now - mq_at) % (2u * MQ_REST + (u32)steps * MQ_STEP);
    int off = t < MQ_REST ? 0 : (int)((t - MQ_REST) / MQ_STEP);
    if (off > steps)
        off = steps;
    if (off != smp_mq_off) {
        smp_mq_off = off;
        smp_overlay_dirty = 1;
    }
}

/* the list is up on VIEW's page (rec.c's key filter asks) */
/* v0.636 (owner: holding a trig on the Digitone and turning D, "my rotating encoder D is
 * supposed to show a submenu similar to the sample selection"): with a [TRIG] held, a turn of
 * SAMP (D) sets that trig's lock, stock's way, and brings the list up over the page as the DT2
 * does, the lock's sample outlined. BUG-02: UP/DOWN edit the held sample locks
 * one picker row per press; YES/NO retain stock's held-trig behavior. Let go: the lock list closes. */
int smp_lst_lock __attribute__((section(".data"))) = 0;

int smp_list_up(void *view)
{
    return smp_lst_open && !smp_lst_lock && view == smp_list_view;
}

void smp_list_hold(void)
{
    list_at = *(volatile u32 *)0x4058E8D4u;
    smp_overlay_dirty = 1;
}

extern void smp_held_sample_finish(int cancel);
void smp_list_close(void)
{
    if (smp_lst_lock)
        smp_held_sample_finish(0);
    smp_lst_open = 0;
    smp_lst_lock = 0;
    smp_overlay_dirty = 1;
}

/* closed with SAMP set to V by us (NO, the browser): that change does not bring it back */
void smp_list_settle(int v)
{
    list_slot = v;
    smp_list_close();
}

static void num3(char *o, int k)
{
    o[0] = (char)('0' + k / 100 % 10);
    o[1] = (char)('0' + k / 10 % 10);
    o[2] = (char)('0' + k % 10);
    o[3] = 0;
}

static u32 lst_seen_at __attribute__((section(".data"))) = 0;    /* the page under it, last drawn */
static u32 lst_seen_draw __attribute__((section(".data"))) = 0xFFFFFFFFu; /* BUG-02: actual screen generation */

u32 smp_samp_turned __attribute__((section(".data"))) = 0x80000000u;   /* when SAMP was last turned (fmt.c) */
static int list_trk __attribute__((section(".data"))) = -1;     /* the track it last saw */
static int list_kind __attribute__((section(".data"))) = -1;    /* and its machine */

static int src_gesture __attribute__((section(".data"))) = -1;

void smp_src_reset_travel(void)
{
    src_gesture = -1;
}

/* Fine positions use the complete report: halving a burst before the stock
 * accelerator slowed it twice. Discrete choices retain their slower travel.
 * The sample drawer carries quarters and responds immediately on reversal. */
int smp_src_travel(int track, int kind, int code, int delta, int pushed)
{
    static unsigned int last_at __attribute__((section(".data"))) = 0;
    static int carry __attribute__((section(".data"))) = 0;
    extern int tn_visible(void), smp_question_up(void);
    unsigned int now = *(volatile u32 *)0x4058E8D4u;
    if (!delta || code < 2 || code > 7 || pushed || lst_seen_draw != wr_draws ||
        list_trk != track || list_kind != kind || SMP_IDX(kind) < 0 || !smp_list_view ||
        !smp_ids[SMP_IDX(kind)][code - 1] || (code == 4 && !smp_lst_open) ||
        tn_visible() || smp_question_up()) {
        src_gesture = -1;
        return delta;
    }
    if (code != 4) {
        src_gesture = -1;
        int id = smp_ids[SMP_IDX(kind)][code - 1];
        if (id == SMP_PLAY_ID || ((kind == SMP_KIND0 || kind == SMP_STRETCH_KIND ||
             kind == SMP_REPITCH_KIND || kind == SMP_TSTRETCH_KIND) &&
            (id == SMP_STRT_ID || id == SMP_LEN_ID || id == SMP_LOOP_ID)))
            return delta;
        if (delta >= -2 && delta <= 2)
            return delta;
        return delta < 0 ? -((1 - delta) / 2) : (delta + 1) / 2;
    }
    int gesture = ((track * SMP_N + SMP_IDX(kind)) * 8 + code) * 2 + (delta < 0);
    if (gesture != src_gesture || now - last_at > 375u)
        carry = 3;
    src_gesture = gesture;
    last_at = now;
    int counts = (delta < 0 ? -delta : delta) + carry;
    carry = counts & 3;
    return delta < 0 ? -(counts / 4) : counts / 4;
}

/* A sampler SRC page was painted in the current screen pass. A background or stale
 * SRC page must never claim D from another page or machine. */
int smp_lock_turn(int track, int kind, int delta)
{
    extern int smp_held_sample_step(u32 track, int base, int delta, int opening);
    extern int smp_samp_of(int track);
    if (!delta || lst_seen_draw != wr_draws || list_trk != track || list_kind != kind
        || SMP_IDX(kind) < 0 || !smp_list_view)
        return 0;
    if (!smp_lst_lock)
        smp_held_sample_finish(0);
    int selected = smp_held_sample_step((u32)track, smp_samp_of(track), delta, !smp_lst_lock);
    if (selected < 0)
        return 0;
    if (!smp_lst_open)
        picker_reset(selected);
    list_slot = selected;
    smp_lst_open = smp_lst_lock = 1;
    smp_samp_turned = 0x80000000u;
    smp_list_hold();
    return 1;
}

/* The stock held selector closes on YES or NO, keeping the edited locks.
 * Encoder D's push closes here, then goes to stock's held-lock clear. */
void smp_held_drawer_dismiss(void)
{
    extern int smp_knob_code;
    smp_knob_code = 0;
    smp_samp_turned = 0x80000000u;
    list_slot = -1;
    smp_list_close();
}

/* Transfer focus to the file menu. Its owner retains the per-step journal
 * across trig release until an assignment, cancellation, or context change. */
void smp_held_drawer_to_files(void)
{
    smp_lst_lock = 0;
    smp_held_drawer_dismiss();
}

/* A turn belongs to SAMP only when this sampler SRC drew the current screen.
 * The entry detent opens on the assigned slot. Later detents audition the
 * chosen slot through the same stock parameter setter as the list arrows. */
int smp_picker_turn(int track, int kind, int delta)
{
    extern int smp_samp_of(int track), smp_turn_samp(int track, int slot);
    if (!delta || lst_seen_draw != wr_draws || !smp_list_view || smp_lst_lock
        || list_trk != track || list_kind != kind || SMP_IDX(kind) < 0)
        return 0;
    int slot = smp_samp_of(track);
    if (slot < 0 || slot > 127)
        return 0;
    if (!smp_lst_open) {
        smp_lst_orig = list_slot = slot;
        smp_lst_open = 1;
        picker_reset(slot);
    } else {
        int next = slot + delta;
        if (next < 0) next = 0;
        if (next > 127) next = 127;
        if (next != slot && smp_turn_samp(track, next) == 0)    /* 0.648-t12: LIVE RECORDING locks it */
            list_slot = next;
    }
    smp_samp_turned = 0x80000000u;
    smp_list_hold();
    return 1;
}

static void sample_list(void *view, int slot, int kind)
{
    u32 now = *(volatile u32 *)0x4058E8D4u;
    lst_seen_at = now;
    lst_seen_draw = wr_draws;
    int trk = UI_TRACK;
    /* first sight of this page, another track or another machine: SAMP's value is taken as it is, and no
     * list comes up -- only turning SAMP brings it (v0.26: switching to a sample track
     * opened it, as its SAMP differed from the last track's) */
    if (view != smp_list_view || list_slot < 0 || trk != list_trk || kind != list_kind) {
        smp_list_view = view;
        list_slot = slot;
        list_trk = trk;
        list_kind = kind;
        if (smp_lst_lock)
            smp_held_sample_finish(0);
        smp_lst_open = 0;
        smp_lst_lock = 0;
        return;
    }
    extern int smp_picker_trig_down(void), smp_trig_held(void);
    extern int smp_knob_code;
    extern u32 smp_knob_at;
    int held = smp_lst_lock ? smp_picker_trig_down() : smp_trig_held();
    if (smp_lst_lock && !held) {                /* v0.636: the trig let go: the lock's list goes */
        smp_list_close();
        list_slot = slot;
        return;
    }
    if (smp_lst_lock && held) {
        extern int smp_held_sample_step(u32 track, int base, int delta, int opening);
        extern int smp_samp_of(int track);
        int selected = smp_held_sample_step((u32)trk, smp_samp_of(trk), 0, 0);
        if (selected >= 0)
            slot = selected;
    }
    if (slot != list_slot) {
        /* v0.27: only a turn of SAMP brings the list; a value set otherwise (TRACK + PLAY's
         * clear, a project or sound loaded) is taken as it is (owner: clearing a sample track
         * opened the list) */
        int turned = smp_samp_turned != 0x80000000u && now - smp_samp_turned < 3000u;
        /* v0.636: or, a trig held, D (SAMP's knob, page 1) just turned: its lock moved */
        int locked = held && smp_knob_code == 4 && now - smp_knob_at < 3000u;
        smp_samp_turned = 0x80000000u;          /* one turn, one change */
        if (!smp_lst_open && !turned && !locked) {
            list_slot = slot;
            return;
        }
        if (!smp_lst_open) {
            picker_reset(slot);
            smp_lst_open = 1;
            smp_lst_lock = locked && !turned;
            smp_lst_orig = list_slot;
            smp_overlay_dirty = 1;
        }
        list_slot = slot;
        list_at = now;
    }
    if (smp_lst_open && smp_lst_lock && now - list_at >= LIST_IDLE) {   /* left alone: kept, as YES */
        smp_list_close();
    }
}

/* v0.33: the list belongs to the track it opened on. Another track active (its page drawn
 * by stock, or not yet drawn) means it is gone: it must not go on taking keys unseen */
int smp_list_elsewhere(void)
{
    return smp_lst_open && list_trk >= 0 && UI_TRACK != list_trk;
}

/* The picker is drawn over the right side of SRC, below its title bar. */
int smp_list_visible(void)
{
    u32 now = *(volatile u32 *)0x4058E8D4u;
    return smp_lst_open && lst_seen_draw == wr_draws && now - lst_seen_at < 3000u;
}

/* Called by wr_screen only after excluding menus that own the controls.
 * Publish a byte to the timer task. The UI alone walks stock view objects. */
volatile u8 smp_d_owner __attribute__((section(".data"))) = 0xff;

int smp_list_on_screen(void)
{
    extern int smp_question_up(void);
    if (lst_seen_draw == wr_draws && smp_list_view && !smp_question_up())
        smp_d_owner = (u8)list_trk;
    return smp_list_visible();
}

/* The OS 1.17 sample list clips the first six rows below its bank strip. */
#define LIST_W 16
#define PICKER_LEFT 45
#define PICKER_FONT 0x44507EE0u
#define PICKER_HEADER_FONT 0x44507EF8u

static void picker_pane(void *c)
{
    const int *cv = (const int *)c;
    u32 *bits = (u32 *)cv[4];
    for (int x = PICKER_LEFT; x < 128; x++) {
        u32 *column = bits + x * cv[3];
        column[0] = 0;
        column[1] &= 0x3ffu;                  /* preserve the ten title rows */
    }
    vline(c, PICKER_LEFT, 0, 53, 0);
}

static void picker_title(void *c)
{
    const int *cv = (const int *)c;
    u32 *bits = (u32 *)cv[4];
    for (int x = 17; x < 128; x++)
        bits[x * cv[3] + 1] &= ~0x3ffu;
    TEXT(c, PICKER_HEADER_FONT, 20, 56, 0, "%s", "Yes:");
    on(c, 38, 57); on(c, 39, 56); on(c, 40, 57); on(c, 41, 58); on(c, 42, 59);
    TEXT(c, PICKER_HEADER_FONT, 50, 56, 0, "%s", "No:X");
    TEXT(c, PICKER_HEADER_FONT, 88, 56, 0, "%s", "Fn+Yes:");
    hline(c, 120, 122, 60, 0);
    hline(c, 120, 123, 56, 0);
    vline(c, 120, 57, 59, 0);
    vline(c, 123, 57, 59, 0);
    for (int x = 17; x < 128; x++)
        bits[x * cv[3] + 1] ^= x == 17 || x == 127 ? 0x1feu : 0x3ffu;
}

void smp_list_draw(void *c)
{
    const int *cv = (const int *)c;
    if (cv[1] < 128 || cv[2] < 64 || cv[3] < 2)
        return;
    int slot = list_slot < 0 ? 0 : list_slot;
    if (slot < picker_first)
        picker_first = slot;
    if (slot >= picker_first + PICKER_ROWS)
        picker_first = slot - PICKER_ROWS + 1;
    picker_pane(c);
    if (!smp_lst_lock)
        picker_title(c);
    TEXT(c, PICKER_FONT, 62, 46, 0, "%s", "A");
    invert(c, 61, 45, 65, 51);
    hline(c, 47, 125, 43, 1);
    for (int r = 0; r < PICKER_ROWS; r++) {
        int k = picker_first + r, y = 35 - 7 * r;
        if (k > 127)
            break;
        char name[64];
        slot_name(k, name, 63);
        const char *visible = name;
        int offset = k == slot ? mq_off(LIST_KEY(slot)) : 0;
        while (offset-- > 0 && *visible)
            visible++;
        TEXT(c, PICKER_FONT, 48, y, 0, "%03d %.16s", k, visible);
        if (k == slot)
            invert(c, 47, y - 1, 122, y + 5);
    }
    /* The stock checkerboard and its two-row thumb use the top visible row. */
    for (int y = 0; y <= 42; y++)
        on(c, 126 - (y & 1), y);
    int thumb = 42 - (picker_first * 43 + 64) / 128;
    fill(c, 124, thumb - 1, 127, thumb);
}

/* -- v0.25: the folder browser (ASSIGN SAMPLE), FUNC + YES in the list, as the DT2's +Drive
 * browser (its manual 13.6): folders only at the top -- the import tool's, then INCOMING
 * (what was sent in no folder) and RECORDED (the recorder's) -- and a folder's samples
 * inside it, each with the slot it plays from (>A009), as the DT2 marks a loaded sample.
 * YES opens a folder, or ticks a sample (v0.33, in PROJECT RAM too, as the DT2's 13.6.2; it
 * gave the track the sample before); NO goes back up, and out at the top. RIGHT on a sample opens the SAMPLE ACTION menu: LOAD TO TRK,
 * RENAME, DELETE (asked first). Every sample is in RAM from power-on, so the DT2's LOAD
 * TO PROJECT has nothing to do here. Over the whole screen (page.c's wr_screen). */
extern int smp_is_recording(int k);
#define FB_INCOMING (-2)
#define FB_RECORDED (-3)
int smp_fb_open __attribute__((section(".data"))) = 0;
int smp_fb_folder __attribute__((section(".data"))) = -1;   /* -1 the top */
int smp_fb_cur __attribute__((section(".data"))) = 0;
int smp_fb_menu __attribute__((section(".data"))) = 0;      /* the SAMPLE ACTION menu: 0 shut, 1 up, 2 DELETE asked;
                                                               * v0.39: 3 +DRIVE's ERASE MOD DATA, 4 and 5 its questions, 6 erasing */
int smp_fb_mcur __attribute__((section(".data"))) = 0;
/* v0.29: multi-select (zugada_'s report: no way to delete all the samples sent in). FUNC +
 * YES marks a sample, or every sample of a folder at the top; SELECT ALL in the SAMPLE
 * ACTION menu marks the folder's; DELETE takes the marked ones if any, else the sample (or,
 * on a folder, the folder's samples). Marks last until the browser closes. */
static u32 fb_marks[4] __attribute__((section(".data"))) = {0, 0, 0, 0};
/* v0.31: the browser's two stores, as the DT2's SAMPLES menu (docs/drive-library-plan.md):
 * -1 the top (+DRIVE, PROJECT RAM), 0 PROJECT RAM (the pool, as before), 1 +DRIVE (the
 * library, lib.c). In +DRIVE an item's "slot" is a library entry. */
int smp_fb_store __attribute__((section(".data"))) = -1;
int smp_fb_bank_view __attribute__((section(".data"))) = 0;
static int fb_first __attribute__((section(".data"))) = 0;
static u32 fb_last_directory __attribute__((section(".data"))) = 0xffffffffu;
int smp_fb_last_store __attribute__((section(".data"))) = 0;   /* where the top's cursor lands (PROJECT RAM until +DRIVE is used) */
#define FB_DRIVE (-4)
#define FB_RAM (-5)
/* v0.43: the +Drive library's folders (lib.c LIB_FOLDERS: 64 until v0.42, 128 since; a
 * static assert in lib.c holds the two together) */
#define SMP_LIB_FOLDERS 128
#define LB_CAP 16384                            /* v0.45: the library's 16,384 (lib.c) */
static u32 lb_marks[LB_CAP / 32] __attribute__((section(".data")));
extern u32 smp_lib_rev;
static int lb_marks_dirty __attribute__((section(".data"))) = 1;
static u32 lb_marks_rev __attribute__((section(".data"))) = 0;
static int lb_total __attribute__((section(".data"))) = 0;
static int lb_last __attribute__((section(".data"))) = -1;
static u16 lb_per_folder[SMP_LIB_FOLDERS] __attribute__((section(".data")));
/* A LOAD can fill link.c's bounded queue before all selected samples fit. Keep
 * those samples selected and say that another LOAD is needed, rather than silently
 * dropping them. This is a queue retry, not a promise that the pool has room. */
static int fb_load_retry __attribute__((section(".data"))) = 0;
extern int smp_lib_used(int k), smp_lib_folder_of(int k), smp_lib_slot_of(int k);
extern const char *smp_lib_name(int k), *smp_lib_folder_name(int f);
extern int smp_lib_fmt(int k), smp_slot_fmt(int k);
/* stereo: a stereo sample's row says ST before its slot, its name three characters shorter */
#define FB_ST_FMT 2
#define FB_ST_CHARS 3
static int fb_st(int slot) { return (smp_fb_store == 1 ? smp_lib_fmt(slot) : smp_slot_fmt(slot)) == FB_ST_FMT; }
extern int smp_lib_delete(int k), smp_lib_load(int k), smp_lib_pending(void);

static int lb_in(int k, int folder) { return smp_lib_used(k) && smp_lib_folder_of(k) == folder; }
/* v0.40: folders inside folders (lib.c's tree): a folder's row stands for all it holds */
extern int smp_lib_folder_parent(int f), smp_lib_folder_depth(int f), smp_lib_folder_under(int g, int f);
static int lb_under(int k, int folder) { return smp_lib_used(k) && smp_lib_folder_under(smp_lib_folder_of(k), folder); }

extern int smp_lib_folder_count(int f);
/* v0.33: a named folder shows even empty (NEW FOLDER's, and so a MOVE HERE target; the
 * review: an empty new folder was hidden and could not be used) */
static int lb_has(int folder)
{
    const char *n = smp_lib_folder_name(folder);
    return smp_lib_folder_count(folder) > 0 || (n && n[0]);
}

static int lb_marked(int k) { return k >= 0 && k < LB_CAP && ((lb_marks[k >> 5] >> (k & 31)) & 1u); }

static void lb_mark(int k, int on)
{
    if (k < 0 || k >= LB_CAP)
        return;
    lb_marks_dirty = 1;
    u32 b = 1u << (k & 31);
    if (on)
        lb_marks[k >> 5] |= b;
    else
        lb_marks[k >> 5] &= ~b;
}

static int fb_in(int k, int folder)              /* slot K (holding something) shows in FOLDER */
{
    if (smp_fb_bank_view && smp_fb_store == 0 && folder == -1)
        return 1;                               /* the bank contains every occupied RAM slot */
    int f = smp_folder_of(k);
    if (folder == FB_RECORDED)
        return f < 0 && smp_is_recording(k);
    if (folder == FB_INCOMING)
        return f < 0 && !smp_is_recording(k);
    return f == folder;
}

static int fb_has(int folder)
{
    for (int k = 0; k < 128; k++)
        if (!smp_slot_empty(k) && fb_in(k, folder))
            return 1;
    return 0;
}

int smp_fb_marked(int k)
{
    if (smp_fb_store == 1)
        return lb_marked(k);
    return k >= 0 && k < 128 && ((fb_marks[k >> 5] >> (k & 31)) & 1u);
}

void smp_fb_mark(int k, int on)
{
    fb_load_retry = 0;                          /* a manual selection starts a new action */
    if (smp_fb_store == 1) {
        lb_mark(k, on);
        return;
    }
    if (k < 0 || k >= 128)
        return;
    u32 b = 1u << (k & 31);
    if (on)
        fb_marks[k >> 5] |= b;
    else
        fb_marks[k >> 5] &= ~b;
}

extern int smp_fb_moving;
void smp_fb_unmark_all(void)
{
    fb_load_retry = 0;
    lb_marks_dirty = 1;
    smp_fb_moving = 0;
    for (int i = 0; i < 4; i++)
        fb_marks[i] = 0;
    for (int i = 0; i < LB_CAP / 32; i++)
        lb_marks[i] = 0;
}

/* v0.45: SELECT UNUSED (the DT2's, manual 13.6.6: "remove all samples that are not used in
 * any pattern in the project from the RAM memory"; Wolljamin). The whole project is in RAM:
 * 128 patterns at project + 0x1C, 122,478 bytes apart, and their 128 kits at project +
 * 0xEF371C, 23,921 apart (dn2_111.h; the live kit is the active pattern's own). A slot is
 * used if any pattern's kit has a sample machine (types 8..13) on a track with SAMP on it,
 * or any SAMP p-lock (slot 43) of that pattern's track names it. The project's base is
 * found from the playing pattern and the live kit, which must agree on one pattern index;
 * if they don't, nothing is marked (never a guess that unloads a sample in use). */
#define SEQ_PATTERN_PTR (*(u8 *volatile *)0x42C5A9A0u)
#define KIT_LIVE (*(u8 *volatile *)0x800052A0u)
#define PRJ_PATTERNS 0x1Cu
#define PRJ_PATTERN_BYTES 122478u
#define PRJ_KITS 0xEF371Cu
#define PRJ_KIT_BYTES 23921u
#define PAT_LOCKS 97872u                        /* the pattern's lock table */
#define LK_RECS 80
#define LK_REC 258u
#define LK_INDEX 20640u
#define SAMP_FSLOT 43                           /* SAMP's frame slot: sound + 20 + 2 x 43 */

int smp_fb_unused_scan(u32 used[4])
{
    for (int i = 0; i < 4; i++)
        used[i] = 0;
    u8 *pat = SEQ_PATTERN_PTR, *kit = KIT_LIVE;
    if (!pat || !kit)
        return -1;
    int d = (int)(PRJ_KITS - PRJ_PATTERNS) - (int)((u32)kit - (u32)pat);   /* = 98,557 p */
    const int step = (int)PRJ_PATTERN_BYTES - (int)PRJ_KIT_BYTES;
    if (d < 0 || d % step || d / step > 127)
        return -1;
    u8 *proj = pat - PRJ_PATTERNS - PRJ_PATTERN_BYTES * (u32)(d / step);
    for (u32 n = 0; n < 128; n++) {
        const u8 *k = proj + PRJ_KITS + PRJ_KIT_BYTES * n;
        const u8 *table = proj + PRJ_PATTERNS + PRJ_PATTERN_BYTES * n + PAT_LOCKS;
        for (u32 t = 0; t < 16; t++) {
            const u8 *snd = k + 52u + 1163u * t;
            u8 ty = snd[0xDE];
            if (ty < 8 || ty > 15)              /* ep/stretch: 14 SMEAR, 15 TSTRETCH */
                continue;
            u32 s = snd[20 + 2 * SAMP_FSLOT];   /* 0 OFF, k: slot k - 1 */
            if (s >= 1 && s <= 128)
                used[(s - 1) >> 5] |= 1u << ((s - 1) & 31);
            signed char r = (signed char)table[LK_INDEX + 101u * t + SAMP_FSLOT];
            if (r < 0 || r >= LK_RECS)
                continue;
            const u8 *rec = table + LK_REC * (u32)r;
            if (rec[0] != SAMP_FSLOT || rec[1] != t)
                continue;                       /* (an index that doesn't point at its record: skip) */
            for (u32 st = 0; st < 128; st++) {
                u32 v = rec[2 + 2 * st];        /* the value's high byte: SAMP */
                if (rec[2 + 2 * st] == 0xFF && rec[3 + 2 * st] == 0xFF)
                    continue;                   /* no lock on this step */
                if (v >= 1 && v <= 128)
                    used[(v - 1) >> 5] |= 1u << ((v - 1) & 31);
            }
        }
    }
    return 0;
}

int smp_fb_mark_unused(void)
{
    u32 used[4];
    smp_fb_unmark_all();
    if (smp_fb_unused_scan(used))
        return -1;
    int n = 0;
    for (int k = 0; k < 128; k++)
        if (!smp_slot_empty(k) && !((used[k >> 5] >> (k & 31)) & 1u)) {
            smp_fb_mark(k, 1);
            n++;
        }
    return n;
}

/* T22. Resolve a marked +Drive slot once per selection or library change.
 * The heading and all visible folder rows share these direct counts.
 * As before, stale marks on deleted slots do not count. */
static void lb_count_marks(void)
{
    const u32 rev = smp_lib_rev;
    if (!lb_marks_dirty && rev == lb_marks_rev)
        return;
    lb_total = 0;
    lb_last = -1;
    for (int g = 0; g < SMP_LIB_FOLDERS; g++)
        lb_per_folder[g] = 0;
    for (int i = 0; i < LB_CAP / 32; i++)
        for (u32 w = lb_marks[i], b = 0; w; w >>= 1, b++)
            if (w & 1u) {
                int k = 32 * i + (int)b;
                int f = smp_lib_folder_of(k);
                if ((unsigned)f < SMP_LIB_FOLDERS) {
                    lb_per_folder[f]++;
                    lb_total++;
                    lb_last = k;
                }
            }
    lb_marks_rev = rev;
    lb_marks_dirty = 0;
}

static int fb_count_marked(int *last)
{
    if (smp_fb_store == 1) {
        lb_count_marks();
        if (last && lb_total)
            *last = lb_last;
        return lb_total;
    }
    int n = 0;
    for (int i = 0; i < 4; i++) {
        for (u32 w = fb_marks[i], b = 0; w; w >>= 1, b++) {
            int entry = 32 * i + (int)b;
            if ((w & 1u) && !smp_slot_empty(entry)) {
                n++;
                if (last)
                    *last = entry;
            }
        }
    }
    return n;
}

int smp_fb_mark_count(void) { return fb_count_marked(0); }

/* FOLDER's samples: how many, and how many of them marked; v0.40: in +DRIVE, DEEP counts
 * those in its folders too (a folder's row), else only its own (the list inside it) */
static int fb_size_d(int folder, int *marked, int deep)
{
    int n = 0, m = 0;
    if (smp_fb_store == 1) {
        if (marked)
            lb_count_marks();
        for (int g = 0; g < SMP_LIB_FOLDERS; g++)
            if (deep ? smp_lib_folder_under(g, folder) : g == folder) {
                n += smp_lib_folder_count(g);
                if (marked)
                    m += lb_per_folder[g];
            }
        if (marked)
            *marked = m;
        return n;
    }
    for (int k = 0; k < 128; k++)
        if (!smp_slot_empty(k) && fb_in(k, folder)) {
            n++;
            m += smp_fb_marked(k);
        }
    if (marked)
        *marked = m;
    return n;
}

static int fb_size(int folder, int *marked) { return fb_size_d(folder, marked, 1); }

/* every sample of FOLDER marked, or (all of them marked already) none; v0.40: in +DRIVE,
 * DEEP: those in its folders too */
static void fb_mark_d(int folder, int deep)
{
    int m, n = fb_size_d(folder, &m, deep), on = m < n;
    if (smp_fb_store == 1) {
        for (int k = 0; k < LB_CAP; k++)
            if (deep ? lb_under(k, folder) : lb_in(k, folder))
                lb_mark(k, on);
        return;
    }
    for (int k = 0; k < 128; k++)
        if (!smp_slot_empty(k) && fb_in(k, folder))
            smp_fb_mark(k, on);
}

void smp_fb_mark_folder(int folder) { fb_mark_d(folder, 1); }   /* a folder's row: all it holds */
void smp_fb_mark_here(void) { fb_mark_d(smp_fb_folder, 0); }     /* v0.40: SELECT ALL in a list: its samples */

int smp_fb_folder_full(int folder)              /* every one of its samples marked */
{
    if (smp_fb_store == 1 && !smp_fb_mark_count())
        return 0;
    int m, n = fb_size(folder, &m);
    return n > 0 && m == n;
}

int smp_fb_here_full(void)                      /* v0.40: every sample of the open list marked */
{
    int m, n = fb_size_d(smp_fb_folder, &m, 0);
    return n > 0 && m == n;
}

/* what DELETE takes: the marked samples, else SLOT, else FOLDER's samples */
int smp_fb_delete_count(int slot, int folder)
{
    int n = smp_fb_mark_count();
    if (n)
        return n;
    return slot >= 0 ? 1 : folder != -1 ? fb_size(folder, 0) : 0;
}

extern void smp_discard(int k);
void smp_fb_delete(int slot, int folder)
{
    if (smp_fb_store == 1) {                    /* v0.31: from the +Drive's library */
        /* v0.40: the folders that go, deepest first (lib.c refuses one that still holds a
         * sample or a folder, so a folder goes only once all inside it has gone: a power cut
         * between any two writes leaves every sample not yet deleted in a folder shown) */
        u32 drop[SMP_LIB_FOLDERS / 32];
        for (int w_ = 0; w_ < SMP_LIB_FOLDERS / 32; w_++)
            drop[w_] = 0;
        int chain[8], nc = 0;                   /* where the browser is, and the folders above */
        for (int g = smp_fb_folder; g >= 0 && nc < 8; g = smp_lib_folder_parent(g))
            chain[nc++] = g;
        if (smp_fb_mark_count()) {
            /* v0.35: a folder emptied this way (ticked whole, FUNC + YES, then DELETE) goes
             * too, as one deleted by name does (Kokozi, v0.33: deleted folders stayed in the
             * list, empty); v0.40: and a folder every sample of which was ticked (its row's
             * FUNC + YES), with the folders inside it */
            for (int f = 2; f < SMP_LIB_FOLDERS; f++)
                if (smp_fb_folder_full(f))
                    for (int g = 2; g < SMP_LIB_FOLDERS; g++)
                        if (smp_lib_folder_under(g, f))
                            drop[g >> 5] |= 1u << (g & 31);
            for (int k = 0; k < LB_CAP; k++)
                if (!lb_marks[k >> 5])
                    k |= 31;                    /* v0.45: a word with nothing ticked, skipped */
                else if (lb_marked(k) && smp_lib_used(k)) {
                    int f = smp_lib_folder_of(k);
                    if (f >= 2 && f < SMP_LIB_FOLDERS)
                        drop[f >> 5] |= 1u << (f & 31);
                    smp_lib_delete(k);
                }
        } else if (slot >= 0)
            smp_lib_delete(slot);
        else if (folder != -1) {
            for (int k = 0; k < LB_CAP; k++)    /* v0.40: and in its folders, any depth */
                if (lb_under(k, folder))
                    smp_lib_delete(k);
            for (int g = 2; g < SMP_LIB_FOLDERS; g++)        /* v0.33: emptied: the folder goes too; v0.40: */
                if (smp_lib_folder_under(g, folder))    /* with its folders */
                    drop[g >> 5] |= 1u << (g & 31);
        }
        extern int smp_lib_folder_drop(int f);
        for (int d = 8; d >= 1; d--)
            for (int f = 2; f < SMP_LIB_FOLDERS; f++)
                if ((drop[f >> 5] >> (f & 31) & 1) && smp_lib_folder_depth(f) == d)
                    smp_lib_folder_drop(f);     /* (refused while it still holds anything) */
        if (nc && smp_fb_folder >= 0 && smp_lib_folder_count(smp_fb_folder) == 0
            && !smp_lib_folder_name(smp_fb_folder)[0]) {
            int to = -1;                        /* v0.40: the browser was in a folder that went: */
            for (int j = 1; j < nc && to < 0; j++)       /* to the nearest one above still there */
                if (smp_lib_folder_name(chain[j])[0])
                    to = chain[j];
            smp_fb_folder = to;
            smp_fb_cur = 0;
        }
        smp_fb_unmark_all();
        return;
    }
    if (smp_fb_mark_count()) {
        for (int k = 0; k < 128; k++)
            if (smp_fb_marked(k) && !smp_slot_empty(k))
                smp_discard(k);
    } else if (slot >= 0)
        smp_discard(slot);
    else if (folder != -1)
        for (int k = 0; k < 128; k++)
            if (!smp_slot_empty(k) && fb_in(k, folder))
                smp_discard(k);
    smp_fb_unmark_all();
}

int smp_fb_load_project(int slot, int folder)
{
    int n = 0;
    if (smp_fb_store != 1)
        return 0;
    /* Turn an implicit single sample/folder into the same explicit selection, so
     * an unsuccessful queue submission remains visible in every entry path. */
    if (!smp_fb_mark_count()) {
        if (slot >= 0 && smp_lib_used(slot))
            lb_mark(slot, 1);
        else if (folder != -1)
            for (int k = 0; k < LB_CAP; k++)
                if (lb_under(k, folder))        /* and the folder's descendants */
                    lb_mark(k, 1);
    }
    smp_fb_moving = 0;
    for (int k = 0; k < LB_CAP; k++)
        if (!lb_marks[k >> 5])
            k |= 31;                            /* a word with nothing ticked, skipped */
        else if (lb_marked(k)) {
            if (!smp_lib_used(k))
                lb_mark(k, 0);                  /* deleted since the selection was made */
            else if (smp_lib_load(k) == 0) {
                lb_mark(k, 0);                  /* accepted: never queue it twice on retry */
                n++;
            }
        }
    fb_load_retry = smp_fb_mark_count() > 0;
    return n;
}

/* the browser's items where it is: N of them; item I as a folder (-> its index, or
 * FB_INCOMING / FB_RECORDED; *slot -1) or a sample (-> -1, *slot its slot) */
/* T22. lib.c owns the 32 KiB list and groups its entries during index
 * validation. Switching folders only selects another contiguous span. */
static int lb_list_n __attribute__((section(".data"))) = 0;
static const u16 *lb_list __attribute__((section(".data"))) = 0;
static int lb_list_folder __attribute__((section(".data"))) = -100;
static u32 lb_list_rev __attribute__((section(".data"))) = 0xFFFFFFFFu;

/* T19. Count, cursor, preview and seven visible rows share the same sorted
 * folder prefix. Do not walk all 128 folder records for each query.
 * Keep this separate from lb_list so a root lookup never scans samples.
 * No change to the bank view, picker travel or sample assignment. */
static u8 lb_dirs[SMP_LIB_FOLDERS] __attribute__((section(".data"))) = {0};
static int lb_dirs_n __attribute__((section(".data"))) = 0;
static int lb_parent __attribute__((section(".data"))) = -100;
static u32 lb_dirs_rev __attribute__((section(".data"))) = 0;

static int lb_directory(void)
{
    const int parent = smp_fb_folder;
    const u32 rev = smp_lib_rev;
    if (parent != lb_parent || rev != lb_dirs_rev) {
        int n = 0;
        for (int f = 0; f < SMP_LIB_FOLDERS; f++)
            if (smp_lib_folder_parent(f) == parent && lb_has(f))
                lb_dirs[n++] = (u8)f;
        lb_dirs_n = n;
        lb_dirs_rev = rev;
        lb_parent = parent;
    }
    return lb_dirs_n;
}

static void lb_list_make(void)
{
    extern const u16 *smp_lib_folder_slots(int f);
    if (lb_list_folder == smp_fb_folder && lb_list_rev == smp_lib_rev)
        return;
    lb_list = smp_lib_folder_slots(smp_fb_folder);
    lb_list_n = lb_list ? smp_lib_folder_count(smp_fb_folder) : 0;
    lb_list_folder = smp_fb_folder;
    lb_list_rev = smp_lib_rev;
}

int smp_fb_count(void)
{
    if (smp_fb_store == 0 && smp_fb_bank_view)
        return 128;                             /* OFF, then A001 through A127 in slot order */
    int n = 0;
    if (smp_fb_store == -1)
        return 2;                               /* v0.31: +DRIVE, PROJECT RAM */
    if (smp_fb_store == 1) {                    /* v0.40: the folders in it, then its samples */
        n = lb_directory();
        if (smp_fb_folder == -1)
            return n;
        lb_list_make();
        return n + lb_list_n;
    }
    if (smp_fb_folder == -1) {                  /* v0.29: a folder emptied by DELETE is not shown */
        for (int f = 0; f < smp_folder_count(); f++)
            n += fb_has(f);
        return n + fb_has(FB_INCOMING) + fb_has(FB_RECORDED);
    }
    for (int k = 0; k < 128; k++)
        if (!smp_slot_empty(k) && fb_in(k, smp_fb_folder))
            n++;
    return n;
}

int smp_fb_item(int i, int *slot)
{
    *slot = -1;
    if (smp_fb_store == 0 && smp_fb_bank_view) {
        if (i > 0 && i < 128)
            *slot = i - 1;
        return i == 0 ? FB_BANK_OFF : -1;
    }
    if (smp_fb_store == -1)
        return i == 0 ? FB_DRIVE : i == 1 ? FB_RAM : -1;
    if (smp_fb_store == 1) {                    /* v0.40: the folders in it, then its samples */
        int dirs = lb_directory();
        if (i < 0) return -1;
        if (i < dirs) return lb_dirs[i];
        i -= dirs;
        if (smp_fb_folder == -1)
            return -1;
        lb_list_make();
        if (i >= 0 && i < lb_list_n)
            *slot = lb_list[i];
        return -1;
    }
    if (smp_fb_folder == -1) {
        for (int f = 0; f < smp_folder_count(); f++)
            if (fb_has(f) && i-- == 0)
                return f;
        if (fb_has(FB_INCOMING) && i-- == 0)
            return FB_INCOMING;
        if (fb_has(FB_RECORDED) && i == 0)
            return FB_RECORDED;
        return -1;
    }
    for (int k = 0; k < 128; k++)
        if (!smp_slot_empty(k) && fb_in(k, smp_fb_folder) && i-- == 0) {
            *slot = k;
            return -1;
        }
    return -1;
}

void smp_fb_quick_start(int source_slot)
{
    extern int smp_lib_source_of(int slot);
    fb_last_directory = 0xffffffffu;
    int entry = smp_lib_source_of(source_slot);
    smp_fb_store = 1;
    smp_fb_bank_view = 0;
    smp_fb_folder = entry < 0 ? -1 : smp_lib_folder_of(entry);
    smp_fb_cur = 0;
    if (entry < 0 || smp_fb_folder < 0)
        return;
    int rows = smp_fb_count();
    int lo = 0, hi = lb_list_n;
    while (lo < hi) {
        int i = lo + (hi - lo) / 2;
        if (lb_list[i] == entry) {
            smp_fb_cur = rows - lb_list_n + i;
            return;
        }
        if (lb_list[i] < entry)
            lo = i + 1;
        else
            hi = i;
    }
}

/* the item that is folder F in the list it is in (to land on it coming back up): the top's,
 * v0.40: in +DRIVE its parent's */
int smp_fb_index_of(int f)
{
    int keep = smp_fb_folder, n, slot;
    smp_fb_folder = smp_fb_store == 1 ? smp_lib_folder_parent(f) : -1;
    n = smp_fb_count();
    for (int i = 0; i < n; i++)
        if (smp_fb_item(i, &slot) == f && slot < 0) {
            smp_fb_folder = keep;
            return i;
        }
    smp_fb_folder = keep;
    return 0;
}

/* v0.40: NO (or LEFT) in a folder: up a level, onto the folder left. -> 0 at a store's top */
int smp_fb_up(void)
{
    if (smp_fb_folder == -1)
        return 0;
    int back = smp_fb_folder;
    smp_fb_cur = smp_fb_index_of(back);         /* (its parent's list) */
    smp_fb_folder = smp_fb_store == 1 ? smp_lib_folder_parent(back) : -1;
    return 1;
}

static const char *fb_folder_name(int f)
{
    if (f == FB_DRIVE)
        return "+DRIVE";
    if (f == FB_RAM)
        return "PROJECT RAM";
    if (smp_fb_store == 1)
        return smp_lib_folder_name(f);
    return f == FB_INCOMING ? "incoming" : f == FB_RECORDED ? "recorded" : smp_folder_name(f);
}

static void folder_icon(void *c, int x, int y)
{
    /* DN2 OS 1.11's 7 x 5 folder bitmap (initialized at 0x401520c4),
     * byte-identical to DT2 OS 1.17's browser-row bitmap 0x44f36ec0
     * (blitted at 0x400257ce). Reuse its data and mask, including the
     * square corners and four-pixel tab, instead of a 9 x 7 rounded box. */
    BLIT(c, 0x446476F0u, x, y, 0);
}

int smp_fb_visible(void)
{
    return smp_fb_open;
}

/* the SAMPLE ACTION menu: on a sample LOAD TRK n, RENAME, DELETE, SELECT ALL; on a folder
 * (v0.29) SELECT ALL, DELETE */
/* v0.33: +DRIVE's MOVE SELECTED (the ticked samples remembered), then MOVE HERE in the
 * folder they go to; CREATE FOLDER (the DT2's 13.6.5) */
int smp_fb_moving __attribute__((section(".data"))) = 0;

static int menu_marks __attribute__((section(".data"))) = 0;
static int menu_single __attribute__((section(".data"))) = -1;

void smp_fb_open_actions(void)
{
    menu_single = -1;
    menu_marks = fb_count_marked(&menu_single);
    smp_fb_mcur = 0;
    smp_fb_menu = 1;
}

int smp_fb_action_target(int hovered)
{
    if (menu_marks != 1)
        return hovered;
    if (!smp_fb_marked(menu_single) ||
        (smp_fb_store == 1 ? !smp_lib_used(menu_single) : smp_slot_empty(menu_single)))
        return -1;
    return menu_single;
}

int smp_fb_explicit_selection(void)
{
    return smp_fb_menu == 1 && menu_marks > 0 && (smp_fb_store == 1 || smp_fb_bank_view);
}

/* Use the same list for the displayed order and activation. A marked set
 * offers its bulk actions. A single file also supports track load and rename. */
static int file_actions(int on_folder, signed char *out)
{
    extern int smp_fb_quick;
    int n = 0;
    if (smp_fb_quick && !on_folder) {
        out[n++] = FB_QUICK_ASSIGN;
    } else if (smp_fb_store == 1) {
        out[n++] = 4;                            /* LOAD TO PROJECT */
        if (!on_folder && menu_marks < 2)
            out[n++] = 0;                        /* LOAD TO TRK */
        out[n++] = 3;                            /* SELECT ALL */
        if (!on_folder && menu_marks)
            out[n++] = FB_DESELECT;
        if (smp_fb_moving)
            out[n++] = 6;                        /* MOVE HERE */
        else if (!on_folder)
            out[n++] = 5;                        /* MOVE SELECTED */
        if (!on_folder && menu_marks == 1)
            out[n++] = 1;                        /* RENAME */
        out[n++] = 2;                            /* DELETE */
        out[n++] = 7;                            /* CREATE FOLDER */
    } else if (on_folder) {
        out[n++] = 3; out[n++] = 2; out[n++] = 8;
    } else if (smp_fb_bank_view && menu_marks) {
        out[n++] = 3; out[n++] = 8; out[n++] = FB_DESELECT; out[n++] = 2;
        if (menu_marks == 1) {
            out[n++] = 0; out[n++] = 1;
        }
    } else {
        out[n++] = 0; out[n++] = 1; out[n++] = 2; out[n++] = 3; out[n++] = 8;
    }
    if (!on_folder) {
        out[n++] = FB_PREVIEW;
        out[n++] = FB_AUTO_PREVIEW;
    }
    return n;
}

int smp_fb_nactions(int on_folder)
{
    signed char actions[10];
    return file_actions(on_folder, actions);
}

int smp_fb_action(int on_folder, int index)
{
    signed char actions[10];
    int count = file_actions(on_folder, actions);
    return actions[index < 0 ? 0 : index >= count ? count - 1 : index];
}

/* v0.39: ERASE MOD DATA's screens (erase.c; the keys in rec.c): the two questions, the
 * progress, the result. -> 1 if drawn */
static void hex6(char *o, u32 v)
{
    for (int k = 0; k < 6; k++)
        o[k] = "0123456789ABCDEF"[(v >> (20 - 4 * k)) & 15u];
    o[6] = 0;
}

static int er_draw(void *c)
{
    extern int smp_er_shown(void), smp_er_err, smp_er_can_resume(void);
    extern u32 smp_er_percent(void), smp_er_sector;
    int es = smp_er_shown();
    if (smp_fb_menu < 4 && !es)
        return 0;
    LABEL(c, 64, 57, "%s", "ERASE MOD DATA");
    hline(c, 0, 127, 55, 0);
    if (es == 1 || es == 2) {
        int pc = (int)smp_er_percent();
        TEXT(c, FONT, 64, 40, CENTRED, "%s %d%%", es == 1 ? "ERASING" : "VERIFYING", pc > 100 ? 100 : pc);
        box(c, 14, 25, 113, 33, 0);
        if (pc > 0)
            fill(c, 15, 26, 15 + (97 * (pc > 100 ? 100 : pc)) / 100, 32);
        LABEL(c, 64, 12, "%s", "DO NOT POWER OFF");
    } else if (es == 3) {
        TEXT(c, FONT, 64, 38, CENTRED, "%s", "ERASED");
        LABEL(c, 64, 24, "%s", "RESTART THE DIGITONE");
        LABEL(c, 64, 12, "%s", "YES / NO: CLOSE");
    } else if (es == 4) {
        /* v0.40: what failed, where, and what to do: a failure a new try may get past carries
         * on when asked again (the samples are already gone: their headers went first) */
        static const char *const why[7] = {"", "REFUSED", "CARD ERASE FAILED", "CARD READ FAILED", "NOT ERASED",
                                           "+DRIVE NOT READY", "CARD STAYED BUSY"};
        char h[7];
        hex6(h, smp_er_sector);
        int go_on = smp_er_can_resume();
        TEXT(c, FONT, 64, 42, CENTRED, "%s", go_on ? "ERASE PAUSED" : "ERASE FAILED");
        LABEL(c, 64, 31, "%s", why[smp_er_err >= 1 && smp_er_err <= 6 ? smp_er_err : 0]);
        LABEL(c, 64, 22, "AT SECTOR %s", h);
        LABEL(c, 64, 10, "%s", go_on ? "ASK AGAIN TO CONTINUE" : "RESTART, THEN AGAIN");
    } else if (smp_fb_menu == 4) {
        TEXT(c, FONT, 64, 40, CENTRED, "%s", "ERASE ALL SAMPLES");
        TEXT(c, FONT, 64, 30, CENTRED, "%s", "AND MOD DATA?");
        LABEL(c, 64, 14, "%s", "YES / NO");
    } else {
        TEXT(c, FONT, 64, 40, CENTRED, "%s", "ARE YOU SURE?");
        TEXT(c, FONT, 64, 30, CENTRED, "%s", "IT CANNOT BE UNDONE");
        LABEL(c, 64, 14, "%s", "YES / NO");
    }
    return 1;
}

/* The action sheet overlays the full-width parent list. The selected name keeps
 * the same width and marquee phase underneath it and after it closes. */
#define FB_W 21
#define FB_SLOT_W 21
#define FB_BANK_NAME_W 16  /* native RAM entry format "%c%03d:%.16s" */
_Static_assert(FB_SLOT_W <= FB_W && FB_BANK_NAME_W <= FB_W && FB_W < 24, "a row's name fits its buffers (FB_W + 3, the record's 24)");
char smp_fb_rowtext[6][24] __attribute__((section(".data")));   /* each row's name as drawn, once all are (the gate reads it) */
#define FB_TITLE_W 22                           /* native menu title names the current folder */
char smp_fb_titletext[24] __attribute__((section(".data")));    /* as last drawn (the gate reads it) */
static char rows_drawn[6][24] __attribute__((section(".data")));
static void row_text(int r, const char *nm)
{
    int j = 0;
    for (; j < 23 && nm[j]; j++)
        rows_drawn[r][j] = nm[j];
    for (; j < 24; j++)
        rows_drawn[r][j] = 0;
}
static u32 fb_key(void)                         /* which row is selected, where */
{
    u32 menu = smp_fb_menu == 1 ? 0u : (u32)smp_fb_menu;
    return 0x80000000u | (u32)((smp_fb_store + 2) & 3) << 28 | (u32)((smp_fb_folder + 8) & 0xFF) << 20
           | (menu & 7u) << 16 | (u32)(smp_fb_cur & 0xFFFF);   /* 0..6: v0.39's ERASE menus too */
}

/* rec_poll, every UI pass: the selected row's marquee (above) */
void smp_marquee_poll(void)
{
    if (smp_fb_open) {
        u32 key = fb_key();
        if (key == mq_key) {                    /* the same row: only the clock (no lookups) */
            mq_follow(key, 0, 0);
            return;
        }
        int n = smp_fb_count(), slot;
        if (smp_fb_cur < 0 || smp_fb_cur >= n || smp_fb_menu == 2) {
            mq_follow(key, 0, 0);
            return;
        }
        int f = smp_fb_item(smp_fb_cur, &slot), w = FB_W;
        char ln[64];
        const char *nm = ln;
        if (slot < 0)
            nm = fb_folder_name(f);
        else if (smp_fb_store == 1)
            nm = smp_lib_name(slot);
        else {
            slot_name(slot + 1, ln, 63);
            w = smp_fb_bank_view ? FB_BANK_NAME_W : FB_SLOT_W;
        }
        if (slot >= 0 && fb_st(slot))
            w -= FB_ST_CHARS;
        mq_follow(key, nm, w);
    } else if (smp_lst_open && list_slot >= 0) {
        char ln[64];
        if (LIST_KEY(list_slot) == mq_key)
            mq_follow(mq_key, 0, 0);
        else {
            slot_name(list_slot, ln, 63);
            mq_follow(LIST_KEY(list_slot), ln, LIST_W);
        }
    } else
        mq_key = 0xFFFFFFFFu;                   /* closed: it starts again when opened */
}

/* Digitakt II's SampleManager uses its narrow menu font, seven eight-pixel
 * rows and a separate three-column action view (OS 1.17, manual pp. 70–72). */
static void clear(void *c, int x0, int y0, int x1, int y1);
extern int smp_fb_quick, smp_quick_slot;
extern u32 smp_frames(int slot);

static int fb_text_width(const char *s)
{
    const u8 *width = *(const u8 *const *)0x402941D8u;   /* narrow font's 256 advances */
    int n = 0;
    for (; *s; s++) n += width[(u8)*s] + 1;
    return n > 0 ? n - 1 : 0;
}

/* SampleBrowserPopupMenuView uses the stock 3-wide menu face. Its ink is
 * recorded separately from the directory face and its word-space is 2px. */
#define FB_ACTION_FONT 0x44507ED8u   /* raw 0x40293c64; DT2 0x402a9674 */
#define FB_BANK_FONT   0x44507E78u   /* DT2's fixed destination letter */

/* These seven-pixel bands start on row 1 of an eight-pixel cell. On the
 * full sample manager they extend through the title area of the OLED. */
static void fb_inverse_band(void *c, int x0, int x1, int y)
{
    const int *canvas = (const int *)c;
    if (x0 < 0 || x1 >= canvas[1] || y < 0 || y + 6 >= canvas[2]) return;
    u32 *column = (u32 *)canvas[4] + x0 * canvas[3] + (y >> 5);
    u32 mask = 0xfe000000u >> (y & 31);
    for (int x = x0; x <= x1; x++, column += canvas[3]) *column ^= mask;
}

static void fb_heading(void *c, int samp, int marked, int pending)
{
    char num[4];
    num3(num, samp);
    if (fb_load_retry && marked && smp_fb_store == 1 && pending)
        TEXT(c, PICKER_FONT, 63, 58, CENTRED, "LOADING %d  RETRY %d", pending, marked);
    else if (fb_load_retry && marked && smp_fb_store == 1)
        TEXT(c, PICKER_FONT, 63, 58, CENTRED, "LOAD AGAIN: %d LEFT", marked);
    else if (pending)
        TEXT(c, PICKER_FONT, 63, 58, CENTRED, "LOADING TO PROJECT %d", pending);
    else if (marked)
        TEXT(c, PICKER_FONT, 63, 58, CENTRED, "%d SELECTED", marked);
    else if (smp_fb_quick)
        TEXT(c, PICKER_FONT, 63, 58, CENTRED, "ASSIGN SAMPLE %c A%s", 0x9b, num);
    else if (smp_fb_store < 0)
        TEXT(c, PICKER_FONT, 63, 58, CENTRED, "%s", "SAMPLES");
    else if (smp_fb_store == 0)
        TEXT(c, PICKER_FONT, 64, 58, CENTRED, "RAM %c BANK A", 0x9b);
    else {
        char title[FB_TITLE_W + 3];
        const char *label = "/";
        if (smp_fb_folder >= 0) {
            fit_name(smp_lib_folder_name(smp_fb_folder), FB_TITLE_W, -1, title);
            label = title;
        }
        int x = 60 - (9 + fb_text_width(label)) / 2;
        if (x < 1) x = 1;
        folder_icon(c, x, 58);
        TEXT(c, PICKER_FONT, x + 9, 58, 0, "%s", label);
        int j = 0;
        for (; j < 23 && label[j]; j++) smp_fb_titletext[j] = label[j];
        for (; j < 24; j++) smp_fb_titletext[j] = 0;
    }
    fb_inverse_band(c, 0, 125, 57);
    SET_PIXEL(c, 0, 57, 0); SET_PIXEL(c, 125, 57, 0);
    SET_PIXEL(c, 0, 63, 0); SET_PIXEL(c, 125, 63, 0);
}

static void fb_rail(void *c, int top, int total)
{
    /* Native right-arrow tab at the edge of the list. */
    vline(c, 127, 0, 28, 0);
    vline(c, 127, 34, 63, 0);
    vline(c, 126, 30, 32, 0);
    on(c, 127, 31);
    if (total <= 7) return;
    int bank = smp_fb_store == 0 && smp_fb_bank_view;
    int height = bank ? 2 : (56 * 7 + total / 2) / total;
    if (height < 2) height = 2;
    int start = bank ? 56 : 55;
    int first = start - top * (start + 1 - height) / (total - 7), last = first - height + 1;
    for (int y = 0; y <= start; y++) {
        if (y == first || y == last) hline(c, 121, 125, y, 0);
        else if (y < first && y > last) { on(c, 121, y); on(c, 125, y); }
        else { on(c, 123 + ((y & 1) ? -1 : 0), y); if (y & 1) on(c, 124, y); }
    }
}

static void fb_sample_line(void *c, int slot, int y, int selected, int right, char *nm)
{
    int drive = smp_fb_store == 1;
    int resident = drive ? smp_lib_slot_of(slot) : slot;
    int stereo = fb_st(slot);
    char full[64], num[4];
    const char *name;
    if (drive) name = smp_lib_name(slot);
    else { slot_name(slot + 1, full, 63); name = full; }
    int flat = !drive && smp_fb_bank_view;
    int w = drive ? FB_W : flat ? FB_BANK_NAME_W : FB_SLOT_W;
    if (stereo) w -= FB_ST_CHARS;
    fit_name(name, w, selected ? mq_off(fb_key()) : flat ? 0 : -1, nm);
    if (drive) {
        TEXT(c, PICKER_FONT, 8, y, 0, "%s", nm);
        if (stereo || resident >= 0) clear(c, stereo ? 74 : 88, y - 1, right, y + 5);
        if (stereo) TEXT(c, PICKER_FONT, 75, y, 0, "%s", "ST");
        if (resident >= 0) {
            num3(num, resident + 1);
            TEXT(c, PICKER_FONT, 92, y, 0, "A%s", num);
            vline(c, 89, y + 1, y + 3, 0); on(c, 90, y + 2);
        }
    } else {
        num3(num, slot + 1);
        TEXT(c, PICKER_FONT, 8, y, 0, "A%s:%s", num, nm);
        clear(c, stereo ? 83 : 97, y - 1, right, y + 5);
        if (smp_slot_empty(slot)) return;
        if (stereo) TEXT(c, PICKER_FONT, 84, y, 0, "%s", "ST");
        /* Keep intermediate arithmetic in range at the full sample-pool size. */
        u32 bytes = smp_frames(slot) * (smp_slot_fmt(slot) == 1 ? 2u : 4u);
        u32 mb100 = (bytes >> 20) * 100u + (((bytes & 0xfffffu) * 100u + 0x80000u) >> 20);
        TEXT(c, PICKER_FONT, 98, y, 0, "%d.%02dMB", (int)(mb100 / 100u), (int)(mb100 % 100u));
    }
}

static void fb_list(void *c, int n, int top, int marked_count)
{
    int right = n > 7 ? 119 : 125;
    for (int r = 0; r < 6; r++) row_text(r, "");
    for (int r = 0; r < 7 && top + r < n; r++) {
        int i = top + r, y = 50 - 8*r, slot, active = i == smp_fb_cur;
        int f = smp_fb_item(i, &slot);
        int marked = slot >= 0 ? smp_fb_marked(slot) :
                     marked_count && f != FB_BANK_OFF && smp_fb_folder_full(f);
        char nm[FB_W + 3];
        if (f == FB_BANK_OFF) {
            TEXT(c, PICKER_FONT, 8, y, 0, "%s", "A000:OFF");
            nm[0] = 'O'; nm[1] = 'F'; nm[2] = 'F'; nm[3] = 0;
        } else if (slot < 0) {
            fit_name(fb_folder_name(f), FB_W, active ? mq_off(fb_key()) : -1, nm);
            TEXT(c, PICKER_FONT, 8, y, 0, "%s", nm);
            folder_icon(c, right - 10, y);
        } else fb_sample_line(c, slot, y, active, right, nm);
        if (r < 6) row_text(r, nm);
        if (marked) {
            on(c, 2, y + 2); on(c, 3, y + 1); on(c, 4, y + 2); on(c, 5, y + 3); on(c, 6, y + 4);
        }
        if (active) fb_inverse_band(c, 0, right, y - 1);
    }
    for (int r = 0; r < 6; r++)
        for (int j = 0; j < 24; j++) smp_fb_rowtext[r][j] = rows_drawn[r][j];
    fb_rail(c, top, n);
}

static void fb_action_line(void *c, int act, int y, int all)
{
    extern int smp_quick_menu_slot, smp_fb_auto_preview;
    static const char *const names[] = {"", "RENAME", "", "", "LOAD TO PROJECT", "MOVE SELECTED",
        "MOVE HERE", "CREATE FOLDER", "SELECT UNUSED", "PREVIEW", "", "", "DESELECT ALL"};
    if (act == FB_QUICK_ASSIGN) {
        if (smp_quick_menu_slot > 0)
            TEXT(c, FB_ACTION_FONT, 63, y, 0, "ASSIGN TO A%03d", smp_quick_menu_slot);
        else
            TEXT(c, FB_ACTION_FONT, 63, y, 0, "%s", "NO FREE SLOT");
    } else if (act == 0)
        TEXT(c, FB_ACTION_FONT, 63, y, 0, "LOAD TO TRK %02d", (int)UI_TRACK + 1);
    else if (act == 2)
        TEXT(c, FB_ACTION_FONT, 63, y, 0, "%s", smp_fb_store ? "DELETE" : "UNLOAD");
    else if (act == 3)
        TEXT(c, FB_ACTION_FONT, 63, y, 0, "%s", all ? "DESELECT ALL" : "SELECT ALL");
    else if (act == FB_AUTO_PREVIEW)
        TEXT(c, FB_ACTION_FONT, 63, y, 0, "AUTO-PREVIEW %c", smp_fb_auto_preview ? 0x16 : 0x15);
    else if (act >= 0 && act < (int)(sizeof names / sizeof names[0]))
        TEXT(c, FB_ACTION_FONT, 63, y, 0, "%s", names[act]);
}

static void fb_actions_draw(void *c, int marked)
{
    int slot, f = smp_fb_item(smp_fb_cur, &slot), on_folder = slot < 0;
    int del = smp_fb_delete_count(slot, f);
    /* The native action view leaves the first 18 pixels of the parent list
     * dimmed. Folder/file operations and their state still belong to rec.c. */
    for (int y = 0; y <= 63; y++)
        for (int x = 0; x < 17; x++)
            if (!((63-y) & 1) || ((x ^ ((63-y) >> 1)) & 1) == 0) SET_PIXEL(c, x, y, 0);
    clear(c, 17, 0, 127, 63);
    vline(c, 18, 0, 28, 0); vline(c, 18, 34, 63, 0);
    vline(c, 18, 30, 32, 0); on(c, 17, 31);
    vline(c, 58, 1, 63, 1);
    int count = marked ? marked : !on_folder;
    /* Native sidebar thresholds. Five-digit library counts use its left
     * margin to keep the full value inside the separator at column 58. */
    if (count == 0)
        TEXT(c, FB_ACTION_FONT, 23, 55, 0, "%s", "NO SAMPLE");
    else if (count < 10)
        TEXT(c, FB_ACTION_FONT, 23, 55, 0, "%d SAMPLE%s", count, count == 1 ? "" : "S");
    else
        TEXT(c, FB_ACTION_FONT, count >= 10000 ? 21 : 23, 55, 0, "%d SAMP", count);
    TEXT(c, FB_ACTION_FONT, 23, 49, 0, "%s", "SELECTED");
    hline(c, 23, 54, 43, 1);
    if (smp_fb_store == 1 && !smp_fb_quick) {
        TEXT(c, PICKER_FONT, 23, 33, 0, "%s", "DESTIN.:");
        TEXT(c, PICKER_FONT, 23, 25, 0, "%s", "RAM");
        TEXT(c, PICKER_FONT, 23, 19, 0, "%s", "BANK");
        TEXT(c, FB_BANK_FONT, 46, 21, CENTRED, "%s", "A");
    }
    if (smp_fb_menu == 2) {
        const char *w = smp_fb_store == 1 ? "DELETE" : "UNLOAD";
        if (del == 1) TEXT(c, PICKER_FONT, 63, 42, 0, "%s?", w);
        else TEXT(c, PICKER_FONT, 63, 42, 0, "%s %d?", w, del);
        TEXT(c, PICKER_FONT, 63, 34, 0, "%s", "YES / NO");
        return;
    }
    int n = smp_fb_nactions(on_folder), first = smp_fb_mcur >= 8 ? smp_fb_mcur - 7 : 0;
    int all = on_folder ? smp_fb_folder_full(f) : !smp_fb_explicit_selection() && smp_fb_here_full();
    for (int i=first; i<n && i<first+8; i++) {
        int y = 58 - 8*(i-first);
        fb_action_line(c, smp_fb_action(on_folder,i),y,all);
        if (i == smp_fb_mcur) fb_inverse_band(c, 60, n > 8 ? 118 : 122, y - 1);
    }
    if (n > 8) {
        /* Single marked +Drive file: a 5-pixel rail over all eight rows. */
        int height = (64 * 8 + n / 2) / n;
        int top = 63 - first * (64 - height) / (n - 8);
        int bottom = top - height + 1;
        for (int y = 0; y < 64; y++) {
            if (y == top || y == bottom) hline(c, 123, 127, y, 0);
            else if (y > bottom && y < top) { on(c, 123, y); on(c, 127, y); }
            else if (y & 1) { on(c, 124, y); on(c, 126, y); }
            else on(c, 125, y);
        }
    }
}

void smp_fb_draw(void *c, int samp)
{
    clear(c, 0, 0, 127, 63);
    if (er_draw(c)) return;
    int marked = smp_fb_mark_count(), n = smp_fb_count();
    fb_heading(c, smp_fb_quick ? smp_quick_slot : samp, marked, smp_lib_pending());
    if (n == 0) {
        TEXT(c, PICKER_FONT, 63, 28, CENTRED, "%s", smp_fb_store == 1 ? (smp_fb_folder == -1 ? "+DRIVE EMPTY" : "EMPTY FOLDER") : "NO SAMPLES");
        fb_rail(c, 0, 0);
        return;
    }
    if (smp_fb_cur >= n) smp_fb_cur = n - 1;
    if (smp_fb_cur < 0) smp_fb_cur = 0;
    /* SampleManager's selected row advances within the seven visible slots
     * before its directory window shifts by a single row (DT2 0x40114aac). */
    u32 directory = ((u32)(smp_fb_store + 1) << 16) | ((u32)smp_fb_bank_view << 15) | (u32)(smp_fb_folder + 8);
    if (directory != fb_last_directory) {
        fb_last_directory = directory;
        fb_first = 0;
    }
    if (fb_first > n - 7) fb_first = n > 7 ? n - 7 : 0;
    if (smp_fb_cur < fb_first) fb_first = smp_fb_cur;
    if (smp_fb_cur >= fb_first + 7) fb_first = smp_fb_cur - 6;
    fb_list(c, n, fb_first, marked);
#ifdef MOD_VERSION
    if (smp_fb_store == -1 && !smp_fb_menu)
        LABEL(c, 64, 3, "%s", "MOD v" MOD_VERSION);
#endif
    if (smp_fb_menu == 3) {                     /* v0.39: +DRIVE's own menu (the top): ERASE MOD DATA */
        for (int y = 0; y <= 54; y++)
            for (int x = 65; x <= 124; x++)
                SET_PIXEL(c, x, y, 0);
        vline(c, 65, 0, 54, 1);
        TEXT(c, FONT, 68, 46, 0, "%s", "ERASE MOD");
        TEXT(c, FONT, 68, 37, 0, "%s", "DATA");
        box(c, 66, 35, 124, 54, 0);
        return;
    }
    if (smp_fb_menu) fb_actions_draw(c, marked);
}

/* ep/stretch: SMEAR's page 2 (De-Pattern's RIFT v0.19..v0.22, on our page 2's strip: x0 25, cy 24,
 * SRC_WAVE_COLUMNS wide). Under the knobs' pictures, the sample's waveform strip, SMEAR's loop (STRT,
 * SIZE: live.py's lstart and lsize), the read point (the DSP's own: smear's stage writes it as the
 * voice's playhead) and a cloud of grains around it, drawn from the knobs (not grain for grain) */
static void smr_cloud(void *c, void *view)
{
    int slot = value(view, SMP_SAMP_ID, 0);
    int x0 = 25, w = SRC_WAVE_COLUMNS, cy = 24;
    waveform(c, slot, x0, cy);
    if (slot < 1 || !smp_overview(slot - 1)) {
        ph_was = -1;
        ph_draw_n = wr_draws - 1u;
        return;
    }
    int st = value(view, SMR_STRT_ID, 0), sz = value(view, SMP_SIZE_ID, 0);
    if (st > 120) st = 120;                     /* (fine: 0..120, as the DSP reads them against 120) */
    if (sz > 120) sz = 120;
    int a = st * (w - 1) / 121;                 /* lstart = STRT of the sample */
    int b = a + (sz * sz) * (w - 1 - a) / (120 * 120);   /* lsize = SIZE^2 of the rest */
    if (b < a + 1) b = a + 1;
    marker(c, x0 + a, cy, 0);
    marker(c, x0 + b, cy, 0);
    playhead(c, x0, w, cy);
    int ph = ph_was;
    if (ph < 0)
        return;
    int xp = x0 + (int)((unsigned)ph * (unsigned)(w - 2) / POS_ONE);
    int spry = value(view, SMR_SPRY_ID, 0), dens = value(view, SMR_DENS_ID, 0), ovlp = value(view, SMR_OVLP_ID, 0);
    int reach = 1 + spry * spry * (b - a) / (127 * 127 * 2);   /* half the loop at SPRY's top */
    int n = 2 + dens / 16, len = 1 + ovlp / 32;
    u32 seed = ((*(volatile u32 *)0x4058E8D4u) >> 4) * 2654435761u + (u32)ph;
    for (int g = 0; g < n; g++) {
        seed = seed * 1664525u + 1013904223u;
        int dx = (int)((seed >> 8) % (u32)(2 * reach + 1)) - reach;
        int dy = (int)((seed >> 20) % 15u) - 7;
        int gx = xp + dx;
        for (int k = 0; k < len; k++) {
            int x = gx + k;
            if (x >= x0 && x < x0 + w) {
                on(c, x, cy + dy);
                on(c, x, cy + dy + 1);
            }
        }
    }
}

/* the top row's four controls as small pictures of what they do (RIFT v0.22), each in its 25 x 17 place:
 *   OVLP two grains, closer together as it rises; SPRY grains scattered round the read point, wider as
 *   it rises; PRND grains at random pitches, further from the line as it rises; WIN the window itself */
static const u8 smr_wins[7][19] = {
    {0, 0, 0, 0, 0, 0, 2, 5, 10, 12, 10, 5, 2, 0, 0, 0, 0, 0, 0}, {0, 0, 0, 1, 2, 4, 6, 9, 11, 12, 11, 9, 6, 4, 2, 1, 0, 0, 0},
    {0, 6, 8, 6, 4, 2, 2, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0}, {0, 1, 3, 4, 5, 7, 8, 9, 11, 12, 11, 9, 8, 7, 5, 4, 3, 1, 0},
    {0, 1, 1, 2, 3, 4, 4, 5, 6, 6, 7, 8, 9, 9, 10, 11, 11, 11, 0}, {0, 1, 3, 5, 7, 8, 10, 11, 12, 12, 12, 11, 10, 8, 7, 5, 3, 1, 0},
    {12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12}};
static const signed char smr_scat[7] = {-6, 3, -2, 7, -9, 1, 5};

static void smr_hump(void *c, int x, int y, int w)               /* a grain's envelope, W wide, 10 high */
{
    int h2 = (w - 1) * (w - 1), prev = -1;
    for (int k = 0; k < w; k++) {
        int d = 2 * k - (w - 1);
        int yy = y + 10 - 10 * d * d / (h2 ? h2 : 1);
        if (prev >= 0)
            vline(c, x + k, prev, yy, 0);
        else
            on(c, x + k, yy);
        prev = yy;
    }
}

static void smr_icon(void *c, void *view, u32 id, int x, int y)
{
    int top, v = value(view, id, &top);
    if (top <= 0) top = 127;
    hline(c, x + 2, x + 22, y + 1, 0);                              /* the ground line */
    if (id == SMR_OVLP_ID) {
        int gap = 10 - v * 9 / top;
        int x1 = x + 12 - (gap + 11) / 2;
        smr_hump(c, x1, y + 2, 11);
        smr_hump(c, x1 + gap, y + 2, 11);
    } else if (id == SMR_SPRY_ID) {
        int reach = 1 + v * 9 / top;
        vline(c, x + 12, y + 2, y + 14, 1);                          /* the read point */
        for (int g = 0; g < 7; g++) {
            int gx = x + 12 + smr_scat[g] * reach / 9;
            int gy = y + 4 + (g * 5) % 10;
            on(c, gx, gy); on(c, gx + 1, gy); on(c, gx, gy + 1); on(c, gx + 1, gy + 1);
        }
    } else if (id == SMR_PRND_ID) {
        int reach = v * 6 / top;
        hline(c, x + 2, x + 22, y + 8, 1);                          /* the note's pitch */
        for (int g = 0; g < 5; g++) {
            int gx = x + 3 + 4 * g, gy = y + 8 + smr_scat[g + 1] * reach / 9;
            hline(c, gx, gx + 2, gy, 0);
        }
    } else {                                                        /* WIN */
        int k = v * 7 >> 7;
        const u8 *h = smr_wins[k > 6 ? 6 : k];
        for (int j = 0; j < 19; j++)
            vline(c, x + 3 + j, y + 2, y + 2 + h[j], 0);
    }
}

static void smr_page2(void *view, void *c)
{
    for (int i = 0; i < 4; i++) {               /* the top row: OVLP SPRY PRND WIN as pictures */
        u32 id = smp_smr2_ids[i];
        if (!id)
            continue;
        smr_icon(c, view, id, CELL_X(i), 42);
        if (shows(i)) {
            char vb[32];
            vb[0] = 0;
            val_text(view, id, vb);
            vb[6] = 0;
            LABEL(c, CELL_X(i) + 12, 42 - 7, "%s", vb);
        }
        if (locked(view, id))
            invert(c, CELL_X(i) - 1, 42, CELL_X(i) + 24, 58);
    }
    smr_cloud(c, view);
    for (int i = 4; i < 8; i++) {               /* the bottom row: its labels (FRZ: a bar while frozen) */
        u32 id = smp_smr2_ids[i];
        if (!id)
            continue;
        int x = CELL_X(i - 4);
        if (shows(i)) {
            char vb[32];
            vb[0] = 0;
            val_text(view, id, vb);
            vb[6] = 0;
            LABEL(c, x + 12, 0, "%s", vb);
        } else
            LABEL(c, x + 12, 0, "%.5s", NAME_SHORT(id));
        if (id == SMR_FRZ_ID && value(view, id, 0) >= SMR_FRZ_ON)
            fill(c, x + 1, 8, x + 23, 9);
        if (locked(view, id))
            invert(c, x - 1, 0, x + 24, 6);
    }
}

/* stereo lane (2026-12-19, Eugene): the track's STEREO / MONO (rec.c, FUNC + SAMP's knob pushed; machines.ST_REC).
 * On the SRC page, while the slot's sample is stereo: in C's dotted box two rings (stereo) or one (mono); C itself
 * stays without a control (the DT2's hidden Crossfade is there). For a second after a toggle, a box saying which. */
#define KIT_NOW (*(volatile u32 *)0x800052A0u)
u32 smp_st_msg_at __attribute__((section(".data"))) = 0;    /* the time of the last toggle (0: none) */
int smp_st_msg_mono __attribute__((section(".data"))) = 0;

int smp_st_mono(int track)                      /* the track's sound is set MONO */
{
    if (track < 0 || track > 15 || !KIT_NOW)
        return 0;
    volatile u16 *w = (volatile u16 *)(KIT_NOW + 52u + 1163u * (u32)track + 0x14u + 2u * SMP_ST_SLOT);
    return (*w >> 8) >= SMP_ST_TOP;
}

int smp_src_on_screen(int track)                /* TRACK's SRC page (1 or 2) is what the screen last drew */
{
    u32 now = *(volatile u32 *)0x4058E8D4u;
    return smp_list_view && lst_seen_draw == wr_draws && list_trk == track && now - lst_seen_at < 3000u;
}

/* stereo lane (Eugene, 2026-12-19: "a small tag in the title bar"; knob C's empty box left alone, it may hold the
 * DT2's Crossfade one day): MONO, at the title bar's right end, dark on its light bar, only on a track set MONO
 * (FUNC + D) whose sample is stereo: the one case where the track plays other than the file */
int smp_st_tags __attribute__((section(".data"))) = 0;   /* tags drawn (the gate reads it) */
/* t960 (Eugene: the title bar is the page's name overlay, and its right end holds the tempo): a 3 x 5 letter in the
 * column right of the SAMP box, at the top row's height (rows 15..19, x 124..126), above the page boxes (rows 32..42),
 * on both pages: M a stereo sample set MONO, S a stereo sample played STEREO; a mono sample: nothing */
static u32 st_tag_at __attribute__((section(".data"))) = 0;      /* the draw (wr_draws + 1) whose page asked for it */
static int st_tag_m __attribute__((section(".data"))) = 0;
static void st_tag(void *c, int slot)           /* the page asks; drawn after the stock screen (page.c) */
{
    extern int smp_slot_fmt(int k);
    (void)c;
    if (slot > 0 && smp_slot_fmt(slot - 1) == 2) {
        st_tag_at = wr_draws + 1u;
        st_tag_m = smp_st_mono(UI_TRACK);
    }
}

void smp_st_tag_draw(void *c)                   /* page.c, after the stock screen */
{
    static const u8 M[5] = {5, 7, 7, 5, 5}, S[5] = {3, 4, 2, 1, 6};   /* rows, bit 2 the left column */
    if (st_tag_at != wr_draws + 1u)
        return;
    const u8 *g = st_tag_m ? M : S;
    for (int r = 0; r < 5; r++)
        for (int k = 0; k < 3; k++)
            if (g[r] & (4 >> k))
                on(c, 124 + k, 63 - (15 + r)); /* y from the bottom */
    smp_st_tags++;
}

static void st_message(void *c)
{
    u32 now = *(volatile u32 *)0x4058E8D4u;
    if (!smp_st_msg_at)
        return;
    if ((int)(now - smp_st_msg_at) > 1500) {    /* a second: the clock counts 1,500 a second; signed: the time is
                                                 * stored | 1 (0: none), a tick past an even now */
        smp_st_msg_at = 0;
        smp_overlay_dirty = 1;                  /* once more, without it */
        return;
    }
    ((void (*)(void *, int, int, int, int, int))0x40114842u)(c, 37, 23, 91, 39, 0);
    box(c, 38, 24, 90, 38, 0);
    LABEL(c, 64, 29, "%s", smp_st_msg_mono ? "MONO" : "STEREO");
    smp_overlay_dirty = 1;                      /* drawn again until the second is up */
}

void smp_page_draw(void *view, void *c, int kind, int wave)
{
    u32 ids[8];
    extern int slc_page_seen;
    extern u32 slc_seen_draw;
    slc_page_seen = kind == SMP_SLICE_KIND ? 1 : kind == SMP_GRID_KIND ? 2 : 0;   /* YES: SLICE's menu, GRID's ALLOCATE SLICE (slice.c) */
    slc_seen_draw = wr_draws;                   /* v0.42: drawn in this screen (slice.c's page_up) */
    for (int i = 0; i < 8; i++)
        ids[i] = smp_ids[SMP_IDX(kind)][i];
    smp_transpose_prepare(c);
    int slot = value(view, SMP_SAMP_ID, 0);
    if (wave && kind == SMP_SMEAR_KIND) {       /* ep/stretch: SMEAR's page 2 is its own */
        smr_page2(view, c);
        sample_list(view, slot, kind);
        return;
    }
    if (wave && kind == SMP_TSTRETCH_KIND) {    /* ep/stretch: TSTRETCH's page 2 is page 1 with HITS on A (Eugene
                                                   2026-12-20: the waveform page's raised, unlabelled top row ran
                                                   into the header; HITS had no label) */
        for (int i = 0; i < 8; i++)
            ids[i] = smp_tst2_ids[i];
        wave = 0;
    }
    if (!wave) {                                /* page 1: the widgets and their labels */
        for (int i = 0; i < 8; i++) {
            cell_i = i;
            cell(c, view, kind, ids[i], CELL_X(i & 3), i < 4 ? TOP_Y : BOT_Y, 1, 0);
        }
        cell_i = -1;
        st_tag(c, slot);
        sample_list(view, slot, kind);
        st_message(c);
        return;
    }
    /* page 2: the top row, unlabelled, raised a little; the waveform; the bottom labels */
    for (int i = 0; i < 4; i++)
        cell(c, view, kind, ids[i], CELL_X(i), 42, 0, 0);
    int x0 = 25, cy = 24;                /* DT2 4001762c: 96 x 32 at (25,8) */
    waveform(c, slot, x0, cy);
    int w = SRC_WAVE_COLUMNS;
    if (kind == SMP_GRID_KIND || kind == SMP_SLICE_KIND) {
        /* v0.22, as the DT2: every slice's start marked down the strip, and the slices
         * that play (SLCE, then LEN of them) shaded with a dot matrix; NOTE shades none */
        int n = 0;
        const u8 *col = 0;
        if (kind == SMP_GRID_KIND) {
            int gi = value(view, SMP_GRID_ID, 0) / 24;
            n = smp_grids[gi > 4 ? 4 : gi];
        } else if (slot >= 1) {
            col = smp_slices(slot - 1, &n);
        }
        int s = smp_slice_number(value(view, SMP_SLICE_ID, 0));
        int len = (value(view, SMP_SLEN_ID, 0) >> 1) + 1;
#define SLICE_X(j) ((j) >= n ? x0 + w - 1 : col ? x0 + col[j] * (w - 1) / (100 - 1) : x0 + (j) * w / n)
        /* Eugene 2026-12-18: a slice's own end where it is known (edited on the instrument),
         * else the next start, the last's the sample's end */
#define END_X(j) end_x(col ? slot - 1 : -1, (j), SLICE_X((j) + 1), x0, w)
        if (n > 0 && slot >= 1 && smp_overview(slot - 1)) {     /* (nothing to slice: OFF, EMPTY) */
            if (s > 0) {
                int first = (s > n ? n : s) - 1, end = first + len > n ? n : first + len;
                int a = SLICE_X(first), b = END_X(end - 1);
                for (int x = a; x <= b; x++)
                    for (int y = cy - 16; y < cy + 16; y++)
                        if (((x + y) & 1) == 0)
                            on(c, x, y);
            }
            for (int j = 0; j < n; j++) {
                int x = SLICE_X(j), xe = END_X(j);
                marker(c, x, cy, 0);
                if (xe != SLICE_X(j + 1) && xe != x)  /* an end not at the next start: its own line */
                    marker(c, xe, cy, 0);
            }

            /* v0.27: the slice playing now (where the voice reads), a bar over and under it
             * (owner: as the DT2 lights the slice that plays) */
            int ph = smp_playhead(UI_TRACK);
            if (ph >= 0) {
                int xp = x0 + (int)((unsigned)ph * (unsigned)(w - 2) / POS_ONE);
                for (int j = 0; j < n; j++) {
                    int a = SLICE_X(j), b = END_X(j);
                    if (xp >= a && (xp < b || j == n - 1)) {
                        for (int x = a + 1; x < b; x++)
                            for (int y = 0; y < 2; y++) {
                                on(c, x, cy - SMP_WAVE_AMP - 4 + y);
                                on(c, x, cy + SMP_WAVE_AMP + 3 + y);
                            }
                        break;
                    }
                }
            }
        }
#undef SLICE_X
#undef END_X
    } else if (kind != SMP_WERP_KIND) {
        int a = pos_x(view, SMP_STRT_ID, w), b = a + pos_x(view, SMP_LEN_ID, w);
        if (a < w) marker(c, x0 + a, cy, 0);
        if (b < w && b != a) marker(c, x0 + b, cy, 1);
        if (kind == SMP_KIND0) {
            int lp = pos_x(view, SMP_LOOP_ID, w);
            /* The editable loop position stays visible in FWD/REV too (OS 1.17,
             * ONESHOT SRC: changing G moves the dotted cursor before loop playback). */
            if (lp > 0 && lp < w && lp != a && lp != b)
                marker(c, x0 + lp, cy, 1);
        }
    }
    if (slot >= 1 && smp_overview(slot - 1))
        playhead(c, x0, w, cy);
    else {
        ph_was = -1;
        ph_draw_n = wr_draws - 1u;              /* (no playhead on it: nothing to follow) */
    }
    /* the bottom row: E, F, G's labels (WERP: its icons), H's level as the DT2's pill */
    for (int i = 4; i < 7; i++) {
        if (!ids[i])
            continue;
        int x = CELL_X(i - 4);
        if (kind == SMP_WERP_KIND && ids[i] == SMP_SEG_ID)
            w_seg(c, x, 0, steps_index(value(view, SMP_SEG_ID, 0), smp_seg_steps), 1);
        else if (kind == SMP_WERP_KIND && ids[i] == SMP_MODE_ID)
            w_play(c, x, -2, value(view, SMP_MODE_ID, 0) * 4 / 128, 1, 1);
        else if (ids[i] == SMP_BARS_ID)
            w_bars(c, x, -10, steps_index(value(view, SMP_BARS_ID, 0), smp_bars_steps), 1);
        else if (shows(i)) {                    /* v0.35: SYN held (v0.48: or just turned): the value (O14) */
            char vb[32];
            vb[0] = 0;
            val_text(view, ids[i], vb);
            vb[6] = 0;
            LABEL(c, x + 12, 0, "%s", vb);
        } else
            LABEL(c, x + 12, 0, "%.5s", NAME_SHORT(ids[i]));
    }
    if (ids[7]) {
        int top, v = value(view, ids[7], &top);
        w_pill(c, CELL_X(3), 0, v, top);
    }
    /* v0.50 (impbox: "p-locks are not visible on sample page 2"): a locked control's place on
     * the bottom row inverted, as page 1's cells are (cell()); v0.20..v0.49 drew this row's
     * labels and LEV's pill without looking */
    for (int i = 4; i < 8; i++)
        if (ids[i] && locked(view, ids[i]))
            invert(c, CELL_X(i - 4) - 1, 0, CELL_X(i - 4) + 24, 6);
    st_tag(c, slot);
    sample_list(view, slot, kind);
    st_message(c);
}

/* v0.22: the RECORDER, the DT2's SAMPLING screen as the DN2 has room for it, over the
 * whole screen while it is up (rec.c: FUNC + VOICE). Across the top RECORDER and the
 * source's meter, THRES ticked; SRC on the left; the RECORD box in the middle (what YES
 * does, or what the recorder is doing); THRES on the right; DEST, R.LEN, R.STRT and ARM's
 * switch along the bottom, each over its label, at the knobs' places. */
extern int rec_src, rec_thres, rec_dest, rec_rlen, rec_rstrt, rec_saved_slot;
extern int rec_state, rec_peak, rec_link;
extern u32 rec_frames, rec_heard, rec_room;
#define FRAMES_NOW (*(volatile u32 *)0x4058E8D4u)

static void clear(void *c, int x0, int y0, int x1, int y1)
{
    for (int y = y0; y <= y1; y++)
        for (int x = x0; x <= x1; x++)
            SET_PIXEL(c, x, y, 0);
}

/* a meter position for a level 0..32767: about 60 dB across W pixels (6 dB a step of W/10) */
static int meter_x(int v, int w)
{
    int x = 0, t = 32767;
    while (t > 32 && v < t) {                   /* each halving of the level: W/10 to the left */
        t >>= 1;
        x++;
    }
    int pos = w - x * w / 10;
    return pos < 0 ? 0 : pos;
}

/* v0.22: the DT2's steps after a recording (rec.c): TRIM, NAME, ASSIGN */
extern int rec_phase, trim_slot, nm_cur, as_done, smp_saved;
extern u32 trim_n, trim_s, trim_e;
extern char nm_text[36];
extern int nm_max;
/* v0.46: the name field shows 14 of up to 35 characters, scrolled to keep the cursor in view;
 * << and >> where there is more of the field either side (the DT2's >>) */
#define NM_VIEW 14
static int nm_off __attribute__((section(".data"))) = 0;
static void name_field(void *c, int y, int bar_y0, int bar_y1)
{
    if (nm_cur < nm_off)
        nm_off = nm_cur;
    if (nm_cur >= nm_off + NM_VIEW)
        nm_off = nm_cur - NM_VIEW + 1;
    if (nm_off > 0 && nm_max <= NM_VIEW)
        nm_off = 0;
    for (int v = 0; v < NM_VIEW && nm_off + v < nm_max; v++) {
        int j = nm_off + v, x = 14 + 8 * v;
        char ch = nm_text[j] ? nm_text[j] : ' ';
        if (ch != ' ')
            LABEL(c, x, y, "%c", ch);
        if (j == nm_cur)                        /* the cursor: a bar under it */
            fill(c, x - 3, bar_y0, x + 3, bar_y1);
    }
    if (nm_off > 0)
        LABEL(c, 10, y + 10, "%s", "<<");
    if (nm_off + NM_VIEW < nm_max)
        LABEL(c, 118, y + 10, "%s", ">>");
}

/* the recording's waveform in [x0, x1] about yc, +-h: the slot's overview (100 columns) */
static void wave(void *c, int slot, int x0, int x1, int yc, int h, u32 s, u32 e, u32 n)
{
    const u8 *o = smp_overview(slot);
    int w = x1 - x0 + 1;
    int sx = x0 + (int)((s >> 4) * (u32)w / ((n >> 4) + 1u));
    int ex = x0 + (int)((e >> 4) * (u32)w / ((n >> 4) + 1u));
    if (ex > x1) ex = x1;
    hline(c, x0, x1, yc, 1);
    if (o)
        for (int x = x0; x <= x1; x++) {
            int col = (x - x0) * 100 / w;
            int a = o[col] * h / 255;
            int inside = x >= sx && x <= ex;
            for (int y = yc - a; y <= yc + a; y++)
                if (inside || ((x + y) & 1) == 0)       /* outside the trim: half lit */
                    on(c, x, y);
        }
    vline(c, sx, yc - h - 2, yc + h + 2, 0);
    vline(c, ex, yc - h - 2, yc + h + 2, 0);
    fill(c, sx, yc + h + 1, sx + 2, yc + h + 2);
    fill(c, ex - 2, yc + h + 1, ex, yc + h + 2);
}

/* Digitakt II 1.17 RECORDER TRIM (40022ad8): selected rectangle, border,
 * signed min/max waveform, then the preview cursor. Slice and TRIM have
 * equivalent native mono rasters for the signed extrema in the sample cache. */
extern int trim_gain;
extern u32 trim_pos, trim_span;
/* ep/rec: the waveform by the slice editor's code (slice.c) */
extern void slc_trim_wave(void *, int, u32, u32, u32, int, u32 *, u32 *);
extern int smp_analysis(int *);
extern int smp_analysis_slot(void);
extern int rec_pv_frame(void);
#define TRIM_RECT ((void (*)(void *, int, int, int, int, int))0x40114954u)
#define TRIM_BORDER ((void (*)(void *, int, int, int, int, int))0x40114626u)
#define TRIM_LINE ((void (*)(void *, int, int, int, int))0x40113edcu)
int trim_head_x __attribute__((section(".data"))) = -1;

static int trim_marker_x(u32 frame, u32 first, u32 span)
{
    if (frame <= first) return 1;
    u32 distance = frame - first;
    if (distance >= span)
        return distance - span > (span - 1u) / 126u ? 127 : 126;
    int x = (int)slc_ratio(frame - first, span, 126);
    return x > 0 ? x : 1;
}

/* ep/rec: TRIM's two bars as the Digitakt II 1.17 lays them out (40022730): the top bar
 * lit from x 0 with Y:SAVE, Fn+N:DEL and Fn+Y: and a play arrow in it, left aligned (DT2 3,
 * 32, 67, 86, lit to 95; ours spaced for the DN2's wider label font: 3, 33, 71, 94, to 99);
 * the bottom row |< TRIM, ZOOM, POS, TRIM >| at 5/12, 38, 73, 100/119,
 * all on one line. v0.25..: the top a box across the screen, its text centred; the bottom
 * |<TRIM and TRIM>| two pixels above ZOOM and POS, those cut off at the screen's edge */
#define TEXT_LEFT(c, x, y, s) LABEL_TEXT((c), LABEL_FONT, (x), (y), 0, 0, 0, "%s", (s))
static void trim_end_icon(void *c, int x, int y, int right)
{
    /* |< or >|: a bar, then a triangle pointing at it, 5 pixels high */
    int bar = right ? x + 4 : x;
    for (int k = 0; k < 5; k++)
        on(c, bar, y + k);
    for (int d = 0; d < 3; d++) {               /* the tip next to the bar, widening away */
        int tx = right ? x + 2 - d : x + 2 + d;
        for (int k = 2 - d; k <= 2 + d; k++)
            on(c, tx, y + k);
    }
}

static void trim_bars(void *c)
{
    TEXT_LEFT(c, 3, 57, "Y:SAVE");
    TEXT_LEFT(c, 33, 57, "FN+N:DEL");
    TEXT_LEFT(c, 71, 57, "FN+Y:");             /* DT2 32, 67 and 86, 0..95: our font is wider */
    for (int d = 0; d < 3; d++)                 /* the play arrow */
        for (int k = d; k <= 4 - d; k++)
            on(c, 94 + d, 57 + k);
    TRIM_RECT(c, 0, 55, 99, 63, -1);
    trim_end_icon(c, 5, 1, 0);
    TEXT_LEFT(c, 12, 1, "TRIM");
    TEXT_LEFT(c, 38, 1, "ZOOM");
    TEXT_LEFT(c, 73, 1, "POS");
    TEXT_LEFT(c, 100, 1, "TRIM");
    trim_end_icon(c, 119, 1, 1);
}

static void trim_draw(void *c)
{
    u32 first = 0, span = trim_n;
    if (trim_n && trim_slot >= 0 && smp_analysis(0) == 2 && smp_analysis_slot() == trim_slot) {
        /* ep/rec: the take read: drawn as the slice editor draws (its detail, its hold, its
         * columns), then the trim's region lit over it and the box */
        slc_trim_wave(c, trim_slot, trim_n, trim_span ? trim_pos : 0u,
                      trim_span ? trim_span : trim_n, trim_gain, &first, &span);
        int left = trim_marker_x(trim_s, first, span);
        int right = trim_marker_x(trim_e, first, span);
        TRIM_RECT(c, left, 8, right < left ? left : right, 52, -1);
        TRIM_BORDER(c, 0, 9, 127, 51, 1);
    } else if (smp_overview(trim_slot)) {
        /* An immediate overview remains available during the initial analysis. */
        TRIM_BORDER(c, 0, 9, 127, 51, 1);
        wave(c, trim_slot, 1, 126, 30, 18, trim_s, trim_e, trim_n ? trim_n : 1);
    } else {
        /* v0.637: no waveform read yet (or none to read): START, END and the zoom window are
         * still drawn, as the region between the markers in the window F and G set, so E, H
         * and F show what they do before the analysis has anything to draw */
        first = trim_pos;
        span = trim_span ? trim_span : (trim_n ? trim_n : 1u);
        TRIM_BORDER(c, 0, 9, 127, 51, 1);
        LABEL(c, 64, 30, "%s", "NO WAVEFORM");
        int left = trim_marker_x(trim_s, first, span);
        int right = trim_marker_x(trim_e, first, span);
        TRIM_RECT(c, left, 8, right < left ? left : right, 52, -1);
    }
    int f = rec_pv_frame();
    trim_head_x = f >= 0 && (u32)f >= first && (u32)f - first < span
                ? slc_frame_x((u32)f, first, span) : -1;
    if (trim_head_x >= 1)
        TRIM_LINE(c, trim_head_x, 9, 51, -1);
    trim_bars(c);
}

/* v0.25: FUNC held on FILE NAME: the DT2's character grid under the name */
extern const char nm_grid[];
extern int nm_gsel, smp_func_held;
static void name_grid_draw(void *c)
{
    LABEL(c, 64, 56, "%s", "FILE NAME");
    box(c, 6, 41, 121, 51, 0);
    name_field(c, 44, 42, 42);
    for (int g = 0; nm_grid[g]; g++) {
        int col = g % 14, row = g / 14, x = 12 + 8 * col, y = 29 - 10 * row;
        if (g == nm_gsel)
            box(c, x - 4, y - 2, x + 4, y + 7, 0);
        if (nm_grid[g] != ' ')
            LABEL(c, x, y, "%c", nm_grid[g]);
        else
            hline(c, x - 2, x + 2, y, 1);
    }
}

/* v0.25: the DT2's FILE NAME screen */
static void name_draw(void *c)
{
    if (smp_func_held) {
        name_grid_draw(c);
        return;
    }
    LABEL(c, 64, 56, "%s", "FILE NAME");
    box(c, 6, 36, 121, 48, 0);
    name_field(c, 40, 37, 38);
    LABEL(c, 34, 26, "%s", "FN+ARROW:EDIT");
    LABEL(c, 34, 19, "%s", "FN+NO:DELETE");
    LABEL(c, 34, 12, "%s", "FN+YES:INSERT");
    LABEL(c, 34, 5, "%s", "YES:SAVE");
    LABEL(c, 98, 26, "%s", "U/D:CHAR +/-");
    LABEL(c, 98, 19, "%s", "L/R:MOVE");
    LABEL(c, 98, 12, "%s", "NO:ABORT");
}

/* v0.25: ASSIGN, the DT2's question over the trim screen */
static void assign_draw(void *c)
{
    trim_draw(c);
    clear(c, 3, 18, 124, 46);
    box(c, 3, 18, 124, 46, 0);
    box(c, 5, 20, 122, 44, 0);
    LABEL(c, 64, 35, "%s", "ASSIGN SAMPLE TO TRACK?");
    LABEL(c, 64, 25, "%s", "TRG 1-16   NO:SKIP");
}

/* v0.25: NORMALIZING (and the +Drive's save before it), as the DT2 shows it */
static void work_draw(void *c)
{
    extern int smp_norm_state(void);
    extern int smp_work_pct(void);
    LABEL(c, 64, 34, "%s", smp_norm_state() ? "NORMALIZING..." : "SAVING...");
    int pct = smp_work_pct();
    box(c, 24, 20, 103, 26, 0);
    if (pct > 0)
        fill(c, 25, 21, 25 + (pct > 100 ? 100 : pct) * 77 / 100, 25);
}

/* v0.25: the DT2's screen while it records: the meter, the waveform as it comes in, the
 * time and YES: STOP */
extern u16 rec_wave[];
extern u32 rec_wave_span;
static void recording_draw(void *c, int heard)
{
    LABEL(c, 25, 57, "%s", "RECORDER");
    int mx0 = 54, mx1 = 126, my0 = 55, my1 = 62, w = mx1 - mx0 - 2;
    box(c, mx0, my0, mx1, my1, 0);
    int lv = heard ? meter_x(rec_peak, w) : 0;
    if (lv > 0)
        fill(c, mx0 + 1, my0 + 1, mx0 + lv, my1 - 1);
    box(c, 2, 11, 125, 53, 0);
    hline(c, 4, 123, 32, 1);
    /* ep/rec: each column against the loudest so far, as the Digitakt II 1.17 draws its
     * RECORDING waveform (40022896: the largest peak of the 126 columns is full height). Until
     * then, 19 pixels were full scale, linear: a take at -20 dBFS drew one pixel each side of
     * the centre line, a flat line that twitched (Eugene, 2026-12-18) */
    u32 cols = rec_frames / rec_wave_span + 1u;
    if (cols > 120u)
        cols = 120u;
    u32 top = 1;
    for (u32 x = 0; x < cols; x++)
        if (rec_wave[x] > top)
            top = rec_wave[x];
    for (u32 x = 0; x < cols; x++) {
        int a = (int)(rec_wave[x] * 19u / top);
        vline(c, 4 + (int)x, 32 - a, 32 + a, 0);
    }
    u32 sec = rec_frames / 48000u;
    LABEL(c, 22, 2, "%s", "RECORDING");
    LABEL(c, 64, 2, "%d:%d%d", (int)(sec / 60u), (int)(sec % 60u / 10u), (int)(sec % 10u));
    LABEL(c, 106, 2, "%s", "YES: STOP");
}

/* (v0.631: FLEX REC's two pages, bn_view_draw, and a held step's REC trig on H are gone with FLEX:
 * docs/flex-removal.md) */
void rec_screen_draw(void *c)
{
    if (rec_phase) {
        clear(c, 0, 0, 127, 63);
        if (rec_phase == 1)
            trim_draw(c);
        else if (rec_phase == 2)
            name_draw(c);
        else if (rec_phase == 3)
            assign_draw(c);
        else
            work_draw(c);
        return;
    }
    int heard = rec_heard && FRAMES_NOW + 1u - rec_heard < 1500u;
    int state = heard ? rec_state : 0;
    clear(c, 0, 0, 127, 63);
    if (state == 2) {                           /* v0.25: recording: the DT2's screen */
        recording_draw(c, heard);
        return;
    }

    /* the title and the meter */
    LABEL(c, 25, 57, "%s", "RECORDER");
    hline(c, 0, 50, 54, 0);
    int mx0 = 68, mx1 = 126, my0 = 55, my1 = 62, w = mx1 - mx0 - 2;
    box(c, mx0, my0, mx1, my1, 0);
    int lv = heard ? meter_x(rec_peak, w) : 0;
    if (lv > 0)
        fill(c, mx0 + 1, my0 + 1, mx0 + lv, my1 - 1);
    int tx = mx0 + 1 + rec_thres * w / 120;
    vline(c, tx, my0 - 2, my0 - 1, 0);

    /* SRC, on the left, and over it CHAN (knob B) as its own icon, the DT2's way (v0.44; v0.33
     * ..v0.43 wrote L+R / L / R under SRC): an L and an R cell, the recorded ones filled
     * (L+R both, L or R one). */
    extern int rec_chan;
    const char *src = smp_rec_src[rec_src > SMP_REC_SOURCES - 1 ? SMP_REC_SOURCES - 1 : rec_src];
    LABEL(c, 13, 32, "%s", src);
    LABEL(c, 13, 22, "%s", "SRC");
    {
        int ch = rec_chan < 0 ? 0 : rec_chan > SMP_REC_CHANS - 1 ? SMP_REC_CHANS - 1 : rec_chan;
        int cy0 = 41, cy1 = 47;
        for (int k = 0; k < 2; k++) {
            int x0 = 6 + 8 * k, x1 = x0 + 6;
            int lit = ch == 0 || ch == 3 || ch == k + 1;   /* L+R, STEREO, or this side */
            if (lit) {
                fill(c, x0, cy0, x1, cy1);
                glyph(c, x0 + 2, cy0 + 1, k ? 'R' : 'L', 0);
            } else {
                box(c, x0, cy0, x1, cy1, 1);
                glyph(c, x0 + 2, cy0 + 1, k ? 'R' : 'L', 1);
            }
        }
        /* stereo lane: L+R (one mono take) is the two cells joined, STEREO (3, the DT2's "L R") the
         * two apart, both lit */
        if (ch == 0)
            fill(c, 13, cy0, 13, cy1);
    }

    /* the RECORD box: what YES does, or what the recorder is doing */
    int bx0 = 29, bx1 = 97, by0 = 22, by1 = 48;
    box(c, bx0, by0, bx1, by1, 1);
    int cx = (bx0 + bx1) / 2;
    if (state == 2) {
        fill(c, bx0 + 5, by0 + 15, bx0 + 11, by0 + 21);   /* a solid dot: recording */
        int ds = (int)(rec_frames / 4800u);
        LABEL(c, cx + 6, by0 + 16, "%s", "REC");
        LABEL(c, cx, by0 + 8, "%d.%d S", ds / 10, ds % 10);
        LABEL(c, cx, by0 + 1, "%s", "YES:STOP");
    } else if (state == 1) {
        LABEL(c, cx, by0 + 16, "%s", "ARMED");
        LABEL(c, cx, by0 + 8, "%s", rec_rstrt ? "ON PLAY" : "ON THRES");
        LABEL(c, cx, by0 + 1, "%s", "NO:CANCEL");
    } else if (!heard || rec_link < 0) {
        LABEL(c, cx, by0 + 16, "%s", !heard ? "NO DSP" : "NO LINK");
        LABEL(c, cx, by0 + 8, "%s", !heard ? "STATUS" : "TO DSP");
    } else if (rec_room < 0x10000u) {
        LABEL(c, cx, by0 + 16, "%s", smp_slot_empty(rec_dest < 0 ? 0 : rec_dest) ? "NO ROOM" : "NO FREE SLOT");
        LABEL(c, cx, by0 + 8, "%s", "UNLOAD ONE");
    } else {
        fill(c, bx0 + 4, by0 + 14, bx0 + 18, by0 + 22);   /* YES, cut out of a filled badge */
        glyph(c, bx0 + 6, by0 + 16, 'Y', 0);
        glyph(c, bx0 + 10, by0 + 16, 'E', 0);
        glyph(c, bx0 + 14, by0 + 16, 'S', 0);
        LABEL(c, cx + 11, by0 + 16, "%s", state == 3 ? "AGAIN" : "RECORD");
        /* v0.48: three lines inside the box (rows 24..28, 30..34, 38..42): the third sat on the border */
        extern u32 rec_frame_bytes(void);
        u32 secs = rec_room / (48000u * rec_frame_bytes());   /* int16 at 48 kHz (STEREO: L R) */
        LABEL(c, cx, by0 + 8, "%d S FREE", (int)(secs > 999 ? 999 : secs));
        if (as_done >= 0 && rec_saved_slot >= 0)
            LABEL(c, cx, by0 + 2, "%d ON TRK %d", rec_saved_slot + 1, as_done + 1);
        else if (state == 3 && rec_saved_slot >= 0) {
            extern int smp_rs_last;             /* v0.46: RECORDED full: the take is in the pool only */
            LABEL(c, cx, by0 + 2, smp_rs_last == 2 ? "%d +DRV FULL" : "SAVED %d", rec_saved_slot + 1);
        }
    }

    {                                           /* v0.59: C MON, in the box's top right corner, when on */
        extern int rec_mon;
        if (rec_mon)
            LABEL(c, bx1 - 8, by1 - 5, "%s", "MON");
    }

    /* THRES, on the right */
    LABEL(c, 113, 34, "%d", rec_thres);
    LABEL(c, 113, 22, "%s", "THRES");

    /* the bottom row: the slot the next recording goes into (v0.33: shown, not chosen: the
     * first empty one), R.LEN, R.STRT, ARM */
    w_samp_small(c, 1, 5, rec_dest < 0 ? 0 : rec_dest + 1);   /* v0.47: smaller */
    LABEL(c, 13, 0, "%s", "INTO");
    /* v0.48 (owner: every value of a control at one place and size): R.LEN's MAX and its step
     * counts on R.STRT's line (y 9), one line, no STEPS under some values and not others; the label
     * says what the number is */
    if (rec_rlen <= 0)
        LABEL(c, 47, 9, "%s", "MAX");
    else
        LABEL(c, 47, 9, "%d", rec_rlen);
    LABEL(c, 47, 0, "%s", "R.LEN");
    LABEL(c, 80, 9, "%s", rec_rstrt ? "PLAY" : "THRES");
    LABEL(c, 80, 0, "%s", "R.STRT");
    int on = state == 1 || state == 2;          /* ARM's switch: what the DSP is doing */
    int sx0 = 104, sx1 = 122, sy0 = 8, sy1 = 15;
    box(c, sx0, sy0, sx1, sy1, 0);
    if (on)
        fill(c, sx1 - 8, sy0 + 2, sx1 - 2, sy1 - 2);
    else
        box(c, sx0 + 2, sy0 + 2, sx0 + 8, sy1 - 2, 0);
    LABEL(c, 113, 0, "%s", "ARM");
}
