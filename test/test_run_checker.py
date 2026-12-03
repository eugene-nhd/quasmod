"""Exercise the M4 diagnostic report with small, offline scheduler receipts."""

import hashlib
import json
import subprocess
from pathlib import Path

import pytest


CHECKER = Path(__file__).resolve().parents[1] / "scripts/run_checker.sh"
BUILD = "diagnostic-fixture.syx"
BUILD_SHA = "a" * 64
SECTION7_SHA = "b" * 64
PREFLIGHT = "preflight code-fresh rebuild dsp-identity hwrules symbols coldfire overbridge".split()
CHECKS = ["unit", "meter", "sharc:decode+map+voice+guard"]


def put_json(path, value):
    path.write_text(json.dumps(value, indent=1) + "\n")


def test_default_uses_corrected_preview_overlay(tmp_path):
    release = tmp_path / "restart-v0647"
    for recovery_name, stage in (("ship-m4-recheck", "fr02-status-release/private"),
                                 ("ship-m4-preview-recheck", "fr02-preview-release/private")):
        recovery = release / recovery_name
        recovery.mkdir(parents=True)
        inventory = b"  preflight    preflight checks\n"
        (recovery / "gate-steps.txt").write_bytes(inventory)
        overlay = release / stage / "overlay"
        build_dir = overlay / "payload/build"
        build_dir.mkdir(parents=True)
        (build_dir / "CURRENT").write_text(BUILD + "\n")
        (build_dir / BUILD).write_bytes(b"same candidate")
        manifest = recovery_name.encode()
        (overlay / "MANIFEST.sha256").write_bytes(manifest)
        put_json(recovery / "approved-recovery.json", {
            "stage": stage, "candidate_name": BUILD, "candidate_sha256": hashlib.sha256(b"same candidate").hexdigest(),
            "manifest_sha256": hashlib.sha256(manifest).hexdigest(),
            "gate_steps_sha256": hashlib.sha256(inventory).hexdigest(),
        })
    command = 'source "$1"; workspace=$PWD; run=$PWD; bench=$PWD; overlay_arg=""; prepare_inputs'
    subprocess.run(["bash", "-c", command, "prepare", str(CHECKER)], cwd=tmp_path, check=True, timeout=30)
    selected = Path((tmp_path / "overlay.txt").read_text().strip())
    assert selected == release / "fr02-preview-release/private/overlay"


def make_run(run, outcomes=None):
    outcomes = outcomes or {}
    inventory = "".join(f"  {step:16s} {step} check\n" for step in PREFLIGHT + CHECKS)
    inventory += "\n  (a SHARC runner step's own name, e.g. chords, names its part; 'sharc' names them all)\n"
    (run / "steps.txt").write_text(inventory)
    (run / "build.txt").write_text(BUILD + "\n")
    (run / "sha256.txt").write_text(BUILD_SHA + "\n")
    for phase, selected in (("preflight", PREFLIGHT), ("checks", CHECKS)):
        folder = run / phase
        (folder / "steps").mkdir(parents=True)
        (folder / "steps.txt").write_text(inventory)
        (folder / "QUICK").write_text("\n".join(selected) + "\n")
        (folder / "env.txt").write_text(f"build: {BUILD}\n{BUILD_SHA}  /bench/build/{BUILD}\n")
        rows, failures, flaky = [], [], []
        scheduler = {"dry": False, "steps": {}, "wall_s": 20, "ncpu": 2}
        exit_codes = {"full run": "not run"}
        for step in selected:
            verdict = outcomes.get(step, "PASS")
            codes = {"PASS": [0], "FAIL": [1, 1], "FLAKY": [1, 0]}[verdict]
            attempts = [{"rc": code, "wall_s": 1, "cpu_s": 1, "peak_mb": 16, "timeout": False,
                         "ended": "12:00:00"} for code in codes]
            put_json(folder / "steps" / f"{step}.json",
                     {"step": step, "verdict": verdict, "slots": 1, "expected_s": 1, "limit_s": 1800,
                      "attempts": attempts})
            why = f"[FAIL] {step}: witness mismatch in {step}"
            for number, code in enumerate(codes, 1):
                suffix = ".log" if number == len(codes) else f".try{number}.log"
                detail = why if code else f"[PASS] {step}: ok\nONLY {step}: each asked-for step passed"
                (folder / "steps" / (step + suffix)).write_text(
                    f"ship gate: {BUILD}\n  sha256 {BUILD_SHA}\n  ONLY: {step} (a partial run: never a gate pass)\n"
                    f"{detail}\n")
            if verdict == "FAIL":
                failures.append({"step": step, "name": step, "verdict": verdict, "rc": 1, "wall_s": 1,
                                 "gate": [why], "why": [why], "first_try_why": [why], "subs": [], "screens": []})
            if verdict == "FLAKY":
                flaky.append({"step": step, "name": step, "first_try_why": [why]})
            rows.append({"step": step, "name": step, "result": verdict, "wall_s": 1,
                         "peak_mb": 16, "slots": 1, "runs": len(codes)})
            scheduler["steps"][step] = {"verdict": verdict, "wall_s": 1, "first_wall_s": 1,
                                        "peak_mb": 16, "slots": 1, "attempts": len(codes)}
            exit_codes[step] = codes[-1]
        images = {"build_section7": SECTION7_SHA, "ok": True, "quick": True,
                  "parts": {step: SECTION7_SHA for step in selected if step.startswith("sharc:")}}
        if not images["parts"]:
            images["note"] = "the quick run ran no SHARC part"
        put_json(folder / "sharc_images.json", images)
        put_json(folder / "sched.json", scheduler)
        verdict = "QUICK RUN FAILED" if failures else "QUICK RUN PASSED"
        put_json(folder / "summary.json",
                 {"verdict": verdict, "quick": True, "cleared": False, "run": scheduler, "steps": rows,
                  "exit_codes": exit_codes, "failures": failures, "flaky": flaky, "sharc_images": images,
                  "stopped_at": None})
        (folder / "SUMMARY.txt").write_text(verdict + "\n")
        (folder / "FAILURES.txt").write_text(
            "\n".join(line for failure in failures for line in failure["why"]) + "\n"
            if failures else "no failures\n")


def report(run):
    result = subprocess.run(["bash", str(CHECKER), "--report", str(run)], cwd=run, capture_output=True,
                            text=True, timeout=30)
    combined = run / "REPORT.txt"
    assert combined.is_file(), result.stdout + result.stderr
    return result.returncode, combined.read_text()


def test_complete_diagnostic(tmp_path):
    make_run(tmp_path)
    code, text = report(tmp_path)
    assert code == 0, text
    assert BUILD in text and BUILD_SHA in text
    assert not list(tmp_path.rglob("*.gate.json"))


def test_report_keeps_early_and_late_failures(tmp_path):
    broken = ["preflight", "unit", CHECKS[-1]]
    make_run(tmp_path, dict.fromkeys(broken, "FAIL"))
    code, text = report(tmp_path)
    assert code != 0
    for step in broken:
        assert f"witness mismatch in {step}" in text


@pytest.mark.parametrize("missing", ["summary row", "step receipt", "SHARC identity"])
def test_incomplete_evidence_cannot_pass(tmp_path, missing):
    make_run(tmp_path)
    folder = tmp_path / "checks"
    if missing == "summary row":
        path = folder / "summary.json"
        summary = json.loads(path.read_text())
        summary["steps"] = [r for r in summary["steps"] if r["step"] != "meter"]
        put_json(path, summary)
    elif missing == "step receipt":
        (folder / "steps/meter.json").unlink()
    else:
        (folder / "sharc_images.json").unlink()
    code, text = report(tmp_path)
    assert code != 0, text


def test_flaky_result_surfaces(tmp_path):
    make_run(tmp_path, {"unit": "FLAKY"})
    _, text = report(tmp_path)
    assert "flaky" in text.lower() and "unit" in text


def test_phase_from_another_candidate_is_rejected(tmp_path):
    make_run(tmp_path)
    env = tmp_path / "checks/env.txt"
    env.write_text(env.read_text().replace(BUILD_SHA, "f" * 64))
    code, text = report(tmp_path)
    assert code != 0, text


def test_collector_runs_all_later_steps_after_preflight_driver_failure(tmp_path):
    make_run(tmp_path)
    driver = tmp_path / "bench driver.sh"
    driver.write_text(
        'printf "%s\\n" "$DN2_STEPS" > "$RUN_ID.selected"\n'
        '[[ $DN2_QUICK == 1 && $1 == diagnostic-fixture.syx ]] || exit 90\n'
        '[[ $RUN_ID != preflight ]] || exit 27\n'
    )
    command = 'source "$1"; collect_phases "$2" "$3" "$4" "$3/steps.txt"'
    result = subprocess.run(["bash", "-c", command, "check-phases", str(CHECKER), BUILD,
                             str(tmp_path), str(driver)], cwd=tmp_path, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "preflight.selected").read_text().split() == PREFLIGHT
    assert (tmp_path / "checks.selected").read_text().split() == CHECKS
    assert (tmp_path / "preflight.rc").read_text().strip() == "27"
    assert (tmp_path / "checks.rc").read_text().strip() == "0"
