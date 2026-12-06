"""v0.637: the Monomachine's FILT and its delay (EFX's DTIM DSND DFB DBAS DWID) as FLTR-column machines,
post-sum per track (as dnfw.mfx2's effects), at 1x (owner, 2026-11-23: "Maybe you can do times 1 over
sampled. I don't need ... an amplitude envelope or ... bit crushing, but I do want to maintain how it
manages its filter, delay, and chorus").

**MNM FILT** (filter type 11; page 1 BASE WDTH HPQ LPQ / ATK DEC BOFS WOFS, the Monomachine's FILT page):
the Monomachine's kernel A chain, P:$4F5..$56C and $5FF..$6CD (research/mnmfx/chain_notes.md), at 48 kHz:
- the filter envelope, attack-decay, restarted by each of the track's notes (the MnM's FiltTrig): its level
  0..1 rises by y:$141800[ATK] a Monomachine block (16 samples at 44.1 kHz) until it passes 1, then falls
  by y:$141A00[DEC] to 0 (DEC 127: holds). The words are the Monomachine's own; per our call (16 samples
  at 48 kHz) each is scaled by 44.1/48, so the times in seconds are the Monomachine's.
- the two cutoffs as the Monomachine computes them, in its index (128 an octave):
  hp = 16 BASE - 128 + env sq(BOFS) $700 (at most $700), lp = hp + 16 WDTH + env sq(WOFS) $700 (at least
  0); sq(v) = 4 x |x|, x = v/128 - 1/2 (the chip's signed square: BOFS, WOFS bipolar about 64).
- each index's frequency is the Monomachine's own: its coefficient tables x:$141A98 (cos) and x:$142158
  (sin) by index give w0 at its filters' 88.2 kHz; f = w0 88200 / 2 pi (about 3.6 Hz 2^(i/128) .. 20.9 kHz
  at $63F). Here each filter is a 2-pole state-variable filter (trapezoidal) at that f, in Hz, at 48 kHz
  1x: LP then HP in series, as the chip (its LP at $5FF, its HP at $6CD). g = tan(pi f / 48000).
- resonance: LPQ / HPQ 0..127 -> the damping k = 2 - 1.85 (Q/127)^0.75 (k 2: no peak; 0.15: a strong
  peak, short of oscillation, as the Monomachine's top LPQ). [An approximation of the chip's Q curve,
  x:$142F06 with the LPQ terms at P:$611..$61D: not lifted.]

**MNM DLY** (filter type 12; page 1 DTIM DSND DFB DBAS / DWID): the Monomachine's delay (its manual,
pp. 41-42): a single tap, always at the tempo: DTIM in 256th notes (64 a beat); changing DTIM or the
tempo speeds the loop up or slows it down (no gap, no click: a tape's loop, the chip's own way: its loop
is a fixed memory read at a varying speed); DSND the send, bipolar (below 64: the stereo image kept;
above: ping-pong, v0.639: the voice's (L + R) / 2 into the left loop alone and the echoes crossing in the
feedback, so they go left, right, left ... whatever the voice's pan; v0.637/v0.638 swapped left and right
into the loop, which a centred voice, the same on both sides, never heard: the owner, 2026-11-24,
"Width and ping pong need to be stereo, no exceptions"); DFB the feedback (64: the
echoes stay; above, they grow until they distort); DBAS a high pass and DWID a low pass above it, in the
loop. Here: a loop of N words a channel read at the speed N / (the delay in samples), linear between
words; the words passed are written with the loop's input (CCD-like at long delays, as the chip).
"""
from __future__ import annotations

import math

from ..perc.dsl import Prog
from .chorus import LEVEL, MNM_RATE

MFILT, MDLY, MCHN, MCHN2 = 11, 12, 13, 14           # v0.638: MCHN, FILT then the delay on one voice (dnfw.mfx2.program)
# v0.642 (owner, 2026-11-25: "The Monomachine's delay does not sound DSP-accurate ... Don't fake it"): the delay
# is now the Monomachine's own (its kernel A, P:$982..$B4C, research chain.lst; docs/v0642-mnm-delay.md): a
# line of 16,384 words a channel at 44.1 kHz (LEN here: the same 0.3715 s at 48 kHz), the delay D moved toward
# the DTIM's target at most 4 samples a 16-sample block, read meanwhile at 0.75 (longer) or 1.25 (shorter)
# its speed: the glide's fixed intervals, about -5 and +4 semitones (the "oddly chromatic" sound); a target past
# the line: D at its longest and the line written and read at the rate R = D / target, a one-pole on its input
# (the chip's table by R); DTIM (n + 1) / 64 of a beat (its table: 0x8000 (n + 1)). Until v0.641 a tape's loop
# of 8,192 words read at a speed, every word written as a CCD's mean: resampled at every time (the crunch), a
# p-locked time near zero jumping the speed fifty-fold (the cut-outs)
RATIO = 48000.0 / 44100.0
LEN = 17834                                 # a channel's line, words (+ a guard word, word 0's copy)
THRESH = 16384.0 * RATIO                    # a target at or past this: the long mode (D at DMAX, R < 1)
DMAX = 16368.0 * RATIO                      # the chip's $3FF0
STEP = 4.0                                  # D's most a 16-sample block (the chip's, the same in samples)
KR = 1.0 - 0.9 ** (44100.0 / 48000.0)       # R's one-pole a 16-sample block (the chip's 0.1 at 44.1 kHz)
N = LEN                                     # (the line, for the program's room: two of N + 2 words)
IDX_MAX = 0x700
G_WORDS = (IDX_MAX >> 1) + 2                 # by index / 2 (1/64 of an octave a word)
RATE = 48000.0

# state words (a track's 256 bytes; word 0 the effect it holds)
S = {"kind": 0, "env": 2, "stage": 3, "lp1L": 4, "lp2L": 5, "hp1L": 6, "hp2L": 7,
     "lp1R": 8, "lp2R": 9, "hp1R": 10, "hp2R": 11,
     "ph": 12, "hpL": 13, "lpL": 14, "hpR": 15, "lpR": 16, "dtim": 17, "aL": 18, "aR": 19, "an": 20,
     # v0.642, the Monomachine's delay: D, R, the last word written (W), the high pass's last inputs, the
     # input's one-pole, the last line inputs (the decimation's), a started flag (0: D and R from the target)
     "D": 21, "R": 22, "W": 23, "ypL": 24, "ypR": 25, "inL": 26, "inR": 27, "liL": 28, "liR": 29, "up": 30, "dql1": 31, "dql2": 32, "dqr1": 33, "dqr2": 34,
     "time_key": 35, "time_target": 36, "rate_target": 37}
C_NAMES = (["P0", "P1", "P2", "P3", "P4", "P5", "P6", "P7"]
           + ["gl", "kl", "gh", "kh", "a1l", "a2l", "a3l", "a1h", "a2h", "a3h", "v", "snd", "fb", "chb", "chl",
              "x", "t1", "i", "cnt", "bufL", "bufR", "pp", "tempo"]
           + ["D0", "D1", "D2", "D3", "D4"]                    # v0.638: MCHN's delay knobs (its page 2)
           + ["T", "RT", "rs", "inc", "ghp", "cin", "snd2", "invR", "Rn", "pos", "wl", "wr", "dl", "dr",
              "il", "ir", "cur", "pp2", "cutoff", "resonance", "color"])                         # v0.642: the delay's block words
DLY_CELLS = ("P0", "P1", "P2", "P3", "P4")                     # MNM DLY's: DTIM DSND DFB DBAS DWID (dly_prepare's I4)
CHAIN_DLY_CELLS = ("D0", "D1", "D2", "D3", "D4")                # MCHN's


def _w24(v: int) -> float:
    return (v - (1 << 24) if v & 0x800000 else v) / 2.0 ** 23


def tables(words) -> list[float]:
    """WORDS(addr, n) -> the Monomachine's words. -> G (IDX_MAX + 2: tan(pi f(i) / 48000) by index),
    ATK (128: the attack's step a call), DEC (128: the decay's), KQ (128: damping by Q), then MNM DLY's
    HP and LP one-pole coefficients (128 each: DBAS; DBAS + DWID as an index 0..254 -> 256)"""
    cos = words(0x141A98, 0x640)
    sin = words(0x142158, 0x640)
    g = []
    for i2 in range(G_WORDS):
        i = 2 * i2
        j = min(i, 0x63F)
        w0 = math.atan2(_w24(sin[j]), _w24(cos[j]))
        f = w0 * 88200.0 / (2 * math.pi)
        if i > 0x63F:                           # past the chip's last word: on at its rate
            f *= 2.0 ** ((i - 0x63F) / 128.0)
        f = min(f, 0.45 * RATE)
        g.append(math.tan(math.pi * f / RATE))
    s = (MNM_RATE / RATE)                       # the chip's step a 16-sample block -> ours
    atk = [_w24(v) * s for v in words(0x141800, 128)]
    dec = [_w24(v) * s for v in words(0x141A00, 128)]
    kq = [2.0 - 1.85 * (q / 127.0) ** 0.75 for q in range(128)]
    return g + atk + dec + kq + dly_coefs(words) + list(words(0x144C49, 128)) + [MAGIC]


def dly_coefs(words) -> list[float]:
    """v0.642: the delay's one-pole coefficients, the chip's (x:$144AC7, 129 words: DBAS's, then x:$144B48,
    129: by R), each made 48 kHz's (k' = 1 - (1 - k)^(44.1/48)): DBAS's high pass reads word DBAS, the low
    pass word DBAS + DWID (0..254: past 128 it reads on into the second table, as the chip's), the input's
    one-pole word 129 + 128 R"""
    raw = words(0x144AC7, 129) + words(0x144B48, 129)
    out = []
    for v in raw:
        k = min(max(_w24(v), 0.0), 0.999999)
        out.append(1.0 - (1.0 - k) ** (44100.0 / 48000.0))
    return out


# v0.637: the tables' last word, checked before either effect runs: tables that are not there (or
# not these) leave the track dry rather than run on whatever the memory holds
MAGIC = 1234.5625                               # exact in float32: 0x449A5200
MAGIC_BITS = 0x449A5200
TABLE_WORDS = G_WORDS + 128 * 3 + 258 + 128 + 1  # G, ATK, DEC, KQ, delay coefficients, DTIM reciprocals, MAGIC


class Layout:
    def __init__(self, scratch: int, tables_at: int, chans: int = 2, level: float = LEVEL):
        """v0.638: CHANS 1, the filter slot's mono voice (L's code alone, so its words are the stereo
        run's with L = R, bit for bit), LEVEL the samples' scale (dnfw.mfx2.chorus.Layout)"""
        self.chans, self.level = chans, level
        self.C = {n: scratch + 4 * i for i, n in enumerate(C_NAMES)}
        self.g = tables_at
        self.atk = self.g + 4 * G_WORDS
        self.dec = self.atk + 4 * 128
        self.kq = self.dec + 4 * 128
        self.dco = self.kq + 4 * 128               # v0.642: the delay's coefficients (dly_coefs)
        self.dtim_rates = self.dco + 4 * 258
        self.magic = self.dtim_rates + 4 * 128


def _tab(p: Prog, d: int, base: int, idx: int, n: int) -> None:
    """Fd = the float at BASE + 4 R(idx), R(idx) first held to 0..N-1 (v0.637: whatever a knob, a
    state or a table holds, the read stays inside the table: no wild address). Clobbers R12, I1."""
    p.iconst(12, n - 1)
    p.iop(idx, idx, "MIN", 12)
    p.iconst(12, 0)
    p.iop(idx, idx, "MAX", 12)
    p.lsh(12, idx, 2)
    p.iconst(13, base)
    p.iop(12, 13, "+", 12)
    p.seti(1, 12)
    p.ldi(d, 0, 1)


def _knob(p: Prog, d: int, C, name: str) -> None:
    """Rd = the knob P* as an integer 0..127 (truncated). Clobbers F(d)."""
    p.ld(d, C[name])
    p.trunc(d, d)


def _clamp(p: Prog, r: int, lo: float, hi: float, t: int) -> None:
    p.fconst(t, hi)
    p.fop(r, r, "MIN", t)
    p.fconst(t, lo)
    p.fop(r, r, "MAX", t)


def _sq(p: Prog, d: int, C, name: str) -> None:
    """Fd = 4 x |x|, x = P/128 - 1/2 (the chip's signed square). Clobbers F12."""
    p.ld(d, C[name])
    p.fconst(12, 1.0 / 128.0)
    p.fop(d, d, "*", 12)
    p.fconst(12, 0.5)
    p.fop(d, d, "-", 12)
    p.fconst(12, 0.0)
    p.fop(12, 12, "-", d)
    p.fop(12, 12, "MAX", d)                    # |x|
    p.fop(d, d, "*", 12)
    p.fconst(12, 4.0)
    p.fop(d, d, "*", 12)


def _svf_coefs(p: Prog, L: Layout, gname: str, kname: str, names) -> None:
    """a1 = 1 / (1 + g (g + k)), a2 = g a1, a3 = g a2 into C NAMES. Clobbers F0..F3."""
    C = L.C
    p.ld(0, C[gname])
    p.ld(1, C[kname])
    p.fop(1, 0, "+", 1)
    p.fop(1, 0, "*", 1)
    p.fconst(2, 1.0)
    p.fop(1, 1, "+", 2)
    from ..perc.machines import _recip_inline
    _recip_inline(p, 3, 1, 13)                 # F3 = 1 / F1 (clobbers R12, F13)
    p.st(C[names[0]], 3)
    p.fop(3, 3, "*", 0)
    p.st(C[names[1]], 3)
    p.fop(3, 3, "*", 0)
    p.st(C[names[2]], 3)


def filt_prepare(p: Prog, L: Layout, trig: int) -> None:
    """the envelope a call, then the two cutoffs and dampings. R(trig) nonzero: a note restarts it."""
    C = L.C
    p.ifz(trig, "NE", lambda: (p.fconst(0, 0.0), p.sti(S["env"], 2, 0), p.iconst(0, 0), p.sti(S["stage"], 2, 0)))
    p.ldi(4, S["env"], 2)
    p.ldi(5, S["stage"], 2)

    def attack():
        _knob(p, 6, C, "P4")
        _tab(p, 0, L.atk, 6, 128)
        p.fop(4, 4, "+", 0)
        p.fconst(0, 1.0)
        p.if_(4, "GE", 0, lambda: (p.fconst(4, 1.0), p.iconst(5, 1), p.sti(S["stage"], 2, 5)), kind="f")

    def decay():
        _knob(p, 6, C, "P5")
        _tab(p, 0, L.dec, 6, 128)
        p.fop(4, 4, "-", 0)
        p.fconst(0, 0.0)
        p.fop(4, 4, "MAX", 0)
    p.ifz(5, "EQ", attack, decay)
    p.sti(S["env"], 2, 4)
    # hp = 16 BASE - 128 + env sq(BOFS) $700, <= $700; lp = hp + 16 WDTH + env sq(WOFS) $700, >= 0
    _sq(p, 7, C, "P6")
    p.fop(7, 7, "*", 4)
    p.fconst(0, float(IDX_MAX))
    p.fop(7, 7, "*", 0)
    p.ld(0, C["P0"])
    p.fconst(1, 16.0)
    p.fop(0, 0, "*", 1)
    p.fconst(1, -128.0)
    p.fop(0, 0, "+", 1)
    p.fop(7, 7, "+", 0)
    _clamp(p, 7, -1.0e6, float(IDX_MAX), 0)
    _sq(p, 8, C, "P7")
    p.fop(8, 8, "*", 4)
    p.fconst(0, float(IDX_MAX))
    p.fop(8, 8, "*", 0)
    p.ld(0, C["P1"])
    p.fconst(1, 16.0)
    p.fop(0, 0, "*", 1)
    p.fop(8, 8, "+", 0)
    p.fop(8, 8, "+", 7)
    _clamp(p, 8, 0.0, float(IDX_MAX), 0)
    _clamp(p, 7, 0.0, float(IDX_MAX), 0)
    p.trunc(9, 8)
    p.lsh(9, 9, -1)
    _tab(p, 0, L.g, 9, G_WORDS)
    p.st(C["gl"], 0)
    p.trunc(9, 7)
    p.lsh(9, 9, -1)
    _tab(p, 0, L.g, 9, G_WORDS)
    p.st(C["gh"], 0)
    _knob(p, 9, C, "P3")
    _tab(p, 0, L.kq, 9, 128)
    p.st(C["kl"], 0)
    _knob(p, 9, C, "P2")
    _tab(p, 0, L.kq, 9, 128)
    p.st(C["kh"], 0)
    _svf_coefs(p, L, "gl", "kl", ("a1l", "a2l", "a3l"))
    _svf_coefs(p, L, "gh", "kh", ("a1h", "a2h", "a3h"))


def filt_block(p: Prog, L: Layout) -> None:
    """16 stereo samples at I0 (L; R at +32 words), state I2. LP then HP, each channel."""
    C = L.C
    for ch, off in ((0, 0), (1, 32))[:L.chans]:
        sfx = "L" if ch == 0 else "R"
        p.e("R8 = I0;")
        if p.run:
            p.r[8] = p.i[0]
        if off:
            p.iconst(12, 4 * off)
            p.iop(8, 8, "+", 12)
        p.seti(3, 8, "the channel's samples")

        def one(sfx=sfx):
            p.ldi(0, 0, 3)
            _svf_one(p, L, "l", S["lp1" + sfx], S["lp2" + sfx], False)
            _svf_one(p, L, "h", S["hp1" + sfx], S["hp2" + sfx], True)
            _clamp(p, 0, -8.0 * L.level, 8.0 * L.level, 1)
            p.stpost(3, 0)
        p.loop_r(10, 16, one, one=12)


def _svf_one(p: Prog, L: Layout, a: str, s1: int, s2: int, hp: bool | None) -> None:
    """F0 = the SVF's LP (or HP) of F0: a1 a2 a3 C a1x a2x a3x (x 'l' or 'h'), states s1 s2 (I2).
    v3 = v0 - ic2; v1 = a1 ic1 + a2 v3; v2 = ic2 + a2 ic1 + a3 v3; ic1 = 2 v1 - ic1; ic2 = 2 v2 - ic2;
    LP = v2, HP = v0 - k v1 - v2. Clobbers F1..F7; dynamic DCUT also uses R8/R9."""
    C = L.C
    x = a
    p.ldi(1, s1, 2)
    p.ldi(2, s2, 2)
    p.fop(3, 0, "-", 2)
    p.ld(4, C["a1" + x])
    p.fop(4, 4, "*", 1)
    p.ld(5, C["a2" + x])
    p.fop(6, 5, "*", 3)
    p.fop(4, 4, "+", 6)                        # v1
    p.fop(5, 5, "*", 1)
    p.fop(5, 2, "+", 5)
    p.ld(6, C["a3" + x])
    p.fop(6, 6, "*", 3)
    p.fop(5, 5, "+", 6)                        # v2
    p.fop(6, 4, "+", 4)
    p.fop(6, 6, "-", 1)
    _clamp(p, 6, -64.0 * L.level, 64.0 * L.level, 7)
    p.sti(s1, 2, 6)
    p.fop(6, 5, "+", 5)
    p.fop(6, 6, "-", 2)
    _clamp(p, 6, -64.0 * L.level, 64.0 * L.level, 7)
    p.sti(s2, 2, 6)
    def highpass():
        p.ld(6, C["k" + x])
        p.fop(6, 6, "*", 4)
        p.fop(0, 0, "-", 6)
        p.fop(0, 0, "-", 5)
    if hp is None:                              # DCUT: only the new positive half selects HP
        p.ld(8, C["cutoff"])
        p.iconst(9, 127)
        p.if_(8, "GT", 9, highpass, lambda: p.fpass(0, 5), kind="i")
    elif hp:
        highpass()
    else:
        p.fpass(0, 5)


# ---- MNM DLY ----------------------------------------------------------------------------------------
def _floor(p: Prog, d: int, s: int) -> None:
    """Rd = floor(Fs) for Fs >= 0 (TRUNC). """
    p.trunc(d, s)


def dly_prepare(p: Prog, L: Layout) -> None:
    """v0.642, the Monomachine's delay, once a 16-sample block (its P:$982..$A53): the knobs DTIM DSND DFB DBAS
    DWID at I4 (MNM DLY's P0..P4, MNM F+D's D0..D4), C tempo the frame's tempo word (BPM x 120; 0: 120);
    state I2. The target T = (DTIM + 1) / 64 of a beat; past the line: T = DMAX and RT = the chip's rate
    (Tick x x:$144C49[DTIM] x $21D10: about DMAX / the target), else RT = 1. D moves to T at most STEP, its
    read 0.75 (up) or 1.25 (down) its speed, only while R is 1 (1023/1024 and up); R moves to RT by KR, only
    while D is at DMAX. The read starts D behind the first word this block writes; the one-poles' words; the
    send squared, the feedback; 1 / R for the decimation."""
    C = L.C
    from ..perc.machines import _recip_inline
    p.ld(0, C["tempo"])
    p.ifz(0, "EQ", lambda: p.iconst(0, 14400))
    p.ldi(2, 0, 4, "DTIM")
    # P:$985..$992 rounds the lock half up before addressing the two ROM tables.
    p.fconst(3, 0.5)
    p.fop(2, 2, "+", 3)
    p.trunc(2, 2)
    # Both frame decoders clamp DTIM to 0..127 before this call.
    p.lsh(8, 0, 7)
    p.iop(8, 8, "OR", 2)
    p.ldi(9, S["time_key"], 2)

    def retarget():
        p.sti(S["time_key"], 2, 8)
        # The frame supplies BPM*120. The 56300 uses an integer tick (BPM*24).
        # For any unsigned frame word, SSF with ceil(2^31/5) divides it by five.
        p.iconst(8, 2)
        p.iop(0, 8, "+", 0)
        p.iconst(8, 0x1999999A)
        p.mul_ssf(0, 0, 8)
        p.iconst(10, 1)
        p.iop(0, 0, "MAX", 10)
        p.iconst(12, 0)
        p.float_(6, 0, 12)
        _recip_inline(p, 1, 6, 13)
        p.iconst(12, 23)
        p.fix_by(1, 1, 12)
        # Convert the nearest quotient to floor($800000 / tick).
        p.mul_ssi(8, 0, 1)
        p.iconst(9, 0x800000)
        p.if_(8, "GT", 9, lambda: p.iop(1, 1, "-", 10), kind="i")
        # P:$982..$9A1 truncates the tempo product BEFORE multiplying by row+1.
        # SSF returns the high signed fractional word, i.e. floor(a*b / 2^31).
        p.lsh(1, 1, 5)
        p.iconst(12, 0x791FD0 << 8)
        p.mul_ssf(1, 1, 12)
        p.iconst(12, -8)
        p.float_(1, 1, 12)
        p.iop(3, 10, "+", 2)
        p.iconst(12, 0)
        p.float_(3, 3, 12)
        p.fop(3, 3, "*", 1)                    # original line distance at 44.1 kHz
        p.fconst(5, 16384.0)
        p.fconst(6, RATIO)
        p.fop(1, 3, "*", 6)
        p.fconst(4, 1.0)

        def long():
            # Floor(4*$21D10*tick*X:$144C49[row] / 2^24), the native Q24 rate.
            # The threshold above bounds tick to 7750 in this branch.
            p.lsh(8, 2, 2)
            p.iconst(9, L.dtim_rates)
            p.iop(8, 9, "+", 8)
            p.seti(1, 8)
            p.ldi(4, 0, 1)
            p.iconst(12, 8)
            p.fix_by(4, 4, 12)
            p.iconst(7, 2 * 0x21D10)
            p.mul_ssi(7, 0, 7)
            p.mul_ssf(4, 7, 4)
            p.iconst(12, -24)
            p.float_(4, 4, 12)
            p.fconst(1, DMAX)
        p.if_(3, "GE", 5, long, kind="f")
        p.sti(S["time_target"], 2, 1)
        p.sti(S["rate_target"], 2, 4)

    p.if_(8, "NE", 9, retarget, kind="i")
    p.ldi(3, S["time_target"], 2)
    p.ldi(4, S["rate_target"], 2)
    p.st(C["T"], 3)
    p.st(C["RT"], 4)
    # Start at the requested time and rate, retaining the line on subsequent turns.
    p.ldi(0, S["up"], 2)

    def first():
        p.sti(S["D"], 2, 3)
        p.sti(S["R"], 2, 4)
        p.iconst(0, 1)
        p.sti(S["up"], 2, 0)
    p.ifz(0, "EQ", first)
    p.ldi(4, S["D"], 2)
    p.ldi(7, S["R"], 2)
    p.fpass(5, 4)
    p.fconst(6, 1.0)
    p.fconst(8, 1023.0 / 1024.0)

    def glide():
        p.fop(9, 3, "-", 4)
        _clamp(p, 9, -STEP, STEP, 8)
        p.fop(5, 4, "+", 9)
        p.if_(4, "LT", 3, lambda: p.fconst(6, 0.75), kind="f")
        p.if_(4, "GT", 3, lambda: p.fconst(6, 1.25), kind="f")
    p.if_(7, "GE", 8, glide, kind="f")
    # R toward RT, while D (as it was) is at its longest
    p.fconst(8, DMAX - 0.001)

    def rmove():
        p.ld(9, C["RT"])
        p.fop(9, 9, "-", 7)
        p.fconst(10, KR)
        p.fop(9, 9, "*", 10)
        p.fop(7, 7, "+", 9)
    p.if_(4, "GE", 8, rmove, kind="f")
    p.sti(S["R"], 2, 7)
    p.sti(S["D"], 2, 5)
    p.st(C["Rn"], 7)
    p.fop(6, 6, "*", 7)
    p.st(C["inc"], 6, "the read speed times R")
    # the read's start: the block's first word (W + R) less floor(D), held to 0..LEN
    p.ldi(0, S["W"], 2)
    p.fop(0, 0, "+", 7)
    _floor(p, 9, 5)
    p.iconst(12, 0)
    p.float_(1, 9, 12)
    p.fop(0, 0, "-", 1)
    p.fconst(1, float(LEN))
    # 0 <= W < LEN, 0 < R <= 1, and 1 <= floor(D) < LEN for every frame tempo.
    p.ifz(0, "LT", lambda: p.fop(0, 0, "+", 1), kind="f")
    p.st(C["rs"], 0)
    p.st(C["pos"], 0)
    _recip_inline(p, 0, 7, 13)
    p.st(C["invR"], 0)
    # the coefficients: DBAS's high pass (c, and its gain 1 - c/2), DBAS + DWID's low pass, the input's by R
    p.ldi(0, 3, 4, "DBAS")
    p.trunc(9, 0)
    p.iconst(12, 127)
    p.iop(9, 9, "MIN", 12)
    p.iconst(12, 0)
    p.iop(9, 9, "MAX", 12)
    p.st(C["i"], 9)
    _tab(p, 0, L.dco, 9, 258)
    p.st(C["chb"], 0)
    p.fconst(1, -0.5)
    p.fop(1, 0, "*", 1)
    p.fconst(2, 1.0)
    p.fop(1, 1, "+", 2)
    p.st(C["ghp"], 1)
    p.ldi(0, 4, 4, "DWID")
    p.trunc(10, 0)
    p.iconst(12, 127)
    p.iop(10, 10, "MIN", 12)
    p.iconst(12, 0)
    p.iop(10, 10, "MAX", 12)
    p.ld(9, C["i"])
    p.iop(10, 9, "+", 10)
    p.iconst(12, 254)
    p.iop(10, 10, "MIN", 12)
    _tab(p, 0, L.dco, 10, 258)
    p.st(C["chl"], 0)
    p.ld(0, C["Rn"])
    p.fconst(1, 128.0)
    p.fop(0, 0, "*", 1)
    p.trunc(9, 0)
    p.iconst(12, 129)
    p.iop(9, 12, "+", 9)
    _tab(p, 0, L.dco, 9, 258)
    p.st(C["cin"], 0)
    # the send: (|DSND - 64| / 64)^2, below 1 (the chip's 24 bits); the feedback DFB / 64; ping-pong DSND > 64
    p.ldi(0, 1, 4, "DSND")
    p.fconst(1, 64.0)
    p.fop(0, 0, "-", 1)
    p.st(C["snd"], 0)
    p.fconst(1, 0.0)
    p.fop(1, 1, "-", 0)
    p.fop(0, 0, "MAX", 1)
    p.fconst(1, 1.0 / 64.0)
    p.fop(0, 0, "*", 1)
    p.fconst(1, 1.0 - 2.0 ** -23)
    p.fop(0, 0, "MIN", 1)
    p.fop(0, 0, "*", 0)
    # Flt+Dly v2 adds a polarity-inverted wet send for negative DSND.
    # The original MnM and sounds saved with the old type keep unsigned gain.
    p.ldi(8, S["kind"], 2)
    p.iconst(9, MCHN2)
    def signed_send():
        p.ld(1, C["snd"])
        p.ifz(1, "LT", lambda: (p.fconst(1, -1.0), p.fop(0, 0, "*", 1)), kind="f")
    p.if_(8, "EQ", 9, signed_send, kind="i")
    p.st(C["snd2"], 0)
    p.ldi(0, 2, 4, "DFB")
    p.fconst(1, 1.0 / 64.0)
    p.fop(0, 0, "*", 1)
    p.st(C["fb"], 0)
    p.iconst(0, 0)
    p.st(C["color"], 0)
    def color_prepare():
        # A fully open, unresonant extra filter is a bit-exact bypass.
        p.ld(8, C["cutoff"])
        p.ld(9, C["resonance"])
        p.iconst(0, 127)
        p.iop(0, 0, "-", 8)
        p.iop(0, 0, "OR", 9)
        p.st(C["color"], 0)
        def coefficients():
            # Existing words 0..127 retain their exact LP coefficients. The
            # added 128..254 range raises HP cutoff away from neutral 127.
            p.iconst(10, 127)
            p.if_(8, "GT", 10, lambda: p.iop(8, 8, "-", 10), kind="i")
            # G holds every second MnM cutoff index. 6.25 steps per dial
            # unit use the measured table up to index 1586 at full travel.
            p.lsh(10, 8, 2)
            p.lsh(11, 8, 1)
            p.iop(10, 10, "+", 11)
            p.lsh(11, 8, -2)
            p.iop(8, 10, "+", 11)
            _tab(p, 0, L.g, 8, G_WORDS)
            p.st(C["gl"], 0)
            _tab(p, 0, L.kq, 9, 128)
            p.st(C["kl"], 0)
            _svf_coefs(p, L, "gl", "kl", ("a1l", "a2l", "a3l"))
        p.ifz(0, "NE", coefficients)
    p.ldi(8, S["kind"], 2)
    p.iconst(9, MCHN2)
    p.if_(8, "EQ", 9, color_prepare, kind="i")


def _rd(p: Prog, L: Layout, buf: str, d: int) -> None:
    """Fd = the line BUF read at C pos (0 <= pos < LEN), linear between its words (the guard word past the
    last is word 0's copy). Clobbers R0, R1, R8, R9, R12, R13, I1"""
    C = L.C
    p.ld(0, C["pos"])
    p.trunc(8, 0)
    p.iconst(12, 0)
    p.float_(1, 8, 12)
    p.fop(0, 0, "-", 1)                        # F0 the fraction
    p.lsh(8, 8, 2)
    p.ld(9, C[buf])
    p.iop(8, 9, "+", 8)
    p.seti(1, 8)
    p.ldi(d, 0, 1)
    p.ldi(1, 1, 1)
    p.fop(1, 1, "-", d)
    p.fop(1, 1, "*", 0)
    p.fop(d, d, "+", 1)


def dly_block(p: Prog, L: Layout) -> None:
    """v0.642: 16 stereo samples at I0 (L at +0, R at +32 words); the lines at C bufL, bufR (LEN + 1 words
    each); state I2. Each sample, each side: the line read at the read's place (linear between words), the
    chip's high pass (out its state; state (1 - c) state + (1 - c/2)(in - the last in)) then its low pass (out
    its state; state + c2 (in - state)): the echo; out the dry and the echo; the line's input the feedback x
    the echo and the send x the dry through its one-pole (out its state), ping-pong (DSND above 64, v0.639:
    the voice's (L + R) / 2 into L's line alone, the echoes crossed); the line written where the write moves
    past a word (R a sample: each word R = 1, else the input between two samples, linear)."""
    C = L.C
    stereo = L.chans == 2
    p.e("R8 = I0;")
    if p.run:
        p.r[8] = p.i[0]
    p.st(C["t1"], 8)

    def one():
        echoes = []
        for side, buf, hpw, lpw, ypw, inw, outk, dk in (("L", "bufL", S["hpL"], S["lpL"], S["ypL"], S["inL"], "wl", "dl"),
                                                        ("R", "bufR", S["hpR"], S["lpR"], S["ypR"], S["inR"], "wr", "dr"))[:L.chans]:
            _rd(p, L, buf, 2)                      # F2 the line's word
            # the high pass: out its state
            p.ldi(4, hpw, 2)
            p.fpass(3, 4)                          # F3 its output
            p.ldi(5, ypw, 2)
            p.sti(ypw, 2, 2)
            p.fop(5, 2, "-", 5)
            p.ld(6, C["ghp"])
            p.fop(5, 5, "*", 6)
            p.ld(6, C["chb"])
            p.fop(6, 6, "*", 4)
            p.fop(4, 4, "-", 6)
            p.fop(4, 4, "+", 5)
            p.sti(hpw, 2, 4)
            # the low pass: out its state
            p.ldi(4, lpw, 2)
            p.st(C[outk], 4, f"{side}'s echo")
            p.fop(5, 3, "-", 4)
            p.ld(6, C["chl"])
            p.fop(5, 5, "*", 6)
            p.fop(4, 4, "+", 5)
            p.sti(lpw, 2, 4)
            p.ld(1, C[outk], "the uncoloured wet output; no extra work on bypass")
            p.ld(8, C["color"])
            def color_echo():
                p.ld(0, C[outk])
                key = "dq" + side.lower()
                _svf_one(p, L, "l", S[key + "1"], S[key + "2"], None)
                p.st(C["x"], 0)
                # T9: the new HP half is an output colour, not another filter
                # inside the protected MnM resampling/feedback loop. Keep the
                # T6 LP feedback path for all existing words 0..127.
                p.ld(8, C["cutoff"])
                p.iconst(9, 127)
                p.if_(8, "LE", 9, lambda: p.st(C[outk], 0), kind="i")
                p.ld(1, C["x"], "wet output, at the original float32 rounding boundary")
            p.ifz(8, "NE", color_echo)
            # out: the dry and the echo
            p.ld(8, C["t1"])
            p.seti(3, 8)
            p.ldi(0, 0 if side == "L" else 32, 3)
            p.st(C[dk], 0, f"{side}'s dry")
            p.fop(1, 0, "+", 1)
            _clamp(p, 1, -8.0 * L.level, 8.0 * L.level, 2)
            p.sti(0 if side == "L" else 32, 3, 1)
            # the send's one-pole: out its state
            p.ldi(4, inw, 2)
            p.st(C["il" if side == "L" else "ir"], 4)
            p.fop(5, 0, "-", 4)
            p.ld(6, C["cin"])
            p.fop(5, 5, "*", 6)
            p.fop(4, 4, "+", 5)
            p.sti(inw, 2, 4)
        # the lines' inputs
        p.ld(1, C["snd2"])
        p.ld(5, C["fb"])
        p.ld(0, C["il"])
        p.fop(0, 0, "*", 1)
        p.ld(6, C["wl"])
        p.fop(6, 6, "*", 5)
        if stereo:
            p.ld(2, C["ir"])
            p.fop(2, 2, "*", 1)
            p.ld(7, C["wr"])
            p.fop(7, 7, "*", 5)

            def pingpong():
                def legacy_fold():
                    p.fop(3, 0, "+", 2)
                    p.fconst(4, 0.5)
                    p.fop(0, 3, "*", 4)
                    p.fconst(2, 0.0)

                def cross_send():
                    # DSP56300 P:$A22..$A29 exchanges the read pointers.
                    # Crossing the inputs AND feedback gives that first
                    # swapped stereo repeat without discarding the side signal.
                    p.fpass(3, 0)
                    p.fpass(0, 2)
                    p.fpass(2, 3)

                p.ldi(3, S["kind"], 2)
                p.iconst(4, MCHN2)
                p.if_(3, "EQ", 4, cross_send, legacy_fold, kind="i")
                p.fpass(3, 6)
                p.fpass(6, 7)
                p.fpass(7, 3)                      # the echoes cross: L's into R's line, R's into L's
            p.ld(3, C["snd"])
            p.fconst(4, 0.0)
            p.if_(3, "GT", 4, pingpong, kind="f")
        p.fop(0, 0, "+", 6)
        _clamp(p, 0, -1.0 * L.level, 1.0 * L.level, 3)
        p.st(C["wl"], 0)
        if stereo:
            p.fop(2, 2, "+", 7)
            _clamp(p, 2, -1.0 * L.level, 1.0 * L.level, 3)
            p.st(C["wr"], 2)
        # the write: W moves R; past a word j (W old < j <= W new) j takes the input at its time, linear
        # between the last sample's and this one's (R = 1: this one's, at W new)
        p.ldi(4, S["W"], 2)
        p.ld(5, C["Rn"])
        p.fop(5, 4, "+", 5)                        # F5 W new (not yet held to the line)
        p.trunc(9, 5)
        p.iconst(12, 0)
        p.float_(6, 9, 12)                         # F6 = j
        p.st(C["cur"], 9)

        def write():
            p.fop(7, 5, "-", 6)
            p.ld(8, C["invR"])
            p.fop(7, 7, "*", 8)
            p.fconst(8, 1.0)
            p.fop(7, 8, "-", 7)                    # w: its weight from the last input to this one
            p.ld(9, C["cur"])
            p.iconst(12, LEN)
            p.if_(9, "GE", 12, lambda: p.iop(9, 9, "-", 12), kind="i")
            p.st(C["cur"], 9)
            for side, buf, liw, wk in (("L", "bufL", S["liL"], "wl"), ("R", "bufR", S["liR"], "wr"))[:L.chans]:
                p.ldi(0, liw, 2)
                p.ld(1, C[wk])
                p.fop(1, 1, "-", 0)
                p.fop(1, 1, "*", 7)
                p.fop(0, 0, "+", 1)
                p.ld(9, C["cur"])
                p.lsh(9, 9, 2)
                p.ld(8, C[buf])
                p.iop(9, 8, "+", 9)
                p.seti(1, 9)
                p.sti(0, 1, 0)
                p.ld(9, C["cur"])
                p.ifz(9, "EQ", lambda: (p.ld(8, C[buf]), p.iconst(12, 4 * LEN), p.iop(8, 8, "+", 12),
                                        p.seti(1, 8), p.sti(0, 1, 0)))      # the guard: word 0's copy
        p.if_(6, "GT", 4, write, kind="f")
        p.fconst(6, float(LEN))
        p.if_(5, "GE", 6, lambda: p.fop(5, 5, "-", 6), kind="f")
        p.sti(S["W"], 2, 5)
        p.ld(0, C["wl"])
        p.sti(S["liL"], 2, 0)
        if stereo:
            p.ld(0, C["wr"])
            p.sti(S["liR"], 2, 0)
        # the read moves on: its speed, held to the line
        p.ld(0, C["pos"])
        p.ld(1, C["inc"])
        p.fop(0, 0, "+", 1)
        p.fconst(1, float(LEN))
        p.if_(0, "GE", 1, lambda: p.fop(0, 0, "-", 1), kind="f")
        p.st(C["pos"], 0)
        p.ld(8, C["t1"])
        p.iconst(12, 4)
        p.iop(8, 8, "+", 12)
        p.st(C["t1"], 8)
    p.loop_r(15, 16, one, one=12)
