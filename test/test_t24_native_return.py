"""Offline mutation controls for the separate, short native FX-return test."""
import importlib

import pytest
from pathlib import Path


@pytest.fixture
def example(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    t = importlib.import_module("emu_t24_fx_return")
    ids = dict(build="a" * 64, section7="b" * 64, frame="c" * 64, snapshot="d" * 64)
    data = dict(ids, config="XM8F", controls=t.GFX.copy(), rows=[])
    for b in range(t.BLOCKS):
        samples = ([0xbe800000, 0x3e800000] * 32) if b >= 10 else [0] * 64
        data["rows"].append(dict(block=b, queued=0xff0 if b else 0, resets=0,
                                 received=8 * max(b - 1, 0), output=samples))

    def check():
        t.validate_report(data, build_sha256=ids["build"], section7_sha256=ids["section7"],
                          global_frame_sha256=ids["frame"], snapshot_sha256=ids["snapshot"])

    check()
    return data, check


@pytest.mark.parametrize("key", ["build", "section7", "frame", "snapshot", "config"])
def test_identities(example, key):
    data, check = example
    data[key] = "0" * 64
    with pytest.raises(ValueError):
        check()


@pytest.mark.parametrize("change", [
    lambda r: r["controls"].update(g=63),
    lambda r: r["rows"].pop(),
    lambda r: r["rows"][0].update(queued=0xff0),
    lambda r: r["rows"][1].update(received=8),
    lambda r: r["rows"][6].update(received=38),
    lambda r: r["rows"][15].update(received=88),
    lambda r: r["rows"][12].update(resets=True),
    lambda r: r["rows"][10].update(output=[0] * 64),
    lambda r: r["rows"][11].update(output=[0] * 32 + [0x3f000000] * 32),
    lambda r: r["rows"][9]["output"].__setitem__(63, 0x3f000000),
    lambda r: r["rows"][5]["output"].pop(),
    lambda r: r["rows"][7]["output"].__setitem__(7, 0x7fc00000),
    lambda r: r["rows"][11]["output"].__setitem__(0, 0xff800000),
    lambda r: r["rows"][12]["output"].__setitem__(1, True),
])
def test_reject_damage_and_loss(example, change):
    data, check = example
    change(data)
    with pytest.raises(ValueError):
        check()


def test_stuck_output(example):
    data, check = example
    for row in data["rows"][10:]:
        row["output"] = [0x3e800000] * 64
    with pytest.raises(ValueError, match="polarity"):
        check()
