/* v0.23: SLICE's own menus, as the Digitakt II's (its manual, 13.4 and the SLICE machine):
 *
 *   YES on a SLICE track's page   the SLICE menu: EDIT SLICE POINTS, CREATE SLICE GRID,
 *                                CREATE LINEAR LOCKS, CREATE RANDOM LOCKS (v0.25)
 *   YES on a GRID track's page    ALLOCATE SLICE: CREATE LINEAR / RANDOM LOCKS, NO cancels (v0.25)
 *   CREATE SLICE GRID            SLICES (E) 2..64 (FUNC + E: 2/4/8/16/32/64), TR.DET (H) off/on; YES makes them, NO cancels
 *                                (TR.DET moves grid boundaries to nearby attacks)
 *   EDIT SLICE POINTS            the sample's waveform with its slices; LEFT/RIGHT pick one,
 *                                A LINK/FREE, E START, H END, D LOOP, F ZOOM (FUNC + F: height), G POS;
 *                                FUNC + RIGHT adds and selects a slice on the right, FUNC + LEFT removes
 *                                the selection and moves left; FUNC + YES previews, NO leaves and saves
 *
 * The slices are kept in the pool's slice area (link.c's smp_slices_set): on the +Drive,
 * and in the DSP at once; the SLICE machine plays them (dnfw.sampler.program.slice_bounds).
 * A sample's fine waveform and its transients come from reading it back from the +Drive
 * (link.c's smp_analyse), a chunk a UI pass.
 */
#include "wr_gen.h"
#include "slice_select.h"
#include "slice_keys.h"
#include "slice_zoom.h"
#include "slice_view.h"

typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

#define SET_PIXEL ((void (*)(void *, int, int, int))0x40113B90)
#define LABEL_FONT 0x40291760u
#define MENU_TEXT ((void (*)(void *, u32, int, int, int, const char *, ...))0x4011545Cu)
#define MENU_SMALL 0x44507EF8u
#define MENU_NARROW 0x44507EE0u
#define MENU_LARGE 0x44507EB0u
#define LABEL_TEXT ((void (*)(void *, u32, int, int, int, int, const char *, const char *, ...))0x40115668u)
#define LABEL(c, x, y, fmt, ...) LABEL_TEXT((c), LABEL_FONT, (x), (y), 1, 0, 0, fmt, __VA_ARGS__)
#define FRAMES (*(volatile u32 *)0x4058E8D4u)
#define KIT (*(volatile u32 *)0x800052A0u)
#define ACTIVE_TRACK (*(volatile u8 *)0x42431A6Cu)
#define SOUND(t) (KIT + 52u + 1163u * (u32)(t))
#define SLICE_TYPE 13                           /* dnfw.sampler.machines.TYPE_OF["SLICE"] */
#define RECORD(id) ((const int *)(0x401F7F94u + 60u * (id)))
/* a record's value in a sound: the u16 at 20 + 2 x its slot (record + 4), the value in the
 * high byte, offset by the record's low (record + 8); as stock's setter 0x40037b74 stores it
 * (its values object at sound + 6: SAMP, slot 43, at sound + 0x6a, seen in the emulator) */
#define SOUND_VALUE(snd, id) ((int)(*(volatile u16 *)((snd) + 20u + 2u * (u32)RECORD(id)[1]) >> 8) - (RECORD(id)[2] >> 8))
#define KEYNOTES ((u32 (*)(u32, u32 *, u32))0x40034460u)   /* KEYBOARD: a trig key's notes */
#define VEC_FREE ((void (*)(u32))0x4001A0D2u)  /* operator delete as std::vector<int> frees (null: nothing) */
#define SLMAX 64

#define IT_KEY 0
#define IT_KNOB 1
#define IT_DROP 0xFF
#define F_PRESS 0x01
#define F_RELEASE 0x10
enum { K_YES = 10, K_UP = 11, K_NO = 12, K_LEFT = 13, K_DOWN = 14, K_RIGHT = 15, K_FUNC = 17,
       K_REC = 19, K_PAGE = 22, K_TRIG_FIRST = 25, K_TRIG_LAST = 40 };

extern u32 smp_slot_frames(int k, int *i16);
extern int smp_analyse_ui(int k);
extern int smp_analysis(int *pct);
extern int smp_analysis_slot(void);
extern int smp_editor_pos(int t);
extern const u8 *smp_overview(int k);
extern int smp_slot_fmt(int k);
extern int smp_background_edit(int k);
extern void smp_analyse_cancel(void);
extern const signed char *smp_hires_low(void);
extern const signed char *smp_hires_high(void);
extern int smp_slice_grid(int slot, u32 frames, u32 *out, int count, int snap);
extern int smp_slices_get(int k, u32 *t);
extern const u8 *smp_slices(int k, int *n);
extern int smp_slices_set(int k, const u32 *t, int n);
extern int smp_slices_live(int k, const u32 *t, int n);
extern int smp_slices_save(int k, const u32 *t, int n);
extern int smp_area_ok(void);
extern const u8 *smp_frames_read(int k, u32 f0, u32 n);   /* v0.62: the sample's own frames (link.c) */
extern const u8 *smp_slice_page_read(int slot, u32 start, u32 frames, int *channels, u32 bank);
extern const signed char *smp_stereo_overview(int slot);
extern const u8 *smp_envelope_read(int slot, u32 start, u32 frames, int *channels);
#define FINE_MAX 8192u

enum { S_OFF, S_MENU, S_GRID, S_WAIT, S_EDIT, S_ALLOC, S_REPLACE };
int slc_state __attribute__((section(".data"))) = S_OFF;
int slc_page_seen __attribute__((section(".data"))) = 0;   /* smp_page.c: 1 a SLICE page is up, 2 GRID's */
/* v0.42 (NiKo, v0.40: "CREATE RANDOM LOCKS ... stays over the other layers when I'm switching
 * to VOICES ... coming back every time I'm using the YES button, including on other tracks"):
 * slc_page_seen said which page was drawn LAST, and only a page key cleared it, so after
 * another page or track (TRACK + a trig, VOICES) YES still opened GRID's dialog, and an open
 * dialog stayed up over any page (its YES then locked the other track's trigs). Now a page
 * counts only when the screen last drawn drew it (wr_draws, as the playhead's redraw test),
 * and a dialog lets go when its page is not drawn or the active track is not its own. */
u32 slc_seen_draw __attribute__((section(".data"))) = 0xFFFFFFFFu;   /* wr_draws when a SLICE/GRID page was drawn */
u32 slc_open_track __attribute__((section(".data"))) = 0;            /* the track a menu opened on */
u32 slc_letgo __attribute__((section(".data"))) = 0;                  /* (count: the gate reads it) */

static int page_up(void)                        /* the screen last drawn drew a SLICE/GRID page */
{
    extern u32 wr_draws;
    return slc_seen_draw == wr_draws;
}
static int menu_sel __attribute__((section(".data"))) = 0;
int slc_stock_asked __attribute__((section(".data"), aligned(4))) = 0;   /* v0.29: FUNC + a key since the last YES/NO */
#define MENU_N 5                                /* v0.29: and CLEAR SLICE GRID (owner) */
int slc_grid_n __attribute__((section(".data"))) = 16;
u32 slc_grid_jumps __attribute__((section(".data"))) = 0;   /* v0.62: FUNC + E's jumps (the gate counts them) */
static int grid_tr __attribute__((section(".data"))) = 0;
static int slot __attribute__((section(".data"))) = -1;
u32 slc_nfr __attribute__((section(".data"))) = 0;
static int wait_for __attribute__((section(".data"))) = 0;   /* S_GRID or S_EDIT: what the analysis is for */
static int wait_go __attribute__((section(".data"))) = 0;    /* v0.40: 0 waiting to start the read, 1 reading */
static int wait_made __attribute__((section(".data"))) = 0;  /* v0.40: the grid made already (TR.DET OFF) */
static int wait_again __attribute__((section(".data"))) = 0; /* v0.40: reads started again after a failure */
int slc_fails __attribute__((section(".data"))) = 0;         /* v0.40: CANNOT READ IT shown (the gate counts) */
static int func __attribute__((section(".data"))) = 0;
static const char *msg __attribute__((section(".data"))) = 0;
static u32 msg_at __attribute__((section(".data"))) = 0;
/* the editor */
u32 slc_sl[3 * SLMAX] __attribute__((section(".data")));
int slc_ns __attribute__((section(".data"))) = 0;
int slc_cur __attribute__((section(".data"))) = 0;
int slc_focus_point __attribute__((section(".data"))) = -1;  /* start, end or loop most recently edited */
static u32 map_until __attribute__((section(".data"))) = 0; /* frame clock, transient zoom overview */
static int zoom __attribute__((section(".data"))) = 0;      /* 16 detents per octave, bounded by zmax() */
/* v0.62 (impbox: "finer zoom"): the zoom goes on until the view is 128 frames (v0.23..v0.61:
 * a 32nd of the sample at most); once the view is FINE_MAX frames or fewer, the sample's own
 * frames are read for it and drawn above and below the middle (the fine waveform's 1,024
 * columns are coarser than the screen there) */
static u32 fv_slot __attribute__((section(".data"))) = 0xFFFFFFFFu, fv_f0 __attribute__((section(".data"))) = 0;
u32 slc_fv_n __attribute__((section(".data"))) = 0;            /* the frames read for the view (0 none) */
/* These derived pixels have no initial value until fine_view publishes its
 * slot, origin and span. Export actual linker addresses for the emulator while
 * keeping their storage in the display mirror instead of in the firmware. */
#define SLC_PIXEL_BASE 0xA4000
#define SLC_ASM_VALUE_(x) #x
#define SLC_ASM_VALUE(x) SLC_ASM_VALUE_(x)
extern int slc_fv_lo[126], slc_fv_hi[126];
extern short slc_fv_stereo[4][126];
__asm__(".globl slc_fv_lo, slc_fv_hi, slc_fv_stereo\n"
        ".set slc_fv_lo, " SLC_ASM_VALUE(SMP_MIRROR) " + " SLC_ASM_VALUE(SLC_PIXEL_BASE) "\n"
        ".set slc_fv_hi, slc_fv_lo + 504\n"
        ".set slc_fv_stereo, slc_fv_hi + 504\n");
_Static_assert(sizeof(slc_fv_lo) == 504 && sizeof(slc_fv_hi) == 504 &&
               SLC_STEREO_BASE + 4u*SLC_STEREO_COLUMNS <= SLC_PIXEL_BASE &&
               SLC_PIXEL_BASE + 1008u + sizeof(slc_fv_stereo) <= 0x100000u,
               "raw pixel extrema fit above the stereo overview and below library RAM");
#define fv_n slc_fv_n
#define fv_lo slc_fv_lo
#define fv_hi slc_fv_hi
u32 slc_fine_views __attribute__((section(".data"))) = 0;      /* (the gate counts) */
/* The page tag is published only after its complete sector read returns. */
static const u8 *raw_page[SLC_RAW_BANKS] __attribute__((section(".data")));
static u32 raw_tag[SLC_RAW_BANKS] __attribute__((section(".data")));
static int tile_channels __attribute__((section(".data"))) = 0;
static void forget_pages(void)
{
    for (u32 i = 0; i < SLC_RAW_BANKS; i++) raw_page[i] = 0;
}
extern int smp_overlay_dirty;
extern int smp_modal_views(void *canvas);
/* v0.62 (impbox): the edit plays as it is made, without YES. Eugene 2026-12-17: at once to the
 * DSP, so a retrigger while turning plays the new point, as on the DT2;
 * to the +Drive two tenths of a second after the last change */
static u32 live_at __attribute__((section(".data"))) = 0;
static int fresh __attribute__((section(".data"))) = 0;       /* an edit not yet sent to the DSP */
static int unchecked __attribute__((section(".data"))) = 0;   /* live sends since the last checked one */
u32 slc_live_sends __attribute__((section(".data"))) = 0;
/* v0.62 (impbox): a slice played (a trig, the keyboard) is picked in the editor: the voices of
 * the editor's track, their notes as the frame last had them */
#define VOICE_TRACK ((volatile u32 *)0x80005308u)
#define CTL_FRAME ((volatile u16 *)0x80005E60u)
static u16 pl_note[16] __attribute__((section(".data")));
extern volatile u32 slm_voiced, slm_last_voice;
static u32 seen_slice_key __attribute__((section(".data"))) = 0;
u32 slc_follows __attribute__((section(".data"))) = 0;
u32 slc_snaps __attribute__((section(".data"))) = 0;
/* FUNC + F: the waveform's height, as DT2 1.17's TRIM (40020c6c): 1..100, one a detent, ten with
 * the knob pressed; 9 at open. Drawn against the sample's own peak: at 9 the loudest peak fills
 * 18 of the box's 19 rows (rec.c's trim_gain, slc_dt2_wave_mono). (Eugene, 2026-12-16: smooth,
 * not v0.6x's four steps x 1, 2, 4, 8.) */
static int vgain __attribute__((section(".data"))) = 9;
int slc_vpeak __attribute__((section(".data"))) = 127;      /* this draw's peak, 8-bit (1..128) */
#define vpeak slc_vpeak
/* V, a 16-bit sample (or an 8-bit one x 256) -> rows from the lane's centre, within +-HALF */
static int vpx(int v, int half)
{
    int p = v * vgain * 2 * half / (19 * 256 * vpeak);
    return p < -half ? -half : p > half ? half : p;
}
u32 slc_view0 __attribute__((section(".data"))) = 0;        /* the view's first frame (v0.62: the gate reads it) */
#define view0 slc_view0
static int dirty __attribute__((section(".data"))) = 0;
static void touched(void)                       /* an edit: to the DSP, then the +Drive */
{
    dirty = fresh = 1;
    live_at = FRAMES | 1u;
}
/* BUG-01: sixteen target spans per octave; the view drawn is the one set, at the next UI pass
 * (no glide: the waveform moves with the knob, as stock's screens do). Geometry and all 126 waveform columns advance together. The padded PCM window
 * avoids disk reads between adjacent detents. */
u32 slc_vis0 __attribute__((section(".data"))) = 0;         /* the view drawn: its first frame */
u32 slc_visn __attribute__((section(".data"))) = 0;         /* and its frames (0: not yet set) */
#define vis0 slc_vis0
#define visn slc_visn
static u32 hold_at __attribute__((section(".data"))) = 0;   /* since when a close view waits for its pages */
u32 slc_glides __attribute__((section(".data"))) = 0;       /* the view's moves (the gate counts) */
/* v0.631 (owner: "I have to tap Right for each slice"): LEFT / RIGHT held step on through the
 * slices by themselves, as the lists' arrows do (rec.c RPT_WAIT, RPT_STEP): 0.4 s, then 12.5 a
 * second, until the key is let go (rec.c's smp_held_lo: the release itself never comes here) */
#define ERPT_WAIT 600u
#define ERPT_STEP 120u
static u32 erpt_code __attribute__((section(".data"))) = 0;
static u32 erpt_next __attribute__((section(".data"))) = 0;
u32 slc_repeats __attribute__((section(".data"))) = 0;      /* steps a held arrow made (the gate counts) */
static int pv_on __attribute__((section(".data"))) = 0;      /* FUNC + YES's preview playing */
static u32 pv_at __attribute__((section(".data"))) = 0;      /* v0.30: FRAMES when it started */
static int pv_loop __attribute__((section(".data"))) = 0;    /* v0.30: D: 0 once, 1 looping */
/* v0.40, the DT2's LINKED / UNLINKED END AND START POINTS (its manual, A.2.5 USING THE SLICE
 * EDITOR, 4: "By default, adjacent slices' end and start points are linked, meaning that by
 * moving the current slice's endpoint, you also move the next slice's start point. Use DATA
 * ENTRY knob A if you want to break this coupling"; the editor's screen, 1: its icon at the
 * top left). 1 linked (the DT2's default), 0 unlinked (v0.23..v0.39's only way); kept from
 * one opening of the editor to the next */
int slc_linked __attribute__((section(".data"))) = 1;

int slc_visible(void)
{
    return slc_state != S_OFF || (msg && FRAMES - msg_at < 2250u);
}

int slc_busy(void)                              /* a note is up (it goes after 1.5 s) */
{
    return msg && FRAMES - msg_at < 2250u;
}

static void note(const char *m)
{
    msg = m;
    msg_at = FRAMES;
}

void slc_note(const char *m)                    /* ep/va: the VA's factory sounds' names (rec.c) */
{
    note(m);
}

static int track_slot(void)                     /* the active track's sample, if it is on SLICE */
{
    u32 t = ACTIVE_TRACK;
    if (!KIT || t > 15)
        return -2;
    volatile u8 *s = (volatile u8 *)SOUND(t);
    if ((signed char)s[0xDE] != SLICE_TYPE)
        return -2;
    return SOUND_VALUE(SOUND(t), SMP_SAMP_ID) - 1;   /* SAMP 0 is OFF */
}

/* -- drawing --------------------------------------------------------------------------- */

static void on(void *c, int x, int y) { if (x >= 0 && x < 128 && y >= 0 && y < 64) SET_PIXEL(c, x, y, 1); }
static void off(void *c, int x, int y) { if (x >= 0 && x < 128 && y >= 0 && y < 64) SET_PIXEL(c, x, y, 0); }
static void hline(void *c, int x0, int x1, int y, int dot) { for (int x = x0; x <= x1; x++) if (!dot || !((x - x0) & 1)) on(c, x, y); }
static void vline(void *c, int x, int y0, int y1, int dot)
{
    const int *canvas = (const int *)c;
    if (x < 0 || x >= canvas[1] || y0 < 0 || y1 >= canvas[2] || y0 > y1) return;
    u32 *col = (u32 *)canvas[4] + x * canvas[3];
    u32 pattern = !dot ? ~0u : (y0 & 1) ? 0x55555555u : 0xaaaaaaaau;
    for (int w = y0 >> 5; w <= y1 >> 5; w++) {
        u32 low = w == (y0 >> 5) ? ~0u >> (y0 & 31) : ~0u;
        u32 high = w == (y1 >> 5) ? ~0u << (31 - (y1 & 31)) : ~0u;
        col[w] |= low & high & pattern;
    }
}
static void clear(void *c, int x0, int y0, int x1, int y1)
{
    ((void (*)(void *, int, int, int, int, int))0x40114842u)(c, x0, y0, x1, y1, 0);
}
static void box(void *c, int x0, int y0, int x1, int y1)
{
    hline(c, x0 + 1, x1 - 1, y0, 0); hline(c, x0 + 1, x1 - 1, y1, 0);
    vline(c, x0, y0 + 1, y1 - 1, 0); vline(c, x1, y0 + 1, y1 - 1, 0);
}

static void popup(void *c, int x0, int y0, int x1, int y1)   /* a framed box over the page */
{
    /* The stock canvas fills one clipped rectangle. Grid redraws used to call
     * SET_PIXEL once per pixel, including 5,985 calls just to clear its box. */
    ((void (*)(void *, int, int, int, int, int))0x40114842u)(c, x0 - 1, y0 - 1, x1 + 1, y1 + 1, 0);
    box(c, x0, y0, x1, y1);
}

/* -- v0.25: slices to the placed trigs, as the DT2's CREATE LINEAR / RANDOM LOCKS --------- */
/* The stock's own lock calls on the active track (the knob-and-held-trig path's: its
 * parameter set's vtable at 0x401db7fc, +0x40, +0x44, +0x48): a lock's value is the raw
 * value << 8, as setValue's; GET answers -1 for none. A track's trigs: its pattern track
 * (0x4003b2ea(0x4003efa8(owner), track)), its length (0x4004f896) and whether a step holds
 * a note trig (0x4004f0f4: a trig, and not a lock trig). Found in the emulator: a held
 * [TRIG] and a turned knob in GRID RECORDING reach 0x4003ceee through these. */
#define LOCK_GET ((int (*)(u32, u32, u32))0x40037C52u)            /* (this, id, step) */
#define LOCK_SET ((u32 (*)(u32, u32, u32, u32))0x40037CB6u)       /* (this, id, value << 8, step) */
#define LOCK_CLEAR ((u32 (*)(u32, u32, u32))0x40037D22u)          /* (this, id, step) */
#define UI_OWNER ((u32 (*)(void))0x4018A97Au)
#define PATTERN_OF ((u32 (*)(u32))0x4003EFA8u)
#define PTRACK ((u32 (*)(u32, u32))0x4003B2EAu)
#define PTRACK_LEN ((int (*)(u32))0x4004F896u)
#define PTRACK_NOTE ((u32 (*)(u32, u32))0x4004F0F4u)
#define GRID_TYPE 12
#define STEPS 128
static short lk_old[STEPS] __attribute__((section(".data")));       /* the SLICE locks before */
static int lk_kept __attribute__((section(".data"))) = 0;            /* lk_old holds them */
static u32 lk_rand __attribute__((section(".data"))) = 0x2545F491u;
int slc_alloc_n __attribute__((section(".data"))) = 0;               /* the trigs it locked */

static u32 ptrack(void)
{
    u32 owner = UI_OWNER();
    if (!owner || ACTIVE_TRACK > 15)
        return 0;
    u32 pat = PATTERN_OF(owner);
    return pat ? PTRACK(pat, ACTIVE_TRACK) : 0;
}

static int track_slices(void)                    /* the active track's slices: GRID's count, SLICE's own */
{
    u32 t = ACTIVE_TRACK;
    if (!KIT || t > 15)
        return 0;
    volatile u8 *s = (volatile u8 *)SOUND(t);
    if ((signed char)s[0xDE] == GRID_TYPE) {
        int gi = SOUND_VALUE(SOUND(t), SMP_GRID_ID) / 24;
        return smp_grids[gi > 4 ? 4 : gi];
    }
    int k = track_slot();
    if (k < 0)
        return 0;
    return smp_slices_get(k, 0);
}

/* RANDOM 0: slice 1, 2, 3 .. on the note trigs in order (wrapping round the slices);
 * 1: a slice at random each. -> the trigs locked */
static int alloc_locks(int random)
{
    u32 tr = ptrack();
    int n = track_slices();
    if (!tr || n <= 0)
        return 0;
    if (n > SLMAX)
        n = SLMAX;
    int len = PTRACK_LEN(tr);
    if (len > STEPS)
        len = STEPS;
    if (!lk_kept) {
        for (int k = 0; k < STEPS; k++)
            lk_old[k] = (short)(k < len ? LOCK_GET(0, SMP_SLICE_ID, (u32)k) : -1);
        lk_kept = 1;
    }
    int j = 0;
    lk_rand ^= FRAMES;
    for (int k = 0; k < len; k++) {
        if (!(PTRACK_NOTE(tr, (u32)k) & 0xFF))
            continue;
        int sl;
        if (random) {
            lk_rand ^= lk_rand << 13; lk_rand ^= lk_rand >> 17; lk_rand ^= lk_rand << 5;
            sl = (int)(lk_rand % (u32)n) + 1;
        } else
            sl = j % n + 1;
        LOCK_SET(0, SMP_SLICE_ID, (u32)smp_slice_raw(sl) << 8, (u32)k);
        j++;
    }
    slc_alloc_n = j;
    return j;
}

/* OLED bitmap rows grow upward. XOR both wave and background in the selected span. */
static void invert_band(void *c, int x0, int x1, int y0, int y1)
{
    const int *canvas = (const int *)c;
    u32 *bits = (u32 *)canvas[4];
    if (x0 < 0) x0 = 0;
    if (x1 >= canvas[1]) x1 = canvas[1] - 1;
    if (y0 < 0 || y1 >= canvas[2] || y1 < y0) return;
    for (int word = y0 >> 5; word <= (y1 >> 5); word++) {
        int low = word == (y0 >> 5) ? (y0 & 31) : 0;
        int high = word == (y1 >> 5) ? (y1 & 31) : 31;
        u32 mask = (0xffffffffu >> low) & (0xffffffffu << (31 - high));
        for (int x = x0; x <= x1; x++) bits[x * canvas[3] + word] ^= mask;
    }
}

/* The DT2's list/dialog frame has square corners. */
static void menu_frame(void *c, int x0, int y0, int x1, int y1)
{
    popup(c, x0, y0, x1, y1);
    on(c, x0, y0); on(c, x1, y0); on(c, x0, y1); on(c, x1, y1);
}

static void menu_draw(void *c)
{
    /* OS 1.17 shows four commands at once, with the current row reversed.
     * Scroll to retain the fork's CLEAR SLICE GRID command below those four. */
    menu_frame(c, 21, 7, 107, 55);
    static const char *items[MENU_N] = {"EDIT SLICE POINTS", "CREATE SLICE GRID", "CREATE LINEAR LOCKS",
                                        "CREATE RANDOM LOCKS", "CLEAR SLICE GRID"};
    int first = menu_sel >= 4 ? menu_sel - 3 : 0;
    for (int row = 0; row < 4; row++) {
        int y = 42 - 8 * row, item = first + row;
        MENU_TEXT(c, MENU_NARROW, 64, y, 2, "%s", items[item]);
        if (item == menu_sel) invert_band(c, 26, 102, y - 1, y + 5);
    }
}

static void alloc_draw(void *c)                 /* GRID's, as the DT2 draws it */
{
    popup(c, 10, 12, 117, 54);
    static const char *items[2] = {"CREATE LINEAR LOCKS", "CREATE RANDOM LOCKS"};
    for (int k = 0; k < 2; k++) {
        int y = 43 - 10 * k;
        if (k == menu_sel)
            box(c, 13, y - 2, 114, y + 6);
        LABEL(c, 64, y, "%s", items[k]);
    }
    LABEL(c, 64, 17, "%s", "NO: EXIT");
}

static void grid_draw(void *c)
{
    /* Stock OS1.17 0x400196b6: native font roles, columns and baselines. */
    menu_frame(c, 18, 1, 110, 61);
    MENU_TEXT(c, MENU_SMALL, 64, 50, 2, "CREATE SLICE GRID");
    MENU_TEXT(c, MENU_SMALL, 44, 39, 2, "SLICES");
    MENU_TEXT(c, MENU_SMALL, 84, 39, 2, "TR.DET");
    MENU_TEXT(c, MENU_LARGE, 44, 27, 2, "%d", slc_grid_n);
    MENU_TEXT(c, MENU_LARGE, 84, 27, 2, "%s", grid_tr ? "ON" : "OFF");
    MENU_TEXT(c, MENU_SMALL, 44, 20, 2, "(E)");
    MENU_TEXT(c, MENU_SMALL, 84, 20, 2, "(H)");
    MENU_TEXT(c, MENU_NARROW, 44, 9, 2, "Y:CONFIRM");
    MENU_TEXT(c, MENU_NARROW, 84, 9, 2, "N:CANCEL");
}

static void wait_draw(void *c)
{
    int pct = 0;
    if (wait_go)                                /* (not another slot's read's) */
        smp_analysis(&pct);
    popup(c, 20, 20, 107, 44);
    LABEL(c, 64, 34, "%s", "READING THE SAMPLE");
    LABEL(c, 64, 25, "%d%%", pct > 100 ? 100 : pct);
}

static u32 view_n(void)
{
    return slc_zoom_span(slc_nfr, (u32)zoom);
}

static int zmax(void)
{
    return (int)slc_zoom_max(slc_nfr);
}

static int gliding(void)                        /* the view drawn is not yet the view set */
{
    return vis0 != view0 || visn != view_n();
}

static void view_snap(void)
{
    vis0 = view0;
    visn = view_n();
}

static void glide_poll(void)                    /* the view drawn is the view set, at the next pass */
{
    if (!gliding())
        return;
    view_snap();
    slc_glides++;                               /* (the gate counts the view's moves) */
    smp_overlay_dirty = 1;
}

/* v0.62: the view's own frames, read when they are few enough, each column's lowest and highest */
static int fine_ready(void)                     /* the cache is this view's */
{
    return slot >= 0 && fv_slot == (u32)slot && fv_f0 == vis0 && fv_n == visn;
}

static int fine_view(void)
{
    u32 v = visn;
    if (slot < 0 || !v || v > FINE_MAX || fine_ready()) return 0;
    u32 first_page = vis0 / SLC_RAW_PAGE;
    u32 last_page = (vis0 + v - 1u) / SLC_RAW_PAGE;
    int filled = 0;
    for (u32 page = first_page; page <= last_page; page++) {
        u32 bank = page % SLC_RAW_BANKS;
        if (raw_page[bank] && raw_tag[bank] == page) continue;
        if (filled) return 0;
        u32 start = page * SLC_RAW_PAGE, count = slc_nfr - start;
        if (count > SLC_RAW_PAGE) count = SLC_RAW_PAGE;
        /* A partial device error might change this bank's previous bytes. */
        raw_page[bank] = 0;
        const u8 *pcm = smp_slice_page_read(slot, start, count, &tile_channels, bank);
        if (!pcm) return 0;
        raw_tag[bank] = page;
        raw_page[bank] = pcm;
        filled = 1;
    }
    int channels = tile_channels;
    for (u32 x = 0; x < 126u; x++) {
        u32 a = x * v / 126u, b = (x + 1u) * v / 126u;
        if (b <= a)
            b = a + 1u;
        int lo = 32767, hi = -32768;
        int lmin = 32767, lmax = -32768, rmin = 32767, rmax = -32768;
        u32 pos = vis0 + a, end = vis0 + b;
        while (pos < end) {
            u32 bank = (pos / SLC_RAW_PAGE) % SLC_RAW_BANKS;
            u32 offset = pos % SLC_RAW_PAGE;
            u32 count = SLC_RAW_PAGE - offset;
            if (count > end - pos) count = end - pos;
            const u8 *frame = raw_page[bank] + 2u * (u32)channels * offset;
            for (u32 j = 0; j < count; j++, frame += 2*channels) {
                int sample = (short)(frame[0] | frame[1] << 8);
                if (channels == 2) {
                    int right = (short)(frame[2] | frame[3] << 8);
                    if (sample < lmin) lmin = sample;
                    if (sample > lmax) lmax = sample;
                    if (right < rmin) rmin = right;
                    if (right > rmax) rmax = right;
                    sample = (sample + right) >> 1;
                }
                if (sample < lo) lo = sample;
                if (sample > hi) hi = sample;
            }
            pos += count;
        }
        fv_lo[x] = lo;
        fv_hi[x] = hi;
        if (channels == 2) {
            slc_fv_stereo[0][x] = (short)lmin; slc_fv_stereo[1][x] = (short)lmax;
            slc_fv_stereo[2][x] = (short)rmin; slc_fv_stereo[3][x] = (short)rmax;
        }
    }
    fv_slot = (u32)slot;
    fv_f0 = vis0;
    fv_n = v;
    slc_fine_views++;
    return 1;
}

/* Mid-zoom windows cover several screen widths at a fixed power-of-two bin
 * size. Fill the inactive bank incrementally. Pan and zoom always sample a
 * single complete source for both channels and all 126 columns. */
#define MID_BANK(i) ((signed char (*)[SLC_MID_COLUMNS])(SMP_MIRROR + SLC_MID_BASE + (i)*4u*SLC_MID_COLUMNS))
#define MID_READ_FRAMES 1024u
struct mid_window { u32 start, count, shift; };
static struct mid_window mid_pending __attribute__((section(".data")));
struct mid_window slc_mid_info __attribute__((section(".data")));
signed char (*slc_mid_data)[SLC_MID_COLUMNS] __attribute__((section(".data"))) = 0;
u32 slc_mid_reads __attribute__((section(".data"))) = 0;
u32 slc_mid_views __attribute__((section(".data"))) = 0;
static u32 mid_done __attribute__((section(".data"))) = 0;

static int mid_covers(const struct mid_window *w, u32 start, u32 span)
{
    return span <= w->count && start >= w->start && start - w->start <= w->count - span;
}

static void mid_poll(void)
{
    u32 span = visn, start = vis0;
    if (slot < 0 || span <= FINE_MAX || !slc_nfr) return;
    u32 coarse_width = (slc_nfr - 1u) / SLC_PEAK_COLUMNS + 1u;
    if (span / SLC_WAVE_COLUMNS >= 4u * coarse_width) return;
    u32 shift = 0;
    while ((span >> shift) > 2048u) shift++;
    int fits = slc_mid_data && mid_covers(&slc_mid_info, start, span)
                   && slc_mid_info.shift <= shift;
    if (fits && (!slc_mid_info.start || start - slc_mid_info.start >= span / 4u)
             && (slc_mid_info.start + slc_mid_info.count == slc_nfr ||
                 slc_mid_info.start + slc_mid_info.count - (start + span) >= span / 4u)) {
        mid_pending.count = 0;
        return;
    }
    if (!mid_covers(&mid_pending, start, span) || mid_pending.shift != shift) {
        u32 count = SLC_MID_COLUMNS << shift;
        if (count > slc_nfr) count = slc_nfr;
        u32 guard = (count - span) / 2u;
        u32 first = start > guard ? start - guard : 0;
        if (first > slc_nfr - count) first = slc_nfr - count;
        /* Preserve the same bin boundaries on either side of a pan refill. */
        u32 mask = (1u << shift) - 1u;
        if (first + count == slc_nfr) first = (first + mask) & ~mask;
        else first &= ~mask;
        if (count > slc_nfr - first) count = slc_nfr - first;
        mid_pending.start = first;
        mid_pending.count = count;
        mid_pending.shift = shift;
        mid_done = 0;
    }
    u32 n = mid_pending.count - mid_done;
    if (n > MID_READ_FRAMES) n = MID_READ_FRAMES;
    int channels;
    const u8 *p = smp_envelope_read(slot, mid_pending.start + mid_done, n, &channels);
    if (!p) return;
    slc_mid_reads++;
    signed char (*dst)[SLC_MID_COLUMNS] = slc_mid_data == MID_BANK(0) ? MID_BANK(1) : MID_BANK(0);
    u32 block = 1u << mid_pending.shift;
    u32 i = 0;
    while (i < n) {
        u32 offset = mid_done + i, bin = offset >> mid_pending.shift;
        u32 inside = offset & (block - 1u);
        int llo = inside ? dst[0][bin] : 127, lhi = inside ? dst[1][bin] : -128;
        int rlo = inside ? dst[2][bin] : 127, rhi = inside ? dst[3][bin] : -128;
        u32 end = i + block - inside;
        if (end > n) end = n;
        for (; i < end; i++, p += channels * 2) {
            int l = (signed char)p[1];
            if (l < llo) llo = l;
            if (l > lhi) lhi = l;
            if (channels == 2) {
                int r = (signed char)p[3];
                if (r < rlo) rlo = r;
                if (r > rhi) rhi = r;
            }
        }
        dst[0][bin] = (signed char)llo; dst[1][bin] = (signed char)lhi;
        dst[2][bin] = (signed char)rlo; dst[3][bin] = (signed char)rhi;
    }
    mid_done += n;
    if (mid_done == mid_pending.count) {
        volatile struct mid_window *published = &slc_mid_info;
        published->start = mid_pending.start;
        published->count = mid_pending.count;
        published->shift = mid_pending.shift;
        slc_mid_data = dst;
        slc_mid_views++;
        mid_pending.count = 0;
        smp_overlay_dirty = 1;
    }
}

/* v0.62 (impbox): FUNC + START / END: the point to the nearest zero crossing (a frame whose sign
 * differs from the one before), within 512 frames either way and inside [LO, HI] -> 1 moved */
static int snap_zero(u32 *pt, u32 lo, u32 hi)
{
    if (slot < 0)
        return 0;
    u32 f = *pt, a = f > 512u ? f - 512u : 0u, b = f + 512u < slc_nfr ? f + 512u : slc_nfr;
    if (b <= a + 1u)
        return 0;
    const u8 *p = smp_frames_read(slot, a, b - a);
    if (!p)
        return 0;
    u32 best = 0xFFFFFFFFu, bd = 0xFFFFFFFFu;
    int prev = (short)(p[0] | p[1] << 8);
    for (u32 i = 1; i < b - a; i++) {
        int cur = (short)(p[2u * i] | p[2u * i + 1u] << 8);
        if ((prev < 0) != (cur < 0)) {
            u32 at = a + i, d = at > f ? at - f : f - at;
            if (at >= lo && at <= hi && d < bd) {
                bd = d;
                best = at;
            }
        }
        prev = cur;
    }
    if (best == 0xFFFFFFFFu)
        return 0;
    *pt = best;
    slc_snaps++;
    return 1;
}

static int fx(u32 f)                            /* a frame's column in the view drawn, or -1 */
{
    u32 v = visn;
    if (f < vis0 || f > vis0 + v)
        return -1;
    return (int)slc_ratio(f - vis0, v, SLC_WAVE_COLUMNS);
}

/* Markers stay dotted even against a loud waveform or an inverted selection.
 * y=7..47 on the upward-growing canvas is physical row 56..16. */
static void boundary_line(void *c, int x)
{
    if (x < 0 || x > 126) return;
    const int *canvas = (const int *)c;
    u32 *col = (u32 *)canvas[4] + x * canvas[3];
    u32 first = ~0u >> 7, last = ~0u << 16;
    col[0] = (col[0] & ~first) | (0x55555555u & first);
    col[1] = (col[1] & ~last) | (0x55555555u & last);
}

static void marker_tab(void *c, int boundary, int start)
{
    if (boundary < 0) return;
    int x = start ? boundary - 5 : boundary;
    x = x < 0 ? 0 : x > 122 ? 122 : x;
    clear(c, x, 40, x + 5, 46);
    hline(c, x, x + 5, 40, 0);
    hline(c, x, x + 5, 46, 0);
    vline(c, x, 41, 45, 0);
    vline(c, x + 5, 41, 45, 0);
    vline(c, x + (start ? 2 : 3), 42, 44, 0);
    on(c, x + (start ? 3 : 2), 43);
}

static void editor_labels(void *c, int show_viewport)
{
    /* The narrower header font leaves room for all three independently
     * aligned fields, even when the frame number is eight digits long. */
    MENU_TEXT(c, MENU_NARROW, 2, 58, 0, "<");
    MENU_TEXT(c, MENU_NARROW, 8, 58, 0, "SLICE");
    if (slc_ns) {
        const u32 *selected = slc_sl + 3 * slc_cur;
        u32 hundredths = (selected[1] - selected[0]) / 480u;
        MENU_TEXT(c, MENU_NARROW, 30, 58, 0, "%02d/%02d", slc_cur + 1, slc_ns);
        MENU_TEXT(c, MENU_NARROW, 64, 58, 0, "%u.%02us", hundredths / 100u, hundredths % 100u);
        u32 frame = slc_focus_point < 0 ? 0u : selected[slc_focus_point];
        int x = 122;
        for (u32 n = frame; n >= 10u; n /= 10u) x -= 4;
        MENU_TEXT(c, MENU_NARROW, x, 58, 0, "%u", frame);
    } else {
        MENU_TEXT(c, MENU_NARROW, 30, 58, 0, "--/--");
    }
    MENU_TEXT(c, MENU_NARROW, 54, 58, 0, ">");
    invert_band(c, 0, 126, 57, 63);
    off(c, 0, 63); off(c, 126, 63); off(c, 0, 57); off(c, 126, 57);

    if (show_viewport) {                        /* where the knobs are */
        int left = slc_ratio(view0, slc_nfr, 127u);
        int right = slc_ratio(view0 + view_n(), slc_nfr, 127u);
        for (int x = left; x < right || x == left; x++)
            vline(c, x, 50 + (1 - (x & 1)), 54, 1);
    } else {
        int a = slc_linked ? 15 : 11, b = slc_linked ? 15 : 19;
        vline(c, a - 2, 51, 53, 0); on(c, a - 3, 52);
        vline(c, b + 2, 51, 53, 0); on(c, b + 3, 52);
        vline(c, a, 50, 54, 1); vline(c, b, 50, 54, 1);
        MENU_TEXT(c, MENU_SMALL, 48, 50, 2, "---");
        MENU_TEXT(c, MENU_SMALL, 82, 50, 2, "---");
        MENU_TEXT(c, MENU_SMALL, 112, 50, 2, "LOOP");
    }
    MENU_TEXT(c, MENU_SMALL, 16, 0, 2, "START");
    MENU_TEXT(c, MENU_SMALL, 49, 0, 2, "ZOOM");
    MENU_TEXT(c, MENU_SMALL, 81, 0, 2, "POS");
    MENU_TEXT(c, MENU_SMALL, 112, 0, 2, "END");
}

/* The key in SLICES starts a real sample voice. FUNC+YES instead starts
 * the separate audition mixer, which sends no position. Give that path
 * priority while held. Never derive a played slice from the key pitch. */
static void editor_cursor(void *c)
{
    if (!visn || slot < 0 || ACTIVE_TRACK != slc_open_track) return;
    u32 frame;
    if (pv_on && slc_ns) {
        const u32 *s = slc_sl + 3 * slc_cur;
        frame = slc_preview_frame(s[0], s[1], s[2], pv_loop, (FRAMES - pv_at) * 32u);
    } else {
        if (track_slot() != slot) return;
        frame = slc_voice_frame(slc_nfr, smp_editor_pos((int)slc_open_track));
    }
    if (frame == ~0u || frame < vis0 || frame - vis0 >= visn) return;
    int x = fx(frame);
    if (x < 1) x = 1;
    if (x > 126) x = 126;
    /* One inverted column over the box's whole height, as the DT2 draws its TRIM playhead
     * (TRIM_LINE, colour -1). (Eugene, 2026-12-16: the lit column with cleared shoulders read
     * as a double bar inside the selected slice's inverted band, and stopped at row 39.) */
    invert_band(c, x, x, 8, 46);
}

/* the waveform's 126 columns for the view (slot, slc_nfr, vis0, visn), DY rows above the editor's
 * (ep/rec: TRIM draws its own with it, through slc_trim_wave) */
static void wave_draw(void *c, int dy)
{
    /* the waveform */
    /* v0.40: the waveform only when the read is this sample's, done (else HIRES may hold
     * another slot's: TRIM's, or a read that failed) */
    int analysed = smp_analysis(0) == 2 && smp_analysis_slot() == slot;
    const signed char *low = analysed ? smp_hires_low() : 0;
    const signed char *high = analysed ? smp_hires_high() : 0;
    const signed char *stereo = smp_stereo_overview(slot);
    const u8 *outline = !analysed && smp_background_edit(slot) ? smp_overview(slot) : 0;
    int two = stereo || (!analysed && smp_slot_fmt(slot) == 2);
    int yc = 27 + dy, h = 19;
    u32 v = visn;
    extern int smp_wave_scale(void);
    vpeak = 1;
    if (analysed)
        vpeak = smp_wave_scale();
    else if (outline)
        for (int k = 0; k < 100; k++)
            if (outline[k] >> 1 > vpeak) vpeak = outline[k] >> 1;
    if (vpeak < 1 || vpeak > 128 || (!analysed && !outline))
        vpeak = 127;
    int exact = fine_ready();
    int local = !exact && slc_mid_data && mid_covers(&slc_mid_info, vis0, v)
                          && (v >> slc_mid_info.shift) >= SLC_WAVE_COLUMNS;
    for (int x = 1; x <= 126; x++) {
        int k = x - 1;
        if (outline && !local && !exact) {
            u32 pos = vis0 + slc_partition(v, (u32)k, SLC_WAVE_COLUMNS);
            int height = vpx(outline[slc_ratio(pos, slc_nfr, 100u)] << 7, h);
            vline(c, x, yc - height, yc + height, 0);
            continue;
        }
        if (local) {
            u32 offset = vis0 - slc_mid_info.start;
            u32 first = offset + slc_partition(v, (u32)k, SLC_WAVE_COLUMNS);
            u32 end = offset + slc_partition(v, (u32)k + 1u, SLC_WAVE_COLUMNS);
            u32 lo_bin = first >> slc_mid_info.shift;
            u32 hi_bin = (end > first ? end - 1u : first) >> slc_mid_info.shift;
            for (int side = 0; side < (two ? 2 : 1); side++) {
                int lo = 127, hi = -128;
                for (u32 bin = lo_bin; bin <= hi_bin; bin++) {
                    if (slc_mid_data[side*2][bin] < lo) lo = slc_mid_data[side*2][bin];
                    if (slc_mid_data[side*2+1][bin] > hi) hi = slc_mid_data[side*2+1][bin];
                }
                int half = two ? 9 : h, center = two ? (side ? 17 : 37) + dy : yc;
                vline(c, x, center + vpx(lo << 8, half), center + vpx(hi << 8, half), 0);
            }
            continue;
        }
        if (stereo || (exact && tile_channels == 2)) {
            for (int plane = 0; plane <= 2; plane += 2) {
                int lo, hi;
                if (exact) {
                    lo = slc_fv_stereo[plane][k] / 256;
                    hi = slc_fv_stereo[plane + 1][k] / 256;
                } else {
                    slc_cache_bounds(stereo + plane * SLC_STEREO_COLUMNS, stereo + (plane + 1) * SLC_STEREO_COLUMNS,
                                     slc_nfr, SLC_STEREO_COLUMNS, vis0, v, (u32)(x - 1), &lo, &hi);
                }
                int center = (plane ? 17 : 37) + dy;
                vline(c, x, center + vpx(lo << 8, 9), center + vpx(hi << 8, 9), 0);
            }
            continue;
        }
        if (exact) {
            vline(c, x, yc + vpx(fv_lo[k], h), yc + vpx(fv_hi[k], h), 0);
            continue;
        }
        int lo, hi;
        slc_wave_bounds(low, high, slc_nfr, vis0, v, (u32)k, &lo, &hi);
        vline(c, x, yc + vpx(lo << 8, h), yc + vpx(hi << 8, h), 0);
    }
}

static void edit_draw(void *c)
{
    clear(c, 0, 0, 127, 63);
    if (!visn) view_snap();
    editor_labels(c, gliding() || (int)(map_until - FRAMES) > 0);
    wave_draw(c, 0);
    box(c, 0, 6, 127, 48);
    if (slc_ns) {
        const u32 *selected = slc_sl + 3 * slc_cur;
        u32 end = vis0 + visn;
        if (selected[1] > vis0 && selected[0] < end) {
            int a = selected[0] < vis0 ? 1 : fx(selected[0]) + 1;
            int b = selected[1] > end ? 126 : fx(selected[1]) - 1;
            invert_band(c, a, b, 8, 46);
        }
        for (int i = 0; i < slc_ns; i++) {
            const u32 *s = slc_sl + 3 * i;
            boundary_line(c, fx(s[0]));
            if (i + 1 == slc_ns || s[1] != s[3]) boundary_line(c, fx(s[1]));
        }
        if (selected[2] != selected[0] && selected[2] != selected[1])
            boundary_line(c, fx(selected[2]));
        marker_tab(c, fx(selected[0]), 1);
        marker_tab(c, fx(selected[1]), 0);
    }
    editor_cursor(c);
    if (msg && FRAMES - msg_at < 2250u) {
        popup(c, 24, 26, 103, 38);
        LABEL(c, 64, 29, "%s", msg);
    }
}

/* ep/rec (Eugene, 2026-12-18: "should the record editor not share similar code to slice editor"):
 * TRIM's waveform by this editor's own code: the same detail (the analysis's peaks, the mid-zoom
 * window refilled around the view, the view's own frames close in), the same hold of the last
 * close view while the next one's frames come in, the same columns. The view, the slot and the
 * height (TRIM's FUNC + F) are TRIM's, put in place of the editor's for the call and back after.
 * The caches hold one slot's at a time: TRIM's once it draws, the editor's again at edit_open.
 * With the editor open (the recorder over it), TRIM leaves them be and draws from the peaks. */
static int wv_trim __attribute__((section(".data"))) = 0;       /* the caches are TRIM's slot's */
static int wv_trim_slot __attribute__((section(".data"))) = -1;
static u32 wv_trim_nfr __attribute__((section(".data"))) = 0;
static u32 trim_d0 __attribute__((section(".data"))) = 0;       /* the view TRIM drew last */
static u32 trim_dn __attribute__((section(".data"))) = 0;
static u32 trim_hold __attribute__((section(".data"))) = 0;

static void wave_forget(void)
{
    fv_slot = 0xFFFFFFFFu;
    fv_n = 0;
    forget_pages();
    slc_mid_data = 0;
    mid_pending.count = 0;
}

static void wv_swap(int *s, u32 *n, u32 *a, u32 *b, int *g)
{
    int ts = slot; slot = *s; *s = ts;
    u32 tn = slc_nfr; slc_nfr = *n; *n = tn;
    u32 ta = vis0; vis0 = *a; *a = ta;
    u32 tb = visn; visn = *b; *b = tb;
    int tg = vgain; vgain = *g; *g = tg;
}

/* TRIM's reads for slot S (NFR frames), view [FIRST, FIRST + SPAN): every UI pass while TRIM shows
 * the take (rec.c rec_poll), as edit_poll's for the editor: the mid-zoom window, the view's frames */
void slc_trim_poll(int s, u32 nfr, u32 first, u32 span)
{
    if (slc_state == S_EDIT)                    /* the editor's caches: left be */
        return;
    if (!wv_trim || wv_trim_slot != s || wv_trim_nfr != nfr) {
        wave_forget();
        wv_trim = 1;
        wv_trim_slot = s;
        wv_trim_nfr = nfr;
        trim_dn = 0;
    }
    int g = vgain;
    wv_swap(&s, &nfr, &first, &span, &g);
    mid_poll();
    if (fine_view())
        smp_overlay_dirty = 1;
    wv_swap(&s, &nfr, &first, &span, &g);
}

/* TRIM's waveform, height GAIN (1..100), in TRIM's box (centre row 30). -> the view drawn, in *D0
 * and *DN: the one asked for, or for a tenth of a second at most the one before while the new
 * one's frames are read (edit_poll's hold) */
void slc_trim_wave(void *c, int s, u32 nfr, u32 first, u32 span, int gain, u32 *d0, u32 *dn)
{
    int own = slc_state != S_EDIT && wv_trim && wv_trim_slot == s && wv_trim_nfr == nfr;
    u32 v0 = first, vn = span;
    wv_swap(&s, &nfr, &v0, &vn, &gain);
    signed char (*mid)[SLC_MID_COLUMNS] = slc_mid_data;
    u32 fslot = fv_slot;
    if (own) {
        if (visn > FINE_MAX || fine_ready() || !trim_dn)
            trim_hold = 0;
        else {
            if (!trim_hold)
                trim_hold = FRAMES | 1u;
            if ((int)(FRAMES - trim_hold) < 150) {
                vis0 = trim_d0;
                visn = trim_dn;
            }
        }
    } else {                                    /* not TRIM's caches: the analysis's peaks only */
        slc_mid_data = 0;
        fv_slot = 0xFFFFFFFFu;
    }
    wave_draw(c, 3);
    *d0 = vis0;
    *dn = visn;
    if (own) {
        trim_d0 = vis0;
        trim_dn = visn;
    } else {
        slc_mid_data = mid;
        fv_slot = fslot;
    }
    wv_swap(&s, &nfr, &v0, &vn, &gain);
}

/* Keep the mode dispatch in executable branches. A five-entry inline
 * displacement table interleaves data and opcodes in this routine. */
__attribute__((optimize("no-jump-tables"))) void slc_draw(void *c)
{
    if (slc_state == S_MENU)
        menu_draw(c);
    else if (slc_state == S_GRID)
        grid_draw(c);
    else if (slc_state == S_REPLACE) {
        grid_draw(c);
        popup(c, 12, 18, 115, 45);
        MENU_TEXT(c, MENU_NARROW, 64, 33, 2, "CURRENT SLICE POINTS WILL");
        MENU_TEXT(c, MENU_NARROW, 64, 23, 2, "BE REPLACED. PROCEED? Y/N");
    }
    else if (slc_state == S_WAIT && wait_go) {
        clear(c, 0, 0, 127, 63);
        editor_labels(c, 0);
        MENU_TEXT(c, MENU_NARROW, 64, 30, 2, "LOADING WAVEFORM...");
    } else if (slc_state == S_WAIT) {
        /* The progress box floats over the dialog that requested the read. */
        if (wait_for == S_GRID)
            grid_draw(c);
        else
            menu_draw(c);
        wait_draw(c);
    }
    else if (slc_state == S_EDIT)
        edit_draw(c);
    else if (slc_state == S_ALLOC)
        alloc_draw(c);
    if (slc_state != S_EDIT && msg && FRAMES - msg_at < 2250u) {
        popup(c, 20, 26, 107, 38);
        LABEL(c, 64, 29, "%s", msg);
    }
    smp_modal_views(c);
}

/* -- the work ---------------------------------------------------------------------------- */

static void from_starts(const u32 *st, int n)    /* each to the next start, the last to the end */
{
    slc_ns = n > SLMAX ? SLMAX : n;
    for (int k = 0; k < slc_ns; k++) {
        slc_sl[3 * k] = st[k];
        slc_sl[3 * k + 1] = k + 1 < slc_ns ? st[k + 1] : slc_nfr;
        slc_sl[3 * k + 2] = st[k];
    }
}

static void prepare_grid(int detect)
{
    u32 st[SLMAX];
    int n = smp_slice_grid(slot, slc_nfr, st, slc_grid_n, detect);
    from_starts(st, n);
}

static void make_grid(void)
{
    prepare_grid(grid_tr);
    if (smp_slices_set(slot, slc_sl, slc_ns) != 0)
        note("COULD NOT SAVE");
}

static void edit_open(void)
{
    slc_ns = smp_slices_get(slot, slc_sl);
    slc_cur = 0;
    slc_focus_point = -1;
    zoom = 0;
    map_until = FRAMES;
    vgain = 9;
    view0 = 0;
    dirty = 0;
    for (u32 v = 0; v < 16; v++)                /* v0.62: the notes sounding now are not "played" */
        pl_note[v] = CTL_FRAME[1u + v];
    seen_slice_key = slm_voiced;
    fv_slot = 0xFFFFFFFFu;
    forget_pages();
    slc_mid_data = 0;
    mid_pending.count = 0;
    wv_trim = 0;                                /* ep/rec: the caches are the editor's again */
    live_at = 0;
    fresh = unchecked = 0;
    hold_at = 0;
    erpt_code = 0;
    view_snap();                                /* v0.631: the editor opens on its view, no glide */
    slc_state = S_EDIT;
}

static void edit_close(void)
{
    if ((dirty || unchecked) && smp_slices_set(slot, slc_sl, slc_ns) != 0)  /* the checked send */
        note("COULD NOT SAVE");
    unchecked = 0;
    erpt_code = 0;
    slc_state = S_OFF;
}

static void follow_view(void)                   /* the picked slice's start in view */
{
    u32 v = view_n();
    u32 s = slc_sl[3 * slc_cur];
    if (s < view0 || s >= view0 + v)
        view0 = s > v / 4u ? s - v / 4u : 0u;
    if (view0 + v > slc_nfr)
        view0 = slc_nfr > v ? slc_nfr - v : 0u;
}

/* v0.40 (a user: "sometimes EDIT SLICE POINTS or CREATE SLICE GRID returns CANNOT READ IT
 * ... repeatedly selecting the option eventually works"; "the error appears, but the slices
 * are created on page 2 without the Slice Editor opening"): v0.23..v0.39 asked for the read
 * once and said CANNOT READ IT at its first refusal, and a refusal was usually only "not
 * now": the recorder's TRIM read of the last take still running (smp_analyse takes one read
 * at a time), a pool switch, the take still saving. CREATE SLICE GRID with TR.DET OFF made
 * the grid first and then asked: refused, the grid stood and the error showed. Now the menu
 * WAITS (NO leaves) until the read can start (link.c's smp_analyse_ui: ours first, and not
 * while the slot is not final), starts it again if something dropped it (a project switch,
 * or a failed read: three times), and says CANNOT READ IT only when the sample cannot be
 * read; a grid once made always opens the editor (its waveform blank if the read failed). */
static u32 wait_at __attribute__((section(".data"))) = 0;

static void wait_failed(void)
{
    if (wait_go)
        smp_analyse_cancel();
    if (wait_made) {                            /* the slices are made: their editor */
        edit_open();
        note("NO WAVEFORM");
        return;
    }
    if (wait_for == S_GRID && !grid_tr) {      /* even slices need no read: made, and edited */
        make_grid();
        edit_open();
        note("NO WAVEFORM");
        return;
    }
    note("CANNOT READ IT");
    slc_fails++;
    slc_state = S_OFF;
}

static void wait_try(void)                      /* start the read, if the slot can be read now */
{
    int r = smp_analyse_ui(slot);
    if (r > 0)
        return;                                 /* not now: waiting */
    if (r < 0) {
        wait_failed();
        return;
    }
    int i16;
    wait_go = 1;
    slc_nfr = smp_slot_frames(slot, &i16);      /* (a take saved meanwhile: its length) */
    if (wait_for == S_GRID && !grid_tr && !wait_made) {
        make_grid();                            /* even slices need no read: made now */
        wait_made = 1;
    } else if (wait_for == S_GRID && grid_tr) {
        /* Show the requested grid while the waveform loads. Its final attack
         * positions are saved only when the analysis completes. */
        prepare_grid(0);
    } else if (wait_for == S_EDIT) {
        slc_ns = smp_slices_get(slot, slc_sl);
    }
    slc_cur = 0;
    slc_focus_point = -1;
}

static void start_analysis(int then)
{
    int i16;
    slc_nfr = smp_slot_frames(slot, &i16);
    if (!slc_nfr || !i16) {
        note("NO SAMPLE");
        slc_state = S_OFF;
        return;
    }
    wait_for = then;
    slc_ns = 0;
    slc_cur = 0;
    slc_focus_point = -1;
    wait_go = 0;
    wait_made = 0;
    wait_again = 0;
    wait_at = 0;
    slc_state = S_WAIT;
    wait_try();
}

/* from the UI loop (page.c's wr_poll), every pass */
static void slice_preview(int on);

/* v0.62: the editor's live work, every UI pass */
static void pick_step(u32 code);

static void edit_poll(void)
{
    extern u32 smp_held_lo;                     /* rec.c: the keys down now (codes 0..31) */
    extern int smp_func_held;
    if (erpt_code) {                            /* v0.631: a held LEFT / RIGHT steps on */
        if (!(smp_held_lo >> erpt_code & 1u) || smp_func_held)
            erpt_code = 0;
        else if ((int)(FRAMES - erpt_next) >= 0) {
            int was = slc_cur;
            erpt_next = FRAMES + ERPT_STEP;
            pick_step(erpt_code);
            if (slc_cur != was) {               /* (held at the first or last slice: nothing) */
                slc_repeats++;
                smp_overlay_dirty = 1;
            }
        }
    }
    u32 previous_start = vis0, previous_span = visn;
    glide_poll();
    mid_poll();
    if (fine_view()) smp_overlay_dirty = 1;
    if (visn > FINE_MAX || slot < 0 || fine_ready())
        hold_at = 0;
    else {
        /* The next viewport is still filling. Keep waveform and markers on the complete
         * preceding frame, including across the zoom threshold, for a tenth of a second at
         * most: then the new view from the overview, its own frames when they are in. */
        if (!hold_at)
            hold_at = FRAMES | 1u;
        if ((int)(FRAMES - hold_at) < 150) {
            vis0 = previous_start;
            visn = previous_span;
        }
    }
    /* Each edit to the DSP at once (its changed words; the link sends one at a time, a newer
     * edit joins the one waiting): heard at the next trigger, as on the DT2. The +Drive once
     * the knobs rest, and nothing more to the DSP then (a next turn finds the link free); the
     * checked send when the editor closes. An added or removed slice (the count changes) is
     * saved at once, the table before the directory. */
    if (dirty && slot >= 0) {
        if (fresh) {
            if (smp_slices_live(slot, slc_sl, slc_ns) == 0) {
                fresh = 0;
                unchecked = 1;
                slc_live_sends++;
            } else if (smp_slices_set(slot, slc_sl, slc_ns) == 0) {
                fresh = dirty = unchecked = 0;
                live_at = 0;
                slc_live_sends++;
            }
        } else if (!fresh && live_at && (int)(FRAMES - live_at) > 300
                   && smp_slices_save(slot, slc_sl, slc_ns) == 0) {
            dirty = 0;
            live_at = 0;
        }
    }
    /* a slice played on the editor's track, SLCE at NOTE: picked. (A voice whose note did not
     * change -- the same note again on the same voice -- is the same slice: nothing to pick) */
    u32 t = slc_open_track;
    if (!KIT || t > 15 || slc_ns < 1)
        return;
    /* SLICES keys all play the track pitch. Follow a fresh, accepted
     * voice lock, even if a second key reuses the very same note. */
    if (seen_slice_key != slm_voiced) {
        seen_slice_key = slm_voiced;
        u32 event = slm_last_voice, v = event >> 16;
        int k = smp_slice_number(event & 255u) - 1;
        if (v < 16 && VOICE_TRACK[v] == t && k >= 0 && k < slc_ns) {
            pl_note[v] = CTL_FRAME[1u + v];
            if (k != slc_cur && !pv_on) {
                slc_cur = k;
                follow_view();
                slc_follows++;
            }
            return;
        }
    }
    u32 snd = SOUND(t);
    if (SOUND_VALUE(snd, SMP_SLICE_ID) >= 2)    /* SLCE a fixed slice: the notes pick nothing */
        return;
    for (u32 v = 0; v < 16; v++) {
        u16 w = CTL_FRAME[1u + v];
        if (VOICE_TRACK[v] != t) {
            pl_note[v] = w;
            continue;
        }
        if ((w >> 8) == (pl_note[v] >> 8))
            continue;
        pl_note[v] = w;
        int n = (int)((w + 128u) >> 8) - 24;    /* dnfw.sampler.program.slice_bounds: from C1 */
        int k = n % slc_ns;
        if (k < 0)
            k += slc_ns;
        if (k != slc_cur) {
            slc_cur = k;
            follow_view();
            slc_follows++;
        }
    }
}

void slc_poll(void)
{
    /* v0.42: a menu or dialog lets go when its page is gone or another track is active (as
     * leaving it with LEFT: CREATE RANDOM LOCKS keeps the locks it made); the editor saves
     * and closes on another track (as its YES / NO) */
    if (slc_state != S_OFF && ACTIVE_TRACK != slc_open_track) {
        if (slc_state == S_EDIT) {
            slice_preview(0);
            edit_close();
        } else {
            if (slc_state == S_WAIT && wait_go)
                smp_analyse_cancel();
            lk_kept = 0;
            slc_state = S_OFF;
        }
        slc_letgo++;
    } else if ((slc_state == S_ALLOC || slc_state == S_MENU || slc_state == S_GRID ||
                slc_state == S_REPLACE) && !page_up()) {
        lk_kept = 0;
        slc_state = S_OFF;
        slc_letgo++;
    }
    if (slc_state == S_EDIT)
        edit_poll();
    if (slc_state != S_WAIT) {
        wait_at = 0;
        return;
    }
    /* The read waits for the sampler's start-up (the drive lane, 2026-12-15: a SLICE menu opened in
     * the first seconds after power-on read address 0, slc_poll's frame; on t29 alone too, made
     * likely by the fast link's 2 s self-test): its 2 minutes counted from then. */
    extern int smp_booted;
    if (smp_booted != 2)
        return;
    if (!wait_at)
        wait_at = FRAMES | 1u;
    /* v0.33: 2 minutes and still waiting or reading: give up. v0.40: SIGNED. v0.33..v0.39
     * compared FRAMES - (FRAMES | 1) unsigned in the pass that set it: with FRAMES even that
     * is 0xFFFFFFFF, "2 minutes" at once, and CANNOT READ IT on about every other try of any
     * sample longer than one 64 KB chunk (CREATE SLICE GRID, TR.DET OFF: its grid already
     * made, no editor) -- the user's report, reproduced in the emulator (gate: slice) */
    if ((int)(FRAMES - wait_at) > 180000) {
        wait_failed();
        return;
    }
    if (!wait_go) {
        wait_try();
        return;
    }
    int st = smp_analysis(0);
    if (st == 0 || smp_analysis_slot() != slot) {   /* dropped (a project switch): again */
        wait_go = 0;
        return;
    }
    if (st == 2 || ((wait_for == S_EDIT || wait_made) && smp_background_edit(slot))) {
        if (wait_for == S_GRID && !wait_made)
            make_grid();                        /* TR.DET: at the hits the read found */
        edit_open();                            /* v0.26: on to the editor, as the DT2's */
    } else if (st < 0) {
        if (++wait_again < 3)
            wait_go = 0;                        /* the next pass starts it again */
        else
            wait_failed();
    }
}

static u32 step_of(void)                        /* a detent: a 128th of the view */
{
    /* v0.27: the same with FUNC held (owner: FUNC is held for FUNC + YES's preview between
     * every small move; v0.23..v0.26 moved a frame a detent with FUNC, which crawled) */
    u32 s = view_n() / 128u;
    return s ? s : 1u;
}

static void move(u32 *v, int d, u32 lo, u32 hi)
{
    u32 s = step_of() * (u32)(d < 0 ? -d : d);
    if (d < 0)
        *v = *v > lo + s ? *v - s : lo;
    else
        *v = *v + s < hi ? *v + s : hi;
}

static void edit_knob(int idx, int d)
{
    if (!slc_ns && idx != 6 && idx != 7)
        return;
    if (!d || idx == 2 || idx == 3 || idx > 8) return;
    smp_overlay_dirty = 1;
    u32 *s = &slc_sl[3 * slc_cur], *e = s + 1, *l = s + 2;
    /* v0.40, LINKED: the neighbour that touches this slice (the previous one's end at this
     * start, the next one's start at this end) moves with it; each keeps a frame at least */
    u32 *pe = slc_linked && slc_cur > 0 && s[-2] == *s ? s - 2 : 0;           /* previous end */
    u32 *ns = slc_linked && slc_cur + 1 < slc_ns && s[3] == *e ? s + 3 : 0;   /* next start */
    switch (idx) {
    case 1:                                                       /* A: LINKED / UNLINKED (v0.40) */
        slc_linked = d < 0;
        return;
    case 4:                                                       /* D LOOP */
        move(l, d, *s, *e - 1u);
        if (func)
            snap_zero(l, *s, *e - 1u);
        slc_focus_point = 2;
        break;
    case 5:                                                       /* E START */
        slc_focus_point = 0;
        move(s, d, pe ? s[-3] + 1u : 0u, *e - 1u);
        if (func)                               /* v0.62: FUNC: to the nearest zero crossing */
            snap_zero(s, pe ? s[-3] + 1u : 0u, *e - 1u);
        if (*l < *s) *l = *s;
        if (pe) {
            *pe = *s;
            if (s[-1] >= *pe) s[-1] = *pe - 1u;  /* its loop inside it */
        }
        break;
    case 6:                                                       /* F ZOOM; FUNC: the height */
        if (func) {
            extern u32 smp_held_hi;
            int g = vgain + d * ((smp_held_hi >> (6 + 8)) & 1u ? 10 : 1);   /* F pressed: ten a detent */
            vgain = g < 1 ? 1 : g > 100 ? 100 : g;
        }
        else {
            u32 old = view_n(), marker = slc_ns ? *s : view0;
            u32 anchor = marker >= view0 && marker - view0 <= old ? marker : view0 + old / 2u;
            zoom = zoom + d < 0 ? 0 : zoom + d > zmax() ? zmax() : zoom + d;
            u32 span = view_n();
            if (span != old) {
                u32 offset = slc_partition(span, slc_ratio(anchor - view0, old, 1024u), 1024u);
                view0 = anchor > offset ? anchor - offset : 0u;
                if (view0 > slc_nfr - span) view0 = slc_nfr - span;
            }
            map_until = FRAMES + 1500u;
        }
        return;
    case 7: {                                                     /* G POS */
        if (func && slc_ns) {                   /* v0.26, FUNC + G: the whole slice moves, */
            u32 len = *e - *s, lo = *l - *s;    /* its length kept (the DT2's) */
            u32 st3 = view_n() / 128u ? view_n() / 128u : 1u;   /* (not FUNC's fine step) */
            u32 a = st3 * (u32)(d < 0 ? -d : d);
            if (d < 0)
                *s = *s > a ? *s - a : 0u;
            else
                *s = *s + a + len <= slc_nfr ? *s + a : slc_nfr - len;
            *e = *s + len;
            *l = *s + lo;
            slc_focus_point = 0;
            follow_view();
            touched();
            return;
        }
        map_until = FRAMES + 1500u;
        u32 v = view_n(), m = slc_nfr > v ? slc_nfr - v : 0u, st2 = v / 16u ? v / 16u : 1u;
        u32 a = st2 * (u32)(d < 0 ? -d : d);
        view0 = d < 0 ? (view0 > a ? view0 - a : 0u) : (view0 + a < m ? view0 + a : m);
        return;
    }
    case 8:                                                       /* H END */
        slc_focus_point = 1;
        move(e, d, *s + 1u, ns ? ns[1] - 1u : slc_nfr);
        if (func)                               /* v0.62: FUNC: to the nearest zero crossing */
            snap_zero(e, *s + 1u, ns ? ns[1] - 1u : slc_nfr);
        if (*l >= *e) *l = *e - 1u;
        if (ns) {
            *ns = *e;
            if (ns[2] < *ns) ns[2] = *ns;       /* its loop inside it */
        }
        break;
    default: return;
    }
    view0 = slc_keep(view0, view_n(), slc_nfr, s[slc_focus_point]);   /* the point turned stays in view */
    touched();
}

/* v0.26: FUNC + YES plays the current slice while held (the recorder's preview, after the
 * engine's mix: rec.c's TRIM preview), as the DT2's slice editor previews it */
#define CMD_PREVIEW 9
extern u32 smp_command(u32 cmd, u32 src, u32 chan, u32 thres, u32 dest_frames);
/* (pv_on, pv_at, pv_loop: with the editor's state, above) */

static void slice_preview(int on)
{
    if (on && slc_ns && slot >= 0) {
        u32 *sl = &slc_sl[3 * slc_cur];
        int mode = SOUND_VALUE(SOUND(slc_open_track), SMP_PLAY_ID) / 32;
        pv_loop = mode == 1 || mode == 2;
        smp_command(CMD_PREVIEW, (u32)slot, sl[0], sl[1], (u32)pv_loop);   /* v0.30: and its mode */
        pv_on = 1;
        pv_at = FRAMES;
    } else if (pv_on) {
        smp_command(CMD_PREVIEW, (u32)(slot < 0 ? 0 : slot), 0, 0, 0);
        pv_on = 0;
    }
}

static void pick_step(u32 code)                 /* LEFT / RIGHT: the slice before, the one after */
{
    if (code == K_LEFT && slc_cur > 0) {
        slc_cur--;
        follow_view();
    } else if (code == K_RIGHT && slc_cur + 1 < slc_ns) {
        slc_cur++;
        follow_view();
    }
}

static void edit_key(u32 code, int chord)
{
    int fn = chord || func;
    smp_overlay_dirty = 1;
    if (code == K_RIGHT && fn) {
        if (!slc_nfr || slc_ns == SLMAX)
            return;
        u32 start = 0, end = slc_nfr;
        if (slc_ns) {
            u32 *current = slc_sl + 3 * slc_cur;
            u32 limit = slc_cur + 1 < slc_ns ? current[3] : slc_nfr;
            u32 length = current[1] - current[0];
            if (!length)
                return;
            if (current[1] < limit) {
                /* Fill free audio on the right with up to one current slice's length. */
                start = current[1];
                end = limit - start < length ? limit : start + length;
            } else {
                /* Touching intervals: split the selected audio and select its right half. */
                if (length < 2)
                    return;
                end = current[1];
                start = current[0] + length / 2u;
                current[1] = start;
                if (current[2] >= start)
                    current[2] = current[0];
            }
            /* FREE endpoints may overlap. Keep starts chronological even
             * when the midpoint lies beyond one or more neighbouring starts. */
            slc_cur++;
            while (slc_cur < slc_ns && slc_sl[3 * slc_cur] < start)
                slc_cur++;
            for (int i = slc_ns; i > slc_cur; i--)
                for (int w = 0; w < 3; w++)
                    slc_sl[3*i + w] = slc_sl[3*(i-1) + w];
        }
        u32 *added = slc_sl + 3 * slc_cur;
        added[0] = added[2] = start;
        added[1] = end;
        slc_ns++;
        touched();
        follow_view();
    } else if (code == K_LEFT && fn) {
        if (!slc_ns)
            return;
        /* The selected slice disappears; its left neighbour becomes current.
         * Other start, end and loop positions stay put, including across gaps. */
        for (int i = slc_cur + 1; i < slc_ns; i++)
            for (int w = 0; w < 3; w++)
                slc_sl[3*(i-1) + w] = slc_sl[3*i + w];
        slc_ns--;
        if (slc_cur > 0)
            slc_cur--;
        if (slc_ns)
            follow_view();
        touched();
    } else if (code == K_LEFT || code == K_RIGHT) {
        pick_step(code);
        erpt_code = code;                       /* v0.631: held, it goes on (edit_poll) */
        erpt_next = FRAMES + ERPT_WAIT;
    } else if (code == K_YES && fn) {
        slice_preview(1);
    } else if (code == K_YES || code == K_NO) {
        slice_preview(0);
        edit_close();
    }
}

/* the UI queue (rec.c's smp_ui_pop asks here first): -> 1 if the item was ours */
int slc_pop(u8 *it)
{
    u32 code = (u32)it[4] << 24 | (u32)it[5] << 16 | (u32)it[6] << 8 | it[7];
    u32 flags = (u32)it[8] << 24 | (u32)it[9] << 16 | (u32)it[10] << 8 | it[11];
    int press = it[0] == IT_KEY && (flags & F_PRESS) && !(flags & F_RELEASE);
    extern int smp_func_held;                   /* v0.25: rec.c keeps FUNC for all (the key */
    func = smp_func_held;                       /* items' bit 1 is not FUNC: see there) */
    if (it[0] == IT_KEY && code == K_FUNC)
        return 0;                               /* FUNC goes on to stock */
    if (slc_state == S_OFF) {
        extern int smp_lst_open, smp_fb_open;   /* v0.26: YES with the sample list or the */
        if (smp_lst_open || smp_fb_open)        /* browser up is theirs (keep the sample), */
            return 0;                           /* not the slice menus' */
        /* v0.29: FUNC + a key may put up a stock question over the page (FUNC + SETTINGS:
         * "SAVE ALL PATTERNS AND PROJ SETTINGS? Y/N", owner's photo): its YES or NO is the
         * question's, not the slice menus' */
        /* v0.33: only FUNC + a page or menu key (1..8: TRIG..MOD, PRESET, SETTINGS) can put up
         * such a question; v0.29..v0.32 took any FUNC combo (FUNC + an arrow, a [TRIG], ...),
         * and the next YES on a SLICE track was swallowed (the owner: YES did nothing) */
        if (press && func && code >= 1 && code <= 8)
            slc_stock_asked = 1;
        if (press && (code == K_YES || code == K_NO) && slc_stock_asked && !func) {
            slc_stock_asked = 0;
            return 0;
        }
        /* v0.30: YES with a [TRIG] held (TRIG + YES: stock's sound preview) is stock's. v0.33:
         * the [TRIG] keys only (25..40), not any key: MACHINE SEL (FUNC + SRC) takes its
         * keys' releases itself, so SRC stayed "held" and every later YES was stock's until
         * SRC was pressed again (the owner's dead SLICE and GRID menus; held_lo 0x404 in the
         * emulator after it) */
        extern int smp_trig_held(void);
        if (press && code == K_YES && smp_trig_held())
            return 0;
        /* YES on a SLICE track's page opens the menu */
        if (!page_up())
            slc_page_seen = 0;                  /* v0.42: another page or track is up */
        if (press && code == K_YES && slc_page_seen == 2 && !func) {   /* v0.25: GRID's ALLOCATE SLICE */
            menu_sel = 0;
            lk_kept = 0;
            slc_open_track = ACTIVE_TRACK;
            slc_state = S_ALLOC;
            return 1;
        }
        if (press && code == K_YES && slc_page_seen == 1 && !func) {
            slc_open_track = ACTIVE_TRACK;
            int k = track_slot();
            if (k == -2)
                return 0;
            slot = k;
            if (k < 0 || !smp_slot_frames(k, 0)) {
                note("NO SAMPLE ON SAMP");
                return 1;
            }
            if (!smp_area_ok()) {
                note("SLICE AREA IN USE");
                return 1;
            }
            menu_sel = 0;
            slc_state = S_MENU;
            return 1;
        }
        if (press && ((code >= 1 && code <= 8) || code == 16 || code == 23 || code == 24 || code == 50))
            slc_page_seen = 0;                  /* off the page: smp_page.c says when it is back */
        return 0;
    }
    if (slc_state == S_WAIT) {                  /* nothing while it reads, but NO leaves (v0.33: */
        /* Reading a long sample can span many pattern cycles. Pass both edges
         * of transport, PAGE and note keys to the same stock handlers as EDIT. */
        if (it[0] == IT_KEY && ((code >= K_REC && code <= K_PAGE) ||
                                (code >= K_TRIG_FIRST && code <= K_TRIG_LAST)))
            return 0;
        if (press && code == K_NO) {            /* a read that never ends must not hold every key) */
            if (wait_go)                        /* v0.40: (only ours: not TRIM's while waiting) */
                smp_analyse_cancel();
            slc_state = S_OFF;
            return 1;
        }
        return it[0] == IT_KEY || it[0] == IT_KNOB;
    }
    if (it[0] == IT_KNOB) {
        if (smp_modal_views(0))                 /* the covered dialog keeps its values */
            return 0;
        int d = (signed char)it[8];
        if (code < 1 || code > 9)
            return 0;
        if (slc_state == S_GRID) {
            if (code == 5 && func) {            /* v0.62 (Wolljamin): FUNC + E jumps */
                static const signed char stop[6] = {2, 4, 8, 16, 32, 64};   /* a detent a jump */
                int n = slc_grid_n, k;
                for (; d > 0; d--) {
                    for (k = 0; k < 5 && stop[k] <= n; k++)
                        ;
                    n = n >= 64 ? 64 : stop[k];
                }
                for (; d < 0; d++) {
                    for (k = 5; k > 0 && stop[k] >= n; k--)
                        ;
                    n = n <= 2 ? 2 : stop[k];
                }
                slc_grid_n = n;
                slc_grid_jumps++;
            } else if (code == 5)
                slc_grid_n = slc_grid_n + d < 2 ? 2 : slc_grid_n + d > 64 ? 64 : slc_grid_n + d;
            else if (code == 8)
                grid_tr = d > 0;
            if (code == 5 || code == 8)
                smp_overlay_dirty = 1;
        } else if (slc_state == S_EDIT) {
            edit_knob((int)code, d);
        }
        return 1;
    }
    if (it[0] != IT_KEY)
        return 0;
    int ours = code == K_YES || code == K_NO || (code >= K_UP && code <= K_RIGHT) || (code >= 41 && code <= 48);
    if (!ours)
        return 0;
    if (!press) {
        if (code == K_YES && pv_on)             /* v0.26: the preview while held */
            slice_preview(0);
        return 1;
    }
    /* Redraw both the SRC page and its window on the next stock display tick. */
    if (slc_state == S_MENU || slc_state == S_ALLOC)
        smp_overlay_dirty = 1;
    int chord = func;
    if (slc_state == S_ALLOC) {
        if (code == K_UP || code == K_DOWN)
            menu_sel ^= 1;
        else if (code == K_NO) {                /* v0.60 (impbox): NO exits, the locks kept, as the
                                                 * DT2's manual says ("Press [NO] to exit the menu");
                                                 * it put the old ones back, so RANDOM seemed to do nothing */
            lk_kept = 0;
            slc_state = S_OFF;
        } else if (code == K_YES) {
            int n = alloc_locks(menu_sel);
            if (!n)
                note("NO TRIGS TO LOCK");
            if (menu_sel == 0 || !n) {               /* LINEAR: done; RANDOM: again on YES */
                lk_kept = 0;
                slc_state = S_OFF;
            }
        } else if (code == K_LEFT) {                 /* kept, closed */
            lk_kept = 0;
            slc_state = S_OFF;
        }
    } else if (slc_state == S_MENU) {
        if (code == K_UP)
            menu_sel = (menu_sel + MENU_N - 1) % MENU_N;
        else if (code == K_DOWN)
            menu_sel = (menu_sel + 1) % MENU_N;
        else if (code == K_NO)
            slc_state = S_OFF;
        else if (code == K_YES && menu_sel == 0)
            start_analysis(S_EDIT);
        else if (code == K_YES && menu_sel == 1)
            slc_state = S_GRID;
        else if (code == K_YES && menu_sel == 4) {   /* v0.29: CLEAR SLICE GRID: none, it plays whole */
            note(smp_slices_set(slot, 0, 0) == 0 ? "SLICES CLEARED" : "NOTHING TO CLEAR");
            slc_state = S_OFF;
        } else if (code == K_YES) {                  /* v0.25: CREATE LINEAR / RANDOM LOCKS */
            lk_kept = 0;
            if (!alloc_locks(menu_sel == 3))
                note("NO TRIGS TO LOCK");
            lk_kept = 0;
            slc_state = S_OFF;
        }
    } else if (slc_state == S_GRID) {
        if (code == K_UP || code == K_DOWN) {
            if (code == K_UP && slc_grid_n < 64) slc_grid_n++;
            if (code == K_DOWN && slc_grid_n > 2) slc_grid_n--;
            smp_overlay_dirty = 1;
        } else if (code == K_NO)
            slc_state = S_OFF;
        else if (code == K_YES) {
            /* The directory knows the count even when its PCM is still on disk. */
            int existing = 0;
            smp_slices(slot, &existing);
            if (existing) {
                slc_state = S_REPLACE;
                smp_overlay_dirty = 1;
            } else
                start_analysis(S_GRID);
        }
    } else if (slc_state == S_REPLACE) {
        if (code == K_NO)
            slc_state = S_OFF;
        else if (code == K_YES)
            start_analysis(S_GRID);
    } else if (slc_state == S_EDIT) {
        edit_key(code, chord);
    }
    return 1;
}

/* v0.23, the DT2's SLICES trig mode: in KEYBOARD mode, on a SLICE track whose SLCE is NOTE,
 * trig key K plays slice K + 1 (the note C1 + K, which SLCE's NOTE mode turns into slice K:
 * dnfw.sampler.program.slice_bounds), as one note. Everything else stock's: the call the
 * KeyboardView makes for a key's notes (0x40058be8, coldfire.py's KEYNOTES_SITE) comes here.
 * VEC is the stock vector (begin, end, capacity) of 32-bit notes; -> nonzero: notes given. */
/* v0.25: GRID too (its SLICE at NOTE), and more than 16 slices: KEYBOARD's octave (stock's,
 * [KEYBOARD] + [UP]/[DOWN], or [UP]/[DOWN] with U/D KEY MODE at KB OCT) moves the keys on
 * by 16 slices an octave, as the DT2's octave moves its notes on. The octave is read from
 * the note stock gives [TRIG 9] (the octave's lowest; KB_C0 at the middle octave). */
#define GRID_TYPE 12                            /* dnfw.sampler.machines.TYPE_OF["GRID"] */
#define KB_C0 60u
#define KB_FIRST 8u                              /* [TRIG 9]: the keyboard's first key (0.648-t17) */
u32 slc_kb_c __attribute__((section(".data"))) = 0;

/* 0.648-t17: the active track's slices when its keyboard picks them (a SLICE or GRID track whose SLCE is NOTE: GRID's
 * count, SLICE's sample's own, as the DSP has them: the pool entry's count, slice_table), else 0. Reads no +Drive. */
static int key_slices(void)
{
    u32 t = ACTIVE_TRACK;
    if (!KIT || t > 15)
        return 0;
    volatile u8 *s = (volatile u8 *)SOUND(t);
    int ty = (signed char)s[0xDE];
    if ((ty != SLICE_TYPE && ty != GRID_TYPE) || smp_slice_number(SOUND_VALUE(SOUND(t), SMP_SLICE_ID)) != 0)
        return 0;
    if (ty == GRID_TYPE) {
        int gi = SOUND_VALUE(SOUND(t), SMP_GRID_ID) / 24;
        return smp_grids[gi > 4 ? 4 : gi];
    }
    int k = SOUND_VALUE(SOUND(t), SMP_SAMP_ID) - 1;   /* SAMP 0 is OFF */
    int n = 0;
    if (k >= 0)
        smp_slices(k, &n);
    return n;
}

u32 slc_keynotes(u32 kbd, u32 *vec, u32 k)
{
    /* v0.48 (impbox; the owner: "keep the dt2 stock behavior for slices"): every key plays
     * its own note, as the DT2's KEYBOARD does with SLICE at NOTE ("slices play from C1 and
     * upwards, wrapping around after the last slice", its manual 8.5.2): the same slice as a
     * trig with that note (v0.26..v0.47 ranked the lit keys' notes instead, which put the
     * keyboard's C one slice off a C trig's, and on the last slice). The DSP turns the note
     * into its slice. Kept as the site's target (coldfire.py KEYNOTES_SITE): stock's call */
    /* 0.648-t17 (the owner chose this, 2026-12-11: a 5th slice took over the keyboard's C): on a SLICE or GRID
     * track at NOTE, each of stock's notes for the key becomes the note slice_keys.h gives, so the keyboard's
     * first key ([TRIG 9], its C) plays slice 1 and each semitone up the next, whatever the count. Stock's notes
     * for [TRIG 9] come from stock's own call, into an EMPTY vector stock grows on the heap and we free with its
     * operator delete (v0.38: never a vector of ours that stock could reallocate). The DSP and the notes the
     * sequencer holds are unchanged; every other track, SLCE and key: stock's notes as they are */
    slc_kb_c = k;
    u32 got = KEYNOTES(kbd, vec, k);
    if (!got || !vec || !vec[0] || vec[1] <= vec[0])
        return got;
    int n = key_slices();
    if (n < 1)
        return got;
    int first;
    if (k == KB_FIRST) {
        first = (int)*(u32 *)vec[0];
    } else {
        u32 tv[3] = {0, 0, 0};
        u32 g9 = KEYNOTES(kbd, tv, KB_FIRST);
        first = g9 && tv[0] && tv[1] > tv[0] ? (int)*(u32 *)tv[0] : -1;
        VEC_FREE(tv[0]);
    }
    if (first < 0)
        return got;
    for (u32 a = vec[0]; a + 4u <= vec[1]; a += 4u)
        *(u32 *)a = (u32)slc_key_note((int)*(u32 *)a, first, n);
    return got;
}

/* TRIAL (v0.633 port, not final): the handoff's link.c calls these; their real bodies come with
 * the slice editor's port (docs: dn2mod-v0633-plan.md 1a) */
void slc_sample_replaced(int k)
{
    if (k >= 0 && k != (wv_trim ? wv_trim_slot : slot)) return;   /* ep/rec: or TRIM's */
    forget_pages();
    slc_mid_data = 0;
    mid_pending.count = 0;
    fv_slot = 0xffffffffu; fv_n = 0;
}
void slc_pool_quiesce(void) { slc_sample_replaced(-1); }
