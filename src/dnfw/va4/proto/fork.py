"""VA4 (t44, 2026-12-21): the A4's tuning-fork LFO, the model the DSP program (dnfw.va.program fork_*) is held to.

The A4's LFO MUL has 36 places; its last 12 (x1..x2k) are the tuning fork, which "syncs the LFO to OSC1" (LFO1; LFO2 to
OSC2) [A4 manual, App. A]. Its rate is the oscillator's frequency x |SPD| x MUL / 32768: 1:1 with the note at SPD 32 and
MUL x1k [community (elektronauts), consistent with that 1:1 point; not measured on an A4]. So it follows the note, at audio
rate at the high MULs: what the BOC pack's FM-like sounds use (23 of its 128 sounds).

Our model, sample by sample at 96 kHz (NB a block), in the oscillator's own increment (its base: DET, drift, the
envelopes' and vibrato's pitch in it, not the fork's own FM):
  a  the progress since the trig, 0..1 (+= inc a sample; ONE holds it under 1, HLF at 1/2; FREE TRG HLD wrap it)
  ph the wave's phase: SPH / 128 (+ the wave's own offset) + a, or - a for SPD under 64 (the A4's reverse)
  w  the wave at ph: TRI SIN SQR SAW (bipolar), EXP RMP (0..1) as stock's LFO shapes (digikit-next findings/149: SAW
     falls, RMP rises over the first half then is 0), SIN a parabola pair (3.7% third harmonic) [Guessing: cheap],
     EXP (1 - ph)^2 [Guessing: stock's constants are open], RND a new value at each wrap (sample and hold)
  HLD the LFO runs on; its value is held at the trig. TRG ONE HLF start again at the trig. FREE never.
  FAD the vibrato's: above 0 fades the routes out, below 0 in, over T(|FAD|), the envelopes' law, from the trig
Two routes: DST A (the DN2 LFO's own DEST) and DST B (VA4's LFO B), each DEP / 64 (the stored byte - 64) of its
destination's whole span, as the envelope routes (PIT PIT1 PIT2: 48 semitones) [Guessing: the A4's depth scale].
Audio rate: PIT PIT1 PIT2 (each sample's step x 2^(st / 12 w)), LEV1 LEV2 (the oscillator's samples x its level),
FRQ (the ladder's g x 1000^(m w), the knob's 10 octaves), F2FRQ (filter 2's g the same, at 48 kHz). Any other
destination moves at block rate (its value at the block's start). Sync on (SMD): no pitch FM [gap]. PAN: not reached.
"""
from __future__ import annotations

import math

BELOW1 = 1.0 - 2.0 ** -24
LCG_A, LCG_C = 1664525, 1013904223
FORK_SEED = 0                                    # (the DSP's init clears the slot's state)
LIM = {3: BELOW1, 4: 0.5}                        # ONE, HLF; others 4 (an increment is under 2)
LIM_FREE = 4.0
# a wave: (its phase offset, where its second piece starts, piece A's c0 c1 c2, piece B's): c0 + c1 x + c2 x^2
WAVES = (
    (0.25, 0.5, (-1.0, 4.0, 0.0), (3.0, -4.0, 0.0)),            # TRI: 0 at the phase's start, rising
    (0.0, 0.5, (0.0, 8.0, -16.0), (8.0, -24.0, 16.0)),          # SIN: 16 x (1/2 - x), its mirror
    (0.0, 0.5, (1.0, 0.0, 0.0), (-1.0, 0.0, 0.0)),              # SQR
    (0.0, 1.0, (1.0, -2.0, 0.0), (1.0, -2.0, 0.0)),             # SAW: falling, 1 .. -1
    (0.0, 1.0, (1.0, -2.0, 1.0), (1.0, -2.0, 1.0)),             # EXP: (1 - x)^2, 1 .. 0
    (0.0, 0.5, (0.0, 2.0, 0.0), (0.0, 0.0, 0.0)),               # RMP: 0 .. 1 over the first half, then 0
)
RND = 6
AUDIO = ("PIT", "PIT1", "PIT2", "LEV1", "LEV2", "FRQ", "F2FRQ")
FRQ_OCT = math.log2(1000.0)                      # FRQ's and F2FRQ's whole span, octaves


def s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def wave(wav: int, ph: float) -> float:
    _o, d, a, b = WAVES[wav]
    c = a if ph < d else b
    return c[0] + (c[1] + c[2] * ph) * ph


class Fork:
    """one voice's fork LFO. F: the fields (layout.FORK_FIELDS' names, as stored) and A / B its destinations' names
    (program.MODS'; None: none)"""

    def __init__(self, f: dict):
        self.f = dict(f)
        self.a = 0.0
        self.seed = FORK_SEED
        self.fr = 0.0
        self.fh = 0.0

    @property
    def on(self) -> bool:
        return bool(self.f.get("M"))

    def _rnd(self) -> None:
        self.seed = (self.seed * LCG_A + LCG_C) & 0xFFFFFFFF
        self.fr = s32(self.seed) / 2.0 ** 31

    def _base(self) -> tuple[float, float]:
        s = self.f["SPD"] - 64
        o = WAVES[self.f["WAV"]][0] if self.f["WAV"] < RND else 0.0
        base = self.f["SPH"] / 128.0 + o
        base -= 1.0 if base >= 1.0 else 0.0
        return (base + 1.0, -1.0) if s < 0 else (base, 1.0)

    def _ph(self, a: float) -> float:
        base, sgn = self._base()
        ph = base + sgn * a
        return ph - 1.0 if ph >= 1.0 else ph

    def now(self) -> float:
        """the value at this point (the block's start)"""
        if self.f["MODE"] == 2:
            return self.fh
        if self.f["WAV"] == RND:
            return self.fr
        return wave(self.f["WAV"], self._ph(self.a))

    def trig(self) -> None:
        mode = self.f["MODE"]
        if mode in (1, 3, 4):
            self.a = 0.0
            if self.f["WAV"] == RND:
                self._rnd()
        if mode == 2:
            self.fh = self.fr if self.f["WAV"] == RND else wave(self.f["WAV"], self._ph(self.a))

    def ratio(self) -> float:
        return abs(self.f["SPD"] - 64) * 2.0 ** (self.f["M"] - 1) / 32768.0

    def run(self, dt0: float, ddt: float, n: int):
        """the next N samples' values; the oscillator's increment at sample i (1..N) dt0 + i ddt"""
        import numpy as np
        r = self.ratio()
        inc, dinc = dt0 * r, ddt * r
        lim = LIM.get(self.f["MODE"], LIM_FREE)
        out = np.zeros(n)
        hold = self.f["MODE"] == 2
        rnd = self.f["WAV"] == RND
        for i in range(n):
            inc += dinc
            a = min(self.a + inc, lim)
            t = math.trunc(a)
            self.a = a - t
            if rnd and t:
                self._rnd()
            out[i] = self.fh if hold else self.fr if rnd else wave(self.f["WAV"], self._ph(self.a))
        return out


def fade(fad: int, t: float, step) -> float:
    """the routes' level T seconds from the trig (FAD as stored: 64 none); STEP(v) a block's part of a stage"""
    f = fad - 64
    if not f:
        return 1.0
    from . import BLOCK, RATE
    r = min(1.0, max(0.0, t * step(abs(f)) / (BLOCK / RATE)))
    return r if f < 0 else 1.0 - r
