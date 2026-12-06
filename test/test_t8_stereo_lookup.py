"""Empty stereo lookup skips work while retaining the original complete contract."""
import random
from dnfw.perc.dsl import Mem, Prog
from dnfw.sampler import program as P, live as SL, stereo as ST


def legacy_lookup(p, L):
    # Exact T6 lookup, kept as the independent before/after contract oracle.
    p.iconst(0, -1)
    p.st(ST.STSL, 0)
    p.ld(9, L.C["t"])
    for sl in range(ST.SLOTS):
        def mine(sl=sl):
            p.ld(1, ST.VOICE + 4*sl)
            p.if_(1, "EQ", 9, lambda: (p.iconst(0, sl), p.st(ST.STSL, 0)), kind="i")
        p.ld(0, ST.laddr(sl, 0))
        p.ifz(0, "NE", mine)


def test_every_occupancy_and_voice_with_randomized_registers_and_owners():
    rng = random.Random(6488)
    layout = SL.layout()
    for mask in range(16):
        for _ in range(32):
            owners = [rng.randrange(16) for _ in range(4)]
            for voice in range(16):
                initial = {ST.ANY: mask.bit_count(), layout.C["t"]: voice,
                           ST.STSL: rng.randrange(4)}
                for slot in range(4):
                    initial[ST.VOICE + 4*slot] = owners[slot]
                    initial[ST.laddr(slot, 0)] = (0x250000 + 0x100*slot) if mask & (1 << slot) else 0
                r = [rng.getrandbits(32) for _ in range(16)]
                i = [rng.getrandbits(32) for _ in range(8)]
                before, after = Prog("run", mem=Mem(initial.get)), Prog("run", mem=Mem(initial.get))
                before.r[:], after.r[:], before.i[:], after.i[:] = r, r, i, i
                legacy_lookup(before, layout)
                P._slot_of_t(after, layout)
                assert after.mem.w == before.mem.w
                assert after.r == before.r
                assert after.i == before.i
                candidates = [slot for slot in range(4) if mask & (1 << slot) and owners[slot] == voice]
                assert after.mem.get(ST.STSL) == (candidates[-1] if candidates else 0xffffffff)
                if not mask:
                    assert after.steps < before.steps / 2
