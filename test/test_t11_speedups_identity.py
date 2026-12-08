"""0.648-t11 (owner, 2026-12-07: "Continue to make optimizations that don't affect how each component sounds ...
Do not touch the delay machine at all"; "Yes, margin + speedups"): each speedup held word for word to the code
t11 was built from (DN2mod_v0.648-t11_dev, sha256 00b1b102...), copied below verbatim (renamed *_t11).

- REVERB's two modulated lines (dnfw.mfx2.reverb.sample): R13 = R10 + off_i in one add, and the second
  interpolation word through the line address already in R8. Audio, every memory word after every block
  (state, lines, scratch) and the steps: exactly 64 fewer a 16-sample block.
- The effects' exponent scans (dnfw.mfx2.program._scan, _guard; ping.asm's inject has the same change and is
  held to T10a's inject by test_t10_inject_identity): max((w >> 23) AND 0xFF) as (max(w AND 0x7FFFFFFF)) >> 23.
  Every memory word after whole frames with REVERB, CHORUS, MNM FILT, MNM DLY and F+D v2 tracks and words
  at every exponent, zeros of both signs, denormals, infinities and NaNs; the scans' results alone too.
- PERC's floor (dnfw.perc.program._machine_floor): the comparisons skipped below the first type with a floor
  of its own. The word and every register but R12 (dead) for every type.
- The Monomachine delay machine (dnfw.mfx2.mnmchain: MNM DLY, F+D, F+D v2, DTIM) is not touched: its source is
  v0.648's (GitHub), byte for byte."""
from __future__ import annotations

import copy
import hashlib
import math
import pathlib
import random

import pytest

from dnfw.mfx2 import program as P2, reverb as RV
from dnfw.perc import program as PP
from dnfw.perc.dsl import Mem, Prog, bits, f32

ROOT = pathlib.Path(__file__).resolve().parents[1]


# ---- t11's code, verbatim (renamed; module names bound to the live modules') ----------------------------

def _sample_t11(p: Prog, L: Layout) -> None:
    """pass 1 after diffuse() and taps(), a sample (I3 at its y): lines 4 and 5 (read a modulated offset
    late, linearly), the wet, the lines' inputs (DEC's rotation). v0.648's operations, in its order."""
    C = L.C
    S, NL, _O, _WL, _WR = RV.S, RV.NL, RV._O, RV._WL, RV._WR
    _rwl, _wrap, _clamp_cached = RV._rwl, RV._wrap, RV._clamp_cached
    # the two modulated lines' outputs through their low passes (a sample late)
    for i in range(4, NL):
        kn = f"k{min(i, 4)}"
        p.ldi(10, S[f"l{i}r"], 2)
        p.ldi(6, S[f"l{i}a"], 2)
        p.st(C[f"o{i}"], 6)
        p.ipass(13, 10)
        p.ld(12, C["off_i"])
        p.iop(13, 13, "+", 12)
        p.ifz(13, "LT", lambda: (p.iconst(12, L.l_len[i]), p.iop(13, 13, "+", 12)))
        p.iconst(12, L.l_len[i])
        p.if_(13, "GE", 12, lambda: p.iop(13, 13, "-", 12), kind="i")
        _rwl(p, L, i, 13, 2)
        p.ipass(14, 13)
        _wrap(p, 14, L.l_len[i])
        _rwl(p, L, i, 14, 3)
        p.fop(3, 3, "-", 2)
        p.ld(4, C["off_f"])
        p.fop(3, 3, "*", 4)
        p.fop(2, 2, "+", 3)
        p.fop(2, 2, "-", 6)
        p.ld(4, C[kn])
        p.fop(2, 2, "*", 4)
        p.fop(6, 6, "+", 2)
        p.sti(S[f"l{i}a"], 2, 6)
        _wrap(p, 10, L.l_len[i])
        p.sti(S[f"l{i}r"], 2, 10)
    # the wet, and the lines' inputs: DEC's rotation
    o = [C[f"o{i}"] for i in range(NL)]
    c = [C[f"c{i}"] for i in range(6)]

    # Every term uses c[i] * o[i]. Keep the six rounded products in F0..F5;
    # F6/F7 accumulate, and line writes use only R8..R12.
    for i in range(NL):
        p.ld(i, c[i])
        if i < 4:
            p.ldi(14, _O[i], 3)
        else:
            p.ld(14, o[i])
        p.fop(i, i, "*", 14)
    # Interpolated reads are complete. F13/F14 can now hold the clamp
    # constants through the rotation and all six writes; F8 is scratch.
    p.fconst(13, 1.0)
    p.fconst(14, -1.0)

    def term(d, ci, oi, sign="+", first=False):
        assert ci == oi
        if first:
            p.fpass(d, oi) if sign == "+" else (p.fconst(8, 0.0), p.fop(d, 8, "-", oi))
        else:
            p.fop(d, d, sign, oi)
    term(6, 2, 2, first=True)
    term(6, 5, 5, "-")
    term(6, 3, 3, "-")
    p.fpass(7, 6)
    term(6, 1, 1)
    term(7, 0, 0)
    p.fop(6, 6, "+", 6)
    p.fop(7, 7, "+", 7)
    _clamp_cached(p, 6, 13, 14)
    _clamp_cached(p, 7, 13, 14)
    p.sti(_WL, 3, 6, "wl, over this sample's o0 (read)")
    p.sti(_WR, 3, 7, "wr, over its o1")
    ins = [((4, 4, "-"), (5, 5, "+")), ((0, 0, "+"), (3, 3, "+")), ((0, 0, "+"), (3, 3, "-")),
           ((4, 4, "-"), (5, 5, "-")), ((1, 1, "+"), (2, 2, "+")), ((1, 1, "+"), (2, 2, "-"))]
    # Every line receives the same rounded diffused input / 6. R15's all-pass
    # counter is finished and none of the line writes below touch it.
    p.ldpost(15, 3, "y; I3 on to the next sample")
    p.fconst(8, 0x155556 / 2 ** 23)
    p.fop(15, 15, "*", 8)
    for i, ((c0, o0, s0), (c1, o1, s1)) in enumerate(ins):
        term(6, c0, o0, s0, first=True)
        term(6, c1, o1, s1)
        _clamp_cached(p, 6, 13, 14)
        p.fop(6, 6, "+", 15)
        _clamp_cached(p, 6, 13, 14)
        p.ldi(10, S[f"l{i}w"], 2)
        _rwl(p, L, i, 10, 6, store=True)
        _wrap(p, 10, L.l_len[i])
        p.sti(S[f"l{i}w"], 2, 10)


def _scan_t11(p: Prog, L: Layout, d: int) -> None:
    """Rd = the largest exponent byte over the carrier's (X c) 64 lane words: 0 when every one is zero (or
    denormal). Clobbers R0, R10, R12, R13, I1"""
    X = L.X
    _lanes = P2._lanes
    p.ld(8, X["c"])
    _lanes(p, 1, 8)
    p.iconst(d, 0)
    p.iconst(13, 0xFF)

    def one():
        p.ldpost(0, 1)
        p.lsh(0, 0, -23)
        p.iop(0, 0, "AND", 13)
        p.iop(d, d, "MAX", 0)
    p.loop_r(10, 64, one, one=12, fast=True)


def _guard_t11(p: Prog, L: Layout, reset: bool) -> None:
    """the carrier's lanes (X c) once we have written them: any word not finite, or of 16 and more (the
    lanes carry about 0.1 a voice), and the lanes are zeroed (and with RESET the track's effect starts
    again, its lines cleared first) and counted: nothing non-finite ever reaches stock's mix and sends"""
    X = L.X
    _lanes, _at = P2._lanes, P2._at
    p.ld(8, X["c"])
    _lanes(p, 1, 8)
    p.iconst(2, 0)
    p.iconst(13, 0xFF)

    def one():
        p.ldpost(0, 1)
        p.lsh(0, 0, -23)
        p.iop(0, 0, "AND", 13)
        p.iop(2, 2, "MAX", 0)
    p.loop_r(10, 64, one, one=12, fast=True)
    p.iconst(12, 0x83)

    def blown():
        p.ld(8, X["c"])
        _lanes(p, 1, 8)
        p.iconst(0, 0)
        p.loop_r(10, 64, lambda: p.stpost(1, 0), one=12, fast=True)
        if reset:
            p.ld(9, X["t"])
            _at(p, 2, L.state, 9, 8)
            p.iconst(0, 0)
            p.sti(0, 2, 0)
        p.ld(8, X["nblown"])
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)
        p.st(X["nblown"], 8)
        p.iconst(2, 0, "the cleared output's largest exponent")
    p.if_(2, "GE", 12, blown, kind="i")


def _machine_floor_t11(p: Prog, L) -> None:
    """0.648-t11 (A2): the floor of the machine slot t plays this block (R2, raw_type's) into the scratch's
    FLOOR_OFF word: guard.FLOOR, or its Monomachine machine's (mnm_floors). Runs between raw_type, which
    clobbered R0, R1, R10, R12, and _render_type, which sets R3 and R12 afresh: clobbers R10, R12 only."""
    from dnfw.perc import guard as G
    mnm_floors, FLOOR_OFF = PP.mnm_floors, PP.FLOOR_OFF
    p.iconst(10, G.FLOOR)
    for ty, fl in sorted(mnm_floors().items()):
        if fl != G.FLOOR:
            p.iconst(12, ty)
            p.if_(2, "EQ", 12, lambda fl=fl: p.iconst(10, fl), kind="i")
    p.st(L.md.mnm.scratch + FLOOR_OFF, 10)


# ---- the tests ------------------------------------------------------------------------------------------

def _clone(mem: Mem) -> Mem:
    m = Mem(read=mem.read)
    m.w = dict(mem.w)
    return m


def _word_floats(rng: random.Random, n: int) -> list[float]:
    """N floats over every kind of word: ordinary audio, every exponent, zeros of both signs, denormals,
    16.0 (the guard's edge), infinities, NaNs"""
    special = [0.0, -0.0, 1e-40, -1e-40, 1.17e-38, 15.999999, 16.0, -16.0, 1e30, -1e30,
               math.inf, -math.inf, math.nan, 0.5, -1.0]
    out = []
    for _ in range(n):
        k = rng.random()
        if k < 0.15:
            out.append(rng.choice(special))
        elif k < 0.35:
            out.append(rng.choice((-1, 1)) * 2.0 ** rng.randint(-149, 127) * rng.uniform(1.0, 1.999))
        else:
            out.append(rng.uniform(-0.4, 0.4))
    return out


# REVERB ---------------------------------------------------------------------------------------------------

def _rv_run(monkeypatch, params, knobs, x, sample=None):
    from test.test_mfx2 import run_dsl
    import struct
    trace = hashlib.sha256()
    original = RV.block

    def observe(p, layout):
        original(p, layout)
        for a, v in sorted(p.mem.w.items()):
            trace.update(struct.pack("<II", a, v))
    with monkeypatch.context() as m:
        m.setattr(RV, "block", observe)
        if sample is not None:
            m.setattr(RV, "sample", sample)
        _, steps, audio = run_dsl(RV, params, 48000, x, knobs)
    return audio, trace.hexdigest(), steps


def _rv_input(blocks, seed, extremes=False):
    from test.test_mfx2 import sig
    x = sig(blocks, seed=seed, rate=48000)
    if extremes:
        rng = random.Random(seed)
        for b in range(10, blocks, 7):                         # a block of edge words now and then, both sides
            for n in range(16):
                x[16 * b + n, 0] = rng.choice((0.0, -0.0, 1e-41, -1e-41, 1.0, -1.0, 0.999999, 4.0, -4.0))
                x[16 * b + n, 1] = rng.choice((0.0, -0.0, 1e-41, 1.0, -1.0, 8.0))
        x[40 * 16:60 * 16] = 0                                 # a silent stretch: the gate closes, reopens
    return x


def _random_knobs(seed):
    rng = random.Random(seed)
    table = [[rng.randint(0, 127) for _ in range(7)] + [64] for _ in range(4096)]
    return lambda b: table[b % 4096]


RV_CASES = {
    "full": ([64, 127, 127, 127, 127, 127, 64, 64], None, 160, False),
    "all_zero": ([0, 0, 0, 0, 0, 0, 0, 64], None, 120, False),
    "all_max": ([127, 127, 127, 127, 127, 127, 127, 64], None, 160, True),
    "moving": ([100, 30, 127, 127, 20, 100, 0, 64],
               lambda b: [(17 * b) % 128, (7 * b) % 128, 127 if b < 100 else b % 8, 127 - b % 64, (3 * b) % 128,
                          127 - b % 48, (5 * b) % 128, 64], 200, True),
    "random_knobs_every_block": ([64] * 8, _random_knobs(11), 200, True),
}


@pytest.mark.parametrize("name", RV_CASES)
def test_reverb_modulated_lines_word_for_word_t11(name, monkeypatch):
    params, knobs, blocks, extremes = RV_CASES[name]
    x = _rv_input(blocks, seed=5, extremes=extremes)
    new = _rv_run(monkeypatch, params, knobs, x)
    old = _rv_run(monkeypatch, params, knobs, x, sample=_sample_t11)
    assert new[0] == old[0], "audio differs from t11's"
    assert new[1] == old[1], "a memory word differs from t11's after some block"
    assert old[2] - new[2] == 64, (old[2], new[2])            # 2 instructions x 2 lines x 16 samples a block


# the effects' exponent scans -------------------------------------------------------------------------------

def _tracks():
    import importlib.util
    spec = importlib.util.spec_from_file_location("_mfx2_tracks_t11s", pathlib.Path(__file__).with_name("test_mfx2_tracks.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_scan_and_guard_alone_word_for_word_t11():
    TT = _tracks()
    L = TT.L
    rng = random.Random(3)
    for trial in range(400):
        mem = TT._mem(list(range(16)), {4: P2.REVERB}, silent=tuple(range(16)))
        mem.put(L.X["c"], 4)
        mem.put(L.X["t"], 4)
        if trial < 256:                                         # every exponent byte as the largest, once each
            words = [rng.getrandbits(23) | (min(trial, rng.randint(0, 255)) << 23) | (rng.getrandbits(1) << 31)
                     for _ in range(64)]
            words[rng.randrange(64)] = (trial << 23) | rng.getrandbits(23) | (rng.getrandbits(1) << 31)
        else:
            words = [rng.getrandbits(32) if rng.random() < 0.5 else bits(f32(v))
                     for v in _word_floats(rng, 64)]
        for k, w in enumerate(words):
            mem.put(P2.LANES + 256 * 4 + 4 * k, w)
        regs = [rng.getrandbits(32) for _ in range(16)]
        for d in (2, 3, 5):
            a, b = _clone(mem), _clone(mem)
            pa, pb = Prog("run", mem=a), Prog("run", mem=b)
            for r in range(16):
                pa.r[r] = pb.r[r] = regs[r]
            P2._scan(pa, L, d)
            _scan_t11(pb, L, d)
            assert pa.r[d] == pb.r[d] == max((w >> 23) & 0xFF for w in words), (trial, d)
            assert a.w == b.w
            for r in range(16):
                if r not in (0, 13):                            # _scan clobbers R0, R13 (and R10, R12, I1)
                    assert pa.r[r] == pb.r[r], (trial, d, r)
        for reset in (True, False):
            a, b = _clone(mem), _clone(mem)
            pa, pb = Prog("run", mem=a), Prog("run", mem=b)
            for r in range(16):
                pa.r[r] = pb.r[r] = regs[r]
            P2._guard(pa, L, reset)
            _guard_t11(pb, L, reset)
            assert a.w == b.w, (trial, reset)
            for r in range(16):
                if r not in (0, 13):
                    assert pa.r[r] == pb.r[r], (trial, reset, r)


FX_TRACKS = {4: P2.REVERB, 5: P2.CHORUS, 6: P2.MFILT, 7: P2.MDLY, 8: P2.MCHN2}


@pytest.mark.parametrize("seed", range(4))
def test_whole_frames_with_every_kind_of_word_word_for_word_t11(seed, monkeypatch):
    """whole blocks as the instrument runs them (TT._cycle: inject, the chain's stand-in, frame, zero): five
    effect tracks (REVERB, CHORUS, MNM FILT, MNM DLY, F+D v2), sources routed into them and a chain, renders
    of ordinary audio and of every kind of word. Every memory word after every block is t11's"""
    TT = _tracks()
    mem = TT._mem(list(range(16)), FX_TRACKS, tone=(0, 1, 2, 3, 9))
    TT._blocks(mem)
    TT._routes(mem, {0: [4], 1: [5], 2: [6], 3: [7], 9: [8], 4: [8]},
               order=[0, 1, 2, 3, 9, 4, 5, 6, 7, 8, *[t for t in range(16) if t not in (0, 1, 2, 3, 9, 4, 5, 6, 7, 8)]])
    rng = random.Random(100 + seed)
    renders = []
    for b in range(16):
        r = {}
        wild = {rng.choice((0, 1, 2, 3, 9)), rng.choice(tuple(FX_TRACKS))} if b % 3 == 2 else set()
        for v in (0, 1, 2, 3, 9, 10, *FX_TRACKS):
            if v in wild:
                r[v] = _word_floats(rng, 32)                   # a wild block: NaN, inf, huge, denormal
            elif v not in FX_TRACKS or b % 2:
                r[v] = TT._tone(b, v, a=rng.choice((0.0, 0.05, 0.3)))
        renders.append(r)
    a, b_ = _clone(mem), _clone(mem)
    blown = ran = 0
    for blk in range(16):
        TT._cycle(a, render=renders[blk])
        with monkeypatch.context() as m:
            m.setattr(P2, "_scan", _scan_t11)
            m.setattr(P2, "_guard", _guard_t11)
            TT._cycle(b_, render=renders[blk])
        assert a.w == b_.w, f"block {blk}: a memory word differs from t11's"
        blown += a.get(TT.L.X["nblown"])
        ran += a.get(TT.L.X["nfx"])
    # (the routed sources' wild words stop at the inject's INJ_LIMIT; the effect tracks' own reach their carriers)
    assert blown > 0, "no block blew the guard: the wild words did not reach a carrier"
    assert ran >= 16 * 3, f"the effects ran {ran} times in 16 blocks"


# PERC's floor ---------------------------------------------------------------------------------------------

def test_machine_floor_word_for_word_t11():
    from types import SimpleNamespace
    L = SimpleNamespace(md=SimpleNamespace(mnm=SimpleNamespace(scratch=PP.MNM_SCRATCH)))
    word = PP.MNM_SCRATCH + PP.FLOOR_OFF
    rng = random.Random(7)
    types = list(range(-4, 300)) + [0x7FFF, 0x8000, 0xFFFF, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF]
    for typ in types:
        regs = [rng.getrandbits(32) for _ in range(16)]
        out = []
        for fn in (PP._machine_floor, _machine_floor_t11):
            mem = Mem()
            mem.put(word, 0xDEAD)
            p = Prog("run", mem=mem)
            for r in range(16):
                p.r[r] = regs[r]
            p.iconst(2, typ & 0xFFFFFFFF)
            fn(p, L)
            out.append((dict(mem.w), [p.r[r] for r in range(16) if r != 12]))
        assert out[0] == out[1], typ


def test_the_render_type_that_follows_loads_R12_before_it_reads_it():
    # R12 is the one register the faster floor may leave otherwise: _render_type's first R12 use is a load
    import inspect
    src = inspect.getsource(PP._render_type)
    body = src.split('"""')[2]
    first = next(ln.strip() for ln in body.splitlines() if "12" in ln)
    assert first.startswith("p.iconst(12,"), first


# the delay machine: untouched ----------------------------------------------------------------------------

def test_the_monomachine_delay_machine_is_untouched():
    """dnfw.mfx2.mnmchain (MNM DLY, F+D, F+D v2, DTIM's delay) is v0.648's (GitHub) byte for byte, and the
    effects' delay-machine entry points are t11's"""
    import ast
    assert hashlib.sha256((ROOT / "src/dnfw/mfx2/mnmchain.py").read_bytes()).hexdigest() == \
        "037eadae351a75dd1f0c213a337494ebcec509ab418a09d6d90bfd21127ccb06"
    s = (ROOT / "src/dnfw/mfx2/program.py").read_text()
    want = {"_run_mc": "756b3c55d53e271962bb92f6958fc0bd9b6c5a03443df6ffb3f275a1377f4c8f",
            "_chain_knobs": "85ae52ffe5acca1540ef9a1e0330590e6b1cd31d4c176ec512da67f738f1886c",
            "_inp_chain": "94156f36e7ff29a5ce614893d13a1b5b6b2fba3304fa03480a744388a1fd358c",
            "_run_mc_body": "40d4c2b423f7de0c948c065f806286349921cf885db03bb431146074f148fc05"}
    got = {}
    for n in ast.parse(s).body:
        if isinstance(n, ast.FunctionDef) and n.name in want:
            got[n.name] = hashlib.sha256("\n".join(s.splitlines()[n.lineno - 1:n.end_lineno]).encode()).hexdigest()
    assert got == want


def test_the_guard_keeps_3P32_free():
    """the owner's call (2026-12-07): the voices' guard keeps 3P/32 of the frame free over its tail (P/8 until
    t10): LIMIT = min(0.6 P, max(P - TAIL - P/16 - P/32, P/4))"""
    import inspect
    from dnfw.perc import guard as G
    src = inspect.getsource(G.tail_limit)
    assert 'p.lsh(11, 13, -4)' in src and 'p.lsh(11, 13, -5)' in src and 'less P/8' not in src
    tail = src[src.index('"P - TAIL"'):]                  # (0.7 P, above it, makes its own P/16)
    assert tail.index('p.lsh(11, 13, -4)') < tail.index('"less P/16"') < tail.index('p.lsh(11, 13, -5)') \
        < tail.index('"and P/32: 3P/32"') < tail.index('p.lsh(11, 13, -2)')
