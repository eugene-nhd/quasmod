"""dnfw.mfx2.program's track loop in run mode: a CHORUS on track 3 (cleared, started, heard)."""
import sys, numpy as np; sys.path.insert(0, '/home/claude/dn2/v065-wt/src')
from dnfw.perc.dsl import Mem, bits, flt, f32
from dnfw.perc import program as PP, machines as M
from dnfw.mfx2 import program as P, chorus as CH
from dnfw.mnm import rom
def main(kind=P.CHORUS, cells=(64, 64, 64, 127, 64, 0, 0, 64), blocks=8, t=3):
    L = P.Layout(0x2E3B00, 0x2E2500, 0x81400000, 0x81210000); mem = Mem()
    for i, v in enumerate(CH.lpk_table(48000.0, rom.words(0x144AC7, 128))): mem.put(L.lpk + 4 * i, bits(v))
    a = (M.FRAME + 180 + 2 * t); w = mem.get(a & ~3)
    mem.put(a & ~3, (w & 0xFFFF) | (kind << 16) if a & 2 else (w & 0xFFFF0000) | kind)
    rec = PP.RECORDS + 0x234 * t
    for off, v in zip(P.R_CELLS, cells): mem.put(rec + off, bits(v / 128.0))
    rng = np.random.default_rng(1); out = []
    for b in range(blocks):
        x = rng.standard_normal(64) * 0.3 * CH.LEVEL
        for k in range(64): mem.put(P.TRACK_BUF + 256 * t + 4 * k, bits(f32(x[k])))
        p = P.run_frame(L, mem)
        y = [flt(mem.get(P.TRACK_BUF + 256 * t + 4 * k)) for k in range(64)]
        out.append((b, mem.get(L.state + 256 * t), round(float(np.abs(np.array(y) - np.array([f32(v) for v in x])).max()), 3), p.steps))
    return out
if __name__ == '__main__':
    for row in main(): print(row)
