"""Original T19 render loop for the T20 historical assembly comparison."""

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

    def sample():
        for word in ("x", "y"):
            v(p, 0, "on")

            def play(word=word):
                tick(p, L, word)
                advance(p, L)

            p.ifz(0, "NE", play, lambda word=word: (p.fconst(0, 0.0), p.st(C[word], 0)))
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
    p.loop_r(4, 32, sample)                  # v0.649: the count in R4 (no part of the sample uses it), not an L2 word
    p.iconst(0, 0)
    vs(p, "fin", 0)
    v(p, 0, "fade")
    p.ifz(0, "NE", lambda: (p.iconst(0, 0), vs(p, "on", 0)))
