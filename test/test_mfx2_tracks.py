"""v0.640: the effects a TRACK (dnfw.mfx2.program.frame), in the DSL's run mode on a memory as the DSP has it
(the SHARC runner's mfx2 step holds the assembled code to the same run, bit for bit).

Held here: a track of several voices runs its effect once, on one carrier, the other voices summed onto it;
ROUTE AUDIO TO's record (csrc/waverider/route.c): a source into each of its targets (up to five), silent
itself (v0.642: into each target's voice before its chain, next block: run_inject, _cycle); a record that does not check out, or an order with a target before its source, routes nothing;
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
VOL_INIT = (0x6E00 / 32768) ** 2                            # the init sound's VOL 110 as the track record holds it


def _gain(mem, u):
    """v0.643: what a source's (L + R) is multiplied by into track U's INJ, as the DSP computes it"""
    from dnfw.perc.dsl import Prog
    p = Prog("run", mem=mem, prefix="tg")
    p.iconst(8, u)
    P2._hop_gain(p, 4, 8)
    return p.F(4)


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
            mem.put(rec + off, T._record_cell(f, off, val))
        mem.put(L.state + P2.STATE_STRIDE * t, f)
        for g in (P2.GAIN_L, P2.GAIN_R):                    # the scatter's lane gains: centred
            mem.put(g + P2.GAIN_STRIDE * v, bits(0.1096))
        mem.put(P2.TRACKS + P2.TRACK_STRIDE * v + P2.TRACK_VOL, bits(VOL_INIT))   # v0.643: each track's VOL gain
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


BLK = 0x2F0000                                              # the model's mono blocks: voice v's at BLK + 0x80 v


def _blocks(mem):
    """the voices' mono-block pointers (TRACK_BUFFERS, and stock's copy of them)"""
    for v in range(16):
        mem.put(PP.BUFFERS + 4 * v, BLK + 0x80 * v)
        mem.put(P2.VOICE_BLOCKS + 4 * v, BLK + 0x80 * v)


def _block(mem, v):
    return [flt(mem.get(BLK + 0x80 * v + 4 * k)) for k in range(32)]


def _inj(mem, u):
    return [flt(mem.get(L.bufs + P2.BUF_STRIDE * u + P2.INJ_OFF + 4 * k)) for k in range(32)]


def _tone(f, v=0, a=0.3):
    return [f32(a * math.sin(0.3 * (32 * f + k) + v)) for k in range(32)]


def _cycle(mem, render=None, amp=None, chain=None):
    """v0.642: one DN2 block as the instrument runs it: the machines' renders (RENDER {voice: 32 floats};
    every other voice's block kept, as a voice nothing renders keeps it: the FX machine, MIDI), ping's start
    (inject: last block's routed audio into its voices), a stand-in for stock's chain and scatter (each voice's
    block x AMP {voice: gain} (1 else) x CHAIN (v0.645: the chain's own fixed gain, P2.CHAIN_GAIN, when
    not given), in place, then x its lane gains into its lanes), our pass, stock's sends, zero_program"""
    for v, xs in (render or {}).items():
        for k in range(32):
            mem.put(BLK + 0x80 * v + 4 * k, bits(f32(xs[k])))
    P2.run_inject(L, mem)
    for v in range(16):
        g = (amp or {}).get(v, 1.0) * (P2.CHAIN_GAIN if chain is None else chain)
        gl, gr = flt(mem.get(P2.GAIN_L + P2.GAIN_STRIDE * v)), flt(mem.get(P2.GAIN_R + P2.GAIN_STRIDE * v))
        for k in range(32):
            x = f32(flt(mem.get(BLK + 0x80 * v + 4 * k)) * g)
            mem.put(BLK + 0x80 * v + 4 * k, bits(x))
            mem.put(P2.LANES + 256 * v + 4 * k, bits(f32(x * gl)))
            mem.put(P2.LANES + 256 * v + 128 + 4 * k, bits(f32(x * gr)))
    P2.run_frame(L, mem)
    P2.run_zero(L, mem)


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
    """v0.642 (owner, 2026-11-25: "The routed audio needs to join before the chain ... Pre"): our pass puts the
    source's output, mono in a voice's own units, into each target's INJ and leaves the targets' lanes alone;
    next block, before the chain, ping's start adds it into each target's voice block, bit for bit. v0.643:
    divided by each target's VOL gain (each its own here), and the source's lanes zeroed in our pass, before
    stock's FX sends read them (only the last track feeds the master FX); zero_program then finds them zero"""
    vt = list(range(16))
    mem = _mem(vt, {1: P2.CHORUS, 2: P2.PHASER}, tone=(0,))
    _blocks(mem)
    for u, g in ((1, 0.25), (2, 1.0), (5, VOL_INIT)):
        mem.put(P2.TRACKS + P2.TRACK_STRIDE * u + P2.TRACK_VOL, bits(g))
    _routes(mem, {0: [1, 2, 5]})
    mem.put(PP.TRIG_WORD, sum(1 << (16 + v) for v in (1, 2, 5)))      # the targets have played
    src = [bits(f32(0.03 * math.sin(0.3 * k))) for k in range(64)]
    for k in range(64):
        mem.put(P2.LANES + 4 * k, src[k])
    before = {t: _lanes(mem, t) for t in (0, 1, 2, 5)}
    P2.run_frame(L, mem)
    assert _x(mem, "nrt") == 3
    assert _x(mem, "injm") == (1 << 1) | (1 << 2) | (1 << 5)
    assert [_x(mem, f"injv{u}") for u in (1, 2, 5)] == [1, 2, 5]
    want = {}
    for u, g in ((1, 0.25), (2, 1.0), (5, VOL_INIT)):
        k_u = _gain(mem, u)
        assert abs(k_u * g * P2.LANE_LEVEL * P2.CHAIN_GAIN / 0.5 - 1) < 1e-5, (u, k_u)   # v0.645: and the chain's
        want[u] = [f32(f32(flt(src[k]) + flt(src[32 + k])) * k_u) for k in range(32)]
        assert _inj(mem, u) == want[u], u
    assert all(x == 0.0 for x in _lanes(mem, 0)), "the source's lanes reach stock's sends"
    assert _lanes(mem, 5) == before[5], "a target's lanes: stock's until its chain has the routed audio"
    assert _x(mem, "zmask") == 1 << mem.get(L.A["CAR"])
    after = {t: _lanes(mem, t) for t in range(16)}
    P2.run_zero(L, mem)
    assert all(_lanes(mem, t) == after[t] for t in range(16))
    assert _x(mem, "zmask") == 0
    rendered = {v: _tone(1, v, 0.01) for v in (1, 2, 5)}           # next block: the targets' own renders
    for v, xs in rendered.items():
        for k in range(32):
            mem.put(BLK + 0x80 * v + 4 * k, bits(xs[k]))
    P2.run_inject(L, mem)
    for v in (1, 2, 5):
        assert _block(mem, v) == [f32(a + b) for a, b in zip(rendered[v], want[v])], v
    assert _x(mem, "injm") == 0 and _x(mem, "ninj") == 3 and _x(mem, "nstale") == 0
    assert all(x == 0.0 for x in _block(mem, 3))                    # not a target: untouched


def test_a_chain_carries_each_tracks_effect_into_the_next():
    """v0.642 (owner: "the routed track's effects are on top of the initial track's effects"; "before the
    chain"): MD -> 16 (MNM F+D) -> 5 (CHORUS), the owner's chain, a whole block at a time. What reaches track 5
    is track 16's output, through track 5's own chain: F+D's echoes ring on there after the source has stopped.
    Tracks 16 and 5 render nothing of their own (their blocks are kept, as the FX machine's and MIDI's are):
    nothing goes round in them. Tracks 1 and 16 are silent themselves (v0.643: zeroed before the sends)"""
    vt = list(range(16))
    mem = _mem(vt, {15: P2.MCHN, 4: P2.CHORUS}, silent=tuple(range(16)))
    _blocks(mem)
    for t in (15, 4):
        mem.put(L.state + P2.STATE_STRIDE * t, 0)            # each starts itself: room cleared, then up
    _routes(mem, {0: [15], 15: [4]}, order=[0, 15, 4, *[t for t in range(16) if t not in (0, 15, 4)]])
    tail, peak = [], 0.0
    for f in range(92):                                      # (v0.642: F+D clears 35,670 words, 1,024 a block,
        mem.put(PP.TRIG_WORD, sum(1 << (16 + v) for v in (0, 15, 4)) if f == 0 else 0)    # then CHORUS)
        _cycle(mem, {0: _tone(f) if f < 60 else [0.0] * 32})
        assert _x(mem, "zmask") == 0, f                      # (zero_program has run)
        assert all(x == 0.0 for x in _lanes(mem, 0)) and all(x == 0.0 for x in _lanes(mem, 15)), f
        tail.append(max(abs(x) for x in _lanes(mem, 4)))
        peak = max(peak, max(map(abs, _block(mem, 4))), max(map(abs, _block(mem, 15))))
    assert mem.get(L.state + P2.STATE_STRIDE * 15) == P2.MCHN and mem.get(L.state + P2.STATE_STRIDE * 4) == P2.CHORUS
    assert max(tail[50:60]) > 1e-3, tail                    # the chain heard on track 5
    assert max(tail[66:92]) > 1e-4, tail                    # and F+D's echoes after the source stopped
    assert peak < 2.0, peak                                 # nothing piled up in a block nothing renders
    assert _x(mem, "nstale") > 0


def test_a_serial_chain_keeps_its_level_at_every_hop():
    """v0.643 (owner, 2026-11-26: serial routing gets "quieter each hop"): 1 -> 2 -> 3, the chain's stand-in
    multiplying each voice's block by its track's VOL gain as stock's amp does (the init sound's VOL 110,
    0.7385). What reaches track 3 is what track 1 plays, at track 1's own level (v0.642: x 0.7385 a hop,
    -5.3 dB at track 3); tracks 1 and 2 silent themselves. And a target's VOL no longer scales what comes in"""
    def run(vols):
        mem = _mem(list(range(16)), {}, silent=tuple(range(16)))
        _blocks(mem)
        for u, g in vols.items():
            mem.put(P2.TRACKS + P2.TRACK_STRIDE * u + P2.TRACK_VOL, bits(g))
        _routes(mem, {0: [1], 1: [2]}, order=[0, 1, 2, *range(3, 16)])
        amp = {v: flt(mem.get(P2.TRACKS + P2.TRACK_STRIDE * v + P2.TRACK_VOL)) for v in range(16)}
        out, ref = [], []
        for f in range(24):
            mem.put(PP.TRIG_WORD, sum(1 << (16 + v) for v in (0, 1, 2)) if f == 0 else 0)
            # v0.645: the chain's fixed gain in the stand-in, as on the instrument (each hop lost it until now)
            _cycle(mem, {0: _tone(f, 0, 0.5)}, amp=amp, chain=P2.CHAIN_GAIN)
            assert all(x == 0.0 for x in _lanes(mem, 0)) and all(x == 0.0 for x in _lanes(mem, 1)), f
            if f >= 8:
                out += _lanes(mem, 2)[:32]
                ref += [f32(f32(x * amp[0] * P2.CHAIN_GAIN) * 0.1096) for x in _tone(f - 2, 0, 0.5)]
        return math.sqrt(sum(x * x for x in out) / len(out)), math.sqrt(sum(x * x for x in ref) / len(ref))
    got, want = run({})
    assert abs(got / want - 1) < 1e-3, (got, want)
    got2, _ = run({1: 0.3, 2: 1.0})                          # the hops' own VOL undone too
    assert abs(got2 / want - 1) < 1e-3, (got2, want)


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
    """v0.640; v0.642: nothing renders the FX machine, so its block is zeroed after every pass (what another
    machine left there never goes round) and its lanes carry only what is routed in, through its own chain"""
    vt = list(range(16))
    mem = _mem(vt, {4: P2.CHORUS}, types={4: FXM.FX_TYPE}, silent=tuple(range(16)))
    _blocks(mem)
    mem.put(PP.TRIG_WORD, 1 << (16 + 4))
    _cycle(mem, {4: _tone(0, 4, 0.5)})                     # the last block another machine rendered there
    assert all(x == 0.0 for x in _block(mem, 4))
    mem.put(PP.TRIG_WORD, 0)
    for f in range(1, 4):
        _cycle(mem)
        assert max(abs(x) for x in _lanes(mem, 4)) < 1e-9, f
    _routes(mem, {3: [4]})
    for f in range(4, 8):
        _cycle(mem, {3: _tone(f, 3)})
    assert max(abs(x) for x in _lanes(mem, 4)) > 1e-4      # (v0.645: the stand-in has the chain's -20 dB)
    assert all(x == 0.0 for x in _lanes(mem, 3))
    assert all(x == 0.0 for x in _block(mem, 4))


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
    "reverb_count_goes_on": (P2.REVERB, {"silent": (2,)}, 7, False, (1, None, 8)),
    "reverb_note_wakes_it": (P2.REVERB, {"silent": (2,)}, P2.QUIET_BLOCKS, True, (1, 0, None)),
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
    _blocks(mem)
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
        P2.run_inject(L, mem)                               # v0.642: last block's routed audio into its voices
        P2.run_frame(L, mem)
        ran += _x(mem, "nfx")
        for v in range(16):
            lanes = _lanes(mem, v)
            assert all(math.isfinite(x) and abs(x) < 1.0 for x in lanes), (f, v, max(map(abs, lanes)))
            assert all(math.isfinite(x) and abs(x) < 64.0 for x in _block(mem, v)), (f, v)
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
    _blocks(mem)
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
        P2.run_inject(L, mem)                                # v0.642: and the routed audio before the chain
        P2.run_frame(L, mem)
        new = [a for a in set(mem.w) - before if a >= 0x80000000]
        assert all(lo <= a < hi for a in new), (f, hex(min(new)), hex(max(new)))
        for v in range(16):
            lanes = _lanes(mem, v)
            assert all(math.isfinite(x) and abs(x) < 16.0 for x in lanes), (f, v, max(map(abs, lanes)))
            assert all(math.isfinite(x) and abs(x) < 64.0 for x in _block(mem, v)), (f, v)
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
            mem.put(PP.RECORDS + off, T._record_cell(P2.MDLY, off, val))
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


def test_a_moved_voice_gets_routed_audio_only_once_it_plays_for_its_track():
    """v0.642 (owner, 2026-11-25: "adjusting the voices as it's playing, audio stopped coming out of the right
    channel"): a target's voice that came from another track (VOICES changed) still has that track's pan (here
    hard left), envelopes and level until it plays a note for its new one. Routed audio goes into it only from
    then on, and through its own chain and pan"""
    vt = list(range(16))
    mem = _mem(vt, {}, silent=tuple(range(16)))
    _blocks(mem)
    mem.put(P2.GAIN_L + P2.GAIN_STRIDE * 5, bits(2 * 0.1096))
    mem.put(P2.GAIN_R + P2.GAIN_STRIDE * 5, bits(0.0))                  # voice 5's gains: hard left
    mem.put(L.X["vt5"], 3 + 1)                                           # its last note: track 3's
    _routes(mem, {0: [5]})
    for f in range(3):
        _cycle(mem, {0: _tone(f)})
        assert _x(mem, "injm") == 0 and max(map(abs, _lanes(mem, 5))) == 0.0, f
    assert _x(mem, "nrt") == 3 and _x(mem, "ninj") == 0
    mem.put(PP.TRIG_WORD, 1 << (16 + 5))                                # a note for track 5 on voice 5
    _cycle(mem, {0: _tone(3)})
    assert _x(mem, "vt5") == 5 + 1 and _x(mem, "injm") == 1 << 5 and _x(mem, "injv5") == 5
    mem.put(PP.TRIG_WORD, 0)
    _cycle(mem, {0: _tone(4)})
    l5, r5 = _lanes(mem, 5)[:32], _lanes(mem, 5)[32:]
    assert max(map(abs, l5)) > 1e-3 and max(map(abs, r5)) == 0.0        # through its own pan: left


def test_routed_audio_never_goes_round_in_a_block_nothing_renders():
    """v0.642: a target voice nothing renders (MIDI here; the FX machine; PERC before its tables) keeps its
    block from one block to the next, and stock's chain runs on it every block (the SHARC runner, 2026-11-25).
    Our pass signs the block it leaves; ping's start finds it unchanged and zeroes it before the add, so the
    block holds this block's routed audio alone, never last block's again. A voice that renders keeps its
    render under the add"""
    mem = _mem(list(range(16)), {}, silent=tuple(range(16)))
    _blocks(mem)
    for u in (1, 2):                                         # v0.643: VOL gain 1, so INJ is the source's own
        mem.put(P2.TRACKS + P2.TRACK_STRIDE * u + P2.TRACK_VOL, bits(1.0))
    mem.put(PP.TRIG_WORD, (1 << (16 + 1)) | (1 << (16 + 2)))
    _routes(mem, {0: [1, 2]})
    for f in range(6):
        own = _tone(f, 2, 0.05)
        _cycle(mem, {0: _tone(f), 2: own}, amp={1: 0.5})
        mem.put(PP.TRIG_WORD, 0)
        if f:
            # what came in: last block's source, mono, through its chain (x CHAIN) and back (/ CHAIN: v0.645), so
            # its render's own; then this block's stand-in chain: x 0.5 x CHAIN on voice 1, x CHAIN on voice 2
            inj = _tone(f - 1)
            c = P2.CHAIN_GAIN
            assert max(abs(a - 0.5 * c * b) for a, b in zip(_block(mem, 1), inj)) < 1e-6, f
            assert max(abs(a - c * (b + x)) for a, b, x in zip(_block(mem, 2), own, inj)) < 1e-6, f
    assert _x(mem, "nstale") == 5 and _x(mem, "ninj") == 10


@pytest.mark.parametrize("how", ["moved", "nan", "huge"])
def test_an_injection_skips_a_voice_moved_away_and_a_wild_block(how):
    """v0.642: between our pass and the next ping a voice can go to another track (a new note there): it gets
    nothing. An INJ not finite or of 64 and more is not added. Either way injm is cleared: nothing is added
    twice"""
    mem = _mem(list(range(16)), {}, silent=tuple(range(16)))
    _blocks(mem)
    mem.put(PP.TRIG_WORD, 1 << (16 + 1))
    _routes(mem, {0: [1]})
    _cycle(mem, {0: _tone(0)})
    assert _x(mem, "injm") == 1 << 1
    if how == "moved":
        T._put16(mem, P2.ROUTE16 + 2 * 1, 7)
    else:
        mem.put(L.bufs + P2.BUF_STRIDE * 1 + P2.INJ_OFF + 4 * 9, 0x7FC00000 if how == "nan" else bits(64.0))
    own = _tone(1, 1, 0.01)
    for k in range(32):
        mem.put(BLK + 0x80 + 4 * k, bits(own[k]))
    P2.run_inject(L, mem)
    assert _block(mem, 1) == own and _x(mem, "injm") == 0 and _x(mem, "ninj") == 0


def test_a_hop_undoes_the_vol_of_the_voice_it_goes_into():
    """v0.644: the DSP's track records are per voice slot (0x2554b8 + 0x234 v). v0.643's hop gain read the
    record at the target TRACK's number, which every test above could not tell apart: each track played on the
    voice of its own number. Here track 1 plays on voice 6 and track 6 on voice 1, with different VOLs: what
    goes into track 1's INJ undoes voice 6's VOL (the voice it goes into), not voice 1's"""
    vt = list(range(16))
    vt[1], vt[6] = 6, 1
    mem = _mem(vt, {}, tone=(0,))
    _blocks(mem)
    mem.put(P2.TRACKS + P2.TRACK_STRIDE * 6 + P2.TRACK_VOL, bits(0.25))     # voice 6: track 1's
    mem.put(P2.TRACKS + P2.TRACK_STRIDE * 1 + P2.TRACK_VOL, bits(1.0))      # voice 1: track 6's
    _routes(mem, {0: [1]})
    mem.put(PP.TRIG_WORD, 1 << (16 + 6))                                     # track 1's voice has played
    src = [mem.get(P2.LANES + 4 * k) for k in range(64)]
    P2.run_frame(L, mem)
    assert _x(mem, "nrt") == 1 and _x(mem, "injv1") == 6
    k6, k1 = _gain(mem, 6), _gain(mem, 1)
    assert abs(k6 * 0.25 * P2.LANE_LEVEL * P2.CHAIN_GAIN / 0.5 - 1) < 1e-5 and k6 != k1   # v0.645: and the chain's
    assert _inj(mem, 1) == [f32(f32(flt(src[k]) + flt(src[32 + k])) * k6) for k in range(32)]


@pytest.mark.parametrize("inp", [64, 127, 32, 0])
def test_inp_scales_the_carrier_before_the_effect(inp):
    """v0.644 (owner, 2026-11-27: "Ensure the input knobs work on each of the Monomachine effects"): INP (H)
    multiplies the carrier's lanes by (INP / 64)^2 before CHORUS, FLANGER, PHASER or REVERB runs; at 64 the
    lanes keep their bits (the start value, and every older project's)"""
    from dnfw.perc.dsl import Mem, Prog
    mem = Mem()
    buf = P2.LANES + 256 * 3
    xs = [f32(0.03 * math.sin(0.3 * k)) for k in range(64)]
    for k, x in enumerate(xs):
        mem.put(buf + 4 * k, bits(x))
    mem.put(L.W["buf"], buf)
    mem.put(L.ch.C["P7"], bits(float(inp)))
    P2._inp(Prog("run", mem=mem, prefix="ti"), L)
    a = f32(inp * f32(1.0 / 64.0))
    g = f32(a * a)
    got = [flt(mem.get(buf + 4 * k)) for k in range(64)]
    assert got == [f32(x * g) for x in xs]
    if inp == 64:
        assert [mem.get(buf + 4 * k) for k in range(64)] == [bits(x) for x in xs]
    if inp == 0:
        assert all(x == 0.0 for x in got)


@pytest.mark.parametrize("kind", [P2.CHORUS, P2.MDLY])
def test_inp_zero_silences_the_track_in_the_frame(kind):
    """v0.644: through the whole pass: a CHORUS (or MNM DLY) track whose INP (record + 0x204, H) is 0 comes out
    silent; at 64 it does not"""
    out = {}
    for h in (0.0, 0.5):                                     # the record's H: INP 0, INP 64
        mem = _mem(list(range(16)), {2: kind}, tone=(2,))
        mem.put(PP.RECORDS + PP.RECORD_STRIDE * 2 + P2.R_CELLS[7], bits(h))
        P2.run_frame(L, mem)
        assert _x(mem, "nfx") == 1
        out[h] = max(abs(x) for x in _lanes(mem, 2))
    assert out[0.0] == 0.0 and out[0.5] > 1e-3, out


def test_dynamix_track_12_ignores_an_unrouted_track_1_note():
    from dnfw.mnm import rom
    if not rom.available():
        pytest.skip("the owner's Monomachine OS is needed for the DYNAMIX tables")
    tabs = P2.DX.tables(rom.words, 48000.0)

    def passage(note, loaded):
        mem = _mem(list(range(16)), {11: P2.DYNAMIX}, silent=tuple(range(16)))
        _blocks(mem)
        _routes(mem, {})
        if loaded:
            for i, word in enumerate(tabs):
                mem.put(L.dx.log + 4*i, word)
        out = []
        for n in range(44):
            trig = (1 << 11 if n == 0 else 0) | int(note and n == 2)
            mem.put(PP.TRIG_WORD, trig << 16)
            render = {11: _tone(n, 11, 0.04)}
            if note and n >= 2:
                render[0] = _tone(n, 0, 0.6)
            _cycle(mem, render)
            out.append(tuple(_lanes(mem, 11)))
        return out

    ref = passage(False, True)
    assert max(abs(x) for block in ref for x in block) > 1e-5
    assert ref != passage(False, False)
    assert ref == passage(True, True)


@pytest.mark.parametrize("kind", range(P2.LAST + 1))
def test_routed_audio_holds_an_fx_machines_amp_open(kind):
    """An FX track without a placed trig passes routed sound immediately.
    Another track's note never takes control of the receiving envelope."""
    vt = list(range(16))
    mem = _mem(vt, {4: kind}, types={4: FXM.FX_TYPE, 5: 0}, silent=tuple(range(16)))
    _blocks(mem)
    # Allocate the silent FX carrier before the route, as the panel does.
    mem.put(PP.TRIG_WORD, 1 << (16 + 4))
    P2.run_frame(L, mem)
    junk = (0x3F418306, 1, 0xBE000000)  # routed after a note had already opened the receiver
    for v in (4, 5):
        for (k, _w), j in zip(P2.AMP_HOLD, junk):
            mem.put(P2.AMP_STATE + 0x2C * v + 4 * k, j)
    # A source trig and a synth trig must never latch track 4's FX envelope.
    mem.put(PP.TRIG_WORD, (1 << (16 + 0)) | (1 << (16 + 5)))
    _routes(mem, {0: [4, 5]})
    _cycle(mem, {0: _tone(0)})                               # the routes' first block: INJ filled
    mem.put(PP.TRIG_WORD, 0)
    P2.run_inject(L, mem)                                     # the next block's ping: it goes in
    assert _x(mem, "ninj") >= 2
    got4 = tuple(mem.get(P2.AMP_STATE + 0x2C * 4 + 4 * k) for k, _w in P2.AMP_HOLD)
    got5 = tuple(mem.get(P2.AMP_STATE + 0x2C * 5 + 4 * k) for k, _w in P2.AMP_HOLD)
    assert got4 == tuple(w for _k, w in P2.AMP_HOLD)
    assert got5 == junk
    assert P2.AMP_STATE == 0x241298 + 0x13508
    # A synth can reuse this FX voice on a stopped Pattern Clear. The stored
    # sustain belongs to its kit, but the earlier note must not restart there.
    released = (junk[0], P2.AMP_IDLE_STAGE, 0)
    P2.run_frame(L, mem)
    assert tuple(mem.get(P2.AMP_STATE + 0x2C * 4 + 4 * k) for k, _ in P2.AMP_HOLD) == released
    assert tuple(mem.get(P2.AMP_STATE + 0x2C * 5 + 4 * k) for k, _ in P2.AMP_HOLD) == junk
    assert not _x(mem, "amp_mask")
    _routes(mem, {})
    _cycle(mem)
    assert tuple(mem.get(P2.AMP_STATE + 0x2C * 4 + 4 * k) for k, _ in P2.AMP_HOLD) == released


@pytest.mark.parametrize("kind", range(P2.LAST + 1))
@pytest.mark.parametrize("reset", ["disconnect", "effect", "stop"])
def test_routed_fx_triggers_keep_the_stock_amp_envelope(reset, kind):
    """A route without a new FX note passes immediately; an FX note then owns
    attack, sustain and release until the route is removed. The reverb tail is
    still the effect's own: this envelope controls what is fed into it."""
    mem = _mem(list(range(16)), {4: kind}, types={4: FXM.FX_TYPE}, tone=(0,))
    _blocks(mem)
    # The receiver was initialized by an earlier note, before the route existed.
    mem.put(PP.TRIG_WORD, 1 << (16 + 4))
    P2.run_frame(L, mem)
    mem.put(PP.TRIG_WORD, 0)
    _routes(mem, {0: [4]})
    P2.run_frame(L, mem)
    amp = P2.AMP_STATE + 0x2C * 4
    sustain = bits(0.75)
    mem.put(amp + 12, sustain)
    mem.put(amp + 28, P2.AMP_IDLE_STAGE)
    mem.put(amp + 40, 0)
    P2.run_inject(L, mem)
    assert tuple(mem.get(amp + 4 * k) for k, _ in P2.AMP_HOLD) == tuple(w for _, w in P2.AMP_HOLD)
    P2.run_frame(L, mem)
    # Stock setup has started a fresh attack. Injection must not replace it.
    attack = (sustain, 2, bits(-0.125))
    for (k, _), word in zip(P2.AMP_HOLD, attack):
        mem.put(amp + 4 * k, word)
    mem.put(PP.TRIG_WORD, 1 << (16 + 4))
    P2.run_inject(L, mem)
    assert tuple(mem.get(amp + 4 * k) for k, _ in P2.AMP_HOLD) == attack
    P2.run_frame(L, mem)
    mem.put(PP.TRIG_WORD, 0)
    # The envelope remains authoritative in subsequent blocks, including idle
    # after release; otherwise the route would reopen abruptly when it ends.
    for stage, level in ((1, -0.75), (3, -0.3), (P2.AMP_IDLE_STAGE, 0.0), (2, -0.1)):
        want = (sustain, stage, bits(level))
        for (k, _), word in zip(P2.AMP_HOLD, want):
            mem.put(amp + 4 * k, word)
        P2.run_inject(L, mem)
        P2.run_frame(L, mem)
        assert tuple(mem.get(amp + 4 * k) for k, _ in P2.AMP_HOLD) == want
    # Disconnect, replace the effect, or hard-stop: a later untriggered route
    # returns to automatic through mode, rather than inheriting old note state.
    if reset == "disconnect":
        _routes(mem, {})
        P2.run_frame(L, mem)
        _routes(mem, {0: [4]})
    elif reset == "effect":
        T._put16(mem, PM.FRAME + P2.FILTER_WORD + 2 * 4, (kind + 1) % 16)
        P2.run_frame(L, mem)
        T._put16(mem, PM.FRAME + P2.FILTER_WORD + 2 * 4, kind)
    else:
        mem.put(L.routes + 4 * P2.ROUTE_STOP, 1)
        total = sum(mem.get(L.routes + 4 * k) for k in range(P2.ROUTE_WORDS - 1))
        mem.put(L.routes + 4 * (P2.ROUTE_WORDS - 1), total & 0xFFFFFFFF)
    P2.run_frame(L, mem)
    P2.run_inject(L, mem)
    assert tuple(mem.get(amp + 4 * k) for k, _ in P2.AMP_HOLD) == tuple(w for _, w in P2.AMP_HOLD)


@pytest.mark.parametrize("position,word", [(0, bits(0.0)), (63, bits(0.2)), (31, bits(16.0)),
                                           (32, 0x7F800000), (0, 0xFFC00000), (63, 0x7FC00000)])
def test_reverb_reuses_the_guard_peak_after_fault_clearing(position, word):
    from dnfw.perc.dsl import Prog
    mem = _mem(list(range(16)), {4: P2.REVERB}, silent=tuple(range(16)))
    mem.put(L.X["c"], 4)
    mem.put(L.X["t"], 4)
    mem.put(P2.LANES + 256 * 4 + 4 * position, word)
    p = Prog("run", mem=mem)
    P2._guard(p, L, reset=True)
    peak = p.r[2]
    scan = Prog("run", mem=mem)
    P2._scan(scan, L, 2)
    assert peak == scan.r[2]
    if ((word >> 23) & 0xFF) >= 0x83:
        assert peak == 0 and all(v == 0.0 for v in _lanes(mem, 4))
        assert mem.get(L.state + P2.STATE_STRIDE * 4) == 0
        assert _x(mem, "nblown") == 1


def test_switched_reverb_measurement_scores_only_time_varying_wet_tail(monkeypatch):
    """A silent receiver can still emit the reverb's stored audio after disconnection."""
    monkeypatch.syspath_prepend(str(_pl.Path(__file__).resolve().parents[1] / "scripts"))
    from emu_fx_load import effect_residual

    impulse = [0.75] + [0.0] * 31
    silent = [0.0] * 32
    # Two initial frames, the block receiving the impulse, and four unpowered blocks.
    dry = [silent, silent, impulse, silent, silent, silent, silent]
    input_blocks = [[channel * 2] for channel in dry]
    tail = [math.sin(n / 11.0) * 0.2 for n in range(32)]

    def measure(tail_channel):
        output = [[channel * 2] for channel in dry[:3] + [tail_channel] * 4]
        result = effect_residual({"lanes_in": input_blocks, "lanes": output}, 0,
                                 include_tail_after=2)
        return result["median_db"]

    assert measure(tail) > -30.0
    assert measure(silent) < -30.0
    assert measure([0.2] * 32) < -30.0
