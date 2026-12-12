"""0.648-t13 (owner, 2026-12-08: "Make sure that the gate keeps the run going even after a fail is detected"): the
gate's own functions, executed from scripts/ship_gate.py's source (as test_t8_gate_validation does), not a copy:
a failed step is recorded and the run goes on; with DNFW_GATE_STOP_AT_FIRST=1 it stops as before; a failure can
never end in CLEARED TO FLASH."""
from __future__ import annotations

import ast
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = (ROOT / "scripts/ship_gate.py").read_text()
TREE = ast.parse(SRC)


class Stop(Exception):
    pass


def _fn(name):
    found = [n for n in ast.walk(TREE) if isinstance(n, ast.FunctionDef) and n.name == name]
    assert len(found) == 1, name
    return found[0]


def _gate(keep_going):
    ns = {"results": {}, "failed": [], "KEEP_GOING": keep_going, "Stop": Stop}
    exec(compile(ast.Module(body=[_fn("gate")], type_ignores=[]), "ship_gate.py", "exec"), ns)
    return ns


def test_keep_going_is_the_default():
    mod = next(n for n in TREE.body if isinstance(n, ast.Assign)
               and any(getattr(t, "id", None) == "KEEP_GOING" for t in n.targets))
    assert ast.unparse(mod.value) == "os.environ.get('DNFW_GATE_STOP_AT_FIRST') != '1'"


def test_a_failed_step_is_recorded_and_the_run_goes_on():
    ns = _gate(True)
    ns["gate"]("first", False, "broke")
    ns["gate"]("second", True, "fine")
    ns["gate"]("third", False, "broke too")
    ns["gate"]("first", False, "again")             # one name, listed once
    assert ns["failed"] == ["first", "third"]
    assert ns["results"]["second"].startswith("PASS") and ns["results"]["third"].startswith("FAIL")


def test_stop_at_first_still_stops():
    ns = _gate(False)
    ns["gate"]("ok", True, "fine")
    with pytest.raises(Stop):
        ns["gate"]("bad", False, "broke")
    assert ns["failed"] == ["bad"]


@pytest.mark.parametrize("keep", [True, False])
def test_opening_checks_honor_stop_policy(keep):
    ns = _gate(keep)
    ns["early_failed"] = []
    exec(compile(ast.Module(body=[_fn("early")], type_ignores=[]), "ship_gate.py", "exec"), ns)
    ns["early"]("first", True, "ok")
    if keep:
        ns["early"]("second", False, "broken")
    else:
        with pytest.raises(Stop):
            ns["early"]("second", False, "broken")
    assert ns["early_failed"] == ["second"]
    assert ns["results"] == {"first": "PASS: ok", "second": "FAIL: broken"}


def test_sharc_failures_do_not_stop_the_coldfire_steps_when_keeping_going():
    calls = []
    ns = {"KEEP_GOING": True, "sharc_box": [(False, "part: broke")], "gate": lambda *a: calls.append(a)}
    exec(compile(ast.Module(body=[_fn("sharc_failed")], type_ignores=[]), "ship_gate.py", "exec"), ns)
    ns["sharc_failed"]()
    assert calls == []
    ns["KEEP_GOING"] = False
    ns["sharc_failed"]()
    assert calls == [("SHARC runner", False, "part: broke")]


def test_no_clearance_after_any_failure():
    main = _fn("main")
    text = ast.get_source_segment(SRC, main)
    verdict = text.index("every = early_failed + [f for f in failed if f not in early_failed]")
    cleared = text.index("CLEARED TO FLASH: {a.build.name}")
    assert verdict < cleared
    block = text[verdict:text.index("if only is not None:", verdict)]
    assert "if every:" in block and "return 1" in block and "DO NOT FLASH" in block
    # a crash of the gate's own code is a failure, never a pass
    crash = text[text.index("except Exception as e:                      # noqa: BLE001"):verdict]
    assert "failed.append(" in crash


def test_a_step_that_raises_fails_alone():
    text = ast.get_source_segment(SRC, _fn("cached"))
    assert "if KEEP_GOING:" in text and "except Exception as e:" in text
    assert 'ok, detail = False, f"the step raised' in text
