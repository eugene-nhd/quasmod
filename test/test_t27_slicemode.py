"""0.648-t27: TRIG MODE SLICES -- the gate step's judge, its place in the gate, the build's symbols and patch sites."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from emulib.slice_mode_verify import CONTROLS, REQUIRED, verify_report   # noqa: E402

IMG, MAIN = "a" * 64, "b" * 64


def passing():
    return {"image_sha256": IMG, "main_sha256_image": MAIN, "main_sha256": MAIN, "ok": True, "passed": True,
            "facts": {k: True for k in REQUIRED}, "faults": [], "halt": None,
            "controls": {name: {"caught": True, "must_fail": list(must), "failed": list(must) + ["other"]}
                         for name, must in CONTROLS.items()}}


def test_a_full_pass_is_accepted():
    assert verify_report(passing(), IMG, MAIN) == len(REQUIRED) >= 65


def test_required_facts_are_distinct_and_cover_every_part():
    assert len(set(REQUIRED)) == len(REQUIRED)
    for part in ("TRIG MODE", "GRID 8:", "GRID 64", "SLICE 20", "SAMP OFF", "FM track", "lights", "held",
                 "rec:", "overdub", "SLEN", "playback", "faults"):
        assert any(part in k for k in REQUIRED), part
    for must in CONTROLS.values():
        assert set(must) <= set(REQUIRED)


@pytest.mark.parametrize("change", [
    lambda r: r.update(image_sha256="c" * 64),
    lambda r: r.update(main_sha256_image="c" * 64),
    lambda r: r.update(main_sha256="c" * 64),
    lambda r: r.update(error="Traceback"),
    lambda r: r["facts"].pop(REQUIRED[7]),
    lambda r: r["facts"].update({REQUIRED[-3]: False}),
    lambda r: r["facts"].update({"an extra check": False}),
    lambda r: r.update(faults=["fault"]),
    lambda r: r.update(halt="halted"),
    lambda r: r.update(ok=False),
    lambda r: r.update(passed=False),
    lambda r: r["controls"].pop("voice"),
    lambda r: r["controls"]["rec"].update(caught=False),
    lambda r: r["controls"]["voice"].update(failed=["other"]),
])
def test_any_gap_is_refused(change):
    r = deepcopy(passing())
    change(r)
    with pytest.raises(ValueError):
        verify_report(r, IMG, MAIN)


def test_the_step_is_in_the_gate_and_shares_the_emac_lane(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import ship_gate as gate
    assert gate.EMU_ID[dict(gate.EMU)["slicemode"]] == "slicemode"
    todo = [sid for sid, _ in gate.EMU]
    assert todo.index("slicemode") == todo.index("slice-length-panel") + 1
    _, queue = gate.parallel_steps(todo, 8, True)
    assert "slicemode" not in queue and "slicemode" not in gate.SIDE_STEPS
    source = (ROOT / "scripts/ship_gate.py").read_text()
    assert '"--control", "voice", "--control", "rec"' in source
    assert "test/test_t27_slicemode.py" in gate.TESTS           # this file runs in the gate's unit step


def test_build_carries_every_slices_symbol_and_site():
    from dnfw.waverider import cpage
    code = json.loads((ROOT / "src/dnfw/mods/waverider_code.json").read_text())
    lay = code["layout"]
    for name in cpage.SLM_ENTRIES:
        assert name in lay, name
    assert all(0x46AC0000 <= lay[n] < lay["c_text_end"] for n in cpage.SLM_ENTRIES if not n.startswith("slm_q_")
               and n not in ("slm_live", "slm_recq", "slm_menu_n", "slm_plays", "slm_voiced", "slm_recorded",
                             "slm_last_voice", "slm_last_rec"))
    # the eleven patch sites, each with stock's bytes and a jsr/jmp into the chunk (the menu's size a plain word)
    sites = {0x400739E2: "48780010", 0x40073A00: "4eb940134490", 0x40073A2A: "7004b0826700014c",
             0x4004908A: "204020280118", 0x400490A2: "242f0010b082", 0x400583CC: "7001b08c6d0001cc",
             0x40057EA0: "4e56ffbc707f", 0x40026C3E: "42b94058e550", 0x40058A86: "2f2a00944e932f004eb9",
             0x400590CC: "7003b08466000138", 0x40045394: "4eb94004f9d2"}
    edits = {e["va"]: e for e in code["edits"]}
    for va, stock in sites.items():
        assert va in edits and edits[va]["stock"] == stock, hex(va)
        new = bytes.fromhex(edits[va]["new"])
        if va == 0x400739E2:
            assert new.hex() == "48780014"                           # five entries' room, not four
        else:
            assert new[:2] in (b"\x4e\xb9", b"\x4e\xf9")
            target = int.from_bytes(new[2:6], "big")
            assert lay["c_text_end"] > target >= min(lay[n] for n in cpage.SLM_ENTRIES), hex(va)


def test_overlap_facts_are_mandatory():
    names = [k for k in REQUIRED if k.startswith("overlap:")]
    assert len(names) >= 6
    for name in names:
        r = passing()
        del r["facts"][name]
        with pytest.raises(ValueError, match="facts missing"):
            verify_report(r, IMG, MAIN)
        r["facts"][name] = False
        with pytest.raises(ValueError, match="facts failed"):
            verify_report(r, IMG, MAIN)


def test_no_shared_pending_slice_in_the_compiled_layout():
    lay = json.loads((ROOT / "src/dnfw/mods/waverider_code.json").read_text())["layout"]
    assert not any(k.startswith("slm_q_") or k in ("slm_live", "slm_recq") for k in lay)
