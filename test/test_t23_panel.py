"""T23 panel and scheduler controls. No instrument or reference files are needed."""
from copy import deepcopy
from pathlib import Path
import json
import sys
import threading

import pytest


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def runner(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import ship_gate
    return ship_gate


def test_worker_accounting_and_order(runner):
    g = runner
    todo = [sid for sid, _ in g.EMU]
    report, dispatch = g.parallel_steps(todo, 8, True)
    assert sorted(dispatch) == sorted(report)
    assert report == [i for i in todo if i in dispatch]
    assert dispatch[-1] == "dtim-github"
    assert dispatch[:3] == ["boot", "sample-picker", "drive"]
    assert g.step_slots("dtim-github", 8, True) == 8
    assert g.step_slots("drive", 8, True) == 2
    assert g.step_slots("drive", 1, False) == 1
    assert g.step_slots("depack", 8, True) == 1
    assert g.parallel_steps(todo, 1, True) == ([], [])
    assert "drive" not in g.parallel_steps(todo, 8, False)[1]


def test_drive_workers_propagate_failures_and_traps(runner, tmp_path):
    g = runner
    parent = threading.get_ident()
    barrier = threading.Barrier(2, timeout=15)

    def child(tag, rc):
        barrier.wait()
        code = f'print("LOWTRAP FAIL {tag}"); raise SystemExit({rc})'
        return g.run(tag, [sys.executable, "-I", "-c", code], tmp_path)

    first, other = g.drive_runs(lambda: child("browser", 0), lambda: child("nested", 7))
    assert first[0] == 0 and other[0] == 7
    assert "LOWTRAP FAIL nested" in (tmp_path / "nested.log").read_text()
    assert "LOWTRAP FAIL browser" in (tmp_path / "browser.log").read_text()
    assert sorted(t.split(":")[0] for t in g.LOWTRAP.pop(parent)) == ["browser", "nested"]


def test_drive_worker_exceptions(runner):
    def fail():
        raise ValueError("nested error")

    with pytest.raises(ValueError, match="nested error"):
        runner.drive_runs(lambda: 0, fail)


@pytest.mark.parametrize("failure", [False, True])
def test_detent_monitor_lifetime(monkeypatch, failure):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import emu_coupled
    import emu_plock_detents as d

    class Guest:
        watchdog = emu_coupled.Coupled.watchdog

        def __init__(self, *args, **kwargs):
            self.cycle = self

    initial = set(threading.enumerate())
    events = []

    def exercise(c, spec, lock, cleanup):
        monitors = set(threading.enumerate()) - initial
        assert len(monitors) == 1
        cleanup.callback(lambda: events.append(next(iter(monitors)).is_alive()))
        if failure:
            raise RuntimeError("guest failed")
        return spec

    monkeypatch.setattr(emu_coupled, "Coupled", Guest)
    monkeypatch.setattr(d, "_run", exercise)
    for _ in range(3):
        if failure:
            with pytest.raises(RuntimeError, match="guest failed"):
                d.run("build", "stock", "snap", "panel", True)
        else:
            assert d.run("build", "stock", "snap", "panel", True) == "panel"
        assert not (set(threading.enumerate()) - initial)
    assert events == [True] * 3


def test_panel_dispatch_sites():
    spec = json.loads((ROOT / "src/dnfw/mods/waverider_code.json").read_text())
    data = bytes.fromhex(spec["c_chunk"]["code"])
    layout = spec["layout"]
    edits = {r["va"]: r for r in spec["edits"]}
    for target, addr, before, pad in [
        ("smp_panel_due", 0x4011F704, "6500008c45f946675814", "4e714e71"),
        ("smp_panel_next", 0x4011F786, "700ab082668a", ""),
    ]:
        assert layout[target] % 2 == 0
        assert layout["c_load"] <= layout[target] < layout["c_text_end"]
        assert edits[addr]["stock"] == before
        assert edits[addr]["new"] == f"4ef9{layout[target]:08x}{pad}"
    # UART debounce, direction check, atomic drain, clamp and send are stock.
    for start, stop in [(0x4011FC2C, 0x4011FCDC), (0x4011F70E, 0x4011F786)]:
        assert all(r["va"] >= stop or r["va"] + len(r["new"]) // 2 <= start for r in edits.values())
    assert data[layout["smp_d_owner"] - layout["c_load"]] == 255


@pytest.mark.parametrize("name", ["ONESHOT", "WERP", "STRETCH", "REPITCH", "GRID", "SLICE"])
def test_sampler_reversal_failures(monkeypatch, name):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import emu_plock_detents as d
    from emulib.live_record_machine import MACHINE_TYPES

    spec = f"{name}:SRC:3"
    assert spec in d.CASES and len(d.SAMPLE_D) == 6
    assert len(d.SAMPLE_TURNS) == len(d.SAMPLE_SLOTS) == 20
    assert d.SAMPLE_SLOTS == (4, 5, 5, 5, 5, 6, 7, 9, 8, 8, 8, 8, 7, 6, 4, 5, 4, 5, 4, 5)

    def row(n, held):
        return dict(track=(4 if held else n) << 8, locks={43: n << 8} if held else {}, other=[])

    def run(held):
        return dict(spec=spec, type=MACHINE_TYPES[name], before=row(4, False),
                    packets=list(d.SAMPLE_TURNS), steps=[row(x, held) for x in d.SAMPLE_SLOTS],
                    settled=row(5, held), released=row(5, held), faults=[], halt=None)

    t, lk = run(False), run(True)
    assert d.judge_sample(t, lk, spec)["passed"]
    for original in (t, lk):
        for field in ("faults", "halt", "type", "packets", "steps", "settled", "released", "before"):
            bad = deepcopy(original)
            if field == "steps":
                bad[field][15]["other"].append(44)
            elif field == "packets":
                del bad[field][-2:]
            elif field in ("settled", "released", "before"):
                bad[field]["track"] += 1
            else:
                bad[field] = -1
            pair = (t, bad) if original is lk else (bad, lk)
            assert not d.judge_sample(*pair, spec)["passed"]
    for field in ("track", "locks"):
        bad = deepcopy(lk)
        bad["steps"][10][field] = 0
        assert not d.judge_sample(t, bad, spec)["passed"]
    for record in ({}, {43: 2049}, {43: 2048, 44: 0}):
        bad = deepcopy(lk)
        bad["steps"][10]["locks"] = record
        assert not d.judge_sample(t, bad, spec)["passed"]
