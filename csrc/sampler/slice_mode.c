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
 * T28: the key's own slice travels through stock's note argument, not a pending track
 * queue. OS 1.11 passes the full word to the voice (note+100) and its signed low byte
 * to the live recorder (argument 10). A sequenced note, even with no locks, has no key
 * tag. Every unison voice can read the same immutable value. Nothing expires, and a
 * key that starts no voice leaves no pending state. No work added to the UI loop.
 */
#include "wr_gen.h"
#include "slice_select.h"

typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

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
#define STEP_LOCK ((u32 (*)(u32, u32, u32, u32))0x4004F8FEu) /* (ptrack, step, slot, value << 8): LOCK_SET's own */
#define VOICE_VALUE ((void (*)(u32, u32, u32))0x400DB072u)  /* (index, value, values): target and smoother */
#define VOICE_VALUES 0x80003AF0u
#define VOICE_LOCKED 0x4664B26Cu                            /* 16 bytes a voice: a bit a locked slot */
#define VOICE_TRACK(v) (*(volatile u32 *)(0x80005308u + 4u * (v)))
#define NOTE_EVENT 4u
#define NOTE_TRACK 16u
#define NOTE_SOURCE 20u
#define NOTE_LOCKS 84u
#define NOTE_SLICE 100u
#define KEY_SLICE 0xD34C0000u       /* private upper half, then track and stock slice byte */

extern const u8 *smp_slices(int k, int *n);

u32 slm_menu_n __attribute__((section(".data"))) = 4;       /* TRIG MODE's entries this time */
u32 slm_plays __attribute__((section(".data"))) = 0;        /* counters, for the gate */
u32 slm_voiced __attribute__((section(".data"))) = 0;
u32 slm_recorded __attribute__((section(".data"))) = 0;
u32 slm_last_voice __attribute__((section(".data"))) = 0;   /* voice << 16 | raw of the last lock */
u32 slm_last_rec __attribute__((section(".data"))) = 0;     /* step << 16 | track << 8 | raw */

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

/* Only SLICES passes a positive last argument. Keep the stock low byte (1..64).
 * Ordinary keyboard notes keep -1. Nothing is written to a sound or a pattern here. */
u32 slm_play(u32 t, int slice)
{
    if (slice < 1 || slice > slm_count(t))
        return 0xFFFFFFFFu;
    slm_plays++;
    return KEY_SLICE | (t << 8) | (u32)slice;
}

/* 0x40026c3e, immediately after the stock lock applier. A sequencer note is source
 * 1, a live key is source 2. Reject mismatched tracks and pre-existing locks too.
 * The hook does not consume the tag or cache a pointer across voice allocations. */
void slm_voice(u32 v, u32 note)
{
    if (!note || v >= 32)
        return;
    u32 tag = *(const u32 *)(note + NOTE_SLICE);
    u32 slice = tag & 255u;
    u32 t = *(const u32 *)(note + NOTE_TRACK);
    if (t > 15 || (tag & 0xFFFFFF00u) != (KEY_SLICE | (t << 8)) || !slice || slice > SLM_MAX
        || *(const u32 *)(note + NOTE_SOURCE) != 2 || *(const u32 *)(note + NOTE_EVENT) != 1
        || *(const u32 *)(note + NOTE_LOCKS) || VOICE_TRACK(v) != t || !slice_track(t))
        return;
    u32 raw = (u32)smp_slice_raw((int)slice);
    u32 slot = (u32)RECORD(SMP_SLICE_ID)[1];
    volatile u32 *bits = (volatile u32 *)(VOICE_LOCKED + 16u * v);
    bits[slot >> 5] |= 1u << (slot & 31u);
    VOICE_VALUE(101u * v + 17u + slot, raw << 8, VOICE_VALUES);
    slm_voiced++;
    slm_last_voice = v << 16 | raw;
}

/* 0x40045394: use the exact recorded event and step. Stock forwards byte 21 of
 * this event as the signed tenth argument. -1 is an ordinary key, never a lock. */
void slm_rec(u32 ptrack, u32 step, u32 t, int slice)
{
    if (slice < 1 || slice > SLM_MAX || !slice_track(t))
        return;
    u32 raw = (u32)smp_slice_raw(slice);
    STEP_LOCK(ptrack, step, (u32)RECORD(SMP_SLICE_ID)[1], raw << 8);
    slm_recorded++;
    slm_last_rec = step << 16 | t << 8 | raw;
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
