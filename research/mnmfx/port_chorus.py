"""The CHORUS as the DN2 runs it (float, rate-scaled): the MnM's 16-sample block, every time constant
kept in seconds. At rate 44100 it is the MnM's algorithm in float; held to chorus_ref there.
Simplifications vs the chip (documented): no start-up fade (the lines start cleared), the base delay
smooths in float (the chip's top-word truncation leaves it anywhere in [t, t+1) samples), WID's angle
is continuous (the chip steps it in 2048 steps of 90 degrees), no clamp on dry and out (the DN2 has
headroom; the line keeps the chip's +-1 clamp)."""
import math
import numpy as np
from chorus_ref import LPK

N = 2048


def rescale_k(k, r):
    """a per-sample (or per-block) one-pole coefficient k at the MnM's rate, for a rate r times it"""
    return 1.0 - (1.0 - k) ** (1.0 / r)


class PortChorus:
    def __init__(self, rate=44100.0, inp=64, chip=True):
        self.chip = chip
        self.words = False             # test only: the chip's 24-bit LFO words
        self.r = rate / 44100.0
        self.n = N if self.r == 1 else int(round(N * self.r)) + 4
        self.line = np.zeros((2, self.n), np.float64)
        self.wp = 0
        self.c, self.s = -1.0, 0.0
        self.base = None
        self.dep = 0.0
        self.depth = 0.0
        self.wid = 0.0
        self.A, self.B = 0.0, 0.0
        self.lp = [0.0, 0.0]
        self.k = rescale_k(0x28F5C / 2 ** 23, self.r)
        self.inp = inp
        self.count = 0

    def block(self, x, p):
        DEL, DEP, SPD, MIX, FB, WID, LP = p[:7]
        if len(p) > 7: self.inp = p[7]                 # the DN2 page has TRIG there: INP stays 64
        r = self.r
        fade = 1.0
        if self.count < 128:
            self.count += 1; fade = 0.0
        if self.base is None:
            self.base = float(math.floor(-7.75 * DEL * r))
        g = (self.inp / 128.0) ** 2 * 4.0
        dry = x * g
        if self.chip: dry = np.clip(dry, -1.0, 1.0)
        w = math.floor(SPD * SPD * 0x956 / 16384) / 2 ** 23 / r     # the chip's word
        s_out = np.empty(16); c_out = np.empty(16)
        a, b, x1 = self.c, self.s, self.c
        T = (lambda v: math.floor(v * 2 ** 23) / 2 ** 23) if self.words else (lambda v: v)
        a, b, x1 = T(a), T(b), T(x1)
        for n in range(16):
            yb = T(b)
            s_out[n] = yb; c_out[n] = T(a)
            nb = b - x1 * w
            x1 = T(a)
            a = min(max(a + yb * w, -1.0), 1.0)
            b = min(max(nb, -1.0), 1.0)
        self.c, self.s = T(a), T(b)
        k = self.k
        self.wid += k * (WID / 128.0 - self.wid)
        th = math.floor(self.wid * 2048) * (2 * math.pi / 8192)   # the chip's 2048 steps
        A, B = math.sin(th), math.cos(th)
        ramp = np.arange(16) / 16.0
        An = self.A + (A - self.A) * ramp; Bn = self.B + (B - self.B) * ramp
        self.A, self.B = A, B
        sR = Bn * s_out + An * c_out
        cR = Bn * c_out - An * s_out
        h = math.sqrt(3) / 2
        lfo = np.array([s_out, -0.5 * s_out + h * c_out, -0.5 * s_out - h * c_out,
                        sR, -0.5 * sR + h * cR, -0.5 * sR - h * cR])
        old = self.base
        self.base += k * (-(7.75 * DEL + 16) * r - math.floor(self.base))   # the chip's top word only
        self.dep += k * (DEP / 128.0 - self.dep)
        depth = self.dep * -(self.base + 16 * r)
        dn = self.depth + (depth - self.depth) * ramp
        self.depth = depth
        pos = old + np.arange(16) * ((self.base - old) / 16.0 + 1.0)
        taps = lfo * dn[None, :] + pos[None, :]
        out = np.zeros((6, 16))
        for v in range(6):
            ch = 0 if v < 3 else 1
            t = taps[v]
            i = np.floor(t).astype(int)
            fr = t - i
            i0 = (self.wp + i) % self.n
            i1 = (i0 + 1) % self.n
            out[v] = self.line[ch, i0] + (self.line[ch, i1] - self.line[ch, i0]) * fr
        wet = np.stack([out[0:3].sum(0), out[3:6].sum(0)], 1) * (fade / 3.0)
        kk = rescale_k(LPK[LP], r)
        lpo = np.empty((16, 2))
        for ch in range(2):
            st = self.lp[ch]
            for n in range(16):
                lpo[n, ch] = st
                st = st + kk * (wet[n, ch] - st)
            self.lp[ch] = st
        gfb = -FB / 128.0 - 0xFD71 / 2 ** 23
        gin = (1.0 - gfb) / 2
        w_in = np.clip(gin * dry + gfb * lpo, -1.0, 1.0)
        for n in range(16):
            self.line[:, (self.wp + n) % self.n] = w_in[n]
        self.wp = (self.wp + 16) % self.n
        M = MIX / 128.0
        o = (1.0 - M) * dry + M * wet
        return np.clip(o, -1.0, 1.0) if self.chip else o

    def run(self, x, p):
        y = np.zeros_like(x)
        for b0 in range(0, len(x), 16):
            y[b0:b0 + 16] = self.block(x[b0:b0 + 16], p)
        return y
