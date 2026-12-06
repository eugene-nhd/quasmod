def _route_all(p: Prog, L: Layout) -> None:
    """X t's carrier into each of its targets (TGT t), then its lanes zeroed here, before stock's FX sends
    read them: v0.643 (owner, 2026-11-26: "master fx should affect the last track in the routing chain";
    only the last track feeds it): a source sends nothing to the delay, reverb or chorus, and the last track's
    sends take everything that reached it (v0.642 zeroed them after the sends, so each source fed them at its
    own levels). Still marked for zero_program (X zmask), which finds them zero"""
    A, X = L.A, L.X
    p.iconst(0, 0)
    p.st(X["u"], 0)

    def target():
        p.ld(9, X["t"])
        _at(p, 1, A["TGT"], 9)
        p.ldi(4, 0, 1)
        p.ld(8, X["u"])
        p.iconst(12, 0)
        p.iop(5, 12, "-", 8)
        _sh(p, 4, 4, 5)
        p.iconst(12, 1)
        p.iop(4, 4, "AND", 12)

        def out():
            p.ld(8, X["nrt"])
            p.iconst(12, 1)
            p.iop(8, 8, "+", 12)
            p.st(X["nrt"], 8)
            _route_out(p, L)
        p.ifz(4, "NE", out)
        p.ld(8, X["u"])
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)
        p.st(X["u"], 8)
    p.loop(X["j"], 16, target)
    p.ld(8, X["c"])
    _lanes(p, 1, 8)
    p.iconst(0, 0)
    p.loop_r(10, 64, lambda: p.stpost(1, 0), one=12)
    p.ld(8, X["c"])
    p.iconst(1, 1)
    _sh(p, 1, 1, 8)
    p.ld(0, X["zmask"])
    p.iop(0, 0, "OR", 1)
    p.st(X["zmask"], 0, "its carrier: zeroed here, before stock's sends (zero_program finds it zero)")

