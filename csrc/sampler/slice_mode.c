/* 0.648-t27: TRIG MODE SLICES, as the Digitakt II's (owner's request, 2026-12-13).
 *
 * Stock Digitone II OS 1.11 already carries a fifth trig mode, 1024, that no menu offers: its
 * key, PAGE and LED paths exist and do nothing useful. On a SLICE or GRID track this file makes
 * it the Digitakt II's SLICES mode:
 *
 *   TRIG MODE (FUNC + UP)  SLICES is a fifth entry, offered only while the active track is a
 *                          SLICE or GRID machine. On any other track the mode reads as TRACKS.
 *   [TRIG 1..16]           slice (page x 16 + k) at the track's own note; keys past the last
 *                          slice play nothing.
 *   [PAGE]                 the next 16 slices, back to the first after the last page.
 *   LIVE RECORDING         each key's trig carries an explicit SLCE lock; on overdub the lock of
 *                          the step stock's recorder chose is replaced. Other locks stay.
 *   lights                 the keys that hold a slice: blue (palette 49); PAGE: 33 the shown page,
 *                          10 other pages with slices, 2 the rest. The first write wins (stock's
 *                          own LED rule), so stock's running light and recording marks stay on top.
 *
 * How a key reaches the sound: stock's key path plays the track's note as a KEYBOARD note (the
 * slice argument is set to -1, as every other caller passes). slm_play queues {track, slice,
 * FRAMES}; the voice start in the audio ISR (0x40026c3e, after stock's own lock applier) takes
 * the oldest fresh entry of its track and locks that voice's SLCE exactly as a sequencer p-lock
 * does (the locked bit, the target and the smoother: 0x400db092's own writes). A note that
 * carries the sequencer's locks never takes an entry, so playing over recorded slice trigs keeps
 * theirs. The recorder (0x40045188, at its common step call 0x40045394) takes the oldest fresh
 * entry of its track and stores it with stock's own step-lock call.
 *
 * Each function runs only from its key, PAGE, menu, LED or voice site. Of the UI loop only the
 * LED pass calls in, and only while SLICES is the mode on a slice track (24 LED writes and a
 * slice count from RAM); the voice hook returns at once unless an entry is queued. No +Drive read.
 */
#include "wr_gen.h"
#include "slice_select.h"

typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

#define FRAMES (*(volatile u32 *)0x4058E8D4u)               /* audio frames, 1,500 a second */
#define KIT (*(volatile u32 *)0x800052A0u)
#define ACTIVE_TRACK (*(volatile u8 *)0x42431A6Cu)
#define SOUND(t) (KIT + 52u + 1163u * (u32)(t))
#define RECORD(id) ((const int *)(0x401F7F94u + 60u * (id)))
#define SOUND_VALUE(snd, id) ((int)(*(volatile u16 *)((snd) + 20u + 2u * (u32)RECORD(id)[1]) >> 8) - (RECORD(id)[2] >> 8))
#define SLICE_TYPE 13                                       /* dnfw.sampler.machines.TYPE_OF */
#define GRID_TYPE 12
#define SLM_MODE 1024u                                      /* stock's own fifth trig mode */
#define SLM_MAX 64

#define SETTINGS ((u32 (*)(u32))0x4003E40Eu)                /* owner -> its sequencer settings */
#define PAGE_GET ((int (*)(u32))0x400490E6u)                /* the trig keys' page, 0..7 */
#define PAGE_SET ((void (*)(u32, int))0x40049116u)
#define MEMCOPY ((u32 (*)(void *, const void *, u32))0x40134490u)   /* returns DST, in d0 */
#define LED_SET ((void (*)(u32, u32, u32, u32))0x4002C318u) /* (leds, id, mode, colour): the first write wins */
#define TRIG_LED ((u32 (*)(int))0x4002C42Eu)
#define PAGE_LED ((u32 (*)(int))0x4002C45Eu)
#define RECORDER (*(volatile u32 *)0x446478C8u)
#define LIVE_ON ((u32 (*)(u32))0x40055DECu)                 /* live recording on (low byte) */
#define STEP_LOCK ((u32 (*)(u32, u32, u32, u32))0x4004F8FEu) /* (ptrack, step, slot, value << 8): LOCK_SET's own */
#define VOICE_VALUE ((void (*)(u32, u32, u32))0x400DB072u)  /* (index, value, values): target and smoother */
#define VOICE_VALUES 0x80003AF0u
#define VOICE_LOCKED 0x4664B26Cu                            /* 16 bytes a voice: a bit a locked slot */
#define VOICE_TRACK(v) (*(volatile u32 *)(0x80005308u + 4u * (v)))
#define NOTE_LOCKS 84u                                      /* the note's sequencer locks (0x40026c24) */

extern const u8 *smp_slices(int k, int *n);

/* The queue: parallel arrays (an 8-byte stride would index with a scale of 8, a 68020 mode the
 * ColdFire lacks). Entry k: FRAMES when its key was pressed, its track, SLCE's raw value
 * (slice_select.h), and whether a voice and the recorder have yet to take it. */
#define SLM_Q 8
#define SLM_FRESH 300u                                      /* 0.2 s */
/* all volatile: the key's writes stay in order against the audio ISR that reads them */
volatile u32 slm_q_at[SLM_Q] __attribute__((section(".data"), aligned(4))) = {0};
volatile u8 slm_q_track[SLM_Q] __attribute__((section(".data"))) = {0};
volatile u8 slm_q_raw[SLM_Q] __attribute__((section(".data"))) = {0};
volatile u8 slm_q_voice[SLM_Q] __attribute__((section(".data"))) = {0};
volatile u8 slm_q_rec[SLM_Q] __attribute__((section(".data"))) = {0};
u8 slm_live __attribute__((section(".data"))) = 0;          /* the voice hook calls in only while set */
u8 slm_recq __attribute__((section(".data"))) = 0;          /* the recorder hook likewise */
u32 slm_menu_n __attribute__((section(".data"))) = 4;       /* TRIG MODE's entries this time */
u32 slm_plays __attribute__((section(".data"))) = 0;        /* counters, for the gate */
u32 slm_voiced __attribute__((section(".data"))) = 0;
u32 slm_recorded __attribute__((section(".data"))) = 0;
u32 slm_last_voice __attribute__((section(".data"))) = 0;   /* voice << 16 | raw of the last lock */
u32 slm_last_rec __attribute__((section(".data"))) = 0;     /* step << 16 | track << 8 | raw */
static u32 cur_note __attribute__((section(".data"))) = 0;  /* the note whose first voice took an entry */
static u32 cur_at __attribute__((section(".data"))) = 0;
static u32 cur_raw __attribute__((section(".data"))) = 0;

static int slice_track(u32 t)
{
    if (!KIT || t > 15)
        return 0;
    int ty = (signed char)*(volatile u8 *)(SOUND(t) + 0xDEu);
    return ty == SLICE_TYPE || ty == GRID_TYPE ? ty : 0;
}

/* the slices track T's keys play: GRID's count; SLICE's sample's own, as the DSP has them */
int slm_count(u32 t)
{
    int ty = slice_track(t);
    if (ty == GRID_TYPE) {
        int gi = SOUND_VALUE(SOUND(t), SMP_GRID_ID) / 24;
        return smp_grids[gi > 4 ? 4 : gi < 0 ? 0 : gi];
    }
    if (ty != SLICE_TYPE)
        return 0;
    int k = SOUND_VALUE(SOUND(t), SMP_SAMP_ID) - 1;         /* SAMP 0 is OFF */
    int n = 0;
    if (k >= 0)
        smp_slices(k, &n);
    return n < 0 ? 0 : n > SLM_MAX ? SLM_MAX : n;
}

static int shown_page(u32 settings, int n)                  /* a page past the slices shows the first */
{
    int p = PAGE_GET(settings);
    return p >= 0 && p * 16 < n ? p : 0;
}

/* the trig mode getter (0x4004908a), only when the stored mode is 1024 */
u32 slm_mode(void)
{
    return slice_track(ACTIVE_TRACK) ? SLM_MODE : 0u;
}

/* TRIG MODE's list (0x40073a00): stock's four, then SLICES on a SLICE or GRID track. Returns
 * what stock's copy returns, in d0 as it does. */
u32 slm_menu_copy(u32 *dst, const u32 *src, u32 n)
{
    u32 r = MEMCOPY(dst, src, n);
    slm_menu_n = 4;
    if (dst && slice_track(ACTIVE_TRACK)) {
        dst[4] = SLM_MODE;
        slm_menu_n = 5;
    }
    return r;
}

/* a trig key (0x400583cc): -> its slice, 1..n, or 0 (nothing plays) */
u32 slm_key(u32 key, u32 owner, u32 t)
{
    int n = slm_count(t);
    if (n < 1 || key > 15)
        return 0;
    int s = shown_page(SETTINGS(owner), n) * 16 + (int)key + 1;
    return s <= n ? (u32)s : 0u;
}

/* the note's play (0x40057ea0) with our slice: queue it for the voice and the recorder */
void slm_play(u32 t, int slice)
{
    slm_plays++;
    if (t > 15 || slice < 1 || slice > slm_count(t))
        return;
    u32 now = FRAMES, age = 0;
    int pick = 0;
    for (int k = 0; k < SLM_Q; k++) {                       /* a free entry, else the oldest */
        if (!slm_q_voice[k] && !slm_q_rec[k]) {
            pick = k;
            break;
        }
        if (now - slm_q_at[k] >= age) {
            age = now - slm_q_at[k];
            pick = k;
        }
    }
    slm_q_voice[pick] = 0;                                  /* first: the ISR skips it meanwhile */
    slm_q_rec[pick] = 0;
    slm_q_track[pick] = (u8)t;
    slm_q_raw[pick] = (u8)smp_slice_raw(slice);
    slm_q_at[pick] = now;
    u32 rec = RECORDER;
    if (rec && (LIVE_ON(rec) & 0xFFu)) {
        slm_q_rec[pick] = 1;
        slm_recq = 1;
    }
    slm_q_voice[pick] = 1;                                  /* last: the ISR sees a whole entry */
    slm_live = 1;
}

/* the oldest fresh entry of track T a voice (REC 0) or the recorder (REC 1) has yet to take; -1 */
static int oldest(u32 t, int rec, u32 now)
{
    int best = -1;
    for (int k = 0; k < SLM_Q; k++) {
        if (!(rec ? slm_q_rec[k] : slm_q_voice[k]) || slm_q_track[k] != t || now - slm_q_at[k] > SLM_FRESH)
            continue;
        if (best < 0 || now - slm_q_at[k] > now - slm_q_at[best])
            best = k;
    }
    return best;
}

/* a voice starts (the audio ISR, 0x40026c3e): V the voice, NOTE stock's note record */
void slm_voice(u32 v, u32 note)
{
    u32 now = FRAMES;
    int raw = -1;
    if (note && note == cur_note && now == cur_at) {
        raw = (int)cur_raw;                                 /* the same note's next voice (unison) */
    } else {
        cur_note = 0;
        u32 t = v < 32 ? VOICE_TRACK(v) : 99u;
        if (t < 16 && note && !*(volatile u32 *)(note + NOTE_LOCKS)) {
            int e = oldest(t, 0, now);
            if (e >= 0) {
                slm_q_voice[e] = 0;
                raw = slm_q_raw[e];
                cur_note = note;
                cur_at = now;
                cur_raw = (u32)raw;
            }
        }
    }
    if (raw >= 0 && v < 32) {
        u32 slot = (u32)RECORD(SMP_SLICE_ID)[1];
        volatile u32 *bits = (volatile u32 *)(VOICE_LOCKED + 16u * v);
        bits[slot >> 5] |= 1u << (slot & 31u);
        VOICE_VALUE(101u * v + 17u + slot, (u32)raw << 8, VOICE_VALUES);
        slm_voiced++;
        slm_last_voice = v << 16 | (u32)raw;
    }
    u8 live = cur_note != 0;
    for (int k = 0; k < SLM_Q; k++) {
        if (!slm_q_voice[k])
            continue;
        if (now - slm_q_at[k] > SLM_FRESH)
            slm_q_voice[k] = 0;
        else
            live = 1;
    }
    slm_live = live;
}

/* the live recorder stored a note on STEP of PTRACK (0x40045394): its slice, as a lock */
void slm_rec(u32 ptrack, u32 step, u32 t)
{
    u32 now = FRAMES;
    int e = oldest(t, 1, now);
    if (e >= 0) {
        u32 raw = slm_q_raw[e];
        slm_q_rec[e] = 0;
        STEP_LOCK(ptrack, step, (u32)RECORD(SMP_SLICE_ID)[1], raw << 8);
        slm_recorded++;
        slm_last_rec = step << 16 | t << 8 | raw;
    }
    u8 left = 0;
    for (int k = 0; k < SLM_Q; k++) {
        if (!slm_q_rec[k])
            continue;
        if (now - slm_q_at[k] > SLM_FRESH)
            slm_q_rec[k] = 0;
        else
            left = 1;
    }
    slm_recq = left;
}

/* [PAGE] (0x40058a86): the next 16 slices, wrapping */
void slm_page(u32 owner)
{
    int n = slm_count(ACTIVE_TRACK);
    u32 s = SETTINGS(owner);
    int pages = (n + 15) / 16;
    int p = shown_page(s, n) + 1;
    PAGE_SET(s, p < pages ? p : 0);
}

/* the trig and PAGE lights (0x400590cc), after stock's running light and recording marks */
void slm_leds(u32 leds, u32 t, u32 owner)
{
    int n = slm_count(t);
    int p = shown_page(SETTINGS(owner), n);
    for (int k = 0; k < 16; k++) {
        int lit = p * 16 + k + 1 <= n;
        LED_SET(leds, TRIG_LED(k), lit ? 2u : 1u, lit ? 49u : 1u);
    }
    for (int k = 0; k < 8; k++)
        LED_SET(leds, PAGE_LED(k), 2u, n > 0 && k == p ? 33u : k * 16 < n ? 10u : 2u);
}
