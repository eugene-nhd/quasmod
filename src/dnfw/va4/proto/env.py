"""(VA4 fork) Copied from synth-model src/vasynth/env.py at synth-model commit bb016a4 (the va lane's prototype), for VA4's
DSP program (dnfw.va.program with VA4): VA4's additions are made here, never in synth-model. Original docstring follows.

Envelopes, advanced once per block (as the DN2 does).

LadderEnv: the machine's own AD envelope for the ladder, with the A4's six base shapes
(manual 14.3): rise LIN / EXP (quicker and quicker) / FULL (full level for the attack time),
fall LIN / EXP (quick then a tail). Restarts from its current level (no click on retrigger).

AmpEnv: a plain ADSR standing in for the DN2's AMP page, only so renders are listenable.
"""
from __future__ import annotations

import math

# SHP index -> (rise, fall)
SHAPES = {0: ("lin", "lin"), 1: ("lin", "exp"), 2: ("exp", "lin"), 3: ("exp", "exp"),
          4: ("full", "lin"), 5: ("full", "exp")}
_E5 = math.exp(-5.0)


class LadderEnv:
    def __init__(self):
        self.v = 0.0
        self.stage = 0          # 0 idle, 1 attack, 2 decay
        self.a = 0.0
        self.v0 = 0.0

    def trigger(self) -> None:
        self.stage, self.a, self.v0 = 1, 0.0, self.v

    def advance(self, dt: float, atk: float, dec: float, shp: int) -> float:
        rise, fall = SHAPES[shp]
        if self.stage == 1:
            self.a += dt / atk
            if self.a >= 1.0:
                self.stage, self.a = 2, 0.0
                self.v = 1.0
            else:
                a = self.a
                r = 1.0 if rise == "full" else (a * a * a if rise == "exp" else a)
                self.v = self.v0 + (1.0 - self.v0) * r
        elif self.stage == 2:
            self.a += dt / dec
            if self.a >= 1.0:
                self.stage, self.v = 0, 0.0
            else:
                d = self.a
                self.v = 1.0 - d if fall == "lin" else (math.exp(-5.0 * d) - _E5) / (1.0 - _E5)
        return self.v


class AmpEnv:
    def __init__(self, atk: float, dec: float, sus: float, rel: float):
        self.atk, self.dec, self.sus, self.rel = atk, dec, sus, rel
        self.v, self.stage = 0.0, 0

    def gate(self, on: bool) -> None:
        self.stage = 1 if on else 3

    def advance(self, dt: float) -> float:
        if self.stage == 1:
            self.v += dt / self.atk
            if self.v >= 1.0:
                self.v, self.stage = 1.0, 2
        elif self.stage == 2:
            self.v = self.sus + (self.v - self.sus) * math.exp(-dt * 4.0 / self.dec)
        elif self.stage == 3:
            self.v *= math.exp(-dt * 5.0 / self.rel)
        return self.v


# 2026-12-15 (Eugene: "lets try having ladder use fltr envelope"): the ladder follows the DN2's FLTR page envelope
# (ATK DEC SUS REL, 0..127), as the A4's ENVF moves both its filters. Its times are stock's AMP envelope's, measured in the
# emulator 2026-12-14 (kittito/va presets.py): decay and release fall to 1/e in 9 ms at 10 .. 1775 at 90; the attack is
# a line, 0.15 s at 50, 0.33 at 70, 0.62 at 90. The decay keeps that law (by ear); the attack does not (2026-12-18, below).
# Closed forms (the DSP computes the same): log2 of the 1/e time a quadratic in the knob up to 44 (0: 1 ms, 10: 8.6 ms,
# 20: 45 ms, 32: 169 ms, 44: 306 ms), then a line (70: 0.83 s, 90: 1.78 s, 127: 7.3 s); the attack's time
# A^2 (a + b A) seconds (10: 92 ms, 30: 1.0 s, 60: 5.4 s, 90: 15 s, 127: 36 s; 0 instant).
# 2026-12-18: decay and release measured on Eugene's unit (the DN2's filter, DEC 60): the value runs toward -FALL_UNDER
# (below SUS: SUS - FALL_UNDER (1 - SUS)) with its 1/e time, and stops at SUS (0): 1.0 s at 60, closed at 1.35 s. The law's
# shape kept (stock's AMP), moved to 1.0 s at 60 (was 0.57); other values [Guessing]
TAU_Q = (-9.1402, 0.34702, -0.003621)
FALL_UNDER = 0.35
TAU_KNEE, TAU_SLOPE = 44.0, 0.0551
TAU_AT_KNEE = TAU_Q[0] + TAU_Q[1] * TAU_KNEE + TAU_Q[2] * TAU_KNEE * TAU_KNEE
# 2026-12-18: the attack's constants measured on Eugene's unit (the DN2's own filter on the FLTR envelope, ATK 30 60 90
# 110: 1.0 5.5 15 24.5 s, one shape stretched; was stock's AMP attack, 20..30x quicker). 127: 36 s
ATK_A, ATK_B = 8.038e-4, 1.1457e-5


def fltr_log2_tau(v: float) -> float:
    v = min(127.0, max(0.0, v))
    if v <= TAU_KNEE:
        return TAU_Q[0] + (TAU_Q[1] + TAU_Q[2] * v) * v
    return TAU_AT_KNEE + TAU_SLOPE * (v - TAU_KNEE)


def fltr_tau(v: float) -> float:
    return 2.0 ** fltr_log2_tau(v)


def fltr_attack(v: float) -> float:
    v = min(127.0, max(0.0, v))
    return v * v * (ATK_A + ATK_B * v)


class FltrEnv:
    """ADSR on the FLTR page's knobs: a linear attack from where it is, then a fall to SUS and, after the gate, to 0,
    each by its 1/e time. Advanced once a block."""

    def __init__(self):
        self.v, self.stage = 0.0, 0          # 0 idle, 1 attack, 2 decay / sustain, 3 release
        self.d = 0.0                         # 2026-12-19: time since the trig, for DEL

    def gate(self, on: bool, reset: bool = False) -> None:
        if on:
            self.stage, self.d = 1, 0.0
            if reset:                        # the FLTR page's RSET (ON: each trig's attack from 0)
                self.v = 0.0
        elif self.stage:
            self.stage = 3

    def advance(self, dt: float, atk: float, dec: float, sus: float, rel: float, dly: float = 0.0) -> float:
        if self.stage == 1 and self.d < fltr_attack(dly):     # DEL: the attack waits (DEL's law: the attack's [Guessing])
            self.d += dt
        elif self.stage == 1:
            ta = fltr_attack(atk)
            self.v = 1.0 if ta <= dt else min(1.0, self.v + dt / ta)
            if self.v >= 1.0:
                self.stage = 2
        elif self.stage == 2:
            s = sus / 127.0
            t = s - FALL_UNDER * (1.0 - s)
            self.v = max(s, t + (self.v - t) * math.exp(-dt / fltr_tau(dec)))
        elif self.stage == 3:
            self.v = max(0.0, (self.v + FALL_UNDER) * math.exp(-dt / fltr_tau(rel)) - FALL_UNDER)
        return self.v


# 2026-12-19: the DN2's own FLTR envelope, read from its firmware (SHARC sw 0xb80896, one 0x30-byte record a track at
# DM 0x2502a0 + 0x30 t; notes/VA-ON-T18.md). Once a block (32 samples): a trig sets the stage (DEL > 0: wait, else attack)
# and, with RSET, the level to 0; a gate-off starts the release; neither advances that block. Otherwise:
#   wait:    a counter +32 samples a block until DEL's table entry (samples)
#   attack:  level -= ATTACK[ATK] (a line; -1/N, N blocks) until 1
#   decay:   level = c level + (1 - c) SUS, c = -FALL[DEC] (to SUS, and there it stays)
#   release: level = c level, c = -FALL[REL]
# A knob indexes its table by its value 0..127. The tables are the DN2's own (OS 1.11 DM 0x26ad80, 0x26af80, 0x26b180);
# the DSP reads them from the unit's memory. Here they come from a local file extracted from the firmware, never committed
# (data/dn2_fltr_tables.json; kittito/va out/fenvtab.py writes it).
import json as _json
import os as _os
import pathlib as _pathlib

_TABLES = None


def dn2_tables() -> dict:
    global _TABLES
    if _TABLES is None:
        path = _os.environ.get("DN2_FLTR_TABLES") or str(
            _pathlib.Path(__file__).resolve().parents[2] / "data" / "dn2_fltr_tables.json")
        _TABLES = _json.load(open(path))
    return _TABLES


def dn2_index(v: float) -> int:
    return int(min(127, max(0, math.floor(v + 0.5))))


class Dn2Env:
    """The DN2's FLTR envelope (the firmware's law, above). Same calls as FltrEnv: gate() at a note event, advance() once
    a block; stage 1 waiting or attack, 2 decay / sustain, 3 release, 0 idle"""
    BLOCK = 32

    def __init__(self, rise_at_trig: bool = False):
        self.rise_at_trig = rise_at_trig     # ENV2's (ours): its trig's block advances too
        self.v, self.stage = 0.0, 0
        self.waiting = False
        self.cnt = 0
        self.pending = None                  # this block's trig ("on", reset) or gate-off ("off")

    def gate(self, on: bool, reset: bool = False) -> None:
        if on:
            self.pending = ("on", reset)
        elif self.stage:
            self.pending = ("off", False)

    def advance(self, dt: float, atk: float, dec: float, sus: float, rel: float, dly: float = 0.0) -> float:
        tb = dn2_tables()
        if self.pending:
            kind, reset = self.pending
            self.pending = None
            if kind == "on":
                self.stage, self.cnt = 1, 0
                self.waiting = dn2_index(dly) > 0
                if reset:
                    self.v = 0.0
            else:
                self.stage, self.waiting = 3, False
            if not self.rise_at_trig:
                return self.v
        if self.stage == 1 and self.waiting:
            self.cnt += self.BLOCK
            if self.cnt >= tb["delay"][dn2_index(dly)]:
                self.waiting = False
        elif self.stage == 1:
            x = self.v - tb["attack"][dn2_index(atk)]
            if x >= 1.0:
                self.v, self.stage = 1.0, 2
            else:
                self.v = x
        elif self.stage == 2:
            c = -tb["fall"][dn2_index(dec)]
            self.v = c * self.v + (1.0 - c) * (sus / 127.0)
        elif self.stage == 3:
            self.v = -tb["fall"][dn2_index(rel)] * self.v
        return self.v


# ---- VA4 (2026-12-20): the A4's envelope, ENVF and ENV2 (notes/VA4.md 0j, BATCH 1) ---------------------------------------
# One time law for every stage (0j, fitted to the pack demos' attacks; Eugene: decay and release take the attack's law):
# T(v) = A4_T0 v^A4_P seconds, v 0..127; 0 instant; DEC and REL 127 infinite (the A4 sysex reference: "127 = Infinite").
# A linear segment covers the whole range 0..1 in T (a decay from 1 to SUS takes T (1 - SUS)); an exponential one has the
# time constant T / ln 100 (within 1% of its target after T). Attack: linear, or exponential (the mirror: rising quicker and
# quicker, (v + 1/99) x 100^(t/T) - 1/99, 0 to 1 in T), or full (1 at once, held for T). A4 manual 14.3, the 12 shapes:
# 0-1 LIN/LIN, 2-3 LIN/EXP (the "standard"), 4-5 EXP/LIN, 6-7 EXP/EXP, 8-9 FULL/LIN, 10-11 FULL/EXP; an odd shape restarts
# from 0 at a trig, an even one rises from where it is. LEN (gate length; the manual: "related to the number of sequencer
# steps") > 0: the envelope lets go T(LEN) after its trig and ignores the note's own end [Guessing: T's law, not steps].
# The exponential attack's curve and the exponential segments' 1% are [Guessing]; T's law [Likely within ~30%] (0j).
A4_T0, A4_P = 1.1e-4, 2.29
LOG2_100 = math.log2(100.0)
BLOCK_DT = 32 / 48000.0


def p2(x: float) -> float:
    """2^x held to -100..100, as the DSP's exp2"""
    return 2.0 ** max(-100.0, min(100.0, x))


def a4_step(v: float, dt: float = BLOCK_DT) -> float:
    """the part of a stage (a whole 0..1 run) a block is, for the time knob V (0..127): dt / T(V)"""
    v = min(127.0, max(0.01, v))
    return p2(math.log2(dt / A4_T0) - A4_P * math.log2(v))


def a4_time(v: float) -> float:
    return 0.0 if v <= 0 else A4_T0 * min(127.0, v) ** A4_P


class A4Env:
    """the A4's envelope, advanced once a block: stage 0 idle, 1 attack, 2 decay / sustain, 3 release. FLOOR (2026-12-21,
    VA4's AMP: layout.AMP_FLOOR): a falling level under it is 0"""

    def __init__(self, floor: float = 0.0):
        self.v, self.stage, self.a, self.lt = 0.0, 0, 0.0, 0.0
        self.floor = floor

    def trig(self, shp: int) -> None:
        if min(int(shp), 11) & 1:
            self.v = 0.0
        self.stage, self.a, self.lt = 1, 0.0, 0.0

    def release(self) -> None:
        if self.stage in (1, 2):
            self.stage = 3

    def advance(self, atk: float, dec: float, sus: float, rel: float, shp: int, ln: float) -> float:
        shp = min(int(shp), 11)
        if self.stage == 0:
            return self.v
        if ln > 0 and self.stage in (1, 2):
            self.lt += a4_step(ln)
            if self.lt >= 1.0:
                self.stage = 3
        rise = 0 if shp < 4 else 1 if shp < 8 else 2
        fexp = (shp >> 1) & 1
        if self.stage == 1:
            s = a4_step(atk)
            if rise == 2:
                self.v = 1.0
                self.a += s
                if self.a >= 1.0:
                    self.stage = 2
            else:
                v = (self.v + 1.0 / 99.0) * p2(LOG2_100 * s) - 1.0 / 99.0 if rise else self.v + s
                if v >= 1.0:
                    v, self.stage = 1.0, 2
                self.v = v
        elif self.stage == 2:
            d = 0.0 if dec >= 127.0 else a4_step(dec)
            self.v = sus + (self.v - sus) * p2(-LOG2_100 * d) if fexp else max(self.v - d, sus)
        elif self.stage == 3:
            r = 0.0 if rel >= 127.0 else a4_step(rel)
            self.v = self.v * p2(-LOG2_100 * r) if fexp else max(0.0, self.v - r)
        if self.stage in (2, 3) and self.v < self.floor:
            self.v = 0.0
        return self.v
