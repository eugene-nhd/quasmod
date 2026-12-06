def _routes(p: Prog, L: Layout) -> None:
    """rv = the ColdFire's route record checks out (magic, sum, an order with every track once); TGT t =
    the mask of its targets: each another track that comes later in the order and has a carrier, t having
    voices, at most MAX_OUT (the lowest). outm / inm: the tracks that route / are routed to"""
    A, X = L.A, L.X
    for k in range(ROUTE_WORDS):
        p.ld(0, L.routes + 4 * k)
        p.st(X[f"w{k}"], 0)
    p.iconst(0, 0)
    p.st(X["rv"], 0)
    p.st(X["outm"], 0)
    p.st(X["inm"], 0)
    p.iconst(12, A["TGT"])
    p.seti(1, 12)
    p.loop_r(10, 16, lambda: p.stpost(1, 0), one=12)
    p.ld(0, X["w0"])
    p.lsh(0, 0, -16)
    p.iconst(1, ROUTE_MAGIC)

    def magic_ok():
        p.ld(8, X["w0"])
        for k in range(1, ROUTE_WORDS - 1):
            p.ld(1, X[f"w{k}"])
            p.iop(8, 8, "+", 1)
        p.ld(1, X[f"w{ROUTE_WORDS - 1}"])

        def sum_ok():
            # POS: each track's place in the order, and every track once
            p.iconst(0, 0)
            p.st(X["seen"], 0)
            p.st(X["i"], 0)

            def place():
                p.ld(9, X["i"])
                _byte(p, 8, X[f"w{ROUTE_ORDER}"], 9)
                p.iconst(12, 16)

                def ok():
                    _at(p, 3, A["POS"], 8)
                    p.ld(9, X["i"])
                    p.sti(0, 3, 9)
                    p.iconst(1, 1)
                    _sh(p, 1, 1, 8)
                    p.ld(0, X["seen"])
                    p.iop(0, 0, "OR", 1)
                    p.st(X["seen"], 0)
                p.if_(8, "LT", 12, ok, kind="i")
                p.ld(8, X["i"])
                p.iconst(12, 1)
                p.iop(8, 8, "+", 12)
                p.st(X["i"], 8)
            p.loop(X["k"], 16, place)
            p.ld(0, X["seen"])
            p.iconst(1, 0xFFFF)
            p.if_(0, "EQ", 1, lambda: (p.iconst(0, 1), p.st(X["rv"], 0)), kind="i")
        p.if_(8, "EQ", 1, sum_ok, kind="i")
    p.if_(0, "EQ", 1, magic_ok, kind="i")

    def targets():
        p.iconst(0, 0)
        p.st(X["t"], 0)

        def one():
            p.ld(9, X["t"])
            _half(p, 8, X[f"w{ROUTE_MASKS}"], 9)
            p.iconst(12, 1)
            _sh(p, 12, 12, 9)
            p.iconst(13, -1)
            p.iop(12, 13, "-", 12, "~(1 << t)")
            p.iop(8, 8, "AND", 12, "not itself")
            p.st(X["tm"], 8)
            _at(p, 1, A["OWN"], 9)
            p.ldi(4, 0, 1)

            def some():                              # its targets, lowest first, while any remain
                p.iconst(0, 0)
                p.st(X["tcnt"], 0)
                p.st(X["u"], 0)

                def target():
                    p.ld(8, X["u"])
                    p.ld(4, X["tm"])
                    p.iconst(12, 0)
                    p.iop(5, 12, "-", 8)
                    _sh(p, 4, 4, 5)
                    p.iconst(12, 1)
                    p.iop(4, 4, "AND", 12)

                    def bit():
                        p.ld(8, X["u"])
                        _at(p, 1, A["POS"], 8)
                        p.ldi(4, 0, 1)
                        p.ld(9, X["t"])
                        _at(p, 1, A["POS"], 9)
                        p.ldi(5, 0, 1)
                        p.if_(4, "GT", 5, carried, kind="i")

                    def carried():
                        p.ld(8, X["u"])
                        _at(p, 1, A["CAR"], 8)
                        p.ldi(4, 0, 1)
                        p.iconst(12, 16)
                        p.if_(4, "LT", 12, room, kind="i")

                    def room():
                        p.ld(4, X["tcnt"])
                        p.iconst(12, MAX_OUT)
                        p.if_(4, "LT", 12, take, kind="i")

                    def take():
                        p.ld(4, X["tcnt"])
                        p.iconst(12, 1)
                        p.iop(4, 12, "+", 4)
                        p.st(X["tcnt"], 4)
                        p.ld(9, X["t"])
                        p.ld(8, X["u"])
                        p.iconst(1, 1)
                        _sh(p, 1, 1, 8)
                        _at(p, 2, A["TGT"], 9)
                        p.ldi(0, 0, 2)
                        p.iop(0, 0, "OR", 1)
                        p.sti(0, 2, 0)
                        p.ld(0, X["inm"])
                        p.iop(0, 0, "OR", 1)
                        p.st(X["inm"], 0)
                        p.iconst(1, 1)
                        _sh(p, 1, 1, 9)
                        p.ld(0, X["outm"])
                        p.iop(0, 0, "OR", 1)
                        p.st(X["outm"], 0)
                    p.ifz(4, "NE", bit)
                    p.ld(8, X["u"])
                    p.iconst(12, 1)
                    p.iop(8, 8, "+", 12)
                    p.st(X["u"], 8)
                p.loop(X["j"], 16, target)
            p.ld(8, X["tm"])
            p.ifz(8, "NE", lambda: p.ifz(4, "NE", some))
            p.ld(8, X["t"])
            p.iconst(12, 1)
            p.iop(8, 8, "+", 12)
            p.st(X["t"], 8)
        p.loop(X["k"], 16, one)
    p.ld(0, X["rv"])
    p.ifz(0, "NE", targets)
    p.ld(0, X["rv"])
    p.ifz(0, "NE", lambda: _hard_stop(p, L))

