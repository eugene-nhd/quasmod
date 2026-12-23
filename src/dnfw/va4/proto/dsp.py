"""(VA4 fork) Copied from synth-model src/vasynth/dsp.py at synth-model commit bb016a4 (the va lane's prototype), for VA4's
DSP program (dnfw.va.program with VA4): VA4's additions are made here, never in synth-model. Original docstring follows.

The primitives a SHARC port can afford, so the prototype can be heard with them (voice `port=True`).

- `tanh`: [5/4] Pade approximant, clamped where it reaches 1 (|x| = 3.6467). Max error 1.4e-3;
  monotonic; one divide.
- `Lcg`: 32-bit linear congruential noise (Numerical Recipes constants), uniform, scaled to the
  same RMS as the v1 noise. Integer only.
- `Halfband`: 47-tap equiripple halfband FIR, 96 -> 48 kHz. Passband 0-20 kHz (ripple < 0.01 dB),
  stopband from 28 kHz at -69 dB. 25 nonzero taps, 12 symmetric pairs + centre per output.
"""
from __future__ import annotations

import math

import numpy as np
from scipy.signal import remez

_TCLAMP = 3.6467385953296536                # the approximant's only real crossing of 1


def tanh(x: float) -> float:
    if x >= _TCLAMP:
        return 1.0
    if x <= -_TCLAMP:
        return -1.0
    x2 = x * x
    y = x * (945.0 + x2 * (105.0 + x2)) / (945.0 + x2 * (420.0 + 15.0 * x2))
    return min(1.0, max(-1.0, y))                 # rounding just below the crossing


class Lcg:
    A, C, M = 1664525, 1013904223, 1 << 32
    _SCALE = 0.35 * math.sqrt(3.0) / (1 << 31)     # uniform with the RMS of N(0, 0.35^2)

    def __init__(self, seed: int):
        self.s = (seed * 2654435761 + 12345) & 0xFFFFFFFF

    def block(self, n: int) -> np.ndarray:
        out = np.empty(n)
        s, a, c = self.s, self.A, self.C
        for i in range(n):
            s = (a * s + c) & 0xFFFFFFFF
            out[i] = ((s ^ 0x80000000) - (1 << 31)) * self._SCALE   # as a signed 32-bit int
        self.s = s
        return out


HB_TAPS = remez(47, [0, 20000, 28000, 48000], [1, 0], fs=96000)
HB_TAPS[np.abs(HB_TAPS) < 1e-9] = 0.0               # the halfband zeros, exactly


def decimate2(x: np.ndarray) -> np.ndarray:
    """96 -> 48 kHz with the halfband, delay-compensated (23 samples at 96 kHz)."""
    y = np.convolve(x, HB_TAPS)[23:23 + len(x)]
    return y[::2]
