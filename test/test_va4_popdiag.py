"""t49: the pop readout (dnfw.va.program PD_*): scripts/va4_popdiag.py's copy of its layout is the program's, and what
the model writes for a note reads back, through the script's own decoding, as what the voice did"""
import math
import pathlib
import struct
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "scripts"))
sys.path.insert(0, str(HERE / "tools"))

pytest.importorskip("numpy")


def test_popdiag_layout_is_the_programs():
    import va4_popdiag as F
    from dnfw.va import program as P
    from dnfw.waverider import dsp
    assert (F.PD_FIELDS, F.PD_ROWS, F.PD_HEAD, F.PD_RUN) == (P.PD_FIELDS, P.PD_ROWS, P.PD_HEAD, P.PD_RUN)
    assert F.VA_STATE_L2 == dsp.VA_STATE_L2 and F.PD_RUNS == P.PD_RUNS
    assert all(F.value_at(k) == P.pd_value_at(k) for k in range(2 + P.PD_ROWS * len(P.PD_FIELDS)))
    assert P.DG_END <= P.PD_AT and P.PD_END <= dsp.VA_STATE_BYTES
    assert dsp.VA_STATE_L2 + dsp.VA_STATE_BYTES <= dsp.MD_STATE_L2


def _scan(mem):
    """the DSP's SCAN on the model's memory: (non-finite words, the first's index)"""
    def scan(_link, addr, words):
        bad = [k for k in range(words)
               if not math.isfinite(struct.unpack("<f", struct.pack("<I", mem.get(addr + 4 * k) & 0xFFFFFFFF))[0])]
        return len(bad), bad[0] if bad else -1
    return scan


def test_a_note_is_followed_for_six_blocks_and_reads_back(monkeypatch):
    import va4_popdiag as F
    from dnfw.va import bench as B, program as P
    d = B.Dsp()
    w = B.words()
    for b in range(9):
        d.block(0, w, 48.0, b == 1, vel=100 if b >= 1 else 0)
    monkeypatch.setattr(F.D, "scan", _scan(d.mem))
    head, rows = F.read_all(None)
    assert head == {"sl": 1, "n": 6}                # voice 1 (slot 0), six blocks
    assert len(rows) == 6
    assert rows[0]["fl"] & 1 and not any(r["fl"] & 1 for r in rows[1:])     # the trig on the first row only
    assert all(r["nt"] == 48 and r["vl"] == 100 for r in rows)
    assert [r["g0"] for r in rows[1:]] == [r["g1"] for r in rows[:-1]]       # the gain continuous block to block
    assert rows[0]["g0"] == 0
    assert all(0 <= r["pk"] <= 124 for r in rows) and any(r["pk"] > 0 for r in rows)
    # the next trig after a full capture starts a new one
    for b in range(3):
        d.block(0, w, 55.0, b == 0, vel=90)
    head, rows = F.read_all(None)
    assert head == {"sl": 1, "n": 3} and rows[0]["nt"] == 55 and rows[0]["vl"] == 90
    F.show(head, rows)


def test_the_readout_changes_no_sample():
    """the readout writes only its own words: a voice's samples are the same as with it never armed"""
    from dnfw.va import bench as B, program as P
    from dnfw.waverider import dsp
    w = B.words()
    a, b_ = B.Dsp(), B.Dsp()
    b_.mem.put(dsp.VA_STATE_L2 + P.PD_N, 0)
    b_.mem.put(dsp.VA_STATE_L2 + P.PD_SLOT, 5)     # following another slot (6): this one is never followed
    for k in range(10):
        x = a.block(0, w, 48.0, k == 1, vel=100)
        y = b_.block(0, w, 48.0, k == 1, vel=100)
        assert x == y
