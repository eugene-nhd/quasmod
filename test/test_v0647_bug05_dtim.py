"""BUG-05: frame lock precision and original MnM DTIM table indexing.

Exercise the production frame decoder AND delay preparation, including values
that v0.646 aliases to the same integer. The ROM tables are the existing suite's
Monomachine corpus, never a fabricated approximation.
"""
import pytest

from dnfw.mfx2 import mnmchain as M, program as P
from dnfw.perc import machines as PM
from dnfw.perc.dsl import Mem, Prog, bits, flt
from dnfw.mnm import rom
from test.test_mnmchain import DTIM_ROW_120


def _tables():
    return M.tables(rom.words)


def _put16(mem, addr, value):
    shift = 16 if addr & 2 else 0
    mem.put(addr & ~3, (mem.get(addr & ~3) & ~(0xffff << shift)) | (value << shift))


def _layout():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from gen_mfx2_asm import layout
    return layout()


@pytest.mark.parametrize("voice", [0, 1, 7, 15], ids=lambda v: f"BUG-05-voice-{v}")
@pytest.mark.parametrize("raw", [0, 1, 0x300, 0x340, 0x380, 0x3ff, 0x7f00],
                         ids=lambda v: f"BUG-05-word-{v:04x}")
def test_bug05_dtim_frame_keeps_fraction(voice, raw):
    layout, mem = _layout(), Mem()
    _put16(mem, PM.FRAME + P.CHAIN_DTIM + 146 * voice, raw)
    p = Prog("run", mem=mem)
    p.r[9] = voice
    P._chain_knobs(p, layout)
    assert flt(mem.get(layout.mc.C["D0"])) == raw / 256, "BUG-05: fractional frame lock lost"


@pytest.mark.parametrize("dtim, rows", [(0, 1), (0.5, 2), (3, 4),
                         (3.25, 4), (3 + 127 / 256, 4), (3.5, 5), (3.99609375, 5)],
                         ids=lambda v: f"BUG-05-{v}")
def test_bug05_time_table_rounds_with_half_up_ties(dtim, rows):
    layout = M.Layout(0x100000, 0x110000)
    mem = Mem()
    for i, v in enumerate(_tables()):
        mem.put(layout.g + 4 * i, bits(v))
    for k, v in enumerate([dtim, 0, 28, 0, 127]):
        mem.put(layout.C[f"P{k}"], bits(v))
    mem.put(layout.C["tempo"], 14400)
    p = Prog("run", mem=mem)
    p.i[2], p.i[4] = 0x102000, layout.C["P0"]
    M.dly_prepare(p, layout)
    assert flt(mem.get(layout.C["T"])) == pytest.approx(rows * DTIM_ROW_120, abs=0.002), \
        "BUG-05: target diverges from DSP56300 time table"


def test_bug05_mid_note_fine_lock_retargets_without_resetting_the_line():
    layout = M.Layout(0x100000, 0x110000)
    mem = Mem()
    for i, v in enumerate(_tables()):
        mem.put(layout.g + 4 * i, bits(v))
    for k, v in enumerate([3.0, 0, 28, 0, 127]):
        mem.put(layout.C[f"P{k}"], bits(v))
    mem.put(layout.C["tempo"], 14400)
    p = Prog("run", mem=mem)
    state = 0x102000
    p.i[2], p.i[4] = state, layout.C["P0"]
    M.dly_prepare(p, layout)
    initial = flt(mem.get(state + 4 * M.S["D"]))
    assert initial == pytest.approx(4 * DTIM_ROW_120, abs=0.002)
    # A fine p-lock on an already running delay changes the target but retains
    # the original four-sample glide and running flag; it must not restart.
    mem.put(layout.C["P0"], bits(3.5))
    M.dly_prepare(p, layout)
    assert flt(mem.get(layout.C["T"])) == pytest.approx(5 * DTIM_ROW_120, abs=0.002)
    assert flt(mem.get(state + 4 * M.S["D"])) == pytest.approx(initial + M.STEP, abs=0.002)
    assert mem.get(state + 4 * M.S["up"]) == 1


@pytest.mark.parametrize("raw,record", [
    (0x0480, 0x3D112244), (0x0680, 0x3D51A346), (0x21EF, 0x3E88CD9B),
    (0x5780, 0x3F3060C1), (0x6780, 0x3F50A142), (0x7EFF, 0x3F7FFDFC),
    (0x7F00, 0x3F800000),
])
def test_legacy_delay_reads_the_stock_unpacked_dtim(raw, record):
    """Voice 3 record +0x1f0 values captured after the stock DSP unpacked each ATK wire word."""
    from dnfw.perc import program as voices
    from test.test_mnmchain import _frame_mem

    voice = 3
    layout = P.dsp_layout()
    mem = _frame_mem(layout, voice, P.MDLY, [0, 96, 0, 0, 127, 0, 0, 64], {},
                     ([0.0] * 32, [0.0] * 32))
    mem.put(voices.RECORDS + voices.RECORD_STRIDE * voice + P.R_CELLS[0], record)
    P.run_frame(layout, mem)
    assert flt(mem.get(layout.mc.C["P0"])) == raw / 256
