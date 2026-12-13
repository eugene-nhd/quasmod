"""Only over-range, completed FX feeds may get a common gain before injection."""
import math
import random

import pytest

from dnfw.mfx2 import program as P
from dnfw.perc import program as PP
from dnfw.perc.dsl import Mem, Prog, bits, flt

L = P.dsp_layout()


def render(track, words):
    a = P.injection_address(track)
    original = {a + 4 * i: w for i, w in enumerate(words)}
    mem = Mem(original.get)
    p = Prog("run", mem=mem, fast=False)
    p.iconst(8, track)
    P._finish_fx_feed(p, L)
    assert p.i[1] == a + 128 and p.r[8] == track
    assert set(mem.w) <= set(original)
    return [mem.get(addr) for addr in original], len(mem.w)


@pytest.mark.parametrize("track", range(16))
def test_whole_block_preserves_ratios_and_accepts_both_polarities(track):
    rng = random.Random(240648 + track)
    peaks = [bits(64), bits(64) + 1, bits(127.0), bits(512.0), bits(524288) - 1]
    peaks += [rng.randrange(bits(64), bits(524288)) for _ in range(12)]
    for i, peak in enumerate(peaks):
        words = [bits(rng.uniform(-0.99, 0.99) * flt(peak)) for _ in range(32)]
        words[(track + i) % 32] = peak | (0x80000000 if i % 2 else 0)
        output, writes = render(track, words)
        assert writes == 32
        assert 63.9998 <= max(abs(flt(w)) for w in output) < 64
        ideal = (64 - 2**-14) / flt(peak)
        for src, dst in zip(words, output):
            assert math.isclose(flt(src) * ideal, flt(dst), rel_tol=6e-7, abs_tol=1e-37)


@pytest.mark.parametrize("track", [0, 7, 15])
def test_quiet_and_bad_blocks_are_never_written(track):
    small = [0, 1, 0x7fffff, 0x800000, bits(1.0), bits(64) - 2, bits(64) - 1, bits(8)]
    clean = (small + [w | 0x80000000 for w in small]) * 2
    assert render(track, clean) == (clean, 0)
    invalid = [bits(524288), 0x7f7fffff, 0x7f800000, 0x7f804567, 0x7fc00003, 0x7fffffff]
    for bad in invalid + [w | 0x80000000 for w in invalid]:
        for pos in (0, 15, 31):
            words = [bits(-91.0)] * 32
            words[pos] = bad
            assert render(track, words) == (words, 0)


@pytest.mark.parametrize("target", [0, 6, 15])
@pytest.mark.parametrize("queued,fx", [(0, 1), (1, 0), (1, 1)])
def test_only_queued_fx_sends(target, queued, fx):
    a = P.injection_address(target)
    initial = {L.X["injm"]: queued << target, L.X["fxm"]: fx << target,
               L.X["injv0"] + 4 * target: 7, PP.BUFFERS + 4 * 7: 0x2f0000}
    for i in range(32):
        initial[a + 4 * i] = bits(91.0 if i == 31 else -0.1)
    mem = Mem(initial.get)
    P._signatures(Prog("run", mem=mem, fast=False), L)
    writes = [k for k in mem.w if P.INJ_BASE <= k < P.INJ_BASE + 16 * 128]
    if queued and fx:
        assert writes == [a + 4 * i for i in range(32)]
        assert 63.9998 < flt(mem.get(a + 124)) < 64
        assert math.isclose(flt(mem.get(a)) / flt(mem.get(a + 124)), -0.1 / 91, rel_tol=6e-7)
    else:
        assert not writes and mem.get(a + 124) == bits(91.0)


def test_opposing_sources_cancel_before_any_range_handling():
    t, v = 8, 5
    a = P.injection_address(t)
    base = {L.X["u"]: t, L.X["fxm"]: 1 << t, L.X["vt0"] + 4 * v: t + 1, L.A["NEW"] + 4 * t: v,
            P.TRACKS + P.TRACK_STRIDE * v + P.TRACK_VOL: bits(0.7385)}
    mem = Mem(base.get)
    for src, level in [(0, 0.87), (1, -0.87)]:
        mem.put(L.X["c"], src)
        for i in range(64):
            mem.put(P.LANES + 256 * src + 4 * i, bits(level))
        P._route_out(Prog("run", mem=mem, fast=False), L)
        if src == 0:
            assert flt(mem.get(a)) > 64
    assert mem.get(L.X["injm"]) == 1 << t
    P._signatures(Prog("run", mem=mem, fast=False), L)
    assert all(flt(mem.get(a + 4 * i)) == 0 for i in range(32))
