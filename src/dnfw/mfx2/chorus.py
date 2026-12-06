"""The Monomachine's CHORUS (machine 15, P:$14767B), ported: one MnM block (16 stereo samples) a call,
written once on a `dnfw.perc.dsl.Prog` (the SHARC code in emit mode, its exact model in run mode).

The algorithm is research/mnmfx/chorus_ref.py's (held to the MnM's DSP emulator at 107..125 dB), in
float, with every time constant rescaled to RATE (docs/v0636-mnm-fx-port.md 3): three voices a channel
on one quadrature LFO (0, +120, -120 degrees), R's LFO rotated by WID's angle, the delay DEL with depth
DEP x DEL, linear interpolation, the wet averaged, a one-pole low pass (LP) in the feedback path,
the line fed g_in in + g_fb LP(wet), g_fb = -(FB + 0.0077), g_in = (1 - g_fb)/2; out = (1 - MIX) dry + MIX wet.

The DN2 LP also filters the audible wet signal below 127, using that same filter's
current output. This makes LP work when feedback is zero. At 127 the output keeps
the original unfiltered wet words; the dry signal and feedback calculation stay
unchanged at every setting.

Registers: F13 F14 F15 the LFO (c, s, the lagged c) through the sample loop, R11 its count, I0 the
track's L half (R at +32 words), I2 the state; R12 scratch for constants. Everything else in scratch.
"""
from __future__ import annotations

import math

from ..perc.dsl import Prog, f32

MNM_RATE = 44100.0
N = 4096                    # the ring (words) a channel, a power of two; + a guard word
KSMOOTH = 0x28F5C / 2 ** 23  # the chip's per-block smoothing (0.02)
LEVEL = 11.6266             # a voice's +-1 enters TRACK_BUF x this (stock's sum gain 0x413a068e)

# state words (I2)
S = {"kind": 0, "wp": 1, "c": 2, "s": 3, "x1": 4, "base": 5, "dep": 6, "depth": 7, "wid": 8, "A": 9,
     "B": 10, "lpL": 11, "lpR": 12, "count": 13}
STATE_WORDS = 16
# scratch words (absolute): the block's constants and running values
C_NAMES = (["P0", "P1", "P2", "P3", "P4", "P5", "P6", "P7"] + ["w", "A", "dA", "B", "dB", "dn", "ddn", "pos", "step", "kk", "gfb", "gin", "M", "dryg",
           "fade3", "sumL", "sumR", "wp0", "v0", "v1", "v2", "v3", "v4", "v5", "lineL", "lineR", "wpn", "lpo",
           "t0", "t1"])


class Layout:
    def __init__(self, scratch: int, lpk: int, rate: float = 48000.0, chans: int = 2, level: float = LEVEL):
        self.C = {n: scratch + 4 * i for i, n in enumerate(C_NAMES)}
        self.lpk = lpk                          # 128 float32: LP's one-pole coefficients at RATE
        self.r = rate / MNM_RATE
        self.k = 1.0 - (1.0 - KSMOOTH) ** (1.0 / self.r)
        # v0.638: the filter slot runs each effect on one voice's mono block (chans 1: L's code only,
        # the same instructions in the same order, so L's words are the stereo run's with L = R), at the
        # voice's own level (1: no scaling instructions at all)
        self.chans, self.level = chans, level


def scale(p: Prog, r: int, k: float, t: int, note: str = "") -> None:
    """Fr = Fr x K, none when K is 1 (v0.638: the filter slot's level). Clobbers F(t)."""
    if k == 1.0:
        return
    p.fconst(t, k)
    p.fop(r, r, "*", t, note)


def lpk_table(rate: float, words) -> list[float]:
    """LP's coefficients (the MnM's table x:$144AC7) rescaled to RATE"""
    r = rate / MNM_RATE
    return [f32(1.0 - (1.0 - (w if w < 0x800000 else w - (1 << 24)) / 2 ** 23) ** (1.0 / r)) for w in words]


def _floor(p: Prog, d: int, a: int, t0: int, t1: int) -> None:
    """Fd = floor(Fa) (Fa any sign). Clobbers R/F t0, t1 (neither may be A)."""
    assert a not in (t0, t1)
    p.trunc(t0, a)
    p.iconst(t1, 0)
    p.float_(t1, t0, t1)
    p.if_(t1, "GT", a, lambda: (p.fconst(t0, 1.0), p.fop(t1, t1, "-", t0)))
    p.fpass(d, t1)


def _sincos(p: Prog, th: int, sd: int, cd: int) -> None:
    """Fsd = sin(Fth), Fcd = cos(Fth), Fth in [0, pi/2] (Taylor to x^13 / x^12: < 1e-9).
    Clobbers F0..F5."""
    p.fop(0, th, "*", th, "x^2")
    p.fconst(1, 1.0 / math.factorial(13))
    for k in (11, 9, 7, 5, 3):
        p.fop(1, 1, "*", 0)
        p.fconst(2, 1.0 / math.factorial(k) * (1 if (k // 2) % 2 == 0 else -1))
        p.fop(1, 1, "+", 2)
    p.fop(1, 1, "*", 0)
    p.fconst(2, 1.0)
    p.fop(1, 1, "+", 2)
    p.fop(sd, 1, "*", th)
    p.fconst(1, 1.0 / math.factorial(12))
    for k in (10, 8, 6, 4, 2):
        p.fop(1, 1, "*", 0)
        p.fconst(2, 1.0 / math.factorial(k) * (1 if (k // 2) % 2 == 0 else -1))
        p.fop(1, 1, "+", 2)
    p.fop(1, 1, "*", 0)
    p.fconst(2, 1.0)
    p.fop(cd, 1, "+", 2)


def prepare(p: Prog, L: Layout) -> None:
    """The block's constants (the MnM's per-block code), from P0..P7 (DEL DEP SPD MIX FB WID LP, each
    0..127 as a float; P7 INP, 64 on the DN2). State in I2."""
    C, r, k = L.C, L.r, L.k
    # the start-up fade: the wet is 0 for the first 128 blocks (the MnM's, the lines were garbage)
    p.ldi(0, S["count"], 2)
    p.iconst(12, 128)

    def counting():
        p.iconst(12, 1)
        p.ldi(8, S["count"], 2)
        p.iop(8, 8, "+", 12)
        p.sti(S["count"], 2, 8)
        p.fconst(0, 0.0)
        p.st(C["fade3"], 0)
    p.if_(0, "LT", 12, counting, lambda: (p.fconst(0, 1.0 / 3.0), p.st(C["fade3"], 0)), kind="i")
    # the LFO's rate: the chip's word floor(SPD^2 x 0x956 / 2^14), / 2^23, / r
    p.ld(0, C["P2"])
    p.fop(0, 0, "*", 0)
    p.fconst(1, 0x956 / 16384.0)
    p.fop(0, 0, "*", 1)
    _floor(p, 0, 0, 1, 2)
    p.fconst(1, 2.0 ** -23 / r)
    p.fop(0, 0, "*", 1)
    p.st(C["w"], 0, "the LFO's increment")
    # WID: smoothed; its angle in the chip's 2048 steps of 90 degrees; sin and cos ramped over the block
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
    p.fop(6, 6, "*", 0, "the angle")
    _sincos(p, 6, 7, 8)
    p.fconst(5, 1.0 / 16)
    for nm, new in (("A", 7), ("B", 8)):
        p.ldi(0, S[nm], 2)
        p.st(C[nm], 0)
        p.fop(1, new, "-", 0)
        p.fop(1, 1, "*", 5)
        p.st(C["d" + nm], 1)
        p.sti(S[nm], 2, new)
    # DEL: the base delay, smoothed by the chip's rule (its top word only: settles in [t, t + 1))
    p.ld(0, C["P0"])
    p.fconst(1, -7.75 * r)
    p.fop(0, 0, "*", 1)
    p.fconst(1, -16.0 * r)
    p.fop(6, 0, "+", 1, "the target")
    p.ldi(7, S["base"], 2)
    _floor(p, 0, 7, 0, 1)
    p.fop(6, 6, "-", 0)
    p.fconst(0, k)
    p.fop(6, 6, "*", 0)
    p.fop(8, 7, "+", 6, "the new base")
    p.sti(S["base"], 2, 8)
    p.st(C["pos"], 7, "the read position: the old base")
    p.fop(0, 8, "-", 7)
    p.fconst(1, 1.0 / 16)
    p.fop(0, 0, "*", 1)
    p.fconst(1, 1.0)
    p.fop(0, 0, "+", 1)
    p.st(C["step"], 0, "a sample: the base's ramp, and the line's advance")
    # DEP: smoothed; the depth (samples) = DEP x -(base + 16 r), ramped over the block
    p.ld(0, C["P1"])
    p.fconst(1, 1.0 / 128.0)
    p.fop(0, 0, "*", 1)
    p.ldi(1, S["dep"], 2)
    p.fop(0, 0, "-", 1)
    p.fconst(2, k)
    p.fop(0, 0, "*", 2)
    p.fop(1, 1, "+", 0)
    p.sti(S["dep"], 2, 1)
    p.fconst(0, 16.0 * r)
    p.fop(0, 8, "+", 0)
    p.fop(0, 1, "*", 0)
    p.fconst(1, 0.0)
    p.fop(0, 1, "-", 0, "the new depth")
    p.ldi(1, S["depth"], 2)
    p.st(C["dn"], 1)
    p.sti(S["depth"], 2, 0)
    p.fop(0, 0, "-", 1)
    p.fconst(1, 1.0 / 16)
    p.fop(0, 0, "*", 1)
    p.st(C["ddn"], 0)
    # LP's coefficient; FB's gains; MIX
    p.ld(0, C["P6"])
    p.trunc(0, 0)
    p.lsh(0, 0, 2)
    p.iconst(12, L.lpk)
    p.iop(0, 12, "+", 0)
    p.seti(1, 0)
    p.ldi(0, 0, 1)
    p.st(C["kk"], 0)
    p.ld(0, C["P4"])
    p.fconst(1, -1.0 / 128.0)
    p.fop(0, 0, "*", 1)
    p.fconst(1, -0xFD71 / 2 ** 23)
    p.fop(0, 0, "+", 1)
    p.st(C["gfb"], 0)
    p.fconst(1, 1.0)
    p.fop(1, 1, "-", 0)
    p.fconst(0, 0.5)
    p.fop(1, 1, "*", 0)
    p.st(C["gin"], 1)
    p.ld(0, C["P3"])
    p.fconst(1, 1.0 / 128.0)
    p.fop(0, 0, "*", 1)
    p.st(C["M"], 0)
    p.fconst(1, 1.0)
    p.fop(1, 1, "-", 0)
    p.st(C["dryg"], 1)


def _tap(p: Prog, L: Layout, v: int) -> None:
    """F7 += the line read at (lfo value Fv) x dn + pos, linear (v0.637: dn in F0, pos in F1, the block's
    first write position in R8 and the line's base in R9, held by the caller across a channel's three
    taps; the same arithmetic, in the same order, as v0.636's, which loaded them each tap). Clobbers
    F2..F5, R12, I1."""
    p.fop(2, v, "*", 0)
    p.fop(2, 2, "+", 1)
    p.fconst(3, float(N))
    p.fop(2, 2, "+", 3, "made positive")
    p.trunc(3, 2)
    p.iconst(4, 0)
    p.float_(4, 3, 4)
    p.fop(2, 2, "-", 4, "the fraction")
    p.iop(3, 8, "+", 3)
    p.iconst(12, N - 1)
    p.iop(3, 3, "AND", 12)
    p.lsh(3, 3, 2)
    p.iop(3, 9, "+", 3)
    p.seti(1, 3)
    p.ldi(4, 0, 1)
    p.ldi(5, 1, 1, "the next word (word N is word 0 again)")
    p.fop(5, 5, "-", 4)
    p.fop(5, 5, "*", 2)
    p.fop(4, 4, "+", 5)
    p.fop(7, 7, "+", 4)


def sample(p: Prog, L: Layout) -> None:
    """One sample: I0 at the track's L sample (R at +32 words); I2 the state."""
    C = L.C
    # the LFO: the chip's magic circle with the lagged cosine, held to +-1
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
    # R's LFO: rotated by WID's angle (sin A, cos B ramped); v0.638: none in mono
    if L.chans == 1:
        _sample_rest(p, L)
        return
    p.ld(2, C["A"])
    p.ld(3, C["B"])
    p.fop(8, 3, "*", 6)
    p.fop(4, 2, "*", 7)
    p.fop(8, 8, "+", 4, "sR")
    p.fop(9, 3, "*", 7)
    p.fop(4, 2, "*", 6)
    p.fop(9, 9, "-", 4, "cR")
    p.ld(4, C["dA"])
    p.fop(2, 2, "+", 4)
    p.st(C["A"], 2)
    p.ld(4, C["dB"])
    p.fop(3, 3, "+", 4)
    p.st(C["B"], 3)
    _sample_rest(p, L)


def _sample_rest(p: Prog, L: Layout) -> None:
    """the voices, the taps, the lines and the outputs, L.chans channels (F6 F7 L's LFO sin cos; F8 F9 R's)"""
    C = L.C
    # the three voices a channel: 0, +120, -120 degrees
    h = math.sqrt(3) / 2
    for (sv, cv, names) in ((6, 7, ("v0", "v1", "v2")), (8, 9, ("v3", "v4", "v5")))[:L.chans]:
        p.st(C[names[0]], sv)
        p.fconst(2, -0.5)
        p.fop(2, sv, "*", 2)
        p.fconst(3, h)
        p.fop(3, cv, "*", 3)
        p.fop(4, 2, "+", 3)
        p.st(C[names[1]], 4)
        p.fop(4, 2, "-", 3)
        p.st(C[names[2]], 4)
    p.iconst(8, C["v0"])
    p.seti(3, 8, "the voices' LFO values")
    for line, acc in (("lineL", "sumL"), ("lineR", "sumR"))[:L.chans]:
        p.ld(0, C["dn"])
        p.ld(1, C["pos"])
        p.ld(8, C["wp0"])
        p.ld(9, C[line])
        p.fconst(7, 0.0)
        p.loop_r(10, 3, lambda: (p.ldpost(6, 3), _tap(p, L, 6)), one=12)
        p.st(C[acc], 7)
    # the line's write address (this sample), the guard word kept equal to word 0
    p.ld(8, C["wpn"])
    p.iconst(9, N - 1)
    p.iop(3, 8, "AND", 9)
    p.lsh(10, 3, 2, "byte offset")
    for ch, (line, acc, lp, off) in enumerate((("lineL", "sumL", "lpL", 0), ("lineR", "sumR", "lpR", 32))[:L.chans]):
        p.ld(0, C[acc])
        p.ld(1, C["fade3"])
        p.fop(0, 0, "*", 1, "the wet sample")
        p.st(C["t0"], 0)
        # LP, a sample late: the feedback hears the state before this sample
        p.ldi(1, S[lp], 2)
        p.st(C["lpo"], 1)
        p.fop(0, 0, "-", 1)
        p.ld(2, C["kk"])
        p.fop(0, 0, "*", 2)
        p.fop(1, 1, "+", 0)
        p.sti(S[lp], 2, 1)
        p.ld(0, C["P6"])
        p.fconst(2, 127.0)
        p.if_(0, "LT", 2, lambda: p.st(C["t0"], 1))
        # the dry sample: TRACK_BUF / LEVEL
        p.ldi(3, off, 0)
        scale(p, 3, 1.0 / L.level, 4, "dry")
        p.ld(4, C["gin"])
        p.fop(4, 4, "*", 3)
        p.ld(5, C["lpo"])
        p.ld(1, C["gfb"])
        p.fop(5, 5, "*", 1)
        p.fop(4, 4, "+", 5)
        p.fconst(5, 1.0)
        p.fop(4, 4, "MIN", 5)
        p.fconst(5, -1.0)
        p.fop(4, 4, "MAX", 5, "into the line, held to +-1 as the chip's word")
        p.ld(8, C[line])
        p.iop(9, 8, "+", 10)
        p.seti(1, 9)
        p.sti(0, 1, 4)
        p.ifz(10, "EQ", lambda: p.sti(N, 1, 4, "the guard word"))
        # out = (1 - MIX) dry + MIX wet, x LEVEL
        p.ld(4, C["dryg"])
        p.fop(4, 4, "*", 3)
        p.ld(5, C["M"])
        p.ld(0, C["t0"])
        p.fop(5, 5, "*", 0)
        p.fop(4, 4, "+", 5)
        scale(p, 4, L.level, 5)
        p.sti(off, 0, 4)
    # on: the next sample
    p.ld(8, C["wpn"])
    p.iconst(12, 1)
    p.iop(8, 8, "+", 12)
    p.st(C["wpn"], 8)
    p.ld(0, C["pos"])
    p.ld(1, C["step"])
    p.fop(0, 0, "+", 1)
    p.st(C["pos"], 0)
    p.ld(0, C["dn"])
    p.ld(1, C["ddn"])
    p.fop(0, 0, "+", 1)
    p.st(C["dn"], 0)
    p.ld(8, C["t1"])
    p.iconst(12, 4)
    p.iop(8, 8, "+", 12)
    p.st(C["t1"], 8)
    p.seti(0, 8)


def block(p: Prog, L: Layout, track_l: int | None = None) -> None:
    """One MnM block: prepare(), then 16 samples. I0 = the track's L half at this block's first sample
    (in run mode, TRACK_L its address); C lineL/lineR the lines' byte addresses; I2 the state."""
    C = L.C
    prepare(p, L)
    p.ldi(8, S["wp"], 2)
    p.st(C["wpn"], 8)
    p.st(C["wp0"], 8, "the block's first write position: the reads' origin")
    p.ldi(13, S["c"], 2)
    p.ldi(14, S["s"], 2)
    p.ldi(15, S["x1"], 2)
    p.e("R8 = I0;")
    if p.run:
        p.r[8] = p.i[0]
    p.st(C["t1"], 8)

    def one():
        sample(p, L)
    p.loop_r(11, 16, one)
    p.sti(S["c"], 2, 13)
    p.sti(S["s"], 2, 14)
    p.sti(S["x1"], 2, 15)
    p.ld(8, C["wpn"])
    p.iconst(9, N - 1)
    p.iop(8, 8, "AND", 9)
    p.sti(S["wp"], 2, 8)
