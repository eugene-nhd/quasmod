"""Compiled descriptor and negative controls for FX SRC shared LEVEL."""
import json
from pathlib import Path
import runpy
import struct

import pytest

from dnfw.waverider import pages

ROOT = Path(__file__).resolve().parents[1]
FX = runpy.run_path(str(ROOT / "scripts/emu_fx_level.py"))


def test_compiled_fx_page_has_only_level():
    spec = json.loads((ROOT / "src/dnfw/mods/waverider_code.json").read_bytes())
    blob = bytes.fromhex(spec["chunk"]["code"])
    tail = struct.pack(">9I", *([0] * 8), 10)
    offsets = [i for i in range(8, len(blob) - 35, 2) if blob[i:i + 36] == tail]
    assert len(offsets) == 1
    start = offsets[0] - 8
    pointers = struct.unpack_from(">2I", blob, start)
    for ptr, text in zip(pointers, (b"FX", b"THRU")):
        at = ptr - pages.LOAD
        assert 12 <= at < len(blob)
        assert blob[at:at + len(text) + 1] == text + b"\0"
        assert struct.unpack_from(">IIi", blob, at - 12) == (len(text), len(text), -1)
    assert struct.pack(">I", pages.LOAD + start) in blob[:start]
    assert pages.TRACK_LEVEL_ID == 10


def trace():
    levels = [100, 100, 100, 98, 96, 94, 92, 94, 94, 96, 98, 100, 102]
    return dict(image="sample", faults=[], halt=None, descriptor=[0] * 8 + [10], extra_page_empty=True,
                inert=list(range(8)), events=[[9, d] for d in FX["DELTAS"]],
                oled=[[FX["FX_BADGE"], n] for n in (40, 36, 40)],
                levels=[dict(ui=x << 8, frame=(x << 8) - 4, voice=0, track=1, type=21, slots="unchanged")
                        for x in levels])


def test_rejects_obscured_thru_or_stale_meter():
    report = trace()
    # T25 captured at the same level with track 1 feeding FX track 2.
    report["oled"][0][0] = "326a979863bc7d0fcdeea0a083d432b8af17b3627d979f2db95c92e4c4480696"
    assert not FX["qualifies"](report, "sample")
    report = trace()
    report["oled"][1][1] = 40
    assert not FX["qualifies"](report, "sample")
    report = trace()
    del report["oled"]
    assert not FX["qualifies"](report, "sample")


def test_requires_image_and_trajectory():
    report = trace()
    assert FX["qualifies"](report, "sample")
    assert not FX["qualifies"](report, "wrong")
    report["levels"][6]["frame"] = 25600
    assert not FX["qualifies"](report, "sample")


@pytest.mark.parametrize("key,bad", [
    ("ui", 25600), ("frame", 1000), ("voice", 1), ("track", 3), ("type", 0), ("slots", "moved"),
])
def test_wrong_receiver_or_unchanged_level_cannot_pass(key, bad):
    report = trace()
    report["levels"][6][key] = bad
    assert not FX["qualifies"](report, "sample")


@pytest.mark.parametrize("key,bad", [
    ("descriptor", [0] * 9), ("descriptor", [1] * 8 + [10]), ("extra_page_empty", False),
    ("events", []), ("inert", list(range(7))), ("levels", []), ("faults", ["trap"]), ("halt", "stopped"),
])
def test_rejects_broken_controls_or_short_run(key, bad):
    report = trace()
    report[key] = bad
    assert not FX["qualifies"](report, "sample")
