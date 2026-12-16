"""Deterministic regression against the T18 port. No external case files.

The constants describe output from an isolated checkout of a70208a. They are
not recordings of a Monomachine. Each digest covers ordered 32-bit float words,
one stream per test family. No mode here can update expected output.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from dnfw.mnm import bench, exact, gnd, rom, swave
from dnfw.perc import dsl, program as pp
from dnfw.mfx2 import mnmeqsrr as eq, program as fx
from t18_eqsrr_ref import Port, CHIP_LEVEL, DELAY_EST
from t17_gnd_ref import perturbed as bad_constant
from t17_swave_ref import perturbed as bad_table

BASE = "a70208a06d328b4dc17d60152ed296053db8a344"
GROUPS = {"ground": ("sine", "noise"), "wave": ("saw", "pulse", "ensemble", "chorus"),
          "delay": ("eq", "srr")}
VOICES = {"sine": gnd.Sin, "noise": gnd.Nois, "saw": swave.Saw, "pulse": swave.Puls,
          "ensemble": swave.EnsDry, "chorus": swave.Ens}
COUNTS = {"sine": 64, "noise": 96, "saw": 128, "pulse": 128, "ensemble": 128,
          "chorus": 32, "eq": 256, "srr": 192}
EXPECTED = {
    "sine": "dc5e60d1c2e4e655fa091da49766e0d0406118b2662065e6334fffb74124d3ca",
    "noise": "4ac571ffc9cf93c851c8426247f52d3766e536a698ff6b69b944459674a6ba1e",
    "saw": "4f8130b994b005501aae7fe79163476457db437552d6f69a8b0f8891af8a10ec",
    "pulse": "99bbe6cfc97c64c88c2fd3edd02e617b771fddc2ffe809704723c2492469b318",
    "ensemble": "8828ac7103b116da02a6a94faaeaa0dbab05e35a8de8c26cc17213831f687296",
    "chorus": "82bb11b1f6fbadca1567aef7b7464de98ace56a46177f5879e2a257149c9c37a",
    "eq": "0a66e344678564ebec7cebe34698af6bbdd71a23adc1dafb73c917e61c35b644",
    "srr": "b667be70d3a6c6546fc1f46575cd3e43caeef2dea753dcf466894cf90c17526f",
}
PITCH = (0, 1, 2047, 2048, 4096, 6144, 8192, 10240, 11264, 12288, 16384, 18432,
         20480, 21504, 22527, 22528)


def require(value, what):
    if not value:
        raise ValueError(what)


def waveform(name, i):
    cls = VOICES[name]
    b = bench.Bench(cls)
    peak = 0
    raw = bytearray()
    n = 128 if name == "chorus" else 16
    for j in range(n):
        epoch = j * 4 // n
        knobs = list(cls.DEFAULTS)
        if epoch:
            for k in range(7):
                knobs[k] = (i * (2*k+1) + 41*k + 29*epoch) % 128
            if name == "chorus":
                knobs[5] = 127
        pitch = PITCH[i % len(PITCH)] if epoch < 2 else (173*i + 4597*epoch) % 22529
        block = b.block(exact.increment(pitch), pitch, knobs, j in (0, n//2))
        require(len(block) == 16 and all(math.isfinite(z) for z in block), (name, i, j))
        raw.extend(struct.pack("<16f", *block))
        peak = max(peak, b.steps)
    return bytes(raw), peak


@lru_cache(maxsize=2)
def tables(rate):
    return tuple(eq.tables(rom.words, rate))


def delay(name, i, corrupt=False):
    rate = eq.MNM_RATE if i % 2 == 0 else 48000
    words = tables(rate)
    if corrupt:
        words = list(words)
        if name == "eq":
            offset = eq.EQ_OFF + 2 * int(64 * 1199 / 128)
            words[offset] = dsl.f32(words[offset] + 1e-3)
        else:
            offset = eq.SR_OFF + 2 * 64
            words[offset] = dsl.f32(words[offset] * (1 + 1e-4))
    port = Port(words)
    state = i + 2001
    peak = 0
    raw = bytearray()
    for j in range(16):
        noise = []
        for _ in range(32):
            state = (1664525*state + 1013904223) & 0xffffffff
            noise.append(((state >> 8) - 8388608) / 33554432.0)
        if j == 0:
            noise[0], noise[16] = .5, -.25
        if name == "eq":
            # The first 128 cases visit every frequency at maximum boost.
            f = i % 128
            gain = 127 if i < 128 else (i + 37*(j//4)) % 128
            knob = 0
        else:
            f, gain = 64, 63
            knob = i if i < 128 else (2*i + 57*(j//4)) % 128
        (left, right), steps = port.block(float(f), float(gain), knob, noise[:16], noise[16:])
        bound = eq.XMAX * CHIP_LEVEL * (1 + 2**-22)
        require(len(left) == len(right) == 16 and all(math.isfinite(x) and abs(x) <= bound
                for x in left+right), (name, i, j, "range"))
        raw.extend(struct.pack("<32f", *(left+right)))
        peak = max(peak, steps)
    return bytes(raw), peak


def control(name):
    if name in ("sine", "noise"):
        original = rom.gnd_words
        clean = waveform(name, 14)[0]
        try:
            rom.gnd_words = bad_constant("sin-x" if name == "sine" else "nois-coef")
            wrong = waveform(name, 14)[0]
        finally:
            rom.gnd_words = original
        restored = waveform(name, 14)[0]
    elif name in ("saw", "ensemble"):
        original = bench.table_mem
        clean = waveform(name, 7)[0]
        try:
            bench.table_mem = bad_table("kernel-every-word" if name == "saw" else "dc-row0")
            wrong = waveform(name, 7)[0]
        finally:
            bench.table_mem = original
        restored = waveform(name, 7)[0]
    elif name in ("eq", "srr"):
        clean = delay(name, 64)[0]
        wrong = delay(name, 64, True)[0]
        restored = delay(name, 64)[0]
    else:
        # Moving the controls and pitch must change the output.
        clean, wrong, restored = (waveform(name, i)[0] for i in (7, 8, 7))
    return clean != wrong and restored == clean


def part(job):
    name, start, end = job
    hits = len(dsl.LOOP_GUARD_HITS)
    fn = waveform if name in VOICES else delay
    raw = bytearray()
    peak = 0
    for i in range(start, end):
        block, steps = fn(name, i)
        raw.extend(block)
        peak = max(peak, steps)
    return name, bytes(raw), peak, len(dsl.LOOP_GUARD_HITS)-hits


def measure(group):
    require(__debug__ and rom.available() and swave.STRICT, "Missing OS or disabled assertions")
    bench.table_mem(bench.layout())
    jobs = [(n, i, min(i+8, COUNTS[n])) for n in GROUPS[group] for i in range(0, COUNTS[n], 8)]
    workers = min(8, max(1, int(os.getenv("DNFW_UNIT_JOBS", "2")))) if group == "wave" else 1
    if workers > 1:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            pieces = list(pool.map(part, jobs))
    else:
        pieces = list(map(part, jobs))
    results = {}
    for name in GROUPS[group]:
        parts = [p for p in pieces if p[0] == name]
        stream = b"".join(p[1] for p in parts)
        peak = max(p[2] for p in parts)
        budget = pp.MNM_COST[VOICES[name].NAME] if name in VOICES else fx.EST[fx.MDLY] - DELAY_EST
        changes = len(dsl.LOOP_GUARD_HITS)
        caught = control(name)
        hits = sum(p[3] for p in parts) + len(dsl.LOOP_GUARD_HITS) - changes
        words = (2048 if name == "chorus" else 256 if name in VOICES else 512) * COUNTS[name]
        require(len(stream)==words*4 and any(stream), name+" output length or silence")
        results[name] = dict(cases=COUNTS[name], words=words, peak_steps=peak, step_budget=budget,
                             loop_guards=hits, control=caught, sha256=hashlib.sha256(stream).hexdigest())
    return results


def verify(group, results):
    require(set(results)==set(GROUPS[group]), "Incomplete group")
    for name, r in results.items():
        n = 2048 if name == "chorus" else 256 if name in VOICES else 512
        require(r["words"] == n * COUNTS[name], name+" incomplete word count")
        budget = pp.MNM_COST[VOICES[name].NAME] if name in VOICES else fx.EST[fx.MDLY] - DELAY_EST
        require(r["step_budget"] == budget, name+" reporting a different budget")
        require(r["cases"]==COUNTS[name] and r["sha256"]==EXPECTED[name], name+" output changed")
        require(r["control"] is True and r["loop_guards"]==0, name+" control or loop guard")
        require(0 < 2*r["peak_steps"] <= r["step_budget"], name+" exceeds its cycle estimate")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=GROUPS)
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args()
    start = time.monotonic()
    r = measure(args.group)
    record = dict(group=args.group, baseline=BASE, original_chip_capture=False, results=r,
                  seconds=round(time.monotonic()-start, 2), passed=False)
    try:
        verify(args.group, r)
        record["passed"] = True
    finally:
        args.json.write_text(json.dumps(record, indent=2)+"\n")
    for name, v in r.items():
        print(f"ok {name}: {v['cases']} cases, {v['words']} output words, controls and budget passed")
    print(f"T18 {args.group} regression: PASS")


if __name__ == "__main__":
    main()
