"""Small straight-line loop bodies for the SHARC, packed: a compute (or a multiply beside an add or subtract) and a
memory move in one instruction, run on two voices at once (SIMD: PEx one voice, PEy the other, its words the odd
ones of each pair).

A body is written once as a list of operations on values (`Body`). `search` packs it into instructions and registers
(random restarts, off line: scripts/gen_va_kernels.py, whose result is committed as kernels.json); `check` replays a
packed body on symbols and holds it to the operations it came from, so a wrong packing cannot pass; `run` is the
body's exact arithmetic on one lane, the model the SHARC runner holds the code to.

What an instruction may hold (SHARC+ Types 1a, 2a, 3a, 4a): one compute and one DM move. The compute: any one
operation, or Fm = F0..3 * F4..7 beside Fa = F8..11 + or - F12..15. All its reads are of the registers as they were
before it. A move's immediate offset is -32..31 words.
"""
from __future__ import annotations

import math
import random
import struct
from dataclasses import dataclass, field

from ..perc.dsl import f32, flt, bits, s32

MUL, ALU = ("mul",), ("add", "sub")
SOLO = ("clip", "recips", "imul", "iadd", "float")


@dataclass
class Op:
    k: int                                       # its number, and its value's
    op: str
    a: tuple = ()                                # the values it reads
    ptr: str = ""                                # a load's or store's pointer, and
    off: object = 0                              # its offset in words, or ("post", its M register, the step)
    after: tuple = ()                            # operations that must have gone before


class Body:
    def __init__(self, name: str):
        self.name, self.ops, self.consts = name, [], {}
        self._seen: dict[str, list[int]] = {}

    def _op(self, op, *a, **kw) -> int:
        self.ops.append(Op(len(self.ops), op, tuple(a), **kw))
        return len(self.ops) - 1

    def const(self, name: str) -> int:
        """a value that stays in a register through the loop"""
        if name not in self.consts:
            self.consts[name] = self._op("const")
        return self.consts[name]

    def ld(self, ptr, off=0) -> int:
        return self._move("ld", (), ptr, off)

    def st(self, ptr, off, v) -> int:
        return self._move("st", (v,), ptr, off)

    def _move(self, op, a, ptr, off):
        """moves by one pointer: those before a step of it stay before it, those after stay after; a store keeps its
        place among the moves at its own address"""
        prev = [self.ops[j] for j in self._seen.get(ptr, [])]
        post = isinstance(off, tuple)
        after = [o.k for o in prev if post or isinstance(o.off, tuple) or (o.off == off and "st" in (op, o.op))]
        k = self._op(op, *a, ptr=ptr, off=off, after=tuple(after))
        self._seen.setdefault(ptr, []).append(k)
        return k

    def mul(self, a, b): return self._op("mul", a, b)
    def add(self, a, b): return self._op("add", a, b)
    def sub(self, a, b): return self._op("sub", a, b)
    def clip(self, a, b): return self._op("clip", a, b)
    def recips(self, a): return self._op("recips", a)
    def imul(self, a, b): return self._op("imul", a, b)
    def iadd(self, a, b): return self._op("iadd", a, b)
    def float(self, a): return self._op("float", a)


def recips(b: int) -> int:
    """RECIPS's seed as the emulator has it (digikit sharc_core.floats._approx_recips: the manual's 8 bits; the
    chip's own table is not published, so the unit's last bits may differ; the Newton step after it squares that)"""
    e, m, s = (b >> 23) & 0xFF, b & 0x7FFFFF, b & 0x80000000
    if e == 0xFF and m:
        return 0xFFFFFFFF
    if e == 0:
        return s | 0x7F800000
    if e - 127 > 125:
        return s
    x = 1.0 / (1.0 + m / (1 << 23))              # 0.5 < x <= 1
    if x == 1.0:                                 # (a power of two: held to the interval the manual's exponent names)
        return s | (127 - (e - 127)) << 23
    man = int((x * 2.0 - 1.0) * (1 << 23)) & ~0x7FFF
    return s | (126 - (e - 127)) << 23 | man


def compute(op: str, v: list[int]) -> int:
    if op in ("imul", "iadd"):
        return (s32(v[0]) * s32(v[1]) if op == "imul" else v[0] + v[1]) & 0xFFFFFFFF
    if op == "float":
        return bits(f32(float(s32(v[0]))))
    if op == "recips":
        return recips(v[0])
    x, y = flt(v[0]), flt(v[1])
    if op == "clip":
        if x != x or y != y:
            return 0xFFFFFFFF
        return bits(x if abs(x) < abs(y) else math.copysign(abs(y), x))
    try:
        r = x * y if op == "mul" else x + y if op == "add" else x - y
    except (OverflowError, ValueError):
        r = math.nan
    return 0xFFFFFFFF if r != r else bits(f32(r))


def run(body: Body, n: int, mem, ptrs: dict[str, int], consts: dict[str, int],
        off: dict[str, int] | None = None) -> None:
    """N passes on one lane: PTRS the pointers' byte addresses, an offset or a step in words"""
    name = {k: c for c, k in body.consts.items()}
    val = [0] * len(body.ops)
    p = dict(ptrs)
    for _ in range(n):
        for o in body.ops:
            if o.op == "const":
                val[o.k] = consts[name[o.k]]
            elif o.op in ("ld", "st"):
                a = p[o.ptr] + (0 if isinstance(o.off, tuple) else 4 * (off[o.off] if isinstance(o.off, str) else o.off))
                if o.op == "ld":
                    val[o.k] = mem.get(a)
                else:
                    mem.put(a, val[o.a[0]])
                if isinstance(o.off, tuple):
                    p[o.ptr] += 4 * o.off[-1]
            else:
                val[o.k] = compute(o.op, [val[x] for x in o.a])


# -- packing -----------------------------------------------------------------------------------
def _depths(body: Body, lat: int) -> list[int]:
    """each operation's longest way to the end"""
    d = [0] * len(body.ops)
    for o in reversed(body.ops):
        own = 0 if o.op in ("const", "st") else (lat if o.op != "ld" else 1)
        for a in o.a:
            la = 0 if body.ops[a].op == "const" else (lat if body.ops[a].op != "ld" else 1)
            d[a] = max(d[a], d[o.k] + la)
        for a in o.after:
            d[a] = max(d[a], d[o.k] + 1)
        d[o.k] = max(d[o.k], own)
    return d


def pack(body: Body, rng: random.Random, pins: dict[str, int], regs: list[int], best: int, lat: int = 1, sp: float = 0):
    """one try: -> [(compute ops, move op or None)], {value: register}; None past BEST instructions. SP (2026-12-22,
    va4 optimisation 3): how far an operation reading the last instruction's result (a stall on the chip) moves back"""
    ops = body.ops
    users: dict[int, list[int]] = {}
    for o in ops:
        for a in o.a:
            users.setdefault(a, []).append(o.k)
    side: dict[tuple[int, int], range] = {}       # (op, operand) -> the registers a pairing asks of it
    order: dict[int, tuple] = {}
    for o in ops:
        a = o.a
        if o.op in ("mul", "add") and rng.random() < 0.5:
            a = a[::-1]
        for j, x in enumerate(a):                 # a constant sits where it is pinned: turn the operation to fit
            c = next((n for n, k in body.consts.items() if k == x), None)
            if c and o.op in ("mul", "add"):
                lo = pins[c] % 8 < 4
                if lo != (j == 0):
                    a = a[::-1]
                break
        if o.op == "iadd" and rng.random() < 0.5:
            a = a[::-1]
        order[o.k] = a
        if o.op == "iadd":
            side[o.k, 0] = range(8, 16)          # (an integer add's first operand: see check)
        if o.op in ("mul", "add", "sub"):
            base = 0 if o.op == "mul" else 8
            for j, x in enumerate(a):
                side[o.k, j] = range(base + 4 * j, base + 4 * j + 4)
    reg = {k: pins[c] for c, k in body.consts.items()}
    free = [r for r in regs if r not in pins.values()]
    done: dict[int, int] = {k: -1 for k in body.consts.values()}
    left = {k: len(set(users.get(k, []))) for k in range(len(ops))}
    depth = _depths(body, lat)
    noise = [rng.random() * 3.0 for _ in ops]
    # 2026-12-14 (the solved ladder): a try may also hold to the body's own order, by WEIGHT a place in it, so fewer
    # chains are open at once (the critical path first alone ran out of registers on it)
    weight = rng.choice((0.0, 0.0, 0.05, 0.2, 1.0, 20.0, 20.0))    # 20: in the body's order, loads just ahead
    todo = [o for o in ops if o.op != "const"]
    out = []
    early = rng.choice((2, 4, 6, 9, 14))
    while todo:
        c = len(out)
        if c + max(depth[o.k] for o in todo) // max(lat, 1) >= best + (0 if lat == 1 else 8):
            return None
        ready = [o for o in todo if all(done.get(a, 99999) < c for a in o.a) and all(done.get(a, 99999) < c for a in o.after)]
        prev = set(out[-1][0]) if out and sp else ()
        ready.sort(key=lambda o: -(depth[o.k] + noise[o.k]) + weight * o.k
                   + (sp * (o.op not in ("ld", "st") and any(a in prev for a in o.a)) if sp else 0))
        comp = [o for o in ready if o.op not in ("ld", "st") and (o.op != "iadd" or reg[order[o.k][0]] >= 8)]
        moves = [o for o in ready if o.op in ("ld", "st")]
        pick: list[Op] = []
        for o in comp:
            if not pick:
                pick.append(o)
                continue
            if pick[0].op in SOLO or o.op in SOLO or (pick[0].op == "mul") == (o.op == "mul"):
                continue
            if all(reg[x] in side[q.k, j] for q in (pick[0], o) for j, x in enumerate(order[q.k])):
                pick.append(o)
                break
        # registers: what this instruction reads for the last time is free for what it writes
        reads = {x for o in pick for x in o.a}
        for x in reads:
            if ops[x].op != "const" and all(u in done or any(u == q.k for q in pick) for u in users.get(x, [])):
                if reg[x] not in free:
                    free.append(reg[x])

        def give(o) -> bool:
            want = [side[u, j] for u in users.get(o.k, []) for j, x in enumerate(order[u]) if x == o.k and (u, j) in side]
            if not free:
                return False
            rng.shuffle(free)
            pickr = max(free, key=lambda r: sum(r in w for w in want) - (0 if want else 0.3 * (r < 16)))
            free.remove(pickr)
            reg[o.k] = pickr
            return True
        placed = []
        for o in list(pick):
            if give(o):
                placed.append(o)
            else:
                return None
        mv = None
        st_first = [o for o in moves if o.op == "st"]
        lds = [o for o in moves if o.op == "ld"]
        cand = st_first + lds if len(free) < 3 or rng.random() < 0.25 else lds + st_first
        for o in cand:
            if o.op == "ld":
                if len(free) < 2:
                    continue
                u = users.get(o.k, [])
                soon = u and max(depth[x] for x in u) >= max((depth[q.k] for q in todo if q.op not in ("ld", "st")), default=0) - early
                if weight >= 20.0:
                    soon = o.k <= min((q.k for q in todo if q.op not in ("ld", "st")), default=o.k) + early
                if not soon and (len(free) < 6 or weight > 0):    # (an order-holding try loads only what is soon used)
                    continue
                if give(o):
                    mv = o
                    break
            else:
                mv = o
                break
        if mv is not None and mv.op == "st":
            x = mv.a[0]
            if ops[x].op != "const" and all(u in done or u == mv.k for u in users[x]) and reg[x] not in free \
                    and reg[x] not in [reg[q.k] for q in placed]:
                free.append(reg[x])
        for o in placed + ([mv] if mv else []):
            done[o.k] = c
            todo.remove(o)
        if not placed and mv is None:
            return None                          # stuck: no register for anything
        out.append((tuple(o.k for o in placed), mv.k if mv else None))
        if len(out) >= best:
            return None
    return out, reg, order


def stalls(body: Body, code) -> int:
    """how many instructions read what the one just before them computed (a load does not count)"""
    last: tuple = ()
    n = 0
    for comp, mv in code:
        reads = [x for k in comp for x in body.ops[k].a]
        n += any(x in last for x in reads)
        last = comp
    return n


def search(body: Body, regs, tries: int, seed: int, pin_choices=None, lat: int = 1, cycles: bool = False):
    """CYCLES (2026-12-14): rank by instructions plus the stalls the chip takes (an instruction reading the one before's
    result), the emulator's clock counts only the first"""
    rng = random.Random(seed)
    best, n = None, 10 ** 6
    for _ in range(tries):
        pool = list(regs)
        rng.shuffle(pool)
        pins = {}
        for c in body.consts:
            ok = [r for r in pool if r not in pins.values() and r in (pin_choices or {}).get(c, regs)]
            pins[c] = ok[0]
        if cycles:                                # a try's stall penalty; it stops past the best one's cycles
            sp = rng.choice((0, 2, 5, 10, 1000))
            got = pack(body, rng, pins, list(regs), best[1][0] if best else 10 ** 6, lat, sp)
        else:
            got = pack(body, rng, pins, list(regs), n if best is None else best[0] + 1, lat)
        if got:
            code, reg, order = got
            key = ((len(code) + stalls(body, code), len(code)) if cycles else (len(code), stalls(body, code)))
            if best is None or key < best[1]:
                best = (len(code), key, code, reg, order, pins)
                n = len(code)
    return best


# -- what is committed -------------------------------------------------------------------------
def packed(body: Body, got) -> dict:
    """a search's result as plain data: each instruction [[op, register, operand registers ..] .., move: [op, the register it
    loads or stores]]"""
    _n, key, code, reg, order, pins = got
    return {"length": len(code), "stalls": stalls(body, code), "pins": pins,
            "code": [[[[k, reg[k], [reg[x] for x in order[k]]] for k in comp], None if mv is None else [mv, reg[mv if body.ops[mv].op == "ld" else body.ops[mv].a[0]]]]
                     for comp, mv in code]}


def check(body: Body, pk: dict) -> None:
    """replays PK on symbols: each instruction reads, from the registers as they stand, the very values its operation
    names; every operation runs once; loads and stores keep their order; the forms are the chip's"""
    at = {pk["pins"][c]: k for c, k in body.consts.items()}
    assert len(at) == len(body.consts)
    fixed, done = set(at), set(body.consts.values())
    for comp, mv in pk["code"]:
        writes = {}
        assert len(comp) <= 2
        if len(comp) == 2:
            (m, _d, mr), (s, _e, ar) = sorted(comp, key=lambda q: body.ops[q[0]].op != "mul")
            assert body.ops[m].op == "mul" and body.ops[s].op in ALU
            assert mr[0] // 4 == 0 and mr[1] // 4 == 1 and ar[0] // 4 == 2 and ar[1] // 4 == 3, "a pair's registers"
        for k, d, rs in comp:
            o = body.ops[k]
            got = [at.get(r) for r in rs]
            assert got == list(o.a) or (o.op in ("mul", "add", "imul", "iadd") and got == list(o.a)[::-1]), (k, o, got)
            assert o.op != "iadd" or rs[0] >= 8
            assert set(o.after) <= done and k not in done and d not in fixed and d not in writes
            writes[d] = k
        if mv is not None:
            k, r = mv
            o = body.ops[k]
            assert set(o.after) <= done and k not in done
            assert isinstance(o.off, (tuple, str)) or -32 <= o.off <= 31
            if o.op == "ld":
                assert r not in fixed and r not in writes
                writes[r] = k
            else:
                assert at.get(r) == o.a[0], "a store of another value"
        done |= {k for k, _d, _r in comp} | ({mv[0]} if mv else set())
        at.update(writes)
    assert done == {o.k for o in body.ops}


def text(body: Body, pk: dict, ptr: dict[str, str], off: dict[str, int]) -> list[str]:
    """PK's instructions; PTR the pointers' registers; OFF the named offsets, in words"""
    check(body, pk)
    out = []
    for comp, mv in pk["code"]:
        t = []
        for k, d, r in sorted(comp, key=lambda q: body.ops[q[0]].op != "mul"):
            op = body.ops[k].op
            t.append({"mul": "F{d} = F{a} * F{b}", "add": "F{d} = F{a} + F{b}", "sub": "F{d} = F{a} - F{b}",
                      "clip": "F{d} = CLIP F{a} BY F{b}", "recips": "F{d} = RECIPS F{a}",
                      "imul": "R{d} = R{a} * R{b} (SSI)", "iadd": "R{d} = R{a} + R{b}",
                      "float": "F{d} = FLOAT R{a}"}[op].format(d=d, a=r[0], b=r[1] if len(r) > 1 else None))
        if mv is not None:
            o = body.ops[mv[0]]
            i = ptr[o.ptr]
            if isinstance(o.off, tuple):
                assert isinstance(o.off[1], str), "a step is an M register's"
                where = f"DM({i}, {o.off[1]})"
            else:
                w = off[o.off] if isinstance(o.off, str) else o.off
                assert -32 <= w <= 31, (o.off, w)
                where = f"DM({w}, {i})"
            t.append(f"R{mv[1]} = {where}" if o.op == "ld" else f"{where} = R{mv[1]}")
        out.append(", ".join(t) + ";" if t else "NOP;")
    return out
