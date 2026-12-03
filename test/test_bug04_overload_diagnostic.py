"""BUG-04. Exercise output completion and diagnostic packet transport. OLED coverage is in the meter gate."""
import pytest

from dnfw.perc import guard as G
from dnfw.perc.dsl import Mem, Prog
from dnfw.sampler import machines as SM, program as P


@pytest.mark.parametrize("start", [0, 23000, 0xFFFF0000], ids=lambda s: f"BUG-04-clock-{s:x}")
@pytest.mark.parametrize("duration", [0, 650000, G.FRAME_CYCLES, G.FRAME_CYCLES + 1, 0x80000000])
def test_completed_output_clock(start, duration):
    mem = Mem()
    p = Prog("run", mem=mem)
    mem.put(G.OUTPUT_START, start)
    mem.put(G.OUTPUT_END, (start + duration) & 0xFFFFFFFF)
    mem.put(G.SKIPMASK, 0x0800)
    for _ in range(2):
        G.count_completed_output(p)
        assert mem.get(G.LATE_BLOCKS) == int(duration > G.FRAME_CYCLES)
        assert mem.get(G.SKIPMASK) == 0x0800


def test_deadline_packets():
    L = P.Layout(0x1000, 0x2000, 0x3000, 0)
    m = Mem()
    m.put(G.LATE_BLOCKS, 0x12345678)
    for pg in (0, 1):
        m.put(SM.TDM_PAGE, pg)
        P.tdm_tx(Prog("run", mem=m), L)
        at = SM.TDM_TX + 2048 * pg + 56
        half = [(m.get(at + i//2*64 + i%2*4) >> 8) & 65535 for i in range(64)]
        assert half[0] == SM.POS_MAGIC and half[23:25] == [0x5678, 0x1234]
        assert half[-1] == (SM.LINK_SEED + sum(half[:-1])) & 65535
        assert m.get(G.LATE_BLOCKS) == 0x12345678
