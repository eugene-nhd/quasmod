"""v0.636: the Monomachine effects' track loop, post-sum (docs/v0636-mnm-fx-port.md 2).

Entered by the JUMP at sw 0x1C2557 (SITE; stock `I2 = 0x25b768;`), after every voice has been summed
into its track's stereo buffer (TRACK_BUF + 256 t: L 32 floats, R 32) and before the mixer (pan, level,
sends). For each track whose frame filter type is one of ours, the effect runs in place on the track's
two halves, two MnM blocks (16 samples each) a DN2 block. The registers the code uses are saved and
restored; the tail re-does the stock instruction the JUMP replaced and goes back to SITE + 3.

State a track: 256 bytes at STATE + 256 t (word 0 the effect it holds, 0 none). A track whose state is
not its effect's has its lines cleared first, SLICE words a block, one track at a time, dry meanwhile.
"""
from __future__ import annotations

from ..perc import program as PP
from ..perc.dsl import Prog
from . import chorus as CH, flanger as FL, phaser as PH, reverb as RV

SITE, SITE_STOCK = 0x1C2557, "I2 = 0x25b768;"
RETURN = SITE + 3
TRACK_BUF = 0x259F68
FILTER_WORD = 180
CHORUS, FLANGER, PHASER, RINGMOD, REVERB = 6, 7, 8, 9, 10
OURS = (CHORUS, FLANGER, PHASER, REVERB)
R_CELLS = (0x1F0, 0x1F4, 0x1F8, 0x1FC, 0x1CC, 0x1D0, 0x1C8, 0x204)     # A..H (dnfw.mfx.program)
R_TRIG = 0x200
STATE_STRIDE = 256
BUF_STRIDE = 0x20000
SLICE = 4096
SAVED = [f"R{k}" for k in range(16)] + ["I0", "I1", "I2", "I3", "I4", "M6", "ASTAT"]
# the lines' words to clear, by effect (+ guard words)
CLEAR = {CHORUS: 2 * (CH.N + 4), FLANGER: 2 * (FL.N + 8), PHASER: 0}


class Layout:
    def __init__(self, state: int, scratch: int, bufs: int, tables: int, rate: float = 48000.0):
        self.state, self.scratch, self.bufs, self.tables = state, scratch, bufs, tables
        self.save = scratch                                     # SAVED, then the loop's words
        self.W = {n: scratch + 4 * (len(SAVED) + i) for i, n in enumerate(["t", "kind", "clr", "buf", "room"])}
        fx = scratch + 4 * (len(SAVED) + 8)
        self.lpk = tables                                       # CHORUS's LP table (128)
        self.ch = CH.Layout(fx, self.lpk, rate)
        self.fl = FL.Layout(fx, rate)
        self.ph = PH.Layout(fx, rate)
        self.rv = RV.Layout(fx, tables + 4 * 128, 0, rate)      # bufs per track: set at run time
        self.rate = rate
        CLEAR[REVERB] = (self.rv.end - 0) // 4


def save(p: Prog, L: Layout) -> None:
    for k, r in enumerate(SAVED):
        p.e(f"DM({L.save + 4 * k:#x}) = {r};")


def restore(p: Prog, L: Layout) -> None:
    for k, r in enumerate(SAVED):
        p.e(f"{r} = DM({L.save + 4 * k:#x});")


def params(p: Prog, C: dict) -> None:
    """P0..P7 = the record's cells (I4) x 128, held to 0..127 (P7, INP, 64)"""
    for k, off in enumerate(R_CELLS[:7]):
        p.ldi(0, off // 4, 4)
        p.fconst(1, 128.0)
        p.fop(0, 0, "*", 1)
        p.fconst(1, 0.0)
        p.fop(0, 0, "MAX", 1)
        p.fconst(1, 127.0)
        p.fop(0, 0, "MIN", 1)
        p.st(C[f"P{k}"], 0)
    p.fconst(0, 64.0)
    p.st(C["P7"], 0)


PEND, CPOS = 63, 62                     # state words: the effect being cleared for, the words done


def _init(p: Prog, L: Layout, kind: int) -> None:
    """a started track's state: zeros, then the effect's own start values (I2 the state)"""
    p.e("R8 = I2;")
    if p.run:
        p.r[8] = p.i[2]
    p.iconst(12, 4)
    p.iop(8, 8, "+", 12)
    p.seti(1, 8)
    p.iconst(0, 0)
    p.loop_r(10, 61, lambda: p.stpost(1, 0), one=12)
    if kind in (CHORUS, FLANGER, PHASER):
        S = {CHORUS: CH.S, FLANGER: FL.S, PHASER: PH.S}[kind]
        p.fconst(0, -1.0)
        p.sti(S["c"], 2, 0)
        p.sti(S["x1"], 2, 0)
    C = L.ch.C
    r = L.rate / CH.MNM_RATE
    if kind == CHORUS:
        p.ld(0, C["P0"])
        p.fconst(1, -7.75 * r)
        p.fop(0, 0, "*", 1)
        p.sti(CH.S["base"], 2, 0)
    elif kind == FLANGER:
        a, b = FL.base_target(r)
        p.ld(0, C["P0"])
        p.fconst(1, a)
        p.fop(0, 0, "*", 1)
        p.fconst(1, b)
        p.fop(0, 0, "+", 1)
        p.sti(FL.S["base"], 2, 0)
    elif kind == REVERB:
        for i in range(RV.NL):
            p.iconst(0, L.rv.l_wp[i])
            p.sti(RV.S[f"l{i}w"], 2, 0)
    p.iconst(0, kind)
    p.sti(0, 2, 0)


def _run(p: Prog, L: Layout, kind: int) -> None:
    """two MnM blocks on the track's buffer (I0 its L half); C lines/room from R13 (the track's room)"""
    mod, lay = {CHORUS: (CH, L.ch), FLANGER: (FL, L.fl), PHASER: (PH, L.ph), REVERB: (RV, L.rv)}[kind]
    C = lay.C
    if kind in (CHORUS, FLANGER):
        n = CH.N + 4 if kind == CHORUS else FL.N + 8
        p.st(C["lineL"], 13)
        p.iconst(12, 4 * n)
        p.iop(12, 13, "+", 12)
        p.st(C["lineR"], 12)
    elif kind == REVERB:
        p.st(C["room"], 13)
    p.ld(8, L.W["buf"])
    p.seti(0, 8)
    p.call(f"blk{kind}", lambda: mod.block(p, lay))
    p.ld(8, L.W["buf"])
    p.iconst(12, 64)
    p.iop(8, 8, "+", 12)
    p.seti(0, 8)
    p.call(f"blk{kind}", lambda: mod.block(p, lay))


def track(p: Prog, L: Layout) -> None:
    """track R9 (15..0)"""
    W = L.W
    p.lsh(12, 9, 8)
    p.iconst(11, L.state)
    p.iop(12, 11, "+", 12)
    p.seti(2, 12, "this track's state")
    p.iop(10, 9, "+", 9)
    PP.half(p, 8, FILTER_WORD, 10)
    p.st(W["kind"], 8)
    p.lsh(12, 9, 8)
    p.iconst(11, TRACK_BUF)
    p.iop(12, 11, "+", 12)
    p.st(W["buf"], 12, "the track's stereo buffer")
    p.lsh(12, 9, 17)
    p.iconst(11, L.bufs)
    p.iop(13, 11, "+", 12)
    p.st(W["room"], 13, "the track's room in DDR")

    def record():
        p.lsh(12, 9, 9)
        p.lsh(13, 9, 5)
        p.iop(12, 12, "+", 13)
        p.lsh(13, 9, 4)
        p.iop(12, 12, "+", 13)
        p.lsh(13, 9, 2)
        p.iop(12, 12, "+", 13)
        p.iconst(11, PP.RECORDS)
        p.iop(12, 11, "+", 12)
        p.seti(4, 12, "the track's record: 0x2554b8 + 0x234 t")

    def ours(kind):
        p.ldi(0, 0, 2)
        p.iconst(12, kind)

        def started():
            if kind in (CHORUS, FLANGER, PHASER):
                S = {CHORUS: CH.S, FLANGER: FL.S, PHASER: PH.S}[kind]
                p.ld(0, PP.TRIG_WORD)
                p.lsh(0, 0, -16)
                p.iconst(1, 1)
                p.e("R1 = LSHIFT R1 BY R9;")
                if p.run:
                    p.setR(1, 1 << (p.r[9] & 31))
                p.iop(0, 0, "AND", 1)
                p.ldi(1, R_TRIG // 4, 4, "TRIG")
                p.ifz(1, "NE", lambda: p.ifz(0, "NE", lambda: (
                    p.fconst(0, -1.0), p.sti(S["c"], 2, 0), p.sti(S["x1"], 2, 0), p.fconst(0, 0.0),
                    p.sti(S["s"], 2, 0))))
            p.ld(13, W["room"])
            _run(p, L, kind)

        def start():
            n = CLEAR[kind]
            if n == 0:
                _init(p, L, kind)
                return
            p.ldi(0, PEND, 2)
            p.iconst(12, kind)
            p.if_(0, "NE", 12, lambda: (p.sti(PEND, 2, 12), p.iconst(0, 0), p.sti(CPOS, 2, 0)), kind="i")
            p.ld(0, W["clr"])

            def slice_():
                p.iconst(0, 1)
                p.st(W["clr"], 0, "one track's slice a block")
                p.ldi(1, CPOS, 2)
                p.iconst(12, n)
                p.iop(2, 12, "-", 1)
                p.iconst(12, SLICE)
                p.iop(2, 2, "MIN", 12)
                p.lsh(13, 1, 2)
                p.ld(12, W["room"])
                p.iop(13, 12, "+", 13)
                p.seti(1, 13)
                p.ldi(3, CPOS, 2)
                p.ipass(8, 3)
                p.iop(8, 8, "+", 2)
                p.sti(CPOS, 2, 8)
                p.iconst(0, 0)
                p.loop_r(2, None, lambda: p.stpost(1, 0))
                p.ldi(1, CPOS, 2)
                p.iconst(12, n)
                p.if_(1, "GE", 12, lambda: _init(p, L, kind), kind="i")
            p.ifz(0, "EQ", slice_)
        p.if_(0, "EQ", 12, started, start, kind="i")

    def idle():
        p.iconst(0, 0)
        p.sti(0, 2, 0)

    def dispatch(i):
        if i == len(OURS):
            idle()
            return
        if i == 0:
            p.ld(8, W["kind"])
            p.iconst(12, CHORUS)
            p.iconst(13, REVERB)

            def maybe():
                record()
                params(p, L.ch.C)
            p.if_(8, "GE", 12, lambda: p.if_(8, "LE", 13, maybe, kind="i"), kind="i")
        p.ld(8, W["kind"])
        p.iconst(12, OURS[i])
        p.if_(8, "EQ", 12, lambda: ours(OURS[i]), lambda: dispatch(i + 1), kind="i")
    dispatch(0)


def frame(p: Prog, L: Layout) -> None:
    p.iconst(0, 0)
    p.st(L.W["clr"], 0)

    def body():
        p.ld(9, L.W["t"])
        p.iconst(12, 1)
        p.iop(9, 9, "-", 12, "t")
        track(p, L)
    p.loop(L.W["t"], 16, body)


def program(L: Layout) -> str:
    p = Prog("emit", prefix="m2")
    p.raw("// mfx2.asm -- the Monomachine effects, post-sum (docs/v0636-mnm-fx-port.md). GENERATED by")
    p.raw("// dnfw.mfx2.program; do not edit.")
    p.raw(".SECTION/PM seg_pmco;")
    p.place("wr_m2_entry")
    save(p, L)
    p.e("M6 = 1;")
    frame(p, L)
    restore(p, L)
    p.e(SITE_STOCK, "the instruction the JUMP replaced")
    p.jump_abs("", RETURN, "back")
    p.emit_subs()
    return p.text()


def run_frame(L: Layout, mem) -> Prog:
    p = Prog("run", mem=mem, prefix="m2")
    frame(p, L)
    return p
