import sys, math, numpy as np
sys.path.insert(0, '/home/claude/dn2/v065-wt/src'); sys.path.insert(0, '/home/claude/work/mnmfx')
from dnfw.perc.dsl import Prog, Mem, bits, flt, f32
from dnfw.mfx2 import phaser as CH
import phaser_ref, cmp_fx

def run(x, p, rate, blocks):
    SCR, STATE, TB = 0x100000, 0x102000, 0x300000
    L = CH.Layout(SCR, rate); mem = Mem()
    for k in range(8): mem.put(L.C["P%d" % k], bits(float(p[k])))
    mem.put(STATE + 4 * CH.S["c"], bits(-1.0)); mem.put(STATE + 4 * CH.S["x1"], bits(-1.0))
    pr = Prog("run", mem=mem); y = np.zeros_like(x)
    for b in range(blocks):
        for n in range(16):
            mem.put(TB + 4 * n, bits(f32(x[b * 16 + n, 0] * CH.LEVEL))); mem.put(TB + 4 * (32 + n), bits(f32(x[b * 16 + n, 1] * CH.LEVEL)))
        pr.i[2] = STATE; pr.i[0] = TB
        CH.block(pr, L)
        for n in range(16):
            y[b * 16 + n, 0] = flt(mem.get(TB + 4 * n)) / CH.LEVEL; y[b * 16 + n, 1] = flt(mem.get(TB + 4 * (32 + n))) / CH.LEVEL
    return y, pr.steps / blocks

if __name__ == '__main__':
    rate = float(sys.argv[1]) if len(sys.argv) > 1 else 44100.0
    for p in ([64, 64, 64, 127, 64, 0, 0, 64], [100, 127, 90, 127, 127, 127, 0, 64], [10, 30, 127, 100, 0, 30, 40, 64], [30, 100, 50, 64, 10, 90, 0, 64], [0, 0, 0, 127, 127, 0, 0, 64]):
        x = cmp_fx.sig(300); y, steps = run(x, p, rate, 300)
        e = phaser_ref.Phaser().run(x, p)
        s = slice(100 * 16, None); err = y[s] - e[s]
        print(p, rate, 'rms dsl %.4f chip %.4f' % (np.sqrt(np.mean(y[s]**2)), np.sqrt(np.mean(e[s]**2))), 'SNR vs chip %.1f dB' % (10 * np.log10(np.sum(e[s] ** 2) / max(np.sum(err ** 2), 1e-30))), 'steps %.0f' % steps)
