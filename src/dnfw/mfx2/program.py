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
        self.W = {n: scratch + 4 * (len(SAVED) + i) for i, n in enumerate(["t", "kind", "clr", "cpos"])}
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
