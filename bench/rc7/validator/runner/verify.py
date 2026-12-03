"""Require full RC7 bench clearance and all independent matrix case records."""
import hashlib
import os
from pathlib import Path
import sys

import baseline_receipt
import verify_base
from matrix_contract import IMAGE, RUNNER, SUITES, check, digest, read, require, roster, write_atomic


def verify(results, image):
    (results / "coverage.json").unlink(missing_ok=True)
    run_id = os.environ["RUN_ID"]
    require(run_id == results.name, "Run directory differs from RUN_ID")
    added = {f"  {sid:16s} {name}\n".encode() for sid, name in SUITES.items()}
    steps = (results / "steps.txt").read_bytes()
    rows = steps.splitlines(keepends=True)
    require(all(rows.count(line) == 1 for line in added), "Incomplete expanded scheduler roster")
    base = b"".join(row for row in rows if row not in added)
    expected_base = "976777c1798045f831e39a869942f5494ce769acfd37d2ace510b6a341f75094"
    require(hashlib.sha256(base).hexdigest() == expected_base, "Original RC7 gate roster changed")
    verify_base.GATE_ROSTER_SHA256 = hashlib.sha256(steps).hexdigest()
    verify_base.REGRESSION_STEPS = verify_base.REGRESSION_STEPS.union(SUITES)
    message = verify_base.verify(results, image)
    records = read(results / "sched.json")["steps"]
    retries = []
    for sid, row in records.items():
        if row["verdict"] == "PASS":
            require(row.get("attempts") == 1, f"Inconsistent attempt count for {sid}")
            continue
        detail = read(results / "steps" / f"{sid}.json")
        attempts = detail["attempts"]
        require(row["verdict"] == detail["verdict"] == "FLAKY" and detail["step"] == sid
                and row["attempts"] == len(attempts) == 2
                and isinstance(attempts[0]["rc"], int) and attempts[0]["rc"] != 0
                and attempts[1]["rc"] == 0
                and (results / "steps" / f"{sid}.try1.log").stat().st_size > 0,
                f"Incomplete evidence for passing retry: {sid}")
        retries.append({"step": sid, "first_exit": attempts[0]["rc"]})
    receipt = read(Path(str(image) + ".gate.json"))
    base_gates = {name: status for name, status in receipt["gates"].items() if name not in SUITES.values()}
    baseline_receipt.verify({"gates": base_gates})
    counts = {sid: check(results / "matrix-evidence" / (sid + ".json"), sid, ids, run_id)
              for sid, ids in roster().items()}
    write_atomic(results / "coverage.json", {
        "schema": 1, "run_id": run_id, "firmware_sha256": IMAGE, "firmware": image.name,
        "full_gate_sha256": digest(Path(str(image) + ".gate.json")),
        "roster_sha256": digest(RUNNER / "matrix-roster.json"), "gate_groups": len(records),
        "suites": counts, "passed_on_retry": retries, "passed_cases": sum(row["passed"] for row in counts.values()),
    })
    return f"{message}; {sum(row['passed'] for row in counts.values())} matrix cases passed"


if __name__ == "__main__":
    directory, firmware = map(Path, sys.argv[1:])
    try:
        message = verify(directory, firmware)
        rc = 0
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        message, rc = f"NOT CLEARED: {exc}", 1
    (directory / "verification.log").write_text(message + "\n")
    print(message)
    sys.exit(rc)
