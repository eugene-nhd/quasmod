"""The VA synth's DSP program (machine type 18), in PERC's two-backend DSL (dnfw.perc.dsl): the same calls
are the SHARC assembly and, run in Python, its exact model.

All 40 controls (2026-12-14): two oscillators (SAW TPUL PULS TRI FDB), their subs, PWM, sync, AM, noise, bend, slide,
drift, the ladder with its envelope, and its drive. The reference is the prototype, synth-model
(vasynth.voice with port=True).

Where it runs: a chained L2 program as De-Pattern's FASCIA (54e78434): smp.asm's tail jumps to wr_va, which
walks the slots newest first (perc.program ORDER), renders each slot whose frame type is 18 under the frame
guard, and jumps on to the shared tail at PING_SW. A voice rests, is struck and is stolen by the same words as
PERC's (RESTS_OFF, STRIKES_OFF), which PERC's entry keeps for every machine of ours.

A block: 32 samples at 48 kHz, rendered at 96 kHz (64) in L1 scratch and halved by the prototype's 47-tap
halfband (its odd taps are zero but the centre). Knobs, envelope and cutoff move once a block; the oscillators'
steps and the ladder's g are ramped across it. The slot's state lives in L2.

One loop plays every wave (`wave`): a cycle is two pieces, 0..d and d..1, each a parabola c0 + q (c1 + q c2), and where
they meet a step and a bend of the line are corrected (polyBLEP, polyBLAMP: two samples, so the output is a sample
late, as the prototype's). SAW with PW's second saw meets at 1 - |PW|, the pulses at their width, TRI at its top. A sub
is such a pulse on its own phase. With sync the loop follows the other oscillator's phase too.

Two voices at a time: each slot's own part (`prep`) leaves its oscillators, noise and state in a lane of the pair's
scratch; when both lanes are full, or no slot is left, `pair` mixes them (AC coupling, levels, AM), runs the ladder (with
the drive, when a lane uses it) and the halfband on both at once (SIMD, loops packed by dnfw.va.kernel) and `finish`
hands each slot its block. A lane's sound does not depend on the other's: the loops with AM and drive give a lane
without them the very bits of those without.

The ladder's signals are held as z = x / sqrt(77), so the prototype's tanh, x (945 + x2 (105 + x2)) / (945 + x2
(420 + 15 x2)), is exactly (sqrt(77) / 15) (z + z (z2 + c) / ((z2 + d1) z2 + d0)): 13 operations.

Against the prototype: the saw's curve is q + b q (1 - q) (its exponential within 5e-4); 1/x is the chip's RECIPS seed
with a Newton step in the loops (2e-5 relative) and a bit-trick seed with three in prep; a TRI whose rise is under two
samples is held at two; drift's noise is uniform, not normal. Slide: the A4 marks a step as sliding; here SLI above 0
glides whenever the note before is still held.
"""
from __future__ import annotations

import functools
import json
import math
import pathlib

from ..perc import program as PP
from ..perc.dsl import Prog, Mem, bits, f32, imm
from . import kernel as K
from . import machines as VM

TYPE = VM.TYPE
BLOCK, OS = 32, 2
NB = BLOCK * OS
RATE = 48000.0
FS = RATE * OS
BDT = BLOCK / RATE
NOTE_OFFSET = 2                                  # header word 2 + 2t: the trig's note << 8 | fine (FASCIA's finding:
                                                 # the note cell is a block late)
VEL_OFFSET = 52                                  # header word 52 + 2t: the trig's velocity << 8 (0x8000dd40[t], 1..127;
# 2026-12-15, Eugene: "let's figure out velocity". Each note's level is velocity / 127, latched at its trig and applied
# to its 32 samples on the way to the track (w0ts's rule for their machines: VEL 100 is 2.1 dB under 127). A word of
# 0 (no velocity sent) plays at full level.
MAGIC = 0x5641_0007                              # a slot whose state is ours
OUT = 1.0                                        # the voice's level on its track (the prototype's)
FLUSH = 30_000                                   # a pair's ladder, halfband and finish, whichever voice waits for it:
                                                 # 2026-12-15, tuned 7 (feedback highpass and saturation, the clip):
                                                 # 16,928 at worst (mix_am, ladder_dr, drive, halfband) by instructions,
                                                 # 28,288 with the chip's stalls (B's: 15,072 / 25,152)
FLOOR = 49_000                                   # a voice's own part (9,100 measured with everything on) and the flush
                                                 # it may bring, a quarter over: the tests' bound on a voice's steps
# 2026-12-19 (vap8: the eighth heavy voice left out): the guard expected max(1.5 x its last block, FLOOR) of a voice, 49,000
# though a voice costs ~6,000 and the pair pass (FLUSH, after it, outside its measured cost) at most 30,000. Now
# max(1.5 x last, OWN) + FLUSH: the same pass is still always covered (FLUSH is the worst pass with the chip's stalls),
# the voice's own part a quarter over its worst (9,100) at least
OWN_FLOOR = 11_400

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
# 2026-12-15, Eugene's "tuned 7" (vasynth.ladder's defaults): the ladder's input level, its feedback's highpass, the
# bass given back, the resonance's curve (x (a + b x) / (c + x), res^0.4's fit), its fade at the top, the cutoff's
# rise around RES 96
KIN = 0.1
HP_G = math.tan(math.pi * 30.0 / FS)
HP_CH, HP_H1, HP_A = 1.0 / (1.0 - HP_G), 1.0 / (1.0 + HP_G), (1.0 - HP_G) / (1.0 + HP_G)
COMP = 0.15
RES_RAT = (0.7117876687940322, 0.3827244911360371, 0.09451215993006927)
R_FULL = 4.3 * 1.04
TOP_HZ = 20000.0                                 # (f / TOP_HZ)^16
SHIFT = 0.75                                     # octaves, at RES 96, none at 64 and 128
FC_TOP = 0.45 * FS
FBS = 10.0                                       # the feedback's saturation (vasynth.ladder.ZdfLadderPort.FBS)
DIN_SPAN = 6.0 / KIN - 1.0                       # a negative OVR's reach, to B's drive (vasynth.voice.DIN_SPAN)
CLIP = 3.0                                       # the ladder's output, a safety clip far above playing levels
AL = math.sqrt(77.0)                             # the ladder's signals are x / AL
E5 = math.exp(-5.0)
LOG2E = math.log2(math.e)

SUB_LVL = 0.7                                    # vasynth.osc
SUBS = ((0.5, 0.5), (0.25, 0.5), (0.25, 0.25), (2.0 / 3.0, 1.0 / 3.0))      # 1OCT 2OCT 2PUL 5TH: (cycles a cycle, duty)
BELOW1 = 1.0 - 2.0 ** -24

# the slot's words (L2), then the halfband's history. An oscillator's own, a set of each:
OSET = ("p", "last", "dt", "sp", "sl", "st", "lfo", "cv", "do")
OTMP = ("p0", "dt0", "ddt", "ndt", "idt", "kind", "pw", "sync", "mut", "sub", "need", "out")
MISC = ("g", "ev", "stage", "ea", "ev0", "note", "cur", "gl", "gate", "bend", "of1", "of2", "nft", "nh", "nc", "nlp", "rs",
        "w1s", "w1f", "w2s", "w2f", "wfc", "vel", "e2v", "e2st")   # 2026-12-18: ENV2's value, its stage (1 rise, 2 fall)
OWN = ("magic",) + MISC + tuple(n + "1" for n in OSET) + tuple(n + "2" for n in OSET)      # prep's
KL = ("s0", "s1", "s2", "s3", "fb", "dx", "dy", "seed", "m0", "m1", "m2", "m3", "hs")  # the ladder loop's (fb: its last
# v3; hs: the feedback highpass's state)
KM = ("hx1", "hy1", "hx2", "hy2")                # the mix loop's
STATE = OWN + KL + KM
SW = {n: k for k, n in enumerate(STATE)}
NS = len(STATE)
STRIDE = 512
assert 4 * (NS + HIST) <= STRIDE
# the block's words (L1), at DM(k, I3); an oscillator's set is at DM(k, I1) or DM(k, I2) while it is played
TEMPS = ("t", "k146", "sbase", "trig", "goff", "n", "flags", "lane0", "lane1", "cnt",
         "d", "a0", "a1", "a2", "b0", "b1", "b2", "j0", "j1", "g0", "g1", "v0", "m", "dm", "idm", "win",
         "drft", "lfc", "f", "res", "shp", "din", "dout", "sf", "nl", "nA", "nB", "ncf", "hold", "e2d", "e2m")
WORDS = (TEMPS[:26] + ("magic",) + MISC + TEMPS[26:] + tuple(n + "1" for n in OSET + OTMP) + tuple(n + "2" for n in OSET + OTMP))
W = {n: k for k, n in enumerate(WORDS)}
OS_ = {n: k for k, n in enumerate(OSET + OTMP)}  # in a set
assert len(W) == len(WORDS) and set(OWN) <= set(W)
# a lane's words for the loops, each a pair (PEx's, PEy's): the ladder's at DM(2 k - 32, I3), the mix's after them
# (2026-12-15: 37 words; the ladder's loops reach the first 32, the drive's the last 32, from DRIVE_AT)
LW = KL + ("G", "dG", "kc", "kf", "outk", "kh", "ha", "thn", "lca", "lcc", "kb0", "kb1", "fbs", "khq", "dr", "n945",
           "n105", "n420", "n15", "da", "db", "tb", "dry", "wet")
MW = KM + ("ca1", "da1", "ca2", "da2", "nl", "hr")
LOFF = {n: 2 * k - 32 for k, n in enumerate(LW)}
DRIVE_AT = len(LW) - 32
LOFF_D = {n: 2 * (k - DRIVE_AT) - 32 for k, n in enumerate(LW) if k >= DRIVE_AT}
MOFF = {n: 2 * k for k, n in enumerate(MW)}
assert LW.index("n15") < 32 and LW.index("dx") >= DRIVE_AT and len(MW) <= 16
PAIR_AT = (4 * len(WORDS) + 7) & ~7              # the scratch: the words above, the pairs, the buffers, the registers
MIX_AT = PAIR_AT + 8 * len(LW)
BUF_AT = MIX_AT + 8 * len(MW)
O2_AT = BUF_AT + 8 * (HIST + NB)
NZ_AT = O2_AT + 8 * NB
SAVE_AT = NZ_AT + 8 * NB
SCRATCH_BYTES = SAVE_AT + 8 * 16
PAIRS = {n: PAIR_AT + 8 * k for k, n in enumerate(LW)} | {n: MIX_AT + 8 * k for k, n in enumerate(MW)}
F_AM, F_DRIVE = 1, 2                             # `flags`: a waiting lane wants the loop with it


class Layout:
    def __init__(self, state: int, scratch: int, cost: int, order_i: int):
        self.state, self.scratch, self.cost, self.order_i = state, scratch, cost, order_i
        self.offs = order_i + 4                  # 2026-12-20: bit t: slot t's note-off, owed from a block it was left out
        self.t = scratch + 4 * W["t"]
        self.pairs, self.buf = scratch + PAIR_AT, scratch + BUF_AT   # the buffer: HIST old samples, then NB, in pairs
        self.o2, self.nz = scratch + O2_AT, scratch + NZ_AT
        self.n = scratch + 4 * W["n"]            # how many lanes wait
        assert scratch % 8 == 0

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


def neg(p: Prog, d: int, s: int) -> None:
    """Fd = -Fs (d != s)"""
    p.fconst(d, 0.0)
    p.fop(d, d, "-", s)


def fabs(p: Prog, d: int, t: int) -> None:
    """Fd = |Fd|"""
    neg(p, t, d)
    p.fop(d, d, "MAX", t)


def frac1(p: Prog, d: int, t: int = 12) -> None:
    """Fd, 0 .. 2, back into 0 .. 1"""
    p.fconst(t, 1.0)
    p.if_(d, "GE", t, lambda: p.fop(d, d, "-", t))


# -- the panel ------------------------------------------------------------------------------
# 2026-12-18 (vasynth.voice E2_KNOB): ENV2's destinations that are a knob -> their index in DST2 (PIT PIT1 PIT2: pitch())
E2_KNOB = {{"S&H": "NSH"}.get(d, d): k for k, d in enumerate(VM.CHOICES["DST2"]) if not d.startswith("PIT")}
E2_PIT = 48.0                                    # PIT, PIT1, PIT2: semitones at m = 1
assert set(E2_KNOB) <= set(VM.SLOTS) and all(VM.SLOTS[c][3] == 127 and not VM.is_choice(c) for c in E2_KNOB)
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
    if c in E2_KNOB:                             # 2026-12-18: ENV2, when C is its destination: m x the knob's span
        b = -64.0 if c in VM.BIPOLAR else 0.0

        def add():
            ld(p, 12, "e2m")
            kmul(p, 12, float(top), 10)
            p.fop(d, d, "+", 12)
            clamp(p, d, lo + b, lo + top + b, 10)
        ld(p, 10, "e2d")
        p.iconst(12, E2_KNOB[c])
        p.if_(10, "EQ", 12, add, kind="i")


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


def rnd(p: Prog, d: int, mid: float, dev: float) -> None:
    """Fd = MID + DEV x (-1 .. 1), from the seed in R13. Clobbers R12"""
    lcg(p)
    p.iconst(12, -31)
    p.float_(d, 13, 12)
    kmul(p, d, dev)
    if mid:
        kadd(p, d, mid)


def init(p: Prog) -> None:
    """a slot new to the machine (its state at I1): zeros, and this unit's own tolerances (the prototype's ranges,
    numbers from the slot's seed): the saws' curves, the ladder's four stages, the pulses' duty, the free phases.
    R9 the slot"""
    p.iconst(0, 0)
    for k in range(1, NS + HIST):
        p.sti(k, 1, 0)
    p.iconst(0, MAGIC)
    p.sti(SW["magic"], 1, 0)
    p.ipass(13, 9)
    for _ in range(4):
        lcg(p)
    for names, mid, dev in ((("cv1", "cv2"), 0.0825, 0.0425), (("m0", "m1", "m2", "m3"), 1.0, 0.015),
                            (("do1", "do2"), 0.0, 0.01), (("p1", "p2", "lfo1", "lfo2"), 0.5, 0.49)):
        for n in names:
            rnd(p, 8, mid, dev)
            p.sti(SW[n], 1, 8)
    p.sti(SW["seed"], 1, 13)
    for _ in range(3):
        lcg(p)
    p.sti(SW["rs"], 1, 13)
    p.fconst(0, 48.0)
    p.sti(SW["note"], 1, 0)
    p.sti(SW["cur"], 1, 0)
    p.fconst(0, 1.0)
    p.sti(SW["vel"], 1, 0)


def note_on(p: Prog) -> None:
    ld(p, 9, "t")
    p.iop(8, 9, "+", 9)
    PP.half(p, 4, NOTE_OFFSET, 8)
    p.iconst(12, -8)
    p.float_(4, 4, 12)
    st(p, "note", 4)
    # slide: from where the pitch is, if SLI is up and the note before is still held
    knob(p, 5, "SLI")
    ld(p, 8, "gate")
    p.iconst(9, 0)
    p.fconst(12, 0.0)
    p.if_(5, "GT", 12, lambda: p.ipass(9, 8))
    st(p, "gl", 9)
    p.ifz(9, "EQ", lambda: st(p, "cur", 4))

    p.iconst(0, 1)

    def e2_new():                                # 2026-12-18: a new note's ENV2 rises from 0; a legato one leaves it
        p.fconst(5, 0.0)                         # alone, so it keeps falling (va-env2: a legato line never decayed)
        st(p, "e2v", 5)
        st(p, "e2st", 0)                         # (R0 = 1: rising)
    p.ifz(8, "EQ", e2_new)                       # (R8: the gate before this note)
    st(p, "gate", 0)
    st(p, "stage", 0)
    p.fconst(0, 0.0)
    st(p, "ea", 0)
    st(p, "nft", 0)
    ld(p, 0, "ev")
    st(p, "ev0", 0)
    fltr(p, 4, FL_RST)                           # 2026-12-19: RSET on: this trig's attack from 0 ("ea", 0 above: DEL's clock)
    p.fconst(5, 0.0)
    p.if_(4, "GT", 5, lambda: st(p, "ev", 5))
    knob(p, 4, "BND")
    kmul(p, 4, 24.0 / 64.0)
    st(p, "bend", 4)
    # this note's own detune (drift), about normal: two uniforms
    ld(p, 13, "rs")
    ld(p, 6, "drft")
    for n in ("of1", "of2"):
        rnd(p, 4, 0.0, 2.5 * math.sqrt(1.5))
        rnd(p, 5, 0.0, 2.5 * math.sqrt(1.5))
        p.fop(4, 4, "+", 5)
        p.fop(4, 4, "*", 6)
        st(p, n, 4)
    st(p, "rs", 13)
    choice(p, 8, "TRG")

    def retrig():
        p.fconst(0, 0.0)
        for n in ("p1", "p2", "sp1", "sp2"):
            st(p, n, 0)
    p.ifz(8, "NE", retrig)
    # its velocity: velocity / 127, or 1 when none was sent
    ld(p, 9, "t")
    p.iop(8, 9, "+", 9)
    PP.half(p, 4, VEL_OFFSET, 8)
    p.iconst(12, -8)
    p.float_(4, 4, 12)
    kmul(p, 4, 1.0 / 127.0)
    p.fconst(12, 0.0)
    p.if_(4, "EQ", 12, lambda: p.fconst(4, 1.0))
    st(p, "vel", 4)


# -- the block's controls -------------------------------------------------------------------
def slide(p: Prog) -> None:
    """the gliding pitch and the bend, a block on: both by 1 - exp(-4 block / SLI's time)"""
    ld(p, 4, "bend")
    ld(p, 8, "gl")
    p.fconst(12, 0.0)
    p.if_(4, "NE", 12, lambda: p.iconst(8, 1))

    def move():
        knob(p, 4, "SLI")
        p.fconst(12, -math.log2(1000.0) / 127.0)
        p.fop(0, 4, "*", 12)
        kadd(p, 0, math.log2(4.0 * BDT * LOG2E / 0.003))
        exp2(p)
        neg(p, 1, 0)
        p.fpass(0, 1)
        exp2(p)                                  # what is left after a block
        ld(p, 4, "bend")
        p.fop(4, 4, "*", 0)
        p.fpass(5, 4)
        fabs(p, 5, 6)
        p.fconst(12, 1e-4)                       # (a hundredth of a cent: done)
        p.if_(5, "LT", 12, lambda: p.fconst(4, 0.0))
        st(p, "bend", 4)

        def glide():
            ld(p, 4, "cur")
            ld(p, 5, "note")
            p.fop(4, 4, "-", 5)
            p.fop(4, 4, "*", 0)
            p.fop(4, 4, "+", 5)
            st(p, "cur", 4)
        ld(p, 8, "gl")
        p.ifz(8, "NE", glide)
    p.ifz(8, "NE", move)


def drift(p: Prog) -> None:
    """vasynth.voice.OU, five of them: x = a x + b (a number of unit variance)"""
    ld(p, 13, "rs")
    for n, tau in (("w1s", 3.0), ("w1f", 0.08), ("w2s", 3.0), ("w2f", 0.08), ("wfc", 5.0)):
        a = math.exp(-BDT / tau)
        rnd(p, 4, 0.0, math.sqrt(3.0) * math.sqrt(1.0 - a * a))
        ld(p, 5, n)
        kmul(p, 5, a)
        p.fop(4, 4, "+", 5)
        st(p, n, 4)
    st(p, "rs", 13)


def pitch(p: Prog, n: int) -> None:
    """oscillator N's step: 440 x 2^((note + TUN + FIN/64 + bend + drift - 69) / 12) + DET's hertz. SMD in R11"""
    choice(p, 8, "KTRK")                         # 2026-12-18: ON, FIX2 (OSC2 at C3), FIX (both)
    ld(p, 2, "cur")
    if n == 1:
        p.iconst(12, 2)
        p.if_(8, "EQ", 12, lambda: p.fconst(2, 48.0), kind="i")
    else:
        p.ifz(8, "NE", lambda: p.fconst(2, 48.0))
    knob(p, 4, f"TUN{n}")
    p.fop(2, 2, "+", 4)
    knob(p, 4, f"FIN{n}")
    kmul(p, 4, 1.0 / 64.0)
    p.fop(2, 2, "+", 4)

    def e2pit():                                 # ENV2 on PIT or PIT<n>: +- E2_PIT semitones
        ld(p, 4, "e2m")
        kmul(p, 4, E2_PIT)
        p.fop(2, 2, "+", 4)
    ld(p, 10, "e2d")
    p.ifz(10, "EQ", e2pit)
    p.iconst(12, n)
    p.if_(10, "EQ", 12, e2pit, kind="i")
    ld(p, 4, "bend")                             # with sync only the synced one bends
    p.iconst(12, n)
    p.if_(11, "EQ", 12, lambda: p.fconst(4, 0.0), kind="i")
    p.fop(2, 2, "+", 4)
    ld(p, 4, "drft")
    p.fconst(12, 0.0)

    def wander():
        ld(p, 5, f"w{n}s")
        kmul(p, 5, 6.0)
        ld(p, 6, f"w{n}f")
        kmul(p, 6, 1.2)
        p.fop(5, 5, "+", 6)
        p.fop(5, 5, "*", 4)
        ld(p, 6, f"of{n}")
        p.fop(5, 5, "+", 6)
        kmul(p, 5, 0.01)
        p.fop(2, 2, "+", 5)
    p.if_(4, "NE", 12, wander)
    kmul(p, 2, 1.0 / 12.0)
    p.fconst(12, math.log2(440.0 / FS) - 69.0 / 12.0)
    p.fop(0, 2, "+", 12)
    exp2(p)
    p.fpass(2, 0)
    knob(p, 4, f"DET{n}")
    kmul(p, 4, 1.0 / 127.0)
    p.fop(4, 4, "*", 4)
    kmul(p, 4, 8.0 / FS)
    p.fop(2, 2, "+", 4)
    clamp(p, 2, 1e-5, 0.45)
    st(p, f"ndt{n}", 2)
    recip(p, 4, 2, 5)
    st(p, f"idt{n}", 4)
    ld(p, 3, f"dt{n}")
    p.fconst(12, 0.0)
    p.if_(3, "EQ", 12, lambda: p.fpass(3, 2))
    st(p, f"dt0{n}", 3)
    p.fop(2, 2, "-", 3)
    kmul(p, 2, 1.0 / NB)
    st(p, f"ddt{n}", 2)
    ld(p, 0, f"p{n}")
    st(p, f"p0{n}", 0)
    # PW and its LFO, a triangle
    knob(p, 4, f"PW{n}")
    kmul(p, 4, 1.0 / 64.0)
    st(p, f"pw{n}", 4)
    knob(p, 5, f"PWM{n}")
    p.fconst(12, 0.0)

    def pwm():
        kmul(p, 5, 1.0 / 127.0)
        st(p, "f", 5)
        _speed(p, f"SPD{n}", 0.05, 25.0)
        ld(p, 4, f"lfo{n}")
        p.fop(4, 4, "+", 0)
        frac1(p, 4)
        st(p, f"lfo{n}", 4)
        kadd(p, 4, -0.5)
        fabs(p, 4, 5)
        kmul(p, 4, 4.0)
        kadd(p, 4, -1.0)
        ld(p, 5, "f")
        p.fop(4, 4, "*", 5)
        ld(p, 5, f"pw{n}")
        p.fop(4, 4, "+", 5)
        clamp(p, 4, -1.0, 1.0)
        st(p, f"pw{n}", 4)
    p.if_(5, "GT", 12, pwm)
    choice(p, 8, f"WAV{n}")
    st(p, f"kind{n}", 8)
    choice(p, 8, f"SUB{n}")
    st(p, f"sub{n}", 8)


def _speed(p: Prog, c: str, lo: float, hi: float) -> None:
    """F0 = control C's speed (ktime lo..hi hertz) x a block"""
    knob(p, 4, c)
    p.fconst(12, math.log2(hi / lo) / 127.0)
    p.fop(0, 4, "*", 12)
    kadd(p, 0, math.log2(BDT * lo))
    exp2(p)


def stp(p: Prog, name: str, s: int) -> None:
    """the lane's word NAME of the loops' = Rs (I2 the lane's first)"""
    p.sti((PAIRS[name] - PAIR_AT) // 4, 2, s)


def ldp(p: Prog, d: int, name: str) -> None:
    p.ldi(d, (PAIRS[name] - PAIR_AT) // 4, 2)


def controls(p: Prog) -> None:
    """after the note: the pitches, sync, noise, levels, the ladder and its drive"""
    ld(p, 4, "drft")
    p.fconst(12, 0.0)
    p.if_(4, "NE", 12, lambda: drift(p))
    slide(p)
    choice(p, 11, "SMD")
    assert VM.CHOICES["SMD"] == ("OFF", "2>1", "1>2", "METAL")
    st(p, "hold", 11)
    for n in (1, 2):
        pitch(p, n)
        ld(p, 11, "hold")
    # which is synced: by 2 in "1>2" and METAL the first, by 1 in "2>1" and METAL the second; an OFF one is not
    assert VM.CHOICES["WAV1"][:4] == VM.CHOICES["WAV2"][:4] == ("SAW", "TPUL", "PULS", "TRI")
    assert VM.CHOICES["WAV1"][4:] == ("FDB", "OFF") and VM.CHOICES["WAV2"][4:] == ("OFF",)
    p.iconst(0, 0)
    for n in ("sync1", "sync2", "mut1", "mut2"):
        st(p, n, 0)

    def syncs():
        p.iconst(4, 1)
        for n, other in ((1, 2), (2, 1)):
            ld(p, 8, f"kind{n}")
            p.iconst(12, 4)

            def can(n=n, other=other):
                # the master's own number is the mode that does not sync it
                p.iconst(12, n)
                p.if_(11, "NE", 12, lambda: st(p, f"sync{n}", 4), kind="i")
                p.iconst(12, 3)
                p.if_(11, "EQ", 12, lambda: st(p, f"mut{other}", 4), kind="i")
            p.if_(8, "LT", 12, can, kind="i")
    p.ifz(11, "NE", syncs)
    knob(p, 4, "SNC")
    kmul(p, 4, -1.0 / 127.0)
    kadd(p, 4, 1.0)
    st(p, "win", 4)
    # the drive: below 0 into the ladder, above 0 after it
    knob(p, 4, "OVR")
    p.iconst(8, 0)
    st(p, "flags", 8)
    p.fconst(5, 1.0)
    p.fconst(6, 1.0)
    p.fconst(0, 1.0)
    stp(p, "dry", 0)
    p.fconst(0, 0.0)
    for n in ("wet", "da", "db", "tb"):
        stp(p, n, 0)
    p.fconst(7, 0.0)

    def into():
        p.fpass(5, 4)
        kmul(p, 5, -DIN_SPAN / 64.0)             # 2026-12-15: to B's drive at -64, KIN being in din
        p.fpass(2, 5)
        kadd(p, 5, 1.0)
        kmul(p, 2, 0.6)                          # the level given back by B's rule, 1 / (1 + 0.6 (din - 1))
        kadd(p, 2, 1.0)
        recip(p, 6, 2, 3)

    def after():                                 # 2026-12-14: in true units, as the solved ladder's loop
        p.fpass(2, 4)
        kmul(p, 2, 8.0 / 63.0)
        p.fpass(3, 2)
        kadd(p, 2, 1.0)
        stp(p, "da", 2)
        kmul(p, 3, 0.15)
        kadd(p, 3, 1.0)
        recip(p, 0, 3, 1)
        stp(p, "wet", 0)
        p.fconst(0, 0.0)
        stp(p, "dry", 0)
        p.fpass(2, 4)
        kmul(p, 2, 0.2 / 63.0)
        p.fpass(3, 2)
        stp(p, "db", 3)
        p.fop(3, 2, "*", 2)                      # tanh of the bias, 0..0.2
        p.fpass(0, 3)
        kmul(p, 0, 15.0)
        kadd(p, 0, 420.0)
        p.fop(0, 0, "*", 3)
        kadd(p, 0, 945.0)
        recip(p, 1, 0, 8)
        p.fpass(0, 3)
        kadd(p, 0, 105.0)
        p.fop(0, 0, "*", 3)
        kadd(p, 0, 945.0)
        p.fop(0, 0, "*", 2)
        p.fop(0, 0, "*", 1)
        stp(p, "tb", 0)
        p.iconst(8, F_DRIVE)
        st(p, "flags", 8)
    p.if_(4, "LT", 7, into)
    p.if_(4, "GT", 7, after)
    kmul(p, 5, KIN)                              # 2026-12-15: the ladder's input level, in every level and FDB's
    st(p, "din", 5)
    st(p, "dout", 6)
    levels(p)
    cutoff(p)


def levels(p: Prog) -> None:
    """what each oscillator and the noise come in at, AM, and whether an oscillator is heard at all"""
    for n in (1, 2):
        knob(p, 4, f"LEV{n}")
        ld(p, 5, "din")
        p.fop(4, 4, "*", 5)
        kmul(p, 4, 0.005)                        # 2026-12-14: true units (the solved ladder's)
        choice(p, 8, f"AM{n}")
        p.fconst(5, 0.0)

        def am():
            p.fpass(5, 4)
            kmul(p, 5, 0.5 * AL / 15.0)
            kmul(p, 4, 0.5)
            ld(p, 9, "flags")
            p.iconst(12, F_AM)
            p.iop(9, 9, "OR", 12)
            st(p, "flags", 9)
        p.ifz(8, "NE", am)
        stp(p, f"ca{n}", 4)
        stp(p, f"da{n}", 5)
    ld(p, 11, "hold")
    for n, other in ((1, 2), (2, 1)):            # heard: its level, AM of the other one, or METAL's ties
        ldp(p, 4, f"ca{n}")
        ldp(p, 5, f"da{other}")
        p.fop(4, 4, "+", 5)
        p.iconst(9, 0)
        p.fconst(12, 0.0)
        p.if_(4, "GT", 12, lambda: p.iconst(9, 1))
        p.iconst(12, 3)
        p.if_(11, "EQ", 12, lambda: p.iconst(9, 1), kind="i")
        st(p, f"need{n}", 9)
    # noise: its level and fade, how long a value is held, the colour's filter
    knob(p, 4, "NLEV")
    kmul(p, 4, 0.5 / 127.0)
    ld(p, 5, "nft")
    kadd(p, 5, BDT)
    st(p, "nft", 5)
    p.fconst(12, 0.0)
    p.if_(4, "GT", 12, lambda: noise_controls(p))
    ld(p, 5, "din")
    p.fop(4, 4, "*", 5)
    st(p, "nl", 4)
    stp(p, "nl", 4)


def noise_controls(p: Prog) -> None:
    """F4 the noise's level, faded on the way out"""
    st(p, "nl", 4)
    knob(p, 4, "NFAD")
    p.fconst(12, 0.0)

    def fade():
        st(p, "f", 4)
        fabs(p, 4, 5)
        p.fconst(12, 9.0 / 64.0)
        p.fop(0, 4, "*", 12)
        kadd(p, 0, math.log2(LOG2E / 0.01) - 9.0)          # log2 of log2(e) / tau
        exp2(p)
        ld(p, 5, "nft")
        p.fop(5, 5, "*", 0)
        neg(p, 0, 5)
        exp2(p)
        ld(p, 4, "f")
        p.fconst(12, 0.0)
        p.if_(4, "LT", 12, lambda: (p.fconst(12, 1.0), p.fop(0, 12, "-", 0)))
        ld(p, 5, "nl")
        p.fop(5, 5, "*", 0)
        st(p, "nl", 5)
    p.if_(4, "NE", 12, fade)
    knob(p, 4, "NSH")
    kmul(p, 4, -1.0 / 127.0)
    kadd(p, 4, 1.0)
    p.fop(4, 4, "*", 4)
    kmul(p, 4, 400.0)
    p.trunc(8, 4)
    p.inc(8)
    st(p, "hold", 8)
    p.fconst(0, 0.0)
    st(p, "ncf", 0)
    st(p, "nA", 0)
    p.fconst(0, 1.0)
    st(p, "nB", 0)
    knob(p, 4, "NCOL")

    def coef(lg0, per):
        """F2 = 1 - exp(-2 pi f / FS), f = 2^(LG0 + PER x the knob)"""
        p.fconst(12, per)
        p.fop(0, 4, "*", 12)
        kadd(p, 0, lg0 + math.log2(2.0 * math.pi / FS * LOG2E))
        exp2(p)
        neg(p, 1, 0)
        p.fpass(0, 1)
        exp2(p)
        p.fconst(12, 1.0)
        p.fop(2, 12, "-", 0)
        st(p, "ncf", 2)

    def dark():
        coef(math.log2(20000.0), 9.0 / 64.0)
        # 0.6 sqrt((2 - c) / c): the level the filter takes away
        recip(p, 4, 2, 5)
        p.fconst(12, 2.0)
        p.fop(2, 12, "-", 2)
        p.fop(2, 2, "*", 4)
        p.iconst(12, 0x5F375A86)
        p.lsh(4, 2, -1)
        p.iop(4, 12, "-", 4)
        p.fpass(3, 2)
        kmul(p, 3, 0.5)
        for _ in range(3):
            p.fop(5, 4, "*", 4)
            p.fop(5, 5, "*", 3)
            p.fconst(12, 1.5)
            p.fop(5, 12, "-", 5)
            p.fop(4, 4, "*", 5)
        p.fop(4, 4, "*", 2)
        kmul(p, 4, 0.6)
        st(p, "nA", 4)
        p.fconst(0, 0.0)
        st(p, "nB", 0)

    def bright():
        coef(math.log2(20.0), 9.5 / 63.0)
        p.fconst(0, -1.0)
        st(p, "nA", 0)
    p.fconst(7, 0.0)
    p.if_(4, "NE", 7, lambda: p.if_(4, "LT", 7, dark, bright))
    ld(p, 4, "nl")


def cutoff(p: Prog) -> None:
    """the ladder's envelope, its cutoff and vasynth.ladder.coeffs"""
    if USE_DN2_FENV:
        envelope(p)                              # (the DN2's: its own stage, every block)
    else:
        ld(p, 8, "stage")
        p.ifz(8, "NE", lambda: envelope(p))
    knob(p, 4, "FRQ")
    kmul(p, 4, math.log2(1000.0) / 127.0)
    kadd(p, 4, math.log2(20.0))
    st(p, "lfc", 4)
    ld(p, 5, "drft")
    ld(p, 6, "wfc")
    p.fop(5, 5, "*", 6)
    kmul(p, 5, 0.08)
    p.fop(4, 4, "+", 5)
    st(p, "lfc", 4)
    knob(p, 4, "FTRK")
    kmul(p, 4, 1.0 / (32.0 * 12.0))
    ld(p, 5, "cur")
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
    clamp(p, 0, 3.0, math.log2(22000.0))         # 8 .. 22000 Hz
    st(p, "lfc", 0)
    knob(p, 4, "RES")
    st(p, "res", 4)
    # 2026-12-15 (tuned 7, vasynth.ladder.zdf_coeffs): the cutoff up to SHIFT octaves higher around RES 96
    p.fpass(5, 4)
    kadd(p, 5, -96.0)
    kmul(p, 5, 1.0 / 32.0)
    p.fop(5, 5, "*", 5)
    p.fconst(6, 1.0)
    p.fop(5, 6, "-", 5)
    p.fconst(6, 0.0)
    p.fop(5, 5, "MAX", 6)
    kmul(p, 5, SHIFT)
    ld(p, 0, "lfc")
    p.fop(0, 0, "+", 5)
    exp2(p)
    p.fconst(12, FC_TOP)
    p.fop(0, 0, "MIN", 12)
    st(p, "f", 0)
    # r0 = R_FULL x (a + b x) / (c + x), x = RES / 127; r = r0 / (1 + (f / TOP_HZ)^16)
    ld(p, 5, "res")
    kmul(p, 5, 1.0 / 127.0)
    p.fpass(6, 5)
    kmul(p, 6, RES_RAT[1])
    kadd(p, 6, RES_RAT[0])
    p.fop(6, 6, "*", 5)
    kadd(p, 5, RES_RAT[2])
    recip(p, 8, 5, 9)
    p.fop(6, 6, "*", 8)
    kmul(p, 6, R_FULL)                           # r0
    ld(p, 7, "f")
    kmul(p, 7, 1.0 / TOP_HZ)
    for _ in range(4):
        p.fop(7, 7, "*", 7)
    kadd(p, 7, 1.0)
    recip(p, 8, 7, 9)
    p.fop(5, 6, "*", 8)                          # r
    p.fpass(7, 5)
    kmul(p, 7, HP_CH)
    stp(p, "kc", 7)
    p.fpass(7, 5)
    kmul(p, 7, HP_H1)
    stp(p, "kh", 7)
    # outk = dout / KIN (1 + r) (1 + COMP r0) / (1 + r0): the bass given back, and the open level r0 would leave
    p.fpass(7, 6)
    kadd(p, 7, 1.0)
    recip(p, 8, 7, 9)
    kmul(p, 6, COMP)
    kadd(p, 6, 1.0)
    p.fop(6, 6, "*", 8)
    kadd(p, 5, 1.0)
    p.fop(5, 5, "*", 6)
    ld(p, 6, "dout")
    p.fop(5, 5, "*", 6)
    kmul(p, 5, 1.0 / KIN)
    stp(p, "outk", 5)
    # FDB: the ladder's last output, highpassed (before the drive) in the first oscillator's place, doubled
    p.fconst(6, 0.0)
    ld(p, 8, "kind1")
    p.iconst(12, 4)

    def fdb():
        knob(p, 6, "LEV1")
        ld(p, 7, "din")
        p.fop(6, 6, "*", 7)
        kmul(p, 6, 0.01)
        p.fop(6, 6, "*", 5)
    p.if_(8, "EQ", 12, fdb, kind="i")
    stp(p, "kf", 6)
    # G = tan(pi f / FS) up to 0.45 FS (x 1.41): tan's [5/4] Pade at the half angle (at most 0.71), then 2 t / (1 - t^2)
    ld(p, 2, "f")
    kmul(p, 2, 0.5 * math.pi / FS)
    p.fop(4, 2, "*", 2)
    p.fpass(7, 4)
    kadd(p, 7, -105.0)
    p.fop(7, 7, "*", 4)
    kadd(p, 7, 945.0)
    p.fop(7, 7, "*", 2)
    p.fpass(8, 4)
    kmul(p, 8, 15.0)
    kadd(p, 8, -420.0)
    p.fop(8, 8, "*", 4)
    kadd(p, 8, 945.0)
    recip(p, 9, 8, 10)
    p.fop(2, 7, "*", 9)                          # t
    p.fop(4, 2, "*", 2)
    p.fconst(7, 1.0)
    p.fop(7, 7, "-", 4)
    recip(p, 9, 7, 10)
    p.fop(2, 2, "+", 2)
    p.fop(2, 2, "*", 9)                          # G
    ld(p, 3, "g")
    p.fconst(12, 0.0)
    p.if_(3, "EQ", 12, lambda: p.fpass(3, 2))
    st(p, "g", 2)                                # where this block's ramp ends
    p.fop(2, 2, "-", 3)
    kmul(p, 2, 1.0 / NB)
    stp(p, "dG", 2)
    stp(p, "G", 3)


def _rate(p: Prog, c: str, lo: float, hi: float) -> None:
    """F0 = the part of control C's time (ktime lo..hi seconds) a block is"""
    knob(p, 4, c)
    p.fconst(12, -math.log2(hi / lo) / 127.0)
    p.fop(0, 4, "*", 12)
    kadd(p, 0, math.log2(BDT / lo))
    exp2(p)


# 2026-12-15 (Eugene: "lets try having ladder use fltr envelope"): the ladder follows the DN2 FLTR page's envelope (its
# ATK DEC SUS REL, frame slots 71..74), as the A4's ENVF moves both its filters; DEP stays the ladder's amount. Our own
# ATK DEC SHP are no longer read (3 slots for later). vasynth.env.FltrEnv, its closed forms (stock's AMP law, measured)
FL_ATK, FL_DEC, FL_SUS, FL_REL = 71, 72, 73, 74
FL_DEL, FL_RST = 70, 75                         # 2026-12-19: the FLTR page's DEL and RSET
from .machines import TAU_Q, TAU_KNEE, TAU_SLOPE, TAU_AT_KNEE, ATK_A, ATK_B, FALL_UNDER   # noqa: E402 (the times' laws)


def fltr(p: Prog, d: int, slot: int) -> None:
    """Fd = the FLTR page's control in frame SLOT, 0..127 with its fraction. Clobbers R0, R1, R10, R12, I1"""
    ld(p, 10, "k146")
    PP.half(p, d, 168 + 2 * slot, 10)
    p.iconst(12, -8)
    p.float_(d, d, 12)
    clamp(p, d, 0.0, 127.0)


def _under(p: Prog) -> None:
    """F5 = (F5 + FALL_UNDER) F0 - FALL_UNDER, stopped at 0 (2026-12-18: the DN2's FLTR fall, aimed below 0). Clobbers R12, F6"""
    kadd(p, 5, FALL_UNDER)
    p.fop(5, 5, "*", 0)
    kadd(p, 5, -FALL_UNDER)
    p.fconst(6, 0.0)
    p.fop(5, 5, "MAX", 6)


def _fall(p: Prog, slot: int) -> None:
    """F0 = a block's factor exp(-BDT / tau) for the FLTR control in SLOT (vasynth.env.fltr_tau)"""
    fltr(p, 4, slot)
    _fall_f4(p)


def _fall_f4(p: Prog) -> None:
    """F0 = a block's factor exp(-BDT / tau) for the time knob (0..127) in F4. Clobbers R12"""
    p.fconst(12, TAU_KNEE)

    def low():
        p.fconst(0, TAU_Q[2])
        p.fop(0, 0, "*", 4)
        kadd(p, 0, TAU_Q[1])
        p.fop(0, 0, "*", 4)
        kadd(p, 0, TAU_Q[0])

    def high():
        p.fpass(0, 4)
        kadd(p, 0, -TAU_KNEE)
        kmul(p, 0, TAU_SLOPE)
        kadd(p, 0, TAU_AT_KNEE)
    p.if_(4, "LE", 12, low, high)
    kmul(p, 0, -1.0)
    exp2(p)                                      # 1 / tau
    kmul(p, 0, -BDT * LOG2E)
    exp2(p)


# 2026-12-19: the DN2's own FLTR envelope (its firmware, notes/VA-ON-T18.md): stock code keeps one 0x30-byte record a
# track at DM 0x2502a0 + 0x30 t, its word 6 minus the level (-1 full), every track's, ours too. The ladder reads it, so it
# follows the FLTR page exactly (DEL, RSET, the trig, the attack's line, decay to SUS, release); DEP stays ours.
# The three tables its knobs index (vasynth.env.Dn2Env), for ENV2: attack, decay / release, delay
DN2_FENV, DN2_FENV_STRIDE, DN2_FENV_V = 0x2502A0, 0x30, 6
DN2_ATTACK, DN2_FALL, DN2_DELAY = 0x26AD80, 0x26AF80, 0x26B180
USE_DN2_FENV = True                              # False: envelope_own (our copy of it)


def envelope(p: Prog) -> None:
    """ev = the DN2's FLTR envelope's level on this track (vasynth.env.Dn2Env). Clobbers R0, R12, R13, I1"""
    if not USE_DN2_FENV:
        envelope_own(p)
        return
    ld(p, 9, "t")
    p.lsh(12, 9, 5)
    p.lsh(13, 9, 4)
    p.iop(12, 12, "+", 13)                       # 48 t
    p.iconst(13, DN2_FENV + 4 * DN2_FENV_V)
    p.iop(0, 12, "+", 13)
    p.seti(1, 0)
    p.ldi(5, 0, 1)
    kmul(p, 5, -1.0)
    st(p, "ev", 5)


def dn2_table(p: Prog, d: int, base: int, x: int) -> None:
    """Fd = the DN2 table at BASE's entry for the knob in Fx (0..127, to the nearest). Clobbers Fx, R0, R12, I1"""
    clamp(p, x, 0.0, 127.0)
    kadd(p, x, 0.5)
    p.trunc(0, x)
    p.lsh(0, 0, 2)
    p.iconst(12, base)
    p.iop(0, 12, "+", 0)
    p.seti(1, 0)
    p.ldi(d, 0, 1)


def envelope_own(p: Prog) -> None:
    """(kept to switch back: our own copy, before 2026-12-19) vasynth.env.FltrEnv.advance: stage 1 rises (a line) to 1, 2 falls to SUS, 3 (let go) falls to 0"""
    def rise():
        fltr(p, 4, FL_DEL)                       # 2026-12-19: DEL (its law: the attack's [Guessing]): the attack waits
        p.fconst(5, ATK_B)
        p.fop(5, 5, "*", 4)
        kadd(p, 5, ATK_A)
        p.fop(5, 5, "*", 4)
        p.fop(5, 5, "*", 4)
        ld(p, 6, "ea")

        def waiting():
            kadd(p, 6, BDT)
            st(p, "ea", 6)
        p.if_(6, "LT", 5, waiting, attack)

    def attack():
        fltr(p, 4, FL_ATK)
        p.fconst(5, ATK_B)
        p.fop(5, 5, "*", 4)
        kadd(p, 5, ATK_A)
        p.fop(5, 5, "*", 4)
        p.fop(5, 5, "*", 4)                      # the attack's time
        p.fconst(12, BDT)

        def top():
            p.iconst(0, 2)
            st(p, "stage", 0)
            p.fconst(0, 1.0)
            st(p, "ev", 0)

        def going():
            recip(p, 6, 5, 7)
            kmul(p, 6, BDT)
            ld(p, 4, "ev")
            p.fop(4, 4, "+", 6)
            p.fconst(12, 1.0)
            p.if_(4, "GE", 12, top, lambda: st(p, "ev", 4))
        p.if_(5, "LE", 12, top, going)

    def hold():                                  # 2026-12-18: toward SUS - FALL_UNDER (1 - SUS), stopped at SUS
        fltr(p, 4, FL_SUS)
        kmul(p, 4, 1.0 / 127.0)
        p.fpass(6, 4)
        _fall(p, FL_DEC)                         # (F0; F6 kept)
        p.fpass(7, 6)
        kmul(p, 7, 1.0 + FALL_UNDER)
        kadd(p, 7, -FALL_UNDER)                  # the target
        ld(p, 5, "ev")
        p.fop(5, 5, "-", 7)
        p.fop(5, 5, "*", 0)
        p.fop(5, 5, "+", 7)
        p.fop(5, 5, "MAX", 6)
        st(p, "ev", 5)

    def release():                               # toward -FALL_UNDER, stopped at 0
        _fall(p, FL_REL)
        ld(p, 5, "ev")
        _under(p)
        st(p, "ev", 5)
    ld(p, 8, "stage")
    p.iconst(12, 2)
    p.if_(8, "LT", 12, rise, lambda: p.if_(8, "EQ", 12, hold, release, kind="i"), kind="i")


def env2(p: Prog) -> None:
    """2026-12-19, ENV2 on the DN2's FLTR law and tables (vasynth.env.Dn2Env, SUS 0, never let go; it rises from its
    trig's block): stage 1 rises by the attack table's step (ATK2 x 1.27) to 1, then falls by DEC2's factor to 0; then
    e2m = its value x DEP / 64 and e2d its destination (DST2's index)"""
    def rise():
        knob(p, 4, "ATK2")
        kmul(p, 4, 127.0 / 100.0)
        dn2_table(p, 6, DN2_ATTACK, 4)           # -1/N
        ld(p, 4, "e2v")
        p.fop(4, 4, "-", 6)
        p.fconst(12, 1.0)

        def top():
            p.iconst(0, 2)
            st(p, "e2st", 0)
            p.fconst(0, 1.0)
            st(p, "e2v", 0)
        p.if_(4, "GE", 12, top, lambda: st(p, "e2v", 4))

    def fall():
        knob(p, 4, "DEC2")
        dn2_table(p, 6, DN2_FALL, 4)             # -c
        ld(p, 5, "e2v")
        p.fop(5, 5, "*", 6)
        kmul(p, 5, -1.0)
        st(p, "e2v", 5)
    ld(p, 8, "e2st")                             # 0 idle (no note yet), 1 rising (note_on sets it), 2 falling
    p.iconst(12, 1)

    def not_rising():
        p.iconst(12, 2)
        p.if_(8, "EQ", 12, fall, kind="i")
    p.if_(8, "EQ", 12, rise, not_rising, kind="i")
    knob(p, 4, "DEP2")
    kmul(p, 4, 1.0 / 64.0)
    ld(p, 5, "e2v")
    p.fop(4, 4, "*", 5)
    st(p, "e2m", 4)
    choice(p, 8, "DST2")
    st(p, "e2d", 8)


# -- the audio --------------------------------------------------------------------------------
# the steps, in words (PERC saved M0..M4; ping.asm restores them). Never a number in a step, DM(I4, 2): selas writes
# that as DM(2, I4), which does not move the pointer (kernel.text refuses it, test_waverider_dsp holds va.asm to it)
# Decode these with the author's selache (2b26d3b + PR 3, DNFW_SELMAP): 56db7f34b's selmap reads the 16-bit
# DM(Ii, M0..M3) as a 32-bit load and puts "mrf+" in some paired computes. M4 for the common step keeps most clear of it
STEPS = {"M0": 80, "M1": -76, "M4": 2, "M3": 4}


def lane_at(p: Prog, d: int, base: int) -> None:
    """Rd = BASE + the waiting lane's word of a pair. D in R8..R15; clobbers R0"""
    ld(p, 0, "n")
    p.lsh(0, 0, 2)
    p.iconst(d, base)
    p.iop(d, d, "+", 0)


def stpair(p: Prog, i: int, s: int) -> None:
    """DM(Ii, M4) = Rs: store, then on to the lane's next pair"""
    p.e(f"DM(I{i}, M4) = R{s};")
    if p.run:
        p.mem.put(p.i[i], p.r[s])
        p.i[i] += 8


def ldpair(p: Prog, d: int, i: int) -> None:
    p.e(f"R{d} = DM(I{i}, M4);")
    if p.run:
        p.r[d] = p.mem.get(p.i[i])
        p.i[i] += 8


def lo(p: Prog, d: int, name: str, i: int = 1) -> None:
    """Rd = the oscillator's own word NAME (I1), or the other one's (I2)"""
    p.ldi(d, OS_[name], i)


def so(p: Prog, name: str, s: int) -> None:
    p.sti(OS_[name], 1, s)


def zeros(p: Prog, i: int = 4) -> None:
    """NB zeros to the lane at Ii. Clobbers R0, R15"""
    p.iconst(0, 0)
    p.loop_r(15, NB // 8, lambda: [stpair(p, i, 0) for _ in range(8)])


def shape(p: Prog) -> None:
    """vasynth.osc's waves as two pieces: the words d, a0..b2, j0 j1 (half a step up at 0 and at d), g0 g1 (the line's
    bend there over a sample, / 6) and v0, the value at 0. Clobbers R0..R9, R12"""
    def put(**k):
        for n, v in k.items():
            if isinstance(v, float):
                p.fconst(0, v)
                st(p, n, 0)
            else:
                st(p, n, v)

    def saw():
        lo(p, 4, "pw")
        fabs(p, 4, 5)                            # the second saw is this far ahead
        lo(p, 5, "cv")
        p.fpass(6, 5)
        kadd(p, 6, 1.0)
        kmul(p, 6, 2.0)                          # B = 2 (1 + b)
        p.fop(5, 5, "+", 5)                      # C = 2 b:  a saw is -1 + B q - C q^2
        neg(p, 7, 5)
        put(a2=7, b2=7)

        def piece(x):
            """the saw at q and the one at q + F4, halved"""
            p.fop(0, 5, "*", 4)
            p.fop(0, 6, "-", 0)
            st(p, f"{x}1", 0)                    # B - C o
            p.fop(0, 0, "*", 4)
            kmul(p, 0, 0.5)
            kadd(p, 0, -1.0)
            st(p, f"{x}0", 0)
        piece("a")
        p.fconst(12, 1.0)
        p.fop(3, 12, "-", 4)
        p.fconst(12, BELOW1)
        p.fop(3, 3, "MIN", 12)
        st(p, "d", 3)
        kadd(p, 4, -1.0)
        piece("b")
        put(j0=-0.5, j1=-0.5, g0=0.0, g1=0.0)

    def width():
        """F4 = the pulse's width. Never quite shut or full: an edge each way, whatever is left under -48 dB, where
        the prototype mutes"""
        lo(p, 4, "pw")
        kmul(p, 4, 0.5)
        lo(p, 5, "do")
        p.fop(4, 4, "+", 5)
        kadd(p, 4, 0.5)
        clamp(p, 4, PMIN, 1.0 - PMIN)
        st(p, "d", 4)
        put(b0=-1.0, b1=0.0, b2=0.0, a2=0.0, a0=1.0, j0=1.0)

    def puls():
        width()
        put(a1=0.0, j1=-1.0, g0=0.0, g1=0.0)

    def tpul():
        width()
        lo(p, 2, "ndt")
        kmul(p, 2, FS / 5000.0)
        p.fconst(12, 1.0)
        p.fop(2, 2, "MIN", 12)
        kmul(p, 2, -0.35)
        kadd(p, 2, 0.75)                         # s, the top's fall
        p.fpass(3, 2)
        kmul(p, 3, 0.5)
        kadd(p, 3, -1.0)
        st(p, "j1", 3)
        recip(p, 5, 4, 6)
        p.fop(5, 5, "*", 2)
        neg(p, 6, 5)
        st(p, "a1", 6)
        lo(p, 3, "ndt")
        p.fop(5, 5, "*", 3)
        kmul(p, 5, 1.0 / 6.0)
        st(p, "g1", 5)
        neg(p, 6, 5)
        st(p, "g0", 6)

    def tri():
        lo(p, 4, "pw")
        fabs(p, 4, 5)
        kmul(p, 4, -0.5)
        kadd(p, 4, 0.5)
        lo(p, 3, "ndt")
        p.fop(2, 3, "+", 3)
        p.fop(4, 4, "MAX", 2)
        p.fconst(12, 0.5)
        p.fop(4, 4, "MIN", 12)                   # the rise
        st(p, "d", 4)
        recip(p, 5, 4, 6)
        p.fop(5, 5, "+", 5)
        st(p, "a1", 5)                           # 2 / r
        p.fconst(12, 1.0)
        p.fop(7, 12, "-", 4)
        recip(p, 6, 7, 8)
        p.fop(6, 6, "+", 6)                      # 2 / (1 - r)
        p.fop(0, 6, "*", 4)
        kadd(p, 0, 1.0)
        st(p, "b0", 0)
        neg(p, 0, 6)
        st(p, "b1", 0)
        p.fop(5, 5, "+", 6)
        p.fop(5, 5, "*", 3)
        kmul(p, 5, 1.0 / 6.0)
        st(p, "g0", 5)
        neg(p, 0, 5)
        st(p, "g1", 0)
        put(a0=-1.0, a2=0.0, b2=0.0, j0=0.0, j1=0.0)
    lo(p, 8, "kind")
    p.iconst(12, 2)

    def low():
        p.ifz(8, "EQ", saw, tpul)
    p.if_(8, "LT", 12, low, lambda: p.if_(8, "EQ", 12, puls, tri, kind="i"), kind="i")
    ld(p, 4, "a0")                               # the value at 0
    ld(p, 5, "d")
    p.fconst(12, 0.0)
    p.if_(5, "LE", 12, lambda: ld(p, 4, "b0"))
    st(p, "v0", 4)


def piece_at(p: Prog) -> None:
    """F7 F8 F9 and the next meeting F1 for the phase F0"""
    ld(p, 1, "d")
    p.if_(0, "LT", 1, lambda: (ld(p, 7, "a0"), ld(p, 8, "a1"), ld(p, 9, "a2")),
          lambda: (ld(p, 7, "b0"), ld(p, 8, "b1"), ld(p, 9, "b2"), p.fpass(1, 6)))


def edge(p: Prog) -> None:
    """the phase F0 has come to the meeting F1: on to the next piece, and this sample (F10 gathers it) and the last (F4)
    corrected. F5 1/step, F6 1. Clobbers F11..F14"""
    def body():
        def wrap():
            p.fop(0, 0, "-", 6)
            p.fop(11, 0, "*", 5)
            ld(p, 13, "j0")
            ld(p, 14, "g0")
            ld(p, 7, "a0")
            ld(p, 8, "a1")
            ld(p, 9, "a2")
            ld(p, 1, "d")

        def meet():
            p.fop(11, 0, "-", 1)
            p.fop(11, 11, "*", 5)
            ld(p, 13, "j1")
            ld(p, 14, "g1")
            ld(p, 7, "b0")
            ld(p, 8, "b1")
            ld(p, 9, "b2")
            p.fpass(1, 6)
        p.if_(1, "EQ", 6, wrap, meet)
        _fix(p)
    p.call("edge", body)


def _fix(p: Prog) -> None:
    """a step of 2 F13 and a bend of 6 F14, F11 samples ago"""
    p.fop(11, 11, "MIN", 6)
    p.fop(12, 14, "*", 11)
    p.fop(12, 12, "+", 13)
    p.fop(12, 12, "*", 11)
    p.fop(12, 12, "*", 11)
    p.fop(4, 4, "+", 12)
    p.fop(11, 6, "-", 11)
    p.fop(12, 14, "*", 11)
    p.fop(12, 12, "-", 13)
    p.fop(12, 12, "*", 11)
    p.fop(12, 12, "*", 11)
    p.fop(10, 10, "+", 12)


def edges(p: Prog) -> None:
    """at most two meetings in a sample (a step is under half a cycle)"""
    p.if_(0, "GE", 1, lambda: (edge(p), p.if_(0, "GE", 1, lambda: edge(p))))


def wave(p: Prog) -> None:
    """the oscillator at I1, its wave in the words `shape` left: NB samples to its lane"""
    lo(p, 0, "out")
    p.seti(4, 0)
    lo(p, 0, "p0")
    lo(p, 2, "dt0")
    lo(p, 3, "ddt")
    lo(p, 4, "last")
    lo(p, 5, "idt")
    p.fconst(6, 1.0)
    piece_at(p)
    lo(p, 12, "sync")

    def free():
        def one():
            p.fop(2, 2, "+", 3)
            p.fconst(10, 0.0)
            p.fop(0, 0, "+", 2)
            edges(p)
            p.fop(11, 9, "*", 0)
            stpair(p, 4, 4)
            p.fop(11, 11, "+", 8)
            p.fop(4, 7, "+", 10)
            p.fop(11, 11, "*", 0)
            p.fop(4, 4, "+", 11)
        p.loop_r(15, NB, one)

    def synced():
        lo(p, 11, "p0", 2)                       # the master, followed through its own resets
        lo(p, 13, "dt0", 2)
        lo(p, 14, "ddt", 2)

        def one():
            p.fop(13, 13, "+", 14)
            p.fop(2, 2, "+", 3)
            p.fop(11, 11, "+", 13)
            p.fop(0, 0, "+", 2)
            p.fconst(10, 0.0)
            p.if_(11, "GE", 6, lambda: reset(p), lambda: p.if_(0, "GE", 1, lambda: own_wrap(p)))
            p.fop(12, 9, "*", 0)
            stpair(p, 4, 4)
            p.fop(12, 12, "+", 8)
            p.fop(4, 7, "+", 10)
            p.fop(12, 12, "*", 0)
            p.fop(4, 4, "+", 12)
        p.loop_r(15, NB, one)
    p.ifz(12, "EQ", free, synced)
    so(p, "p", 0)
    so(p, "last", 4)


def _tie(p: Prog) -> None:
    """METAL: this one's own wrap (F0 >= 1, not yet taken off) resets the master too: word m, its phase after the sample.
    The word dm its step. Clobbers F11, F12, F14"""
    def wrapped():
        p.fop(14, 0, "-", 6)
        p.fop(14, 14, "*", 5)
        ld(p, 12, "dm")
        p.fop(14, 14, "*", 12)                   # where it would start again
        p.fop(11, 11, "-", 14)                   # where it was as this one wrapped
        frac1(p, 11)
        ld(p, 12, "win")
        p.if_(11, "GE", 12, lambda: st(p, "m", 14))

    def tied():
        p.if_(0, "GE", 6, wrapped)
    lo(p, 12, "mut")
    p.ifz(12, "NE", tied)


def own_wrap(p: Prog) -> None:
    """a synced one meets its next piece, and the master does not wrap. F11 the master, F13 its step"""
    st(p, "m", 11)
    st(p, "dm", 13)
    _tie(p)
    edges(p)
    ld(p, 11, "m")
    ld(p, 13, "dm")
    lo(p, 14, "ddt", 2)


def reset(p: Prog) -> None:
    """the master has wrapped: hard sync within the window (SNC), this one starts again where the wrap was"""
    st(p, "dm", 13)
    p.fop(13, 11, "-", 6)
    st(p, "m", 13)
    lo(p, 12, "idt", 2)
    p.fop(13, 13, "*", 12)                       # how many samples ago the master wrapped
    p.fop(13, 13, "MIN", 6)
    st(p, "idm", 13)
    _tie(p)                                      # (F11: the master's phase before its wrap is taken off)
    ld(p, 13, "idm")
    p.fop(14, 2, "*", 13)                        # the phase it starts from
    p.fop(11, 0, "-", 14)                        # the phase it had got to
    frac1(p, 11)
    ld(p, 12, "win")

    def again():
        p.fop(11, 0, "-", 14)                    # (come round in this very sample, as at a whole ratio: from its end)
        p.fop(11, 11, "MIN", 6)
        ld(p, 12, "d")                           # its value there
        p.if_(11, "LT", 12, lambda: (ld(p, 7, "a0"), ld(p, 8, "a1"), ld(p, 9, "a2")),
              lambda: (ld(p, 7, "b0"), ld(p, 8, "b1"), ld(p, 9, "b2")))
        p.fop(12, 9, "*", 11)
        p.fop(12, 12, "+", 8)
        p.fop(12, 12, "*", 11)
        p.fop(12, 12, "+", 7)
        p.fpass(0, 14)
        ld(p, 14, "v0")
        p.fop(14, 14, "-", 12)
        p.fpass(11, 13)
        p.fconst(12, 0.5)
        p.fop(13, 14, "*", 12)
        p.fconst(14, 0.0)
        _fix(p)
        piece_at(p)
    p.if_(11, "GE", 12, again, lambda: edges(p))
    ld(p, 11, "m")
    ld(p, 13, "dm")
    lo(p, 14, "ddt", 2)


def subosc(p: Prog) -> None:
    """the sub of the oscillator at I1, added to its lane: a pulse on a phase of its own, tied to the oscillator's when it
    is switched on (sync leaves it alone). R8 its number"""
    p.fconst(5, SUBS[0][0])
    p.fconst(6, SUBS[0][1])
    for k in range(1, len(SUBS)):
        p.iconst(12, k + 1)
        p.if_(8, "EQ", 12, lambda k=k: (p.fconst(5, SUBS[k][0]), p.fconst(6, SUBS[k][1])), kind="i")
    st(p, "d", 6)
    p.fconst(0, SUB_LVL)
    st(p, "a0", 0)
    st(p, "j0", 0)
    p.fconst(0, -SUB_LVL)
    st(p, "b0", 0)
    st(p, "j1", 0)
    p.fconst(0, 0.0)
    for n in ("a1", "a2", "b1", "b2", "g0", "g1"):
        st(p, n, 0)
    lo(p, 0, "sp")
    lo(p, 9, "st")
    so(p, "st", 8)
    p.if_(8, "NE", 9, lambda: (lo(p, 0, "p0"), p.fop(0, 0, "*", 5), p.fconst(4, 0.0), so(p, "sl", 4)), kind="i")
    lo(p, 2, "dt0")
    p.fop(2, 2, "*", 5)
    lo(p, 3, "ddt")
    p.fop(3, 3, "*", 5)
    recip(p, 4, 5, 1)
    lo(p, 5, "idt")
    p.fop(5, 5, "*", 4)
    lo(p, 4, "out")
    p.seti(4, 4)
    lo(p, 4, "sl")
    p.fconst(6, 1.0)
    piece_at(p)

    def one():
        p.fop(2, 2, "+", 3)
        p.fconst(10, 0.0)
        p.fop(0, 0, "+", 2)
        edges(p)
        p.ldi(11, 0, 4)
        p.fop(12, 7, "+", 10)
        p.fop(4, 4, "+", 11)
        stpair(p, 4, 4)
        p.fpass(4, 12)
    p.loop_r(15, NB, one)
    so(p, "sp", 0)
    so(p, "sl", 4)


def oscillator(p: Prog) -> None:
    """a pass over the oscillator at I1 (the other one at I2)"""
    def silent():
        lo(p, 0, "out")
        p.seti(4, 0)
        zeros(p)
        so(p, "last", 0)
        lo(p, 4, "dt0")                          # its phase goes on
        kmul(p, 4, float(NB))
        lo(p, 5, "ddt")
        kmul(p, 5, NB * (NB + 1) / 2.0)
        p.fop(4, 4, "+", 5)
        lo(p, 5, "p0")
        p.fop(4, 4, "+", 5)
        p.trunc(8, 4)
        p.iconst(12, 0)
        p.float_(5, 8, 12)
        p.fop(4, 4, "-", 5)
        so(p, "p", 4)

    def heard():
        lo(p, 8, "kind")
        p.iconst(12, 4)
        p.if_(8, "GE", 12, silent, lambda: (shape(p), wave(p)), kind="i")
        lo(p, 8, "sub")
        p.ifz(8, "NE", lambda: subosc(p), lambda: so(p, "st", 8))
    lo(p, 8, "need")
    p.ifz(8, "NE", heard, silent)


def noise(p: Prog, L: Layout) -> None:
    """vasynth.voice's: the ladder's own numbers (a copy of its seed), each held HOLD samples, then the colour"""
    ldp(p, 13, "seed")
    lane_at(p, 12, L.nz)
    p.seti(4, 12)
    ld(p, 4, "nl")
    p.fconst(12, 0.0)

    def some():
        ld(p, 4, "nh")
        ld(p, 8, "nc")
        ld(p, 5, "nlp")
        ld(p, 6, "ncf")
        ld(p, 7, "nA")
        ld(p, 9, "nB")

        def one():
            lcg(p)

            def draw():
                p.iconst(12, -31)
                p.float_(4, 13, 12)
                kmul(p, 4, 0.35 * math.sqrt(3.0))
                ld(p, 8, "hold")
            p.ifz(8, "LE", draw)
            p.fop(10, 4, "-", 5)
            p.dec(8)
            p.fop(10, 10, "*", 6)
            p.fop(11, 4, "*", 9)
            p.fop(5, 5, "+", 10)
            p.fop(10, 5, "*", 7)
            p.fop(10, 10, "+", 11)
            stpair(p, 4, 10)
        p.loop_r(15, NB, one)
        st(p, "nh", 4)
        st(p, "nc", 8)
        st(p, "nlp", 5)
    p.if_(4, "GT", 12, some, lambda: zeros(p))


TANH = {"T": TANH_T / AL, "d1": 28.0 / 77.0, "d0": 63.0 / 5929.0, "c": 882.0 / 5929.0, "two": 2.0, "six": 6.0 / AL,
        "C": TANH_T, "one": 1.0, "clip": CLIP}


def tanh(b: K.Body, z: int) -> int:
    """15 / AL times the prototype's tanh of AL z"""
    z = b.clip(z, b.const("T"))
    q = b.mul(z, z)
    d = b.add(b.mul(b.add(q, b.const("d1")), q), b.const("d0"))
    r = b.recips(d)
    n = b.mul(b.mul(z, b.add(q, b.const("c"))), r)
    return b.add(b.mul(n, b.sub(b.const("two"), b.mul(d, r))), z)


def mix(am: bool = False) -> K.Body:
    """both oscillators AC coupled and at their levels, and the noise, into the first one's place. AM: each by
    ca + da tanh(6 x the other); a lane without it has da 0, and the same bits as the plain loop gives"""
    b = K.Body("mix_am" if am else "mix")

    def w(n):
        return b.ld("w", n)
    h = []
    for n, v in ((1, b.ld("x", 0)), (2, b.ld("y", ("post", "M4", STEPS["M4"])))):
        hy = b.add(b.sub(v, w(f"hx{n}")), b.mul(w("hr"), w(f"hy{n}")))
        b.st("w", f"hx{n}", v)
        b.st("w", f"hy{n}", hy)
        h.append(hy)
    g = [w("ca1"), w("ca2")]
    if am:
        g = [b.add(g[k], b.mul(w(f"da{k + 1}"), tanh(b, b.mul(h[1 - k], b.const("six"))))) for k in (0, 1)]
    s = b.add(b.mul(h[0], g[0]), b.mul(h[1], g[1]))
    b.st("x", ("post", "M4", STEPS["M4"]), b.add(s, b.mul(b.ld("z", ("post", "M4", STEPS["M4"])), w("nl"))))
    return b


def ladder(drive: bool = False) -> K.Body:
    """vasynth.ladder.ZdfLadderPort.step (2026-12-14, Eugene's B), FDB's way back, the drive after it and the DC block: a
    sample of the buffer in place. The loop solved inside the sample: R = 1 / (D + g N) a stage (N/D its tanh's gain,
    tanh's [5/4] Pade of the clipped state), the input's gain exact past the clamp, 6 reciprocals (RECIPS and a Newton step;
    two for the stages'). In true units (the mix's, 2026-12-14); fb holds the last v3. A lane without the drive has dry 1, wet 0 and the same
    bits as the plain loop gives"""
    b = K.Body("ladder_dr" if drive else "ladder")

    def w(n):
        return b.ld("w", n)

    def rcp(d, steps=1):                         # the stages' take two Newton steps: with one, a self-oscillating
        r = b.recips(d)                          # ladder was 32 dB off B (the input's and the solve's need one)
        for _ in range(steps):
            r = b.mul(r, b.sub(b.const("two"), b.mul(d, r)))
        return r

    def nd(v, exact=False):
        vc = b.clip(v, b.const("C"))
        q = b.mul(vc, vc)
        n = b.add(b.mul(b.add(q, w("n105")), q), w("n945"))
        d = b.add(b.mul(b.add(b.mul(q, w("n15")), w("n420")), q), w("n945"))
        if exact:
            n = b.mul(n, b.add(b.mul(vc, v), w("thn")))       # (thn, tiny and above 0, as the ratio's guard)
            d = b.mul(d, b.add(b.mul(v, v), w("thn")))
        return n, d
    g = b.add(w("G"), w("dG"))
    b.st("w", "G", g)
    sd = b.iadd(b.imul(w("seed"), w("lca")), w("lcc"))
    b.st("w", "seed", sd)
    v3o = w("fb")
    dvh = b.sub(v3o, w("hs"))                    # the highpassed feedback, a sample late, (v3 - hs) / (1 - g) ...
    # 2026-12-17: FDB from the highpassed output (v3 - hs): no DC builds in its loop (FDBK KICK latched at the clip)
    xn = b.add(b.add(b.ld("x", 0), b.mul(w("kf"), dvh)), b.mul(b.float(sd), w("thn")))   # the mix's x, KIN in it
    fn, fd = nd(b.mul(dvh, w("fbs")), True)      # ... its saturation's gain q = tanh(FBS w) / (FBS w)
    q = b.mul(fn, rcp(fd))
    b.st("w", "khq", b.mul(w("kh"), q))
    nu, du = nd(b.sub(xn, b.mul(b.mul(w("kc"), q), dvh)), True)
    b.st("w", "fb", xn)                          # held in fb's word until the solve (registers are short)
    be = b.mul(nu, rcp(du))                      # y_(-1) = tu u
    al = None
    kb = []
    for i in range(4):
        old = w(f"s{i}")
        gi = b.mul(w("G"), w(f"m{i}"))
        ni, di = nd(old)
        R = rcp(b.add(di, b.mul(gi, ni)), 2)
        ca = old if al is None else b.add(old, b.mul(gi, al))
        cb = b.mul(gi, be)
        k = b.mul(di, R)
        ka = b.mul(k, ca)
        if i == 3:
            ka3 = ka
        b.st("w", f"s{i}", b.sub(b.add(ka, ka), old))   # s_new = 2 v - s = (2 ka - s) + 2 kb u: its first part now
        kbi = b.mul(k, cb)
        if i < 2:
            b.st("w", f"kb{i}", kbi)              # held in memory until the solve (registers are short)
        elif i == 2:
            b.st("x", 0, kbi)                     # (and the third in the sample's own place, read by now)
        kb.append(kbi)
        nr = b.mul(ni, R)
        al, be = b.mul(nr, ca), b.mul(nr, cb)
    kh = w("khq")                                # the feedback within the sample: h1 (v - hs), r h1 = kh (x q)
    u = b.mul(b.sub(w("fb"), b.mul(kh, b.sub(ka3, w("hs")))), rcp(b.add(b.const("one"), b.mul(kh, kb[3]))))
    for i in range(4):
        t = b.mul(w(f"kb{i}") if i < 2 else b.ld("x", 0) if i == 2 else kb[i], u)
        b.st("w", f"s{i}", b.add(w(f"s{i}"), b.add(t, t)))
        if i == 3:
            v = b.add(ka3, t)
    b.st("w", "fb", v)
    b.st("w", "hs", b.add(v, b.mul(w("ha"), b.sub(w("hs"), v))))   # hs' = v + a (hs - v)
    o = b.clip(b.mul(v, w("outk")), b.const("clip"))
    if drive:                                    # the drive and the DC block follow in their own pass (drive())
        b.st("x", ("post", "M4", STEPS["M4"]), o)
        return b
    dc(b, o)
    return b


def dc(b: K.Body, o: int) -> None:
    """the DC block, into the buffer"""
    def w(n):
        return b.ld("w", n)
    dy = b.add(b.sub(o, w("dx")), b.mul(w("dr"), w("dy")))
    b.st("w", "dx", o)
    b.st("w", "dy", dy)
    b.st("x", ("post", "M4", STEPS["M4"]), dy)


def drive() -> K.Body:
    """2026-12-14: the drive after the solved ladder (ladder_dr leaves its output in the buffer) and the DC block, in
    true units: dsp.tanh as the ladder's (the [5/4] Pade of the clipped value, N/D from the ladder's words)"""
    b = K.Body("drive")

    def w(n):
        return b.ld("w", n)
    o = b.ld("x", 0)
    z = b.add(b.mul(o, w("da")), w("db"))
    zc = b.clip(z, b.const("C"))
    q = b.mul(zc, zc)
    n = b.add(b.mul(b.add(q, w("n105")), q), w("n945"))
    d = b.add(b.mul(b.add(b.mul(q, w("n15")), w("n420")), q), w("n945"))
    r = b.recips(d)
    r = b.mul(r, b.sub(b.const("two"), b.mul(d, r)))
    t = b.mul(b.mul(zc, n), r)
    dc(b, b.add(b.mul(o, w("dry")), b.mul(b.sub(t, w("tb")), w("wet"))))
    return b


HB_PINNED = 8


def halfband() -> K.Body:
    """96 -> 48 kHz, one output into the buffer's start: C at the centre tap's sample, moved on two samples a pass;
    F steps between the four far taps on each side (M0, M1). The first HB_PINNED coefficients stay in registers"""
    b = K.Body("halfband")
    lo = {21 - 2 * k: b.ld("f", 4 + 4 * k) for k in range(3)}      # a tap's distance from the centre: its sample
    lo[23] = b.ld("f", ("post", "M0", STEPS["M0"]))
    hi = {19 + 2 * k: b.ld("f", 4 + 4 * k) for k in range(3)}
    hi[17] = b.ld("f", ("post", "M1", STEPS["M1"]))
    acc = None
    for j in range(12):
        d = 23 - 2 * j
        a, c = (lo[d], hi[d]) if d > 15 else (b.ld("c", -2 * d), b.ld("c", 2 * d))
        h = b.const(f"h{j}") if j < HB_PINNED else b.ld("h", 2 * (j - HB_PINNED))
        t = b.mul(b.add(a, c), h)
        acc = t if acc is None else b.add(acc, t)
    t = b.mul(b.ld("c", ("post", "M3", STEPS["M3"])), b.ld("h", 2 * (12 - HB_PINNED)))
    b.st("o", ("post", "M4", STEPS["M4"]), b.add(acc, t))
    return b


BODIES = {"mix": mix, "mix_am": lambda: mix(True), "ladder": ladder, "ladder_dr": lambda: ladder(True), "drive": drive,
          "halfband": halfband}


@functools.lru_cache(None)
def kernels() -> dict:
    """the committed packings (scripts/gen_va_kernels.py), each held to its body"""
    got = json.loads((pathlib.Path(__file__).parent / "kernels.json").read_text(encoding="utf-8"))
    for n, f in BODIES.items():
        K.check(f(), got[n])
    return got


def packed_loop(p: Prog, name: str, n: int, ptr: dict[str, int], consts: dict[str, float], off=None) -> None:
    """N passes of kernel NAME on both lanes (run mode: on PEx's). PTR: the I registers its pointers are in"""
    body, pk = BODIES[name](), kernels()[name]
    for c, r in pk["pins"].items():
        v = bits(f32(consts[c]))
        p.iconst(r, v, f"{c}, {consts[c]!r}")
        p.e(f"S{r} = {imm(v)};")
    count = ({*range(16)} - {r for comp, mv in pk["code"] for r in [d for _k, d, _a in comp] + ([mv[1]] if mv else [])}
             - {*pk["pins"].values()})
    cnt = max(count)
    p.iconst(cnt, n)
    p.e(f"S{cnt} = {n:#x};")
    p.e("BIT SET MODE1 0x200000;", "both PEs")
    p.e("NOP;")
    p.e("NOP;")
    if p.run:
        K.run(body, n, p.mem, {q: p.i[i] for q, i in ptr.items()}, {c: bits(f32(v)) for c, v in consts.items()}, off)
        p.steps += n * (len(pk["code"]) + 2)
    else:
        top = p.label(name)
        p.place(top)
        for ln in K.text(body, pk, {q: f"I{i}" for q, i in ptr.items()}, off or {}):
            p.e(ln)
        p.e(f"R{cnt} = R{cnt} - 1;")
        p.jump("NE", top)
    p.e("BIT CLR MODE1 0x200000;")
    p.e("NOP;")
    p.e("NOP;")


def _simd_regs(p: Prog, L: Layout, save: bool) -> None:
    """S0..S15 as stock had them: a pair's store or load moves Rk and Sk"""
    p.iconst(0, L.scratch + SAVE_AT)
    p.seti(3, 0)
    p.e("BIT SET MODE1 0x200000;")
    p.e("NOP;")
    p.e("NOP;")
    for k in range(16):
        p.e(f"DM({2 * k}, I3) = R{k};" if save else f"R{k} = DM({2 * k}, I3);")
    p.e("BIT CLR MODE1 0x200000;")
    p.e("NOP;")
    p.e("NOP;")


def track_buffer(p: Prog, i: int) -> None:
    """Ii = slot R9's track buffer. Clobbers R0, R11, R12, I1"""
    p.lsh(12, 9, 2)
    p.iconst(11, PP.BUFFERS)
    p.iop(12, 11, "+", 12)
    p.seti(1, 12)
    p.ldi(0, 0, 1)
    p.seti(i, 0)


def zero_out(p: Prog) -> None:
    """slot R9's track buffer silent"""
    track_buffer(p, 4)
    p.fconst(1, 0.0)
    p.loop_r(15, BLOCK, lambda: p.stpost(4, 1))


def _simd_regs(p: Prog, L: Layout, save: bool) -> None:
    """S0..S15 as stock had them: a pair's store or load moves Rk and Sk"""
    p.iconst(0, L.scratch + SAVE_AT)
    p.seti(3, 0)
    p.e("BIT SET MODE1 0x200000;")
    p.e("NOP;")
    p.e("NOP;")
    for k in range(16):
        p.e(f"DM({2 * k}, I3) = R{k};" if save else f"R{k} = DM({2 * k}, I3);")
    p.e("BIT CLR MODE1 0x200000;")
    p.e("NOP;")
    p.e("NOP;")


def pair(p: Prog, L: Layout) -> None:
    """both lanes' mix, ladder and halfband, each lane's BLOCK outputs left at the buffer's start"""
    _simd_regs(p, L, True)

    def both(name, v):
        """a constant of the loops', in both lanes (I3 at the pairs they are in)"""
        off = MOFF if name in MOFF else LOFF
        p.iconst(0, v)
        p.sti(off[name], 3, 0)
        p.sti(off[name] + 1, 3, 0)

    def chosen(flag, with_, without):
        p.ld(8, L.scratch + 4 * W["flags"])
        p.iconst(12, flag)
        p.iop(8, 8, "AND", 12)
        p.ifz(8, "NE", with_, without)
    p.iconst(0, L.scratch + MIX_AT)
    p.seti(3, 0, "I3: the mix's words")
    both("hr", bits(f32(HP_R)))
    for i, a in ((4, L.buf + 8 * HIST), (1, L.o2), (2, L.nz)):
        p.iconst(0, a)
        p.seti(i, 0)
    at = {"w": 3, "x": 4, "y": 1, "z": 2}
    chosen(F_AM, lambda: packed_loop(p, "mix_am", NB, at, TANH, MOFF), lambda: packed_loop(p, "mix", NB, at, TANH, MOFF))
    p.iconst(0, L.pairs + 4 * 32)
    p.seti(3, 0, "I3: the ladder's words")
    for n, v in (("dr", bits(f32(DC_R))), ("lca", LCG_A), ("lcc", LCG_C), ("thn", bits(f32(THN))),
                 ("n945", bits(f32(945.0))), ("n105", bits(f32(105.0))), ("n420", bits(f32(420.0))),
                 ("n15", bits(f32(15.0))), ("ha", bits(f32(HP_A))), ("fbs", bits(f32(FBS * HP_CH)))):
        both(n, v)
    p.iconst(0, L.buf + 8 * HIST)
    p.seti(4, 0)
    at = {"w": 3, "x": 4}
    def driven():
        packed_loop(p, "ladder_dr", NB, at, TANH, LOFF)
        p.iconst(0, L.buf + 8 * HIST)
        p.seti(4, 0)
        p.iconst(0, L.pairs + 4 * 32 + 8 * DRIVE_AT)
        p.seti(3, 0, "I3: the drive's window of the ladder's words")
        packed_loop(p, "drive", NB, at, TANH, LOFF_D)
    chosen(F_DRIVE, driven, lambda: packed_loop(p, "ladder", NB, at, TANH, LOFF))
    p.iconst(0, L.pairs + 8 * LW.index("G"))
    p.seti(3, 0, "the far coefficients, over words the ladder has done with")
    for j in range(HB_PINNED, 13):
        p.fconst(0, HB[j] * OUT)
        p.sti(2 * (j - HB_PINNED), 3, 0)
        p.sti(2 * (j - HB_PINNED) + 1, 3, 0)
    p.iconst(0, L.buf + 8 * 23)
    p.seti(4, 0, "the centre tap")
    p.iconst(0, L.buf)
    p.seti(1, 0, "the far taps")
    p.seti(2, 0, "the outputs")
    packed_loop(p, "halfband", BLOCK, {"c": 4, "f": 1, "o": 2, "h": 3}, {f"h{j}": HB[j] * OUT for j in range(HB_PINNED)})
    _simd_regs(p, L, False)


def prep(p: Prog, L: Layout) -> None:
    """slot C['t']'s own part of the block: its sound and state left in the waiting lane, unless it rests"""
    p.iconst(0, L.scratch)
    p.seti(3, 0, "I3: the block's words")
    p.ld(9, L.t)
    slot_state(p, 12, L, 0)
    p.st(L.scratch + 4 * W["sbase"], 12)
    PP.t146(p, 10, 9)
    p.st(L.scratch + 4 * W["k146"], 10)
    p.iconst(1, 1)
    PP._shift_by(p, 1, 9)
    p.ld(0, PP.TRIG_WORD + 4)                    # the frame's +36, a bit a voice: note off
    p.ld(2, L.offs)                              # 2026-12-20: or one owed from a block this slot was left out
    p.iop(0, 0, "OR", 2)
    p.iop(0, 0, "AND", 1)
    p.st(L.scratch + 4 * W["goff"], 0)
    p.iop(2, 2, "OR", 1)
    p.iop(2, 2, "-", 1)                          # taken: this block sees it (a new note wins over it, as ever)
    p.st(L.offs, 2)
    from ..perc import guard as G
    p.ld(0, G.TRIG_EFF)                          # its +34, note on; 2026-12-20: or owed (quasmod's owed notes)
    p.lsh(0, 0, -16)
    p.iop(0, 0, "AND", 1)
    p.st(L.scratch + 4 * W["trig"], 0)

    def fresh():                                 # 2026-12-20: a note (an owed one too) clears its rest and strikes;
        for off in (PP.RESTS_OFF, PP.STRIKES_OFF):   # mnm_ages does it for the frame's own triggers only, so an owed
            p.lsh(12, 9, 2)                      # note on a voice stolen while it waited rested again a block later
            p.iconst(11, PP.MNM_SCRATCH + off)
            p.iop(12, 11, "+", 12)
            p.seti(1, 12)
            p.iconst(12, 0)
            p.sti(0, 1, 12)
    p.ifz(0, "NE", fresh)
    # resting: silent since its AMP closed (PERC's entry counts) or stolen, and no note now
    p.lsh(12, 9, 2)
    p.iconst(11, PP.MNM_SCRATCH + PP.RESTS_OFF)
    p.iop(12, 11, "+", 12)
    p.seti(1, 12)
    p.iconst(2, 0)
    p.ldi(4, 0, 1)
    p.iconst(12, PP.MNM_QUIET_BLOCKS)
    p.if_(4, "GE", 12, lambda: p.ifz(0, "EQ", lambda: p.iconst(2, 1)), kind="i")
    if USE_DN2_FENV:                             # 2026-12-19 (Eugene, va-batch2: DEL 40+ often silent): never while the
        p.lsh(12, 9, 5)                          # DN2's FLTR envelope waits (DEL) or rises: the ladder is shut, the
        p.lsh(13, 9, 4)                          # voice quiet, and it would rest before its filter opened
        p.iop(12, 12, "+", 13)
        p.iconst(13, DN2_FENV)
        p.iop(12, 13, "+", 12)
        p.seti(1, 12)
        p.ldi(4, 0, 1)                           # its stage: 3 waiting, 2 rising, 1 decay / sustain, 0 release
        p.iconst(12, 2)
        p.if_(4, "GE", 12, lambda: p.iconst(2, 0), kind="i")

    def rest():
        ld(p, 0, "sbase")                        # (a sound that has died is not one to slide from)
        p.seti(1, 0)
        p.iconst(0, 0)
        p.sti(SW["gate"], 1, 0)
        zero_out(p)
    p.ifz(2, "NE", rest, lambda: _play(p, L))


def owe_off(p: Prog, L: Layout) -> None:
    """2026-12-20: slot L.t left out this block: its note-off this block, if any, kept in OFFS for the block it plays.
    Clobbers R8 to R10."""
    p.ld(9, L.t)
    p.iconst(10, 1)
    PP._shift_by(p, 10, 9)
    p.ld(8, PP.TRIG_WORD + 4)
    p.iop(8, 8, "AND", 10)
    p.ld(9, L.offs)
    p.iop(9, 9, "OR", 8)
    p.st(L.offs, 9)


def slot_state(p: Prog, d: int, L: Layout, word: int) -> None:
    """Rd = slot R9's state from WORD on (D in R8..R15 but 11). Clobbers R11"""
    assert STRIDE == 512
    p.lsh(d, 9, 9)
    p.iconst(11, L.state + 4 * word)
    p.iop(d, 11, "+", d)


def _play(p: Prog, L: Layout) -> None:
    # I1, I2 and I4 step through memory: never I0, I3 or I5, whose buffer lengths are stock's
    ld(p, 0, "sbase")
    p.seti(1, 0)
    p.ldi(0, SW["magic"], 1)
    p.iconst(12, MAGIC)
    p.if_(0, "NE", 12, lambda: init(p), kind="i")
    ld(p, 0, "sbase")
    p.seti(4, 0)
    for n in OWN:
        p.ldpost(0, 4)
        st(p, n, 0)
    lane_at(p, 12, L.pairs)
    p.seti(2, 12, "I2: the lane's words for the loops")
    for n in KL + KM:
        p.ldpost(0, 4)
        stp(p, n, 0)
    lane_at(p, 12, L.buf)
    p.seti(1, 12)
    for _ in range(HIST):
        p.ldpost(0, 4)
        stpair(p, 1, 0)
    p.iconst(0, -1)                              # ENV2 on nothing until env2() (the note's reads)
    st(p, "e2d", 0)
    knob(p, 4, "DRFT")
    kmul(p, 4, 1.0 / 127.0)
    st(p, "drft", 4)
    ld(p, 0, "trig")
    ld(p, 2, "goff")

    def let_go():
        p.iconst(0, 0)
        st(p, "gate", 0)
        ld(p, 8, "stage")                        # the FLTR envelope's release
        p.iconst(0, 3)
        p.ifz(8, "NE", lambda: st(p, "stage", 0))
    p.ifz(0, "NE", lambda: note_on(p), lambda: p.ifz(2, "NE", let_go))
    env2(p)
    knob(p, 4, "DRFT")                           # (ENV2 may move it)
    kmul(p, 4, 1.0 / 127.0)
    st(p, "drft", 4)
    ld(p, 0, "flags")                            # the other lane's, if one waits
    st(p, "cnt", 0)
    controls(p)
    ld(p, 0, "cnt")
    ld(p, 8, "flags")
    ld(p, 9, "n")
    p.ifz(9, "NE", lambda: p.iop(8, 8, "OR", 0))
    st(p, "flags", 8)
    noise(p, L)
    for n, buf in ((1, L.buf + 8 * HIST), (2, L.o2)):
        lane_at(p, 12, buf)
        st(p, f"out{n}", 12)

    # each oscillator in turn at I1, the other at I2: one copy of the code
    def osc_at(n):
        for i, k in ((1, n), (2, 3 - n)):
            p.iconst(0, L.scratch + 4 * W[f"p{k}"])
            p.seti(i, 0)
    passes = iter((1, 2))

    def one():
        if p.run:
            osc = next(passes)
            osc_at(osc)
            p.steps += 8
        else:
            p.iconst(8, L.scratch + 4 * W["p2"])
            p.iconst(9, L.scratch + 4 * W["p1"])
            p.ld(0, L.scratch + 4 * W["cnt"])
            p.iconst(12, 2)
            p.e("COMP(R0, R12);")
            swap = p.label("second")
            p.jump("NE", swap)
            p.e("I1 = R9;")
            p.e("I2 = R8;")
            go = p.label("go")
            p.jump("", go)
            p.place(swap)
            p.e("I1 = R8;")
            p.e("I2 = R9;")
            p.place(go)
        oscillator(p)
    p.loop(L.scratch + 4 * W["cnt"], 2, one)
    for n in (1, 2):
        ld(p, 0, f"ndt{n}")
        st(p, f"dt{n}", 0)
    ld(p, 0, "sbase")
    p.seti(4, 0)
    for n in OWN:
        ld(p, 0, n)
        p.stpost(4, 0)
    # the lane's slot, and one more lane waits
    ld(p, 9, "t")
    lane_at(p, 12, L.scratch + 4 * W["lane0"])
    p.seti(1, 12)
    p.sti(0, 1, 9)
    ld(p, 8, "n")
    p.inc(8)
    st(p, "n", 8)


def finish(p: Prog, L: Layout, lane: int) -> None:
    """LANE's slot: its loops' state, its halfband's history and its track's 32 samples"""
    p.ld(9, L.scratch + 4 * W[f"lane{lane}"])
    slot_state(p, 12, L, len(OWN))
    p.seti(2, 12)
    p.iconst(1, 0x7FFFFFFF)
    p.iconst(2, 0)
    for base, names in ((PAIR_AT, KL), (MIX_AT, KM)):
        p.iconst(0, L.scratch + base + 4 * lane)
        p.seti(4, 0)
        for n in names:
            ldpair(p, 0, 4)
            p.stpost(2, 0)
            if n != "seed":
                p.iop(0, 0, "AND", 1)
                p.iop(2, 2, "MAX", 0)
    p.iconst(0, L.buf + 8 * NB + 4 * lane)
    p.seti(4, 0)
    for _ in range(HIST):
        ldpair(p, 0, 4)
        p.stpost(2, 0)
    p.iconst(0, L.buf + 4 * lane)
    p.seti(4, 0)
    track_buffer(p, 2)
    slot_state(p, 12, L, SW["vel"])              # 2026-12-15: the note's velocity, on the way to the track
    p.seti(1, 12)
    p.ldi(3, 0, 1)
    for _ in range(BLOCK):
        ldpair(p, 0, 4)
        p.fop(0, 0, "*", 3)
        p.stpost(2, 0)

    # a state gone non-finite or past 2^20 (its bits above 0x49800000) starts again, silent this block
    def again():
        slot_state(p, 12, L, 0)
        p.seti(1, 12)
        p.iconst(0, 0)
        p.sti(SW["magic"], 1, 0)
        zero_out(p)
    p.iconst(12, 0x49800000)
    p.if_(2, "GE", 12, again, kind="i")


def flush(p: Prog, L: Layout) -> None:
    """the waiting lanes' loops (an empty second lane runs along, on what the last voice there left)"""
    pair(p, L)
    finish(p, L, 0)
    p.ld(8, L.n)
    p.iconst(12, 2)
    p.if_(8, "GE", 12, lambda: finish(p, L, 1), kind="i")
    p.iconst(0, 0)
    p.st(L.n, 0)


def off(p: Prog, L: Layout) -> None:
    """a slot on another machine: the next VA note on it starts clean"""
    p.ld(9, L.t)
    p.lsh(12, 9, 9)
    p.iconst(11, L.state)
    p.iop(12, 11, "+", 12)
    p.seti(1, 12)
    p.iconst(0, 0)
    p.sti(SW["magic"], 1, 0)


def layout() -> Layout:
    """where the build puts it (dnfw.waverider.dsp)"""
    from ..waverider import dsp
    end = dsp.VA_STATE_L2 + 16 * STRIDE
    assert end + 0x48 <= dsp.VA_STATE_L2 + dsp.VA_STATE_BYTES and dsp.VA_SCRATCH_DM + SCRATCH_BYTES <= dsp.REGION[1]
    return Layout(state=dsp.VA_STATE_L2, scratch=dsp.VA_SCRATCH_DM, cost=end, order_i=end + 0x40)


def program(L: Layout, next_sw: int, prefix: str = "va") -> str:
    """va.asm: entered by smp.asm's tail; on to NEXT_SW (the shared tail, which restores the registers)"""
    from ..perc import guard as G
    p = Prog("emit", prefix=prefix)
    p.raw("// va.asm -- the VA synth, machine type 18 (docs: notes/VA-ON-T18.md; all its controls).")
    p.raw("// GENERATED by scripts/gen_va_asm.py from dnfw.va.program (one program for this text and")
    p.raw("// its model); do not edit by hand.")
    p.raw("")
    p.raw(".SECTION/PM seg_pmco;")
    p.raw("")
    p.raw(".GLOBAL wr_va.;")
    p.raw("wr_va.:")
    p.iconst(0, 0)
    p.st(L.order_i, 0)
    p.st(L.n, 0)
    for m, v in STEPS.items():
        p.e(f"{m} = {v};")
    top, nxt, other, full = p.label("slot"), p.label("next"), p.label("other"), p.label("full")
    p.place(top)
    PP.order_slot(p, L.order_i)
    p.st(L.t, 9)
    PP.raw_type(p, 2)
    p.iconst(12, TYPE)
    p.e("COMP(R2, R12);")
    p.jump("NE", other)
    K = G.kinds()["VA"]                    # the guard's kinds table: OWN_FLOOR, FLUSH (your numbers, your module)
    G.around(p, L.t, L.cost, PP.BUFFERS, lambda: prep(p, L),
             limit=G.LIMIT, floor=K.floor, extra=K.pair_extra,
             trig=G.TRIG_EFF, owed=True, owed_key=lambda: PP.owed_key(p), skipped=lambda: owe_off(p, L),
             steal_stop=lambda: off(p, L))  # the plan stole it (guard for quasmod): ended, not rendered, not owed
    # 2026-12-20 (Eugene: the VA's dropped notes): a VA voice left out on its note's block owes the note (quasmod's
    # owed notes, as the sample voices), and its note-off (OFFS), so neither is lost   # 2026-12-19: LIMIT, the whole
                                                                # limit: the guard's plan counts the sample voices first,
                                                                # then the VA (stereo lane, 2026-12-21)
                                                                # (Eugene: 3 VAs, 2 ONESHOTs, an FM: VA dropouts; emulator: 4 left
                                                                # out at load 0.78)
    p.ld(8, L.n)
    p.iconst(12, 2)
    p.if_(8, "GE", 12, lambda: p.jump("", full), kind="i")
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
    p.place(full)                                # two lanes wait, or no slot is left: one copy of the loops
    p.ld(8, L.n)
    p.ifz(8, "NE", lambda: flush(p, L))
    p.ld(0, L.order_i)
    p.iconst(12, 16)
    p.e("COMP(R0, R12);")
    p.jump("LT", nxt)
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
    mem.put(L.n, 0)
    prep(p, L)
    if mem.get(L.n):
        flush(p, L)
    return p, mem
