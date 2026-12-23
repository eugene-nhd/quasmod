"""(VA4 fork) Copied from synth-model src/vasynth/osc.py at synth-model commit bb016a4 (the va lane's prototype), for VA4's
DSP program (dnfw.va.program with VA4): VA4's additions are made here, never in synth-model. Original docstring follows.

One analog-style oscillator plus its sub oscillator, band-limited with polyBLEP/polyBLAMP.

Behaviour from the A4 manual (ch. 14): every waveform reshaped by PW; SAW's PW blends a second,
phase-shifted saw (single saw at mid and both extremes); TPUL is a pulse whose high part slopes
like a saw, its slope shifting with pitch; pulse types mute at extreme PW; TRI's PW morphs it to a
reversed saw. Subs (1OCT, 2OCT, 2PUL 25 %, 5TH 33 % at 2/3 freq) run off the free phase and are not
reshaped.

Analog character (ours): a slightly curved saw ramp (capacitor charge), a per-unit duty offset;
the voice adds AC coupling (pulse droop) and drift.

Output has one sample of latency: corrections for a discontinuity between samples n-1 and n land on
both, then n-1 is returned.
"""
from __future__ import annotations

import math

SAW, TPUL, PULS, TRI, FDB, OFF = range(6)
# sub index -> (cycles of the oscillator per pattern, phase multiplier, duty)
SUBS = {1: (2, 0.5, 0.5), 2: (4, 0.25, 0.5), 3: (4, 0.25, 0.25), 4: (3, 2.0 / 3.0, 1.0 / 3.0)}
SUB_LVL = 0.7


class Osc:
    def __init__(self, rng):
        self.p = float(rng.random())     # waveform phase (reset by sync)
        self.fp = self.p                 # free phase: drives the sub, never synced
        self.cnt = 0
        self.sp = 0.0                    # sub phase last sample
        self.last = 0.0                  # sample n, pending corrections
        self._cur = self._prev = 0.0
        c = 0.08 + 0.17 * float(rng.random())          # saw curvature, a per-unit tolerance
        self.c, self.ec = c, 1.0 / (1.0 - math.exp(-c))
        self.duty_off = (float(rng.random()) - 0.5) * 0.02
        self.set_shape(SAW, 0.0, 110.0)

    # per block -----------------------------------------------------------------------------
    def set_shape(self, kind: int, pw: float, f: float) -> None:
        self.kind = OFF if kind == FDB else kind
        self.off = abs(pw)                                       # SAW: second saw's phase offset
        self.d = min(1.0, max(0.0, 0.5 + 0.5 * pw + self.duty_off))   # PULS / TPUL duty
        self.s = 0.75 - 0.35 * min(1.0, f / 5000.0)               # TPUL slope, shifts with pitch
        self.r = 0.5 * (1.0 - abs(pw))                            # TRI rise fraction

    def retrigger(self) -> None:
        self.p = self.fp = 0.0
        self.cnt = 0
        self.sp = 0.0

    # per sample ----------------------------------------------------------------------------
    def wrap_x(self, dt: float):
        p1 = self.p + dt
        return (p1 - 1.0) / dt if p1 >= 1.0 else None

    def _csaw(self, q: float) -> float:
        return 2.0 * (1.0 - math.exp(-self.c * q)) * self.ec - 1.0

    def naive(self, q: float, dt: float) -> float:
        k = self.kind
        if k == SAW:
            q2 = q + self.off
            return 0.5 * (self._csaw(q) + self._csaw(q2 - 1.0 if q2 >= 1.0 else q2))
        if k == PULS:
            return 1.0 if q < self.d else -1.0
        if k == TPUL:
            return 1.0 - self.s * q / self.d if q < self.d else -1.0
        if k == TRI:
            r = self.r
            if r < 2.0 * dt:
                return 1.0 - 2.0 * q
            return -1.0 + 2.0 * q / r if q < r else 1.0 - 2.0 * (q - r) / (1.0 - r)
        return 0.0

    def _blep(self, x: float, j: float) -> None:
        x = 0.0 if x < 0.0 else (0.999999 if x >= 1.0 else x)
        self._cur -= j * (1.0 - x) * (1.0 - x) * 0.5
        self._prev += j * x * x * 0.5

    def _blamp(self, x: float, s: float) -> None:
        x = 0.0 if x < 0.0 else (0.999999 if x >= 1.0 else x)
        y = 1.0 - x
        self._cur += s * y * y * y / 6.0
        self._prev += s * x * x * x / 6.0

    def _cross(self, p0: float, p1: float, c: float, dt: float):
        if c <= p0:
            c += 1.0
        return (p1 - c) / dt if p0 < c <= p1 else None

    def _edges(self, p0: float, p1: float, dt: float) -> None:
        k, cr = self.kind, self._cross
        if k == SAW:
            x = cr(p0, p1, 0.0, dt)
            if x is not None:
                self._blep(x, -1.0)
            x = cr(p0, p1, (1.0 - self.off) % 1.0, dt)
            if x is not None:
                self._blep(x, -1.0)
        elif k == PULS or k == TPUL:
            d = self.d
            if 0.0 < d < 1.0:
                tp = k == TPUL
                x = cr(p0, p1, 0.0, dt)
                if x is not None:
                    self._blep(x, 2.0)
                    if tp:
                        self._blamp(x, -self.s / d * dt)
                x = cr(p0, p1, d, dt)
                if x is not None:
                    self._blep(x, -(2.0 - self.s) if tp else -2.0)
                    if tp:
                        self._blamp(x, self.s / d * dt)
        elif k == TRI:
            r = self.r
            x = cr(p0, p1, 0.0, dt)
            if r < 2.0 * dt:
                if x is not None:
                    self._blep(x, 2.0)
                return
            ds = (2.0 / r + 2.0 / (1.0 - r)) * dt
            if x is not None:
                self._blamp(x, ds)
            x = cr(p0, p1, r, dt)
            if x is not None:
                self._blamp(x, -ds)

    def step(self, dt: float, sub: int, reset_x, window: float) -> float:
        """Advance one sample. reset_x: the master wrapped x samples ago (sync). -> sample n-1."""
        self._prev, self._cur = self.last, 0.0
        p0 = self.p
        p1 = p0 + dt
        synced = False
        if reset_x is not None and self.kind != OFF:
            raw = p1 - dt * reset_x
            pe = raw - 1.0 if raw >= 1.0 else raw
            if pe >= 1.0 - window:                              # SNC: hard at 1, soft below
                # its own wrap in this very sample (a whole frequency ratio): the jump is from the cycle's end
                jb = self.naive(min(raw, 1.0 - 1e-9), dt)
                self.p = dt * reset_x
                self._blep(reset_x, self.naive(0.0, dt) - jb)
                synced = True
        if not synced:
            if self.kind != OFF:
                self._edges(p0, p1, dt)
            self.p = p1 - 1.0 if p1 >= 1.0 else p1
        v = self.naive(self.p, dt)

        f1 = self.fp + dt
        if f1 >= 1.0:
            f1 -= 1.0
            self.cnt += 1
        self.fp = f1
        if sub:
            n, mult, duty = SUBS[sub]
            sp = (((self.cnt % n) + f1) * mult) % 1.0
            inc = dt * mult
            spp = self.sp
            if sp < spp:
                self._blep(sp / inc, 2.0 * SUB_LVL)
                if spp < duty:
                    self._blep((sp + 1.0 - duty) / inc, -2.0 * SUB_LVL)
            elif spp < duty <= sp:
                self._blep((sp - duty) / inc, -2.0 * SUB_LVL)
            self.sp = sp
            v += SUB_LVL if sp < duty else -SUB_LVL

        self.last = v + self._cur
        return self._prev
