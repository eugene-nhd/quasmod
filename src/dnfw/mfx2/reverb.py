"""The Monomachine's REVERB (machine 13, P:$1453DC), ported like chorus.py (one MnM block a call).

research/mnmfx/reverb_ref.py (bit-exact with the MnM's DSP emulator) in float, rate-scaled: the mono
input (L + R) INP^2 x 2 through five all-passes (gains g x APK, g = fade (0.7 + 0.05 DEC)); six lines
(four static, two read 4 sin(phi) samples off, linearly), each through a one-pole low pass (DAMP's
table, 0 during the start-up fade), mixed by DEC's six-word rotation back into the lines with the
diffused input / 6; the wet: two sums of four line outputs x 2; the gate (follower, GATE's time,
re-opened by a rise); HP then LP one-poles; out = 4 (MIX wet + (1 - MIX) INP^2 dry).

Rate: line, all-pass and write-offset lengths x r; the modulation's phase step / r and its depth x r;
one-pole coefficients k' = 1 - (1 - k)^(1/r); the gate's counts x r, its ramps / r; the follower's
pole ^ (1/r). The gate closes by a smooth 0.99^(1/2r) a sample (the chip: x0.99 every other sample).
"""
from __future__ import annotations

import math

from ..perc.dsl import Prog, f32
from .chorus import LEVEL, MNM_RATE, scale

AP_LEN = [0x2E + 1, 0x42 + 1, 0x64 + 1, 0x94 + 1, 0xDE + 1]
AP_K = [0x84B9CB, 0x79512F, 0x89F06F, 0x719C8D, 0x94EBEE]
L_LEN = [0xA77, 0x99F, 0x723, 0x665, 0x800, 0x400]
L_WP = [0xA67, 0x98F, 0x713, 0x655, 0x577, 0x265]       # each line's write offset from its read
NAP, NL = 5, 6
# state words: kind, count, then per all-pass (ptr, w), per line (rp, wp, lp), the sine phase,
# the follower, the peak, the gate count and gain, HP (a, x) x2, LP x2
S = {"kind": 0, "count": 1, "ph": 2, "env": 3, "peak": 4, "cnt": 5, "gain": 6,
     "hpL": 7, "hxL": 8, "hpR": 9, "hxR": 10, "lpL": 11, "lpR": 12}
for _i in range(NAP):
    S[f"ap{_i}p"], S[f"ap{_i}w"], S[f"ap{_i}o"], S[f"ap{_i}n"] = (16 + 4 * _i + k for k in range(4))
for _i in range(NL):
    S[f"l{_i}r"], S[f"l{_i}w"], S[f"l{_i}a"] = 40 + 3 * _i, 41 + 3 * _i, 42 + 3 * _i
STATE_WORDS = 52
C_NAMES = (["P0", "P1", "P2", "P3", "P4", "P5", "P6", "P7"] + ["room", "t0", "t2", "gx", "fade", "g", "gt", "off_i", "off_f", "kh", "gh", "kl", "M", "y", "t1", "wl", "wr", "rise", "bmax",
            "open", "gg"] + [f"g{i}" for i in range(NAP)] + [f"k{i}" for i in range(5)] + [f"c{i}" for i in range(6)]
           + [f"o{i}" for i in range(NL)] + [f"lb{i}" for i in range(NL)] + ["arr"])
# 0.648-t10: C arr is planes, not one (y, wl, wr) triple a sample: y[16] (the diffused input), then lines
# 0..3's outputs [16 each]; a sample's wl and wr are written over its o0 and o1 once they are read
ARR_WORDS = 80                              # to 0x2e28b8 in the DSP's layout (dnfw.mfx2.program regions)
_Y, _O, _WL, _WR = 0, (16, 32, 48, 64), 16, 32


def s24(v: int) -> float:
    return (v - (1 << 24) if v & 0x800000 else v) / 2 ** 23


class Layout:
    def __init__(self, scratch: int, tables: int, bufs: int, rate: float = 48000.0, chans: int = 2,
                 level: float = LEVEL):
        """TABLES: DAMP's (64 x 5 floats, rescaled), DEC's (64 x 6), LPK (128, rescaled);
        BUFS: the track's room (the all-passes', then the lines' words, each length + 1). v0.638: CHANS 1,
        the filter slot's mono voice: its input is the one channel (as L = R in stereo, bit for bit), only
        L's output is formed; LEVEL its scale (dnfw.mfx2.chorus.Layout)"""
        self.chans, self.level = chans, level
        self.C = {n: scratch + 4 * i for i, n in enumerate(C_NAMES)}
        self.r = r = rate / MNM_RATE
        self.damp, self.dec, self.lpk = tables, tables + 4 * 64 * 5, tables + 4 * (64 * 11)
        self.ap_len = [max(2, round(n * r)) for n in AP_LEN]
        self.l_len = [round(n * r) for n in L_LEN]
        self.l_wp = [round(n * r) for n in L_WP]
        a = bufs
        self.ap_buf, self.l_buf = [], []
        for n in self.ap_len:
            self.ap_buf.append(a); a += 4 * (n + 1)
        for n in self.l_len:
            self.l_buf.append(a); a += 4 * (n + 2)
        self.end = a


def tables(mem_words, rate: float) -> list[float]:
    """DAMP's, DEC's and LPK's tables at RATE, from the MnM's words (MEM_WORDS(addr) -> word)"""
    r = rate / MNM_RATE
    rk = (lambda k: 1.0 - (1.0 - k) ** (1.0 / r))
    out = []
    for e in range(64):
        out += [f32(rk(s24(mem_words(0x1457B2 + 6 * e + i)))) for i in range(5)]
    for e in range(64):
        out += [f32(s24(mem_words(0x14562C + 6 * e + i))) for i in range(6)]
    out += [f32(rk(s24(mem_words(0x144AC7 + i)))) for i in range(128)]
    return out


def _clamp_cached(p: Prog, d: int, hi: int, lo: int) -> None:
    """The same ordered MIN/MAX, with exact +1/-1 already in registers."""
    p.fop(d, d, "MIN", hi)
    p.fop(d, d, "MAX", lo)


def _tidx(p: Prog, d: int, param: str, shift: int, base: int, stride: int, L: Layout) -> None:
    """Id = BASE + 4 (stride x (P >> shift)). Clobbers R0, R8, R12."""
    p.ld(0, L.C[param])
    p.trunc(0, 0)
    if shift:
        p.lsh(0, 0, -shift)
    p.iconst(12, 0)
    p.iconst(8, 0)
    for _ in range(stride):
        p.iop(8, 8, "+", 0)
    p.lsh(8, 8, 2)
    p.iconst(12, base)
    p.iop(8, 12, "+", 8)
    p.seti(d, 8)


def _wrap(p: Prog, reg: int, n: int) -> None:
    """Rreg = Rreg + 1, back to 0 at N. Clobbers R12."""
    assert 8 <= reg <= 15, "R8..R15"
    p.inc(reg)
    p.iconst(12, n)
    p.if_(reg, "GE", 12, lambda: p.iop(reg, reg, "-", 12), kind="i")


def prepare(p: Prog, L: Layout) -> None:
    C, r = L.C, L.r
    p.ldi(0, S["count"], 2)
    p.iconst(12, int(round(256 * r)))

    def counting():
        p.iconst(12, 1)
        p.ldi(8, S["count"], 2)
        p.iop(8, 8, "+", 12)
        p.sti(S["count"], 2, 8)
        p.fconst(0, 0.0)
        p.st(C["fade"], 0)
    p.if_(0, "LT", 12, counting, lambda: (p.fconst(0, 1.0), p.st(C["fade"], 0)), kind="i")
    # DAMP's coefficients (0 while fading in); DEC's matrix words
    _tidx(p, 1, "P1", 1, L.damp, 5, L)
    p.ld(1, C["fade"])
    for i in range(5):
        p.ldi(0, i, 1)
        p.fop(0, 0, "*", 1)
        p.st(C[f"k{i}"], 0)
    _tidx(p, 1, "P0", 1, L.dec, 6, L)
    for i in range(6):
        p.ldi(0, i, 1)
        p.st(C[f"c{i}"], 0)
    # the all-passes' gains: fade (0.7 + 0.05 DEC/128) x APK
    p.ld(0, C["P0"])
    p.fconst(1, 0.05 / 128.0)
    p.fop(0, 0, "*", 1)
    p.fconst(1, 0x59999A / 2 ** 23)
    p.fop(0, 0, "+", 1)
    p.ld(1, C["fade"])
    p.fop(0, 0, "*", 1)
    for i in range(NAP):
        p.fconst(1, s24(AP_K[i]))
        p.fop(1, 1, "*", 0)
        p.st(C[f"g{i}"], 1)
    # GATE's time in blocks: GATE^2 / 4 (past 4000: never), x r
    p.ld(0, C["P2"])
    p.fop(0, 0, "*", 0)
    p.fconst(1, 0.25)
    p.fop(0, 0, "*", 1)
    p.trunc(0, 0)
    p.iconst(12, 0xFA0)
    p.if_(0, "GT", 12, lambda: p.iconst(0, 0x7FFFFFF), kind="i")
    p.iconst(12, 0)
    p.float_(0, 0, 12)
    p.fconst(1, r)
    p.fop(0, 0, "*", 1)
    p.st(C["gt"], 0)
    # the modulation: 4 r sin(phase); the phase steps 16/8192 of a turn a block, / r
    p.ldi(6, S["ph"], 2)
    p.fconst(0, 16.0 / 8192.0 / r)
    p.fop(7, 6, "+", 0)
    p.fconst(0, 1.0)
    p.if_(7, "GE", 0, lambda: p.fop(7, 7, "-", 0))
    p.sti(S["ph"], 2, 7, "the next block's phase; this block reads the old one")
    # sin(2 pi ph): by quadrant, onto [0, pi/2]
    from .chorus import _sincos
    p.fconst(0, 4.0)
    p.fop(5, 6, "*", 0, "quarters")
    p.trunc(4, 5)
    p.iconst(12, 0)
    p.float_(3, 4, 12)
    p.fop(5, 5, "-", 3, "the fraction of the quarter")
    p.st(C["t1"], 4)
    p.fconst(0, math.pi / 2)
    p.fop(6, 5, "*", 0)
    _sincos(p, 6, 7, 8)
    p.ld(4, C["t1"])
    p.iconst(12, 1)
    p.iop(12, 4, "AND", 12)
    p.ifz(12, "NE", lambda: p.fpass(7, 8))            # quarters 1, 3: the cosine
    p.iconst(12, 2)
    p.iop(12, 4, "AND", 12)
    p.ifz(12, "NE", lambda: (p.fconst(0, 0.0), p.fop(7, 0, "-", 7)))
    p.fconst(0, 4.0 * r)
    p.fop(7, 7, "*", 0, "the offset, samples")
    p.fconst(0, 64.0)
    p.fop(7, 7, "+", 0)
    p.trunc(4, 7)
    p.iconst(12, 0)
    p.float_(3, 4, 12)
    p.fop(7, 7, "-", 3)
    p.st(C["off_f"], 7)
    p.iconst(12, 64)
    p.iop(4, 4, "-", 12)
    p.st(C["off_i"], 4)
    # HP, LP, MIX
    _tidx(p, 1, "P4", 0, L.lpk, 1, L)
    p.ldi(0, 0, 1)
    p.st(C["kh"], 0)
    p.fconst(1, 1.0)
    p.fop(1, 1, "-", 0)
    p.fconst(0, 0.5)
    p.fop(1, 1, "*", 0)
    p.st(C["gh"], 1)
    _tidx(p, 1, "P5", 0, L.lpk, 1, L)
    p.ldi(0, 0, 1)
    p.st(C["kl"], 0)
    p.ld(0, C["P3"])
    p.fconst(1, 1.0 / 128.0)
    p.fop(0, 0, "*", 1)
    p.st(C["M"], 0)
    p.fconst(0, 0.0)
    p.st(C["bmax"], 0)
    ap_consts(p, L)


def _rwl(p: Prog, L: Layout, i: int, idx: int, d: int, store: bool = False) -> None:
    """Fd = (or, STORE: := Fd) word Ridx of line I. v0.637: the line's address in the track's room is
    C lb{i} (ap_consts, once a block), the same sum v0.636 made each access (room + offset + 4 idx,
    integers: the same address). Clobbers R8, R9, I1."""
    p.lsh(9, idx, 2)
    p.ld(8, L.C[f"lb{i}"])
    p.iop(9, 8, "+", 9)
    p.seti(1, 9)
    if store:
        p.sti(0, 1, d)
    else:
        p.ldi(d, 0, 1)


def _rwr(p: Prog, L: Layout, offr: int, idx: int, d: int, store: bool = False) -> None:
    """Fd = (or, STORE: := Fd) word Ridx of the buffer whose address (v0.637: in the room, ap_consts)
    is in R(offr) (8..15). Clobbers R9, I1."""
    p.lsh(9, idx, 2)
    p.iop(9, offr, "+", 9)
    p.seti(1, 9)
    if store:
        p.sti(0, 1, d)
    else:
        p.ldi(d, 0, 1)


def ap_consts(p: Prog, L: Layout) -> None:
    """each all-pass's buffer address and length into its state words, each line's address into C
    lb{i} (once a block: cheap; v0.637: the room added here, not at every access)"""
    p.ld(8, L.C["room"])
    for i in range(NAP):
        p.iconst(0, L.ap_buf[i])
        p.iop(0, 8, "+", 0)
        p.sti(S[f"ap{i}o"], 2, 0)
        p.iconst(0, L.ap_len[i])
        p.sti(S[f"ap{i}n"], 2, 0)
    for i in range(NL):
        p.iconst(0, L.l_buf[i])
        p.iop(0, 8, "+", 0)
        p.st(L.C[f"lb{i}"], 0)


def diffuse(p: Prog, L: Layout) -> None:
    """0.648-t10: pass 1's input and five all-passes for the block's 16 samples, one all-pass at a time,
    into C arr's y plane. v0.648 ran each sample through all five, reloading each all-pass's words, its
    gain and two ring words a sample. Here an all-pass's pointer, w, buffer and gain stay in registers
    over its 16 samples, and the ring word read after the pointer moves is the next sample's d: nothing
    writes that word in between (an all-pass writes only the word it read before it; a length is at
    least 2). Every float operation, its operands and its order per sample are v0.648's, the ring sees
    the same writes, and the all-pass words end the block as v0.648's left them."""
    C = L.C
    p.fconst(6, 1.0)
    p.fconst(7, -1.0)
    p.iconst(8, C["arr"])
    p.seti(3, 8)

    def inp():                                 # the input: (L + R) x 2 INP^2 (INP 64: x 0.5), held to +-1
        if L.chans == 2:
            p.ldi(1, 32, 0)
            p.ldpost(0, 0)
            p.fop(0, 0, "+", 1)
            scale(p, 0, 0.5 / L.level, 1)
        else:
            p.ldpost(0, 0)
            scale(p, 0, 1.0 / L.level, 1)      # (x + x) 0.5 / LEVEL is exactly x / LEVEL
        _clamp_cached(p, 0, 6, 7)
        p.stpost(3, 0)
    p.loop_r(11, 16, inp)
    p.e("R8 = I2;")
    if p.run:
        p.r[8] = p.i[2]
    p.iconst(12, 4 * S["ap0p"])
    p.iop(8, 8, "+", 12)
    p.seti(4, 8, "the first all-pass's words")
    p.iconst(8, C["g0"])
    p.seti(0, 8, "the gains (the inputs are in)")
    p.iconst(8, 4, "a ring word's step")

    def allpass():
        # d = line[ptr]; line[ptr] = w; out = d - g w; ptr on; w = in + g line[ptr]
        p.ldpost(10, 4)
        p.ldpost(3, 4)
        p.ldpost(13, 4)
        p.ldpost(14, 4)
        p.ldpost(4, 0, "g")
        p.lsh(9, 10, 2)
        p.iop(9, 13, "+", 9)                   # R9: ptr's word
        p.lsh(14, 14, 2)
        p.iop(14, 13, "+", 14)                 # R14: the word after the last
        p.seti(1, 9)
        p.ldi(2, 0, 1, "d")
        p.iconst(12, C["arr"])
        p.seti(3, 12)

        def one():
            p.ldi(0, 0, 3, "in")
            p.sti(0, 1, 3)
            p.fop(5, 4, "*", 3)
            p.fop(5, 2, "-", 5)
            _clamp_cached(p, 5, 6, 7)
            p.iop(9, 9, "+", 8)
            p.if_(9, "GE", 14, lambda: p.ipass(9, 13), kind="i")
            p.seti(1, 9)
            p.ldi(2, 0, 1, "line[ptr]: and the next sample's d")
            p.fop(3, 2, "*", 4)
            p.fop(3, 3, "+", 0)
            _clamp_cached(p, 3, 6, 7)
            p.stpost(3, 5, "out: the next all-pass's in")
        p.loop_r(11, 16, one)
        p.iop(10, 9, "-", 13)
        p.lsh(10, 10, -2)
        p.sti(-4, 4, 10, "ptr")
        p.sti(-3, 4, 3, "w")
    p.loop_r(15, NAP, allpass)


def taps(p: Prog, L: Layout) -> None:
    """0.648-t10: lines 0..3 (the static ones) read for the block's 16 samples, line by line, into C arr's
    o planes: each output is the line's low pass a sample late, as v0.648's. A line's write trails its
    read by its length less its write offset (at least 16), so no word this block writes is read in it,
    and reading the 16 first changes nothing read. The read pointers and low passes end as v0.648's."""
    C = L.C
    p.iconst(8, 4)
    for i in range(4):
        p.ldi(10, S[f"l{i}r"], 2)
        p.ldi(6, S[f"l{i}a"], 2)
        p.ld(4, C[f"k{i}"])
        p.ld(13, C[f"lb{i}"])
        p.lsh(9, 10, 2)
        p.iop(9, 13, "+", 9)
        p.iconst(14, 4 * L.l_len[i])
        p.iop(14, 13, "+", 14)
        p.iconst(12, C["arr"] + 4 * _O[i])
        p.seti(3, 12)

        def one():
            p.stpost(3, 6, "o: the low pass, a sample late")
            p.seti(1, 9)
            p.ldi(2, 0, 1)
            p.fop(2, 2, "-", 6)
            p.fop(2, 2, "*", 4)
            p.fop(6, 6, "+", 2)
            p.iop(9, 9, "+", 8)
            p.if_(9, "GE", 14, lambda: p.ipass(9, 13), kind="i")
        p.loop_r(11, 16, one)
        p.iop(10, 9, "-", 13)
        p.lsh(10, 10, -2)
        p.sti(S[f"l{i}r"], 2, 10)
        p.sti(S[f"l{i}a"], 2, 6)


def sample(p: Prog, L: Layout) -> None:
    """pass 1 after diffuse() and taps(), a sample (I3 at its y): lines 4 and 5 (read a modulated offset
    late, linearly), the wet, the lines' inputs (DEC's rotation). v0.648's operations, in its order."""
    C = L.C
    # the two modulated lines' outputs through their low passes (a sample late)
    for i in range(4, NL):
        kn = f"k{min(i, 4)}"
        p.ldi(10, S[f"l{i}r"], 2)
        p.ldi(6, S[f"l{i}a"], 2)
        p.st(C[f"o{i}"], 6)
        # 0.648-t11: R13 = R10 + off_i in one add (v0.648..t10: R13 = PASS R10, then R13 + R12: the same sum,
        # R12 the same off_i after); and the second word's line address is R8's, the first's _rwl loaded it
        # from the same C lb{i} (nothing between writes R8). Every word, register and flag read is as before
        p.ld(12, C["off_i"])
        p.iop(13, 10, "+", 12)
        p.ifz(13, "LT", lambda: (p.iconst(12, L.l_len[i]), p.iop(13, 13, "+", 12)))
        p.iconst(12, L.l_len[i])
        p.if_(13, "GE", 12, lambda: p.iop(13, 13, "-", 12), kind="i")
        _rwl(p, L, i, 13, 2)
        p.ipass(14, 13)
        _wrap(p, 14, L.l_len[i])
        _rwr(p, L, 8, 14, 3)
        p.fop(3, 3, "-", 2)
        p.ld(4, C["off_f"])
        p.fop(3, 3, "*", 4)
        p.fop(2, 2, "+", 3)
        p.fop(2, 2, "-", 6)
        p.ld(4, C[kn])
        p.fop(2, 2, "*", 4)
        p.fop(6, 6, "+", 2)
        p.sti(S[f"l{i}a"], 2, 6)
        _wrap(p, 10, L.l_len[i])
        p.sti(S[f"l{i}r"], 2, 10)
    # the wet, and the lines' inputs: DEC's rotation
    o = [C[f"o{i}"] for i in range(NL)]
    c = [C[f"c{i}"] for i in range(6)]

    # Every term uses c[i] * o[i]. Keep the six rounded products in F0..F5;
    # F6/F7 accumulate, and line writes use only R8..R12.
    for i in range(NL):
        p.ld(i, c[i])
        if i < 4:
            p.ldi(14, _O[i], 3)
        else:
            p.ld(14, o[i])
        p.fop(i, i, "*", 14)
    # Interpolated reads are complete. F13/F14 can now hold the clamp
    # constants through the rotation and all six writes; F8 is scratch.
    p.fconst(13, 1.0)
    p.fconst(14, -1.0)

    def term(d, ci, oi, sign="+", first=False):
        assert ci == oi
        if first:
            p.fpass(d, oi) if sign == "+" else (p.fconst(8, 0.0), p.fop(d, 8, "-", oi))
        else:
            p.fop(d, d, sign, oi)
    term(6, 2, 2, first=True)
    term(6, 5, 5, "-")
    term(6, 3, 3, "-")
    p.fpass(7, 6)
    term(6, 1, 1)
    term(7, 0, 0)
    p.fop(6, 6, "+", 6)
    p.fop(7, 7, "+", 7)
    _clamp_cached(p, 6, 13, 14)
    _clamp_cached(p, 7, 13, 14)
    p.sti(_WL, 3, 6, "wl, over this sample's o0 (read)")
    p.sti(_WR, 3, 7, "wr, over its o1")
    ins = [((4, 4, "-"), (5, 5, "+")), ((0, 0, "+"), (3, 3, "+")), ((0, 0, "+"), (3, 3, "-")),
           ((4, 4, "-"), (5, 5, "-")), ((1, 1, "+"), (2, 2, "+")), ((1, 1, "+"), (2, 2, "-"))]
    # Every line receives the same rounded diffused input / 6. R15's all-pass
    # counter is finished and none of the line writes below touch it.
    p.ldpost(15, 3, "y; I3 on to the next sample")
    p.fconst(8, 0x155556 / 2 ** 23)
    p.fop(15, 15, "*", 8)
    for i, ((c0, o0, s0), (c1, o1, s1)) in enumerate(ins):
        term(6, c0, o0, s0, first=True)
        term(6, c1, o1, s1)
        _clamp_cached(p, 6, 13, 14)
        p.fop(6, 6, "+", 15)
        _clamp_cached(p, 6, 13, 14)
        p.ldi(10, S[f"l{i}w"], 2)
        _rwl(p, L, i, 10, 6, store=True)
        _wrap(p, 10, L.l_len[i])
        p.sti(S[f"l{i}w"], 2, 10)


def gate(p: Prog, L: Layout) -> None:
    """after pass 1, as the chip: the follower over the block's 16 diffused samples, the block's
    peak, the count, the rise (re-opens), the decision"""
    C = L.C
    rho = (0x7FEF9E / 2 ** 23) ** (1.0 / L.r)
    p.iconst(8, C["arr"])
    p.seti(3, 8)
    # Preserve the donor's per-sample memory round trips. Keeping these
    # values in registers would depend on the incoming MODE1.RND32 state.
    p.fconst(0, 0.0)
    p.st(C["bmax"], 0)

    def one():
        p.ldpost(0, 3)                         # y (0.648-t10: its own plane; v0.648 read wl, wr past it too)
        p.fconst(1, 0.0)
        p.fop(1, 1, "-", 0)
        p.fop(0, 0, "MAX", 1, "|y|")
        p.fconst(1, 1.0 - rho)
        p.fop(0, 0, "*", 1)
        p.ldi(2, S["env"], 2)
        p.fconst(1, rho)
        p.fop(2, 2, "*", 1)
        p.fop(2, 2, "+", 0)
        p.sti(S["env"], 2, 2)
        p.ld(1, C["bmax"])
        p.fop(1, 1, "MAX", 2)
        p.st(C["bmax"], 1)
    p.loop_r(11, 16, one)
    p.ld(0, C["bmax"])
    p.ldi(1, S["peak"], 2)
    p.sti(S["peak"], 2, 0)
    p.fop(0, 0, "-", 1, "the rise")
    p.ldi(2, S["cnt"], 2)
    p.ld(3, C["gt"])
    p.if_(2, "GE", 3, lambda: p.fconst(2, float(0x7FFFF0)), lambda: (p.fconst(4, 1.0), p.fop(2, 2, "+", 4)))
    p.fconst(4, 0xA8 / 2 ** 23 / L.r)
    p.iconst(5, 1)
    p.if_(0, "GE", 4, lambda: p.fconst(2, 0.0), lambda: p.if_(2, "GE", 3, lambda: p.iconst(5, 0)))
    p.sti(S["cnt"], 2, 2)
    p.st(C["open"], 5)
    p.ldi(0, S["gain"], 2)
    p.st(C["gg"], 0, "the running gain")
    p.st(C["gx"], 0, "the closing pattern's lagged value")


def gains(p: Prog, L: Layout) -> None:
    """pass 2's gate gain, a sample (I1 at its word of C arr's y plane, read by gate() already): this
    sample's gain (held to 1) into the plane, and the running gain on. v0.648's words and operations."""
    C = L.C
    p.ld(0, C["gg"])
    p.fconst(1, 1.0)
    p.fop(9, 0, "MIN", 1, "this sample's gain, retained across both channels")
    p.stpost(1, 9)
    p.ld(1, C["open"])
    p.ifz(1, "NE", lambda: (p.fconst(1, 0x147AE / 2 ** 23 / L.r), p.fop(0, 0, "+", 1), p.st(C["gg"], 0)),
          lambda: (p.ld(2, C["gx"]), p.fconst(1, 0.99 ** (1.0 / L.r)), p.fop(2, 2, "*", 1), p.st(C["gx"], 0),
                   p.st(C["gg"], 2)))


def output(p: Prog, L: Layout, hp: str, hx: str, lp: str) -> None:
    """pass 2, a sample of one channel: the gated wet (I3), HP, LP, out over the dry (I0, then on).
    0.648-t10: a channel at a time, its HP, HP input and LP in R2, R3, R7 and the block's coefficients in
    R8..R10, R12, R13, R14, R15 (v0.648 read each from memory a sample: the same words). LP is formed
    before HP (each from HP's old output, as v0.648's: neither reads what the other forms)."""
    p.ldpost(0, 3, "wet")
    p.ldpost(1, 1, "this sample's gain")
    p.fop(0, 0, "*", 1, "gated")
    p.fpass(6, 7, "LP's output: a sample late")
    p.fop(4, 2, "-", 7)
    p.fop(4, 4, "*", 10)
    p.fop(7, 7, "+", 4)
    p.fop(4, 0, "-", 3)
    p.fpass(3, 0, "HP's input, for the next sample")
    p.fop(4, 4, "*", 8)
    p.fop(5, 2, "*", 9)
    p.fop(2, 2, "-", 5)
    p.fop(2, 2, "+", 4)
    p.fop(6, 6, "*", 13)
    p.ldi(4, 0, 0)
    if 1.0 / L.level != 1.0:
        p.fop(4, 4, "*", 12, "dry")
    p.fop(4, 4, "*", 14)
    p.fop(6, 6, "+", 4)
    if L.level != 1.0:
        p.fop(6, 6, "*", 15)
    p.stpost(0, 6)


def block(p: Prog, L: Layout) -> None:
    """One MnM block: pass 1 (the diffusion, the lines, the wet into C arr), the gate, pass 2. 0.648-t10:
    pass 1 in three parts (diffuse, taps, then a sample at a time), the same words and audio as v0.648's."""
    C = L.C
    fast = p.fast
    p.fast = True                              # 0.648-t10: REVERB's loops count down by Rn = Rn - 1 (PERC's v0.649)
    prepare(p, L)
    p.e("R8 = I0;")
    if p.run:
        p.r[8] = p.i[0]
    p.st(C["t1"], 8)
    p.st(C["t0"], 8)
    diffuse(p, L)
    taps(p, L)
    p.iconst(8, C["arr"])
    p.seti(3, 8)
    p.loop_r(11, 16, lambda: sample(p, L))
    gate(p, L)
    # pass 2: the gains, then each channel (0.648-t10: a channel at a time, as described in output())
    p.iconst(8, C["arr"] + 4 * _Y)
    p.seti(1, 8)
    p.loop_r(11, 16, lambda: gains(p, L))
    # MIX is fixed for this 16-sample block: 4 MIX (F13) and 1 - MIX (F14)
    p.ld(13, C["M"])
    p.fconst(14, 4.0)
    p.fop(13, 13, "*", 14)
    p.ld(14, C["M"])
    p.fconst(15, 1.0)
    p.fop(14, 15, "-", 14)
    p.ld(8, C["gh"])
    p.ld(9, C["kh"])
    p.ld(10, C["kl"])
    p.fconst(12, 1.0 / L.level)
    p.fconst(15, L.level)
    for wn, hp, hx, lp, off in (("wl", "hpL", "hxL", "lpL", 0), ("wr", "hpR", "hxR", "lpR", 32))[:L.chans]:
        p.iconst(0, C["arr"] + 4 * (_WL if wn == "wl" else _WR))
        p.seti(3, 0)
        p.iconst(0, C["arr"] + 4 * _Y)
        p.seti(1, 0)
        p.ld(0, C["t0"])
        if off:
            p.iconst(12, 4 * off)
            p.iop(12, 12, "+", 0)
            p.seti(0, 12)
            p.fconst(12, 1.0 / L.level)
        else:
            p.seti(0, 0)
        p.ldi(2, S[hp], 2)
        p.ldi(3, S[hx], 2)
        p.ldi(7, S[lp], 2)
        p.loop_r(11, 16, lambda hp=hp, hx=hx, lp=lp: output(p, L, hp, hx, lp))
        p.sti(S[hp], 2, 2)
        p.sti(S[hx], 2, 3)
        p.sti(S[lp], 2, 7)
    p.ld(0, C["gg"])
    p.fconst(1, 1.0)
    p.fop(0, 0, "MIN", 1)
    p.sti(S["gain"], 2, 0, "the gain the next block starts from (the chip's word: held to 1)")
    p.fast = fast
