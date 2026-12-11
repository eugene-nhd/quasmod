"""0.648-t17, the gate's slicekeys step (scripts/ship_gate.py 6e-k): KEYBOARD on a SLICE or GRID track at SLCE NOTE.

The owner's choice (2026-12-11, "fix 1"), from a user's report: "If i have 4 slices, they map chrmatically starting C,
C#, D, D2. when I add the 5th slice, it takes over C, and slice 1 is now C#". The keyboard's first key ([TRIG 9]) plays
slice 1 and each semitone up the next, whatever the count; up to 13 slices at every octave, with more each octave up
moves on 12 slices. The note a key sends is the nearest to stock's own that the DSP's rule, (note - C1) mod the slices,
turns into that slice (csrc/sampler/slice_keys.h; slice.c's slc_keynotes). Notes the sequencer holds, the DSP, other
machines and SLCE's fixed slices: as they were.

One emulator run on the gate's snapshot (its project's KEYBOARD is a folded scale): KEYBOARD on, then the 16 [TRIG] keys
pressed and let go under each setup in SEGS (the setups poked into all 16 tracks' sounds between them; the octave moved
by stock's own routine, 0x400505ee(track settings, +-n), the object taken from stock's octave getter 0x40050564 as the
keys call it); the note-on of every key (0x400576ca in the KeyboardView's note path, D2 the track, D4 the note) and the
note-off (0x40057782, D2, D3). The facts compare each note with WANT, the rule written out here on its own, from
stock's notes for the same keys (STOCK).
Negative control: the round-2 build (c56bac81, v0.48's keys) fails every mapped setup but GRID 4 and passes the rest."""
from __future__ import annotations

C1, MID = 24, 60
KW = 3                              # waits after a key's press and its release
TRIGS = (33, 34, 35, 36, 37, 38, 39, 40, 25, 26, 27, 28, 29, 30, 31, 32)       # trig 9..16, then 1..8
# stock's notes for TRIGS on the snapshot's project (a folded minor pentatonic from C4) at the middle octave, measured
# 2026-12-11 (trig 9, 10, 2: 60, 63, 75, step 6e's stock OS 1.11 notes); an octave moves every key by 12
STOCK = {oc: tuple(m + 12 * oc for m in (60, 63, 65, 67, 70, 72, 75, 77, 72, 75, 77, 79, 82, 84, 87, 89)) for oc in (-1, 0, 1)}
ON_VA, OFF_VA, SITE_VA, OCT_VA = "0x400576ca", "0x40057782", "0x40058be8", "0x40050564"
KIT, MIRROR = 0x4210C08C, 0x46B00000
SLICE_T, GRID_T = 0x0D, 0x0C
OCT = "call:0x400505ee:arg1@" + OCT_VA + ":{d},wait:6"     # stock: the track's KEYBOARD octave += d (0..9)

# name, octave, (type, SLCE raw, GRID raw, SAMP, slot 1's slices, DIR holds a directory), the slices the keys see
# (0: stock's notes)
SEGS = (
    ("the snapshot's own machines", 0, None, 0),
    ("SLICE, no slices known", 0, (SLICE_T, 0, None, None, None, 0), 0),
    ("GRID 4", 0, (GRID_T, 0, 0, None, None, None), 4),
    ("GRID 8", 0, (GRID_T, 0, 24, None, None, None), 8),
    ("GRID 16", 0, (GRID_T, 0, 48, None, None, None), 16),
    ("GRID 64 (GRID 120)", 0, (GRID_T, 0, 120, None, None, None), 64),
    ("SLICE 5 slices", 0, (SLICE_T, 0, None, 1, 5, 1), 5),
    ("SLICE 13 slices, SLCE raw 1 (NOTE)", 0, (SLICE_T, 1, None, 1, 13, 1), 13),
    ("SLICE 14 slices", 0, (SLICE_T, 0, None, 1, 14, 1), 14),
    ("SLICE 5 slices, SLCE slice 1", 0, (SLICE_T, 2, None, 1, 5, 1), 0),
    ("SLICE 5 slices, SAMP OFF", 0, (SLICE_T, 0, None, 0, 5, 1), 0),
    ("SLICE, slot 1 with no slices", 0, (SLICE_T, 0, None, 1, 0, 1), 0),
    ("octave up: SLICE, no slices known", 1, (SLICE_T, 0, None, None, None, 0), 0),
    ("octave up: GRID 4", 1, (GRID_T, 0, 0, None, None, None), 4),
    ("octave up: GRID 16", 1, (GRID_T, 0, 48, None, None, None), 16),
    ("octave up: GRID 64", 1, (GRID_T, 0, 96, None, None, None), 64),
    ("octave up: SLICE 5 slices", 1, (SLICE_T, 0, None, 1, 5, 1), 5),
    ("octave down: GRID 16", -1, (GRID_T, 0, 48, None, None, 0), 16),
    ("octave down: GRID 64", -1, (GRID_T, 0, 96, None, None, None), 64),
    ("octave down: SLICE 5 slices", -1, (SLICE_T, 0, None, 1, 5, 1), 5),
)


def want(m: int, first: int, n: int) -> int:
    """the note a key sends: stock's M, stock's FIRST for [TRIG 9], N slices (0: stock's)"""
    if n < 1:
        return m
    anchor = first if n <= 13 else first - 12 * ((first - MID) // 12)
    r = (C1 + (m - anchor) % n) % n
    below = m - (m - r) % n
    return min((x for x in (below, below + n) if 0 <= x <= 127), key=lambda x: (abs(x - m), x))


def _sound(t: int, off: int) -> int:
    return KIT + 52 + 1163 * t + off


def steps(lay: dict, slot: dict) -> str:
    """SLOT: the sound's value slot of GRID, SAMP and SLCE (dnfw.sampler.machines.RECORDS[rec][0])"""
    def setup(s):
        ty, slce, grid, samp, nsl, dirok = s
        p = []
        for t in range(16):
            p.append(f"poke:{_sound(t, 0xDE):#x}:{ty:02x}")
            for key, v in (("SLCE", slce), ("GRID", grid), ("SAMP", samp)):
                if v is not None:
                    p.append(f"poke:{_sound(t, 20 + 2 * slot[key]):#x}:{v:02x}00")
        if nsl is not None:          # slot 1's entry: NSL slices, in the slice area (bit 0 of byte 14)
            p.append(f"poke:{MIRROR + 8 + 13:#x}:{nsl:02x}01")
        if dirok is not None:
            p.append(f"poke:{lay['smp_dir_ok']:#x}:{dirok:08x}")
        return ",".join(p) + ",wait:4"

    keys = ",".join(f"press:{c},wait:{KW},release:{c},wait:{KW}" for c in TRIGS)
    out = ["wait:2,tap:2,wait:10,tap:18,wait:6"]
    octave = 0
    for _name, oc, s, _n in SEGS:
        if s is not None:
            out.append(setup(s))
        if oc != octave:
            out.append(OCT.format(d=oc - octave))
            octave = oc
        out.append(keys)
    # a key held while its track's count changes (the last octave): GRID 16, [TRIG 9] down, GRID 4, let go; then
    # [TRIG 9] again, at GRID 4
    out.append(setup((GRID_T, 0, 48, None, None, 0)) + f",press:33,wait:{KW}," + setup((GRID_T, 0, 0, None, None, None))
               + f",release:33,wait:{KW},press:33,wait:{KW},release:33,wait:{KW}")
    return ",".join(out)


def facts(r: dict) -> dict:
    """R: emu_waverider_menu.py's JSON for STEPS (--regs-at ON_VA and OFF_VA, --regs-last 400, --count SITE_VA)"""
    rows = r.get("regs_at", {})
    on = [(int(x["D2"], 16), int(x["D4"], 16)) for x in rows.get(ON_VA, [])]
    off = [(int(x["D2"], 16), int(x["D3"], 16)) for x in rows.get(OFF_VA, [])]
    k = len(TRIGS)
    presses = k * len(SEGS) + 2
    f = {"every press reached the KeyboardView's notes call, once": (r.get("counts") or {}).get(SITE_VA) == presses,
         "a note-on for every press": len(on) == presses,
         "every note-off is its note-on's (track and note), in order": off == on}
    if len(on) != presses:
        return f
    track = on[0][0]
    f["one track throughout"] = {t for t, _ in on} == {track}
    for j, (name, oc, _s, n) in enumerate(SEGS):
        got = [m for _, m in on[k * j:k * (j + 1)]]
        stock = STOCK[oc]
        exp = [want(m, stock[0], n) for m in stock]
        f[f"{name}: " + ("stock's notes" if n < 1 else f"each key the note of its slice ({n} slices)")] = got == exp
        if 1 <= n:
            first = (got[0] - C1) % n
            f[f"{name}: [TRIG 9] plays slice " + ("1" if n <= 13 or oc == 0 else str(12 * oc % n + 1))] = \
                first == (0 if n <= 13 else 12 * oc % n)
    held = on[k * len(SEGS):]
    first = STOCK[SEGS[-1][1]][0]
    f["a key held across a count change (GRID 16 to 4) lets go of its own note; the next press is GRID 4's"] = (
        [m for _, m in held] == [want(first, first, 16), want(first, first, 4)] != [first, first]
        and off[k * len(SEGS):] == held)
    return f
