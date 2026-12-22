"""t49/t52: the pop readout (dnfw.va.program RG_* / PD_*): scripts/va4_popdiag.py's copy of its layout is the program's, and what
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
    assert (F.RG_FIELDS, F.RG_ROWS, F.PD_HEAD, F.PD_RUN) == (P.RG_FIELDS, P.RG_ROWS, P.PD_HEAD, P.PD_RUN)
    assert F.VA_STATE_L2 == dsp.VA_STATE_L2 and F.PD_RUNS == P.PD_RUNS
    assert all(F.value_at(k) == P.pd_value_at(k) for k in range(len(P.PD_HEAD) + P.RG_ROWS * len(P.RG_FIELDS)))
    assert P.DG_END <= P.PD_AT and P.PD_END <= dsp.VA_STATE_BYTES
    assert dsp.VA_STATE_L2 + dsp.VA_STATE_BYTES <= dsp.MD_STATE_L2


def _scan(mem):
    """the DSP's SCAN on the model's memory: (non-finite words, the first's index)"""
    def scan(_link, addr, words):
        bad = [k for k in range(words)
               if not math.isfinite(struct.unpack("<f", struct.pack("<I", mem.get(addr + 4 * k) & 0xFFFFFFFF))[0])]
        return len(bad), bad[0] if bad else -1
    return scan


def test_a_retrig_on_the_same_voice_freezes_the_ring_around_it(monkeypatch):
    """t52: a note, the same note again 30 blocks later on the same voice: the ring holds the 5 blocks before the
    retrig, its block, and the 4 after, read back through the script's decoding"""
    import va4_popdiag as F
    from dnfw.va import bench as B, program as P
    d = B.Dsp()
    w = B.words()
    for b in range(45):
        d.block(0, w, 48.0, b in (0, 30), False, vel=100)
    monkeypatch.setattr(F.D, "scan", _scan(d.mem))
    head, rows = F.read_all(None)
    assert head["sl"] == 1 and head["fz"] == 1
    xs = [x for _, x in rows]
    assert [x["fl"] & 1 for x in xs] == [0] * 5 + [1] + [0] * 4                # the retrig sixth of ten
    assert rows[5][0] == head["tr"]
    assert all(x["nt"] == 48 and x["fl"] & 16 == 0 for x in xs)
    assert all(0 < x["dx"] <= 124 and x["pp"] > 0 for x in xs)
    assert [x["g0"] for x in xs[1:]] == [x["g1"] for x in xs[:-1]]           # the gain continuous, block to block
    assert all(x["pk"] > 0 for x in xs)
    F.show(head, rows)
    assert F.read_frozen(None, now=True) == (head, rows, True)
    # without --now, a stopped recording is an old one: it waits for notes, then reads the fresh one
    plan = iter([(True, 52.0)] + [(False, 52.0)] * 7 + [(True, 52.0)] + [(False, 52.0)] * 10)

    def tick(_s):
        trig, note = next(plan)
        d.block(0, w, note, trig, False, vel=100)
    monkeypatch.setattr(F.time, "sleep", tick)
    h2, r2, ok = F.read_frozen(None)
    assert ok and h2["fz"] == 1 and all(x["nt"] == 52 for _, x in r2) and [x["fl"] & 1 for _, x in r2][5] == 1
    # frozen: later blocks change nothing; a trig starts again
    before = F.read_all(None)
    for b in range(3):
        d.block(0, w, 48.0, False, False, vel=100)
    assert F.read_all(None) == before
    d.block(0, w, 50.0, True, False, vel=100)
    head, _ = F.read_all(None)
    assert head["fz"] == 0 and head["sl"] == 1


def test_another_voice_is_followed_and_a_rest_is_a_row(monkeypatch):
    import va4_popdiag as F
    from dnfw.va import bench as B, program as P
    from dnfw.perc import program as PPm
    d = B.Dsp()
    w = B.words()
    for b in range(8):
        d.block(0, w, 48.0, b == 0, False, vel=100)
    d.block(1, w, 50.0, True, False, vel=100)
    for b in range(3):
        d.block(1, w, 50.0, False, False, vel=100)
    d.mem.put(PPm.MNM_SCRATCH + PPm.RESTS_OFF + 4, PPm.MNM_QUIET_BLOCKS)
    d.block(1, w, 50.0, False, False, vel=100)
    monkeypatch.setattr(F.D, "scan", _scan(d.mem))
    head, rows = F.read_all(None)
    assert head["sl"] == 2 and head["fz"] == 0
    xs = [x for _, x in rows][:5]
    assert [x["fl"] & 17 for x in xs] == [1, 0, 0, 0, 16] and all(x["nt"] == 50 for x in xs)
    assert xs[4]["g1"] == 0 and xs[4]["pk"] == 0 and xs[4]["dx"] == 0 and xs[4]["pp"] == 0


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
