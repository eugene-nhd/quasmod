# T12 (0.648-t12, commit 0c64fff5, build 6210d7d6) dnfw.mfx2.program._gather, verbatim.
# test/test_t13_route_click.py runs it in the module namespace as the reference for 0.648-t13.

def _gather(p: Prog, L: Layout) -> None:
    """Pass 1, track X t (involved: an effect, routed, routed to). Its flagged voices' blocks are faded as
    stock's sums would fade them, the carrier's also in its mono block, and its flags cleared: its lanes
    are about to hold the whole track, which stock must not fade. X full (an effect or a route out): every
    other voice of the track summed onto the carrier, and its lanes zeroed"""
    A, X = L.A, L.X
    p.ld(8, X["t"])
    _at(p, 1, A["CAR"], 8)
    p.ldi(0, 0, 1)
    p.st(X["c"], 0)
    _at(p, 1, A["OWN"], 8)
    p.ldi(0, 0, 1)
    p.st(X["seen"], 0, "the track's voices")
    p.ld(0, X["fxm"])
    p.iconst(12, 0)
    p.iop(5, 12, "-", 8)
    _sh(p, 0, 0, 5)
    p.iconst(12, 1)
    p.iop(0, 0, "AND", 12)
    p.st(X["isfx"], 0, "the FX machine's track: its own sound is silence")
    p.iconst(0, 0)
    p.st(X["v"], 0)

    def voice():
        p.ld(9, X["v"])
        p.ld(4, X["seen"])
        p.iconst(12, 0)
        p.iop(5, 12, "-", 9)
        _sh(p, 4, 4, 5)
        p.iconst(12, 1)
        p.iop(4, 4, "AND", 12)

        def mine():
            p.ld(9, X["v"])
            p.ld(8, X["c"])
            p.ld(2, X["full"])

            def faded():
                p.ld(9, X["v"])
                _lanes(p, 1, 9)
                _fade(p, 1, FADE_A)

            def a_flag():
                p.ld(9, X["v"])
                _byte(p, 0, FLAG_A, 9)
                p.ifz(0, "NE", faded)

            def carrier():
                a_flag()
                p.ld(9, X["v"])
                _byte(p, 0, FLAG_A, 9)

                def mono():
                    p.ld(9, X["v"])
                    _at(p, 1, VOICE_BLOCKS, 9)
                    p.ldi(0, 0, 1)
                    p.seti(1, 0)
                    _fade(p, 1, FADE_B, stride_r=None)
                    p.ld(9, X["v"])
                    _clear_byte(p, FLAG_A, 9)
                p.ifz(0, "NE", mono)
                p.ld(9, X["v"])
                _clear_byte(p, FLAG_S, 9)

            def other():
                def summed():
                    a_flag()
                    p.ld(9, X["v"])
                    _lanes(p, 1, 9)
                    p.ld(8, X["c"])
                    _lanes(p, 3, 8)
                    p.iconst(5, 0)

                    def add():
                        p.ldi(0, 0, 3)
                        p.ldi(2, 0, 1)
                        p.fop(0, 0, "+", 2)
                        p.stpost(3, 0)
                        p.stpost(1, 5)
                    p.loop_r(10, 64, add, one=12, fast=True)
                p.ld(2, X["full"])
                p.ifz(2, "NE", summed)
            p.if_(9, "EQ", 8, carrier, other, kind="i")

        def fx_voice():                          # v0.640: its mono block zeroed every block, after use
            p.ld(9, X["v"])                      # (nothing renders the FX machine: what a type before it
            _at(p, 1, PP.BUFFERS, 9)             # left there would go round); v0.642: its lanes kept, the
            p.ldi(0, 0, 1)                       # routed audio its chain made of last block's INJ, and it
            p.seti(1, 0)                         # is summed onto the carrier as any voice of the track
            p.iconst(0, 0)
            p.loop_r(10, 32, lambda: p.stpost(1, 0), one=12, fast=True)
            mine()

        def either():
            p.ld(0, X["isfx"])
            p.ifz(0, "NE", fx_voice, mine)
        p.ifz(4, "NE", either)
        p.ld(8, X["v"])
        p.iconst(12, 1)
        p.iop(8, 8, "+", 12)
        p.st(X["v"], 8)
    p.loop(X["i"], 16, voice, fast=True)
