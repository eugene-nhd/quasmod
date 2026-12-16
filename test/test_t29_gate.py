"""Full-coverage scheduling, accounting and negative controls."""
import pathlib
import sys
import threading

import pytest


@pytest.fixture
def runner(monkeypatch):
    monkeypatch.syspath_prepend(str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
    import ship_gate
    return ship_gate


def test_weighted_plan(runner):
    p = runner.gate_parallel
    assert not set(p.ORDER) - set(runner.EMU_ID.values())
    todo = [sid for sid, _ in runner.EMU]
    env = dict(DNFW_MACHINES_JOBS="6", DNFW_LIVE_RECORD_JOBS="6", DNFW_PLOCK_DETENT_JOBS="5",
               DNFW_DTIM_JOBS="6")
    assert p.capacity(16, 31, 16) == (15, 28)
    assert p.capacity(2, 31, 16)[0] == p.capacity(16, 6, 16)[0] == 1
    for cpu, gb in ((1, 6), (4, 15), (8, 23), (15, 28)):
        report, queue, costs = p.plan(todo, runner.SIDE_STEPS, cpu, gb, env)
        assert report == [k for k in todo if k in queue]
        assert sorted(report) == sorted(queue) == sorted(costs)
        assert len(report) == len(set(report))
        assert all(slots <= cpu and ram <= gb for slots, ram in costs.values())
        if cpu == 15:
            assert costs["stroute"] == (3, 7.5)
            assert costs["slicemode"] == (3, 4.5)
            assert costs["machines"] == (6, 9)
            assert costs["plock-detents"] == (5, 7.5)
            assert costs["live-record"] == (6, 9)
            assert costs["dtim-github"] == (6, 15)
            assert p.fitting(queue, costs, 0, 100) is None
            assert p.fitting(queue, costs, 1, 1.4) is None
            assert costs[queue[p.fitting(queue, costs, 1, 1.5)]] == (1, 1.5)
        if cpu < 6:
            assert "machines" not in queue
    assert p.plan(["stload","slicefine"], runner.SIDE_STEPS, 2, 9, env)[0] == ["stload","slicefine"]


def test_route_dedup_needs_same_run_success(runner):
    p = runner.gate_parallel
    files, early = runner.TESTS, runner.ROUTE_CLICK_TESTS
    assert p.unit_files(files, early, False) == files
    rest = p.unit_files(files, early, True)
    assert set(rest).isdisjoint(early)
    assert set(rest) | set(early) == set(files) | set(early)
    assert len(files) - len(rest) == 4


def test_stereo_all_arms_return_errors_and_traps(runner, tmp_path):
    barrier = threading.Barrier(3, timeout=20)
    parent = threading.get_ident()
    def arm(i):
        barrier.wait()
        code = f'print("LOWTRAP FAIL {i}"); raise SystemExit({i})'
        return runner.run(f"probe{i}", [sys.executable, "-I", "-c", code], tmp_path)
    rows = runner.stereo_runs(arm)
    assert [row[0] for row in rows] == [0,1,2]
    assert len(runner.LOWTRAP.pop(parent)) == 3
    def fail(i):
        if i == 2:
            raise RuntimeError("right worker failed")
    with pytest.raises(RuntimeError, match="right worker failed"):
        runner.stereo_runs(fail)
