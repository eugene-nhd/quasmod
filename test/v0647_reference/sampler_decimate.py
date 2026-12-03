"""Unmodified v0.646 decimator, comparison oracle only."""
from dnfw.sampler.program import Prog, Layout

def _decimate(p: Prog, L: Layout, ye: str, yo: str, d: int) -> None:
    """Fd = the DT2's 2:1 decimator's next output from the 96 kHz pair C[ye], C[yo]: half
    the sum of a fourth-order all-pass of the even samples and the odd ones four outputs
    late (its 0xb80000), in its order of operations. The voice's twelve words at I5: the
    even inputs e1..e4, the all-pass's outputs h1..h4, the odd ring r0..r3.
    Clobbers R0-R3, R5-R7, R12, I0."""
    C = L.C
    p.iconst(12, L.T["decim"])
    p.seti(0, 12)                            # c0..c3 at DM(k, I0)
    p.ld(0, C[ye])
    p.ldi(1, 3, 0)
    p.fop(2, 0, "*", 1)                      # xe c3
    for e, k, first in ((0, 2, True), (1, 1, False), (2, 0, False)):
        p.ldi(5, e, 5)                       # e1, e2, e3
        p.ldi(1, k, 0)
        p.fop(5, 5, "*", 1)
        if first:
            p.fop(2, 2, "+", 5)
        else:
            p.fop(2, 5, "+", 2)
    p.ldi(5, 3, 5)                           # + e4
    p.fop(2, 5, "+", 2)
    for h, k in ((4, 0), (5, 1), (6, 2), (7, 3)):
        p.ldi(5, h, 5)                       # - h1 c0 .. - h4 c3
        p.ldi(1, k, 0)
        p.fop(5, 5, "*", 1)
        p.fop(2, 2, "-", 5)
    p.ldi(6, 11, 5)                          # the odd sample four outputs back
    for a, b in ((3, 2), (2, 1), (1, 0), (7, 6), (6, 5), (5, 4), (11, 10), (10, 9), (9, 8)):
        p.ldi(5, b, 5)
        p.sti(a, 5, 5)
    p.sti(0, 5, 0)                           # e1 = xe
    p.sti(4, 5, 2)                           # h1 = the all-pass's output
    p.ld(7, C[yo])
    p.sti(8, 5, 7)                           # r0 = xo
    p.fop(2, 2, "+", 6)
    p.fconst(12, 0.5)
    p.fop(d, 2, "*", 12)

