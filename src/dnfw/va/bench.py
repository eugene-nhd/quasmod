"""The VA's DSP program (run mode) beside the prototype: both play the same notes and knobs.

`Dsp` runs dnfw.va.program on a memory holding what the DSP would (the frame's words, the trig, the buffers).
`prototype` is synth-model's own oscillator, ladder and envelope (vasynth.osc, .ladder, .env, .dsp) wired as
vasynth.voice wires them, cut to what the sound test has, with the slot's tolerances and start phase taken from
the program's state: what is left between the two is arithmetic."""
from __future__ import annotations

import math

from ..perc import program as PP
from ..perc.dsl import Mem, flt
from . import machines as VM
from . import program as P

BUF0 = 0x00300000
FRAME = PP.M.FRAME


def layout() -> P.Layout:
    return P.layout()


class Dsp:
    def __init__(self, fill=None):
        self.L = layout()
        self.frame: dict[int, int] = {}
        self.fill = fill
        self.mem = Mem(self._read)
        self.steps = 0

    def _read(self, a: int) -> int:
        if PP.BUFFERS <= a < PP.BUFFERS + 64:
            return BUF0 + 32 * (a - PP.BUFFERS)
        if a in self.frame:
            return self.frame[a]
        return self.fill(a) if self.fill else 0

    def half(self, off: int, v: int) -> None:
        a = FRAME + off
        cur = self.frame.get(a & ~3, 0)
        self.frame[a & ~3] = (cur & 0xFFFF) | (v & 0xFFFF) << 16 if a & 2 else (cur & 0xFFFF0000) | v & 0xFFFF

    def block(self, t: int, words: dict[str, int], note: float, trig: bool) -> list[float]:
        for c, w in words.items():
            self.half(168 + 2 * VM.SLOTS[c][1] + 146 * t, w)
        self.half(148 + 2 * t, VM.TYPE)
        self.half(P.NOTE_OFFSET + 2 * t, int(round(note * 256)))
        self.frame[PP.TRIG_WORD] = 1 << (16 + t) if trig else 0
        p, _ = P.run_voice(self.L, self._read, t, self.mem)
        self.steps = p.steps
        return [flt(self.mem.get(BUF0 + 128 * t + 4 * k)) for k in range(P.BLOCK)]

    def state(self, t: int, name: str, raw: bool = False):
        w = self.mem.get(self.L.slot(t) + 4 * P.W[name])
        return w if raw else flt(w)


def words(**kw) -> dict[str, int]:
    """the default panel with KW (prototype units; a list by its option's name)"""
    out = dict(VM.default_words())
    for c, v in kw.items():
        if isinstance(v, float):                 # between two steps of a knob, as an LFO puts it
            out[c] = int(round((v + (64 if c in VM.BIPOLAR else 0)) * 256))
        else:
            out[c] = VM.word_of(c, VM.CHOICES[c].index(v) if isinstance(v, str) else v)
    return out


def tolerances(t: int = 0) -> dict[str, float]:
    """slot T's own tolerances and start phase, as the program's init draws them"""
    d = Dsp()
    p = P.Prog("run", mem=d.mem)
    p.iconst(0, d.L.scratch)
    p.seti(3, 0)
    p.mem.put(d.L.t, t)
    P.init(p)
    return {n: flt(p.mem.get(d.L.scratch + 4 * P.W[n])) for n in ("b", "m0", "m1", "m2", "m3", "doff", "p")} | {
        "seed": p.mem.get(d.L.scratch + 4 * P.W["seed"])}


def prototype(panel, notes: dict[int, float], blocks: int, t: int = 0, exact: bool = True):
    """PANEL: block -> {control: prototype value}; NOTES: block -> note. EXACT: the prototype's own saw curve
    (the exponential) instead of the program's q + b q (1 - q)."""
    from vasynth import dsp as VD, env as VE, ladder as VL, osc as VO, voice as VV
    import numpy as np
    tol = tolerances(t)
    rng = np.random.default_rng(0)
    o, lad, env = VO.Osc(rng), VL.Ladder(rng, VD.tanh), VE.LadderEnv()
    o.p = o.fp = tol["p"]
    o.duty_off = tol["doff"]
    if exact:
        o.c = 2.0 * tol["b"]
        o.ec = 1.0 / (1.0 - math.exp(-o.c))
    else:
        o._csaw = lambda q: 2.0 * (q + tol["b"] * q * (1.0 - q)) - 1.0
    lad.m0, lad.m1, lad.m2, lad.m3 = (tol[f"m{k}"] for k in range(4))
    lcg = VD.Lcg(0)
    lcg.s = tol["seed"]
    note, dt, gp = 48.0, 0.0, None
    hx = hy = dx = dy = 0.0
    out = np.zeros(blocks * P.NB)
    for b in range(blocks):
        v = panel(b)
        if b in notes:
            note = notes[b]
            env.trigger()
        f = VV.mtof((note if v["TRK1"] else 48.0) + v["TUN1"] + v["FIN1"] / 64.0) + 8.0 * (v["DET1"] / 127.0) ** 2
        nd = min(f / P.FS, 0.45)
        dt = dt or nd
        dd = (nd - dt) / P.NB
        o.set_shape(v["WAV1"], v["PW1"] / 64.0, f)
        e = env.advance(P.BDT, VV.ktime(v["ATK"], 0.0005, 10.0), VV.ktime(v["DEC"], 0.002, 10.0), v["SHP"])
        fc = min(22000.0, max(8.0, 2.0 ** (math.log2(20.0) + v["FRQ"] / 127.0 * math.log2(1000.0)
                                           + v["FTRK"] / 32.0 * (note - 48.0) / 12.0 + v["DEP"] / 8.0 * e)))
        g, k = VL.coeffs(fc, v["RES"] / 127.0, P.FS)
        gp = g if gp is None else gp
        dg = (g - gp) / P.NB
        white = lcg.block(P.NB)
        for i in range(P.NB):
            dt += dd
            gp += dg
            s = o.step(dt, 0, None, 1.0)
            hy = s - hx + P.HP_R * hy
            hx = s
            y = lad.step(hy * v["LEV1"] * 0.005, gp, k, white[i] * 3e-4)
            dy = y - dx + P.DC_R * dy
            dx = y
            out[b * P.NB + i] = dy
        dt, gp = nd, g
    h = np.convolve(out, VD.HB_TAPS)[:len(out)]
    return h[::2]


def play(panel, notes: dict[int, float], blocks: int, t: int = 0):
    """-> (the program's samples, the most steps a block took)"""
    d, out, most = Dsp(), [], 0
    note = 48.0
    for b in range(blocks):
        note = notes.get(b, note)
        out += d.block(t, words(**panel(b)), note, b in notes)
        most = max(most, d.steps)
    return out, most
