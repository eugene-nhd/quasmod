"""MnM PHASER (machine 18) model, 44.1 kHz / 16-sample blocks, lifted from P:$145045 (integer-exact).
Params p = CNTR DEP SPD MIX FB WID - INP (0..127). Six first-order all-passes in series per channel, one
coefficient a sample: alpha = lfo x DEP (1 - |c|) + c, c = (CNTR - 64)/64; feedback from the last stage,
bipolar (FB - 64)/64; wet = 0.707 (dry + chain)."""
import numpy as np
from chorus_ref import SIN, F

K = 0x28F5C
EMU_NO_SM = False


def W(v):
    return max(-0x800000, min(0x7FFFFF, v >> 24))


class Phaser:
    def __init__(self):
        self.c, self.s = -0x800000, 0
        self.cntr = 0          # x/y:(r6+$18), 2^-47
        self.dep = 0           # x/y:(r6+$19)
        self.depth = 0         # y:(r6+$1a) word
        self.wid = 0           # y:(r6+$1b)
        self.A, self.B = 0, 0  # y:(r6+$1d), y:(r6+$1c)
        self.fb = 0            # y:(r6+$13)
        self.st = [[0] * 7 for _ in range(2)]   # x parts of the 7 state words a channel

    def block(self, x, p):
        iw = p[7] << 16
        g2 = W(2 * iw * iw)
        xin = np.round(np.asarray(x) * 2 ** 23).astype(np.int64)
        dry = [[W((2 * int(xin[n, ch]) * g2) << 2) for n in range(16)] for ch in range(2)]
        sw = p[2] << 16
        sq = (sw * sw * 2) >> 24
        wv = (sq * 0x9566 * 2) >> 24
        s_out = []; c_out = []
        a, b = self.c << 24, self.s << 24
        x1 = self.c
        L = (1 << 55) - 1 if EMU_NO_SM else (1 << 47) - 1
        for n in range(16):
            y0 = W(b)
            s_out.append(y0); c_out.append(W(a))
            b = max(-L - 1, min(L, b - x1 * wv * 2))
            x1 = W(a)
            a = max(-L - 1, min(L, a + y0 * wv * 2))
        self.c, self.s = W(a), W(b)
        self.wid = ((self.wid << 24) + 2 * K * (p[5] << 16) - 2 * K * self.wid) >> 24
        idx = (self.wid * 0x800 * 2) >> 24 if self.wid > 0 else 0
        A, B = min(int(round(SIN[idx] * 2 ** 23)), 0x7FFFFF), min(int(round(SIN[idx + 2048] * 2 ** 23)), 0x7FFFFF)
        dA, dB = A - self.A, B - self.B
        An = [((self.A << 24) + n * (dA << 20)) >> 24 for n in range(16)]
        Bn = [((self.B << 24) + n * (dB << 20)) >> 24 for n in range(16)]
        self.A, self.B = A, B
        lfo = [[W(2 * Bn[n] * s_out[n] + 2 * An[n] * c_out[n]) for n in range(16)],
               [W(2 * Bn[n] * s_out[n] - 2 * An[n] * c_out[n]) for n in range(16)]]
        # CNTR, DEP smoothed (48-bit, the top word fed back)
        self.cntr += 2 * K * (p[0] << 16) - 2 * K * (self.cntr >> 24)
        self.dep += 2 * K * (p[1] << 16) - 2 * K * (self.dep >> 24)
        dw = self.dep >> 24
        bb = (self.cntr - (0x400000 << 24)) << 1              # (c - 0.5), asl: 2^-47 units
        cx = W(bb)                                           # x1: the centre, bipolar
        bb = abs(bb) + (-0x800000 << 24)
        y1 = W(-bb)                                          # 1 - |c|
        dnew = W(2 * dw * y1)
        dl = dnew - self.depth
        dn = [((self.depth << 24) + n * (dl << 20)) >> 24 for n in range(16)]
        self.depth = dnew
        alpha = [[W(2 * lfo[ch][n] * dn[n] + (cx << 24)) for n in range(16)] for ch in range(2)]
        # FB: bipolar, ramped over the block
        fa = ((p[4] << 16) - 0x400000) << 25
        fnew = W(fa)
        dlt = W(fa - (self.fb << 24))
        step = 2 * dlt * 0x80000                             # mpyi #$80000: /16, kept in the accumulator
        fbn = []
        acc = self.fb << 24
        for n in range(16):
            fbn.append(W(acc)); acc += step
        self.fb = fnew
        out = np.zeros((16, 2))
        mw = p[3] << 16
        for ch in range(2):
            st = self.st[ch]
            w = st[:] + [0] * 16                              # the sliding window: w[k..k+6] read, w[k+1..k+7] written
            last = st[6]
            for n in range(16):
                al = alpha[ch][n]
                v = W(2 * fbn[n] * last + (dry[ch][n] << 24))
                vin = v
                outs = []
                for j in range(6):
                    s0, s1 = w[n + j], w[n + j + 1]
                    o = W((s0 << 24) + 2 * vin * al - 2 * s1 * al)
                    outs.append(o)
                    vin = o
                w[n + 1] = v
                for j in range(6):
                    w[n + 2 + j] = outs[j]
                last = outs[5]
                k7 = 0x5A8241
                wet = W(2 * k7 * dry[ch][n] + 2 * k7 * last)
                out[n, ch] = W(2 * (0x7FFFFF - mw) * dry[ch][n] + 2 * mw * wet) * F
            self.st[ch] = w[16:23]
        return out

    def run(self, x, p):
        y = np.zeros_like(x)
        for b0 in range(0, len(x), 16):
            y[b0:b0 + 16] = self.block(x[b0:b0 + 16], p)
        return y
