"""The Monomachine effects in the filter slot, written out plainly (private v0.632, docs/mfx.md):
what `dnfw.mfx.program` computes, as ordinary float32 arithmetic on ordinary objects. The
program (the SHARC code and its run) is held to this module bit for bit by test_mfx.py; this
module is where the design is read, measured and listened to.

**What they are.** Five of the Monomachine's FX machines, each a filter type of its own in
MACHINE SEL's FLTR list, after stock's six: CHORUS (6), FLANGER (7), PHASER (8), RING MOD (9),
REVERB (10). On the Monomachine an FX machine processes its neighbour track or the external
input (its eighth parameter, INP); here it processes the track it is on, where the stock
filter would have, after the track's machine and before its amp.

**Rebuilt, not ported.** The parameter sets are the Monomachine's own (its OS's machine table:
CHORUS `DEL DEP SPD MIX FB WID LP`, FLANGER `DEL DEP SPD MIX FB WID`, PHASER `CNTR DEP SPD MIX
FB WID`, RINGMOD `WAVE EXT MIX`, REVERB `DEC DAMP GATE MIX HP LP`). The signal processing is
written for this DSP from those parameters; it is not a translation of the Monomachine's DSP56k
code and has not been compared with it. A track is mono at this point of the Digitone's chain,
so WID (stereo width) has no place; the Monomachine's ring modulator multiplies two inputs
(EXT), this one multiplies the track by its own carrier.

**Controls**, from the stock filter fields the unpack writes into the track record (Multi-Mode's
page, relabelled where the meaning changes), each a float 0..1 but TRIG; the page's cells A..D are
the filter envelope's ATK DEC SUS REL, E F G Multi-Mode's FREQ RESO TYPE, H the envelope's depth:

| cell | record | CHORUS / FLANGER | PHASER | RING MOD | REVERB |
|---|---|---|---|---|---|
| A | `+0x1f0` | DEL: 5..30 ms / 0.2..10 ms | CNTR: the sweep's centre, 125 Hz..8 kHz | WAVE: the carrier, sine .. square | DEC: about 0.3 .. 24 s in the lows (DAMP shortens the top) |
| B | `+0x1f4` | DEP: the sweep's depth | DEP: up to +-2 octaves | PTCH: the carrier, note 0..127 | DAMP: the lines' low pass |
| C | `+0x1f8` | SPD: 0.05..10 Hz, cubic | SPD | FINE: 0..1 semitone up | GATE: 0 none; 0.03 .. 3 s from a note |
| D | `+0x1fc` | MIX: dry .. wet | MIX | MIX | MIX |
| E F G | `+0x1cc +0x1d0 +0x1c8` | FREQ RESO TYPE: a filter on the wet signal (below) | the same | the same | the same |
| H | `+0x204` | FB: -0.9..0.9 of the wet signal fed back (centre: none) | FB | KTRK: the carrier follows the note | - |
| page 2, H | `+0x200` | TRIG (the envelope's RESET, an integer): ON, a note restarts the sweep | TRIG | TRIG: the carrier | TRIG: a note chokes the old tail |

**The wet filter** (E F G) is Multi-Mode's in kind, so the page's own response curve draws it: a
trapezoidal state-variable filter, its cutoff 20 Hz .. 20.5 kHz over FREQ (ten octaves, exponential),
its damping sqrt 2 .. 0.07 over RESO (no peak .. +23 dB), and TYPE from low pass through band pass
(unity at its peak) to high pass. At FREQ 127, RESO 0, TYPE 0 (stock's defaults) it passes the wet
signal within 0.1 dB to 15 kHz.

Stock's defaults for those records (0, 64, 0, 64 / 127, 0, 0, centre; RESET OFF) are a usable setting
of each: the shortest delay or decay, half depth or damping, the slowest sweep, no gate, half mix,
the wet filter open, no feedback, TRIG off.

**At MIX 0 the track is untouched**: nothing is written to it.

**The sweep** is a triangle, worked out once a block; the delay (or the phaser's coefficient)
moves towards it in a straight line through the block, the delay at most half a sample a
sample, so a restarted sweep (TRIG) bends the pitch for a moment and never clicks.

**Starting.** A track's state is one effect's or none's. A track whose state is not its effect's
has that effect's delay lines cleared first (`Voice.room`: X.SLICE words a block, one track a
block), dry meanwhile; then its state is zeroed and it runs.

Float32 throughout, in the operations and the order the program performs them.
"""

from __future__ import annotations

import math
import struct

from ..perc import machines as M
from ..shft import live as SL
from . import program as X

CHORUS, FLANGER, PHASER, RINGMOD, REVERB = X.CHORUS, X.FLANGER, X.PHASER, X.RINGMOD, X.REVERB
NAMES = X.NAMES
RATE, BLOCK, DELAY_N = X.RATE, X.BLOCK, X.DELAY_N
R_A, R_B, R_C, R_D, R_E, R_F, R_G, R_H = X.R_A, X.R_B, X.R_C, X.R_D, X.R_E, X.R_F, X.R_G, X.R_H
R_TRIG = X.R_TRIG


def _f32(x: float) -> float:
    return struct.unpack("<f", struct.pack("<f", x))[0]


def _bits(x: float) -> int:
    return struct.unpack("<I", struct.pack("<f", x))[0]


def _trunc(x: float) -> int:
    return int(math.trunc(x)) if math.isfinite(x) else 0


def _clamp(v: float, lo: float, hi: float) -> float:
    """MAX then MIN, as the DSP's: a NaN stays one."""
    if math.isnan(v):
        return v
    return min(max(v, _f32(lo)), _f32(hi))


def _interp(table: list[float], x: float, scale: float, top: float) -> float:
    x = _clamp(_f32(x * _f32(scale)), 0.0, top)
    if math.isnan(x):
        i, x = 0, math.nan
    else:
        i = _trunc(x)
    f = _f32(x - float(i))
    return _f32(table[i] + _f32(f * _f32(table[i + 1] - table[i])))


def _recip(x: float) -> float:
    r = struct.unpack("<f", struct.pack("<I", (0x7EF311C7 - _bits(x)) & 0xFFFFFFFF))[0]
    for _ in range(3):
        r = _f32(r * _f32(2.0 - _f32(x * r)))
    return r


def _cubic(x: float) -> float:
    x = _clamp(x, -1.5, 1.5)
    return _f32(x - _f32(_f32(_f32(x * x) * x) * _f32(4.0 / 27.0)))


TABLES = {"exp2": M.table_exp2(), "sin": SL.table_sin(), "tan": M.table_tan()}


class Voice:
    """One track's state; zero is rest."""

    def __init__(self):
        self.kind = 0                    # the effect this state is (0: none)
        # the track's room in DDR: CHORUS and FLANGER's delay line and its guard word are its
        # first 2,049 words; the reverb's four lines and two all-passes its first 17,408
        self.room = [0.0] * X.RV_WORDS
        self.reset()

    def clear(self, at: int, n: int):
        self.room[at:at + n] = [0.0] * n

    def reset(self):
        self.pend, self.cpos = 0, 0      # starting: the effect being cleared for, and how far
        self.gcnt, self.chk = 0, 0       # the reverb: blocks of its gate left, of its choke left
        self.gg = 0.0                    # ... and its level now
        self.lfo = 0                     # the sweep's phase, a 30-bit count a turn
        self.dl = 0.0                    # the delay now, samples (the phaser: its coefficient)
        self.w = 0                       # the delay line's write index
        self.lp = self.hp = 0.0          # the wet signal's low pass and high pass
        self.fb = 0.0                    # the phaser's last output
        self.z = [0.0] * 4               # its four all-passes
        self.osc = 0.0                   # the ring modulator's carrier phase, 0..1


def _sweep(v: Voice, rec: dict[int, float], retrig: bool) -> float:
    """SPD -> the phase a block on; -> |y|, 1 at the sweep's start, 0 half way."""
    c = _clamp(rec[R_C], 0.0, 1.0)
    hz = _f32(_f32(_f32(_f32(c * c) * c) * _f32(X.LFO_HZ1)) + _f32(X.LFO_HZ0))
    inc = _trunc(_f32(hz * _f32(X.LFO_K)))
    if retrig:
        v.lfo = 0
    v.lfo = (v.lfo + inc) & X.PHASE_MASK
    y = _f32(_f32(float(v.lfo) * 2.0 ** (1 - X.PHASE_BITS)) - 1.0)
    return max(y, _f32(0.0 - y))


def _feedback(h: float) -> float:
    return _clamp(_f32(_f32(h - 0.5) * _f32(2.0 * X.FB_MAX)), -X.FB_MAX, X.FB_MAX)


def _ramp(v: Voice, target: float, fresh: bool, slew: float | None, lo: float, hi: float) -> float:
    v.dl = _clamp(v.dl, lo, hi)
    if fresh:
        v.dl = target
    step = _f32(_f32(target - v.dl) * _f32(1.0 / BLOCK))
    if slew is not None:
        step = _clamp(step, -slew, slew)
    return step


def wet_filter(rec: dict) -> dict:
    """The wet filter's constants from E F G (FREQ RESO TYPE): a1 a2 a3, and the output's mix of
    its low and band outputs and its input (A B C)."""
    f = _clamp(_f32(rec[R_E] * _f32(X.U_TOP)), 0.0, 1.0)
    x = _f32(_f32(f * _f32(X.F_OCTAVES)) + _f32(-M.EXP2_LO))
    ratio = _interp(TABLES["exp2"], x, float(M.EXP2_STEPS), float(M.EXP2_N - 1) - 0.001)
    u = _f32(ratio * _f32(X.F_LO_HZ / RATE))
    g = _interp(TABLES["tan"], u, X.TAN_N / X.TAN_TOP, float(X.TAN_N) - 0.001)
    r = _clamp(_f32(rec[R_F] * _f32(X.U_TOP)), 0.0, 1.0)
    k = _f32(_f32(X.K_TOP) - _f32(r * _f32(X.K_SPAN)))
    den = _f32(1.0 + _f32(g * _f32(g + k)))
    a1 = _recip(den)
    a2 = _f32(g * a1)
    a3 = _f32(g * a2)
    t2 = _clamp(rec[R_G], 0.0, 1.0)
    t2 = _f32(t2 + t2)
    if t2 < 1.0:
        lo, band, hi = _f32(1.0 - t2), t2, 0.0
    else:
        lo, band, hi = 0.0, _f32(2.0 - t2), _f32(t2 - 1.0)
    return {"a1": a1, "a2": a2, "a3": a3, "A": _f32(lo - hi), "B": _f32(k * _f32(band - hi)), "C": hi, "k": k,
            "g": g}


def filter_hz(freq: float) -> float:
    """FREQ (0..1 as the panel's 0..127 / 127) -> the wet filter's cutoff in Hz."""
    return X.F_LO_HZ * 2.0 ** (X.F_OCTAVES * freq)


def _tone(v: Voice, c: dict, s: float, wet: float) -> float:
    """The wet filter (trapezoidal state-variable: hp holds its band state, lp its low), then the mix."""
    v3 = _f32(wet - v.lp)
    a3v3 = _f32(c["a3"] * v3)
    v1 = _f32(_f32(c["a1"] * v.hp) + _f32(c["a2"] * v3))
    v2 = _f32(_f32(v.lp + _f32(c["a2"] * v.hp)) + a3v3)
    v.hp = _f32(_f32(v1 + v1) - v.hp)
    v.lp = _f32(_f32(v2 + v2) - v.lp)
    w = _f32(_f32(_f32(c["A"] * v2) + _f32(c["B"] * v1)) + _f32(c["C"] * wet))
    return _f32(s + _f32(c["mix"] * _f32(w - s)))


def _delay(v: Voice, kind: int, c: dict, buf: list[float], rec, retrig, fresh) -> list[float]:
    b0, b1, d0, d1 = X.DELAYS[kind]
    base = _f32(_f32(_clamp(rec[R_A], 0.0, 1.0) * _f32(b1)) + _f32(b0))
    depth = _f32(_clamp(rec[R_B], 0.0, 1.0) * _f32(_f32(base * _f32(d1)) + _f32(d0)))
    top, twice = _f32(base + depth), _f32(depth + depth)
    target = _f32(top - _f32(twice * _sweep(v, rec, retrig)))
    step = _ramp(v, target, fresh, X.SLEW, 0.0, float(DELAY_N - 2))
    fbk = _feedback(rec[R_H])
    v.w &= DELAY_N - 1
    out = []
    for s in buf:
        v.dl = _f32(v.dl + step)
        r = _f32(float(v.w) - v.dl)
        if r < 0.0:
            r = _f32(r + float(DELAY_N))
        i = _trunc(r) & (DELAY_N - 1)
        fr = _f32(r - float(i))
        s0, s1 = v.room[i], v.room[i + 1]
        wet = _f32(s0 + _f32(fr * _f32(s1 - s0)))
        x = _f32(s + _f32(fbk * _cubic(wet)))
        v.room[v.w] = x
        if v.w == 0:
            v.room[DELAY_N] = x
        v.w = (v.w + 1) & (DELAY_N - 1)
        out.append(_tone(v, c, s, wet))
    return out


def phaser_corner(cntr: float, dep: float, y: float) -> float:
    """The all-passes' corner in semitones from 1 kHz, at |y| of the sweep."""
    centre = _f32(_f32(_clamp(cntr, 0.0, 1.0) - 0.5) * _f32(X.PH_SPAN))
    d = _f32(_clamp(dep, 0.0, 1.0) * _f32(X.PH_DEPTH))
    return _clamp(_f32(_f32(centre + d) - _f32(_f32(d + d) * y)), X.PH_LO, X.PH_HI)


def _phaser(v: Voice, c: dict, buf: list[float], rec, retrig, fresh) -> list[float]:
    semis = phaser_corner(rec[R_A], rec[R_B], _sweep(v, rec, retrig))
    x = _f32(_f32(semis * _f32(1.0 / 12.0)) + _f32(-M.EXP2_LO))
    g = _f32(_interp(TABLES["exp2"], x, float(M.EXP2_STEPS), float(M.EXP2_N - 1) - 0.001)
             * _f32(math.pi * X.PH_F0 / RATE))
    target = _f32(_f32(g - 1.0) * _recip(_f32(g + 1.0)))
    step = _ramp(v, target, fresh, None, -1.0, 1.0)
    fbk = _feedback(rec[R_H])
    out = []
    for s in buf:
        v.dl = _f32(v.dl + step)
        x = _f32(s + _f32(fbk * _cubic(v.fb)))
        for k in range(4):
            y = _f32(_f32(v.dl * x) + v.z[k])
            v.z[k] = _f32(x - _f32(v.dl * y))
            x = y
        v.fb = x
        out.append(_tone(v, c, s, x))
    return out


def carrier_step(rec: dict[int, float], note: float) -> float:
    """The ring modulator's carrier, turns a sample."""
    x = _f32(_f32(_clamp(rec[R_B], 0.0, 1.0) * 127.0) + _clamp(rec[R_C], 0.0, 1.0))
    kt = _clamp(_f32(_f32(rec[R_H] - 0.5) * 2.0), -1.0, 1.0)
    if not math.isfinite(note) or _bits(note) >> 31:
        note = 0.0
    x = _f32(x + _f32(kt * _f32(note - 60.0)))
    x = _f32(_f32(_f32(x - 64.0) * _f32(1.0 / 12.0)) + _f32(-M.EXP2_LO))
    ratio = _interp(TABLES["exp2"], x, float(M.EXP2_STEPS), float(M.EXP2_N - 1) - 0.001)
    return min(_f32(ratio * _f32(X.RING_F0 / RATE)), _f32(X.RING_INC_MAX))


def _ring(v: Voice, c: dict, buf: list[float], rec, note, retrig) -> list[float]:
    drive = _f32(_f32(_clamp(rec[R_A], 0.0, 1.0) * _f32(X.RING_DRIVE)) + 1.0)
    inc = carrier_step(rec, note)
    if retrig:
        v.osc = 0.0
    v.osc = _clamp(v.osc, 0.0, 1.0)
    out = []
    for s in buf:
        car = _interp(TABLES["sin"], v.osc, float(X.SIN_N), float(X.SIN_N) - 0.001)
        car = _clamp(_f32(car * drive), -1.0, 1.0)
        ph = _f32(v.osc + inc)
        if ph >= 1.0:
            ph = _f32(ph - 1.0)
        v.osc = ph
        out.append(_tone(v, c, s, _f32(s * car)))
    return out


def reverb_feedback(dec: float) -> tuple[float, float]:
    """DEC -> (the lines' feedback, the level out)."""
    d = _f32(1.0 - _clamp(dec, 0.0, 1.0))
    fb = _f32(_f32(X.RV_FB0) - _f32(_f32(d * d) * _f32(X.RV_FB1)))
    return fb, _f32(_f32(d * _f32(X.RV_OUT1 * X.RV_OUT)) + _f32(X.RV_OUT0 * X.RV_OUT))


def gate_blocks(gate: float) -> int:
    g = _clamp(gate, 0.0, 1.0)
    return _trunc(_f32(_f32(_f32(g * g) * _f32(X.RV_GATE1 * RATE / BLOCK)) + _f32(X.RV_GATE0 * RATE / BLOCK)))


def _reverb(v: Voice, c: dict, buf: list[float], rec, trig, retrig, fresh) -> list[float]:
    fb, level = reverb_feedback(rec[R_A])
    if retrig:
        v.chk = X.RV_CHOKE
    v.chk = min(v.chk, X.RV_CHOKE)
    if v.chk > 0:
        v.chk -= 1
        fb = 0.0
    else:
        v.chk = 0
    blocks = gate_blocks(rec[R_C])
    if trig:
        v.gcnt = blocks
    v.gcnt = min(v.gcnt, blocks)
    if _clamp(rec[R_C], 0.0, 1.0) > 0.0:
        if v.gcnt > 0:
            v.gcnt -= 1
        else:
            v.gcnt, level = 0, 0.0
    if fresh:
        v.gg = level
    gstep = _clamp(_f32(_f32(level - v.gg) * _f32(1.0 / BLOCK)), -X.RV_GATE_SLEW, X.RV_GATE_SLEW)
    damp = _f32(1.0 - _f32(_clamp(rec[R_B], 0.0, 1.0) * _f32(X.RV_DAMP)))
    v.w &= X.RV_RING - 1
    g = _f32(X.RV_G)
    out = []
    for s in buf:
        x = s
        for j in range(2):
            at = X.RV_DOFF[j]
            vv = v.room[at + ((v.w - X.RV_DIFF[j]) & (X.RV_DRING - 1))]
            y = _f32(vv - _f32(g * x))
            v.room[at + (v.w & (X.RV_DRING - 1))] = _f32(x + _f32(g * y))
            x = y
        o = []
        for k in range(4):
            got = v.room[X.RV_OFF[k] + ((v.w - X.RV_LINES[k]) & (X.RV_RING - 1))]
            v.z[k] = _f32(v.z[k] + _f32(damp * _f32(got - v.z[k])))
            o.append(v.z[k])
        a, b = _f32(o[0] + o[1]), _f32(o[2] + o[3])
        wet = _f32(_f32(a - b) + x)
        half = _f32(0.5 * _f32(a + b))
        for k in range(4):
            y = _f32(fb * _f32(o[k] - half))
            v.room[X.RV_OFF[k] + v.w] = _f32(y + x) if k % 2 == 0 else _f32(y - x)
        v.w = (v.w + 1) & (X.RV_RING - 1)
        v.gg = _f32(v.gg + gstep)
        out.append(_tone(v, c, s, _cubic(_f32(v.gg * wet))))
    return out


def block(v: Voice, kind: int, buf: list[float], rec: dict[int, float], note: float, trig: bool,
          fresh: bool = False) -> list[float]:
    """One block of a track on effect KIND (its state V already that effect's): BUF, the
    machine's output -> what the track holds afterwards."""
    mix = _clamp(rec[R_D], 0.0, 1.0)
    c = {"mix": mix, **wet_filter(rec)}
    retrig = bool(trig) and rec.get(R_TRIG, 0) != 0
    if kind in X.DELAYS:
        out = _delay(v, kind, c, buf, rec, retrig, fresh)
    elif kind == PHASER:
        out = _phaser(v, c, buf, rec, retrig, fresh)
    elif kind == RINGMOD:
        out = _ring(v, c, buf, rec, note, retrig)
    else:
        out = _reverb(v, c, buf, rec, bool(trig), retrig, fresh)
    if max((_bits(v.lp) >> 23) & 0xFF, (_bits(v.hp) >> 23) & 0xFF) >= 0x7F + X.TOP_BITS:
        v.kind = 0                               # 64 or more, or no number: start clean next block
    return list(buf) if mix == 0.0 else out


HANDED_ON = (X.CHORUS, X.FLANGER, X.PHASER, X.REVERB, X.MFILT, X.MDLY, X.MCHN, X.MCHN2)


def frame(voices: list[Voice], kinds: list[int], bufs: list[list[float]], recs: list[dict],
          notes: list[float], trigs: int, last: int = X.LAST) -> list[list[float]]:
    """One block of all sixteen tracks, 15 down to 0. A track not on one of the effects goes
    idle; a track whose state is not its effect's starts clean (one such track a block, the
    rest wait, dry); -> every track's buffer afterwards."""
    out, cleaned = [list(b) for b in bufs], False
    for t in range(15, -1, -1):
        v, kind = voices[t], kinds[t]
        if not X.FIRST <= kind <= last or kind in HANDED_ON:
            v.kind = 0                   # v0.636: CHORUS .. REVERB run post-sum (dnfw.mfx2): idle here
            continue
        fresh = False
        if v.kind != kind:
            total, at = X.CLEAR[kind], 0
            if total:                    # its delay lines first, SLICE words a block, one track a block
                if v.pend != kind:
                    v.pend, v.cpos = kind, 0
                at = v.cpos = min(max(v.cpos, 0), total)
                if at < total and not cleaned:
                    cleaned = True
                    n = min(total - at, X.SLICE)
                    v.clear(at, n)
                    at = v.cpos = at + n
            if at < total:
                continue                 # still clearing, or waiting its turn: dry
            v.reset()
            v.kind, fresh = kind, True
        out[t] = block(v, kind, bufs[t], recs[t], notes[t], bool(trigs >> t & 1), fresh)
    return out


# -- for the notes and the tests ------------------------------------------------------------------
def sweep_hz(spd: float) -> float:
    """SPD (0..1) -> the sweep's rate in Hz."""
    return X.LFO_HZ0 + X.LFO_HZ1 * spd ** 3


def delay_ms(kind: int, dele: float, dep: float) -> tuple[float, float]:
    """(shortest, longest) delay of CHORUS or FLANGER, in ms."""
    b0, b1, d0, d1 = X.DELAYS[kind]
    base = b0 + b1 * dele
    depth = dep * (d0 + d1 * base)
    return (base - depth) * 1000.0 / RATE, (base + depth) * 1000.0 / RATE


def carrier_hz(ptch: float, fine: float = 0.0) -> float:
    return X.RING_F0 * 2.0 ** ((ptch * 127.0 + fine - 64.0) / 12.0)


def corner_hz(semis: float) -> float:
    return X.PH_F0 * 2.0 ** (semis / 12.0)
