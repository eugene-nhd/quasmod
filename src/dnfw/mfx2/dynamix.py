"""The Monomachine's DYNAMIX (machine 16, P:$1477E6), ported like phaser.py (one MnM block a call).

0.648-t16 (owner, 2026-12-09: "add, with DSP accuracy to the monomachine's bin/firmware ... FX-DYNAMIX --
Compressor/limiter/expander (Most Important one)"). research/mnmfx/dynamix_ref.py is the Monomachine's own
code, modelled instruction by instruction and bit-exact with it in the DSP56300 emulator (180 cases, 55,800
blocks: every output word and every state word). This is that code in float, stage by stage:

1. the input x 4 INP^2 (64 is x1, 127 about x4), held to the chip's full scale (+-1);
2. the level, the larger of L^2 and R^2 (the two sides are linked), through a one-pole whose coefficient is
   the Monomachine's table at RMS (x:$1446C6, 128 words);
3. its log: the chip sets the level's Q23 bit ('or #1'), takes its octave and the top eight bits of its
   mantissa into its log table (x:$1445C6, 256 words): L = octaves / 64 + LOG[m] / 2^30;
4. the gain reduction (1 - s)(T - L), none below the threshold: T = 0.390625 - 0.375 THRS / 128, the slope
   s = 1 - 0.99609375 RAT / 128 (1:1 at RAT 0, about 85:1 at 127); rounded to 1/2048 of an octave as the
   chip rounds it; the target gain 2^-(k / 2048), k that count + 1 (the chip's exp table's top word is
   2^(-1/2048), its "unity");
5. the gain follows the target through a one-pole: the attack coefficient (the RMS table at ATK) while the
   target falls or holds, the release one (x:$144746 at REL) while it rises;
6. the gain on both sides; out = MIX/128 (1 + 255 (GAIN/128)^2) wet + ((1 - 2^-23) - MIX/128) in, held to
   +-1. The dry side is the input after INP, as on the chip.

At 48 kHz the three one-pole coefficients are the tables' rescaled as every ported effect's are (docs/
v0636-mnm-fx-port.md 3: k' = 1 - (1 - k)^(44.1/48)), so the times in seconds are the Monomachine's; nothing
else in DYNAMIX depends on the rate. At 44.1 kHz the same code is held to the reference (test_t16_dynamix).

Kept as the chip computes them: the level's one-pole on its truncated 24-bit words (lv += c (trunc24(d) -
trunc24(lv)): at quiet levels, a few dozen steps of 2^-23, that decides the level by a few %), its 'or #1',
the log table's index, and the gain reduction in the chip's integers (its threshold and slope words, its
multiply, its convergent rounding), so the exp table's index is the chip's. What is not the chip's 24-bit
arithmetic: the signal path's float32 words (the chip truncates its products to 24 bits: at INP 1 its dry is
cut to 11 bits, the port's is not), the level held in float32 (the chip's 48 bits), and the exp table, which
the code evaluates as 2^-x by a degree-6 polynomial: within 1.5 of the table's 24-bit steps at all its 2048
points (VO-6's port evaluates the same table so; the table is not shipped).

The three state words are held to their ranges as each block loads them (the gain and the last target 0..1,
the level 0..1 - 2^-23, on their bits: a NaN or an infinity too), so no corrupted word can stay. Within a
block they stay in range: the level's one-pole moves by c (an integer) 2^-23 with c < 1, never under 0.
"""
from __future__ import annotations

from ..perc.dsl import Prog, bits, f32
from .chorus import LEVEL, MNM_RATE, scale

# state words (I2)
S = {"kind": 0, "g": 1, "t": 2, "lv": 3}
# scratch words (absolute): the knobs, then the block's constants
C_NAMES = (["P0", "P1", "P2", "P3", "P4", "P5", "P6", "P7"]
           + ["g4l", "crms", "ca", "cr", "thr", "y1", "x1s", "wetgl", "drygl"])

# the Monomachine's tables (MnM OS 1.32B, X memory): its log2 mantissas (the upper half of the 512 words at
# 0x1444C6, VO-6's AGC table), the RMS / attack coefficients, the release coefficients
LOG_AT, TAB1_AT, TAB2_AT = 0x1445C6, 0x1446C6, 0x144746
MAGIC = 1234.5625                               # exact in float32 (dnfw.mfx2.mnmchain's)
MAGIC_BITS = 0x449A5200
TABLE_WORDS = 256 + 128 + 128 + 1
TOP = 1.0 - 2.0 ** -23                          # the chip's largest word, 0x7FFFFF
ONE_BITS = 0x3F800000
# 2^-x on [0, 1], degree 6, lowest order first (least squares on 256 Chebyshev nodes): 2.5e-9 relative in
# double, 1.6e-7 in float32 Horner; within 1.5 LSB (24-bit) of the chip's exp table at all its points
EXP2_NEG = (0.9999999986493098, -0.6931470472976881, 0.24022435546549004, -0.05549103528444281,
            0.009580058454373914, -0.001275716217596018, 0.00010938752399780187)


def s24(w: int) -> int:
    w &= 0xFFFFFF
    return w - (1 << 24) if w & 0x800000 else w


def tables(words, rate: float = 48000.0) -> list[int]:
    """the DSP's DYNAMIX tables, as 32-bit words, from the owner's MnM OS (WORDS(addr, n), dnfw.mnm.rom.words):
    LOG's 256 as the chip's own 24-bit words (integers), the RMS / attack table's 128 and the release table's
    128 one-pole coefficients rescaled to RATE (float32), then MAGIC (the code runs only once it is there)"""
    r = rate / MNM_RATE

    def k(w):
        return bits(f32(1.0 - (1.0 - s24(w) / 2.0 ** 23) ** (1.0 / r)))
    return ([w & 0xFFFFFF for w in words(LOG_AT, 256)] + [k(w) for w in words(TAB1_AT, 128)]
            + [k(w) for w in words(TAB2_AT, 128)] + [MAGIC_BITS])


class Layout:
    def __init__(self, scratch: int, tabs: int, rate: float = 48000.0, level: float = LEVEL):
        self.C = {n: scratch + 4 * i for i, n in enumerate(C_NAMES)}
        self.log = tabs                         # tables(): LOG, TAB1, TAB2 (at RATE), MAGIC
        self.t1 = tabs + 4 * 256
        self.t2 = self.t1 + 4 * 128
        self.magic = self.t2 + 4 * 128
        self.r = rate / MNM_RATE
        self.level = level


def _coef(p: Prog, L: Layout, knob: str, base: int, name: str) -> None:
    """C[name] = the table at BASE's word at the knob's integer part (held to 0..127)"""
    C = L.C
    p.ld(0, C[knob])
    p.trunc(1, 0)
    p.iconst(12, 0)
    p.iop(1, 1, "MAX", 12)
    p.iconst(12, 127)
    p.iop(1, 1, "MIN", 12)
    p.lsh(1, 1, 2)
    p.iconst(12, base)
    p.iop(8, 12, "+", 1)
    p.seti(1, 8)
    p.ldi(0, 0, 1)
    p.st(C[name], 0)


def prepare(p: Prog, L: Layout) -> None:
    """the block's constants from the knobs P0..P7 = ATK REL THRS MIX RAT GAIN RMS INP"""
    C = L.C
    q = 1.0 / 128.0
    # INP: x 4 (INP/128)^2, and / the lane's level (a lane's +-level is the chip's +-1)
    p.ld(0, C["P7"])
    p.fconst(1, q)
    p.fop(0, 0, "*", 1)
    p.fop(0, 0, "*", 0)
    p.fconst(1, 4.0)
    p.fop(0, 0, "*", 1)
    scale(p, 0, 1.0 / L.level, 1)
    p.st(C["g4l"], 0)
    # the one-poles' coefficients: RMS and ATK from the RMS / attack table, REL from the release table
    _coef(p, L, "P6", L.t1, "crms")
    _coef(p, L, "P0", L.t1, "ca")
    _coef(p, L, "P1", L.t2, "cr")
    # the threshold as the chip holds it, (0.390625 - 0.375 THRS/128) 2^30 (its 48-bit word >> 17; exact for a
    # whole THRS), and its 24-bit word y1 = that >> 7; the slope's 24-bit word x1 = 2^23 - 65280 RAT (1:1 at
    # RAT 0, held to 0x7FFFFF as the chip's move holds it), kept << 8 for the multiplier
    p.ld(0, C["P2"])
    p.fconst(1, -0.375 * q)
    p.fop(0, 0, "*", 1)
    p.fconst(1, 0.390625)
    p.fop(0, 0, "+", 1)
    p.iconst(12, 30)
    p.fix_by(0, 0, 12)
    p.st(C["thr"], 0)
    p.lsh(0, 0, -7)
    p.st(C["y1"], 0)
    p.ld(0, C["P4"])
    p.fconst(1, -0.99609375 * q)
    p.fop(0, 0, "*", 1)
    p.fconst(1, 1.0)
    p.fop(0, 0, "+", 1)
    p.iconst(12, 23)
    p.fix_by(0, 0, 12)
    p.iconst(12, 0x7FFFFF)
    p.iop(0, 0, "MIN", 12)
    p.iconst(12, 0)
    p.iop(0, 0, "MAX", 12)
    p.lsh(0, 0, 8)
    p.st(C["x1s"], 0)
    # the wet's gain, MIX/128 (1 + 255 (GAIN/128)^2), and the dry's, (1 - 2^-23) - MIX/128
    p.ld(0, C["P5"])
    p.fconst(1, q)
    p.fop(0, 0, "*", 1)
    p.fop(0, 0, "*", 0)
    p.fconst(1, 255.0)
    p.fop(0, 0, "*", 1)
    p.fconst(1, 1.0)
    p.fop(0, 0, "+", 1)
    p.ld(2, C["P3"])
    p.fconst(1, q)
    p.fop(2, 2, "*", 1)
    p.fop(0, 0, "*", 2)
    scale(p, 0, L.level, 1)
    p.st(C["wetgl"], 0)
    p.fconst(1, TOP)
    p.fop(1, 1, "-", 2)
    scale(p, 1, L.level, 2)
    p.st(C["drygl"], 1)


def sample(p: Prog, L: Layout) -> None:
    """one stereo sample. F13 the gain, F14 the last target, F15 the level (kept through the loop); F0 2^23
    (set before it); R11 the loop's count (untouched); I0 the sample's L word (R at +32), one word on after."""
    C = L.C
    # 1. the input, x INP's gain (the lane's level folded in), held to the chip's full scale
    p.ldi(3, 0, 0, "L")
    p.ldi(4, 32, 0, "R")
    p.ld(1, C["g4l"])
    p.fop(3, 3, "*", 1)
    p.fop(4, 4, "*", 1)
    p.fconst(1, TOP)
    p.fconst(2, -1.0)
    p.fop(3, 3, "MIN", 1)
    p.fop(3, 3, "MAX", 2)
    p.fop(4, 4, "MIN", 1)
    p.fop(4, 4, "MAX", 2)
    # 2. the level, max(L^2, R^2) (the two sides linked), held to 0..TOP on its bits (as the chip's move holds
    # 1.0; a NaN is all ones, under 0); the chip's one-pole on its truncated words: lv += c (trunc24(d) -
    # trunc24(lv)). Both are positive: TRUNC is the floor; the difference is exact in integers
    p.fop(5, 3, "*", 3)
    p.fop(6, 4, "*", 4)
    p.fop(5, 5, "MAX", 6)
    p.iconst(12, 0)
    p.iop(5, 5, "MAX", 12)
    p.iconst(12, bits(TOP))
    p.iop(5, 5, "MIN", 12)
    p.fop(5, 5, "*", 0)
    p.trunc(5, 5, "trunc24(d), in steps of 2^-23")
    p.fop(6, 15, "*", 0)
    p.trunc(6, 6, "trunc24(lv)")
    p.iop(5, 5, "-", 6)
    p.iconst(12, -23)
    p.float_(5, 5, 12)
    p.ld(1, C["crms"])
    p.fop(5, 5, "*", 1)
    p.fop(15, 15, "+", 5, "the level")
    target(p, L)
    # 5. the gain: attack while the target falls or holds, release while it rises
    p.if_(14, "GE", 8, lambda: p.ld(1, C["ca"]), lambda: p.ld(1, C["cr"]))
    p.fpass(14, 8)
    p.fop(9, 8, "-", 13)
    p.fop(9, 9, "*", 1)
    p.fop(13, 13, "+", 9, "the gain")
    # 6. out = in (g wet + dry), the make-up and MIX (and the lane's level) in wet and dry, held to full scale
    p.ld(1, C["wetgl"])
    p.fop(5, 13, "*", 1)
    p.ld(1, C["drygl"])
    p.fop(5, 5, "+", 1)
    p.fop(3, 3, "*", 5)
    p.fop(4, 4, "*", 5)
    p.fconst(1, TOP * L.level)
    p.fconst(2, -L.level)
    p.fop(3, 3, "MIN", 1)
    p.fop(3, 3, "MAX", 2)
    p.fop(4, 4, "MIN", 1)
    p.fop(4, 4, "MAX", 2)
    p.sti(32, 0, 4)
    p.stpost(0, 3)


def target(p: Prog, L: Layout) -> None:
    """F8 = the target gain for the level F15 (stages 3 and 4). F0 holds 2^23. Clobbers R5..R10, R12 (F3, F4,
    F13, F14 kept)."""
    C = L.C
    # 3. the level's log: the chip's 'or #1' (its 2^-23 bit set), then its octave and the top eight bits of its
    # mantissa into LOG: B = octaves << 24 + LOG[m], L = B / 2^30 (the chip's 48-bit word >> 17)
    p.iconst(12, -23)
    p.fop(5, 15, "*", 0)
    p.trunc(5, 5)
    p.iconst(6, 1)
    p.iop(5, 5, "AND", 6)
    p.iop(5, 6, "-", 5)
    p.float_(5, 5, 12, "2^-23 when that bit is clear")
    p.fop(5, 5, "+", 15, "the level, its 2^-23 bit set")
    p.lsh(6, 5, -23, "its biased exponent (the level is positive)")
    p.lsh(7, 5, -13)
    p.iconst(12, 0xFF << 2)
    p.iop(7, 7, "AND", 12, "its mantissa's top 8 bits, x 4")
    p.iconst(12, L.log)
    p.iop(8, 12, "+", 7)
    p.seti(1, 8)
    p.iconst(12, 126)
    p.iop(6, 12, "-", 6, "the octaves")
    p.lsh(9, 6, 24)
    p.ldi(7, 0, 1, "LOG[m], the chip's word")
    p.iop(10, 9, "+", 7, "B")
    # 4. the gain reduction as the chip computes it: x0 = (B - T) >> 7, y0 = B >> 7 (its 24-bit words), a =
    # 2 x1 x0 + (y1 - y0) 2^24, none below 0, >> 7, rounded (convergent) to whole 1/2048 octaves; k that + 1.
    # Here v = a / 2^16 (x1 x0 / 2^15 floored by the multiplier): the chip's count but where a lies within
    # 2^-15 of a tie. k = (v + 0x3FFF + its bit 15) >> 15, + 1, so (v + 0xBFFF + bit 15) >> 15. Any v gives
    # at most 2^17 >> 11 octaves: 2^-octaves (by its bits) stays a float
    p.ld(9, C["thr"])
    p.iop(7, 10, "-", 9)
    p.ash(7, 7, -7)
    p.lsh(7, 7, 8)
    p.ld(5, C["x1s"])
    p.mul_ssf(8, 5, 7, "x1 x0 / 2^15")
    p.lsh(6, 10, -7, "y0")
    p.ld(5, C["y1"])
    p.iop(5, 5, "-", 6)
    p.lsh(5, 5, 8)
    p.iop(7, 8, "+", 5, "v")
    p.iconst(12, 0)
    p.iop(7, 7, "MAX", 12, "none below the threshold")
    p.lsh(6, 7, -15)
    p.iconst(12, 1)
    p.iop(6, 6, "AND", 12)
    p.iconst(12, 0xBFFF)
    p.iop(9, 12, "+", 6)
    p.iop(9, 9, "+", 7)
    p.lsh(6, 9, -15, "k: the reduction, rounded as the chip rounds, + 1")
    # the target gain 2^-(k / 2048): 2^-(k >> 11) by its bits, x 2^-((k & 0x7FF) / 2048) by the polynomial
    p.iconst(12, 0x7FF)
    p.iop(7, 6, "AND", 12)
    p.lsh(6, 6, -11, "its octaves")
    p.iconst(12, -11)
    p.float_(7, 7, 12, "the rest, in octaves")
    p.fconst(8, EXP2_NEG[-1])
    for c in reversed(EXP2_NEG[:-1]):
        p.fop(8, 8, "*", 7)
        p.fconst(9, c)
        p.fop(8, 8, "+", 9)
    p.iconst(12, 127)
    p.iop(6, 12, "-", 6)
    p.lsh(6, 6, 23, "2^-octaves, by its bits")
    p.fop(8, 8, "*", 6, "the target gain")


def _held(p: Prog, r: int, top: int) -> None:
    """Rr, a state word, held to 0 .. TOP on its bits (a NaN or an infinity too). Clobbers R12."""
    p.iconst(12, 0)
    p.iop(r, r, "MAX", 12)
    p.iconst(12, top)
    p.iop(r, r, "MIN", 12)


def block(p: Prog, L: Layout) -> None:
    """one MnM block: 16 samples from I0 (L; R at +32), I0 left 16 words on; I2 the state"""
    prepare(p, L)
    p.ldi(13, S["g"], 2)
    _held(p, 13, ONE_BITS)
    p.ldi(14, S["t"], 2)
    _held(p, 14, ONE_BITS)
    p.ldi(15, S["lv"], 2)
    _held(p, 15, bits(TOP))
    p.fconst(0, 2.0 ** 23)
    p.loop_r(11, 16, lambda: sample(p, L))
    p.sti(S["g"], 2, 13)
    p.sti(S["t"], 2, 14)
    p.sti(S["lv"], 2, 15)
