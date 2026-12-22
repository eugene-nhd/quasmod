"""t49/t51: the pop readout (dnfw.va.program TL_* / PD_*): scripts/va4_popdiag.py's copy of its layout is the program's, and what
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
    assert (F.TL_ROWS, F.TL_SLOTS, F.TL_GAIN, F.PD_HEAD, F.TL_ROW, F.PD_RUN) == (
        P.TL_ROWS, P.TL_SLOTS, P.TL_GAIN, P.PD_HEAD, P.TL_ROW, P.PD_RUN)
    assert F.VA_STATE_L2 == dsp.VA_STATE_L2 and F.PD_RUNS == P.PD_RUNS
    assert all(F.value_at(k) == P.pd_value_at(k) for k in range(len(P.PD_HEAD) + P.TL_ROWS * len(P.TL_ROW)))
    assert P.DG_END <= P.PD_AT and P.PD_END <= dsp.VA_STATE_BYTES
    assert dsp.VA_STATE_L2 + dsp.VA_STATE_BYTES <= dsp.MD_STATE_L2


def _scan(mem):
    """the DSP's SCAN on the model's memory: (non-finite words, the first's index)"""
    def scan(_link, addr, words):
        bad = [k for k in range(words)
               if not math.isfinite(struct.unpack("<f", struct.pack("<I", mem.get(addr + 4 * k) & 0xFFFFFFFF))[0])]
        return len(bad), bad[0] if bad else -1
    return scan


def _blocks(d, plan, w):
    """PLAN: per block, {slot: (note, trig, off)}; the guard's clock on a frame a block, as the unit's"""
    from dnfw.perc import guard as G
    for voices in plan:
        d.bk = getattr(d, "bk", 1000)
        d.mem.put(G.MARK, d.bk * G.FRAME_CYCLES)
        d.bk += 1
        for t, (note, trig, off) in voices.items():
            d.block(t, w, note, trig, off, vel=100)


def test_the_timeline_follows_the_new_voice_and_the_ones_before(monkeypatch):
    """t51: voice 1 plays, voice 2 gets a trig at block 25 while voice 1 still sounds (voice 1's own capture done by
    then); voice 1 let go at block 28"""
    import va4_popdiag as F
    from dnfw.va import bench as B, program as P
    d = B.Dsp()
    w = B.words()
    plan = []
    for b in range(50):
        v = {0: (48.0, b == 0, b == 28)}
        if b >= 25:
            v[1] = (50.0, b == 25, False)
        plan.append(v)
    _blocks(d, plan, w)
    monkeypatch.setattr(F.D, "scan", _scan(d.mem))
    head, rows = F.read_all(None)
    assert [head[f"s{k}"] for k in range(4)] == [2, 1, 0, 0]
    assert head["n0"] == 50 and head["n1"] == 48 and head["n"] == P.TL_ROWS
    assert len(rows) == P.TL_ROWS
    assert [r["bk"] for r in rows] == [(1025 + k) % 125 for k in range(P.TL_ROWS)]
    a, b_ = [r["c0"] for r in rows], [r["c1"] for r in rows]
    assert a[0] % 12 // 3 == 1 and all(c % 12 // 3 == 0 for c in a[1:])       # A's trig on its first row only
    assert b_[0] == 0                            # B ran before A in the trig's block, before the capture started
    assert all(c % 3 == 2 for c in a + b_[1:])                               # both played every block
    assert b_[3] % 12 // 3 == 2                                              # B let go at block 28 (row 4)
    assert b_[1] // 12 >= 8                                                  # B still near full after A's trig
    assert all(r["c2"] == 0 and r["c3"] == 0 for r in rows)
    F.show(head, rows)
    # the next trig after a full capture starts a new one, the voices in their new order
    _blocks(d, [{0: (55.0, True, False)}, {0: (55.0, False, False)}], w)
    head, rows = F.read_all(None)
    assert [head[f"s{k}"] for k in range(4)] == [1, 2, 0, 0] and head["n"] == 2 and head["n0"] == 55


def test_a_resting_voice_reads_as_rest(monkeypatch):
    import va4_popdiag as F
    from dnfw.va import bench as B, program as P
    from dnfw.perc import program as PPm
    d = B.Dsp()
    w = B.words()
    _blocks(d, [{0: (48.0, b == 0, False)} for b in range(3)], w)
    d.mem.put(PPm.MNM_SCRATCH + PPm.RESTS_OFF, PPm.MNM_QUIET_BLOCKS)
    _blocks(d, [{0: (48.0, False, False)}], w)
    monkeypatch.setattr(F.D, "scan", _scan(d.mem))
    head, rows = F.read_all(None)
    assert [r["c0"] % 3 for r in rows] == [2, 2, 2, 1]
    assert F.cell(rows[0]["c0"]).startswith("T play") and F.cell(rows[3]["c0"]) == "rest"


def test_the_readout_changes_no_sample():
    """the readout writes only its own words: a voice's samples are the same as with it never armed"""
    from dnfw.va import bench as B, program as P
    from dnfw.waverider import dsp
    w = B.words()
    a, b_ = B.Dsp(), B.Dsp()
    b_.mem.put(dsp.VA_STATE_L2 + P.TL_N, 0)
    b_.mem.put(dsp.VA_STATE_L2 + P.TL_SL, 6)      # following another slot (6): this one is never followed
    for k in range(10):
        x = a.block(0, w, 48.0, k == 1, vel=100)
        y = b_.block(0, w, 48.0, k == 1, vel=100)
        assert x == y
