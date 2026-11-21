"""Run dnfw.mfx2.chorus in run mode on the DSL, against port_chorus (float64) at RATE."""
import sys, math, struct, numpy as np
sys.path.insert(0, '/home/claude/dn2/v065-wt/src'); sys.path.insert(0, '/home/claude/work/mnmfx')
from dnfw.perc.dsl import Prog, Mem, bits, flt, f32
from dnfw.mfx2 import flanger as CH
import flanger_ref, port_flanger, cmp_fx
from dnfw.mnm import rom

def CH_init(mem, STATE, p, rate):
    import math
    mem.put(STATE + 4 * CH.S["c"], bits(-1.0)); mem.put(STATE + 4 * CH.S["x1"], bits(-1.0))
    r = rate / 44100.0
    b = math.floor(-1021 * p[0] / 128) - 3 if r == 1 else (-1021 * p[0] / 128 - 3) * r
    mem.put(STATE + 4 * CH.S["base"], bits(f32(b)))

def run(x, p, rate, blocks):
    SCR, LPK, STATE, LINES, TB = 0x100000, 0x101000, 0x102000, 0x200000, 0x300000
    L = CH.Layout(SCR, rate)
    mem = Mem()
    for k in range(8): mem.put(L.C["P%d" % k], bits(float(p[k]) if k < 7 else 64.0))
    mem.put(L.C["lineL"], LINES); mem.put(L.C["lineR"], LINES + 4 * (CH.N + 8))
    pr = Prog("run", mem=mem)
    for w in ("c",): pass
    CH_init(mem, STATE, p, rate)
    y = np.zeros_like(x)
    for b in range(blocks):
        for n in range(16):
            mem.put(TB + 4 * n, bits(f32(x[b * 16 + n, 0] * CH.LEVEL)))
            mem.put(TB + 4 * (32 + n), bits(f32(x[b * 16 + n, 1] * CH.LEVEL)))
        pr.i[2] = STATE; pr.i[0] = TB
        CH.block(pr, L)
        for n in range(16):
            y[b * 16 + n, 0] = flt(mem.get(TB + 4 * n)) / CH.LEVEL
            y[b * 16 + n, 1] = flt(mem.get(TB + 4 * (32 + n))) / CH.LEVEL
    return y, pr.steps / blocks

if __name__ == '__main__':
    rate = float(sys.argv[1]) if len(sys.argv) > 1 else 44100.0
    blocks = 400
    for p in ([64, 64, 64, 127, 64, 0, 0, 64], [100, 127, 90, 127, 127, 127, 0, 64], [10, 30, 127, 100, 0, 30, 40, 64], [30, 100, 50, 64, 10, 90, 0, 64]):
        x = cmp_fx.sig(blocks)
        y, steps = run(x, p, rate, blocks)
        P = port_flanger.PortFlanger(rate=rate, chip=False); m = P.run(x, p)
        s = slice(150 * 16, None); err = y[s] - m[s]
        print(p, rate, 'DSL vs port SNR %.1f dB' % (10 * np.log10(np.sum(m[s] ** 2) / max(np.sum(err ** 2), 1e-30))), 'steps/block %.0f' % steps)
        if rate == 44100.0:
            e = flanger_ref.Flanger().run(x, p); err = y[s] - e[s]
            print('   DSL vs chip model SNR %.1f dB' % (10 * np.log10(np.sum(e[s] ** 2) / np.sum(err ** 2))))
