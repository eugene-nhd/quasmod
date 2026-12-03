"""Check that every contracted scenario produced a passing record on this RC7 run."""
import hashlib
import json
import os
from pathlib import Path

RUNNER = Path(__file__).resolve().parent
IMAGE = "f00ae5e8585a05d0586bc3353abdf55532ff796f7848cfdbe750f0ab49a358f9"
ROSTER_DIGEST = "dd9fa64670a8a8a312b08e41c683e848dd2b8c7d895283ab041a7ef3696fce59"  # replaced with the frozen roster digest during packaging
SUITES = {
    "matrix-fx-routing": "Ordered insert effects and track routing (SHARC)",
    "matrix-machines-menus": "Directed machine changes and panel navigation (ColdFire)",
    "matrix-mix-controls": "Mixer and effect control combinations (ColdFire)",
}


def require(value, message):
    if not value:
        raise ValueError(message)


def unique(pairs):
    mapping = {}
    for key, value in pairs:
        require(key not in mapping, f"Duplicate JSON key {key}")
        mapping[key] = value
    return mapping


def read(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def roster():
    path = RUNNER / "matrix-roster.json"
    if ROSTER_DIGEST is not None:
        require(digest(path) == ROSTER_DIGEST, "Matrix roster digest mismatch")
    result = read(path)
    require(result.keys() == SUITES.keys(), "Wrong matrix suite roster")
    for suite, ids in result.items():
        require(isinstance(ids, list) and ids and len(set(ids)) == len(ids)
                and all(isinstance(i, str) and i for i in ids), f"Invalid roster for {suite}")
    return result


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(path, suite, expected, run_id):
    report = read(path)
    require(report.get("schema") == 1 and report.get("suite") == suite, f"Wrong report for {suite}")
    require(report.get("firmware_sha256") == IMAGE and report.get("run_id") == run_id,
            f"Image or run mismatch for {suite}")
    cases = report.get("cases")
    require(isinstance(cases, dict), f"Missing case records for {suite}")
    missing, extra = set(expected) - cases.keys(), cases.keys() - set(expected)
    require(not missing and not extra,
            f"{suite}: {len(missing)} missing / {len(extra)} unexpected cases; "
            f"examples {sorted(missing)[:3]} {sorted(extra)[:3]}")
    failed = [name for name, case in cases.items() if not isinstance(case, dict) or case.get("ok") is not True]
    require(not failed, f"{suite}: {len(failed)} failed cases, including {failed[:4]}")
    require(report.get("ok", True) is True, f"{suite}: suite failure")
    return {"passed": len(cases), "evidence_sha256": digest(path)}


def write_atomic(path, data):
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    os.replace(tmp, path)
