"""Check wrong delivery, corrupt values and stale data even at a safe clock."""
import copy
import importlib
from pathlib import Path

import pytest


@pytest.fixture
def checker(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("emu_fx_load").check_xm8f_transfers


def fixture():
    frames = [dict(queued=0xff0 if b else 0, accepted=max(0, b-1)*8, resets=0,
                   source=0.012, inputs=[0.25]*8) for b in range(16)]
    return {"transfers": {"timed": frames, "untimed": copy.deepcopy(frames)}}


def test_all_sends_and_counter_wrap(checker):
    c = fixture()
    for row in c["transfers"]["timed"]:
        row["accepted"] = (row["accepted"] + 0xfffffff0) & 0xffffffff
    assert all(checker(c, 16).values())
    assert not all(checker(c, 96).values())
    assert not all(checker({}, 16).values())


@pytest.mark.parametrize("clock", ["timed", "untimed"])
@pytest.mark.parametrize("change", [
    lambda r: r.pop(),
    lambda r: r[0].update(queued=0xff0),
    lambda r: r[4].update(queued=0),
    lambda r: r[12].update(accepted=87),
    lambda r: r[15].update(resets=1),
    lambda r: r[2].update(source=0.0),
    lambda r: r[3].update(accepted=True),
    lambda r: r[7]["inputs"].pop(),
    lambda r: r[9]["inputs"].__setitem__(2, 64.0),
    lambda r: r[5]["inputs"].__setitem__(4, float("nan")),
    lambda r: r[5]["inputs"].__setitem__(4, float("inf")),
    lambda r: r[5]["inputs"].__setitem__(0, 0.0),
])
def test_missing_or_invalid_transfer(checker, clock, change):
    c = fixture()
    change(c["transfers"][clock])
    assert not all(checker(c, 16).values())
