# Frozen pre-optimization route body for bit-exact differential tests.
def _route_out(p: Prog, L: Layout) -> None:
    """v0.642 (owner, 2026-11-25: "The routed audio needs to join before the chain. That way, it shares the
    effects on the track it's routed to. Pre"): X t's carrier (X c, after its effect) into target X u's INJ,
    mono ((L + R) / 2 over the lanes' scale: a voice's own units), added to what other sources gave it this
    block; next block, before the voices' chain, inject() adds INJ into the target's voice (X injv u): its
    newest, if that has had a note for it since it came to the track (X vt: a voice moved by a VOICES change
    still has its old track's pan, envelopes and level until it plays for the new one). Until then the target
    gets nothing (its own amp would be its old track's). v0.643: divided by the target's VOL gain (_hop_gain),
    so a hop gives back what came in. The source is heard only through its targets (its lanes zeroed in our
    pass, _route_all)"""
    A, X = L.A, L.X
    p.ld(8, X["u"])
    _at(p, 1, A["NEW"], 8)
    p.ldi(9, 0, 1, "the target's newest voice")
    p.iconst(12, NONE)

    def voiced():
        _at(p, 1, X["vt0"], 9)
        p.ldi(0, 0, 1, "the track its last note was for, + 1")
        p.ld(8, X["u"])
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)

        def fresh():
            p.ld(8, X["u"])
            _at(p, 1, X["injv0"], 8)
            p.sti(0, 1, 9, "the voice it goes into")
            _bit(p, 0, X["injm"], 8)

            def first():
                p.ld(8, X["u"])
                _inj(p, L, 3, 8)
                p.iconst(1, 0)
                p.loop_r(10, 32, lambda: p.stpost(3, 1), one=12)
            p.ifz(0, "EQ", first)
            # v0.644: the gain undoes the VOL of the voice the block goes into (R9, the target's newest voice,
            # kept since it was loaded above), whose chain applies it. v0.643 read the record at the TRACK's
            # number: the DSP's records are per voice slot (0x2554b8 + 0x234 v, as record() reads them), so on
            # the unit, where a track's voice need not be the one with its number, each hop undid another
            # voice's VOL (and the tests, every track on the voice of its own number, could not see it)
            _hop_gain(p, 4, 9)
            p.ld(8, X["c"])
            _lanes(p, 1, 8)
            p.ld(8, X["u"])
            _inj(p, L, 3, 8)

            def one():
                p.ldi(2, 32, 1, "R")
                p.ldpost(0, 1, "L")
                p.fop(0, 0, "+", 2)
                p.fop(0, 0, "*", 4)
                p.ldi(2, 0, 3)
                p.fop(0, 0, "+", 2)
                p.stpost(3, 0)
            p.loop_r(10, 32, one, one=12)
            p.ld(8, X["u"])
            p.iconst(1, 1)
            _sh(p, 1, 1, 8)
            p.ld(0, X["injm"])
            p.iop(0, 0, "OR", 1)
            p.st(X["injm"], 0)
        p.if_(0, "EQ", 8, fresh, kind="i")
    p.if_(9, "LT", 12, voiced, kind="i")
