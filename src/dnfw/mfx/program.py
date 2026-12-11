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
MFILT, MDLY = 11, 12                    # v0.637: the Monomachine's FILT and its delay (dnfw.mfx2.mnmchain)
MCHN = 13                               # v0.638: the two in one: FILT, then the delay, on the same voice
MCHN2 = 14                              # revised Flt+Dly sound/lock interpretation
DYNAMIX = 15                            # 0.648-t16: the Monomachine's DYNAMIX (dnfw.mfx2.dynamix)
LAST = DYNAMIX                           # the last effect built
NAMES = {CHORUS: "CHORUS", FLANGER: "FLANGER", PHASER: "PHASER", RINGMOD: "RING MOD", REVERB: "REVERB",
         MFILT: "MNM FILT", MDLY: "MNM DLY", MCHN: "MNM F+D", MCHN2: "MNM F+D v2", DYNAMIX: "DYNAMIX"}

RATE = 48000.0
BLOCK = 32
FILTER_WORD = 180                       # the frame's filter types, a 16-bit word a track
# the track record's floats (the stock unpack's, each 0..1), by the FLTR page's cells
R_A, R_B, R_C, R_D = 0x1F0, 0x1F4, 0x1F8, 0x1FC     # A..D: the filter envelope's ATK DEC SUS REL
R_E, R_F, R_G, R_H = 0x1CC, 0x1D0, 0x1C8, 0x204     # E..H: FREQ, RESO, TYPE, the envelope's depth
R_TRIG = 0x200                          # page 2, H: the filter envelope's RESET, an integer: 0 OFF, 1 ON
R_DSPFILTER = 0x1DC                     # the record's DSP filter number: written 0
# v0.645: the stock band filter (BASE / WIDTH, the FLTR page's page 2 E and F) of each voice: engine + 0x12148 +
# 0x20 v (engine 0x241298), its words 2..5 the coefficients the stock setup (0x1c9281, before the machines render)
# computes each block from the record's BASE and WIDTH (words 0 and 1 the raw values, 6 and 7 the filter's
# memory). Read in the SHARC runner, 2026-11-27: BASE 0 / WIDTH 127 give these four, BASE 40 or WIDTH 64 others,
# and words written over at the end of a block are the setup's again the next
BW_STATE = 0x2533E0
BW_OPEN = (0x00000000, 0xBF800000, 0x3F7FD51F, 0x3F7FEA90)          # BASE 0, WIDTH 127: open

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
U_TOP = 32768.0 / 32512.0              # FREQ and RESO reach the DSP as value / 32768: 127 is 0.992; times this, 1
# the wet signal's filter, E F G as Multi-Mode's FREQ RESO TYPE (the page's own curve draws it): a
# state-variable filter (trapezoidal), its cutoff 20 Hz .. 20.5 kHz over FREQ (ten octaves), its
# damping sqrt 2 .. 0.07 over RESO, its output low pass .. band pass (unity peak) .. high pass over TYPE
F_LO_HZ, F_OCTAVES = 20.0, 10.0
K_TOP, K_SPAN = 1.4142135, 1.3435
TAN_N, TAN_TOP = M.TAN_N, M.TAN_TOP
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
         gcnt=15, chk=16, gg=17, gstep=18, gfb=19, x=20,     # the reverb's gate and choke
         fa3=21, fA=22, fB=23, fC=24)   # the wet filter's block constants (lp, hp: its two states)
STATE_WORDS = 25
STATE_STRIDE = 256
# the scratch words
C_WORDS = ("t", "clr", "fresh", "retrig", "kind", "trig")
# the overload valve's words (emit only: the DSP's clock, which the model does not have)
V_WORDS = ("prev_after", "prev_mark", "end", "tail", "deadline", "t0", "skips", "ccost", "r8", "cskips")
OUT_OFF = 0x40                          # MIX 0's scratch block: 32 words
COST_OFF = 0xC0                         # each track's last render cost, cycles: 16 words
SCRATCH_BYTES = COST_OFF + 64
P_DEFAULT = 666_667                     # a frame in cycles until the guard has measured one (1 GHz, 1,500 a second)
COST_MAX = 40_000                       # a track's measured cost is held to this (an interrupt inside a render
                                        # would read as more); a track left out has its cost halved, so a
                                        # reading that was too high is tried again within a few blocks


class Layout:
    """Addresses the program is built for (dnfw.waverider.dsp provides them)."""

    def __init__(self, state: int, scratch: int, bufs: int, exp2: int, sin: int, last: int = LAST, tan: int = 0,
                 inj=None):
        self.state, self.scratch, self.bufs, self.exp2, self.sin, self.last = state, scratch, bufs, exp2, sin, last
        self.tan = tan
        self.inj = inj                     # v0.642: dnfw.mfx2's layout: routed audio added first (its inject)
        self.C = {w: scratch + 4 * k for k, w in enumerate(C_WORDS)}
        self.V = {w: scratch + 4 * (len(C_WORDS) + k) for k, w in enumerate(V_WORDS)}
        assert 4 * (len(C_WORDS) + len(V_WORDS)) <= OUT_OFF
        self.out = scratch + OUT_OFF
        self.cost = scratch + COST_OFF


def layout(last: int = LAST) -> Layout:
    from ..perc import live as PL
    from ..waverider import dsp
    from ..mfx2 import program as P2
    L = PL.layout()
    return Layout(dsp.MFX_STATE_DM, dsp.MFX_SCRATCH_DM, dsp.MFX_BUF_DDR, L.T["exp2"], L.sin, last, L.T["tan"],
                  inj=P2.dsp_layout())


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
    """The wet sample F0 through the wet filter (F4 its band state, F7 its low state, F5 a1, F6 a2;
    a3 and the output's mix of low, band and input from the state), mixed with the dry F3, out.
    Clobbers R0-R2, R12."""
    p.fop(1, 0, "-", 7, "v3 = x - ic2")
    p.ldi(2, S["fa3"], 2)
    p.fop(2, 2, "*", 1, "a3 v3")
    p.fop(1, 6, "*", 1, "a2 v3")
    p.fop(12, 5, "*", 4, "a1 ic1")
    p.fop(1, 12, "+", 1, "v1: the band")
    p.fop(12, 6, "*", 4, "a2 ic1")
    p.fop(12, 7, "+", 12)
    p.fop(2, 12, "+", 2, "v2: the low")
    p.fop(12, 1, "+", 1)
    p.fop(4, 12, "-", 4, "ic1 = 2 v1 - ic1")
    p.fop(12, 2, "+", 2)
    p.fop(7, 12, "-", 7, "ic2 = 2 v2 - ic2")
    p.ldi(12, S["fA"], 2)
    p.fop(2, 12, "*", 2)
    p.ldi(12, S["fB"], 2)
    p.fop(1, 12, "*", 1)
    p.fop(2, 2, "+", 1)
    p.ldi(12, S["fC"], 2)
    p.fop(1, 12, "*", 0)
    p.fop(1, 2, "+", 1, "the filtered wet: A low + B band + C x")
    p.fop(1, 1, "-", 3)
    p.ldi(2, S["mix"], 2)
    p.fop(1, 2, "*", 1)
    p.fop(1, 3, "+", 1, "dry + mix (wet - dry)")
    p.stpost(3, 1)


def wet_filter(p: Prog, L: Layout) -> None:
    """Once a block: the wet filter's constants from E F G (FREQ RESO TYPE): F5 = a1, F6 = a2, the
    rest to the state; F4, F7 = its states. Clobbers R0-R3, R12, R13, I1."""
    rd(p, 13, R_E, "FREQ")
    p.fconst(12, U_TOP)
    p.fop(13, 13, "*", 12)
    clamp01(p, 13)
    p.fconst(12, F_OCTAVES)
    p.fop(13, 13, "*", 12)
    p.fconst(12, -M.EXP2_LO)
    p.fop(13, 13, "+", 12)
    M.interp(p, 6, 13, L.exp2, float(M.EXP2_N - 1) - 0.001, float(M.EXP2_STEPS))
    p.fconst(12, F_LO_HZ / RATE)
    p.fop(6, 6, "*", 12, "the cutoff, turns a sample")
    M.interp(p, 5, 6, L.tan, float(TAN_N) - 0.001, TAN_N / TAN_TOP)       # g = tan(pi fc / fs)
    rd(p, 13, R_F, "RESO")
    p.fconst(12, U_TOP)
    p.fop(13, 13, "*", 12)
    clamp01(p, 13)
    p.fconst(12, K_SPAN)
    p.fop(13, 13, "*", 12)
    p.fconst(12, K_TOP)
    p.fop(13, 12, "-", 13, "k, the damping")
    p.fop(6, 5, "+", 13)
    p.fop(6, 5, "*", 6)
    p.fconst(12, 1.0)
    p.fop(6, 12, "+", 6, "1 + g (g + k)")
    M._recip_inline(p, 0, 6, 1)
    p.fop(6, 5, "*", 0, "a2 = g a1")
    p.fop(1, 5, "*", 6, "a3 = g a2")
    p.sti(S["fa3"], 2, 1)
    p.fpass(5, 0, "a1")
    # TYPE: low pass (0) .. band pass (the middle) .. high pass (the top)
    rd(p, 0, R_G, "TYPE")
    clamp01(p, 0)
    p.fop(0, 0, "+", 0, "2 t")
    p.fconst(12, 1.0)

    def lower():
        p.fop(1, 12, "-", 0, "low: 1 - 2t")
        p.fpass(2, 0, "band: 2t")
        p.iconst(3, 0, "high: 0")

    def upper():
        p.iconst(1, 0, "low: 0")
        p.fconst(12, 2.0)
        p.fop(2, 12, "-", 0, "band: 2 - 2t")
        p.fconst(12, 1.0)
        p.fop(3, 0, "-", 12, "high: 2t - 1")
    p.if_(0, "LT", 12, lower, upper)
    p.fop(1, 1, "-", 3)
    p.sti(S["fA"], 2, 1, "A = low - high")
    p.fop(2, 2, "-", 3)
    p.fop(2, 13, "*", 2)
    p.sti(S["fB"], 2, 2, "B = k (band - high): the band at unity")
    p.sti(S["fC"], 2, 3, "C = high")
    p.ldi(4, S["hp"], 2, "ic1")
    p.ldi(7, S["lp"], 2, "ic2")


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


def ring_right(p: Prog, L: Layout) -> None:
    """Run the existing ring + wet filter on a live stereo slot's right samples.
    Both channels start with the same oscillator phase. Only the normal left pass
    commits its advance. Each channel keeps its own two filter integrators."""
    from ..sampler import stereo as ST
    p.ld(9, L.C["t"])
    p.iconst(12, 1)
    p.iop(9, 9, "-", 12)
    ST.find_slot(p, 9)
    def right():
        p.lsh(12, 0, 4)
        p.iconst(13, ST.RING_STATE)
        p.iop(13, 13, "+", 12)
        p.st(ST.RING_CUR, 13)
        p.seti(1, 13)
        ST.right_pointer(p, 0, 0)
        p.seti(0, 0)
        p.seti(3, 0)
        p.ldi(0, S["mix"], 2)
        p.ifz(0, "EQ", lambda: (p.iconst(0, L.out), p.seti(3, 0)), kind="f")
        p.ldi(0, S["osc"], 2)
        p.st(ST.RING_PHASE, 0)
        p.ld(0, L.C["fresh"])
        p.ifz(0, "EQ", lambda: (p.ldi(0, 2, 1), p.ifz(0, "NE", lambda: (
            p.ldi(7, 0, 1), p.ldi(4, 1, 1)))))
        ring(p, L)
        p.ld(13, ST.RING_CUR)
        p.seti(1, 13)
        p.sti(0, 1, 7)
        p.sti(1, 1, 4)
        p.lsh(0, 7, -23)
        p.lsh(1, 4, -23)
        p.iconst(12, 255)
        p.iop(0, 0, "AND", 12)
        p.iop(1, 1, "AND", 12)
        p.iop(0, 0, "MAX", 1)
        p.iconst(12, 0x7F + TOP_BITS)
        p.if_(0, "LT", 12, lambda: p.iconst(0, 1), lambda: p.iconst(0, 0), kind="i")
        p.sti(2, 1, 0)
        p.ld(0, ST.RING_PHASE)
        p.sti(S["osc"], 2, 0)
        p.ldi(7, S["lp"], 2)
        p.ldi(4, S["hp"], 2)
        p.ld(9, L.C["t"])
        p.iconst(12, 1)
        p.iop(9, 9, "-", 12)
        p.lsh(12, 9, 2)
        p.iconst(13, PP.BUFFERS)
        p.iop(13, 13, "+", 12)
        p.seti(1, 13)
        p.ldi(0, 0, 1)
        p.seti(0, 0)
        p.seti(3, 0)
        p.ldi(0, S["mix"], 2)
        p.ifz(0, "EQ", lambda: (p.iconst(0, L.out), p.seti(3, 0)), kind="f")
        p.ld(11, PP.SAVE + 0x24)
        p.iconst(12, BLOCK)
        p.iop(11, 11, "MIN", 12)
    p.ifz(0, "GE", right)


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
# -- the overload valve (emit only) ------------------------------------------------------------------
# The frame guard (dnfw.perc.guard) gives our voices what the frame leaves after the stock's work
# that follows them, measured on the unit -- and that work now includes this loop, so voices give
# way to the effects first. The valve covers the rest: before each effect track (and each slice
# of clearing) the loop asks the DSP's clock whether the track's last cost still fits before
# MARK0 + P - (the stock's tail after this loop, measured as the guard measures its tail) - P/8;
# a track that does not fit is left dry for that block (its state kept, as the guard leaves a
# voice out) and counted. The model has no clock: in the runner, whose clock stands still, every
# track fits, so the program and its run agree; step mfx feeds the clock to make tracks skip.

def _period(p: Prog, d: int) -> None:
    """Rd = the guard's measured frame, or P_DEFAULT before one is measured."""
    from ..perc import guard as G
    ok = p.label("vper")
    p.ld(d, G.PERIOD)
    p.e(f"R{d} = PASS R{d};")
    p.jump("NE", ok)
    p.iconst(d, P_DEFAULT)
    p.place(ok)


def valve_entry(p: Prog, L: Layout) -> None:
    """Once a block, before the tracks: the stock's tail after the effects, and the deadline."""
    if p.run:
        return
    from ..perc import guard as G
    no = p.label("vno")
    p.comment("the overload valve: the stock's tail after this loop (as the guard's tail), the deadline")
    p.ld(8, G.AFTER)
    p.ld(10, L.V["prev_after"])
    p.st(L.V["prev_after"], 8)
    p.e("R8 = R8 - R10;", "AFTER's move: the last busy stretch from MARK")
    p.jump("EQ", no)
    p.ld(10, L.V["end"])
    p.ld(11, L.V["prev_mark"])
    p.e("R10 = R10 - R11;", "our voices and this loop then, from MARK")
    p.e("R8 = R8 - R10;", "the stock's tail after this loop")
    p.jump("LE", no)
    _period(p, 13)
    p.lsh(10, 13, -1)                          # 0.7 P = P/2 + P/8 + P/16 (0.6875)
    p.lsh(11, 13, -3)
    p.iop(10, 10, "+", 11)
    p.lsh(11, 13, -4)
    p.iop(10, 10, "+", 11)
    p.e("COMP(R8, R10);")
    p.jump("GE", no)
    p.ld(10, L.V["tail"])
    p.iop(8, 8, "MAX", 10)
    p.st(L.V["tail"], 8)
    p.place(no)
    p.ld(8, L.V["tail"])
    p.iconst(10, 0)
    p.iop(8, 8, "MAX", 10)
    _period(p, 13)
    p.lsh(10, 13, -1)                          # held to 0..0.7 P whatever the word holds
    p.lsh(11, 13, -3)
    p.iop(10, 10, "+", 11)
    p.lsh(11, 13, -4)
    p.iop(10, 10, "+", 11)
    p.iop(8, 8, "MIN", 10)
    p.lsh(10, 8, -12)
    p.e("R8 = R8 - R10;", "eased by 1/4096 a block (about 3 s)")
    p.st(L.V["tail"], 8)
    p.ld(10, G.MARK)
    p.st(L.V["prev_mark"], 10)
    _period(p, 13)
    p.ld(10, G.MARK0)
    p.iop(10, 13, "+", 10)
    p.e("R10 = R10 - R8;", "MARK0 + P - the tail")
    p.lsh(11, 13, -3)
    p.e("R10 = R10 - R11;", "less P/8: the deadline")
    p.st(L.V["deadline"], 10)


def valve_end(p: Prog, L: Layout) -> None:
    if p.run:
        return
    p.e("R8 = EMUCLK;", "the valve: this loop is done")
    p.st(L.V["end"], 8)


def valve_check(p: Prog, L: Layout, skip: str) -> None:
    """At a track's render, R9 = t: jump to SKIP (counted) unless its last cost fits before the
    deadline. Clobbers R8, R10, R12, R13, I1."""
    if p.run:
        return
    go = p.label("vgo")
    p.e("R8 = EMUCLK;", "the valve: does this track still fit?")
    p.st(L.V["t0"], 8)
    p.lsh(12, 9, 2)
    p.iconst(13, L.cost)
    p.iop(12, 13, "+", 12)
    p.seti(1, 12)
    p.ldi(10, 0, 1, "its last cost")
    p.iconst(12, 0)
    p.iop(10, 10, "MAX", 12)
    p.iconst(12, COST_MAX)
    p.iop(10, 10, "MIN", 12, "held to 0..COST_MAX whatever the word holds")
    p.iop(8, 8, "+", 10)
    p.ld(10, L.V["deadline"])
    p.e("R8 = R8 - R10;")
    p.jump("LE", go)
    p.ld(8, L.V["skips"])
    p.iconst(12, 1)
    p.iop(8, 8, "+", 12)
    p.st(L.V["skips"], 8, "left dry, counted")
    p.ldi(10, 0, 1)
    p.lsh(10, 10, -1)
    p.sti(0, 1, 10, "its cost halved: tried again soon")
    p.jump("", skip)
    p.place(go)


def valve_cost(p: Prog, L: Layout) -> None:
    """After a track's render: its cost, for the next block's check. Clobbers R8-R10, R12, R13, I1."""
    if p.run:
        return
    p.ld(9, L.C["t"])
    p.iconst(12, 1)
    p.iop(9, 9, "-", 12, "t")
    p.e("R8 = EMUCLK;", "the valve: what this track cost")
    p.ld(10, L.V["t0"])
    p.e("R8 = R8 - R10;")
    p.iconst(10, COST_MAX)
    p.iop(8, 8, "MIN", 10)
    p.iconst(10, 0)
    p.iop(8, 8, "MAX", 10)
    p.lsh(12, 9, 2)
    p.iconst(13, L.cost)
    p.iop(12, 13, "+", 12)
    p.seti(1, 12)
    p.sti(0, 1, 8)


def render(p: Prog, L: Layout) -> None:
    """The track R9 (its state at I2, its record at I4, its filter type in `kind`), started."""
    skip = p.label("vskip")
    valve_check(p, L, skip)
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
        wet_filter(p, L)
        # TRIG (page 2, H: the filter envelope's RESET): ON, this track's note restarts the sweep,
        # the carrier, or (REVERB) chokes the old tail
        p.ld(0, PP.TRIG_WORD)
        p.lsh(0, 0, -16)
        p.iconst(1, 1)
        p.e("R1 = LSHIFT R1 BY R9;")
        if p.run:
            p.setR(1, 1 << (p.r[9] & 31))
        p.iop(0, 0, "AND", 1)
        p.st(L.C["trig"], 0)
        rd(p, 1, R_TRIG, "TRIG: an integer, 0 or 1")
        p.ifz(1, "EQ", lambda: p.iconst(0, 0))
        p.st(L.C["retrig"], 0)
        kinds = [RINGMOD]                      # v0.636: the others run post-sum (dnfw.mfx2)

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
        from ..sampler import machines as SM
        if SM.STEREO:
            ring_right(p, L)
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
    valve_cost(p, L)
    if not p.run:
        p.place(skip)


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
                        cskip, cgo = p.label("vcskip"), p.label("vcgo")
                        if not p.run:                # the valve: a slice of clearing must fit too
                            p.st(L.V["r8"], 8)
                            p.e("R8 = EMUCLK;", "the valve: does a slice of clearing still fit?")
                            p.st(L.V["t0"], 8)
                            p.ld(10, L.V["ccost"])
                            p.iconst(12, 0)
                            p.iop(10, 10, "MAX", 12)
                            p.iconst(12, COST_MAX)
                            p.iop(10, 10, "MIN", 12)
                            p.iop(8, 8, "+", 10)
                            p.ld(10, L.V["deadline"])
                            p.e("R8 = R8 - R10;")
                            p.jump("LE", cgo)
                            p.ld(8, L.V["cskips"])
                            p.iconst(12, 1)
                            p.iop(8, 8, "+", 12)
                            p.st(L.V["cskips"], 8)
                            p.ld(8, L.V["ccost"])
                            p.lsh(8, 8, -1)
                            p.st(L.V["ccost"], 8, "its cost halved: tried again soon")
                            p.ld(8, L.V["r8"])
                            p.jump("", cskip)
                            p.place(cgo)
                            p.ld(8, L.V["r8"])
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
                        if not p.run:                # what the slice cost
                            p.st(L.V["r8"], 8)
                            p.e("R8 = EMUCLK;", "the valve: what the slice cost")
                            p.ld(10, L.V["t0"])
                            p.e("R8 = R8 - R10;")
                            p.iconst(10, COST_MAX)
                            p.iop(8, 8, "MIN", 10)
                            p.iconst(10, 0)
                            p.iop(8, 8, "MAX", 10)
                            p.st(L.V["ccost"], 8)
                            p.ld(8, L.V["r8"])
                            p.place(cskip)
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
    def band_open():
        """v0.645 (owner, 2026-11-27: "Filter does + delay needs an input knob as well ... use one of the free
        spots on page 2"): MNM F+D's page 2 E and F are its INP and DSND (dnfw.mfx.pages), the records the stock
        band filter reads as BASE and WIDTH; its coefficients are put back to BASE 0 / WIDTH 127's here, after
        the setup and before the chain, so the band filter stays open on such a voice whatever those say, as it
        was on every MNM F+D track (START_ALL: 0 and 127)"""
        p.lsh(12, 9, 5)
        p.iconst(11, BW_STATE + 8)
        p.iop(12, 11, "+", 12)
        p.seti(1, 12, "the voice's band filter, its coefficients")
        for bits in BW_OPEN:
            p.iconst(0, bits)
            p.stpost(1, 0)

    def handed_on():
        """v0.636: CHORUS, FLANGER, PHASER and REVERB run post-sum now (dnfw.mfx2): here only the stock
        filter is kept off their tracks; this loop keeps RING MOD. v0.645: and MNM F+D's band filter open"""
        p.iconst(12, MCHN)
        p.if_(8, "GE", 12, band_open, kind="i")
        p.lsh(12, 9, 9)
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
        idle()

    p.iconst(12, FIRST)
    p.if_(8, "GE", 12, lambda: (p.iconst(12, L.last), p.if_(8, "LE", 12, lambda: (
        p.iconst(12, RINGMOD), p.if_(8, "EQ", 12, ours, handed_on, kind="i")), idle, kind="i")), idle,
          kind="i")


def frame(p: Prog, L: Layout) -> None:
    """v0.642: first, what was routed to each track last block into its voice's block, before the chain
    (dnfw.mfx2.program.inject); then the sixteen tracks, 15 down to 0."""
    valve_entry(p, L)
    if L.inj is not None:
        from ..mfx2 import program as P2
        P2.inject(p, L.inj)
    p.iconst(0, 0)
    p.st(L.C["clr"], 0)

    def body():
        p.ld(9, L.C["t"])
        p.iconst(12, 1)
        p.iop(9, 9, "-", 12, "t")
        track(p, L)
    p.loop(L.C["t"], 16, body)
    valve_end(p, L)


def program(L: Layout) -> str:
    """ping.asm: the track loop, then the shared tail (the registers PERC saved, the two stock
    instructions its entry JUMP replaced, and the rejoin at 0x1c944c)."""
    p = Prog("emit", prefix="fx", fast=False)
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
    p = Prog("run", mem=mem, prefix="fx", fast=False)
    frame(p, L)
    return p
