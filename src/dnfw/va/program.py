"""The VA synth's DSP program (machine type 18), in PERC's two-backend DSL (dnfw.perc.dsl): the same calls
are the SHARC assembly and, run in Python, its exact model.

All 40 controls (2026-12-14): two oscillators (SAW TPUL PULS TRI FDB), their subs, PWM, sync, AM, noise, bend, slide,
drift, the ladder with its envelope, and its drive. The reference is the prototype, synth-model
(vasynth.voice with port=True).

Where it runs: a chained L2 program as De-Pattern's FASCIA (54e78434): smp.asm's tail jumps to wr_va, which
walks the slots newest first (perc.program ORDER), renders each slot whose frame type is 18 under the frame
guard, and jumps on to the shared tail at PING_SW. A voice rests, is struck and is stolen by the same words as
PERC's (RESTS_OFF, STRIKES_OFF), which PERC's entry keeps for every machine of ours.

VA4 (2026-12-20): the program is VA4's (see VA4 below): the reference is dnfw.va4.proto (synth-model's vasynth forked at
bb016a4, with VA4's envelopes, routes, vibrato and filter 2).

A block: 32 samples at 48 kHz, rendered at 96 kHz (64) in L1 scratch and halved by the prototype's 47-tap
halfband (its odd taps are zero but the centre); VA4: then filter 2 at 48 kHz. Knobs, envelope and cutoff move once a block; the oscillators'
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
from ..va4 import layout as X4

# 2026-12-20 (Eugene: VA4 is a separate synth and firmware; VA4 takes the VA's place there): this program is VA4's. The
# A4's ENVF and ENV2 (our own, the A4's time law and 12 shapes, LEN), their four routes, vibrato, filter 2 (the A4's 2-pole
# multimode after the ladder) and the stock FLTR switched off on our tracks; VA4's 16 frame-side values ride the low bytes
# of 16 of the VA's frame words (dnfw.va4.layout CARRIERS). The VA's own program (the DN2's FLTR envelope, ENV2 on its
# tables) is ep/va's: VA4 = False is not kept here.
VA4 = True
assert VA4, "the VA's own behaviour lives on ep/va"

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
DIAG = False                                     # t60 (optimisation 1, after Eugene's "no pops" on t59): the unit
                                                 # readouts (t45 fork DG_*, t47 filter 2, t49-t57 pop PD_*/SM_*) are left
                                                 # out of the program; True puts them back (their words stay reserved)
NOTE_LATE = 1                                    # t58: the blocks a note (and its note-off) starts after its trig:
                                                 # the DN2 may mute the trig block after VA4 runs (docs/registry O-25)
MAGIC = 0x5641_0007                              # a slot whose state is ours
OUT = 1.0                                        # the voice's level on its track (the prototype's)
FLUSH = 30_800                                   # 2026-12-24 (VA4's FX page stock's: BR, SRR and OVER on a VA4 voice):
                                                 # + both voices' stock FX at its worst, 898 instructions a voice-block
                                                 # (BR, SRR, OVER and both late routes; SHARC runner, out/va4/fxon_sharc.py)
                                                 # x 1.25 x 2 = 2,245: 28,500 -> 30,800 (per pair, as the flush; Eugene's
                                                 # standing approval to raise the VA's reserve, x 1.25 kept)
                                                 # t60: 35,100 -> 28,500. Optimisation 1 (DIAG off): the pop readout's
                                                 # 2,100 (t49's raise) out. Optimisation 3, the stall-aware packing, kernels.json): the worst pass
                                                 # with stalls 32,512 -> 26,336 cycles (mix_am + ladder_dr_fm + drive + filter2_fm
                                                 # x 64, halfband x 32); lowered by the smaller 4,600 the fork found, 35,100 -> 30,500.
                                                 # t49 (the pop readout's 6 blocks, one voice: finish +1,620
                                                 # instructions x 1.25, out/va4/pdcost.py): 33,000 -> 35,100. t44 (Eugene 2026-12-21: raise the VA's reserve for the fork): 30,000 ->
                                                 # 33,000: the fork's pair pass +1,362 instructions a lane (out/va4/fork_cost.py,
                                                 # 18,533 -> 19,895), +~1,100 stalls (kernels.json: ladder_dr_fm +4, filter2_fm
                                                 # +18 a sample), both lanes forked ~32,300 with stalls [model estimate]
                                                 # (before:) a pair's ladder, halfband, filter 2 and finish, whichever voice waits:
                                                 # VA4 2026-12-20: filter 2 adds 32 x 23 = 736 instructions (+160 stalls,
                                                 # kernels.json); a worst flush 18,492 by instructions in the model
                                                 # 2026-12-15, tuned 7 (feedback highpass and saturation, the clip):
                                                 # 16,928 at worst (mix_am, ladder_dr, drive, halfband) by instructions,
                                                 # 28,288 with the chip's stalls (B's: 15,072 / 25,152)
FLOOR = 52_200                                   # (t60: (13,239 + 28,500) x 1.25; t49: (13,239 + 35,100) x 1.25) a voice's own part (9,100 measured with everything on) and the flush
                                                 # it may bring, a quarter over: the tests' bound on a voice's steps
                                                 # (t44: (12,291 + 33,000) x 1.25; was 49,000; t47: (13,020 + 33,000) x 1.25)
# 2026-12-19 (vap8: the eighth heavy voice left out): the guard expected max(1.5 x its last block, FLOOR) of a voice, 49,000
# though a voice costs ~6,000 and the pair pass (FLUSH, after it, outside its measured cost) at most 30,000. Now
# max(1.5 x last, OWN) + FLUSH: the same pass is still always covered (FLUSH is the worst pass with the chip's stalls),
# the voice's own part a quarter over its worst (9,100) at least
# t44: the fork's own part, worst 12,291 (heavy voice, FRQ + F2FRQ routes, METAL; out/va4/fork_cost.py) -> 1.25 x, to
# 100s: 15,400 (was 11,400 on 8,933). No fork: 8,993.
# t47: + filter 2's diagnostic and the cached filter number's write: worst 13,020 (out/va4/cost47.py), no fork 9,554 ->
# 16,300 (Eugene's standing approval to raise the VA's reserve, x 1.25 kept)
OWN_FLOOR = 16_300                               # t60: the pop readout out (DIAG off), back to t47's. t49: + the pop
                                                 # readout's 219 instructions x 1.25 (16,600)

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
OTMP = ("p0", "dt0", "ddt", "ndt", "idt", "kind", "pw", "sync", "mut", "sub", "need", "out",
        "fkp")                                   # t44: where the fork's increments for it are (0: none)
MISC = ("g", "ev", "stage", "ea", "elt", "note", "cur", "gl", "gate", "bend", "of1", "of2", "nft", "nh", "nc", "nlp", "rs",
        "w1s", "w1f", "w2s", "w2f", "wfc", "vel", "e2v", "e2st",   # 2026-12-18: ENV2's value, its stage (1 rise, 2 fall)
        "e2a", "e2lt", "vph", "q1", "q2", "q3", "av", "ast", "aa", "ag", "agd", "ge", "pq", "sr")
# VA4: ENVF is ev (its level), stage (0 idle, 1 attack, 2 decay / sustain, 3 release), ea (a full attack's progress), elt
# (LEN's progress); ENV2 e2v e2st e2a e2lt the same; vph the vibrato's phase; q1..q3 filter 2's a1..a3 at the block's end;
# 2026-12-21: the AMP envelope av ast aa (no LEN), and the block's gain on the way to the track: ag at its start (velocity
# x the last block's AMP), agd its step a sample (finish)
OWN = ("magic",) + MISC + tuple(n + "1" for n in OSET) + tuple(n + "2" for n in OSET)      # prep's
KL = ("s0", "s1", "s2", "s3", "fb", "dx", "dy", "seed", "m0", "m1", "m2", "m3", "hs")  # the ladder loop's (fb: its last
# v3; hs: the feedback highpass's state)
KM = ("hx1", "hy1", "hx2", "hy2")                # the mix loop's
F2K = ("z1", "z2")                               # VA4: filter 2's loop's state
STATE = OWN + KL + KM + F2K
SW = {n: k for k, n in enumerate(STATE)}
NS = len(STATE)
STRIDE = 512
# t44: the tuning fork's state, after the halfband's history (prep and finish move the words before it in one run):
# fa its progress, fr its random value, fs that's seed, fh its held value (HLD); qg filter 2's g at the block's end
FKS = ("fa", "fr", "fs", "fh", "qg")
FK_SW = {n: NS + HIST + k for k, n in enumerate(FKS)}
assert 4 * (NS + HIST + len(FKS)) <= STRIDE
# the block's words (L1), at DM(k, I3); an oscillator's set is at DM(k, I1) or DM(k, I2) while it is played
TEMPS = ("t", "k146", "sbase", "trig", "goff", "ntr", "n", "flags", "lane0", "lane1", "cnt",
         "d", "a0", "a1", "a2", "b0", "b1", "b2", "j0", "j1", "g0", "g1", "v0", "m", "dm", "idm", "win",
         "drft", "lfc", "f", "res", "shp", "din", "dout", "sf", "nl", "nA", "nB", "ncf", "hold",
         "vib", "es", "ef", "ex", "ey", "ft",      # VA4: the vibrato (semitones), the envelopes' and filter 2's
         "apv")                                   # 2026-12-21: AMP's level at the block's start (t48: x velocity)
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
# VA4: filter 2's loop's words (z1 z2 its state; a1..a3 ramped by d1..d3 a sample; out = m0 x + m1 bp + m2 lp)
F2W = F2K + ("fa1", "fa2", "fa3", "fd1", "fd2", "fd3", "fm0", "fm1", "fm2",
             "fg", "fdg", "fk", "fsel")      # t44: g ramped, k, and 1 where the fork moves g a sample (filter2_fm)
FOFF = {n: 2 * k for k, n in enumerate(F2W)}
assert LW.index("n15") < 32 and LW.index("dx") >= DRIVE_AT and len(MW) <= 16
PAIR_AT = (4 * len(WORDS) + 7) & ~7              # the scratch: the words above, the pairs, the buffers, the registers
MIX_AT = PAIR_AT + 8 * len(LW)
F2_AT = MIX_AT + 8 * len(MW)
BUF_AT = F2_AT + 8 * len(F2W)
O2_AT = BUF_AT + 8 * (HIST + NB)
NZ_AT = O2_AT + 8 * NB
SAVE_AT = NZ_AT + 8 * NB
SCRATCH_BYTES = SAVE_AT + 8 * 16
PAIRS = ({n: PAIR_AT + 8 * k for k, n in enumerate(LW)} | {n: MIX_AT + 8 * k for k, n in enumerate(MW)}
         | {n: F2_AT + 8 * k for k, n in enumerate(F2W)})
assert len(PAIRS) == len(LW) + len(MW) + len(F2W)
# VA4: the routes' table, a word a destination (MODS), summed each block from the four envelope routes. It lives in the
# pair pass's register save area (SAVE_AT), free while a voice's own part runs (each prep clears it first)
MODS = tuple({"S&H": "NSH"}.get(d, d) for d in VM.CHOICES["DST2"]) + ("F2FRQ", "F2RES", "F2DEP")
MOD_OF = {n: k for k, n in enumerate(MODS)}
assert len(MODS) <= 32 and MODS[:3] == ("PIT", "PIT1", "PIT2")
W.update({f"mod{k}": SAVE_AT // 4 + k for k in range(len(MODS))})
F_AM, F_DRIVE = 1, 2                             # `flags`: a waiting lane wants the loop with it


class Layout:
    def __init__(self, state: int, scratch: int, cost: int, order_i: int):
        self.state, self.scratch, self.cost, self.order_i = state, scratch, cost, order_i
        self.offs = order_i + 4                  # 2026-12-20: bit t: slot t's note-off, owed from a block it was left out
        self.t = scratch + 4 * W["t"]
        self.pairs, self.buf = scratch + PAIR_AT, scratch + BUF_AT   # the buffer: HIST old samples, then NB, in pairs
        self.o2, self.nz = scratch + O2_AT, scratch + NZ_AT
        self.fkb = state + FK_B_AT               # t44: the fork's ladder and filter 2 factors, a pair a sample (L2)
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
E2_PIT = 48.0                                    # a route to PIT, PIT1, PIT2: semitones at m = 1
assert set(MODS[3:-3]) <= set(VM.SLOTS) and all(VM.SLOTS[c][3] == 127 and not VM.is_choice(c) for c in MODS[3:-3])
def knob(p: Prog, d: int, c: str) -> None:
    """Fd = control C in the prototype's units, with the frame word's fraction (LFOs, slides); VA4: a carrier's low byte
    (VA4's value) masked off, and the envelopes' routes to C added (MODS: their sum x the knob's span).
    Clobbers R0, R1, R10, R12, I1."""
    _rid, slot, lo, top = VM.SLOTS[c]
    ld(p, 10, "k146")
    PP.half(p, d, 168 + 2 * slot, 10)
    if c in X4.CARRIERS:                         # VA4: the low byte is one of VA4's values, not this knob's fraction
        p.iconst(12, 0xFF00)
        p.iop(d, d, "AND", 12)
    p.iconst(12, -8)
    p.float_(d, d, 12)
    clamp(p, d, float(lo), float(lo + top))
    if c in VM.BIPOLAR:
        kadd(p, d, -64.0)
    if c in MOD_OF:                              # VA4: the routes to C (the table is cleared before any are added)
        b = -64.0 if c in VM.BIPOLAR else 0.0
        ld(p, 12, f"mod{MOD_OF[c]}")
        kmul(p, 12, float(top), 10)
        p.fop(d, d, "+", 12)
        clamp(p, d, lo + b, lo + top + b, 10)


def extra(p: Prog, d: int, name: str) -> None:
    """Rd = VA4's value NAME (dnfw.va4.layout), its carrier's low byte: 0..255 as stored (D not R0, R1, R10, R12).
    Clobbers R0, R1, R10, R12, I1"""
    ld(p, 10, "k146")
    PP.half(p, d, 168 + 2 * VM.SLOTS[X4.CARRIER_OF[name]][1], 10)
    p.iconst(12, 0xFF)
    p.iop(d, d, "AND", 12)


def xf(p: Prog, d: int, name: str) -> None:
    """Fd = VA4's value NAME as a number: a "bip" one -64..63 (64 its 0), any other as stored"""
    extra(p, d, name)
    p.iconst(12, 0)
    p.float_(d, d, 12)
    if X4.BY_NAME[name].kind == "bip":
        kadd(p, d, -64.0)


# 2026-12-20 (VA4): log2 on [1, 2) as x + x (x - 1) r(x), r a quartic (3e-6 at worst, exact at both ends)
LOG2_C = (-0.4425071600370356, 0.275217390939756, -0.18073168284665148, 0.09444635227683908, -0.02520672286972229)


def log2(p: Prog) -> None:
    """F0 = log2(F0), F0 > 0 and normal. Clobbers R12..R15"""
    def body():
        p.lsh(13, 0, -23)                        # the biased exponent
        p.iconst(12, 127)
        p.iop(13, 13, "-", 12)
        p.iconst(12, 0x7FFFFF)
        p.iop(14, 0, "AND", 12)
        p.iconst(12, 0x3F800000)
        p.iop(14, 14, "OR", 12)                  # 1 .. 2
        p.fconst(12, 1.0)
        p.fop(14, 14, "-", 12)                   # x
        p.iconst(12, 0)
        p.float_(15, 13, 12)
        p.fconst(0, LOG2_C[-1])
        for c in LOG2_C[-2::-1]:
            p.fop(0, 0, "*", 14)
            kadd(p, 0, c)
        p.fpass(13, 14)
        kadd(p, 13, -1.0)
        p.fop(0, 0, "*", 13)
        p.fop(0, 0, "*", 14)
        p.fop(0, 0, "+", 14)
        p.fop(0, 0, "+", 15)
    p.call("log2", body)


def sin2pi(p: Prog) -> None:
    """F0 = sin(2 pi F0), F0 0..1: folded into -1/4..1/4 of a cycle, its Taylor series to y^9. Clobbers R12..R14"""
    kadd(p, 0, -0.5)                             # sin(2 pi (x + 1/2)) = -sin(2 pi x)
    p.fconst(12, 0.25)
    p.if_(0, "GT", 12, lambda: (p.fconst(13, 0.5), p.fop(0, 13, "-", 0)))
    p.fconst(12, -0.25)
    p.if_(0, "LT", 12, lambda: (p.fconst(13, -0.5), p.fop(0, 13, "-", 0)))
    kmul(p, 0, -2.0 * math.pi)                   # (the sign: -sin y = sin -y)
    p.fop(13, 0, "*", 0)
    p.fconst(14, 1.0 / 362880.0)
    for c in (-1.0 / 5040.0, 1.0 / 120.0, -1.0 / 6.0, 1.0):
        p.fop(14, 14, "*", 13)
        kadd(p, 14, c)
    p.fop(0, 14, "*", 0)


# 2026-12-20 (VA4, notes/VA4.md 0j): the A4's envelope times, one law for every stage: T(v) = A4_T0 v^A4_P seconds
# (54: 1.0 s, 95: 3.8, 127: 7.6; fitted to the pack demos' attacks [Likely within ~30%]); 0 instant; DEC and REL 127
# infinite (the A4 sysex reference). A block's part of a stage: BDT / T(v) = 2^(log2(BDT / A4_T0) - A4_P log2 v)
A4_T0, A4_P = 1.1e-4, 2.29
LOG2_100 = math.log2(100.0)


def a4_step(p: Prog) -> None:
    """F0 = BDT / T(F4), F4 the time knob 0..127 (held to 0.01..127: 0 is a step past any stage). Clobbers F4, R12..R15"""
    clamp(p, 4, 0.01, 127.0)
    p.fpass(0, 4)
    log2(p)
    kmul(p, 0, -A4_P)
    kadd(p, 0, math.log2(BDT / A4_T0))
    exp2(p)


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
    for k in range(1, NS + HIST + len(FKS)):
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
    st(p, "gate", 0)
    p.fconst(0, 0.0)
    st(p, "nft", 0)
    st(p, "vph", 0)                              # VA4: the vibrato's phase starts again
    env_trig(p, ENVF)                            # VA4: every trig starts both envelopes (an odd shape from 0)
    env_trig(p, ENV2)
    env_trig(p, AMP)                             # 2026-12-21: and AMP (the A4's: an odd shape from 0)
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

    ld(p, 4, "mod0")                             # VA4: the routes to PIT and PIT<n>: +- E2_PIT semitones; the vibrato
    ld(p, 5, f"mod{n}")
    p.fop(4, 4, "+", 5)
    kmul(p, 4, E2_PIT)
    p.fop(2, 2, "+", 4)
    ld(p, 4, "vib")
    p.fop(2, 2, "+", 4)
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


def vibrato(p: Prog) -> None:
    """VA4: vib = the vibrato in semitones, both oscillators': a block-rate sine at 0.1 x 2^(SPD / 16) Hz, VIB / 127 x 2
    semitones deep [Guessing both], its phase from 0 at each note. FAD (the A4 manual: above 0 fades it out, below 0 in)
    over T(|FAD|), the envelopes' law [Guessing], from the note's trig (nft)"""
    p.fconst(0, 0.0)
    st(p, "vib", 0)

    def on():
        p.iconst(12, 0)
        p.float_(4, 8, 12)
        kmul(p, 4, 2.0 / 127.0)
        st(p, "vib", 4)
        xf(p, 4, "VIB SPD")
        kmul(p, 4, 1.0 / 16.0)
        kadd(p, 4, math.log2(0.1 * BDT))
        p.fpass(0, 4)
        exp2(p)
        ld(p, 5, "vph")
        p.fop(5, 5, "+", 0)
        frac1(p, 5)
        st(p, "vph", 5)
        p.fpass(0, 5)
        sin2pi(p)
        ld(p, 4, "vib")
        p.fop(4, 4, "*", 0)
        st(p, "vib", 4)
        xf(p, 4, "VIB FAD")

        def fade():
            st(p, "ex", 4)
            fabs(p, 4, 5)
            a4_step(p)
            ld(p, 5, "nft")
            p.fop(5, 5, "*", 0)
            kmul(p, 5, 1.0 / BDT)
            clamp(p, 5, 0.0, 1.0)
            ld(p, 4, "ex")
            p.fconst(12, 0.0)
            p.if_(4, "GT", 12, lambda: (p.fconst(6, 1.0), p.fop(5, 6, "-", 5)))
            ld(p, 4, "vib")
            p.fop(4, 4, "*", 5)
            st(p, "vib", 4)
        p.fconst(12, 0.0)
        p.if_(4, "NE", 12, fade)
    extra(p, 8, "VIB DEP")
    p.ifz(8, "GT", on)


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
    vibrato(p)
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
    kmul(p, 4, 1.0 / 127.0)
    p.fop(4, 4, "*", 4)                         # t45: the window is SNC's square (proto voice: (SNC/127)^2)
    kmul(p, 4, -1.0)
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
    filter2_controls(p)


def levels(p: Prog) -> None:
    """what each oscillator and the noise come in at, AM, and whether an oscillator is heard at all"""
    for n in (1, 2):
        knob(p, 4, f"LEV{n}")
        fork_level(p, n)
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
    """the ladder's cutoff (ENVF's level ev moved on before) and vasynth.ladder.coeffs"""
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
    ld(p, 2, "f")
    tanpi(p, FS)                                 # G
    ld(p, 3, "g")
    p.fconst(12, 0.0)
    p.if_(3, "EQ", 12, lambda: p.fpass(3, 2))
    st(p, "g", 2)                                # where this block's ramp ends
    p.fop(2, 2, "-", 3)
    kmul(p, 2, 1.0 / NB)
    stp(p, "dG", 2)
    stp(p, "G", 3)


def tanpi(p: Prog, fs: float) -> None:
    """F2 = tan(pi F2 / FS) up to 0.45 FS (x 1.41): tan's [5/4] Pade at the half angle (at most 0.71), then 2 t / (1 - t^2).
    Clobbers F4, F7..F10, R12"""
    kmul(p, 2, 0.5 * math.pi / fs)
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
    p.fop(2, 2, "*", 9)


def _rate(p: Prog, c: str, lo: float, hi: float) -> None:
    """F0 = the part of control C's time (ktime lo..hi seconds) a block is"""
    knob(p, 4, c)
    p.fconst(12, -math.log2(hi / lo) / 127.0)
    p.fop(0, 4, "*", 12)
    kadd(p, 0, math.log2(BDT / lo))
    exp2(p)


# 2026-12-15: the ladder follows ENVF on the DN2's FLTR page records (ATK DEC SUS REL, frame slots 71..74), as the A4's
# ENVF moves both its filters; DEP stays the ladder's amount. VA4 (2026-12-20): ENVF is our own A4 envelope on them
FL_ATK, FL_DEC, FL_SUS, FL_REL = 71, 72, 73, 74
# filter 2's records (dnfw.va4.layout F2_SLOTS): TYPE the A4's 0..6 as stored (more is PK), FREQ RESO 0..127, DEP 64 = 0,
# TRK unipolar (the A4's KEYT: 32 a semitone a note; its record runs 0..100)
F2_TYPE, F2_FREQ, F2_RESO, F2_DEP, F2_TRK = (X4.F2_SLOTS[k] for k in ("TYPE", "FREQ", "RESO", "DEP", "TRK"))
F2_KMIN = 0.05                                   # filter 2's 1/Q at RES 127 (2 at RES 0, exponential between) [Guessing]
F2_TOP = 0.45 * RATE


def fltr(p: Prog, d: int, slot: int, whole: bool = False) -> None:
    """Fd = the FLTR page's control in frame SLOT, 0..127 with its fraction (WHOLE: without it; t44, the low byte a fork
    byte). Clobbers R0, R1, R10, R12, I1"""
    ld(p, 10, "k146")
    PP.half(p, d, 168 + 2 * slot, 10)
    if whole:
        p.iconst(12, 0xFF00)
        p.iop(d, d, "AND", 12)
    p.iconst(12, -8)
    p.float_(d, d, 12)
    clamp(p, d, 0.0, 127.0)


# -- VA4's envelopes (dnfw.va4.proto.env.A4Env) -----------------------------------------------------------------------
# The A4 manual 14.3's 12 shapes: rise linear (0..3), exponential (4..7: (v + 1/99) 100^s - 1/99, quicker and quicker) or
# full (8..11: 1 at once, held for ATK's time); fall (decay to SUS, release to 0) linear for shape / 2 even, exponential
# (100^-s a block: within 1% after T) for odd; an odd shape starts again from 0 at a trig. A linear stage runs the whole
# 0..1 in T. LEN > 0: let go T(LEN) after the trig, the note's end ignored [Guessing: the manual counts LEN in steps].
# Every trig starts both envelopes (legato too). The exponential attack's curve and the 1% are [Guessing].
ENVF = dict(v="ev", st="stage", a="ea", lt="elt", shp="ENVF SHP", len="ENVF LEN")
ENV2 = dict(v="e2v", st="e2st", a="e2a", lt="e2lt", shp="ENV2 SHP", len="ENV2 LEN")
# 2026-12-21: the A4's AMP envelope, ours (proto env.A4Env with AMP_FLOOR): the same law and 12 shapes, no LEN (the A4's AMP
# has none), ATK DEC SUS REL from the low bytes of stock's AMP frame words (layout.AMP_CARRY: the ColdFire hook leaves
# stock's own amp open there). Falling under AMP_FLOOR (-96 dB) it is 0: the voice's output is then exactly silent, and
# PERC's quiet count rests it 43 ms later
AMP = dict(v="av", st="ast", a="aa", lt=None, shp="AMP SHP", len=None, floor=X4.AMP_FLOOR)


def env_trig(p: Prog, E: dict) -> None:
    """a trig: the envelope E to its attack (an odd shape from 0). Clobbers R0, R1, R8, R10, R12, F5, I1"""
    extra(p, 8, E["shp"])
    p.iconst(12, 11)
    p.iop(8, 8, "MIN", 12)
    p.iconst(12, 1)
    p.iop(8, 8, "AND", 12)
    p.ifz(8, "NE", lambda: (p.fconst(5, 0.0), st(p, E["v"], 5)))
    p.iconst(0, 1)
    st(p, E["st"], 0)
    p.fconst(0, 0.0)
    st(p, E["a"], 0)
    if E["lt"]:
        st(p, E["lt"], 0)


def env_off(p: Prog, E: dict) -> None:
    """the note's end: E lets go (from its attack or decay), unless its LEN is set"""
    def release():
        ld(p, 9, E["st"])
        p.iconst(12, 3)
        p.if_(9, "LT", 12, lambda: p.ifz(9, "NE", lambda: (p.iconst(0, 3), st(p, E["st"], 0))), kind="i")
    if not E["len"]:
        release()
        return
    extra(p, 8, E["len"])
    p.ifz(8, "EQ", release)


def env_advance(p: Prog, E: dict, atk, dec, sus, rel) -> None:
    """E a block on (env.A4Env.advance). ATK DEC REL put their time knob (0..127) in F4, SUS its level (0..1); each may
    clobber R0, R1, R10, R12, I1. Clobbers R0..R9, R12..R15"""
    def stage(n):
        ld(p, 9, E["st"])
        p.iconst(12, n)

    def to(n):
        p.iconst(0, n)
        st(p, E["st"], 0)

    def timed():                                 # LEN: let go once its time has run
        ld(p, 9, E["st"])
        p.iconst(12, 3)

        def run():
            a4_step(p)
            ld(p, 5, E["lt"])
            p.fop(5, 5, "+", 0)
            st(p, E["lt"], 5)
            p.fconst(12, 1.0)
            p.if_(5, "GE", 12, lambda: to(3))
        p.if_(9, "NE", 12, run, kind="i")

    def attack():
        atk()
        a4_step(p)                               # F0: this block's part of it
        ld(p, 8, "es")

        def top():
            to(2)
            p.fconst(0, 1.0)
            st(p, E["v"], 0)

        def rose():
            p.fconst(12, 1.0)
            p.if_(5, "GE", 12, top, lambda: st(p, E["v"], 5))

        def lin():
            ld(p, 5, E["v"])
            p.fop(5, 5, "+", 0)
            rose()

        def expo():
            kmul(p, 0, LOG2_100)
            exp2(p)
            ld(p, 5, E["v"])
            kadd(p, 5, 1.0 / 99.0)
            p.fop(5, 5, "*", 0)
            kadd(p, 5, -1.0 / 99.0)
            rose()

        def full():
            p.fconst(5, 1.0)
            st(p, E["v"], 5)
            ld(p, 6, E["a"])
            p.fop(6, 6, "+", 0)
            st(p, E["a"], 6)
            p.fconst(12, 1.0)
            p.if_(6, "GE", 12, lambda: to(2))
        p.iconst(12, 8)
        p.if_(8, "GE", 12, full, lambda: (p.iconst(12, 4), p.if_(8, "GE", 12, expo, lin, kind="i")), kind="i")

    def step_or_still(knob_):
        """F0 = the falling stage's part a block, 0 at 127 (infinite); kept in ex"""
        knob_()
        p.fconst(12, 127.0)
        p.if_(4, "GE", 12, lambda: p.fconst(0, 0.0), lambda: a4_step(p))
        st(p, "ex", 0)

    def falls(exp_, lin_):
        ld(p, 8, "ef")
        p.ifz(8, "NE", exp_, lin_)

    def floor():                                 # (AMP's) a falling level under the floor is 0
        if E.get("floor"):
            p.fconst(12, E["floor"])
            p.if_(5, "LT", 12, lambda: p.fconst(5, 0.0))

    def decay():
        step_or_still(dec)
        sus()
        st(p, "ey", 4)

        def exp_():
            ld(p, 0, "ex")
            kmul(p, 0, -LOG2_100)
            exp2(p)
            ld(p, 4, "ey")
            ld(p, 5, E["v"])
            p.fop(5, 5, "-", 4)
            p.fop(5, 5, "*", 0)
            p.fop(5, 5, "+", 4)
            floor()
            st(p, E["v"], 5)

        def lin_():
            ld(p, 0, "ex")
            ld(p, 4, "ey")
            ld(p, 5, E["v"])
            p.fop(5, 5, "-", 0)
            p.fop(5, 5, "MAX", 4)
            floor()
            st(p, E["v"], 5)
        falls(exp_, lin_)

    def release():
        step_or_still(rel)

        def exp_():
            kmul(p, 0, -LOG2_100)
            exp2(p)
            ld(p, 5, E["v"])
            p.fop(5, 5, "*", 0)
            floor()
            st(p, E["v"], 5)

        def lin_():
            ld(p, 5, E["v"])
            p.fop(5, 5, "-", 0)
            p.fconst(4, 0.0)
            p.fop(5, 5, "MAX", 4)
            floor()
            st(p, E["v"], 5)
        falls(exp_, lin_)

    def live():
        extra(p, 8, E["shp"])
        p.iconst(12, 11)
        p.iop(8, 8, "MIN", 12)
        st(p, "es", 8)
        p.lsh(9, 8, -1)
        p.iconst(12, 1)
        p.iop(9, 9, "AND", 12)
        st(p, "ef", 9)
        if E["len"]:
            xf(p, 4, E["len"])
            p.fconst(12, 0.0)
            p.if_(4, "GT", 12, timed)
        stage(1)
        p.if_(9, "EQ", 12, attack, lambda: (p.iconst(12, 2), p.if_(9, "EQ", 12, decay, release, kind="i")), kind="i")
    ld(p, 9, E["st"])
    p.ifz(9, "NE", live)


def envelopes(p: Prog) -> None:
    """ENV2 and ENVF a block on (after the note's trig or end)"""
    env_advance(p, ENV2, lambda: (knob(p, 4, "ATK2"), kmul(p, 4, 127.0 / 100.0)), lambda: knob(p, 4, "DEC2"),
                lambda: (xf(p, 4, "ENV2 SUS"), kmul(p, 4, 1.0 / 127.0)), lambda: xf(p, 4, "ENV2 REL"))
    env_advance(p, ENVF, lambda: fltr(p, 4, FL_ATK), lambda: fltr(p, 4, FL_DEC),
                lambda: (fltr(p, 4, FL_SUS), kmul(p, 4, 1.0 / 127.0)), lambda: fltr(p, 4, FL_REL))
    env_advance(p, AMP, lambda: amp_knob(p, 4, "ATK"), lambda: amp_knob(p, 4, "DEC"),
                lambda: (amp_knob(p, 4, "SUS"), kmul(p, 4, 1.0 / 127.0)), lambda: amp_knob(p, 4, "REL"))


def amp_knob(p: Prog, d: int, name: str) -> None:
    """Fd = the AMP page's NAME (ATK DEC SUS REL), 0..127 in half steps: the low byte of its stock frame word
    (layout.AMP_CARRY: the ColdFire hook writes OUT >> 7, 0..254) / 2. Clobbers R0, R1, R10, R12, I1"""
    ld(p, 10, "k146")
    PP.half(p, d, 168 + 2 * X4.AMP_CARRY[name], 10)
    p.iconst(12, 0xFF)
    p.iop(d, d, "AND", 12)
    p.iconst(12, -1)
    p.float_(d, d, 12)
    clamp(p, d, 0.0, 127.0)


GAIN_RISE = 0.25                                 # t53: a sounding voice's gain rises at most this a block (full in ~2.7 ms)


def amp_gain(p: Prog) -> None:
    """this block's gain on the way to the track (finish): from velocity x AMP's last level, a step a sample to velocity x
    its level now. t53 (Eugene's overlap pops: a retrig on a voice still sounding took its gain from 2% to 79% in one
    block, 0.67 ms, a click; the model: 3.6x the note's high-frequency energy, gone when the rise takes ~2.7 ms): on a
    voice already sounding (gain above 0 at the block's start) the gain rises at most GAIN_RISE a block, and catches up
    with AMP over the next blocks. From silence it is as before (the filter's own rise softens a fresh note). Common
    declick practice; the A4's own rise at ATK 0 is not measured. Clobbers R4..R8"""
    ld(p, 4, "vel")
    ld(p, 5, "apv")                              # (t48: already x the last block's velocity)
    st(p, "ag", 5)
    ld(p, 6, "av")
    p.fop(6, 6, "*", 4)
    p.fconst(8, 0.0)

    def sounding():
        p.fconst(8, GAIN_RISE)
        p.fop(7, 5, "+", 8)
        p.if_(6, "GT", 7, lambda: p.fpass(6, 7))
    # t59 (va-pop7.aif: a note played into the last note's tail clicked): the note after t58's fade-out block starts from
    # 0, but on a voice that was sounding (its filter open, unlike a rested voice's), so it rises as a retrig does
    p.if_(5, "GT", 8, sounding, lambda: (ld(p, 7, "sr"), p.if_(7, "GT", 8, sounding)))
    ld(p, 7, "ntr")                              # t58: a trig this block: the old sound fades to 0, the note starts next
    p.ifz(7, "NE", lambda: p.fconst(6, 0.0))
    st(p, "ge", 6)
    p.fop(6, 6, "-", 5)
    kmul(p, 6, 1.0 / BLOCK)
    st(p, "agd", 6)
    p.fconst(8, 0.0)
    st(p, "sr", 8)

    def mark():                                  # t59: the fade-out block of a sounding voice: the next block's rise is held
        p.fconst(8, 1.0)
        p.fconst(7, 0.0)
        p.if_(5, "GT", 7, lambda: st(p, "sr", 8))
    ld(p, 7, "ntr")
    p.ifz(7, "NE", mark)


def a4dest(p: Prog) -> None:
    """R8 = the routes' table's index (MOD_OF) of the A4 destination number in R8 (layout.DEST), -1 for any other (NONE
    among them). A search in the sorted numbers. Clobbers R12"""
    keys = sorted((n, MOD_OF[name]) for n, name in X4.DEST.items())

    def tree(ks):
        if len(ks) == 1:
            p.iconst(12, ks[0][0])
            p.if_(8, "EQ", 12, lambda: p.iconst(8, ks[0][1]), lambda: p.iconst(8, -1), kind="i")
            return
        m = len(ks) // 2
        p.iconst(12, ks[m][0])
        p.if_(8, "LT", 12, lambda: tree(ks[:m]), lambda: tree(ks[m:]), kind="i")
    p.call("a4dest", lambda: tree(keys))


def routes(p: Prog, L: Layout) -> None:
    """the four envelope routes into the table (cleared before the note): ENVF A and B, ENV2 A (DST2, the VA's list) and B,
    each the envelope x DEP / 64 on its destination"""
    def add():                                   # table[R8] += F4, if R8 >= 0
        def go():
            p.lsh(8, 8, 2)
            p.iconst(12, L.scratch + 4 * W["mod0"])
            p.iop(0, 12, "+", 8)
            p.seti(1, 0)
            p.ldi(5, 0, 1)
            p.fop(5, 5, "+", 4)
            p.sti(0, 1, 5)
        p.ifz(8, "GE", go)
    for env, dep, dst in (("ev", "ENVF DEP A", "ENVF DST A"), ("ev", "ENVF DEP B", "ENVF DST B"),
                          ("e2v", "DEP2", None), ("e2v", "ENV2 DEP B", "ENV2 DST B")):
        if dst:
            xf(p, 4, dep)
        else:
            knob(p, 4, dep)
        kmul(p, 4, 1.0 / 64.0)
        ld(p, 5, env)
        p.fop(4, 4, "*", 5)
        st(p, "ex", 4)
        if dst:
            extra(p, 8, dst)
            a4dest(p)
        else:
            choice(p, 8, "DST2")                 # (DST2's options are MODS' first)
        ld(p, 4, "ex")
        add()


# -- t44: the tuning-fork LFO (dnfw.va4.proto.fork, the model; notes/VA4.md t44) ------------------------------------------
# The frame's seven bytes (layout.FORK_BYTES: the ColdFire hook packs them, all 0 unless LFO1's or LFO2's MULT low byte
# picks the fork) unpacked each block; its routes: block-rate ones into the routes' table before the controls (fork_pre),
# audio-rate ones (PIT PIT1 PIT2 LEV1 LEV2 FRQ F2FRQ) a sample after them (fork_gen): its NB values into this lane's noise
# place (the noise is played after the oscillators), then each destination's numbers from them. A voice without the fork
# reads one word and goes on (the cheap path).
FK_T_AT, FK_B_AT, FK_END = 0x2048, 0x2100, 0x2400   # L2, from the VA's state (quasmod 1.0-t10: packed under TSTRETCH's data at +0x2400): the block's fork words; the factors
FKT = ("m", "j", "wav", "mode", "spd", "sph", "fad", "da", "db", "ia", "ib", "y0", "y1", "y2", "y3", "y4", "y5", "y6",
       "ma", "mb", "c1", "c2", "l1", "l2", "lb1", "lb2", "frq", "f2q", "base", "sgn", "lim", "w0", "rat", "inc", "dinc",
       "sa", "sr", "ss", "d", "a0", "a1", "a2", "b0", "b1", "b2", "gone")
assert 4 * len(FKT) <= FK_B_AT - FK_T_AT and FK_B_AT + 8 * (NB + BLOCK) <= FK_END
F_FKL, F_FKF = 4, 16                             # `flags`: lane k's fork moves its ladder (F_FKL << k), filter 2 (F_FKF << k)
FK_EXP = (0.6932829261791618, 0.24221099407181057, 0.05500894873572111)   # 2^f - 1 = f (c1 + c2 f + c3 f^2), |f| <= 1/2:
#                                                                          1.0e-4 relative at worst
FK_DT_TOP = 0.45                                 # an oscillator's increment, the fork's pitch in it, at most (the edges'
#                                                  rule: under half a cycle a sample)
FK_G_TOP = 6.5                                   # the fork's FRQ / F2FRQ hold g under it (proto.voice G_FM_TOP, F2_G_TOP)
FK_AUDIO = {"PIT": ("c1", "c2"), "PIT1": ("c1",), "PIT2": ("c2",), "LEV1": ("l1",), "LEV2": ("l2",), "FRQ": ("frq",),
            "F2FRQ": ("f2q",)}
FK_OCT = math.log2(1000.0)
FK_NAMES = {"M": "m", "J": "j", "WAV": "wav", "SPD": "spd", "SPH": "sph", "FAD": "fad", "DA": "da", "DB": "db", "IA": "ia",
            "MODE": "mode", "IB": "ib"}


# t45: the fork's diagnostic (Eugene's unit: FORK on, nothing heard; the model plays it). While a voice's fork is on, the
# program leaves what it decoded and did where the unit's SCAN command (tools/dn2diag.py scan; scripts/va4_forkdiag.py)
# can see it: each field a run of DG_N words in L2, all 0 but one NaN at 1 + the value (0..126), so a scan of the run
# answers "1 non-finite word, the first at index 1 + value" (0 found: never written). Costs only while a fork is on.
DG_FIELDS = ("m", "j", "ia", "ib", "da", "db", "spd", "wav", "mode", "fad", "pre", "ma", "mb", "frq", "f2q", "c1",
             "gen", "flags", "y", "inc",
             # t47: filter 2 (Eugene's unit: 004/005 silent under F2FRQ ~55..63), every VA4 voice's block, the last one's
             # shown: the stock filter number in the record and the chain's cache as stock left them (before ours),
             # then filter 2's inputs and coefficients (scripts/va4_f2diag.py reads them)
             "sr", "sc", "2t", "2f", "2k", "2d", "2e", "2m", "2g", "2q")
DG_N = 128
DG_AT = 0x2400                                   # L2, from the VA's state (after FK_END; DIAG only)
DG_OLD = DG_AT + 4 * DG_N * len(DG_FIELDS)       # each field's last index
DG_END = DG_OLD + 4 * len(DG_FIELDS)
DG_NAN = 0x7FC00000


def dga(field: str) -> int:
    from ..waverider import dsp
    return dsp.VA_STATE_L2 + DG_AT + 4 * DG_N * DG_FIELDS.index(field)


def dg_put(p: Prog, field: str, v: int) -> None:
    """t45: the diagnostic FIELD = Rv (an integer, held to 0..126). Clobbers R0, R9, R12, I1 (and I12: one shared
    subroutine, its code in L2 once). R9 goes in as the field x 256 + 1 + the value"""
    from ..waverider import dsp
    base, old = dsp.VA_STATE_L2 + DG_AT, dsp.VA_STATE_L2 + DG_OLD
    p.iconst(12, 0)
    p.iop(9, v, "MAX", 12)
    p.iconst(12, DG_N - 2)
    p.iop(9, 9, "MIN", 12)
    p.iconst(12, DG_FIELDS.index(field) << 8 | 1)
    p.iop(9, 9, "+", 12)

    def old_at():                                # I1 = the field's last index's word
        p.lsh(0, 9, -8)
        p.lsh(0, 0, 2)
        p.iconst(12, old)
        p.iop(0, 12, "+", 0)
        p.seti(1, 0)

    def word_at():                               # I1 = the field's word R0 (an index)
        p.lsh(0, 0, 2)
        p.lsh(12, 9, -8)
        p.lsh(12, 12, 2 + 7)                     # x DG_N words
        p.iop(0, 12, "+", 0)
        p.iconst(12, base)
        p.iop(0, 12, "+", 0)
        p.seti(1, 0)

    def body():
        old_at()
        p.ldi(0, 0, 1)                           # R0 = the last index (0: none yet)

        def change():
            word_at()
            p.iconst(12, 0)
            p.sti(0, 1, 12)                      # the last index's word back to 0
            p.iconst(12, 0xFF)
            p.iop(0, 9, "AND", 12)
            word_at()
            p.iconst(12, DG_NAN)
            p.sti(0, 1, 12)                      # the new index's word: NaN
            old_at()
            p.iconst(12, 0xFF)
            p.iop(0, 9, "AND", 12)
            p.sti(0, 1, 0)
        p.iconst(12, 0xFF)
        p.iop(12, 9, "AND", 12)
        p.if_(12, "NE", 0, change, kind="i")
    assert DG_N == 1 << 7
    p.call("dgput", body)


def dg_float(p: Prog, field: str, f: int, scale: float, offset: float) -> None:
    """t45: FIELD = trunc(Ff x SCALE + OFFSET). Clobbers R0, R8, R9, R12, I1, Ff"""
    kmul(p, f, scale)
    kadd(p, f, offset)
    p.trunc(8, f)
    dg_put(p, field, 8)


# t57 (2026-12-22, the pop after t56): the followed voice's own samples. A trig on any VA4 voice follows it and captures
# its trig block and the next one, 64 output samples, with the last sample before them and the trig block's flags, gain
# at its start and ENVF. Each is held to 0..124 (samples x 150 + 62: 0.0067 a step, +-0.41) in SM_RAW as it comes; in
# the blocks after, SM_PER values a block are written where the unit's SCAN command (scripts/va4_popdiag.py) reads them
# (a value 0..124: three base-5 digits, each a run of 5 words, all 0 but one NaN), then the header: the voice, a capture
# count. A trig while one is written starts a new capture (the latest wins).
PD_AT = 0x6100                                   # L2, from the VA's state (after DG_END)
RG_SL, RG_I, RG_LEFT, RG_E, RG_N, RG_LAST, RG_K = (PD_AT + 4 * k for k in range(7))
# followed voice + 1; the next sample's value index; blocks left to capture; the next value to write (0: none);
# captures (mod 125); the followed voice's last output sample; a loop count
PD_RUNS = PD_AT + 0x60
PD_HEAD = ("sl", "n", "fl", "g0", "e1")          # voice + 1; captures; the trig block's flags, its gain at the start, ENVF
SM_PREV = len(PD_HEAD)                           # the last sample before the trig block
SM_N = 2 * BLOCK                                 # samples captured
PD_VALUES = SM_PREV + 1 + SM_N
PD_RUN = 15                                      # words a value: 3 digits x 5
PD_END = PD_RUNS + 4 * PD_RUN * PD_VALUES
SM_RAW = PD_END                                  # the values as captured, a word each
SM_END = SM_RAW + 4 * PD_VALUES
SM_SCALE, SM_MID = 150.0, 62
SM_PER = 4                                       # values written a block
assert 4 * 7 <= 0x60


def pd_value_at(k: int) -> int:
    """the L2 address of value K's run"""
    from ..waverider import dsp
    return dsp.VA_STATE_L2 + PD_RUNS + 4 * PD_RUN * k


def pd_put(p: Prog) -> None:
    """the value R8 (held to 0..124) into the run at R10. Clobbers R0, R8, R9, R11..R13, I1 (and I12: one subroutine)"""
    def body():
        p.iconst(12, 0)
        p.iop(8, 8, "MAX", 12)
        p.iconst(12, 124)
        p.iop(8, 8, "MIN", 12)
        for j in range(3):
            p.iconst(13, 13108)                  # v // 5 = v x 13108 >> 16 for v <= 124
            p.mul_ssi(9, 8, 13)
            p.lsh(9, 9, -16)
            p.iconst(12, 5)
            p.mul_ssi(11, 9, 12)
            p.iop(11, 8, "-", 11)                # the digit
            p.iconst(12, 20 * j)
            p.iop(0, 10, "+", 12)
            p.seti(1, 0)
            p.iconst(13, 0)
            for _ in range(5):
                p.stpost(1, 13)
            p.lsh(11, 11, 2)
            p.iop(0, 11, "+", 0)
            p.seti(1, 0)
            p.iconst(12, DG_NAN)
            p.sti(0, 1, 12)
            p.ipass(8, 9)
    p.call("pdput", body)


def _rg(name: int) -> int:
    from ..waverider import dsp
    return dsp.VA_STATE_L2 + name


def rg_following(p: Prog, then) -> None:
    """then(), if slot R9 is the one followed. Clobbers R8, R11, R12"""
    p.iconst(12, 1)
    p.iop(11, 9, "+", 12)
    p.ld(8, _rg(RG_SL))
    p.if_(8, "EQ", 11, then, kind="i")


def sm_raw(p: Prog, r: int) -> None:
    """SM_RAW[R11] = Rr. Clobbers R12, I1"""
    p.iconst(12, _rg(SM_RAW))
    p.lsh(11, 11, 2)
    p.iop(12, 12, "+", 11)
    p.lsh(11, 11, -2)
    p.seti(1, 12)
    p.sti(0, 1, r)


def sm_q(p: Prog, f: int) -> None:
    """R8 = Ff held to a value (x SM_SCALE + SM_MID, rounded). Clobbers F12"""
    kmul(p, f, SM_SCALE)
    kadd(p, f, SM_MID + 0.5)
    p.trunc(8, f)


def rg_flags(p: Prog) -> None:
    """R2 = the block's flags: 1 a trig (the frame's or owed), 2 a note-off, 4 the frame's own trig, 8 owed. I3 at the
    block's words. Clobbers R0..R2, R9, R12"""
    from ..perc import guard as G
    p.iconst(2, 0)
    ld(p, 0, "trig")
    p.iconst(12, 1)
    p.ifz(0, "NE", lambda: p.iop(2, 2, "OR", 12))
    ld(p, 0, "goff")
    p.iconst(12, 2)
    p.ifz(0, "NE", lambda: p.iop(2, 2, "OR", 12))
    ld(p, 9, "t")
    for addr, bit in ((PP.TRIG_WORD, 4), (G.OWED, 8)):
        p.iconst(1, 1)
        PP._shift_by(p, 1, 9)
        p.ld(0, addr)
        p.lsh(0, 0, -16)
        p.iop(0, 0, "AND", 1)
        p.iconst(12, bit)
        p.ifz(0, "NE", lambda: p.iop(2, 2, "OR", 12))


def rg_trig(p: Prog) -> None:
    """a trig to slot C['t']: follow it (a new voice: no last sample) and start a capture: the flags, gain at the start,
    ENVF and the last sample into SM_RAW. I3 at the block's words. Clobbers R0..R15, F4, F6, I1"""
    ld(p, 9, "t")
    p.iconst(12, 1)
    p.iop(9, 9, "+", 12)
    p.ld(8, _rg(RG_SL))

    def follow():
        p.st(_rg(RG_SL), 9)
        p.iconst(0, 0)
        p.st(_rg(RG_LAST), 0)
    p.if_(8, "NE", 9, follow, kind="i")
    p.iconst(8, 2)
    p.st(_rg(RG_LEFT), 8)
    p.iconst(8, 0)
    p.st(_rg(RG_E), 8)                           # a capture being written stops: this one is the latest
    rg_flags(p)
    p.iconst(11, PD_HEAD.index("fl"))
    sm_raw(p, 2)
    for f, w in (("g0", "apv"), ("e1", "ev")):
        ld(p, 4, w)
        kmul(p, 4, 124.0)
        kadd(p, 4, 0.5)
        p.trunc(8, 4)
        p.iconst(11, PD_HEAD.index(f))
        sm_raw(p, 8)
    p.ld(6, _rg(RG_LAST))
    sm_q(p, 6)
    p.iconst(11, SM_PREV)
    sm_raw(p, 8)
    p.iconst(8, SM_PREV + 1)
    p.st(_rg(RG_I), 8)


def sm_write(p: Prog) -> None:
    """SM_PER captured values into their runs, then (all written) the header's voice and count. Clobbers R0..R15, I1"""
    for _ in range(SM_PER):
        p.ld(11, _rg(RG_E))

        def one():
            p.iconst(12, 4 * PD_RUN)
            p.mul_ssi(10, 11, 12)
            p.iconst(12, pd_value_at(0))
            p.iop(10, 10, "+", 12)
            p.iconst(12, _rg(SM_RAW))
            p.lsh(13, 11, 2)
            p.iop(12, 12, "+", 13)
            p.seti(1, 12)
            p.ldi(8, 0, 1)
            p.iconst(12, 1)
            p.iop(11, 11, "+", 12)
            p.st(_rg(RG_E), 11)
            pd_put(p)
        p.iconst(12, PD_VALUES)
        p.if_(11, "LT", 12, lambda: p.ifz(11, "NE", one), kind="i")
    p.ld(11, _rg(RG_E))

    def header():
        p.ld(8, _rg(RG_N))
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)
        p.iconst(12, 125)
        p.if_(8, "GE", 12, lambda: p.iconst(8, 0), kind="i")
        p.st(_rg(RG_N), 8)
        for k, word in ((0, RG_SL), (1, RG_N)):
            p.ld(8, _rg(word))
            p.iconst(10, pd_value_at(k))
            pd_put(p)
        p.iconst(0, 0)
        p.st(_rg(RG_E), 0)
    p.iconst(12, PD_VALUES)
    p.if_(11, "GE", 12, header, kind="i")


def rg_play(p: Prog) -> None:
    """t57, in _play after the envelopes and the gain: a trig starts a capture. I3 at the block's words. Clobbers
    R0..R15, F4, F6, I1"""
    ld(p, 0, "trig")
    p.ifz(0, "NE", lambda: rg_trig(p))


def rg_rest(p: Prog) -> None:
    """t57, in prep's rest(): the followed voice is silent (its last sample 0; a capture still being taken is dropped);
    values still to write are written. Clobbers R0..R15, I1"""
    def row():
        p.iconst(8, 0)
        p.st(_rg(RG_LAST), 8)
        p.st(_rg(RG_LEFT), 8)
        sm_write(p)
    ld(p, 9, "t")
    rg_following(p, row)


def rg_finish(p: Prog, L: Layout, lane: int) -> None:
    """t57, at finish's end: LANE's slot, if followed: a block being captured, its 32 output samples into SM_RAW (the
    second: the capture is taken, writing starts); else values still to write. Its last sample kept. Clobbers R0..R15,
    I1, I4"""
    p.ld(9, L.scratch + 4 * W[f"lane{lane}"])

    def row():
        track_buffer(p, 4)
        p.ld(8, _rg(RG_LEFT))

        def take():
            def sample():
                p.ldpost(6, 4)
                p.fpass(5, 6)
                sm_q(p, 5)
                p.ld(11, _rg(RG_I))
                sm_raw(p, 8)
                p.iconst(12, 1)
                p.iop(11, 11, "+", 12)
                p.st(_rg(RG_I), 11)
            p.loop_r(15, BLOCK, sample, one=14)
            p.st(_rg(RG_LAST), 6)
            p.ld(8, _rg(RG_LEFT))
            p.iconst(12, -1)
            p.iop(8, 8, "+", 12)
            p.st(_rg(RG_LEFT), 8)

            def taken():
                p.iconst(8, PD_HEAD.index("fl"))
                p.st(_rg(RG_E), 8)
            p.ifz(8, "EQ", taken)

        def otherwise():
            p.ldi(6, BLOCK - 1, 4)
            p.st(_rg(RG_LAST), 6)
            sm_write(p)
        p.ifz(8, "NE", take, otherwise)
    rg_following(p, row)


def dg_count(p: Prog, field: str) -> None:
    """t45: FIELD's counter on by one (mod 127). Clobbers R0, R8, R9, R12, I1"""
    from ..waverider import dsp
    old = dsp.VA_STATE_L2 + DG_OLD + 4 * DG_FIELDS.index(field)
    p.ld(8, old)                                 # its index, 1 + the value shown (0: never): the next value
    p.iconst(12, DG_N - 2)
    p.if_(8, "GT", 12, lambda: p.iconst(8, 0), kind="i")
    dg_put(p, field, 8)


def fka(name: str) -> int:
    from ..waverider import dsp
    return dsp.VA_STATE_L2 + FK_T_AT + 4 * FKT.index(name)


def fkld(p: Prog, d: int, name: str) -> None:
    p.ld(d, fka(name))


def fkst(p: Prog, name: str, s: int) -> None:
    p.st(fka(name), s)


def fs_at(p: Prog) -> None:
    """I1 = the slot's state (the fork's words FK_SW). Clobbers R0"""
    ld(p, 0, "sbase")
    p.seti(1, 0)


def fsel_ge(p: Prog, a: int, b: int, d: int, s: int) -> None:
    """Fd = Fs if Fa >= Fb: a compare and a conditional pass, no jump"""
    p.e(f"COMP(F{a}, F{b});")
    p.e(f"IF GE F{d} = PASS F{s};")
    if p.run and p.F(a) >= p.F(b):
        p.setF(d, p.F(s))


def ldm3(p: Prog, d: int, i: int) -> None:
    """Rd = DM(Ii, M3): a load, then on two pairs (M3 is 4 words)"""
    p.e(f"R{d} = DM(I{i}, M3);")
    if p.run:
        p.r[d] = p.mem.get(p.i[i])
        p.i[i] += 4 * STEPS["M3"]


def fork_level(p: Prog, n: int) -> None:
    """in levels(): F4 the knob LEVn (its routes in it). The fork's LEVn route: that kept (lbn, of 127) and the mix's level
    127, the fork's level a sample on the oscillator's own samples (fk_lev). Clobbers R0, R5, R12"""
    def on():
        fkld(p, 5, f"l{n}")
        p.fconst(12, 0.0)

        def lev():
            kmul(p, 4, 1.0 / 127.0)
            fkst(p, f"lb{n}", 4)
            p.fconst(4, 127.0)
        p.if_(5, "NE", 12, lev)
    fkld(p, 0, "m")
    p.ifz(0, "NE", on)


def fork_pre(p: Prog, L: Layout) -> None:
    """after the envelope routes: the fork's fields, its trig, its fade and depths, its value now, its block-rate routes
    (the table) and its audio-rate ones (c1 c2 l1 l2 frq f2q: their depths summed)"""
    ld(p, 10, "k146")
    PP.half(p, 8, 168 + 2 * X4.FORK_BYTES[0][0], 10)
    p.lsh(0, 8, -12)
    fkst(p, "m", 0)
    p.ifz(0, "NE", lambda: _fork_on(p, L))


def _fork_on(p: Prog, L: Layout) -> None:
    ld(p, 10, "k146")
    for k, (slot, sh) in enumerate(X4.FORK_BYTES):
        PP.half(p, 8, 168 + 2 * slot, 10)
        if sh:
            p.lsh(8, 8, -sh)
        p.iconst(12, 0xFF)
        p.iop(8, 8, "AND", 12)
        fkst(p, f"y{k}", 8)
    for f, parts in X4.FORK_FIELDS.items():
        p.iconst(9, 0)
        at = 0
        for b, sh, w in parts:
            fkld(p, 8, f"y{b}")
            if sh:
                p.lsh(8, 8, -sh)
            p.iconst(12, (1 << w) - 1)
            p.iop(8, 8, "AND", 12)
            if at:
                p.lsh(8, 8, at)
            p.iop(9, 9, "OR", 8)
            at += w
        fkst(p, FK_NAMES[f], 9)
    # the rate a sample, of the oscillator's increment: |SPD - 64| 2^(M - 1) / 32768; its direction
    fkld(p, 8, "spd")
    p.iconst(12, 64)
    p.iop(8, 8, "-", 12)
    p.fconst(5, 1.0)
    p.ifz(8, "LT", lambda: (p.iconst(12, 0), p.iop(8, 12, "-", 8), p.fconst(5, -1.0)))
    fkst(p, "sgn", 5)
    fkld(p, 10, "m")
    p.iconst(12, 16)
    p.iop(10, 10, "-", 12)
    p.float_(4, 8, 10)
    fkst(p, "rat", 4)
    # its wave's pieces and phase offset (proto.fork.WAVES; RND as x itself, its values are made in fk_run)
    from ..va4.proto import fork as FKP
    fkld(p, 8, "wav")
    p.fconst(6, 0.0)
    for k, (o, d, A, B) in enumerate(FKP.WAVES + ((0.0, 1.0, (0.0, 1.0, 0.0), (0.0, 1.0, 0.0)),)):
        def put(o=o, d=d, A=A, B=B):
            for n, v in zip(("d", "a0", "a1", "a2", "b0", "b1", "b2"), (d,) + A + B):
                p.fconst(4, v)
                fkst(p, n, 4)
            p.fconst(6, o)
        p.iconst(12, k)
        p.if_(8, "EQ", 12, put, kind="i")
    fkld(p, 8, "sph")
    p.iconst(12, 0)
    p.float_(4, 8, 12)
    kmul(p, 4, 1.0 / 128.0)
    p.fop(4, 4, "+", 6)
    frac1(p, 4)
    fkld(p, 5, "sgn")
    p.fconst(12, 0.0)
    p.if_(5, "LT", 12, lambda: kadd(p, 4, 1.0))
    fkst(p, "base", 4)
    fkld(p, 8, "mode")
    p.fconst(4, FKP.LIM_FREE)
    for mode, lim in FKP.LIM.items():
        p.iconst(12, mode)
        p.if_(8, "EQ", 12, lambda lim=lim: p.fconst(4, lim), kind="i")
    fkst(p, "lim", 4)
    ld(p, 0, "trig")
    p.ifz(0, "NE", lambda: fork_trig(p))
    # FAD: the routes' level (the vibrato's law, from the trig); DEP A and B x it
    fkld(p, 8, "fad")
    p.iconst(12, 64)
    p.iop(8, 8, "-", 12)
    p.fconst(5, 1.0)

    def fade():
        p.iconst(12, 0)
        p.float_(4, 8, 12)
        fkst(p, "ma", 4)
        fabs(p, 4, 6)
        a4_step(p)
        ld(p, 5, "nft")
        p.fop(5, 5, "*", 0)
        kmul(p, 5, 1.0 / BDT)
        clamp(p, 5, 0.0, 1.0)
        fkld(p, 4, "ma")
        p.fconst(12, 0.0)
        p.if_(4, "GT", 12, lambda: (p.fconst(6, 1.0), p.fop(5, 6, "-", 5)))
    p.ifz(8, "NE", fade)
    for m, dep in (("ma", "da"), ("mb", "db")):
        fkld(p, 8, dep)
        p.iconst(12, 64)
        p.iop(8, 8, "-", 12)
        p.iconst(12, -6)
        p.float_(4, 8, 12)                       # DEP / 64
        p.fop(4, 4, "*", 5)
        fkst(p, m, 4)
    fk_now(p)
    fkst(p, "w0", 0)
    p.fconst(0, 0.0)
    for n in ("c1", "c2", "l1", "l2", "frq", "f2q"):
        fkst(p, n, 0)
    for m, i in (("ma", "ia"), ("mb", "ib")):
        fkld(p, 8, i)
        fkld(p, 4, m)
        for name, accs in FK_AUDIO.items():
            def acc(accs=accs):
                for a in accs:
                    fkld(p, 5, a)
                    p.fop(5, 5, "+", 4)
                    fkst(p, a, 5)
                p.iconst(8, -1)
            p.iconst(12, MOD_OF[name])
            p.if_(8, "EQ", 12, acc, kind="i")

        def block():                             # table[R8] += m w0
            fkld(p, 5, "w0")
            p.fop(4, 4, "*", 5)
            p.lsh(8, 8, 2)
            p.iconst(12, L.scratch + 4 * W["mod0"])
            p.iop(0, 12, "+", 8)
            p.seti(1, 0)
            p.ldi(5, 0, 1)
            p.fop(5, 5, "+", 4)
            p.sti(0, 1, 5)
        p.iconst(12, len(MODS))
        p.if_(8, "LT", 12, lambda: p.ifz(8, "GE", block), kind="i")
    if DIAG:                                     # t45: the diagnostic (DG_FIELDS): what was decoded, depths and
        for f in ("m", "j", "ia", "ib", "da", "db", "spd", "wav", "mode", "fad"):    # audio-rate sums (x 32, 64 the middle)
            fkld(p, 8, f)
            dg_put(p, f, 8)
        dg_count(p, "pre")
        for f in ("ma", "mb", "frq", "f2q", "c1"):
            fkld(p, 4, f)
            dg_float(p, f, 4, 32.0, 64.0)


def fk_draw(p: Prog) -> None:
    """a new random value (fr) from its seed (fs). I1 the slot's state. Clobbers R12, R13"""
    p.ldi(13, FK_SW["fs"], 1)
    lcg(p)
    p.sti(FK_SW["fs"], 1, 13)
    p.iconst(12, -31)
    p.float_(13, 13, 12)
    p.sti(FK_SW["fr"], 1, 13)


def fk_now(p: Prog, held: bool = True) -> None:
    """F0 = the fork's value at its progress now (HELD: HLD's held value in HLD). Clobbers R0..R2, R8, R12..R14, I1"""
    fs_at(p)
    fkld(p, 8, "wav")
    fkld(p, 2, "mode")

    def wave():
        p.ldi(0, FK_SW["fa"], 1)
        fkld(p, 1, "sgn")
        p.fop(0, 0, "*", 1)
        fkld(p, 1, "base")
        p.fop(0, 0, "+", 1)
        frac1(p, 0)
        fkld(p, 1, "d")

        def piece(c):
            fkld(p, 13, f"{c}2")
            p.fop(13, 13, "*", 0)
            fkld(p, 14, f"{c}1")
            p.fop(13, 13, "+", 14)
            p.fop(13, 13, "*", 0)
            fkld(p, 14, f"{c}0")
            p.fop(0, 13, "+", 14)
        p.if_(0, "LT", 1, lambda: piece("a"), lambda: piece("b"))

    def live():
        p.iconst(12, 6)
        p.if_(8, "EQ", 12, lambda: p.ldi(0, FK_SW["fr"], 1), wave, kind="i")
    if held:
        p.iconst(12, 2)
        p.if_(2, "EQ", 12, lambda: p.ldi(0, FK_SW["fh"], 1), live, kind="i")
    else:
        live()


def fork_trig(p: Prog) -> None:
    """the note's trig: HLD holds the value now; TRG ONE HLF start again (RND a new value). Clobbers R0..R2, R8, R9,
    R12..R14, I1"""
    fkld(p, 8, "mode")
    p.iconst(12, 2)
    p.if_(8, "EQ", 12, lambda: (fk_now(p, held=False), p.sti(FK_SW["fh"], 1, 0)), kind="i")
    fkld(p, 8, "mode")
    p.iconst(9, 1)
    p.ifz(8, "EQ", lambda: p.iconst(9, 0))
    p.iconst(12, 2)
    p.if_(8, "EQ", 12, lambda: p.iconst(9, 0), kind="i")

    def again():
        fs_at(p)
        p.fconst(0, 0.0)
        p.sti(FK_SW["fa"], 1, 0)
        fkld(p, 8, "wav")
        p.iconst(12, 6)
        p.if_(8, "EQ", 12, lambda: fk_draw(p), kind="i")
    p.ifz(9, "NE", again)


def fk_run(p: Prog, L: Layout) -> None:
    """the NB values into this lane's noise place, the progress (and RND's value, seed) on. inc, dinc, lim, base, sgn
    the block's. HLD: its held value NB times"""
    fs_at(p)
    lane_at(p, 12, L.nz)
    p.seti(4, 12)
    p.ldi(0, FK_SW["fa"], 1)
    fkld(p, 1, "inc")
    fkld(p, 2, "dinc")
    fkld(p, 3, "lim")
    fkld(p, 4, "base")
    fkld(p, 5, "sgn")
    p.iconst(13, 0)

    def step():
        p.fop(1, 1, "+", 2)
        p.fop(0, 0, "+", 1)
        p.fop(0, 0, "MIN", 3)
        p.trunc(12, 0)
        p.float_(14, 12, 13)
        p.fop(0, 0, "-", 14)

    def phases():
        def one():
            step()
            p.fop(14, 0, "*", 5)
            p.fop(14, 14, "+", 4)
            p.trunc(12, 14)
            p.float_(11, 12, 13)
            p.fop(14, 14, "-", 11)
            stpair(p, 4, 14)
        p.loop_r(15, NB, one)
        p.sti(FK_SW["fa"], 1, 0)
        # the wave, in place: c0 + c1 x + c2 x^2, piece B from d on
        lane_at(p, 12, L.nz)
        p.seti(4, 12)
        p.seti(2, 12)
        for r, n in ((6, "d"), (7, "a0"), (8, "a1"), (9, "a2"), (10, "b0"), (11, "b1"), (13, "b2")):
            fkld(p, r, n)

        def wv():
            ldpair(p, 0, 4)
            p.fop(1, 9, "*", 0)
            p.fop(1, 1, "+", 8)
            p.fop(1, 1, "*", 0)
            p.fop(1, 1, "+", 7)
            p.fop(2, 13, "*", 0)
            p.fop(2, 2, "+", 11)
            p.fop(2, 2, "*", 0)
            p.fop(2, 2, "+", 10)
            fsel_ge(p, 0, 6, 1, 2)
            stpair(p, 2, 1)
        p.loop_r(15, NB, wv)

    def randoms():
        p.ldi(6, FK_SW["fr"], 1)
        p.ldi(7, FK_SW["fs"], 1)

        def one():
            step()

            def draw():
                lcg(p, 7)
                p.iconst(12, -31)
                p.float_(6, 7, 12)
            p.ifz(12, "NE", draw)
            stpair(p, 4, 6)
        p.loop_r(15, NB, one)
        p.sti(FK_SW["fa"], 1, 0)
        p.sti(FK_SW["fr"], 1, 6)
        p.sti(FK_SW["fs"], 1, 7)

    def held():                                  # (the progress on all the same: its NB steps at once)
        p.fpass(14, 1)
        kmul(p, 14, float(NB))
        p.fpass(11, 2)
        kmul(p, 11, NB * (NB + 1) / 2.0)
        p.fop(14, 14, "+", 11)
        p.fop(0, 0, "+", 14)
        p.trunc(12, 0)
        p.float_(14, 12, 13)
        p.fop(0, 0, "-", 14)
        p.sti(FK_SW["fa"], 1, 0)
        p.ldi(6, FK_SW["fh"], 1)
        p.loop_r(15, NB, lambda: stpair(p, 4, 6))
    fkld(p, 8, "mode")
    fkld(p, 9, "wav")
    p.iconst(12, 2)

    def live():
        p.iconst(12, 6)
        p.if_(9, "EQ", 12, randoms, phases, kind="i")
    p.if_(8, "EQ", 12, held, live, kind="i")


def fk_exp(p: Prog, n: int, dt: tuple[str, str] | None = None, odd: bool = False) -> None:
    """N numbers 2^(F7 w) from the values at I4 (pairs; ODD: every other one, from I4) to I1 (pairs): x the oscillator's
    increment a sample (DT: its dt0 and ddt words), held under FK_DT_TOP. Clobbers R0, R2..R6, R8..R13, R15"""
    p.iconst(2, 0)
    p.iconst(3, 1)
    p.fconst(4, FK_EXP[2])
    p.fconst(5, FK_EXP[1])
    p.fconst(6, FK_EXP[0])
    if dt:
        ld(p, 8, dt[0])
        ld(p, 9, dt[1])
        p.fconst(10, FK_DT_TOP)

    def one():
        if odd:
            ldm3(p, 0, 4)
        else:
            ldpair(p, 0, 4)
        p.fop(0, 0, "*", 7)
        p.fix_by(11, 0, 2)
        p.float_(12, 11, 2)
        p.fop(0, 0, "-", 12)
        p.float_(13, 3, 11)
        p.fop(12, 4, "*", 0)
        p.fop(12, 12, "+", 5)
        p.fop(12, 12, "*", 0)
        p.fop(12, 12, "+", 6)
        p.fop(12, 12, "*", 0)
        p.fop(12, 12, "*", 13)
        p.fop(12, 12, "+", 13)
        if dt:
            p.fop(8, 8, "+", 9)
            p.fop(12, 12, "*", 8)
            p.fop(12, 12, "MIN", 10)
        stpair(p, 1, 12)
    p.loop_r(15, n, one)


def fork_gen(p: Prog, L: Layout) -> None:
    """after the controls (the increments known): the fork's values, then the ladder's and filter 2's factors (L2, for the
    pair pass), and the first oscillator's increments (the second's in fork_osc). No fork: the oscillators' fkp 0"""
    p.iconst(0, 0)
    st(p, "fkp1", 0)
    st(p, "fkp2", 0)
    fkld(p, 0, "m")
    p.ifz(0, "NE", lambda: _fork_gen(p, L))


def _fork_gen(p: Prog, L: Layout) -> None:
    fkld(p, 8, "j")
    fkld(p, 4, "rat")
    ld(p, 0, "dt01")
    ld(p, 1, "ddt1")
    p.ifz(8, "NE", lambda: (ld(p, 0, "dt02"), ld(p, 1, "ddt2")))
    p.fop(0, 0, "*", 4)
    p.fop(1, 1, "*", 4)
    fkst(p, "inc", 0)
    fkst(p, "dinc", 1)
    fs_at(p)
    p.iconst(0, 0)
    fkst(p, "gone", 0)
    for n, s in (("sa", "fa"), ("sr", "fr"), ("ss", "fs")):
        p.ldi(0, FK_SW[s], 1)
        fkst(p, n, 0)
    fk_run(p, L)
    # t45: the diagnostic: the generator ran; its first value (x 32, 64 the middle); its increment (x 4096)
    if DIAG:
        dg_count(p, "gen")
        lane_at(p, 12, L.nz)
        p.seti(1, 12)
        p.ldi(4, 0, 1)
        dg_float(p, "y", 4, 32.0, 64.0)
        fkld(p, 4, "inc")
        dg_float(p, "inc", 4, 4096.0, 0.0)

    def lane_bit(flag):                          # flags |= FLAG << the lane
        ld(p, 8, "n")
        p.iconst(9, flag)
        p.ifz(8, "NE", lambda: p.iop(9, 9, "+", 9))
        ld(p, 8, "flags")
        p.iop(8, 8, "OR", 9)
        st(p, "flags", 8)

    def lane_l2(at):                             # I1 = this lane's word of the L2 pairs at AT
        ld(p, 8, "n")
        p.lsh(8, 8, 2)
        p.iconst(12, at)
        p.iop(12, 12, "+", 8)
        p.seti(1, 12)

    def from_w(odd=False):
        lane_at(p, 12, L.nz)
        if odd:
            p.iconst(11, 8)
            p.iop(12, 12, "+", 11)
        p.seti(4, 12)

    def ladder():
        from_w()
        lane_l2(L.fkb)
        fkld(p, 7, "frq")
        kmul(p, 7, FK_OCT)
        fk_exp(p, NB)
        lane_bit(F_FKL)

    def f2():
        from_w(True)
        lane_l2(L.fkb + 8 * NB)
        fkld(p, 7, "f2q")
        kmul(p, 7, FK_OCT)
        fk_exp(p, BLOCK, odd=True)
        lane_bit(F_FKF)
        lane_at(p, 12, L.pairs)
        p.seti(2, 12)
        p.fconst(0, 1.0)
        stp(p, "fsel", 0)

    def osc1():
        from_w()
        lane_at(p, 12, L.o2)
        p.seti(1, 12)
        st(p, "fkp1", 12)
        fkld(p, 7, "c1")
        kmul(p, 7, 4.0)                          # x 48 semitones, in octaves
        fk_exp(p, NB, ("dt01", "ddt1"))
    p.fconst(12, 0.0)
    fkld(p, 4, "frq")
    p.if_(4, "NE", 12, ladder)
    p.fconst(12, 0.0)
    fkld(p, 4, "f2q")
    p.if_(4, "NE", 12, f2)
    ld(p, 8, "hold")                             # (sync on: no pitch from the fork)

    def pitch1():
        p.fconst(12, 0.0)
        fkld(p, 4, "c1")
        p.if_(4, "NE", 12, osc1)
    p.ifz(8, "EQ", pitch1)
    if DIAG:
        ld(p, 8, "flags")                        # t45: the diagnostic: the pair pass's fork bits (flags >> 2)
        p.lsh(8, 8, -2)
        dg_put(p, "flags", 8)


def fork_osc(p: Prog, L: Layout, after: bool) -> None:
    """around each oscillator's pass (`cnt` 2 the first, 1 the second). Before the second: its increments, over the
    fork's values (gone). After each: its LEV route (the second's, the values again if gone)"""
    def second_before():
        ld(p, 8, "hold")

        def go():
            fkld(p, 4, "c2")
            p.fconst(12, 0.0)

            def make():
                lane_at(p, 12, L.nz)
                p.seti(4, 12)
                p.seti(1, 12)
                st(p, "fkp2", 12)
                fkld(p, 7, "c2")
                kmul(p, 7, 4.0)
                fk_exp(p, NB, ("dt02", "ddt2"))
                p.iconst(0, 1)
                fkst(p, "gone", 0)
                for i, k in ((1, 2), (2, 1)):    # (the second oscillator's pass: I1 at its words, I2 the first's)
                    p.iconst(0, L.scratch + 4 * W[f"p{k}"])
                    p.seti(i, 0)
            p.if_(4, "NE", 12, make)
        p.ifz(8, "EQ", go)

    def lev(n):
        def go():
            if n == 2:
                def again():
                    fs_at(p)
                    for w, s in (("sa", "fa"), ("sr", "fr"), ("ss", "fs")):
                        fkld(p, 0, w)
                        p.sti(FK_SW[s], 1, 0)
                    fk_run(p, L)
                fkld(p, 0, "gone")
                p.ifz(0, "NE", again)
            lane_at(p, 12, L.nz)
            p.seti(4, 12)
            ld(p, 12, f"out{n}")
            p.seti(1, 12)
            p.seti(2, 12)
            fkld(p, 5, f"lb{n}")
            fkld(p, 6, f"l{n}")
            p.fconst(7, 0.0)
            p.fconst(8, 1.0)

            def one():
                ldpair(p, 0, 4)
                p.fop(0, 0, "*", 6)
                p.fop(0, 0, "+", 5)
                p.fop(0, 0, "MAX", 7)
                p.fop(0, 0, "MIN", 8)
                ldpair(p, 1, 1)
                p.fop(1, 1, "*", 0)
                stpair(p, 2, 1)
            p.loop_r(15, NB, one)
        fkld(p, 4, f"l{n}")
        p.fconst(12, 0.0)
        p.if_(4, "NE", 12, go)

    def on():
        ld(p, 8, "cnt")
        p.iconst(12, 2)
        if after:
            p.if_(8, "EQ", 12, lambda: lev(1), lambda: lev(2), kind="i")
        else:
            p.if_(8, "NE", 12, second_before, kind="i")
    fkld(p, 0, "m")
    p.ifz(0, "NE", on)


def fk_pairs(p: Prog, L: Layout, flag: int, at: int, dst: int, n: int) -> None:
    """the pair pass (scalar): each lane whose fork moves this loop (FLAG << lane) copies its N factors from the L2 pairs
    at AT into the L1 pairs at DST, any other lane takes ones there. Clobbers R0, R8, R12, R15, I1, I2"""
    for lane in (0, 1):
        p.iconst(0, at + 4 * lane)
        p.seti(1, 0)
        p.iconst(0, dst + 4 * lane)
        p.seti(2, 0)
        p.ld(8, L.scratch + 4 * W["flags"])
        p.iconst(12, flag << lane)
        p.iop(8, 8, "AND", 12)

        def copy():
            def one():
                ldpair(p, 0, 1)
                stpair(p, 2, 0)
            p.loop_r(15, n, one)

        def ones():
            p.fconst(0, 1.0)
            p.loop_r(15, n, lambda: stpair(p, 2, 0))
        p.ifz(8, "NE", copy, ones)


def filter2_controls(p: Prog) -> None:
    """filter 2's block (proto.voice.f2_coeffs): a1..a3 ramped from the last block's, m0..m2 for its type, into the lane's
    words. The ENVF level (ev) and the note (cur) as the ladder has them"""
    ld(p, 10, "k146")
    PP.half(p, 8, 168 + 2 * F2_TYPE, 10)
    p.lsh(8, 8, -8)
    p.iconst(12, 6)
    p.iop(8, 8, "MIN", 12)
    st(p, "ft", 8)

    def moved(d, slot, mod, lo, hi, b=0.0):
        fltr(p, d, slot)
        if b:
            kadd(p, d, b)
        ld(p, 12, f"mod{MOD_OF[mod]}")
        kmul(p, 12, 127.0, 10)
        p.fop(d, d, "+", 12)
        clamp(p, d, lo, hi, 10)
    moved(4, F2_FREQ, "F2FRQ", 0.0, 127.0)
    kmul(p, 4, math.log2(1000.0) / 127.0)
    kadd(p, 4, math.log2(20.0))
    st(p, "ex", 4)
    fltr(p, 4, F2_TRK, whole=True)
    kmul(p, 4, 1.0 / (32.0 * 12.0))
    ld(p, 5, "cur")
    kadd(p, 5, -48.0)
    p.fop(4, 4, "*", 5)
    ld(p, 5, "ex")
    p.fop(4, 4, "+", 5)
    st(p, "ex", 4)
    moved(4, F2_DEP, "F2DEP", -64.0, 63.0, -64.0)
    kmul(p, 4, 8.0 / 64.0)
    ld(p, 5, "ev")
    p.fop(4, 4, "*", 5)
    ld(p, 0, "ex")
    p.fop(0, 0, "+", 4)
    clamp(p, 0, 3.0, math.log2(F2_TOP))
    exp2(p)
    p.fpass(2, 0)
    tanpi(p, RATE)
    st(p, "ey", 2)                               # g
    moved(4, F2_RESO, "F2RES", 0.0, 127.0)
    kmul(p, 4, -math.log2(2.0 / F2_KMIN) / 127.0)
    kadd(p, 4, 1.0)
    p.fpass(0, 4)
    exp2(p)                                      # k
    ld(p, 8, "ft")
    p.iconst(12, 6)
    p.if_(8, "EQ", 12, lambda: kmul(p, 0, 0.5), kind="i")   # PK: k halved (flat at RES 0)
    st(p, "ex", 0)
    # t47: filter 2's diagnostic (DG_FIELDS "2t".."2q"): type, FREQ, TRK, DEP as read; ENVF x 100; the F2FRQ route x 32
    # (64 = 0); g x 2000 (fc = atan(g) x RATE / pi); k x 32
    if DIAG:
        ld(p, 8, "ft")
        dg_put(p, "2t", 8)
        for f, slot, whole in (("2f", F2_FREQ, False), ("2k", F2_TRK, True), ("2d", F2_DEP, False)):
            fltr(p, 4, slot, whole=whole)
            dg_float(p, f, 4, 1.0, 0.0)
        for f, w, sc, off in (("2e", "ev", 100.0, 0.0), ("2m", f"mod{MOD_OF['F2FRQ']}", 32.0, 64.0),
                              ("2g", "ey", 2000.0, 0.0), ("2q", "ex", 32.0, 0.0)):
            ld(p, 4, w)
            dg_float(p, f, 4, sc, off)
        ld(p, 0, "ex")                           # (k again)
    # t44: g ramped from the last block's (qg), k, and fsel 0 for filter2_fm (every voice: a lane's words stay finite)
    stp(p, "fk", 0)
    ld(p, 0, "sbase")
    p.seti(1, 0)
    ld(p, 2, "ey")
    p.ldi(3, FK_SW["qg"], 1)
    p.fconst(12, 0.0)
    p.if_(3, "EQ", 12, lambda: p.fpass(3, 2))
    p.sti(FK_SW["qg"], 1, 2)
    stp(p, "fg", 3)
    p.fop(2, 2, "-", 3)
    kmul(p, 2, 1.0 / BLOCK)
    stp(p, "fdg", 2)
    p.fconst(0, 0.0)
    stp(p, "fsel", 0)
    ld(p, 0, "ex")                               # (k again, for a1..a3 below)
    ld(p, 2, "ey")
    p.fop(3, 2, "+", 0)
    p.fop(3, 3, "*", 2)
    kadd(p, 3, 1.0)
    recip(p, 4, 3, 5)                            # a1
    p.fop(5, 4, "*", 2)                          # a2
    p.fop(6, 5, "*", 2)                          # a3
    for q, r, a, dn in (("q1", 4, "fa1", "fd1"), ("q2", 5, "fa2", "fd2"), ("q3", 6, "fa3", "fd3")):
        ld(p, 7, q)                              # where the last block's ramp ended (0: none yet)
        p.fconst(12, 0.0)
        p.if_(7, "EQ", 12, lambda r=r: p.fpass(7, r))
        st(p, q, r)
        stp(p, a, 7)
        p.fop(r, r, "-", 7)
        kmul(p, r, 1.0 / BLOCK)
        stp(p, dn, r)
    ld(p, 0, "ex")
    p.fconst(1, 1.0)
    p.fop(1, 1, "-", 0)                          # 1 - k
    neg(p, 2, 0)                                 # -k
    one, zero, mone = 3, 6, 7
    p.fconst(one, 1.0)
    p.fconst(zero, 0.0)
    p.fconst(mone, -1.0)
    ms = [(zero, zero, one), (zero, one, one), (zero, one, zero), (one, 1, mone), (one, 2, mone), (one, 2, zero),
          (one, 1, zero)]                        # LP2 LP1 BP HP1 HP2 BS PK: out = m0 x + m1 bp + m2 lp
    ld(p, 8, "ft")
    for k, m in enumerate(ms):
        def put(m=m):
            for n, r in zip(("fm0", "fm1", "fm2"), m):
                stp(p, n, r)
        p.iconst(12, k)
        p.if_(8, "EQ", 12, put, kind="i")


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

    def free(fm=False):
        def one():
            if fm:                               # t44: the sample's own increment (the fork's pitch in it)
                ldpair(p, 2, 2)
            else:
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

    def free_any():
        lo(p, 12, "fkp")
        p.ifz(12, "NE", lambda: (p.seti(2, 12), free(True)), free)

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
    p.ifz(12, "EQ", free_any, synced)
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

    def sub(fm=False):
        def one():
            if fm:                               # t44: the oscillator's own increment a sample, x the sub's ratio
                ldpair(p, 2, 2)
                p.fop(2, 2, "*", 3)
            else:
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
    lo(p, 12, "fkp")

    def fm():                                    # F3 = the sub's ratio: F2 (dt0 x it) / dt0
        p.seti(2, 12)
        lo(p, 11, "dt0")
        recip(p, 13, 11, 14)
        p.fop(3, 2, "*", 13)
        sub(True)
    p.ifz(12, "NE", fm, sub)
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


def ladder(drive: bool = False, fm: bool = False) -> K.Body:
    """vasynth.ladder.ZdfLadderPort.step (2026-12-14, Eugene's B), FDB's way back, the drive after it and the DC block: a
    sample of the buffer in place. The loop solved inside the sample: R = 1 / (D + g N) a stage (N/D its tanh's gain,
    tanh's [5/4] Pade of the clipped state), the input's gain exact past the clamp, 6 reciprocals (RECIPS and a Newton step;
    two for the stages'). In true units (the mix's, 2026-12-14); fb holds the last v3. A lane without the drive has dry 1, wet 0 and the same
    bits as the plain loop gives"""
    b = K.Body(("ladder_dr" if drive else "ladder") + ("_fm" if fm else ""))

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
    if fm:                                       # t44: g x the fork's factor (held under gtop), in the factor's place
        b.st("f", 0, b.clip(b.mul(g, b.ld("f", 0)), b.const("gtop")))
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
        gi = b.mul(b.ld("f", ("post", "M4", STEPS["M4"]) if i == 3 else 0) if fm else w("G"), w(f"m{i}"))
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


def filter2(fm: bool = False) -> K.Body:
    """VA4: filter 2 (proto.voice.filter2), a TPT state-variable filter at 48 kHz on a sample of the buffer in place: a1..a3
    ramped a sample on, v3 = x - z2, bp = a1 z1 + a2 v3, lp = z2 + a2 z1 + a3 v3, out = m0 x + m1 bp + m2 lp. One body for
    all seven types (m0..m2 pick it), so a lane's type never changes the other's"""
    b = K.Body("filter2_fm" if fm else "filter2")

    def w(n):
        return b.ld("w", n)
    a = []
    for j in (1, 2, 3):
        v = b.add(w(f"fa{j}"), w(f"fd{j}"))
        b.st("w", f"fa{j}", v)
        a.append(v)
    if fm:                                       # t44 (FM): a1..a3 from g ramped x the fork's factor and k, where fsel 1
        g = b.add(w("fg"), w("fdg"))
        b.st("w", "fg", g)
        gf = b.clip(b.mul(g, b.ld("f", ("post", "M4", STEPS["M4"]))), b.const("f2top"))
        den = b.add(b.const("one"), b.mul(gf, b.add(gf, w("fk"))))
        r = b.recips(den)
        for _ in range(2):
            r = b.mul(r, b.sub(b.const("two"), b.mul(den, r)))
        af = [r, b.mul(gf, r)]
        af.append(b.mul(gf, af[1]))
        sel = w("fsel")
        a = [b.add(a[j], b.mul(sel, b.sub(af[j], a[j]))) for j in range(3)]
    x = b.ld("x", 0)
    s1, s2 = w("z1"), w("z2")
    v3 = b.sub(x, s2)
    v1 = b.add(b.mul(a[0], s1), b.mul(a[1], v3))
    v2 = b.add(b.add(s2, b.mul(a[1], s1)), b.mul(a[2], v3))
    b.st("w", "z1", b.sub(b.add(v1, v1), s1))
    b.st("w", "z2", b.sub(b.add(v2, v2), s2))
    o = b.add(b.add(b.mul(w("fm0"), x), b.mul(w("fm1"), v1)), b.mul(w("fm2"), v2))
    b.st("x", ("post", "M4", STEPS["M4"]), o)
    return b


BODIES = {"mix": mix, "mix_am": lambda: mix(True), "ladder": ladder, "ladder_dr": lambda: ladder(True), "drive": drive,
          "ladder_fm": lambda: ladder(False, True), "ladder_dr_fm": lambda: ladder(True, True),
          "filter2_fm": lambda: filter2(True),
          "halfband": halfband, "filter2": filter2}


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

    def lad(fm):                                 # t44: FM, the fork's factor a sample on g (I1, in the noise's place)
        sfx, a2, cs = ("_fm", {"w": 3, "x": 4, "f": 1}, {**TANH, "gtop": FK_G_TOP}) if fm else ("", at, TANH)

        def driven():
            packed_loop(p, "ladder_dr" + sfx, NB, a2, cs, LOFF)
            p.iconst(0, L.buf + 8 * HIST)
            p.seti(4, 0)
            p.iconst(0, L.pairs + 4 * 32 + 8 * DRIVE_AT)
            p.seti(3, 0, "I3: the drive's window of the ladder's words")
            packed_loop(p, "drive", NB, at, TANH, LOFF_D)
        chosen(F_DRIVE, driven, lambda: packed_loop(p, "ladder" + sfx, NB, a2, cs, LOFF))

    def lad_fm():
        fk_pairs(p, L, F_FKL, L.fkb, L.nz, NB)
        p.iconst(0, L.nz)
        p.seti(1, 0)
        lad(True)
    chosen(3 * F_FKL, lad_fm, lambda: lad(False))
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
    p.iconst(0, L.scratch + F2_AT)               # VA4: filter 2 on the 48 kHz outputs, in place
    p.seti(3, 0, "I3: filter 2's words")
    p.iconst(0, L.buf)
    p.seti(4, 0)

    def f2_fm():                                 # t44: the fork's F2FRQ (I1, in the second oscillator's place)
        fk_pairs(p, L, F_FKF, L.fkb + 8 * NB, L.o2, BLOCK)
        p.iconst(0, L.o2)
        p.seti(1, 0)
        packed_loop(p, "filter2_fm", BLOCK, {"w": 3, "x": 4, "f": 1}, {"one": 1.0, "two": 2.0, "f2top": FK_G_TOP}, FOFF)
    chosen(3 * F_FKF, f2_fm, lambda: packed_loop(p, "filter2", BLOCK, {"w": 3, "x": 4}, {}, FOFF))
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
    if DIAG:
        stock_filter_diag(p, L)
    stock_filter_off(p)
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
    # t58 (the pop, 2026-12-22: the t57 readout and va-pop6.aif): a note starts a block after its trig, as stock's machines'
    # do. On a trig block the DN2 may fade or mute the slot's block after the machines ran (stock's trigger fade, set
    # under a condition; t56's clearing of it in prep came too early), which took a VA4 note's first block away and let
    # the next come in at full level. So the trig block fades the voice's old sound to 0 (amp_gain, "ntr"), and the note
    # and its note-off (delayed with it, so their order holds) start the block after, from 0
    ld(p, 12, "sbase")                           # "pq": the last block's trig bit, its note-off bit << 16
    p.seti(1, 12)
    p.ldi(4, SW["pq"], 1)
    p.lsh(5, 4, -16)
    p.iconst(12, 0xFFFF)
    p.iop(4, 4, "AND", 12)
    ld(p, 6, "goff")
    p.lsh(6, 6, 16)
    p.iop(6, 6, "OR", 0)
    p.sti(SW["pq"], 1, 6)
    p.st(L.scratch + 4 * W["ntr"], 0)
    p.st(L.scratch + 4 * W["trig"], 4)
    p.st(L.scratch + 4 * W["goff"], 5)
    p.ipass(0, 4)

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
    # 2026-12-19 (Eugene, va-batch2: DEL 40+ often silent): never while ENVF rises: the ladder may be shut, the voice
    # quiet, and it would rest before its filter opened. VA4: our ENVF's stage (1 attack), from the slot's state
    p.ld(12, L.scratch + 4 * W["sbase"])
    p.seti(1, 12)
    p.ldi(4, SW["stage"], 1)
    p.iconst(12, 1)
    p.if_(4, "EQ", 12, lambda: p.iconst(2, 0), kind="i")
    p.ldi(4, SW["ast"], 1)                       # 2026-12-21: nor while AMP rises (a slow exponential attack starts under -96 dB)
    p.if_(4, "EQ", 12, lambda: p.iconst(2, 0), kind="i")
    # t54 (optimization 2, Eugene 2026-12-22): rest as soon as AMP has ended (its level and the gain the last block ended
    # at both exactly 0, not rising) instead of after 64 quiet blocks (43 ms): those blocks were silent anyway (gain 0)
    def ended():
        p.ldi(4, SW["ge"], 1)

        def done():
            p.ldi(4, SW["ast"], 1)
            p.iconst(12, 1)
            p.if_(4, "NE", 12, lambda: p.ifz(0, "EQ", lambda: p.iconst(2, 1)), kind="i")
        p.ifz(4, "EQ", done)
    p.ldi(4, SW["av"], 1)
    p.ifz(4, "EQ", ended)

    def rest():
        ld(p, 0, "sbase")                        # (a sound that has died is not one to slide from)
        p.seti(1, 0)
        p.iconst(0, 0)
        p.sti(SW["gate"], 1, 0)
        settle(p)
        zero_out(p)
        if DIAG:
            rg_rest(p)                           # t52: the pop readout
    p.ifz(2, "NE", rest, lambda: _play(p, L))


SETTLED = ("s0", "s1", "s2", "s3", "fb", "dx", "dy", "hs") + KM + F2K + (
    "av", "ast", "ev", "stage", "e2v", "e2st", "g", "q1", "q2", "q3", "ag", "agd", "ge", "sr")


def settle(p: Prog) -> None:
    """t50 (2026-12-22, Eugene's pops): a resting voice settles as an analog one does when it goes quiet: the ladder's,
    the mix's and filter 2's states, the halfband's history, AMP, ENVF and ENV2 at 0 and idle, the ramps from this
    block's values. Its next note starts clean (before: frozen as the rest found it, so a voice rested while still
    sounding came back with that state: a one-sample step at the note's start, SHARC runner x13.8, model x11.9). The
    oscillators' phases, the unit's tolerances (m0..m3, cv, do) and the seeds stay: the A4's oscillators run free.
    Every resting block (it costs less than a played one by far). Slot state at I1. Clobbers R1, R11, R12, R15, I4"""
    p.iconst(1, 0)
    for n in SETTLED:
        p.sti(SW[n], 1, 1)
    p.sti(FK_SW["qg"], 1, 1)
    ld(p, 12, "sbase")
    p.iconst(11, 4 * NS)
    p.iop(12, 12, "+", 11)
    p.seti(4, 12)
    p.loop_r(15, HIST, lambda: p.stpost(4, 1))


R_DSPFILTER = 0x1DC                              # a track record's DSP filter number (dnfw.mfx.program's)


def stock_filter_diag(p: Prog, L: Layout) -> None:
    """t47: the diagnostic's "sr" and "sc": slot R9's record filter number and the chain's cached copy, as stock left them
    this block (1 Multimode: what stock_filter_off then turns off). R9 the slot again after. Clobbers R0, R8, R11, R12, I1"""
    for f in ("sr", "sc"):
        if f == "sr":
            p.lsh(12, 9, 9)
            p.lsh(11, 9, 5)
            p.iop(12, 12, "+", 11)
            p.lsh(11, 9, 4)
            p.iop(12, 12, "+", 11)
            p.lsh(11, 9, 2)
            p.iop(12, 12, "+", 11)
            p.iconst(11, PP.RECORDS + R_DSPFILTER)
        else:
            p.lsh(12, 9, 2)
            p.iconst(11, FCACHE)
        p.iop(12, 11, "+", 12)
        p.seti(1, 12)
        p.ldi(8, 0, 1)
        dg_put(p, f, 8)
        p.ld(9, L.t)


def stock_filter_off(p: Prog) -> None:
    """VA4: no stock FLTR (the Multimode) on slot R9's track: its record's DSP filter number 0, every block (as dnfw.mfx's
    effects; stock reads it after wr_va). Filter 2 is ours. Clobbers R11..R13, I1"""
    assert PP.RECORD_STRIDE == 0x234
    p.lsh(12, 9, 9)
    p.lsh(13, 9, 5)
    p.iop(12, 12, "+", 13)
    p.lsh(13, 9, 4)
    p.iop(12, 12, "+", 13)
    p.lsh(13, 9, 2)
    p.iop(12, 12, "+", 13)
    p.iconst(11, PP.RECORDS)
    p.iop(12, 11, "+", 12)
    p.seti(1, 12)
    p.iconst(13, 0)
    p.sti(R_DSPFILTER // 4, 1, 13, "no stock filter on this track")
    # t47 (2026-12-21, Eugene's unit: 004/005 silent until F2FRQ ~55..63 = stock's Multimode at its own law on top of our
    # filter 2): the record alone does not stop it. The dispatch copies the record into its per-track cache before the
    # machines render, and the chain renders by the cache (SHARC runner, out/va4/fwrite.py, fscan.py: the cache found at
    # 0x254ad4 + 4 t; record 0 at PING_SW: 16 Multimode renders a block as before; record and cache 0: 15, track 0's gone).
    # The next block's unpack and dispatch set both again (and run its setup), so both are written every block.
    p.lsh(12, 9, 2)
    p.iconst(11, FCACHE)
    p.iop(12, 11, "+", 12)
    p.seti(1, 12)
    p.sti(0, 1, 13, "nor the chain's cached copy")


FADE_FLAGS = (0x2578B8, 0x2578C8)                # stock's u8 a voice: its block fades out (0x1c1f1e's track sums,
                                                 # 0x1c244d's); its send gains dip to 0 (the mixer, 0x1c1738)


def stock_fade_off(p: Prog) -> None:
    """t56 (the pop, 2026-12-22): no stock trigger fade on slot R9. The engine sets both flags on a note (before the
    dispatch; cleared every block) to fade the slot's OLD sound out over the block, for machines whose new note starts a
    block later. VA4's new note starts in that block (from 0, or from the old note's level, t53), so the fade wiped it
    and the next block came in at full level: a one-sample jump (va-pop.aif, va-pop2.aif). VA4 fades its own retrigs,
    so the flags go, every block. Clobbers R10..R13, I1"""
    p.lsh(12, 9, -2)
    p.lsh(12, 12, 2)                             # 4 (t >> 2): the word with slot t's byte
    p.iconst(11, 3)
    p.iop(11, 11, "AND", 9)
    p.lsh(11, 11, 3)                             # 8 (t & 3): its bit
    p.iconst(13, 0xFF)
    PP._shift_by(p, 13, 11)
    p.iconst(11, -1)
    p.iop(13, 11, "-", 13)                       # ~(0xFF << 8 (t & 3))
    for base in FADE_FLAGS:
        p.iconst(11, base)
        p.iop(11, 11, "+", 12)
        p.seti(1, 11)
        p.ldi(10, 0, 1)
        p.iop(10, 10, "AND", 13)
        p.sti(0, 1, 10, "no stock fade on this slot")


FCACHE = 0x254AD4                                # the chain's per-track DSP filter number (record +0x1dc's copy), + 4 t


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
    for n in KL + KM + F2K:
        p.ldpost(0, 4)
        stp(p, n, 0)
    lane_at(p, 12, L.buf)
    p.seti(1, 12)
    for _ in range(HIST):
        p.ldpost(0, 4)
        stpair(p, 1, 0)
    p.fconst(0, 0.0)                             # VA4: no route moves anything until routes() (the note's reads)
    for k in range(len(MODS)):
        st(p, f"mod{k}", 0)
    knob(p, 4, "DRFT")
    kmul(p, 4, 1.0 / 127.0)
    st(p, "drft", 4)
    ld(p, 0, "ge")                               # 2026-12-21: AMP's level as the last block left it; t48: x the
    st(p, "apv", 0)                              # velocity it had (a retrig at another velocity no longer jumps the
    # gain, Eugene's pops); t53: the gain the last block really ended at (ge, amp_gain's: AMP x velocity, but held to
    # GAIN_RISE a block on a sounding voice); bit for bit AMP x velocity wherever the rise was not held
    ld(p, 0, "trig")
    ld(p, 2, "goff")

    def let_go():
        p.iconst(0, 0)
        st(p, "gate", 0)
        env_off(p, ENVF)                         # VA4: both envelopes let go (unless their LEN is set)
        env_off(p, ENV2)
        env_off(p, AMP)                          # 2026-12-21: and AMP (no LEN)
    p.ifz(0, "NE", lambda: note_on(p), lambda: p.ifz(2, "NE", let_go))
    envelopes(p)
    amp_gain(p)
    if DIAG:
        rg_play(p)                               # t49/t52: the pop readout
    routes(p, L)
    fork_pre(p, L)                               # t44: the tuning fork's block-rate routes (before any knob is read)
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
    fork_gen(p, L)                               # t44 (the noise is made after the oscillators: its place holds the fork's)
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
        fork_osc(p, L, False)
        oscillator(p)
        fork_osc(p, L, True)
    p.loop(L.scratch + 4 * W["cnt"], 2, one)
    lane_at(p, 12, L.pairs)                      # (t44: noise after the oscillators: I2 back on the lane's words)
    p.seti(2, 12)
    noise(p, L)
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
    for base, names in ((PAIR_AT, KL), (MIX_AT, KM), (F2_AT, F2K)):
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
    assert SW["agd"] == SW["ag"] + 1
    slot_state(p, 12, L, SW["ag"])               # 2026-12-15: the note's velocity, on the way to the track; 2026-12-21:
    p.seti(1, 12)                                # x AMP (ours), ramped across the block from the last one's
    p.ldi(3, 0, 1)
    p.ldi(5, 1, 1)
    for _ in range(BLOCK):
        p.fop(3, 3, "+", 5)                      # (before the load: the product reads no result of the line before
        ldpair(p, 0, 4)                          # it but the load's, as before)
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
    if DIAG:
        rg_finish(p, L, lane)                    # t52: the pop readout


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
    assert end + 0x48 <= dsp.VA_STATE_L2 + FK_T_AT and FK_END <= DG_AT and DG_END <= PD_AT and dsp.VA_SCRATCH_DM + SCRATCH_BYTES <= dsp.REGION[1]
    assert FK_END <= dsp.VA_STATE_BYTES
    # quasmod 1.0-t10: TSTRETCH's data follows the VA's state at +0x2400, so the readouts' words (DG_*, PD_*, SM_*) have
    # no room there: a DIAG build needs its own home for them first (va4 only, never merged).
    assert not DIAG or SM_END <= dsp.VA_STATE_BYTES, "DIAG's readout words (to +%#x) need a home: TSTRETCH's data is at +%#x" % (SM_END, dsp.VA_STATE_BYTES)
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
