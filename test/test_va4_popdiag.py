"""t49/t57: the pop readout (dnfw.va.program PD_* / SM_*): scripts/va4_popdiag.py's copy of its layout is the program's, and what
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

from dnfw.va import program as _P                      # quasmod 1.0-t10: TSTRETCH's data follows the VA's state at +0x2400,
from dnfw.waverider import dsp as _D                   # so the readouts' words have no home until they get their own
pytestmark = pytest.mark.skipif(_P.SM_END > _D.VA_STATE_BYTES, reason="the VA4 readouts (DIAG) have no L2 home since quasmod "
                                "1.0-t10 (notes/VA4.md, 2026-12-22)")


@pytest.fixture(autouse=True)
def diag_on(monkeypatch):
    """t60: the readouts are left out of the program (P.DIAG False); these tests put them back"""
    from dnfw.va import program as P
    monkeypatch.setattr(P, "DIAG", True)


def test_popdiag_layout_is_the_programs():
    import va4_popdiag as F
    from dnfw.va import program as P
    from dnfw.waverider import dsp
    assert (F.PD_HEAD, F.SM_N, F.PD_VALUES, F.PD_RUN, F.SM_SCALE, F.SM_MID) == (P.PD_HEAD, P.SM_N, P.PD_VALUES, P.PD_RUN,
                                                                               P.SM_SCALE, P.SM_MID)
    assert F.VA_STATE_L2 == dsp.VA_STATE_L2 and F.PD_RUNS == P.PD_RUNS
    assert all(F.value_at(k) == P.pd_value_at(k) for k in range(P.PD_VALUES))
    assert P.DG_END <= P.PD_AT and P.SM_END <= dsp.VA_STATE_BYTES
    assert dsp.VA_STATE_L2 + dsp.VA_STATE_BYTES <= dsp.MD_STATE_L2


def _scan(mem):
    """the DSP's SCAN on the model's memory: (non-finite words, the first's index)"""
    def scan(_link, addr, words):
        bad = [k for k in range(words)
               if not math.isfinite(struct.unpack("<f", struct.pack("<I", mem.get(addr + 4 * k) & 0xFFFFFFFF))[0])]
        return len(bad), bad[0] if bad else -1
    return scan


def _q(v):
    from dnfw.va import program as P
    return min(124, max(0, int(v * P.SM_SCALE + P.SM_MID + 0.5)))


def test_a_note_s_first_64_samples_are_read_back(monkeypatch):
    """t57: a note from silence at block 3, then one at block 40 on the same voice: the capture is the latest note's two
    blocks, sample for sample (rounded as the DSP rounds), the sample before it its last block's last, read back
    through the script's decoding; a capture taken while the script waits is read once the playing stops"""
    import va4_popdiag as F
    from dnfw.va import bench as B
    d = B.Dsp()
    w = B.words()
    out = []
    for b in range(70):
        out.append(d.block(0, w, 48.0, b in (3, 40), False, vel=100))
    monkeypatch.setattr(F.D, "scan", _scan(d.mem))
    head, x = F.read_all(None)
    assert head["sl"] == 1 and head["n"] == 2 and x["fl"] & 1 and x["g0"] == 0   # t58: from 0 (the trig block faded the old note)
    want = [out[40][-1]] + out[41] + out[42]                              # t58: the note starts a block after its trig
    got = x["samples"]
    assert [round(v * F.SM_SCALE) + F.SM_MID for v in got] == [_q(v) for v in want]
    assert max(abs(v) for v in want) > 0.005                                  # a sounding note, not zeros
    F.show(head, x)
    assert F.wait_and_read(None, now=True) == (head, x, True)
    plan = iter([True] + [False] * 40)
    clock = [0.0]

    def tick(_s):
        clock[0] += 0.5
        d.block(0, w, 48.0, next(plan, False), False, vel=100)
    monkeypatch.setattr(F.time, "sleep", tick)
    monkeypatch.setattr(F.time, "time", lambda: clock[0])
    h2, x2, ok = F.wait_and_read(None)
    assert ok and h2["n"] == 3 and x2["fl"] & 1


def test_another_voice_is_followed_and_a_rest_drops_its_capture():
    from dnfw.va import bench as B, program as P
    from dnfw.perc import program as PPm
    from dnfw.waverider import dsp
    d = B.Dsp()
    w = B.words()
    for b in range(30):
        d.block(0, w, 48.0, b == 0, False, vel=100)
    S = dsp.VA_STATE_L2
    assert d.mem.get(S + P.RG_N) == 1
    d.block(1, w, 50.0, True, False, vel=100)
    d.block(1, w, 50.0, False, False, vel=100)                             # t58: the note plays a block after its trig
    assert d.mem.get(S + P.RG_SL) == 2 and d.mem.get(S + P.RG_LEFT) == 1
    d.mem.put(PPm.MNM_SCRATCH + PPm.RESTS_OFF + 4, PPm.MNM_QUIET_BLOCKS)
    d.block(1, w, 50.0, False, False, vel=100)
    assert d.mem.get(S + P.RG_LEFT) == 0 and d.mem.get(S + P.RG_E) == 0 and d.mem.get(S + P.RG_N) == 1


def test_the_readout_changes_no_sample():
    """the readout writes only its own words: a voice's samples are the same as with it never armed, and as with it
    left out of the program (t60: P.DIAG False, the build's)"""
    from dnfw.va import bench as B, program as P
    from dnfw.waverider import dsp
    w = B.words()
    a, b_, c = B.Dsp(), B.Dsp(), B.Dsp()
    b_.mem.put(dsp.VA_STATE_L2 + P.RG_SL, 6)      # following another slot (6): this one is never followed
    for k in range(10):
        x = a.block(0, w, 48.0, k == 1, vel=100)
        y = b_.block(0, w, 48.0, k == 1, vel=100)
        P.DIAG = False
        z = c.block(0, w, 48.0, k == 1, vel=100)
        P.DIAG = True
        assert x == y == z
