"""The Monomachine's PHASER (machine 18, P:$145045), ported like chorus.py (one MnM block a call).

research/mnmfx/phaser_ref.py (bit-exact with the MnM's DSP emulator) in float: six first-order
all-passes in series a channel, out_j = in_j[n-1] + a (in_j - out_j[n-1]), one coefficient a sample,
a = clamp(lfo x DEP (1 - |c|) + c, +-1), c = 2 (CNTR - 1/2) (CNTR, DEP smoothed a block), L's and R's
LFOs at +-WID's angle; the first stage hears dry + fb x the last stage's last output, fb = (FB - 64)/64
ramped over the block; wet 0.707 (dry + chain); out = (1 - MIX) dry + MIX wet.

At 48 kHz the coefficient goes through WARP_48K, a polynomial holding each all-pass's phase curve to
the chip's in Hz (the notches within 4 %); at other rates the 90-degree rule.
"""
from __future__ import annotations

import math

from ..perc.dsl import Prog
from .chorus import LEVEL, MNM_RATE, KSMOOTH, _floor, _sincos, scale

S = {"kind": 0, "c": 2, "s": 3, "x1": 4, "cntr": 5, "dep": 6, "depth": 7, "wid": 8, "A": 9, "B": 10,
     "fb": 11, "stL": 16, "stR": 24}          # each channel's 7 words: in_1[n-1], out_1..6[n-1]
C_NAMES = (["P0", "P1", "P2", "P3", "P4", "P5", "P6", "P7"] + ["w", "A", "dA", "B", "dB", "cx", "dn", "ddn", "fbn", "dfb", "M", "dryg", "t1", "lfoL", "lfoR"])


# a -> a' at 48 kHz (research/mnmfx/warpfit2.py): each all-pass's phase curve held to the chip's in Hz
# (least squares over -20..-170 degrees, f < 20 kHz), a degree-9 fit (weight 1 below a = 0.78, 0.05
# above: those all-passes turn past -20 degrees only above 20 kHz). The phaser's notches (each stage at
# -30, -90, -150 degrees) then land within 4 % of the chip's in Hz (the 90-degree rule alone: up to 19 %)
WARP_48K = [-0.05742691847549197, 0.971433248338165, 0.05170353933100544, 0.02281432976309613,
            -0.1528760973768452, -0.12686922028785716, 0.4387581662420154, 0.36958274268025115,
            -0.378566884980982, -0.3361342774089095]


def warp_poly(rate: float, deg: int = 9) -> list[float]:
    """the power-series coefficients (lowest first) of a -> a' at RATE; [0, 1] at the MnM's"""
    r = rate / MNM_RATE
    if r == 1.0:
        return [0.0, 1.0]
    if rate == 48000.0:
        return list(WARP_48K)
    import numpy as np          # only here: the build (48 kHz) never needs it, so the in-browser patcher runs without it
    a = np.linspace(-0.9999, 0.9999, 20001)
    t2 = np.tan(np.arctan((1 + a) / (1 - a)) / r)
    c = np.polynomial.chebyshev.chebfit(a, (t2 - 1) / (t2 + 1), deg)
    return [float(x) for x in np.polynomial.chebyshev.cheb2poly(c)]


class Layout:
    def __init__(self, scratch: int, rate: float = 48000.0, chans: int = 2, level: float = LEVEL):
        self.C = {n: scratch + 4 * i for i, n in enumerate(C_NAMES)}
        self.r = rate / MNM_RATE
        self.k = 1.0 - (1.0 - KSMOOTH) ** (1.0 / self.r)
        self.warp = warp_poly(rate)
        self.chans, self.level = chans, level           # v0.638 (dnfw.mfx2.chorus.Layout)


def _smooth(p: Prog, L: Layout, param: str, word: str, d: int) -> None:
    """state WORD += k (PARAM/128 - WORD); Fd = the new value. Clobbers F0..F2."""
    p.ld(0, L.C[param])
    p.fconst(1, 1.0 / 128.0)
    p.fop(0, 0, "*", 1)
    p.ldi(1, S[word], 2)
    p.fop(0, 0, "-", 1)
    p.fconst(2, L.k)
    p.fop(0, 0, "*", 2)
    p.fop(d, 1, "+", 0)
    p.sti(S[word], 2, d)


def prepare(p: Prog, L: Layout) -> None:
    C, r = L.C, L.r
    p.ld(0, C["P2"])
    p.fop(0, 0, "*", 0)
    p.fconst(1, 0x9566 / 16384.0)
    p.fop(0, 0, "*", 1)
    _floor(p, 0, 0, 1, 2)
    p.fconst(1, 2.0 ** -23 / r)
    p.fop(0, 0, "*", 1)
    p.st(C["w"], 0)
    _smooth(p, L, "P5", "wid", 1)
    p.fconst(0, 2048.0)
    p.fop(1, 1, "*", 0)
    _floor(p, 6, 1, 2, 3)
    p.fconst(0, 2 * math.pi / 8192)
    p.fop(6, 6, "*", 0)
    _sincos(p, 6, 7, 8)
    p.fconst(5, 1.0 / 16)
    for nm, new in (("A", 7), ("B", 8)):
        p.ldi(0, S[nm], 2)
        p.st(C[nm], 0)
        p.fop(1, new, "-", 0)
        p.fop(1, 1, "*", 5)
        p.st(C["d" + nm], 1)
        p.sti(S[nm], 2, new)
    # the centre, bipolar; the depth DEP (1 - |c|), ramped
    _smooth(p, L, "P0", "cntr", 6)
    p.fconst(0, -0.5)
    p.fop(6, 6, "+", 0)
    p.fop(6, 6, "+", 6)
    p.st(C["cx"], 6)
    _smooth(p, L, "P1", "dep", 7)
    p.fconst(0, 0.0)
    p.fop(1, 0, "-", 6)
    p.fop(1, 1, "MAX", 6, "|c|")
    p.fconst(0, 1.0)
    p.fop(1, 0, "-", 1)
    p.fop(7, 7, "*", 1, "the new depth")
    p.ldi(1, S["depth"], 2)
    p.st(C["dn"], 1)
    p.sti(S["depth"], 2, 7)
    p.fop(0, 7, "-", 1)
    p.fconst(1, 1.0 / 16)
    p.fop(0, 0, "*", 1)
    p.st(C["ddn"], 0)
    # FB: (FB - 64)/64, ramped
    p.ld(0, C["P4"])
    p.fconst(1, -64.0)
    p.fop(0, 0, "+", 1)
    p.fconst(1, 1.0 / 64.0)
    p.fop(0, 0, "*", 1)
    p.ldi(1, S["fb"], 2)
    p.st(C["fbn"], 1)
    p.sti(S["fb"], 2, 0)
    p.fop(0, 0, "-", 1)
    p.fconst(1, 1.0 / 16)
    p.fop(0, 0, "*", 1)
    p.st(C["dfb"], 0)
    p.ld(0, C["P3"])
    p.fconst(1, 1.0 / 128.0)
    p.fop(0, 0, "*", 1)
    p.st(C["M"], 0)
    p.fconst(1, 1.0)
    p.fop(1, 1, "-", 0)
    p.st(C["dryg"], 1)


def sample(p: Prog, L: Layout) -> None:
    C = L.C
    p.fpass(6, 14, "s")
    p.fpass(7, 13, "c")
    p.ld(2, C["w"])
    p.fop(3, 15, "*", 2)
    p.fop(14, 14, "-", 3)
    p.fpass(15, 13)
    p.fop(3, 6, "*", 2)
    p.fop(13, 13, "+", 3)
    p.fconst(2, 1.0)
    p.fop(13, 13, "MIN", 2)
    p.fop(14, 14, "MIN", 2)
    p.fconst(2, -1.0)
    p.fop(13, 13, "MAX", 2)
    p.fop(14, 14, "MAX", 2)
    p.ld(2, C["A"])
    p.ld(3, C["B"])
    p.fop(8, 3, "*", 6)
    p.fop(4, 2, "*", 7)
    p.fop(9, 8, "+", 4)
    p.st(C["lfoL"], 9)
    if L.chans == 2:
        p.fop(9, 8, "-", 4)
        p.st(C["lfoR"], 9)
    p.ld(4, C["dA"])
    p.fop(2, 2, "+", 4)
    p.st(C["A"], 2)
    p.ld(4, C["dB"])
    p.fop(3, 3, "+", 4)
    p.st(C["B"], 3)
    for lfo, st, off in (("lfoL", "stL", 0), ("lfoR", "stR", 32))[:L.chans]:
        # the coefficient
        p.ld(0, C[lfo])
        p.ld(1, C["dn"])
        p.fop(0, 0, "*", 1)
        p.ld(1, C["cx"])
        p.fop(0, 0, "+", 1)
        p.fconst(1, 1.0)
        p.fop(0, 0, "MIN", 1)
        p.fconst(1, -1.0)
        p.fop(0, 0, "MAX", 1)
        if L.warp != [0.0, 1.0]:
            p.fconst(1, L.warp[-1])
            for c in reversed(L.warp[:-1]):
                p.fop(1, 1, "*", 0)
                p.fconst(2, c)
                p.fop(1, 1, "+", 2)
            p.fpass(0, 1, "warped to keep the Hz")
        # the first stage's input: dry + fb x out_6[n-1], held to +-1
        p.ldi(3, off, 0)
        scale(p, 3, 1.0 / L.level, 1, "dry")
        p.ldi(4, S[st] + 6, 2)
        p.ld(1, C["fbn"])
        p.fop(4, 4, "*", 1)
        p.fop(4, 4, "+", 3)
        p.fconst(1, 1.0)
        p.fop(4, 4, "MIN", 1)
        p.fconst(1, -1.0)
        p.fop(4, 4, "MAX", 1, "v")
        # six stages: F4 the stage's input, F5 its last input
        p.ldi(5, S[st], 2)
        p.sti(S[st], 2, 4)
        p.e("R8 = I2;")
        if p.run:
            p.r[8] = p.i[2]
        p.iconst(12, 4 * (S[st] + 1))
        p.iop(8, 8, "+", 12)
        p.seti(1, 8, "out_1[n-1]")
        p.fconst(9, 1.0)
        p.fconst(10, -1.0)

        def stage():
            p.ldi(6, 0, 1, "out_j[n-1]")
            p.fop(7, 4, "-", 6)
            p.fop(7, 7, "*", 0)
            p.fop(7, 7, "+", 5)
            p.fop(7, 7, "MIN", 9)
            p.fop(7, 7, "MAX", 10)
            p.stpost(1, 7)
            p.fpass(5, 6)
            p.fpass(4, 7)
        p.loop_r(8, 6, stage, one=12)
        # wet, out
        p.fop(4, 4, "+", 3)
        p.fconst(1, 0.70710678)
        p.fop(4, 4, "*", 1)
        p.fconst(1, 1.0)
        p.fop(4, 4, "MIN", 1)
        p.fconst(1, -1.0)
        p.fop(4, 4, "MAX", 1)
        p.ld(1, C["M"])
        p.fop(4, 4, "*", 1)
        p.ld(1, C["dryg"])
        p.fop(3, 3, "*", 1)
        p.fop(4, 4, "+", 3)
        scale(p, 4, L.level, 1)
        p.sti(off, 0, 4)
    for v, dv in (("dn", "ddn"), ("fbn", "dfb")):
        p.ld(0, C[v])
        p.ld(1, C[dv])
        p.fop(0, 0, "+", 1)
        p.st(C[v], 0)
    p.ld(8, C["t1"])
    p.iconst(12, 4)
    p.iop(8, 8, "+", 12)
    p.st(C["t1"], 8)
    p.seti(0, 8)


def block(p: Prog, L: Layout) -> None:
    C = L.C
    prepare(p, L)
    p.e("R8 = I0;")
    if p.run:
        p.r[8] = p.i[0]
    p.st(C["t1"], 8)
    p.ldi(13, S["c"], 2)
    p.ldi(14, S["s"], 2)
    p.ldi(15, S["x1"], 2)
    p.loop_r(11, 16, lambda: sample(p, L))
    p.sti(S["c"], 2, 13)
    p.sti(S["s"], 2, 14)
    p.sti(S["x1"], 2, 15)
