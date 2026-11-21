import sys, numpy as np
sys.path.insert(0, '/home/claude/dn2/v065-wt/src'); sys.path.insert(0, '/home/claude/work/mnmfx')
from dnfw.perc.dsl import Prog, Mem, bits, flt, f32
from dnfw.mfx2 import reverb as RV
import reverb_ref, cmp_fx

def run(x, p, rate, blocks):
    SCR, TAB, STATE, BUFS, TB = 0x100000, 0x110000, 0x102000, 0x200000, 0x300000
    L = RV.Layout(SCR, TAB, 0, rate); mem = Mem(); mem.put(L.C["room"], BUFS)
    for i, v in enumerate(RV.tables(reverb_ref.word, rate)): mem.put(TAB + 4 * i, bits(v))
    for k in range(8): mem.put(L.C["P%d" % k], bits(float(p[k])))
    for i in range(RV.NL): mem.put(STATE + 4 * RV.S[f"l{i}w"], L.l_wp[i])
    pr = Prog("run", mem=mem); y = np.zeros_like(x)
    for b in range(blocks):
        for n in range(16):
            mem.put(TB + 4 * n, bits(f32(x[b * 16 + n, 0] * RV.LEVEL))); mem.put(TB + 4 * (32 + n), bits(f32(x[b * 16 + n, 1] * RV.LEVEL)))
        pr.i[2] = STATE; pr.i[0] = TB
        RV.block(pr, L)
        for n in range(16):
            y[b * 16 + n, 0] = flt(mem.get(TB + 4 * n)) / RV.LEVEL; y[b * 16 + n, 1] = flt(mem.get(TB + 4 * (32 + n))) / RV.LEVEL
    return y, pr.steps / blocks

if __name__ == '__main__':
    rate = float(sys.argv[1]) if len(sys.argv) > 1 else 44100.0
    blocks = int(sys.argv[2]) if len(sys.argv) > 2 else 500
    for p in ([64, 64, 127, 64, 0, 127, 0, 64], [100, 30, 127, 127, 20, 100, 0, 64], [0, 0, 0, 127, 0, 127, 0, 64], [127, 10, 90, 64, 127, 10, 0, 64]):
        x = cmp_fx.sig(blocks); y, steps = run(x, p, rate, blocks)
        e = reverb_ref.Reverb().run(x, p)
        s = slice(300 * 16, None); err = y[s] - e[s]
        print(p, rate, 'rms dsl %.4f chip %.4f' % (np.sqrt(np.mean(y[s]**2)), np.sqrt(np.mean(e[s]**2))), 'SNR vs chip %.1f dB' % (10 * np.log10(np.sum(e[s] ** 2) / max(np.sum(err ** 2), 1e-30))), 'steps %.0f' % steps)
