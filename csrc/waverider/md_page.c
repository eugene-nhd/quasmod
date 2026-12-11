/* PERC's pages drawn as the Machinedrum's main screen (docs/md.md, "The page", v0.20).
 *
 * Under the DN2's header (its title, and the value of a knob as it turns), the MD's main
 * screen, as its own screen code draws it (0x229dd2 and the routines beside it, run in an
 * m68k emulator, dnfw.md.ui), eight rows shorter: the MD's screen has no header.
 *
 *   right, x 48..127: the eight parameters in two rows of four cells 20 wide, each its
 *     name above a knob; dotted lines between the cells and under the names, a solid line
 *     along the bottom; a "clip" over two cells whose parameters belong together.
 *   left: the level bar (LEV); the kit box (inverted), here the track and the machine;
 *     a line under it, here PERC and the page; the machine line at the bottom, inverted:
 *     TRX > BD > SYNT (page 1) or TFX (page 2, the track effects).
 *
 * The knob, its 128 pointers, the clip and the three fonts are the Machinedrum's own,
 * read from the owner's MD OS when the build is made (dnfw.md.ui) and placed in RAM at
 * MDUI_LOAD by the mod; none of it is in this source. Without them (MDUI_LOAD does not
 * hold the blob) md_page_draw returns 0 and page.c draws the page as before.
 *
 *
 * Canvas: 128 x 64, y counting up from the bottom (the MD's own convention too).
 */
#include "wr_gen.h"
#include "transpose_preview.h"

typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

#define GET_VALUE ((int (*)(void *, u32, u8 *))0x4006538E)
#define SET_PIXEL ((void (*)(void *, int, int, int))0x40113B90)
#define RECORD(id) ((const int *)(0x401F7F94u + 60u * (id)))
#define FRAMES (*(volatile u32 *)0x4058E8D4u)                      /* 1,500 a second */
#define UI_TRACK (*(volatile u8 *)0x42431A6Cu)
#define CTL_FRAME ((volatile u16 *)0x80005E60u)
#define TEMPO_WORD 108                                             /* BPM x 120 */
#define MDUI ((const u8 *)MDUI_LOAD)
#define NAME_SHORT_OF(id) (*(const char **)(0x401F7F94u + 60u * (id) + 0x30u))

enum { SMALL, SYM, BIG };

static int ok(void)
{
    return MDUI[0] == 'M' && MDUI[1] == 'D' && MDUI[2] == 'U' && MDUI[3] == 'I'
           && (MDUI[4] << 8 | MDUI[5]) == MDUI_VERSION;
}

static u16 be16(const u8 *p) { return (u16)(p[0] << 8 | p[1]); }

static void put(void *c, int x, int y, int on)
{
    if (x >= 0 && x < 128 && y >= 0 && y < 64)
        SET_PIXEL(c, x, y, on);
}

static void fill(void *c, int x0, int y0, int x1, int y1, int on)
{
    for (int y = y0; y <= y1; y++)
        for (int x = x0; x <= x1; x++)
            put(c, x, y, on);
}

/* a bitmap of columns (data, mask), bit r = row r up from Y: the mask's pixels cleared,
 * then the data's set, as the MD's blit (0x21124c) */
static void blit(void *c, int x, int y, int cols, int rows, const u8 *p, int wide)
{
    for (int k = 0; k < cols; k++) {
        u32 d = wide ? be16(p + 4 * k) : p[2 * k];
        u32 m = wide ? be16(p + 4 * k + 2) : p[2 * k + 1];
        for (int r = 0; r < rows; r++) {
            if (d >> r & 1)
                put(c, x + k, y + r, 1);
            else if (m >> r & 1)
                put(c, x + k, y + r, 0);
        }
    }
}

static const u8 *glyph(int font, int ch)
{
    if (ch < 32 || ch > 127)
        ch = '?';
    return MDUI + MDUI_FONT + MDUI_FONT_BYTES * font + 1 + MDUI_FONT_STRIDE * (ch - 32);
}

static int text_w(int font, const char *s, int n)
{
    int w = 0;
    for (int k = 0; k < n && s[k]; k++)
        w += glyph(font, (u8)s[k])[0] + 1;
    return w;
}

/* text from X, its bottom row at Y; LIT 0 cuts it out of a filled area. -> its width */
static int text(void *c, int font, int x, int y, const char *s, int n, int lit)
{
    int x0 = x, rows = MDUI[MDUI_FONT + MDUI_FONT_BYTES * font];
    for (int k = 0; k < n && s[k]; k++) {
        const u8 *g = glyph(font, (u8)s[k]);
        for (int col = 0; col < g[0]; col++)
            for (int r = 0; r < rows; r++)
                if (g[1 + col] >> r & 1)
                    put(c, x + col, y + r, lit);
        x += g[0] + 1;
    }
    return x - x0;
}

static int slen(const char *s, int n)
{
    int k = 0;
    while (k < n && s[k])
        k++;
    return k;
}

static int fmt_int(char *b, int v, int sign)
{
    int n = 0;
    if (v < 0) { b[n++] = '-'; v = -v; }
    else if (sign && v > 0) b[n++] = '+';
    char t[4];
    int k = 0;
    do { t[k++] = (char)('0' + v % 10); v /= 10; } while (v && k < 4);
    while (k)
        b[n++] = t[--k];
    b[n] = 0;
    return n;
}

/* v0.636 (owner: "There's no indicator for how many transpositions are happening when Track +1,
 * ++, or - is pressed. Ensure that this is present on the machines as well, the instrument
 * machines that utilize the MonoMachine and machine drum layout"; both "tiny and subtle", no
 * overlap). Stock's SYN box shows the track's transpose (FUNC + PLUS / MINUS) as "%+d" in its
 * header (0x4005c9f8); the keyboard's octave ([+] / [-] in KEYBOARD) shows only for a moment, as
 * the title's "KB Octave: +1". Our pages draw their own left, so both are drawn there (kit_box,
 * page_line). They are read as stock reads them: the page's pattern (view + 104, which is the
 * stock box view's + 152) -> 0x4003efde, the active track's object; 0x40050a1e its transpose (a
 * signed byte), 0x40050564 its keyboard octave (5 the middle). Both return a byte in d0's low
 * eight bits. */
#define TRK_OBJ   ((u32 (*)(void *))0x4003EFDEu)    /* (a pointer, in d0: our compiler takes a0 for pointers) */
#define TRK_TRANS ((int (*)(void *))0x40050A1Eu)
#define TRK_KBOCT ((int (*)(void *))0x40050564u)
static void track_marks(void *view, int *tr, int *ko)
{
    *tr = 0;
    *ko = 0;
    u32 p = *(const u32 *)((const u8 *)view + 104);
    if (p < 0x40000000u || p >= 0x50000000u)
        return;
    u32 ov = TRK_OBJ((void *)p);
    if (ov < 0x40000000u || ov >= 0x50000000u)
        return;
    void *o = (void *)ov;
    *tr = (signed char)(TRK_TRANS(o) & 0xFF);
    *ko = (int)(TRK_KBOCT(o) & 0xFF) - 5;
}

/* the kit box (filled 2..45 x 18..31): TRK:nn over the machine's family; with the track
 * transposed (v0.636), the transpose at the header's right, as stock's box shows it, and
 * TRK:nn moved left of it; the keyboard's octave, when not the middle one, as "KB+1" just over
 * the box (rows 34..38: the tempo's are 41..48) */
/* BUG-09: use the live stock MainScreenView, not tr_view (a draw-hook
 * capture), and the semitone preview's own fields. +540/+544 belong to the
 * FUNC state and did not follow TRK + TRIG + [+]/[-]. Keep both preview
 * modes legible; the TRK mode takes precedence while its flag is active. */
static int pending_trans(void *view, int *tr)
{
    extern void *wr_screen_obj;
    unsigned int context = *(const u32 *)((const u8 *)view + 104);
    if (context < 0x40000000u || context >= 0x50000000u || (context & 3u))
        return 0;
    return tp_pending((u32)wr_screen_obj, context, tr);
}

static void kit_box(void *view, void *c, const char *family, int flen)
{
    int t = UI_TRACK, tr, ko;
    track_marks(view, &tr, &ko);
    int preview = pending_trans(view, &tr);
    fill(c, 2, 18, 45, 31, 1);
    char b[8] = {'T', 'R', 'K', ':', 0, 0, 0, 0};
    b[4] = (char)('0' + (t + 1) / 10);
    b[5] = (char)('0' + (t + 1) % 10);
    if (tr || preview) {
        char d[6];
        int n = fmt_int(d, tr, 1), w = text_w(SMALL, d, n);
        text(c, SMALL, 4, 25, b, 6, 0);
        text(c, SMALL, 44 - w + 1, 25, d, n, 0);
    } else {
        text(c, SMALL, 2 + (44 - text_w(SMALL, b, 6)) / 2, 25, b, 6, 0);
    }
    text(c, SMALL, 2 + (44 - text_w(SMALL, family, flen)) / 2, 19, family, flen, 0);
    if (ko) {                                   /* the keyboard's octave: over the box, under the tempo */
        char d[8] = {'K', 'B', 0};
        int m = 2 + fmt_int(d + 2, ko, 1);
        text(c, SMALL, 2, 34, d, m, 1);
    }
}

/* the line under the kit box: what this is and its page (">MD 1", v0.636 ">FLT1", ...) */
static void page_line(void *view, void *c, const char *what, int n)
{
    (void)view;
    text(c, SYM, 3, 11, what, n, 1);
}

/* v0.636 (owner: "It is missing an indicator for when a track is on the filter menu"): the page
 * marker stock's pages draw at the right edge (x 125..127): the page shown a 3 x 3 square, the
 * others a dot each, seven rows apart about the middle (screen rows 25, 32, 39, 46 for four pages;
 * 32, 39 for two). K 0-based, N the pages; one page, none. */
static void page_marker(void *c, int k, int n)
{
    if (n < 2)
        return;
    for (int j = 0; j < n; j++) {
        int ys = (71 + 14 * j - 7 * (n - 1)) / 2;          /* the square's top, screen rows */
        int yb = 63 - ys;                                   /* our rows count from the bottom */
        if (j == k)
            fill(c, 125, yb - 2, 127, yb, 1);
        else
            put(c, 126, yb - 1, 1);
    }
}

/* a control's knob position 0..127, as the DSP reads it (dnfw.perc.live: the nearest of
 * the Machinedrum's 128) */
static int knob(void *view, u32 id)
{
    u8 flag;
    const int *r = RECORD(id);
    int lo = r[2] >> 8, top = (r[3] >> 8) - lo;
    int v = (GET_VALUE(view, id, &flag) >> 8) - lo;
    if (top <= 0) return 0;
    if (v < 0) v = 0;
    if (v > top) v = top;
    return (v * 127 + top / 2) / top;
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

static void invert(void *c, int x0, int y0, int x1, int y1)
{
    const int *cv = (const int *)c;
    u32 *bits = (u32 *)cv[4];
    for (int x = x0; x <= x1; x++)
        for (int y = y0; y <= y1; y++)
            if (x >= 0 && y >= 0 && x < cv[1] && y < cv[2] && y <= 53)
                bits[x * cv[3] + (y >> 5)] ^= 0x80000000u >> (y & 31);
}

/* the rows, under the header (y 54..63): the MD's, closed up by eight */
#define LINE_Y 0                /* the solid line along the bottom (MD 0) */
#define KNOB_B 3                /* the bottom row's knobs (MD 5) */
#define DOT_B 18                /* dotted, over the bottom row's knobs (MD 21) */
#define NAME_B 20               /* the bottom row's names (MD 24) */
#define DOT_M 27                /* dotted, between the rows (MD 31) */
#define KNOB_A 29               /* the top row's knobs (MD 36) */
#define DOT_A 44                /* dotted, under the top row's names (MD 53) */
#define NAME_A 46               /* the top row's names (MD 56) */
#define SEP_TOP 51              /* the cells' dotted separators end here (MD 61) */
#define CLIP_UP 10              /* the clip over a knob's top (MD 47 - 36, 15 - 5) */

static void grid(void *c)
{
    for (int x = 67; x <= 107; x += 20)
        for (int y = 1; y <= SEP_TOP; y += 2)
            put(c, x, y, 1);
    for (int x = 49; x <= 123; x += 2) {          /* v0.636: clear of the page marker (x 125..127) */
        put(c, x, DOT_A, 1);
        put(c, x, DOT_M, 1);
        put(c, x, DOT_B, 1);
    }
    for (int x = 48; x <= 126; x++)
        put(c, x, LINE_Y, 1);
}

/* PAGE 0: the machine's eight; PAGE 1: AMD AMF EQF EQG / FLTF FLTW FLTQ TYPE */
int md_page_draw(void *view, void *c, int page, int type)
{
    if (!ok() || page < 0 || page > 1 || type < 0 || type >= PERC_N)
        return 0;
    const u8 *mach = MDUI + MDUI_MACH + MDUI_MACH_BYTES * type;
    u32 nib = (u32)mach[0] << 24 | (u32)mach[1] << 16 | (u32)mach[2] << 8 | mach[3];
    if (page == 1)
        nib = MD_FX_NIBBLES;
    fill(c, 0, 0, 127, 53, 0);

    /* the right: the eight cells */
    grid(c);
    for (int s = 0; s < 8; s++) {
        int col = s & 3, row = s >> 2, n = nib >> (28 - 4 * s) & 15;
        u32 id = wr_ids[page][s];
        int x0 = 48 + 20 * col, ny = row ? NAME_B : NAME_A, ky = row ? KNOB_B : KNOB_A;
        if (!(n & 1) || !id)
            continue;
        const char *name = NAME_SHORT_OF(id);
        char vb[8];
        extern int smp_values_held(void);
        if (smp_values_held() && id != PERC_TYPE_ID) {     /* v0.35: SYN held: the value (O14) */
            fmt_int(vb, knob(view, id), 0);
            name = vb;
        }
        int len = slen(name, 4);
        text(c, SMALL, x0 + (20 - text_w(SMALL, name, len)) / 2, ny, name, len, 1);
        if (id == PERC_TYPE_ID) {                       /* TYPE: the machine, not a knob */
            const char *syn = (const char *)mach + 4, *m = (const char *)mach + 7;
            text(c, SMALL, x0 + (20 - text_w(SMALL, syn, 3)) / 2, ky + 7, syn, 3, 1);
            text(c, SYM, x0 + (20 - text_w(SYM, m, 2)) / 2, ky + 1, m, 2, 1);
            if (locked(view, id))               /* v0.27: p-locked, as stock lights it */
                invert(c, x0 + 1, row ? 1 : DOT_M + 1, x0 + 19, row ? DOT_M - 1 : 53);
            continue;
        }
        int v = knob(view, id);
        blit(c, x0 + 4, ky, MDUI_KNOB_COLS, 13, MDUI + MDUI_KNOB, 1);
        blit(c, x0 + 6, ky + 2, MDUI_PTR_COLS, 7, MDUI + MDUI_PTR + 2 * MDUI_PTR_COLS * v, 0);
        if ((n & 2) && col < 3)
            blit(c, x0 + 16, ky + CLIP_UP, MDUI_CLIP_COLS, 16, MDUI + MDUI_CLIP, 1);
        if (locked(view, id))                   /* v0.27: p-locked, as stock lights it */
            invert(c, x0 + 1, row ? 1 : DOT_M + 1, x0 + 19, row ? DOT_M - 1 : 53);
    }

    /* the left: the tempo */
    {
        u32 bpm120 = CTL_FRAME[TEMPO_WORD];
        char b[8];
        int n = fmt_int(b, (int)(bpm120 / 120u), 0);
        b[n++] = '.';
        b[n++] = (char)('0' + (bpm120 % 120u) / 12u);
        b[n] = 0;
        extern int smp_func_held, smp_dsp_load(void);
        int ld = smp_func_held ? smp_dsp_load() : -1;
        if (ld >= 0) {                   /* v0.32: FUNC held: the DSP's load, percent */
            char d[6];
            int m = fmt_int(d, ld > 999 ? 999 : ld, 0);
            d[m++] = '%';
            d[m] = 0;
            text(c, BIG, 1, 41, d, m, 1);
        } else if (bpm120 >= 1200u)
            text(c, BIG, 1, 41, b, n, 1);
    }
    /* the level bar: the track's LEVEL */
    text(c, SMALL, 33, 48, "LEV", 3, 1);
    for (int y = 34; y <= 46; y += 3) {
        put(c, 33, y, 1); put(c, 34, y, 1);
        put(c, 43, y, 1); put(c, 44, y, 1);
    }
    {
        u8 flag;
        const int *r = RECORD(TRACK_LEVEL_ID);
        int span = r[3] - r[2], v = GET_VALUE(view, TRACK_LEVEL_ID, &flag) - r[2];
        int h = span > 0 ? v * 13 / span : 0;
        if (h > 13) h = 13;
        if (h > 0)
            fill(c, 37, 34, 40, 33 + h, 1);
    }
    /* the kit box: the track and the machine (v0.636: and the track's transpose) */
    {
        const char *w = perc_what_upper[type];
        kit_box(view, c, w, slen(w, 11));
    }
    /* the line under it: what this is, and the page (v0.636: and the keyboard's octave) */
    page_line(view, c, page ? ">MD 2" : ">MD 1", 5);              /* v0.634: PERC is MACHINEDRUM */
    page_marker(c, page, 2);                                        /* v0.636 */
    /* the machine line: TRX > BD > SYNT / TFX, inverted */
    fill(c, 1, 2, 45, 6, 1);
    text(c, SMALL, 1, 2, (const char *)mach + 4, 3, 0);
    text(c, SYM, 13, 2, ">", 1, 0);
    text(c, SMALL, 17, 2, (const char *)mach + 7, 2, 0);
    text(c, SYM, 25, 2, ">", 1, 0);
    text(c, SMALL, 29, 2, page ? "TFX " : "SYNT", 4, 0);
    return 1;
}

/* -- v0.27: the Monomachine machines' page, drawn as the Monomachine draws it ---------------
 * (owner's screenshots of its manual, docs/mnm-pages-plan.md). The same screen as PERC's
 * (the Monomachine's and the Machinedrum's main screens are one design): the tempo, LEV, the
 * kit box (here the track and the machine's family), the machine line DPRO>WAVE; on the
 * right two rows of four cells, each its name over its control. A knob is the MD's knob; a
 * control with choices is drawn as the Monomachine draws it, its choice by name under it:
 *   MW_GRID   a box of rows the marker steps through, left to right, row by row (WAVE, CONS)
 *   MW_SLIDE  a bar sliding along a line (DDRW's WAV1/WAV2, DENS's WAVE)
 *   MW_VU     a needle at the bottom of a box, left to right (DENS's PCH2..4)
 *   MW_SWITCH a round switch, a line through it pointing at the position (SID's, WPRS, SYNC, V-SW)
 * An unused place (---, DENS's chorus) is left empty. */
/* v0.59: FM+ STAT, PAR, DYN; T17: GND SIN, NOIS; SWAVE SAW, PULS, ENS (each array exactly MNM_N long: the compiler refuses a longer one,
 * and _Static_assert below a shorter) */
static const char *const mnm_family[] = {"SID", "DIGIPRO", "DIGIPRO", "DIGIPRO", "VO", "FM+", "FM+", "FM+", "GND", "GND",
                                         "SWAVE", "SWAVE", "SWAVE"};
static const char *const mnm_fam_short[] = {"SID", "DPRO", "DPRO", "DPRO", "VO", "FM+", "FM+", "FM+", "GND", "GND",
                                            "SWAV", "SWAV", "SWAV"};
static const char *const mnm_mach_short[] = {"6581", "WAVE", "DDRW", "DENS", "VO-6", "STAT", "PAR", "DYN", "SIN", "NOIS",
                                             "SAW", "PULS", "ENS"};
_Static_assert(sizeof mnm_family / sizeof *mnm_family == MNM_N, "mnm_family: one a machine");
_Static_assert(sizeof mnm_fam_short / sizeof *mnm_fam_short == MNM_N, "mnm_fam_short: one a machine");
_Static_assert(sizeof mnm_mach_short / sizeof *mnm_mach_short == MNM_N, "mnm_mach_short: one a machine");

static int mnm_k(void *view, int j)             /* knob 0..127, as the DSP and page.c read it */
{
    u8 flag;
    int top = mnm_top[j];
    int v = (GET_VALUE(view, perc_param_ids[j], &flag) >> 8) - mnm_lo[j];
    v = v < 0 ? 0 : v > top ? top : v;
    return (v * 254 + top) / (2 * top);
}

static int mnm_choice_count(int n)              /* v0.60: wr_gen.h's, one for every reader */
{
    return mnm_count(n);
}

static int mnm_choice_of(int n, int k)
{
    return mnm_choice(n, k);
}

static const char *mnm_value_text(int mi, int j, int c)
{
    static char num[6] __attribute__((section(".data")));
    int n = mnm_choices[mi][j];
    if (mnm_cont(n))                            /* v0.60: DYN's 1FRQ / 2FRQ: the value, x.x / x.xx */
        return mnm_cont_text(n, c, num);
    if (n == MNM_WAVES || n == 2 * MNM_WAVES) {
        int w = (c & (MNM_WAVES - 1)) + 1;
        num[0] = 'S'; num[1] = (char)('0' + w / 10); num[2] = (char)('0' + w % 10); num[3] = 0;
        return num;
    }
    return mnm_choice_names[mnm_choice_at[mi][j] + c];
}

static void line(void *c, int x0, int y0, int x1, int y1)
{
    int dx = x1 > x0 ? x1 - x0 : x0 - x1, dy = y1 > y0 ? y1 - y0 : y0 - y1;
    int sx = x0 < x1 ? 1 : -1, sy = y0 < y1 ? 1 : -1, err = dx - dy;
    for (;;) {
        put(c, x0, y0, 1);
        if (x0 == x1 && y0 == y1)
            break;
        int e2 = 2 * err;
        if (e2 > -dy) { err -= dy; x0 += sx; }
        if (e2 < dx) { err += dx; y0 += sy; }
    }
}

static void mnm_widget_draw(void *c, int w, int x0, int ky, int ch, int count)
{
    int last = count > 1 ? count - 1 : 1;
    if (w == MW_GRID) {                         /* rows of dots; the marker steps along them */
        int rows = count > 24 ? 4 : 3, per = (count + rows - 1) / rows;
        int row = ch / per, col = ch % per;
        for (int r = 0; r < rows; r++) {
            int y = ky + 14 - 3 * r;
            for (int x = x0 + 3; x <= x0 + 16; x += 2)
                put(c, x, y, 1);
        }
        int mx = x0 + 3 + (per > 1 ? col * 12 / (per - 1) : 6), my = ky + 14 - 3 * row;
        fill(c, mx, my - 1, mx + 1, my + 1, 1);
    } else if (w == MW_SLIDE) {                 /* a bar along a line */
        for (int x = x0 + 2; x <= x0 + 17; x++)
            put(c, x, ky + 10, 1);
        int bx = x0 + 2 + ch * 15 / last;
        fill(c, bx, ky + 7, bx + 1, ky + 13, 1);
    } else if (w == MW_VU) {                    /* a meter's box, its needle from the bottom */
        for (int x = x0 + 2; x <= x0 + 17; x++)
            put(c, x, ky + 14, 1);
        fill(c, x0 + 2, ky + 11, x0 + 2, ky + 14, 1);
        fill(c, x0 + 17, ky + 11, x0 + 17, ky + 14, 1);
        for (int x = x0 + 4; x <= x0 + 15; x += 3)
            put(c, x, ky + 13, 1);
        int nx = x0 + 3 + ch * 13 / last;
        fill(c, nx, ky + 7, nx, ky + 12, 1);
    } else if (w == MW_SWITCH) {                /* a round switch, a line through it */
        static const signed char dir[5][2] = {{-3, 3}, {-1, 3}, {0, 3}, {1, 3}, {3, 3}};
        int cx = x0 + 10, cy = ky + 10;
        for (int x = 0, y = 4, e = 1 - 4; x <= y; x++) {          /* a circle, radius 4 */
            put(c, cx + x, cy + y, 1); put(c, cx - x, cy + y, 1); put(c, cx + x, cy - y, 1); put(c, cx - x, cy - y, 1);
            put(c, cx + y, cy + x, 1); put(c, cx - y, cy + x, 1); put(c, cx + y, cy - x, 1); put(c, cx - y, cy - x, 1);
            if (e < 0) e += 2 * x + 3;
            else { e += 2 * (x - y) + 5; y--; }
        }
        int d = count > 1 ? ch * 4 / last : 0;
        line(c, cx - dir[d][0], cy - dir[d][1], cx + dir[d][0], cy + dir[d][1]);
    }
}

/* the left of the Monomachine's screen: the tempo (or the DSP's load, FUNC held), LEV, the kit
 * box (the track and FAMILY), the MNM line, the machine line FAM_SHORT > MACH_SHORT (v0.633: a
 * routine of its own, for the effects' FLTR pages too) */
static void mnm_left(void *view, void *c, const char *family, const char *fam_short, const char *mach_short,
                     const char *line)
{
    /* the left: the tempo, LEV, the kit box, the line under it, the machine line */
    {
        u32 bpm120 = CTL_FRAME[TEMPO_WORD];
        char b[8];
        int n = fmt_int(b, (int)(bpm120 / 120u), 0);
        b[n++] = '.';
        b[n++] = (char)('0' + (bpm120 % 120u) / 12u);
        b[n] = 0;
        extern int smp_func_held, smp_dsp_load(void);
        int ld = smp_func_held ? smp_dsp_load() : -1;
        if (ld >= 0) {                   /* v0.32: FUNC held: the DSP's load, percent */
            char d[6];
            int m = fmt_int(d, ld > 999 ? 999 : ld, 0);
            d[m++] = '%';
            d[m] = 0;
            text(c, BIG, 1, 41, d, m, 1);
        } else if (bpm120 >= 1200u)
            text(c, BIG, 1, 41, b, n, 1);
    }
    text(c, SMALL, 33, 48, "LEV", 3, 1);
    for (int y = 34; y <= 46; y += 3) {
        put(c, 33, y, 1); put(c, 34, y, 1);
        put(c, 43, y, 1); put(c, 44, y, 1);
    }
    {
        u8 flag;
        const int *r = RECORD(TRACK_LEVEL_ID);
        int span = r[3] - r[2], v = GET_VALUE(view, TRACK_LEVEL_ID, &flag) - r[2];
        int h = span > 0 ? v * 13 / span : 0;
        if (h > 13) h = 13;
        if (h > 0)
            fill(c, 37, 34, 40, 33 + h, 1);
    }
    kit_box(view, c, family, slen(family, 8));    /* v0.636: with the track's transpose */
    page_line(view, c, line, slen(line, 6));      /* v0.636: the page; the keyboard's octave */
    fill(c, 0, 1, 46, 7, 1);                    /* a row clear above and below the letters */
    {
        const char *f = fam_short, *m = mach_short;
        int x = 1 + text(c, SMALL, 1, 2, f, slen(f, 4), 0);
        x += text(c, SYM, x, 2, ">", 1, 0);
        text(c, SMALL, x + 1, 2, m, slen(m, 4), 0);
    }
}

int mnm_page_draw(void *view, void *c, int mi)
{
    if (!ok() || mi < 0 || mi >= MNM_N)
        return 0;
    fill(c, 0, 0, 127, 53, 0);
    grid(c);
    for (int s = 0; s < 8; s++) {
        int col = s & 3, row = s >> 2;
        int x0 = 48 + 20 * col, ny = row ? NAME_B : NAME_A, ky = row ? KNOB_B : KNOB_A;
        int w = mnm_widget[mi][s];
        const char *name = mnm_labels[mi][s];
        if (w == MW_EMPTY || (name[0] == '-' && !name[1]))
            continue;
        int k = mnm_k(view, s), n = mnm_choices[mi][s];
        char vb[8];
        extern int smp_values_held(void);
        if (smp_values_held()) {                   /* v0.35: SYN held: the value (O14): a knob's */
            if (w == MW_KNOB || !n) {           /* number, a choice's name */
                fmt_int(vb, k, 0);
                name = vb;
            } else {
                int cnt = mnm_choice_count(n), ch = mnm_choice_of(n, k);
                name = mnm_value_text(mi, s, ch > cnt - 1 ? cnt - 1 : ch);
            }
        }
        int len = slen(name, 4);
        text(c, SMALL, x0 + (20 - text_w(SMALL, name, len)) / 2, ny, name, len, 1);
        if (w == MW_KNOB || !n) {
            blit(c, x0 + 4, ky, MDUI_KNOB_COLS, 13, MDUI + MDUI_KNOB, 1);
            blit(c, x0 + 6, ky + 2, MDUI_PTR_COLS, 7, MDUI + MDUI_PTR + 2 * MDUI_PTR_COLS * k, 0);
        } else {
            int count = mnm_choice_count(n), ch = mnm_choice_of(n, k);
            if (ch > count - 1) ch = count - 1;
            mnm_widget_draw(c, w, x0, ky, ch, count);
            const char *v = mnm_value_text(mi, s, ch);
            int vl = slen(v, 4);
            text(c, SMALL, x0 + (20 - text_w(SMALL, v, vl)) / 2, ky, v, vl, 1);
        }
        if (locked(view, perc_param_ids[s]))   /* p-locked, as stock lights it */
            invert(c, x0 + 1, row ? 1 : DOT_M + 1, x0 + 19, row ? DOT_M - 1 : 53);
    }

    mnm_left(view, c, mnm_family[mi], mnm_fam_short[mi], mnm_mach_short[mi], ">MNM");
    return 1;
}

/* v0.640, the FX machine (dnfw.mfx.fxmachine; owner, 2026-11-24: "doesn't output any sound, but
 * tracks routed into it would utilize the effects that are assigned onto that track"): its SYN
 * page has no controls. The right: IN, and a box for each track routed into this one (SETUP >
 * ROUTE AUDIO TO), NONE when none is; OUT and the tracks it feeds on, if any. The left: the
 * Monomachine's, FX > THRU. */
static int fx_boxes(void *c, int y, u32 mask)
{
    int n = 0;
    for (int s = 0; s < 16; s++) {
        if (!(mask >> s & 1))
            continue;
        int x = 50 + 13 * n;
        char b[2] = {(char)('0' + (s + 1) / 10), (char)('0' + (s + 1) % 10)};
        const char *p = s >= 9 ? b : b + 1;
        int k = s >= 9 ? 2 : 1;
        /* v0.641 (owner, 2026-11-25: "center the numbers of the tracks ins and outs on the FX instrument
         * to its bounding box"): 11 x 11, so its 9 x 9 inside centres the font's odd-sized numbers
         * exactly (5 rows high; 3 or 7 columns wide): 2 rows above and below, 3 or 1 columns each side.
         * 12 x 12 (v0.640) left them half a pixel low and right. Six still fit: x 50..126 */
        for (int i = 1; i <= 9; i++) {           /* the box, its corners cut as stock's are */
            put(c, x + i, y, 1); put(c, x + i, y + 10, 1);
            put(c, x, y + i, 1); put(c, x + 10, y + i, 1);
        }
        text(c, SMALL, x + 1 + (9 - (text_w(SMALL, p, k) - 1)) / 2, y + 3, p, k, 1);   /* its ink: no last gap */
        if (++n >= 6)
            break;
    }
    return n;
}

int fx_page_draw(void *view, void *c)
{
    extern u32 rt_targets(int t);
    if (!ok())
        return 0;
    (void)view;
    int me = UI_TRACK & 15;
    u32 in = 0;
    for (int s = 0; s < 16; s++)
        if (s != me && rt_targets(s) >> me & 1)
            in |= 1u << s;
    fill(c, 0, 0, 127, 53, 0);
    text(c, SMALL, 50, 46, "IN", 2, 1);
    if (!fx_boxes(c, 32, in))
        text(c, SMALL, 50, 36, "NONE", 4, 1);
    u32 out = rt_targets(me) & ~(1u << me);
    if (out) {
        text(c, SMALL, 50, 21, "OUT", 3, 1);
        fx_boxes(c, 6, out);
    }
    mnm_left(view, c, "FX", "FX", "THRU", ">FX");
    return 1;
}

/* v0.633 (owner, 2026-11-20: "take the UI from the already existing Monomachine instruments ...
 * it does not need to show an ADSR"): an effect's FLTR page (page.c mfx_fltr_draw) as a
 * Monomachine machine's page is drawn, its controls in the same eight cells: page 1 the effect's
 * four (the envelope's records, named the effect's) over the wet filter's FREQ RESO TYPE and H
 * (FB, KTRK); page 2 the base-width filter (BASE WDTH, BW.RT) and TRIG (RSET). A control the
 * effect leaves unused (its name "-": REVERB's H, page 2's envelope delay and key tracking) and
 * a place stock leaves empty are left out. A knob for a value, a switch with its name for a
 * choice (RSET OFF/ON, BW.RT); the value for the name while the page key is held, a p-locked
 * control lit, as on the Monomachine's pages. The left: the track and the effect, MNM, FX > it. */
static const char *const mfx_box[] = {"CHORUS", "FLANGER", "PHASER", "RINGMOD", "REVERB", "FILTER", "DELAY",
                                      "F+D V1", "FLT+DLY", "DYNAMIX"};                    /* v0.638; 0.648-t16 */
static const char *const mfx_mach[] = {"CHOR", "FLNG", "PHAS", "RING", "REVB", "MFLT", "MDLY", "MF+D", "MF+D",
                                       "DYNX"};                                           /* v0.637; 0.648-t16 */
_Static_assert(sizeof mfx_box / sizeof *mfx_box == MFX_SETS, "mfx_box: one an effect");
_Static_assert(sizeof mfx_mach / sizeof *mfx_mach == MFX_SETS, "mfx_mach: one an effect");
static const unsigned char mfx_ids[2][8] = {{45, 46, 47, 48, 36, 37, 38, 49},     /* A..D, E..H */
                                            {44, 0, 0, 51, 52, 53, 60, 50}};
#define MFX_RSET 50                                                 /* 0..0x100: OFF, ON */
#define MFX_BWRT 60                                                 /* 0..0x100: the routing */

int mfx_page_draw(void *view, void *c, int fx, int page)
{
    if (!ok() || fx < 0 || fx >= MFX_SETS || page < 0 || page > 1)
        return 0;
    extern int smp_values_held(void);
    fill(c, 0, 0, 127, 53, 0);
    grid(c);
    for (int s = 0; s < 8; s++) {
        u32 id = mfx_ids[page][s];
        const char *name = id ? NAME_SHORT_OF(id) : 0;
        if (!name || !name[0] || (name[0] == '-' && !name[1]))
            continue;                           /* unused by the effect: left out */
        int col = s & 3, row = s >> 2;
        int x0 = 48 + 20 * col, ny = row ? NAME_B : NAME_A, ky = row ? KNOB_B : KNOB_A;
        int choice = mfx_filters[fx] != 14 && (id == MFX_RSET || id == MFX_BWRT);
        u8 fl;
        char vb[12], nb[8];
        vb[0] = 0;
        if (choice || smp_values_held()) {      /* the value as stock words it (the record's own) */
            ((void (*)(int, char *))(*(void **)(0x401F7F94u + 60u * id + 0x34u)))(GET_VALUE(view, id, &fl), vb);
            vb[5] = 0;
            if (id == MFX_BWRT && choice) {               /* stock words it "Pre Filter" / "Post Filter" (its
                                                 * formatter, run in the emulator), and the Machinedrum's
                                                 * small font has no lower case: "P" was all it drew;
                                                 * v0.638: MNM F+D's PING (type 13) is OFF / ON */
                int bw = (GET_VALUE(view, id, &fl) - RECORD(id)[2]) >> 8 ? 1 : 0;
                const char *w = mfx_filters[fx] == 13 ? (bw ? "ON" : "OFF") : (bw ? "POST" : "PRE");
                int k = 0;
                for (; w[k]; k++)
                    vb[k] = w[k];
                vb[k] = 0;
            }
        }
        if (smp_values_held())
            name = vb;
        int len = slen(name, 5);
        if (text_w(SMALL, name, len) > 19) {    /* BW.RT: its point dropped to fit the cell */
            int n = 0;
            for (int k = 0; k < len && n < 7; k++)
                if (name[k] != '.')
                    nb[n++] = name[k];
            nb[n] = 0;
            name = nb;
            len = slen(name, 4);
        }
        text(c, SMALL, x0 + (20 - text_w(SMALL, name, len)) / 2, ny, name, len, 1);
        if (choice) {
            int on = (GET_VALUE(view, id, &fl) - RECORD(id)[2]) >> 8 ? 1 : 0;
            mnm_widget_draw(c, MW_SWITCH, x0, ky, on, 2);
            int vl = slen(vb, 4);
            text(c, SMALL, x0 + (20 - text_w(SMALL, vb, vl)) / 2, ky, vb, vl, 1);
        } else {
            int k = knob(view, id);
            blit(c, x0 + 4, ky, MDUI_KNOB_COLS, 13, MDUI + MDUI_KNOB, 1);
            blit(c, x0 + 6, ky + 2, MDUI_PTR_COLS, 7, MDUI + MDUI_PTR + 2 * MDUI_PTR_COLS * k, 0);
        }
        if (locked(view, id))                   /* p-locked, as stock lights it */
            invert(c, x0 + 1, row ? 1 : DOT_M + 1, x0 + 19, row ? DOT_M - 1 : 53);
    }
    /* v0.636 (owner: "It is missing an indicator for when a track is on the filter menu"): the
     * line names the FLTR page and its number, and the stock's page marker is drawn */
    mnm_left(view, c, mfx_box[fx], "FX", mfx_mach[fx], page ? ">FLT2" : ">FLT1");
    page_marker(c, page, 2);
    return 1;
}

/* v0.637 (owner, 2026-11-21: "width is not at 100% by default. When an effect machine is selected,
 * this needs to be at 100% by default. Trig needs to be on for any of the MonoMachine effects ...
 * on at all times by default"): MACHINE SEL's FLTR commit (0x4005bbe0's jsr 0x40031a56(model,
 * track, type, 1, 1)) comes here. Stock's commit sets every filter record to its stock default
 * (Multi-Mode's: FB would start at 127, WID and LP at 0, TRIG OFF); when it has just put one of the
 * effects on the track, each record of mfx_start_ids takes the Monomachine's start value
 * (dnfw.mfx.pages START: WID 127, TRIG ON, BASE 0, WDTH 127), 255 leaving the stock value. The
 * same calls as the Monomachine machines' start values (rec.c smp_machine_commit). */
#define FILTER_COMMIT ((u32 (*)(u32, u32, u32, u32, u32))0x40031A56u)
#define MF_UI_OWNER ((u32 (*)(void))0x4018A97Au)
#define MF_PARAM_SET ((u32 (*)(u32, u32, u32))0x40041A40u)
#define MF_SET_VALUE ((u32 (*)(u32, u32, u32, u32, u32, u32, u32))0x40037326u)
#define MF_KIT (*(volatile u32 *)0x800052A0u)
#define MF_FILTER_OF(t) (*(volatile signed char *)(MF_KIT + 52u + 1163u * (u32)(t) + 0xDFu))

u32 mfx_filter_commit(u32 model, u32 track, u32 type, u32 a, u32 b)
{
    extern void mfx_color_controls(int filter);
    int was = track < 16 && MF_KIT ? MF_FILTER_OF(track) : -1;
    if (track >= 16 || !MF_KIT)
        return FILTER_COMMIT(model, track, type, a, b);
    /* The stock commit itself reads descriptor defaults. Use the target
     * format before entering it, including when returning to a stock filter. */
    mfx_color_controls((int)type);
    u32 r = FILTER_COMMIT(model, track, type, a, b);
    unsigned active_track = UI_TRACK;
    int active_filter = MF_KIT && active_track < 16 ? MF_FILTER_OF(active_track) : -1;
    int fx = -1;
    if (MF_KIT && MF_FILTER_OF(track) == (int)type && was != (int)type)
        for (int k = 0; k < MFX_SETS; k++)
            if (mfx_filters[k] == (int)type)
                fx = k;
    if (fx < 0) {
        mfx_color_controls(active_filter);
        return r;
    }
    u32 owner = MF_UI_OWNER();
    for (int j = 0; owner && j < MFX_START_N; j++) {
        u32 v = mfx_start[fx][j], id = mfx_start_ids[j];
        if (v == 255)
            continue;
        const int *rec = RECORD(id);
        u32 w = (u32)rec[2] + (rec[3] <= 0x100 ? (v ? 0x100u : 0u) : v << 8);
        u32 ps = MF_PARAM_SET(owner, id, track);
        if (ps)
            MF_SET_VALUE(ps, id, w, track, 0, 0, 1);
    }
    mfx_color_controls(active_filter);
    return r;
}

/* v0.633: MACHINE SEL's picture, the one-bit logo of the machine under the cursor (owner,
 * 2026-11-20: "put it like when you're selecting an instrument"; logos previewed and drawn as
 * shown, msel_logos.h). MACHINE SEL's draw (0x4005b7d4, the view in a2, the canvas in d2) draws its
 * column's picture with 0x401157fc(canvas, image, 0x19, 0x24, 1): the SYN column's at 0x4005b8ac,
 * the FLTR column's at 0x4005b992. Both jsr's come to msel_pic (mfx_hooks.S), which copies the
 * arguments into a frame of its own and puts the view in front:
 * on a Monomachine machine its logo is drawn instead, on any other the stock picture, as before.
 * The type under the cursor is MACHINE SEL's own answer, 0x4005b162(view) (what its YES commits,
 * 0x4005bb80 / 0x4005bbc0), in the column at view +424 (0 SYN, 1 FLTR). Pixels are ORed into the
 * canvas's words (cleared by the draw's start, 0x40114d94): at most 840 tests, no call per pixel */
#include "msel_logos.h"
#define MSEL_CURSOR_TYPE ((int (*)(void *))0x4005B162u)
#define MSEL_STOCK_PICTURE ((void (*)(void *, void *, int, int, int))0x401157FCu)

/* The Digitakt II uses the same seven-bar sample icon for all six SRC machines.
 * Extents measured in both MACHINE SEL sequences in the owner's OS 1.17 capture. */
static const unsigned int sample_icon_cols[] = {
    0x0fff8, 0x1fffc, 0x1fffc, 0x0fff8, 0,
    0x3fffe, 0x7ffff, 0x7ffff, 0x3fffe, 0,
    0x03fe0, 0x07ff0, 0x07ff0, 0x03fe0, 0,
    0x0fff8, 0x1fffc, 0x1fffc, 0x0fff8, 0,
    0x00f80, 0x01fc0, 0x01fc0, 0x00f80, 0,
    0x00700, 0x00f80, 0x00f80, 0x00700, 0,
    0x00200, 0x00700, 0x00700, 0x00200
};
static const msel_logo_t sample_icon = {8, 18, 34, 19, sample_icon_cols};

/* -> the logo, or 0. Constant indexes only: an 8-byte stride indexed at run time is a 68020
 * addressing mode the V4e lacks (cbuild refuses it) */
static const msel_logo_t *msel_logo_of(void *view)
{
    int col = *(const int *)((const char *)view + 424);
    int t = MSEL_CURSOR_TYPE(view);
    if (col == 0)
        switch (t) {
        case 8: case 9: case 10: case 11: case 12: case 13: return &sample_icon;
        case 5: return &msel_logos[MSEL_L_MD];                      /* MACHINEDRUM (v0.634) */
        case 6: return &msel_logos[MSEL_L_SID];                     /* SID 6581 */
        case 7: case 14: case 15: return &msel_logos[MSEL_L_DIGIPRO];   /* DPRO WAVE, DDRW, DENS */
        case 16: return &msel_logos[MSEL_L_VO];                     /* VO-6 */
        case 18: case 19: case 20: return &msel_logos[MSEL_L_FMPLUS];   /* FM+ STAT, PAR, DYN */
        case 21: return &msel_logos[MSEL_L_FX];                      /* v0.645: FX, its own (v0.640: the M) */
        case 22: case 23: return &msel_logos[MSEL_L_MNM];            /* 0.648-t18: GND SIN, NOIS, the Monomachine's */
        case 24: case 25: case 26: return &msel_logos[MSEL_L_SWAVE];    /* T17: SWAVE SAW, PULS, ENS */
        default: return 0;
        }
    if (col == 1 && t >= 6 && t <= 15)                              /* CHORUS .. REVERB, MNM FILT, DLY, F+D, DYNAMIX */
        return &msel_logos[MSEL_L_MNM];
    return 0;
}

void msel_picture(void *view, void *canvas, void *image, int x, int y, int mode)
{
    const msel_logo_t *L = msel_logo_of(view);
    if (!L) {
        MSEL_STOCK_PICTURE(canvas, image, x, y, mode);
        return;
    }
    const int *cv = (const int *)canvas;
    u32 *bits = (u32 *)cv[4];
    for (int c = 0; c < L->w; c++) {
        int px = L->x + c;
        u32 m = L->cols[c];
        if (px < 0 || px >= cv[1] || !m)
            continue;
        for (int r = 0; r < L->h; r++) {
            int py = cv[2] - 1 - (L->row + r);
            if (m >> r & 1 && py >= 0 && py < cv[2])
                bits[px * cv[3] + (py >> 5)] |= 0x80000000u >> (py & 31);
        }
    }
}
