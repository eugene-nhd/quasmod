"""0.648-t17: GND-SIN and GND-NOIS (dnfw.mnm.gnd) against the Monomachine, every case, word for word.

The golden runs are the Monomachine OS 1.32B DSP code's own output on 43 SIN and 67 NOIS cases, made by its
emulator outside this repository (dnfw.mnm.bench.GOLDEN, GNDSIN.json and GNDNOIS.json; the firmware is Elektron's,
so neither file is ever in the repository). This step requires both, by their SHA-256, so a missing or other file
is a failure and not a skip.

1. The DN2 port (the DSL in run mode, the program the SHARC runs: the gate's SHARC step holds the two equal) on
   every case: every output word the Monomachine's (no tolerance), and no loop guard hit.
2. Negative controls, which this check must catch: one of NOIS's filter coefficients one LSB off, and SIN's
   phase increment constant one LSB off (both read from the owner's Monomachine OS, dnfw.mnm.rom.gnd_words).
3. The model's steps a 16-frame half, the most on any case, within the voice's MNM_COST (dnfw.perc.program).

    python3 scripts/t17_gnd_ref.py [--json OUT]   exit 0 when every check holds
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dnfw.mnm import bench, gnd, rom        # noqa: E402
from dnfw.perc import dsl                   # noqa: E402
from dnfw.perc import program as PP         # noqa: E402

# the golden runs this step was made against (their SHA-256, not their contents)
GOLDENS = {"GNDSIN": ("25b281115ef7cb0f768c8cf9d8134e67b5f15e31b7c23af6d71a26df5743c7b9", gnd.Sin, 43),
           "GNDNOIS": ("cdfa8105fe730be89c66c30bada94782c48df099927c0eb8aa739eadd0421cf5", gnd.Nois, 67)}


def run(M, cases) -> dict:
    bad, worst, steps = [], 200.0, 0
    hits0 = len(dsl.LOOP_GUARD_HITS)
    for c in cases:
        ours, theirs = bench.run_case(M, c)
        if len(ours) != len(theirs) or ours != theirs:
            k = next((i for i, (x, y) in enumerate(zip(ours, theirs)) if x != y), min(len(ours), len(theirs)))
            bad.append(f"{c['name']} (first word {k})")
        worst = min(worst, bench.compare(ours, theirs)["snr_db"])
        b = bench.Bench(M)
        b.block(c["A"][0], c["F"][0], c["events"][0][1])
        steps = max(steps, b.steps)
    return {"cases": len(cases), "differ": bad, "worst_snr_db": round(worst, 1), "steps_a_half": steps,
            "loop_guard_hits": len(dsl.LOOP_GUARD_HITS) - hits0}


def perturbed(which: str):
    """rom.gnd_words with one constant one LSB off (a negative control)"""
    real = rom.gnd_words()
    x, coefs, gin, gfb = real
    if which == "nois-coef":
        coefs = (coefs[0] ^ 1,) + tuple(coefs[1:])
    elif which == "sin-x":
        x = x ^ 1
    return lambda: (x, coefs, gin, gfb)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", type=pathlib.Path, default=None)
    a = ap.parse_args(argv)
    if not rom.available():
        print("FAIL  the owner's Monomachine OS is not here (dnfw.mnm.rom): cannot run")
        return 1
    checks, report, t0 = {}, {}, time.time()
    golden = {}
    for name, (sha, M, n) in GOLDENS.items():
        path = bench.GOLDEN / f"{name}.json"
        have = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        checks[f"{name}.json is the golden run this step was made against ({sha[:16]}...)"] = have == sha
        if have == sha:
            golden[name] = bench.golden(name)["cases"]
            checks[f"{name}: {n} cases"] = len(golden[name]) == n
    if len(golden) != len(GOLDENS):
        for k, v in checks.items():
            print(("ok    " if v else "FAIL  ") + k)
        print("\n  gnd reference: FAIL (the golden runs are missing or not these: run the T17 runner's golden step)")
        return 1
    for name, (_sha, M, n) in GOLDENS.items():
        r = run(M, golden[name])
        report[name] = r
        cost = PP.MNM_COST[M.NAME]
        checks[f"{M.NAME}: all {r['cases']} cases word for word the Monomachine's ({len(r['differ'])} differ; "
               f"worst SNR {r['worst_snr_db']} dB)"] = r["cases"] == n and not r["differ"]
        checks[f"{M.NAME}: no loop guard hit ({r['loop_guard_hits']})"] = r["loop_guard_hits"] == 0
        checks[f"{M.NAME}: its model's most steps a half, {r['steps_a_half']}, x 2 halves within MNM_COST {cost}"] = \
            0 < 2 * r["steps_a_half"] <= cost
    # the negative controls: the same check, a constant one LSB off, must find differences
    real = rom.gnd_words
    try:
        for which, name in (("nois-coef", "GNDNOIS"), ("sin-x", "GNDSIN")):
            rom.gnd_words = perturbed(which)
            gnd.rom.gnd_words = rom.gnd_words
            M = GOLDENS[name][1]
            r = run(M, golden[name][:12])
            report[f"control_{which}"] = {"cases": r["cases"], "differ": len(r["differ"])}
            checks[f"control: {which} one LSB off is caught ({len(r['differ'])} of {r['cases']} cases differ)"] = \
                len(r["differ"]) > 0
    finally:
        rom.gnd_words = real
        gnd.rom.gnd_words = real
    r = run(gnd.Sin, golden["GNDSIN"][:3])
    checks["the real constants are back after the controls"] = not r["differ"]
    for k, v in checks.items():
        print(("ok    " if v else "FAIL  ") + k)
    ok = all(checks.values())
    report["checks"] = checks
    report["wall_s"] = round(time.time() - t0)
    if a.json:
        a.json.write_text(json.dumps(report, indent=1))
    print(f"\n  gnd reference: {'PASS' if ok else 'FAIL'} ({report['wall_s']} s)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
