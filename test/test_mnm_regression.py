"""The T25 gate requires all three measured groups even with no external capture files."""
from pathlib import Path
import sys
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import mnm_regression as probe


def test_validator_is_part_of_the_gate_setup():
    import ast
    source = (Path(__file__).resolve().parents[1] / "scripts/ship_gate.py").read_text()
    tree = ast.parse(source)
    assert any(isinstance(n, ast.Import) and any(q.name=="mnm_regression" for q in n.names)
               for n in tree.body)
    assert not any(isinstance(n, ast.ImportFrom) and n.module=="mnm_regression"
                   for n in ast.walk(tree))


def valid(group):
    return {n: dict(probe_row(n)) for n in probe.GROUPS[group]}


def probe_row(n):
    budget = (probe.pp.MNM_COST[probe.VOICES[n].NAME] if n in probe.VOICES
              else probe.fx.EST[probe.fx.MDLY] - probe.DELAY_EST)
    count = probe.COUNTS[n]
    return dict(cases=count, control=True, sha256=probe.EXPECTED[n], peak_steps=budget//2,
                words=count*(2048 if n=="chorus" else 256 if n in probe.VOICES else 512),
                loop_guards=0, step_budget=budget)


def test_full_coverage():
    assert set(probe.EXPECTED)==set(probe.COUNTS)==set(sum(probe.GROUPS.values(), ()))
    assert sum(probe.COUNTS.values())==1024 and len(set(probe.EXPECTED.values()))==8
    assert sum(probe_row(n)["words"] for n in probe.EXPECTED)==434176
    for group in probe.GROUPS:
        probe.verify(group, valid(group))


@pytest.mark.parametrize("group", ["ground","wave","delay"])
def test_no_omissions_or_inflated_budget(group):
    for name in probe.GROUPS[group]:
        r = valid(group)
        del r[name]
        with pytest.raises(ValueError):
            probe.verify(group, r)
        for key, wrong in (("sha256","0"*64),("words",0),("cases",0),("control",False),
                           ("loop_guards",1),("peak_steps",999999),("peak_steps",0),("step_budget",999999)):
            copy = valid(group)
            copy[name][key]=wrong
            with pytest.raises(ValueError):
                probe.verify(group, copy)


def test_new_cases_do_not_load_chip_files(monkeypatch, tmp_path):
    monkeypatch.setattr(probe.bench, "GOLDEN", tmp_path)
    monkeypatch.setattr(probe.bench, "golden", lambda *args: pytest.fail("unexpected capture read"))
    if not probe.rom.available():
        pytest.skip("requires Monomachine OS tables")
    for n in probe.COUNTS:
        _, data, steps, guards = probe.part((n, 0, 1))
        assert data and steps>0 and not guards
    assert not any(tmp_path.iterdir())
