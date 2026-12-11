#ifndef SMP_SLICE_KEYS_H
#define SMP_SLICE_KEYS_H

/* 0.648-t17 (the owner, 2026-12-11, a user's report: "To preview slices across trigs, i assign SLCE to Note, then
 * turn on keyboard. If i have 4 slices, they map chrmatically starting C, C#, D, D2 / when I add the 5th slice, it
 * takes over C, and slice 1 is now C#"; the owner chose to change the keyboard only): on a SLICE or GRID track whose
 * SLCE is NOTE, the DSP plays slice (note - C1) mod the slices (dnfw.sampler.program.slice_bounds, the DT2's rule),
 * and since v0.48 the keyboard sent stock's notes into it, so slice 1 landed on the keyboard's C only when the count
 * divided the distance from C1 (4 slices did, 5 did not). Now the keyboard's first key ([TRIG 9], C on the
 * chromatic keyboard) plays slice 1 and each semitone up the next, wrapping after the last, whatever the count. Up
 * to 13 slices (all of them on the 13 keys C to C) that holds at every octave; with more, the first key at the
 * middle octave plays slice 1 and each octave up or down moves on 12 slices, so all 64 can be reached. The key
 * sends the note nearest its own that the DSP's rule turns into that slice: the DSP, and notes the sequencer
 * holds, are unchanged, and a key played into the sequencer replays its slice. Pure integer code, no table: the
 * ColdFire mod (slice.c's slc_keynotes) and test/test_slice_keys.py compile this same file. */

#define SLC_KEYS_C1 24      /* dnfw.sampler.machines.SLICE_NOTE_BASE: the DSP plays slice (note - 24) mod n */
#define SLC_KEYS_MID 60     /* the first key's note at the keyboard's middle octave (slice.c's KB_C0) */
#define SLC_KEYS_ALL 13     /* a chromatic keyboard's keys, C to C: up to this many slices, every octave alike */
#define SLC_KEYS_MAX 64     /* SLICE's and GRID's most slices */

static inline int slc_keys_mod(int x, int n)    /* x mod n, in 0..n-1; n >= 1 (no division by zero) */
{
    int r = x % n;
    return r < 0 ? r + n : r;
}

/* The slice (0 = slice 1) the keyboard plays for stock's note M, with FIRST stock's note for the first key and N
 * slices (1..64). */
static inline int slc_key_slice(int m, int first, int n)
{
    int anchor = first;
    if (n > SLC_KEYS_ALL)                       /* the first key at the middle octave: floor((first - 60) / 12) */
        anchor = first - 12 * ((first - SLC_KEYS_MID + 1200) / 12 - 100);
    return slc_keys_mod(m - anchor, n);
}

/* The note the keyboard sends for stock's note M: the note nearest M (the lower of two as near) that the DSP turns
 * into slc_key_slice's slice, in 0..127. M itself when N is not 1..64 or M or FIRST is not a note (0..127). */
static inline int slc_key_note(int m, int first, int n)
{
    if (n < 1 || n > SLC_KEYS_MAX || m < 0 || m > 127 || first < 0 || first > 127)
        return m;
    int d = slc_keys_mod(m - SLC_KEYS_C1 - slc_key_slice(m, first, n), n);   /* M - d plays the slice */
    int out = 2 * d > n ? m - d + n : m - d;
    if (out < 0)                                /* at most once each way: |out - m| <= n / 2 <= 32 */
        out += n;
    if (out > 127)
        out -= n;
    return out;
}

#endif
