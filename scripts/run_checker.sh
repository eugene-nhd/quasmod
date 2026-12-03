#!/bin/bash
# Collect all M4 checker results using the installed bench's per-step scheduler.
set -euo pipefail

usage() {
    cat <<'HELP'
Usage: bash run_checker.sh [OVERLAY_DIRECTORY]
       bash run_checker.sh --report RUN_DIRECTORY

With no argument, use the v0.647 RC2 recovery pin with the corrected preview test.
For another staged build, pass its overlay (containing payload/build/CURRENT).
Each run writes REPORT.txt, bench.log and individual check logs under checker-runs/.
Set DN2_CHECKER_OUTPUT or DN2_BENCH to choose other output or bench directories.
Exit 0 means clean diagnostics, 1 means findings, 2 means incomplete or setup error.
Only the separate, full ship gate can authorize flashing.
HELP
}

# Invoked inside the disposable bench, after enter.sh has verified the merged manifest.
collect_phases() {
    local build=$1 results=$2 driver=$3 inventory=$4 first later phase selected rc
    first='preflight code-fresh rebuild dsp-identity hwrules symbols coldfire overbridge'
    # Reject malformed or truncated output instead of falling back to the bench's default quick subset.
    later=$(awk -v first="$first" '
        BEGIN { split(first, p, " ") }
        /^[[:space:]]*$/ || /^[[:space:]]*\(/ { next }
        NF < 2 || $1 !~ /^[a-z0-9][a-z0-9:+_-]*$/ || seen[$1]++ { exit 1 }
        ++n <= 8 { if ($1 != p[n]) exit 1; next }
        { rest = rest (rest ? " " : "") $1 }
        END { if (n <= 8) exit 1; print rest }
    ' "$inventory") || { echo 'Gate step inventory is incomplete or malformed.' >&2; return 2; }
    for phase in preflight checks; do
        if [[ $phase == preflight ]]; then selected=$first; else selected=$later; fi
        rc=0
        RUN_ID="$phase" DN2_QUICK=1 DN2_DRYRUN='' DN2_STEPS="$selected" \
            /bin/bash "$driver" "$build" || rc=$?
        printf '%s\n' "$rc" > "$results/$phase.rc"
    done
}

on_bench() {
    local build actual
    export DT2_SYX=/home/claude/dn2/Digitone_II_OS1.11.syx DNFW_DIGIKIT=/home/claude/dn2/digikit
    DN2_CHECK_ONLY=1 bash /enter.sh
    build=$(cat /results/build.txt)
    actual=$(sha256sum "/bench/build/$build")
    [[ ${actual%% *} == "$(cat /results/sha256.txt)" ]] || { echo 'Candidate changed during setup.' >&2; return 2; }
    [[ ! -e /bench/build/"$build".gate.json ]] || { echo 'An old gate record is present in the staged build directory.' >&2; return 2; }
    cd /home/claude/dn2/repo
    /home/claude/dn2/gate-venv/bin/python scripts/ship_gate.py --list > /results/listed.txt
    if [[ -e /results/steps.txt ]]; then
        cmp /results/steps.txt /results/listed.txt
    else
        cp /results/listed.txt /results/steps.txt
    fi
    collect_phases "$build" /results /bench/inside.sh /results/steps.txt
}

prepare_inputs() {
    python3 - "$run" "$workspace" "$overlay_arg" "$bench" <<'PY'
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

run, workspace = map(Path, sys.argv[1:3])
explicit, bench = sys.argv[3], Path(sys.argv[4])
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

pin = None
if explicit:
    overlay = Path(explicit).resolve()
else:
    recovery = workspace / "restart-v0647/ship-m4-preview-recheck"
    pin = json.loads((recovery / "approved-recovery.json").read_text())
    overlay = (recovery.parent / pin["stage"] / "overlay").resolve()
    inventory = recovery / "gate-steps.txt"
    if digest(inventory) != pin["gate_steps_sha256"]:
        sys.exit("Pinned gate inventory has changed.")
    shutil.copyfile(inventory, run / "steps.txt")

build_dir = overlay / "payload/build"
name = (build_dir / "CURRENT").read_text().strip()
if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*\.syx", name):
    sys.exit("Invalid candidate name in overlay/payload/build/CURRENT.")
sha = digest(build_dir / name)
manifest = digest(overlay / "MANIFEST.sha256")
if pin and (name, sha, manifest) != (pin["candidate_name"], pin["candidate_sha256"], pin["manifest_sha256"]):
    sys.exit("The staged build or manifest differs from the recovery pin.")
(run / "build.txt").write_text(name + "\n")
(run / "sha256.txt").write_text(sha + "\n")
(run / "overlay.txt").write_text(str(overlay) + "\n")
print(f"Checking {name}\nSHA-256 {sha}", flush=True)

# The measured stroute timing is needed for the scheduler's timeout on v0.647.
# Take timings from completed phases only. No pass records move between runs.
past = workspace / "restart-v0647/ship-m4/runs"
cost_files = sorted(past.glob("*/results/quick/costs.json"), reverse=True)
cost_files.append(bench / "results/costs.json")
for path in cost_files:
    if path.is_file():
        shutil.copyfile(path, run / "costs.json")
        break
PY
}

launch() {
    local overlay tag image cpu
    local runner=(docker)
    if [[ -x /usr/bin/caffeinate ]]; then runner=(/usr/bin/caffeinate -i docker); fi
    bench=$(cd "$bench" && pwd -P)
    prepare_inputs
    overlay=$(cat "$run/overlay.txt")
    tag=$(cat "$bench/PARTS.sha256" "$bench/Dockerfile" | shasum -a 256 | cut -c1-12)
    image=$(docker image inspect "dn2bench:base-$tag" --format '{{.Id}}')
    cpu=$(docker info --format '{{.NCPU}}')
    printf '%s\n' "$image" > "$run/image.txt"
    "${runner[@]}" run --rm --init --pull never --network none --platform linux/amd64 \
        --cpus "$cpu" --shm-size=4g --cidfile "$run/container.cid" \
        -v "$overlay:/overlay:ro" -v "$overlay/MANIFEST.sha256:/manifest.sha256:ro" \
        -v "$bench/bench/enter.sh:/enter.sh:ro" -v "$script:/run_checker.sh:ro" \
        -v "$run:/results" --mount type=volume,dst=/home/claude/dn2/repo/out,volume-nocopy \
        -e "DN2_NCPU=$cpu" --entrypoint /bin/bash "$image" /run_checker.sh --on-bench
}

write_report() {
  python3 - "$1" <<'PY'
import json
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

root = Path(sys.argv[1])
first = "preflight code-fresh rebuild dsp-identity hwrules symbols coldfire overbridge".split()
errors, rows, states, findings = [], [], [], []
hash64 = re.compile(r"[0-9a-f]{64}")

def read(path):
    try:
        return path.read_text(errors="replace")
    except OSError:
        return ""

def obj(path):
    try:
        data = json.loads(read(path))
        if isinstance(data, dict):
            return data
    except ValueError:
        pass
    errors.append(f"Missing or invalid {path.relative_to(root)}")
    return {}

def ids(text):
    result = []
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("("):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2 or not re.fullmatch(r"[a-z0-9][a-z0-9_:+.-]*", parts[0]):
            raise ValueError("unrecognized gate inventory line " + repr(line[:90]))
        result.append(parts[0])
    if len(set(result)) != len(result):
        raise ValueError("duplicate gate ID in inventory")
    return result

def records(data, key):
    rows = data.get(key)
    if not isinstance(rows, list) or any(not isinstance(r, dict) or
            not isinstance(r.get("step"), str) for r in rows):
        raise ValueError(f"invalid summary {key}")
    grouped = {r["step"]: r for r in rows}
    if len(grouped) != len(rows):
        raise ValueError(f"duplicate step in summary {key}")
    return grouped

def reason(log):
    hints = [ln.strip() for ln in log.splitlines() if ln.strip().startswith(
        ("[FAIL]", "FAIL ", "LOWTRAP FAIL", "GATE FAILED", "FileNotFoundError:", "ModuleNotFoundError:"))]
    return hints[:3] or log.strip().splitlines()[-2:]

build = read(root / "build.txt").strip()
sha = read(root / "sha256.txt").strip()
if not build or Path(build).name != build or not hash64.fullmatch(sha):
    errors.append("Candidate name or SHA-256 is missing or invalid")
try:
    plan = ids(read(root / "steps.txt"))
except ValueError as exc:
    plan = []
    errors.append(str(exc))
if plan[:len(first)] != first or len(plan) <= len(first):
    errors.append("Expected the eight release preflight checks followed by the remaining gate inventory")
for name in ("setup-error.txt", "interrupted.txt"):
    if (root / name).is_file():
        errors.append(f"{name}: {read(root / name).strip() or 'run interrupted'}")

section = None
for phase, wanted in (("preflight", [s for s in plan if s in first]), ("checks", [s for s in plan if s not in first])):
    if not wanted:
        continue
    base = root / phase
    if (root / (phase + ".rc")).is_file() and read(root / (phase + ".rc")).strip() != "0":
        errors.append(f"{phase}: bench process exited {read(root / (phase + '.rc')).strip()}")
    if read(base / "env.txt").splitlines()[:2] != [f"build: {build}", f"{sha}  /bench/build/{build}"]:
        errors.append(f"{phase}: missing or mismatched candidate identity in env.txt")
    try:
        if ids(read(base / "steps.txt")) != plan or sorted(read(base / "QUICK").split()) != sorted(wanted):
            raise ValueError("gate inventory or selected steps differ from the plan")
    except ValueError as exc:
        errors.append(f"{phase}: {exc}")
    if any(base.glob("*.gate.json")) or any((base / f).exists() for f in ("gate_full.log", "gate_full.rc", "QUICK.missing")):
        errors.append(f"{phase}: unexpected full gate output or omitted steps")
    sched = obj(base / "sched.json")
    summary = obj(base / "summary.json")
    scheduled = sched.get("steps", {})
    by_step, failed, flaky, codes = {}, {}, {}, {}
    try:
        if sched.get("dry") is not False or summary.get("run", {}).get("dry") is not False:
            raise ValueError("missing scheduler completion or run used stand-ins")
        if summary.get("quick") is not True or summary.get("cleared") is not False:
            raise ValueError("unexpected gate mode")
        by_step = records(summary, "steps")
        failed = records(summary, "failures")
        flaky = records(summary, "flaky")
        codes = summary["exit_codes"]
        if (not isinstance(codes, dict) or not isinstance(scheduled, dict) or
                set(scheduled) != set(wanted) or set(by_step) != set(wanted) or
                (set(failed) | set(flaky)) - set(wanted)):
            raise ValueError("summary or scheduler coverage differs from the plan")
    except (AttributeError, TypeError, KeyError, ValueError) as exc:
        errors.append(f"{phase}: {exc}")
    if not isinstance(scheduled, dict):
        scheduled = {}
    if not isinstance(codes, dict):
        codes = {}
    sharc = {s for s in wanted if s.startswith("sharc:")}
    if sharc or (base / "sharc_images.json").exists():
        guard = obj(base / "sharc_images.json")
        digest, parts = guard.get("build_section7"), guard.get("parts")
        stock = guard.get("note") == "section 7 is stock: the SHARC runner does not run"
        if (guard.get("ok") is not True or not isinstance(digest, str) or not hash64.fullmatch(digest)
                or (section is not None and digest != section) or not isinstance(parts, dict)
                or set(parts) != (set() if stock else sharc) or any(v != digest for v in parts.values())):
            errors.append(f"{phase}: missing, inconsistent or mismatched SHARC image evidence in sharc_images.json")
        elif stock and sharc:
            errors.append(f"{phase}: the SHARC runner did not run because section 7 is stock")
        if isinstance(digest, str):
            section = digest
    receipt_paths = {p.stem for p in (base / "steps").glob("*.json")}
    if receipt_paths - set(wanted):
        errors.append(f"{phase}: unplanned receipts: {', '.join(sorted(receipt_paths - set(wanted)))}")
    for sid in wanted:
        prefix = Path(phase, "steps", sid)
        logfile = Path(str(prefix) + ".log")
        firstlog = Path(str(prefix) + ".try1.log")
        log = read(root / logfile)
        info = {}
        hints = []
        if sid not in receipt_paths:
            state = "UNCHECKED" if log else "NOT RUN"
            hints = ["No completed step receipt"] + (reason(log) if log else [])
        else:
            info = obj(root / (str(prefix) + ".json"))
            try:
                attempts = info["attempts"]
                if (info["step"] != sid or not isinstance(attempts, list) or not 1 <= len(attempts) <= 2
                        or any(type(a["rc"]) is not int or type(a["timeout"]) is not bool for a in attempts)):
                    raise ValueError("invalid step identity or attempts")
                last = attempts[-1]
                state = "TIMEOUT" if last["timeout"] else ("FAIL" if last["rc"] else
                        ("FLAKY" if len(attempts) > 1 else "PASS"))
                if (info["verdict"] != state or len(attempts) > 1 and (attempts[0]["rc"] == 0 or attempts[0]["timeout"])
                        or state == "FAIL" and len(attempts) != 2):
                    raise ValueError("receipt verdict differs from attempts")
                if sched and summary and (scheduled.get(sid, {}).get("verdict") != state
                        or by_step.get(sid, {}).get("result", "").split(" (reused)")[0] != state
                        or codes.get(sid) != last["rc"] or (sid in failed) != (state in ("FAIL", "TIMEOUT"))
                        or (sid in flaky) != (state == "FLAKY")):
                    raise ValueError("scheduler, summary and step receipts disagree")
                if not log or (len(attempts) > 1 and not (root / firstlog).is_file()):
                    raise ValueError("missing attempt log")
                if state != "PASS":
                    hints.append("attempt exit codes " + ", ".join(str(a["rc"]) for a in attempts))
                    detail = (failed.get(sid) or flaky.get(sid) or {})
                    for key in ("why", "first_try_why"):
                        hints.extend(x for x in detail.get(key, []) if isinstance(x, str))
                    for item in detail.get("subs", []):
                        if (isinstance(item, list) and len(item) == 2 and isinstance(item[0], str)
                                and isinstance(item[1], list)):
                            hints.append(str(Path(phase) / item[0]))
                            hints.extend(x for x in item[1] if isinstance(x, str))
                    if len(hints) == 1:
                        hints.extend(reason(read(root / firstlog) if state == "FLAKY" else log))
                    if state == "FAIL" and last["rc"] == 3 and "did not apply to this build (not run)" in log:
                        state = "NOT APPLICABLE"
                elif "reused: no input changed" in log:
                    hints.append("reused by the gate")
            except (KeyError, ValueError, AttributeError, IndexError, TypeError) as exc:
                state, hints = "UNCHECKED", [str(exc)]
        states.append(state)
        if state != "PASS":
            findings.append(f"{sid} ({state})")
        rows.append(f"{state:14} {sid}")
        if state != "PASS":
            hints += [str(p) for p in (logfile, firstlog) if (root / p).is_file()]
        rows.extend("  " + line[:500] for line in dict.fromkeys(hints))

counts = Counter(states)
incomplete = bool(errors or not states or any(s in counts for s in ("NOT RUN", "UNCHECKED", "NOT APPLICABLE")))
status = 2 if incomplete else int(any(s != "PASS" for s in states))
verdict = ("INCOMPLETE" if incomplete else "FINDINGS" if status else "ALL DIAGNOSTIC CHECKS PASSED")
lines = [f"DN2 diagnostic report — {verdict}", f"Candidate: {build or 'unknown'}",
         f"SHA-256: {sha or 'unknown'}", "Diagnostic only. Flash clearance requires the full shipping gate.",
         f"Planned: {len(plan)}. " + ", ".join(f"{s}: {n}" for s, n in counts.items())]
if findings:
    lines.append("Review: " + ", ".join(findings))
if errors:
    lines += ["", "Run or evidence errors", *("  " + e for e in errors)]
lines += ["", *rows, "", "Bench details are in each phase's SUMMARY.txt, FAILURES.txt and steps/."]
with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=root, delete=False) as tmp:
    tmp.write("\n".join(lines) + "\n")
Path(tmp.name).replace(root / "REPORT.txt")
print(f"{verdict} — {root / 'REPORT.txt'}")
sys.exit(status)
PY
}
interrupt() {
    trap - HUP INT TERM
    printf 'Interrupted by %s.\n' "$1" > "$run/interrupted.txt"
    if [[ -s "$run/container.cid" ]]; then
        local cid
        cid=$(cat "$run/container.cid")
        if [[ $cid =~ ^[a-f0-9]{64}$ ]]; then docker stop --time 5 "$cid" >/dev/null 2>&1 || true; fi
    fi
    write_report "$run" || true
    exit "$2"
}

main() {
    case ${1:-} in
        --help|-h) usage; return 0 ;;
        --report)
            if [[ $# != 2 || ! -d $2 ]]; then usage >&2; return 2; fi
            write_report "$2"; return ;;
        --on-bench) on_bench; return ;;
        -*) usage >&2; return 2 ;;
    esac
    if (( $# > 1 )); then usage >&2; return 2; fi
    export PATH="$HOME/.orbstack/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
    script=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)/$(basename "${BASH_SOURCE[0]}")
    workspace=$(cd "$(dirname "$script")/../.." && pwd -P)
    if [[ ! -d "$workspace/restart-v0647" ]]; then workspace="$HOME/Desktop/6-continuing-work"; fi
    overlay_arg=${1:-}
    bench=${DN2_BENCH:-$HOME/Desktop/sharq/DN2bench}
    local output=${DN2_CHECKER_OUTPUT:-$workspace/checker-runs}
    umask 077
    mkdir -p "$output"
    output=$(cd "$output" && pwd -P)
    run=$(mktemp -d "$output/$(date +%Y%m%d-%H%M%S)-XXXXXX")
    printf 'Results: %s\n' "$run"
    trap 'interrupt HUP 129' HUP
    trap 'interrupt INT 130' INT
    trap 'interrupt TERM 143' TERM
    # Keep errors from either the bench or the log writer; still produce the repair report.
    set +e
    ( set -e; launch ) 2>&1 | tee "$run/bench.log"
    local statuses=("${PIPESTATUS[@]}")
    set -e
    if (( statuses[0] || statuses[1] )); then
        printf 'Bench exit %s, log writer exit %s. See bench.log.\n' \
            "${statuses[0]}" "${statuses[1]}" > "$run/setup-error.txt"
        tail -n 1 "$run/bench.log" >> "$run/setup-error.txt"
    fi
    write_report "$run"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then main "$@"; fi
