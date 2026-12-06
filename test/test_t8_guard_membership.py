"""Sampler membership must preserve the guard's active mask and reservation."""
from dnfw.perc import guard as G
from dnfw.perc import program as P
from dnfw.perc.dsl import Mem, Prog

TYPES = tuple(range(8, 14))
PERC_TYPES = (P.MACHINE_TYPE, *P.MNM_TYPES)


def test_every_native_type_word():
    for typ in range(65536):
        p = Prog("run")
        p.iconst(2, typ)
        G._sample_member(p, TYPES)
        assert p.r[14] == int(typ in TYPES), typ


def test_every_native_percussion_type_word():
    for typ in range(65536):
        p = Prog("run")
        p.iconst(2, typ)
        G._perc_member(p, PERC_TYPES)
        assert p.r[7] == int(typ in PERC_TYPES), typ


def test_noncontiguous_and_empty_future_type_allocations():
    for types in ((), (8,), (8, 10, 13), (13, 8, 13)):
        for typ in range(65536):
            p = Prog("run")
            p.iconst(2, typ)
            G._sample_member(p, types)
            assert p.r[14] == int(typ in types), (types, typ)


def test_whole_guard_mask_reservation_and_strikes():
    import random
    rng = random.Random(8)
    state, rests, trig = 0x310000, 0x320000, 0x330000
    cases = list(range(24)) + [32767, 32768, 65535]
    for n in range(256):
        types = [rng.choice(cases) for _ in range(16)]
        on = [rng.randrange(2) for _ in range(16)]
        cost = [rng.randrange(80000) for _ in range(16)]
        resting = [rng.randrange(3) for _ in range(16)]
        notes, struck, limit = rng.randrange(65536), rng.randrange(65536), rng.randrange(166666, 400001)
        mem = Mem()
        mem.put(trig, notes << 16)
        mem.put(G.STRUCK, struck)
        mem.put(G.LIMIT, limit)
        for v in range(16):
            mem.put(state + 128*v, on[v])
            mem.put(G.COST_SMP + 4*v, cost[v])
            mem.put(rests + 4*v, resting[v])
        p = Prog("run", mem=mem)
        G.perc_limit(p, TYPES, state, 128, 0, trig,
                     lambda p, d, k: p.iconst(d, types[p.r[k] // 2]),
                     perc_types=PERC_TYPES, rests=rests, quiet_blocks=2)
        expected_mask, reserve = 0, 0
        for v, typ in enumerate(types):
            noted = bool(notes & (1 << v))
            if typ in TYPES and (on[v] or noted):
                expected_mask |= 1 << v
                reserve += max(cost[v] + cost[v] // 2, 30000)
            elif typ in PERC_TYPES and (resting[v] < 2 or noted):
                expected_mask |= 1 << v
        assert mem.get(G.ACTIVE) == expected_mask
        assert mem.get(G.RESERVE) == reserve
        assert mem.get(G.LIMIT_PERC) == limit - min(reserve, (limit >> 1) + (limit >> 2))
        assert mem.get(G.STRUCK) == struck & ~notes
        assert mem.get(G.LIMIT) == limit
        assert [mem.get(G.COST_SMP + 4*v) for v in range(16)] == cost
