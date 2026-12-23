"""Pack the VA's two inner loops (dnfw.va.program.BODIES) for the SHARC and write src/dnfw/va/kernels.json.

    python scripts/gen_va_kernels.py [--tries 4000] [--jobs 8] [--only NAME]

Off line: run it when a body changes (dnfw.va.program.kernels checks the committed packing against its body each time
it is used, so a stale one stops the build). A cheaper packing (instructions + stalls) replaces the committed one; a dearer never does.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from dnfw.va import kernel as K, program as P      # noqa: E402

OUT = ROOT / "src" / "dnfw" / "va" / "kernels.json"


def one(a):
    name, tries, seed, cycles = a
    return K.search(P.BODIES[name](), range(15), tries, seed, cycles=cycles)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tries", type=int, default=4000)
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--only")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--length", dest="cycles", action="store_false",
                    help="rank by instructions alone (the default since 2026-12-22: instructions + stalls, the chip's cost)")
    a = ap.parse_args(argv)
    have = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    for name, f in P.BODIES.items():
        if a.only not in (None, name):
            continue
        with multiprocessing.Pool(a.jobs) as pool:
            got = [g for g in pool.map(one, [(name, a.tries, a.seed + j, a.cycles) for j in range(a.jobs)]) if g]
        body = f()
        pk = K.packed(body, min(got, key=lambda g: g[1]))
        rank = (lambda q: (q["length"] + q["stalls"], q["length"])) if a.cycles else (lambda q: (q["length"], q["stalls"]))
        K.check(body, pk)
        try:
            K.check(body, have[name])
            old = rank(have[name])
        except (KeyError, AssertionError, IndexError, ValueError):
            old = None
        print(f"{name}: {sum(o.op != 'const' for o in body.ops)} operations in {pk['length']} instructions "
              f"({pk['stalls']} read the one before's result); committed {old}")
        if old is None or rank(pk) < old:
            have[name] = pk
    OUT.write_bytes((json.dumps(have) + "\n").encode())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
