"""Fast packet emission must retain every tagged word, address and checksum."""
import random

import pytest
from dnfw.perc.dsl import Mem, Prog
from dnfw.sampler import program as P, machines as S


class RecordingMemory(Mem):
    def __init__(self, initial):
        super().__init__(initial.get)
        self.writes = []
    def put(self, address, value):
        self.writes.append((address, value & 0xffffffff))
        super().put(address, value)


@pytest.mark.parametrize("page", [0, 1])
def test_tagged_packet_checksum_and_write_order(page):
    rng = random.Random(648800 + page)
    patterns = [[0]*63, [0xffff]*63, list(range(63)),
                [S.POS_MAGIC] + [S.POS_NONE]*16 + [0]*46]
    patterns += [[rng.randrange(65536) for _ in range(63)] for _ in range(128)]
    start = S.TDM_TX + 56 + 2048*page
    for payload in patterns:
        initial = {S.LINK_BUF + 4*i: value for i, value in enumerate(payload)}
        initial.update({P.LK["pg"]: start, P.LK["u"]: 0x1234, P.LK["v"]: 0x5678})
        memory = RecordingMemory(initial)
        p = Prog("run", mem=memory)
        P._tx_out(p, P.LK)
        checksum = (S.LINK_SEED + sum(payload)) & 0xffff
        expected = [(start + 64*(i//2) + 4*(i%2), (S.TDM_TAG << 24) + (word << 8))
                    for i, word in enumerate(payload + [checksum])]
        assert memory.writes == [(S.LINK_BUF + 4*63, checksum)] + expected + [(P.LK["u"],64),(P.LK["v"],0)]
        assert all(memory.get(S.LINK_BUF + 4*i) == value for i,value in enumerate(payload))
        assert memory.get(P.LK["pg"]) == start
        assert p.steps < 1900
