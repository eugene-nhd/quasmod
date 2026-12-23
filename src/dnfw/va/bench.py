"""The VA's DSP program (run mode) beside the prototype: both play the same notes and knobs.

`Dsp` runs dnfw.va.program on a memory holding what the DSP would (the frame's words, the trig, the buffers).
`prototype` is the prototype's own voice (VA4, 2026-12-20: dnfw.va4.proto.voice.render, the fork of synth-model's
vasynth with VA4's envelopes, routes, vibrato and filter 2), with the slot's tolerances, start phases and noise taken
from the program's state: what is left between the two is arithmetic.

VA4's frame: its 16 values in the low bytes of their carriers (X: dnfw.va4.layout names, as stored), filter 2's records
(F2: TYPE FREQ RESO DEP TRK), the FLTR page's ATK DEC SUS REL (ENVF), and the 8 borrowed words as the ColdFire leaves
them (NEUTRAL; BORROWED to put others there). 2026-12-21: the AMP page's ATK DEC SUS REL (AMP: the A4's values) as the
hook leaves them, in the low bytes of stock's AMP words under an open stock amp (layout.AMP_CARRY, AMP_OPEN, AMP_FIXED)."""
from __future__ import annotations

import math

from ..perc import guard as G
from ..perc import program as PP
from ..perc.dsl import Mem, bits, flt
from . import machines as VM
from . import program as P
from ..va4 import layout as X4
from ..va4.proto import voice as PV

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
        self.borrowed = dict(X4.NEUTRAL)          # what the ColdFire leaves in the 8 borrowed frame words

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

    def get_half(self, off: int) -> int:
        a = FRAME + off
        w = self.frame.get(a & ~3, 0)
        return (w >> 16 if a & 2 else w) & 0xFFFF

    def block(self, t: int, words: dict[str, int], note: float, trig: bool, off: bool = False,
              vel: int = 0, fl: dict[str, int] | None = None, x: dict[str, int] | None = None,
              f2: dict[str, int] | None = None, amp: dict[str, int] | None = None,
              fork: dict | None = None) -> list[float]:
        xs = {**PV.X0, **(x or {})}
        low = {X4.CARRIER_OF[n]: v & 0xFF for n, v in xs.items()}
        for c, w in words.items():
            if c in low:                         # a carrier: VA4's value in its low byte (the ColdFire's hook)
                w = (w & 0xFF00) | low[c]
            self.half(168 + 2 * VM.SLOTS[c][1] + 146 * t, w)
        for c, v in {**FL0, **(fl or {})}.items():
            self.half(168 + 2 * FL_SLOTS[c] + 146 * t, v << 8)
        for c, v in {**PV.F20, **(f2 or {})}.items():
            self.half(168 + 2 * X4.F2_SLOTS[c] + 146 * t, v << 8)
        for s, w in self.borrowed.items():
            self.half(168 + 2 * s + 146 * t, w)
        for c, v in {**PV.AMP0, **(amp or {})}.items():
            s = X4.AMP_CARRY[c]
            self.half(168 + 2 * s + 146 * t, X4.AMP_OPEN[s] << 8 | min(int(round(2 * v)), 254))   # half steps
        for s, w in X4.AMP_FIXED.items():
            self.half(168 + 2 * s + 146 * t, w)
        bs = X4.fork_pack(fork_fields(fork)) if fork and fork.get("M") else (0,) * 7   # t44: as frame.c packs them
        for (s, sh), v in zip(X4.FORK_BYTES, bs):
            o = 168 + 2 * s + 146 * t
            self.half(o, (self.get_half(o) & ~(0xFF << sh)) | v << sh)
        self.half(148 + 2 * t, VM.TYPE)
        self.half(P.NOTE_OFFSET + 2 * t, int(round(note * 256)))
        self.half(P.VEL_OFFSET + 2 * t, vel << 8)    # 0: none sent (full level)
        self.frame[PP.TRIG_WORD] = 1 << (16 + t) if trig else 0
        self.frame[PP.TRIG_WORD + 4] = 1 << t if off else 0
        self.mem.put(G.TRIG_EFF, self.frame[PP.TRIG_WORD])   # as the front door builds it (no note owed here)
        p, _ = P.run_voice(self.L, self._read, t, self.mem)
        self.steps = p.steps
        return [flt(self.mem.get(BUF0 + 128 * t + 4 * k)) for k in range(P.BLOCK)]

    def state(self, t: int, name: str, raw: bool = False):
        w = self.mem.get(self.L.slot(t) + 4 * P.SW[name])
        return w if raw else flt(w)


# 2026-12-15: the FLTR page's envelope the ladder follows (ATK DEC SUS REL, 0..127); the tests' usual one. VA4: ENVF's
FL0 = {"ATK": 0, "DEC": 40, "SUS": 0, "REL": 40}
FL_SLOTS = {"ATK": P.FL_ATK, "DEC": P.FL_DEC, "SUS": P.FL_SUS, "REL": P.FL_REL}


def words(**kw) -> dict[str, int]:
    """the default panel with KW (prototype units; a list by its option's name)"""
    out = dict(VM.default_words())
    for c, v in kw.items():
        if isinstance(v, float):                 # between two steps of a knob, as an LFO puts it
            out[c] = int(round((v + (64 if c in VM.BIPOLAR else 0)) * 256))
        else:
            out[c] = VM.word_of(c, VM.CHOICES[c].index(v) if isinstance(v, str) else v)
    return out


FORK0 = {"M": 0, "J": 0, "WAV": 1, "SPD": 96, "SPH": 0, "FAD": 64, "MODE": 0, "DA": 64, "DB": 64, "A": None, "B": None}


def fork_fields(f: dict) -> dict[str, int]:
    """t44: a fork as the prototype takes it (proto.fork: FORK_FIELDS' names, A / B its destinations' names) -> the
    frame's fields (IA / IB the routes table's indices)"""
    f = {**FORK0, **f}
    out = {k: v for k, v in f.items() if k in X4.FORK_FIELDS}
    out["IA"] = P.MOD_OF[f["A"]] if f["A"] else X4.FORK_NONE
    out["IB"] = P.MOD_OF[f["B"]] if f["B"] else X4.FORK_NONE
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
              fl: dict[str, int] | None = None, x: dict[str, int] | None = None, f2: dict[str, int] | None = None,
              amp: dict[str, int] | None = None, fork: dict | None = None, late: int = P.NOTE_LATE):
    """vasynth.voice.render itself, the DSP port's way. PANEL: block -> {control: prototype value}; NOTES: block -> note;
    OFF: the blocks with a note off (none: a note is held until the next one ends it). EXACT: the prototype's own saw
    curve (the exponential) instead of the program's q + b q (1 - q). Drift's numbers are 0. AMP (2026-12-21): the A4's
envelope on the AMP page's values (open by default: PV.AMP0). LATE (t58): the blocks the program's sound comes after
the prototype's (a note and its note-off start a block after their trig: the DN2's trigger mute, docs/registry O-22)"""
    from ..va4.proto import dsp as VD, osc as VO, voice as VV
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
    keep = (VV.np.random.default_rng, VD.Lcg, VD.decimate2, VO.Osc._csaw)
    try:
        VV.np.random.default_rng, VD.Lcg = Rng, Lcg
        VD.decimate2 = lambda x: np.convolve(x, VD.HB_TAPS)[:len(x)][::2]
        if not exact:
            VO.Osc._csaw = lambda o, q: 2.0 * (q + 0.5 * o.c * q * (1.0 - q)) - 1.0
        r = VV.render(first, ns, blocks * bdt, ramps=ramps, port=True, filt="zdf",   # Eugene, 2026-12-14: B
                      fltr={**FL0, **(fl or {})}, x=x, f2=f2, amp=amp,
                      fork={**FORK0, **fork} if fork else None)
        n = late * P.BLOCK
        return np.concatenate([np.zeros(n), r[:len(r) - n]]) if n else r
    finally:
        VV.np.random.default_rng, VD.Lcg, VD.decimate2, VO.Osc._csaw = keep


def play(panel, notes: dict[int, float], blocks: int, t: int = 0, off=(), vel: dict[int, int] | None = None,
         fl: dict[str, int] | None = None, x: dict[str, int] | None = None, f2: dict[str, int] | None = None,
         amp: dict[str, int] | None = None, fork: dict | None = None):
    """-> (the program's samples, the most steps a block took)"""
    d, out, most = Dsp(), [], 0
    note = 48.0
    for b in range(blocks):
        note = notes.get(b, note)
        out += d.block(t, words(**panel(b)), note, b in notes, b in off, (vel or {}).get(b, 0), fl, x, f2, amp, fork)
        most = max(most, d.steps)
    return out, most
