/* MACHINE SEL's picture for the sample machines (quasmod 1.0: what is left of md_page.c, whose Machinedrum,
 * Monomachine and effects pages are out). */
typedef unsigned int u32;
typedef struct { unsigned char x, row, w, h; const unsigned int *cols; } msel_logo_t;

/* v0.633: MACHINE SEL's picture, the one-bit logo of the machine under the cursor (owner,
 * 2026-11-20: "put it like when you're selecting an instrument"; logos previewed and drawn as
 * shown, msel_logos.h). MACHINE SEL's draw (0x4005b7d4, the view in a2, the canvas in d2) draws its
 * column's picture with 0x401157fc(canvas, image, 0x19, 0x24, 1): the SYN column's at 0x4005b8ac,
 * the FLTR column's at 0x4005b992. Both jsr's come to msel_pic (mfx_hooks.S), which copies the
 * arguments into a frame of its own and puts the view in front:
 * on a sample machine the Digitakt II's sample icon is drawn instead, on any other the stock picture.
 * The type under the cursor is MACHINE SEL's own answer, 0x4005b162(view) (what its YES commits,
 * 0x4005bb80 / 0x4005bbc0), in the column at view +424 (0 SYN, 1 FLTR). Pixels are ORed into the
 * canvas's words (cleared by the draw's start, 0x40114d94): at most 840 tests, no call per pixel */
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
    if (col == 0 && t >= 8 && t <= 15)                              /* ONESHOT .. SLICE, SMEAR, TSTRETCH (ep/stretch) */
        return &sample_icon;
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
