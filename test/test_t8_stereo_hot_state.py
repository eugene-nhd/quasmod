"""Stereo save relocation must occupy proven zero padding and alter addresses only."""
import hashlib
import re

import pytest
from dnfw.sampler import stereo as S
from dnfw.waverider import dsp
from dnfw.mfx2 import program as M2
from dnfw.mfx import program as M1


def test_hot_state_is_zero_loaded_and_disjoint_from_active_effects():
    lo, hi = S.HOT_L1, S.HOT_L1 + S.HOT_BYTES
    regions = list(M2.regions(M2.dsp_layout()).items())
    regions += [("RING scratch", (dsp.MFX_SCRATCH_DM, dsp.MFX_SCRATCH_DM + M1.SCRATCH_BYTES)),
                ("shared tail", (dsp.PING_CODE_DM, dsp.PING_CODE_DM + len(dsp.objects()["ping"]) + 64))]
    for name, (a, b) in regions:
        assert hi <= a or b <= lo, name
    chunks = [(a-dsp.LOAD_ALIAS, data) for _,a,data in dsp.spans()]
    containing = [(a,data) for a,data in chunks if a <= lo and hi <= a+len(data)]
    assert len(containing) == 1
    a,data = containing[0]
    assert data[lo-a:hi-a] == bytes(S.HOT_BYTES)
    assert S.RIGHT_ARG + 4 == hi
    assert S.SAVE_IN + 29*4 <= S.SAVE_OUT
    assert S.SAVE_OUT + 29*4 <= S.SAVE_SUM
    assert S.SAVE_SUM + 20*4 <= S.RING_CUR
    assert S.DMEM + 4*S.SLOTS*16 <= S.SUM_STATUS


@pytest.mark.parametrize("address", [dsp.MFX2_MISC_DM, dsp.MFX_SCRATCH_DM-4])
def test_build_rejects_state_overlapping_either_live_neighbor(monkeypatch, address):
    monkeypatch.setattr(S, "HOT_L1", address)
    with pytest.raises(dsp.DspError, match="stereo hot L1"):
        dsp.spans()


def test_all_wrapper_instructions_are_t6_with_only_hot_addresses_relocated():
    # Hash of the T6 handover's emitted instructions, comments removed. Mapping
    # these addresses back must recover its exact arithmetic, modes, flags,
    # registers, calls, loops and original large L2 state/buffer addresses.
    lines = [line.split("//")[0].strip() for line in S.program().splitlines()]
    code = "\n".join(line for line in lines if line)
    def original(match):
        address = int(match[0], 16)
        if S.HOT_L1 <= address < S.HOT_L1 + 0x480:
            address = S.DATA_L2 + address-S.HOT_L1
        elif S.SUM_STATUS <= address < S.SUM_STATUS + 40:
            address = S.SNAP_POST + 4*48 + address-S.SUM_STATUS
        return hex(address)
    restored = re.sub(r"0x[0-9a-f]+", original, code)
    assert hashlib.sha256(restored.encode()).hexdigest() == "36490e56aafc6f7a2b12e08623ec31299a5fa11623866befd67944b7c6e6ff02"
