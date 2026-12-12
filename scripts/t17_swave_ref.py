"""0.648-t17: SWAVE-SAW, SWAVE-PULS and SWAVE-ENS (dnfw.mnm.swave) against the Monomachine, every case, word for word.

The golden runs are the Monomachine OS 1.32B DSP code's own output, made by its emulator outside this repository
(dnfw.mnm.bench.GOLDEN; the firmware is Elektron's, so no file is ever in the repository): SWSAW (103 cases), SWPULS
(117), SWENS (114: ENS without its chorus), each its machine's cases and its cases at the DN2's pitch extremes (F 0 to
0x5800), and SWENSCHR (24: ENS with its chorus, the chorus's left output, up to 160 blocks a case). This step requires
all four, by their SHA-256, so a missing or other file is a failure and not a skip.

1. The DN2 port (the DSL in run mode, the program the SHARC runs: the gate's SHARC step holds the two equal) on every
   case: every output word the Monomachine's (no tolerance), no run-mode assert (the periods, the phases, the ring
   words under full scale) and no loop guard hit.
2. Negative controls, which this check must catch: the DC filter's table row 0 one LSB off (ENS reads it every block),
   and the step kernel's words each one LSB off (both read from the owner's Monomachine OS, dnfw.mnm.rom; one word
   alone one LSB off moves a step's add by under half an LSB, which the Monomachine's floors mostly hide).
3. The model's steps a 16-frame block (each a render of its own: the render's set-up every block), the most on any
   case, x 2 within the voice's MNM_COST (dnfw.perc.program).

    python3 scripts/t17_swave_ref.py [--json OUT]   exit 0 when every check holds
"""
from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing as mp
import os
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dnfw.mnm import bench, rom, swave      # noqa: E402
from dnfw.perc import dsl                   # noqa: E402
from dnfw.perc import program as PP         # noqa: E402
from dnfw.perc.dsl import bits, flt         # noqa: E402

# the golden runs this step was made against (their SHA-256, not their contents)
GOLDENS = {"SWSAW": ("a238061c517f681c575988d757fbee8220c98274e66f425712a120044e6c6ea1", "Saw", 103),
           "SWPULS": ("c7433f73aadf716fb75ede7a9278bc3b4b73b1672e5bc44b2e9fb2913068a289", "Puls", 117),
           "SWENS": ("bd884b49c675c79f4eddaf6ff474c6a846ac0c327ab840dc3572db312d459041", "EnsDry", 114),
           "SWENSCHR": ("a3e3ac26247b223a8c951f8c86db528889856d8f3694c0fafce66e37781cd562", "Ens", 24)}


def one(job):
    """a case in run mode: (name, None or the first difference, loop guard hits, the most steps a block)"""
    cls, c = job
    M = getattr(swave, cls)
    hits0 = len(dsl.LOOP_GUARD_HITS)
    steps = 0
    try:
        ev = {e[0]: e for e in c["events"]}
        b = bench.Bench(M)
        ours = []
        for k in range(c["nblocks"]):
            if k in ev:
                _, knobs, _note, trig = ev[k]
                ours += b.block(c["A"][k], c["F"][k], knobs, trig)
            else:
                ours += b.block(c["A"][k], c["F"][k])
            steps = max(steps, b.steps)
    except AssertionError as e:
        return c["name"], f"run-mode assert: {e}", len(dsl.LOOP_GUARD_HITS) - hits0, steps
    theirs = c["out"]
    diff = None
    if ours != theirs:
        k = next((i for i, (x, y) in enumerate(zip(ours, theirs)) if x != y), min(len(ours), len(theirs)))
        diff = f"first word {k}"
    return c["name"], diff, len(dsl.LOOP_GUARD_HITS) - hits0, steps


def run(cls: str, cases, pool=None) -> dict:
    jobs = [(cls, c) for c in cases]
    res = pool.map(one, jobs, chunksize=1) if pool else [one(j) for j in jobs]
    return {"cases": len(res), "differ": [f"{n} ({d})" for n, d, _h, _s in res if d],
            "loop_guard_hits": sum(h for _n, _d, h, _s in res), "steps_a_block": max(s for *_x, s in res)}


def perturbed(which: str):
    """bench.table_mem with table words one LSB off (a negative control)"""
    real = bench.table_mem

    def tm(L):
        t = dict(real(L))
        at = [L.SW["dc"]] if which == "dc-row0" else [L.VO["blit"] + 4 * k for k in range(swave.K_WORDS)]
        for a in at:
            t[a] = bits((round(flt(t[a]) * 2 ** 23) + 1) * 2.0 ** -23)
        return t
    return tm


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", type=pathlib.Path, default=None)
    a = ap.parse_args(argv)
    if not rom.available():
        print("FAIL  the owner's Monomachine OS is not here (dnfw.mnm.rom): cannot run")
        return 1
    checks, report, t0 = {}, {}, time.time()
    golden = {}
    for name, (sha, _cls, n) in GOLDENS.items():
        path = bench.GOLDEN / f"{name}.json"
        have = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        checks[f"{name}.json is the golden run this step was made against ({sha[:16]}...)"] = have == sha
        if have == sha:
            golden[name] = bench.golden(name)["cases"]
            checks[f"{name}: {n} cases"] = len(golden[name]) == n
    if len(golden) != len(GOLDENS):
        for k, v in checks.items():
            print(("ok    " if v else "FAIL  ") + k)
        print("\n  swave reference: FAIL (the golden runs are missing or not these: run the T17 runner's golden step)")
        return 1
    bench.table_mem(bench.layout())                  # the tables once, before the workers fork
    with mp.Pool(max(1, min(8, (os.cpu_count() or 2) - 1))) as pool:
        for name, (_sha, cls, n) in GOLDENS.items():
            r = run(cls, golden[name], pool)
            report[name] = r
            M = getattr(swave, cls)
            cost = PP.MNM_COST[M.NAME]
            what = "ENS with its chorus" if name == "SWENSCHR" else M.NAME
            checks[f"{what}: all {r['cases']} cases word for word the Monomachine's ({len(r['differ'])} differ)"] = \
                r["cases"] == n and not r["differ"]
            checks[f"{what}: no loop guard hit ({r['loop_guard_hits']})"] = r["loop_guard_hits"] == 0
            checks[f"{what}: its model's most steps a block, {r['steps_a_block']}, x 2 within MNM_COST {cost}"] = \
                0 < 2 * r["steps_a_block"] <= cost
    # the negative controls: the same check, a table word one LSB off, must find differences
    real = bench.table_mem
    try:
        for which, name in (("dc-row0", "SWENS"), ("kernel-every-word", "SWSAW")):
            bench.table_mem = perturbed(which)
            r = run(GOLDENS[name][1], golden[name][:8])
            report[f"control_{which}"] = {"cases": r["cases"], "differ": len(r["differ"])}
            checks[f"control: {which} one LSB off is caught ({len(r['differ'])} of {r['cases']} cases differ)"] = \
                len(r["differ"]) > 0
    finally:
        bench.table_mem = real
    r = run("Saw", golden["SWSAW"][:3])
    checks["the real tables are back after the controls"] = not r["differ"]
    for k, v in checks.items():
        print(("ok    " if v else "FAIL  ") + k)
    ok = all(checks.values())
    report["checks"] = checks
    report["wall_s"] = round(time.time() - t0)
    if a.json:
        a.json.write_text(json.dumps(report, indent=1))
    print(f"\n  swave reference: {'PASS' if ok else 'FAIL'} ({report['wall_s']} s)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
