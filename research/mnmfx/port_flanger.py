"""The FLANGER as the DN2 runs it (float, rate-scaled; see port_chorus.py for the conventions).
Lines written for the whole block first (the chip's order), then the swept reads: 4-point Lagrange at
tap + 1. Feedback from the unswept (new) base, linear, bipolar: 0.99 (FB - 64)/63."""
import math
import numpy as np

KS = 0x28F5C / 2 ** 23


class PortFlanger:
    def __init__(self, rate=44100.0, chip=True):
        self.r = rate / 44100.0
        self.n = 4096 if self.r == 1 else 8192
        self.line = np.zeros((2, self.n))
        self.wp = 0
        self.c, self.s = -1.0, 0.0
        self.base = None
        self.dep = 0.0
        self.depth = 0.0
        self.wid = 0.0
        self.A, self.B = 0.0, 0.0
        self.count = 0
        self.k = 1.0 - (1.0 - KS) ** (1.0 / self.r)
        self.chip = chip
        self.inp = 64

    def block(self, x, p):
        DEL, DEP, SPD, MIX, FB, WID = p[:6]
        if len(p) > 7: self.inp = p[7]
        r, k = self.r, self.k
        tgt = (math.floor(-1021 * DEL / 128) - 3) * r if r == 1 else (-1021 * DEL / 128 - 3) * r
        if self.base is None:
            self.base = float(tgt)                      # the chip's init: the target
        fade = 0.0
        if self.count < 128:
            self.count += 1
        else:
            fade = 1.0
        g = (self.inp / 128.0) ** 2 * 4.0
        dry = x * g
        if self.chip: dry = np.clip(dry, -1.0, 1.0)
        w = math.floor(SPD * SPD * 0x9566 / 16384) / 2 ** 23 / r
        s_out = np.empty(16); c_out = np.empty(16)
        a, b, x1 = self.c, self.s, self.c
        for n in range(16):
            s_out[n] = b; c_out[n] = a
            nb = b - x1 * w
            x1 = a
            a = min(max(a + b * w, -1.0), 1.0)
            b = min(max(nb, -1.0), 1.0)
        self.c, self.s = a, b
        self.wid += k * (WID / 128.0 - self.wid)
        th = math.floor(self.wid * 2048) * (2 * math.pi / 8192)
        A, B = math.sin(th), math.cos(th)
        ramp = np.arange(16) / 16.0
        An = self.A + (A - self.A) * ramp; Bn = self.B + (B - self.B) * ramp
        self.A, self.B = A, B
        lfo = [Bn * s_out + An * c_out, Bn * s_out - An * c_out]
        old = self.base
        self.base += k * (tgt - math.floor(self.base))
        self.dep += k * (DEP / 128.0 - self.dep)
        depth = self.dep * -(self.base + 2 * r)
        dn = self.depth + (depth - self.depth) * ramp
        self.depth = depth
        pos = old + np.arange(16) * ((self.base - old) / 16.0 + 1.0)
        # the lines: dry + feedback from the new base (linear), the whole block first
        gfb = 0.99 * max(-1.0, min(1.0, (FB - 64) / 63.0)) * fade      # the chip holds the word to +-1 first
        bi = math.floor(self.base); f = self.base - bi
        for ch in range(2):
            for n in range(16):
                i = (self.wp + bi + n) % self.n
                tap = (1 - f) * self.line[ch, i] + f * self.line[ch, (i + 1) % self.n]
                self.line[ch, (self.wp + n) % self.n] = min(max(dry[n, ch] + gfb * tap, -1.0), 1.0)
        wet = np.zeros((16, 2))
        for ch in range(2):
            t = lfo[ch] * dn + pos
            for n in range(16):
                i = math.floor(t[n]); fr = t[n] - i
                w0 = -fr ** 3 / 6 + fr * fr / 2 - fr / 3
                w1 = fr ** 3 / 2 - fr * fr - fr / 2 + 1
                w2 = -fr ** 3 / 2 + fr * fr / 2 + fr
                w3 = fr ** 3 / 6 - fr / 6
                pts = [self.line[ch, (self.wp + i + q) % self.n] for q in range(4)]
                wet[n, ch] = w0 * pts[0] + w1 * pts[1] + w2 * pts[2] + w3 * pts[3]
                if self.chip: wet[n, ch] = min(max(wet[n, ch], -1.0), 1.0)
        self.wp = (self.wp + 16) % self.n
        wm = 0.70710678 * (fade * dry + wet)
        if self.chip: wm = np.clip(wm, -1.0, 1.0)
        M = MIX / 128.0
        o = (1.0 - M) * dry + M * wm
        return np.clip(o, -1.0, 1.0) if self.chip else o

    def run(self, x, p):
        y = np.zeros_like(x)
        for b0 in range(0, len(x), 16):
            y[b0:b0 + 16] = self.block(x[b0:b0 + 16], p)
        return y
