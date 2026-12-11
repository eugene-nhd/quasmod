"""FX-DYNAMIX (Monomachine SFX-6/60 OS 1.32B, DSP id 16, render P:$1477E6): a bit-exact model of its
DSP56300 code, one 16-frame block at a time.

The tables come from the owner's OS file at run time (dnfw.mnm.rom.words); none are stored here.
Fixed point as the DSP56300 does it: words are 24-bit two's complement (fractions /2^23), an
accumulator is a 56-bit two's complement integer (fractions /2^47), a product is x*y*2.

Knobs: ATK REL THRS MIX RAT GAIN RMS INP, 0..127 (the host writes knob << 16).
State (per voice): g (y:(r6+$11), the smoothed gain), t (x:(r6+$11), the last target gain),
lv (x:/y:(r6+$15), the smoothed level, 48 bits).
"""
from __future__ import annotations

M56 = (1 << 56) - 1
TAB1, TAB2, LOG, EXP = (0x1446C6, 128), (0x144746, 128), (0x1444C6, 512), (0x140000, 2048)


def s24(v: int) -> int:
    v &= 0xFFFFFF
    return v - (1 << 24) if v & 0x800000 else v


def s56(v: int) -> int:
    v &= M56
    return v - (1 << 56) if v >> 55 else v


def acc(w24: int) -> int:
    """A 24-bit word moved into an accumulator: into A1, sign-extended, A0 = 0."""
    return s24(w24) << 24


def lim24(a: int) -> int:
    """The data limiter on a 24-bit move from an accumulator: A1, or saturated if A2 is in use."""
    a = s56(a)
    if a > (0x7FFFFF << 24) | 0xFFFFFF:
        return 0x7FFFFF
    if a < -(0x800000 << 24):
        return -0x800000
    return a >> 24


def lim48(a: int) -> tuple[int, int]:
    """An L move from an accumulator: (A1, A0), saturated to 48 bits if A2 is in use."""
    a = s56(a)
    top, bot = (1 << 47) - 1, -(1 << 47)
    a = top if a > top else bot if a < bot else a
    return a >> 24, a & 0xFFFFFF


def mpy(x: int, y: int) -> int:
    return s56(s24(x) * s24(y) * 2)


def rnd(a: int) -> int:
    """Convergent rounding to A1 (A0 cleared)."""
    a = s56(a)
    lo = a & 0xFFFFFF
    hi = a >> 24
    if lo > 0x800000 or (lo == 0x800000 and hi & 1):
        hi += 1
    return s56(hi << 24)


def clb(a: int) -> int:
    """CLB: 9 - (the leading zeros, or ones, of the 56-bit source); 0 counts 56."""
    a &= M56
    neg = a >> 55
    n = 0
    for bit in range(55, -1, -1):
        if ((a >> bit) & 1) != neg:
            break
        n += 1
    return 9 - n


def normf(s: int, a: int) -> int:
    """NORMF S,D: S >= 0 shifts D right by S, S < 0 left by -S."""
    return s56(a >> s) if s >= 0 else s56(a << -s)


class Tables:
    def __init__(self, words):
        self.t1 = words(*TAB1)
        self.t2 = words(*TAB2)
        self.log = words(*LOG)
        self.exp = words(*EXP)


class Dynamix:
    def __init__(self, tables: Tables):
        self.T = tables
        self.g = 0          # y:(r6+$11): the init's 0
        self.t = 0          # x:(r6+$11)
        self.lv = 0         # x:/y:(r6+$15), 48 bits (signed, as A1:A0)

    def block(self, inp: list[int], k: list[int]) -> list[int]:
        """inp: 32 words L0 R0 .. L15 R15. -> 32 words."""
        T = self.T
        kw = [(v & 0x7F) << 16 for v in k]
        ATK, REL, THRS, MIX, RAT, GAIN, RMS, INP = kw
        # 1. the input, x 4 INP^2 (asl #2 of the product), to y:0..$1F
        g0 = lim24(mpy(INP, INP))
        dry = [lim24(s56(mpy(w, g0) << 2)) for w in inp]
        # 2. each frame's level: the larger of L^2 and R^2
        d = [lim24(max(mpy(dry[2 * i], dry[2 * i]), mpy(dry[2 * i + 1], dry[2 * i + 1]))) for i in range(16)]
        # 3. a one-pole on it (coefficient TAB1[RMS]), 48-bit, each frame's value kept
        c = T.t1[RMS >> 16]
        a = self.lv
        lv = []
        for i in range(16):
            old = lim24(a)
            a = s56(a + mpy(c, d[i]))
            a = s56(a - mpy(c, old))
            hi, lo = lim48(a)
            lv.append((hi, lo))
        hi, lo = lim48(a)
        self.lv = s56((s24(lim24(a)) << 24) | (a & 0xFFFFFF))
        # 4. the gain: log2 of the level (CLB, NORMF, a 9-bit mantissa into LOG), threshold, slope
        thr = s56(mpy(0xD00000, THRS) + (0x320000 << 24))
        y1 = lim24(thr)
        sl = s56((0x400000 << 24) + mpy(0xC04000, RAT))
        sl = s56(sl << 1)
        x1 = lim24(sl)
        tgt = []
        for hi, lo in lv:
            a = s56((s24(hi) << 24) | lo)
            a = s56(a | (1 << 24))
            b = clb(a) << 24
            a = normf(s24(b >> 24), a)
            x0 = (a >> 24) & 0xFFFFFF
            r1 = (mpy(0x200, x0) >> 24) & 0xFFFFFF
            b = s56(-b)
            b = s56((b & ~0xFFFFFF) | T.log[r1 - 0x0])
            b = s56(b << 17)
            y0 = lim24(b)
            b = s56(b - thr)
            x0 = lim24(b)
            a = mpy(x1, x0)
            a = s56(a + (s24(y1) << 24))
            a = s56(a - (s24(y0) << 24))
            if a < 0:
                a = 0
            a = s56(a >> 7)
            a = rnd(a)
            bb = s56(a >> 11)
            a = s56((a & ~(0xFFFFFF << 24)) | (((a >> 24) & 0x7FF) << 24))
            a = s56(-a)
            r2 = (a >> 24) & 0xFFFFFF
            idx = (r2 + 0x1407FF) & 0xFFFFFF
            sh = (bb >> 24) & 0x3F
            ev = acc(T.exp[idx - 0x140000])
            tgt.append(lim24(s56(ev >> sh)))
        # 5. attack / release on the gain: TAB1[ATK] while the target falls (or holds), TAB2[REL] as it rises
        ca, cr = T.t1[ATK >> 16], T.t2[REL >> 16]
        a = acc(self.g)
        b = acc(self.t)
        gs = []
        for y in tgt:
            x0 = ca if b - acc(y) >= 0 else cr
            b = acc(y)
            old = lim24(a)
            a = s56(a + mpy(x0, y))
            a = s56(a - mpy(x0, old))
            gs.append(lim24(a))
        self.g = lim24(a) & 0xFFFFFF
        self.t = lim24(b) & 0xFFFFFF
        # 6. the gain on the scaled input
        wet = []
        for i in range(16):
            wet += [lim24(mpy(dry[2 * i], gs[i])), lim24(mpy(gs[i], dry[2 * i + 1]))]
        # 7. make-up (1 + 255 GAIN^2) and MIX against the scaled input
        x1 = lim24(s56((0x7FFFFF << 24) - (s24(MIX) << 24)))
        y1 = lim24(mpy(GAIN, GAIN))
        y1 = lim24(s56(mpy(0x7F8000, y1) + (0x008000 << 24)))
        x0 = lim24(mpy(MIX, y1))
        out = []
        for i in range(16):
            for j in (0, 1):
                a = s56(mpy(wet[2 * i + j], x0) << 8)
                a = s56(a + mpy(x1, dry[2 * i + j]))
                out.append(lim24(a) & 0xFFFFFF)
        return out
