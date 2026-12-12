"""SWAVE-SAW, SWAVE-PULS and SWAVE-ENS (T17, docs/mnm.md): the Monomachine's SuperWave machines, word for word.

Each renders band-limited steps: every oscillator's wrap (SAW) or each of its two edges (PULS, ENS) puts a step
of 32 taps, interpolated between two of the kernel's 32 phases, into a ring of the block's samples and the next
two blocks'; an integrator (SAW and ENS: leaky by the pitch; PULS: a fixed leak) turns the steps into the wave,
a one-pole DC filter and a gain follow, and SAW and PULS add two sine sub-oscillators (an octave and two under).
SAW: five saws (the base and two detuned pairs, by UNIW), the base's level alternating by SUBX; PULS: three
pulses (the base and two detuned by UNIW), the width from PW and a triangle LFO (PWAD; a note restarts it from
PWRS 64); ENS: four pulses (the base and three chord notes, PCH2..PCH4, a ratio of 1 mutes a note), WAVE the
edges' levels, then the Monomachine's chorus (CHRL, CHRW).

Word for word: every value is the Monomachine's integer, a 56-bit accumulator as two words (H = a >> 24 and
L = a & 0xFFFFFF), its products from the SHARC's high (SSF) and low (SSI) product words. Each block is the
Monomachine's for its pitch word F and increment A (A computed from F as the Monomachine's kernel does:
dnfw.mnm.exact.increment). scripts/t17_swave_ref.py holds every word to the Monomachine's own output (its DSP
code run in an emulator), at the DN2's whole pitch range.

Left out, as they never act (both held by the tests): the limiter on a step's add to a ring word (any ring word
stays under STEP_BOUND of full scale: the kernel's taps and the machines' largest levels bound it), and the
event loop's own guard (the periods are checked once a block instead: two steps move the phase a sample or
more, so a block has at most 35 steps an oscillator).

No Monomachine table is in this module: they are read from the owner's OS file at build time (rom.swave_words,
rom.vo6_words' step kernel, rom.dpro_words' PCH and WID, rom.fm_sine) and the DSP reads them with the other
Monomachine tables. The step kernel is copied once, as integers, to the Monomachine scratch in L2 (SW_K: zeros
at power-on) by a SWAVE voice's init; a render from KCOPY_F up copies it on to L1 for its two blocks.

A render is two blocks with the same F (dnfw.mnm.machines._render): the first works out the pitch's periods,
levels and coefficients and brings the ring (the slot's 32 words) to L1; the second uses them and puts the
ring back (VW i3: 2, then 3; the bench's blocks 1, each one a render).

The DN2's voice is mono: SAW and PULS are mono on the Monomachine; ENS gives the chorus's left output.
"""

from __future__ import annotations

from . import core as C
from ..md import core as K
from ..perc.dsl import NOT, Prog, s32

M24 = 0xFFFFFF
TOP, BOTTOM = (1 << 23) - 1, -(1 << 23)
F_MAX = 0x5800                  # dnfw.mnm.machines.F_TOP: the leak's product 0x15555 F stays within 31 bits
K_WORDS = 0x333 - 0x131 + 1     # the step kernel, y:$131..$333 (rom.VO_BLIT; core.VO_TABLES "blit")
K_MAGIC = 0x53574B31            # SW_K's word after the kernel, once the kernel is there
SW_K_OFF = 0x1000               # SW_K: the Monomachine scratch (L2) from here, 516 words (the render's is in L1)
KCOPY_F = 0x4800                # from this pitch word a render copies the kernel to L1 (about 14 steps a render)
EV_GUARD = 64                   # run mode: an oscillator's steps in one block (the most possible: 35)
TAB_N = 6                       # an oscillator's words: period (high, low), level; the other period, level
# the render scratch (Layout.render), in words: the kernel's L1 copy (over IN .. YB), the block's 16 words; past
# the Digibank cursor (DG, which stays), the ring (64 words: the block's 16, the 32 after, 16 more for the
# second block) and the oscillators' tables
KL1_W, X_W, RING_W, TAB_W = 0, 516, 820, 884
END_W = TAB_W + 5 * TAB_N       # within the render scratch's 4 KB (dnfw.waverider.dsp.MNM_RENDER_BYTES)
STEP_BOUND = 0.93               # a ring word's largest size, of full scale (test_t17_swave: the kernel bound)
# run mode: the invariants a set-up voice always holds (the periods, the phase, the ring words, the normalising
# shifts), asserted; test_t17_swave's garbage-state tests turn it off to run the code on state no init set up,
# as the DSP would (the event loop's own bound, EV_GUARD, is asserted either way)
STRICT = True


# -- small helpers --------------------------------------------------------------------------------------------

def _add(p: Prog, d: int, a: int, b: int) -> None:
    """Rd = Ra + Rb (an integer add takes R8..R15 first)"""
    if 8 <= a <= 15:
        p.iop(d, a, "+", b)
    else:
        assert 8 <= b <= 15, (a, b)
        p.iop(d, b, "+", a)


def _ashv(p: Prog, d: int, a: int, s: int) -> None:
    """Rd = Ra << Rs (Rs >= 0) or Ra >> -Rs (arithmetic), |Rs| <= 31 (the register form: dsl.ash)"""
    p.e(f"R{d} = ASHIFT R{a} BY R{s};")
    if p.run:
        c, v = s32(p.r[s]), s32(p.r[a])
        assert -31 <= c <= 31 or not STRICT, c
        c = ((c & 0xFF) ^ 0x80) - 0x80           # the SHARC's count: Rs's low 8 bits; past 31 all shifted out
        p.setR(d, (v << c if c < 32 else 0) if c >= 0 else v >> min(-c, 31))


def _msb(p: Prog, d: int, a: int, z: int) -> None:
    """Rd = the top set bit of Ra (1 <= Ra < 2^24, so its float is exact); Rz holds 0. Clobbers R12"""
    if p.run and STRICT:
        assert 1 <= s32(p.r[a]) < (1 << 24), hex(p.r[a])
    p.float_(d, a, z)
    p.lsh(d, d, -23)
    p.iconst(12, -127)
    p.iop(d, 12, "+", d)


def _ireg(p: Prog, d: int, i: int) -> None:
    """Rd = Ii"""
    p.e(f"R{d} = I{i};")
    if p.run:
        p.r[d] = p.i[i] & 0xFFFFFFFF


def _while(p: Prog, test, body) -> None:
    """while test(): body(). TEST emits its compare and returns the condition to go on (emit mode) or
    whether to (run mode)"""
    top, end = p.label("sw_wh"), p.label("sw_we")
    p.place(top)
    if p.run:
        n = 0
        while test():
            body()
            n += 1
            assert n <= EV_GUARD, "SWAVE: an oscillator's steps in a block past the most possible"
        return
    cond = test()
    p.jump(NOT[cond], end)
    body()
    p.jump("", top)
    p.place(end)


class Sc:
    """The SWAVE render's L1 words: named words in DPRO's BUF .. W2 (free while a SWAVE voice renders); the
    kernel's L1 copy, the block's words X, the ring and the oscillators' tables (the *_W offsets)"""

    NAMES = ("kb", "rb", "F", "Ah", "Al", "l40h", "l40l", "P0h", "P0l", "I0h", "I0l", "o1", "o2", "cF", "dF",
             "lev1", "lev2", "rx", "rph", "rpl", "qh", "ql", "ah", "al", "sih", "sil", "spi", "spl", "lev",
             "Ph", "Pl", "Pph", "Ppl", "Pmh", "Pml", "d", "u", "n", "bw", "aw", "t0", "t1", "t2", "t3", "t4",
             # the chorus (ENS)
             "dry", "g0", "g2", "lah", "lal", "lbh", "lbl", "y1", "wn")

    def __init__(self, mL: C.Layout):
        r = mL.render
        assert len(set(self.NAMES)) == len(self.NAMES)
        self.w = {n: mL.BUF + 4 * k for k, n in enumerate(self.NAMES)}
        assert mL.BUF + 4 * len(self.NAMES) <= mL.DG["w"], "SWAVE's words past DPRO's buffers"
        self.KL1 = r + 4 * KL1_W
        self.X = r + 4 * X_W
        self.RING = r + 4 * RING_W
        self.TAB = r + 4 * TAB_W
        assert KL1_W + K_WORDS <= X_W and r + 4 * (X_W + 16) <= mL.COEF
        assert mL.DG["c"] + 4 == self.RING, "the ring right after the Digibank's cursor"
        assert 4 * END_W <= 0x1000, "past the render scratch's 4 KB"

    def tab(self, k: int) -> int:
        return self.TAB + 4 * TAB_N * k


def sw_k(mL: C.Layout) -> int:
    """the kernel's L2 copy (ints), then its magic word"""
    assert mL.render != mL.scratch or SW_K_OFF >= 4 * END_W, "SW_K over the render scratch"
    return mL.scratch + SW_K_OFF


def _ld(p: Prog, d: int, sc: Sc, name: str) -> None:
    p.ld(d, sc.w[name])


def _st(p: Prog, sc: Sc, name: str, s: int) -> None:
    p.st(sc.w[name], s)


def _tab(p: Prog, d: int, base: int, idx: int) -> None:
    """Rd = the table word at BASE + Ridx, as the integer (the tables hold FLOAT w BY -23). Ridx untouched.
    Clobbers I1, R12"""
    p.iconst(12, base)
    p.lsh(d, idx, 2)
    p.iop(d, 12, "+", d)
    p.seti(1, d)
    p.ldi(d, 0, 1)
    p.iconst(12, 23)
    p.fix_by(d, d, 12)


# -- 56-bit arithmetic in (H, L) pairs ------------------------------------------------------------------------

def _mpy(p: Prog, dh: int, dl: int, x: int, y: int, t: int) -> None:
    """(dh, dl) = 2 x y (|x| < 2^23). dh, dl, t distinct from x, y. Clobbers R12"""
    p.lsh(t, x, 8)
    p.mul_ssf(dh, t, y)                          # floor(x y / 2^23)
    p.mul_ssi(dl, x, y)
    p.lsh(dl, dl, 1)
    p.iconst(12, M24)
    p.iop(dl, dl, "AND", 12)


def _mul48(p: Prog, rh: int, rl: int, y: int, xh: int, xl: int, t1: int, t2: int) -> None:
    """(rh, rl) = floor(2 y X / 2^24), X = (xh, xl) (MPYSU y,x0 then DMAC y,x1; |y| < 2^23, 0 <= xl < 2^24):
    floor(y xl / 2^23) + 2 y xh. rh, rl, t1, t2 distinct from y, xh, xl; t1, t2 in R8..R15. Clobbers R12"""
    p.lsh(t1, y, 8)
    p.mul_ssf(t2, t1, xl)                        # q = floor(y xl / 2^23)
    p.mul_ssf(rh, t1, xh)                        # 2 y xh: its high word
    p.mul_ssi(rl, y, xh)
    p.lsh(rl, rl, 1)
    p.iconst(t1, M24)
    p.iop(rl, rl, "AND", t1)                     # its low 24 bits
    _add(p, rl, t2, rl)
    p.ash(t2, rl, -24)                           # the carry (q may be negative)
    _add(p, rh, t2, rh)
    p.iop(rl, rl, "AND", t1)


def _shl(p: Prog, h: int, l: int, n: int, t: int) -> None:
    """(h, l) <<= n (1 <= n <= 23: ASL, the high word wrapping as the accumulator's 56 bits). Clobbers R12"""
    p.lsh(h, h, n)
    p.lsh(t, l, n - 24)
    p.iop(h, h, "OR", t)
    p.lsh(l, l, n)
    p.iconst(12, M24)
    p.iop(l, l, "AND", 12)


def _shr(p: Prog, h: int, l: int, n: int, t: int) -> None:
    """(h, l) >>= n (1 <= n <= 23, arithmetic: ASR). h, l, t distinct, none R12. Clobbers R12"""
    p.lsh(t, h, 24 - n)
    p.lsh(l, l, -n)
    p.iop(l, l, "OR", t)
    p.iconst(12, M24)
    p.iop(l, l, "AND", 12)
    p.ash(h, h, -n)


def _add48(p: Prog, h: int, l: int, bh: int, bl: int, t: int) -> None:
    """(h, l) += (bh, bl); h, t in R8..R15. Clobbers R12"""
    _add(p, l, l, bl)
    p.lsh(t, l, -24)
    _add(p, h, h, t)
    _add(p, h, h, bh)
    p.iconst(12, M24)
    p.iop(l, l, "AND", 12)


def _sub48(p: Prog, h: int, l: int, bh: int, bl: int, t: int) -> None:
    """(h, l) -= (bh, bl); h, t in R8..R15, none R12. Clobbers R12"""
    p.iop(l, l, "-", bl)
    p.ash(t, l, -24)                             # 0 or -1
    _add(p, h, h, t)
    p.iop(h, h, "-", bh)
    p.iconst(12, M24)
    p.iop(l, l, "AND", 12)


def _lim48(p: Prog, h: int, l: int) -> None:
    """(h, l) limited to 48 bits (MOVE a,L). Clobbers R12"""
    p.iconst(12, TOP)
    p.if_(h, "GT", 12, lambda: (p.iconst(h, TOP), p.iconst(l, M24)), kind="i")
    p.iconst(12, BOTTOM)
    p.if_(h, "LT", 12, lambda: (p.iconst(h, BOTTOM), p.iconst(l, 0)), kind="i")


def _lim(p: Prog, d: int) -> None:
    """Rd (an accumulator's high word) limited to a word (MOVE a,x). Clobbers R12"""
    p.iconst(12, TOP)
    p.iop(d, d, "MIN", 12)
    p.iconst(12, BOTTOM)
    p.iop(d, d, "MAX", 12)


# -- the kernel ----------------------------------------------------------------------------------------------

def kernel_once(p: Prog, mL: C.Layout) -> None:
    """the step kernel's 515 words into SW_K as integers, unless they are there (its magic word): the first
    SWAVE init after power-on (the L2 scratch is zeros then). Clobbers R0-R3, R12, I1, I2"""
    k = sw_k(mL)
    p.ld(0, k + 4 * K_WORDS)
    p.iconst(1, K_MAGIC)

    def build():
        p.iconst(12, mL.VO["blit"])
        p.seti(1, 12)
        p.iconst(12, k)
        p.seti(2, 12)
        p.iconst(2, 23)

        def five():
            for _ in range(5):
                p.ldpost(3, 1)
                p.fix_by(3, 3, 2)
                p.stpost(2, 3)
        p.loop_r(0, K_WORDS // 5, five)
        p.iconst(1, K_MAGIC)
        p.st(k + 4 * K_WORDS, 1)
    assert K_WORDS % 5 == 0
    p.if_(0, "NE", 1, build, kind="i")


def _kernel_l1(p: Prog, mL: C.Layout, sc: Sc) -> None:
    """the kernel from SW_K (L2) to L1 for this render. Clobbers R0, R1, R12, I1, I2"""
    p.iconst(12, sw_k(mL))
    p.seti(1, 12)
    p.iconst(12, sc.KL1)
    p.seti(2, 12)

    def five():
        for _ in range(5):
            p.ldpost(1, 1)
            p.stpost(2, 1)
    p.loop_r(0, K_WORDS // 5, five)


# -- the ring: the slot's 32 words to L1 and back -------------------------------------------------------------

def _slot_s(p: Prog, i: int, k: int) -> None:
    """Ii = the slot's state word k's address. Clobbers R1, R12"""
    _ireg(p, 1, 3)
    p.iconst(12, 4 * (K.S0 + k))
    p.iop(1, 12, "+", 1)
    p.seti(i, 1)


def _sub_end(p: Prog) -> None:
    """the end of a subroutine whose body ends in a branch (a loop's or a while's jump back): a NOP before its return,
    JUMP (M14, I12), so the two branches' last short words do not share a 48-bit fetch window (PRM 4-12/4-14, the
    branch target buffer; manual_evidence's branch pairs: none of SWAVE's). A cycle a call"""
    p.e("NOP;", "not two branches in one 48-bit window (PRM 4-12): the return after the jump back")


def _ring_in(p: Prog, sc: Sc) -> None:
    """the slot's ring (state words 0..31) to the L1 ring's first 32 words, its other 32 zeros (the
    Monomachine's ring is 64 words; each block clears the block before). Clobbers R0, R1, R3, R12, I1, I2"""
    def body():
        _slot_s(p, 1, 0)
        p.iconst(12, sc.RING)
        p.seti(2, 12)
        p.loop_r(0, 32, lambda: (p.ldpost(3, 1), p.stpost(2, 3)))
        p.iconst(3, 0)
        p.loop_r(0, 32, lambda: p.stpost(2, 3))
        _sub_end(p)
    p.call("sw_rin", body)


def _ring_out(p: Prog, sc: Sc) -> None:
    """the next block's 32 words (the ring from this block's base + 16) to the slot. Clobbers R0, R1, R3,
    R12, I1, I2"""
    def body():
        _slot_s(p, 1, 0)
        p.ld(3, sc.w["rb"])
        p.iconst(12, 64)
        p.iop(3, 12, "+", 3)
        p.seti(2, 3)
        p.loop_r(0, 32, lambda: (p.ldpost(3, 2), p.stpost(1, 3)))
        _sub_end(p)
    p.call("sw_rout", body)


def _group(p: Prog, mL: C.Layout, sc: Sc, setup) -> None:
    """a block's start: the first of a render (VW i3 1 or 2) sets the render up (SETUP) and brings the ring
    in, the block at its start; the second (3) the block 16 words on. Then the kernel's base (VW i4: 1 L1)"""
    C.vw(p, 1, "i3")
    p.iconst(12, 3)

    def first():
        setup()
        _ring_in(p, sc)
        p.iconst(1, sc.RING)
        _st(p, sc, "rb", 1)

    def second():
        p.iconst(1, sc.RING + 4 * 16)
        _st(p, sc, "rb", 1)
    p.if_(1, "NE", 12, first, second, kind="i")
    C.vw(p, 1, "i4")
    p.iconst(2, sw_k(mL) + 4 * 0x21)
    p.ifz(1, "NE", lambda: p.iconst(2, sc.KL1 + 4 * 0x21))
    _st(p, sc, "kb", 2)


def _ungroup(p: Prog, sc: Sc) -> None:
    """a block's end: the last of a render (VW i3 1 or 3) puts the ring back (and leaves i3 1: a block
    without pitch() before it is a render of its own); the first of two (2) marks the next (3)"""
    C.vw(p, 1, "i3")
    p.iconst(12, 2)

    def last():
        _ring_out(p, sc)
        p.iconst(1, 1)
        C.vws(p, "i3", 1)
    p.if_(1, "NE", 12, last, lambda: (p.iconst(1, 3), C.vws(p, "i3", 1)), kind="i")


# -- an oscillator's steps (the kernel's event builders $3D3/$3E0 and step adder $3AA) -------------------------

def _word(p: Prog, ia: int, k1: int, k2: int, ro: int) -> None:
    """ring word ro (from I5) += floor((K[k1] x1 + K[k2] y0) / 2^23), the kernel's words from Iia (R13 = x1 << 8,
    R14 = y0 << 8, R15 = x1 << 9, R7 = y0 << 9): the 56300's ring << 24 + 2 K1 x1 + 2 K2 y0, limited (never:
    STEP_BOUND). The floors of the two products (SSF) and the carry of their remainders: each product's low word
    by x << 9 is its remainder (A mod 2^23) << 9, so their sum carries out of bit 31 just when the remainders
    reach 2^23 (dsl.add_if_carry: IF AC h = h + 1). 12 instructions (15 with the carry by shifts, to 0.648-t17's
    first build)"""
    p.ldi(8, k1, ia)
    p.ldi(9, k2, ia)
    p.mul_ssf(10, 8, 13)
    p.mul_ssf(11, 9, 14)                         # the products' floors
    p.mul_ssi(8, 8, 15)
    p.mul_ssi(9, 9, 7)                           # their remainders << 9
    p.iop(10, 10, "+", 11)                       # h: the floors
    p.add_if_carry(8, 8, 9, 10)                  # and the remainders' carry
    p.ldi(11, ro, 5)
    p.iop(11, 11, "+", 10)
    p.sti(ro, 5, 11)
    if p.run and STRICT:
        assert -(1 << 23) <= s32(p.r[11]) < (1 << 23), "SWAVE: a ring word past full scale (STEP_BOUND)"


def _advance(p: Prog) -> None:
    """the phase (R0, R1) on by the period at I0; I0 to the table's other pair (R6 = 2 x the table + 12)"""
    p.ldi(8, 1, 0)
    p.iop(1, 8, "+", 1)
    p.ldi(8, 0, 0)
    p.iop(0, 8, "+", 0)
    p.lsh(9, 1, -24)
    p.iop(0, 9, "+", 0)
    p.iop(1, 1, "AND", 5)
    _ireg(p, 8, 0)
    p.iop(8, 6, "-", 8)
    p.seti(0, 8)


def _osc_body(p: Prog, sc: Sc, steps: bool) -> None:
    """an oscillator's block: while its phase (R0 = its high word - 16, R1 its low) is 16 samples or less, a
    step there (STEPS: the kernel's phase the fraction's top 5 bits, the step's own fraction the rest, its
    level the pair's at I0), then the phase on by the pair's period and I0 to the other pair; R0 is left the
    next block's phase less 16 (as the Monomachine's). R6: 2 x the table + 12. First the periods (each >= 0,
    their whole samples together 1 or more: two steps move the phase a sample, so the loop ends within 35
    steps) and the phase (>= 0), each always so (test_t17_swave). Clobbers R2-R5, R7-R15, I1, I2, I5"""
    p.iconst(3, 1)
    p.iconst(5, M24)
    p.iconst(12, -12)
    p.iop(8, 12, "+", 6)
    p.lsh(8, 8, -1)
    p.seti(1, 8)
    p.ldi(9, 0, 1)
    p.ldi(10, TAB_N // 2, 1)
    p.iop(11, 9, "MIN", 10)
    p.iop(9, 9, "+", 10)
    if p.run and STRICT:
        assert s32(p.r[11]) >= 0 and s32(p.r[9]) >= 1, "SWAVE: a period under the machines' least"

    def run():
        p.iconst(12, -16)
        if p.run and STRICT:
            assert s32(p.r[0]) >= -16, "SWAVE: a phase under 0"
        p.if_(0, "LT", 12, lambda: (p.iconst(0, -16), p.iconst(1, 0)), kind="i")
        p.iop(1, 1, "AND", 5)                    # the fraction's 24 bits (a set-up voice's always are)
        if steps:
            p.ld(2, sc.w["rb"])
            p.iconst(12, 64)
            p.iop(2, 12, "+", 2)                 # the ring at sample 16 of the phase's count
            p.ld(4, sc.w["kb"])

        def test():
            p.iop(8, 0, "MIN", 3)
            p.lsh(8, 8, 24)
            p.iop(8, 8, "+", 1)                  # <= 0: the phase at most 16 samples
            if p.run:
                return s32(p.r[8]) <= 0
            return "LE"

        def ev():
            if not steps:
                _advance(p)
                return
            p.lsh(8, 0, 2)
            p.iop(8, 8, "+", 2)
            p.seti(5, 8)                         # the ring at the step's sample
            p.lsh(9, 1, -19)
            p.lsh(9, 9, 2)                       # 4 x the kernel's phase
            p.iop(10, 4, "-", 9)
            p.seti(1, 10)                        # the first half's taps: K[0x21 - phase + 32 n], 32 n + 1
            p.iop(10, 9, "+", 4)
            p.seti(2, 10)                        # the second's: K[0x1E1 + phase - 32 n], 0x1E0 + ...
            p.lsh(9, 1, 5)
            p.iop(9, 9, "AND", 5)                # the step's fraction f
            p.ldi(10, 2, 0)                      # its level
            p.lsh(11, 10, 7)
            p.mul_ssf(15, 11, 9)                 # x1 = floor(level f / 2^24)
            p.iconst(12, 0)
            p.iop(11, 12, "-", 11)
            p.mul_ssf(11, 11, 9)
            p.iop(7, 11, "+", 10)                # y0 = level + floor(-level f / 2^24)
            p.lsh(13, 15, 8)
            p.lsh(14, 7, 8)
            p.lsh(15, 15, 9)                     # x1, y0 << 9 for the remainders (_word)
            p.lsh(7, 7, 9)
            _advance(p)
            for n in range(16):
                _word(p, 1, 32 * n, 32 * n + 1, n)
                _word(p, 2, 0x1C0 - 32 * n, 0x1BF - 32 * n, 16 + n)
        _while(p, test, ev)
    p.ifz(11, "GE", lambda: p.if_(9, "GE", 3, run, kind="i"))


def _osc(p: Prog, sc: Sc, k: int, s_ph: int, s_t: int | None, quiet: bool) -> None:
    """oscillator k's block: its phase (state words s_ph, s_ph + 1) and pair (state word s_t: 0, 1; None: the
    first, its two pairs the same) through sw_osc; QUIET: where its two levels are both 0, through sw_adv (the
    phase alone: its steps would add nothing). Clobbers R0-R15, I0-I2, I5"""
    tab = sc.tab(k)
    C.st(p, 0, s_ph)
    p.iconst(12, -16)
    p.iop(0, 12, "+", 0)
    C.st(p, 1, s_ph + 1)
    p.iconst(12, tab)
    if s_t is None:
        p.seti(0, 12)
    else:
        C.st(p, 8, s_t)
        p.iconst(9, 1)
        p.iop(8, 8, "AND", 9)                    # 0 or 1 (a set-up voice's always is)
        p.lsh(9, 8, 3)
        p.lsh(8, 8, 2)
        p.iop(8, 8, "+", 9)                      # 12 bytes a pair
        p.iop(8, 12, "+", 8)
        p.seti(0, 8)
    p.iconst(6, 2 * tab + 4 * (TAB_N // 2))

    def steps():
        p.call("sw_osc", lambda: (_osc_body(p, sc, True), _sub_end(p)))

    def adv():
        p.call("sw_adv", lambda: (_osc_body(p, sc, False), _sub_end(p)))
    if quiet:
        p.ld(8, tab + 8)
        p.ld(9, tab + 20)
        p.iop(8, 8, "OR", 9)
        p.ifz(8, "NE", steps, adv)
    else:
        steps()
    C.sts(p, s_ph, 0)
    C.sts(p, s_ph + 1, 1)
    if s_t is not None:
        _ireg(p, 8, 0)
        p.iconst(12, -tab)
        p.iop(8, 12, "+", 8)
        p.lsh(8, 8, -3)                          # 0 or 12 bytes: 0 or 1
        C.sts(p, s_t, 8)


def _rescale(p: Prog, sc: Sc) -> None:
    """a phase (qh, ql) for a new period (rph, rpl) after the increment's high word changed (rx the old one's),
    as the renders': a = floor(2 rx P / 2^24) normalised (CLB, NORMF: its top bit m to 46), x0 = its high word
    floor(a 2^(22 - m)); the phase floor(2 x0 q / 2^24) shifted by 22 - m (NORMF: right, or left), limited
    to 48 bits"""
    def body():
        _ld(p, 1, sc, "rx")
        _ld(p, 2, sc, "rph")
        _ld(p, 3, sc, "rpl")
        _mul48(p, 4, 5, 1, 2, 3, 8, 9)
        p.iconst(0, 0)
        p.iconst(6, 0)                           # x0
        p.iconst(7, 0)                           # s = 46 - m (a = 0: x0 0, the phase 0 either way)

        def hi():                                # m = 24 + msb(H): x0 = H << s' | L >> (24 - s'), s' = 22 - msb(H)
            _msb(p, 8, 4, 0)
            p.iconst(12, 22)
            p.iop(7, 12, "-", 8)
            _ashv(p, 6, 4, 7)
            p.iconst(12, -24)
            p.iop(10, 12, "+", 7)
            _ashv(p, 11, 5, 10)
            p.iop(6, 6, "OR", 11)

        def lo():
            def nz():                            # m = msb(L): s = 46 - m; x0 = L << (s - 24)
                _msb(p, 8, 5, 0)
                p.iconst(12, 46)
                p.iop(7, 12, "-", 8)
                p.iconst(12, -24)
                p.iop(10, 12, "+", 7)
                _ashv(p, 6, 5, 10)
            p.ifz(5, "NE", nz)
        p.ifz(4, "NE", hi, lo)
        _ld(p, 2, sc, "qh")
        _ld(p, 3, sc, "ql")
        _mul48(p, 8, 9, 6, 2, 3, 10, 11)
        p.iconst(12, -24)
        p.iop(10, 12, "+", 7)                    # k = s - 24 = 22 - m

        def right():                             # >> k (0..22)
            p.iconst(12, 24)
            p.iop(11, 12, "-", 10)
            _ashv(p, 13, 8, 11)
            p.iconst(12, 0)
            p.iop(14, 12, "-", 10)
            _ashv(p, 15, 9, 14)
            p.iop(9, 13, "OR", 15)
            p.iconst(12, M24)
            p.iop(9, 9, "AND", 12)
            _ashv(p, 8, 8, 14)

        def left():                              # << j = -k (1..24): the high word wraps as the 56 bits
            p.iconst(12, 0)
            p.iop(11, 12, "-", 10)
            p.iconst(12, -24)
            p.iop(14, 12, "+", 11)
            _ashv(p, 15, 9, 14)
            _ashv(p, 8, 8, 11)
            p.iop(8, 8, "OR", 15)
            _ashv(p, 9, 9, 11)
            p.iconst(12, M24)
            p.iop(9, 9, "AND", 12)
        p.ifz(10, "GE", right, left)
        _lim48(p, 8, 9)
        _st(p, sc, "qh", 8)
        _st(p, sc, "ql", 9)
    p.call("sw_rsc", body)


def _rescale_osc(p: Prog, sc: Sc, s_ph: int, rx: int, rph: int, rpl: int) -> None:
    """the phase at state words s_ph, s_ph + 1 rescaled (registers: rx the old increment's high word; rph, rpl
    the new period)"""
    _st(p, sc, "rx", rx)
    _st(p, sc, "rph", rph)
    _st(p, sc, "rpl", rpl)
    C.st(p, 1, s_ph)
    _st(p, sc, "qh", 1)
    C.st(p, 1, s_ph + 1)
    _st(p, sc, "ql", 1)
    _rescale(p, sc)
    _ld(p, 1, sc, "qh")
    C.sts(p, s_ph, 1)
    _ld(p, 1, sc, "ql")
    C.sts(p, s_ph + 1, 1)


# -- the integrator, the DC filter, the subs, the output ------------------------------------------------------

def _integ(p: Prog, sc: Sc, k_a: int, gain: int, load_c) -> None:
    """X[n] = lim(a), a += 2 gain ring[n] - 2 c lim(a), n = 0..15 (load_c(d): Rd = c; the ring from rb); a from
    the slot's word k_a (<< 24), left there as lim(a). Clobbers R0-R11, R13-R15, I1, I2"""
    load_c(3)
    p.iconst(12, 0)
    p.iop(3, 12, "-", 3)
    p.lsh(4, 3, 1)                               # -2 c
    p.lsh(3, 3, 8)                               # -c << 8
    p.iconst(1, gain << 8)
    p.iconst(2, 2 * gain)
    p.iconst(5, TOP)
    p.iconst(6, BOTTOM)
    p.iconst(7, M24)
    C.st(p, 8, k_a)
    p.iconst(9, 0)
    p.ld(12, sc.w["rb"])
    p.seti(1, 12)
    p.iconst(12, sc.X)
    p.seti(2, 12)

    def one():
        p.iop(10, 8, "MIN", 5)
        p.iop(10, 10, "MAX", 6)                  # y0 = lim(a)
        p.stpost(2, 10)
        p.ldpost(11, 1)
        p.mul_ssf(13, 1, 11)
        p.mul_ssf(14, 3, 10)
        p.iop(13, 13, "+", 14)                   # h: the products' floors
        p.mul_ssi(14, 2, 11)
        p.mul_ssi(15, 4, 10)
        p.iop(14, 14, "+", 15)                   # their sum, mod 2^32
        p.lsh(15, 13, 24)
        p.iop(14, 14, "-", 15)                   # the remainders: 0 .. 2^25
        p.iop(9, 9, "+", 14)
        p.lsh(14, 9, -24)
        p.iop(8, 8, "+", 13)
        p.iop(8, 8, "+", 14)
        p.iop(9, 9, "AND", 7)
    p.loop_r(0, 16, one)
    p.iop(8, 8, "MIN", 5)
    p.iop(8, 8, "MAX", 6)
    C.sts(p, k_a, 8)


def _dc(p: Prog, sc: Sc, shift: int, k_s: int, k_x: int, load_c) -> None:
    """the DC filter on X, in place: X[n] = lim(a << shift), then a += 2 y1 (x[n] - x0) - 2 c lim(a), x0 =
    x[n] (c the table word: load_c(d); y1 = lim((2 x 0x7FFFFF - c) >> 1)); a from the slot's word k_s, left as
    lim(a); x0 the slot's word k_x. Clobbers R0-R11, R13-R15, I1"""
    load_c(3)
    p.iconst(12, 2 * 0x7FFFFF)
    p.iop(1, 12, "-", 3)
    p.ash(1, 1, -1)
    _lim(p, 1)
    p.lsh(1, 1, 1)                               # 2 y1
    p.iconst(12, 0)
    p.iop(3, 12, "-", 3)
    p.lsh(2, 3, 8)                               # -c << 8
    p.lsh(3, 3, 1)                               # -2 c
    C.st(p, 4, k_x)
    C.st(p, 8, k_s)
    p.iconst(9, 0)
    p.iconst(5, TOP)
    p.iconst(6, BOTTOM)
    p.iconst(7, M24)
    p.iconst(12, sc.X)
    p.seti(1, 12)

    def one():
        p.lsh(10, 8, shift)
        p.lsh(11, 9, shift - 24)
        p.iop(10, 10, "OR", 11)
        p.iop(10, 10, "MIN", 5)
        p.iop(10, 10, "MAX", 6)                  # lim(a << shift)
        p.iop(11, 8, "MIN", 5)
        p.iop(11, 11, "MAX", 6)                  # y0 = lim(a)
        p.ldi(13, 0, 1)
        p.stpost(1, 10)
        p.iop(14, 13, "-", 4)                    # x[n] - x0
        p.ipass(4, 13)
        p.lsh(15, 14, 7)
        p.mul_ssf(15, 15, 1)
        p.mul_ssf(13, 2, 11)
        p.iop(15, 15, "+", 13)                   # h
        p.mul_ssi(14, 14, 1)
        p.mul_ssi(13, 3, 11)
        p.iop(14, 14, "+", 13)
        p.lsh(13, 15, 24)
        p.iop(14, 14, "-", 13)
        p.iop(9, 9, "+", 14)
        p.lsh(14, 9, -24)
        p.iop(8, 8, "+", 15)
        p.iop(8, 8, "+", 14)
        p.iop(9, 9, "AND", 7)
    p.loop_r(0, 16, one)
    p.iop(8, 8, "MIN", 5)
    p.iop(8, 8, "MAX", 6)
    C.sts(p, k_s, 8)
    C.sts(p, k_x, 4)


def _sub_body(p: Prog, mL: C.Layout, sc: Sc) -> None:
    """one sine sub-oscillator into X. Words: a (ah, al: this sub's increment is a >> 1, left in a for the
    next), si (the last increment; left the new), sp (its phase: the sine's index, fraction), lev. The
    increment ramps from the last toward the new by (new - last) >> 4 a sample, the phase moving by it; each
    even sample the sine read between two words, each odd sample the word after its index (the
    Monomachine's), times lev, added and limited. A level of 0 adds nothing: the phase moves by the sixteen
    increments' sum at once"""
    _ld(p, 8, sc, "ah")
    _ld(p, 9, sc, "al")
    _shr(p, 8, 9, 1, 10)                         # a >> 1: the new increment
    _st(p, sc, "ah", 8)
    _st(p, sc, "al", 9)
    _ld(p, 13, sc, "sih")
    _ld(p, 14, sc, "sil")                        # the last
    _st(p, sc, "sih", 8)
    _st(p, sc, "sil", 9)
    _sub48(p, 8, 9, 13, 14, 10)
    _shr(p, 8, 9, 4, 10)                         # the ramp's step
    p.ipass(10, 8)
    p.ipass(11, 9)
    p.ipass(8, 13)
    p.ipass(9, 14)                               # R8, R9: the increment (from the last)
    p.ipass(13, 10)
    p.ipass(14, 11)                              # R13, R14: the step
    _ld(p, 10, sc, "spi")
    _ld(p, 11, sc, "spl")
    _ld(p, 7, sc, "lev")

    def silent():                                # the phase on by 16 last + 136 step = 16 (last + 8 step) + 8 step
        _shl(p, 13, 14, 3, 15)
        _add48(p, 8, 9, 13, 14, 15)
        _shl(p, 8, 9, 4, 15)
        _add48(p, 8, 9, 13, 14, 15)
        _add48(p, 10, 11, 8, 9, 15)
        p.iconst(12, 0x1FFF)
        p.iop(10, 10, "AND", 12)

    def heard():
        p.lsh(7, 7, 8)
        p.iconst(1, 23)
        p.iconst(2, M24)
        p.iconst(3, 0x1FFF)
        p.iop(10, 10, "AND", 3)                  # the index (a set-up voice's always within the sine)
        p.iconst(4, mL.FM["sine"])
        p.iconst(5, TOP)
        p.iconst(6, BOTTOM)
        p.iconst(12, sc.X)
        p.seti(2, 12)

        def at():                                # I1: the sine's word at the phase's index
            p.lsh(12, 10, 2)
            p.iop(12, 12, "+", 4)
            p.seti(1, 12)

        def mix():                               # X[n] = lim(X[n] + floor(lev R15 / 2^23))
            p.mul_ssf(15, 7, 15)
            p.ldi(12, 0, 2)
            p.iop(15, 15, "+", 12)
            p.iop(15, 15, "MIN", 5)
            p.iop(15, 15, "MAX", 6)
            p.stpost(2, 15)

        def move():                              # the increment a step on, the phase on by it
            p.iop(9, 14, "+", 9)
            p.lsh(15, 9, -24)
            p.iop(8, 8, "+", 15)
            p.iop(8, 8, "+", 13)
            p.iop(9, 9, "AND", 2)
            p.iop(11, 11, "+", 9)
            p.lsh(12, 11, -24)
            p.iop(10, 10, "+", 12)
            p.iop(10, 10, "+", 8)
            p.iop(10, 10, "AND", 3)
            p.iop(11, 11, "AND", 2)

        def pair():
            at()
            p.ldi(12, 0, 1)
            p.fix_by(12, 12, 1)                  # t0
            p.ldi(15, 1, 1)
            p.fix_by(15, 15, 1)                  # t1
            p.iop(15, 15, "-", 12)
            p.lsh(15, 15, 7)
            p.mul_ssf(15, 15, 11)
            p.iop(15, 15, "+", 12)               # t0 + floor(f (t1 - t0) / 2^24)
            mix()
            move()
            at()
            p.ldi(15, 1, 1)
            p.fix_by(15, 15, 1)                  # the odd sample: the word after its index
            mix()
            move()
        p.loop_r(0, 8, pair)
    p.ifz(7, "EQ", silent, heard)
    _st(p, sc, "spi", 10)
    _st(p, sc, "spl", 11)


def _subs(p: Prog, mL: C.Layout, sc: Sc, s_si: int, s_sp: int) -> None:
    """the two subs (levels lev1, lev2) into X; their increments from l40, the last kept at state words s_si
    (2 x 2), their phases at s_sp (2 x 2)"""
    _ld(p, 1, sc, "l40h")
    _st(p, sc, "ah", 1)
    _ld(p, 1, sc, "l40l")
    _st(p, sc, "al", 1)
    for s in range(2):
        for k, name in enumerate(("sih", "sil", "spi", "spl")):
            C.st(p, 1, (s_si if k < 2 else s_sp) + 2 * s + k % 2)
            _st(p, sc, name, 1)
        _ld(p, 1, sc, ("lev1", "lev2")[s])
        _st(p, sc, "lev", 1)
        p.call("sw_sub", lambda: _sub_body(p, mL, sc))
        for k, name in enumerate(("sih", "sil", "spi", "spl")):
            _ld(p, 1, sc, name)
            C.sts(p, (s_si if k < 2 else s_sp) + 2 * s + k % 2, 1)


def _out(p: Prog, sc: Sc) -> None:
    """X's 16 words to the voice's stream (I4), as Q23 floats. Clobbers R0-R2, R12, I1"""
    p.iconst(12, sc.X)
    p.seti(1, 12)
    p.iconst(2, -23)

    def one():
        p.ldpost(1, 1)
        p.float_(1, 1, 2)
        p.stpost(4, 1)
    p.loop_r(0, 16, one)


# -- the pitch -----------------------------------------------------------------------------------------------

def _exp_pair(p: Prog, mL: C.Layout, sc: Sc, F: int) -> None:
    """from the pitch word in RF (octave F >> 11 <= 11): the base period P0 = 2 0x17A6 (E[0x7FF - f] >> oct)
    to P0h, P0l and its increment I0 = 2 0x56982B (E[f] >> (12 - oct)) to I0h, I0l (E the exp table, f =
    F & 0x7FF). RF untouched. Clobbers R2-R11, R12, I1"""
    p.lsh(2, F, -11)
    p.iconst(12, 0x7FF)
    p.iop(3, F, "AND", 12)
    p.iop(4, 12, "-", 3)
    _tab(p, 5, mL.SW["exp"], 4)
    p.iconst(12, 0)
    p.iop(6, 12, "-", 2)
    _ashv(p, 5, 5, 6)
    p.iconst(10, 0x17A6)
    _mpy(p, 8, 9, 10, 5, 11)
    _st(p, sc, "P0h", 8)
    _st(p, sc, "P0l", 9)
    _tab(p, 5, mL.SW["exp"], 3)
    p.iconst(12, -12)
    p.iop(6, 12, "+", 2)
    _ashv(p, 5, 5, 6)
    p.iconst(10, 0x56982B)
    _mpy(p, 8, 9, 5, 10, 11)
    _st(p, sc, "I0h", 8)
    _st(p, sc, "I0l", 9)


def _times(p: Prog, tbase: int, add: int, idx: str, sc: Sc, xh: str, xl: str, shift: int) -> None:
    """(R8, R9) = lim48(floor(2 T X / 2^24) << shift): T the table word at word idx (+ ADD), X the pair at
    words xh, xl. Clobbers R2-R5, R10, R11, R12, I1"""
    _ld(p, 4, sc, idx)
    _tab(p, 5, tbase, 4)
    if add:
        p.iconst(12, add)
        p.iop(5, 12, "+", 5)
    _ld(p, 2, sc, xh)
    _ld(p, 3, sc, xl)
    _mul48(p, 8, 9, 5, 2, 3, 10, 11)
    _shl(p, 8, 9, shift, 10)
    _lim48(p, 8, 9)


def _l40(p: Prog, sc: Sc) -> None:
    """the subs' l40 = lim48(floor(2 x 0x17C6F9 A / 2^24)) (A: VW i1, i2) to l40h, l40l. Clobbers R1-R3,
    R8-R12"""
    C.vw(p, 2, "i1")
    C.vw(p, 3, "i2")
    _st(p, sc, "Ah", 2)
    _st(p, sc, "Al", 3)
    p.iconst(1, 0x17C6F9)
    _mul48(p, 8, 9, 1, 2, 3, 10, 11)
    _lim48(p, 8, 9)
    _st(p, sc, "l40h", 8)
    _st(p, sc, "l40l", 9)


def _leak(p: Prog, mL: C.Layout, sc: Sc, off: int) -> None:
    """the integrator's leak for the word F: m = 0x15555 F (< 2^31), its row r = (2 m >> 24) - off and
    fraction f = 2 m mod 2^24 (both 0 where r < 0); c = T[r] + floor(f (T[r + 1] - T[r]) / 2^24) to cF.
    Clobbers R1-R5, R12, I1"""
    _ld(p, 1, sc, "F")
    p.iconst(12, 0x15555)
    p.mul_ssi(1, 1, 12)
    p.lsh(2, 1, -23)
    p.iconst(12, -off)
    p.iop(2, 12, "+", 2)                         # r
    p.lsh(3, 1, 1)
    p.iconst(12, M24)
    p.iop(3, 3, "AND", 12)                       # f
    p.ifz(2, "LT", lambda: (p.iconst(2, 0), p.iconst(3, 0)))
    _tab(p, 4, mL.SW["leak"], 2)
    p.inc(2)
    _tab(p, 5, mL.SW["leak"], 2)
    p.iop(5, 5, "-", 4)
    p.lsh(3, 3, 7)
    p.mul_ssf(12, 3, 5)
    p.iop(5, 12, "+", 4)
    _st(p, sc, "cF", 5)


def _dc_index(p: Prog, sc: Sc, mul: int) -> None:
    """the DC filter's row for F: clamp(floor(2 mul F / 2^24) - 0x80, 0, 0x63F) to dF. Clobbers R1, R12"""
    _ld(p, 1, sc, "F")
    p.iconst(12, mul << 8)
    p.mul_ssf(1, 12, 1)
    p.iconst(12, -0x80)
    p.iop(1, 12, "+", 1)
    p.iconst(12, 0)
    p.iop(1, 1, "MAX", 12)
    p.iconst(12, 0x63F)
    p.iop(1, 1, "MIN", 12)
    _st(p, sc, "dF", 1)


def _dc_next(p: Prog, mL: C.Layout, sc: Sc, k: int) -> None:
    """the DC filter's coefficient for the next block (its row dF's word) to the slot's word k (the state holds
    the coefficient, not the row: no state word is ever an index). Clobbers R1, R2, R12, I1"""
    _ld(p, 1, sc, "dF")
    _tab(p, 2, mL.SW["dc"], 1)
    C.sts(p, k, 2)


def _dc_rest(p: Prog, mL: C.Layout, k: int) -> None:
    """init: the DC filter's coefficient at rest, row 0's word, to the slot's word k. Clobbers R1, R2, R12, I1"""
    p.iconst(1, 0)
    _tab(p, 2, mL.SW["dc"], 1)
    C.sts(p, k, 2)


def _pitch(p: Prog, mL: C.Layout) -> None:
    """VW i1, i2 = the increment A the Monomachine's kernel computes for VW F (dnfw.mnm.exact.increment): w =
    lim(E[F & 0x7FF] 2^(F >> 11) / 2^10), A = floor(0x1D22A w / 4); i3 = 2 (a render's two blocks); from F =
    KCOPY_F the kernel to L1 (i4 1; else 0: the blocks read it in L2). Clobbers R0-R5, R12, I1, I2"""
    sc = Sc(mL)
    C.vw(p, 1, "F")
    p.lsh(2, 1, -11)
    p.iconst(12, 0x7FF)
    p.iop(3, 1, "AND", 12)
    _tab(p, 4, mL.SW["exp"], 3)
    p.iconst(12, -10)
    p.iop(5, 12, "+", 2)
    _ashv(p, 4, 4, 5)
    p.iconst(12, TOP)
    p.iop(4, 4, "MIN", 12)
    p.iconst(12, 0x1D22A << 5)
    p.mul_ssf(5, 12, 4)
    C.vws(p, "i1", 5)
    p.iconst(12, 0x1D22A)
    p.mul_ssi(5, 12, 4)
    p.lsh(5, 5, -2)
    p.iconst(12, M24)
    p.iop(5, 5, "AND", 12)
    C.vws(p, "i2", 5)
    p.iconst(5, 2)
    C.vws(p, "i3", 5)
    p.iconst(12, KCOPY_F)

    def copy():
        _kernel_l1(p, mL, sc)
        p.iconst(5, 1)
        C.vws(p, "i4", 5)
    p.if_(1, "GE", 12, copy, lambda: (p.iconst(5, 0), C.vws(p, "i4", 5)), kind="i")


def _exact(A: int, F: int) -> dict:
    """the bench's: the golden block's F and A; each block a render of its own, the kernel read in L2"""
    A &= (1 << 56) - 1
    return {"F": F, "i1": (A >> 24) & 0xFFFFFFFF, "i2": A & M24, "i3": 1, "i4": 0}


def _zero_state(p: Prog, n: int) -> None:
    """the slot's state words 0..n-1 zeros. Clobbers R0, R1, R3, R12, I1"""
    _slot_s(p, 1, 0)
    p.iconst(3, 0)
    p.loop_r(0, n, lambda: p.stpost(1, 3))


def _setF(p: Prog, sc: Sc) -> None:
    """R1 = VW F (at most F_MAX: the DN2's top) to F"""
    C.vw(p, 1, "F")
    p.iconst(12, F_MAX)
    p.iop(1, 1, "MIN", 12)
    _st(p, sc, "F", 1)


def _split(p: Prog, sc: Sc, xh: str, xl: str, tab: int) -> None:
    """the two periods a pulse's width d splits the period X (words xh, xl) into: a = floor(2 d X / 2^24) and
    X - a, to the table TAB's two pairs. Clobbers R1-R5, R8-R12"""
    _ld(p, 1, sc, "d")
    _ld(p, 2, sc, xh)
    _ld(p, 3, sc, xl)
    _mul48(p, 8, 9, 1, 2, 3, 10, 11)
    p.st(tab, 8)
    p.st(tab + 4, 9)
    p.ipass(4, 8)
    p.ipass(5, 9)
    p.ipass(8, 2)
    p.ipass(9, 3)
    _sub48(p, 8, 9, 4, 5, 10)
    p.st(tab + 12, 8)
    p.st(tab + 16, 9)


def _levels(p: Prog, sc: Sc, k: int, a0: int, a1: int) -> None:
    """oscillator k's two levels from registers a0, a1"""
    p.st(sc.tab(k) + 8, a0)
    p.st(sc.tab(k) + 20, a1)


def _knob_q(p: Prog, d: int, k: int, c: int, sh: int, add: int = 0) -> None:
    """Rd = floor(knob k x c / 2^sh) + add (|knob x c| < 2^31). Clobbers R12"""
    C.knob(p, d, k)
    p.iconst(12, c)
    p.mul_ssi(d, d, 12)
    p.ash(d, d, -sh)
    if add:
        p.iconst(12, add)
        p.iop(d, 12, "+", d)


# -- SWAVE-SAW -----------------------------------------------------------------------------------------------

class Saw:
    NAME, ID = "SWAVE-SAW", 4
    PNAMES = ("UNIL", "UNIW", "UNIX", "---", "SUBX", "SUB1", "SUB2", "TUNE")
    DEFAULTS = (0, 0, 0, 0, 0, 0, 0, 64)
    # state words (after the ring's 32): phases (5 x 2), the increments' high words (5), the base's pair, the
    # integrator, its leak, the DC filter's coefficient (its row's word: the row is the last block's),
    # accumulator and last input, the subs' increments and phases
    S_PH, S_INC, S_T, S_INT, S_LEAK, S_DCC, S_DCS, S_DCX, S_SI, S_SP = 32, 42, 47, 48, 49, 50, 51, 52, 53, 57
    N = 61
    K_UNIL, K_UNIW, K_UNIX, K_SUBX, K_SUB1, K_SUB2 = 0, 1, 2, 4, 5, 6

    @staticmethod
    def init(p: Prog, L: C.Layout) -> None:
        """the Monomachine's: every phase, increment and filter at rest (the subs at the sine's start)"""
        _zero_state(p, Saw.N)
        _dc_rest(p, L, Saw.S_DCC)
        kernel_once(p, L)

    @staticmethod
    def trig(p: Prog, L: C.Layout) -> None:
        """none: the oscillators run on"""

    @staticmethod
    def pitch(p: Prog, L: C.Layout) -> None:
        _pitch(p, L)

    @staticmethod
    def exact(A: int, F: int, knobs, pre: int = 0) -> dict:
        return _exact(A, F)

    @staticmethod
    def _setup(p: Prog, mL: C.Layout, sc: Sc) -> None:
        S = Saw
        _setF(p, sc)
        _exp_pair(p, mL, sc, 1)
        _l40(p, sc)
        # the detuned pairs' rows: o1 = UNIW, o2 = UNIW / 2 rounded to even (the 56300's RND)
        C.knob(p, 8, S.K_UNIW)
        _st(p, sc, "o1", 8)
        p.lsh(9, 8, -1)
        p.iop(10, 8, "AND", 9)
        p.iconst(12, 1)
        p.iop(10, 10, "AND", 12)
        p.iop(9, 9, "+", 10)
        _st(p, sc, "o2", 9)
        # the base's table: its period twice (a saw has one edge), the levels below
        _ld(p, 1, sc, "P0h")
        _ld(p, 2, sc, "P0l")
        for at, r in ((0, 1), (1, 2), (3, 1), (4, 2)):
            p.st(sc.tab(0) + 4 * at, r)
        # the detuned's periods (PD, PU rows) and increments (WID down, up: the tables hold them less 0x400000)
        for k, tname, o, half in ((1, "pd", "o1", 0), (2, "pu", "o1", 128), (3, "pd", "o2", 0), (4, "pu", "o2", 128)):
            _times(p, mL.SW[tname], 0, o, sc, "P0h", "P0l", 1)
            for at, r in ((0, 8), (1, 9), (3, 8), (4, 9)):
                p.st(sc.tab(k) + 4 * at, r)
            _times(p, mL.DT["wid"] + 4 * half, 0x400000, o, sc, "I0h", "I0l", 1)
            _st(p, sc, f"t{k}", 8)
        _ld(p, 1, sc, "I0h")
        _st(p, sc, "t0", 1)
        # the base's increment's high word moved: every phase rescaled (each with its own old increment)
        C.st(p, 2, S.S_INC)

        def rescale():
            for k in range(5):
                C.st(p, 1, S.S_INC + k)
                p.ld(2, sc.tab(k))
                p.ld(3, sc.tab(k) + 4)
                _rescale_osc(p, sc, S.S_PH + 2 * k, 1, 2, 3)
        p.if_(1, "NE", 2, rescale, kind="i")
        for k in range(5):
            _ld(p, 1, sc, f"t{k}")
            C.sts(p, S.S_INC + k, 1)
        # the levels: the base's 0x1D41D + 0xEBE67 SUBX / 128 and 0x1D41D; the first pair's 0x1D41D UNIL / 128
        # (y22); the second's y22 UNIX / 128 (each floored)
        _knob_q(p, 1, S.K_SUBX, 0xEBE67, 7, 0x1D41D)
        p.iconst(2, 0x1D41D)
        _levels(p, sc, 0, 1, 2)
        _knob_q(p, 1, S.K_UNIL, 0x1D41D, 7)
        _levels(p, sc, 1, 1, 1)
        _levels(p, sc, 2, 1, 1)
        C.knob(p, 2, S.K_UNIX)
        p.mul_ssi(1, 1, 2)
        p.ash(1, 1, -7)
        _levels(p, sc, 3, 1, 1)
        _levels(p, sc, 4, 1, 1)
        for name, k in (("lev1", S.K_SUB1), ("lev2", S.K_SUB2)):
            C.knob(p, 1, k)
            p.lsh(1, 1, 12)
            _st(p, sc, name, 1)
        _leak(p, mL, sc, 0x14)
        _dc_index(p, sc, 0xB3333)

    @staticmethod
    def half(p: Prog, L: C.Layout) -> None:
        """16 samples into I4. Clobbers R0-R15, I0-I2, I5"""
        S, sc = Saw, Sc(L)
        _group(p, L, sc, lambda: Saw._setup(p, L, sc))
        _osc(p, sc, 0, S.S_PH, S.S_T, quiet=False)
        for k in range(1, 5):
            _osc(p, sc, k, S.S_PH + 2 * k, None, quiet=True)
        _integ(p, sc, S.S_INT, 0x7EB852, lambda d: C.st(p, d, S.S_LEAK))
        _ld(p, 1, sc, "cF")
        C.sts(p, S.S_LEAK, 1)

        def c_dc(d):
            C.st(p, d, S.S_DCC)
        _dc(p, sc, 3, S.S_DCS, S.S_DCX, c_dc)
        _dc_next(p, L, sc, S.S_DCC)
        _subs(p, L, sc, S.S_SI, S.S_SP)
        _out(p, sc)
        _ungroup(p, sc)


# -- SWAVE-PULS ----------------------------------------------------------------------------------------------

class Puls:
    NAME, ID = "SWAVE-PULS", 5
    PNAMES = ("UNIL", "UNIW", "SUB1", "SUB2", "PW", "PWAD", "PWRS", "TUNE")
    DEFAULTS = (0, 0, 0, 0, 64, 0, 0, 64)
    S_PH, S_T, S_LFO, S_INT, S_DCS, S_DCX, S_DCC, S_SI, S_SP = 32, 38, 41, 42, 43, 44, 45, 46, 50
    N = 54
    K_UNIL, K_UNIW, K_SUB1, K_SUB2, K_PW, K_PWAD, K_PWRS = 0, 1, 2, 3, 4, 5, 6

    @staticmethod
    def init(p: Prog, L: C.Layout) -> None:
        _zero_state(p, Puls.N)
        _dc_rest(p, L, Puls.S_DCC)
        kernel_once(p, L)

    @staticmethod
    def trig(p: Prog, L: C.Layout) -> None:
        """the Monomachine's: PWRS from 64 restarts the width's LFO"""
        C.knob(p, 1, Puls.K_PWRS)
        p.iconst(12, 64)
        p.if_(1, "GE", 12, lambda: (p.iconst(1, 0), C.sts(p, Puls.S_LFO, 1)), kind="i")

    @staticmethod
    def pitch(p: Prog, L: C.Layout) -> None:
        _pitch(p, L)

    @staticmethod
    def exact(A: int, F: int, knobs, pre: int = 0) -> dict:
        return _exact(A, F)

    @staticmethod
    def _setup(p: Prog, mL: C.Layout, sc: Sc) -> None:
        S = Puls
        _setF(p, sc)
        _l40(p, sc)
        # the period P = 0x2B1100 / A, A limited at 0x4074 << 24: A normalised (its top bit m to 46: x0 =
        # floor(A 2^(22 - m))), q = floor(0x2B1100 2^23 / x0) (the 56300's 24 DIVs), P = q 2^(41 - m)
        _ld(p, 4, sc, "Ah")
        _ld(p, 5, sc, "Al")
        p.iconst(12, 0x4074)
        p.if_(4, "GE", 12, lambda: (p.iconst(4, 0x4074), p.iconst(5, 0)), kind="i")
        p.iconst(0, 0)
        p.iconst(6, 0)                           # x0
        p.iconst(7, 0)                           # m

        def hi():
            _msb(p, 8, 4, 0)
            p.iconst(12, 24)
            p.iop(7, 12, "+", 8)                 # m = 24 + msb(H)
            p.iconst(12, 22)
            p.iop(9, 12, "-", 8)                 # 22 - msb(H)
            _ashv(p, 6, 4, 9)
            p.iconst(12, -24)
            p.iop(10, 12, "+", 9)
            _ashv(p, 11, 5, 10)
            p.iop(6, 6, "OR", 11)

        def lo():
            def nz():
                _msb(p, 7, 5, 0)                 # m = msb(L)
                p.iconst(12, 22)
                p.iop(10, 12, "-", 7)
                _ashv(p, 6, 5, 10)
            p.ifz(5, "NE", nz)
        p.ifz(4, "NE", hi, lo)
        if p.run:
            assert 17 <= s32(p.r[7]) <= 41, "SWAVE-PULS: an increment outside the kernel's"
        p.iconst(8, 0x2B1100)                    # the remainder
        p.ipass(9, 6)
        p.iconst(10, 0)                          # the quotient

        def bit():                               # restoring: one quotient bit
            p.lsh(8, 8, 1)
            p.lsh(10, 10, 1)
            p.iop(11, 8, "-", 9)
            p.ash(13, 11, -31)                   # -1 where the remainder is under x0
            p.iop(14, 9, "AND", 13)
            p.iop(8, 11, "+", 14)
            p.iop(10, 10, "+", 13)
            p.inc(10)
        p.loop_r(0, 23, bit)
        p.iconst(12, 17)
        p.iop(11, 12, "-", 7)
        _ashv(p, 8, 10, 11)                      # H = q >> (m - 17)
        p.iconst(12, 41)
        p.iop(11, 12, "-", 7)
        _ashv(p, 9, 10, 11)
        p.iconst(12, M24)
        p.iop(9, 9, "AND", 12)                   # L = (q << (41 - m)) mod 2^24
        _st(p, sc, "Ph", 8)
        _st(p, sc, "Pl", 9)
        # the detuned: Pm = max(0, P + (floor(-2 UNIW P / 2^24) >> 6)), Pp = P + (floor(2 UNIW P / 2^24) >> 6)
        C.knob(p, 1, S.K_UNIW)
        p.lsh(1, 1, 16)
        _st(p, sc, "u", 1)
        _ld(p, 2, sc, "Ph")
        _ld(p, 3, sc, "Pl")
        p.iconst(12, 0)
        p.iop(4, 12, "-", 1)
        _mul48(p, 8, 9, 4, 2, 3, 10, 11)
        _shr(p, 8, 9, 6, 10)
        _add48(p, 8, 9, 2, 3, 10)
        p.ifz(8, "LT", lambda: (p.iconst(8, 0), p.iconst(9, 0)))
        _lim48(p, 8, 9)
        _st(p, sc, "Pmh", 8)
        _st(p, sc, "Pml", 9)
        _ld(p, 1, sc, "u")
        _mul48(p, 8, 9, 1, 2, 3, 10, 11)
        _shr(p, 8, 9, 6, 10)
        _add48(p, 8, 9, 2, 3, 10)
        _st(p, sc, "Pph", 8)
        _st(p, sc, "Ppl", 9)
        # the levels: the base's +-0x70A3D; the detuned's floor(+-0x70A3D UNIL / 128)
        p.iconst(1, 0x70A3D)
        p.iconst(2, -0x70A3D)
        _levels(p, sc, 0, 1, 2)
        _knob_q(p, 1, S.K_UNIL, 0x70A3D, 7)
        _knob_q(p, 2, S.K_UNIL, -0x70A3D, 7)
        _levels(p, sc, 1, 1, 2)
        _levels(p, sc, 2, 1, 2)
        for name, k in (("lev1", S.K_SUB1), ("lev2", S.K_SUB2)):
            C.knob(p, 1, k)
            p.lsh(1, 1, 14)
            _st(p, sc, name, 1)
        _dc_index(p, sc, 0x80000)

    @staticmethod
    def _width(p: Prog, sc: Sc) -> None:
        """the block's width: the LFO on (lfo + PWAD << 7, as 24 bits), v = PW << 16 + lfo (less 2^24 from
        2^23), pw = min(|v|, 0x7FFFFF), d = 0x147AE + floor(0x7D70A4 pw / 2^23); the three oscillators'
        period pairs from P, Pp, Pm"""
        S = Puls
        C.knob(p, 1, S.K_PWAD)
        p.lsh(1, 1, 7)
        C.st(p, 8, S.S_LFO)
        p.iop(8, 8, "+", 1)
        p.lsh(8, 8, 8)
        p.ash(8, 8, -8)
        C.sts(p, S.S_LFO, 8)
        C.knob(p, 1, S.K_PW)
        p.lsh(1, 1, 16)
        p.iop(1, 8, "+", 1)                      # v
        p.iconst(12, 1 << 23)
        p.if_(1, "GE", 12, lambda: (p.iconst(12, -(1 << 24)), p.iop(1, 12, "+", 1)), kind="i")
        p.ifz(1, "LT", lambda: (p.iconst(12, 0), p.iop(1, 12, "-", 1)))
        p.iconst(12, TOP)
        p.iop(1, 1, "MIN", 12)
        p.iconst(12, 0x7D70A4 << 8)
        p.mul_ssf(1, 12, 1)
        p.iconst(12, 0x147AE)
        p.iop(1, 12, "+", 1)
        _st(p, sc, "d", 1)
        for k, (xh, xl) in enumerate((("Ph", "Pl"), ("Pph", "Ppl"), ("Pmh", "Pml"))):
            _split(p, sc, xh, xl, sc.tab(k))

    @staticmethod
    def _clamp(p: Prog, sc: Sc, k: int) -> None:
        """oscillator k's phase at most the period of the pair after its next (a new width's)"""
        S = Puls
        C.st(p, 1, S.S_T + k)
        p.iconst(12, 1)
        p.iop(1, 1, "AND", 12)                   # 0 or 1 (a set-up voice's always is)
        p.iop(1, 12, "-", 1)                     # the other pair
        p.lsh(2, 1, 3)
        p.lsh(8, 1, 2)
        p.iop(1, 8, "+", 2)                      # 12 bytes a pair
        p.iconst(12, sc.tab(k))
        p.iop(1, 12, "+", 1)
        p.seti(1, 1)
        p.ldi(13, 0, 1)
        p.ldi(14, 1, 1)
        C.st(p, 8, S.S_PH + 2 * k)
        C.st(p, 9, S.S_PH + 2 * k + 1)
        p.ipass(10, 13)
        p.ipass(11, 14)
        _sub48(p, 10, 11, 8, 9, 15)              # that period less the phase

        def clamp():
            C.sts(p, S.S_PH + 2 * k, 13)
            C.sts(p, S.S_PH + 2 * k + 1, 14)
        p.ifz(10, "LT", clamp)

    @staticmethod
    def half(p: Prog, L: C.Layout) -> None:
        """16 samples into I4. Clobbers R0-R15, I0-I2, I5"""
        S, sc = Puls, Sc(L)
        _group(p, L, sc, lambda: Puls._setup(p, L, sc))
        Puls._width(p, sc)
        for k in range(3):
            Puls._clamp(p, sc, k)
            _osc(p, sc, k, S.S_PH + 2 * k, S.S_T + k, quiet=k > 0)
        _integ(p, sc, S.S_INT, 0x333333, lambda d: p.iconst(d, 0x54))

        def c_dc(d):
            C.st(p, d, S.S_DCC)
        _dc(p, sc, 2, S.S_DCS, S.S_DCX, c_dc)
        _dc_next(p, L, sc, S.S_DCC)
        _subs(p, L, sc, S.S_SI, S.S_SP)
        _out(p, sc)
        _ungroup(p, sc)


# -- SWAVE-ENS -----------------------------------------------------------------------------------------------

class EnsDry:
    """SWAVE-ENS's render without its chorus (what the Monomachine's golden runs hold of it)"""
    NAME, ID = "SWAVE-ENS", 14
    PNAMES = ("PCH2", "PCH3", "PCH4", "WAVE", "PW", "CHRL", "CHRW", "TUNE")
    DEFAULTS = (63, 63, 63, 0, 64, 0, 127, 64)
    S_PH, S_INC, S_T, S_INT, S_LEAK, S_DCS, S_DCX = 32, 40, 44, 48, 49, 50, 51
    S_CNT, S_W, S_LA, S_LB, S_POS = 52, 53, 54, 55, 56
    N = 57
    K_PCH, K_WAVE, K_PW, K_CHRL, K_CHRW = (0, 1, 2), 3, 4, 5, 6
    CHORUS = False

    @staticmethod
    def init(p: Prog, L: C.Layout) -> None:
        """the Monomachine's: the oscillators and filters at rest; the chorus's LFO at (-1, 0), its gate shut
        for 64 blocks (the line's 1,024 words all written before it opens, so whatever the slot's delay area
        held is never heard)"""
        _zero_state(p, EnsDry.N)
        p.iconst(1, BOTTOM)
        C.sts(p, EnsDry.S_LA, 1)
        kernel_once(p, L)

    @staticmethod
    def trig(p: Prog, L: C.Layout) -> None:
        """none"""

    @staticmethod
    def pitch(p: Prog, L: C.Layout) -> None:
        _pitch(p, L)

    @staticmethod
    def exact(A: int, F: int, knobs, pre: int = 0) -> dict:
        return _exact(A, F)

    @staticmethod
    def _setup(p: Prog, mL: C.Layout, sc: Sc) -> None:
        S = EnsDry
        _setF(p, sc)
        p.iconst(12, 0x4D55)
        p.iop(1, 1, "MIN", 12)
        p.iconst(12, -0x800)
        p.iop(1, 12, "+", 1)
        p.iconst(12, 0)
        p.iop(1, 1, "MAX", 12)                   # its own pitch word: min(F, 0x4D55) - 0x800, at least 0
        _exp_pair(p, mL, sc, 1)
        # the width: d = 0x147AE + floor(0x7D70A4 PW / 128)
        _knob_q(p, 1, S.K_PW, 0x7D70A4, 7, 0x147AE)
        _st(p, sc, "d", 1)
        # the edges' levels: 0x5C28F + floor(-0x9DE7D WAVE / 128), 0x5C28F + floor(-0x1BDDA WAVE / 128)
        _knob_q(p, 1, S.K_WAVE, -0x9DE7D, 7, 0x5C28F)
        _st(p, sc, "bw", 1)
        _knob_q(p, 1, S.K_WAVE, -0x1BDDA, 7, 0x5C28F)
        _st(p, sc, "aw", 1)
        # each oscillator: its period and increment (a chord note's: the base's x its PCH rows' ratios x 4),
        # the phase rescaled where the increment's high word moved, the period split by the width, its levels
        # (0 for a ratio of 1: that note is muted)
        for k in range(4):
            if k == 0:
                _ld(p, 8, sc, "P0h")
                _ld(p, 9, sc, "P0l")
                _ld(p, 1, sc, "I0h")
                p.iconst(2, 1)
            else:
                C.knob(p, 1, S.K_PCH[k - 1])
                _st(p, sc, "n", 1)
                _times(p, mL.DT["pch"], 0, "n", sc, "I0h", "I0l", 2)
                _st(p, sc, "t0", 8)
                _ld(p, 4, sc, "n")
                _tab(p, 1, mL.DT["pch"], 4)
                p.iconst(12, -0x200000)
                p.iop(1, 12, "+", 1)             # 0: muted
                _st(p, sc, "t1", 1)
                _times(p, mL.SW["pp"], 0, "n", sc, "P0h", "P0l", 2)
                _ld(p, 1, sc, "t0")
                _ld(p, 2, sc, "t1")
            _st(p, sc, "Ph", 8)
            _st(p, sc, "Pl", 9)
            _st(p, sc, "t2", 2)
            C.st(p, 3, S.S_INC + k)
            C.sts(p, S.S_INC + k, 1)

            def rescale(k=k):
                _ld(p, 1, sc, "Ph")
                _ld(p, 2, sc, "Pl")
                _rescale_osc(p, sc, S.S_PH + 2 * k, 3, 1, 2)
            p.if_(1, "NE", 3, rescale, kind="i")
            _split(p, sc, "Ph", "Pl", sc.tab(k))
            _ld(p, 1, sc, "bw")
            _ld(p, 2, sc, "aw")
            _ld(p, 3, sc, "t2")
            p.ifz(3, "EQ", lambda: (p.iconst(1, 0), p.iconst(2, 0)))
            _levels(p, sc, k, 1, 2)
        _leak(p, mL, sc, 0x15)

    @classmethod
    def half(cls, p: Prog, L: C.Layout) -> None:
        """16 samples into I4 (Ens: the chorus's left). Clobbers R0-R15, I0-I2, I5"""
        S, sc = EnsDry, Sc(L)
        _group(p, L, sc, lambda: EnsDry._setup(p, L, sc))
        for k in range(4):
            _osc(p, sc, k, S.S_PH + 2 * k, S.S_T + k, quiet=k > 0)
        _integ(p, sc, S.S_INT, 0x400000, lambda d: C.st(p, d, S.S_LEAK))
        _ld(p, 1, sc, "cF")
        C.sts(p, S.S_LEAK, 1)

        def c_dc(d):
            p.iconst(1, 0)
            _tab(p, d, L.SW["dc"], 1)
        _dc(p, sc, 3, S.S_DCS, S.S_DCX, c_dc)
        if cls.CHORUS:
            _chorus(p, L, sc)
        else:
            _out(p, sc)
        _ungroup(p, sc)


def chorus_gain() -> int:
    """the chorus's gain for its left output with the gate open, floor(0x7FFFFF panR / 2^23) (panR the right
    pan word at the centre, sine[0x801 + 0x408]: the Monomachine's left output mixes the taps by the right's)"""
    from . import rom
    panR = rom.fm_sine()[(0x801 + 0x408) & 0x1FFF]
    return (0x7FFFFF * panR) >> 23


def _chorus(p: Prog, L: C.Layout, sc: Sc) -> None:
    """the Monomachine's chorus (its P:$145C48) on X (the render's words, both its inputs), its left output to
    I4: a gate (shut for 64 blocks from the machine's start), the mix w smoothed toward CHRL, two taps from a
    1,024-word line (the slot's delay area, as floats) 400 back, each moved by a quadrature LFO (a magic
    circle) and read between two words; out = lim(dry x + g0 tap1 + g2 tap2). The taps read the line 44 to
    740 words behind its write position, so a sample's write never meets a tap"""
    S = EnsDry
    GR = chorus_gain()
    C.st(p, 1, S.S_CNT)
    p.iconst(2, 1)
    p.iconst(12, 64)

    def shut():
        p.inc(1)
        p.iconst(2, 0)
    p.if_(1, "LT", 12, shut, kind="i")
    C.sts(p, S.S_CNT, 1)
    # w' = lim(floor((0x66666 CHRL + 0x79999A w) / 2^23)), CHRL = knob << 16; dry = 0x7FFFFF - w
    C.knob(p, 1, S.K_CHRL)
    p.lsh(1, 1, 16)
    C.st(p, 3, S.S_W)
    p.iconst(12, 0x66666 << 8)
    p.mul_ssf(8, 12, 1)
    p.iconst(12, 0x79999A << 8)
    p.mul_ssf(9, 12, 3)
    p.iop(8, 8, "+", 9)
    p.iconst(12, 0x66666)
    p.mul_ssi(9, 12, 1)
    p.iconst(12, 0x79999A)
    p.mul_ssi(10, 12, 3)
    p.iop(9, 9, "+", 10)
    p.lsh(10, 8, 23)
    p.iop(9, 9, "-", 10)
    p.lsh(9, 9, -23)
    p.iop(8, 8, "+", 9)
    _lim(p, 8)
    C.sts(p, S.S_W, 8)
    p.iconst(12, TOP)
    p.iop(1, 12, "-", 3)
    _lim(p, 1)
    _st(p, sc, "dry", 1)
    # nw = 0x7FFFFF - CHRW << 15; wp = floor(0x7FFFFF w / 2^23), wn = floor(w nw / 2^23); the gains (gate open)
    # g0 = floor(GR wp / 2^23), g2 = floor(wn GR / 2^23)
    C.knob(p, 1, S.K_CHRW)
    p.lsh(1, 1, 15)
    p.iconst(12, TOP)
    p.iop(1, 12, "-", 1)
    p.lsh(3, 3, 8)
    p.iconst(12, TOP)
    p.mul_ssf(4, 3, 12)
    p.mul_ssf(5, 3, 1)
    p.iconst(8, 0)
    p.iconst(9, 0)

    def opened():
        p.iconst(12, GR << 8)
        p.mul_ssf(8, 12, 4)
        p.mul_ssf(9, 12, 5)
    p.ifz(2, "NE", opened)
    _st(p, sc, "g0", 8)
    _st(p, sc, "g2", 9)
    # the LFO's accumulators from their words (low words 0), y1 = a's; the line's write position
    C.st(p, 1, S.S_LA)
    _st(p, sc, "lah", 1)
    _st(p, sc, "y1", 1)
    C.st(p, 1, S.S_LB)
    _st(p, sc, "lbh", 1)
    p.iconst(1, 0)
    _st(p, sc, "lal", 1)
    _st(p, sc, "lbl", 1)
    C.st(p, 1, S.S_POS)
    _st(p, sc, "wn", 1)
    K.delay_base(p, L.md, 14)                    # R14: the line (the slot's delay area); R15: its mask
    p.iconst(15, 1023)
    p.iconst(12, sc.X)
    p.seti(2, 12)

    def acc(h: str, l: str, y: int, c: int) -> None:
        """(h, l) += 2 c y (c a constant). Clobbers R8-R12"""
        _ld(p, 8, sc, h)
        _ld(p, 9, sc, l)
        p.iconst(12, c << 8)
        p.mul_ssf(10, 12, y)
        p.iconst(12, 2 * c)
        p.mul_ssi(11, 12, y)
        p.iconst(12, M24)
        p.iop(11, 11, "AND", 12)
        p.iop(9, 9, "+", 11)
        p.lsh(11, 9, -24)
        p.iop(8, 8, "+", 10)
        p.iop(8, 8, "+", 11)
        p.iop(9, 9, "AND", 12)
        _st(p, sc, h, 8)
        _st(p, sc, l, 9)

    def word(d: int, a: int) -> None:
        """Rd = the line's word at index Ra (masked), as the integer. Clobbers Ra, R12, I1"""
        p.iop(a, a, "AND", 15)
        p.lsh(a, a, 2)
        _add(p, a, a, 14)
        p.seti(1, a)
        p.ldi(d, 0, 1)
        p.iconst(12, 23)
        p.fix_by(d, d, 12)

    def tap(v: int, d: int) -> None:
        """Rd = the line at R7 + floor(0x154 v / 2^23), read toward the next word by the product's low 24
        bits. Clobbers R8-R12, I1"""
        p.iconst(12, 0x154 << 8)
        p.mul_ssf(8, v, 12)                      # the offset
        p.iconst(12, 2 * 0x154)
        p.mul_ssi(9, v, 12)
        p.iconst(12, M24)
        p.iop(9, 9, "AND", 12)                   # the fraction
        p.iop(8, 8, "+", 7)
        p.ipass(11, 8)
        word(10, 8)                              # y0
        p.inc(11)
        word(11, 11)                             # y1
        p.iop(11, 11, "-", 10)
        p.lsh(9, 9, 7)
        p.mul_ssf(9, 9, 11)
        p.iop(d, 9, "+", 10)

    def one():
        # the LFO: vb = lim(b), b -= 2 0xEF y1; va = lim(a), y1 = va, a += 2 0xEF vb
        _ld(p, 2, sc, "lbh")
        _lim(p, 2)
        _ld(p, 3, sc, "y1")
        acc("lbh", "lbl", 3, -0xEF)
        _ld(p, 3, sc, "lah")
        _lim(p, 3)
        _st(p, sc, "y1", 3)
        acc("lah", "lal", 2, 0xEF)
        _ld(p, 7, sc, "wn")
        p.iconst(12, -400)
        p.iop(7, 12, "+", 7)                     # the taps' base: 400 behind
        tap(3, 4)
        tap(2, 5)
        # out = lim(floor((dry x + g0 tap1 + g2 tap2) / 2^23)): the high words by SSF, their carry from the low
        p.ldpost(6, 2)                           # x
        _ld(p, 1, sc, "dry")
        _ld(p, 2, sc, "g0")
        _ld(p, 3, sc, "g2")
        p.lsh(13, 1, 8)
        p.mul_ssf(8, 13, 6)
        p.lsh(13, 2, 8)
        p.mul_ssf(9, 13, 4)
        p.iop(8, 8, "+", 9)
        p.lsh(13, 3, 8)
        p.mul_ssf(9, 13, 5)
        p.iop(8, 8, "+", 9)
        p.mul_ssi(9, 1, 6)
        p.mul_ssi(10, 2, 4)
        p.iop(9, 9, "+", 10)
        p.mul_ssi(10, 3, 5)
        p.iop(9, 9, "+", 10)
        p.lsh(10, 8, 23)
        p.iop(9, 9, "-", 10)
        p.lsh(9, 9, -23)
        p.iop(8, 8, "+", 9)
        _lim(p, 8)
        p.iconst(12, -23)
        p.float_(8, 8, 12)
        p.stpost(4, 8)
        # the line: x at its write position (a float), the position on
        _ld(p, 9, sc, "wn")
        p.iop(10, 9, "AND", 15)
        p.lsh(10, 10, 2)
        p.iop(10, 10, "+", 14)
        p.seti(1, 10)
        p.float_(10, 6, 12)
        p.sti(0, 1, 10)
        p.inc(9)
        _st(p, sc, "wn", 9)
    p.loop_r(0, 16, one)
    for h, s in (("lah", S.S_LA), ("lbh", S.S_LB)):
        _ld(p, 1, sc, h)
        _lim(p, 1)
        C.sts(p, s, 1)
    _ld(p, 1, sc, "wn")
    p.iop(1, 1, "AND", 15)
    C.sts(p, S.S_POS, 1)


class Ens(EnsDry):
    """SWAVE-ENS: the render, then the chorus"""
    CHORUS = True


MACHINES = (Saw, Puls, Ens)
assert all(M.N <= K.NS for M in MACHINES), "a SWAVE machine's state past the slot's"
