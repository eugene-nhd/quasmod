"""A bench for `dnfw.mfx.program`'s run: a memory holding what the track loop reads on the DSP
(the frame's filter types, the track buffers, the records' filter floats, the note cells, the
trigger word, the block size, the three tables), stepped a block at a time. For the tests and
the notes; the SHARC runner runs the same program on the DSP's own memory instead."""

from __future__ import annotations

import struct

from ..perc import machines as M
from ..perc import program as PP
from ..perc.dsl import Mem, bits, flt
from ..shft import live as SL
from . import program as X

BUF_AT = 0x00100000                     # the bench's own track buffers, 32 floats a track


class Rig:
    def __init__(self, L: X.Layout | None = None):
        self.L = L or X.layout()
        tab = {}
        for base, table in ((self.L.exp2, M.table_exp2()), (self.L.sin, SL.table_sin()), (self.L.tan, M.table_tan())):
            for k, v in enumerate(table):
                tab[base + 4 * k] = bits(v)
        self.mem = Mem(lambda a: tab.get(a, 0))
        self.steps = 0
        for t in range(16):
            self.mem.put(PP.BUFFERS + 4 * t, BUF_AT + 4 * X.BLOCK * t)
        self.mem.put(PP.SAVE + 0x24, X.BLOCK)

    def set_kind(self, t: int, kind: int) -> None:
        a = M.FRAME + X.FILTER_WORD + 2 * t
        w = self.mem.get(a & ~3)
        sh = 16 if a & 2 else 0
        self.mem.put(a & ~3, (w & ~(0xFFFF << sh)) | (kind & 0xFFFF) << sh)

    def set_rec(self, t: int, rec: dict[int, float]) -> None:
        for off, v in rec.items():               # TRIG (the envelope's RESET) is an integer, the rest floats
            self.mem.put(PP.RECORDS + PP.RECORD_STRIDE * t + off, v if isinstance(v, int) else bits(v))

    def word(self, t: int, name: str) -> int:
        return self.mem.get(self.L.state + X.STATE_STRIDE * t + 4 * X.S[name])

    def filter_number(self, t: int) -> int:
        return self.mem.get(PP.RECORDS + PP.RECORD_STRIDE * t + X.R_DSPFILTER)

    def step(self, bufs: dict[int, list[float]], notes: dict[int, float] | None = None,
             trigs: int = 0) -> dict[int, list[int]]:
        """One block: BUFS = {track: 32 floats}; -> {track: the 32 words there afterwards}."""
        for t, b in bufs.items():
            for k, v in enumerate(b):
                self.mem.put(BUF_AT + 4 * X.BLOCK * t + 4 * k, v if isinstance(v, int) else bits(v))
        for t, n in (notes or {}).items():
            self.mem.put(PP.NOTE_CELLS + 4 * t, bits(n))
        self.mem.put(PP.TRIG_WORD, (trigs & 0xFFFF) << 16)
        p = X.run_frame(self.L, self.mem)
        self.steps = p.steps
        return {t: [self.mem.get(BUF_AT + 4 * X.BLOCK * t + 4 * k) for k in range(X.BLOCK)] for t in bufs}


def floats(words: list[int]) -> list[float]:
    return [flt(w) for w in words]


def pack(words: list[int]) -> bytes:
    return struct.pack(f"<{len(words)}I", *words)
