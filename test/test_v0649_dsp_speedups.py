"""v0.649 DSP speed-ups (docs/dsp-speedups-v0649.md): the same words out, fewer instructions.

Synthetic memories, as test_bug06_oneshot_dsp.py; the SHARC runner holds the assembled code to
these models, and the old-against-new comparison of whole voices is in the speed-up notes.
"""
import random

import pytest

from dnfw.perc.dsl import Mem, Prog, bits
from dnfw.sampler import program as P


def layout():
    return P.Layout(0x1000, 0x2000, 0x100000, 0x3000, 0x4000, 0x6000)


@pytest.mark.parametrize("seed", range(4), ids=lambda s: f"v0649-decimator-l1-{s}")
def test_decimator_from_its_l1_copy_is_the_ddr_one(seed):
    """render copies c0..c3 to C['dc0'..'dc3'] once a block; the decimator reading that copy
    gives the outputs and state the DDR table gives, word for word"""
    L = layout()
    rng = random.Random(seed)
    coef = [bits(rng.uniform(-0.5, 0.5)) for _ in range(4)]
    words = {L.dec + 4 * k: bits(rng.uniform(-0.2, 0.2)) for k in range(12)}
    words.update({L.T["decim"] + 4 * k: c for k, c in enumerate(coef)})
    ddr_mem, l1_mem = Mem(dict(words).get), Mem(dict(words).get)
    for k in range(4):                                   # what render() does each block
        l1_mem.put(L.C[f"dc{k}"], coef[k])
    for block in range(64):
        for key in ("x", "y"):
            value = bits(rng.uniform(-0.9, 0.9))
            ddr_mem.put(L.C[key], value)
            l1_mem.put(L.C[key], value)
        out = []
        for mem, src in ((ddr_mem, None), (l1_mem, L.C["dc0"])):
            p = Prog("run", mem=mem)
            p.i[5] = L.dec
            P._decimate(p, L, "x", "y", 0, coef=src)
            out.append((p.r[0], tuple(mem.get(L.dec + 4 * k) for k in range(12)), p.steps))
        assert out[0] == out[1], f"seed={seed} block={block}"


def test_dsl_increment_decrement_and_conditional_increment():
    p = Prog("run")
    p.r[3] = 7
    p.inc(3)
    assert p.r[3] == 8
    p.dec(3)
    p.dec(3)
    assert p.r[3] == 6
    p.r[1], p.r[2], p.r[8] = 5, 9, 0
    p.if_inc(1, "LT", 2, 8)                              # 5 < 9: counted
    p.if_inc(2, "LT", 1, 8)                              # 9 < 5: not
    assert p.r[8] == 1
    p.r[12] = 0x1234
    p.if_inc(1, "LT", 2, 8)
    assert p.r[12] == 0x1234, "R12 is left as it was"
    e = Prog("emit")
    e.inc(4)
    e.dec(5)
    e.if_inc(6, "LT", 7, 8)
    text = "\n".join(e.lines)
    for want in ("R4 = R4 + 1;", "R5 = R5 - 1;", "COMP(R6, R7);", "IF LT R8 = R8 + 1;"):
        assert want in text


def test_loop_step_down_off_for_the_effects():
    """FAST off (mfx2, mfx: D-TIM's code among them) keeps v0.648's two-instruction step"""
    for fast, want in ((True, ["R0 = R0 - 1;"]), (False, ["R12 = ", "R0 = R0 - R12;"])):
        p = Prog("emit", fast=fast)
        p.loop(0x2000, 4, lambda: p.iconst(1, 0))
        text = "\n".join(p.lines)
        for w in want:
            assert w in text, (fast, w, text)
