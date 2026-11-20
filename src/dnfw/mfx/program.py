"""The Monomachine effects' DSP code (docs/mfx.md): one program, written once on a
`dnfw.perc.dsl.Prog`, which is both `ping.asm`'s track loop (emit) and its exact execution in
Python (run). The SHARC runner holds the assembled code to the run, bit for bit; `dnfw.mfx.live`
is the same arithmetic written out plainly, and test_mfx.py holds the two to each other.

Entered once a block from smp.asm's tail (dsp.PING_SW), after every machine of ours has
rendered and before the per-track chain; its last instructions are the shared tail every
machine returns through (the register restore and the rejoin at 0x1c944c), unchanged.

For each track, 15 down to 0: its frame filter type (the header word at 180 + 2 t). 6..LAST:
the DSP filter number in its record is written 0 (the stock chain then runs no filter of its
own there; the stock unpack gives 6..8 that number already and 9, 10 another's), and the
track's 32 floats are processed in place. Any other type: the track's state is marked idle,
so the effect starts clean the next time it is chosen.

**Starting clean.** A track whose state is not this effect's has its delay line (2,049
float32 in DDR) and state zeroed first: at most one track a block (the rest wait a block,
dry), so sixteen tracks changing at once cannot crowd one frame.

**MIX 0** writes nothing to the track: the processed samples go to a scratch block instead,
so the track's samples are the machine's, bit for bit.

Registers in the sample loops: R11 the count, F3 the dry sample, F0 the wet, F4 F5 the high
pass (state, coefficient), F6 F7 the low pass (coefficient, state), R12 R13 scratch; R8 R9
R10 R14 R15 are each effect's own. I0 reads the track, I3 writes it, I2 is the state, I4 the
track record, I1 a computed address.
"""

from __future__ import annotations

import math

from ..perc import machines as M
from ..perc import program as PP
from ..perc.dsl import Prog

CHORUS, FLANGER, PHASER, RINGMOD, REVERB = 6, 7, 8, 9, 10
FIRST = CHORUS
LAST = REVERB                           # the last effect built
NAMES = {CHORUS: "CHORUS", FLANGER: "FLANGER", PHASER: "PHASER", RINGMOD: "RING MOD", REVERB: "REVERB"}

RATE = 48000.0
BLOCK = 32
FILTER_WORD = 180                       # the frame's filter types, a 16-bit word a track
# the track record's floats (the stock unpack's, each 0..1), by the FLTR page's cells
R_A, R_B, R_C, R_D = 0x1F0, 0x1F4, 0x1F8, 0x1FC     # A..D: the filter envelope's ATK DEC SUS REL
R_E, R_F, R_G, R_H = 0x1CC, 0x1D0, 0x1C8, 0x204     # E..H: FREQ, RESO, TYPE, the envelope's depth
R_DSPFILTER = 0x1DC                     # the record's DSP filter number: written 0

DELAY_N = 2048                          # a track's delay line: 2048 float32 (42.7 ms) + a guard word
BUF_STRIDE = 0x20000                    # a track's room in DDR (dsp.MFX_BUF_DDR + BUF_STRIDE t)
# the delay in samples: base = BASE0 + BASE1 x DEL; depth = DEP x (DEPTH0 + DEPTH1 x base)
DELAYS = {CHORUS: (240.0, 1200.0, 239.0, 0.0),      # 5..30 ms, swept by up to +-5 ms
          FLANGER: (10.0, 470.0, 0.0, 0.9)}         # 0.2..10 ms, swept by up to 90 % of itself
SLEW = 0.5                              # the delay moves at most half a sample a sample
FB_MAX = 0.9
LFO_HZ0, LFO_HZ1 = 0.05, 9.95           # SPD: 0.05 Hz .. 10 Hz, cubic
PHASE_BITS = 30                         # the sweep's phase: a 30-bit count a turn
PHASE_MASK = (1 << PHASE_BITS) - 1
LFO_K = BLOCK * (1 << PHASE_BITS) / RATE            # Hz -> the count a block
LP_G0, LP_G1 = 0.004, 0.996             # LP: the wet signal's low pass, g = G0 + G1 e^2 (top: none)
U_TOP = 32768.0 / 32512.0              # FREQ and RESO reach the DSP as value / 32768: 127 is 0.992; times this, 1
HP_G0, HP_G1 = 0.0003, 0.35             # HP: its high pass, g = G0 + G1 f^2 (bottom: 2 Hz, DC only)
# the phaser: four all-passes; their corner in semitones from 1 kHz, swept
PH_SPAN, PH_DEPTH, PH_LO, PH_HI = 72.0, 24.0, -60.0, 48.0
PH_F0 = 1000.0
# the ring modulator's carrier
RING_F0 = 440.0 * 2.0 ** ((64 - 69) / 12.0)         # PTCH 64: note 64
RING_DRIVE = 15.0                       # WAVE: the sine times 1..16, held to +-1 (to a square)
RING_INC_MAX = 0.45
# the reverb: two all-passes into four delay lines mixed through a Householder matrix
RV_LINES = (907, 1307, 1873, 2647)      # samples (18.9 .. 55.1 ms): primes
RV_RING = 4096                          # each line's ring, words
RV_DIFF = (61, 151)                     # the two input all-passes, samples: primes
RV_DRING = 512
RV_G = 0.7                              # their coefficient
RV_OFF = tuple(RV_RING * k for k in range(4))                   # where each ring starts, words
RV_DOFF = tuple(4 * RV_RING + RV_DRING * j for j in range(2))
RV_WORDS = 4 * RV_RING + 2 * RV_DRING   # 17,408 words (68 KB) of a track's room
RV_FB0, RV_FB1 = 0.99, 0.69             # DEC: the lines' feedback, 0.99 - 0.69 (1 - DEC)^2 (0.2 s .. 24 s)
RV_OUT0, RV_OUT1 = 0.141, 0.813         # ... and the level that keeps the loudness: sqrt(1 - fb^2), nearly
RV_OUT = 0.6
RV_DAMP = 0.85                          # DAMP: each line's low pass, g = 1 - 0.85 DAMP
RV_GATE0, RV_GATE1 = 0.03, 2.97         # GATE: 0 none; else the reverb is heard 0.03 + 2.97 GATE^2 s from a note
RV_GATE_SLEW = 1.0 / 256.0              # the gate opens and shuts in 256 samples
RV_CHOKE = 84                           # TRIG: a note stops the lines feeding back for 84 blocks (56 ms)
SLICE = 2176                            # words cleared in a block when an effect starts (RV_WORDS is 8 of them)
TOP_BITS = 6                            # a tone filter's state at 64 or more: the state is not sound, start clean
SIN_N = 256

# a track's state, words from I2; zero is rest
S = dict(kind=0, lfo=1, dl=2, w=3, lp=4, hp=5, fb=6, z0=7, z1=8, z2=9, z3=10, osc=11, mix=12,
         pend=13, cpos=14,              # starting: the effect being cleared for, and how far
         gcnt=15, chk=16, gg=17, gstep=18, gfb=19, x=20)     # the reverb's gate and choke
STATE_WORDS = 21
STATE_STRIDE = 256
# the scratch words
C_WORDS = ("t", "clr", "fresh", "retrig", "kind", "trig")
OUT_OFF = 0x40                          # MIX 0's scratch block: 32 words


class Layout:
    """Addresses the program is built for (dnfw.waverider.dsp provides them)."""

    def __init__(self, state: int, scratch: int, bufs: int, exp2: int, sin: int, last: int = LAST):
        self.state, self.scratch, self.bufs, self.exp2, self.sin, self.last = state, scratch, bufs, exp2, sin, last
        self.C = {w: scratch + 4 * k for k, w in enumerate(C_WORDS)}
        self.out = scratch + OUT_OFF


def layout(last: int = LAST) -> Layout:
    from ..perc import live as PL
    from ..waverider import dsp
    L = PL.layout()
    return Layout(dsp.MFX_STATE_DM, dsp.MFX_SCRATCH_DM, dsp.MFX_BUF_DDR, L.T["exp2"], L.sin, last)


# -- pieces -------------------------------------------------------------------------------------
def rd(p: Prog, d: int, off: int, note: str = "") -> None:
    p.ldi(d, off // 4, 4, note)


def clamp01(p: Prog, f: int) -> None:
    p.iconst(12, 0)
    p.fop(f, f, "MAX", 12)
    p.fconst(12, 1.0)
    p.fop(f, f, "MIN", 12)


def cubic(p: Prog, f: int, t: int = 13) -> None:
    """Ff = x - 4/27 x^3 with x held to +-1.5: a soft ceiling of +-1. Clobbers R12, Rt."""
    p.fconst(12, -1.5)
    p.fop(f, f, "MAX", 12)
    p.fconst(12, 1.5)
    p.fop(f, f, "MIN", 12)
    p.fop(t, f, "*", f)
    p.fop(t, t, "*", f)
    p.fconst(12, 4.0 / 27.0)
    p.fop(t, t, "*", 12)
    p.fop(f, f, "-", t)


def tail(p: Prog) -> None:
    """The wet sample F0 through the low pass and the high pass, mixed with the dry F3, out."""
    p.fop(1, 0, "-", 7)
    p.fop(1, 6, "*", 1)
    p.fop(7, 7, "+", 1, "the low pass")
    p.fop(1, 7, "-", 4, "less the high pass's low")
    p.fop(2, 5, "*", 1)
    p.fop(4, 4, "+", 2)
    p.fop(1, 1, "-", 3)
    p.ldi(2, S["mix"], 2)
    p.fop(1, 2, "*", 1)
    p.fop(1, 3, "+", 1, "dry + mix (wet - dry)")
    p.stpost(3, 1)


def sweep(p: Prog, L: Layout) -> None:
    """The sweep, once a block: SPD (cell C) -> the phase a block on (a note restarts it when
    TRIG is on); F2 = |y|, y = phase / 2^29 - 1: 1 at the phase's start, 0 half way.
    Clobbers R0, R1, R8, R12."""
    rd(p, 0, R_C, "SPD")
    clamp01(p, 0)
    p.fop(1, 0, "*", 0)
    p.fop(1, 1, "*", 0)
    p.fconst(12, LFO_HZ1)
    p.fop(1, 1, "*", 12)
    p.fconst(12, LFO_HZ0)
    p.fop(1, 1, "+", 12, "Hz")
    p.fconst(12, LFO_K)
    p.fop(1, 1, "*", 12)
    p.trunc(0, 1, "the phase's step a block")
    p.ldi(8, S["lfo"], 2)
    p.ld(1, L.C["retrig"])
    p.ifz(1, "NE", lambda: p.iconst(8, 0))
    p.iop(8, 8, "+", 0)
    p.iconst(12, PHASE_MASK)
    p.iop(8, 8, "AND", 12)
    p.sti(S["lfo"], 2, 8)
    p.iconst(12, 1 - PHASE_BITS)
    p.float_(2, 8, 12, "0..2")
    p.fconst(12, 1.0)
    p.fop(2, 2, "-", 12)
    p.iconst(12, 0)
    p.fop(1, 12, "-", 2)
    p.fop(2, 2, "MAX", 1, "|y|")


def feedback(p: Prog) -> None:
    """F15 = FB (cell H, its centre none): -0.9..0.9 of the wet signal fed back."""
    rd(p, 15, R_H, "FB")
    p.fconst(12, 0.5)
    p.fop(15, 15, "-", 12)
    p.fconst(12, 2.0 * FB_MAX)
    p.fop(15, 15, "*", 12)
    p.fconst(12, -FB_MAX)
    p.fop(15, 15, "MAX", 12)
    p.fconst(12, FB_MAX)
    p.fop(15, 15, "MIN", 12)


def ramp(p: Prog, L: Layout, slew: float | None, lo: float, hi: float) -> None:
    """F9 = the swept value now (state `dl`, held to LO..HI whatever the state holds), F8 = its
    step a sample towards the target F0 (a thirty-second of the way, held to +-SLEW); a track
    just started is at its target."""
    p.ldi(9, S["dl"], 2)
    p.fconst(12, lo)
    p.fop(9, 9, "MAX", 12)
    p.fconst(12, hi)
    p.fop(9, 9, "MIN", 12)
    p.ld(1, L.C["fresh"])
    p.ifz(1, "NE", lambda: p.fpass(9, 0))
    p.fop(8, 0, "-", 9)
    p.fconst(12, 1.0 / BLOCK)
    p.fop(8, 8, "*", 12)
    if slew is not None:
        p.fconst(12, -slew)
        p.fop(8, 8, "MAX", 12)
        p.fconst(12, slew)
        p.fop(8, 8, "MIN", 12)


# -- the effects ------------------------------------------------------------------------------
def delay(p: Prog, L: Layout) -> None:
    """CHORUS and FLANGER: a swept delay line, its output fed back through a soft ceiling."""
    p.ld(0, L.C["kind"])
    p.iconst(12, CHORUS)

    def consts(kind):
        b0, b1, d0, d1 = DELAYS[kind]
        p.fconst(8, b1)
        p.fconst(9, b0)
        p.fconst(10, d1)
        p.fconst(15, d0)
    p.if_(0, "EQ", 12, lambda: consts(CHORUS), lambda: consts(FLANGER), kind="i")
    rd(p, 0, R_A, "DEL")
    clamp01(p, 0)
    p.fop(0, 0, "*", 8)
    p.fop(0, 0, "+", 9, "the delay, samples")
    rd(p, 1, R_B, "DEP")
    clamp01(p, 1)
    p.fop(2, 0, "*", 10)
    p.fop(2, 2, "+", 15)
    p.fop(1, 1, "*", 2, "the sweep's depth, samples")
    p.fop(10, 0, "+", 1, "its top")
    p.fop(14, 1, "+", 1)
    sweep(p, L)
    p.fop(2, 14, "*", 2)
    p.fop(0, 10, "-", 2, "the delay at this block's end")
    ramp(p, L, SLEW, 0.0, float(DELAY_N - 2))
    feedback(p)
    p.ldi(10, S["w"], 2)
    p.iconst(12, DELAY_N - 1)
    p.iop(10, 10, "AND", 12)
    p.ld(14, L.C["t"])
    p.iconst(12, 1)
    p.iop(14, 14, "-", 12)
    p.lsh(14, 14, 17)
    p.iconst(12, L.bufs)
    p.iop(14, 12, "+", 14, "the delay line")

    def sample():
        p.ldpost(3, 0, "the machine's sample")
        p.fop(9, 9, "+", 8)
        p.iconst(12, 0)
        p.float_(0, 10, 12)
        p.fop(0, 0, "-", 9, "where to read")
        p.ifz(0, "LT", lambda: (p.fconst(12, float(DELAY_N)), p.fop(0, 0, "+", 12)), kind="f")
        p.trunc(1, 0)
        p.iconst(12, DELAY_N - 1)
        p.iop(1, 1, "AND", 12)
        p.iconst(12, 0)
        p.float_(2, 1, 12)
        p.fop(0, 0, "-", 2, "the fraction")
        p.lsh(1, 1, 2)
        p.iop(1, 14, "+", 1)
        p.seti(1, 1)
        p.ldi(2, 0, 1)
        p.ldi(1, 1, 1)
        p.fop(1, 1, "-", 2)
        p.fop(1, 0, "*", 1)
        p.fop(0, 2, "+", 1, "the wet sample")
        p.fpass(1, 0)
        cubic(p, 1)
        p.fop(1, 15, "*", 1)
        p.fop(1, 3, "+", 1, "into the line")
        p.lsh(2, 10, 2)
        p.iop(2, 14, "+", 2)
        p.seti(1, 2)
        p.sti(0, 1, 1)
        p.ifz(10, "EQ", lambda: p.sti(DELAY_N, 1, 1, "the guard word: word 0 again"))
        p.iconst(12, 1)
        p.iop(10, 10, "+", 12)
        p.iconst(12, DELAY_N - 1)
        p.iop(10, 10, "AND", 12)
        tail(p)
    p.loop_r(11, None, sample)
    p.sti(S["dl"], 2, 9)
    p.sti(S["w"], 2, 10)


def phaser(p: Prog, L: Layout) -> None:
    """PHASER: four first-order all-passes with one swept corner, the output fed back."""
    rd(p, 0, R_A, "CNTR")
    clamp01(p, 0)
    p.fconst(12, 0.5)
    p.fop(0, 0, "-", 12)
    p.fconst(12, PH_SPAN)
    p.fop(0, 0, "*", 12, "the centre, semitones from 1 kHz")
    rd(p, 1, R_B, "DEP")
    clamp01(p, 1)
    p.fconst(12, PH_DEPTH)
    p.fop(1, 1, "*", 12)
    p.fop(10, 0, "+", 1)
    p.fop(14, 1, "+", 1)
    sweep(p, L)
    p.fop(2, 14, "*", 2)
    p.fop(13, 10, "-", 2, "the corner at this block's end")
    p.fconst(12, PH_LO)
    p.fop(13, 13, "MAX", 12)
    p.fconst(12, PH_HI)
    p.fop(13, 13, "MIN", 12)
    p.fconst(12, 1.0 / 12.0)
    p.fop(13, 13, "*", 12)
    p.fconst(12, -M.EXP2_LO)
    p.fop(13, 13, "+", 12)
    M.interp(p, 10, 13, L.exp2, float(M.EXP2_N - 1) - 0.001, float(M.EXP2_STEPS))
    p.fconst(12, math.pi * PH_F0 / RATE)
    p.fop(10, 10, "*", 12, "g")
    p.fconst(12, 1.0)
    p.fop(14, 10, "+", 12)
    p.fop(10, 10, "-", 12)
    M._recip_inline(p, 0, 14, 13)
    p.fop(0, 10, "*", 0, "the coefficient: (g - 1) / (g + 1)")
    ramp(p, L, None, -1.0, 1.0)
    feedback(p)
    p.ldi(10, S["fb"], 2)

    def sample():
        p.ldpost(3, 0, "the machine's sample")
        p.fop(9, 9, "+", 8)
        p.fpass(1, 10)
        cubic(p, 1)
        p.fop(1, 15, "*", 1)
        p.fop(0, 3, "+", 1)
        for k in range(4):
            x, y = (0, 1) if k % 2 == 0 else (1, 0)
            p.fop(y, 9, "*", x)
            p.ldi(2, S[f"z{k}"], 2)
            p.fop(y, y, "+", 2)
            p.fop(2, 9, "*", y)
            p.fop(2, x, "-", 2)
            p.sti(S[f"z{k}"], 2, 2)
        p.fpass(10, 0)
        tail(p)
    p.loop_r(11, None, sample)
    p.sti(S["dl"], 2, 9)
    p.sti(S["fb"], 2, 10)


def ring(p: Prog, L: Layout) -> None:
    """RING MOD: the track times its own carrier, a sine that WAVE drives towards a square."""
    rd(p, 14, R_A, "WAVE")
    clamp01(p, 14)
    p.fconst(12, RING_DRIVE)
    p.fop(14, 14, "*", 12)
    p.fconst(12, 1.0)
    p.fop(14, 14, "+", 12)
    rd(p, 10, R_B, "PTCH")
    clamp01(p, 10)
    p.fconst(12, 127.0)
    p.fop(10, 10, "*", 12)
    rd(p, 0, R_C, "FINE")
    clamp01(p, 0)
    p.fop(10, 10, "+", 0)
    # KTRK (cell H, its centre none): the carrier follows the track's note from C4
    rd(p, 15, R_H, "KTRK")
    p.fconst(12, 0.5)
    p.fop(15, 15, "-", 12)
    p.fconst(12, 2.0)
    p.fop(15, 15, "*", 12)
    p.fconst(12, -1.0)
    p.fop(15, 15, "MAX", 12)
    p.fconst(12, 1.0)
    p.fop(15, 15, "MIN", 12)
    p.ld(9, L.C["t"])
    p.iconst(12, 1)
    p.iop(9, 9, "-", 12)
    p.lsh(9, 9, 2)
    p.iconst(12, PP.NOTE_CELLS)
    p.iop(9, 12, "+", 9)
    p.seti(1, 9)
    p.ldi(8, 0, 1, "the note, float semitones")
    p.lsh(0, 8, -23)
    p.iconst(13, 0xFF)
    p.iop(0, 0, "AND", 13)
    p.if_(0, "EQ", 13, lambda: p.iconst(8, 0), kind="i")       # NaN, infinite: 0
    p.ifz(8, "LT", lambda: p.iconst(8, 0))                     # negative: 0
    p.fconst(12, 60.0)
    p.fop(8, 8, "-", 12)
    p.fop(8, 15, "*", 8)
    p.fop(10, 10, "+", 8)
    p.fconst(12, 64.0)
    p.fop(10, 10, "-", 12)
    p.fconst(12, 1.0 / 12.0)
    p.fop(10, 10, "*", 12)
    p.fconst(12, -M.EXP2_LO)
    p.fop(13, 10, "+", 12)
    M.interp(p, 8, 13, L.exp2, float(M.EXP2_N - 1) - 0.001, float(M.EXP2_STEPS))
    p.fconst(12, RING_F0 / RATE)
    p.fop(8, 8, "*", 12)
    p.fconst(12, RING_INC_MAX)
    p.fop(8, 8, "MIN", 12, "the carrier's step a sample")
    p.ldi(9, S["osc"], 2)
    p.ld(1, L.C["retrig"])
    p.ifz(1, "NE", lambda: p.iconst(9, 0))
    p.iconst(12, 0)
    p.fop(9, 9, "MAX", 12)
    p.fconst(12, 1.0)
    p.fop(9, 9, "MIN", 12)

    def sample():
        p.fpass(13, 9)
        M.interp(p, 0, 13, L.sin, float(SIN_N) - 0.001, float(SIN_N))
        p.fop(0, 0, "*", 14)
        p.fconst(12, -1.0)
        p.fop(0, 0, "MAX", 12)
        p.fconst(12, 1.0)
        p.fop(0, 0, "MIN", 12, "the carrier")
        p.fop(9, 9, "+", 8)
        p.if_(9, "GE", 12, lambda: p.fop(9, 9, "-", 12))
        p.ldpost(3, 0, "the machine's sample")
        p.fop(0, 3, "*", 0)
        tail(p)
    p.loop_r(11, None, sample)
    p.sti(S["osc"], 2, 9)


def reverb(p: Prog, L: Layout) -> None:
    """REVERB: the track through two all-passes into four delay lines, each low-passed (DAMP) and
    fed back through a Householder matrix (DEC); GATE cuts it a time after the track's note."""
    rd(p, 0, R_A, "DEC")
    clamp01(p, 0)
    p.fconst(12, 1.0)
    p.fop(0, 12, "-", 0, "1 - DEC")
    p.fop(1, 0, "*", 0)
    p.fconst(12, RV_FB1)
    p.fop(1, 1, "*", 12)
    p.fconst(12, RV_FB0)
    p.fop(15, 12, "-", 1, "the lines' feedback")
    p.fconst(12, RV_OUT1 * RV_OUT)
    p.fop(0, 0, "*", 12)
    p.fconst(12, RV_OUT0 * RV_OUT)
    p.fop(9, 0, "+", 12, "the level out")
    # TRIG: a note stops the feedback while what the lines hold runs out
    p.ldi(8, S["chk"], 2)
    p.ld(1, L.C["retrig"])
    p.ifz(1, "NE", lambda: p.iconst(8, RV_CHOKE))
    p.iconst(12, RV_CHOKE)
    p.iop(8, 8, "MIN", 12)
    p.ifz(8, "GT", lambda: (p.iconst(12, 1), p.iop(8, 8, "-", 12), p.iconst(15, 0)),
          lambda: p.iconst(8, 0))
    p.sti(S["chk"], 2, 8)
    p.sti(S["gfb"], 2, 15)
    # GATE: from a note, that many blocks of the level; then none
    rd(p, 0, R_C, "GATE")
    clamp01(p, 0)
    p.fop(1, 0, "*", 0)
    p.fconst(12, RV_GATE1 * RATE / BLOCK)
    p.fop(1, 1, "*", 12)
    p.fconst(12, RV_GATE0 * RATE / BLOCK)
    p.fop(1, 1, "+", 12)
    p.trunc(1, 1, "blocks")
    p.ldi(8, S["gcnt"], 2)
    p.ld(2, L.C["trig"])
    p.ifz(2, "NE", lambda: p.ipass(8, 1))
    p.iop(8, 8, "MIN", 1)

    def gated():
        p.ifz(8, "GT", lambda: (p.iconst(12, 1), p.iop(8, 8, "-", 12)),
              lambda: (p.iconst(8, 0), p.iconst(9, 0)))
    p.ifz(0, "GT", gated, kind="f")
    p.sti(S["gcnt"], 2, 8)
    p.ldi(8, S["gg"], 2)
    p.ld(1, L.C["fresh"])
    p.ifz(1, "NE", lambda: p.fpass(8, 9))
    p.fop(9, 9, "-", 8)
    p.fconst(12, 1.0 / BLOCK)
    p.fop(9, 9, "*", 12)
    p.fconst(12, -RV_GATE_SLEW)
    p.fop(9, 9, "MAX", 12)
    p.fconst(12, RV_GATE_SLEW)
    p.fop(9, 9, "MIN", 12)
    p.sti(S["gg"], 2, 8)
    p.sti(S["gstep"], 2, 9)
    rd(p, 13, R_B, "DAMP")
    clamp01(p, 13)
    p.fconst(12, RV_DAMP)
    p.fop(13, 13, "*", 12)
    p.fconst(12, 1.0)
    p.fop(13, 12, "-", 13, "the lines' low pass")
    p.ldi(10, S["w"], 2)
    p.iconst(12, RV_RING - 1)
    p.iop(10, 10, "AND", 12)
    p.ld(14, L.C["t"])
    p.iconst(12, 1)
    p.iop(14, 14, "-", 12)
    p.lsh(14, 14, 17)
    p.iconst(12, L.bufs)
    p.iop(14, 12, "+", 14, "the track's room")

    def at(d, back, ring):
        """I1 = the word BACK samples behind the write index, in a ring of RING words."""
        if back:
            p.iconst(12, back)
            p.iop(d, 10, "-", 12)
        p.iconst(12, ring - 1)
        p.iop(d, 10 if not back else d, "AND", 12)
        p.lsh(d, d, 2)
        p.iop(d, 14, "+", d)
        p.seti(1, d)

    def sample():
        p.ldpost(3, 0, "the machine's sample")
        x, y = 3, 1
        for j in range(2):                         # the all-passes: y = v - g x; in: x + g y
            at(2, RV_DIFF[j], RV_DRING)
            p.ldi(2, RV_DOFF[j], 1)
            p.fconst(12, RV_G)
            p.fop(y, 12, "*", x)
            p.fop(y, 2, "-", y)
            p.fop(2, 12, "*", y)
            p.fop(2, x, "+", 2)
            at(8, 0, RV_DRING)
            p.sti(RV_DOFF[j], 1, 2)
            x, y = y, 0
        p.sti(S["x"], 2, x)
        outs = (0, 9, 15, 8)
        for k, o in enumerate(outs):               # what each line gives, low-passed
            at(1, RV_LINES[k], RV_RING)
            p.ldi(1, RV_OFF[k], 1)
            p.ldi(2, S[f"z{k}"], 2)
            p.fop(1, 1, "-", 2)
            p.fop(1, 13, "*", 1)
            p.fop(o, 2, "+", 1)
            p.sti(S[f"z{k}"], 2, o)
        p.fop(1, 0, "+", 9)
        p.fop(2, 15, "+", 8)
        p.fop(12, 1, "-", 2, "out: lines 0 + 1 - 2 - 3")
        p.fop(1, 1, "+", 2)
        p.fpass(2, 12)
        p.fconst(12, 0.5)
        p.fop(1, 12, "*", 1, "half their sum")
        p.ldi(12, S["gfb"], 2)
        for o in outs:                             # Householder: each less half the sum; fed back
            p.fop(o, o, "-", 1)
            p.fop(o, 12, "*", o)
        p.ldi(12, S["x"], 2)
        for k, o in enumerate(outs):               # the input, + - + -
            p.fop(o, o, "+" if k % 2 == 0 else "-", 12)
        p.fop(2, 2, "+", 12, "... and straight out, the first reflections")
        at(1, 0, RV_RING)
        for k, o in enumerate(outs):
            p.sti(RV_OFF[k], 1, o)
        p.iconst(12, 1)
        p.iop(10, 10, "+", 12)
        p.iconst(12, RV_RING - 1)
        p.iop(10, 10, "AND", 12)
        p.ldi(1, S["gg"], 2)
        p.ldi(12, S["gstep"], 2)
        p.fop(1, 1, "+", 12)
        p.sti(S["gg"], 2, 1)
        p.fop(0, 1, "*", 2)
        cubic(p, 0, 9)                             # the wet sample, never past +-1 however a tone rings
        tail(p)
    p.loop_r(11, None, sample)
    p.sti(S["w"], 2, 10)


EFFECTS = {CHORUS: delay, FLANGER: delay, PHASER: phaser, RINGMOD: ring, REVERB: reverb}
# the words to clear before each starts: its delay lines
CLEAR = {CHORUS: DELAY_N + 1, FLANGER: DELAY_N + 1, PHASER: 0, RINGMOD: 0, REVERB: RV_WORDS}


# -- a track, a frame ----------------------------------------------------------------------------
def render(p: Prog, L: Layout) -> None:
    """The track R9 (its state at I2, its record at I4, its filter type in `kind`), started."""
    p.ld(11, PP.SAVE + 0x24, "the block size")
    p.iconst(12, BLOCK)
    p.iop(11, 11, "MIN", 12)

    def go():
        p.lsh(12, 9, 2)
        p.iconst(13, PP.BUFFERS)
        p.iop(12, 13, "+", 12)
        p.seti(1, 12)
        p.ldi(0, 0, 1)
        p.seti(0, 0, "this track's 32 floats, read")
        p.seti(3, 0, "... and written")
        rd(p, 4, R_D, "MIX")
        clamp01(p, 4)
        p.sti(S["mix"], 2, 4)
        p.ifz(4, "EQ", lambda: (p.iconst(0, L.out), p.seti(3, 0, "MIX 0: nothing is written to the track")),
              kind="f")
        rd(p, 6, R_E, "LP")
        p.fconst(12, U_TOP)
        p.fop(6, 6, "*", 12)
        clamp01(p, 6)
        p.fop(6, 6, "*", 6)
        p.fconst(12, LP_G1)
        p.fop(6, 6, "*", 12)
        p.fconst(12, LP_G0)
        p.fop(6, 6, "+", 12)
        rd(p, 5, R_F, "HP")
        p.fconst(12, U_TOP)
        p.fop(5, 5, "*", 12)
        clamp01(p, 5)
        p.fop(5, 5, "*", 5)
        p.fconst(12, HP_G1)
        p.fop(5, 5, "*", 12)
        p.fconst(12, HP_G0)
        p.fop(5, 5, "+", 12)
        p.ldi(7, S["lp"], 2)
        p.ldi(4, S["hp"], 2)
        # TRIG (cell G): at its upper half, this track's note restarts the sweep or the carrier
        p.ld(0, PP.TRIG_WORD)
        p.lsh(0, 0, -16)
        p.iconst(1, 1)
        p.e("R1 = LSHIFT R1 BY R9;")
        if p.run:
            p.setR(1, 1 << (p.r[9] & 31))
        p.iop(0, 0, "AND", 1)
        p.st(L.C["trig"], 0)
        rd(p, 1, R_G, "TRIG")
        p.fconst(12, 0.5)
        p.if_(1, "LT", 12, lambda: p.iconst(0, 0))
        p.st(L.C["retrig"], 0)
        kinds = [k for k in sorted(EFFECTS) if k <= L.last]

        def arm(i):
            if i == len(kinds) - 1 or EFFECTS[kinds[i]] is EFFECTS[kinds[-1]]:
                EFFECTS[kinds[i]](p, L)
                return
            j = i
            while EFFECTS[kinds[j + 1]] is EFFECTS[kinds[i]]:
                j += 1
            p.ld(0, L.C["kind"])
            p.iconst(12, kinds[j])
            p.if_(0, "LE", 12, lambda: EFFECTS[kinds[i]](p, L), lambda: arm(j + 1), kind="i")
        arm(0)
        p.sti(S["lp"], 2, 7)
        p.sti(S["hp"], 2, 4)
        # a tone filter past +-TOP or no longer a number (the machine sent one): start clean next block
        p.lsh(0, 7, -23)
        p.iconst(12, 0xFF)
        p.iop(0, 0, "AND", 12)
        p.lsh(1, 4, -23)
        p.iop(1, 1, "AND", 12)
        p.iop(0, 0, "MAX", 1)
        p.iconst(12, 0x7F + TOP_BITS)
        p.if_(0, "GE", 12, lambda: (p.iconst(0, 0), p.sti(S["kind"], 2, 0)), kind="i")
    p.ifz(11, "GT", go)


def track(p: Prog, L: Layout) -> None:
    """Track R9."""
    p.lsh(12, 9, 8)
    p.iconst(11, L.state)
    p.iop(12, 11, "+", 12)
    p.seti(2, 12, "this track's state")
    p.iop(10, 9, "+", 9)
    PP.half(p, 8, FILTER_WORD, 10)             # R8: the frame's filter type
    p.st(L.C["kind"], 8)

    def idle():
        p.iconst(0, 0)
        p.sti(S["kind"], 2, 0)

    def ours():
        p.lsh(12, 9, 9, "record: 0x2554b8 + 0x234 t")
        p.lsh(13, 9, 5)
        p.iop(12, 12, "+", 13)
        p.lsh(13, 9, 4)
        p.iop(12, 12, "+", 13)
        p.lsh(13, 9, 2)
        p.iop(12, 12, "+", 13)
        p.iconst(11, PP.RECORDS)
        p.iop(12, 11, "+", 12)
        p.seti(4, 12)
        p.iconst(0, 0)
        p.sti(R_DSPFILTER // 4, 4, 0, "no stock filter on this track")
        p.st(L.C["fresh"], 0)
        p.ldi(0, S["kind"], 2)

        def start():
            """Not this effect's state: clear its delay lines (SLICE words a block, and only one
            track's in a block), then start from zero."""
            kinds = [k for k in sorted(CLEAR) if k <= L.last]
            p.iconst(3, 0)
            for n in sorted({CLEAR[k] for k in kinds} - {0}):
                for k in kinds:
                    if CLEAR[k] == n:
                        p.iconst(12, k)
                        p.if_(8, "EQ", 12, lambda n=n: p.iconst(3, n), kind="i")
            p.iconst(1, 0)

            def lines():
                p.ldi(0, S["pend"], 2)
                p.if_(0, "NE", 8, lambda: (p.sti(S["pend"], 2, 8), p.iconst(0, 0), p.sti(S["cpos"], 2, 0)),
                      kind="i")
                p.ldi(1, S["cpos"], 2)
                p.iconst(12, 0)
                p.iop(1, 1, "MAX", 12)
                p.iop(1, 1, "MIN", 3)

                def more():
                    p.ld(0, L.C["clr"])

                    def clean():
                        p.iconst(0, 1)
                        p.st(L.C["clr"], 0)
                        p.iop(2, 3, "-", 1)
                        p.iconst(12, SLICE)
                        p.iop(2, 2, "MIN", 12, "the words this block")
                        p.lsh(13, 1, 2)
                        p.lsh(12, 9, 17)
                        p.iop(13, 13, "+", 12)
                        p.iconst(12, L.bufs)
                        p.iop(13, 12, "+", 13)
                        p.seti(1, 13, "the track's room, from where the last block stopped")
                        p.ipass(13, 1)
                        p.iop(13, 13, "+", 2)
                        p.sti(S["cpos"], 2, 13)
                        p.iconst(0, 0)
                        p.loop_r(2, None, lambda: p.stpost(1, 0))
                        p.ipass(1, 13)
                    p.ifz(0, "EQ", clean)
                p.if_(1, "LT", 3, more, kind="i")
            p.ifz(3, "GT", lines)

            def begin():
                p.iconst(0, 0)
                for k in range(1, STATE_WORDS):
                    p.sti(k, 2, 0)
                p.sti(S["kind"], 2, 8)
                p.iconst(0, 1)
                p.st(L.C["fresh"], 0)
            p.if_(1, "GE", 3, begin, kind="i")
        p.if_(0, "NE", 8, start, kind="i")
        p.ldi(0, S["kind"], 2)
        p.if_(0, "EQ", 8, lambda: render(p, L), kind="i")
    p.iconst(12, FIRST)
    p.if_(8, "GE", 12, lambda: (p.iconst(12, L.last), p.if_(8, "LE", 12, ours, idle, kind="i")), idle,
          kind="i")


def frame(p: Prog, L: Layout) -> None:
    """The sixteen tracks, 15 down to 0."""
    p.iconst(0, 0)
    p.st(L.C["clr"], 0)

    def body():
        p.ld(9, L.C["t"])
        p.iconst(12, 1)
        p.iop(9, 9, "-", 12, "t")
        track(p, L)
    p.loop(L.C["t"], 16, body)


def program(L: Layout) -> str:
    """ping.asm: the track loop, then the shared tail (the registers PERC saved, the two stock
    instructions its entry JUMP replaced, and the rejoin at 0x1c944c)."""
    p = Prog("emit", prefix="fx")
    p.raw("// ping.asm -- the Monomachine effects in the filter slot (docs/mfx.md), then the shared")
    p.raw("// tail of our DSP code. GENERATED by scripts/gen_ping_asm.py from dnfw.mfx.program; do not")
    p.raw("// edit by hand. The SHARC runner holds it to that program's run, bit for bit.")
    p.raw("//")
    p.raw("// Entered once a block from smp.asm's tail (JUMP 0x170280), after every machine of ours")
    p.raw("// has rendered: for each track on filter type 6.." + str(L.last) + " it processes the track's buffer in")
    p.raw("// place; then it restores the registers PERC saved at 0x2dde00, re-runs the two stock")
    p.raw("// instructions the entry JUMP replaced, and rejoins the per-track chain at 0x1c944c.")
    p.raw("")
    p.raw(".SECTION/PM seg_pmco;")
    p.raw("")
    p.raw(".GLOBAL wr_ping.;")
    p.raw("wr_ping.:")
    frame(p, L)
    for k, r in enumerate(PP.SAVE_REGS):
        p.e(f"{r} = DM({PP.SAVE + 4 * k:#x});")
    p.comment("the two instructions the entry JUMP replaced (0x1c9448, 0x1c944a)")
    p.e("I5 = DM(-24, I6);")
    p.e("R10 = DM(-34, I6);")
    p.e("JUMP 0x1c944c;")
    p.raw(".wr_ping..end:")
    p.raw("      .type wr_ping.,STT_FUNC;")
    return p.text()


def run_frame(L: Layout, mem) -> Prog:
    """The track loop run on MEM (a dnfw.perc.dsl.Mem): the model."""
    p = Prog("run", mem=mem, prefix="fx")
    frame(p, L)
    return p
