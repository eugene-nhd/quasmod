"""T20 through T24 reader for historical reassembly only. Never import into firmware."""

def _batch_i16(p: Prog, L: Layout) -> None:
    """Produce one contiguous block's 64 oversampled ticks, or leave it to tick().
    R8 returns 1 only when the whole block was produced. The forward mono
    reader can reuse six samples across phases and reuse the coefficient
    rows across positions. Restrict this to exact binary steps from phase
    zero so all 64 positions are identical to advance(), including the end.
    The retrigger's two passes still have their own voice and fade state.
    Keeps I2 (voice), I4 (output) and I5 (decimator)."""
    C = L.C
    p.iconst(8, 0)
    v(p, 0, "frac")
    v(p, 1, "fmt")
    p.iconst(12, SM.FMT_I16)
    p.iop(1, 1, "-", 12)
    p.iop(0, 0, "OR", 1)
    v(p, 1, "mode")
    p.iconst(12, 2)
    p.if_(1, "LT", 12, lambda: p.iconst(0, 1), kind="i")
    v(p, 1, "on")
    p.ifz(1, "EQ", lambda: p.iconst(0, 1))

    def candidate():
        p.ld(0, C["rate"])
        p.iconst(11, 0)
        for phases in (1, 2, 4, 8):
            p.fconst(12, 1.0 / phases)

            def matches(phases=phases):
                p.iconst(11, 64 // phases)          # source positions
                p.iconst(14, phases)               # ticks per source position
                p.iconst(13, 24 * (256 // phases)) # bytes between coefficient rows
            p.if_(0, "EQ", 12, matches, kind="i")

        def exact_rate():
            v(p, 9, "pos")
            p.ld(10, C["b"])
            p.if_(9, "LT", 10, lambda: p.iconst(11, 0), kind="i")
            p.iop(9, 9, "+", 11)
            p.iconst(12, POLY_TAPS - 1)
            p.iop(12, 12, "+", 9)                  # exclusive end of last six taps
            p.ld(10, C["c"])
            p.if_(12, "GT", 10, lambda: p.iconst(11, 0), kind="i")
            p.ifz(11, "NE", produce)
        p.ifz(11, "NE", exact_rate)

    def produce():
        v(p, 8, "pos")
        vs(p, "pos", 9)                           # exactly 64 advances, frac remains zero
        p.lsh(8, 8, 1)
        v(p, 12, "base")
        p.iop(8, 8, "+", 12)
        p.iconst(10, L.T["poly"])
        p.iconst(12, PHASE_ROWS)
        p.seti(3, 12)
        p.ipass(15, 14)

        def copy_row():
            p.seti(1, 10)
            for k in range(POLY_TAPS):
                p.ldi(0, k, 1)
                p.stpost(3, 0)
            p.iop(10, 10, "+", 13)
        p.loop_r(15, None, copy_row)
        p.iconst(12, PHASE_TICKS)
        p.seti(0, 12)

        def position():
            p.iconst(12, -4)
            p.iop(12, 8, "AND", 12)
            p.seti(1, 12)
            p.iconst(12, 2)
            p.iop(13, 8, "AND", 12)
            p.iop(8, 8, "+", 12)
            p.iconst(10, -65536)
            p.iconst(12, -31)

            def pcm(first):
                for k in range(POLY_TAPS):
                    j = first + k
                    if not k or j % 2 == 0:
                        p.ldpost(6, 1)
                    if j % 2:
                        p.iop(k, 6, "AND", 10)
                    else:
                        p.lsh(k, 6, 16)
                    p.float_(k, k, 12)
            p.ifz(13, "EQ", lambda: pcm(0), lambda: pcm(1))
            p.iconst(12, PHASE_ROWS)
            p.seti(3, 12)
            p.ipass(15, 14)

            def phase():
                p.fconst(7, 0.0)
                for k in range(POLY_TAPS):
                    p.ldpost(6, 3)
                    p.fop(6, k, "*", 6)
                    p.fop(7, 7, "+", 6)
                # Keep all six source registers live for the next phase.
                _floor16(p, 9, 10)
                p.stpost(0, 7)
            p.loop_r(15, None, phase)
        p.loop_r(11, None, position)
        p.iconst(8, 1)
    p.ifz(0, "EQ", candidate)


def render(p: Prog, L: Layout) -> None:
    """ONESHOT, REPITCH and GRID (v0.18): the DT2's reader. Each output sample is two
    96 kHz samples of the six-tap interpolator (`tick`), stepping half the block's rate,
    through the 2:1 decimator; a voice that ends inside the next two blocks fades out
    over this one and ends (`end_fade`)."""
    C = L.C
    buffer(p, L)
    v(p, 0, "on")

    def setup():
        end_fade(p, L, 64)
        window(p, L)
        p.ld(0, C["rate"])
        p.fconst(12, 0.5)
        p.fop(0, 0, "*", 12)
        p.st(C["rate"], 0)                    # frames a 96 kHz sample
    p.ifz(0, "NE", setup)
    p.iconst(12, L.T["gain"])
    p.seti(0, 12)
    p.ldi(1, 0, 0)
    p.ld(0, C["lev"])
    p.fop(0, 0, "*", 1)
    p.st(C["tmp"], 0)                         # LEV with the make-up (C['lev'] stays: a retrigger renders twice)
    dec_at(p, L)
    # v0.649: the decimator's four coefficients into L1 scratch for this block (4 DDR reads, where each
    # sample's decimator read them from DDR, 8 a sample): the same words, so the same output
    p.iconst(12, L.T["decim"])
    p.seti(1, 12)
    for k in range(4):
        p.ldi(0, k, 1)
        p.st(C[f"dc{k}"], 0)

    def ordinary_pair():
        for word in ("x", "y"):
            v(p, 0, "on")

            def play(word=word):
                tick(p, L, word)
                advance(p, L)

            p.ifz(0, "NE", play, lambda word=word: (p.fconst(0, 0.0), p.st(C[word], 0)))

    def sample(batch):
        if batch:
            for word in ("x", "y"):
                p.ldpost(0, 3)
                p.st(C[word], 0)
        else:
            ordinary_pair()
        decimate(p, L, "x", "y", 0)
        p.ld(3, C["tmp"])
        p.fop(0, 0, "*", 3)
        faded(p, L, 0)
        v(p, 5, "fin")

        def fade_in():                       # 0, 1/31, .. 1 over the note's first block
            v(p, 6, "fig")
            p.fop(0, 0, "*", 6)
            p.fconst(12, 1.0 / 31.0)
            p.fop(6, 6, "+", 12)
            p.fconst(12, 1.0)
            p.fop(6, 6, "MIN", 12)
            vs(p, "fig", 6)
        p.ifz(5, "NE", fade_in)
        out(p, L, 0)
    def cached():
        p.iconst(12, PHASE_TICKS)
        p.seti(3, 12)
        p.loop_r(4, 32, lambda: sample(True))
    p.call("batch_i16", lambda: _batch_i16(p, L))
    p.ifz(8, "NE", cached, lambda: p.loop_r(4, 32, lambda: sample(False)))
    p.iconst(0, 0)
    vs(p, "fin", 0)
    v(p, 0, "fade")
    p.ifz(0, "NE", lambda: (p.iconst(0, 0), vs(p, "on", 0)))
