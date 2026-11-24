"""The Monomachine's FLANGER (machine 19, P:$144E9A), ported like chorus.py (one MnM block a call).

research/mnmfx/flanger_ref.py (bit-exact with the MnM's DSP emulator) in float, rate-scaled
(research/mnmfx/port_flanger.py the float reference): one voice a channel, L's and R's LFOs at
+-WID's angle (B s + A c, B s - A c), the base -(1021/128 DEL + 3), the depth DEP x -(base + 2);
the lines written for the whole block first: dry + 0.99 clamp((FB - 64)/63) x the unswept delay
(the new base, linear); then the swept reads, 4-point Lagrange at tap + 1; wet 0.707 (dry + swept);
out = (1 - MIX) dry + MIX wet.
"""
from __future__ import annotations

import math

from ..perc.dsl import Prog
from .chorus import LEVEL, MNM_RATE, KSMOOTH, _floor, _sincos, scale

N = 8192                    # the ring a channel (4458 words of history at 48 kHz); + 3 guard words
S = {"kind": 0, "wp": 1, "c": 2, "s": 3, "x1": 4, "base": 5, "dep": 6, "depth": 7, "wid": 8, "A": 9,
     "B": 10, "count": 13}
C_NAMES = (["P0", "P1", "P2", "P3", "P4", "P5", "P6", "P7"] + ["w", "A", "dA", "B", "dB", "dn", "ddn", "pos", "step", "gfb", "M", "dryg", "fz", "bi", "bf",
           "wp0", "wpn", "lineL", "lineR", "t1", "lfoL", "lfoR"])


class Layout:
    def __init__(self, scratch: int, rate: float = 48000.0, chans: int = 2, level: float = LEVEL):
        self.C = {n: scratch + 4 * i for i, n in enumerate(C_NAMES)}
        self.r = rate / MNM_RATE
        self.k = 1.0 - (1.0 - KSMOOTH) ** (1.0 / self.r)
        self.chans, self.level = chans, level           # v0.638 (dnfw.mfx2.chorus.Layout)


def base_target(r: float):
    """(a, b): the base's target = a DEL + b (samples at rate r). At the MnM's rate the chip's floor
    is applied in prepare()."""
    return -1021.0 / 128.0 * r, -3.0 * r


def prepare(p: Prog, L: Layout) -> None:
    C, r, k = L.C, L.r, L.k
    p.ldi(0, S["count"], 2)
    p.iconst(12, 128)

    def counting():
        p.iconst(12, 1)
        p.ldi(8, S["count"], 2)
        p.iop(8, 8, "+", 12)
        p.sti(S["count"], 2, 8)
        p.fconst(0, 0.0)
        p.st(C["fz"], 0)
    p.if_(0, "LT", 12, counting, lambda: (p.fconst(0, 1.0), p.st(C["fz"], 0)), kind="i")
    p.ld(0, C["P2"])
    p.fop(0, 0, "*", 0)
    p.fconst(1, 0x9566 / 16384.0)
    p.fop(0, 0, "*", 1)
    _floor(p, 0, 0, 1, 2)
    p.fconst(1, 2.0 ** -23 / r)
    p.fop(0, 0, "*", 1)
    p.st(C["w"], 0, "the LFO's increment")
    p.ld(0, C["P5"])
    p.fconst(1, 1.0 / 128.0)
    p.fop(0, 0, "*", 1)
    p.ldi(1, S["wid"], 2)
    p.fop(0, 0, "-", 1)
    p.fconst(2, k)
    p.fop(0, 0, "*", 2)
    p.fop(1, 1, "+", 0)
    p.sti(S["wid"], 2, 1)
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
    # the base: the chip's top-word smoothing
    a, b = base_target(r)
    p.ld(0, C["P0"])
    p.fconst(1, a)
    p.fop(0, 0, "*", 1)
    if r == 1.0:
        _floor(p, 0, 0, 1, 2)
    p.fconst(1, b)
    p.fop(6, 0, "+", 1, "the target")
    p.ldi(7, S["base"], 2)
    _floor(p, 0, 7, 0, 1)
    p.fop(6, 6, "-", 0)
    p.fconst(0, k)
    p.fop(6, 6, "*", 0)
    p.fop(8, 7, "+", 6, "the new base")
    p.sti(S["base"], 2, 8)
    p.st(C["pos"], 7)
    p.fop(0, 8, "-", 7)
    p.fconst(1, 1.0 / 16)
    p.fop(0, 0, "*", 1)
    p.fconst(1, 1.0)
    p.fop(0, 0, "+", 1)
    p.st(C["step"], 0)
    _floor(p, 9, 8, 0, 1)
    p.fop(0, 8, "-", 9)
    p.st(C["bf"], 0, "the feedback tap's fraction")
    p.trunc(0, 9)
    p.st(C["bi"], 0, "... and its whole samples")
    # DEP; the depth DEP x -(base + 2 r)
    p.ld(0, C["P1"])
    p.fconst(1, 1.0 / 128.0)
    p.fop(0, 0, "*", 1)
    p.ldi(1, S["dep"], 2)
    p.fop(0, 0, "-", 1)
    p.fconst(2, k)
    p.fop(0, 0, "*", 2)
    p.fop(1, 1, "+", 0)
    p.sti(S["dep"], 2, 1)
    p.fconst(0, 2.0 * r)
    p.fop(0, 8, "+", 0)
    p.fop(0, 1, "*", 0)
    p.fconst(1, 0.0)
    p.fop(0, 1, "-", 0)
    p.ldi(1, S["depth"], 2)
    p.st(C["dn"], 1)
    p.sti(S["depth"], 2, 0)
    p.fop(0, 0, "-", 1)
    p.fconst(1, 1.0 / 16)
    p.fop(0, 0, "*", 1)
    p.st(C["ddn"], 0)
    # FB: 0.99 clamp((FB - 64)/63, +-1), heard once the fade is over; MIX
    p.ld(0, C["P4"])
    p.fconst(1, -64.0)
    p.fop(0, 0, "+", 1)
    p.fconst(1, 1.0 / 63.0)
    p.fop(0, 0, "*", 1)
    p.fconst(1, 1.0)
    p.fop(0, 0, "MIN", 1)
    p.fconst(1, -1.0)
    p.fop(0, 0, "MAX", 1)
    p.fconst(1, 0.99)
    p.fop(0, 0, "*", 1)
    p.ld(1, C["fz"])
    p.fop(0, 0, "*", 1)
    p.st(C["gfb"], 0)
    p.ld(0, C["P3"])
    p.fconst(1, 1.0 / 128.0)
    p.fop(0, 0, "*", 1)
    p.st(C["M"], 0)
    p.fconst(1, 1.0)
    p.fop(1, 1, "-", 0)
    p.st(C["dryg"], 1)


def _addr(p: Prog, L: Layout, line: str, d: int, i: int) -> None:
    """Id = the byte address of word (Ri & (N - 1)) of LINE. Clobbers R8, R9, Ri."""
    p.iconst(9, N - 1)
    p.iop(i, i, "AND", 9)
    p.lsh(i, i, 2)
    p.ld(8, L.C[line])
    p.iop(i, 8, "+", i)
    p.seti(d, i)


def write_sample(p: Prog, L: Layout) -> None:
    """The lines' sample n (C wpn = wp + n): dry + gfb x the unswept tap. I0 at the track's L sample."""
    C = L.C
    for line, off in (("lineL", 0), ("lineR", 32))[:L.chans]:
        p.ld(8, C["wpn"])
        p.ld(3, C["bi"])
        p.iop(3, 8, "+", 3)
        _addr(p, L, line, 1, 3)
        p.ldi(4, 0, 1)
        p.ldi(5, 1, 1)
        p.fop(5, 5, "-", 4)
        p.ld(2, C["bf"])
        p.fop(5, 5, "*", 2)
        p.fop(4, 4, "+", 5, "the unswept tap")
        p.ld(2, C["gfb"])
        p.fop(4, 4, "*", 2)
        p.ldi(3, off, 0)
        scale(p, 3, 1.0 / L.level, 2, "dry")
        p.fop(4, 4, "+", 3)
        p.fconst(2, 1.0)
        p.fop(4, 4, "MIN", 2)
        p.fconst(2, -1.0)
        p.fop(4, 4, "MAX", 2)
        p.ld(8, C["wpn"])
        p.ipass(3, 8)
        _addr(p, L, line, 1, 3)
        p.sti(0, 1, 4)
        p.ld(8, C["wpn"])
        p.iconst(9, N - 1)
        p.iop(3, 8, "AND", 9)
        p.iconst(9, 3)
        p.if_(3, "LT", 9, lambda: (p.iconst(9, 4 * N), p.ld(8, C[line]), p.iop(8, 8, "+", 9),
                                   p.lsh(3, 3, 2), p.iop(8, 8, "+", 3), p.seti(1, 8), p.sti(0, 1, 4)),
              kind="i")


def read_sample(p: Prog, L: Layout) -> None:
    """The swept reads, the wet, the output, for sample n. F13 F14 F15 the LFO."""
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
    for line, lfo, off in (("lineL", "lfoL", 0), ("lineR", "lfoR", 32))[:L.chans]:
        p.ld(6, C[lfo])
        p.ld(4, C["dn"])
        p.fop(2, 6, "*", 4)
        p.ld(4, C["pos"])
        p.fop(2, 2, "+", 4)
        p.fconst(3, float(N))
        p.fop(2, 2, "+", 3)
        p.trunc(3, 2)
        p.iconst(4, 0)
        p.float_(4, 3, 4)
        p.fop(2, 2, "-", 4, "f")
        p.ld(8, C["wp0"])
        p.iop(3, 8, "+", 3)
        _addr(p, L, line, 1, 3)
        # the Lagrange weights at f (nodes -1, 0, 1, 2)
        p.fop(4, 2, "*", 2, "f^2")
        p.fop(5, 4, "*", 2, "f^3")
        p.fconst(0, 0.5)
        p.fop(6, 4, "*", 0, "f^2/2")
        p.fconst(0, 1.0 / 6.0)
        p.fop(7, 5, "*", 0, "f^3/6")
        p.fop(8, 2, "*", 0, "f/6")
        # w3 = f^3/6 - f/6
        p.fop(9, 7, "-", 8)
        p.ldi(10, 3, 1)
        p.fop(9, 9, "*", 10)
        # w0 = -f^3/6 + f^2/2 - f/3
        p.fop(10, 6, "-", 7)
        p.fop(10, 10, "-", 8)
        p.fop(10, 10, "-", 8)
        p.ldi(0, 0, 1)
        p.fop(10, 10, "*", 0)
        p.fop(9, 9, "+", 10)
        # w2 = -f^3/2 + f^2/2 + f
        p.fop(10, 7, "+", 7)
        p.fop(10, 10, "+", 7)
        p.fop(10, 6, "-", 10)
        p.fop(10, 10, "+", 2)
        p.ldi(0, 2, 1)
        p.fop(10, 10, "*", 0)
        p.fop(9, 9, "+", 10)
        # w1 = f^3/2 - f^2 - f/2 + 1
        p.fop(10, 7, "+", 7)
        p.fop(10, 10, "+", 7)
        p.fop(10, 10, "-", 4)
        p.fconst(0, 0.5)
        p.fop(0, 2, "*", 0)
        p.fop(10, 10, "-", 0)
        p.fconst(0, 1.0)
        p.fop(10, 10, "+", 0)
        p.ldi(0, 1, 1)
        p.fop(10, 10, "*", 0)
        p.fop(9, 9, "+", 10, "the swept sample")
        p.fconst(0, 1.0)
        p.fop(9, 9, "MIN", 0)
        p.fconst(0, -1.0)
        p.fop(9, 9, "MAX", 0)
        p.ldi(3, off, 0)
        scale(p, 3, 1.0 / L.level, 0, "dry")
        p.ld(0, C["fz"])
        p.fop(0, 0, "*", 3)
        p.fop(9, 9, "+", 0)
        p.fconst(0, 0.70710678)
        p.fop(9, 9, "*", 0, "the wet")
        p.fconst(0, 1.0)
        p.fop(9, 9, "MIN", 0)
        p.fconst(0, -1.0)
        p.fop(9, 9, "MAX", 0)
        p.ld(0, C["M"])
        p.fop(9, 9, "*", 0)
        p.ld(0, C["dryg"])
        p.fop(3, 3, "*", 0)
        p.fop(9, 9, "+", 3)
        scale(p, 9, L.level, 0)
        p.sti(off, 0, 9)
    p.ld(0, C["pos"])
    p.ld(1, C["step"])
    p.fop(0, 0, "+", 1)
    p.st(C["pos"], 0)
    p.ld(0, C["dn"])
    p.ld(1, C["ddn"])
    p.fop(0, 0, "+", 1)
    p.st(C["dn"], 0)


def _next(p: Prog, L: Layout) -> None:
    C = L.C
    p.ld(8, C["wpn"])
    p.iconst(12, 1)
    p.iop(8, 8, "+", 12)
    p.st(C["wpn"], 8)
    p.ld(8, C["t1"])
    p.iconst(12, 4)
    p.iop(8, 8, "+", 12)
    p.st(C["t1"], 8)
    p.seti(0, 8)


def block(p: Prog, L: Layout) -> None:
    C = L.C
    prepare(p, L)
    p.ldi(8, S["wp"], 2)
    p.st(C["wp0"], 8)
    p.st(C["wpn"], 8)
    p.e("R8 = I0;")
    if p.run:
        p.r[8] = p.i[0]
    p.st(C["t1"], 8)
    p.st(C["P7"], 8, "the track's first sample (P7, INP, is not read here)")
    p.loop_r(11, 16, lambda: (write_sample(p, L), _next(p, L)))
    p.ld(8, C["P7"])
    p.st(C["t1"], 8)
    p.seti(0, 8)
    p.ldi(13, S["c"], 2)
    p.ldi(14, S["s"], 2)
    p.ldi(15, S["x1"], 2)
    p.loop_r(11, 16, lambda: (read_sample(p, L), _next(p, L)))
    p.sti(S["c"], 2, 13)
    p.sti(S["s"], 2, 14)
    p.sti(S["x1"], 2, 15)
    p.ld(8, C["wp0"])
    p.iconst(12, 16)
    p.iop(8, 8, "+", 12)
    p.iconst(9, N - 1)
    p.iop(8, 8, "AND", 9)
    p.sti(S["wp"], 2, 8)
