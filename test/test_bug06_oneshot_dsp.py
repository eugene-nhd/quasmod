"""BUG-06: bit identity and fewer interpreted instructions.

Synthetic coefficient/sample memories isolate the readers from firmware fixtures.
The existing sampler/SHARC suites still check actual DT2 coefficients and timing.
"""
import random

import pytest

from dnfw.perc.dsl import Mem, Prog, bits
from dnfw.sampler import program as P
from .v0647_reference.sampler_decimate import _decimate as old_decimate
from .v0647_reference.sampler_tick import _tick as old_tick


def layout():
    return P.Layout(0x1000, 0x2000, 0x100000, 0x3000, 0x4000, 0x6000)


@pytest.mark.parametrize("seed", range(8), ids=lambda s: f"BUG-06-decimator-{s}")
def test_decimator_state_output_and_cost(seed):
    L = layout()
    rng = random.Random(seed)
    words = {L.dec + 4*k: bits(rng.uniform(-0.2, 0.2)) for k in range(12)}
    words.update({L.T["decim"] + 4*k: bits(v)
                  for k, v in enumerate((0.1, -0.2, 0.3, -0.4))})
    old_mem, new_mem = Mem(words.get), Mem(words.get)
    for block in range(96):
        for key in ("x", "y"):
            value = bits(rng.uniform(-0.9, 0.9))
            old_mem.put(L.C[key], value)
            new_mem.put(L.C[key], value)
        results = []
        for fn, mem in ((old_decimate, old_mem), (P._decimate, new_mem)):
            p = Prog("run", mem=mem)
            p.i[5] = L.dec
            p.r[4], p.r[15] = 0x12345678, 0x87654321
            fn(p, L, "x", "y", 0)
            results.append((p.r[0], tuple(mem.get(L.dec+4*k) for k in range(12)), p.steps))
            assert (p.r[4], p.r[15], p.i[5]) == (0x12345678, 0x87654321, L.dec), "BUG-06 live registers"
        assert results[0][:2] == results[1][:2], f"BUG-06 state/output seed={seed} block={block}"
        assert results[1][2] < results[0][2], "BUG-06 decimator must actually execute fewer instructions"


@pytest.mark.parametrize("fmt", (0, 1), ids=("BUG-06-f32", "BUG-06-i16"))
@pytest.mark.parametrize("mode", (1, 2), ids=("reverse-loop", "forward-loop"))
@pytest.mark.parametrize("pos", (2, 3, 4, 5, 6, 7, 8))
@pytest.mark.parametrize("fraction", (0.0, 0.125, 0.5, 255/256))
def test_loop_boundary_taps_identical_and_cheaper(fmt, mode, pos, fraction):
    L = layout()
    words = {L.state+4*P.V[k]: v for k, v in dict(
        pos=pos, frac=bits(fraction), base=0x8000, mode=mode, fmt=fmt).items()}
    words[L.C["b"]], words[L.C["c"]] = 2, 9
    # Nonuniform signed coefficients expose tap order and wrap mistakes.
    for row in range(P.POLY_ROWS):
        for tap in range(P.POLY_TAPS):
            words[L.T["poly"] + 4*(row*P.POLY_TAPS+tap)] = bits((tap-2.5)*(row+1)/4096)
    for k in range(12):
        words[0x8000+4*k] = bits((k-6)/16) if fmt == 0 else ((k*2719)&0xffff) | (((k*7919)&0xffff)<<16)
    got = []
    for fn in (old_tick, P._tick):
        mem = Mem(words.get)
        p = Prog("run", mem=mem)
        p.i[2] = L.state  # v()/vs() use I2 for the voice record.
        fn(p, L)
        got.append((p.r[7], p.steps))
    assert got[0][0] == got[1][0], "BUG-06 loop-boundary interpolator output changed"
    wraps = (pos-5 < 2) if mode == 1 else (pos+5 >= 9)
    if wraps:
        assert got[1][1] < got[0][1], "BUG-06 wrapping taps must read fmt only once"
    else:
        # stereo lane speed-ups (2026-12-19): the fast path asks the frames' cache first (program._cached), a
        # few instructions that save its six DDR reads when the cache holds the frames (here: no cache, CN 0)
        assert got[0][1] < got[1][1] <= got[0][1] + 16, "BUG-06 fast-path cost: the old one and the cache's check"
