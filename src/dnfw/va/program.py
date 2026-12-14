"""The VA synth's DSP program (machine type 18), in PERC's two-backend DSL (dnfw.perc.dsl): the same calls
are the SHARC assembly and, run in Python, its exact model.

SOUND TEST (2026-12-13): one oscillator (SAW, PULS; the other waves play SAW, FDB and OFF are silent) with
TUN FIN DET LEV PW TRK1, through the approved ladder (FRQ RES FTRK and its envelope DEP ATK DEC SHP). Not in yet:
osc 2, the subs, noise, sync, AM, bend, slide, PWM, drift, overdrive. The reference is the prototype,
synth-model (vasynth.osc, vasynth.ladder, vasynth.voice with port=True).

Where it runs: a chained L2 program as De-Pattern's FASCIA (54e78434): smp.asm's tail jumps to wr_va, which
walks the slots newest first (perc.program ORDER), renders each slot whose frame type is 18 under the frame
guard, and jumps on to the shared tail at PING_SW. A voice rests, is struck and is stolen by the same words as
PERC's (RESTS_OFF, STRIKES_OFF), which PERC's entry keeps for every machine of ours.

A block: 32 samples at 48 kHz, rendered at 96 kHz (64) in L1 scratch and halved by the prototype's 47-tap
halfband (its odd taps are zero but the centre). Knobs, envelope and cutoff move once a block; the oscillator's
step and the ladder's g are ramped across it. The slot's state lives in L2 and is copied to L1 for the block.

Two approximations against the prototype: the saw's curve is q + b q (1 - q) (its exponential within 5e-4), and
1/x is a bit-trick seed with Newton steps (two in the ladder's tanh: 2e-4 relative).
"""
from __future__ import annotations

import math

from ..perc import program as PP
from ..perc.dsl import Prog, Mem, bits, f32
from . import machines as VM

TYPE = VM.TYPE
BLOCK, OS = 32, 2
NB = BLOCK * OS
RATE = 48000.0
FS = RATE * OS
BDT = BLOCK / RATE
NOTE_OFFSET = 2                                  # header word 2 + 2t: the trig's note << 8 | fine (FASCIA's finding:
                                                 # the note cell is a block late)
MAGIC = 0x5641_0001                              # a slot whose state is ours
OUT = 1.0                                        # the voice's level on its track (the prototype's)
FLOOR = 30_000                                   # the guard's least expected cost (set from the measured worst)

HIST = 46                                        # 96 kHz samples the halfband looks back
# the prototype's halfband (vasynth.dsp.HB_TAPS): taps 0, 2 .. 22 (and their mirror), then the centre, 23
HB = (-0.000507397997, 0.00109301311, -0.00219165758, 0.00393336506, -0.00655224536, 0.0103633439, -0.0158348782,
      0.0237771087, -0.0358693864, 0.0564660647, -0.101644774, 0.316799542, 0.5)
TANH_T = 3.6467385953296536                      # vasynth.dsp._TCLAMP
RSEED = 0x7EF311C7
LCG_A, LCG_C = 1664525, 1013904223
PMIN = 5e-5                                      # the narrowest pulse, of a cycle
THN = 3e-4 * 0.35 * math.sqrt(3.0) / (1 << 31)   # the ladder's thermal noise, from the LCG as a signed int
HP_R = 1.0 - 2.0 * math.pi * 8.0 / FS
DC_R = 1.0 - 2.0 * math.pi * 10.0 / FS
E5 = math.exp(-5.0)
LOG2E = math.log2(math.e)

# the slot's words (L2, and the head of the L1 scratch while it plays), then the halfband's history
STATE = ("magic", "p", "last", "s0", "s1", "s2", "s3", "t0", "t1", "t2", "t3", "fb", "s3p", "hx", "hy", "dx", "dy",
         "g", "dt", "ev", "stage", "ea", "ev0", "note", "seed", "b", "m0", "m1", "m2", "m3", "doff")
NS = len(STATE)
STRIDE = 512
assert 4 * (NS + HIST) <= STRIDE
WORDS = STATE + ("t", "k146", "sbase", "trig", "wav", "off", "ndt", "ddt", "idt", "dg", "k", "outk", "lvl", "lfc",
                 "tmp", "f", "res", "shp", "inc", "idle")
W = {n: k for k, n in enumerate(WORDS)}
assert len(WORDS) <= 64                          # DM(k, I3), k 0..63: one short instruction
SCRATCH_BYTES = 4 * (64 + HIST + NB)


class Layout:
    def __init__(self, state: int, scratch: int, cost: int, order_i: int):
        self.state, self.scratch, self.cost, self.order_i = state, scratch, cost, order_i
        self.t = scratch + 4 * W["t"]
        self.buf = scratch + 4 * 64              # HIST old samples, then the block's NB

    def slot(self, t: int) -> int:
        return self.state + STRIDE * t


def ld(p: Prog, d: int, name: str) -> None:
    p.ldi(d, W[name], 3)


def st(p: Prog, name: str, s: int) -> None:
    p.sti(W[name], 3, s)


def kmul(p: Prog, d: int, x: float, t: int = 12) -> None:
    p.fconst(t, x)
    p.fop(d, d, "*", t)


def kadd(p: Prog, d: int, x: float, t: int = 12) -> None:
    p.fconst(t, x)
    p.fop(d, d, "+", t)


def clamp(p: Prog, d: int, lo: float, hi: float, t: int = 12) -> None:
    p.fconst(t, lo)
    p.fop(d, d, "MAX", t)
    p.fconst(t, hi)
    p.fop(d, d, "MIN", t)


# 2^f on 0..1, minimax (relative 8e-8), exact at both ends so nothing steps at an octave
EXP2_C = (1.0, 0.69315129, 0.240163061, 0.0558070216, 0.00900574067, 0.00187288682)


def exp2(p: Prog) -> None:
    """F0 = 2^F0 (held to -100..100). Clobbers F12..F15, I12."""
    def body():
        clamp(p, 0, -100.0, 100.0)
        p.trunc(13, 0)
        p.iconst(12, 0)
        p.float_(14, 13, 12)
        p.if_(0, "LT", 14, lambda: (p.iconst(12, 1), p.iop(13, 13, "-", 12), p.iconst(12, 0), p.float_(14, 13, 12)))
        p.fop(0, 0, "-", 14)
        p.fconst(14, EXP2_C[-1])
        for c in EXP2_C[-2::-1]:
            p.fop(14, 14, "*", 0)
            kadd(p, 14, c)
        p.iconst(12, 1)
        p.float_(15, 12, 13)                     # 2^i
        p.fop(0, 14, "*", 15)
    p.call("exp2", body)


def recip(p: Prog, d: int, x: int, t: int, steps: int = 3) -> None:
    """Fd = 1 / Fx (x > 0). Clobbers Ft, F12."""
    p.iconst(12, RSEED)
    p.iop(d, 12, "-", x)
    for _ in range(steps):
        p.fop(t, x, "*", d)
        p.fconst(12, 2.0)
        p.fop(t, 12, "-", t)
        p.fop(d, d, "*", t)


# -- the panel ------------------------------------------------------------------------------
def knob(p: Prog, d: int, c: str) -> None:
    """Fd = control C in the prototype's units, with the frame word's fraction (LFOs, slides).
    Clobbers R0, R1, R10, R12, I1."""
    _rid, slot, lo, top = VM.SLOTS[c]
    ld(p, 10, "k146")
    PP.half(p, d, 168 + 2 * slot, 10)
    p.iconst(12, -8)
    p.float_(d, d, 12)
    clamp(p, d, float(lo), float(lo + top))
    if c in VM.BIPOLAR:
        kadd(p, d, -64.0)


def thresholds(c: str) -> list[int]:
    """the least (word >> 8) of option 1, 2 .. of list C"""
    seen = [VM.value(c, v << 8) for v in range(128)]
    assert seen == sorted(seen)
    return [seen.index(o) for o in range(1, max(seen) + 1)]


def choice(p: Prog, d: int, c: str) -> None:
    """Rd = the option of list C. D in R8..R11; clobbers R0, R1, R7, R10, R12, I1."""
    ld(p, 10, "k146")
    PP.half(p, 7, 168 + 2 * VM.SLOTS[c][1], 10)
    p.lsh(7, 7, -8)
    p.iconst(d, 0)
    for v in thresholds(c):
        p.iconst(12, v)
        p.if_inc(7, "GE", 12, d)


# -- a slot's life --------------------------------------------------------------------------
def lcg(p: Prog, s: int = 13) -> None:
    """Rs = the next number. Clobbers R12."""
    p.iconst(12, LCG_A)
    p.mul_ssi(s, s, 12)
    p.iconst(12, LCG_C)
    p.iop(s, 12, "+", s)


def init(p: Prog) -> None:
    """a slot new to the machine: zeros, and this unit's own tolerances (the prototype's ranges, numbers from the
    slot's seed): the saw's curve, the ladder's four stages, the pulse's duty"""
    p.iconst(0, 0)
    for n in STATE:
        st(p, n, 0)
    p.iconst(0, MAGIC)
    st(p, "magic", 0)
    ld(p, 13, "t")
    for _ in range(4):
        lcg(p)

    def rnd(d, mid, dev):
        """Fd = MID + DEV x (-1..1)"""
        lcg(p)
        p.iconst(12, -31)
        p.float_(d, 13, 12)
        kmul(p, d, dev)
        kadd(p, d, mid)
    rnd(8, 0.0825, 0.0425)
    st(p, "b", 8)
    for n in ("m0", "m1", "m2", "m3"):
        rnd(8, 1.0, 0.015)
        st(p, n, 8)
    rnd(8, 0.0, 0.01)
    st(p, "doff", 8)
    rnd(8, 0.5, 0.49)
    st(p, "p", 8)
    st(p, "seed", 13)
    p.fconst(0, 48.0)
    st(p, "note", 0)


def note_on(p: Prog) -> None:
    ld(p, 9, "t")
    p.iop(8, 9, "+", 9)
    PP.half(p, 4, NOTE_OFFSET, 8)
    p.iconst(12, -8)
    p.float_(4, 4, 12)
    st(p, "note", 4)
    p.iconst(0, 1)
    st(p, "stage", 0)
    p.fconst(0, 0.0)
    st(p, "ea", 0)
    ld(p, 0, "ev")
    st(p, "ev0", 0)


# -- the block's controls -------------------------------------------------------------------
def controls(p: Prog) -> None:
    # the wave, as 0 SAW, 1 PULS, 2 silent
    choice(p, 8, "WAV1")
    saw, puls = VM.CHOICES["WAV1"].index("SAW"), VM.CHOICES["WAV1"].index("PULS")
    silent = VM.CHOICES["WAV1"].index("FDB")
    assert saw == 0 and VM.CHOICES["WAV1"][silent:] == ("FDB", "OFF")
    p.iconst(9, 0)
    p.iconst(12, puls)
    p.if_(8, "EQ", 12, lambda: p.iconst(9, 1), kind="i")
    p.iconst(12, silent)
    p.if_(8, "GE", 12, lambda: p.iconst(9, 2), kind="i")
    st(p, "wav", 9)
    # pitch: 440 x 2^((note + TUN + FIN/64 - 69) / 12) + DET's hertz
    choice(p, 8, "TRK1")
    ld(p, 2, "note")
    p.ifz(8, "EQ", lambda: p.fconst(2, 48.0))
    knob(p, 4, "TUN1")
    p.fop(2, 2, "+", 4)
    knob(p, 4, "FIN1")
    kmul(p, 4, 1.0 / 64.0)
    p.fop(2, 2, "+", 4)
    kmul(p, 2, 1.0 / 12.0)
    p.fconst(12, math.log2(440.0 / FS) - 69.0 / 12.0)
    p.fop(0, 2, "+", 12)
    exp2(p)
    p.fpass(2, 0)
    knob(p, 4, "DET1")
    kmul(p, 4, 1.0 / 127.0)
    p.fop(4, 4, "*", 4)
    kmul(p, 4, 8.0 / FS)
    p.fop(2, 2, "+", 4)
    clamp(p, 2, 1e-5, 0.45)
    st(p, "ndt", 2)
    recip(p, 4, 2, 5)
    st(p, "idt", 4)
    ld(p, 3, "dt")
    p.fconst(12, 0.0)
    p.if_(3, "EQ", 12, lambda: (p.fpass(3, 2), st(p, "dt", 3)))
    p.fop(2, 2, "-", 3)
    kmul(p, 2, 1.0 / NB)
    st(p, "ddt", 2)
    # PW: SAW, the second saw's phase; PULS, 1 - duty (the second phase wraps as the pulse falls)
    knob(p, 4, "PW1")
    kmul(p, 4, 1.0 / 64.0)

    def pulse():
        kmul(p, 4, 0.5)
        ld(p, 5, "doff")
        p.fop(4, 4, "+", 5)
        p.fconst(12, 0.5)
        p.fop(4, 12, "-", 4)
        # never quite shut or full: the two phases compare apart (a rounding apart at 0 or 1, the pulse's side
        # was chance). What is left of it there is under -48 dB, where the prototype mutes
        clamp(p, 4, PMIN, 1.0 - PMIN)

    def second():
        p.fconst(5, 0.0)
        p.fop(5, 5, "-", 4)
        p.fop(4, 4, "MAX", 5)
    ld(p, 9, "wav")
    p.ifz(9, "NE", pulse, second)
    st(p, "off", 4)
    knob(p, 4, "LEV1")
    kmul(p, 4, 0.005)
    st(p, "lvl", 4)
    # the ladder's envelope, then its cutoff
    choice(p, 8, "SHP")
    st(p, "shp", 8)
    ld(p, 8, "stage")
    p.ifz(8, "NE", lambda: envelope(p))
    knob(p, 4, "FRQ")
    kmul(p, 4, math.log2(1000.0) / 127.0)
    kadd(p, 4, math.log2(20.0))
    st(p, "lfc", 4)
    knob(p, 4, "FTRK")
    kmul(p, 4, 1.0 / (32.0 * 12.0))
    ld(p, 5, "note")
    kadd(p, 5, -48.0)
    p.fop(4, 4, "*", 5)
    ld(p, 5, "lfc")
    p.fop(4, 4, "+", 5)
    st(p, "lfc", 4)
    knob(p, 4, "DEP")
    kmul(p, 4, 8.0 / 64.0)
    ld(p, 5, "ev")
    p.fop(4, 4, "*", 5)
    ld(p, 5, "lfc")
    p.fop(0, 4, "+", 5)
    exp2(p)
    clamp(p, 0, 8.0, 22000.0)
    st(p, "f", 0)
    knob(p, 4, "RES")
    st(p, "res", 4)
    # vasynth.ladder.coeffs
    ld(p, 2, "f")
    p.fpass(6, 2)
    kmul(p, 2, 1.0 / RATE)                       # fb
    p.fconst(4, 1.8730)
    for c in (0.4955, -0.6490, 0.9988):
        p.fop(4, 4, "*", 2)
        kadd(p, 4, c)                            # fcr
    p.fop(0, 4, "*", 6)
    kmul(p, 0, -2.0 * math.pi / FS * LOG2E)
    p.fconst(5, -3.9364)
    for c in (1.8409, 0.9968):
        p.fop(5, 5, "*", 2)
        kadd(p, 5, c)                            # acr
    kmul(p, 6, 1.0 / 6000.0)
    p.fconst(12, 1.0)
    p.fop(6, 6, "MIN", 12)
    kmul(p, 6, 0.15)
    kadd(p, 6, 0.9)
    p.fop(5, 5, "*", 6)
    ld(p, 6, "res")
    p.fop(5, 5, "*", 6)
    kmul(p, 5, 4.15 / 127.0)
    st(p, "k", 5)
    kmul(p, 5, 0.35)
    kadd(p, 5, 1.0)
    st(p, "outk", 5)
    exp2(p)
    p.fconst(12, 1.0)
    p.fop(2, 12, "-", 0)                         # g
    ld(p, 3, "g")
    p.fconst(12, 0.0)
    p.if_(3, "EQ", 12, lambda: (p.fpass(3, 2), st(p, "g", 3)))
    p.fop(2, 2, "-", 3)
    kmul(p, 2, 1.0 / NB)
    st(p, "dg", 2)


def _rate(p: Prog, c: str, lo: float, hi: float) -> None:
    """F0 = the part of control C's time (ktime lo..hi seconds) a block is"""
    knob(p, 4, c)
    p.fconst(12, -math.log2(hi / lo) / 127.0)
    p.fop(0, 4, "*", 12)
    kadd(p, 0, math.log2(BDT / lo))
    exp2(p)


def envelope(p: Prog) -> None:
    """vasynth.env.LadderEnv.advance: stage 1 rises from ev0 to 1, 2 falls to 0"""
    def rise():
        _rate(p, "ATK", 0.0005, 10.0)
        ld(p, 4, "ea")
        p.fop(4, 4, "+", 0)
        p.fconst(12, 1.0)

        def top():
            p.iconst(0, 2)
            st(p, "stage", 0)
            p.fconst(0, 0.0)
            st(p, "ea", 0)
            p.fconst(0, 1.0)
            st(p, "ev", 0)

        def going():
            st(p, "ea", 4)
            p.fpass(5, 4)                        # LIN
            ld(p, 8, "shp")
            p.iconst(12, 2)
            p.if_(8, "GE", 12, lambda: (p.fop(5, 5, "*", 4), p.fop(5, 5, "*", 4)), kind="i")   # EXP
            p.iconst(12, 4)
            p.if_(8, "GE", 12, lambda: p.fconst(5, 1.0), kind="i")                             # FULL
            ld(p, 6, "ev0")
            p.fconst(12, 1.0)
            p.fop(7, 12, "-", 6)
            p.fop(5, 5, "*", 7)
            p.fop(5, 5, "+", 6)
            st(p, "ev", 5)
        p.if_(4, "GE", 12, top, going)

    def fall():
        _rate(p, "DEC", 0.002, 10.0)
        ld(p, 4, "ea")
        p.fop(4, 4, "+", 0)
        p.fconst(12, 1.0)

        def rest():
            p.iconst(0, 0)
            st(p, "stage", 0)
            p.fconst(0, 0.0)
            st(p, "ev", 0)

        def going():
            st(p, "ea", 4)

            def exp():
                ld(p, 0, "ea")
                kmul(p, 0, -5.0 * LOG2E)
                exp2(p)
                kadd(p, 0, -E5)
                kmul(p, 0, 1.0 / (1.0 - E5))
                st(p, "ev", 0)

            def lin():
                p.fconst(12, 1.0)
                p.fop(0, 12, "-", 4)
                st(p, "ev", 0)
            ld(p, 8, "shp")
            p.iconst(12, 1)
            p.iop(8, 8, "AND", 12)
            p.ifz(8, "NE", exp, lin)
        p.if_(4, "GE", 12, rest, going)
    assert VM.CHOICES["SHP"] == ("LIN", "EXPD", "EXPA", "EXP", "FULL", "FULLE")
    ld(p, 8, "stage")
    p.iconst(12, 1)
    p.if_(8, "EQ", 12, rise, fall, kind="i")


# -- the audio --------------------------------------------------------------------------------
def to_buf(p: Prog, L: Layout, i: int, words: int) -> None:
    p.iconst(0, L.buf + 4 * words)
    p.seti(i, 0)


def oscillator(p: Prog, L: Layout, pulse: bool) -> None:
    """vasynth.osc for SAW or PULS, NB samples to the buffer: two phases, the second OFF ahead, each wrap a
    polyBLEP (two samples, so the output is a sample late, as the prototype's)"""
    to_buf(p, L, 4, HIST)
    ld(p, 0, "p")
    ld(p, 1, "off")
    p.fop(1, 1, "+", 0)
    p.fconst(6, 1.0)
    p.if_(1, "GE", 6, lambda: p.fop(1, 1, "-", 6))
    ld(p, 2, "dt")
    ld(p, 3, "ddt")
    ld(p, 4, "last")
    ld(p, 5, "idt")
    if pulse:
        p.fconst(8, 0.0)
    else:
        ld(p, 9, "b")
        p.fop(8, 9, "+", 6)                      # 1 + b

    def one():
        p.fop(2, 2, "+", 3)
        p.fconst(10, 0.0)                        # this sample's corrections; F4 is the last sample

        def edge(ph, up):
            p.fop(ph, ph, "+", 2)

            def wrap():
                p.fop(ph, ph, "-", 6)
                p.fop(11, ph, "*", 5)            # x, 0..1 of a sample ago
                p.fop(11, 11, "MIN", 6)
                p.fop(13, 11, "*", 11)
                p.fop(11, 6, "-", 11)
                p.fop(11, 11, "*", 11)
                if not pulse:                    # each saw falls by 1 (two at half level): x^2 / 2
                    p.fconst(12, 0.5)
                    p.fop(13, 13, "*", 12)
                    p.fop(11, 11, "*", 12)
                p.fop(10, 10, "-" if up else "+", 11)
                p.fop(4, 4, "+" if up else "-", 13)
            p.if_(ph, "GE", 6, wrap)
        edge(0, pulse)
        edge(1, False)
        p.stpost(4, 4)
        if pulse:
            p.fop(4, 10, "-", 6)
            p.if_(1, "GE", 0, lambda: p.fop(4, 10, "+", 6))
        else:
            for ph, t in ((0, 11), (1, 13)):
                p.fop(t, 9, "*", ph)
                p.fop(t, 8, "-", t)
                p.fop(t, t, "*", ph)
            p.fop(4, 11, "+", 13)
            p.fop(4, 4, "-", 6)
            p.fop(4, 4, "+", 10)
    p.loop_r(15, NB, one)
    st(p, "p", 0)
    st(p, "last", 4)


def silence(p: Prog, L: Layout) -> None:
    to_buf(p, L, 4, HIST)
    p.fconst(0, 0.0)
    p.loop_r(15, NB, lambda: p.stpost(4, 0))
    st(p, "last", 0)


def tanh_c(p: Prog) -> None:
    """the constants tanh keeps in registers: F3 945, F4 -T, F5 2, R6 the reciprocal's seed, F7 T"""
    p.fconst(3, 945.0)
    p.fconst(4, -TANH_T)
    p.fconst(5, 2.0)
    p.iconst(6, RSEED)
    p.fconst(7, TANH_T)


def tanh(p: Prog) -> None:
    """F8 = tanh F8 (vasynth.dsp.tanh: x (945 + x2 (105 + x2)) / (945 + x2 (420 + 15 x2)), held to +-T).
    Clobbers F9..F14."""
    p.fop(8, 8, "MIN", 7)
    p.fop(8, 8, "MAX", 4)
    p.fop(9, 8, "*", 8)
    p.fconst(12, 105.0)
    p.fop(10, 9, "+", 12)
    p.fop(10, 10, "*", 9)
    p.fop(10, 10, "+", 3)
    p.fop(10, 10, "*", 8)
    p.fconst(12, 15.0)
    p.fop(11, 9, "*", 12)
    p.fconst(12, 420.0)
    p.fop(11, 11, "+", 12)
    p.fop(11, 11, "*", 9)
    p.fop(11, 11, "+", 3)
    p.iop(13, 6, "-", 11)
    for _ in range(2):
        p.fop(14, 11, "*", 13)
        p.fop(14, 5, "-", 14)
        p.fop(13, 13, "*", 14)
    p.fop(8, 10, "*", 13)


def ladder(p: Prog, L: Layout) -> None:
    """AC coupling, the level, vasynth.ladder.Ladder.step and the DC block, the buffer in place"""
    to_buf(p, L, 4, HIST)
    tanh_c(p)

    def highpass(x, y, r):
        """F8 = F8 - x + r y (vasynth.voice's two one-pole high passes)"""
        ld(p, 9, x)
        ld(p, 10, y)
        st(p, x, 8)
        p.fconst(12, r)
        p.fop(10, 10, "*", 12)
        p.fop(8, 8, "-", 9)
        p.fop(8, 8, "+", 10)
        st(p, y, 8)

    def one():
        ld(p, 0, "g")
        ld(p, 9, "dg")
        p.fop(0, 0, "+", 9)
        st(p, "g", 0)
        p.ldi(8, 0, 4)
        highpass("hx", "hy", HP_R)
        ld(p, 9, "lvl")
        p.fop(8, 8, "*", 9)
        ld(p, 9, "k")
        ld(p, 10, "fb")
        p.fop(9, 9, "*", 10)
        p.fop(8, 8, "-", 9)
        ld(p, 13, "seed")
        lcg(p)
        st(p, "seed", 13)
        p.iconst(12, 0)
        p.float_(9, 13, 12)
        p.fconst(12, THN)
        p.fop(9, 9, "*", 12)
        p.fop(8, 8, "+", 9)
        tanh(p)
        for i in range(4):
            p.fpass(1, 8)
            ld(p, 9, f"t{i}")
            ld(p, 8, f"s{i}")
            p.fop(1, 1, "-", 9)
            ld(p, 10, f"m{i}")
            p.fop(1, 1, "*", 0)
            p.fop(1, 1, "*", 10)
            p.fop(8, 8, "+", 1)
            st(p, f"s{i}", 8)
            if i == 3:
                p.fpass(2, 8)
            tanh(p)
            st(p, f"t{i}", 8)
        ld(p, 9, "s3p")
        p.fop(9, 9, "+", 2)
        st(p, "s3p", 2)
        p.fconst(12, 0.5)
        p.fop(9, 9, "*", 12)
        st(p, "fb", 9)
        ld(p, 9, "outk")
        p.fop(8, 2, "*", 9)
        highpass("dx", "dy", DC_R)
        p.stpost(4, 8)
    p.loop_r(15, NB, one)


def decimate(p: Prog, L: Layout) -> None:
    """96 -> 48 kHz into the track's buffer: output m's newest sample is the block's 2m"""
    ld(p, 9, "t")
    p.lsh(12, 9, 2)
    p.iconst(11, PP.BUFFERS)
    p.iop(12, 11, "+", 12)
    p.seti(1, 12)
    p.ldi(0, 0, 1)
    p.seti(4, 0, "the track's buffer")
    to_buf(p, L, 0, HIST)
    p.iconst(8, L.buf + 4 * HIST)

    def one():
        p.ldi(0, -23, 0)
        p.fconst(12, HB[12] * OUT)
        p.fop(0, 0, "*", 12)
        for j in range(12):
            p.ldi(1, -2 * j, 0)
            p.ldi(2, -(46 - 2 * j), 0)
            p.fop(1, 1, "+", 2)
            p.fconst(12, HB[j] * OUT)
            p.fop(1, 1, "*", 12)
            p.fop(0, 0, "+", 1)
        p.iconst(12, 8)
        p.iop(8, 8, "+", 12)
        p.seti(0, 8)
        p.stpost(4, 0)
    p.loop_r(15, BLOCK, one)


def zero_out(p: Prog) -> None:
    """the track's buffer silent"""
    ld(p, 9, "t")
    p.lsh(12, 9, 2)
    p.iconst(11, PP.BUFFERS)
    p.iop(12, 11, "+", 12)
    p.seti(1, 12)
    p.ldi(0, 0, 1)
    p.seti(4, 0)
    p.fconst(1, 0.0)
    p.loop_r(15, BLOCK, lambda: p.stpost(4, 1))


def copy(p: Prog, src: int, dst: int, n: int) -> None:
    """N words from *I(src) to *I(dst), both moved on. Clobbers R0, R15."""
    p.loop_r(15, n, lambda: (p.ldpost(0, src), p.stpost(dst, 0)))


def voice(p: Prog, L: Layout) -> None:
    """slot C['t']'s block"""
    p.iconst(0, L.scratch)
    p.seti(3, 0, "I3: the block's words")
    p.ld(9, L.t)
    p.lsh(12, 9, 9)
    assert STRIDE == 512
    p.iconst(11, L.state)
    p.iop(12, 11, "+", 12)
    p.st(L.scratch + 4 * W["sbase"], 12)
    PP.t146(p, 10, 9)
    p.st(L.scratch + 4 * W["k146"], 10)
    p.ld(0, PP.TRIG_WORD)
    p.lsh(0, 0, -16)
    p.iconst(1, 1)
    PP._shift_by(p, 1, 9)
    p.iop(0, 0, "AND", 1)
    p.st(L.scratch + 4 * W["trig"], 0)
    # resting: silent since its AMP closed (PERC's entry counts) or stolen, and no note now
    p.lsh(12, 9, 2)
    p.iconst(11, PP.MNM_SCRATCH + PP.RESTS_OFF)
    p.iop(12, 11, "+", 12)
    p.seti(1, 12)
    p.iconst(2, 0)
    p.ldi(4, 0, 1)
    p.iconst(12, PP.MNM_QUIET_BLOCKS)
    p.if_(4, "GE", 12, lambda: p.ifz(0, "EQ", lambda: p.iconst(2, 1)), kind="i")
    p.ifz(2, "NE", lambda: zero_out(p), lambda: _play(p, L))


def _play(p: Prog, L: Layout) -> None:
    # I2 and I4 step through memory: never I0, I3 or I5, whose buffer lengths are stock's
    def ends(state_reg, scratch_reg, words):
        ld(p, 0, "sbase")
        if words:
            p.iconst(12, 4 * NS)
            p.iop(0, 12, "+", 0)
            p.iconst(1, L.buf + words[0])
        else:
            p.iconst(1, L.scratch)
        p.seti(state_reg, 0)
        p.seti(scratch_reg, 1)
    ends(2, 4, None)
    copy(p, 2, 4, NS)
    ends(2, 4, (0,))
    copy(p, 2, 4, HIST)
    ld(p, 0, "magic")
    p.iconst(12, MAGIC)

    def fresh():
        init(p)
        to_buf(p, L, 4, 0)
        p.fconst(1, 0.0)
        p.loop_r(15, HIST, lambda: p.stpost(4, 1))
    p.if_(0, "NE", 12, fresh, kind="i")
    ld(p, 0, "trig")
    p.ifz(0, "NE", lambda: note_on(p))
    controls(p)
    ld(p, 8, "wav")
    p.ifz(8, "EQ", lambda: oscillator(p, L, False),
          lambda: (p.iconst(12, 1), p.if_(8, "EQ", 12, lambda: oscillator(p, L, True), lambda: silence(p, L), kind="i")))
    ld(p, 0, "ndt")
    st(p, "dt", 0)
    ladder(p, L)
    decimate(p, L)
    # a state gone non-finite or past 2^20 (its bits above 0x49800000) starts again, silent this block
    p.iconst(1, 0x7FFFFFFF)
    p.iconst(2, 0)
    for n in ("s0", "s1", "s2", "s3", "hy", "dy", "p", "last"):
        ld(p, 0, n)
        p.iop(0, 0, "AND", 1)
        p.iop(2, 2, "MAX", 0)
    p.iconst(12, 0x49800000)
    p.if_(2, "GE", 12, lambda: (p.iconst(0, 0), st(p, "magic", 0), zero_out(p)), kind="i")
    ends(4, 2, None)
    copy(p, 2, 4, NS)
    ends(4, 2, (4 * NB,))
    copy(p, 2, 4, HIST)


def off(p: Prog, L: Layout) -> None:
    """a slot on another machine: the next VA note on it starts clean"""
    p.ld(9, L.t)
    p.lsh(12, 9, 9)
    p.iconst(11, L.state)
    p.iop(12, 11, "+", 12)
    p.seti(1, 12)
    p.iconst(0, 0)
    p.sti(W["magic"], 1, 0)


def layout() -> Layout:
    """where the build puts it (dnfw.waverider.dsp)"""
    from ..waverider import dsp
    end = dsp.VA_STATE_L2 + 16 * STRIDE
    assert end + 0x44 <= dsp.VA_STATE_L2 + dsp.VA_STATE_BYTES and dsp.VA_SCRATCH_DM + SCRATCH_BYTES <= dsp.REGION[1]
    return Layout(state=dsp.VA_STATE_L2, scratch=dsp.VA_SCRATCH_DM, cost=end, order_i=end + 0x40)


def program(L: Layout, next_sw: int, prefix: str = "va") -> str:
    """va.asm: entered by smp.asm's tail; on to NEXT_SW (the shared tail, which restores the registers)"""
    from ..perc import guard as G
    p = Prog("emit", prefix=prefix)
    p.raw("// va.asm -- the VA synth, machine type 18 (docs: notes/VA-ON-T18.md; a sound test: one oscillator and")
    p.raw("// the ladder). GENERATED by scripts/gen_va_asm.py from dnfw.va.program (one program for this text and")
    p.raw("// its model); do not edit by hand.")
    p.raw("")
    p.raw(".SECTION/PM seg_pmco;")
    p.raw("")
    p.raw(".GLOBAL wr_va.;")
    p.raw("wr_va.:")
    p.iconst(0, 0)
    p.st(L.order_i, 0)
    top, nxt, other = p.label("slot"), p.label("next"), p.label("other")
    p.place(top)
    PP.order_slot(p, L.order_i)
    p.st(L.t, 9)
    PP.raw_type(p, 2)
    p.iconst(12, TYPE)
    p.e("COMP(R2, R12);")
    p.jump("NE", other)
    G.around(p, L.t, L.cost, PP.BUFFERS, lambda: voice(p, L), rests=PP.MNM_SCRATCH + PP.RESTS_OFF,
             rest_blocks=PP.MNM_QUIET_BLOCKS, strikes=PP.MNM_SCRATCH + PP.STRIKES_OFF, steal_at=PP.STEAL_STRIKES,
             limit=G.LIMIT_PERC, floor=FLOOR)
    p.jump("", nxt)
    p.place(other)
    off(p, L)
    p.place(nxt)
    p.ld(0, L.order_i)
    p.iconst(12, 1)
    p.iop(0, 12, "+", 0)
    p.st(L.order_i, 0)
    p.iconst(12, 16)
    p.e("COMP(R0, R12);")
    p.jump("LT", top)
    G.end_mark(p)
    p.e(f"JUMP {next_sw:#x};", "ping.asm's wr_ping, the shared tail")
    p.emit_subs()
    p.raw(".wr_va..end:")
    p.raw("      .type wr_va.,STT_FUNC;")
    return p.text()


def run_voice(L: Layout, read, t: int, mem: Mem | None = None):
    """the model: slot T's block on memory READ (and MEM's earlier writes). -> (Prog, mem)"""
    mem = mem or Mem(read)
    mem.put(L.t, t)
    p = Prog("run", mem=mem)
    voice(p, L)
    return p, mem
