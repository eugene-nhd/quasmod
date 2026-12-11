"""0.648-t17: the machine-type checks, T16's code for every type T16 had, the new types out of line.

GND-SIN and GND-NOIS are machine types 22 and 23, above the FX machine's 21 (v0.645). PERC's membership
checks skip a slot's type by the Monomachine range first (lowest .. highest), then compare it type by type.
With the range raised to 23, the FX machine's slots fell inside it and ran every comparison: T17's first
build cost about 480 instructions a frame more on a project with six FX tracks and no GND voice at all
(profiled against T16, 2026-12-10), and moved the voices' guard's choices in an overload project.

Here each check keeps T16's range and chain, instruction for instruction. A type above T16's highest takes
the branch T16 already took there (to the check's end), now to a block placed after the program's
subroutines: it compares the types above the FX machine's and jumps back. Every type up to 20 runs T16's
instructions; the FX machine's 21 (and an unknown type above it) three more; 22 and 23 their own chain.

0.648-t17 (SWAVE, types 24 to 26): voice()'s own chain (the slot's machine index, every type compared, no range
first) had taken the new types in line, 3 instructions each for every PERC voice's block (15 with GND's and
SWAVE's five; found comparing the SHARC runner's traces of a SID block, T16 against T17). scan() keeps T16's
chain there too: its last comparison, T16's highest type (20), branches LT past its hit as T16's NE did, and GT
to a block after the subroutines. Every type below 20 runs T16's instructions; 20 one more (the GT test not
taken); the FX machine's and the new ones the block."""
from __future__ import annotations

from .dsl import s32
from ..mfx.fxmachine import FX_TYPE      # 21, the FX machine: T16's types are below it, T17's new ones above it
_KEY = "_t17_cold"               # the blocks waiting to be placed (on the Prog)


def split(types) -> tuple[tuple[int, ...], tuple[int, ...]]:
    types = tuple(types)
    assert FX_TYPE not in types, "the FX machine's type is never a PERC type"
    return tuple(t for t in types if t < FX_TYPE), tuple(t for t in types if t > FX_TYPE)


def _scan(p, reg: int, types, hit) -> None:
    for t in types:
        p.iconst(12, t)
        p.if_(reg, "EQ", 12, lambda t=t: hit(t), kind="i")


def range_chain(p, reg: int, types, hit) -> None:
    """if lowest <= Rreg <= highest: hit(t) for the type t Rreg equals (T16's shape: the lower bound, the
    upper bound, then each type). The types above FX_TYPE out of line (above). Clobbers R12."""
    lo, hi = split(types)
    if not lo:
        lo, hi = hi, ()
    p.iconst(12, min(lo))

    def above_min():
        p.iconst(12, max(lo))
        if not hi:
            p.if_(reg, "LE", 12, lambda: _scan(p, reg, lo, hit), kind="i")
            return
        p.e(f"COMP(R{reg}, R12);")
        if p.run:
            if s32(p.r[reg]) <= max(lo):
                _scan(p, reg, lo, hit)
            else:
                _upper(p, reg, hi, hit, None)
            return
        back, cold = p.label("else"), p.label("cold")
        p.jump("GT", cold)
        _scan(p, reg, lo, hit)
        p.place(back)
        p.__dict__.setdefault(_KEY, []).append((cold, lambda: _upper(p, reg, hi, hit, back), back))
    p.if_(reg, "GE", 12, above_min, kind="i")


def scan(p, reg: int, types, hit) -> None:
    """hit(t) for the type t Rreg equals, every type compared in TYPES' order (T16's shape: one comparison a
    type, no range first). The types above FX_TYPE out of line: T16's last comparison (its highest type, last in
    the order) splits LT (past its hit: T16's NE branch, taken as T16's) and GT (the block: _upper, then back).
    Clobbers R12 (T16's last type in it for every type up to it)."""
    lo, hi = split(types)
    if not hi:
        _scan(p, reg, lo, hit)
        return
    assert lo and lo[-1] == max(lo), "T16's highest type is its chain's last comparison"
    _scan(p, reg, lo[:-1], hit)
    t = lo[-1]
    p.iconst(12, t)
    p.e(f"COMP(R{reg}, R12);")
    if p.run:
        v = s32(p.r[reg])
        if v == t:
            hit(t)
        elif v > t:
            _upper(p, reg, hi, hit, None)
        return
    nxt, cold = p.label("else"), p.label("cold")
    p.jump("LT", nxt)
    p.jump("GT", cold)
    hit(t)
    p.place(nxt)
    p.__dict__.setdefault(_KEY, []).append((cold, lambda: _upper(p, reg, hi, hit, nxt), nxt))


def _upper(p, reg: int, hi, hit, back) -> None:
    """the types above FX_TYPE: below the lowest or above the highest, back; else the chain"""
    p.iconst(12, min(hi))
    p.e(f"COMP(R{reg}, R12);")
    if p.run:
        if s32(p.r[reg]) < min(hi):
            return
    else:
        p.jump("LT", back)
    p.iconst(12, max(hi))
    p.e(f"COMP(R{reg}, R12);")
    if p.run:
        if s32(p.r[reg]) > max(hi):
            return
    else:
        p.jump("GT", back)
    _scan(p, reg, hi, hit)


def emit(p) -> None:
    """place every waiting block (after the program's subroutines), each ending JUMP back"""
    blocks = p.__dict__.get(_KEY, [])
    while blocks:
        cold, body, back = blocks.pop(0)
        p.place(cold)
        body()
        p.jump("", back)
