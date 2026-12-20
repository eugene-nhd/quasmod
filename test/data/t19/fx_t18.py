"""T18 a70208a0. Only the routing functions changed by T19, for binary negative controls."""

def _effects_mask(p: Prog, L: Layout) -> None:
    """effm: the tracks whose newest voice carries one of our effects; none until the table chunk is in
    (v0.640: the tables come with it, a few seconds after power-on; until then every track is dry and its
    effect's state forgotten, so each starts clean, lines cleared first, once they are there)"""
    A, X = L.A, L.X
    p.iconst(0, 0)
    p.st(X["effm"], 0)
    p.st(X["reverb_seen"], 0)
    p.st(X["t"], 0)
    if L.ready is not None:
        from ..sampler import machines as _SM
        p.ld(0, L.ready)
        p.iconst(1, _SM.TABLE_MAGIC)
        p.if_(0, "EQ", 1, lambda: _effects_scan(p, L), kind="i")
    else:
        _effects_scan(p, L)
    # Disconnection or a different effect returns REVERB to automatic through.
    p.ld(0, X["reverb_amp"])
    p.ld(1, X["reverb_seen"])
    p.iop(0, 0, "AND", 1)
    p.st(X["reverb_amp"], 0)


def _reverb_amp_track(p: Prog, L: Layout) -> None:
    """Remember a routed REVERB FX track's own note. Before such a note it
    passes audio automatically; afterwards stock AMP owns the envelope, even
    when release reaches silence. R8 is the track; preserve R2 (filter type)."""
    X = L.X
    p.iconst(4, 1)
    _sh(p, 4, 4, 8)
    p.ld(0, X["inm"])
    p.ld(1, X["fxm"])
    p.iop(0, 0, "AND", 1)
    p.iop(0, 0, "AND", 4)

    def routed_fx():
        p.ld(0, X["reverb_seen"])
        p.iop(0, 0, "OR", 4)
        p.st(X["reverb_seen"], 0)
        p.ld(0, X["trgm"])
        p.iop(0, 0, "AND", 4)
        p.ld(1, X["reverb_amp"])
        p.iop(0, 0, "OR", 1)
        p.st(X["reverb_amp"], 0)
    p.ifz(0, "NE", routed_fx)


def _effects_scan(p: Prog, L: Layout) -> None:
    A, X = L.A, L.X

    def one():
        p.ld(8, X["t"])
        _at(p, 1, A["NEW"], 8)
        p.ldi(9, 0, 1)
        p.iconst(12, 16)

        def voiced():
            p.iop(10, 9, "+", 9)
            PP.half(p, 2, FILTER_WORD, 10)
            for kind in OURS:
                p.iconst(12, kind)

                def mark():
                    p.ld(8, X["t"])
                    p.iconst(1, 1)
                    _sh(p, 1, 1, 8)
                    p.ld(0, X["effm"])
                    p.iop(0, 0, "OR", 1)
                    p.st(X["effm"], 0)
                    if kind == REVERB:
                        _reverb_amp_track(p, L)
                p.if_(2, "EQ", 12, mark, kind="i")
        p.if_(9, "LT", 12, voiced, kind="i")
        p.ld(8, X["t"])
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)
        p.st(X["t"], 8)
    p.loop(X["k"], 16, one, fast=True)


def _fx_amp(p: Prog, L: Layout) -> None:
    """Keep automatic routed FX open, except a REVERB explicitly triggered
    while routed. Delay and filter-delay keep their established amp behavior."""
    p.iop(10, 9, "+", 9)
    PP.half(p, 2, FILTER_WORD, 10)
    p.iconst(12, REVERB)

    def reverb():
        p.ld(8, L.X["ju"])
        _bit(p, 0, L.X["reverb_amp"], 8)
        p.ipass(4, 0)
        # Injection precedes the track pass: honor this block's note as well
        # as the remembered mode, so the first attack is never overwritten.
        p.iconst(12, 16)
        p.iop(10, 9, "+", 12)
        _bit(p, 0, PP.TRIG_WORD, 10)
        p.iop(0, 0, "OR", 4)
        p.ifz(0, "EQ", lambda: _amp_hold(p, L))
    p.if_(2, "EQ", 12, reverb, lambda: _amp_hold(p, L), kind="i")
