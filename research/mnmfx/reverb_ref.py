"""MnM REVERB (machine 13) model, 44.1 kHz / 16-sample blocks, lifted from P:$1453DC (integer-exact).
Params p = DEC DAMP GATE MIX HP LP - INP (0..127).

Structure: mono input (L+R) INP^2 x 2 -> five Schroeder all-passes (47..223 samples, gains -0.96..-0.84
alternating, x (0.7 + 0.05 DEC)) -> six delay lines (2679 2463 1827 1637 and two modulated: 2048, 1024),
each read through a one-pole low pass (DAMP's table), mixed by DEC's 6-word table (rotations) back into the
lines with the diffused input / 6; stereo out = two sums of four lines; a gate (envelope follower, GATE's
time, 0.01/sample up, x0.99 down); HP then LP one-poles; out = 4 (MIX wet + (1-MIX) INP^2 dry)."""
import sys, pickle
import numpy as np
from chorus_ref import F

import os as _os, pathlib as _pl
# v0.637: the MnM memory image (the research kit's mnmre/mem.pkl): $MNMRE_MEM, else beside the repo
_MEM = _os.environ.get('MNMRE_MEM') or str(_pl.Path(__file__).resolve().parents[3] / 'mnm-research' / 'mnmre' / 'mem.pkl')
_m = pickle.load(open(_MEM, 'rb'))
def word(a): return _m.get((0, a), 0)
def s24(v): v &= 0xFFFFFF; return v - (1 << 24) if v & 0x800000 else v
SINE = [s24(v) for v in __import__('chorus_ref').rom.fm_sine()[:8192]]
LPK = [s24(word(0x144AC7 + i)) for i in range(128)]


def W(v):
    return max(-0x800000, min(0x7FFFFF, v >> 24))


class Line:
    """A modulo buffer: words, pointer arithmetic modulo M+1."""
    def __init__(self, m):
        self.n = m + 1
        self.d = [0] * self.n


class Reverb:
    AP_K = [s24(word(0x14561C + i)) for i in range(5)]
    AP_M = [word(0x145621 + i) for i in range(5)]           # 0x2e 0x42 0x64 0x94 0xde
    L_M = [word(0x145626 + i) for i in range(6)]            # a76 99e 722 664 7ff 3ff

    def __init__(self):
        self.ap = [Line(m) for m in self.AP_M]
        self.ap_p = [0] * 5
        self.ap_w = [0] * 5                                 # x:(r6+$3f+i): the carried w
        self.lines = [Line(m) for m in self.L_M]
        # read pointers (offsets in each line) and write pointers, as init sets them
        self.rp = [0, 0, 0, 0, 0, 0]
        self.wp = [0xA67, 0x98F, 0x713, 0x655, 0x577, 0x265]
        self.lp = [0] * 6                                   # the lines' one-pole states (48-bit)
        self.sp = 0                                         # the sine pointer (offset in 8192)
        self.env = 0; self.peak = 0; self.cnt = 0; self.gain = 0
        self.gate_t = 0xF4240
        self.hp = [0, 0]; self.hpx = [0, 0]; self.lpo = [0, 0]
        self.count = 0; self.fade = 0

    def block(self, x, p):
        xin = np.round(np.asarray(x) * 2 ** 23).astype(np.int64)
        X = [[int(xin[n, 0]), int(xin[n, 1])] for n in range(16)]
        # the start-up fade (256 blocks)
        b = 0x7FFFFF
        if self.count < 0x100:
            self.count += 1; b = 0
        self.fade = b
        if b == 0:
            damp_t = 0x1457AC
        else:
            damp_t = 0x1457B2 + 6 * (p[1] >> 1)
        dec_t = 0x14562C + 6 * (p[0] >> 1)
        gw = p[2] << 16
        gt = ((gw * gw * 2) >> 24) >> 11
        self.gate_t = 0xF4240 if gt > 0xFA0 else gt
        # input: (L + R) INP^2, x2
        iw = p[7] << 16
        g2 = W(2 * iw * iw)
        y = [W((2 * g2 * X[n][0] + 2 * g2 * X[n][1]) << 1) for n in range(16)]
        # five all-passes in series, in place
        dw = p[0] << 16
        gb = W(2 * dw * 0x66666 + (0x59999A << 24))             # mpyi #$66666, + 0.7
        g = W(2 * gb * self.fade)
        for i in range(5):
            ln = self.ap[i]; ptr = self.ap_p[i]
            gi = W(2 * g * self.AP_K[i])
            w = self.ap_w[i]
            x0 = ln.d[ptr]
            out = []
            for n in range(16):
                a = x0 << 24
                ln.d[ptr] = w
                y0 = w
                ptr = (ptr + 1) % ln.n
                a = a - 2 * gi * y0
                bin_ = y[n]
                x0 = ln.d[ptr]
                out.append(W(a))
                w = W((bin_ << 24) + 2 * gi * x0)
            y = out
            self.ap_p[i] = ptr; self.ap_w[i] = w
        self.ydiff = list(y)
        # the four static lines, each through its low pass
        Y = {}
        k = [s24(word(damp_t + i)) for i in range(6)]
        for i in range(4):
            ln = self.lines[i]; r = self.rp[i]; a = self.lp[i]
            o = []
            for n in range(16):
                o.append(W(a))
                x1 = W(a)
                y0 = ln.d[(r + n) % ln.n]
                a = a + 2 * y0 * k[i] - 2 * x1 * k[i]
            self.lp[i] = a; self.rp[i] = (r + 16) % ln.n
            Y[0x20 + 0x10 * i] = o
        # the two modulated lines: the sine's value >> 21 offsets the read, its fraction interpolates
        sv = SINE[self.sp]
        self.sp = (self.sp + 16) & 0x1FFF
        bacc = sv << 24
        n1 = bacc >> 45                                       # asr #21: b1
        b0 = (bacc >> 21) & 0xFFFFFF
        fr = b0 >> 1                                          # y1
        omf = 0x7FFFFF - fr                                   # x0
        kc = k[4]
        c1 = W(2 * kc * omf)                                  # coef (1 - f)
        c2 = W(2 * fr * kc)                                   # coef f
        for j, i in enumerate((4, 5)):
            ln = self.lines[i]; r = (self.rp[i] + n1) % ln.n; a = self.lp[i]
            o = []
            for n in range(16):
                o.append(W(a))
                old = W(a)
                s0 = ln.d[(r + n) % ln.n]; s1 = ln.d[(r + n + 1) % ln.n]
                a = a + 2 * s0 * c1 + 2 * s1 * c2 - 2 * old * kc
            self.lp[i] = a; self.rp[i] = (self.rp[i] + 16) % ln.n
            Y[0x60 + 0x10 * j] = o
        # the matrix: DEC's six words
        c = [s24(word(dec_t + i)) for i in range(6)]
        y20, y30, y40, y50, y60, y70 = (Y[a] for a in (0x20, 0x30, 0x40, 0x50, 0x60, 0x70))
        wet = []
        for n in range(16):
            a = 2 * c[2] * y40[n] - 2 * c[5] * y70[n] - 2 * c[3] * y50[n]
            bb = a + 2 * c[0] * y20[n]
            a = a + 2 * c[1] * y30[n]
            wet.append([W(a << 1), W(bb << 1)])
        ins = [
            [W(-2 * c[4] * y60[n] + 2 * c[5] * y70[n]) for n in range(16)],
            [W(2 * c[0] * y20[n] + 2 * c[3] * y50[n]) for n in range(16)],
            [W(2 * c[0] * y20[n] - 2 * c[3] * y50[n]) for n in range(16)],
            [W(-2 * c[4] * y60[n] - 2 * c[5] * y70[n]) for n in range(16)],
            [W(2 * c[1] * y30[n] + 2 * c[2] * y40[n]) for n in range(16)],
            [W(2 * c[1] * y30[n] - 2 * c[2] * y40[n]) for n in range(16)],
        ]
        for i in range(6):
            ln = self.lines[i]; wp = self.wp[i]
            for n in range(16):
                ln.d[(wp + n) % ln.n] = W((ins[i][n] << 24) + 2 * y[n] * 0x155556)
            self.wp[i] = (wp + 16) % ln.n
        # the gate
        a = self.env << 24; bmax = 0
        for n in range(16):
            x1 = W(a)
            v = abs(y[n] << 24)
            x0 = W(v)
            a = 2 * x1 * 0x7FEF9E + 2 * x0 * 0x1062
            if abs(a) > abs(bmax): bmax = a
        self.env = W(a)
        oldpk = self.peak
        self.peak = W(bmax)
        rise = bmax - (oldpk << 24)
        if self.cnt >= self.gate_t:
            self.cnt = 0x7FFFF0
        else:
            self.cnt += 1
        opening = True
        if self.gate_t != 0x7FFFFF:
            if rise >= (0xA8 << 24):
                self.cnt = 0
            elif self.cnt >= self.gate_t:
                opening = False
        gg = []
        if opening:
            acc = self.gain << 24
            for n in range(16):
                gg.append(W(acc)); acc += 0x147AE << 24
            self.gain = W(acc)
        else:
            acc = self.gain << 24; x1 = self.gain
            for n in range(16):
                gg.append(W(acc))
                nx1 = W(acc)
                acc = 2 * x1 * 0x7EB852
                x1 = nx1
            self.gain = W(acc)
        wet = [[W(2 * gg[n] * wet[n][ch]) for ch in range(2)] for n in range(16)]
        # HP (one-pole, the output a sample late)
        kh = LPK[p[4]]
        gh = W(-2 * 0x400000 * W((kh << 24) + (-0x800000 << 24)))
        hpo = [[0, 0] for _ in range(16)]
        for ch in range(2):
            a = self.hp[ch]; xp = self.hpx[ch]
            for n in range(16):
                hpo[n][ch] = W(a)
                old = W(a)
                a = a - 2 * xp * gh - 2 * kh * old + 2 * wet[n][ch] * gh
                xp = wet[n][ch]
            self.hp[ch] = a; self.hpx[ch] = xp
        # LP
        kl = LPK[p[5]]
        out = np.zeros((16, 2))
        mw = p[3] << 16
        dg = W(2 * (0x7FFFFF - mw) * g2)
        for ch in range(2):
            a = self.lpo[ch]
            for n in range(16):
                o = W(a)
                old = W(a)
                a = a + 2 * hpo[n][ch] * kl - 2 * old * kl
                out[n, ch] = W((2 * mw * o + 2 * dg * X[n][ch]) << 2) * F
            self.lpo[ch] = a
        return out

    def run(self, x, p):
        yy = np.zeros_like(x)
        for b0 in range(0, len(x), 16):
            yy[b0:b0 + 16] = self.block(x[b0:b0 + 16], p)
        return yy
