"""The VA's DSP program (run mode) beside the prototype: both play the same notes and knobs.

`Dsp` runs dnfw.va.program on a memory holding what the DSP would (the frame's words, the trig, the buffers).
`prototype` is synth-model's own voice (vasynth.voice.render), with the slot's tolerances, start phases and noise taken
from the program's state: what is left between the two is arithmetic."""
from __future__ import annotations

import math

from ..perc import guard as G
from ..perc import program as PP
from ..perc.dsl import Mem, bits, flt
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
        self.fenv: dict = {}                     # 2026-12-19: the stock FLTR envelope each track's record holds

    def _read(self, a: int) -> int:
        if PP.BUFFERS <= a < PP.BUFFERS + 64:
            return BUF0 + 32 * (a - PP.BUFFERS)
        if a in self.frame:
            return self.frame[a]
        k = a - (P.DN2_FENV + 4 * P.DN2_FENV_V)
        if 0 <= k < 16 * P.DN2_FENV_STRIDE and k % P.DN2_FENV_STRIDE == 0 and k // P.DN2_FENV_STRIDE in self.fenv:
            return bits(-self.fenv[k // P.DN2_FENV_STRIDE].v)
        k = a - P.DN2_FENV                       # its stage word: 3 waiting, 2 rising, 1 decay / sustain, 0 release
        if 0 <= k < 16 * P.DN2_FENV_STRIDE and k % P.DN2_FENV_STRIDE == 0 and k // P.DN2_FENV_STRIDE in self.fenv:
            e = self.fenv[k // P.DN2_FENV_STRIDE]
            return {1: 3 if e.waiting else 2, 2: 1}.get(e.stage, 0)
        for base, name in ((P.DN2_ATTACK, "attack"), (P.DN2_FALL, "fall")):
            if base <= a < base + 512:
                return bits(_tables()[name][(a - base) // 4])
        return self.fill(a) if self.fill else 0

    def half(self, off: int, v: int) -> None:
        a = FRAME + off
        cur = self.frame.get(a & ~3, 0)
        self.frame[a & ~3] = (cur & 0xFFFF) | (v & 0xFFFF) << 16 if a & 2 else (cur & 0xFFFF0000) | v & 0xFFFF

    def block(self, t: int, words: dict[str, int], note: float, trig: bool, off: bool = False,
              vel: int = 0, fl: dict[str, int] | None = None) -> list[float]:
        for c, w in words.items():
            self.half(168 + 2 * VM.SLOTS[c][1] + 146 * t, w)
        for c, v in (fl or FL0).items():
            self.half(168 + 2 * FL_SLOTS[c] + 146 * t, v << 8)
        self.half(148 + 2 * t, VM.TYPE)
        self.half(P.NOTE_OFFSET + 2 * t, int(round(note * 256)))
        self.half(P.VEL_OFFSET + 2 * t, vel << 8)    # 0: none sent (full level)
        self.frame[PP.TRIG_WORD] = 1 << (16 + t) if trig else 0
        self.frame[PP.TRIG_WORD + 4] = 1 << t if off else 0
        self.mem.put(G.TRIG_EFF, self.frame[PP.TRIG_WORD])   # as the front door builds it (no note owed here)
        fk = {**FL0, **(fl or {})} if fl is not None else FL0
        env = self.fenv.setdefault(t, _dn2env())         # the stock code's tick, before ours reads it
        if trig:
            env.gate(True, fk.get("RST", 0) > 0)
        elif off:
            env.gate(False)
        env.advance(P.BDT, fk["ATK"], fk["DEC"], fk["SUS"], fk["REL"], fk.get("DEL", 0))
        p, _ = P.run_voice(self.L, self._read, t, self.mem)
        self.steps = p.steps
        return [flt(self.mem.get(BUF0 + 128 * t + 4 * k)) for k in range(P.BLOCK)]

    def state(self, t: int, name: str, raw: bool = False):
        w = self.mem.get(self.L.slot(t) + 4 * P.SW[name])
        return w if raw else flt(w)


def _tables():
    from vasynth.env import dn2_tables
    return dn2_tables()


def _dn2env():
    from vasynth.env import Dn2Env
    return Dn2Env()


# 2026-12-15: the FLTR page's envelope the ladder follows (ATK DEC SUS REL, 0..127); the tests' usual one
FL0 = {"ATK": 0, "DEC": 40, "SUS": 0, "REL": 40, "DEL": 0, "RST": 0}
FL_SLOTS = {"ATK": P.FL_ATK, "DEC": P.FL_DEC, "SUS": P.FL_SUS, "REL": P.FL_REL, "DEL": P.FL_DEL, "RST": P.FL_RST}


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
    """slot T's own tolerances and start phases, as the program's init draws them"""
    d = Dsp()
    p = P.Prog("run", mem=d.mem)
    p.iconst(9, t)
    p.iconst(0, d.L.slot(t))
    p.seti(1, 0)
    P.init(p)
    return {n: d.state(t, n, raw=n == "seed") for n in ("cv1", "cv2", "m0", "m1", "m2", "m3", "do1", "do2", "p1", "p2",
                                                       "lfo1", "lfo2", "seed")}


def prototype(panel, notes: dict[int, float], blocks: int, t: int = 0, exact: bool = True, off: dict[int, bool] | None = None,
              fl: dict[str, int] | None = None):
    """vasynth.voice.render itself, the DSP port's way. PANEL: block -> {control: prototype value}; NOTES: block -> note;
    OFF: the blocks with a note off (none: a note is held until the next one ends it). EXACT: the prototype's own saw
    curve (the exponential) instead of the program's q + b q (1 - q). Its AMP is left out, and drift's numbers are 0"""
    from vasynth import dsp as VD, osc as VO, voice as VV
    import numpy as np
    tol = tolerances(t)
    unit = [tol["p1"], (2 * tol["cv1"] - 0.08) / 0.17, tol["do1"] / 0.02 + 0.5,
            tol["p2"], (2 * tol["cv2"] - 0.08) / 0.17, tol["do2"] / 0.02 + 0.5,
            *((tol[f"m{k}"] - 1.0) / 0.03 + 0.5 for k in range(4)), tol["lfo1"], tol["lfo2"]]

    class Rng:
        def __init__(self, *_a):
            self.k = iter(unit)

        def random(self):
            return next(self.k)

        def standard_normal(self, n=None):
            return 0.0 if n is None else np.zeros(n)

    class Open:
        stage = 0

        def __init__(self, *_a): pass
        def gate(self, _on): pass
        def advance(self, _dt): return 1.0

    class Lcg(VD.Lcg):
        def __init__(self, _seed):
            self.s = tol["seed"]

    at = sorted(notes)
    ends = sorted(off or ())
    bdt = P.BDT
    ns = []
    for k, b in enumerate(at):
        end = next((e for e in ends if e > b), None)
        nxt = at[k + 1] if k + 1 < len(at) else blocks + 8
        stop = end if end is not None and end < nxt else nxt + 0.5
        ns.append(VV.Note((b - 0.25) * bdt if b else 0.0, (stop - b) * bdt, notes[b], slide=panel(b)["SLI"] > 0))
    ramps = {}
    first = panel(0)
    for c in first:
        pts = [(b * bdt, panel(b)[c]) for b in range(blocks)]
        if any(v != pts[0][1] for _x, v in pts):
            ramps[c] = pts
    keep = (VV.np.random.default_rng, VV.AmpEnv, VD.Lcg, VD.decimate2, VO.Osc._csaw)
    try:
        VV.np.random.default_rng, VV.AmpEnv, VD.Lcg = Rng, Open, Lcg
        VD.decimate2 = lambda x: np.convolve(x, VD.HB_TAPS)[:len(x)][::2]
        if not exact:
            VO.Osc._csaw = lambda o, q: 2.0 * (q + 0.5 * o.c * q * (1.0 - q)) - 1.0
        return VV.render(first, ns, blocks * bdt, ramps=ramps, port=True, filt="zdf",   # Eugene, 2026-12-14: B
                         fltr=dict(fl or FL0))
    finally:
        VV.np.random.default_rng, VV.AmpEnv, VD.Lcg, VD.decimate2, VO.Osc._csaw = keep


def play(panel, notes: dict[int, float], blocks: int, t: int = 0, off=(), vel: dict[int, int] | None = None,
         fl: dict[str, int] | None = None):
    """-> (the program's samples, the most steps a block took)"""
    d, out, most = Dsp(), [], 0
    note = 48.0
    for b in range(blocks):
        note = notes.get(b, note)
        out += d.block(t, words(**panel(b)), note, b in notes, b in off, (vel or {}).get(b, 0), fl)
        most = max(most, d.steps)
    return out, most
