"""MnM FLANGER (machine 19) model at 44.1 kHz, 16-sample blocks, lifted from P:$144E9A.
Params p = DEL DEP SPD MIX FB WID - INP (0..127). Line 4096 a channel; feedback from the unswept delay
(linear), the swept read 4-point Lagrange; wet = 0.707 (dry + swept)."""
import numpy as np
from chorus_ref import SIN, F

K = 0x28F5C
EMU_NO_SM = False   # the dsp56300 emulator never applies SM's saturation (limit_arithmeticSaturation is unused)


def W(v):
    return max(-0x800000, min(0x7FFFFF, v >> 24))


class Flanger:
    N = 4096

    def __init__(self):
        self.line = np.zeros((2, self.N), dtype=np.int64)
        self.wp = 0
        self.c, self.s = -0x800000, 0
        self.base = None
        self.dep = 0
        self.depth = 0
        self.wid = 0
        self.A, self.B = 0, 0
        self.count = 0

    def block(self, x, p):
        MIX = p[3] / 128.0
        if self.base is None:
            self.base = ((((p[0] << 16) * -1021 * 2) >> 24) - 3) << 24
        fade = 0.0
        if self.count < 0x80:
            self.count += 1
        else:
            fade = -1.0
        iw = p[7] << 16
        g2 = W(2 * iw * iw)
        xin = np.round(np.asarray(x) * 2 ** 23).astype(np.int64)
        dry = [[W((2 * int(xin[n, ch]) * g2) << 2) for ch in range(2)] for n in range(16)]
        # LFO
        sw = p[2] << 16
        sq = (sw * sw * 2) >> 24
        wv = (sq * 0x9566 * 2) >> 24
        s_out = []; c_out = []
        a, b = self.c << 24, self.s << 24
        x1 = self.c
        L = (1 << 55) - 1 if EMU_NO_SM else (1 << 47) - 1   # SR SM (bit 20): the chip saturates at 48 bits
        for n in range(16):
            y0 = W(b)
            s_out.append(y0); c_out.append(W(a))
            b = max(-L - 1, min(L, b - x1 * wv * 2))
            x1 = W(a)
            a = max(-L - 1, min(L, a + y0 * wv * 2))
        self.c, self.s = W(a), W(b)
        # WID
        self.wid = ((self.wid << 24) + 2 * K * (p[5] << 16) - 2 * K * self.wid) >> 24
        idx = (self.wid * 0x800 * 2) >> 24 if self.wid > 0 else 0
        A, B = min(int(round(SIN[idx] * 2 ** 23)), 0x7FFFFF), min(int(round(SIN[idx + 2048] * 2 ** 23)), 0x7FFFFF)
        dA, dB = A - self.A, B - self.B
        An = [((self.A << 24) + n * (dA << 20)) >> 24 for n in range(16)]
        Bn = [((self.B << 24) + n * (dB << 20)) >> 24 for n in range(16)]
        self.A, self.B = A, B
        lfoL = [W(2 * Bn[n] * s_out[n] + 2 * An[n] * c_out[n]) for n in range(16)]
        lfoR = [W(2 * Bn[n] * s_out[n] - 2 * An[n] * c_out[n]) for n in range(16)]
        # base, depth
        old_base = self.base
        target = (((p[0] << 16) * -1021 * 2) >> 24) - 3
        self.base += 2 * K * target - 2 * K * (self.base >> 24)
        self.dep += 2 * K * (-(p[1] << 16)) - 2 * K * (self.dep >> 24)
        dep_w = self.dep >> 24
        bw = ((self.base + (2 << 24)) << 10) >> 24
        dw = max(-0x800000, min(0x7FFFFF, (dep_w * bw * 2) >> 24))
        dl = dw - self.depth
        dn = [((self.depth << 24) + n * (dl << 20)) >> 24 for n in range(16)]
        self.depth = dw
        step = (self.base - old_base + (16 << 24)) >> 4
        taps = []
        for lw in (lfoL, lfoR):
            taps.append([((2 * lw[n] * dn[n]) >> 10) + old_base + n * step for n in range(16)])
        self.taps = taps
        # write the lines: input + feedback from the unswept delay (the new base), linear
        fbw = (p[4] << 16) - 0x400000
        fbw = W((fbw * 0x410410 * 2) << 2)                          # mpyi, asl #2, the word
        fbw = W(fbw * 0x7EB852 * 2)
        bi = self.base >> 24
        f = (self.base & 0xFFFFFF) >> 1
        fz = -0x800000 if fade else 0
        gf = W(2 * fbw * f); g1 = W(2 * fbw * (0x7FFFFF - f))
        y0 = W(-2 * gf * fz); y1 = W(-2 * fz * g1)
        old_wp = self.wp
        N = self.N
        for ch in range(2):
            for n in range(16):
                i = (old_wp + bi + n) & (N - 1)
                acc = 2 * int(self.line[ch, i]) * y1 + 2 * int(self.line[ch, (i + 1) & (N - 1)]) * y0 + 2 * 0x7FFFFF * dry[n][ch]
                self.line[ch, (old_wp + n) & (N - 1)] = W(acc)
        self.wp = (old_wp + 16) & (N - 1)
        C = [s24 for s24 in (0xEAAAAB - (1 << 24), 0x400000, 0xD55555 - (1 << 24), 0x400000, -0x800000, -0x400000,
                             -0x400000, 0x400000, 0x7FFFFF, 0x155555, 0xEAAAAB - (1 << 24))]
        wet = [[0, 0] for _ in range(16)]
        for ch in range(2):
            for n in range(16):
                t = taps[ch][n]
                i = t >> 24
                fr = (t & 0xFFFFFF) >> 1
                f2 = W(2 * fr * fr); f3 = W(2 * fr * f2)
                w0 = W(2 * f3 * C[0] + 2 * f2 * C[1] + 2 * fr * C[2])
                w1 = W(2 * f3 * C[3] + 2 * f2 * C[4] + 2 * fr * C[5] + (1 << 47))
                w2 = W(2 * f3 * C[6] + 2 * f2 * C[7] + 2 * fr * C[8])
                w3 = W(2 * f3 * C[9] + 2 * fr * C[10])
                j = old_wp + i
                pts = [int(self.line[ch, (j + k) & (N - 1)]) for k in range(4)]
                wet[n][ch] = W(2 * (w0 * pts[0] + w1 * pts[1] + w2 * pts[2] + w3 * pts[3]))
        k7 = 0x5A8241
        yq = W(-2 * fz * k7)
        mw = p[3] << 16
        out = np.zeros((16, 2))
        for n in range(16):
            for ch in range(2):
                wm = W(2 * dry[n][ch] * yq + 2 * k7 * wet[n][ch])
                out[n, ch] = W(2 * (0x7FFFFF - mw) * dry[n][ch] + 2 * mw * wm) * F
        return out

    def run(self, x, p):
        y = np.zeros_like(x)
        for b0 in range(0, len(x), 16):
            y[b0:b0 + 16] = self.block(x[b0:b0 + 16], p)
        return y
