"""MnM CHORUS (machine 15) float model at the MnM's 44.1 kHz, 16-sample blocks, lifted from P:$14767B.
Params p = DEL DEP SPD MIX FB WID LP INP, each 0..127. Input/output: (N, 2) float arrays.
fs_scale: run the same machine at another rate (48 kHz: blocks of 16 at 48k, times and rates rescaled)."""
import sys, numpy as np
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[2] / 'src'))   # v0.637: the repo's own
from dnfw.mnm import rom

SIN = np.array(rom.fm_sine(), float) / 2 ** 23            # 8193 words, a full cycle in 8192
LPK = np.array(rom.words(0x144AC7, 128), float) / 2 ** 23   # the one-pole coefficients by LP
F = 2.0 ** -23
EMU_NO_SM = False   # the dsp56300 emulator never applies SM's saturation (limit_arithmeticSaturation is unused)


class Chorus:
    def __init__(self, voice=0, rate=44100.0):
        self.r = rate / 44100.0                 # 1 at the MnM's rate
        self.line = np.zeros((2, 2048))
        self.wp = 0                             # write position (both lines)
        self.c, self.s = -0x800000, 0              # the LFO (x:(r6+$11), x:(r6+$12))
        self.base = None                        # x/y:(r6+$1d), in samples (negative)
        self.dep = 0                            # x/y:(r6+$22), 2^-47 units
        self.depth = 0                          # y:(r6+$23), a word
        self.wid = 0                          # y:(r6+$24)
        self.A, self.B = 0, 0               # y:(r6+$26), y:(r6+$25): the R phase's sin, cos (last block)
        self.lp = [0.0, 0.0]                    # y:(r6+$1e/$1f)
        self.count = 0                          # y:(r6+$21): the fade-in counter
        self.fade_on = True

    def block(self, x, p):
        """x: (16, 2) input; p: 8 params (0..127). Returns (16, 2)."""
        DEL, DEP, SPD, MIX, FB, WID, LP, INP = [v / 128.0 for v in p]
        k = 0.02
        if self.base is None:                   # 48-bit b1:b0, b1 in samples
            self.base = (((p[0] << 16) * -992 * 2) >> 24 if self.r == 1 else int(round(-7.75 * p[0] * self.r))) << 24
        fade = 1.0
        if self.fade_on:
            if self.count < 0x80:
                self.count += 1
                fade = 0.0
        g = INP * INP * 4.0
        dry = np.clip(x * g, -1.0, 1.0 - F)                        # limited into y:0..31
        # the LFO: a magic circle with a one-sample lag in the sine's update
        sw = p[2] << 16
        sq = (sw * sw * 2) >> 24                                   # mpy x0,x0,a: the a1 word
        wv = (sq * 0x956 * 2) >> 24 if self.r == 1 else int(round(((sq * 0x956 * 2) / 2 ** 24) / self.r))
        s_out = np.empty(16); c_out = np.empty(16)
        a, b = self.c << 24, self.s << 24                          # x:(r6+$11), x:(r6+$12) words
        x1 = self.c
        def wd(v):                                                 # an accumulator moved to a word
            return max(-0x800000, min(0x7FFFFF, v >> 24))
        L = (1 << 55) - 1 if EMU_NO_SM else (1 << 47) - 1   # SR SM (bit 20): the chip saturates at 48 bits
        for n in range(16):
            y0 = wd(b)
            s_out[n] = y0 * F; c_out[n] = wd(a) * F
            b = max(-L - 1, min(L, b - x1 * wv * 2))
            x1 = wd(a)
            a = max(-L - 1, min(L, a + y0 * wv * 2))
        self.c, self.s = wd(a), wd(b)
        # WID: the R LFO's phase offset, smoothed; sin/cos ramped over the block
        K2 = 0x28F5C
        self.wid = (((self.wid << 24) + 2 * K2 * (p[5] << 16) - 2 * K2 * self.wid) >> 24)
        idx = (self.wid * 0x800 * 2) >> 24 if self.wid > 0 else 0
        A, B = int(round(SIN[idx] * 2 ** 23)), int(round(SIN[idx + 2048] * 2 ** 23))
        A = min(A, 0x7FFFFF); B = min(B, 0x7FFFFF)
        dA, dB = A - self.A, B - self.B
        An = [((self.A << 24) + n * (dA << 20)) >> 24 for n in range(16)]
        Bn = [((self.B << 24) + n * (dB << 20)) >> 24 for n in range(16)]
        self.A, self.B = A, B
        sw_ = [int(round(v * 2 ** 23)) for v in s_out]; cw_ = [int(round(v * 2 ** 23)) for v in c_out]
        def W(v): return max(-0x800000, min(0x7FFFFF, v >> 24))
        sR = [W(2 * Bn[n] * sw_[n] + 2 * An[n] * cw_[n]) for n in range(16)]
        cR = [W(2 * cw_[n] * Bn[n] - 2 * sw_[n] * An[n]) for n in range(16)]
        H, Q = -0x400000, 0x6ED9EC
        def v3(s_, c_, q): return [W(2 * H * s_[n] + 2 * q * c_[n]) for n in range(16)]
        lfo = np.array([sw_, v3(sw_, cw_, Q), v3(sw_, cw_, 0x912614 - 0x1000000),
                        sR, v3(sR, cR, Q), v3(sR, cR, 0x912614 - 0x1000000)], float) / 2 ** 23
        # DEL: base delay (samples), smoothed; DEP: depth, smoothed
        old_base = self.base
        K = 0x28F5C
        target = (((p[0] << 16) * -992 * 2) >> 24) - 16 if self.r == 1 else int(round(-(7.75 * p[0] + 16) * self.r))
        self.base += 2 * K * target - 2 * K * (self.base >> 24)     # maci: the old value's top word only
        D = p[1] << 16
        self.dep += 2 * K * (-D) - 2 * K * (self.dep >> 24)         # 2^-47 units
        dep_w = self.dep >> 24                                      # x1 = a1 (a fraction word)
        bw = ((self.base + (16 << 24)) << 8) >> 24                  # (b - (-16)) << 8, the b1 word
        dw = max(-0x800000, min(0x7FFFFF, (dep_w * bw * 2) >> 24))  # mpy x1,x0,a -> y:(r6+$23)
        dl = dw - self.depth
        dn = np.array([((self.depth << 24) + n * (dl << 20)) >> 24 for n in range(16)])
        self.depth = dw
        step = (self.base - old_base + (16 << 24)) >> 4
        lw = np.round(lfo * 2 ** 23).astype(np.int64)
        taps = np.empty((6, 16))
        for v in range(6):
            for n in range(16):
                acc = ((2 * int(lw[v, n]) * int(dn[n])) >> 8) + old_base + n * step
                taps[v, n] = acc / 2.0 ** 24
        pos = None
        self.taps, self.lfo, self.dn, self.pos = taps, lfo, dn, pos
        # read the lines (before this block's write)
        out = np.zeros((6, 16))
        for v in range(6):
            ch = 0 if v < 3 else 1
            t = taps[v]
            i = np.floor(t).astype(int)
            fr = t - i
            i0 = (self.wp + i) & 2047
            i1 = (i0 + 1) & 2047
            out[v] = self.line[ch, i0] + (self.line[ch, i1] - self.line[ch, i0]) * fr
        wet = np.clip(np.stack([out[0:3].sum(0), out[3:6].sum(0)], 1) * (fade / 3.0), -1.0, 1.0 - F)
        # LP one-pole on the wet, a sample late: the feedback path only
        kk = LPK[p[6]]
        lpo = np.empty((16, 2))
        for ch in range(2):
            st = self.lp[ch]
            for n in range(16):
                lpo[n, ch] = st
                st = st + kk * (wet[n, ch] - st)
            self.lp[ch] = st
        gfb = -FB - 0xFD71 * F
        gin = (1.0 - gfb) / 2
        w_in = gin * dry + gfb * lpo
        for n in range(16):
            self.line[:, (self.wp + n) & 2047] = np.clip(w_in[n], -1.0, 1.0 - F)
        self.wp = (self.wp + 16) & 2047
        return np.clip((1.0 - MIX) * dry + MIX * wet, -1.0, 1.0 - F)

    def run(self, x, p):
        y = np.zeros_like(x)
        for b0 in range(0, len(x), 16):
            y[b0:b0 + 16] = self.block(x[b0:b0 + 16], p)
        return y
