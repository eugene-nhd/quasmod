"""FX-DYNAMIX's reference cases: one fixed list, written before anything is compared.

Each case: knob events (block -> 8 knobs: ATK REL THRS MIX RAT GAIN RMS INP, 0..127) and an input
recipe, rendered here to 24-bit stereo words (44.1 kHz, 16 frames a block). Pure Python (math and
random, seeded), so the same words come out anywhere.

    python3 -I dyncases.py SPEC.txt CASES.json
"""
from __future__ import annotations

import json
import math
import random
import sys

DEF = [64, 64, 64, 127, 0, 0, 0, 64]          # the machine's defaults (its record in OS 1.32B)
SR = 44100.0
NAMES = ("ATK", "REL", "THRS", "MIX", "RAT", "GAIN", "RMS", "INP")


def db(x: float) -> float:
    return 10 ** (x / 20)


def w24(v: float) -> int:
    v = max(-0x800000, min(0x7FFFFF, int(math.floor(v * 0x800000 + 0.5))))
    return v & 0xFFFFFF


def render(sig: dict, nblocks: int) -> list[int]:
    """-> 32 * nblocks words, L R interleaved."""
    n = 16 * nblocks
    kind = sig["kind"]
    rng = random.Random(sig.get("seed", 1))
    out = []
    env = None
    if "steps" in sig:                            # [(from_block, dB), ...] on the level
        env = sorted(sig["steps"])
    for i in range(n):
        lev = db(sig.get("db", -6.0))
        if env:
            b = i // 16
            for fb, d in env:
                if b >= fb:
                    lev = db(d)
        if kind == "sine":
            ph = 2 * math.pi * sig["hz"] * i / SR
            l = math.sin(ph)
            r = math.sin(ph + sig.get("rphase", 0.0))
        elif kind == "noise":
            l = rng.uniform(-1, 1)
            r = rng.uniform(-1, 1) if sig.get("stereo") else l
        elif kind == "square":
            l = r = 1.0 if (i // int(sig.get("half", 50))) % 2 == 0 else -1.0
        elif kind == "sweep":                     # log sweep 20 Hz -> 20 kHz over the case
            t = i / SR
            T = n / SR
            k = math.log(1000.0)
            ph = 2 * math.pi * 20 * T / k * (math.exp(k * t / T) - 1)
            l = r = math.sin(ph)
        elif kind == "clicks":
            l = r = 1.0 if i % int(sig.get("every", 997)) == 0 else 0.0
        elif kind == "silence":
            l = r = 0.0
        else:
            raise ValueError(kind)
        rl = sig.get("rdb")                       # R's own level offset (stereo linking)
        out += [w24(l * lev), w24(r * lev * (db(rl) if rl is not None else 1.0))]
    return out


def cases() -> list[dict]:
    cs = []

    def add(name, sig, nblocks, knobs):
        cs.append({"name": name, "sig": sig, "nblocks": nblocks, "knobs": knobs})

    sine = {"kind": "sine", "hz": 440.0}
    steps = {"kind": "sine", "hz": 220.0, "steps": [(0, -40.0), (60, 0.0), (180, -40.0)]}
    # A. the defaults (a unity path, its fade-in from a gain state of 0) on several inputs
    for nm, sig in (("sine-6", dict(sine, db=-6.0)), ("sine-30", dict(sine, db=-30.0)),
                    ("noise-12", {"kind": "noise", "db": -12.0, "seed": 11, "stereo": True}),
                    ("silence", {"kind": "silence"}), ("square0", {"kind": "square", "db": 0.0}),
                    ("sweep-6", {"kind": "sweep", "db": -6.0}), ("clicks", {"kind": "clicks", "db": 0.0})):
        add(f"def-{nm}", sig, 200, {0: DEF})
    # B. one knob at a time, the others at a compressing base (RAT 96), on level steps
    base = [64, 64, 64, 127, 96, 0, 0, 64]
    vals = (0, 1, 16, 32, 48, 63, 64, 65, 80, 96, 112, 126, 127)
    for k in range(8):
        for v in vals:
            kn = list(base)
            kn[k] = v
            add(f"knob-{NAMES[k]}-{v}", steps, 300, {0: kn})
    # C. knobs moved mid-run (each jump at block 100 and back at 200)
    for k in range(8):
        for v in (0, 127):
            kn = list(base)
            kn2 = list(base)
            kn2[k] = v
            add(f"jump-{NAMES[k]}-{v}", {"kind": "noise", "db": -10.0, "seed": 20 + k, "stereo": True},
                300, {0: kn, 100: kn2, 200: kn})
    # D. stereo linking: one side 30 dB under the other, both ways
    for side, rdb in (("L", -30.0), ("R", 30.0)):
        add(f"link-{side}", {"kind": "sine", "hz": 330.0, "db": -20.0 if side == "R" else -3.0,
                             "rdb": rdb, "rphase": 1.0}, 200, {0: [16, 64, 32, 127, 112, 32, 0, 64]})
    # E. long: slowest attack, release and smoothing on level steps
    for nm, kn in (("atk127", [127, 64, 64, 127, 112, 0, 0, 64]), ("rel127", [0, 127, 64, 127, 112, 0, 0, 64]),
                   ("rms127", [32, 64, 64, 127, 112, 0, 127, 64])):
        add(f"long-{nm}", {"kind": "sine", "hz": 110.0, "steps": [(0, -50.0), (300, 0.0), (1000, -50.0)]},
            2000, {0: kn})
    # F. extremes: input drive into clipping, full make-up, dry only, hardest settings
    for nm, sig, kn in (
            ("inp127-full", {"kind": "square", "db": 0.0}, [64, 64, 64, 127, 0, 0, 0, 127]),
            ("gain127", dict(sine, db=-20.0), [0, 0, 127, 127, 127, 127, 0, 64]),
            ("gain127-loud", dict(sine, db=0.0), [0, 0, 64, 127, 0, 127, 0, 64]),
            ("mix0", {"kind": "noise", "db": -6.0, "seed": 5}, [64, 64, 0, 0, 127, 64, 0, 64]),
            ("all0", {"kind": "noise", "db": -6.0, "seed": 6}, [0] * 8),
            ("all127", {"kind": "noise", "db": -6.0, "seed": 7}, [127] * 8),
            ("thrs0-rat127", dict(steps), [0, 0, 0, 127, 127, 64, 0, 64]),
            ("inp0", dict(sine, db=0.0), [64, 64, 64, 127, 64, 0, 0, 0])):
        add(f"ext-{nm}", sig, 300, {0: kn})
    # G. fixed-seed random knobs and inputs, with a knob change halfway
    rng = random.Random(1989)
    kinds = ("sine", "noise", "square", "sweep", "steps")
    for i in range(40):
        kind = kinds[i % len(kinds)]
        if kind == "sine":
            sig = {"kind": "sine", "hz": rng.choice((55.0, 440.0, 1000.0, 5000.0, 12000.0)), "db": rng.uniform(-60, 0),
                   "rphase": rng.uniform(0, 3), "rdb": rng.uniform(-12, 12)}
        elif kind == "noise":
            sig = {"kind": "noise", "db": rng.uniform(-50, 0), "seed": 100 + i, "stereo": rng.random() < 0.5}
        elif kind == "square":
            sig = {"kind": "square", "db": rng.uniform(-40, 0), "half": rng.choice((10, 50, 200))}
        elif kind == "sweep":
            sig = {"kind": "sweep", "db": rng.uniform(-40, 0)}
        else:
            sig = {"kind": "sine", "hz": 150.0, "steps": [(0, rng.uniform(-70, -20)), (80, rng.uniform(-20, 0)),
                                                          (160, rng.uniform(-70, -10))]}
        k1 = [rng.randrange(128) for _ in range(8)]
        k2 = [rng.randrange(128) for _ in range(8)]
        add(f"rand-{i:02d}", sig, 240, {0: k1, 120: k2})
    return cs


def main() -> None:
    cs = cases()
    with open(sys.argv[1], "w") as f:
        for c in cs:
            f.write(f"case {c['name']} 16 {c['nblocks']}\n")
            for b, kn in sorted(c["knobs"].items()):
                f.write(f"k {b} " + " ".join(str(v) for v in kn) + "\n")
            words = render(c["sig"], c["nblocks"])
            for b in range(c["nblocks"]):
                f.write(f"in {b} " + " ".join(f"{w:06x}" for w in words[32 * b:32 * b + 32]) + "\n")
            f.write("end\n")
    json.dump([{**c, "knobs": {str(b): kn for b, kn in c["knobs"].items()}} for c in cs],
              open(sys.argv[2], "w"), indent=0)
    print(f"{len(cs)} cases, {sum(c['nblocks'] for c in cs)} blocks")


if __name__ == "__main__":
    main()
