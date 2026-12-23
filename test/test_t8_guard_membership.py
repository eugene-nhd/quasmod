"""Sampler membership must preserve the guard's active mask and reservation; the plan (the guard for quasmod)."""
from dnfw.perc import guard as G
from dnfw.perc import program as P
from dnfw.perc.dsl import Mem, Prog

TYPES = tuple(range(8, 14))


def test_every_native_type_word():
    for typ in range(65536):
        p = Prog("run")
        p.iconst(2, typ)
        G._sample_member(p, TYPES)
        assert p.r[14] == int(typ in TYPES), typ


def test_noncontiguous_and_empty_future_type_allocations():
    for types in ((), (8,), (8, 10, 13), (13, 8, 13)):
        for typ in range(65536):
            p = Prog("run")
            p.iconst(2, typ)
            G._sample_member(p, types)
            assert p.r[14] == int(typ in types), (types, typ)


def _plan_model(types, on, cost, va_cost, resting, notes, limit, order, stmask, fademask, faden, quiet, va_steal,
                released=0):
    """the plan in Python (notes/GUARD.md): ACTIVE, RESERVE, PLAN_SMP, PLAN_VA, the shortfall, PLAN_DEMOTE, PLAN_STEAL"""
    K = G.kinds()
    smp, va = K["SMP"], K["VA"]
    mask = smpm = vam = reserve = va_need = nva = 0
    for v, typ in enumerate(types):
        noted = bool(notes & (1 << v))
        if typ in TYPES and (on[v] or noted):
            mask |= 1 << v
            smpm |= 1 << v
            reserve += max(cost[v] + (cost[v] >> smp.margin_shift), smp.floor)
        elif typ == P.VA_TYPE:                                   # every VA slot runs: counted, quiet or not
            if resting[v] < quiet or noted:
                mask |= 1 << v
            vam |= 1 << v
            va_need += max(va_cost[v] + (va_cost[v] >> va.margin_shift), va.floor)
            nva += 1
    va_need += (nva + 1) // 2 * va.pair_extra
    over = reserve + va_need - limit - faden * K["SMP_ST"].stereo_extra
    left, demote, steal = over, 0, 0
    if left > 0 and stmask:
        for t in order:                                        # newest first
            if left > 0 and stmask >> t & 1 and not fademask >> t & 1:
                demote |= 1 << t
                left -= K["SMP_ST"].stereo_extra
    for pool in (released, 0xFFFF):                            # the released notes first, then any
        if left <= 0:
            break
        for t in reversed(order):                              # oldest first
            kept = notes | stmask | steal | (0xFFFF & ~pool)
            if left > 0 and smpm >> t & 1 and not kept >> t & 1:
                steal |= 1 << t
                left -= max(cost[t] + (cost[t] >> smp.margin_shift), smp.floor)
            if va_steal and left > 0 and vam >> t & 1 and not kept >> t & 1:
                steal |= 1 << t
                left -= max(va_cost[t] + (va_cost[t] >> va.margin_shift), va.floor) + va.pair_extra // 2
    return mask, smpm, vam, reserve, va_need, over, demote, steal


def _fixed_plan_cases():
    """cases built to take each shedding path whatever the kinds table's numbers (va4, 2026-12-22: VA4's VA row left
    the seeded cases without a released-first one): a shortfall of 1,000 cycles (both: ST_EXTRA + 1,000) over the
    need the model gives with LIMIT 0"""
    smp, rest = TYPES[0], 0
    assert rest not in TYPES and rest != P.VA_TYPE
    base = dict(on=[1] * 16, cost=[30000] * 16, va_cost=[10000] * 16, resting=[0] * 16,
                order=[1, 0] + list(range(2, 16)), notes=0, struck=0, before=0, offs=0, stmask=0, fademask=0, filt=0)
    rows = [("released_first", dict(types=[smp, smp] + [rest] * 14, before=1 << 1), False, 1000),
            ("va", dict(types=[P.VA_TYPE, P.VA_TYPE] + [rest] * 14), True, 1000),
            ("demote", dict(types=[smp] + [rest] * 15, stmask=1), False, 1000),
            ("both", dict(types=[smp, smp] + [rest] * 14, stmask=1), False, G.ST_EXTRA + 1000)]
    for name, over, va_steal, short in rows:
        c = {**base, **over, "va_steal": va_steal}
        need = _plan_model(c["types"], c["on"], c["cost"], c["va_cost"], c["resting"], c["notes"], 0, c["order"],
                           c["stmask"], c["fademask"], 0, 2, va_steal, c["before"])[5]
        yield name, {**c, "limit": need - short}


def test_plan_costs_width_then_oldest():
    """stereo lane (2026-12-21, the guard for quasmod): plan() word for word its Python model, every voice's expected
    cost from the kinds table; short, the newest stereo notes give up their width first, then the oldest sample notes
    are stolen, released ones first (never one struck this block, nor one holding a slot). 400 seeded random cases,
    then fixed ones that take each path whatever the kinds table's numbers"""
    import random
    from dnfw.sampler import stereo as ST
    rng = random.Random(8)
    state, rests, trig, order_w, va_cw, off_w = 0x310000, 0x320000, 0x330000, 0x340000, 0x350000, 0x360000
    cases = list(range(24)) + [32767, 32768, 65535]
    shed = {"demote": 0, "steal": 0, "both": 0, "va": 0, "released_first": 0}
    fixed = {}

    def random_cases():
        for n in range(400):
            c = dict(types=[rng.choice(cases) for _ in range(16)], on=[rng.randrange(2) for _ in range(16)],
                     cost=[rng.randrange(40000) for _ in range(16)], va_cost=[rng.randrange(20000) for _ in range(16)],
                     resting=[rng.randrange(3) for _ in range(16)], order=rng.sample(range(16), 16))
            c["notes"], c["struck"] = rng.randrange(65536), rng.randrange(65536)
            c["before"], c["offs"] = rng.randrange(65536), rng.randrange(65536) & rng.randrange(65536)
            c["limit"] = rng.randrange(100_000, 500_001)
            c["stmask"] = rng.randrange(65536) & rng.randrange(65536)
            c["fademask"] = c["stmask"] & rng.randrange(65536) & rng.randrange(65536)
            c["filt"], c["va_steal"] = rng.randrange(65536), bool(n & 1)
            yield None, c

    for name, c in [*random_cases(), *_fixed_plan_cases()]:
        types, on, cost, va_cost, resting, order = (c[k] for k in ("types", "on", "cost", "va_cost", "resting", "order"))
        notes, struck, before, offs, limit = (c[k] for k in ("notes", "struck", "before", "offs", "limit"))
        stmask, fademask, va_steal = c["stmask"], c["fademask"], c["va_steal"]
        released = (before & ~notes | offs) & 0xFFFF
        faden = bin(fademask).count("1")
        mem = Mem()
        mem.put(trig, notes << 16)
        mem.put(G.TRIG_EFF, notes << 16)
        mem.put(G.STRUCK, struck)
        mem.put(G.RELEASED, before)
        mem.put(off_w, c["filt"] << 16 | offs)                 # bits 16-31: the filter triggers
        mem.put(G.LIMIT, limit & 0xFFFFFFFF)
        mem.put(G.MARK0, 0x12345678)
        mem.put(ST.STMASK, stmask)
        mem.put(ST.FADEMASK, fademask)
        mem.put(ST.FADEN, faden)
        for v in range(16):
            mem.put(state + 128*v, on[v])
            mem.put(G.COST_SMP + 4*v, cost[v])
            mem.put(va_cw + 4*v, va_cost[v])
            mem.put(rests + 4*v, resting[v])
            mem.put(order_w + 4*v, order[v])
        p = Prog("run", mem=mem)
        G.plan(p, TYPES, state, 128, 0, trig, lambda p, d, k: p.iconst(d, types[p.r[k] // 2]), order_w,
               P.VA_TYPE, va_cw, rests, 2, va_steal=va_steal, off_word=off_w)
        mask, smpm, vam, reserve, va_need, over, demote, steal = _plan_model(
            types, on, cost, va_cost, resting, notes, limit, order, stmask, fademask, faden, 2, va_steal, released)
        s32 = lambda x: x - (1 << 32) if x >> 31 else x                    # noqa: E731
        assert mem.get(G.ACTIVE) == mask
        assert mem.get(G.PLAN_SMP) == smpm
        assert mem.get(G.PLAN_VAM) == vam
        assert mem.get(G.RESERVE) == reserve
        assert mem.get(G.PLAN_VA) == va_need
        assert s32(mem.get(G.PLAN_OVER)) == over
        assert mem.get(G.PLAN_DEMOTE) == demote, name
        assert mem.get(G.PLAN_STEAL) == steal, name
        assert mem.get(G.STRUCK) == struck & ~notes
        assert mem.get(G.RELEASED) == released
        assert mem.get(G.LIMIT) == limit & 0xFFFFFFFF
        assert [mem.get(G.COST_SMP + 4*v) for v in range(16)] == cost
        old_steal = _plan_model(types, on, cost, va_cost, resting, notes, limit, order, stmask, fademask, faden, 2,
                                va_steal)[7]
        took = {"demote": bool(demote), "steal": bool(steal), "both": bool(demote and steal), "va": bool(steal & vam),
                "released_first": steal != old_steal and bool(steal & released)}
        for k, v in took.items():
            shed[k] += v
        if name is not None:
            fixed[name] = took[name]
    assert all(shed.values()), shed                                       # every path taken
    assert fixed == dict.fromkeys(("released_first", "va", "demote", "both"), True), fixed   # each by its own case


def test_kinds_table_rows():
    K = G.kinds()
    assert set(K) == {"SMP", "SMP_ST", "VA"}
    assert K["SMP"].floor == G.FLOOR_SMP and K["SMP_ST"].stereo_extra == G.ST_EXTRA
    from dnfw.va import program as VA
    assert K["VA"].floor == VA.OWN_FLOOR and K["VA"].pair_extra == VA.FLUSH
