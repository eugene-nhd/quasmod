"""(VA4 fork) Copied from synth-model src/vasynth/ladder.py at synth-model commit bb016a4 (the va lane's prototype), for VA4's
DSP program (dnfw.va.program with VA4): VA4's additions are made here, never in synth-model. Original docstring follows.

4-pole transistor ladder: Huovilainen's nonlinear model (tanh in every stage, half-sample
feedback delay, his cutoff and resonance corrections), run at 2x the DN2's rate.

Analog character: per-stage component mismatch (a per-unit tolerance), a little thermal noise in
the feedback (self-oscillation starts by itself, as on hardware), resonance a bit stronger in the
highs (A4 manual: "By design, Filter 1 has a stronger resonance in the higher frequencies"), and
part of the bass lost to resonance given back.
"""
from __future__ import annotations

import math

BASE_RATE = 48000.0


def coeffs(fc: float, res: float, fs: float) -> tuple[float, float]:
    """fc Hz, res 0..1 (self-oscillates near 1), fs the running rate -> (g, k)."""
    fb = fc / BASE_RATE
    fcr = 1.8730 * fb ** 3 + 0.4955 * fb * fb - 0.6490 * fb + 0.9988
    acr = -3.9364 * fb * fb + 1.8409 * fb + 0.9968
    g = 1.0 - math.exp(-2.0 * math.pi * (fc / fs) * fcr)
    hf = min(1.0, fc / 6000.0)
    k = 4.15 * acr * res * (0.9 + 0.15 * hf)
    return g, k


class Ladder:
    def __init__(self, rng, th=math.tanh):
        self.th = th
        self.s0 = self.s1 = self.s2 = self.s3 = 0.0
        self.t0 = self.t1 = self.t2 = self.t3 = 0.0
        self.fb = self.s3p = 0.0
        m = [1.0 + 0.015 * (2.0 * float(rng.random()) - 1.0) for _ in range(4)]
        self.m0, self.m1, self.m2, self.m3 = m

    def step(self, x: float, g: float, k: float, n: float) -> float:
        th = self.th
        u = x - k * self.fb + n
        self.s0 += g * self.m0 * (th(u) - self.t0)
        self.t0 = th(self.s0)
        self.s1 += g * self.m1 * (self.t0 - self.t1)
        self.t1 = th(self.s1)
        self.s2 += g * self.m2 * (self.t1 - self.t2)
        self.t2 = th(self.s2)
        self.s3 += g * self.m3 * (self.t2 - self.t3)
        self.t3 = th(self.s3)
        self.fb = 0.5 * (self.s3 + self.s3p)
        self.s3p = self.s3
        return self.s3 * (1.0 + 0.35 * k)


def zdf_coeffs(fc: float, res: float, fs: float) -> tuple[float, float]:
    """the solved ladder's (G, r): G = tan(pi fc / fs), exact cutoff with no correction table; r self-oscillates a
    little above 4 (the tanh stages take some loop gain). 2026-12-15, tuned to kittito's A4 by Eugene's ear ("tuned 7"):
    resonance ~ res^0.4 (as the cheap rational RES_RAT, the DSP's), the cutoff raised up to 0.75 octave around RES 96,
    the resonance fading just under the top (no whistle near 22 kHz) while the output keeps the level drop it gives."""
    if RES_SHIFT:                                     # the A4 at part resonance sounds as if its cutoff sat higher
        b = 1.0 - ((res - SHIFT_AT) / SHIFT_W) ** 2
        if b > 0.0:
            fc = min(FC_TOP, fc * 2.0 ** (RES_SHIFT * b))
    G = math.tan(math.pi * min(fc, 0.45 * fs) / fs)
    hf = min(1.0, fc / 6000.0)
    if RES_CURVE is None:
        a, bb, c = RES_RAT
        cur = res * (a + bb * res) / (c + res)
    else:
        rc = RES_CURVE
        if RES_MID:                                   # below MID_TOP the curve bends further
            w = min(1.0, max(0.0, math.log(fc / (MID_TOP / 3.0)) / math.log(3.0)))
            rc += RES_MID * (1.0 - w * w * (3.0 - 2.0 * w))
        cur = res ** rc if res > 0 else 0.0
    r = 4.3 * cur * (1.04 - HF_TILT + HF_TILT * hf)
    global OPEN_K
    OPEN_K = 1.0
    if TOP_HZ:
        r0 = r
        r /= 1.0 + (fc / TOP_HZ) ** TOP_POW           # resonance fading at the top (no whistle near Nyquist) ...
        if TOP_KEEP:                                   # ... keeping the level the resonance would have taken
            OPEN_K = (1.0 + r) / (1.0 + r0) * (1.0 + ZdfLadder.COMP * r0) / (1.0 + ZdfLadder.COMP * r)
    return G, r


# 2026-12-15, Eugene's choice, "tuned 7" (B, as approved 2026-12-14: RES_CURVE 1, HF_TILT 0.06, TOP_HZ 0, RES_SHIFT 0,
# ZdfLadder.COMP 0.35, ZdfLadderPort.KIN 1, HP_HZ 0)
RES_CURVE = None                                      # r ~ res^RES_CURVE; None: RES_RAT, the DSP's fit of res^0.4
RES_RAT = (0.7117876687940322, 0.3827244911360371, 0.09451215993006927)   # x (a + b x) / (c + x), 1 at 1
HF_TILT = 0.0                                         # resonance's rise from the lows to 6 kHz
TOP_HZ = 20000.0                                      # above it the resonance fades (0: never)
TOP_POW = 16                                          # how steeply
TOP_KEEP = True                                       # with it, the output keeps the open loss the full resonance gives
RES_SHIFT = 0.75                                      # octaves up, most at SHIFT_AT, none beyond +-SHIFT_W
SHIFT_AT = 96.0 / 127.0
SHIFT_W = 32.0 / 127.0
FC_TOP = 43200.0                                      # the shifted cutoff's highest (0.45 of 96 kHz, as G's)
RES_MID = 0.0                                         # the extra bend below MID_TOP (0: none)
MID_TOP = 12000.0                                     # from MID_TOP/3 to here it fades out
OPEN_K = 1.0                                          # the output gain TOP_KEEP sets, by zdf_coeffs


def _tdx(v: float, th) -> float:
    """tanh(v) / v, 1 at 0"""
    return 1.0 if abs(v) < 1e-6 else th(v) / v


class ZdfLadder:
    """2026-12-14 (Eugene: "a better sounding filter than more voices"): the same circuit as Ladder (tanh in every
    stage), with the feedback solved inside the sample instead of a half-sample late (no tuning and resonance tables
    needed, and it stays in tune when it self-oscillates). Trapezoidal integrators; each tanh is taken as a gain
    tanh(v)/v at the stage's state, so the loop is linear in the sample and solved exactly (Mystran's way); ITER
    refines those gains once more from the solved values. SUB: steps a sample (the input interpolated between the
    last sample and this one, the outputs averaged): SUB 2 runs the ladder at 4x the DN2's rate."""

    COMP = 0.15                                       # the bass given back as the resonance takes it: out x (1 + COMP r)

    def __init__(self, rng, th=math.tanh, iters: int = 0, sub: int = 1):
        self.th, self.iters, self.sub = th, iters, sub
        self.s = [0.0, 0.0, 0.0, 0.0]
        self.v3 = 0.0
        self.xp = 0.0
        m = [1.0 + 0.015 * (2.0 * float(rng.random()) - 1.0) for _ in range(4)]
        self.m = m

    def _one(self, x: float, G: float, r: float, n: float) -> float:
        th, s, m = self.th, self.s, self.m
        est = [s[0], s[1], s[2], s[3]]
        ue = x - r * self.v3 + n
        for _ in range(1 + self.iters):
            tu = _tdx(ue, th)
            T = [_tdx(e, th) for e in est]
            # v_i = a_i + b_i * v_(i-1), v_(-1) = u
            gi = [G * m[i] for i in range(4)]
            a = [s[i] / (1.0 + gi[i] * T[i]) for i in range(4)]
            bb = [gi[0] * tu / (1.0 + gi[0] * T[0])] + [gi[i] * T[i - 1] / (1.0 + gi[i] * T[i]) for i in range(1, 4)]
            A, B = 0.0, 1.0                    # v3 = A + B u
            for i in range(4):
                A, B = a[i] + bb[i] * A, bb[i] * B
            u = (x + n - r * A) / (1.0 + r * B)
            v = []
            p = u
            for i in range(4):
                p = a[i] + bb[i] * p
                v.append(p)
            ue, est = u, v
        for i in range(4):
            s[i] = 2.0 * v[i] - s[i]
        self.v3 = v[3]
        return v[3]

    def step(self, x: float, G: float, r: float, n: float) -> float:
        if self.sub == 1:
            y = self._one(x, G, r, n)
        else:
            y = 0.0
            for j in range(1, self.sub + 1):
                y += self._one(self.xp + (x - self.xp) * j / self.sub, G, r, n)
            y /= self.sub
        self.xp = x
        return y * (1.0 + self.COMP * r) * OPEN_K


_C = 3.6467385953296536                           # dsp.tanh's clamp


def _nd(v: float) -> tuple[float, float]:
    """tanh(v)/v as N/D, any scale: dsp.tanh's [5/4] Pade (N/D = tanh/v) inside its clamp, (1, |v|) beyond it, where
    the approximant is 1 (continuous at the clamp)"""
    a = abs(v)
    if a >= _C:
        return 1.0, a
    x2 = v * v
    return 945.0 + x2 * (105.0 + x2), 945.0 + x2 * (420.0 + 15.0 * x2)


def _nd_clip(v: float) -> tuple[float, float]:
    """tanh(v)/v as N/D from the clipped argument only (the DSP's CLIP): exact inside the clamp, 1/C beyond it. For
    the four stages, whose states stay far inside it (largest seen 1.8 against 3.65)"""
    vc = max(-_C, min(_C, v))
    x2 = vc * vc
    return 945.0 + x2 * (105.0 + x2), 945.0 + x2 * (420.0 + 15.0 * x2)


def _nd_in(v: float) -> tuple[float, float]:
    """the input's tanh(v)/v, exact past the clamp too (a negative OVR drives it to 6): Np/Dp of the clipped vc times
    vc/v, that ratio as (vc v + e) / (v v + e) (exactly 1 inside the clamp, never a zero denominator): one reciprocal"""
    vc = max(-_C, min(_C, v))
    x2 = vc * vc
    return (945.0 + x2 * (105.0 + x2)) * (vc * v + 1e-6), (945.0 + x2 * (420.0 + 15.0 * x2)) * (v * v + 1e-6)


class ZdfLadderPort(ZdfLadder):
    """ZdfLadder in the form the DSP runs: one reciprocal a stage, R = 1 / (D + g N), giving v = D R c and the
    stage's tanh y = N R c from c = s + g y_prev (so no tanh is ever divided by its argument), the input's gain one
    more and the loop's solve one more: 6 a sample, against the shipped ladder's 5 tanh. The gains come from the
    states (est), as ZdfLadder with ITER 0."""

    # 2026-12-15 (tuned 7): the input's level into the stages (out by its inverse), and a one-pole highpass in the
    # feedback (TPT), solved in the loop; 1.0 and 0 Hz give B as approved. The highpass in the DSP's form: its state hs
    # (after the sample); the feedback a sample late is (v3 - hs) / (1 - g), within the sample h1 (v - hs), and
    # hs' = v + a (hs - v), with h1 = 1 / (1 + g), a = (1 - g) / (1 + g)
    KIN = 0.1
    HP_HZ = 30.0
    FS = 96000.0
    # 2026-12-15 (Eugene: "yes go ahead"): a soft saturation in the feedback, as most VAs cap the self-oscillation inside
    # the loop: the feedback's gain times tanh(FBS w) / (FBS w) at the late feedback w (the stages' way, exact past
    # the clamp); 0: none
    FBS = 10.0

    def __init__(self, rng, sub: int = 1):
        super().__init__(rng, None, 0, sub)
        self.hs = 0.0
        g = math.tan(math.pi * self.HP_HZ / (self.FS * sub))
        self.ch, self.h1, self.ha = 1.0 / (1.0 - g), 1.0 / (1.0 + g), (1.0 - g) / (1.0 + g)

    def _one(self, x: float, G: float, r: float, n: float) -> float:
        s, m = self.s, self.m
        xn = x * self.KIN + n
        hs = self.hs
        kc, kh = r * self.ch, r * self.h1
        if self.FBS:
            fw = self.FBS * (self.v3 - hs) * self.ch
            fn, fd = _nd_in(fw)
            q = fn / fd
            kc, kh = kc * q, kh * q
        nu, du = _nd_in(xn - kc * (self.v3 - hs))
        tu = nu / du                                  # reciprocal 1
        al, be = 0.0, tu                              # y_(-1) = tu * u: alpha + beta u
        st = []
        for i in range(4):
            g = G * m[i]
            ni, di = _nd_clip(s[i])
            R = 1.0 / (di + g * ni)                   # reciprocals 2..5
            ca, cb = s[i] + g * al, g * be            # c = s + g y_prev
            st.append((di * R, ca, cb))
            al, be = ni * R * ca, ni * R * cb         # y_i
        k3, ca3, cb3 = st[3]
        u = (xn - kh * (k3 * ca3 - hs)) / (1.0 + kh * (k3 * cb3))   # reciprocal 6
        for i in range(4):
            k, ca, cb = st[i]
            v = k * (ca + cb * u)
            s[i] = 2.0 * v - s[i]
        self.v3 = v
        self.hs = v + self.ha * (hs - v)
        return v / self.KIN
