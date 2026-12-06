"""Compare saved DCUT LP and legacy-delay audio with the immutable T6 baseline."""
from __future__ import annotations
import argparse
import hashlib
import json
import pathlib
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("record", "check"))
    parser.add_argument("reference", type=pathlib.Path)
    parser.add_argument("--source", type=pathlib.Path, default=pathlib.Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    sys.path[:0] = [str(args.source), str(args.source / "src")]
    import numpy as np
    from test.test_v0647_bug08_delay import render
    from dnfw.mfx2 import program as P
    cases = [(P.MCHN2, cut, q) for cut in (0, 1, 32, 60, 80, 96, 126, 127) for q in (0, 64, 127)]
    cases += [(P.MCHN, 127, 0), (P.MDLY, 127, 0)]
    result = {}
    for kind, cut, q in cases:
        data, _ = render(kind, 32, cut, q, impulse=(0.0125, -0.009), feedback=32)
        if not np.isfinite(data).all():
            raise RuntimeError(f"non-finite delay output: {kind}/{cut}/{q}")
        result[f"{kind}/{cut}/{q}"] = hashlib.sha256(np.asarray(data, dtype="<f4").tobytes()).hexdigest()
    if args.mode == "record":
        args.reference.write_text(json.dumps({"source_commit": "82552809ee742d3eed5ab9943bd0e02f8f53839d", "cases": result}, indent=2) + "\n")
        print(f"Recorded {len(result)} T6 delay references")
        return 0
    expected = json.loads(args.reference.read_text())["cases"]
    bad = sorted(k for k in set(expected) | set(result) if expected.get(k) != result.get(k))
    print(f"{'FAIL' if bad else 'PASS'}: {len(result)} saved-delay renders; {len(bad)} differ", bad)
    return int(bool(bad))


if __name__ == "__main__":
    raise SystemExit(main())
