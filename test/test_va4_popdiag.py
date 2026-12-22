"""t49/t55: the pop readout (dnfw.va.program RG_* / PD_*): scripts/va4_popdiag.py's copy of its layout is the program's, and what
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
    assert (F.RG_FIELDS, F.RG_ROWS, F.PD_HEAD, F.PD_RUN, F.RG_RING) == (P.RG_FIELDS, P.RG_ROWS, P.PD_HEAD, P.PD_RUN,
                                                                        P.RG_RING)
    assert F.VA_STATE_L2 == dsp.VA_STATE_L2 and F.PD_RUNS == P.PD_RUNS
    assert all(F.value_at(k) == P.pd_value_at(k) for k in range(len(P.PD_HEAD) + 2 * P.RG_RING))
    assert P.DG_END <= P.PD_AT and P.PD_END <= dsp.VA_STATE_BYTES
    assert dsp.VA_STATE_L2 + dsp.VA_STATE_BYTES <= dsp.MD_STATE_L2


def _scan(mem):
    """the DSP's SCAN on the model's memory: (non-finite words, the first's index)"""
    def scan(_link, addr, words):
        bad = [k for k in range(words)
               if not math.isfinite(struct.unpack("<f", struct.pack("<I", mem.get(addr + 4 * k) & 0xFFFFFFFF))[0])]
        return len(bad), bad[0] if bad else -1
    return scan


def _retrigs(d, w, trigs, n, note=48.0):
    for b in range(n):
        d.block(0, w, note, b in trigs, False, vel=100)


def test_every_retrig_is_caught_and_the_last_one_read(monkeypatch):
    """t55: a note, then retrigs at 20, 30, 40 on the same voice: three captures, the rings taking turns; the latest
    holds 4 blocks before the last retrig, its block, and 3 after, read back through the script's decoding"""
    import va4_popdiag as F
    from dnfw.va import bench as B, program as P
    d = B.Dsp()
    w = B.words()
    _retrigs(d, w, (0, 20, 30, 40), 60)
    monkeypatch.setattr(F.D, "scan", _scan(d.mem))
    head, rows = F.read_all(None)
    assert head["sl"] == 1 and head["n"] == 3 and head["lr"] == 0          # rings 0, 1, 0
    xs = [x for _, x in rows]
    assert [x["fl"] & 1 for x in xs] == [0] * 4 + [1] + [0] * 3
    assert rows[4][0] == head["tr"]
    assert all(x["fl"] & 16 == 0 and x["pp"] > 0 and 0 < x["dx"] <= 124 for x in xs)
    assert all(x["g0"] > 90 for x in xs)                                   # sounding throughout (79% x 124)
    F.show(head, rows)
    assert F.wait_and_read(None, now=True) == (head, rows, True)
    # a capture taken while the script waits: it reads the newest once the playing stops
    plan = iter([True] + [False] * 30)
    clock = [0.0]

    def tick(_s):
        clock[0] += 0.5
        d.block(0, w, 48.0, next(plan, False), False, vel=100)
    monkeypatch.setattr(F.time, "sleep", tick)
    monkeypatch.setattr(F.time, "time", lambda: clock[0])
    h2, r2, ok = F.wait_and_read(None)
    assert ok and h2["n"] == 4 and h2["lr"] == 1 and [x["fl"] & 1 for _, x in r2][4] == 1


def test_another_voice_is_followed_and_a_rest_is_a_row(monkeypatch):
    import va4_popdiag as F
    from dnfw.va import bench as B, program as P
    from dnfw.perc import program as PPm
    from dnfw.waverider import dsp
    d = B.Dsp()
    w = B.words()
    for b in range(8):
        d.block(0, w, 48.0, b == 0, False, vel=100)
    d.block(1, w, 50.0, True, False, vel=100)
    for b in range(3):
        d.block(1, w, 50.0, False, False, vel=100)
    d.mem.put(PPm.MNM_SCRATCH + PPm.RESTS_OFF + 4, PPm.MNM_QUIET_BLOCKS)
    d.block(1, w, 50.0, False, False, vel=100)
    S = dsp.VA_STATE_L2
    assert d.mem.get(S + P.RG_SL) == 2 and d.mem.get(S + P.RG_I) == 5
    monkeypatch.setattr(F.D, "scan", _scan(d.mem))
    xs = [F.read_value(None, len(P.PD_HEAD) + k * len(P.RG_FIELDS) + P.RG_FIELDS.index("fl")) for k in range(5)]
    assert [x & 17 for x in xs] == [1, 0, 0, 0, 16]


def test_the_readout_changes_no_sample():
    """the readout writes only its own words: a voice's samples are the same as with it never armed"""
    from dnfw.va import bench as B, program as P
    from dnfw.waverider import dsp
    w = B.words()
    a, b_ = B.Dsp(), B.Dsp()
    b_.mem.put(dsp.VA_STATE_L2 + P.RG_SL, 6)      # following another slot (6): this one is never followed
    for k in range(10):
        x = a.block(0, w, 48.0, k == 1, vel=100)
        y = b_.block(0, w, 48.0, k == 1, vel=100)
        assert x == y
