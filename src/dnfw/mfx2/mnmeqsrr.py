"""0.648-t18 (owner, 2026-12-11: "I want you in the delay machine. I want you to add EQF, EQG, and SRR for the delay
parameters ... They should be present in the monomachine firmware studies"; option 2: MNM DLY back on the FLTR list,
its knobs where they were, EQF on F, EQG on G, SRR on page 2's A): the Monomachine's EQ and SRR, which on the
Monomachine sit in the voice's chain before its delay (kernel A: the EQ at P:$56D..$5BC with its filter P:$340, the
SRR at P:$912..$97A with its interpolating read P:$397). research/mnmfx/eqsrr_ref.py is a word-exact model of both,
held to that code running in its emulator (scripts/t18_eqsrr_ref.py). Here, on MNM DLY's track before its delay
(dnfw.mfx2.program._eqsrr), on L and R, one Monomachine block (16 samples) a call, in float, at RATE.

EQ (EQF, EQG): a band, boosted or cut (a second-order allpass, mixed). idx = floor(EQF x 1199/128) (0..1189) gives the
band's centre and width from the chip's tables (x:$141CA7: C = cos w0, w0 about 31.6 Hz .. 20.9 kHz; x:$143F95:
F = tan(B/2), B about 0.51 w0, some 0.73 octave); EQG (0..127, its integer part) the gain (x:$144446: G1, 1 at 64 and
up, below it the cut's width; x:$1444C6, x:$144546: G2, G3, G2 + G3 = 61589 or 61590 at every EQG):
    c1 = (G1 - F) / (G1 + F),  2 c0 = -C (1 + c1)
    ap = c1 x + 2 c0 x[-1] + x[-2] - 2 c0 ap[-1] - c1 ap[-2]
    out = (G2 x + G3 ap) / 61589
The chip's out is 4 (G2 x + G3 ap) / 2^23: its words 0.0294 of its input's scale there (its VOL restores the level);
here unity: EQG 63 (G3 0) passes the input exactly, every EQG is unity away from the band, 0 cuts the band's centre
29.6 dB, 64 (the Monomachine's start value) lifts it 0.92 dB, 127 35.99 dB.
Its limits. The chip's x and ap are words, +-1 (a voice's full scale, LEVEL here), its out word +-1 is out +-34.05.
Ours are held to the same bound, XMAX = 8 LEVEL, x, ap and out alike: MNM DLY's own headroom (dnfw.mfx2.mnmchain
holds its dry and echo to +-8 LEVEL and its lines' inputs to +-1 LEVEL, so nothing past 8 LEVEL ever reached its
output), and x and ap held alike, as the chip's are: a boost is G2 x + G3 ap with G2 up to 32 and G3 down to -31,
which cancel away from the band only while ap follows x. So: a track no louder than a Monomachine voice is the
chip's, word for word in what it does, while the chip's ap stays inside its word; a louder track (a track's voices
summed, INP up to x3.94) is not clipped at a voice's full scale (the chip's +-1 would clip MNM DLY's dry, which
until now passed up to 8 LEVEL), and an EQF or EQG jump (the coefficients change between blocks, as the chip's do,
and the filter's past is kept) can ring past the chip's +-1 before it settles, up to 8 LEVEL, MNM DLY's own most.
At 48 kHz the centre and the width are the chip's in Hz: C' = cos(w0 44.1/48), F' = tan(atan(F) 44.1/48). Against
the chip's own response at 44.1 kHz: within 1.22 dB below 15 kHz at every EQF and EQG (the worst a band centred
at 19.3 kHz at EQG 127); toward 20 kHz the 44.1 kHz filter bends to its Nyquist (22.05 kHz) and ours does not: up
to 3.9 dB there.

SRR (0..127, page 2's A, the frame word EDEL's; rounded as the chip's mpyr): the chip's own sample-rate reduction:
the 16 inputs (after the previous block's last, x[0]) are read at positions phase + k inc (k = 0, 1, ...: those
before 16), linear between samples, into a slower stream; that stream (after the two values held from the block
before) is read back at 16 points 1 + (j - phase) / inc (j = 0..15; the table's step S, not 1/inc: the chip's), linear
between its values: the output, 1 + inc samples late. inc = x:$144946[SRR] / 2^16 (1.0 at 0, 1.117 at 1 .. 15.88 at
127: the rate 44.1 kHz / inc, 39.5 kHz .. 2.78 kHz), S = x:$1448C6[SRR] / 2^22. The next block's phase is the
first position at or past 16, less 16, with its fraction halved (the chip's: a position's fraction is kept as half
its value, and the next phase taken from it: the slower stream's spacing is uneven, block to block), and at most
inc. At SRR 0 (inc 1) the phase is halved first each block (the chip's asr there), so it settles at 0 and the
output is the input two samples late, sample for sample. At 48 kHz the rates are the chip's in Hz (inc x 48/44.1,
S x 44.1/48), but SRR 0, which stays inc 1: the input, two samples late, as the chip's.
Where the chip's own count of the slow values could differ from the count of positions before 16 (at a boundary,
its S a hair from 1/inc), or a turned-down SRR left a phase past inc (the chip then reads words outside its block's
streams), the port counts the positions and holds every read inside its own buffers.

Registers: the block (block()) clobbers R0..R15, I1, I3, I4; I0 the half (L at +0, R at +32 words), I2 the track's
state, both kept. It calls nothing (dnfw.mfx2.program runs it in its own code, mfx2e.asm, a leaf subroutine).
"""
from __future__ import annotations

import math

from ..perc.dsl import Prog, bits, f32
from .chorus import LEVEL, MNM_RATE

EQ_N, G_N, SR_N = 1200, 128, 128
IDX_MAX = 1189                               # floor(127.99 x 1199/128) is 1198; the knob stops at 127: 1189
U = 61589                                    # G2 + G3 at EQG 63 (G3 0): unity
EQ_OFF, G_OFF = 0, 2 * EQ_N                  # [C, F] by idx; [G1, G2/U, G3/U, 0] by EQG
SR_OFF = G_OFF + 4 * G_N                     # [inc, S] by SRR
MAGIC_OFF = SR_OFF + 2 * SR_N
TABLE_WORDS = MAGIC_OFF + 1
MAGIC = 2718.28125                           # exact in float32
MAGIC_BITS = bits(MAGIC)
XMAX = 8.0                                   # x, ap and out held to +-XMAX LEVEL (MNM DLY's headroom)
OMAX = 8388608.0 / (4 * U)                   # 34.0503...: the chip's out word, in our unit (its +-1 word: +-OMAX)
# the address tables (dnfw.waverider.dsp.EQS_TABLES_DDR)
C_EQ = 0x141CA7, 0x143F95                    # cos w0, F
C_G = 0x144446, 0x1444C6, 0x144546           # G1, G2, G3
C_SR = 0x1448C6, 0x144946                    # S x 2^22, inc x 2^16

# state words (the track's 256 bytes, after dnfw.mfx2.mnmchain.S's 0..37): a channel's EQ x[-1] x[-2] ap[-1] ap[-2],
# SRR's last input, its two held values; L then R; the phase
S = {"L": 38, "R": 45, "ph": 52}
CH_WORDS = 7                                 # x1 x2 a1 a2 sx h2 h1
X1, X2, A1, A2, SX, H2, H1 = range(7)
# scratch: the block's words, then a channel's 17 inputs (the last block's, then this one's 16 after the EQ) and
# its 18 slow values (the two held, then up to 16 new); L's 35 words, then R's
C_NAMES = ("c1", "c0x2", "g2", "g3", "inc", "step", "hp", "hn")      # hp, hn: the halves' loop (program)
INP, SLOW, CHAN = 0, 17, 35


def _w24(v: int) -> float:
    v &= 0xFFFFFF
    return (v - (1 << 24) if v & 0x800000 else v) / 2.0 ** 23


def _s24(v: int) -> int:
    v &= 0xFFFFFF
    return v - (1 << 24) if v & 0x800000 else v


def tables(words, rate: float = 48000.0) -> list[float]:
    """WORDS(addr, n): the owner's Monomachine OS (dnfw.mnm.rom.words). -> TABLE_WORDS floats: [C, F] by idx, [G1,
    G2/U, G3/U, 0] by EQG, [inc, S] by SRR, MAGIC. At 44.1 kHz the chip's own values (each exact in float32); at RATE
    the centre, the width and the rates in Hz kept (the module's)."""
    r = MNM_RATE / rate
    out: list[float] = []
    for c, f in zip(words(C_EQ[0], EQ_N), words(C_EQ[1], EQ_N)):
        c, f = _w24(c), _w24(f)
        if rate != MNM_RATE:
            c = math.cos(math.acos(max(-1.0, min(1.0, c))) * r)
            f = math.tan(math.atan(f) * r)
        out += [c, f]
    for g1, g2, g3 in zip(*(words(a, G_N) for a in C_G)):
        out += [_w24(g1), _s24(g2) / U, _s24(g3) / U, 0.0]
    for a, b in zip(*(words(x, SR_N) for x in C_SR)):
        inc, step = b / 65536.0, a / 2.0 ** 22
        if rate != MNM_RATE:
            if inc <= 1.0:
                inc, step = 1.0, 1.0
            else:
                inc, step = inc / r, step * r
        out += [inc, step]
    out.append(MAGIC)
    assert len(out) == TABLE_WORDS
    return [f32(x) for x in out]


class Layout:
    def __init__(self, scratch: int, tabs: int, level: float = LEVEL):
        """SCRATCH: C_NAMES's words, then the two channels' buffers (2 x CHAN words); TABS: tables() in memory"""
        self.C = {n: scratch + 4 * i for i, n in enumerate(C_NAMES)}
        self.buf = scratch + 4 * len(C_NAMES)
        self.end = self.buf + 4 * 2 * CHAN
        self.eq = tabs + 4 * EQ_OFF
        self.g = tabs + 4 * G_OFF
        self.sr = tabs + 4 * SR_OFF
        self.magic = tabs + 4 * MAGIC_OFF
        self.level = level


def _clampi(p: Prog, r: int, lo: int, hi: int) -> None:
    p.iconst(12, hi)
    p.iop(r, r, "MIN", 12)
    p.iconst(12, lo)
    p.iop(r, r, "MAX", 12)


def _entry(p: Prog, base: int, r: int, shift: int) -> None:
    """I1 = BASE + (Rr << SHIFT). Clobbers R8, R12"""
    p.lsh(8, r, shift)
    p.iconst(12, base)
    p.iop(8, 12, "+", 8)
    p.seti(1, 8)


def prepare(p: Prog, L: Layout, P: dict, srr: int) -> None:
    """the block's words: the EQ's coefficients from EQF (P P5) and EQG (P P6), SRR's inc and S from the knob in
    Rsrr (0..127, already held). Clobbers R0..R8, R12, R13, I1"""
    C = L.C
    p.ipass(0, srr)
    _clampi(p, 0, 0, SR_N - 1)
    _entry(p, L.sr, 0, 3)
    p.ldi(1, 0, 1)
    p.st(C["inc"], 1)
    p.ldi(1, 1, 1)
    p.st(C["step"], 1)
    p.ld(0, P["P5"], "EQF")
    p.fconst(1, 1199.0 / 128.0)
    p.fop(0, 0, "*", 1)
    p.trunc(0, 0, "idx = floor(EQF 1199/128)")
    _clampi(p, 0, 0, IDX_MAX)
    _entry(p, L.eq, 0, 3)
    p.ldi(2, 0, 1, "C, cos w0")
    p.ldi(3, 1, 1, "F")
    p.ld(0, P["P6"], "EQG")
    p.trunc(0, 0)
    _clampi(p, 0, 0, G_N - 1)
    _entry(p, L.g, 0, 4)
    p.ldi(4, 0, 1, "G1")
    p.ldi(5, 1, 1)
    p.st(C["g2"], 5)
    p.ldi(5, 2, 1)
    p.st(C["g3"], 5)
    p.fop(1, 4, "+", 3, "G1 + F (> 0.034)")
    from ..perc.machines import _recip_inline
    _recip_inline(p, 6, 1, 13)
    p.fop(0, 4, "-", 3)
    p.fop(0, 0, "*", 6, "c1 = (G1 - F) / (G1 + F)")
    p.st(C["c1"], 0)
    p.fconst(1, 1.0)
    p.fop(1, 1, "+", 0)
    p.fop(1, 1, "*", 2)
    p.fconst(0, 0.0)
    p.fop(0, 0, "-", 1, "2 c0 = -C (1 + c1)")
    p.st(C["c0x2"], 0)


def block(p: Prog, L: Layout) -> None:
    """the EQ, then SRR, on the 16 stereo samples at I0, in place (the module's). I2 the track's state"""
    C = L.C
    lv = L.level

    # -- the EQ, L then R: the half's 16 inputs into the channel's INP[1..16]; INP[0] its last block's last
    def eq_chan():
        # I1 the channel's inputs, I3 its state, I4 its INP[1]
        p.ldi(4, X1, 3)
        p.ldi(5, X2, 3)
        p.ldi(6, A1, 3)
        p.ldi(7, A2, 3)
        # a state that is not finite (an input that was not) starts the channel over: its seven words to 0
        p.fop(0, 4, "+", 5)
        p.fop(0, 0, "+", 6)
        p.fop(0, 0, "+", 7)
        for w in (SX, H2, H1):
            p.ldi(1, w, 3)
            p.fop(0, 0, "+", 1)
        p.iconst(12, 0x7F800000)
        p.iop(0, 0, "AND", 12)

        def over():
            p.iconst(1, 0)
            for w in range(CH_WORDS):
                p.sti(w, 3, 1)
            p.fpass(4, 1)
            p.fpass(5, 1)
            p.fpass(6, 1)
            p.fpass(7, 1)
        p.if_(0, "EQ", 12, over, kind="i")
        p.ldi(0, SX, 3)
        p.sti(-1, 4, 0, "INP[0]: the last block's last")
        p.ld(9, C["c1"])
        p.ld(10, C["c0x2"])
        p.ld(11, C["g2"])
        p.ld(13, C["g3"])
        p.fconst(14, XMAX * lv)
        p.fconst(8, -XMAX * lv)

        def one(x1, x2, a1, a2):
            # x[-1], x[-2], ap[-1], ap[-2] in F(x1) F(x2) F(a1) F(a2); the new x goes where x[-2] was and the
            # new ap where ap[-2] was, so a pass of two samples ends with every register where it began
            p.fop(2, 9, "*", a2)
            p.fop(1, x2, "-", 2)
            p.fop(2, 10, "*", a1)
            p.fop(1, 1, "-", 2)
            p.fop(2, 10, "*", x1)
            p.fop(1, 1, "+", 2, "x[-2] + 2c0 x[-1] - 2c0 ap[-1] - c1 ap[-2]")
            p.ldpost(x2, 1)
            p.fop(x2, x2, "MIN", 14)
            p.fop(x2, x2, "MAX", 8, "x")
            p.fop(2, 9, "*", x2)
            p.fop(1, 1, "+", 2)
            p.fop(a2, 1, "MIN", 14)
            p.fop(a2, a2, "MAX", 8, "ap")
            p.fop(0, 11, "*", x2)
            p.fop(2, 13, "*", a2)
            p.fop(0, 0, "+", 2)
            p.fop(0, 0, "MIN", 14)
            p.fop(0, 0, "MAX", 8, "out")
            p.stpost(4, 0)

        def two():
            one(4, 5, 6, 7)
            one(5, 4, 7, 6)
        p.loop_r(15, 8, two, fast=True)
        p.sti(X1, 3, 4)
        p.sti(X2, 3, 5)
        p.sti(A1, 3, 6)
        p.sti(A2, 3, 7)
        p.sti(SX, 3, 0, "the next block's INP[0]")
    for side in (0, 1):
        p.e("R8 = I0;")
        if p.run:
            p.r[8] = p.i[0]
        if side:
            p.iconst(12, 4 * 32)
            p.iop(8, 8, "+", 12)
        p.seti(1, 8)
        p.e("R8 = I2;")
        if p.run:
            p.r[8] = p.i[2]
        p.iconst(12, 4 * (S["R"] if side else S["L"]))
        p.iop(8, 8, "+", 12)
        p.seti(3, 8)
        p.iconst(8, L.buf + 4 * (side * CHAN + INP + 1))
        p.seti(4, 8)
        eq_chan()

    # -- SRR: the phase (a phase not in 0..32 starts at 0: it decides every read)
    p.ldi(4, S["ph"], 2)
    p.iconst(12, bits(32.0))
    p.iconst(13, 0)
    p.if_(4, "GT", 12, lambda: p.ipass(4, 13), kind="i")
    p.if_(4, "LT", 13, lambda: p.ipass(4, 13), kind="i")
    p.ld(5, C["inc"])
    p.fconst(10, 1.0)
    p.if_(5, "LE", 10, lambda: (p.fconst(12, 0.5), p.fop(4, 4, "*", 12)), kind="f")   # SRR 0: the chip's asr
    # the slow values' two held, from the state, into SLOW[0], SLOW[1]
    for side in (0, 1):
        p.ldi(0, (S["R"] if side else S["L"]) + H2, 2)
        p.ldi(1, (S["R"] if side else S["L"]) + H1, 2)
        p.st(L.buf + 4 * (side * CHAN + SLOW), 0)
        p.st(L.buf + 4 * (side * CHAN + SLOW + 1), 1)

    def stage1():
        # F4 phase, F5 inc, F10 1.0; R7 the count n; F6 k
        p.iconst(7, 0)
        p.fconst(6, 0.0)
        p.fconst(9, 16.0)
        p.iconst(13, 15)
        p.iconst(14, 0)
        p.iconst(8, L.buf + 4 * SLOW + 8)
        p.seti(3, 8, "SLOW[2]: the new values")

        def one():
            p.fop(0, 6, "*", 5)
            p.fop(0, 0, "+", 4, "the position: phase + k inc")

            def take():
                p.trunc(8, 0)
                p.iop(8, 8, "MIN", 13)
                p.iop(8, 8, "MAX", 14)
                p.float_(1, 8, 14)
                p.fop(1, 0, "-", 1, "its fraction")
                _entry(p, L.buf + 4 * INP, 8, 2)
                p.ldi(2, 0, 1)
                p.ldi(3, 1, 1)
                p.fop(3, 3, "-", 2)
                p.fop(3, 3, "*", 1)
                p.fop(2, 2, "+", 3)
                p.ldi(11, CHAN, 1)
                p.ldi(3, CHAN + 1, 1)
                p.fop(3, 3, "-", 11)
                p.fop(3, 3, "*", 1)
                p.fop(11, 11, "+", 3)
                p.sti(CHAN, 3, 11)
                p.stpost(3, 2)
                p.inc(7)
            p.if_(0, "LT", 9, take, kind="f")
            p.fop(6, 6, "+", 10)
        p.loop_r(15, 16, one, fast=True)
    stage1()

    # the next phase: the first position at or past 16 (phase + n inc), less 16, its fraction halved; at most inc
    p.iconst(14, 0)
    p.float_(0, 7, 14)
    p.fop(0, 0, "*", 5)
    p.fop(0, 0, "+", 4)
    p.trunc(8, 0)
    p.float_(1, 8, 14)
    p.fop(1, 0, "-", 1)
    p.fconst(2, 0.5)
    p.fop(1, 1, "*", 2)
    p.iconst(12, 16)
    p.iop(8, 8, "-", 12)
    p.float_(0, 8, 14)
    p.fop(0, 0, "+", 1)
    p.fop(0, 0, "MIN", 5)
    p.sti(S["ph"], 2, 0)
    # the next block's held: SLOW[n], SLOW[n + 1]
    _entry(p, L.buf + 4 * SLOW, 7, 2)
    for side in (0, 1):
        p.ldi(0, side * CHAN, 1)
        p.sti((S["R"] if side else S["L"]) + H2, 2, 0)
        p.ldi(0, side * CHAN + 1, 1)
        p.sti((S["R"] if side else S["L"]) + H1, 2, 0)

    def stage2():
        # F4 phase (this block's), F5 S; r0 = 1 - phase S in F6, F7 j; out at I0 (L), +32 words (R); a read
        # at most SLOW[n], SLOW[n + 1]: this block's (R13 = n; past them the chip's would be stale words, which
        # its own reads never reach, at any SRR, at 44.1 or 48 kHz: the module's)
        p.ipass(13, 7)
        p.ld(5, C["step"])
        p.fop(6, 4, "*", 5)
        p.fconst(10, 1.0)
        p.fop(6, 10, "-", 6)
        p.fconst(7, 0.0)
        p.iconst(14, 0)
        p.e("R8 = I0;")
        if p.run:
            p.r[8] = p.i[0]
        p.seti(3, 8)

        def one():
            p.fop(0, 7, "*", 5)
            p.fop(0, 0, "+", 6, "1 + (j - phase) S")
            p.trunc(8, 0)
            p.iop(8, 8, "MIN", 13)
            p.iop(8, 8, "MAX", 14)
            p.float_(1, 8, 14)
            p.fop(1, 0, "-", 1)
            p.fop(1, 1, "MIN", 10)
            p.fop(1, 1, "MAX", 14, "its fraction, 0..1")
            _entry(p, L.buf + 4 * SLOW, 8, 2)
            p.ldi(2, 0, 1)
            p.ldi(3, 1, 1)
            p.fop(3, 3, "-", 2)
            p.fop(3, 3, "*", 1)
            p.fop(2, 2, "+", 3)
            p.ldi(11, CHAN, 1)
            p.ldi(3, CHAN + 1, 1)
            p.fop(3, 3, "-", 11)
            p.fop(3, 3, "*", 1)
            p.fop(11, 11, "+", 3)
            p.sti(32, 3, 11)
            p.stpost(3, 2)
            p.fop(7, 7, "+", 10)
        p.loop_r(15, 16, one, fast=True)
    stage2()
