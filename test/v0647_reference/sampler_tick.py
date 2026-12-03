"""Frozen v0.646 interpolator and frame fetch, comparison oracle only."""
from dnfw.sampler.program import Prog, Layout, v, SM, POLY_ROWS, POLY_TAPS

def fetch(p: Prog, d: int, k: int) -> None:
    """Fd = the latched sample's frame Rk (R10 = its base): a float32, or (fmt 1) an
    int16 / 32768, read as the half of its 32-bit word. Clobbers R8, R12, R13, I1."""
    v(p, 8, "fmt")

    def f32():
        p.lsh(12, k, 2)
        p.ipass(13, 10)
        p.iop(12, 13, "+", 12)
        p.seti(1, 12)
        p.ldi(d, 0, 1)

    def i16():
        p.lsh(12, k, 1)
        p.ipass(13, 10)
        p.iop(13, 13, "+", 12)           # the frame's byte address
        p.iconst(12, -4)
        p.iop(12, 13, "AND", 12)
        p.seti(1, 12)
        p.ldi(d, 0, 1)                   # its 32-bit word
        p.iconst(12, 2)
        p.iop(13, 13, "AND", 12)
        p.ifz(13, "EQ", lambda: p.lsh(d, d, 16))    # the low half to the top
        p.iconst(12, 0xFFFF0000 - (1 << 32))
        p.iop(d, d, "AND", 12)           # the half alone, on top: a signed 32-bit value
        p.iconst(12, -31)
        p.float_(d, d, 12)               # / 2^31 = the int16 / 32768 (no ASHIFT: the runner lacks it)

    def i16s():                          # stereo: frame k's word, L its low half, R its high
        p.lsh(12, k, 2)
        p.ipass(13, 10)
        p.iop(12, 13, "+", 12)
        p.seti(1, 12)
        p.ldi(d, 0, 1)
        p.iconst(12, 0xFFFF0000 - (1 << 32))
        p.iop(13, d, "AND", 12)          # R on top
        p.lsh(d, d, 16)                  # L on top
        p.iconst(12, -32)
        p.float_(d, d, 12)               # L / 65536
        p.float_(13, 13, 12)             # R / 65536
        p.fop(d, d, "+", 13)             # (L + R) / 2, exact

    def nonzero():
        p.iconst(12, SM.FMT_I16S)
        p.if_(8, "EQ", 12, i16s, i16, kind="i")
    p.ifz(8, "NE", nonzero if SM.STEREO else i16, f32)


def _tick(p: Prog, L: Layout) -> None:
    C = L.C
    v(p, 2, "frac")
    p.fconst(12, 256.0)
    p.fop(2, 2, "*", 12)
    p.trunc(3, 2)
    p.iconst(12, POLY_ROWS - 1)
    p.iop(3, 3, "MIN", 12)
    p.iconst(12, 0)
    p.iop(3, 3, "MAX", 12)
    p.lsh(5, 3, 4)
    p.lsh(3, 3, 3)
    p.ipass(12, 5)
    p.iop(3, 12, "+", 3)                     # row * 24 bytes
    p.iconst(12, L.T["poly"])
    p.iop(3, 12, "+", 3)
    p.seti(3, 3)
    p.fconst(7, 0.0)
    v(p, 9, "pos")
    v(p, 10, "base")
    p.ld(14, C["b"])
    p.ld(15, C["c"])
    p.ipass(12, 15)
    p.iop(6, 12, "-", 14)                    # the window's length
    v(p, 0, "mode")
    p.iconst(12, 2)

    def fwd():
        for k in range(POLY_TAPS):
            fetch(p, 0, 9)
            p.ldi(1, k, 3)
            p.fop(0, 0, "*", 1)
            p.fop(7, 7, "+", 0)
            if k < POLY_TAPS - 1:
                p.iconst(12, 1)
                p.iop(9, 12, "+", 9)
                p.if_(9, "GE", 15, lambda: p.iop(9, 9, "-", 6), kind="i")

    def rev():
        for k in range(POLY_TAPS):
            fetch(p, 0, 9)
            p.ldi(1, POLY_TAPS - 1 - k, 3)
            p.fop(0, 0, "*", 1)
            p.fop(7, 7, "+", 0)
            if k < POLY_TAPS - 1:
                p.iconst(12, -1)
                p.iop(9, 12, "+", 9)
                p.if_(9, "LT", 14, lambda: (p.ipass(12, 9), p.iop(9, 12, "+", 6)), kind="i")
    def slow():                              # the taps wrap at the window's edge
        v(p, 0, "mode")
        p.iconst(12, 2)
        p.if_(0, "GE", 12, fwd, rev, kind="i")

    # v0.18: where the six taps lie inside the window, s[st .. st + 5] (st = pos forward,
    # pos - 5 backward: both are the row against six frames in order) are read in a row
    p.iconst(11, 0)
    p.if_(0, "LT", 12, lambda: p.iconst(11, -(POLY_TAPS - 1)), kind="i")
    p.iop(11, 11, "+", 9)                    # st
    p.iconst(13, 0)                          # inside: st >= lo and st + 5 < hi
    p.if_(11, "LT", 14, lambda: p.iconst(13, 1), kind="i")
    p.iconst(12, POLY_TAPS - 1)
    p.iop(12, 12, "+", 11)
    p.if_(12, "GE", 15, lambda: p.iconst(13, 1), kind="i")

    def fast():
        v(p, 8, "fmt")

        def f32():
            p.lsh(12, 11, 2)
            p.iop(12, 10, "+", 12)
            p.seti(1, 12)
            for k in range(POLY_TAPS):
                p.ldpost(5, 1)
                p.ldi(6, k, 3)
                p.fop(5, 5, "*", 6)
                p.fop(7, 7, "+", 5)

        def i16():
            p.lsh(12, 11, 1)
            p.iop(12, 10, "+", 12)           # s[st]'s byte address
            p.iconst(13, 2)
            p.iop(13, 12, "AND", 13)         # 2: it is a word's upper half
            p.iconst(14, -4)
            p.iop(12, 12, "AND", 14)
            p.seti(1, 12)
            for r in range(4):
                p.ldpost(r, 1)               # four words: eight frames from the aligned one
            p.iconst(8, -31)
            p.iconst(14, 0xFFFF0000 - (1 << 32))

            def taps(halves):
                for k, (w, upper) in enumerate(halves):
                    if upper:
                        p.iop(5, w, "AND", 14)
                    else:
                        p.lsh(5, w, 16)
                    p.float_(5, 5, 8)        # the frame / 32768
                    p.ldi(6, k, 3)
                    p.fop(5, 5, "*", 6)
                    p.fop(7, 7, "+", 5)
            even = [(0, 0), (0, 1), (1, 0), (1, 1), (2, 0), (2, 1)]
            odd = [(0, 1), (1, 0), (1, 1), (2, 0), (2, 1), (3, 0)]
            p.ifz(13, "EQ", lambda: taps(even), lambda: taps(odd))

        def i16s():                      # stereo: a word a frame, (L + R) / 2 each tap
            p.lsh(12, 11, 2)
            p.iop(12, 10, "+", 12)
            p.seti(1, 12)
            p.iconst(8, -32)
            p.iconst(14, 0xFFFF0000 - (1 << 32))
            for k in range(POLY_TAPS):
                p.ldpost(5, 1)
                p.iop(6, 5, "AND", 14)   # R on top
                p.lsh(5, 5, 16)          # L on top
                p.float_(5, 5, 8)
                p.float_(6, 6, 8)
                p.fop(5, 5, "+", 6)      # (L + R) / 2
                p.ldi(6, k, 3)
                p.fop(5, 5, "*", 6)
                p.fop(7, 7, "+", 5)

        def nonzero():
            p.iconst(12, SM.FMT_I16S)
            p.if_(8, "EQ", 12, i16s, i16, kind="i")
        p.ifz(8, "NE", nonzero if SM.STEREO else i16, f32)
    p.ifz(13, "EQ", fast, slow)
    # the DT2's MAC keeps the sum's whole 16-bit steps, toward -inf: floor(32768 y) / 32768
    p.fconst(12, 32768.0)
    p.fop(7, 7, "*", 12)
    p.trunc(0, 7)
    p.iconst(12, 0)
    p.float_(1, 0, 12)
    p.if_(7, "LT", 1, lambda: (p.iconst(12, -1), p.iop(0, 12, "+", 0)))
    p.iconst(12, -15)
    p.float_(7, 0, 12)

