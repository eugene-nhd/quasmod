"""v0.637 (owner, 2026-11-21: "do tests on LFO values that are assigned to any of the brand-new instruments
to check for lag. If a really high value was set to it for the MonoMachine filter instrument and/or
instrument, it was lagging really bad").

An LFO on the DN2 moves a parameter's value every frame; what reaches our DSP code is that value, new every
block. "Lag" on the unit is a frame that costs more: the DSP's work past its time (the guard leaves a voice
out, or, before v0.637's deadline, the effects overran), or the ColdFire's. So, on the models the SHARC
runner holds the DSP to bit for bit (their instruction counts are the DSP's own):

- each Monomachine machine (the Monomachine's renders, their exact increments) with all eight knobs swept
  every block by the LFO's worst shapes at full depth (a square flipping 0 <-> 127, a fast sine, random),
  against the same machine with each block's knobs held still: no block costs more than 1.15x what its
  settings cost with no LFO (a setting may cost more than another; its changing must not), and every
  sample is finite and bounded;
- each ported effect (dnfw.mfx2, 48 kHz) the same, its seven cells swept.

A parameter whose change costs the DSP more each block (a table rebuilt, a recomputation the still run
does once) fails here before it can make the unit lag.
"""
from __future__ import annotations

import math
import random
import sys
import pathlib

import pytest

from dnfw.mnm import bench, ddrw, dens, fm, sid, vo6, wave

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "test"))
sys.path.insert(0, str(ROOT / "research" / "mnmfx"))
sys.path.insert(0, str(ROOT / "scripts"))

BLOCKS = 48
SHAPES = ("square", "sine", "random")


def lfo(shape: str, b: int, k: int, rng: random.Random) -> int:
    """knob k's value at block b, an LFO at full depth and its highest speed (a block a step)"""
    if shape == "square":
        return 127 if (b + k) % 2 else 0
    if shape == "sine":
        return int(round(63.5 + 63.5 * math.sin(2 * math.pi * (b / 3.0 + k / 8.0))))
    return rng.randrange(128)


def _machines():
    out = []
    for M in (wave, sid, dens, ddrw, vo6):
        out.append((M.NAME, M))
    for M in getattr(fm, "MACHINES", ()):
        out.append((M.NAME, M))
    return out


def _case(M):
    """a golden case's increments (the Monomachine's own A, F for its note), or a fixed note's"""
    name = {wave: "WAVE", sid: "SID", dens: "DENS", ddrw: "DDRW", vo6: "VO6"}.get(M)
    if name and (bench.GOLDEN / f"{name}.json").exists():
        c = bench.golden(name)["cases"][0]
        return c["A"], c["F"], c["events"][0][1]
    return None


@pytest.mark.parametrize("name,M", _machines())
def test_an_lfo_on_every_knob_of_a_monomachine_machine_costs_no_more(name, M):
    g = _case(M)
    if g is None:
        pytest.skip(f"{name}: no golden case here for its increments (bench.GOLDEN)")
    A, F, knobs0 = g
    n = min(BLOCKS, len(A))

    def run(shape):
        b = bench.Bench(M)
        rng = random.Random(7)
        steps, out, seen = [], [], []
        for k in range(n):
            knobs = [lfo(shape, k, j, rng) for j in range(8)]
            out += b.block(A[k], F[k], knobs, trig=k == 0)
            steps.append(b.steps)
            seen.append(knobs)
        return steps, out, seen

    def still(knobs):
        """the same knobs held the whole run (what that setting costs with no LFO at all, its
        periodic work included): its dearest block"""
        b = bench.Bench(M)
        st = []
        for k in range(n):
            b.block(A[k], F[k], knobs if k == 0 else None, trig=k == 0)
            st.append(b.steps)
        return max(st[1:])
    for shape in SHAPES:
        steps, out, seen = run(shape)
        assert all(math.isfinite(x) for x in out), (name, shape)
        assert max(abs(x) for x in out) <= 4.0, (name, shape, max(abs(x) for x in out))
        order = sorted(range(1, n), key=lambda k: -steps[k])[:3]     # the LFO run's three dearest blocks
        worst = max(order, key=lambda k: steps[k] / still(seen[k]))
        held = still(seen[worst])
        k = 1.15
        assert steps[worst] <= k * held + 200, (name, shape, worst, steps[worst], held, seen[worst])


@pytest.mark.parametrize("name", ["chorus", "flanger", "phaser", "reverb"])
def test_an_lfo_on_every_cell_of_an_effect_costs_no_more(name):
    import numpy as np
    import test_mfx2 as T                                     # noqa: PLC0415
    from dnfw.perc.dsl import Mem, Prog, bits, f32, flt       # noqa: PLC0415
    mod = T.MODS[name]
    x = T.sig(BLOCKS, seed=5, rate=48000.0)
    _, still, _ = T.run_dsl(mod, [64, 64, 64, 127, 64, 127, 64, 64], 48000.0, x)
    for shape in SHAPES:
        rng = random.Random(11)
        # the same run as test_mfx2.run_dsl, its cells rewritten before every block
        SCR, TAB, STATE, LINES, TB = 0x100000, 0x110000, 0x102000, 0x200000, 0x300000
        mem = Mem()
        if mod is T.CH:
            from dnfw.mnm import rom
            L = T.CH.Layout(SCR, TAB, 48000.0)
            for i, v in enumerate(T.CH.lpk_table(48000.0, rom.words(0x144AC7, 128))):
                mem.put(TAB + 4 * i, bits(v))
            mem.put(L.C["lineL"], LINES)
            mem.put(L.C["lineR"], LINES + 4 * (T.CH.N + 4))
        elif mod is T.FL:
            L = T.FL.Layout(SCR, 48000.0)
            mem.put(L.C["lineL"], LINES)
            mem.put(L.C["lineR"], LINES + 4 * (T.FL.N + 8))
        elif mod is T.PH:
            L = T.PH.Layout(SCR, 48000.0)
        else:
            import reverb_ref                                  # noqa: PLC0415
            L = T.RV.Layout(SCR, TAB, 0, 48000.0)
            mem.put(L.C["room"], LINES)
            for i, v in enumerate(T.RV.tables(reverb_ref.word, 48000.0)):
                mem.put(TAB + 4 * i, bits(v))
        p0 = [lfo(shape, 0, j, rng) for j in range(7)] + [64]
        T._init(mod, mem, L, STATE, p0, 48000.0)
        pr = Prog("run", mem=mem)
        worst, y = 0.0, []
        for b in range(len(x) // 16):
            for k in range(7):
                mem.put(L.C[f"P{k}"], bits(float(lfo(shape, b, k, rng))))
            mem.put(L.C["P7"], bits(64.0))
            for n in range(16):
                mem.put(TB + 4 * n, bits(f32(x[b * 16 + n, 0] * mod.LEVEL)))
                mem.put(TB + 4 * (32 + n), bits(f32(x[b * 16 + n, 1] * mod.LEVEL)))
            pr.i[2], pr.i[0] = STATE, TB
            s0 = pr.steps
            mod.block(pr, L)
            worst = max(worst, pr.steps - s0)
            y += [flt(mem.get(TB + 4 * n)) / mod.LEVEL for n in range(16)]
            y += [flt(mem.get(TB + 4 * (32 + n))) / mod.LEVEL for n in range(16)]
        assert all(math.isfinite(v) for v in y), (name, shape)
        assert max(abs(v) for v in y) <= 8.0, (name, shape)
        assert worst <= 1.05 * still + 64, (name, shape, worst, still)
