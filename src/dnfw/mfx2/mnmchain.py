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

MFILT, MDLY, MCHN = 11, 12, 13           # v0.638: MCHN, FILT then the delay on one voice (dnfw.mfx2.program)
N = 8192                                    # MNM DLY: a channel's loop, words (+1 guard): two in a track's room
IDX_MAX = 0x700
G_WORDS = (IDX_MAX >> 1) + 2                 # by index / 2 (1/64 of an octave a word)
RATE = 48000.0

# state words (a track's 256 bytes; word 0 the effect it holds)
S = {"kind": 0, "env": 2, "stage": 3, "lp1L": 4, "lp2L": 5, "hp1L": 6, "hp2L": 7,
     "lp1R": 8, "lp2R": 9, "hp1R": 10, "hp2R": 11,
     "ph": 12, "hpL": 13, "lpL": 14, "hpR": 15, "lpR": 16, "dtim": 17, "aL": 18, "aR": 19, "an": 20}
C_NAMES = (["P0", "P1", "P2", "P3", "P4", "P5", "P6", "P7"]
           + ["gl", "kl", "gh", "kh", "a1l", "a2l", "a3l", "a1h", "a2h", "a3h", "v", "snd", "fb", "chb", "chl",
              "x", "t1", "i", "cnt", "bufL", "bufR", "pp", "tempo"]
           + ["D0", "D1", "D2", "D3", "D4"])                   # v0.638: MCHN's delay knobs (its page 2)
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
    hp = [1.0 - math.exp(-2 * math.pi * (20.0 * 2 ** (10.0 * b / 127.0)) / RATE) for b in range(128)]
    lp = [1.0 - math.exp(-2 * math.pi * min(20.0 * 2 ** (10.0 * x / 127.0), 0.45 * RATE) / RATE)
          for x in range(256)]
    return g + atk + dec + kq + hp + lp + [MAGIC]


# v0.637: the tables' last word, checked before either effect runs: tables that are not there (or
# not these) leave the track dry rather than run on whatever the memory holds
MAGIC = 1234.5625                               # exact in float32: 0x449A5200
MAGIC_BITS = 0x449A5200
TABLE_WORDS = G_WORDS + 128 * 3 + 128 + 256 + 1  # G, ATK, DEC, KQ; DLY's HP; DLY's LP; MAGIC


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
        self.dhp = self.kq + 4 * 128
        self.dlp = self.dhp + 4 * 128
        self.magic = self.dlp + 4 * 256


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


def _svf_one(p: Prog, L: Layout, a: str, s1: int, s2: int, hp: bool) -> None:
    """F0 = the SVF's LP (or HP) of F0: a1 a2 a3 C a1x a2x a3x (x 'l' or 'h'), states s1 s2 (I2).
    v3 = v0 - ic2; v1 = a1 ic1 + a2 v3; v2 = ic2 + a2 ic1 + a3 v3; ic1 = 2 v1 - ic1; ic2 = 2 v2 - ic2;
    LP = v2, HP = v0 - k v1 - v2. Clobbers F1..F7."""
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
    if hp:
        p.ld(6, C["k" + x])
        p.fop(6, 6, "*", 4)
        p.fop(0, 0, "-", 6)
        p.fop(0, 0, "-", 5)
    else:
        p.fpass(0, 5)


# ---- MNM DLY --------------------------------------------------------------------------------------
def dly_prepare(p: Prog, L: Layout) -> None:
    """the loop's speed v = N / (DTIM/64 beats in samples), the send (bipolar), the feedback, the loop's
    one-pole coefficients; C tempo holds the frame's tempo word (BPM x 120; 0: 120 BPM). The knobs
    DTIM DSND DFB DBAS DWID are the five words at I4 (v0.638: MNM DLY's C P0..P4, MNM F+D's D0..D4:
    one copy of this code for both)"""
    C = L.C
    p.ld(0, C["tempo"])
    p.ifz(0, "EQ", lambda: p.iconst(0, 14400))
    p.iconst(12, 0)
    p.float_(0, 0, 12)                         # BPM x 120
    p.ldi(1, 0, 4, "DTIM")
    p.fconst(2, 1.0)
    p.fop(1, 1, "MAX", 2)                      # DTIM, at least 1
    # samples = DTIM/64 x 60/BPM x 48000 = DTIM x 5,400,000 / word; v = N / samples
    p.fconst(2, float(N) / 5_400_000.0)
    p.fop(0, 0, "*", 2)
    from ..perc.machines import _recip_inline
    _recip_inline(p, 2, 1, 13)
    p.fop(0, 0, "*", 2)
    _clamp(p, 0, 0.0, 64.0, 2)                 # (at most 64 words a sample: a delay of 5 ms and more)
    p.st(C["v"], 0)
    p.ldi(0, 1, 4, "DSND")
    p.fconst(1, 64.0)
    p.fop(0, 0, "-", 1)
    p.fconst(1, 1.0 / 64.0)
    p.fop(0, 0, "*", 1)
    p.st(C["snd"], 0)                          # -1 .. +0.98
    p.ldi(0, 2, 4, "DFB")
    p.fconst(1, 1.0 / 64.0)
    p.fop(0, 0, "*", 1)
    p.st(C["fb"], 0)                           # 64: 1
    p.ldi(9, 3, 4, "DBAS")
    p.trunc(9, 9)
    _tab(p, 0, L.dhp, 9, 128)
    p.st(C["chb"], 0)
    p.ldi(10, 4, 4, "DWID")
    p.trunc(10, 10)
    p.iop(9, 9, "+", 10)
    _tab(p, 0, L.dlp, 9, 256)
    p.st(C["chl"], 0)


def dly_block(p: Prog, L: Layout) -> None:
    """16 stereo samples at I0; the loops at C bufL, bufR (N + 1 words each); state I2."""
    C = L.C
    p.e("R8 = I0;")
    if p.run:
        p.r[8] = p.i[0]
    p.st(C["t1"], 8)

    def one():
        p.ld(8, C["t1"])
        p.seti(3, 8)
        # the loop's outputs (read before this sample's writes), each channel
        p.ldi(0, S["ph"], 2)
        p.trunc(8, 0)
        p.iconst(12, 0)
        p.float_(1, 8, 12)
        p.fop(1, 0, "-", 1)                    # the fraction
        p.st(C["x"], 1)
        p.iconst(12, 1)                        # the word ahead of the write head: written a loop ago
        p.iop(8, 8, "+", 12)
        p.iconst(12, N - 1)
        p.iop(8, 8, "AND", 12)
        p.st(C["i"], 8)
        for side, buf, hpw, lpw, outk in (("L", "bufL", S["hpL"], S["lpL"], 6), ("R", "bufR", S["hpR"], S["lpR"], 7))[:L.chans]:
            p.ld(8, C["i"])
            p.lsh(8, 8, 2)
            p.ld(9, C[buf])
            p.iop(8, 9, "+", 8)
            p.seti(1, 8)
            p.ldi(2, 0, 1)
            p.ldi(3, 1, 1)
            p.fop(3, 3, "-", 2)
            p.ld(1, C["x"])
            p.fop(3, 3, "*", 1)
            p.fop(2, 2, "+", 3)                # y, the loop's word
            # the loop's filters: HP (DBAS) then LP (DWID above it), one-pole each
            p.ldi(4, hpw, 2)
            p.fop(5, 2, "-", 4)
            p.ld(1, C["chb"])
            p.fop(5, 5, "*", 1)
            p.fop(4, 4, "+", 5)
            p.sti(hpw, 2, 4)
            p.fop(2, 2, "-", 4)                # the high pass's output
            p.ldi(4, lpw, 2)
            p.fop(5, 2, "-", 4)
            p.ld(1, C["chl"])
            p.fop(5, 5, "*", 1)
            p.fop(4, 4, "+", 5)
            p.sti(lpw, 2, 4)
            p.fpass(outk, 4)                   # F6 L's echo, F7 R's
        # the dry, the echoes out (the wet always heard; DSND sends)
        stereo = L.chans == 2
        p.ldi(0, 0, 3)
        p.fop(1, 0, "+", 6)
        _clamp(p, 1, -8.0 * L.level, 8.0 * L.level, 2)
        p.sti(0, 3, 1)
        if stereo:
            p.ldi(2, 32, 3)
            p.fop(1, 2, "+", 7)
            _clamp(p, 1, -8.0 * L.level, 8.0 * L.level, 3)
            p.sti(32, 3, 1)
        # the loops' inputs: |snd| x the dry, the feedback x the echoes; ping-pong (snd > 0): the dry's
        # (L + R) / 2 into L's loop alone, the echoes crossed (v0.639; mono: one loop, nothing to cross)
        p.ld(1, C["snd"])
        p.fconst(3, 0.0)
        p.fop(4, 3, "-", 1)
        p.fop(4, 4, "MAX", 1)                  # |snd|
        p.fop(0, 0, "*", 4)
        if stereo:
            p.fop(2, 2, "*", 4)
        p.ld(5, C["fb"])
        p.fop(6, 6, "*", 5)
        if stereo:
            p.fop(7, 7, "*", 5)

            def pingpong():
                p.fop(3, 0, "+", 2)
                p.fconst(4, 0.5)
                p.fop(0, 3, "*", 4)            # L's loop: the voice's (L + R) / 2
                p.fconst(2, 0.0)               # R's: none of the dry
                p.fpass(3, 6)
                p.fpass(6, 7)
                p.fpass(7, 3)                  # the echoes cross: L's into R's loop, R's into L's
            p.fconst(3, 0.0)
            p.if_(1, "GT", 3, pingpong, kind="f")
        p.fop(0, 0, "+", 6)                    # into L's loop
        if stereo:
            p.fop(2, 2, "+", 7)                # into R's
        # v0.637: the loop's input summed between its writes and written as their mean (a CCD's box
        # filter: at long delays the loop moves under a word a sample, and nothing is dropped)
        p.ldi(3, S["aL"], 2)
        p.fop(0, 0, "+", 3)
        if stereo:
            p.ldi(3, S["aR"], 2)
            p.fop(2, 2, "+", 3)
        p.ldi(3, S["an"], 2)
        p.fconst(1, 1.0)
        p.fop(3, 3, "+", 1)
        # the phase on: each word passed takes the input (at most 64 a sample)
        p.ldi(4, S["ph"], 2)
        p.ld(5, C["v"])
        p.fop(5, 4, "+", 5)
        p.trunc(9, 4)
        p.trunc(10, 5)
        p.iop(11, 10, "-", 9)                  # words passed
        p.iconst(12, 64)
        p.iop(11, 11, "MIN", 12)

        def writes():
            from ..perc.machines import _recip_inline
            _recip_inline(p, 1, 3, 13)         # 1 / the samples summed
            p.fop(0, 0, "*", 1)
            if stereo:
                p.fop(2, 2, "*", 1)
            _clamp(p, 0, -1.0 * L.level, 1.0 * L.level, 3)
            if stereo:
                _clamp(p, 2, -1.0 * L.level, 1.0 * L.level, 3)
            # v0.637: the words passed all take the mean, so each run is a plain fill: from the word after
            # the old phase to the loop's end (n1), then from its start (n2); the guard word, after them,
            # is word 0 again (the reads interpolate across the wrap). ~5 cycles a word, not ~17
            p.iconst(12, 1)
            p.iop(9, 9, "+", 12)
            p.iconst(12, N - 1)
            p.iop(9, 9, "AND", 12)                 # the first word written
            p.iconst(12, N)
            p.iop(13, 12, "-", 9)
            p.iop(13, 13, "MIN", 11)               # n1: up to the loop's end
            p.iop(11, 11, "-", 13)                 # n2: from its start
            p.lsh(12, 9, 2)

            def at(off_reg):
                p.ld(14, C["bufL"])
                if off_reg is not None:
                    p.iop(14, 14, "+", off_reg)
                p.seti(1, 14)
                if stereo:
                    p.ld(14, C["bufR"])
                    if off_reg is not None:
                        p.iop(14, 14, "+", off_reg)
                    p.seti(4, 14)

            def fill():
                p.stpost(1, 0)
                if stereo:
                    p.stpost(4, 2)
            at(12)
            p.loop_r(13, None, fill, one=12)

            def wrap():
                at(None)
                p.loop_r(11, None, fill, one=12)
            p.ifz(11, "GT", wrap)
            at(None)
            p.ldi(3, 0, 1)
            p.sti(N, 1, 3)
            if stereo:
                p.ldi(3, 0, 4)
                p.sti(N, 4, 3)
            p.fconst(0, 0.0)
            p.sti(S["aL"], 2, 0)
            if stereo:
                p.sti(S["aR"], 2, 0)
            p.sti(S["an"], 2, 0)

        def keep():
            p.sti(S["aL"], 2, 0)
            if stereo:
                p.sti(S["aR"], 2, 2)
            p.sti(S["an"], 2, 3)
        p.ifz(11, "GT", writes, keep)
        p.fconst(6, float(N))
        p.if_(5, "GE", 6, lambda: p.fop(5, 5, "-", 6), kind="f")
        p.sti(S["ph"], 2, 5)
        p.ld(8, C["t1"])
        p.iconst(12, 4)
        p.iop(8, 8, "+", 12)
        p.st(C["t1"], 8)
    p.loop_r(15, 16, one, one=12)
