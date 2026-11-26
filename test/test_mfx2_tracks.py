"""v0.640: the effects a TRACK (dnfw.mfx2.program.frame), in the DSL's run mode on a memory as the DSP has it
(the SHARC runner's mfx2 step holds the assembled code to the same run, bit for bit).

Held here: a track of several voices runs its effect once, on one carrier, the other voices summed onto it;
ROUTE AUDIO TO's record (csrc/waverider/route.c): a source into each of its targets (up to five), silent
itself; a record that does not check out, or an order with a target before its source, routes nothing;
the FX machine's voices are silent of their own; an idle effect rests (and wakes on sound or a note)."""
from __future__ import annotations

import math

import pytest

from dnfw.mfx import fxmachine as FXM
from dnfw.mfx2 import program as P2
from dnfw.perc import machines as PM, program as PP
from dnfw.perc.dsl import bits, f32, flt

import importlib.util
import pathlib as _pl

_spec = importlib.util.spec_from_file_location("_mnmchain_t", _pl.Path(__file__).with_name("test_mnmchain.py"))
T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(T)

L = T._layout()


def _mem(voice_track, ftype_of_track, types=None, tone=(), silent=()):
    """VOICE_TRACK[v] the track voice v plays; FTYPE_OF_TRACK {track: filter type}; TYPES {voice: machine
    type}; TONE: the voices given a tone, SILENT: those given zeros (the rest a quiet hiss)"""
    mem = T._frame_mem(L, 0, 0, [64] * 8, {}, ([0.0] * 32, [0.0] * 32))
    for v in range(16):
        t = voice_track[v]
        f = ftype_of_track.get(t, 0)
        T._put16(mem, P2.ROUTE16 + 2 * v, t)
        T._put16(mem, PM.FRAME + P2.FILTER_WORD + 2 * v, f)
        T._put16(mem, PM.FRAME + 148 + 2 * v, (types or {}).get(v, 4))
        rec = PP.RECORDS + PP.RECORD_STRIDE * v
        for off, val in zip(P2.R_CELLS, [64, 90, 60, 100, 64, 64, 40, 64]):
            mem.put(rec + off, bits(val / 128.0))
        mem.put(L.state + P2.STATE_STRIDE * t, f)
        for g in (P2.GAIN_L, P2.GAIN_R):                    # the scatter's lane gains: centred
            mem.put(g + P2.GAIN_STRIDE * v, bits(0.1096))
        for k in range(64):
            x = 0.0 if v in silent else (0.03 * math.sin(0.3 * k + v) if v in tone else 1e-4 * math.sin(k + v))
            mem.put(P2.LANES + 256 * v + 4 * k, bits(f32(x)))
    return mem


def _routes(mem, masks, order=None, bad_sum=False):
    import sys, pathlib                                    # noqa: E401
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
    import sharc_waverider_m5 as R                          # noqa: PLC0415
    w = R.route_words(masks, order)
    if bad_sum:
        w[-1] ^= 1
    for k, x in enumerate(w):
        mem.put(L.routes + 4 * k, x)


def _x(mem, k):
    return mem.get(L.X[k])


def _lanes(mem, v):
    return [flt(mem.get(P2.LANES + 256 * v + 4 * k)) for k in range(64)]


def test_one_effect_a_track_its_voices_on_one_carrier():
    vt = [0, 0, 0, 0] + list(range(1, 13))
    mem = _mem(vt, {0: P2.CHORUS}, tone=(0, 1, 2, 3))
    P2.run_frame(L, mem)
    assert _x(mem, "nfx") == 1
    car = mem.get(L.A["CAR"])
    assert 0 <= car <= 3
    for v in range(4):
        if v != car:
            assert all(x == 0.0 for x in _lanes(mem, v)), v
    assert any(abs(x) > 1e-3 for x in _lanes(mem, car))


def test_a_source_goes_into_each_target_and_is_silent_itself():
    """v0.642: and keeps its own sends: after our pass its lanes are as they were (stock's FX sends read them
    next) and it is marked; zero_program, at the entry of stock's per-track routing, zeroes it there"""
    vt = list(range(16))
    mem = _mem(vt, {1: P2.CHORUS, 2: P2.PHASER}, tone=(0,))
    _routes(mem, {0: [1, 2, 5]})
    before = {t: _lanes(mem, t) for t in (0, 1, 2, 5)}
    P2.run_frame(L, mem)
    assert _x(mem, "nrt") == 3
    assert _lanes(mem, 0) == before[0], "the source's lanes changed before stock's sends read them"
    assert _x(mem, "zmask") == 1 << mem.get(L.A["CAR"])
    for t in (1, 2, 5):
        assert _lanes(mem, t) != before[t], t
    after = {t: _lanes(mem, t) for t in range(16)}
    P2.run_zero(L, mem)
    assert all(x == 0.0 for x in _lanes(mem, 0))
    assert all(_lanes(mem, t) == after[t] for t in range(1, 16))
    assert _x(mem, "zmask") == 0


def test_a_chain_carries_each_tracks_effect_into_the_next():
    """v0.642 (owner: "the routed track's effects are on top of the initial track's effects"): MD -> 16 (MNM
    F+D) -> 5 (CHORUS), the owner's chain. What reaches track 5 is track 16's output: F+D's echoes ring on
    there after the source has stopped; tracks 1 and 16 keep their lanes for the sends, then are zeroed"""
    vt = list(range(16))
    mem = _mem(vt, {15: P2.MCHN, 4: P2.CHORUS}, tone=(0,))
    for t in (15, 4):
        mem.put(L.state + P2.STATE_STRIDE * t, 0)            # each starts itself: room cleared, then up
    _routes(mem, {0: [15], 15: [4]}, order=[0, 15, 4, *[t for t in range(16) if t not in (0, 15, 4)]])
    tail = []
    for f in range(90):                                      # (v0.642: F+D clears 35,670 words, 1,024 a block,
        for k in range(64):                                  # then CHORUS: both up by block 46)
            x = 0.03 * math.sin(0.3 * (64 * f + k)) if f < 60 else 0.0    # the MD's block, until it stops
            mem.put(P2.LANES + 4 * k, bits(f32(x)))
        for t in (4,):
            for k in range(64):                              # track 5's own voice silent: only what's routed in
                mem.put(P2.LANES + 256 * t + 4 * k, 0)
        P2.run_frame(L, mem)
        assert _x(mem, "zmask") == (1 << 0) | (1 << 15), f
        P2.run_zero(L, mem)
        assert all(x == 0.0 for x in _lanes(mem, 0)) and all(x == 0.0 for x in _lanes(mem, 15)), f
        tail.append(max(abs(x) for x in _lanes(mem, 4)))
    assert mem.get(L.state + P2.STATE_STRIDE * 15) == P2.MCHN and mem.get(L.state + P2.STATE_STRIDE * 4) == P2.CHORUS
    assert max(tail[50:60]) > 1e-3, tail                    # the chain heard on track 5
    assert max(tail[66:90]) > 1e-4, tail                    # and F+D's echoes after the source stopped


def test_at_most_five_targets_a_track():
    mem = _mem(list(range(16)), {}, tone=(0,))
    _routes(mem, {0: [1, 2, 3, 4, 5, 6, 7]})
    P2.run_frame(L, mem)
    assert _x(mem, "nrt") == P2.MAX_OUT == 5


@pytest.mark.parametrize("how", ["sum", "order"])
def test_a_record_that_does_not_check_out_routes_nothing(how):
    mem = _mem(list(range(16)), {}, tone=(0,))
    if how == "sum":
        _routes(mem, {0: [1]}, bad_sum=True)
    else:                                                   # a target before its source in the order
        _routes(mem, {0: [1]}, order=[1, 0, *range(2, 16)])
    P2.run_frame(L, mem)
    assert _x(mem, "nrt") == 0
    assert any(abs(x) > 1e-3 for x in _lanes(mem, 0))


def test_the_fx_machine_is_silent_of_its_own_and_carries_what_is_routed_in():
    vt = list(range(16))
    mem = _mem(vt, {4: P2.CHORUS}, types={4: FXM.FX_TYPE}, tone=(4,))
    P2.run_frame(L, mem)
    assert max(abs(x) for x in _lanes(mem, 4)) < 1e-9       # its own tone gone; the chorus hears nothing
    mem = _mem(vt, {4: P2.CHORUS}, types={4: FXM.FX_TYPE}, tone=(3, 4))
    _routes(mem, {3: [4]})
    P2.run_frame(L, mem)
    P2.run_zero(L, mem)
    assert max(abs(x) for x in _lanes(mem, 4)) > 1e-3
    assert all(x == 0.0 for x in _lanes(mem, 3))


# (four cases, each one frame, so they run side by side; the waking ones on a CHORUS, which
# the model runs in a fraction of a REVERB's time -- resting is the same for every effect)
_REST = {
    # QUIET_BLOCKS quiet blocks behind it, silent in: it rests, and writes nothing
    "rests": (P2.REVERB, {"silent": (2,)}, P2.QUIET_BLOCKS, False, (0, 1, None)),
    # a note wakes it (its input still silent)
    "a_note_wakes_it": (P2.CHORUS, {"silent": (2,)}, P2.QUIET_BLOCKS, True, (1, 0, None)),
    # sound wakes it, and its count starts again
    "sound_wakes_it": (P2.CHORUS, {"tone": (2,)}, P2.QUIET_BLOCKS, False, (1, 0, 0)),
    # silent in, quiet out: the count goes on
    "the_count_goes_on": (P2.CHORUS, {"silent": (2,)}, 7, False, (1, None, 8)),
}


@pytest.mark.parametrize("case", list(_REST))
def test_an_idle_effect_rests_and_wakes(case):
    ftype, how, q, trig, (nfx, nskip, q_after) = _REST[case]
    mem = _mem(list(range(16)), {2: ftype}, **how)
    mem.put(L.X["q0"] + 4 * 2, q)
    if trig:
        mem.put(PP.TRIG_WORD, 1 << (16 + 2))
    P2.run_frame(L, mem)
    assert _x(mem, "nfx") == nfx
    if nskip is not None:
        assert _x(mem, "nskip") == nskip
    if q_after is not None:
        assert mem.get(L.X["q0"] + 8) == q_after
    if case == "rests":
        assert all(x == 0.0 for x in _lanes(mem, 2))


def test_instruments_and_effects_switched_while_a_sequence_plays():
    """v0.640 (owner, 2026-11-24: "stress test switching instruments while a sequence plays"): eight tracks,
    two voices each, notes on random tracks every frame; every few frames a track's filter slot moves to
    another effect or back to Multi-Mode (each effect starting the way the instrument starts one: its room
    cleared slice by slice, then its state set up), a voice's machine becomes the FX machine or leaves it,
    and the routing record changes (fan-outs up to five, chains, none). Every lane finite and bounded in
    every frame, and a track's effect state is only ever none or the effect its slot shows."""
    import random
    rng = random.Random(11)
    vt = [v // 2 for v in range(16)]
    mem = _mem(vt, {}, tone=tuple(range(16)))
    for t in range(16):
        mem.put(L.state + P2.STATE_STRIDE * t, 0)           # nothing started: each effect starts itself
    kinds = [0, P2.CHORUS, P2.FLANGER, P2.PHASER, P2.MFILT, P2.MDLY, P2.MCHN, P2.REVERB]
    ft, mt = [0] * 8, [4] * 16
    picked, ran = set(), 0
    for f in range(72):
        for t in range(8):
            if rng.random() < 0.3:
                ft[t] = rng.choice(kinds)
                picked.add(ft[t])
                for v in (2 * t, 2 * t + 1):
                    T._put16(mem, PM.FRAME + P2.FILTER_WORD + 2 * v, ft[t])
        for v in range(16):
            if rng.random() < 0.08:
                mt[v] = rng.choice([4, 4, P2.FX_TYPE, 0, 2])
                T._put16(mem, PM.FRAME + 148 + 2 * v, mt[v])
        if f % 9 == 0:
            masks = {}
            for s in rng.sample(range(8), 3):
                masks[s] = sorted(rng.sample([d for d in range(8) if d != s], rng.randint(1, 5)))
            ok = {}
            for s, ds in masks.items():                    # keep it a chain, never a loop
                ok[s] = [d for d in ds if d > s]
            _routes(mem, {s: ds for s, ds in ok.items() if ds} if f % 27 else {})
        mem.put(PP.TRIG_WORD, sum(1 << (16 + 2 * t) for t in range(8) if rng.random() < 0.4))
        for v in range(16):
            for k in range(64):
                mem.put(P2.LANES + 256 * v + 4 * k, bits(f32(0.03 * math.sin(0.3 * (64 * f + k) + v))))
        P2.run_frame(L, mem)
        ran += _x(mem, "nfx")
        for v in range(16):
            lanes = _lanes(mem, v)
            assert all(math.isfinite(x) and abs(x) < 1.0 for x in lanes), (f, v, max(map(abs, lanes)))
        for t in range(8):
            assert mem.get(L.state + P2.STATE_STRIDE * t) in (0, ft[t]), (f, t)
    assert len(picked) >= 6 and ran > 0, (picked, ran)


def test_the_programs_regions_never_share_a_word():
    """v0.640: the per-block words first sat under REVERB's 48-word output array (the SHARC runner's mfx2
    step: every REVERB block zeroed the track loop's counter). The DSP's own layout keeps them apart, and
    Layout refuses that placement"""
    from dnfw.waverider import dsp

    def lay(misc):
        return P2.Layout(dsp.MFX2_STATE_DM, dsp.MFX2_SCRATCH_DM, dsp.MFX2_BUF_DDR, dsp.MFX2_TABLES_DDR,
                         mc_tables=dsp.MC_TABLES_DDR, trk=dsp.MFX2_TRACKS_DM, misc=misc,
                         routes=dsp.MFX2_ROUTES_DDR, ready=dsp.MFX2_READY_DDR)
    r = sorted(P2.regions(lay(dsp.MFX2_MISC_DM)).values())
    assert all(a[1] <= b[0] for a, b in zip(r, r[1:])), r
    with pytest.raises(ValueError, match="overlaps"):
        lay(0x2E2780)


_CLEARS = sorted(k for k, n in P2.CLEAR.items() if n > 0)


@pytest.mark.parametrize("kind", _CLEARS)
@pytest.mark.parametrize("how", ["filter", "blown", "tables", "garbage"])
def test_a_forgotten_effect_starts_again_clean(kind, how):
    """v0.642 (the owner's hard crashes, 2026-11-25: a note on a track routed twice; VOICES changed on a routed
    track): an effect that was up and then forgotten for a block (another filter on the track's newest voice,
    a blown reset, the table chunk not in) left its clearing marked done, and picked again it cleared a slice
    of n - n = 0 words: a loop of 2^32 zeros through memory that hung the DSP. Now it clears its room again,
    then starts: every word of its room zero when it is up, no write outside the room in DDR, no loop
    skipped by loop_r's guard. GARBAGE: CPOS out of range (-5, 2^31 - 1) starts over the same way"""
    from dnfw.perc import dsl as D
    from dnfw.sampler import machines as SM
    n = P2.CLEAR[kind]
    room = L.bufs
    hits0 = len(D.LOOP_GUARD_HITS)
    mem = _mem(list(range(16)), {0: kind}, tone=(0,))
    mem.put(L.state, 0)                                      # not started: it clears its room first

    def up(limit=40):
        for f in range(limit):
            if mem.get(L.state) == kind:
                return f
            P2.run_frame(L, mem)
        return None
    assert up() is not None
    for f in range(4):                                       # it runs: its room is written
        P2.run_frame(L, mem)
    assert any(mem.w.get(room + 4 * k, 0) for k in range(n)), "the effect never wrote its room"
    if how == "filter":
        T._put16(mem, PM.FRAME + P2.FILTER_WORD, 0)
        P2.run_frame(L, mem)
        T._put16(mem, PM.FRAME + P2.FILTER_WORD, kind)
    elif how == "blown":
        for k in range(64):
            mem.put(P2.LANES + 4 * k, 0x7FC00000)            # NaN in: the guard zeroes the lanes, resets
        P2.run_frame(L, mem)
        if _x(mem, "nblown") == 0:                           # MNM DLY / F+D clamp what they write: the
            assert kind in (P2.MDLY, P2.MCHN), kind          # reset the guard does, by hand
            mem.put(L.state, 0)
    elif how == "tables":
        mem.put(L.ready, 0)
        P2.run_frame(L, mem)
        mem.put(L.ready, SM.TABLE_MAGIC)
    else:
        for bad in (-5, 0x7FFFFFFF):
            mem.put(L.state, 0)
            mem.put(L.state + 4 * P2.PEND, kind)
            mem.put(L.state + 4 * P2.CPOS, bad & 0xFFFFFFFF)
            before = set(mem.w)
            P2.run_frame(L, mem)
            new = [a for a in set(mem.w) - before if a >= 0x80000000]
            assert all(room <= a < room + 4 * n for a in new), (bad, hex(min(new)), hex(max(new)))
    assert mem.get(L.state) != kind, "the effect was not forgotten"
    before = set(mem.w)
    for f in range(40):                                      # back: its room cleared again, then up
        P2.run_frame(L, mem)
        if mem.get(L.state) == kind:
            break
    assert mem.get(L.state) == kind, "it never started again"
    assert all(mem.get(room + 4 * k) == 0 for k in range(n)), "its room was not cleared"
    new = [a for a in set(mem.w) - before if a >= 0x80000000]
    assert all(room <= a < room + 4 * n for a in new), (hex(min(new)), hex(max(new)))
    assert len(D.LOOP_GUARD_HITS) == hits0, D.LOOP_GUARD_HITS[hits0:]


def test_long_holds_voices_moved_tables_flickering_while_a_sequence_plays():
    """v0.642: the switching stress with effects held long enough to come up (the 0.3-a-frame switching above
    never let one finish starting, so never forgot one that was up: the owner's hang hid there). Eight tracks;
    a track's filter slot changes rarely (and often back to what it was), voices move between tracks (VOICES
    changed: the voice-to-track map and the voice's filter word), the table chunk drops out for a frame now
    and then, a NaN arrives on a voice, the routing record changes. Every lane finite and bounded, every state
    none or the slot's effect, no write in DDR outside the rooms, no loop skipped by loop_r's guard, and
    effects that were up are forgotten and picked again many times"""
    import random
    from dnfw.perc import dsl as D
    from dnfw.sampler import machines as SM
    rng = random.Random(642)
    hits0 = len(D.LOOP_GUARD_HITS)
    vt = [v // 2 for v in range(16)]
    mem = _mem(vt, {}, tone=tuple(range(16)))
    for t in range(16):
        mem.put(L.state + P2.STATE_STRIDE * t, 0)
    kinds = [0, P2.CHORUS, P2.FLANGER, P2.PHASER, P2.MFILT, P2.MDLY, P2.MCHN, P2.REVERB]
    ft = [rng.choice(kinds) for _ in range(8)]
    was_up = [0] * 8                                          # the kind last seen up on the track
    up_gone = [False] * 8                                     # ... and forgotten since
    again = 0

    def filters():
        for v in range(16):
            T._put16(mem, PM.FRAME + P2.FILTER_WORD + 2 * v, ft[vt[v]])
            T._put16(mem, P2.ROUTE16 + 2 * v, vt[v])
    filters()
    lo, hi = L.bufs, L.bufs + 16 * P2.BUF_STRIDE
    for f in range(360):
        for t in range(8):
            if rng.random() < 0.03:
                ft[t] = was_up[t] if (was_up[t] and rng.random() < 0.5) else rng.choice(kinds)
        if rng.random() < 0.05:                              # VOICES changed: a voice to another track
            v = rng.randrange(16)
            vt[v] = rng.randrange(8)
        flick = rng.random() < 0.02
        mem.put(L.ready, 0 if flick else SM.TABLE_MAGIC)
        filters()
        if f % 23 == 0:
            ok = {}
            for s in rng.sample(range(8), 3):
                ds = [d for d in rng.sample(range(8), rng.randint(1, 5)) if d > s]
                if ds:
                    ok[s] = sorted(ds)
            _routes(mem, ok if f % 69 else {})
        mem.put(PP.TRIG_WORD, sum(1 << (16 + 2 * t) for t in range(8) if rng.random() < 0.3))
        nan_v = rng.randrange(16) if rng.random() < 0.02 else None
        for v in range(16):
            for k in range(64):
                x = 0.03 * math.sin(0.3 * (64 * f + k) + v)
                mem.put(P2.LANES + 256 * v + 4 * k, 0x7FC00000 if v == nan_v else bits(f32(x)))
        before = set(mem.w)
        P2.run_frame(L, mem)
        new = [a for a in set(mem.w) - before if a >= 0x80000000]
        assert all(lo <= a < hi for a in new), (f, hex(min(new)), hex(max(new)))
        for v in range(16):
            lanes = _lanes(mem, v)
            assert all(math.isfinite(x) and abs(x) < 16.0 for x in lanes), (f, v, max(map(abs, lanes)))
        for t in range(8):
            st = mem.get(L.state + P2.STATE_STRIDE * t)
            if t not in vt:                                  # no voice: nothing runs, its state is kept
                continue
            assert st in (0, ft[t]), (f, t, st, ft[t])
            if st and st == was_up[t] and up_gone[t]:
                again += 1
            if st:
                was_up[t], up_gone[t] = st, False
            elif was_up[t]:
                up_gone[t] = True
        assert len(D.LOOP_GUARD_HITS) == hits0, (f, D.LOOP_GUARD_HITS[hits0:])
    assert again >= 5, again


def test_stop_twice_cuts_every_tail():
    """v0.642 (owner, 2026-11-25: "Add a hard stop. If I press the stop button twice, it cuts off audio to any
    delay or feedback"): route.c counts STOP pressed twice into the record's stop word; a count the DSP has
    not seen forgets every track's effect, so the echoes stop at once, and each effect clears its lines before
    it runs again. Without the stop the echoes ring on (the control)"""
    from dnfw.perc import dsl as D

    def run(stop):
        mem = _mem(list(range(16)), {0: P2.MDLY, 1: P2.CHORUS}, tone=(0, 1))
        for t in (0, 1):
            mem.put(L.state + P2.STATE_STRIDE * t, 0)
        rec = (4, 0x7F, 100, 0x00, 0x7F, 64, 40, 64)              # DTIM 4 (a 64th: 600 samples here), feedback 100
        for off, val in zip(P2.R_CELLS, rec):
            mem.put(PP.RECORDS + off, bits(val / 128.0))
        _routes(mem, {})
        out = []
        for f in range(80):
            for v in (0, 1):
                for k in range(64):
                    x = 0.03 * math.sin(0.3 * (64 * f + k) + v) if f < 40 else 0.0
                    mem.put(P2.LANES + 256 * v + 4 * k, bits(f32(x)))
            if stop and f == 60:
                import sys, pathlib                                    # noqa: E401
                sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
                import sharc_waverider_m5 as R                          # noqa: PLC0415
                w = R.route_words({})
                w[P2.ROUTE_STOP] = 1
                w[-1] = sum(w[:-1]) & 0xFFFFFFFF
                for k, x in enumerate(w):
                    mem.put(L.routes + 4 * k, x)
            P2.run_frame(L, mem)
            out.append(max(abs(x) for x in _lanes(mem, 0)))
        return mem, out
    hits0 = len(D.LOOP_GUARD_HITS)
    _, ring = run(False)
    mem, cut = run(True)
    assert max(ring[61:80]) > 1e-3, ring[55:80]                   # the echoes ring on without the stop
    assert max(cut[41:60]) > 1e-3, cut[40:60]                     # ... and with it, until the stop
    assert max(cut[60:80]) == 0.0, cut[58:80]                     # STOP twice: gone, at once
    assert _x(mem, "nstop") == 1 and _x(mem, "stopseen") == 1
    assert len(D.LOOP_GUARD_HITS) == hits0


def test_a_moved_voice_does_not_pan_routed_audio_until_it_plays_for_its_track():
    """v0.642 (owner, 2026-11-25: "adjusting the voices as it's playing, audio stopped coming out of the right
    channel"): a target whose carrier came from another track (VOICES changed) still has that track's lane gains
    (here hard left, no right) until it plays a note for its new one: routed audio meanwhile goes in centred (the
    lanes' scale); once the voice has a note for the target, the target's own pan applies"""
    vt = list(range(16))
    mem = _mem(vt, {}, tone=(0,), silent=(5,))

    def centred_source():
        for k in range(32):
            x = bits(f32(0.03 * math.sin(0.3 * k)))
            mem.put(P2.LANES + 4 * k, x)
            mem.put(P2.LANES + 128 + 4 * k, x)
    centred_source()
    mem.put(P2.GAIN_L + P2.GAIN_STRIDE * 5, bits(2 * 0.1096))
    mem.put(P2.GAIN_R + P2.GAIN_STRIDE * 5, bits(0.0))                  # voice 5's gains: hard left
    mem.put(L.X["vt5"], 3 + 1)                                           # its last note: track 3's
    _routes(mem, {0: [5]})
    P2.run_frame(L, mem)
    l5, r5 = _lanes(mem, 5)[:32], _lanes(mem, 5)[32:]
    assert max(map(abs, l5)) > 1e-3 and max(map(abs, r5)) > 1e-3        # both sides: centred
    assert max(abs(a - b) for a, b in zip(l5, r5)) < 1e-6
    mem.put(PP.TRIG_WORD, 1 << (16 + 5))                                # a note for track 5 on voice 5
    for _ in range(2):
        for k in range(64):
            mem.put(P2.LANES + 256 * 5 + 4 * k, 0)
        centred_source()
        P2.run_frame(L, mem)
    assert _x(mem, "vt5") == 5 + 1
    l5, r5 = _lanes(mem, 5)[:32], _lanes(mem, 5)[32:]
    assert max(map(abs, l5)) > 1e-3 and max(map(abs, r5)) < 1e-6        # now its own pan: left
