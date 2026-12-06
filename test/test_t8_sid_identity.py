"""SID must keep T6 audio across note/mode changes while reducing work."""
import json
from pathlib import Path
from scripts import mnm_identity
from dnfw.mnm import sid


def test_sid_audio_and_instruction_cost_match_t6_contract(monkeypatch):
    reference = json.loads((Path(__file__).parent / "data/t8/sid-t6-reference.json").read_text())["SID"]
    monkeypatch.setattr(mnm_identity, "MACHINES", {"SID": sid})
    actual = mnm_identity.run_all()["SID"]
    assert actual["cases"] == reference["cases"], "SID waveform or modulation transition changed"
    assert actual["steps_a_block"] < reference["steps_a_block"] * 0.99
