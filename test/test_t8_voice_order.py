"""Age sorting keeps voice priority while avoiding redundant ranks."""
import random

from dnfw.perc.dsl import Mem, Prog
from dnfw.perc import program as P


def run(keys):
    memory = Mem({0x2000 + 4*i: k for i, k in enumerate(keys)}.get)
    p = Prog("run", mem=memory)
    P._order_keys(p, 0x2000, 0x3000)
    actual = [memory.get(0x3000 + 4*i) for i in range(16)]
    assert actual == sorted(range(16), key=keys.__getitem__)
    assert p.r[9] == 16
    assert set(memory.w) == {0x3000 + 4*i for i in range(16)}
    return p.steps


def test_all_note_priorities_and_slot_ties_keep_the_original_order():
    # The actual key is (age << 4) | slot, so equal ages still have a stable,
    # unique order. Check every 16-slot trigger mask and boundary ages.
    for mask in range(1 << 16):
        keys = [(0 if mask & (1 << i) else P.MNM_NONE) | i for i in range(16)]
        run(keys)
    rng = random.Random(6488)
    for _ in range(256):
        run([(rng.choice((0, 1, 63, P.MNM_AGE_TOP, P.MNM_NONE >> 4)) << 4) | i
             for i in range(16)])


def test_already_sorted_slots_avoid_the_rank_scan():
    forward = [(3 << 4) | i for i in range(16)]
    backward = [((15-i) << 4) | i for i in range(16)]
    assert run(forward) < run(backward) / 4
