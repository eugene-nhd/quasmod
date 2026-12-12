"""GND-SIN and GND-NOIS (T17, docs/mnm.md): the Monomachine's two GND machines, word for word.

GND-SIN (the Monomachine's P:0x144CC9..): its 8192-word sine (the one FM+ reads, rom.fm_sine) at
the note's increment, the increment ramped over the block from the last one, read with linear
interpolation and / 4. The phase is the Monomachine's 37 bits (a 13-bit index and 24 fraction
bits), kept here as two words (the index and the top 19 fraction bits; the low five), and each
sample is the Monomachine's own word: (T0 + floor(f (T1 - T0) / 2^24)) >> 2, from the SHARC's
fixed-point product (SSF).

GND-NOIS (P:0x144D9A..): two channels of the Monomachine's 24-bit Fibonacci noise, each through
its three-pole pink filter (seven coefficients, the Monomachine's table) and a leaky integrator
(brown); RED goes white -> pink (0..63) -> brown (64..127); ST sets the two channels' balance in
the left output. The DN2's voice is mono, so it plays the Monomachine's left output: STON (the
right output's) is not heard, and ST, the left's balance of two independent channels, moves its
level by up to 3 dB. The pink filter's poles sit near 1 (a rounding there grows thousands of
times), so NOIS is the Monomachine's integers exactly: every sum of products as the 56300's
accumulator holds it, from the SHARC's high (SSF) and low (SSI) products, and the integrator's
accumulator as two words.

test/test_mnm.py holds both to the Monomachine's own output (its DSP code in an emulator), and
T17's gate step to every word of it. Nothing of the Monomachine's is in this module: its
constants are read from the owner's OS file at build time (rom.gnd_words, each by its opcode).

State words. SIN: the phase (two words), the last increment (two). NOIS: the Fibonacci pair, the
filter's input and output histories (six each, both channels interleaved, x 4), the two
integrators' accumulators (two words each).
"""

from __future__ import annotations

from . import core as C
from . import rom
from ..perc.dsl import Prog

M24 = 0xFFFFFF
TOP, BOTTOM = (1 << 23) - 1, -(1 << 23)      # a limited accumulator's word


def _s24(v: int) -> int:
    v &= M24
    return v - (1 << 24) if v & 0x800000 else v


class Sin:
    NAME, ID = "GND-SIN", 1
    PNAMES = ("---", "---", "---", "---", "---", "---", "---", "TUNE")
    DEFAULTS = (0, 0, 0, 0, 0, 0, 0, 64)
    S_PH, S_PL, S_AH, S_AL = 0, 1, 2, 3           # the phase (index << 19 | f >> 5, f & 31), the last increment
    N = 4

    @staticmethod
    def x() -> int:
        return rom.gnd_words()[0]

    @staticmethod
    def init(p: Prog, L: C.Layout) -> None:
        """the Monomachine's: the phase at the table's start (and a new voice's last increment 0)"""
        p.iconst(0, 0)
        for k in range(Sin.N):
            C.sts(p, k, 0)

    @staticmethod
    def trig(p: Prog, L: C.Layout) -> None:
        """none (the Monomachine's trig is a return): the phase runs on"""

    @staticmethod
    def pitch(p: Prog, L: C.Layout) -> None:
        """VW i1 = the increment's high word from VW A (A / 2^24): 2 X A / 32; i2 (its low five
        bits) 0, below a float's precision"""
        C.vw(p, 1, "A")
        p.fconst(12, Sin.x() / 16.0)
        p.fop(1, 1, "*", 12)
        p.trunc(1, 1)
        C.vws(p, "i1", 1)
        p.iconst(1, 0)
        C.vws(p, "i2", 1)

    @staticmethod
    def exact(A: int, F: int, knobs, pre: int = 0) -> dict:
        """the Monomachine's increment (mpysu, dmac: X x A, 48-bit, >> 24), as (high, low five bits)"""
        x = _s24(Sin.x())
        a = (x * (A & M24)) << 1
        a = (a >> 24) + ((x * _s24(A >> 24)) << 1)
        return {"i1": a >> 5, "i2": a & 31}

    @staticmethod
    def half(p: Prog, L: C.Layout) -> None:
        """16 samples into I4. Clobbers R0-R15, I1."""
        S = Sin
        C.vw(p, 1, "i1")
        C.vw(p, 2, "i2")
        C.st(p, 8, S.S_AH)                       # the ramp starts at the last increment (R8, R9)
        C.st(p, 9, S.S_AL)
        C.sts(p, S.S_AH, 1)
        C.sts(p, S.S_AL, 2)
        # its step d = (a - last) >> 4, as (d_hi, d_lo): with dh, dl the words' differences and
        # t = (dh & 15) 32 + dl (-31..511): d_hi = (dh >> 4) + (t >> 9), d_lo = (t >> 4) & 31
        p.iop(13, 1, "-", 8)
        p.iop(14, 2, "-", 9)
        p.iconst(12, 15)
        p.iop(15, 13, "AND", 12)
        p.lsh(15, 15, 5)
        p.iop(15, 15, "+", 14)
        p.ash(13, 13, -4)
        p.ash(14, 15, -9)
        p.iop(13, 13, "+", 14)
        p.ipass(1, 13)                           # d_hi
        p.ash(14, 15, -4)
        p.iconst(12, 31)
        p.iop(2, 14, "AND", 12)                  # d_lo
        C.st(p, 10, S.S_PH)
        C.st(p, 11, S.S_PL)
        p.iconst(3, 23)
        p.iconst(4, 31)
        p.iconst(5, (1 << 19) - 1)
        p.iconst(6, L.FM["sine"])
        p.iconst(7, -4)

        def one():
            p.iop(9, 9, "+", 2)                  # the increment, a step on (two words)
            p.lsh(13, 9, -5)
            p.iop(9, 9, "AND", 4)
            p.iop(8, 8, "+", 1)
            p.iop(8, 8, "+", 13)
            p.lsh(13, 10, -19)                   # the index
            p.lsh(13, 13, 2)
            p.iop(13, 13, "+", 6)
            p.seti(1, 13)
            p.iop(13, 10, "AND", 5)              # f << 7 (f the 24 fraction bits)
            p.lsh(13, 13, 12)
            p.lsh(14, 11, 7)
            p.iop(13, 13, "OR", 14)
            p.ldi(14, 0, 1)
            p.ldi(15, 1, 1)
            p.fix_by(14, 14, 3)                  # T0, T1 as words (exact)
            p.fix_by(15, 15, 3)
            p.iop(15, 15, "-", 14)
            p.mul_ssf(13, 13, 15)                # floor(f (T1 - T0) / 2^24)
            p.iop(13, 13, "+", 14)
            p.iop(13, 13, "AND", 7)              # >> 2, as the word's float
            p.iconst(12, -25)
            p.float_(14, 13, 12)
            p.stpost(4, 14)
            p.iop(11, 11, "+", 9)                # the phase, on by the increment (two words)
            p.lsh(13, 11, -5)
            p.iop(11, 11, "AND", 4)
            p.iop(10, 10, "+", 8)
            p.iop(10, 10, "+", 13)
        p.loop_r(0, 16, one)
        C.sts(p, S.S_PH, 10)
        C.sts(p, S.S_PL, 11)


class Nois:
    NAME, ID = "GND-NOIS", 2
    PNAMES = ("ST", "RED", "STON", "---", "---", "---", "---", "TUNE")
    DEFAULTS = (0, 0, 0, 0, 0, 0, 0, 64)
    S_F1, S_F2, S_XH, S_YH, S_A = 0, 1, 2, 8, 14      # S_A: left (high, low), right (high, low)
    N = 18
    K_ST, K_RED = 0, 1

    @staticmethod
    def consts() -> tuple[tuple[int, ...], int]:
        """the pink filter's seven coefficients, the integrator's feedback gain (2 x the
        Monomachine's word); its input gain is 2^-6 (checked: the port shifts)"""
        _, coef, gin, gfb = rom.gnd_words()
        if gin != 0x020000:
            raise rom.RomError("GND-NOIS's integrator input gain is not OS 1.32B's")
        return coef, 2 * gfb

    @staticmethod
    def init(p: Prog, L: C.Layout) -> None:
        """the Monomachine's: the Fibonacci pair 10, 1 (here << 8); a new voice's filters at rest"""
        p.iconst(0, 0)
        for k in range(Nois.N):
            C.sts(p, k, 0)
        p.iconst(0, 10 << 8)
        C.sts(p, Nois.S_F1, 0)
        p.iconst(0, 1 << 8)
        C.sts(p, Nois.S_F2, 0)

    @staticmethod
    def trig(p: Prog, L: C.Layout) -> None:
        """none (the Monomachine's trig is a return)"""

    @staticmethod
    def pitch(p: Prog, L: C.Layout) -> None:
        """none: the noise has no pitch"""

    @staticmethod
    def exact(A: int, F: int, knobs, pre: int = 0) -> dict:
        return {}

    @staticmethod
    def half(p: Prog, L: C.Layout) -> None:
        """16 samples (the left output) into I4. XB: the filter's input, 6 history + 32 (the noise
        x 4, both channels interleaved); YB: its output, the same; IN: the integrators' 32 (x 4).
        Clobbers R0-R15, I1, I2, I5."""
        S = Nois
        coef, gfb = S.consts()
        XS, YS, IG = L.XB, L.YB, L.IN
        for k in range(6):                       # the histories in
            C.st(p, 1, S.S_XH + k)
            p.st(XS + 4 * k, 1)
            C.st(p, 1, S.S_YH + k)
            p.st(YS + 4 * k, 1)

        # the noise: 32 words (L, R) of the Fibonacci sequence, mod 2^24 (here << 8, so a word's
        # add wraps as the Monomachine's); into XS as the words x 4
        C.st(p, 8, S.S_F1)
        C.st(p, 9, S.S_F2)
        p.iconst(12, XS + 24)
        p.seti(1, 12)

        def fib():
            p.iop(8, 8, "+", 9)
            p.iop(9, 9, "+", 8)
            p.ash(13, 8, -6)
            p.stpost(1, 13)
            p.ash(13, 9, -6)
            p.stpost(1, 13)
        p.loop_r(0, 16, fib)
        C.sts(p, S.S_F1, 9)                      # as the Monomachine leaves them: the last two, swapped
        C.sts(p, S.S_F2, 8)

        # the pink filter, each channel: y[n] = lim(4 (2 c0 x[n-3] + 2 c1 x[n-2] + 2 c2 x[n-1] +
        # 2 c3 x[n] + 2 c4 y[n-3] + 2 c5 y[n-2] + 2 c6 y[n-1])) = sat(floor(sum c v / 2^21)); with
        # every v x 4: H = sum floor(c v / 2^23) (SSF of c << 8), L = sum c v mod 2^32 (SSI); then
        # floor(sum / 2^23) = H + ((L - (H << 23)) >>> 23). Taps 0..4 in R1..R7, R13..R15
        regs = ((1, 2), (3, 4), (5, 6), (7, 13), (14, 15))
        for (h, l), c in zip(regs, coef):
            p.iconst(h, c << 8)
            p.iconst(l, c)
        p.iconst(12, XS)
        p.seti(1, 12)
        p.iconst(12, YS)
        p.seti(2, 12)

        def tap(h, l, first=False):
            if first:
                p.mul_ssf(8, h, 10)
                p.mul_ssi(9, l, 10)
                return
            p.mul_ssf(11, h, 10)
            p.iop(8, 8, "+", 11)
            p.mul_ssi(11, l, 10)
            p.iop(9, 9, "+", 11)

        def filt():
            p.ldpost(10, 1)                      # x[n-3] (this channel's)
            tap(1, 2, first=True)
            for off, (h, l) in zip((1, 3, 5), regs[1:4]):
                p.ldi(10, off, 1)                # x[n-2], x[n-1], x[n]
                tap(h, l)
            p.ldpost(10, 2)                      # y[n-3]
            tap(14, 15)
            for off, c in zip((1, 3), coef[5:]):
                p.ldi(10, off, 2)                # y[n-2], y[n-1]
                p.iconst(12, c << 8)
                p.mul_ssf(11, 12, 10)
                p.iop(8, 8, "+", 11)
                p.iconst(12, c)
                p.mul_ssi(11, 12, 10)
                p.iop(9, 9, "+", 11)
            p.lsh(11, 8, 23)
            p.iop(9, 9, "-", 11)
            p.lsh(9, 9, -23)
            p.iop(8, 8, "+", 9)
            p.iconst(12, TOP)
            p.iop(8, 8, "MIN", 12)
            p.iconst(12, BOTTOM)
            p.iop(8, 8, "MAX", 12)
            p.lsh(8, 8, 2)
            p.sti(5, 2, 8)                       # y[n]
        p.loop_r(0, 32, filt)

        # the integrators, each channel: y0 = lim(a) (to IG, x 4), then a += 2 0x020000 x
        # (= x 2^18) and a += 2 k y0 (k the feedback gain); a as two words (high, low 24 bits)
        for k in range(4):
            C.st(p, 8 + k, S.S_A + k)
        p.iconst(1, TOP)
        p.iconst(2, BOTTOM)
        p.iconst(3, M24)
        p.iconst(4, 0xFC)
        p.iconst(5, gfb)
        p.iconst(12, XS + 24)
        p.seti(1, 12)
        p.iconst(12, IG)
        p.seti(5, 12)

        def chan(ah, al):
            p.ldpost(6, 1)                       # x 4
            p.iop(7, ah, "MIN", 1)
            p.iop(7, 7, "MAX", 2)                # y0
            p.lsh(13, 7, 2)
            p.stpost(5, 13)
            p.ash(13, 6, -8)                     # x 2^18: high (x >> 6), low ((x & 63) << 18)
            p.iop(ah, ah, "+", 13)
            p.iop(13, 6, "AND", 4)
            p.lsh(13, 13, 16)
            p.iop(al, al, "+", 13)
            p.lsh(14, 7, 7)                      # k y0: high (floor / 2^24), low (mod 2^24)
            p.mul_ssf(14, 14, 5)
            p.iop(ah, ah, "+", 14)
            p.mul_ssi(14, 7, 5)
            p.iop(14, 14, "AND", 3)
            p.iop(al, al, "+", 14)
            p.lsh(14, al, -24)                   # the carry
            p.iop(al, al, "AND", 3)
            p.iop(ah, ah, "+", 14)

        def integ():
            chan(8, 9)
            chan(10, 11)
        p.loop_r(0, 16, integ)
        for ah, al in ((8, 9), (10, 11)):        # the block's end: a = lim(a) << 24
            p.iop(ah, ah, "MIN", 1)
            p.iop(ah, ah, "MAX", 2)
            p.iconst(al, 0)
        for k in range(4):
            C.sts(p, S.S_A + k, 8 + k)

        # RED: below 64, X1 = (0x7FFFFF - 2 red) >> 2 on the noise and Y0 = 2 red on the pink; from
        # 64 (bb = 2 red - 0x800000), Y0 = 0x7FFFFF - bb on the pink and Y1 = bb on the brown. The
        # third coefficient is 0 either way, so two taps: c1 (R2, on I1's), c2 (R4, the pink)
        C.knob(p, 1, S.K_RED)
        p.lsh(2, 1, 17)                          # 2 red
        p.iconst(12, 64)

        def white():
            p.iconst(12, TOP)
            p.iop(3, 12, "-", 2)
            p.lsh(3, 3, -2)
            p.iconst(4, XS + 24)

        def brown():
            p.iconst(12, -(1 << 23))
            p.iop(3, 12, "+", 2)                 # bb
            p.iconst(12, TOP)
            p.iop(2, 12, "-", 3)
            p.iconst(4, IG)
        p.if_(1, "LT", 12, white, brown, kind="i")
        p.seti(1, 4)
        p.ipass(4, 2)                            # c2
        p.lsh(1, 3, 6)                           # c1 << 6
        p.ipass(2, 3)                            # c1
        p.lsh(3, 4, 6)                           # c2 << 6
        p.iconst(12, YS + 24)
        p.seti(2, 12)
        # ST: g0 = 0x400000 + st / 2 on the left channel, g1 = 0x400000 - st / 2 on the right
        C.knob(p, 5, S.K_ST)
        p.lsh(5, 5, 15)
        p.iconst(12, 1 << 22)
        p.iop(6, 12, "+", 5)                     # g0
        p.iop(15, 12, "-", 5)                    # g1
        p.lsh(5, 6, 8)
        p.lsh(7, 15, 8)

        def mix(d):
            """Rd = lim(2 c1 v1 + 2 c2 v2) = floor(sum c v / 2^23) (its bounds need no limit:
            c1 + c2 < 2^23), the v x 4: H by SSF of c << 6, L = 4 sum c v mod 2^32 by SSI"""
            p.ldpost(8, 1)
            p.mul_ssf(13, 1, 8)
            p.mul_ssi(14, 2, 8)
            p.ldpost(8, 2)
            p.mul_ssf(9, 3, 8)
            p.iop(13, 13, "+", 9)
            p.mul_ssi(9, 4, 8)
            p.iop(14, 14, "+", 9)
            p.lsh(9, 13, 25)
            p.iop(14, 14, "-", 9)
            p.lsh(14, 14, -25)
            p.iop(d, 13, "+", 14)

        def pair():
            mix(10)                              # the left channel's
            mix(13)                              # the right's
            # the left output: lim(2 g0 L + 2 g1 R) = floor((g0 L + g1 R) / 2^23) (g0 + g1 = 2^23)
            p.mul_ssf(11, 5, 10)
            p.mul_ssi(14, 6, 10)
            p.mul_ssf(9, 7, 13)
            p.iop(11, 11, "+", 9)
            p.mul_ssi(9, 15, 13)
            p.iop(14, 14, "+", 9)
            p.lsh(9, 11, 23)
            p.iop(14, 14, "-", 9)
            p.lsh(14, 14, -23)
            p.iop(11, 11, "+", 14)
            p.iconst(12, -23)
            p.float_(9, 11, 12)
            p.stpost(4, 9)
        p.loop_r(0, 16, pair)

        for k in range(6):                       # the histories out
            p.ld(1, XS + 4 * (32 + k))
            C.sts(p, S.S_XH + k, 1)
            p.ld(1, YS + 4 * (32 + k))
            C.sts(p, S.S_YH + k, 1)
