"""0.648-t10: ping.asm's inject (dnfw.mfx2.program.inject) with its stale path in one pass, held word for word
to T10a's inject (copied below, as it was before the change).

T10a, for a block our pass left as it was (stale): 32 zeros written, INJ scanned, then the zeros read back
and INJ added to them, 160 DDR words a routed track. Now one pass reads INJ once and writes +0.0 + INJ (the
same sum, the same operand order), and zeroes the block again if INJ then fails the check. Every routed
track's memory, every count (nstale, ninj), the FX amp and the stereo right block must come out as T10a's,
bit for bit, on blocks holding ordinary audio, signed zeros, denormals, words at and over the 64.0 limit,
infinities and NaNs; stale and fresh blocks; stereo slots and mono voices; FX and other machine types.
The SHARC runner's ping step holds the assembled code to this model, bit for bit."""
from __future__ import annotations

import importlib.util

import pathlib
import random


import pytest

from dnfw.mfx2 import program as P2
from dnfw.perc import program as PP
from dnfw.perc.dsl import Prog, bits, f32
from dnfw.sampler import machines as SM, stereo as ST

_spec = importlib.util.spec_from_file_location("_mfx2_tracks_t", pathlib.Path(__file__).with_name("test_mfx2_tracks.py"))
M = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(M)
L = M.L
X = L.X
MASK = 0xFFFFFFFF


def _sig_t10a(p):
    p.iconst(8, 0)
    p.iconst(9, 0)

    def one():
        p.ldpost(0, 1)
        p.iop(8, 8, "+", 0)
        p.iop(9, 9, "+", 8)
    p.loop_r(10, 32, one, one=12)


def _inject_t10a(p, L):
    """T10a's inject(), verbatim but for _sig (T10a's, its loop count by R12)"""
    X = L.X
    p.ld(0, X["injm"])

    def some():
        p.iconst(0, 0)
        p.st(X["ju"], 0)

        def one():
            p.ld(8, X["ju"])
            P2._bit(p, 0, X["injm"], 8)

            def go():
                p.ld(8, X["ju"])
                P2._at(p, 1, X["injv0"], 8)
                p.ldi(9, 0, 1)
                p.st(X["jv"], 9)
                P2._route_of(p, 8, 9)
                p.ld(9, X["ju"])

                def same():
                    p.ld(9, X["jv"])
                    if SM.STEREO:
                        ST.find_slot(p, 9)
                        p.st(ST.INJ_SLOT, 0)
                    P2._at(p, 1, PP.BUFFERS, 9)
                    p.ldi(0, 0, 1)
                    p.st(X["jp"], 0)
                    p.seti(1, 0)
                    _sig_t10a(p)
                    p.ld(11, X["ju"])
                    P2._at(p, 1, X["sa0"], 11)
                    p.ldi(0, 0, 1)
                    P2._at(p, 1, X["sb0"], 11)
                    p.ldi(1, 0, 1)

                    def stale():
                        p.ld(8, X["nstale"])
                        p.iconst(12, 1)
                        p.iop(8, 8, "+", 12)
                        p.st(X["nstale"], 8)
                        p.ld(0, X["jp"])
                        p.seti(1, 0)
                        p.iconst(0, 0)
                        p.loop_r(10, 32, lambda: p.stpost(1, 0), one=12)

                    def maybe_stale():
                        if SM.STEREO:
                            p.ld(11, ST.INJ_SLOT)
                            p.ifz(11, "LT", stale)
                        else:
                            stale()
                    p.if_(8, "EQ", 0, lambda: p.if_(9, "EQ", 1, maybe_stale, kind="i"), kind="i")
                    p.ld(8, X["ju"])
                    P2._inj(p, L, 3, 8)
                    p.iconst(2, 0)
                    p.iconst(13, 0xFF)

                    def ex():
                        p.ldpost(0, 3)
                        p.lsh(0, 0, -23)
                        p.iop(0, 0, "AND", 13)
                        p.iop(2, 2, "MAX", 0)
                    p.loop_r(10, 32, ex, one=12)
                    p.iconst(12, P2.INJ_LIMIT)

                    def add():
                        p.ld(8, X["ninj"])
                        p.iconst(12, 1)
                        p.iop(8, 8, "+", 12)
                        p.st(X["ninj"], 8)
                        p.ld(0, X["jp"])
                        p.seti(1, 0)
                        p.ld(8, X["ju"])
                        P2._inj(p, L, 3, 8)

                        def a1():
                            p.ldi(0, 0, 1)
                            p.ldpost(2, 3)
                            p.fop(0, 0, "+", 2)
                            p.stpost(1, 0)
                        p.loop_r(10, 32, a1, one=12)
                        if SM.STEREO:
                            def add_right():
                                ST.right_pointer(p, 0, 0)
                                p.seti(1, 0)
                                p.ld(8, X["ju"])
                                P2._inj(p, L, 3, 8)
                                p.loop_r(10, 32, a1, one=12)
                            p.ld(0, ST.INJ_SLOT)
                            p.ifz(0, "GE", add_right)
                        p.ld(9, X["jv"])
                        PP.raw_type(p, 2)
                        p.iconst(12, P2.FX_TYPE)
                        p.ld(9, X["jv"])
                        p.if_(2, "EQ", 12, lambda: P2._fx_amp(p, L), kind="i")
                    p.if_(2, "LT", 12, add, kind="i")
                p.if_(8, "EQ", 9, same, kind="i")
            p.ifz(0, "NE", go)
            p.ld(8, X["ju"])
            p.iconst(12, 1)
            p.iop(8, 8, "+", 12)
            p.st(X["ju"], 8)
        p.loop(X["jn"], 16, one)
        p.iconst(0, 0)
        p.st(X["injm"], 0)
    p.ifz(0, "NE", some)


SPECIAL = [0x00000000, 0x80000000, 0x00000001, 0x807FFFFF, 0x007FFFFF, 0x427FFFFF, 0x42800000, 0xC2800000,
           0x42FFFFFF, 0x7F800000, 0xFF800000, 0x7FC00000, 0xFFFFFFFF, 0x3F800000, 0xBF800000, 0x41FFFFFF]


def _word(rng, bad):
    r = rng.random()
    if bad and r < 0.3:
        return rng.choice(SPECIAL)
    if r < 0.08:
        return rng.choice(SPECIAL[:5])                      # signed zeros and denormals
    if r < 0.12:
        return rng.choice([0x427FFFFF, 0xC27FFFFF, 0x3F800000])
    return bits(f32(rng.uniform(-1.5, 1.5) * 10 ** rng.uniform(-6, 0)))


def _signature(words):
    a = b = 0
    for w in words:
        a = (a + w) & MASK
        b = (b + a) & MASK
    return a, b


def _state(seed):
    """a memory as ping finds it: tracks given a block last block (injm) into voices, some of whose blocks are
    as our pass left them (stale), stereo slots, FX and other machine types, INJ of every kind"""
    rng = random.Random(seed)
    voice_track = list(range(16))
    rng.shuffle(voice_track)
    types = {v: rng.choice([4, 4, P2.FX_TYPE, P2.FX_TYPE, 8, 9]) for v in range(16)}
    ftypes = {t: rng.choice([0, 0, P2.REVERB, P2.MFILT, P2.CHORUS]) for t in range(16)}
    mem = M._mem(voice_track, ftypes, types)
    M._blocks(mem)
    track_voice = {t: v for v, t in enumerate(voice_track)}
    injm = rng.getrandbits(16) | (1 << rng.randrange(16))
    mem.put(X["injm"], injm)
    mem.put(X["reverb_amp"], rng.getrandbits(16))
    stereo = SM.STEREO and rng.random() < 0.5
    used_slots = {}
    if SM.STEREO:
        mem.put(ST.ANY, 1 if stereo else 0)
        for slot in range(ST.SLOTS):
            mem.put(ST.laddr(slot, 0), 0)
    for u in range(16):
        v = track_voice[u] if rng.random() < 0.85 else rng.randrange(16)
        mem.put(X["injv0"] + 4 * u, v)
        blk = M.BLK + 0x80 * v
        words = [_word(rng, False) if rng.random() < 0.7 else 0 for _ in range(32)]
        for k, w in enumerate(words):
            mem.put(blk + 4 * k, w)
        sa, sb = _signature(words)
        if rng.random() < 0.6:
            mem.put(X["sa0"] + 4 * u, sa)
            mem.put(X["sb0"] + 4 * u, sb if rng.random() < 0.9 else (sb + 1) & MASK)
        else:
            mem.put(X["sa0"] + 4 * u, (sa + rng.randrange(1, 1000)) & MASK)
            mem.put(X["sb0"] + 4 * u, sb)
        bad = rng.random() < 0.2
        room = L.bufs + P2.BUF_STRIDE * u + P2.INJ_OFF
        for k in range(32):
            mem.put(room + 4 * k, _word(rng, bad))
        if stereo and rng.random() < 0.4 and len(used_slots) < ST.SLOTS:
            slot = rng.choice([s for s in range(ST.SLOTS) if s not in used_slots.values()])
            used_slots[v] = slot
            mem.put(ST.laddr(slot, 0), 0x1000 + slot)
            mem.put(ST.VOICE + 4 * slot, v)
            for k in range(32):
                mem.put(ST.RBLK + (slot << 7) + 4 * k, _word(rng, False))
    return mem


def _run(fn, mem):
    p = Prog("run", mem=mem, prefix="mj", fast=False)
    fn(p, L)
    return p


@pytest.mark.parametrize("seed", range(400))
def test_inject_identical_to_t10a(seed):
    a, b = _state(seed), _state(seed)
    _run(_inject_t10a, a)
    _run(P2.inject, b)
    assert a.w == b.w


def test_inject_paths_covered():
    """the 400 states reach every path: stale and fresh, passing and failing the check, stereo right blocks"""
    seen = {"stale_pass": 0, "stale_fail": 0, "fresh_pass": 0, "fresh_fail": 0, "right": 0}
    for seed in range(400):
        a = _state(seed)
        b = _state(seed)
        _run(_inject_t10a, a)
        before = {k: b.get(X[k]) for k in ("nstale", "ninj")}
        _run(P2.inject, b)
        st = (b.get(X["nstale"]) - before["nstale"]) & MASK
        nj = (b.get(X["ninj"]) - before["ninj"]) & MASK
        seen["stale_pass"] += min(st, nj)
        seen["stale_fail"] += max(st - nj, 0)
        seen["fresh_pass"] += max(nj - st, 0)
        right = any(addr >= ST.RBLK and addr < ST.RBLK + (ST.SLOTS << 7) for addr in b.w)
        seen["right"] += right
    assert seen["stale_pass"] > 50 and seen["stale_fail"] > 5 and seen["fresh_pass"] > 50, seen
    if SM.STEREO:
        assert seen["right"] > 10, seen


def test_inject_stale_path_costs_less():
    """the point of the change: the run's steps (instructions) on stale routed blocks, against T10a's"""
    old = new = 0
    for seed in range(60):
        old += _run(_inject_t10a, _state(seed)).steps
        new += _run(P2.inject, _state(seed)).steps
    assert new < old, (new, old)


def _all_stale(seed, word, at):
    """every routed track's block stale (its signature as left), no stereo slot, INJ ordinary but for WORD at AT"""
    mem = _state(seed)
    if SM.STEREO:
        mem.put(ST.ANY, 0)
    for u in range(16):
        v = mem.get(X["injv0"] + 4 * u)
        words = [mem.get(M.BLK + 0x80 * v + 4 * k) for k in range(32)]
        sa, sb = _signature(words)
        mem.put(X["sa0"] + 4 * u, sa)
        mem.put(X["sb0"] + 4 * u, sb)
        room = L.bufs + P2.BUF_STRIDE * u + P2.INJ_OFF
        mem.put(room + 4 * at, word)
    return mem


@pytest.mark.parametrize("word", SPECIAL)
@pytest.mark.parametrize("at", [0, 13, 31])
def test_inject_stale_each_word_identical_to_t10a(word, at):
    """the stale path at each edge word: kept (+0.0 + it, signed zeros and denormals as add() made them) or, at
    64.0 and over, infinite or NaN, the block zeroed with nothing added"""
    for seed in (1000 + at, 2000 + at):
        a, b = _all_stale(seed, word, at), _all_stale(seed, word, at)
        _run(_inject_t10a, a)
        _run(P2.inject, b)
        assert a.w == b.w
