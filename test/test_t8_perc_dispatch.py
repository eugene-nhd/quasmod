"""PERC main-loop machine classification keeps the complete original contract."""
import random
from dnfw.perc import program as P
from dnfw.perc.dsl import Mem, Prog


def legacy(p):
    p.iconst(3, 0)
    for typ in P.MNM_TYPES:
        p.iconst(12, typ)
        p.if_(2, "EQ", 12, lambda: (p.iconst(2, P.MACHINE_TYPE), p.iconst(3, 1)), kind="i")


def test_all_native_type_words_full_register_and_state_contract():
    rng = random.Random(648805)
    for typ in range(65536):
        values = {0x4000 + k*4: rng.getrandbits(32) for k in range(4)}
        a, b = Prog("run", mem=Mem(values.get)), Prog("run", mem=Mem(values.get))
        r = [rng.getrandbits(32) for _ in range(16)]
        i = [rng.getrandbits(32) for _ in range(8)]
        r[2] = typ
        a.r[:], b.r[:], a.i[:], b.i[:] = r, r, i, i
        legacy(a)
        P._render_type(b)
        assert (a.r, a.i, a.mem.w) == (b.r, b.i, b.mem.w), typ
        assert b.r[2] == (P.MACHINE_TYPE if typ in P.MNM_TYPES else typ)
        assert b.r[3] == int(typ in P.MNM_TYPES)
        if typ < min(P.MNM_TYPES):
            # the chain's two steps a Monomachine type, skipped: 13 with T14's eight types, 23 with T17's thirteen
            # (0.648-t17: GND-SIN and GND-NOIS, types 22 and 23; SWAVE-SAW, -PULS, -ENS, types 24 to 26)
            assert a.steps - b.steps == 23
